"""Unprivileged loopback UI. The operator supplies a fixed SSH transport on startup."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from ops import updates


def check_updates(server):
    while True:
        server.tools = updates.report()
        if server.update_stop.wait(updates.DAY):
            break


STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
lock = threading.Lock()
status = dict(busy=False, progress="", error="", state=None, updated=0, revision=0)
LOOPBACK = "127.0.0.1"
LAB_DISK = r"LAB(?:TARGET|DATA[A-Z])[0-9]{4}"
LOCAL_NOTICE = (
    "LOCAL ONLY. Never publish this port or session URL. For remote access use "
    "SSH -L with 127.0.0.1 and the same port on both ends."
)


class LocalPanelServer(ThreadingHTTPServer):
    """Accept only a direct loopback connection or a local TCP forward."""

    def server_bind(self):
        if self.server_address[0] != LOOPBACK:
            raise ValueError("The dashboard can bind only to 127.0.0.1")
        super().server_bind()

    def server_activate(self):
        # Verify the kernel's actual endpoint before listen(), not just the argument.
        address, port = self.socket.getsockname()
        if address != LOOPBACK or port != self.server_port or not port:
            raise ValueError("Unsafe dashboard listener. Refusing to start.")
        self.token = secrets.token_urlsafe(32)
        self.transport = None
        super().server_activate()

    def verify_request(self, request, client_address):
        return (
            client_address[0] == LOOPBACK
            and request.getsockname() == (LOOPBACK, self.server_port)
        )


def check_listener(port):
    """Read the local socket table without connecting to the supplied port."""
    try:
        output = subprocess.run(
            ["ss", "-H", "-ltn", "sport", "=", f":{port}"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout
        endpoints = []
        for line in output.splitlines():
            fields = line.split()
            if len(fields) < 5 or fields[0] != "LISTEN" or not fields[3].endswith(f":{port}"):
                raise ValueError("unexpected socket record")
            endpoints.append(fields[3])
    except (OSError, ValueError, subprocess.SubprocessError):
        print("UNKNOWN: cannot verify the local TCP listener with ss.", file=sys.stderr)
        return 2
    if not endpoints:
        print("UNKNOWN: no TCP listener found on this port.", file=sys.stderr)
        return 2
    if endpoints != [f"{LOOPBACK}:{port}"]:
        print("UNSAFE: expected only one listener on 127.0.0.1. Check the panel and tunnel.", file=sys.stderr)
        return 1
    print(f"OK: {LOOPBACK}:{port} only. This checks the local socket, not external relays.")
    return 0


def parse_request(pairs):
    """Accept only the browser protocol. The guest independently checks live state."""
    req = dict(pairs)
    if len(req) != len(pairs) or not all(isinstance(v, str) for v in req.values()):
        raise ValueError("Duplicate fields or unexpected values")
    action = req.get("action")
    fields = {"action"}
    if action in ("plan", "install"):
        fields.update(("home", "db", "role", "net"))
        if req.get("net") not in ("testnet", "mainnet") or req.get("role") not in ("full", "validator"):
            raise ValueError("Invalid profile")
        home, db = req.get("home", ""), req.get("db", "")
        if not re.fullmatch(LAB_DISK, db) or (home != "system" and not re.fullmatch(LAB_DISK, home)):
            raise ValueError("Invalid lab disks")
        if home == db or (home != "system" and home[-4:] != db[-4:]):
            raise ValueError("Inconsistent lab disks")
        if action == "install":
            fields.add("confirm")
            if (req["net"], req["role"]) != ("testnet", "full") or req.get(
                "confirm"
            ) != f"INSTALL {home} {db}":
                raise ValueError("Invalid install confirmation")
    elif action in ("apply", "rollback", "backup", "restore"):
        fields.add("confirm")
        if not re.fullmatch(action.upper() + " " + LAB_DISK, req.get("confirm", "")):
            raise ValueError("Invalid confirmation")
    elif action not in ("inspect", "check", "verify", "diagnose"):
        raise ValueError("Invalid action")
    if set(req) != fields:
        raise ValueError("Unexpected fields")
    return req


def job(payload, transport):
    result = None
    error = "ВМ не ответила. Проверьте связь и повторно запросите состояние."
    try:
        with subprocess.Popen(
            [transport],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as proc:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.close()
            for line in proc.stdout:
                obj = json.loads(line)
                if "progress" in obj:
                    with lock:
                        status.update(progress=obj["progress"])
                if "error" in obj:
                    error = obj["error"]
                if "state" in obj:
                    result = obj["state"]
            if proc.wait() != 0:
                result = None
    except (OSError, ValueError):
        result = None
    finally:
        with lock:
            if result is not None:
                status.update(state=result, updated=int(time.time()))
            status.update(
                busy=False,
                progress="",
                revision=status["revision"] + 1,
                error="" if result else error,
            )


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def send(self, code, data=b"", mime="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def local_headers(self):
        authority = f"{LOOPBACK}:{self.server.server_port}"
        if self.headers.get_all("Host") != [authority]:
            return False
        for name in self.headers.keys():
            name = name.lower()
            if name in ("forwarded", "via", "x-real-ip", "cf-connecting-ip") or name.startswith("x-forwarded-"):
                return False
        if self.headers.get_all("Origin") not in (None, ["http://" + authority]):
            return False
        return self.headers.get_all("Sec-Fetch-Site") in (None, ["none"], ["same-origin"])

    def authenticated(self):
        auth = self.headers.get_all("Authorization", [])
        return len(auth) == 1 and secrets.compare_digest(
            auth[0].encode(), ("Bearer " + self.server.token).encode()
        )

    def do_GET(self):
        if not self.local_headers():
            return self.send(403)
        if self.path in STATIC:
            name, mime = STATIC[self.path]
            return self.send(200, (HERE / name).read_bytes(), mime)
        if self.path != "/api" or not self.authenticated():
            return self.send(403)
        with lock:
            data = json.dumps(
                dict(status, readOnly=self.server.transport is None, tools=getattr(self.server, "tools", None))
            ).encode()
        self.send(200, data, "application/json")

    def do_POST(self):
        if (
            not self.local_headers()
            or self.server.transport is None
            or self.path != "/api"
            or not self.authenticated()
            or self.headers.get("Origin") != "http://" + self.headers["Host"]
            or self.headers.get_all("Content-Type") != ["application/json"]
            or "Transfer-Encoding" in self.headers
            or len(self.headers.get_all("Content-Length", [])) != 1
        ):
            return self.send(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 1024:
                return self.send(400)
            body = self.rfile.read(size)
            if len(body) != size:
                return self.send(400)
            req = json.loads(body, object_pairs_hook=parse_request)
            if not isinstance(req, dict):
                return self.send(400)
        except ValueError:
            return self.send(400)
        with lock:
            if status["busy"]:
                return self.send(409)
            status.update(busy=True, error="", progress="Проверка профиля и связи с ВМ")
            threading.Thread(target=job, args=(req, self.server.transport), daemon=True).start()
        self.send(202)


def serve(argv=None):
    parser = argparse.ArgumentParser(prog="monad-tools gui", description=__doc__, epilog=LOCAL_NOTICE)
    parser.add_argument("--offline", action="store_true", help="disable the daily Monad Tools update feed")
    parser.add_argument(
        "transport", nargs="?", type=Path, help="private SSH adapter to the disposable lab VM"
    )
    parser.add_argument(
        "--check", type=int, metavar="PORT",
        help="Linux: check the local listening address with ss, without starting the dashboard",
    )
    args = parser.parse_args(argv)
    if args.check is not None:
        if args.transport or not 1 <= args.check <= 65535:
            parser.error("--check expects a port from 1 to 65535 and no lab adapter")
        return check_listener(args.check)
    p = args.transport.resolve(strict=True) if args.transport else None
    if os.geteuid() == 0 or (
        p is not None
        and (
            not p.is_file()
            or p.stat().st_uid != os.geteuid()
            or p.stat().st_mode & 0o022
            or not os.access(p, os.X_OK)
        )
    ):
        parser.error(
            "Use an unprivileged account and a private, operator-owned transport executable"
        )
    with LocalPanelServer((LOOPBACK, 0), Handler) as server:
        server.tools = None
        server.update_stop = threading.Event()
        if args.offline or updates.offline():
            server.tools = updates.report(disabled=True)
        else:
            threading.Thread(target=check_updates, args=(server,), daemon=True).start()
        server.transport = str(p) if p else None
        print(LOCAL_NOTICE, file=sys.stderr, flush=True)
        print(f"http://{LOOPBACK}:{server.server_port}/#{server.token}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
        finally:
            server.update_stop.set()


if __name__ == "__main__":
    raise SystemExit(serve())
