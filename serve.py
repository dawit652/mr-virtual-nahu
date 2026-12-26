#!/usr/bin/env python3
"""Local, read-only inspector for the behulusport.com game endpoints.

Run:   python3 serve.py            then open http://localhost:8765
Port:  python3 serve.py 9000

Only the GET endpoints in ENDPOINTS can be reached. It sends no login, launch
or bet requests, and no cookies. Needs Python 3.8+ and nothing else.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = "https://behulusport.com/tg/api"
PAGE = Path(__file__).with_name("index.html")
CACHE_SECONDS = 15

# key: (label, path, kind)
ENDPOINTS = {
    "inout": ("InOut", "/inout/games?initData=", "games"),
    "mancala": ("Mancala", "/mancala/games?limit=200&initData=", "games"),
    "livevegas": ("Live Vegas", "/livevegas/games?initData=", "games"),
    "bingo-lobby": ("Bingo lobby", "/bg/lobby", "data"),
    "bingo-config": ("Bingo config", "/bg/config", "data"),
    "bingo-on": ("Bingo open or closed", "/bg/on", "data"),
    "bingo-winners": ("Bingo winners", "/bg/winners", "data"),
    "bingo-leaders": ("Bingo leaders", "/bg/leaders", "data"),
    "2j": ("2J games", "/2j/games?initData=", "data"),
    "aviator": ("Aviator state", "/aviator/state?initData=", "data"),
    "keno": ("Keno state", "/keno/state?initData=", "data"),
    "new-keno": ("New Keno state", "/new-keno/state?initData=", "data"),
    "fast-keno": ("Fast Keno state", "/fast-keno/state?initData=", "data"),
    "slot": ("Slots state", "/slot/state?initData=", "data"),
    "dice": ("Dice state", "/dice/state?initData=", "data"),
    "spin": ("Spin state", "/spin/state?initData=", "data"),
    "roulette": ("Roulette state", "/roulette/state?initData=", "data"),
    "poker": ("Poker state", "/poker/state?initData=", "data"),
}
_cache = {}


def fetch(key):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    url = BASE + ENDPOINTS[key][1]
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (local inspector)", "Accept": "application/json"})
    start = time.time()
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            status, body = res.status, res.read()
    except urllib.error.HTTPError as err:
        status, body = err.code, err.read()
    except OSError as err:
        return {"url": url, "status": 0, "ms": 0, "bytes": 0, "data": None,
                "error": f"Could not reach the site: {err}"}
    out = {"url": url, "status": status, "ms": round((time.time() - start) * 1000),
           "bytes": len(body), "data": None, "error": None}
    try:
        out["data"] = json.loads(body)
    except ValueError:
        out["error"] = "The response was not JSON"
    _cache[key] = (time.time(), out)
    return out


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/endpoints":
            self.reply(200, [{"key": k, "label": v[0], "path": "/tg/api" + v[1], "kind": v[2]}
                             for k, v in ENDPOINTS.items()])
        elif path.startswith("/api/fetch/") and path[11:] in ENDPOINTS:
            self.reply(200, fetch(path[11:]))
        else:
            self.reply(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        print(self.address_string(), fmt % args)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Inspector running at http://localhost:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped")
