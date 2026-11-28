# monad-watchdog

Detects and recovers a **stuck Monad full-node**. Single bash script, runs from cron, uses curl, awk and util-linux flock on Ubuntu.

It targets one specific, nasty failure mode we hit in production (see [The problem](#the-problem)) and recovers it with a guarded `systemctl restart` — while refusing to touch a node that is in the active validator set.

```
$ /usr/local/bin/monad-watchdog
2026-05-28T17:47:25Z block=34681120 head=34681125 gap=5 advanced=812/run frozen=0 transport_sessions=19
2026-05-28T17:47:25Z OK — advancing 812/run, gap=5
```

## The problem

A Monad full-node that drops below its `NUM_UPSTREAM_VALIDATORS` target stops
receiving valid proposals and loops on `local timeout` forever. Because its
block-tree root stops advancing, the runtime's auto-statesync trigger (gated
behind a root advancing past a threshold) **never fires** — so the node neither
catches up nor restarts itself. A process restart is the only recovery.

What made it hard to even *notice*: the node's discovery routing table keeps
reporting hundreds of **known** peers while the count of **established** sessions
collapses. Our Grafana "Active peers" panel was wired to
`monad_peer_disc_num_peers` (≈350, discovery-known) instead of
`monad_wireauth_udp_state_transport_sessions` (≈2, actually connected), so the
dashboard looked healthy through the entire outage. We fixed the panel in
[monad-grafana](https://github.com/BeeHiveTeam/monad-grafana) and wrote this
watchdog so the recovery is automatic next time.

## Decision model (designed to avoid false restarts)

- **Only RPC-derived signals trigger a restart:** local head FROZEN (gained
  fewer than `MIN_ADVANCE` blocks since last run). A restart also requires an ahead reference on the same chain. Overlapping runs share a lock. A large gap while the local
  head is advancing triggers an alert. The local RPC is read on the host and guarded — if it is
  unreachable we **alert and do nothing** (never restart on a blind `0`).
- **Statesync-aware, with a stall detector:** when the RPC is down *and*
  `monad_statesync_syncing=1` the node is recovering — we don't restart. But a
  node too far behind can sit at `syncing=1` forever while no peer serves the
  snapshot (block height never advances and a restart will NOT help — it needs a
  Hard Reset / snapshot restore). So we track the synced height across runs:
  advancing → quiet log; frozen past `STATESYNC_STALL_MIN` → **alert** (never an
  auto-restart). This is a real failure mode we hit, not a hypothetical.
- **Session count is context only.** It is read locally from the native client
  (`:9143/metrics`, no Prometheus dependency) using
  `monad_wireauth_udp_state_transport_sessions` (established sessions, **not**
  `*_total_sessions`, which counts in-progress handshakes too). It is logged but
  **never triggers a restart by itself.**
- **Cooldown + escalation:** after a restart it waits `RESTART_COOLDOWN` before
  acting again; if still stuck it escalates to an alert (a node that far behind
  needs a Hard Reset / snapshot restore — which this script intentionally does
  **not** do automatically).
- **Validator safety gate:** a restart landing in your proposal slot means missed
  blocks, so the script **refuses to restart** a node that is in the active
  validator set. Positive stake share, a configured validator role and a missing
  or nonzero beneficiary all block a restart. The default full-node path requires
  a single explicit zero beneficiary and a valid zero stake reading. For a known
  full node whose client omits that gauge, declare `NODE_MODE=fullnode`.
  `ALLOW_VALIDATOR_RESTART=1` explicitly overrides this gate.

## Install

```bash
sudo install -m 0755 watchdog/monad-watchdog /usr/local/bin/monad-watchdog

# every 5 minutes
( sudo crontab -l 2>/dev/null | grep -v monad-watchdog
  echo '*/5 * * * * /usr/local/bin/monad-watchdog >> /var/log/monad-watchdog.log 2>&1'
) | sudo crontab -
```

## Configuration (override via env)

| Var | Default | Meaning |
|---|---|---|
| `RPC` | `http://localhost:8080` | local node RPC |
| `NET_RPC` | `detected from the local chain ID` | network-head reference |
| `OTEL` | `http://127.0.0.1:9143/metrics` | local client metrics |
| `SERVICES` | `monad-bft monad-execution monad-rpc` | services to restart |
| `MIN_ADVANCE` | `50` | min blocks/run the local head must gain to count as alive |
| `GAP_ALERT` | `2000` | blocks behind network head that is clearly unhealthy |
| `STATESYNC_STALL_MIN` | `30` | minutes of frozen synced-height while `syncing=1` before alerting a stalled statesync |
| `RESTART_COOLDOWN` | `1800` | min seconds between restarts |
| `NODE_MODE` | `auto` | set `validator` to block restarts, or `fullnode` to allow a missing stake metric on a known full node |
| `ALLOW_VALIDATOR_RESTART` | `0` | set `1` to allow restarting a node the gate considers a validator |
| `NODE_TOML` | `/home/monad/monad-bft/config/node.toml` | path used for the validator gate |
| `ALERT_WEBHOOK` | _(empty)_ | optional Slack/Discord/Telegram webhook for alerts |

## Exit codes

`0` healthy / concurrent run skipped · `1` restarted or advancing with a large gap · `2` alerted, manual action needed · `3` state or lock error.

> Tune `MIN_ADVANCE` to your cron interval and network block rate (testnet ≈ 2.5
> blocks/s ≈ 750 blocks per 5-min run). Full-nodes only by default — read the
> validator gate above before running on a staked validator.
