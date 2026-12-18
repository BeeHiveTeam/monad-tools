"""Offline package transaction. Never start nodes, touch TrieDB or copy signing keys."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import tomllib

from .release import verify
from .common import CONFIG, PACKAGES, SERVICES, VERSION, network, require, run, targets, versions

STATE = Path("/var/lib/monad-tools")
UNITS = (*SERVICES, "monad-archiver", "monad-mpt")
BOOT = Path("/proc/sys/kernel/random/boot_id")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def stopped():
    for unit in UNITS:
        state = run("systemctl", "show", unit, "-p", "ActiveState", "--value")
        require(state == "inactive", f"{unit} not confirmed inactive")


def generation():
    # Refuse rollback even after another operator started and stopped a unit.
    values = {}
    for unit in UNITS:
        stamp = run("systemctl", "show", unit, "-p", "ExecMainStartTimestampMonotonic", "--value")
        require(stamp.isdecimal(), f"unknown activation history for {unit}")
        values[unit] = stamp
    return {"boot": BOOT.read_text().strip(), "starts": values}


def config_ok(path, net):
    require(not path.is_symlink() and path.is_file(), "unsafe config path")
    with path.open("rb") as f:
        data = tomllib.load(f)
    require(data.get("network_name") == net, "node.toml network mismatch")
    require("deterministic_raptorcast_rollout" not in json.dumps(data), "obsolete node.toml setting")


def plan(net):
    old, new = versions(), targets(net)
    changes = [p for p in PACKAGES if old[p] != new[p]]
    blockers = []
    for pkg in changes:
        try:
            run("dpkg", "--compare-versions", old[pkg], "le", new[pkg])
        except ValueError:
            blockers.append(pkg + " downgrade blocked")
    try:
        config_ok(Path(CONFIG), net)
    except (OSError, ValueError):
        blockers.append("verify node.toml permissions, syntax, network and removed keys")
    free = shutil.disk_usage("/var/lib").free
    if free < 2 * 1024**3:
        blockers.append("insufficient staging space")
    return dict(network=net, installed=old, recommended=new, changes=changes, blockers=blockers)


def save(folder, record):
    tmp = folder / "state.new"
    with tmp.open("w") as f:
        json.dump(record, f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(folder / "state.json")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage(pkg, version, folder):
    require(pkg in PACKAGES and VERSION.fullmatch(version), "bad package request")
    spec = pkg + "=" + version
    meta = run("apt-cache", "show", spec)
    hashes = set(re.findall(r"^SHA256: ([a-f0-9]{64})$", meta, re.M))
    require(len(hashes) == 1, "missing or ambiguous package digest")
    path = folder / (spec + ".deb")
    cached = Path("/var/cache/apt/archives") / f"{pkg}_{version}_amd64.deb"
    if cached.is_file():
        shutil.copyfile(cached, path)
    else:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            import subprocess
            subprocess.run(["apt-get", "download", spec], cwd=tmp, check=True, timeout=180,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            files = list(Path(tmp).glob("*.deb"))
            require(len(files) == 1, "ambiguous download")
            files[0].replace(path)
    require(digest(path) in hashes, "package hash mismatch")
    require(run("dpkg-deb", "-f", str(path), "Package") == pkg and
            run("dpkg-deb", "-f", str(path), "Version") == version, "wrong deb identity")
    return {"path": path.name, "sha256": hashes.pop()}


@contextlib.contextmanager
def inhibit(folder):
    # Runtime conditions apply only to Monad units, not to other system services.
    guards = []
    try:
        for unit in UNITS:
            directory = Path("/run/systemd/system") / (unit + ".service.d")
            directory.mkdir(parents=True, exist_ok=True)
            guard = directory / "99-beehive-maintenance.conf"
            with guard.open("x") as f:
                guards.append(guard)
                f.write(f"[Unit]\nConditionPathExists=!{guard}\n")
        run("systemctl", "daemon-reload")
        stopped()
        yield
    finally:
        for guard in guards:
            guard.unlink(missing_ok=True)
        run("systemctl", "daemon-reload")


def install(folder, staged, expected):
    files = []
    for item in staged:
        path = folder / item["path"]
        require(path.parent == folder and not path.is_symlink() and digest(path) == item["sha256"],
                "staged package changed")
        files.append(str(path))
    stopped()
    # Local, verified packages only. No implicit dependency removals or upgrades.
    run("dpkg", "--force-confold", "--install", *files, timeout=300)
    run("apt-mark", "hold", *PACKAGES)
    require(versions() == expected, "package verification failed")
    stopped()


def rollback(folder, record):
    require(record["phase"] in ("installing", "pending", "rollback_pending"), "already rolled back")
    stopped()
    require(not isinstance(record["generation"], list), "legacy activation record; manual recovery required")
    require(record["generation"] == generation(), "boot or process changed; manual recovery required")
    allowed = (record["installed"], record["recommended"])
    if record["phase"] == "pending":
        require(versions() == record["recommended"], "packages changed since upgrade")
    require(all(set(p) == set(PACKAGES) for p in allowed), "invalid recovery metadata")
    require(digest(Path(CONFIG)) == record["config_hash"], "configuration changed; review backup manually")
    record["phase"] = "rollback_pending"
    save(folder, record)
    install(folder, record["before"], record["installed"])
    record["phase"] = "rolled_back"
    save(folder, record)


def transact(folder, record):
    record["phase"] = "installing"
    save(folder, record)
    try:
        install(folder, record["after"], record["recommended"])
        require(digest(Path(CONFIG)) == record["config_hash"], "configuration drift")
        record["phase"] = "pending"
        save(folder, record)
    except Exception:
        rollback(folder, record)
        raise ValueError("upgrade failed and previous packages were restored") from None


def upgrade(args):
    if not (args.apply or args.rollback):
        report = plan(network(args.network))
        if args.release_dir:
            report["release"] = verify(args.release_dir, report["network"], report["recommended"])
        return report
    require(not args.apply or args.release_dir, "--apply requires --release-dir")
    require(not args.rollback or not (args.release_dir or args.approved), "rollback uses the saved record")
    require(os.geteuid() == 0, "maintenance requires root")
    require(args.network != "auto" and args.confirm == args.network, "confirm the explicit network")
    stopped()
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    require(not STATE.is_symlink() and STATE.stat().st_uid == 0 and not STATE.stat().st_mode & 0o077,
            "private root-owned state directory required")
    with (STATE / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.rollback:
            require(re.fullmatch(r"run-[a-z0-9_]+", args.rollback), "invalid run ID")
            folder = STATE / args.rollback
            record = json.loads((folder / "state.json").read_text())
            require(record["network"] == args.network, "wrong network for this backup")
            with inhibit(folder):
                rollback(folder, record)
        else:
            record = plan(args.network)
            require(not record["blockers"] and record["changes"], "no safe upgrade to apply")
            require(args.approved == ",".join(record["recommended"][p] for p in PACKAGES),
                    "confirm the pair from the signed release with --approved CORE,RPC")
            record["release"] = verify(args.release_dir, args.network, record["recommended"])
            require(not run("dpkg", "--audit"), "resolve dpkg issues first")
            folder = Path(tempfile.mkdtemp(prefix="run-", dir=STATE))
            config = Path(CONFIG)
            record["config_hash"] = digest(config)
            shutil.copyfile(config, folder / "node.toml")
            for key, field in (("before", "installed"), ("after", "recommended")):
                record[key] = [stage(p, record[field][p], folder) for p in record["changes"]]
            with inhibit(folder):
                require(versions() == record["installed"] and digest(config) == record["config_hash"],
                        "package or configuration changed during preparation")
                record["generation"] = generation()
                transact(folder, record)
        return dict(run_id=folder.name, phase=record["phase"], services="left stopped")
