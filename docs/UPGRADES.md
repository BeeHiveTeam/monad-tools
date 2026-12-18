# Verify and prepare a Monad node upgrade

[Monad Tools](../README.md) · [Acceptance checklist](ACCEPTANCE.md)

Use this workflow for compatible package upgrades on an existing installation with both packages installed. Follow the release-specific procedure for storage migrations, key rotation or other manual changes. The tool does not stop or start the node. This is separate from updating Monad Tools itself.

## Before the maintenance window

Keep the node and its monitoring running through both checks below. Confirm recovery access and independent backups of keys, configuration and database. The transaction saves only the package files and `node.toml`. Review systemd overrides, any independent watchdog and the maintenance window for this network.

**Network access is required.** Check, prepare and apply fetch the current package recommendations from [networks.json](https://docs.monad.xyz/networks.json). Verifying a release also fetches the [active signer registry](https://docs.monad.xyz/node-ops/gpg-keys.json). Preparation can download packages. Even with prepared packages, apply rechecks these sources. `MONAD_TOOLS_OFFLINE` controls the toolkit advisory feed only.

1. Review the [Foundation announcement](https://github.com/monad-xyz/mf-nodeops-comms) and the target network. In a dedicated directory place the original `announcement.txt`, `announcement.sig` and the signers' public keys, one per `*.pub.asc` file. Use regular files and a real directory, without symlinks. Never include private keys. The verifier requires at least two distinct active primary signers, the right network and matching package versions.
2. Review the package origin and refresh trusted APT indexes. Check space for both sets of packages and for unpacking. The 2 GiB floor cannot guarantee enough working space.
3. In the same shell set `NETWORK` to `testnet` or `mainnet`, `CORE_VERSION` and `RPC_VERSION` to the approved versions of `monad` and `monad-services` without the leading v, and `MF_RELEASE_DIR` to the absolute directory above. Run from a reviewed checkout with access to the configuration.

```bash
./monad-tools upgrade --check \
  --network "${NETWORK:?select the network}" \
  --release-dir "${MF_RELEASE_DIR:?provide the signed release directory}" \
  --approved "${CORE_VERSION:?approved core},${RPC_VERSION:?approved RPC}"
```

A plain `--check` without `--release-dir` skips release verification. Do not stop on the basis of a check alone. Exit 1 indicates blockers and exit 2 indicates an error. Resolve any issues and rerun. Even exit 0 with empty `changes` means there is nothing to install. Leave services running. Continue only with nonempty `changes`, empty `blockers` and the expected signed release.

## Prepare while the node is running

```bash
sudo ./monad-tools upgrade --prepare \
  --network "${NETWORK:?select the network}" \
  --release-dir "${MF_RELEASE_DIR:?provide the signed release directory}" \
  --approved "${CORE_VERSION:?approved core},${RPC_VERSION:?approved RPC}"
```

This checks the signed release, configuration, dpkg audit and APT metadata. It copies or downloads the old and new versions of every changing package, checks SHA-256 and package identity, and saves them under a private run directory in `/var/lib/monad-tools`. It does not install packages or change services.

**Stop only after successful preparation** with `ready_to_stop: true` and `phase: prepared`. Set `RUN_ID` to the exact returned `run_id` in the same shell. Keep the files intact. Recheck maintenance approval, connectivity and backups. Only then suspend automatic recovery, stop the node using your normal procedure and confirm that BFT, execution, RPC, archiver and MPT are inactive.

## Apply a reviewed pair

```bash
sudo ./monad-tools upgrade --apply \
  --prepared "${RUN_ID:?use the preparation run ID}" \
  --network "${NETWORK:?select the network}" --confirm "$NETWORK" \
  --release-dir "${MF_RELEASE_DIR:?provide the signed release directory}" \
  --approved "${CORE_VERSION:?approved core},${RPC_VERSION:?approved RPC}"
```

The prepared path rechecks the release, installed versions, configuration and both sets of local packages. It never falls back to package downloads. Omitting `--prepared` selects the legacy flow for an already stopped host and may download during downtime. If a check fails, inspect the run state and installed versions before deciding how to resume. Do not bypass verification.

A successful apply returns the same `run_id` with `phase: pending` and leaves services stopped. Review versions, holds, configuration, unit conditions and enablement before activation. Keep the transaction directory for rollback.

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
