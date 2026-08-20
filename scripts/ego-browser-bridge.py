#!/usr/bin/env python3
"""Narrow read-only ego-browser bridge for the Bloomberg Prime Agent.

The guest can request visible page text and metadata only for Bloomberg hosts.
The browser task space and its login state remain host-side.
"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ALLOWED_HOSTS = {"bloomberg.com", "www.bloomberg.com", "assets.bwbx.io"}
MAX_BODY = 16_384
MAX_TEXT = 120_000
MAX_REQUESTS_PER_MINUTE = 30
_recent: list[float] = []


def allowed(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in ALLOWED_HOSTS


def fetch(url: str) -> dict:
    script = f"""
const url = {json.dumps(url)};
const task = await useOrCreateTaskSpace('packeteer-bloomberg-research');
await openOrReuseTab(url, {{ wait: true, timeout: 30 }});
const info = await pageInfo();
const text = await snapshotText();
cliLog(JSON.stringify({{ url: info.url || url, title: info.title || '', text: String(text).slice(0, {MAX_TEXT}) }}));
"""
    completed = subprocess.run(
        ["ego-browser", "nodejs"], input=script, text=True,
        capture_output=True, timeout=45,
        env={**os.environ, "NO_COLOR": "1"},
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-2000:] or "ego-browser failed")
    for line in reversed((completed.stdout + "\n" + completed.stderr).splitlines()):
        try:
            value = json.loads(line)
            if isinstance(value, dict) and "text" in value:
                return value
        except json.JSONDecodeError:
            continue
    raise RuntimeError("ego-browser returned no page payload")


class Handler(BaseHTTPRequestHandler):
    server_version = "PacketeerBloombergBridge/1"

    def respond(self, status: int, value: dict) -> None:
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        global _recent
        if self.path != "/fetch":
            self.respond(404, {"error": "not found"}); return
        now = time.monotonic()
        _recent = [stamp for stamp in _recent if now - stamp < 60]
        if len(_recent) >= MAX_REQUESTS_PER_MINUTE:
            self.respond(429, {"error": "request rate limit exceeded"}); return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY: raise ValueError("invalid request size")
            payload = json.loads(self.rfile.read(length))
            url = payload.get("url") if isinstance(payload, dict) else None
            if not isinstance(url, str) or not allowed(url):
                raise ValueError("only HTTPS Bloomberg URLs are allowed")
            _recent.append(now)
            self.respond(200, {"ok": True, "page": fetch(url)})
        except subprocess.TimeoutExpired:
            self.respond(504, {"error": "browser request timed out"})
        except Exception as error:
            self.respond(502, {"error": str(error)[:1000]})

    def log_message(self, *_args) -> None:
        return


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Bloomberg browser bridge listening on {args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
