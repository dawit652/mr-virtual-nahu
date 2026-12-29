#!/usr/bin/env python3
"""Download the files a game fetches, from manifests produced by the inspector.

Runs on the player's own machine with the Python standard library only.

Manifests are JSON, one per game:
    {"provider": "inout", "id": "plinko", "name": "Plinko 1000",
     "resources": [{"url": "...", "type": "js", "download": true}, ...]}

Bytes are stored once per URL under assets/_by-url/<sha1><ext>, and every game
gets a files.csv mapping its own file list to that store, so the art, audio and
code shared by many games of one provider are not downloaded or kept twice.

Nothing here is committed: assets/ is git-ignored, because the files belong to
the game companies and this repository is public.
"""
import argparse, csv, hashlib, http.client, json, os, pathlib, re, shutil, sys
import threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) asset-inspector/1.0"
# Never fetch a URL carrying the account's credential. Kept identical to the
# rule in capture_game_files.py so the two cannot disagree. A plain CDN
# signature is not in here: it sits on real game files.
SECRET = re.compile(r"(?i)[?&/](token|authtoken|auth_token|jwt|access_token|refresh_token|"
                    r"session_?id|player_?id|password|secret|credential|apikey|api_key)[=/]")
FINAL = (401, 403, 404, 410)        # a refusal that a retry will not change


def is_secret(url: str) -> bool:
    return bool(SECRET.search(url))


def safe_name(text: str) -> str:
    """A folder name Windows accepts: Live Vegas ids look like 33:1."""
    return re.sub(r'[\\/:*?"<>|]+', "_", str(text)).strip(". ") or "unnamed"


def store_name(url: str) -> str:
    ext = pathlib.PurePosixPath(url.split("?", 1)[0]).suffix[:12]
    if not ext.isascii() or any(c in ext for c in '\\/:*?"<>|'):
        ext = ""
    return hashlib.sha1(url.encode("utf-8")).hexdigest() + ext


def fetch(url: str, dest: pathlib.Path, timeout: float) -> int:
    """Download to a name no other worker or copy of this script can be using."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        tmp.write_bytes(data)
        tmp.replace(dest)           # atomic, so a parallel copy cannot half-write it
    finally:
        tmp.unlink(missing_ok=True)
    return len(data)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("manifests", help="a manifest .json or a folder of them")
    p.add_argument("--out", default="assets", help="where to put the files")
    p.add_argument("--max-gb", type=float, default=4.0, help="stop after this much new data")
    p.add_argument("--min-free-gb", type=float, default=3.5,
                   help="stop while at least this much of the disk is still free")
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--pause", type=float, default=0.05, help="seconds between requests")
    p.add_argument("--retries", type=int, default=3,
                   help="tries per file; Mancala's server times out and then answers")
    p.add_argument("--jobs", type=int, default=8,
                   help="files to download at once; one at a time is far too slow")
    a = p.parse_args()

    src = pathlib.Path(a.manifests)
    files = sorted(src.glob("*.json")) if src.is_dir() else [src]
    if not files:
        print("no manifests found in", src)
        return 1

    out = pathlib.Path(a.out)
    store = out / "_by-url"
    store.mkdir(parents=True, exist_ok=True)
    refused_file = out / "_refused.txt"
    refused = set()
    if refused_file.is_file():
        refused = {ln.strip() for ln in refused_file.read_text(encoding="utf-8").splitlines()
                   if ln.strip()}

    budget = int(a.max_gb * 1024 ** 3)
    floor = int(a.min_free_gb * 1024 ** 3)
    spent = stopped = 0
    lock = threading.Lock()
    print(f"disk: {shutil.disk_usage(out).free / 1024**3:.1f} GB free, "
          f"stopping at {a.min_free_gb} GB free or {a.max_gb} GB downloaded; "
          f"{a.jobs} downloads at a time")

    for mf in files:
        m = json.loads(mf.read_text(encoding="utf-8"))
        gdir = out / safe_name(m.get("provider", "unknown")) / safe_name(m.get("id", mf.stem))
        gdir.mkdir(parents=True, exist_ok=True)
        rows, skipped, todo = [], [], []

        for res in m.get("resources", []):
            url = res.get("url", "")
            if not url.startswith(("http://", "https://")):
                continue
            if res.get("download") is False or res.get("type") == "endpoint":
                skipped.append((url.split("?", 1)[0],
                                "not a file (an API, login or tracking address); "
                                "listed only, never called again"))
                continue
            if is_secret(url):
                skipped.append((url.split("?", 1)[0], "carries an account credential"))
                continue
            if url in refused:
                skipped.append((url, "the server refused this file before; not asked again"))
                continue
            dest = store / store_name(url)
            if dest.exists():
                rows.append((url, res.get("type", ""), dest.stat().st_size,
                             dest.name, "already saved"))
                continue
            todo.append((url, res.get("type", ""), dest))

        def grab(item):
            """Download one file. Returns a row, a skip, or None if stopped."""
            nonlocal spent, stopped
            url, kind, dest = item
            with lock:
                if spent >= budget:
                    stopped += 1
                    return ("skip", (url, f"stopped: the {a.max_gb} GB download budget ran out"))
                if shutil.disk_usage(out).free <= floor:
                    stopped += 1
                    return ("skip", (url, f"stopped: keeping {a.min_free_gb} GB of the disk free"))
            last, tries = None, 0
            for attempt in range(max(1, a.retries)):
                tries += 1
                try:
                    n = fetch(url, dest, a.timeout)
                    with lock:
                        spent += n
                    time.sleep(a.pause)
                    return ("row", (url, kind, n, dest.name,
                                    "saved" if attempt == 0 else f"saved on try {attempt + 1}"))
                # IncompleteRead and friends are HTTPException, not OSError, so a
                # connection cut mid-file would otherwise crash instead of retrying.
                except (urllib.error.URLError, urllib.error.HTTPError, OSError,
                        TimeoutError, http.client.HTTPException) as e:
                    last = e
                    if isinstance(e, urllib.error.HTTPError) and e.code in FINAL:
                        with lock:
                            if url not in refused:
                                refused.add(url)
                                with refused_file.open("a", encoding="utf-8") as fh:
                                    fh.write(url + "\n")
                        break
                    time.sleep(1.5 * (attempt + 1))
            plural = "try" if tries == 1 else "tries"
            return ("skip", (url, f"could not download after {tries} {plural}: "
                                  f"{type(last).__name__} {last}"))

        if todo:
            with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
                for kind, payload in pool.map(grab, todo):
                    (rows if kind == "row" else skipped).append(payload)

        with (gdir / "files.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["url", "type", "bytes", "stored_as", "result"])
            w.writerows(rows)
        nots = gdir / "not-saved.csv"
        if skipped:
            with nots.open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["url", "why"])
                w.writerows(skipped)
        else:
            # A later run got everything, so an older list of failures would be
            # left behind claiming files are missing that are now saved.
            nots.unlink(missing_ok=True)
        print(f"{m.get('provider','?')}/{m.get('id','?')}: {len(rows)} files, "
              f"{len(skipped)} not saved, {spent/1024**3:.2f} GB used")

    print(f"\ndone: {spent/1024**3:.2f} GB of new data in {out}")
    if stopped:
        print(f"{stopped} files left out because a limit was reached")
    return 0


if __name__ == "__main__":
    sys.exit(main())
