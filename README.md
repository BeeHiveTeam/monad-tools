# monad-tools

Operator tools for Monad full nodes and validators, maintained by [BeeHive](https://bee-hive.work).

| Operator task | Command and guide |
|---|---|
| Check hardware, node health and the installed version | [monad-doctor](doctor/) supports terminal and JSON output. |
| Install or restore a node | [monad-validator-setup](validator-setup/) selects the network package and checks the existing TrieDB before restoration. |
| Monitor a stalled full node | [monad-watchdog](watchdog/) checks the node role, sync state and a same-chain reference before recovery. |
| Delegate MON | [monad-delegate](staking/) checks the validator, balance and simulated call. A dry run is the default. |

Run the fixture suites from the repository root with `python3 -B tests/test_node_tools.py` and `python3 -B validator-setup/test_setup.py`.
For Prometheus metrics, alerts and dashboards, see [monad-grafana](https://github.com/BeeHiveTeam/monad-grafana).

---

## Quick start — new validator from zero

```bash
# 1. Clone tools
git clone https://github.com/BeeHiveTeam/monad-tools.git
cd monad-tools

# 2. Check the server is ready (30 seconds)
sudo ./doctor/monad-doctor

# 3. If READY (no FAIL): configure host end-to-end.
#    Default = full-node template (per docs validator-installation flow).
#    Snapshot restore is ON by default (--no-snapshot-restore to skip).
#    VDP metrics: the Foundation scrapes :9143 (no push; --with-vdp-otel is off by default).
sudo ./validator-setup/monad-validator-setup --network=testnet \
  --triedb-partition=nvme1n1 --allow-triedb-wipe --start-services

# 4. After node is fully synced AND you have ≥100k MON stake on the
#    beneficiary address, PROMOTE to validator on the same machine:
sudo ./validator-setup/monad-validator-setup --network=testnet --validator \
  --beneficiary=0x<your_real_rewards_address> --node-name=<your_moniker> \
  --generate-keys --keys-password=auto
# The script detects the full→validator transition, backs up the existing
# node.toml, swaps in the validator template, generates SECP+BLS keys, and
# signs the Auth UDP name-record.

# 5. Verify everything healthy (incl. sync gap, Auth UDP, VDP metrics scrape)
sudo ./doctor/monad-doctor

# 6. Install monitoring (separate repo, one command, optional --public for
#    browser access). See https://github.com/BeeHiveTeam/monad-grafana
curl -fsSL https://raw.githubusercontent.com/BeeHiveTeam/monad-grafana/main/install.sh \
  | sudo bash -s -- --public
```

---

## Why we built this

Setting up a Monad validator means walking through 30+ steps from the official docs, copy-pasting configurations and hoping you didn't miss a sysctl tunable. Most operators eventually learn the hard way that:

- `vm.swappiness=60` causes vote_delay spikes when your server has 100+ GB RAM.
- The triedb device must be on `mq-deadline` AND **512-byte LBA** or random reads tank.
- `systemd-timesyncd` drifts ~50ms and inflates p99 vote_delay metrics.
- Default `unattended-upgrades` will randomly restart your node mid-epoch (now configurable: `Automatic-Reboot=false`).
- Kernel `6.8.0-{56..59}` has a known hang bug — operators have lost weeks debugging it.
- **SMT/HyperThreading must be disabled in BIOS** per docs — easy to miss.
- The validator node **must be on bare metal** — Foundation rejects KVM/cloud per VDP eligibility.

These tools encode the lessons learned running a real Monad validator into runnable scripts. They don't replace the docs — they enforce them, with fix commands included for every WARN.

For issues that `monad-validator-setup` cannot fix automatically (BIOS access, destructive operations, reinstall-required cases), see [`docs/MANUAL_FIXES.md`](docs/MANUAL_FIXES.md).

---

## Project status

This is **opinionated, production-tested code** running on BeeHive's Monad testnet node: a registered validator, self-staked and awaiting delegation to enter the active set. PRs welcome, especially for:

- Additional hardware checks (specific NVMe model warnings, RAID configurations)
- Non-Ubuntu support (Debian, RHEL — currently Ubuntu-only)
- Translations of error messages and docs

If you're running the BeeHive Grafana stack on the same host, you may also want our [monad-grafana](https://github.com/BeeHiveTeam/monad-grafana) repo.

---

## Verifying scripts before running them

These tools take `sudo` — read them first. They're each one bash file, deliberately. Don't pipe random scripts from the internet through `sudo` without at least skimming the source:

```bash
curl -fsSL https://raw.githubusercontent.com/BeeHiveTeam/monad-tools/main/doctor/monad-doctor | less
```

Or clone first, review the diff vs HEAD, then run locally.

---

## Submitting validator info to Monad Foundation

Once your validator is live and stable for ≥1 week, submit metadata to the [`monad-developers/validator-info`](https://github.com/monad-developers/validator-info) repo. This is the canonical channel for Foundation visibility (delegation program, network rewards, etc.).

```yaml
# in PR to validator-info/validators/<your-pubkey>.yaml
moniker: BeeHive
website: https://monad-tech.com
description: Independent validator focused on operator tooling and network observability.
contact:
  email: ops@bee-hive.work
  twitter: <handle>
```

---

## Authors

- BeeHive team — [bee-hive.work](https://bee-hive.work) · operators of [monad-tech.com](https://monad-tech.com)

## License

MIT — see [LICENSE](LICENSE).
