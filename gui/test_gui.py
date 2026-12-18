"""Regression suite. No live node, root access, or block devices."""

import io
import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from gui import runner as r, panel, images, release


def disks():
    d = dict(
        name="nvme1n1",
        serial="LABTARGET1234",
        size=64 * r.GiB,
        model="QEMU NVMe Ctrl",
        type="disk",
        fstype=None,
        ro=False,
        mountpoints=[None],
        **{"log-sec": 512},
    )
    return [dict(serial="LABGUARD1234", size=r.GiB), d]


class Interrupted(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(r, "STORE", self.path))
        stack.enter_context(patch.object(r.volumes, "LAYOUT", self.path / "layout.json"))
        self.layout = {"home": "system", "db": "LABTARGET1234"}

    def test_oom_guard_is_exact(self):
        path = self.path / "set-hugepages.service.d/00-isolate.conf"
        path.parent.mkdir()
        for body in ("", "[Unit]\nConditionPathExists=/"):
            path.write_text(body)
            with self.assertRaises(ValueError):
                r.lab_memory_guard(self.path)
        path.write_text(r.LAB_MEMORY_PROFILE + "\n")
        r.lab_memory_guard(self.path)

    def test_reconcile_idempotent(self):
        r.begin("install", layout=self.layout)
        r.volumes.LAYOUT.write_text(json.dumps(self.layout))
        r.reconcile()
        r.reconcile()
        self.assertEqual(len(r.load("history")), 1)
        self.assertTrue(r.load("history")[0]["interrupted"])
        self.assertEqual(r.load("layout"), self.layout)
        self.assertIsNone(r.load("history")[0]["seconds"])

    def test_completed_record_wins_after_power_loss(self):
        r.begin("restore", sha="original")
        r.save("history", [dict(id=r.load("pending")["id"], ok=True)])
        r.reconcile()
        self.assertIsNone(r.load("pending"))
        self.assertEqual(len(r.load("history")), 1)

    def test_marker_required_and_matches(self):
        r.begin("install", layout=self.layout)
        d = dict(disks()[1], children=[dict(partuuid="current")])
        self.assertFalse(r.resumable(d, r.load("pending")))
        marker = self.path / "partition"
        marker.write_text("previous")
        self.assertFalse(r.resumable(d, r.load("pending")))
        marker.write_text("current")
        self.assertTrue(r.resumable(d, r.load("pending")))
        self.assertFalse(r.resumable(dict(d, serial="other"), r.load("pending")))

    def test_no_repartition_if_unfinished(self):
        r.begin("install", layout=self.layout)
        with patch.object(r, "execute") as execute, self.assertRaises(ValueError):
            r.setup(disks()[1], "testnet", "full", False)
        execute.assert_not_called()

    def test_reject_different_backup_and_unrelated_operation(self):
        r.begin("restore", sha="first")
        with self.assertRaises(ValueError):
            r.begin("restore", sha="second")
        with self.assertRaises(ValueError):
            r.perform({"action": "apply"})
        self.assertEqual(r.load("pending")["binding"]["sha"], "first")

    def test_no_adoption_of_wrong_layout(self):
        r.begin("install", layout=self.layout)
        r.volumes.LAYOUT.write_text(json.dumps(dict(self.layout, db="other")))
        with self.assertRaises(ValueError):
            r.reconcile()
        self.assertIsNone(r.load("layout"))


class Guard(unittest.TestCase):
    def setUp(self):
        # A running lab may have a private journal. Tests must never read it.
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(r, "STORE", Path(folder)))

    def test_select_by_serial(self):
        self.assertEqual(r.select(disks(), "1234")["name"], "nvme1n1")

    def test_no_guard_or_duplicate(self):
        ds = disks()
        for choices in (ds[1:], ds[:1], ds + ds):
            with self.assertRaises(ValueError):
                r.select(choices, "1234")

    def test_unsafe_device(self):
        for k, v in dict(
            type="part",
            model="physical",
            fstype="ext4",
            mountpoints=["/"],
            ro=True,
            name="vda",
            size=500,
            serial="LABGUARD1234",
        ).items():
            ds = disks()
            ds[1][k] = v
            with self.subTest(k=k), self.assertRaises(ValueError):
                r.select(ds, "1234")

    def test_existing_mount(self):
        ds = disks()
        ds[1]["children"] = [dict(type="part", mountpoints=["/data"])]
        with self.assertRaises(ValueError):
            r.select(ds, "1234")

    def test_kvm_required(self):
        with patch.object(r, "run", return_value="none"), self.assertRaises(ValueError):
            r.check_lab()

    def test_wrong_confirmation(self):
        with patch.object(r, "disk", return_value=disks()[1]), patch.object(r, "stopped"):
            for action in ["install", "apply", "rollback", "backup", "restore"]:
                for params in (
                    {"confirm": ""},
                    {"confirm": "INSTALL LABGUARD1234"},
                    {"confirm": action.upper() + " LABTARGET1234", "role": "validator"},
                    {"confirm": action.upper() + " LABTARGET1234", "net": "mainnet"},
                ):
                    with self.assertRaises(ValueError):
                        r.perform(dict(action=action, **params))

    def test_unexpected_parameters(self):
        for req in (
            {"action": "reset"},
            {"action": "install", "disk": "other"},
            {"action": "plan", "net": "foo"},
        ):
            with self.assertRaises(ValueError):
                r.perform(req)

    def test_running_service(self):
        with patch.object(r, "disk", return_value=disks()[1]), patch.object(
            r, "stopped", side_effect=ValueError
        ):
            with self.assertRaises(ValueError):
                r.perform({"action": "apply", "confirm": "APPLY LABTARGET1234"})

    def test_resume_never_requests_partitioning(self):
        disk = disks()[1]
        disk["children"] = [{"name": "nvme1n1p1"}]
        prior = {"net": "testnet", "role": "full", "at": r.time.time(), "serial": disk["serial"]}

        def records(name, *args):
            return [{"action": "install", "ok": False}] if name == "history" else prior

        with patch.object(r, "resumable", return_value=True), patch.object(
            r, "begin"
        ), patch.object(r, "load", side_effect=records), patch.object(
            r, "validate"
        ) as verify, patch.object(
            r, "execute"
        ) as execute, patch.object(
            r, "versions", return_value=r.BASE
        ), patch.object(
            r, "progress"
        ):
            r.setup(disk, "testnet", "full", False)
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(execute.call_count, 1)
            flags = execute.call_args.args
            self.assertIn("--triedb-dev=nvme1n1", flags)
            self.assertFalse(
                any("wipe" in flag or "partition" in flag or "format" in flag for flag in flags)
            )

    def test_completed_setup_refuses_replay(self):
        d = disks()[1]
        d["children"] = [{"name": "nvme1n1p1"}]
        with patch.object(
            r, "load", return_value=[{"action": "install", "ok": True}]
        ), patch.object(r, "execute") as execute:
            with self.assertRaises(ValueError):
                r.setup(d, "testnet", "full", False)
            execute.assert_not_called()

    def test_dry_run_separate_doctor_sections(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            r, "CONFIG_FILE", Path(folder) / "config"
        ), patch.object(r, "load", return_value=None), patch.object(
            r, "snapshot", return_value={"installed": {}}
        ), patch.object(
            r, "save"
        ), patch.object(
            r, "progress"
        ), patch.object(
            r, "execute", return_value=json.dumps({"checks": [{"status": "PASS", "name": "x"}]})
        ) as execute, patch.object(
            r.Path, "exists", return_value=False
        ):
            r.setup(disks()[1], "testnet", "full", True)
            self.assertEqual([c.args[4] for c in execute.call_args_list[:2]], ["hardware", "os"])
            self.assertIn("--dry-run", execute.call_args.args)

    def test_signature_expired(self):
        sig = "[GNUPG:] EXPKEYSIG A\n"
        with self.assertRaises(ValueError):
            release.signatures(sig, {})

    def test_signers(self):
        keys = {k: dict(fingerprint=k * 40, status="active") for k in "AB"}
        a, b, c = ["[GNUPG:] VALIDSIG subkey 1 2 " + k * 40 + "\n" for k in "ABC"]
        self.assertEqual(release.signatures(a + b, keys), ["A", "B"])
        for signed in (a, a + a, a + c, a + b + c, a + b + "[GNUPG:] REVKEYSIG B"):
            with self.assertRaises(ValueError):
                release.signatures(signed, keys)
        keys["B"]["status"] = "rotated"
        with self.assertRaises(ValueError):
            release.signatures(a + b, keys)


class UpgradePreparation(unittest.TestCase):
    def test_gui_reuses_verified_run(self):
        def noop(*args):
            pass

        for ready in (True, False):
            commands = []
            def execute(*args):
                commands.append(args)
                if "--prepare" in args:
                    return json.dumps(dict(ready_to_stop=ready, run_id="run-lab"))
                return json.dumps(dict(phase="pending", run_id="run-lab"))

            with patch.object(release, "versions", side_effect=[release.BASE, release.RELEASE]), \
                 patch.object(release, "release", return_value=dict(changes=["monad"], blockers=[])), \
                 patch.object(release, "stopped"), patch.object(release, "config_ok"):
                args = ("apply", execute, noop, noop, noop, noop)
                if ready:
                    release.transact(*args)
                    self.assertEqual(len(commands), 2)
                    self.assertIn("--apply", commands[1])
                    self.assertEqual(commands[1][-2:], ("--prepared", "run-lab"))
                else:
                    with self.assertRaises(ValueError):
                        release.transact(*args)
                    self.assertEqual(len(commands), 1)
                self.assertIn("--prepare", commands[0])
                for command in commands:
                    self.assertIn("--release-dir", command)
                    self.assertIn("--approved", command)


class Drives(unittest.TestCase):
    def setUp(self):
        self.a = disks()[1]
        self.b = dict(self.a, name="nvme3n1", serial="LABDATAB1234")
        self.both = [self.a, self.b]
        self.tag = "1234"

    def test_terminal_choices(self):
        with patch.object(r.volumes, "unused", return_value=True):
            for replies, home, db in [
                ("1\n2\n", self.b, self.a),
                ("2\n2\n", self.a, self.b),
                ("1\n1\n", None, self.a),
            ]:
                prompt = io.StringIO()
                pair = r.volumes.pick(self.both, io.StringIO(replies), prompt)
                self.assertEqual(pair, (home["serial"] if home else "system", db["serial"]))
                self.assertNotIn(db["serial"], prompt.getvalue().split("Node files")[-1])

    def test_terminal_no_defaults(self):
        with patch.object(r.volumes, "unused", return_value=True):
            for replies in ["", "1\n", "0\n", "1\n3\n", "help\n"]:
                with self.assertRaises(ValueError):
                    r.volumes.pick(self.both, io.StringIO(replies), io.StringIO())

    def test_incompatible_sector(self):
        self.b["log-sec"] = "4096"
        with patch.object(r.volumes, "unused", return_value=True):
            with self.assertRaises(ValueError):
                r.volumes.resolve(self.both, "system", self.b["serial"])
            self.assertEqual(
                r.volumes.pick(self.both, io.StringIO("1\n2\n"), io.StringIO()),
                (self.b["serial"], self.a["serial"]),
            )

    def test_gui_cli_roles(self):
        with patch.object(r.volumes, "unused", return_value=True):
            gui = r.volumes.choose(self.both, self.tag, self.a["serial"], self.b["serial"])
            cli, name = r.volumes.resolve(self.both, self.a["serial"], self.b["serial"])
            self.assertEqual(gui, cli)
            self.assertEqual(name, self.b["name"])
            self.assertEqual(
                r.volumes.resolve(self.both, "system", self.a["serial"])[0]["home"], "system"
            )

    def test_serial_tracks_changed_kernel_name(self):
        with patch.object(r.volumes, "unused", return_value=True):
            a = self.a["serial"]
            b = self.b["serial"]
            original, _ = r.volumes.resolve(self.both, a, b)
            self.b["name"], self.a["name"] = self.a["name"], self.b["name"]
            checked, dev = r.volumes.resolve(self.both, a, b)
            self.assertEqual(original, checked)
            self.assertEqual(dev, "nvme1n1")

    def test_duplicate_and_unknown(self):
        with patch.object(r.volumes, "unused", return_value=True):
            for ds, home, db in [
                (self.both, "system", "/dev/vda"),
                (self.both, self.a["serial"], self.a["serial"]),
                (self.both + [self.a], "system", self.a["serial"]),
                (self.both, "", self.a["serial"]),
            ]:
                with self.assertRaises(ValueError):
                    r.volumes.resolve(ds, home, db)

    def test_existing_filesystem_and_mounts(self):
        for change in (
            dict(children=[dict(type="part")]),
            dict(fstype="crypto_LUKS"),
            dict(mountpoints=["/"]),
            dict(mountpoints=["[SWAP]"]),
        ):
            self.assertFalse(r.volumes.unused(dict(self.a, **change)))

    def test_holders_rejected(self):
        with patch.object(Path, "iterdir", return_value=iter(["md127"])):
            self.assertFalse(r.volumes.unused(self.a))

    def test_signature_rejected(self):
        with patch.object(Path, "iterdir", return_value=iter([])), patch.object(
            r.volumes, "run", return_value='{"signatures":[{"type":"gpt"}]}'
        ):
            self.assertFalse(r.volumes.unused(self.a))

    def test_serial_confirmation(self):
        with self.assertRaises(ValueError):
            r.volumes.cli(["prepare", "FOO", "BAR", "BAR,FOO"])

    def test_mismatch_prevents_execution(self):
        with patch.object(r, "disk", return_value=self.a), patch.object(r, "stopped"), patch.object(
            r, "load", side_effect=lambda key: {"home": "X", "db": "Y"} if key == "layout" else None
        ), patch.object(r, "setup") as install:
            with self.assertRaises(ValueError):
                r.perform(dict(action="install", home="Y", db="X", confirm="INSTALL Y X"))
            install.assert_not_called()

    def test_mounted_home_uuid_must_match(self):
        with patch.object(
            r.volumes, "inventory", return_value=[dict(self.a, children=[{"uuid": "unexpected"}])]
        ):
            with self.assertRaises(ValueError):
                r.volumes.assert_home({"home": self.a["serial"], "uuid": "original"})

    def test_tag_isolation(self):
        self.assertFalse(r.volumes.allowed(self.a, "2222"))
        self.assertFalse(r.volumes.allowed(dict(self.a, serial="OTHER"), self.tag))
        self.assertFalse(r.volumes.allowed(dict(self.a, name="vda"), None))


class Reports(unittest.TestCase):
    def test_gap_or_counter_reset_does_not_become_zero(self):
        from gui import snapshot

        rows = [(t, t * 2) for t in range(0, 3601, 30)]
        self.assertEqual(snapshot.diff(rows, 3600), 7200)
        self.assertIsNone(snapshot.diff(rows[:50] + rows[53:], 3600))
        self.assertIsNone(snapshot.diff(rows[:-1] + [(3600, 1)], 3600))

    def test_export_never_overwrites_existing_file(self):
        from gui import snapshot

        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "example.json"
            snapshot.build({"name": "first"}, dest)
            with self.assertRaises(FileExistsError):
                snapshot.build({"name": "replacement"}, dest)
            self.assertEqual(json.loads(dest.read_text())["name"], "first")


class Image(unittest.TestCase):
    def setUp(self):
        self.tmp = ExitStack()
        self.addCleanup(self.tmp.close)
        self.tmp.enter_context(patch.object(images, "CHUNK", 64))
        self.tmp.enter_context(patch.object(images, "FLOOR", 0))
        self.src = b"header".ljust(64, b"\0") + bytes(64) + b"tail"
        self.out = self.tmp.enter_context(tempfile.NamedTemporaryFile())
        self.nop = lambda *a: None
        self.sha = images.pack(io.BytesIO(self.src), self.out, len(self.src), self.nop)
        self.out.seek(0)
        self.raw = self.out.read()

    def test_full_and_partial(self):
        self.assertEqual(
            b"".join(b for _, b in images.chunks(io.BytesIO(self.raw), len(self.src))), self.src
        )

    def test_restore_changes_only_different_blocks(self):
        with tempfile.TemporaryFile() as dest:
            dest.write(self.src[:64] + b"x" * 64 + self.src[128:])
            for expected in [1, 0]:
                dest.seek(0)
                self.assertEqual(
                    images.repair(io.BytesIO(self.raw), dest, len(self.src), self.nop), expected
                )
                dest.seek(0)
                self.assertEqual(dest.read(), self.src)

    def test_unsealed(self):
        for data in (self.raw[:-1], self.raw + b"x", b"\xff" * 8, b"", self.raw[:3]):
            with self.assertRaises((ValueError, images.zlib.error)):
                list(images.chunks(io.BytesIO(data), len(self.src)))

    def test_source_size(self):
        for expected in (1, len(self.src) + 1):
            with self.assertRaises(ValueError):
                images.pack(io.BytesIO(self.src), self.out, expected, self.nop)

    def test_wrong_binding(self):
        with patch.object(images, "binding", return_value=dict(uuid="other")), self.assertRaises(
            ValueError
        ):
            images.verify(None, None, dict(uuid="old"), self.nop)

    def test_damaged_archive_rejected_before_write(self):
        with tempfile.TemporaryDirectory() as root, patch.object(
            images, "binding", return_value=dict(uuid="id")
        ):
            dest = Path(root) / "copy-x"
            dest.mkdir()
            config = dest / "node.toml"
            config.write_text('network_name = "testnet"\n')
            (dest / "trie.blocks").write_bytes(self.raw)
            meta = dict(uuid="id", folder=dest.name, config=images.digest(config), archive="a" * 64)
            with self.assertRaises(ValueError):
                images.restore(
                    Path(root), None, meta, self.nop, lambda: self.fail("write attempted")
                )


class DashboardBoundary(unittest.TestCase):
    def test_refuses_nonlocal_bind_before_opening_a_port(self):
        with patch.object(panel.ThreadingHTTPServer, "server_bind") as bind:
            for addr in ("", "localhost", "0.0.0.0", "192.0.2.7", "::", "::1"):
                with self.subTest(addr=addr), self.assertRaises(ValueError):
                    panel.LocalPanelServer((addr, 0), panel.Handler)
            bind.assert_not_called()

    def test_actual_socket_is_checked_before_listen(self):
        with panel.LocalPanelServer(("127.0.0.1", 0), panel.Handler, False) as srv:
            srv.server_port = 54444
            with patch.object(srv, "socket") as sock:
                for addr in [("0.0.0.0", 54444), ("127.0.0.1", 54445)]:
                    sock.getsockname.return_value = addr
                    with self.assertRaises(ValueError):
                        srv.server_activate()
                sock.listen.assert_not_called()

    def test_loopback_client_and_destination_required(self):
        with panel.LocalPanelServer(("127.0.0.1", 0), panel.Handler) as srv:
            addr = ("127.0.0.1", srv.server_port)
            self.assertTrue(srv.verify_request(srv.socket, addr))
            self.assertFalse(srv.verify_request(srv.socket, ("192.0.2.9", 49222)))
            with patch.object(srv, "socket") as client:
                client.getsockname.return_value = ("192.0.2.7", srv.server_port)
                self.assertFalse(srv.verify_request(client, addr))

    def test_check_classifies_local_socket_table(self):
        ok = "LISTEN 0 5 127.0.0.1:43127 0.0.0.0:*"
        for output, code in [
            (ok, 0), ("", 2), ("unreadable", 2), (ok.replace("43127", "43128"), 2),
            (ok.replace("127.0.0.1", "0.0.0.0"), 1),
            (ok.replace("127.0.0.1", "192.0.2.9"), 1),
            (ok + "\nLISTEN 0 5 [::]:43127 [::]:*", 1),
        ]:
            with self.subTest(output=output), patch.object(panel.subprocess, "run") as run, \
                    patch("builtins.print") as msg:
                run.return_value.stdout = output
                self.assertEqual(panel.serve(["--check", "43127"]), code)
                self.assertEqual(run.call_args.args[0][-1], ":43127")
                self.assertNotIn("192.0.2.9", str(msg.call_args))

    def test_check_does_not_succeed_without_ss(self):
        with patch.object(panel.subprocess, "run", side_effect=FileNotFoundError), patch("builtins.print"):
            self.assertEqual(panel.check_listener(43127), 2)

    def test_invalid_check_arguments_do_not_start_a_listener(self):
        with patch.object(panel, "LocalPanelServer") as srv, patch("sys.stderr", io.StringIO()):
            for args in (["--check", "0"], ["--check", "65536"], ["bad", "--check", "5000"]):
                with self.assertRaises(SystemExit):
                    panel.serve(args)
            srv.assert_not_called()


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = panel.LocalPanelServer(("127.0.0.1", 0), panel.Handler)
        cls.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, path="/api", method="GET", body=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        conn.request(method, path, body, headers)
        resp = conn.getresponse()
        status = resp.status
        resp.read()
        conn.close()
        return status

    def test_tokens_are_not_shared_between_listeners(self):
        with panel.LocalPanelServer(("127.0.0.1", 0), panel.Handler) as other:
            self.assertEqual(self.request(Authorization="Bearer " + other.token), 403)

    def test_reject_proxy_indicators_before_api_or_assets(self):
        auth = {"Authorization": "Bearer " + self.server.token}
        for h in ("Forwarded", "x-Forwarded-For", "X-Forwarded-Proto", "X-Real-IP", "Via", "CF-Connecting-IP"):
            with self.subTest(header=h):
                self.assertEqual(self.request("/", **{h: "test"}), 403)
                self.assertEqual(self.request(**auth, **{h: "test"}), 403)

    def test_fetch_metadata_and_origin(self):
        auth = {"Authorization": "Bearer " + self.server.token}
        self.assertEqual(self.request("/", **{"Sec-Fetch-Site": "none"}), 200)
        self.assertEqual(self.request(**auth, **{"Sec-Fetch-Site": "same-origin"}), 200)
        self.assertEqual(self.request(**auth, **{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.request(Origin="null", **auth), 403)
        self.assertEqual(self.request(Origin="https://example.org", **auth), 403)
        self.assertEqual(self.request(Host=f"localhost:{self.port}", **auth), 403)
        self.assertEqual(self.request(Host="127.0.0.1:1", **auth), 403)

    def test_duplicate_headers_are_rejected(self):
        for name, value in (("Host", f"127.0.0.1:{self.port}"),
                            ("Authorization", "Bearer " + self.server.token)):
            conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
            try:
                conn.putrequest("GET", "/api")
                conn.putheader("Authorization", "Bearer " + self.server.token)
                conn.putheader(name, value)
                conn.endheaders()
                self.assertEqual(conn.getresponse().status, 403)
            finally:
                conn.close()

    def test_lab_posts_still_require_local_headers(self):
        headers = {
            "Authorization": "Bearer " + self.server.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }
        with patch.object(self.server, "transport", "mock"), patch.object(panel, "job") as job:
            for bad in ({"Forwarded": "test"}, {"X-Forwarded-Port": "80"},
                        {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://example.org"}):
                self.assertEqual(self.request(method="POST", body="{}", **{**headers, **bad}), 403)
            job.assert_not_called()

    def test_authorized_lab_request(self):
        headers = {
            "Authorization": "Bearer " + self.server.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }
        started = threading.Event()
        with patch.object(self.server, "transport", "mock"), patch.dict(panel.status, busy=False), \
                patch.object(panel, "job", side_effect=lambda *_: started.set()) as job:
            self.assertEqual(self.request(method="POST", body='{"action":"inspect"}', **headers), 202)
            self.assertTrue(started.wait(2))
            job.assert_called_once_with({"action": "inspect"}, "mock")

    def test_token(self):
        self.assertEqual(self.request(), 403)
        self.assertEqual(self.request(Authorization="Bearer " + self.server.token), 200)

    def test_origin_and_host(self):
        auth = dict(Authorization="Bearer " + self.server.token)
        self.assertEqual(self.request("/", Host="example.com"), 403)
        self.assertEqual(
            self.request(method="POST", body="{}", Origin="https://example.org", **auth), 403
        )
        self.assertEqual(self.request("/../runner.py", **auth), 403)

    def test_readonly_mode_rejects_valid_posts(self):
        headers = {
            "Authorization": "Bearer " + self.server.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }
        with patch.object(self.server, "transport", None, create=True), patch.object(
            panel, "job"
        ) as job:
            for action in ("inspect", "plan", "install", "restore"):
                self.assertEqual(
                    self.request(method="POST", body=json.dumps({"action": action}), **headers), 403
                )
            job.assert_not_called()

    def test_panel_accepts_each_guest_operation(self):
        plan = dict(action="plan", net="testnet", role="full", home="system", db="LABTARGET1234")
        requests = [
            plan,
            dict(plan, role="validator", net="mainnet"),
            dict(plan, action="install", confirm="INSTALL system LABTARGET1234"),
            dict(plan, action="install", home="LABDATAA1234", confirm="INSTALL LABDATAA1234 LABTARGET1234"),
            *[dict(action=a) for a in ("inspect", "check", "verify", "diagnose")],
            *[dict(action=a, confirm=a.upper() + " LABDATAB1234")
              for a in ("apply", "rollback", "backup", "restore")],
        ]
        self.assertEqual({req["action"] for req in requests}, r.ACTIONS)
        for req in requests:
            with self.subTest(req=req):
                self.assertEqual(json.loads(json.dumps(req), object_pairs_hook=panel.parse_request), req)

    def test_invalid_request_never_starts_transport(self):
        headers = {
            "Authorization": "Bearer " + self.server.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }
        install = dict(action="install", net="testnet", role="full", home="system",
                       db="LABTARGET1234", confirm="INSTALL system LABTARGET1234")
        invalid = [
            {}, {"action": "unknown"}, {"action": "inspect", "extra": "field"},
            {"action": "restore"}, {"action": "apply", "confirm": "RESTORE LABTARGET1234"},
            {"action": "plan"}, {"action": "install"}, dict(install, role="validator"),
            dict(install, net="mainnet"), dict(install, confirm="INSTALL system LABTARGET0123"),
            dict(install, home="LABTARGET1234", confirm="INSTALL LABTARGET1234 LABTARGET1234"),
            dict(install, home="LABDATAA5678", confirm="INSTALL LABDATAA5678 LABTARGET1234"),
            dict(install, db="LABGUARD1234", confirm="INSTALL system LABGUARD1234"),
        ]
        with patch.object(self.server, "transport", "mock"), patch.dict(panel.status, busy=False), \
                patch.object(panel, "job") as job:
            bodies = [json.dumps(item) for item in invalid] + ['{"action":"plan","action":"inspect"}']
            for body in bodies:
                with self.subTest(body=body):
                    self.assertEqual(self.request(method="POST", body=body, **headers), 400)
            job.assert_not_called()
            self.assertFalse(panel.status["busy"])

    def test_body_and_lock(self):
        head = {
            "Authorization": "Bearer " + self.server.token,
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/json",
        }
        with patch.object(self.server, "transport", "mock"), patch.dict(panel.status, busy=True):
            for body in ["x" * 1024, "[]", "broken", '{"action":5}']:
                self.assertEqual(self.request(method="POST", body=body, **head), 400)
            self.assertEqual(self.request(method="POST", body='{"action":"inspect"}', **head), 409)


if __name__ == "__main__":
    unittest.main()
