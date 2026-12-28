#!/usr/bin/env python3
"""Download the files a game fetches, from manifests produced by the inspector.

Runs on the player's own machine with the Python standard library only.

Manifests are JSON, one per game:
    {"provider": "inout", "id": "plinko", "name": "Plinko 1000",
     "resources": [{"url": "...", "type": "script", "bytes": 12345}, ...]}

Bytes are stored once per URL under assets/_by-url/<sha1><ext>, and every game
gets a files.csv mapping its own file list to that store, so the art, audio and
code shared by many games of one provider are not downloaded or kept twice.

Nothing here is committed: assets/ is git-ignored, because the files belong to
the game companies and this repository is public.
"""
import argparse, csv, hashlib, json, os, pathlib, re, shutil, sys, time
import urllib.error, urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) asset-inspector/1.0"
# Never fetch a URL carrying the account's credential. Kept identical to the
# rule in capture_game_files.py so the two cannot disagree. A plain CDN
# signature is not in here: it sits on real game files.
SECRET = re.compile(r"(?i)[?&/](token|authtoken|auth_token|jwt|access_token|refresh_token|"
                    r"session_?id|player_?id|password|secret|credential|apikey|api_key)[=/]")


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
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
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
    a = p.parse_args()

    src = pathlib.Path(a.manifests)
    files = sorted(src.glob("*.json")) if src.is_dir() else [src]
    if not files:
        print("no manifests found in", src)
        return 1

    out = pathlib.Path(a.out)
    store = out / "_by-url"
    store.mkdir(parents=True, exist_ok=True)
    budget = int(a.max_gb * 1024 ** 3)
    floor = int(a.min_free_gb * 1024 ** 3)
    spent = stopped = 0
    print(f"disk: {shutil.disk_usage(out).free / 1024**3:.1f} GB free, "
          f"stopping at {a.min_free_gb} GB free or {a.max_gb} GB downloaded")

    for mf in files:
        m = json.loads(mf.read_text(encoding="utf-8"))
        gdir = out / safe_name(m.get("provider", "unknown")) / safe_name(m.get("id", mf.stem))
        gdir.mkdir(parents=True, exist_ok=True)
        rows, skipped = [], []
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
            dest = store / store_name(url)
            if dest.exists():
                rows.append((url, res.get("type", ""), dest.stat().st_size, dest.name, "already saved"))
                continue
            if spent >= budget:
                skipped.append((url, f"stopped: the {a.max_gb} GB download budget ran out"))
                stopped += 1
                continue
            if shutil.disk_usage(out).free <= floor:
                skipped.append((url, f"stopped: keeping {a.min_free_gb} GB of the disk free"))
                stopped += 1
                continue
            last, tries = None, 0
            for attempt in range(max(1, a.retries)):
                tries += 1
                try:
                    n = fetch(url, dest, a.timeout)
                    spent += n
                    rows.append((url, res.get("type", ""), n, dest.name,
                                 "saved" if attempt == 0 else f"saved on try {attempt + 1}"))
                    last = None
                    time.sleep(a.pause)
                    break
                except (urllib.error.URLError, urllib.error.HTTPError, OSError, TimeoutError) as e:
                    last = e
                    if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404, 410):
                        break           # a refusal will not change on a retry
                    time.sleep(1.5 * (attempt + 1))
            if last is not None:
                plural = "try" if tries == 1 else "tries"
                skipped.append((url, f"could not download after {tries} {plural}: "
                                     f"{type(last).__name__} {last}"))

        with (gdir / "files.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["url", "type", "bytes", "stored_as", "result"])
            w.writerows(rows)
        if skipped:
            with (gdir / "not-saved.csv").open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["url", "why"])
                w.writerows(skipped)
        print(f"{m.get('provider','?')}/{m.get('id','?')}: {len(rows)} files, "
              f"{len(skipped)} not saved, {spent/1024**3:.2f} GB used")

    print(f"\ndone: {spent/1024**3:.2f} GB of new data in {out}")
    if stopped:
        print(f"{stopped} files left out because the {a.max_gb} GB budget ran out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
