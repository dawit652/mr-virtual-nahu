#!/usr/bin/env python3
"""Local, read-only inspector for the behulusport.com game endpoints.

Run:      python3 serve.py            then open http://localhost:8765
Sign in:  python3 serve.py --login    asks for your phone and password here
Remember: python3 serve.py --remember asks once, then signs in by itself (Windows)
Forget:   python3 serve.py --forget   deletes the remembered sign-in
Port:     python3 serve.py 9000

The password goes only to behulusport.com and is never shown. It is written to
disk only with --remember: Windows encrypts it for your Windows account, in
%LOCALAPPDATA%\\game-inspector, outside this folder. Anyone using your Windows
account could use it. The session is never saved, and Ctrl+C signs out. Signed in,
"Play here" asks the site for that game's address and shows the game in the page.
There is no code here that places a bet. Needs Python 3.8+ and nothing else.
"""
import ctypes
import ctypes.wintypes
import getpass
import http.cookiejar
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = "https://behulusport.com/tg/api"
PAGE = Path(__file__).with_name("index.html")
CACHE_SECONDS = 15

# Golden War: the lobby of every downloaded game, at /golden-war. Its pictures
# come from the by-url store that tools/fetch_game_assets.py fills, and only by
# exact stored name (the sha1 of the file's address plus its extension), so this
# route cannot be walked to any other file on the PC.
GOLDEN_WAR = Path(__file__).with_name("golden-war")
ASSET_STORE = Path(__file__).with_name("assets") / "_by-url"
ASSET_NAME = re.compile(r"^[0-9a-f]{40}(\.[A-Za-z0-9]{1,12})?$")
ASSET_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".avif": "image/avif", ".gif": "image/gif",
               ".svg": "image/svg+xml"}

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
_relogin_lock = threading.Lock()
_last_relogin = 0.0


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def windows_crypt(name, data):
    """Encrypt or decrypt for the current Windows user (CryptProtectData/CryptUnprotectData)."""
    func = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    func.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.wintypes.DWORD, ctypes.POINTER(Blob)]
    func.restype = ctypes.wintypes.BOOL
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    source, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):  # 1: no dialogs
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


def saved_path():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "game-inspector" / "login.bin"


def load_saved():
    """Return the remembered (phone, password), or None."""
    if sys.platform != "win32" or not saved_path().exists():
        return None
    try:
        phone, password = json.loads(windows_crypt("CryptUnprotectData", saved_path().read_bytes()))
        return phone, password
    except (OSError, ValueError):
        print("The remembered sign-in could not be read.")
        return None


def save(phone, password):
    if sys.platform != "win32":
        print("Remembering works on Windows only, so nothing was saved.")
        return
    try:
        secret = windows_crypt("CryptProtectData", json.dumps([phone, password]).encode())
        saved_path().parent.mkdir(parents=True, exist_ok=True)
        saved_path().write_bytes(secret)
        print("Remembered. Next time it signs in by itself. To undo: serve.py --forget")
    except OSError as err:
        print(f"Signed in, but could not remember it: {err}")


def forget():
    if saved_path().exists():
        saved_path().unlink()
        print("Forgot the remembered sign-in.")
    else:
        print("There was no remembered sign-in.")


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


def sign_in(phone, password):
    """Return None when signed in, or the reason it failed. Raises OSError if unreachable."""
    global _signed_in
    status, body = call("/web-login", {"initData": "", "phone": phone, "password": password})
    if status == 200 and not parse(body).get("error"):
        _signed_in = True
        return None
    return parse(body).get("error") or f"HTTP {status}"


def login(remember):
    try:
        saved = load_saved()
        if saved:
            error = sign_in(*saved)
            if not error:
                print("Signed in with the remembered sign-in.")
                return
            print("The remembered sign-in did not work:", error)
        print("Sign in to behulusport.com. The password stays hidden while you type.")
        for _ in range(3):
            phone = input("Phone: ").strip()
            password = getpass.getpass("Password: ")
            error = sign_in(phone, password)
            if not error:
                print("Signed in.")
                if remember:
                    save(phone, password)
                return
            print("Sign-in failed:", error)
    except OSError as err:
        sys.exit(f"Could not reach the site: {err}")
    sys.exit("Stopped after 3 tries, so the account is not locked by accident.")


def call_signed_in(path):
    """GET a path. If the session has ended, sign in again once with the remembered sign-in."""
    global _last_relogin
    status, body = call(path)
    if status == 401 and _signed_in:
        with _relogin_lock:
            if time.time() - _last_relogin > 60:
                _last_relogin = time.time()
                saved = load_saved()
                if saved:
                    sign_in(*saved)
        status, body = call(path)
    return status, body


def launch(provider, game_id):
    """Return (url, error) for one game."""
    path, param = LAUNCH[provider]
    query = urllib.parse.urlencode({param: game_id, "initData": ""})
    try:
        status, body = call_signed_in(f"{path}?{query}")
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
        status, body = call_signed_in(ENDPOINTS[key][1])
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
        elif path in ("/golden-war", "/golden-war/"):
            self.send_file(GOLDEN_WAR / "index.html", "text/html; charset=utf-8")
        elif path == "/golden-war/data.json":
            self.send_file(GOLDEN_WAR / "data.json", "application/json; charset=utf-8")
        elif path.startswith("/gw-asset/"):
            name = urllib.parse.unquote(path[10:])
            kind = ASSET_TYPES.get(Path(name).suffix.lower()) if ASSET_NAME.match(name) else None
            if kind:
                self.send_file(ASSET_STORE / name, kind, cache=True)
            else:
                self.reply(404, {"error": "not found"})
        else:
            self.reply(404, {"error": "not found"})

    def send_file(self, file, ctype, cache=False):
        try:
            body = file.read_bytes()
        except OSError:
            return self.reply(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # Pictures are stored by the sha1 of their address, so they never change.
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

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
    if "--forget" in args:
        return forget()
    remember = "--remember" in args
    want_login = remember or "--login" in args
    ports = [a for a in args if not a.startswith("--")]
    port = int(ports[0]) if ports else 8765
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    try:
        if want_login:
            login(remember)
        print(f"Inspector running at http://localhost:{port}  (Ctrl+C to stop)")
        print(f"Golden War lobby at  http://localhost:{port}/golden-war")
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
