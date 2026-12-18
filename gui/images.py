"""Offline lab image format. Checksummed sparse chunks and an independent config."""

import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile
import time
import zlib
from ops.common import CONFIG, require, versions
from ops.upgrade import config_ok, digest

CHUNK = 4 * 1024**2
FRAME = struct.Struct(">I")
FLOOR = 2 * 1024**3
DEVICE = Path("/dev/triedb")
TOML = Path(CONFIG)


def binding(d):
    part = d["children"][0]
    return dict(serial=d["serial"], uuid=part["partuuid"], size=part["size"], versions=versions())


def device(d):
    name = Path("/dev") / d["children"][0]["name"]
    require(DEVICE.resolve(strict=True) == name and name.is_block_device(), "Изменился раздел")
    return name


def advance(report, stage, n, total):
    if n % (1024**3 * 8) == 0 or n == total:
        report(f"{stage} · {n*100//total}%")


def pack(src, out, total, report):
    pos = 0
    h = hashlib.sha256()
    zero = bytes(CHUNK)
    while pos < total:
        data = src.read(min(CHUNK, total - pos))
        require(len(data) == min(CHUNK, total - pos), "Не удалось прочитать блок")
        h.update(data)
        frame = b"" if data == zero else zlib.compress(data, 1)
        if frame:
            require(shutil.disk_usage(out.name).free > FLOOR + len(frame), "Мало места для копии")
        out.write(FRAME.pack(len(frame)))
        out.write(frame)
        pos += len(data)
        advance(report, "Чтение TrieDB", pos, total)
    require(not src.read(1), "Размер раздела изменился")
    return h.hexdigest()


def chunks(src, total):
    pos = 0
    zero = bytes(CHUNK)
    while pos < total:
        size = min(CHUNK, total - pos)
        header = src.read(FRAME.size)
        require(len(header) == FRAME.size, "Неполный снимок")
        length = FRAME.unpack(header)[0]
        require(length <= CHUNK + 65536, "Повреждён размер блока")
        if length:
            dec = zlib.decompressobj()
            data = dec.decompress(src.read(length), size + 1)
            require(dec.eof and not dec.unused_data and len(data) == size, "Повреждён блок")
        else:
            data = zero[:size]
        yield pos, data
        pos += size
    require(not src.read(1), "Лишние данные в образе")


def backup(store, d, report, save):
    require(not (store / "image").exists(), "Уже есть контрольная копия")
    info = binding(d)
    dest = Path(tempfile.mkdtemp(prefix="copy-", dir=store))
    config = dest / "node.toml"
    shutil.copyfile(TOML, config)
    owner = TOML.stat()
    archive = dest / "trie.blocks"
    with device(d).open("rb") as src, archive.open("xb") as out:
        sha = pack(src, out, info["size"], report)
        out.flush()
        os.fsync(out.fileno())
    require(digest(TOML) == digest(config), "Конфигурация изменилась")
    meta = dict(
        **info,
        sha=sha,
        archive=digest(archive),
        config=digest(config),
        uid=owner.st_uid,
        gid=owner.st_gid,
        mode=owner.st_mode & 0o777,
        folder=dest.name,
        at=int(time.time()),
    )
    verify(store, d, meta, report)
    save("image", meta)


def verify(store, d, info, report):
    require(
        info and all(info[k] == v for k, v in binding(d).items()),
        "Копия от другой ВМ, версии или раздела",
    )
    dest = store / info["folder"]
    require(
        dest.parent == store and not dest.is_symlink() and dest.name.startswith("copy-"),
        "Недопустимый каталог",
    )
    config, archive = dest / "node.toml", dest / "trie.blocks"
    require(
        not config.is_symlink()
        and not archive.is_symlink()
        and digest(config) == info["config"]
        and digest(archive) == info["archive"],
        "Контрольная сумма копии не совпала",
    )
    config_ok(config, "testnet")
    h = hashlib.sha256()
    with archive.open("rb") as src:
        for pos, data in chunks(src, info["size"]):
            h.update(data)
            advance(report, "Проверка копии", pos + len(data), info["size"])
    require(h.hexdigest() == info["sha"], "Не совпадает SHA-256 раздела")
    return config, archive


def repair(src, target, total, report):
    count = 0
    for pos, data in chunks(src, total):
        if target.read(len(data)) != data:
            target.seek(pos)
            require(target.write(data) == len(data), "Не удалось записать блок")
            count += 1
        advance(report, "Восстановление", pos + len(data), total)
    target.flush()
    os.fsync(target.fileno())
    return count


def restore(store, d, info, report, stopped):
    config, archive = verify(store, d, info, report)
    require(not TOML.is_symlink() and TOML.resolve() == TOML, "Неверный путь конфигурации")
    stopped()
    from gui.runner import disk

    require(disk() == d, "Изменился целевой диск")
    name = device(d)
    with archive.open("rb") as src, name.open("r+b", buffering=0) as target:
        count = repair(src, target, info["size"], report)
    report(f"Изменено блоков по 4 МиБ · {count}. Сверка SHA-256 с диском")
    require(digest(name) == info["sha"], "После записи не совпал SHA-256")
    with tempfile.NamedTemporaryFile(dir=TOML.parent, delete=False) as f:
        f.write(config.read_bytes())
        os.fchown(f.fileno(), info["uid"], info["gid"])
        os.fchmod(f.fileno(), info["mode"])
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(TOML)
    require(digest(TOML) == info["config"], "Не удалось восстановить настройки")
    stopped()
    return count
