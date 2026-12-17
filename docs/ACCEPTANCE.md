# Acceptance checklist for a disposable maintenance host

- Use Ubuntu 24.04 and a blank test drive with no shared mount, validator key or production snapshot. Check recovery console access. Verify package origin and signed release before running as root.
- Test both networks with the matching full-node and validator templates. Keep signing disabled. Verify the selected disk identity, both pinned packages, native ports and login from a second SSH session.
- Repeat on a stopped instance. Preserve custom parameters. Reject changed network, old keys, failed firewall writes, unavailable component, conflicting device, and missing snapshot digest.
- Simulate package interruption before service activation. Compare both restored package versions and configuration hash with baseline. Interrupt the guard, inspect recovery metadata and verify a later service start or reboot blocks rollback.
- Check a stale or malformed registry, broken RPC, unequal chain IDs, empty targets, zero alert rules and telemetry gaps. Do not treat a successful HTTP response as evidence of healthy data.
- Keep the candidate local until these on-host checks pass. Offline fixtures and inspection of extracted packages alone do not qualify a production upgrade.
