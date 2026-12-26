#!/usr/bin/env python3
"""Local, read-only inspector for the behulusport.com game endpoints.

Run:      python3 serve.py            then open http://localhost:8765
Sign in:  python3 serve.py --login    asks for your phone and password here
Port:     python3 serve.py 9000

With --login the password goes only to behulusport.com. The password and the
session are never written to disk or shown, and Ctrl+C signs out. Signed in,
"Open game" asks the site for that game's address and opens it in your browser.
There is no code here that places a bet. Needs Python 3.8+ and nothing else.
"""
import getpass
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.parse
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
# provider: (launch path, name of the game id parameter)
LAUNCH = {
    "inout": ("/inout/launch", "gameMode"),
    "mancala": ("/mancala/launch", "gameId"),
    "livevegas": ("/livevegas/launch", "gameId"),
    "2j": ("/2j/launch", "gameId"),
}
HEADERS = {"User-Agent": "Mozilla/5.0 (local inspector)", "Accept": "application/json"}
_cache = {}
_signed_in = False


class SameSiteRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect that leaves the site."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(BASE.split("/tg/")[0] + "/"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# Holds the session cookie in memory only.
_opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), SameSiteRedirects())


def call(path, body=None):
    """Return (status, bytes). A body makes it a POST. Raises OSError if unreachable."""
    headers = dict(HEADERS)
    if body is not None:
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=body, headers=headers)
    try:
        with _opener.open(req, timeout=30) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def parse(body):
    try:
        data = json.loads(body)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def login():
    global _signed_in
    print("Sign in to behulusport.com. The password stays hidden while you type.")
    for _ in range(3):
        phone = input("Phone: ").strip()
        password = getpass.getpass("Password: ")
        try:
            status, body = call("/web-login", {"initData": "", "phone": phone, "password": password})
        except OSError as err:
            sys.exit(f"Could not reach the site: {err}")
        if status == 200 and not parse(body).get("error"):
            _signed_in = True
            print("Signed in.")
            return
        print("Sign-in failed:", parse(body).get("error") or f"HTTP {status}")
    sys.exit("Stopped after 3 tries, so the account is not locked by accident.")


def launch(provider, game_id):
    """Return (url, error) for one game."""
    path, param = LAUNCH[provider]
    query = urllib.parse.urlencode({param: game_id, "initData": ""})
    try:
        status, body = call(f"{path}?{query}")
    except OSError as err:
        return None, f"Could not reach the site: {err}"
    url = parse(body).get("url")
    if isinstance(url, str) and url.startswith("/"):
        url = urllib.parse.urljoin(BASE, url)
    if status == 200 and isinstance(url, str) and url.startswith("https://"):
        return url, None
    return None, str(parse(body).get("error") or f"The site did not return a game address (HTTP {status})")


def fetch(key):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    url = BASE + ENDPOINTS[key][1]
    start = time.time()
    try:
        status, body = call(ENDPOINTS[key][1])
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
        path, _, query = self.path.partition("?")
        port = self.server.server_address[1]
        # Other websites must not reach this server through your browser.
        if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
            self.reply(403, {"error": "wrong host"})
        elif path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/endpoints":
            self.reply(200, [{"key": k, "label": v[0], "path": "/tg/api" + v[1], "kind": v[2]}
                             for k, v in ENDPOINTS.items()])
        elif path == "/api/session":
            self.reply(200, {"signed_in": _signed_in})
        elif path.startswith("/open/") and path[6:] in LAUNCH:
            self.open_game(path[6:], urllib.parse.parse_qs(query).get("id", [""])[0])
        elif path.startswith("/api/fetch/") and path[11:] in ENDPOINTS:
            self.reply(200, fetch(path[11:]))
        else:
            self.reply(404, {"error": "not found"})

    def open_game(self, provider, game_id):
        if self.headers.get("Sec-Fetch-Site") != "same-origin":
            return self.reply(403, {"error": "open games from the inspector page"})
        if not _signed_in or not game_id:
            return self.reply(400, {"error": "start serve.py with --login first"})
        url, error = launch(provider, game_id)
        if error:
            return self.reply(502, ("Could not open the game: " + error).encode(), "text/plain; charset=utf-8")
        self.send_response(302)
        self.send_header("Location", url)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, fmt, *args):
        print(self.address_string(), fmt % args)


def main():
    args = sys.argv[1:]
    want_login = "--login" in args
    ports = [a for a in args if a != "--login"]
    port = int(ports[0]) if ports else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    try:
        if want_login:
            login()
        print(f"Inspector running at http://localhost:{port}  (Ctrl+C to stop)")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        if _signed_in:
            try:
                status, _ = call("/web-logout", {})
                print("Signed out." if status == 200 else f"Sign-out returned HTTP {status}.")
            except OSError:
                print("Could not reach the site to sign out.")


if __name__ == "__main__":
    main()
