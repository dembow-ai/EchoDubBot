#!/usr/bin/env python3
"""Receive one file and store it with croc. Internal Boxd worker service."""
import base64
import hmac
import json
import os
import re
import secrets
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SECRET = os.environ.get("ECHO_DUB_CROC_WORKER_SECRET", "").strip()
CROC_BIN = os.environ.get("ECHO_DUB_CROC_BIN", "/usr/local/bin/croc").strip()
CROC_STORE_URL = os.environ.get("ECHO_DUB_CROC_STORE_URL", "").strip()
CROC_STORE_PUBLIC_URL = os.environ.get("ECHO_DUB_CROC_STORE_PUBLIC_URL", "").strip()
WORK_DIR = Path(os.environ.get("ECHO_DUB_CROC_WORKER_DIR", "/tmp/echodub-croc"))
MAX_BYTES = int(os.environ.get("ECHO_DUB_CROC_WORKER_MAX_BYTES", str(1024**3)))
PORT = int(os.environ.get("ECHO_DUB_CROC_WORKER_PORT", "8099"))
BROWSER_RE = re.compile(r"https?://[^\s/]+/s/\S+")
CLI_RE = re.compile(r"croc-store-v1\.\S+")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 1800

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ok": True})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/store":
            self._json(404, {"ok": False, "error": "not found"})
            return
        supplied = self.headers.get("X-Croc-Secret", "")
        if not SECRET or not hmac.compare_digest(supplied, SECRET):
            self._json(403, {"ok": False, "error": "forbidden"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BYTES:
            self._json(413, {"ok": False, "error": "file size not allowed"})
            return
        token = (self.headers.get("X-Croc-Token") or secrets.token_hex(6)).strip()
        if not re.fullmatch(r"[0-9a-f]{12}", token):
            token = secrets.token_hex(6)
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        target = WORK_DIR / f"{token}.bin"
        remaining = length
        try:
            with open(target, "wb") as handle:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    handle.write(chunk)
                    remaining -= len(chunk)
        except OSError as exc:
            self._json(500, {"ok": False, "error": f"write failed: {type(exc).__name__}"})
            return
        if remaining != 0:
            target.unlink(missing_ok=True)
            self._json(400, {"ok": False, "error": "incomplete upload"})
            return

        try:
            args = [
                CROC_BIN,
                "--yes",
                "--ignore-stdin",
                "store",
                "--downloads",
                "3",
                "--expiration",
                "1d",
            ]
            if CROC_STORE_URL:
                args.extend(["--url", CROC_STORE_URL])
            args.append(str(target))
            proc = subprocess.run(args,
                capture_output=True,
                text=True,
                timeout=1800,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._json(500, {"ok": False, "error": type(exc).__name__})
            return
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        browser = BROWSER_RE.search(output)
        cli = CLI_RE.search(output)
        if proc.returncode != 0 or not browser or not cli:
            self._json(
                502,
                {
                    "ok": False,
                    "error": "croc store failed",
                    "detail": output[-1000:],
                },
            )
            return
        try:
            target.unlink()
        except OSError:
            pass
        browser_url = browser.group(0)
        cli_token = cli.group(0)
        if CROC_STORE_PUBLIC_URL and CROC_STORE_URL:
            browser_url = browser_url.replace(CROC_STORE_URL, CROC_STORE_PUBLIC_URL, 1)
            origin = base64.urlsafe_b64encode(
                CROC_STORE_PUBLIC_URL.encode()
            ).decode().rstrip("=")
            cli_token = re.sub(
                r"^croc-store-v1\.[^.]+",
                f"croc-store-v1.{origin}",
                cli_token,
                count=1,
            )
        self._json(
            200,
            {
                "ok": True,
                "browser": browser_url,
                "cli": cli_token,
                "bytes": length,
                "token": token,
            },
        )

    def log_message(self, fmt, *args):
        print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {fmt % args}", flush=True)


def main():
    if not SECRET:
        raise SystemExit("ECHO_DUB_CROC_WORKER_SECRET is not set")
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    for old in WORK_DIR.glob("*.bin"):
        try:
            if old.stat().st_mtime < time.time() - 172800:
                old.unlink()
        except OSError:
            pass
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    Server(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
