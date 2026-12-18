# Monad Tools

[![CI](https://github.com/BeeHiveTeam/monad-tools/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/BeeHiveTeam/monad-tools/actions/workflows/ci.yml)
**Ubuntu 24.04** · **Mainnet & Testnet** · [MIT](LICENSE)

Tools for running Monad validators and full nodes, maintained by [BeeHive](https://bee-hive.work). Check a host before installation, compare package versions, investigate missed votes and decide whether a stalled node needs intervention.

[Quick start](#quick-start) · [Dashboard](#local-dashboard) · [Commands](#commands) · [Troubleshooting](#troubleshooting) · [Upgrades](#upgrades) · [Testing](#testing)

## Quick start

Use a Linux host with Bash and Python 3.11 or later. Run commands from the repository root. Review the scripts before granting elevated privileges.

```bash
git clone https://github.com/BeeHiveTeam/monad-tools.git
cd monad-tools
./monad-tools --help
./monad-tools doctor --quick
```

Doctor checks the host, network and node configuration. The quick check skips disk benchmarking. Some checks need elevated privileges. A `SKIP` means the check could not establish a result. Keep diagnostic output private, as it can contain hostnames, public IPs and local paths.

> [!TIP]
> **Already running a node?** Start with `./monad-tools recovery --check`. It compares the local and reference heights and reports the state of BFT, execution and RPC. It leaves services running.

## Local dashboard

> [!WARNING]
> Keep the dashboard on `127.0.0.1`. From another computer, use a [local SSH tunnel](gui/README.md#connect-through-ssh) bound to loopback on both ends. Never publish the port or share the session link. On Linux, run `./monad-tools gui --check PORT` with the printed port to check the local listener.

Start a local session with `./monad-tools gui`. Open the loopback URL printed in your terminal. Keep this URL private. Without a lab adapter the dashboard only reads reports. It cannot start maintenance jobs.

![Monad Tools dashboard with example peer counts, vote delay and diagnostic checks](docs/screenshots/overview.png)

*Illustrative data throughout. English is the default. Switch between EN and RU without closing a report. No live node records are included.*

### Open your own report

1. On the node, run the collector from the checkout as an ordinary user. Substitute your network, validator ID and display name.
2. Transfer the JSON privately to your workstation. In the dashboard, select **Open JSON** and choose the file.
3. Use the source selector to switch reports. The time shown is the snapshot time. Generate another report to refresh the data.

```bash
# Validator report with registry checks
python3 -IB gui/snapshot.py --network testnet --validator 123 --name Example --out monad-report-validator.json
# Full node report with historical RPC probes
python3 -IB gui/snapshot.py --network testnet --node --name Archive --out monad-report-full.json
```

The collector expects local RPC and monitoring services. It also consults public sources. Imported files stay in the browser. Keep JSON, credentials, logs and backups out of version control.

<details>
<summary><strong>Network, disk selection and mobile screenshots</strong></summary>

### Peers and transport

Compare peer counts and WireAuth sessions with the previous hour. Host UDP counters cover the period since boot.

![Example peer history and dropped messages](docs/screenshots/network.png)

### Installation rehearsal

The lab adapter accepts a disposable KVM guest. The install flow checks the disk assignments before requesting confirmation. It keeps the node directory and TrieDB on separate devices when requested.

![Example lab with two virtual NVMe devices](docs/screenshots/installation.png)

### Mobile layout

<img src="docs/screenshots/mobile.png" width="320" alt="Narrow dashboard layout with demonstration metrics">

</details>

See the [dashboard guide](gui/README.md) for the lab profile, package checks, offline recovery and interruption handling. Lab write operations are restricted to a Testnet full node. The guest has no validator keys and does not participate in consensus.

## Commands

| Task | Start here | What to look for |
| --- | --- | --- |
| [Dashboard](gui/README.md) | `./monad-tools gui` | Browse local reports in read-only mode |
| [Installer](validator-setup/) | `./monad-tools install --help` | Network, role, target drive and snapshot prerequisites |
| [Doctor](doctor/) | `./monad-tools doctor --quick --json` | Hardware, OS, firewall and service checks |
| [Upgrade](#upgrades) | `./monad-tools upgrade --check --network testnet` | Installed and recommended versions for both packages |
| [VDP](#validator-registry) | `./monad-tools vdp --network testnet --validator 123` | Registry age, version, rotation and compliance |
| [Network](#troubleshooting) | `./monad-tools network --minutes 15` | Established sessions, peer discovery, WireAuth and UDP errors |
| [Performance](#troubleshooting) | `./monad-tools performance --minutes 15` | Vote and proposal activity, local timeouts and round counts |
| [Security](#troubleshooting) | `./monad-tools security` | Configuration permissions, UFW and listener bindings |
| [Recovery](watchdog/) | `./monad-tools recovery --check` | Service state and the distance from the chain tip |

Replace the example network and validator ID with your own. The separate [staking utility](staking/) simulates a delegation by default. It is outside the node maintenance workflow.

### First installation

Run `sudo ./monad-tools install --list-disks` to review NVMe candidates. Use `--choose-disks` to select a separate TrieDB device and the location of `/home/monad` before installing a new node.

Read the [installation guide](validator-setup/) before selecting a device. This example previews a Testnet full node without restoring a snapshot.

```bash
sudo ./monad-tools install --network=testnet --full-node --dry-run --no-snapshot-restore
```

> [!WARNING]
> Formatting a device or restoring a snapshot can destroy data. Verify the disk serial number, mounts and existing partitions. Keep a separate backup of keys and configuration, and confirm console access before changing the firewall. A dry run cannot verify readiness to sign or join the network.

## Troubleshooting

| Symptom | Check | Interpretation |
| --- | --- | --- |
| Many known peers but few connections | Compare `discovered_peers` with `live_sessions` | Discovery entries can outlive transport sessions. |
| More local timeouts | Compare the current and previous windows in `performance` | Check for missing samples before interpreting a change. |
| A node is behind | Run `recovery --check` twice | A rising local height can mean the node is catching up. |
| A port is flagged | Review the bind address and effective firewall rules | A listening socket alone cannot establish external reachability. |

<details>
<summary><strong>Data sources and missing samples</strong></summary>

Network and performance require a local RPC on port 8080, native BFT metrics on 9143 and Prometheus on 9090 with a single matching `monad-bft` series per counter. Use the [monitoring stack](https://github.com/BeeHiveTeam/monad-grafana) or an equivalent setup. RPC metrics use 9144.

Both commands compare adjacent windows of 5, 15, 30, 60, 120, 360, 720 or 1440 minutes. Counter deltas use the first and last observed samples. A reset, duplicate series, missing boundary data or a gap over 45 seconds produces `null`. Gauges are instantaneous. Kernel UDP counters cover the whole host since boot.

Created votes per 100 observed rounds describe local activity. Check finalized blocks and official participation data separately. A locally created proposal may never finalize.

</details>

### Validator registry

The VDP command reads the public MonadInfra snapshot for the selected network. It checks chain identity, timestamps, validator ID and the commission threshold. Snapshots older than 20 minutes are rejected. Eligibility, delegation amounts and the Foundation's full scoring process require separate review.

[Program](https://monad.xyz/validators/program) · [Mainnet data](https://bucket.monadinfra.com/validator-data/mainnet.json) · [Testnet data](https://bucket.monadinfra.com/validator-data/testnet.json)

## Upgrades

1. Keep the node running. Use the [upgrade guide](docs/UPGRADES.md) to check the signed release with `--release-dir` and the approved pair of package versions.
2. Run `upgrade --prepare` while online. Verify backups and wait for `ready_to_stop: true` before stopping services. Pass the returned run ID to `upgrade --apply --prepared` with the same release directory. Apply still requires access to Foundation data.
3. After maintenance, check both packages, chain identity, advancing blocks, peer sessions and monitoring.

For a suspected stall, read the [watchdog guide](watchdog/). Automated recovery is limited to explicitly configured full nodes. Validators require manual intervention.

## Testing

```bash
python3 -B validator-setup/test_setup.py
python3 -B tests/test_node_tools.py
python3 -B tests/test_ops.py
python3 -B -m unittest gui.test_gui
node --check gui/app.js
```

| Tested on Ubuntu 24.04 in a disposable VM | Scope |
| --- | --- |
| Fresh Testnet full-node installation | Package installation, virtual NVMe initialization, repeated setup and guest reboot |
| Interrupted setup | Reboot after TrieDB initialization, then verify device identity and resume without partitioning |
| Interrupted restore | Stop the worker during a write, revalidate the backup, repair the remaining changed block and check the full device digest |
| Offline upgrade and rollback | Core 0.17.0 to 0.17.1 and RPC 0.1.0 to 0.1.1, then both restored before activation |
| Both networks and roles | Template checks and dry runs |
| Network and performance | Controlled RPC and monitoring responses, gaps and resets |

The VM used a preflight override for package tests and kept consensus services stopped. Live signing, full synchronization, snapshot import and production throughput remain outside this test. See the [acceptance checklist](docs/ACCEPTANCE.md) before deploying.

---

[Operator guides](docs/MANUAL_FIXES.md) · [Monitoring](https://github.com/BeeHiveTeam/monad-grafana) · [Network dashboard](https://monad-tech.com) · [BeeHive](https://bee-hive.work)
