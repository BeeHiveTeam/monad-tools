"""Read-only diagnostics for the local node and public validator registry."""
import json
import os
import subprocess
import stat
import time
import tomllib
import urllib.parse
from decimal import Decimal
from pathlib import Path

from .common import CHAINS, CONFIG, SERVICES, document, finite, network, quantity, read, require, run


def registry(doc, net, vid, now):
    require(doc["network"] == net and str(doc["chain_id"]) == str(CHAINS[net]), "network mismatch")
    times = set()
    for p, f in (("published_at_epoch", "fetched_at_epoch"), ("published_at_ts", "generated_at_ts")):
        if p in doc or f in doc:
            a, b = doc[p], doc[f]
            require(type(a) is int and type(b) is int and 0 < b <= a <= now + 60, "invalid times")
            times.add((a, b))
    require(len(times) == 1, "ambiguous timestamps")
    pub, fetched = times.pop()
    require(now - fetched <= 1200, "registry older than 20 minutes")
    rows = doc["validators"]
    require(isinstance(rows, list) and len(rows) == doc["count"], "truncated snapshot")
    matches = [r for r in rows if type(r["id"]) is int and r["id"] == vid]
    require(len(matches) == 1, "validator absent or duplicated")
    row = matches[0]
    info, stake, metrics = row["validator_info"] or {}, row["staking"], row["metrics"]
    c = row["compliance"]
    require(c["status"] in ("green", "amber", "red", "dark"), "unknown compliance")
    for value in [info.get("vdp"), info.get("has_info"), metrics.get("has_metrics"),
                  metrics.get("in_sync"), stake.get("in_consensus")]:
        require(value is None or type(value) is bool, "invalid flag")
    raw = str(stake["commission"])
    require(raw.isdigit() and int(raw) <= 10**18, "invalid commission")
    fee = Decimal(raw) / Decimal(10**16)
    return dict(network=net, validator=vid, source_age_s=max(0, int(now - fetched)),
                published_at=pub, expected_version=doc.get("expected_version"),
                registry_vdp=info.get("vdp"), metadata=info.get("has_info"),
                consensus=stake.get("in_consensus"), has_metrics=metrics.get("has_metrics"),
                in_sync=metrics.get("in_sync"), proposing=metrics.get("proposing_status"),
                rotation=row["rotation"].get("window"), compliance=c["status"],
                reasons=[r["code"] for r in c["reasons"]], commission_pct=str(fee),
                commission_within_15_pct=fee <= 15, foundation_delegation=None, flags=None,
                manual_review=["external RPC use", "operator eligibility", "official performance history"])


def vdp(args):
    net = network(args.network)
    url = "https://bucket.monadinfra.com/validator-data/" + net + ".json"
    return registry(document(url), net, args.validator, time.time())


EVENT = "monad_state_consensus_events_"
PERFORMANCE = {
    "votes_created": EVENT + "created_vote", "proposals_created": EVENT + "creating_proposal",
    "rounds_qc": EVENT + "enter_new_round_qc", "rounds_tc": EVENT + "enter_new_round_tc",
    "local_timeouts": EVENT + "local_timeout",
}
DROPS = {
    "wireauth_buffer_drops": "monad_wireauth_udp_initiator_messages_dropped_from_buffer",
    "udp_egress_drops": "monad_dataplane_udp_total_egress_messages_dropped",
    "tcp_egress_drops": "monad_dataplane_tcp_total_egress_messages_dropped",
    "incompatible_chunks": "monad_raptorcast_chunks_dropped_incompatible_version",
}
GAUGES = {
    "discovered_peers": "monad_peer_disc_num_peers",
    "live_sessions": "monad_wireauth_udp_state_transport_sessions",
    "upstream": "monad_peer_disc_num_upstream_validators",
    "vote_delay_p99_ms": "monad_state_vote_delay_ready_after_timer_start_p99_ms",
    "self_stake_bps": "monad_state_node_state_self_stake_bps",
}


def delta(samples, start, end):
    # A scrape gap or reset invalidates the interval instead of inventing a rate.
    if len(samples) < 2:
        return None
    points = [(float(t), finite(v)) for t, v in samples]
    if not (start <= points[0][0] <= start + 45 and end - 45 <= points[-1][0] <= end):
        return None
    for (a, x), (b, y) in zip(points, points[1:]):
        if not 0 < b - a <= 45 or y < x:
            return None
    return points[-1][1] - points[0][1]


def window(keys, seconds, end):
    # Use raw samples. Prometheus increase() extrapolates fractional event counts.
    pattern = "|".join(keys.values())
    query = '{job="monad-bft",__name__=~"' + pattern + '"}[' + str(seconds) + "s]"
    url = "http://127.0.0.1:9090/api/v1/query?" + urllib.parse.urlencode(dict(query=query, time=end))
    reply = document(url)
    require(reply["status"] == "success" and reply["data"]["resultType"] == "matrix", "Prometheus unavailable")
    rows = reply["data"]["result"]
    result = {}
    for key, name in keys.items():
        sets = [row["values"] for row in rows if row["metric"]["__name__"] == name]
        result[key] = delta(sets[0], end - seconds, end) if len(sets) == 1 else None
    return result


def gauges(text):
    result = {}
    for key, name in GAUGES.items():
        values = [line.rsplit("}", 1)[-1].split()[0] if "}" in line else line.split()[1]
                  for line in text.splitlines() if line.startswith((name+" ", name+"{"))]
        result[key] = finite(values[0]) if len(values) == 1 else None
    return result


def udp():
    lines = [s.split()[1:] for s in Path("/proc/net/snmp").read_text().splitlines() if s.startswith("Udp:")]
    require(len(lines) == 2 and len(lines[0]) == len(lines[1]), "UDP counters unavailable")
    return {k: int(v) for k, v in zip(*lines) if k in ("InErrors", "RcvbufErrors", "SndbufErrors", "NoPorts")}


def analyze(args):
    now = int(time.time())
    latency = time.monotonic()
    chain = quantity("eth_chainId")
    height = quantity("eth_blockNumber")
    latency = round((time.monotonic() - latency) * 1000, 2)
    require(chain in CHAINS.values(), "unknown chain")
    result = dict(chain_id=chain, height=height, two_local_rpc_calls_ms=latency,
                  window_seconds=args.minutes * 60, until=now)
    result["gauges"] = gauges(read("http://127.0.0.1:9143/metrics"))
    keys = PERFORMANCE if args.command == "performance" else DROPS
    if keys is DROPS:
        result["host_udp_since_boot"] = udp()
    for label, end in (("current", now), ("previous", now-args.minutes*60)):
        counts = window(keys, args.minutes*60, end)
        if keys is PERFORMANCE:
            rounds = [counts[k] for k in ("rounds_qc", "rounds_tc")]
            total = None if None in rounds else sum(rounds)
            for key in ("votes_created", "local_timeouts"):
                counts[key+"_per_100_observed_rounds"] = (
                    round(100*counts[key]/total, 3) if total and counts[key] is not None else None)
        result[label] = counts
    result["missing_or_reset"] = [key for key in keys if any(result[k][key] is None for k in ("current","previous"))]
    return result


def security(args):
    # Report classifications only, never file contents or address lists.
    result = {}
    for name, path in (("config", CONFIG), ("environment", "/home/monad/.env")):
        try:
            mode = os.lstat(path).st_mode
            result[name+"_permissions"] = (stat.S_ISREG(mode) and not mode & (0o022 if name=="config" else 0o077))
        except OSError:
            result[name+"_permissions"] = None
    try:
        with open(CONFIG, "rb") as fd:
            cfg = tomllib.load(fd)
        result["known_network"] = cfg.get("network_name") in CHAINS
        result["removed_key_absent"] = "deterministic_raptorcast_rollout" not in json.dumps(cfg)
    except (ValueError, OSError):
        result["known_network"] = result["removed_key_absent"] = None
    try:
        first = run("ufw", "status").partition("\n")[0]
        result["ufw_active"] = {"Status: active": True, "Status: inactive": False}.get(first)
    except (OSError, ValueError, subprocess.SubprocessError):
        result["ufw_active"] = None
    try:
        listeners = [line.split() for line in run("ss", "-H", "-ltn").splitlines()]
        require(all(len(row) >= 5 and row[0] == "LISTEN" and ":" in row[3] for row in listeners),
                "unknown socket table")
    except (OSError, ValueError, subprocess.SubprocessError):
        listeners = None
    for port in (8080, 8081, 9143, 9144, 9145):
        if listeners is None:
            result["bind_"+str(port)] = None
            continue
        addrs = [row[3].rsplit(":", 1)[0] for row in listeners if row[3].endswith(":"+str(port))]
        result["bind_"+str(port)] = ("absent" if not addrs else
            "loopback" if all(a in ("127.0.0.1", "[::1]") for a in addrs) else "check firewall allowlist")
    for port in (9143, 9144, 9145):
        if result["bind_"+str(port)] not in (None, "absent"):
            try:
                body = read("http://127.0.0.1:"+str(port)+"/metrics")
                prefix = {9143:"monad_node_",9144:"monad_rpc_",9145:"monad_"}[port]
                result["native_"+str(port)] = any(s.startswith(prefix) for s in body.splitlines())
            except (OSError, ValueError):
                result["native_"+str(port)] = None
    return result

def verdict(report):
    """Strict local policy. An external listener needs independent firewall review."""
    failures, unknown = [], []
    for name in ("config_permissions", "environment_permissions", "known_network", "removed_key_absent"):
        if report.get(name) is False:
            failures.append(name)
        elif report.get(name) is not True:
            unknown.append(name)
    if report.get("ufw_active") is not True:
        # Other firewalls may exist. Do not assert that the host is unprotected.
        unknown.append("ufw_active")
    for port in (8080, 8081, 9143, 9144, 9145):
        bind = "bind_" + str(port)
        if report.get(bind) not in ("absent", "loopback"):
            unknown.append(bind)
        if port >= 9143 and report.get(bind) == "loopback":
            key = "native_" + str(port)
            if report.get(key) is False:
                failures.append(key)
            elif report.get(key) is not True:
                unknown.append(key)
    return dict(report, blockers=failures, unknown=unknown,
                status="fail" if failures else "unknown" if unknown else "pass")
