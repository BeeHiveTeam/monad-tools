"""Offline regression tests for snapshot restore and archive-key rotation.

Run: python3 validator-setup/test_setup.py. Only individual function bodies are
loaded; the installer's root entry point, real services and devices are never used.
"""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SCRIPT = Path(os.environ.get("INSTALLER_UNDER_TEST", Path(__file__).with_name("monad-validator-setup")))
SOURCE = SCRIPT.read_text()

MOCKS = r"""
set -u -o pipefail
network_output=''
section() { :; }
info() { :; }
warn() { :; }
ok() { :; }
err() { printf '%s\n' "$*" >&2; }
run() { shift; "$@"; }
record() { printf '%s\n' "$*" >> "$FIXTURE/events"; }
systemctl() {
  local action=$1 unit
  shift
  case "$action" in
    cat) return 0 ;;
    show) cat "$FIXTURE/$1" ;;
    is-active) [[ $(cat "$FIXTURE/$2") == active ]] ;;
    stop|start)
      record "$action $*"
      for unit in "$@"; do
        if [[ $action == stop ]]; then echo inactive; else echo active; fi > "$FIXTURE/$unit"
      done ;;
    *) return 99 ;;
  esac
}
confirm_destructive() { record overwrite; [[ $APPROVE == 1 ]]; }
confirm() { record fresh; [[ $APPROVE == 1 ]]; }
timeout() { shift; "$@"; }
monad-mpt() {
  if [[ $* == *--truncate* ]]; then record truncate; return "$TRUNCATE_RC"; fi
  record probe
  local n=0
  [[ ! -e "$FIXTURE/probe-count" ]] || read -r n < "$FIXTURE/probe-count"
  n=$((n+1))
  echo "$n" > "$FIXTURE/probe-count"
  if [[ $n -gt 1 && -f "$FIXTURE/next-probe" ]]; then cat "$FIXTURE/next-probe"; else cat "$FIXTURE/probe"; fi
  return "$PROBE_RC"
}
curl() {
  local target=''
  while (( $# )); do
    if [[ $1 == -o ]]; then target=$2; shift; fi
    shift
  done
  record download
  [[ $DOWNLOAD_RC == 0 ]] || return "$DOWNLOAD_RC"
  cp "$FIXTURE/download" "$target"
}
gpg() {
  # The fixture is the machine-readable output of gpg, not an active key.
  if [[ $* == *--show-keys* ]]; then cat "${!#}"; else cp "${!#}" "$4"; fi
}
WITH_MONITORING=0
SNAPSHOT_HELPER_SHA256=$(sha256sum "$FIXTURE/download" | cut -d' ' -f1)
NETWORK=testnet WITH_SNAPSHOT_RESTORE=1 WITH_SNAPSHOT_RESTORE_EXPLICIT=0
DRY_RUN=0 LEDGER_SUSPECT=0 MF_BUCKET=mock MPT_PROBE_TIMEOUT=1
PROBE_RC=0 DOWNLOAD_RC=0 TRUNCATE_RC=0 APPROVE=0
MONAD_APT_KEYRING=$FIXTURE/archive.gpg MONAD_APT_KEY_URL=mock
"""

EMPTY = """     Latest finalized is 0, latest verified is 0
Active timelines:
     Primary:
        State machine kind: monad
        History: empty (no roots written yet)
"""
SECONDARY = """     Secondary:
        State machine kind: ethereum
        History: 81237 versions, earliest is 1, latest is 81237
"""
POPULATED = EMPTY + SECONDARY
FPR = "7C42CFAB84ABB23B5040082CDE2DABCA749E2B10"


def key(primary, subkey=None):
    data = f"pub:::::::::\nfpr:::::::::{primary}:\n"
    if subkey:
        data += f"sub:::::::::\nfpr:::::::::{subkey}:\n"
    return data


class InstallerTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path("device").touch()
        self.path("triedb").symlink_to("device")
        self.write("events", "")
        self.write("download", '#!/bin/bash\necho "import $*" >> "$FIXTURE/events"\n')
        self.write("probe", EMPTY)
        self.write("archive.gpg", "old")
        for unit in ["monad-bft", "monad-execution", "monad-rpc", "monad-mpt"]:
            self.write(unit, "inactive")

    def path(self, name):
        return self.root / name

    def write(self, name, text):
        self.path(name).write_text(text)

    def active(self):
        self.write("monad-bft", "active")
        self.write("monad-execution", "active")

    def execute(self, entry, setup="", expected=0):
        functions = []
        for name in ["triedb_reports_empty", "step_snapshot_restore", "step_triedb_format",
                     "archive_key_matches", "install_archive_key", "step_monad_install", "do_uninstall", "do_uninstall_deep",
                     "step_cve_mitigation", "do_install", "step_config_files",
                     "step_firewall", "install_with_rpc_guard", "step_io_scheduler", "install_node_template",
                     "validate_node_config", "networks_json_field", "step_start_services"]:
            match = re.search(rf"^{name}\(\) [({{]\n.*?^[)}}]$", SOURCE, re.M | re.S)
            if match:
                functions.append(match.group())
        body = "\n".join(functions).replace("/dev/triedb", str(self.path("triedb")))
        body = body.replace("/home/monad/monad-bft/ledger", str(self.path("ledger")))
        body = body.replace("/etc/", str(self.path("etc")) + "/")
        body = body.replace("/home/monad", str(self.path("home")))
        body = body.replace("/run/systemd", str(self.path("systemd")))
        body = body.replace("/sys/block", str(self.path("sys-block")))
        result = subprocess.run(["bash", "-c", "\n".join((MOCKS, body, setup, entry))],
                                env={"FIXTURE": str(self.root), "TMPDIR": str(self.root),
                                     "MONAD_APT_KEY_FINGERPRINT": FPR,
                                     "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=6)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return self.path("events").read_text().splitlines()

    def test_disk_gate_handles_padded_fields_and_busy_drives(self):
        # Use a fixture file as the block device. No real inventory or service access.
        gate = re.search(r"^assert_empty_nvme\(\) \{\n.*?^\}$", SOURCE, re.M | re.S).group()
        gate = gate.replace('-b "/dev/$name"', '-f "$FIXTURE/device"')
        gate = gate.replace("/sys/class/block/$name/holders", "$FIXTURE/holders")
        self.path("holders").mkdir()
        mocks = r"""
lsblk() {
  case "$*" in
    "-dn -o SERIAL") printf "%s\n" "$INVENTORY" ;;
    "-dn -o SERIAL "*) echo LAB ;;
    "-rdn -o RO "*) echo "$RO" ;;
    *" RO "*) echo " 0" ;;
    *" TYPE "*) echo disk ;;
    *" MOUNTPOINTS "*) echo "$MOUNT" ;;
    *) return 1 ;;
  esac
}
wipefs() { echo '{"signatures":[]}'; }
INVENTORY=LAB RO=0 MOUNT=
"""
        for env, rc in [("", 0), ("RO=1", 1), ("INVENTORY=$'LAB\\nLAB'", 1),
                        ("MOUNT=/", 1), ("MOUNT='[SWAP]'", 1)]:
            with self.subTest(env=env):
                self.execute("assert_empty_nvme nvme1n1 LAB", gate + mocks + env, expected=rc)
        self.path("holders/md1").touch()
        self.execute("assert_empty_nvme nvme1n1 LAB", gate + mocks, expected=1)

    def test_key_verification_has_a_private_home(self):
        self.write("archive.gpg", key(FPR))
        self.execute('archive_key_matches "$MONAD_APT_KEYRING"', r"""
gpg() {
  [[ $3 == --homedir && -d $4 && $(stat -c %a "$4") == 700 ]] || return 1
  printf '%s' "$4" > "$FIXTURE/home-used"
  cat "${!#}"
}
""")
        self.assertFalse(Path(self.path("home-used").read_text()).exists())

    def test_no_start_and_dry_run_never_probe_uninstalled_services(self):
        for dry, start, rc in [(0, 0, 0), (1, 1, 0), (0, 1, 1)]:
            events = self.execute("step_start_services", f"""
NON_INTERACTIVE=1 DRY_RUN={dry} WITH_START_SERVICES={start}
systemctl() {{ record "$1"; return 1; }}
mip8_guard_blocks_start() {{ return 1; }}
""", expected=rc)
            self.assertEqual(events, ["is-active", "cat", "cat", "cat"] if rc else [])

    def test_active_default_never_stops_or_probes(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore"), [])

    def test_active_never_initializes_triedb(self):
        self.active()
        self.assertEqual(self.execute("step_triedb_format"), [])

    def test_explicit_declined_keeps_running(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore", "WITH_SNAPSHOT_RESTORE_EXPLICIT=1"), ["overwrite"])

    def test_transitional_service_aborts(self):
        self.write("monad-rpc", "activating")
        self.assertEqual(self.execute("step_snapshot_restore", expected=1), [])

    def test_populated_secondary_timeline_skips_as_well(self):
        self.write("probe", POPULATED)
        self.assertEqual(self.execute("step_snapshot_restore"), ["probe"])

    def test_partial_or_populated_histories_cannot_authorize_fresh_restore(self):
        outputs = ("Active timelines:", EMPTY.partition("History:")[0],
                   EMPTY + "     Secondary:\n", EMPTY.replace("History: empty (no roots written yet)",
                   "History: 1 versions, earliest is 0, latest is 0"), EMPTY.replace("is 0,", "is 20,"))
        for probe in outputs:
            with self.subTest(probe=probe):
                self.write("probe", probe)
                self.write("events", "")
                self.assertEqual(self.execute("step_snapshot_restore", "APPROVE=1"), ["probe"])

    def test_fresh_sentinel_and_empty_dual_histories_are_accepted(self):
        self.write("probe", (EMPTY + SECONDARY.replace("81237 versions, earliest is 1, latest is 81237",
                                                      "empty (no roots written yet)")).replace("is 0,", "is 18446744073709551615,"))
        self.assertIn("import --network testnet", self.execute("step_snapshot_restore", "APPROVE=1"))

    def test_transitional_state_blocks_format(self):
        self.write("monad-execution", "activating")
        self.assertEqual(self.execute("step_triedb_format", expected=1), [])

    def test_new_package_uses_network_target_or_explicit_pin(self):
        for net in ("testnet", "mainnet"):
            for pin, rpc, manifest, expected in [
                ("", "", "{}", 1),
                ("", "", '{"monad_version":"0.17.1"}', 1),
                ("", "", '{"monad_version":"0.17.1","monad_services_version":"0.1.1"}', 0),
                ("0.17.1", "", "{}", 1),
                ("0.17.1", "0.1.1", "{}", 0),
                ("0.17.1", "bad", "{}", 1),
            ]:
                with self.subTest(net=net, pin=pin, rpc=rpc, manifest=manifest):
                    self.write("events", "")
                    setup = """
                    dpkg() { return 1; }
                    curl() { record manifest; echo "$MANIFEST"; }
                    info() { record "$*"; }
                    step_firewall() { record firewall; }
                    apt-cache() { record wrong-source; }
                    DRY_RUN=1 C_DIM='' C_RESET='' MONAD_APT_REPO=mock
                    """ + f"\nNETWORK={net} MONAD_PKG_VERSION='{pin}' MONAD_SERVICES_VERSION='{rpc}'"
                    setup += "\nMANIFEST='{" + f'"{net}":{manifest}' + "}'"
                    events = self.execute("step_monad_install", setup, expected)
                    self.assertEqual(events.count("manifest"), int(not pin))
                    self.assertNotIn("wrong-source", events)
                    self.assertEqual("firewall" in events, not expected)
                    if not expected:
                        self.assertIn(f"Package target for {net}: monad=0.17.1", events)
                        self.assertIn(f"Package target for {net}: monad-services=0.1.1", events)

    def test_no_package_drift(self):
        setup = """
        MONAD_PKG_VERSION=0.17.1 MONAD_SERVICES_VERSION=0.1.1
        dpkg() { echo "hi  $2 0"; }
        dpkg-query() { if [[ ${!#} == monad ]]; then echo "$CORE"; else echo "$RPC"; fi; }
        apt-mark() { record "$*"; }
        step_firewall() { record firewall; }
        apt-get() { record unexpected; return 1; }
        """
        for core, rpc in [("0.16.7","0.1.1"), ("0.17.2","0.1.1"), ("0.17.1","0.1.0")]:
            self.assertEqual(self.execute("step_monad_install", setup+f"\nCORE={core} RPC={rpc}", 1), [])
        self.assertEqual(self.execute("step_monad_install", setup+"\nCORE=0.17.1 RPC=0.1.1"),
                         ["firewall", "hold monad monad-services"])

    def test_guard_scope_and_cleanup(self):
        for rc in (0, 1):
            self.write("events", "")
            events = self.execute("install_with_rpc_guard monad-services=0.1.1", """
              systemctl() {
                if [[ $1 == show ]]; then echo inactive; else record "$*"; fi
              }
              apt-get() {
                grep -q ConditionPathExists "$FIXTURE"/systemd/system/monad-rpc.service.d/*.conf || return 9
                record "$*"
                return "$RC"
              }
            """ + f"\nRC={rc}", rc)
            self.assertEqual(events, ["daemon-reload", "install --no-remove -y monad-services=0.1.1", "daemon-reload"])
            self.assertFalse(list(self.path("systemd").rglob("*.conf")))

    def test_pkg_cannot_opt_new_rpc_into_boot(self):
        for initial, expected in [("", ["disable monad-rpc"]), ("disabled", ["disable monad-rpc"]), ("enabled", [])]:
            self.write("events", "")
            self.write("autostart", initial)
            events = self.execute("install_with_rpc_guard monad-services=0.1.1", """
              systemctl() {
                case "$1" in
                  daemon-reload) return 0 ;;
                  disable) record "$*"; echo disabled > "$FIXTURE/autostart" ;;
                  show) if [[ $4 == ActiveState ]]; then echo inactive; else cat "$FIXTURE/autostart"; fi ;;
                  *) return 1 ;;
                esac
              }
              apt-get() { echo enabled > "$FIXTURE/autostart"; }
            """)
            self.assertEqual(events, expected)

    def test_existing_device_is_never_formatted(self):
        for rc in (0, 1, 124):
            self.write("events", "")
            events = self.execute("step_triedb_format", f"PROBE_RC={rc}", int(rc != 0))
            self.assertEqual(events, ["probe"])

    def test_only_new_matching_disk_can_be_initialized(self):
        for uuid in ["different", "expected"]:
            events = self.execute("step_triedb_format",
                                  "NEW_TRIEDB_UUID=expected\nlsblk() { echo "+uuid+"; }",
                                  int(uuid != "expected"))
            self.assertEqual(events, ["start monad-mpt", "probe"] if uuid == "expected" else [])

    def test_skipped_oneshot_cannot_report_success(self):
        events = self.execute("step_triedb_format", """
            NEW_TRIEDB_UUID=expected
            lsblk() { echo expected; }
            PROBE_RC=1
        """, expected=1)
        self.assertEqual(events, ["start monad-mpt", "probe"])

    def test_no_scheduler_guess(self):
        self.assertEqual(self.execute("step_io_scheduler", 'TRIEDB_DEV=""\nlsblk() { record unexpected; }'), [])
        self.assertEqual(self.execute("step_io_scheduler", "TRIEDB_DEV=nvme1n1\nlsblk() { echo nvme2n1; }", 1), [])

    def test_ufw_command_failure_stops_enable(self):
        setup = """
          node_toml_split() { return 1; }
          LOG_FILE=/dev/null C_BOLD='' C_RESET='' UFW_SSH_PORT='2222'
          UFW_P2P_PORT=8000 UFW_DIRECTUDP_PORT=8002 UFW_AUTHUDP_PORT=8001 UFW_METRICS_PORT=9143
          APPROVE=1
          ok() { record success; }
          ufw() {
            record "$*"
            [[ "$*" != "$FAIL"* ]] || return 1
            case "$1" in
              status) if [[ -e $FIXTURE/enabled ]]; then
                printf 'Status: active\\n2222/tcp ALLOW Anywhere\\n'
              else echo 'Status: inactive'; fi ;;
              show) if [[ -e $FIXTURE/added ]]; then echo "ufw allow 2222/tcp"; fi ;;
              allow) touch "$FIXTURE/added" ;;
              --force) touch "$FIXTURE/enabled" ;;
            esac
          }
        """
        for fail in ["", "status", "allow 2222", "allow 8000", "deny 9144", "show added",
                     "default deny", "default allow", "--force", "never"]:
            self.write("events", "")
            self.path("added").unlink(missing_ok=True)
            events = self.execute("step_firewall", setup+f"\nFAIL='{fail}'", int(fail != "never"))
            self.assertEqual("success" in events, fail == "never")
            self.assertEqual("--force enable" in events, fail in ("--force", "never"))
        self.write("events", "")
        self.assertEqual(self.execute("step_firewall", setup+"\nSSH_CONNECTION='client 42 server 9922'", 1), [])

    def test_existing_ssh_policy_is_never_widened(self):
        setup = """
          LOG_FILE=/dev/null C_BOLD='' C_RESET='' UFW_SSH_PORT=2222
          UFW_P2P_PORT=8000 UFW_DIRECTUDP_PORT=8002 UFW_AUTHUDP_PORT=8001 UFW_METRICS_PORT=9143
          node_toml_split() { return 1; }
          ufw() {
            case "$1" in
              status) echo "Status: $STATE" ;;
              show) echo "ufw allow from trusted to any port 2222" ;;
              *) record "$*" ;;
            esac
          }
        """
        self.assertEqual(self.execute("step_firewall", setup+"\nSTATE=inactive", 1), [])
        events = self.execute("step_firewall", setup+"\nSTATE=active")
        self.assertFalse(any("2222" in event or "enable" in event for event in events))

    def test_running_node_stops_entire_install(self):
        self.active()
        setup = """
          C_BOLD='' C_PURPLE='' C_BLUE='' C_YELLOW='' C_RESET='' LOG_FILE=fixture
          choose_network() { record network; }
          step_preflight() { record preflight; return 1; }
        """
        self.assertEqual(self.execute("do_install", setup, 1), [])

    def test_template_validation_and_busy_node(self):
        config = self.path("home/monad-bft/config/node.toml")
        config.parent.mkdir(parents=True)
        self.path("home/.env").write_text("REMOTE_VALIDATORS_URL=x\nREMOTE_FORKPOINT_URL=x\n")
        old = 'network_name="testnet"\n[peer_discovery]\nmax_num_peers=450\n'
        new = old.replace("450", "250")
        config.write_text(old)
        setup = """
          APPROVE=1 NODE_TYPE=validator NODE_TYPE_EXPLICIT=1 TS=1
          chown() { :; }
          backup_file() { cp "$1" "$FIXTURE/saved"; }
        """
        for service, content in [("inactive", "partial ["), ("active", new),
                                 ("inactive", new.replace("testnet", "mainnet")),
                                 ("activating", new), ("inactive", old)]:
            self.write("events", "")
            self.write("monad-bft", service)
            self.write("download", content)
            events = self.execute("step_config_files", setup, 1)
            self.assertFalse(any(e.startswith("stop") for e in events))
            self.assertEqual(config.read_text(), old)
            self.assertFalse(list(config.parent.glob("*.new.*")))
        self.write("download", new)
        self.execute("step_config_files", setup)
        self.assertEqual(self.path("saved").read_text(), old)
        self.assertEqual(config.read_text(), new)
        obsolete = new + "deterministic_raptorcast_rollout = true\n"
        config.write_text(obsolete)
        self.execute("step_config_files", setup, 1)
        self.assertEqual(config.read_text(), obsolete)

    def test_extended_or_unreadable_device_does_not_import(self):
        self.write("probe", "FATAL Storage pool source has not been initialised")
        self.assertEqual(self.execute("step_snapshot_restore", "PROBE_RC=1 APPROVE=1", 1), ["probe"])

    def test_explicit_download_failure_precedes_stop(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore",
                                      "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1 DOWNLOAD_RC=22", 1),
                         ["overwrite", "download"])

    def test_changed_digest_never_imports(self):
        self.active()
        events=self.execute("step_snapshot_restore", "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1 SNAPSHOT_HELPER_SHA256=bad", 1)
        self.assertEqual(events, ["overwrite", "download"])

    def test_fresh_and_repeat_templates(self):
        config = self.path("home/monad-bft/config/node.toml")
        config.parent.mkdir(parents=True)
        self.path("home/.env").write_text("REMOTE_VALIDATORS_URL=x\nREMOTE_FORKPOINT_URL=x\n")
        for network, full, validator in [("testnet",450,250),("mainnet",600,350)]:
            for role, peers in [("full",full),("validator",validator)]:
                with self.subTest(network=network, role=role):
                    config.unlink(missing_ok=True)
                    self.write("events","")
                    content = f'network_name="{network}"\n[peer_discovery]\nmax_num_peers={peers}\n'
                    self.write("download",content)
                    setup = f"NETWORK={network} NODE_TYPE={role} NODE_TYPE_EXPLICIT=1\nchown() {{ :; }}"
                    self.execute("step_config_files",setup)
                    self.assertEqual(config.read_text(),content)
                    config.write_text(content+"# local edits\n")
                    self.write("events","")
                    self.assertEqual(self.execute("step_config_files",setup),[])
                    self.assertTrue(config.read_text().endswith("# local edits\n"))

    def test_invalid_helper_precedes_stop(self):
        self.active()
        self.write("download", "#!/bin/bash\nif true; then\n")
        self.assertEqual(self.execute("step_snapshot_restore", "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1", 1),
                         ["overwrite", "download"])

    def test_fresh_restore_detects_intervening_data(self):
        self.write("next-probe", POPULATED)
        self.assertEqual(self.execute("step_snapshot_restore", "APPROVE=1", 1),
                         ["probe", "fresh", "download", "probe"])

    def test_explicit_success_restarts_only_original_services(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore", "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1"),
                         ["overwrite", "download", "stop monad-bft monad-execution", "probe",
                          "import --network testnet", "start monad-bft monad-execution"])
        self.assertEqual(self.path("monad-rpc").read_text(), "inactive")

    def test_failed_import_keeps_services_stopped(self):
        self.active()
        self.write("download", '#!/bin/bash\necho "import $*" >> "$FIXTURE/events"\nexit 1\n')
        self.assertEqual(self.execute("step_snapshot_restore", "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1", 1),
                         ["overwrite", "download", "stop monad-bft monad-execution", "probe", "import --network testnet"])

    def test_fresh_mainnet_delegates_reset_to_foundation_after_validation(self):
        self.assertEqual(self.execute("step_snapshot_restore", "NETWORK=mainnet APPROVE=1"),
                         ["probe", "fresh", "download", "probe", "import --network mainnet"])

    def test_failed_offline_probe_restores_original_services(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore",
                                      "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1 PROBE_RC=124", 1),
                         ["overwrite", "download", "stop monad-bft monad-execution", "probe",
                          "start monad-bft monad-execution"])

    def test_config_uninstall_dry_run_keeps_files_and_skips_reloads(self):
        dropin = self.path("etc/sysctl.d/99-monad-validator.conf")
        dropin.parent.mkdir(parents=True)
        dropin.touch()
        events = self.execute("do_uninstall", """
          C_BOLD='' C_RESET='' DRY_RUN=1 APPROVE=1
          sysctl() { record reload; }
          udevadm() { record reload; }
        """)
        self.assertEqual(events, [])
        self.assertTrue(dropin.exists())

    def test_deep_uninstall_stop_failure_retains_install(self):
        events = self.execute("do_uninstall_deep", """
          C_BOLD='' C_RESET='' APPROVE=1
          systemctl() { [[ $1 == is-active ]] && return 0; record "$*"; return 1; }
          dpkg() { record package; return 1; }
          id() { return 1; }
          sysctl() { record reload; }
          udevadm() { record reload; }
        """, 1)
        self.assertEqual(events, ["overwrite", "stop monad-rpc"])

    def test_deep_uninstall_purge_failure_preserves_user(self):
        events = self.execute("do_uninstall_deep", """
          C_BOLD='' C_RESET='' APPROVE=1
          systemctl() { return 1; }
          dpkg() { printf 'hi  monad 0.16.7'; }
          apt-mark() { record "$*"; }
          apt-get() { record "$*"; return 1; }
          id() { return 0; }
          userdel() { record delete; }
          sysctl() { record reload; }
          udevadm() { record reload; }
        """, 1)
        self.assertEqual(events, ["overwrite", "unhold monad", "purge -y monad"])

    def test_disable_scheduled_reboot_with_active_or_similarly_named_setting(self):
        config = self.path("etc/apt/apt.conf.d/50unattended-upgrades")
        config.parent.mkdir(parents=True)
        self.path("etc/apt/preferences.d").mkdir()
        self.path("etc/modprobe.d").mkdir()
        self.write("etc/modprobe.d/blacklist-algif_aead.conf", "blacklist algif_aead")
        for line in ['Unattended-Upgrade::Automatic-Reboot "true";',
                     '//Unattended-Upgrade::Automatic-Reboot "true";',
                     'Unattended-Upgrade::Automatic-Reboot-Time "04:00";']:
            with self.subTest(setting=line):
                config.write_text(line + "\n")
                self.execute("step_cve_mitigation", """
                  apt-cache() { echo 'Candidate: (none)'; }
                  uname() { echo '6.8.0-149-generic'; }
                """)
                result = config.read_text()
                self.assertIn('Unattended-Upgrade::Automatic-Reboot "false";', result.splitlines())
                self.assertNotIn('Unattended-Upgrade::Automatic-Reboot "true";', result)
                if "Reboot-Time" in line:
                    self.assertIn(line, result)

    def test_install_driver_stops_before_unsafe_followup(self):
        steps = re.findall(r"^(step_[a-z0-9_]+)\(\)", SOURCE, re.M)
        mocks = "\n".join(f"{name}() {{ record {name}; }}" for name in steps)
        mocks += """
          C_BOLD='' C_PURPLE='' C_BLUE='' C_YELLOW='' C_RESET='' LOG_FILE=fixture
          choose_network() { :; }
          print_next_steps() { :; }
        """
        for failed, blocked in [("step_preflight", "step_dependencies"),
                                ("step_dependencies", "step_triedb_partition"),
                                ("step_triedb_partition", "step_triedb_format"),
                                ("step_config_files", "step_generate_keys"),
                                ("step_monad_install", "step_triedb_format"),
                                ("step_triedb_format", "step_snapshot_restore"),
                                ("step_snapshot_restore", "step_start_services")]:
            with self.subTest(failed=failed):
                self.write("events", "")
                events = self.execute("do_install", mocks + f"\n{failed}() {{ record {failed}; return 1; }}", 1)
                self.assertIn(failed, events)
                self.assertNotIn(blocked, events)
                self.assertNotIn("step_start_services", events)

    def test_apt_key_rotation(self):
        data = key(FPR, "A" * 40)
        self.write("download", data)
        self.execute("install_archive_key")
        self.assertEqual(self.path("archive.gpg").read_text(), data)
        self.assertEqual(self.path("archive.gpg").stat().st_mode & 0o777, 0o644)

    def test_apt_rejects_wrong_subkey_only_or_extra_primary(self):
        for data in [key("A" * 40), key("A" * 40, FPR), key(FPR) + key("B" * 40)]:
            with self.subTest(data=data):
                self.write("download", data)
                self.execute("install_archive_key", expected=1)
                self.assertEqual(self.path("archive.gpg").read_text(), "old")

    def test_apt_download_failure_preserves_previous_file(self):
        self.execute("install_archive_key", "DOWNLOAD_RC=22", 22)
        self.assertEqual(self.path("archive.gpg").read_text(), "old")
        self.assertEqual(list(self.root.glob(".monad-archive.*")), [])


if __name__ == "__main__":
    unittest.main()
