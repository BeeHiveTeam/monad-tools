"""Pinned historical upgrade exercise. Never infer approval from a tag."""

from pathlib import Path
import json
import re
import tempfile
from time import time

from ops.common import PACKAGES, document, run, targets, versions, require
from ops.upgrade import config_ok, digest, stopped
from ops.common import CONFIG

MF = Path("/root/mf-22")
BASE = dict(zip(PACKAGES, ("0.17.0", "0.1.0")))
RELEASE = dict(zip(PACKAGES, ("0.17.1", "0.1.1")))
ANNOUNCEMENT = "212e9b0440f430703ca6d0fa466dc8572a4e68567312d5d3e560a24ae2057507"


def signatures(status, registry):
    keys = {v["fingerprint"]: k for k, v in registry.items() if v["status"] == "active"}
    lines = [x.split() for x in status.splitlines() if x.startswith("[GNUPG:] VALIDSIG ")]
    primary = {x[-1] for x in lines}
    require(
        len(primary) >= 2
        and primary <= keys.keys()
        and all(re.fullmatch("[0-9A-F]{40}", k) for k in primary)
        and not re.search(
            r"\] (?:BADSIG|ERRSIG|REVKEYSIG|EXPSIG|EXPKEYSIG|KEYEXPIRED|NO_PUBKEY)", status
        ),
        "Не подтверждены две подписи MF",
    )
    return sorted(keys[k] for k in primary)


def release(execute, save, progress):
    progress("MF-22 · проверка подписей и версий")
    registry = document("https://docs.monad.xyz/node-ops/gpg-keys.json")
    with tempfile.TemporaryDirectory() as p:
        gpg = ["gpg", "--batch", "--no-options", "--no-auto-key-retrieve", "--homedir", p]
        run(*gpg, "--import", str(MF / "signer_1.pub.asc"), str(MF / "signer_3.pub.asc"))
        sig = run(
            *gpg,
            "--status-fd",
            "1",
            "--verify",
            str(MF / "announcement.sig"),
            str(MF / "announcement.txt")
        )
    signers = signatures(sig, registry)
    require(
        digest(MF / "announcement.txt") == ANNOUNCEMENT and targets("testnet") == RELEASE,
        "Релиз не совпадает с зафиксированным MF-22",
    )
    r = json.loads(execute("upgrade", "--check", "--network", "testnet", codes=(0, 1)))
    require(r["recommended"] == RELEASE, "Целевая версия изменилась")
    save("release", dict(signers=signers, versions=RELEASE, blockers=r["blockers"], at=int(time())))
    return r


def transact(what, execute, validate, save, load, progress):
    args = ["upgrade", "--network", "testnet", "--confirm", "testnet"]
    if what == "check":
        return release(execute, save, progress)
    if what == "apply":
        require(versions() == BASE, "Неверная исходная версия")
        validate()
        require(not release(execute, save, progress)["blockers"], "Есть замечания проверки")
        progress("Копирование конфигурации, проверка SHA-256, установка пакетов")
        r = json.loads(execute(*args, "--apply", "--approved", ",".join(RELEASE.values())))
    else:
        record = load("change")
        require(record and record["phase"] == "pending", "Нет доступного отката")
        progress("Возврат пакетов до активации")
        r = json.loads(execute(*args, "--rollback", record["run_id"]))
    save("change", r)
    stopped()
    require(versions() == (BASE if what == "rollback" else RELEASE), "Версии не совпали")
    config_ok(Path(CONFIG), "testnet")
