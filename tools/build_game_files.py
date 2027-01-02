#!/usr/bin/env python3
"""Rebuild results/game-files.csv from the manifests and the per-game files.csv /
not-saved.csv that tools/fetch_game_assets.py leaves in assets/<provider>/<id>/.

Columns match the existing record:
provider,id,name,files_listed,files_saved,bytes,failed_files,failure_reasons,file_types

Usage: build_game_files.py [repo_root] [out_csv]
"""
import csv, collections, json, pathlib, re, sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(".")
ASSETS = ROOT / "assets"
MANIFESTS = ROOT / "manifests"
GAMES = ROOT / "results" / "games.csv"


def safe_name(text: str) -> str:
    # Same rule tools/fetch_game_assets.py uses for folder names.
    return re.sub(r'[\\/:*?"<>|]+', "_", str(text)).strip(". ") or "unnamed"


def is_skip(why: str) -> bool:
    # not-saved reasons that are deliberate, NOT download failures.
    w = why.lower()
    return ("not a file" in w) or ("carries an account credential" in w)


def short(why: str) -> str:
    w = why.lower()
    if "refused" in w:
        return "refused by server"
    if "could not download" in w:
        return "download failed"
    if "stopped:" in w:
        return "stopped at a limit"
    return why.split(";")[0][:40]


def main() -> int:
    order = {}
    for i, r in enumerate(csv.DictReader(open(GAMES, encoding="utf-8"))):
        order[(r["provider"], r["id"])] = i

    rows = []
    for mf in sorted(MANIFESTS.glob("*.json")):
        m = json.loads(mf.read_text(encoding="utf-8"))
        provider, gid, name = m.get("provider", ""), m.get("id", ""), m.get("name", "")
        gdir = ASSETS / safe_name(provider) / safe_name(gid)
        fcsv = gdir / "files.csv"
        if not fcsv.is_file():
            continue
        saved = list(csv.DictReader(open(fcsv, encoding="utf-8")))
        files_saved = len(saved)
        total_bytes = sum(int(r["bytes"]) for r in saved if r["bytes"])
        types = collections.Counter((r["type"] or "other") for r in saved)

        failed, reasons = 0, collections.Counter()
        ncsv = gdir / "not-saved.csv"
        if ncsv.is_file():
            for r in csv.DictReader(open(ncsv, encoding="utf-8")):
                if is_skip(r["why"]):
                    continue
                failed += 1
                reasons[short(r["why"])] += 1

        ftypes = " ".join(f"{k}:{v}" for k, v in types.most_common())
        freasons = " ".join(f"{k} x{v}" for k, v in reasons.most_common())
        rows.append({
            "provider": provider, "id": gid, "name": name,
            "files_listed": files_saved + failed, "files_saved": files_saved,
            "bytes": total_bytes, "failed_files": failed,
            "failure_reasons": freasons, "file_types": ftypes,
        })

    rows.sort(key=lambda r: order.get((r["provider"], r["id"]), 10**9))

    dest = sys.argv[2] if len(sys.argv) > 2 else str(ROOT / "results" / "game-files.csv")
    with open(dest, "w", newline="", encoding="utf-8") as out:
        w = csv.DictWriter(out, fieldnames=["provider", "id", "name", "files_listed",
                                            "files_saved", "bytes", "failed_files",
                                            "failure_reasons", "file_types"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} rows written to {dest}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
