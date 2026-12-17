# Monad Watchdog

[Monad Tools](../README.md) · [Recovery checklist](../docs/ACCEPTANCE.md)

Use this tool to investigate a full node that has stopped following the chain. A node can have many discovered peers and very few active sessions. The watchdog uses block progress to decide whether to intervene. Peer counts provide context.

> [!IMPORTANT]
> Automatic restarts require a verified full node. Default mode blocks restarts. A missing stake reading also blocks recovery, even with `NODE_MODE=fullnode`. Legacy restart overrides are ignored.

## Start with observation

Run these from the repository root. Compare heights across at least two observations.

```bash
./monad-tools recovery --check
./watchdog/monad-watchdog --help
```

The first command reads service state, local height and the corresponding public network. If the comparison is unavailable, inspect the RPC endpoints manually.

## Restart conditions

The standalone watchdog records state between runs. It requires all of the following before restarting services.

- The operator explicitly configured `NODE_MODE=fullnode`, the beneficiary is a single zero address and the reported stake share is zero.
- The local height advanced by less than the configured threshold since a previous observation. A second local sample confirms no progress during the final check.
- The reference is ahead, continues to advance and reports the same chain ID.
- State sync is inactive, no other run holds the lock and the cooldown has elapsed.

Loss of RPC, insufficient evidence of a full-node role and frozen state sync require review. The watchdog never restores a snapshot automatically.

## Scheduling

Keep **one scheduler**. Check existing timers and cron jobs before adding another. Install a reviewed copy with `sudo install -m 0755 watchdog/monad-watchdog /usr/local/bin/monad-watchdog`.

This example runs in observation mode. Add it to a dedicated root-owned file under `/etc/cron.d` if needed.

```cron
NODE_MODE=auto
*/5 * * * * root /usr/local/bin/monad-watchdog >> /var/log/monad-watchdog.log 2>&1
```

Plan log rotation. Configure alerts privately. Enable `fullnode` only after confirming the role and testing recovery in isolation. The optional CLI entry point `recovery --run-full-node --confirm full-node` additionally requires a separate `/usr/local/bin/monad-node-role` that reports `full-node`.

## Settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `RPC` | `http://localhost:8080` | Local JSON-RPC |
| `NET_RPC` | Derived from chain ID | Reference RPC |
| `OTEL` | `http://127.0.0.1:9143/metrics` | Native BFT metrics, despite the historical variable name |
| `NODE_MODE` | `auto` | Only `fullnode` permits automatic recovery |
| `NODE_TOML` | `/home/monad/monad-bft/config/node.toml` | Beneficiary check |
| `SERVICES` | `monad-bft monad-execution monad-rpc` | Restart targets |
| `MIN_ADVANCE` | 50 | Minimum blocks per observation interval |
| `GAP_ALERT` | 2000 | Gap that triggers an alert while catching up |
| `STATESYNC_STALL_MIN` | 30 | Minutes of frozen sync progress before an alert |
| `RESTART_COOLDOWN` | 1800 | Minimum seconds between restart attempts |
| `STATE_DIR` | `/var/lib/monad-watchdog` | Private state and lock directory |
| `ALERT_WEBHOOK` | Unset | Optional private notification endpoint |

Exit codes are 0 for normal operation or a concurrent run, 1 for a successful restart or a large gap, 2 for manual intervention and 3 for state or locking errors.
