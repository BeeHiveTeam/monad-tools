"""Single-shot KVM maintenance endpoint. One JSON request on stdin."""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.common import CONFIG, PACKAGES, SERVICES, run, versions
from ops.upgrade import config_ok, stopped
from gui.release import BASE, RELEASE
from ops import volumes, self_update

STORE = Path("/var/lib/monad-gui")
LOCK_FDS = ()
CONFIG_FILE = Path(CONFIG)
TOOL = str(ROOT / "monad-tools")
TRIE = Path("/dev/triedb")
GiB = 2**30
ACTIONS = {
    "inspect",
    "plan",
    "install",
    "check",
    "apply",
    "rollback",
    "backup",
    "restore",
    "verify",
    "diagnose",
}


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def progress(msg):
    emit(progress=msg)


def save(name, obj):
    with tempfile.NamedTemporaryFile("w", dir=STORE, delete=False) as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(STORE / name)
    fd = os.open(STORE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(name, default=None):
    p = STORE / name
    return json.loads(p.read_text()) if p.is_file() else default


def begin(action, **binding):
    previous = load("pending")
    if previous:
        need(
            previous["action"] == action and previous["binding"] == binding,
            "Изменились параметры прерванной операции",
        )
    save(
        "pending",
        dict(action=action, binding=binding, at=int(time.time()), id=os.urandom(12).hex()),
    )


def reconcile():
    """Called under the guest lock, including after a reboot."""
    p = load("pending")
    if not p:
        return
    history = load("history", [])
    last = next((x for x in history if x.get("id") == p["id"]), None)
    if last and last["ok"]:
        save("pending", None)
        return
    if not last:
        save(
            "history",
            [
                dict(
                    action=p["action"],
                    id=p["id"],
                    at=p["at"],
                    ok=False,
                    interrupted=True,
                    seconds=None,
                )
            ]
            + history[:39],
        )
    if p["action"] == "install" and volumes.LAYOUT.exists():
        current = json.loads(volumes.LAYOUT.read_text())
        need(
            all(current.get(k) == v for k, v in p["binding"]["layout"].items()),
            "Не совпадает назначение дисков",
        )
        volumes.assert_home(current)
        save("layout", current)


def resumable(d, pending):
    if (
        not isinstance(pending, dict)
        or pending.get("action") != "install"
        or not d
        or len(d.get("children", [])) != 1
    ):
        return False
    marker = volumes.LAYOUT.with_name("partition")
    return (
        d["serial"] == pending["binding"]["layout"]["db"]
        and not marker.is_symlink()
        and marker.is_file()
        and marker.read_text() == d["children"][0]["partuuid"]
    )


LAB_MEMORY_PROFILE = """[Service]
ExecStart=
ExecStart=/bin/sh -c 'echo 512 > /sys/kernel/mm/hugepages/hugepages-2048kB/nr_hugepages'"""


def lab_memory_guard(base=Path("/etc/systemd/system")):
    guard = base / "set-hugepages.service.d/00-isolate.conf"
    need(
        guard.is_file()
        and not guard.is_symlink()
        and guard.read_text().strip() == LAB_MEMORY_PROFILE,
        "Проверьте ограничение HugePages для тестовой ВМ в set-hugepages.service.d/00-isolate.conf",
    )


def check_lab():
    need(
        os.geteuid() == 0
        and run("systemd-detect-virt") == "kvm"
        and run("hostname", "-s") == "monad-gui-lab",
        "Только изолированная KVM",
    )
    marker = Path("/etc/monad-test-lab")
    tag = marker.read_text().strip()
    need(
        marker.stat().st_uid == 0
        and not marker.stat().st_mode & 0o022
        and re.fullmatch(r"guest-\d{4}", tag),
        "Нет метки лаборатории",
    )
    for u in (*SERVICES, "monad-archiver"):
        guard = Path("/etc/systemd/system") / (u + ".service.d") / "00-isolate.conf"
        need(
            guard.read_text().strip()
            == "[Unit]\nConditionPathExists=/etc/deny-network-start-unless-this-lab-is-reprovisioned"
            and not Path("/etc/deny-network-start-unless-this-lab-is-reprovisioned").exists(),
            "Проверьте блокировку сетевого запуска",
        )
    for key in ["id-bls", "id-secp"]:
        need(not os.path.lexists(CONFIG_FILE.parent / key), "Обнаружены ключи оператора")
    return tag[-4:]


def select(disks, tag, serial=None):
    selected = [
        d for d in disks if d["serial"] == (serial or "LABTARGET" + tag) and volumes.allowed(d, tag)
    ]
    need(
        len(selected) == 1
        and any(d["serial"] == "LABGUARD" + tag and d["size"] == GiB for d in disks),
        "Не совпадают идентификаторы дисков",
    )
    d = selected[0]
    need(
        d["model"] == "QEMU NVMe Ctrl"
        and d["size"] >= 64 * GiB
        and d["type"] == "disk"
        and re.fullmatch("nvme[0-9]+n1", d["name"])
        and not any(d["mountpoints"])
        and not d["fstype"]
        and not d["ro"],
        "Целевой диск не соответствует профилю KVM",
    )
    parts = d.get("children", [])
    if parts:
        p = parts[0]
        need(
            len(parts) == 1
            and p["type"] == "part"
            and not p.get("children")
            and not any(p["mountpoints"])
            and not p["fstype"]
            and p["partlabel"] == "triedb"
            and p["partuuid"]
            and not p["ro"]
            and p["name"] == d["name"] + "p1",
            "Раздел не соответствует TrieDB",
        )
    return d


def disk(serial=None):
    tag = check_lab()
    layout = load("layout", {})
    if layout:
        volumes.assert_home(layout)
        need(not serial or serial == layout["db"], "На узле уже назначен диск TrieDB")
        serial = layout["db"]
    d = select(volumes.inventory(), tag, serial)
    if d.get("children"):
        need(
            TRIE.resolve(strict=True) == Path("/dev") / d["children"][0]["name"],
            "Неверная ссылка /dev/triedb",
        )
    else:
        need(
            not os.path.lexists(TRIE)
            and not json.loads(run("wipefs", "-n", "-J", "/dev/" + d["name"]))["signatures"],
            "На диске обнаружены данные",
        )
    return d


def snapshot():
    devices = volumes.inventory()
    available = volumes.options(devices, check_lab())
    layout = load("layout", {})
    d = disk() if layout or os.path.lexists(TRIE) else None
    result = {
        "lab": check_lab(),
        "options": available,
        "home": layout.get("home", "system"),
        "serial": d["serial"] if d else "",
        "dev": d["name"] if d else "",
        "gib": d["size"] // GiB if d else None,
        "part": bool(d and d.get("children")),
        "free": shutil.disk_usage("/").free // GiB,
        "cpu": os.cpu_count(),
        "ram": round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / GiB, 1),
        "units": {k: run("systemctl", "show", k, "-p", "ActiveState", "--value") for k in SERVICES},
        "installed": {},
        "history": load("history", []),
        "config": CONFIG_FILE.is_file(),
        "pending": (load("pending") or {}).get("action"),
        "resume": resumable(d, load("pending")),
    }
    for k in ("plan", "release", "change", "image", "diagnosis", "restored"):
        result[k] = load(k)
    if result["image"]:
        result["image"] = {k: result["image"][k] for k in ("sha", "at", "serial")}
    for k in PACKAGES:
        try:
            result["installed"][k] = run("dpkg-query", "-W", "-f=$" + "{Version}", k)
        except ValueError:
            pass
    return result


def execute(*args, env=None, codes=(0,)):
    p = sp.run(
        [TOOL, *args],
        capture_output=True,
        stdin=sp.DEVNULL,
        env=env,
        text=True,
        timeout=1000,
        pass_fds=LOCK_FDS,
    )
    if p.returncode not in codes:
        (STORE / "last-error.log").write_text(p.stdout + p.stderr)
        raise ValueError("Операция остановлена. Проверьте закрытый журнал в ВМ.")
    return p.stdout


def setup(d, net, role, preview, layout=None):
    layout = layout or {"home": "system", "db": d["serial"]}
    resume = bool(d.get("children"))
    if not resume:
        need(
            not load("pending"),
            "Проверка дисков обязательна. Автоматическая повторная разметка запрещена",
        )
    if resume:
        need(
            not preview and resumable(d, load("pending")) and versions() == BASE,
            "Повторная установка запрещена",
        )
        validate()
        progress("База читается. Продолжаем без разметки")
    else:
        need(
            not CONFIG_FILE.exists()
            and not snapshot()["installed"]
            and not Path("/home/monad").exists(),
            "Разрешена только чистая установка",
        )
    flags = [
        "--network=" + net,
        "--node-type=" + role,
        "--non-interactive",
        "--skip-preflight",
        "--no-snapshot-restore",
    ]
    if not resume:
        flags += ["--node-disk=" + layout["home"], "--triedb-serial=" + layout["db"]]
        if not preview:
            flags += [
                "--allow-triedb-wipe",
                "--confirm-disks=" + layout["home"] + "," + layout["db"],
            ]
    else:
        flags.append("--triedb-dev=" + d["name"])
    if preview:
        progress("Проверка дисков и оборудования")
        checks = []
        for section in ("hardware", "os"):
            raw = json.loads(
                execute(
                    "doctor",
                    "--quick",
                    "--json",
                    "--section",
                    section,
                    "--mode",
                    "fullnode" if role == "full" else "validator",
                    codes=(0, 1, 2),
                )
            )
            checks.extend(raw["checks"])
        need(len(checks) > 0, "Нет результатов Doctor")
        progress("Пробный запуск установщика")
        flags.append("--dry-run")
    else:
        prior = load("plan") or {}
        need(
            prior.get("serial") == d["serial"]
            and prior.get("layout", {"home": "system", "db": d["serial"]}) == layout
            and prior["net"] == "testnet"
            and prior["role"] == "full"
            and (resume or 0 <= time.time() - prior["at"] < 3600),
            "Нужен новый пробный запуск для Testnet Full Node",
        )
        if not resume:
            need(
                volumes.choose(volumes.inventory(), check_lab(), layout["home"], layout["db"])
                == layout,
                "Изменился план дисков",
            )
            need(disk(d["serial"]) == d, "Изменился диск TrieDB")
        begin("install", layout=layout)
        progress(
            "Завершение настройки без разметки"
            if resume
            else "Установка исходных пакетов, настройка UFW и подготовка TrieDB"
        )
    try:
        execute(
            "install",
            *flags,
            env=dict(
                os.environ,
                MONAD_PKG_VERSION=BASE["monad"],
                MONAD_SERVICES_VERSION=BASE["monad-services"],
            )
        )
    finally:
        if not preview and not resume and volumes.LAYOUT.is_file():
            saved = json.loads(volumes.LAYOUT.read_text())
            need(all(saved.get(k) == v for k, v in layout.items()), "Несовпадение выбранных дисков")
            volumes.assert_home(saved)
            save("layout", saved)
    if preview:
        save(
            "plan",
            dict(
                net=net,
                role=role,
                serial=d["serial"],
                layout=layout,
                checks=len(checks),
                fails=sum(c["status"] == "FAIL" for c in checks),
                codes=[c["name"] for c in checks if c["status"] == "FAIL"],
                at=int(time.time()),
            ),
        )
    else:
        if layout["home"] != "system":
            volumes.assert_home(load("layout"))
        progress("Проверка пакетов, конфигурации и базы")
        need(versions() == BASE, "Состав пакетов изменился")
        validate()


def validate():
    stopped()
    need(disk().get("children"), "Нет раздела TrieDB")
    config_ok(CONFIG_FILE, "testnet")
    try:
        run("monad-mpt", "--storage", str(TRIE), timeout=180)
    except (OSError, ValueError, sp.SubprocessError) as exc:
        raise ValueError(
            "База не прошла чтение. Проверьте HugePages и журнал monad-mpt. Форматирование запрещено."
        ) from exc
    need(run("ufw", "status").startswith("Status: active"), "UFW не активен")
    need(set(PACKAGES) <= set(run("apt-mark", "showhold").splitlines()), "Нет закрепления пакетов")
    stopped()


def diagnosis():
    r = json.loads(execute("recovery", "--check"))
    try:
        validate()
        ok = True
    except (OSError, ValueError, sp.SubprocessError):
        ok = False
    save(
        "diagnosis",
        dict(
            ok=ok,
            local=r.get("local_height"),
            remote=r.get("reference_height"),
            at=int(time.time()),
        ),
    )
    return ok


def perform(req):
    a = req.get("action")
    fields = {"action", "net", "role", "confirm"}
    if a in ("plan", "install"):
        fields |= {"home", "db"}
    need(a in ACTIONS and set(req) <= fields, "Неизвестная операция")
    net, role = req.get("net", "testnet"), req.get("role", "full")
    need(net in ("testnet", "mainnet") and role in ("full", "validator"), "Неизвестный профиль")
    if a == "inspect":
        return
    pending = load("pending")
    if pending:
        need(
            a in {pending["action"], "diagnose", "verify"}, "Сначала проверьте прерванную операцию"
        )
    layout = None
    if a in ("plan", "install"):
        need(req.get("home") and req.get("db"), "Выберите оба диска")
        layout = load("layout")
        if layout:
            need(
                (req["home"], req["db"]) == (layout["home"], layout["db"]), "План установки изменён"
            )
            layout = {k: v for k, v in layout.items() if k != "uuid"}
        else:
            layout = volumes.choose(volumes.inventory(), check_lab(), req["home"], req["db"])
        d = disk(req["db"])
    else:
        d = disk()
    if a not in ("diagnose", "check"):
        stopped()
    if a in ("install", "apply", "rollback", "restore", "backup"):
        need(
            req.get("confirm")
            == a.upper() + " " + ((layout["home"] + " ") if layout else "") + d["serial"]
            and net == "testnet"
            and role == "full",
            "Требуется явное подтверждение операции и серийного номера",
        )
    if a in ("plan", "install", "apply", "rollback"):
        lab_memory_guard()
    if a in ("plan", "install"):
        setup(d, net, role, a == "plan", layout)
    if a in ("check", "apply", "rollback"):
        from gui import release

        release.transact(a, execute, validate, save, load, progress)
    if a in ("backup", "restore", "verify"):
        from gui import images

        need(d.get("children") and versions() == RELEASE, "Нужна установленная версия MF-22")
        if a == "backup":
            validate()
            images.backup(STORE, d, progress, save)
        elif a == "restore":
            meta = load("image")
            need(
                meta
                and images.binding(d)
                == {k: meta[k] for k in ("serial", "uuid", "size", "versions")},
                "Изменился раздел для восстановления",
            )
            begin(
                "restore",
                serial=d["serial"],
                uuid=meta["uuid"],
                sha=meta["sha"],
                config=meta["config"],
                archive=meta["archive"],
            )
            count = images.restore(STORE, d, load("image"), progress, stopped)
            need(diagnosis(), "База не прошла проверку после восстановления")
            save("restored", dict(count=count, at=int(time.time())))
        else:
            images.verify(STORE, d, load("image"), progress)
    if a == "diagnose":
        diagnosis()


def main():
    global LOCK_FDS
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(
        PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        HOME="/root",
        LC_ALL="C.UTF-8",
        DEBIAN_FRONTEND="noninteractive",
    )
    check_lab()
    self_update.lock()
    STORE.mkdir(mode=0o700, exist_ok=True)
    need(
        not STORE.is_symlink() and STORE.stat().st_uid == 0 and not STORE.stat().st_mode & 0o077,
        "Небезопасный каталог",
    )
    with (STORE / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        LOCK_FDS = (lock.fileno(),)
        reconcile()
        prior = load("pending")
        req = json.loads(sys.stdin.readline(2048))
        a = req.get("action")
        start = time.time()
        success = False
        try:
            perform(req)
            success = True
        finally:
            if a in ACTIONS - {"inspect"}:
                record = {
                    "action": a,
                    "ok": success,
                    "at": int(time.time()),
                    "seconds": round(time.time() - start, 1),
                }
                pending = load("pending")
                started = pending and pending != prior and pending["action"] == a
                if started:
                    record["id"] = pending["id"]
                save("history", [record] + load("history", [])[:39])
                if started and success:
                    save("pending", None)
        emit(state=snapshot())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        if (
            STORE.is_dir()
            and not STORE.is_symlink()
            and STORE.stat().st_uid == 0
            and not STORE.stat().st_mode & 0o077
        ):
            (STORE / "exception.log").write_text(traceback.format_exc())
        msg = (
            str(exc)
            if type(exc) is ValueError and re.fullmatch(r"[А-ЯЁ].{0,130}", str(exc))
            else "Проверка отклонена. См. журнал в ВМ."
        )
        emit(error=msg)
        sys.exit(1)
