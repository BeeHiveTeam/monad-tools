"""Security controls on fixtures only. No node, real credentials, system services or RPC."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import runpy
import secrets
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops import keystore as k, observe, release, upgrade


class Keystore(unittest.TestCase):
    def test_literals(self):
        for value in ["A + B = C", "a'b", "a\\b", "++/==", "unusual$#;", "тест"]:
            source = 'PORT=4\nKEYSTORE_PASSWORD=old\nNEXT=5\n'
            text = k.insert_password(source, value).decode()
            self.assertEqual(k.env_entry(text)[1], value)
            self.assertTrue(text.startswith("PORT=4\n") and text.endswith("NEXT=5\n"))
        self.assertEqual(k.env_entry('KEYSTORE_PASSWORD="test value"')[1], "test value")
        self.assertEqual(k.env_entry("A=ignored"), (None, None))

    def test_ambiguous_values(self):
        for value in ["a\nKEYSTORE_PASSWORD=b", '"$other"', "$variable", "a b", "'unclosed", "a;"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                k.env_entry("KEYSTORE_PASSWORD=" + value)
        for bad in ("", "\n", "line\nbreak", "nul\0"):
            with self.assertRaises(ValueError):
                k.insert_password("", bad)

    def test_private_file_io(self):
        with tempfile.TemporaryDirectory() as root:
            parent = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
            self.addCleanup(os.close, parent)
            k.write_at(parent, "file", b"one", None)
            target = Path(root, "file")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(k.read_at(parent, "file", os.getuid()), b"one")
            with self.assertRaises(FileExistsError):
                k.write_at(parent, "file", b"new", None)
            self.assertEqual(target.read_bytes(), b"one")
            Path(root, "link").symlink_to(target)
            with self.assertRaises(OSError):
                k.read_at(parent, "link", os.getuid())
            target.chmod(0o644)
            with self.assertRaises(ValueError):
                k.read_at(parent, "file", os.getuid())
            target.chmod(0o600)
            os.link(target, Path(root, "duplicate"))
            with self.assertRaises(ValueError):
                k.read_at(parent, "file", os.getuid())

    def test_noninteractive_auto_no_secret_in_output(self):
        with tempfile.TemporaryDirectory() as root:
            parent = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
            self.addCleanup(os.close, parent)
            parent_dir = Path(root)
            account = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
            k.write_at(parent, ".env", b"PORT=1", None)
            captured = io.StringIO()
            import contextlib
            with patch.object(k, "directory", side_effect=lambda *_: contextlib.nullcontext(parent)), \
                    patch.object(k, "create", return_value=(b"encrypted", b"public")) as create, \
                    redirect_stdout(captured):
                k.generate(parent, parent, account, "auto")
            self.assertEqual(captured.getvalue(), "")
            self.assertEqual(create.call_count, 2)
            self.assertEqual(len(k.env_entry((parent_dir / ".env").read_text())[1]), 44)
            self.assertFalse((parent_dir / "keystore-password-backup").exists())
            self.assertEqual((parent_dir / "id-bls.encrypted").read_bytes(), b"encrypted")

    def test_descriptor_protocol(self):
        with k.memory_file() as fd, patch.object(k.subprocess, "run") as call:
            call.return_value = SimpleNamespace(returncode=0, stdout=b"")
            k.native(fd, "monad-keystore", "create")
            args = call.call_args
            self.assertEqual(args.args[0][-2:], ["--password", ""])
            self.assertEqual(args.kwargs["pass_fds"], (fd,))
            self.assertEqual(list(args.kwargs["env"]), ["PATH", "LC_ALL"])
            self.assertEqual(args.kwargs["stderr"], k.subprocess.DEVNULL)
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_native_format(self):
        # Known-answer vector for the upstream scrypt/AES-CTR container.
        doc = dict(hash="SHA256", kdf=dict(kdf_name="scrypt", params=dict(k.PARAMS,
            salt="563198eb58ea328782ae76a9127b3e58e7af73f93387d77a31d4322b45ba91be")),
            cipher=dict(cipher_function="AES_128_CTR", params=dict(iv="af29e87a9fd4699e335f718d03e30ed9")),
            ciphertext="c2755caf2c080f939f2b23ce55e6dfbf7430ac36593d778206a60f968baa7055",
            checksum="fc52d979838891dbb18fb42e116403582b20dc4c40169d5ceec99419079eb6c4")
        new = secrets.token_bytes(32)
        result = json.loads(k.wrap(doc, b"", new))
        self.assertNotEqual(result["ciphertext"], doc["ciphertext"])
        with self.assertRaises(ValueError):
            k.wrap(result, b"", new)
        with patch.object(k.secrets, "token_bytes", side_effect=[
                bytes.fromhex(doc["kdf"]["params"]["salt"]), bytes.fromhex(doc["cipher"]["params"]["iv"])]):
            self.assertEqual(json.loads(k.wrap(result, new, b"")), dict(doc, version=1))
        with self.assertRaises(ValueError):
            k.wrap(dict(result, version=3), new, b"")
        result["kdf"]["params"]["n"] = 2 ** 30
        with self.assertRaises(ValueError):
            k.wrap(result, new, b"")

    def test_installer_does_not_source_password(self):
        text = (ROOT / "validator-setup/monad-validator-setup").read_text()
        self.assertNotRegex(text, r"(?m)^\s*(?:source|\.)\s+.*(?:\.env|envfile)")
        self.assertNotIn("--password ", text)
        self.assertNotIn("keystore-password-backup", text)


class Policy(unittest.TestCase):
    def cli(self, strict=True, mode=0o600, firewall="Status: active", listener=""):
        def command(*args):
            return firewall if args[0] == "ufw" else listener
        entry = runpy.run_path(str(ROOT / "monad-tools"))
        buf = io.StringIO()
        argv = ["monad-tools", "security"] + (["--strict"] if strict else [])
        with patch.object(observe, "run", side_effect=command), \
                patch.object(observe, "read", return_value="monad_node_info 1"), \
                patch.object(observe, "open", return_value=io.BytesIO(b'network_name="testnet"\n')), \
                patch.object(observe, "os", SimpleNamespace(lstat=lambda _: SimpleNamespace(st_mode=stat.S_IFREG | mode))), \
                patch.object(sys, "argv", argv), redirect_stdout(buf):
            rc = entry["main"]()
        return rc, json.loads(buf.getvalue())

    def test_legacy(self):
        rc, data = self.cli(strict=False, mode=0o666)
        self.assertEqual(rc, 0)
        self.assertNotIn("status", data)
        self.assertFalse(data["environment_permissions"])

    def test_strict(self):
        self.assertEqual(self.cli()[0], 0)
        self.assertEqual(self.cli(mode=0o666, firewall="")[0], 1)
        for status in ["", "Status: inactive", "unavailable"]:
            self.assertEqual(self.cli(firewall=status)[0], 2)
        for line in ["unknown", "LISTEN 0 512 0.0.0.0:9143 0.0.0.0:*",
                     "LISTEN 0 512 [::]:8080 [::]:*"]:
            self.assertEqual(self.cli(listener=line)[0], 2)
        self.assertEqual(self.cli(listener="LISTEN 0 512 127.0.0.1:9143 0.0.0.0:*")[0], 0)


class Approval(unittest.TestCase):
    def test_all_five_units(self):
        expected = {"monad-bft", "monad-rpc", "monad-execution", "monad-archiver", "monad-mpt"}
        states = dict.fromkeys(expected, "0")
        with patch.object(upgrade, "BOOT") as boot, \
                patch.object(upgrade, "run", side_effect=lambda *a: states[a[2]]):
            boot.read_text.return_value = "boot-a"
            original = upgrade.generation()
            self.assertEqual(set(original["starts"]), expected)
            for unit in expected:
                states[unit] = "1"
                with patch.object(upgrade, "stopped"), patch.object(upgrade, "install") as install:
                    with self.assertRaisesRegex(ValueError, "boot or process"):
                        upgrade.rollback(None, dict(phase="pending", generation=original))
                    install.assert_not_called()
                states[unit] = "0"
            states["monad-mpt"] = ""
            with self.assertRaises(ValueError):
                upgrade.generation()

    def test_legacy_rollback(self):
        with patch.object(upgrade, "stopped"), self.assertRaisesRegex(ValueError, "legacy"):
            upgrade.rollback(None, dict(phase="pending", generation=["old"]))

    def test_release_binding(self):
        message = ("MF Announcement #23\nCreated: 2026-12-16T17:12:00Z\n"
                   "TESTNET RELEASE v0.17.1\n"
                   "3. `monad` package version: v0.17.1; `monad-service` package version: v0.1.1\n")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        pair = dict(zip(release.PACKAGES, ("0.17.1", "0.1.1")))
        self.assertEqual(release.release_fields(message, "testnet", pair, now), "23")
        for net, text in [("mainnet", message), ("testnet", message.replace("#23", "#22")),
                          ("testnet", message.replace("0.1.1", "0.1.0")), ("testnet", message * 2),
                          ("testnet", message.replace("2026-", "2027-")),
                          ("testnet", message + "Expires: 2026-12-17T00:00:00Z\n")]:
            with self.assertRaises(ValueError):
                release.release_fields(text, net, pair, now)

    def test_apply_requires_release(self):
        with self.assertRaisesRegex(ValueError, "release-dir"):
            upgrade.upgrade(SimpleNamespace(apply=True, rollback=None, release_dir=None))

    def test_bad_signature_blocks_staging(self):
        with tempfile.TemporaryDirectory() as root, patch.object(upgrade.os, "geteuid", return_value=0), \
                patch.object(upgrade, "STATE") as state, patch.object(upgrade, "stopped"), \
                patch.object(upgrade, "plan", return_value=dict(recommended={
                    "monad": "0.17.1", "monad-services": "0.1.1"}, changes=["monad"], blockers=[])), \
                patch.object(upgrade, "verify", side_effect=ValueError("signatures")), \
                patch.object(upgrade, "stage") as stage, patch.object(upgrade.os, "umask"):
            state.stat.return_value = SimpleNamespace(st_uid=0, st_mode=0o700)
            state.is_symlink.return_value = False
            state.__truediv__.return_value = Path(root) / ".lock"
            with self.assertRaisesRegex(ValueError, "signatures"):
                upgrade.upgrade(SimpleNamespace(network="testnet", confirm="testnet", apply=True,
                    rollback=None, approved="0.17.1,0.1.1", release_dir=root))
            stage.assert_not_called()


if __name__ == "__main__":
    unittest.main()
