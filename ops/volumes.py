"""Resolve disk roles by persistent ID; never trust browser device names."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.common import run, require

HOME = Path("/home/monad")
LAYOUT = Path("/var/lib/monad-validator-setup/storage/layout.json")
FSTAB = Path("/etc/fstab")
GIB = 2**30


def inventory():
    return json.loads(
        run(
            "lsblk",
            "-bJ",
            "-o",
            "NAME,SERIAL,MODEL,SIZE,TYPE,RO,FSTYPE,MOUNTPOINTS,PARTLABEL,PARTUUID,UUID,LOG-SEC",
        )
    )["blockdevices"]


def allowed(device, tag):
    return (
        bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,95}", device["serial"] or ""))
        and device["serial"] != "system"
        and (
            tag is None
            or (
                re.fullmatch(r"LAB(?:TARGET|DATA[A-Z])" + tag, device["serial"])
                and device["model"] == "QEMU NVMe Ctrl"
            )
        )
        and device["type"] == "disk"
        and re.fullmatch(r"nvme\d+n1", device["name"]) is not None
        and device["size"] >= 8 * GIB
        and not device["ro"]
    )


def unused(d):
    if d.get("children") or d["fstype"] or any(d["mountpoints"]):
        return False
    name = d["name"]
    if any((Path("/sys/class/block") / name / "holders").iterdir()):
        return False
    return not json.loads(run("wipefs", "-n", "-J", "/dev/" + name))["signatures"]


def options(disks, tag):
    rows = []
    for d in disks:
        if not allowed(d, tag):
            continue
        unique = sum(x["serial"] == d["serial"] for x in disks) == 1
        rows.append(
            dict(
                serial=d["serial"],
                name=d["name"],
                size=d["size"] // GIB,
                free=unique and unused(d),
                sector=int(d["log-sec"]),
            )
        )
    return rows


def choose(disks, tag, home, db):
    require(home and db and home != db, "Выберите разные диски для узла и базы")
    available = {x["serial"]: x for x in options(disks, tag) if x["free"]}
    require(db in available and available[db]["size"] >= 64, "Недоступный диск TrieDB")
    require(available[db]["sector"] == 512, "Для TrieDB требуется логический сектор 512 байт")
    require(home == "system" or home in available, "Недоступный диск каталога узла")
    return dict(
        home=home,
        db=db,
        dbsize=available[db]["size"],
        homesize=available[home]["size"] if home != "system" else None,
    )


def assert_home(layout):
    if layout.get("home", "system") == "system":
        return
    d = [d for d in inventory() if d["serial"] == layout["home"]]
    require(len(d) == 1 and len(d[0].get("children", [])) == 1, "Изменился диск каталога узла")
    p = d[0]["children"][0]
    require(
        p["uuid"] == layout["uuid"]
        and p["fstype"] == "ext4"
        and p["mountpoints"] == [str(HOME)]
        and run("findmnt", "-M", str(HOME), "-no", "UUID") == p["uuid"],
        "Проверьте подключение /home/monad",
    )


def scan_empty(d, progress):
    progress("Проверка пустого диска · " + d["serial"])
    require(unused(d), "Обнаружена занятая область")
    run(
        "cmp",
        "--bytes=" + str(d["size"]),
        "/dev/" + d["name"],
        "/dev/zero",
        timeout=max(360, d["size"] // (50 * 1024**2)),
    )


def prepare(layout, tag, store, progress):
    devices = inventory()
    require(choose(devices, tag, layout["home"], layout["db"]) == layout, "Изменился план дисков")
    for d in devices:
        if d["serial"] in (layout["home"], layout["db"]):
            scan_empty(d, progress)

    def chosen(items):
        return {d["serial"]: d for d in items if d["serial"] in (layout["home"], layout["db"])}

    after = inventory()
    require(
        chosen(devices) == chosen(after)
        and choose(after, tag, layout["home"], layout["db"]) == layout,
        "Состав дисков изменился во время проверки",
    )
    require(not os.path.lexists(HOME) and HOME.resolve() == HOME, "Каталог узла уже существует")
    if layout["home"] == "system":
        return layout
    fstab = FSTAB.read_text()
    require(
        not FSTAB.is_symlink() and not re.search(r"(?m)^\s*[^#\s]+\s+/home/monad(?:/|\s)", fstab),
        "Уже есть правило для /home/monad",
    )
    d = next(x for x in devices if x["serial"] == layout["home"])
    dev = "/dev/" + d["name"]
    progress("Подготовка тома ext4 · " + d["serial"])
    require(shutil.which("sfdisk") and shutil.which("mkfs.ext4"), "Нужны fdisk и e2fsprogs")
    require(not (store / "fstab.before").exists(), "Сначала проверьте предыдущую подготовку")
    shutil.copyfile(FSTAB, store / "fstab.before")
    sp.run(
        ["sfdisk", "--wipe", "never", dev],
        input=b"label: gpt\n, , L\n",
        check=True,
        timeout=30,
        capture_output=True,
    )
    run("udevadm", "settle")
    part = dev + "p1"
    require(
        run("lsblk", "-dn", "-o", "PKNAME", part) == d["name"]
        and run("lsblk", "-dn", "-o", "SERIAL", dev) == d["serial"]
        and not run("lsblk", "-dn", "-o", "MOUNTPOINTS", part),
        "Не удалось сверить новый раздел",
    )
    run("mkfs.ext4", "-q", "-m", "1", "-L", "monad-home", part, timeout=90)
    uuid = run("blkid", "-s", "UUID", "-o", "value", part)
    require(re.fullmatch("[a-f0-9-]{36}", uuid), "Не получен UUID")
    run("udevadm", "settle")
    layout = dict(layout, uuid=uuid)
    HOME.mkdir(mode=0o750)
    run("mount", "-o", "nodev,nosuid", part, str(HOME))
    assert_home(layout)
    with tempfile.NamedTemporaryFile("w", dir=FSTAB.parent, delete=False) as f:
        f.write(fstab.rstrip() + f"\nUUID={uuid} /home/monad ext4 defaults,nodev,nosuid 0 2\n")
        os.fchmod(f.fileno(), FSTAB.stat().st_mode & 0o777)
        f.flush()
        os.fsync(f.fileno())
    run("findmnt", "--verify", "--tab-file", f.name)
    require(FSTAB.read_text() == fstab, "Таблица монтирования изменена извне")
    Path(f.name).replace(FSTAB)
    run("systemctl", "daemon-reload")
    return layout


def resolve(disks, home, db):
    plan = choose(disks, None, home, db)
    target = next(x for x in disks if x["serial"] == db)
    return plan, target["name"]


def pick(disks, source, out):
    """Offer an explicit pair, with no default and no shell interpretation."""
    candidates = [d for d in options(disks, None) if d["free"]]
    targets = [d for d in candidates if d["size"] >= 64 and d["sector"] == 512]
    require(targets, "No eligible NVMe for TrieDB")

    def ask(title, rows):
        print(title, file=out)
        for i, row in enumerate(rows, 1):
            label = (
                "/home/monad on current filesystem (keep partitions)"
                if row is None
                else f'{row["serial"]}   /dev/{row["name"]}   {row["size"]} GiB'
            )
            print(f"  {i}. {label}", file=out)
        print("Choice (Enter cancels) > ", file=out, end="", flush=True)
        n = source.readline().strip()
        require(n.isdecimal() and 1 <= int(n) <= len(rows), "Cancelled or invalid choice")
        return rows[int(n) - 1]

    target = ask("TrieDB (dedicated NVMe)", targets)
    home = ask("Node files", [None] + [d for d in candidates if d != target])
    return home["serial"] if home else "system", target["serial"]


def cli(argv):
    # Machine-readable stdout only. Message text goes to stderr.
    import fcntl

    if len(argv) == 3 and argv[0] == "bind":
        _, serial, part = argv
        require(
            os.geteuid() == 0
            and LAYOUT.resolve() == LAYOUT
            and LAYOUT.parent.stat().st_uid == 0
            and not LAYOUT.parent.stat().st_mode & 0o077,
            "Unsafe layout",
        )
        saved = json.loads(LAYOUT.read_text())
        require(
            saved["db"] == serial and re.fullmatch("[0-9a-f-]{36}", part), "Invalid TrieDB binding"
        )
        assert_home(saved)
        matches = [d for d in inventory() if d["serial"] == serial]
        require(len(matches) == 1 and len(matches[0].get("children", [])) == 1, "Ambiguous target")
        child = matches[0]["children"][0]
        require(child["partuuid"] == part and child["partlabel"] == "triedb", "Partition changed")
        with LAYOUT.with_name("partition").open("x") as f:
            f.write(part)
            f.flush()
            os.fsync(f.fileno())
        fd = os.open(LAYOUT.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return
    if argv == ["list"]:
        print(json.dumps(options(inventory(), None), indent=2))
        return
    if argv == ["pick"]:
        require(sys.stdin.isatty(), "Interactive selection requires a terminal")
        print(*pick(inventory(), sys.stdin, sys.stderr))
        return
    require(
        (len(argv) == 3 and argv[0] == "plan")
        or (len(argv) == 4 and argv[0] == "prepare" and argv[3] == argv[1] + "," + argv[2]),
        "Expected plan or prepare, HOME and DB",
    )
    action, home, db = argv[:3]
    plan, name = resolve(inventory(), home, db)
    if os.environ.get("MONAD_CHECK_CAPACITY") == "1":
        require(plan["dbsize"] >= 1700, "TrieDB needs at least 1700 GiB")
        require(home == "system" or plan["homesize"] >= 500, "Node disk needs at least 500 GiB")
    if action == "plan":
        print(name)
        return
    require(os.geteuid() == 0, "Root required")
    from ops.upgrade import stopped

    stopped()
    require(
        not os.path.lexists("/dev/triedb") and not os.path.lexists(HOME),
        "Existing installation requires manual review",
    )
    os.umask(0o077)
    store = LAYOUT.parent
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(
        store.resolve() == store and store.stat().st_uid == 0 and not store.stat().st_mode & 0o077,
        "Unsafe state directory",
    )
    with (store / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not LAYOUT.exists(), "Layout already recorded")
        info = prepare(plan, None, store, lambda text: print(text, file=sys.stderr))
        with LAYOUT.open("x") as f:
            json.dump(info, f)
            f.flush()
            os.fsync(f.fileno())
        assert_home(info)
        print(name)


if __name__ == "__main__":
    try:
        cli(sys.argv[1:])
    except (OSError, ValueError, KeyError, sp.SubprocessError) as exc:
        print(
            "Storage check failed:",
            str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
