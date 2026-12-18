"""Verify a detached MF announcement against the live primary-key registry."""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile

from .common import PACKAGES, document, require, run

REGISTRY = "https://docs.monad.xyz/node-ops/gpg-keys.json"
MF22 = "212e9b0440f430703ca6d0fa466dc8572a4e68567312d5d3e560a24ae2057507"


def active(registry):
    keys = {v["fingerprint"]: k for k, v in registry.items() if v["status"] == "active"}
    require(len(keys) >= 2 and all(re.fullmatch("[0-9A-F]{40}", k) for k in keys),
            "invalid MF signer registry")
    return keys


def signatures(status, registry):
    keys = active(registry)
    lines = [x.split() for x in status.splitlines() if x.startswith("[GNUPG:] VALIDSIG ")]
    primary = {x[-1] for x in lines}
    require(len(primary) >= 2 and primary <= keys.keys() and not re.search(
        r"\] (?:BADSIG|ERRSIG|REVKEYSIG|EXPSIG|EXPKEYSIG|KEYEXPIRED|SIGEXPIRED|NO_PUBKEY|NODATA|FAILURE)",
        status), "two distinct active MF signatures required")
    return sorted(keys[k] for k in primary)


def release_fields(text, network, expected, now):
    """Accept the numbered two-package release format. Fail closed on format changes."""
    def one(pattern):
        matches = re.findall(pattern, text, re.M)
        require(len(matches) == 1, "missing or ambiguous MF announcement field")
        return matches[0]

    number = one(r"\AMF Announcement #([1-9][0-9]*)[ \t]*$")
    created = one(r"^Created: (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)$")
    require(datetime.fromisoformat(created) <= now, "future MF announcement")
    if re.search(r"(?im)^\s*(?:expir|valid until)", text):
        expiry = one(r"^Expires: (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)$")
        require(datetime.fromisoformat(expiry) > now, "expired MF announcement")
    scope, core = one(r"^(TESTNET AND MAINNET|MAINNET AND TESTNET|TESTNET|MAINNET) RELEASE v([0-9.]+)(?: - [^\n]*)?$")
    require(network.upper() in scope.split(" AND "), "release network mismatch")
    pair = one(r"^(?:\d+\. )?\x60monad\x60 package version: v([0-9.]+); \x60monad-services?\x60 package version: v([0-9.]+)$")
    require(core == pair[0] and expected == dict(zip(PACKAGES, pair)), "release package mismatch")
    require(number != "22" or hashlib.sha256(text.encode()).hexdigest() == MF22,
            "MF-22 content mismatch")
    return number


def copy_public(source, target):
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "regular release files required")
        data = stream.read(256 * 1024 + 1)
    require(0 < len(data) <= 256 * 1024, "invalid release file size")
    target.write_bytes(data)


def verify(folder, network, expected, *, pinned=None):
    require(folder is not None, "provide --release-dir with the signed announcement and public keys")
    source = Path(folder)
    require(source.is_dir() and not source.is_symlink(), "invalid release directory")
    registry = document(REGISTRY)
    approved = active(registry)
    public = sorted(source.glob("*.pub.asc"))
    require(2 <= len(public) <= 20, "provide only the current MF public signer files")
    with tempfile.TemporaryDirectory() as root:
        home = Path(root)
        msg, sig = home / "announcement.txt", home / "announcement.sig"
        for file in (msg, sig):
            copy_public(source / file.name, file)
        gpg = ["gpg", "--batch", "--no-options", "--no-tty", "--no-auto-key-retrieve",
               "--no-autostart", "--homedir", root]
        for i, key in enumerate(public):
            path = home / f"public-{i}.asc"
            copy_public(key, path)
            listing = run(*gpg, "--with-colons", "--fingerprint", "--show-keys", str(path))
            rows = [line.split(":") for line in listing.splitlines()]
            first = next((r[9] for r in rows if r[0] == "fpr" and len(r) > 9), None)
            require(sum(r[0] == "pub" for r in rows) == 1 and first in approved
                    and not any(r[0] == "sec" for r in rows), "unrecognized primary signer")
            run(*gpg, "--import", str(path))
        status = run(*gpg, "--status-fd", "1", "--verify", str(sig), str(msg))
        signers = signatures(status, registry)
        blob = msg.read_bytes()
        digest = hashlib.sha256(blob).hexdigest()
        require(pinned is None or digest == pinned, "unexpected announcement")
        number = release_fields(blob.decode(), network, expected, datetime.now(timezone.utc))
        return dict(number=number, sha256=digest, signers=signers)
