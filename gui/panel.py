"""Unprivileged loopback UI. The operator supplies a fixed SSH transport on startup."""

import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
lock = threading.Lock()
status = dict(busy=False, progress="", error="", state=None, updated=0, revision=0)
token = secrets.token_urlsafe(32)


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
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self):
        return self.headers.get_all("Host") == ["127.0.0.1:" + str(self.server.server_port)]

    def authenticated(self):
        return self.host_ok() and secrets.compare_digest(
            self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()
        )

    def do_GET(self):
        if not self.host_ok():
            return self.send(403)
        if self.path in STATIC:
            name, mime = STATIC[self.path]
            return self.send(200, (HERE / name).read_bytes(), mime)
        if self.path != "/api" or not self.authenticated():
            return self.send(403)
        with lock:
            data = json.dumps(
                dict(status, readOnly=getattr(self.server, "transport", False) is None)
            ).encode()
        self.send(200, data, "application/json")

    def do_POST(self):
        if (
            getattr(self.server, "transport", False) is None
            or self.path != "/api"
            or not self.authenticated()
            or self.headers.get("Origin") != "http://" + self.headers["Host"]
            or self.headers.get("Content-Type") != "application/json"
            or self.headers.get("Transfer-Encoding")
        ):
            return self.send(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 1024:
                return self.send(400)
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict) or any(not isinstance(v, str) for v in req.values()):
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
    parser = argparse.ArgumentParser(prog="monad-tools gui", description=__doc__)
    parser.add_argument(
        "transport", nargs="?", type=Path, help="private SSH adapter to the disposable lab VM"
    )
    args = parser.parse_args(argv)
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
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.transport = str(p) if p else None
        print(f"http://127.0.0.1:{server.server_port}/#{token}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    serve()
