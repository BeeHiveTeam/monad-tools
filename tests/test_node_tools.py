"""Offline operator-tool regressions. All services, signers and RPCs are test doubles."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZERO = "0x" + "0" * 40
SENDER = "0x" + "1" * 40


def run(argv, env=None, stdin="", cwd=None):
    return subprocess.run(argv, cwd=cwd, env={**os.environ, **(env or {})}, input=stdin,
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)


class Doctor(unittest.TestCase):
    def check(self, commands, env=None, no_triedb=False):
        source = (ROOT / "doctor/monad-doctor").read_text()
        if no_triedb:
            source = source.replace("/dev/triedb", "/dev/null/missing-triedb")
        self.assertTrue(source.endswith("\nmain\n"))
        return run(["bash"], env, source.removesuffix("\nmain\n") + "\n" + commands).stdout

    def test_disk_roles_include_whole_devices(self):
        result = self.check("""
findmnt() { echo /dev/vda1; }
lsblk() {
  case "$*" in
    *NAME,TYPE*) printf 'nvme%s disk\\n' 0n1 1n1 2n1 3n1 4n1 5n1 ;;
    *NAME,MOUNTPOINT*) case "$*" in
       *nvme0n1) echo 'nvme0n1 /' ;;
       *nvme1n1) echo 'nvme1n1' ;;
       *nvme2n1) echo 'nvme2n1'; echo 'nvme2n1p1 /home/monad' ;;
       *nvme3n1) echo 'nvme3n1'; echo 'nvme3n1p1' ;;
       *nvme4n1) echo 'nvme4n1' ;;
       *nvme5n1) echo 'nvme5n1' ;;
    esac ;;
    *) echo 64G ;;
  esac
}
wipefs() { case "$*" in *nvme4n1) echo xfs ;; *nvme5n1) return 1 ;; esac; }
disk_topology
""", no_triedb=True)
        self.assertEqual([line.split("\t")[2] for line in result.splitlines()],
                         ["os-single", "unused", "node-home", "other", "other", "other"])

    def test_iptables_not_readable(self):
        result = self.check("""
iptables() { return 4; }
emit() { echo "$*"; }
check_iptables_udp_filter
""")
        self.assertIn("iptables.udp-filter SKIP", result)
        self.assertNotIn("WARN", result)

    def test_rpc_network_fallback_for_release_only(self):
        for chain, expected in [("0x279f", "testnet"), ("0x8f", "mainnet"), ("0x1", "unknown")]:
            result = self.check("""
detect_network() { echo ""; }
curl() {
    if [[ $* == *eth_chainId* ]]; then
        printf '{"id":1,"result":"%s"}' "$CHAIN"
    else
        echo '{}'
    fi
}
network_target
echo "network=${NET_NAME:-unknown}"
""", {"CHAIN": chain})
            self.assertIn("network=" + expected, result)

    def test_ufw_not_readable(self):
        result = self.check("""
ufw() { return 1; }
emit() { echo "$*"; }
check_firewall
""")
        self.assertIn("net.firewall SKIP", result)
        self.assertNotIn("inactive", result)

    def test_rpc_release_and_retired_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "node.toml"
            config.write_text("deterministic_raptorcast_rollout = true\\n")
            result = self.check("""
emit() { echo "$*"; }
dpkg() {
    if [[ $1 == -l ]]; then echo 'hi  monad 0.17.1'; else command dpkg "$@"; fi
}
dpkg-query() {
    if [[ ${!#} == monad ]]; then echo 0.17.1; else echo 'installed 0.1.1'; fi
}
apt() { :; }
detect_network() { echo testnet; }
curl() { echo '{"testnet":{"monad_version":"0.17.1","monad_services_version":"0.1.1"}}'; }
check_monad_install
""", {"MONAD_NODE_TOML": str(config)})
            self.assertIn("monad.rpc-package PASS", result)
            self.assertIn("monad.obsolete-key FAIL", result)

    def test_empty_section(self):
        for args in (["--section"], ["--section="]):
            self.assertEqual(run([ROOT / "doctor/monad-doctor", *args]).returncode, 64)

    def test_sysctl_partial_and_failed_reads(self):
        commands = """
sysctl() {
    case "$2" in
        net.core.rmem_max) printf '%s' "$READ_RMEM"; return "$READ_CODE" ;;
        net.core.wmem_max) echo 62500000 ;;
        vm.swappiness) return 1 ;;
    esac
}
_monad_pkg_installed() { return 0; }
emit() { echo "$2 $3"; }
check_sysctl"""
        for value, code, status in [("62500000", "0", "PASS"), ("4096", "0", "FAIL"),
                                    ("", "1", "SKIP"), ("unexpected", "0", "SKIP")]:
            with self.subTest(value=value):
                result = self.check(commands, {"READ_RMEM": value, "READ_CODE": code})
                self.assertEqual(result.splitlines(), ["sysctl.netbuf " + status, "sysctl.swappiness SKIP"])

    def test_stake(self):
        for metric, expected in [("49", "PASS"), ("0", "INFO"), ("1e20", "SKIP"),
                                 ("NaN", "SKIP"), ("1.25", "SKIP")]:
            with self.subTest(metric=metric):
                self.assertEqual(self.check("""
curl() { printf '%s\n' "monad_state_node_state_self_stake_bps{node=\\"a b\\"} $METRIC 1234"; }
emit() { echo "$3"; }
check_validator_registration""", {"METRIC": metric}).strip(), expected)

    def test_kernel(self):
        for patch, expected in [(134, "FAIL"), (136, "FAIL"), (149, "PASS")]:
            with self.subTest(patch=patch):
                result = self.check("""
uname() { echo "6.8.0-$PATCH-generic"; }
emit() { echo "$3"; }
check_kernel""", {"PATCH": str(patch)})
                self.assertEqual(result.strip(), expected)

    def test_only_verified_network_target_can_pass(self):
        for installed, target, expected in [("0.16.7", "", "INFO"), ("0.16.7", "0.16.7", "PASS"),
                                            ("0.16.7~rc1", "0.16.7", "WARN"), ("1:0.16.0", "0.16.7", "INFO")]:
            with self.subTest(installed=installed, target=target):
                result = self.check("""
dpkg-query() { echo "$INSTALLED"; }
network_target() { NET_TARGET=$TARGET; NET_NAME=testnet; }
emit() { echo "$3"; }
check_github_release""", {"INSTALLED": installed, "TARGET": target})
                self.assertEqual(result.strip(), expected)

    def test_phase_fallback(self):
        for sample, expected in [("2e0", "PASS"), ("2.75", "SKIP"), ("0", "WARN")]:
            with self.subTest(sample=sample):
                result = self.check("""
curl() {
  case "$*" in
    *9143*) echo 'monad_triedb_migration_phase_extra 2' ;;
    *8889*) echo 'monad_triedb_migration_phase{node="foo bar"}' "$SAMPLE" 234 ;;
  esac
}
detect_network() { :; }
emit() { echo "$3"; }
check_mip8_timeline""", {"SAMPLE": sample})
                self.assertEqual(result.strip(), expected)


class Watchdog(unittest.TestCase):
    def blocked(self, metric, beneficiary, expect_restart, role="fullnode", help_only=False, ref="0x1800",
                reference_chain="0x279f", cooldown=None, locked=False, syncing=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "last_block").write_text("4660\n")
            if cooldown is not None:
                (root / "last_restart").write_text(cooldown + "\n")
            if locked:
                lock = self.enterContext((root / ".lock").open("w"))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if beneficiary is not None:
                (root / "node.toml").write_text(f'beneficiary = "{beneficiary}"\n')
            for name, body in {
                "sleep": "exit 0",
                "systemctl": 'echo "$*" >> "$STATE_DIR/service-log"',
                "curl": '''echo called >> "$STATE_DIR/curl-log"
case "$*" in
  *reference*eth_chainId*) printf '{"result":"%s"}\n' "$REFERENCE_CHAIN" ;;
  *reference*eth_blockNumber*)
    if [ -f "$STATE_DIR/observed" ] && [ "$REFERENCE_BLOCK" = 0x1800 ]; then echo '{"result":"0x1801"}'
    else touch "$STATE_DIR/observed"; printf '{"result":"%s"}\n' "$REFERENCE_BLOCK"; fi ;;
  *eth_chainId*) echo '{"result": "0x279f"}' ;;
  *eth_blockNumber*) echo '{"result": "0x1234"}' ;;
  *) [ -z "$METRIC" ] || printf '%s\n' "monad_state_node_state_self_stake_bps $METRIC"
     printf '%s\n' "monad_wireauth_udp_state_transport_sessions 20" "monad_statesync_syncing $SYNCING" ;;
esac''',
            }.items():
                file = root / name
                file.write_text("#!/bin/sh\n" + body + "\n")
                file.chmod(0o755)
            env = {"PATH": tmp + ":" + os.environ["PATH"], "STATE_DIR": tmp, "NODE_TOML": str(root / "node.toml"),
                   "METRIC": metric, "NODE_MODE": role, "SERVICES": "mock-node", "ALERT_WEBHOOK": "",
                   "ALLOW_VALIDATOR_RESTART": "0", "NET_RPC": "reference", "OTEL": "mock",
                   "REFERENCE_CHAIN": reference_chain, "REFERENCE_BLOCK": ref, "SYNCING": str(int(syncing))}
            r = run([ROOT / "watchdog/monad-watchdog", *(["--help"] if help_only else [])], env)
            self.assertEqual(r.returncode, 0 if help_only or locked or syncing else 3 if cooldown is not None else 1 if expect_restart else 2, r.stdout)
            if help_only or locked:
                self.assertFalse((root / "curl-log").exists())
            self.assertEqual((root / "service-log").exists(), expect_restart, r.stdout)

    def test_watchdog(self):
        for metric, beneficiary, role, restart in [
            ("49", ZERO, "auto", False), ("", None, "auto", False),
            ("0", SENDER, "auto", False), ("", ZERO, "auto", False), ("NaN", ZERO, "auto", False),
            ("0e0", ZERO, "auto", False), ("", ZERO, "fullnode", False), ("0", ZERO, "fullnode", True), ("0", ZERO, "validator", False),
        ]:
            with self.subTest(metric=metric, beneficiary=beneficiary, role=role):
                self.blocked(metric, beneficiary, restart, role)

    def test_same_chain_reference_must_be_ahead(self):
        for ref, chain in [("0x1700", "0x279f"), ("0x1234", "0x279f"), ("0x1300", "0x8f"), ("", ""), ("0x", "0x279f")]:
            with self.subTest(ref=ref, chain=chain):
                self.blocked("0", ZERO, False, ref=ref, reference_chain=chain)

    def test_corrupt_cooldown_blocks_restart(self):
        self.blocked("0", ZERO, False, cooldown="")

    def test_overlapping_run_skips_all_rpc_and_restart(self):
        self.blocked("0", ZERO, False, locked=True)

    def test_invalid_or_duplicate_stake_blocks_even_explicit_fullnode(self):
        for invalid in ("NaN", "0\nmonad_state_node_state_self_stake_bps{instance=\"other\"} 1"):
            with self.subTest(invalid=invalid):
                self.blocked(invalid, ZERO, False, "fullnode")

    def test_reported_statesync_blocks_restart_with_live_rpc(self):
        self.blocked("0", ZERO, False, syncing=True)

    def test_help(self):
        self.blocked("", None, False, help_only=True)


class StubRpc(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        result = self.server.answers[request["method"]]
        if request["method"] == "eth_call" and request["params"][0]["data"].startswith("0x2b6d639a"):
            result = self.server.answers.get("validator")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"id": 1, "jsonrpc": "2.0", "result": result}).encode())

    def log_message(self, *args):
        pass


class Staking(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.rpc = HTTPServer(("127.0.0.1", 0), StubRpc)
        self.rpc.requests = []
        self.rpc.answers = {"eth_chainId": "0x279f", "eth_getBalance": hex(3 * 10**18), "eth_call": "0x" + f"{1:064x}"}
        thread = threading.Thread(target=self.rpc.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(self.rpc.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.rpc.shutdown)
        shutil.copy2(ROOT / "staking/monad-delegate", self.root / "delegate")
        bin_dir = self.root / ".venv/bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "python").symlink_to(sys.executable)
        sdk = self.root / "staking-cli"
        sdk.mkdir()
        # No signing implementation is imported and the stub SDK has no network code.
        (self.root / "eth_account.py").write_text(
            f'class Account:\n    @staticmethod\n    def from_key(key):\n        assert len(key) == 32\n'
            f'        return type("Dummy", (), {{"address": "{SENDER}"}})()\n')
        # The real SDK depends on the toml library. A JSON transport stands in for its interface here.
        (self.root / "toml.py").write_text(
            'import json\ndef load(path):\n    with open(path) as f: return json.load(f)\n'
            'def dump(value, f): json.dump(value, f)\n')
        (self.root / "config.toml").write_text(json.dumps({
            "chain_id": 143, "rpc_url": "https://invalid.example", "contract_address": ZERO,
            "colors": {}, "log_level": "warning", "staking": {"type": "ledger"}}))
        (sdk / "main.py").write_text("""
import json, os, sys
from pathlib import Path
from toml import load
cfg = load(sys.argv[sys.argv.index("--config-path") + 1])
assert cfg["chain_id"] == 10143 and cfg["rpc_url"] == os.environ["RPC"]
assert cfg["contract_address"] == "0x0000000000000000000000000000000000001000"
assert cfg["log_level"] == "INFO"
assert cfg["staking"]["type"] == "local" and os.environ["STAKING_TYPE"] == "local"
Path("called").touch()
print(os.environ["RECEIPT"])
sys.exit(int(os.environ["SDK_RC"]))
""")
        self.env = {"RPC": f"http://127.0.0.1:{self.rpc.server_port}", "AMOUNT": "1", "FROM": SENDER,
                    "VAL_ID": "123", "NETWORK": "testnet", "PYTHONPATH": str(self.root),
                    "PUBKEY_FILE": str(self.root / "no-pubkey"), "GAS_RESERVE_MON": "2",
                    "RECEIPT": "Tx status: 1", "SDK_RC": "0"}

    def delegate(self, confirm=False):
        return run([self.root / "delegate", *(["--confirm"] if confirm else [])], self.env,
                   "12" * 32 + "\n" if confirm else "", cwd=self.root)

    def test_dry_run(self):
        r = self.delegate()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertFalse((self.root / "called").exists())
        self.assertEqual([x["method"] for x in self.rpc.requests], ["eth_chainId", "eth_getBalance", "eth_call"])
        self.assertEqual(self.rpc.requests[-1]["params"][0]["data"], "0x84994fec" + f"{123:064x}")

    def test_explicit_id_verifies_just_one_node_record(self):
        pubkey = "02" + "55" * 32
        public_file = self.root / "public-node-key"
        public_file.write_text(f"Secp public key: {pubkey}\n")
        self.env.update(PUBKEY_FILE=str(public_file), NODE_RPC=self.env["RPC"])
        head = [int(SENDER, 16)] + [0] * 9 + [384, 480]
        self.rpc.answers["validator"] = ("0x" + "".join(f"{v:064x}" for v in head) + f"{33:064x}" +
                                        pubkey.ljust(128, "0") + f"{0:064x}")
        result = self.delegate()
        self.assertEqual(result.returncode, 0, result.stdout)
        lookups = [r for r in self.rpc.requests if r["method"] == "eth_call" and
                   r["params"][0]["data"].startswith("0x2b6d639a")]
        self.assertEqual([r["params"][0]["data"] for r in lookups], ["0x2b6d639a" + f"{123:064x}"])
        for bad in ("0x", "0x1234", self.rpc.answers["validator"].replace(pubkey, "03" + "55" * 32)):
            with self.subTest(result=bad):
                self.rpc.answers["validator"] = bad
                self.rpc.requests.clear()
                self.assertNotEqual(self.delegate(True).returncode, 0)
                self.assertFalse((self.root / "called").exists())
                self.assertNotIn("eth_getBalance", [r["method"] for r in self.rpc.requests])

    def test_wrong_chain(self):
        self.rpc.answers["eth_chainId"] = "0x8f"
        self.assertNotEqual(self.delegate(True).returncode, 0)
        self.assertEqual([x["method"] for x in self.rpc.requests], ["eth_chainId"])
        self.assertFalse((self.root / "called").exists())

    def test_short_one_wei(self):
        self.rpc.answers["eth_getBalance"] = hex(3 * 10**18 - 1)
        r = self.delegate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("insufficient", r.stdout)
        self.assertNotIn("eth_call", [x["method"] for x in self.rpc.requests])

    def test_simulation_fails_closed(self):
        for val in (None, "0x", "0x" + "0" * 64):
            with self.subTest(val=val):
                self.rpc.answers["eth_call"] = val
                self.assertNotEqual(self.delegate(True).returncode, 0)
                self.assertFalse((self.root / "called").exists())

    def test_submission_and_receipt(self):
        for receipt, rc, expected in [("Tx status: 1", "0", 0), ("", "0", 1), ("Tx status: 0", "0", 1),
                                      ("Tx status: 10", "0", 1), ("Tx status: 1", "2", 1)]:
            with self.subTest(receipt=receipt, rc=rc):
                self.env.update(RECEIPT=receipt, SDK_RC=rc)
                (self.root / "called").unlink(missing_ok=True)
                r = self.delegate(True)
                self.assertEqual(r.returncode, expected, r.stdout)
                self.assertTrue((self.root / "called").exists(), r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
