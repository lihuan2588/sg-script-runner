import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = os.environ.get("RUN_TOKEN", "")
PORT = int(os.environ.get("PORT", "8000"))


def send_json(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "sg-runner/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _authed(self):
        if not TOKEN:
            return True
        return self.headers.get("X-Token", "") == TOKEN

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/":
            send_json(self, {
                "ok": True,
                "service": "sg-script-runner",
                "region": os.environ.get("RENDER_REGION", os.environ.get("RENDER_REGION_NAME", "")),
                "time": int(time.time()),
            })
            return

        if parsed.path == "/ip":
            try:
                with urllib.request.urlopen("https://ipinfo.io/json", timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                data = {"error": str(exc)}
            send_json(self, data)
            return

        if parsed.path == "/ping":
            host = query.get("host", ["api.binance.com"])[0]
            try:
                port = int(query.get("port", ["443"])[0])
            except ValueError:
                port = 443
            start = time.time()
            try:
                with socket.create_connection((host, port), timeout=5):
                    pass
                send_json(self, {"host": host, "port": port, "tcp_ms": round((time.time() - start) * 1000, 1)})
            except Exception as exc:
                send_json(self, {"host": host, "port": port, "error": str(exc)})
            return

        send_json(self, {"error": "not found"}, 404)

    def do_POST(self):
        if not self._authed():
            send_json(self, {"error": "bad token"}, 401)
            return

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            send_json(self, {"error": "bad json"}, 400)
            return

        cmd = (body.get("cmd") or "").strip()
        if not cmd:
            send_json(self, {"error": "empty cmd"}, 400)
            return
        try:
            timeout = min(int(body.get("timeout", 60)), 300)
        except (TypeError, ValueError):
            timeout = 60

        start = time.time()
        try:
            proc = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
            send_json(self, {
                "code": proc.returncode,
                "stdout": proc.stdout[-8000:],
                "stderr": proc.stderr[-4000:],
                "ms": int((time.time() - start) * 1000),
            })
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or ""
            if isinstance(out, bytes):
                out = out.decode("utf-8", errors="replace")
            send_json(self, {"code": -1, "stdout": out[-4000:], "stderr": "timeout", "ms": int((time.time() - start) * 1000)})
        except Exception as exc:
            send_json(self, {"code": -1, "error": str(exc)})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
