"""Monad 0.17 keystore bridge. Never evaluate .env or put a password in argv.

The native programs only accept --password. Use a disposable, descriptor-only
container with an empty passphrase for IPC. Persistent files use Monad's
scrypt/AES-CTR/SHA256 format, the operator password and fresh salt and IV.
"""
import base64
import contextlib
import fcntl
import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import pwd
import re
import resource
import secrets
import stat
import subprocess
import sys
import unicodedata
import warnings

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

HOME = Path("/home/monad")
CONFIG = HOME / "monad-bft/config"
BACKUP = Path("/var/backups/monad-tools")
KEYS = ("secp", "bls")
PARAMS = {"n": 262144, "r": 8, "p": 1, "key_len": 32}
TOOLS = Path("/usr/local/bin")
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8"}


def check(ok):
    if not ok:
        raise ValueError("Invalid input or unsafe keystore state")


def password_bytes(value):
    # Same normalization as monad-keystore. Reject control characters on input.
    check(value and len(value) <= 4096 and not any(unicodedata.category(c) == "Cc" for c in value))
    return unicodedata.normalize("NFKD", value).encode()


def env_entry(text):
    """Accept one literal, including the previous installer's escaped apostrophes."""
    rows = text.splitlines(keepends=True)
    found = []
    for i, row in enumerate(rows):
        if not re.match(r"^\s*(?:export\s+)?KEYSTORE_PASSWORD\b", row):
            continue
        match = re.fullmatch(r"KEYSTORE_PASSWORD=(.*)", row.rstrip("\r\n"))
        check(match and not found)
        value = match[1]
        if value.startswith("'"):
            check(re.fullmatch(r"'[^']*'(?:\\''[^']*')*", value))
            value = value[1:-1].replace("'\\''", "'")
        elif value.startswith('"'):
            check(re.fullmatch(r'"[^"\\$`]*"', value))
            value = value[1:-1]
        else:
            check(re.fullmatch(r"[a-zA-Z0-9._+:/=@%-]*", value))
        found.append((i, value))
    return found[0] if found else (None, None)


def insert_password(text, password):
    password_bytes(password)
    index, _ = env_entry(text)
    rows = text.splitlines(keepends=True)
    row = "KEYSTORE_PASSWORD='" + password.replace("'", "'\\''") + "'\n"
    if index is None:
        result = text + ("\n" if text and not text.endswith("\n") else "") + row
    else:
        rows[index] = row
        result = "".join(rows)
    check(env_entry(result)[1] == password)
    return result.encode()


def wrap(document, old, new):
    """Re-encrypt a supported container, never return the secret in the clear."""
    check(document.get("version", 1) in (1, 2))
    check(set(document) - {"version"} == {"hash", "kdf", "cipher", "ciphertext", "checksum"})
    check(document["hash"] == "SHA256" and document["cipher"]["cipher_function"] == "AES_128_CTR")
    check(document["kdf"]["kdf_name"] == "scrypt")
    params = document["kdf"]["params"]
    check(params == dict(PARAMS, salt=params["salt"]))
    salt = bytes.fromhex(params["salt"])
    iv = bytes.fromhex(document["cipher"]["params"]["iv"])
    data = bytes.fromhex(document["ciphertext"])
    check(len(salt) == 32 and len(iv) == 16 and len(data) == 32)

    def derive(password, salt):
        return hashlib.scrypt(password, salt=salt, n=PARAMS["n"], r=8, p=1,
                              dklen=32, maxmem=384 * 1024**2)

    key = derive(old, salt)
    check(hmac.compare_digest(hashlib.sha256(key[16:] + data).hexdigest(), document["checksum"]))
    salt2, iv2 = secrets.token_bytes(32), secrets.token_bytes(16)
    other = derive(new, salt2)
    decrypt = Cipher(algorithms.AES(key[:16]), modes.CTR(iv)).decryptor()
    encrypt = Cipher(algorithms.AES(other[:16]), modes.CTR(iv2)).encryptor()
    ciphertext = encrypt.update(decrypt.update(data) + decrypt.finalize()) + encrypt.finalize()
    return json.dumps({
        "version": document.get("version", 1),
        "hash": "SHA256",
        "kdf": {"kdf_name": "scrypt", "params": dict(PARAMS, salt=salt2.hex())},
        "cipher": {"cipher_function": "AES_128_CTR", "params": {"iv": iv2.hex()}},
        "ciphertext": ciphertext.hex(),
        "checksum": hashlib.sha256(other[16:] + ciphertext).hexdigest(),
    }).encode()


@contextlib.contextmanager
def memory_file():
    fd = os.memfd_create("key-transport", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        os.fchmod(fd, 0o600)
        yield fd
    finally:
        os.close(fd)


def native(fd, name, *args):
    cmd = [str(TOOLS / name), *args, "--keystore-path", f"/proc/self/fd/{fd}", "--password", ""]
    result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=ENV, pass_fds=(fd,), timeout=60)
    check(result.returncode == 0)
    return result.stdout


def create(kind, password):
    check(kind in KEYS)
    with memory_file() as fd:
        output = native(fd, "monad-keystore", "create", "--key-type", kind)
        public = re.findall(rb"(?im)^(?:secp|bls) public key: [a-z0-9()_., -]+$", output)
        check(len(public) == 1)
        doc = json.loads(os.pread(fd, 16384, 0))
        return wrap(doc, b"", password_bytes(password)), public[0] + b"\n"


def sign(data, password, args):
    check(len(args) % 2 == 0)
    for flag, value in zip(args[::2], args[1::2]):
        check(flag in {"--ip", "--address", "--tcp-port", "--udp-port", "--direct-udp-port",
                       "--authenticated-udp-port", "--self-record-seq-num"})
        check(re.fullmatch(r"[0-9.:]+", value))
    with memory_file() as fd:
        transient = wrap(json.loads(data), password_bytes(password), b"")
        check(os.write(fd, transient) == len(transient))
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
        output = native(fd, "monad-sign-name-record", *args)
        match = re.search(rb'(?m)^\s*self_name_record_sig\s*=\s*"([a-fA-F0-9]{60,256})"\s*$', output)
        check(match)
        return match[1].decode("ascii")


@contextlib.contextmanager
def directory(path, owner):
    """Walk from / without following links. Pin parent directories for all writes."""
    check(path.is_absolute() and ".." not in path.parts)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            s = os.fstat(fd)
            check(s.st_uid in (0, owner) and not s.st_mode & 0o022)
        yield fd
    finally:
        os.close(fd)


def read_at(parent, name, uid, private=True):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(fd)
        check(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid in (0, uid))
        check(not s.st_mode & (0o077 if private else 0o022))
        data = f.read(65537)
        check(0 < len(data) <= 65536)
        return data


def write_at(parent, name, data, account, replace=False):
    tmp = ".private-" + secrets.token_hex(16)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600, dir_fd=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if replace:
                os.replace(tmp, name, src_dir_fd=parent, dst_dir_fd=parent)
            else:
                os.link(tmp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            # Never follow a pathname for privileged ownership changes.
            if account:
                os.fchown(f.fileno(), account.pw_uid, account.pw_gid)
            os.fsync(f.fileno())
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp, dir_fd=parent)
    os.fsync(parent)


def generate(home, config, account, mode):
    original = read_at(home, ".env", account.pw_uid, private=False)
    env = original.decode()
    env_entry(env)
    with directory(BACKUP.parent, 0) as parent:
        with contextlib.suppress(FileExistsError):
            os.mkdir(BACKUP.name, 0o700, dir_fd=parent)
    with directory(BACKUP, 0) as backup:
        check(not os.fstat(backup).st_mode & 0o077)
        names = ["id-" + kind for kind in KEYS]
        check(not set(names).intersection(os.listdir(config)))
        check(not {n + ".encrypted" for n in names}.intersection(os.listdir(backup)))
        if mode == "auto":
            password = base64.b64encode(secrets.token_bytes(32)).decode()
        else:
            check(mode == "prompt")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                password = getpass.getpass("Keystore password: ")
                check(password == getpass.getpass("Confirm keystore password: "))
        updated = insert_password(env, password)
        materials = [create(k, password) for k in KEYS]
        check(read_at(home, ".env", account.pw_uid, private=False) == original)
        # Persist the password before publishing either key. Never replace a key.
        write_at(home, ".env", updated, account, replace=True)
        for name, (data, _) in zip(names, materials):
            write_at(backup, name + ".encrypted", data, None)
        for name, (data, _) in zip(names, materials):
            write_at(config, name, data, account)
        write_at(home, "pubkey-secp-bls", b"".join(row for _, row in materials), account, replace=True)


def main():
    check(os.geteuid() == 0)
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    account = pwd.getpwnam("monad")
    uid = account.pw_uid
    with directory(HOME, uid) as home, directory(CONFIG, uid) as config:
        if sys.argv[1] == "sign":
            _, password = env_entry(read_at(home, ".env", uid).decode())
            print(sign(read_at(config, "id-secp", uid), password, sys.argv[2:]))
        elif sys.argv[1] == "protect":
            for kind in KEYS:
                fd = os.open("id-" + kind, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=config)
                try:
                    s = os.fstat(fd)
                    check(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid in (0, uid))
                    os.fchmod(fd, 0o600)
                    os.fchown(fd, uid, account.pw_gid)
                finally:
                    os.close(fd)
        else:
            check(sys.argv[1] == "generate" and len(sys.argv) == 3)
            generate(home, config, account, sys.argv[2])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Keystore operation refused. Check permissions, file format, password and installed versions.")
