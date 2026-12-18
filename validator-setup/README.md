# monad-validator-setup

[Monad Tools](../README.md) · [Offline upgrades](../docs/UPGRADES.md) · [Acceptance checklist](../docs/ACCEPTANCE.md)

Use this installer on Ubuntu 24.04 with Bash and Python 3.11 or later. Review and test in a disposable VM before use. See the [official installation guide](https://docs.monad.xyz/node-ops/full-node-installation).

**Protect the node first.** The installer refuses to proceed if Monad services are running or their state is unclear. Use the official upgrade procedure for an existing validator. Keep out-of-band console access and backups. Partitioning, formatting, snapshot replacement and key deletion can cause irreversible loss.

## Installation safeguards

- Choose the network explicitly. The default role is a full node. A change of role requires confirmation and a stopped node. Review the backup and reapply local changes before starting.
- Use the pair of versions in [networks.json](https://docs.monad.xyz/networks.json). If pinning, specify both packages. An existing version mismatch stops installation. The installer does not upgrade or downgrade automatically.
- On a fresh host, configure SSH before enabling UFW. If UFW already has inactive rules, review and enable it manually. Existing active SSH rules are preserved. Check actual access from another session before disconnecting.
- Install and hold `monad` and `monad-services`. A temporary systemd condition guards the RPC service during package installation. On first installation the script disables package-added RPC autostart before the runtime guard is removed. Existing enabled units keep their policy. Check service enablement before rebooting.
- Check `network_name` and remove the retired `deterministic_raptorcast_rollout` key in a reviewed maintenance change. Downloaded node templates are checked for syntax, network and role before replacement.
- Partition only an explicitly confirmed drive. Initialization is restricted to a newly created partition with the same PARTUUID in this run. If interrupted, inspect the device before recovering manually. The installer checks readability after the one-shot service returns. A failed read never authorizes formatting. New udev rules grant raw access to the monad group with mode 0660. Confirm that any custom unit or backup account has appropriate access.
- The optional `--triedb-dev` runtime scheduler change requires the actual parent NVMe of `/dev/triedb`. Review older global udev rules separately.
- Check native BFT and RPC metrics on 9143 and 9144. Restrict access, including 9145 for an archiver. Verify the Foundation allowlist for your network and confirm the intended rule order. Existing collectors are left alone. The retired OTel push flag is rejected.
- Finish node configuration, keys, name record and snapshot checks before opting into service startup. Validate RPC chain ID, sync and monitoring after startup.

## Preview the plan

Run from the repository root. Select the network explicitly. The default role is a full node.

```bash
./monad-tools install --help
sudo ./monad-tools install --network=testnet --full-node --dry-run --no-snapshot-restore
```

## Disk placement on a new node

Use the full checkout. Run the following in a terminal to view candidates and rehearse the choice. The list checks visible disk metadata. The installer reads the entire selected drives for nonzero bytes only during actual preparation.

```bash
sudo ./monad-tools install --list-disks
sudo ./monad-tools install --network=testnet --full-node --choose-disks --dry-run --no-snapshot-restore
```

Choose a dedicated NVMe for TrieDB first. For the node directory, choose the current filesystem or another blank NVMe. Enter cancels either choice. For an explicit preview use `--node-disk=system --triedb-serial=DB_SERIAL` in place of `--choose-disks`, replacing `DB_SERIAL` with the device serial. Replace `system` with another serial for a dedicated node drive. With normal preflight enabled, the serial path requires at least 1700 GiB for the database and 500 GiB for a separate node drive. TrieDB requires 512-byte logical sectors.

During a real installation confirm the exact pair in node, database order. Unattended setup requires all three flags `--non-interactive`, `--allow-triedb-wipe` and `--confirm-disks=HOME,DB` with both values matching the explicit selections. An existing installation requires a separate migration plan. Rehearse first and keep an independent backup.

APT installs packages on Ubuntu. A separate node drive gets an ext4 partition mounted at `/home/monad` by UUID. TrieDB is a raw partition identified by PARTUUID. State is kept under `/var/lib/monad-validator-setup/storage/`. For a dedicated home drive the installer saves `fstab.before` there before changing the mount table. If interrupted, inspect the actual partitions, mounts and saved files before retrying. Uninstallation does not unmount the node disk or remove its fstab entry. Check these before detaching a drive.

## Prepare the host

1. Review the [Doctor report](../doctor/), disk serial numbers, partitions and mounts. Take an independent backup. Confirm access through a recovery console.
2. Obtain the snapshot helper through the official procedure and verify its contents and digest independently. Set `SNAPSHOT_HELPER_SHA256` for snapshot restoration and `GRAFANA_INSTALL_SHA256` if installing monitoring.
3. Review the installer and choose the role. Run the interactive command below for a fresh Testnet full node after setting the verified digest.

```bash
sudo SNAPSHOT_HELPER_SHA256="${SNAPSHOT_HELPER_SHA256:?verify the helper first}" \
  ./monad-tools install --network=testnet --full-node
```

4. Review the generated configuration, key backups and Auth UDP signature before enabling services. Keep key generation out of recorded sessions. Check both SSH and monitoring from independent clients.

> [!WARNING]
> `--non-interactive` accepts routine changes, including changes to firewall rules and time synchronization. Use it only after reviewing those changes. `--skip-preflight` bypasses the readiness gate. An initialized empty TrieDB can still lack the timeline required for startup.

## Options

```text
--network=testnet|mainnet           Which Monad network. Asked interactively if missing.
--full-node                         Full-node template (DEFAULT).
--validator                         Validator template (use only after on-chain stake).
                                    Without on-chain registration, bootstraps refuse
                                    to share peer-list (anti-Sybil), so the node never
                                    finds peers. Promote a full-node after stake is in.
--list-disks                        List candidate NVMe disks with their serials.
--choose-disks                      Select both roles in an interactive terminal.
--node-disk=system|SERIAL           Place /home/monad on the OS or a dedicated NVMe.
--triedb-serial=SERIAL              Select a separate blank NVMe by serial.
--confirm-disks=HOME,DB             Confirm both values for unattended preparation.
--triedb-partition=DEV              DESTRUCTIVE: partition a blank NVMe for triedb.
--triedb-dev=DEV                    IO-scheduler target (no partitioning).
--allow-nvme-reformat               Allow nvme format --lbaf=0 under --non-interactive.
--allow-template-replace            Permit overwriting an existing node.toml under
                                    --non-interactive (discards local edits).
--allow-triedb-wipe                 Required for unattended partitioning.
                                    Authorizes wiping the named disk.
--allow-snapshot-overwrite          Permit replacing populated state with a snapshot.
--beneficiary=0x...                 Rewards address; written into node.toml.
--node-name=NAME                    Unique moniker; written into node.toml.
--generate-keys                     monad-keystore create SECP + BLS keys.
--keys-password=auto|prompt         auto displays a secret. Use a private terminal.
--snapshot-restore                  Request the snapshot workflow (default on).
--no-snapshot-restore               Skip import. Verify database readiness separately.
--with-monitoring                   Install BeeHive monad-grafana stack.
--start-services                    systemctl enable+start monad-* at end.
--skip-preflight                    Skip monad-doctor pre-check.
--non-interactive                   Accept routine changes without prompts.
--dry-run                           Show what would change; no system modifications.
--uninstall                         Remove our config files (apt pkg + user stay).
--uninstall-deep                    Full wipe: apt purge monad + userdel monad + configs.
                                    Internally orders apt purge BEFORE userdel because
                                    monad's postrm runs `crontab -u monad -r` which
                                    fails if the user is already gone.
```

## Interactive prompts at risky steps

The script confirms before each of these — each can hurt an operator with a custom setup:

| Step | What it asks | Why |
|---|---|---|
| `step_triedb_partition` | "Wipe this NVMe and create a TriedB partition?" | Destructive — destroys existing data on the disk |
| `step_cve_mitigation` | "Blacklist algif_aead kernel module?" + "Disable unattended-upgrades auto-reboot?" | Reversible but operator-visible — Foundation advisory mitigation |
| `step_chrony` | "Replace systemd-timesyncd with chrony?" | You may already run `ntpd` / OpenNTPD; silent replacement breaks that |
| `step_firewall` | "Enable UFW now?" | Wrong rule (e.g. missing SSH port) would lock you out |
| `step_iptables_ddos` | "Add this iptables rule?" | `iptables -I INPUT` inserts ahead of existing rules — review if you run frr/bird/k8s/wireguard |
| `step_snapshot_restore` | "Run snapshot restore now?" | Tens of GB download (mainnet) — auto-skipped if ledger already populated |
| `step_start_services` | "Start services now?" | Goes live on the network — node.toml + keys must be correct |

Declining a required operation can stop the installation. Check the exit status and review the log before retrying.

`--non-interactive` accepts standard prompts but requires explicit authorization for destructive steps (intended for CI).
`--dry-run` doesn't ask at all — prints what would happen and exits.

## Re-running after an interruption

The installer refuses active services. A template switch requires a reviewed backup and explicit authorization. If a step fails, check the log before retrying. A partial run may have already changed packages or host configuration. A previously created device without a readable TrieDB needs manual inspection.

Set SNAPSHOT_HELPER_SHA256 from an independently reviewed Foundation helper before a fresh snapshot restore. For optional monitoring, set GRAFANA_INSTALL_SHA256 from the separately reviewed installer. These pins identify the helper scripts only. Verify snapshot integrity and subsequent downloads separately. No remote helper runs after a digest mismatch.

## Uninstall

Run from the `validator-setup` directory. Deep removal can permanently delete validator keys and the node home directory. Confirm the off-host backup first.

```bash
sudo ./monad-validator-setup --uninstall        # configs only
sudo ./monad-validator-setup --uninstall-deep   # configs + apt purge + userdel
```

`--uninstall` removes the config files written by the installer:
- `/etc/security/limits.d/99-monad-validator.conf`
- `/etc/udev/rules.d/60-monad-triedb-scheduler.rules`
- `/etc/modprobe.d/blacklist-algif_aead.conf`
- Also cleans up legacy `/etc/sysctl.d/99-monad-validator.conf` if it survived from older script versions.

It does NOT remove:
- `/etc/udev/rules.d/99-triedb.rules` (TriedB SYMLINK — required for monad to find triedb at boot)
- The `monad` apt package — use `--uninstall-deep` if you want full wipe
- chrony, ufw, monad-grafana, iptables rules — independent of this tool
- Validator keys, configs, chain data — your responsibility

`--uninstall-deep` also stops services, purges `monad-services` and `monad`, removes `/etc/apt/sources.list.d/category-labs.sources` + keyring, `userdel monad`, removes `/home/monad`. **Order matters**: `apt purge` runs **before** `userdel` because monad's postrm executes `crontab -u monad -r` which fails if the user is already gone.

## Logs and reports

- Per-run log: `/tmp/monad-validator-setup-YYYYMMDD-HHMMSS.log`
- Post-install JSON report: `/var/lib/monad-validator-setup/report-YYYYMMDD-HHMMSS.json` (contains host, OS, kernel, package versions and log path)

## Configurable values

Override via environment variable:

| Variable | Default | What it controls |
|---|---|---|
| `MONAD_APT_REPO` | `https://pkg.category.xyz/` | Category Labs apt source URL (per docs) |
| `MONAD_APT_SUITE` | `noble` | apt suite (only `noble` exists upstream) |
| `MONAD_APT_KEY_URL` | `https://pkg.category.xyz/keys/public-key.asc` | ASCII-armored GPG signing key (dearmored on install) |
| `MONAD_APT_KEY_FINGERPRINT` | `7C42CFAB84ABB23B5040082CDE2DABCA749E2B10` | Expected primary key from the [official 0.16.7 instructions](https://docs.monad.xyz/node-ops/upgrade-instructions/v0.16.7) |
| `MONAD_APT_KEYRING` | `/etc/apt/keyrings/category-labs.gpg` | local keyring path |
| `MONAD_SERVICES_VERSION` | unset | Set alongside a manual core version pin. |
| `MONAD_PKG_VERSION_TESTNET` | (empty — auto) | optional pin if testnet should diverge from mainnet |
| `MONAD_PKG_VERSION_MAINNET` | (empty — auto) | optional pin if mainnet should diverge from testnet |
| `MONAD_PKG_VERSION` | unset (auto-detect) | hard pin. Without it: the Foundation target for the selected network in `docs.monad.xyz/networks.json`. If the target is unavailable, a fresh install stops. |
| `MF_BUCKET` | `https://bucket.monadinfra.com` | Foundation config bucket |
| `UFW_SSH_PORT` | (empty — auto-detect) | space-separated list of SSH ports to whitelist (override if sshd on non-22) |
| `ULIMIT_NOFILE` | `1048576` | per-user file descriptor limit |

Use both package pins together when overriding the network manifest. Review environment overrides, especially repository and signing-key settings, before running with elevated privileges.

## License

[MIT](../LICENSE)
