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
NETWORK=testnet WITH_SNAPSHOT_RESTORE=1 WITH_SNAPSHOT_RESTORE_EXPLICIT=0
DRY_RUN=0 LEDGER_SUSPECT=0 MF_BUCKET=mock MPT_PROBE_TIMEOUT=1
PROBE_RC=0 DOWNLOAD_RC=0 TRUNCATE_RC=0 APPROVE=0
MONAD_APT_KEY_FINGERPRINT=7C42CFAB84ABB23B5040082CDE2DABCA749E2B10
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
        for unit in ["monad-bft", "monad-execution", "monad-rpc"]:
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
                     "step_cve_mitigation", "do_install"]:
            match = re.search(rf"^{name}\(\) [({{]\n.*?^[)}}]$", SOURCE, re.M | re.S)
            if match:
                functions.append(match.group())
        body = "\n".join(functions).replace("/dev/triedb", str(self.path("triedb")))
        body = body.replace("/home/monad/monad-bft/ledger", str(self.path("ledger")))
        body = body.replace("/etc/", str(self.path("etc")) + "/")
        result = subprocess.run(["bash", "-c", "\n".join((MOCKS, body, setup, entry))],
                                env={"FIXTURE": str(self.root), "TMPDIR": str(self.root),
                                     "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=6)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return self.path("events").read_text().splitlines()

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
            for pin, target, expected in [("", "", 1), ("", "0.16.7", 0), ("0.16.6", "", 0)]:
                with self.subTest(net=net, pin=pin, target=target):
                    self.write("events", "")
                    setup = """
                    dpkg() { return 1; }
                    monad_network_target() { record manifest; echo "$TARGET"; }
                    info() { record "$*"; }
                    apt-cache() { record wrong-source; }
                    DRY_RUN=1 C_DIM='' C_RESET='' MONAD_APT_REPO=mock
                    """ + f"\nNETWORK={net} MONAD_PKG_VERSION='{pin}' TARGET='{target}'"
                    events = self.execute("step_monad_install", setup, expected)
                    self.assertEqual("manifest" in events, not pin)
                    self.assertNotIn("wrong-source", events)
                    if not expected:
                        self.assertIn(f"Package target for {net}: monad={pin or target}", events)

    def test_extended_or_unreadable_device_does_not_import(self):
        self.write("probe", "FATAL Storage pool source has not been initialised")
        self.assertEqual(self.execute("step_snapshot_restore", "PROBE_RC=1 APPROVE=1", 1), ["probe"])

    def test_explicit_download_failure_precedes_stop(self):
        self.active()
        self.assertEqual(self.execute("step_snapshot_restore",
                                      "WITH_SNAPSHOT_RESTORE_EXPLICIT=1 APPROVE=1 DOWNLOAD_RC=22", 1),
                         ["overwrite", "download"])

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
