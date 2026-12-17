# Monad Doctor

[Monad Tools](../README.md) · [Manual fixes](../docs/MANUAL_FIXES.md) · [Native metrics](../docs/vdp-otel-push.md)

Check a new server before installation or inspect a running Monad host after maintenance. Doctor checks hardware, operating system settings, networking, security and Monad services. It reports findings and suggests actions for the operator to review.

## Run from the repository root

```bash
./monad-tools doctor --quick
./monad-tools doctor --quick --section monad --mode validator
./monad-tools doctor --quick --mode fullnode --json
```

Use `--quick` on live hosts to skip the optional disk benchmark. Some checks require elevated privileges. The network check queries an external service for your public IP. Keep diagnostic output and JSON reports private.

| Section | Typical checks |
| --- | --- |
| `hardware` | Virtualization, cores, SMT, RAM, NVMe devices and capacity |
| `os` | Kernel, limits, system settings and time synchronization |
| `network` | Interface link speed, public address, ports and firewall |
| `security` | Service exposure and security settings |
| `monad` | TrieDB, configuration, packages, Auth UDP, peer sessions and validator metrics |

The speed reported by `ethtool` describes the interface link. It cannot establish available Internet bandwidth. The I/O scheduler check is advisory.

For the 0.17 release series, Doctor checks the separate `monad-services` package against the selected network and flags the retired `deterministic_raptorcast_rollout` setting. Use `--mode validator` or `--mode fullnode` to select the appropriate validator checks. The default is `auto`.

## Read the report

Review individual `checks` as well as the summary. A `SKIP` can mean missing permissions, missing observations or an inapplicable check. Confirm any unverified prerequisite before deployment. Doctor cannot establish eligibility for Foundation delegation.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | No warnings or failures. Review skipped checks separately. |
| `1` | Warnings require operator review |
| `2` | One or more FAIL — do not deploy validator |
| `64` | Bad argument (e.g. unknown `--section`) |

Useful for CI:
```bash
report=$(mktemp) || exit 1
trap 'rm -f -- "$report"' EXIT
if ! ./monad-tools doctor --quick --json > "$report"; then
  jq '.checks[] | select(.status=="FAIL")' "$report"
  exit 1
fi
```

## Customizing thresholds

Override defaults via env:

```bash
sudo CPU_CORES_REC=24 RAM_GB_REC=192 NVME_IOPS_REC=800000 ./monad-tools doctor --quick
```

| Variable | Default | Source |
|---|---|---|
| `UBUNTU_VERSION_MIN` | `24.04` | docs (apt repo ships only `noble`) |
| `KERNEL_MIN` / `KERNEL_MIN_PATCH` | `6.8.0` / `149` | MF-14 Ubuntu generic baseline |
| `KERNEL_BUGGY_PATCHES` | `"56 57 58 59 136"` | docs (known hang bug) |
| `CPU_CORES_MIN` | `16` | docs |
| `CPU_GHZ_MIN` | `4.5` | docs |
| `RAM_GB_MIN` / `RAM_GB_REC` | `32` / `64` | docs (≥32 GB) |
| `DISK_GB_OS_MIN` | `500` | docs |
| `DISK_GB_TRIEDB_MIN` | `1700` | docs (2 TB nominal ≈ 1788 GiB on real drives) |
| `NVME_IOPS_MIN/REC` | `200000` / `500000` | community heuristic — not in docs |
| `ULIMIT_MIN` | `1000000` | community heuristic |
| `NET_PORTS_REQUIRED` | `"8000/tcp 8000/udp 8001/udp"` | docs |
| `NET_SPEED_VALIDATOR_MBPS` / `NET_SPEED_FULLNODE_MBPS` | `300` / `100` | docs |
| `MONAD_AUTHUDP_VERSION_MIN` | `0.12.6` | docs |
| `MONAD_NODE_TOML` | `/home/monad/monad-bft/config/node.toml` | docs |

## License

[MIT](../LICENSE)
