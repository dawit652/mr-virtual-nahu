#!/usr/bin/env python3
"""Build the Golden War catalogue from the games already downloaded on this PC.

Reads results/games.csv, results/game-files.csv and each game's own
assets/<provider>/<id>/files.csv, picks a cover picture from the game's OWN
downloaded files, and writes golden-war/data.json for golden-war/index.html.

Nothing here reaches the network and nothing it writes holds a launch address
or a session value: only the game's name, its counts, and the local file name
of the picture, which serve.py hands out from the by-url store.

    python tools/build_golden_war.py
"""
import csv, json, pathlib, re, sys, collections

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
OUT = ROOT / "golden-war" / "data.json"

IMAGE = {"png", "jpg", "jpeg", "webp", "avif", "gif"}
# Cloudflare's error page lives here (the same marker capture_game_files.py uses).
ERROR_PAGE = "/cdn-cgi/"
# Below this a picture is furniture, and the page draws a name card instead.
MIN_SCORE = -40

# A cover should be the game's own face, not a piece of its furniture. Names are
# scored rather than matched, because every studio names its files differently.
GOOD = (("logo", 90), ("thumb", 88), ("icon", 80), ("preview", 78), ("cover", 78),
        ("poster", 74), ("splash", 72), ("title", 70), ("banner", 66), ("main", 60),
        ("promo", 58), ("loading", 46), ("load", 40), ("scene", 36), ("bg", 30),
        ("background", 30), ("back", 18))
# Furniture: symbols, coins and win animations say nothing about which game it is.
DULL = (("sym", -55), ("symbol", -55), ("coin", -45), ("win", -40), ("paytable", -35),
        ("button", -50), ("btn", -50), ("frame", -30), ("particle", -60),
        ("font", -70), ("number", -45), ("digit", -45), ("spine", -40),
        ("atlas", -40), ("blur", -35), ("mask", -45), ("shadow", -45),
        # A host's error page is not the game at all (Beer Halla's one "cover"
        # was Cloudflare's no-screenshot picture), and a favicon is a last resort.
        ("error", -200), ("cf-", -200), ("screenshot", -120), ("placeholder", -120),
        ("favicon", -25))


def safe_name(text: str) -> str:
    """The folder rule tools/fetch_game_assets.py uses."""
    return re.sub(r'[\\/:*?"<>|]+', "_", str(text)).strip(". ") or "unnamed"


def score(url: str, size: int) -> int:
    """How much a downloaded picture looks like this game's cover."""
    stem = pathlib.PurePosixPath(url.split("?", 1)[0]).name.lower()
    s = 0
    for word, pts in GOOD:
        if word in stem:
            s += pts
            break
    for word, pts in DULL:
        if word in stem:
            s += pts
    # Bigger pictures tend to be the real artwork, but size alone must not beat
    # a clearly-named cover, so it contributes a little.
    s += min(size // 50_000, 12)
    return s


def main() -> int:
    games = list(csv.DictReader(open(ROOT / "results" / "games.csv", encoding="utf-8")))
    stats = {(r["provider"], r["id"]): r for r in
             csv.DictReader(open(ROOT / "results" / "game-files.csv", encoding="utf-8"))}

    # A picture many games share is not that game's face; it is the studio's.
    shared = collections.Counter()
    picked, error_page = {}, set()

    for r in games:
        gdir = ASSETS / safe_name(r["provider"]) / safe_name(r["id"])
        fcsv = gdir / "files.csv"
        if not fcsv.is_file():
            continue
        best, saved = None, list(csv.DictReader(open(fcsv, encoding="utf-8")))
        # Every file came from the host's own error page: the game never opened,
        # so it has no face to show (Beer Halla and Hyper Xplorer).
        if saved and all(ERROR_PAGE in x["url"] for x in saved):
            error_page.add((r["provider"], r["id"]))
        for x in saved:
            if ERROR_PAGE in x["url"]:
                continue
            ext = pathlib.PurePosixPath(x["url"].split("?", 1)[0]).suffix.lower().lstrip(".")
            if ext not in IMAGE or not x["bytes"].isdigit():
                continue
            cand = (score(x["url"], int(x["bytes"])), int(x["bytes"]), x["stored_as"])
            if best is None or cand > best:
                best = cand
        # A picture that scores this low is furniture; a name card says more.
        if best and best[0] > MIN_SCORE:
            picked[(r["provider"], r["id"])] = best[2]
            shared[best[2]] += 1

    out = []
    for r in games:
        key = (r["provider"], r["id"])
        st = stats.get(key, {})
        thumb = picked.get(key)
        out.append({
            "provider": r["provider"],
            "id": r["id"],
            "name": r["name"],
            "category": r["category"],
            "status": r["status"],
            "files": int(st.get("files_saved") or 0),
            "bytes": int(st.get("bytes") or 0),
            "failed": int(st.get("failed_files") or 0),
            "types": st.get("file_types", ""),
            "thumb": thumb or "",
            # True when the picture is really the studio's, not this game's.
            "thumb_shared": bool(thumb and shared[thumb] > 3),
            "never_opened": key in error_page,
        })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "games": out,
        "totals": {
            "games": len(out),
            "downloaded": sum(1 for g in out if g["files"]),
            "files": sum(g["files"] for g in out),
            "bytes": sum(g["bytes"] for g in out),
        },
    }, indent=1), encoding="utf-8")

    have = sum(1 for g in out if g["thumb"])
    print(f"{len(out)} games, {have} with a cover from their own files, "
          f"{sum(1 for g in out if g['thumb_shared'])} of those shared; "
          f"-> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
