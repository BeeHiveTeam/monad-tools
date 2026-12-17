# Offline package maintenance

[Monad Tools](../README.md) · [Acceptance checklist](ACCEPTANCE.md)

Use this workflow for a compatible package change on an existing, stopped installation. Follow the release-specific procedure for storage migrations, key rotation or other manual changes. The tool does not stop or start the node.

## Before the maintenance window

1. Verify the signed release, target network, package origin and local APT indexes. Review systemd overrides and any independent watchdog. Suspend automatic recovery during maintenance.
2. Confirm recovery access and an independent backup of keys, configuration and database. The local transaction saves the package files and node.toml only.
3. Check disk space for both package sets, installation and unpacking. The minimum staging check cannot guarantee enough working space.
4. Run the following from a reviewed checkout. With RPC stopped, select the network explicitly.

```bash
./monad-tools upgrade --check --network testnet
```

A change list is a plan. Resolve any blockers and compare the proposed pair with the signed announcement. An empty list means no package change is required.

## Apply a reviewed pair

During the maintenance window, stop the node using your normal operating procedure. Confirm that BFT, execution, RPC, archiver and MPT are inactive. Set the three variables to the approved values before running the command.

```bash
sudo ./monad-tools upgrade --apply \
  --network "${NETWORK:?select the network}" --confirm "$NETWORK" \
  --approved "${CORE_VERSION:?approved core},${RPC_VERSION:?approved RPC}"
```

The command stages changed packages under `/var/lib/monad-tools`, verifies SHA-256 and package identity, and places temporary conditions on Monad services. Record the returned `run_id`. A `pending` result leaves services stopped for review. Inspect package versions, holds, configuration, unit conditions and service enablement before any activation.

## Roll back before activation

> [!CAUTION]
> Once a new binary has opened the database, stop and review its storage compatibility. Never force a package downgrade against changed data.

If the host has not rebooted, no node service has started and the configuration is unchanged, use the original network and run ID.

```bash
sudo ./monad-tools upgrade --rollback "${RUN_ID:?use the saved run ID}" \
  --network "${NETWORK:?select the original network}" --confirm "$NETWORK"
```

An installation failure attempts restoration. If interrupted, inspect the private transaction directory, `state.json`, `dpkg --audit`, unit journal and any remaining `99-beehive-maintenance.conf` files under `/run/systemd/system`. Resolve the cause before removing any condition. Leave services stopped when the state is uncertain.

After the operator starts services, check chain ID, advancing finalized height, RPC availability, active peer sessions and alerts. Re-enable the intended monitoring schedule.
