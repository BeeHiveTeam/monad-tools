"""Offline Monad Tools viewer. Create a report with the unprivileged CLI on the node."""

import argparse
from pathlib import Path
import subprocess
import json
import os
import re
import time
import math
import urllib.request
import urllib.parse

HERE = Path(__file__).resolve().parent
CLI = None


def cli(*args):
    try:
        result = subprocess.run(
            [CLI, *args],
            capture_output=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LC_ALL": "C",
                "LANG": "C",
                "HOME": str(Path.home()),
            },
        )
        r = json.loads(result.stdout)
        if isinstance(r, dict) and "error" not in r:
            return r
    except (OSError, subprocess.TimeoutExpired, ValueError):
        pass
    print(f"No usable output: {args[0]}")
    return {}


def metrics(end):
    names = {
        "p50": "monad_state_vote_delay_ready_after_timer_start_p50_ms",
        "p99": "monad_state_vote_delay_ready_after_timer_start_p99_ms",
        "peers": "monad_peer_disc_num_peers",
        "sessions": "monad_wireauth_udp_state_transport_sessions",
    }
    data = {}
    for k, n in names.items():
        try:
            q = urllib.parse.urlencode(
                {"query": n + '{job="monad-bft"}[24h]', "time": end, "timeout": "3s"}
            )
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                "http://127.0.0.1:9090/api/v1/query?" + q, timeout=5
            ) as f:
                results = json.loads(f.read(1_000_000))["data"]["result"]
            if len(results) != 1:
                continue
            # One real sample per minute, no fabricated zeros or interpolation.
            samples = {}
            for ts, v in results[0]["values"]:
                value = float(v)
                if math.isfinite(value) and value >= 0 and end - 86400 <= ts <= end:
                    samples[int(ts) // 60] = [int(ts), value]
            data[k] = list(samples.values())
        except (OSError, ValueError, TypeError, KeyError):
            pass
    return data


def local(method, args):
    r = urllib.request.Request(
        "http://127.0.0.1:8080/",
        data=json.dumps(dict(jsonrpc="2.0", id=16, method=method, params=args)).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=4) as f:
            obj = json.loads(f.read(2000000))
        if obj.get("id") != 16:
            return None, "unknown"
        if "error" in obj:
            err = obj["error"]
            if err.get("code") == -32602 and "not available" in err.get("message", "").lower():
                return None, "unavailable"
            return None, "unknown"
        value = obj["result"]
        return value, "missing" if value is None else "ok"
    except (OSError, KeyError, AttributeError, TypeError, ValueError):
        return None, "unknown"


def ntpsec():
    def check(*args):
        return subprocess.check_output(
            args,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"},
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        ).strip()

    try:
        if check("systemctl", "is-active", "ntpsec.service") != "active":
            return None
        synced = check("timedatectl", "show", "-p", "NTPSynchronized", "--value") == "yes"
        peer = next(x.split() for x in check("ntpq", "-pn").splitlines() if x.startswith("*"))
        if not (len(peer) == 10 and 1 <= int(peer[2]) <= 15 and int(peer[6], 8) > 0):
            return None
        delta = float(peer[8])
        if math.isfinite(delta):
            return dict(synced=synced, offset=delta)
    except (OSError, ValueError, subprocess.SubprocessError, StopIteration):
        pass
    return None


def probe_history(height):
    probes = []
    # Read a single native balance at the public staking precompile. Do not store the balance.
    for depth in [10, 1000, 100000, 1000000, 2000000, 3000000, 5000000, 10000000]:
        h = height - depth
        if h < 0:
            continue
        b, bs = local("eth_getBlockByNumber", [hex(h), False])
        t = None
        if bs == "ok":
            try:
                if int(b["number"], 16) != h or not re.fullmatch("0x[0-9a-fA-F]{64}", b["hash"]):
                    raise ValueError
                t = int(b["timestamp"], 16)
                if not 0 < t < time.time() + 60:
                    raise ValueError
            except (TypeError, KeyError, ValueError):
                bs = "unknown"
                t = None
        balance, ss = local(
            "eth_getBalance", ["0x0000000000000000000000000000000000001000", hex(h)]
        )
        if ss == "ok" and not re.fullmatch("0x[0-9A-Fa-f]+", str(balance)):
            ss = "unknown"
        probes.append(dict(depth=depth, height=h, header=bs, state=ss, ts=t))
        time.sleep(0.12)
    return probes


def commit_counts(end):
    query = 'monad_state_consensus_events_commit_block{job="monad-bft"}[7300s]'
    url = "http://127.0.0.1:9090/api/v1/query?" + urllib.parse.urlencode(
        {"query": query, "time": end, "timeout": "3s"}
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=5) as f:
            rows = json.loads(f.read(1000000))["data"]["result"]
        if len(rows) != 1:
            return [None, None]
        data = [(float(t), int(v)) for t, v in rows[0]["values"]]
        return [diff(data, stop) for stop in [end, end - 3600]]
    except (TypeError, ValueError, KeyError, OSError):
        return [None, None]


def diff(data, end):
    values = [(t, v) for t, v in data if end - 3645 <= t <= end]
    if not values:
        return None
    before = [i for i, (t, v) in enumerate(values) if t <= end - 3600]
    if not before or end - values[-1][0] > 45:
        return None
    values = values[before[-1] :]
    if len(values) < 2 or any(
        not 0 < t2 - t1 <= 45 or v2 < v1 for (t1, v1), (t2, v2) in zip(values, values[1:])
    ):
        return None
    return values[-1][1] - values[0][1]


def collect(net, validator, name):
    report = {"name": name, "network": net, "id": validator}
    for cmd, opt in [
        ("performance", ("--minutes", "60")),
        ("network", ("--minutes", "60")),
        ("recovery", ("--check",)),
        ("security", ()),
        ("vdp", ("--network", net, "--validator", str(validator))),
        ("upgrade", ("--check", "--network", net)),
    ]:
        if cmd == "vdp" and validator is None:
            continue
        d = cli(cmd, *opt)
        if cmd in ("network", "performance"):
            if d.get("chain_id") != {"testnet": 10143, "mainnet": 143}[net]:
                raise SystemExit(
                    "Check the local node and selected network before making a snapshot."
                )
        if cmd == "vdp":
            d = {
                k: d[k]
                for k in (
                    "published_at",
                    "source_age_s",
                    "expected_version",
                    "registry_vdp",
                    "consensus",
                    "has_metrics",
                    "in_sync",
                    "proposing",
                    "rotation",
                    "compliance",
                    "commission_pct",
                )
                if k in d
            }
        if cmd == "upgrade":
            d = {
                **{k: d.get(k, {}) for k in ("installed", "recommended")},
                "blockers": len(d["blockers"]) if "blockers" in d else None,
            }
        report["net" if cmd == "network" else cmd] = d
    report["node_only"] = validator is None
    if validator is None:
        report["history"] = probe_history(report["net"]["height"])
        report["syncing"] = local("eth_syncing", [])[0]
        report["syncing"] = (
            False
            if report["syncing"] is False
            else True if isinstance(report["syncing"], dict) else None
        )
        a, b = commit_counts(report["performance"]["until"])
        report["performance"]["current"]["commits"] = a
        report["performance"]["previous"]["commits"] = b
    report["doctor"] = []
    for section in ("monad", "hardware", "os", "security"):
        data = cli(
            "doctor",
            "--quick",
            "--json",
            "--section",
            section,
            "--mode",
            "fullnode" if validator is None else "auto",
        )
        for chk in data.get("checks", []):
            # Do not expose the raw messages, disk names, suggested shell commands or host identity.
            code = re.sub(r"\.nvme[0-9]+n[0-9]+$", "", chk["name"])
            if re.fullmatch("[a-z0-9_.-]{1,64}", code) and chk["status"] in (
                "PASS",
                "WARN",
                "SKIP",
                "FAIL",
                "INFO",
            ):
                report["doctor"].append([section, code, chk["status"]])
    report["ntpsec"] = ntpsec()
    report["ts"] = int(time.time())
    report["series"] = metrics(report["ts"])
    return report


def build(report, output):
    with output.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=True, allow_nan=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tools", type=Path, default=HERE.parent)
    parser.add_argument("--network", choices=["testnet", "mainnet"], required=True)
    role = parser.add_mutually_exclusive_group(required=True)
    role.add_argument("--validator", type=int)
    role.add_argument("--node", action="store_true")
    parser.add_argument("--name", type=str, default="Monad")
    parser.add_argument("--out", type=Path, default=Path("monad-report.json"))
    args = parser.parse_args()
    if (
        not re.fullmatch(r"[\w .-]{1,40}", args.name)
        or (args.validator is not None and args.validator <= 0)
        or os.geteuid() == 0
    ):
        raise SystemExit("Use a normal account, a positive validator ID and a short label.")
    os.umask(0o077)
    CLI = (args.tools / "monad-tools").resolve(strict=True)
    build(collect(args.network, args.validator, args.name), args.out)
