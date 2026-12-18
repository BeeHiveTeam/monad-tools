"""Offline release, failure and rollback tests. Uses ephemeral signing keys and clones."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops import updates as u, self_update as updater


class Inventory(unittest.TestCase):
    def test_versions(self):
        self.assertLess(u.version("1.2.9"), u.version("1.10.0"))
        for value in ("1.2", "1.2.3.4", "1.0.0-rc1", "1.1.01", "x", "1.0.1\n", None):
            with self.assertRaises(ValueError):
                u.version(value)

    def test_priorities(self):
        target = dict(version="1.2.0", priority="available", critical_before="1.1.0")
        for local, expected in (("1.0.0", "critical"), ("1.1.0", "available"),
                                ("1.2.0", "current"), ("1.3.0", "unknown")):
            self.assertEqual(u.compare(local, target), expected)
        target.update(priority="recommended")
        self.assertEqual(u.compare("1.1.0", target), "recommended")

    def test_integrity(self):
        manifest = u.verified((ROOT / u.MANIFEST).read_bytes())
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / "watchdog"
            checks = u.inventory(ROOT, manifest, copy)
            self.assertEqual(checks["changed"], [])
            self.assertEqual(checks["watchdog"], "absent")
            self.assertEqual(set(checks["components"].values()), {manifest["version"]})
            shutil.copy(ROOT / u.WATCHDOG, copy)
            self.assertEqual(u.inventory(ROOT, manifest, copy)["watchdog"], "match")
            copy.write_text("obsolete")
            self.assertEqual(u.inventory(ROOT, manifest, copy)["watchdog"], "different")
            copy.unlink()
            copy.symlink_to(ROOT / u.WATCHDOG)
            self.assertFalse(u.matches(copy, manifest["sha256"][u.WATCHDOG]))
        self.assertEqual(u.diagnosis(dict(integrity="verified", watchdog="different"))[0], "WARN")

    def test_reject_modified_descriptor(self):
        doc = json.loads((ROOT / u.MANIFEST).read_bytes())
        doc["release"]["summary"]["en"] += "!"
        with self.assertRaises(ValueError):
            u.verified(u.canonical(doc))
        with self.assertRaises(ValueError):
            u.verified(b"x" * (u.LIMIT + 1))

    def test_daily_cache_and_network_loss(self):
        blob = (ROOT / u.MANIFEST).read_bytes()
        with tempfile.TemporaryDirectory() as d, patch.object(u, "cache_dir", return_value=Path(d)), \
                patch.object(u, "offline", return_value=False), patch("time.time", return_value=1000) as now, \
                patch.object(u, "download", return_value=blob) as fetch:
            self.assertEqual(u.report(disabled=True)["source"], "offline")
            fetch.assert_not_called()
            self.assertEqual(u.report()["status"], "current")
            self.assertEqual(u.report()["source"], "cache")
            self.assertEqual(fetch.call_count, 1)
            now.return_value += u.DAY
            fetch.side_effect = TimeoutError()
            self.assertEqual(u.report()["status"], "unknown")
            self.assertEqual(u.report()["status"], "unknown")
            self.assertEqual(fetch.call_count, 2)
            fetch.side_effect = u.http.client.IncompleteRead(b"")
            self.assertEqual(u.report(refresh=True)["status"], "unknown")
            fetch.side_effect = None
            fetch.return_value = b"{"
            self.assertEqual(u.report(refresh=True)["status"], "unknown")
            self.assertEqual(fetch.call_count, 4)

    def test_keep_verified_critical_warning_after_network_loss(self):
        info = u.verified((ROOT / u.MANIFEST).read_bytes())
        urgent = dict(info, priority="critical", version="999999.0.1")
        with patch.object(u, "latest", return_value=(urgent, "stale", 1000)):
            self.assertEqual(u.report()["status"], "critical")
        self.assertEqual(u.diagnosis(dict(status="critical"))[0], "WARN")

    def test_unsafe_cache(self):
        with tempfile.TemporaryDirectory() as d, patch.object(u, "cache_dir", return_value=Path(d)/"link"), \
                patch.object(u, "offline", return_value=False), patch.object(u, "download") as fetch:
            (Path(d) / "link").symlink_to(d)
            self.assertEqual(u.report()["status"], "unknown")
            fetch.assert_not_called()

    def test_signer_and_redirect(self):
        with self.assertRaises(ValueError):
            u.NoRedirect().redirect_request(None)
        with patch.object(u, "KEY", "invalid"), self.assertRaises(ValueError):
            u.verified((ROOT / u.MANIFEST).read_bytes())

    def test_compatibility(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, "installed 0.17.1-1", "")):
            updater.compatible({"monad": ["0.17.1"]})
            with self.assertRaises(ValueError):
                updater.compatible({"monad": ["0.16.7"]})

    def test_conflicting_operations(self):
        shared = updater.lock()
        try:
            with self.assertRaisesRegex(ValueError, "busy"):
                updater.lock(True)
        finally:
            os.close(shared)

    def test_root_refused(self):
        with patch.object(os, "geteuid", return_value=0), self.assertRaisesRegex(ValueError, "unprivileged"):
            updater.apply("1.2.0")


def call(root, *args, success=True):
    p = subprocess.run(args, cwd=root, env=dict(
        PATH="/usr/bin:/bin", LC_ALL="C", GIT_CONFIG_GLOBAL="/dev/null",
        GIT_CONFIG_NOSYSTEM="1", MONAD_TOOLS_OFFLINE="1"), capture_output=True, text=True, timeout=30)
    if (p.returncode == 0) != success:
        raise AssertionError((p.returncode, p.stdout[:256], p.stderr[:256]))
    return p.stdout


def fixture(folder):
    """Create two signed releases and a divergent signer without using the real release key."""
    source, checkout = folder / "source", folder / "operator"
    source.mkdir()
    key = folder / "signing"
    for path in [key, folder / "other"]:
        call(folder, "ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path))
    call(source, "git", "init", "-q")
    for field, value in (("user.name", "Fixture"), ("user.email", "fixture@example.invalid"),
                         ("gpg.format", "ssh"), ("user.signingkey", str(key))):
        call(source, "git", "config", field, value)
    for name in (ROOT / "ops").glob("*.py"):
        (source / "ops").mkdir(exist_ok=True)
        shutil.copy(name, source / "ops")
    for name in ("monad-tools", ".gitignore", "release-policy.json", "VERSION", u.WATCHDOG,
                 "doctor/monad-doctor", "validator-setup/monad-validator-setup",
                 "gui/panel.py", "gui/app.js", "gui/index.html", "gui/style.css", "gui/__init__.py"):
        (source / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, source / name)
    checks = source / "ops/updates.py"
    public = " ".join(key.with_suffix(".pub").read_text().split()[:2])
    checks.write_text(checks.read_text().replace(u.KEY, public))
    for v in ("1.0.0", "1.0.1"):
        (source / "VERSION").write_text(v + "\n")
        if v == "1.0.1":
            with (source / "watchdog/monad-watchdog").open("a") as script:
                script.write("\n# fixture update\n")
        call(source, "git", "add", ".")
        call(source, sys.executable, "-IB", "ops/sign_release.py", "--key", str(key))
        call(source, "git", "add", ".")
        call(source, "git", "commit", "-qm", "release " + v)
        call(source, "git", "tag", "-s", "v" + v, "-m", "v" + v)
        if v == "1.0.0":
            call(folder, "git", "clone", "-q", str(source), str(checkout))
    call(source, "git", "bundle", "create", str(folder / "good.bundle"), "refs/tags/v1.0.1")
    call(source, "git", "tag", "-s", "-u", str(folder / "other"), "-f", "v1.0.1", "-m", "v1.0.1")
    call(source, "git", "bundle", "create", str(folder / "bad.bundle"), "refs/tags/v1.0.1")
    return checkout


@unittest.skipIf(os.geteuid() == 0, "the updater intentionally refuses root")
class Cycle(unittest.TestCase):
    def test_signed_update_and_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            root = fixture(folder)
            change = (sys.executable, "-IB", "monad-tools", "self-update")
            install = (*change, "--apply", "--confirm", "1.0.1")
            original = call(root, "git", "rev-parse", "HEAD")
            call(root, *install, success=False)
            call(root, *change, "--apply", success=False)
            good = folder / "good.bundle"
            (folder / "partial.bundle").write_bytes(good.read_bytes()[:400])
            for file in ("bad.bundle", "partial.bundle"):
                call(root, *install, "--bundle", str(folder / file), success=False)
                self.assertEqual(call(root, "git", "rev-parse", "HEAD"), original)
            args = (*install, "--bundle", str(good))
            new = root / "notes.local"
            new.write_text("local")
            call(root, *args, success=False)
            self.assertEqual(new.read_text(), "local")
            new.unlink()
            existing = root / "VERSION"
            existing.write_text("custom\n")
            call(root, *args, success=False)
            self.assertEqual(existing.read_text(), "custom\n")
            existing.write_text("1.0.0\n")
            private = root / ".env"
            private.write_text("keep\n")
            result = json.loads(call(root, *args))
            self.assertEqual(result["installed"], "1.0.1")
            call(root, *args, success=False)
            call(root, *change, "--rollback", "--confirm", "1.0.2", success=False)
            call(root, *change, "--rollback", "--confirm", "1.0.0")
            self.assertEqual(call(root, "git", "rev-parse", "HEAD"), original)
            self.assertEqual(private.read_text(), "keep\n")


if __name__ == "__main__":
    unittest.main()
