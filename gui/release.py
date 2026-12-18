"""Pinned historical upgrade exercise. Never infer approval from a tag."""

from pathlib import Path
import json
from time import time

from ops.common import PACKAGES, targets, versions, require
from ops.upgrade import config_ok, digest, stopped
from ops.common import CONFIG
from ops.release import MF22, signatures, verify

MF = Path("/root/mf-22")
BASE = dict(zip(PACKAGES, ("0.17.0", "0.1.0")))
RELEASE = dict(zip(PACKAGES, ("0.17.1", "0.1.1")))


def release(execute, save, progress):
    progress("MF-22 · проверка подписей и версий")
    signers = verify(MF, "testnet", RELEASE, pinned=MF22)["signers"]
    require(targets("testnet") == RELEASE, "Релиз не совпадает с зафиксированным MF-22")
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
        checked = release(execute, save, progress)
        require(checked["changes"] and not checked["blockers"], "Нет изменений или есть замечания проверки")
        progress("Копирование конфигурации, проверка SHA-256, установка пакетов")
        pair = ["--release-dir", str(MF), "--approved", ",".join(RELEASE.values())]
        prepared = json.loads(execute(*args, "--prepare", *pair))
        require(prepared["ready_to_stop"], "Пакеты не подготовлены")
        r = json.loads(execute(*args, "--apply", *pair, "--prepared", prepared["run_id"]))
    else:
        record = load("change")
        require(record and record["phase"] == "pending", "Нет доступного отката")
        progress("Возврат пакетов до активации")
        r = json.loads(execute(*args, "--rollback", record["run_id"]))
    save("change", r)
    stopped()
    require(versions() == (BASE if what == "rollback" else RELEASE), "Версии не совпали")
    config_ok(Path(CONFIG), "testnet")
