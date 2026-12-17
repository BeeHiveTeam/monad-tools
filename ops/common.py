"""Bounded reads. Never emit RPC bodies, key material or request URLs."""
import json
import math
import os
import re
import subprocess
import urllib.request

CHAINS = {"mainnet": 143, "testnet": 10143}
PACKAGES = ("monad", "monad-services")
SERVICES = ("monad-bft", "monad-execution", "monad-rpc")
CONFIG = "/home/monad/monad-bft/config/node.toml"
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+[0-9A-Za-z.~+-]*")
LOCAL = "http://127.0.0.1:8080"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(*args, timeout=10):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=timeout, env=dict(os.environ, LC_ALL="C"))
    require(p.returncode == 0, f"{args[0]} failed ({p.returncode})")
    return p.stdout.strip()


def read(url, payload=None):
    request = urllib.request.Request(url, data=json.dumps(payload).encode() if payload else None,
                                     headers={"User-Agent": "BeeHive-Monad-Tools/1.0",
                                              "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=7) as r:
        require(r.geturl() == url, "unexpected redirect")
        data = r.read(8_388_609)
        require(len(data) <= 8_388_608, "oversized response")
    return data.decode()


def document(url):
    return json.loads(read(url))


def quantity(method, url=LOCAL):
    obj = json.loads(read(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": []}))
    require(obj.get("id") == 1 and "error" not in obj, "RPC rejected request")
    value = obj.get("result")
    require(isinstance(value, str) and re.fullmatch("0x[0-9a-fA-F]+", value), "bad RPC quantity")
    return int(value, 16)


def network(name):
    if name != "auto":
        return name
    chain = quantity("eth_chainId")
    return next(n for n, c in CHAINS.items() if c == chain)


def finite(value):
    v = float(value)
    require(math.isfinite(v) and v >= 0, "invalid sample")
    return v


def versions():
    result = {}
    for pkg in PACKAGES:
        status, version = run("dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", pkg).split()
        require(status == "installed" and VERSION.fullmatch(version), "invalid package state")
        result[pkg] = version
    return result


def targets(net):
    manifest = document("https://docs.monad.xyz/networks.json")[net]
    result = dict(zip(PACKAGES, (manifest["monad_version"], manifest["monad_services_version"])))
    require(all(VERSION.fullmatch(v) for v in result.values()), "invalid version pair")
    return result
