"""Online preflight and local package transaction. Never start nodes, touch TrieDB or copy signing keys."""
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


def package_hash(pkg, version):
    require(pkg in PACKAGES and VERSION.fullmatch(version), "bad package request")
    spec = pkg + "=" + version
    meta = run("apt-cache", "show", spec)
    hashes = set(re.findall(r"^SHA256: ([a-f0-9]{64})$", meta, re.M))
    require(len(hashes) == 1, "missing or ambiguous package digest")
    return hashes.pop()


def stage(pkg, version, folder):
    expected = package_hash(pkg, version)
    spec = pkg + "=" + version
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
    require(digest(path) == expected, "package hash mismatch")
    require(run("dpkg-deb", "-f", str(path), "Architecture") == "amd64" and
            run("dpkg-deb", "-f", str(path), "Package") == pkg and
            run("dpkg-deb", "-f", str(path), "Version") == version, "wrong deb identity")
    return {"path": path.name, "sha256": expected}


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


SETS = (("before", "installed"), ("after", "recommended"))


def preflight(args, net):
    report = plan(net)
    if args.release_dir is not None:
        report["release"] = verify(args.release_dir, net, report["recommended"])
    if args.approved is not None:
        require(args.approved == ",".join(report["recommended"][p] for p in PACKAGES),
                "confirm the pair from the signed release with --approved CORE,RPC")
    if report["changes"] and not report["blockers"]:
        if run("dpkg", "--audit"):
            report["blockers"].append("resolve dpkg issues first")
        for _, field in SETS:
            for pkg in report["changes"]:
                version = report[field][pkg]
                try:
                    package_hash(pkg, version)
                except (OSError, ValueError, TimeoutError):
                    report["blockers"].append(f"no unique APT digest for {field} {pkg}={version}")
    return report


def stage_pair(record):
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=STATE))
    try:
        config = Path(CONFIG)
        record["config_hash"] = digest(config)
        shutil.copyfile(config, folder / "node.toml")
        require(digest(folder / "node.toml") == record["config_hash"], "configuration copy failed")
        for key, field in SETS:
            record[key] = [stage(p, record[field][p], folder) for p in record["changes"]]
        require(versions() == record["installed"] and digest(config) == record["config_hash"],
                "package or configuration changed during preparation")
        require(shutil.disk_usage(folder).free >= 2 * 1024**3, "insufficient space after staging")
        record["phase"] = "prepared"
        save(folder, record)
        return folder
    except Exception:
        # Only our fresh directory, before installation or any service changes.
        shutil.rmtree(folder)
        raise


def saved(run_id):
    require(re.fullmatch(r"run-[a-z0-9_]+", run_id), "invalid run ID")
    folder = STATE / run_id
    require(not folder.is_symlink() and folder.is_dir() and folder.stat().st_uid == 0
            and not folder.stat().st_mode & 0o077, "invalid private run directory")
    return folder, json.loads((folder / "state.json").read_text())


def validate_prepared(folder, record, current):
    require(record["phase"] == "prepared", "preparation already used")
    for field in ("network", "installed", "recommended", "changes", "release"):
        require(record[field] == current[field], "preparation no longer matches " + field)
    require(digest(Path(CONFIG)) == record["config_hash"] == digest(folder / "node.toml"),
            "configuration changed since preparation")
    # Verify BOTH sets before touching systemd, including files needed only for rollback.
    for key, field in SETS:
        require(len(record[key]) == len(current["changes"]), "incomplete package set")
        for pkg, item in zip(current["changes"], record[key]):
            version = current[field][pkg]
            path = folder / f"{pkg}={version}.deb"
            require(item["path"] == path.name and not path.is_symlink() and path.is_file()
                    and digest(path) == item["sha256"] == package_hash(pkg, version),
                    "prepared package changed")


def upgrade(args):
    prepare = getattr(args, "prepare", False)
    prepared = getattr(args, "prepared", None)
    require(prepared is None or args.apply, "--prepared is only valid with --apply")
    require(not args.apply or args.release_dir, "--apply requires --release-dir")
    if not (args.apply or args.rollback or prepare):
        return dict(preflight(args, network(args.network)), ready_to_stop=False)
    require(not prepare or args.release_dir, "--prepare requires --release-dir")
    require(not args.rollback or not (args.release_dir or args.approved), "rollback uses the saved record")
    require(args.rollback or args.approved, "provide --approved CORE,RPC")
    require(os.geteuid() == 0, "maintenance requires root")
    require(args.network != "auto" and (prepare or args.confirm == args.network), "confirm the explicit network")
    if not prepare:
        stopped()
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    require(not STATE.is_symlink() and STATE.stat().st_uid == 0 and not STATE.stat().st_mode & 0o077,
            "private root-owned state directory required")
    with (STATE / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.rollback:
            folder, record = saved(args.rollback)
            require(record["network"] == args.network, "wrong network for this backup")
            with inhibit(folder):
                rollback(folder, record)
        else:
            record = preflight(args, args.network)
            require(not record["blockers"], "upgrade blocked: " + ", ".join(record["blockers"]))
            require(record["changes"], "already current; no package change required")
            if prepared is not None:
                folder, prior = saved(prepared)
                validate_prepared(folder, prior, record)
                record = prior
            else:
                # Accept v1.0.0 calls on already stopped nodes. Never fall back
                # to downloads when an explicit preparation was supplied.
                folder = stage_pair(record)
            if prepare:
                return dict(run_id=folder.name, phase="prepared", services="unchanged",
                            ready_to_stop=True, changes=record["changes"], release=record["release"],
                            network=args.network, installed=record["installed"], recommended=record["recommended"])
            with inhibit(folder):
                require(versions() == record["installed"] and digest(Path(CONFIG)) == record["config_hash"],
                        "package or configuration changed during preparation")
                record["generation"] = generation()
                transact(folder, record)
        return dict(run_id=folder.name, phase=record["phase"], services="left stopped")
