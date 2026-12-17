# Native Monad metrics

[Monad Tools](../README.md) · [Doctor](../doctor/) · [Monitoring stack](https://github.com/BeeHiveTeam/monad-grafana)

This page replaces the retired OTel push instructions. The installer rejects `--with-vdp-otel`. Existing collectors are left in place for the operator to review.

| Source | Endpoint | Used for |
| --- | --- | --- |
| BFT | `http://127.0.0.1:9143/metrics` | Consensus, peer discovery and WireAuth |
| RPC | `http://127.0.0.1:9144/metrics` | RPC activity and service health |

## Verify local collection

```bash
./monad-tools security
./monad-tools doctor --quick --section monad --mode validator
```

Check that the expected metric families are present, timestamps advance and the configured Prometheus targets are healthy. An HTTP success alone cannot confirm these properties.

## Check remote access

Confirm the applicable collector addresses in the [Foundation migration guide](https://docs.monad.xyz/node-ops/upgrade-instructions/prometheus-metrics-migration). Restrict access to authorized collectors. Check rule order and upstream firewalls, then verify collection from the intended monitoring host. BFT access and RPC access should be reviewed separately.

Before retiring an older collector, inventory dashboards, alerts and other consumers. Verify that host CPU, memory and storage metrics have an independent source. Observe at least one full collection cycle for every consumer.
