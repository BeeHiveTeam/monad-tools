# Monad Tools GUI

## Local dashboard

Run `./monad-tools gui` as a normal user. Open the private loopback URL in the same environment. Without a lab adapter the server rejects all POST requests. Open one or more local reports in the browser and select the source in the header. The timestamp on each report is the collection time. The report is static. The browser does not upload imported files to the server or store them across reloads.

To collect a new report where you have permission to query a node, run one of these commands as an ordinary user in the checkout. Replace the example validator number and label. The collector uses the CLI, local RPC and Prometheus. The CLI may contact public RPC, registry and version services. Store each output privately under a new filename.

```sh
python3 -IB gui/snapshot.py --network testnet --validator 123 --name Example --out monad-report-validator.json
python3 -IB gui/snapshot.py --network testnet --node --name Archive --out monad-report-full.json
```

The dashboard supports up to 12 files of at most 2 MiB each. A validator report provides VDP data. A full node report includes selected RPC history probes. Missing samples are left empty. To rehearse changes, use the separate lab source described below. No command or device selection is taken from an imported report.

Use **EN** or **RU** to change the dashboard language. It starts in English regardless of browser locale. When browser storage is available, the dashboard remembers your selection for this origin. Switching languages keeps the open snapshots, filters and disk selection in memory. The language setting does not change commands or confirmation phrases.

## Isolated KVM rehearsal

This build exercises installation, a pinned offline package change and local recovery on a disposable Ubuntu 24.04 guest. It cannot administer an existing production node. It never enables BFT, execution or RPC, takes a validator key, or joins a network. The browser sees structured status and a history of the last 40 operations.

## Trust boundary

- Run the panel as an ordinary account on the operator workstation. The listener uses an ephemeral IPv4 loopback port. Keep the session URL private. Close the process after testing.
- A private executable supplied by the operator transports one JSON request on stdin over SSH to a fixed guest command. It returns newline-delimited JSON on stdout. The browser can select a pair of serial numbers from the guest inventory. The guest validates both roles independently. Host, command, filesystem paths and packages are fixed. Use a distinct lab SSH identity, pinned host key and no forwarding.
- Only the guest command runs as root. Keep the checkout and its parent directories root-owned and unwritable by other users. Do not give a general network service sudo privileges.
- There must be no physical disk, host filesystem, shared volume, signer, node key, or other guest data attached. The lab expressly permits a resource-limited VM and skips the production hardware gate after displaying Doctor findings. Stop if you need to test real consensus or a production restore.

## Lab profile

Use a fresh KVM guest named `monad-gui-lab` with a separate OS disk (32 GiB or more). Set a root-only marker `/etc/monad-test-lab` to `guest-NNNN`, where NNNN is a four-digit ID. Provide an empty 64 GiB QEMU NVMe with serial `LABTARGETNNNN` and a 1 GiB guard with serial `LABGUARDNNNN`. Add empty virtual NVMe drives with distinct serials such as `LABDATAANNNN` and `LABDATABNNNN` to test separate placement. Keep the guard and any unused drives for a before/after hash comparison. No disk from the host may be passed through.

Select the current filesystem or one blank NVMe for `/home/monad` and a different blank NVMe for TrieDB. Ubuntu retains the APT packages. The [installer](../validator-setup/README.md) shares the same selection logic. After a reboot compare the mount UUID, the TrieDB PARTUUID and the assigned serials. Linux device names can change.

Create a systemd drop-in named `00-isolate.conf` for each of monad-bft, monad-execution, monad-rpc and monad-archiver inside the new guest. The file must contain the following unit condition. Keep the referenced path absent for the entire exercise and reload the guest unit definitions.

```ini
[Unit]
ConditionPathExists=/etc/deny-network-start-unless-this-lab-is-reprovisioned
```

Put the tools checkout in `/root/tools` inside the guest. Store the unmodified MF-22 announcement.txt and announcement.sig and the public keys signer_1.pub.asc and signer_3.pub.asc under `/root/mf-22`. These are the public files in [MF-22](https://github.com/monad-xyz/mf-nodeops-comms/tree/main/announcements/mf-22) and the [signer directory](https://github.com/monad-xyz/mf-nodeops-comms/tree/main/keys). The gate checks a fixed announcement digest, two distinct active primary fingerprints published by docs.monad.xyz and the current Testnet manifest. A changed recommendation prevents this historical exercise. Review future releases separately.

Example of an operator-owned executable for a dedicated lab alias using a preconfigured isolated SSH account inside the guest.

```sh
#!/bin/sh
exec ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ClearAllForwardings=yes \
  monad-tools-lab 'sudo -n /usr/bin/python3 -IB /root/tools/gui/runner.py'
```

From the local checkout run the following after saving the private adapter.

```sh
chmod 700 /path/to/lab-adapter
./monad-tools gui /path/to/lab-adapter
```

## Lab memory

The package can reserve most of the RAM on small guests at boot. Before preview or installation, create the following file inside the disposable KVM only at `/etc/systemd/system/set-hugepages.service.d/00-isolate.conf`. Reload the guest systemd configuration. This override is for the offline 6 GiB laboratory only. Do not use it on a validator or full node serving traffic.

```ini
[Service]
ExecStart=
ExecStart=/bin/sh -c 'echo 512 > /sys/kernel/mm/hugepages/hugepages-2048kB/nr_hugepages'
```

After boot verify that 512 pages of 2 MiB are available and no 1 GiB pages were reserved. The database reader requires HugePages even without network services. The panel checks the lab override before installing or changing packages.

## Interruption handling

The guest records the operation before writes. After a disconnect refresh the guest status. A running job retains the exclusive lock. An abandoned operation appears as interrupted in the journal. Review the target and confirm again. Resume of setup requires the original plan, the same serials and partition identifiers, readable TrieDB, matching packages, configuration and firewall. An incomplete partition or an unreadable database requires manual inspection. The retry never requests partitioning. A restore retry binds the original image and configuration hashes to the original partition and checks versions. It compares 4 MiB blocks and verifies the whole restored device.

## Rehearsal

1. Run the preview. Mainnet and validator profiles are previews only. Confirm Testnet Full Node to initialize the blank virtual disk and install 0.17.0 and 0.1.0. If setup stopped after initialization, the resume action checks readability before continuing without any partition arguments.
2. Check MF-22. The CLI preserves both packages and node.toml and verifies APT SHA-256 before installing 0.17.1 and 0.1.1. Rollback is limited to the same stopped, unchanged guest before service activation or reboot. Apply again after rolling back.
3. Run diagnostics, make a local copy and verify it. Recovery restores node.toml and differing 4 MiB ranges on the same offline partition. It checks target identity, versions and checksums before writing and verifies the entire partition afterwards. A failed operation can leave a partial restore. Leave the guest offline and use its validated backup to retry. The local image does not replace a separate off-host backup.
4. Compare the guard digest and check service state. Shut down the guest. Inspect the private guest logs in `/var/lib/monad-gui` if an operation fails. Do not publish the state folder or screenshots containing operator data.

From the repository root run `python3 -B -m unittest gui.test_gui` for fixture tests. This suite never opens block devices.
