#!/usr/bin/env python3
"""Checks for the capture and download scripts, with no browser and no network.

Run: python tools/test_capture.py

These exist because a crash shipped once: the manifest was written using a
variable assigned further down, so every capture raised UnboundLocalError.
Nothing caught it, because the only end-to-end run stopped early at "no
browser found" and never reached that line. So main() is exercised here with
the browser stubbed out.
"""
import importlib.util, json, pathlib, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_capture(cap, resources, provider="mancala", out=None):
    """Call main() all the way through, with the browser replaced."""
    cap.find_browser = lambda explicit=None: r"C:\fake\msedge.exe"
    cap.capture_once = lambda a, browser, allowed: (resources, 1, {}, len(resources), 42.0,
                                                    "the game went quiet")
    sys.argv = ["capture", "--provider", provider, "--id", "g1", "--name", "Game One",
                "--out", str(out)]
    return cap.main()


def main() -> int:
    cap = load("capture_game_files")
    fails = []

    svg = [{"url": f"https://perfecttlos.com/a{i}.svg", "type": "svg", "download": True}
           for i in range(32)]
    short = svg[:3]

    # 1. A full game: manifest written, exit 0.
    out = pathlib.Path(tempfile.mkdtemp())
    code = run_capture(cap, svg, out=out)
    mf = out / "mancala__g1.json"
    if code != 0:
        fails.append(f"a full game should exit 0, got {code}")
    if not mf.is_file():
        fails.append("a full game wrote no manifest")
    else:
        m = json.loads(mf.read_text())
        if m["looks_incomplete"] is not None:
            fails.append("a full game was marked incomplete")
        if len(m["resources"]) != 32:
            fails.append(f"expected 32 resources, got {len(m['resources'])}")
        if m["stopped_because"] != "the game went quiet":
            fails.append("stopped_because was not recorded")

    # 2. A part-loaded game: still written, flagged, exit 3.
    out2 = pathlib.Path(tempfile.mkdtemp())
    code = run_capture(cap, short, out=out2)
    mf2 = out2 / "mancala__g1.json"
    if code != 3:
        fails.append(f"a short game should exit 3, got {code}")
    if not mf2.is_file():
        fails.append("a short game wrote no manifest")
    elif not json.loads(mf2.read_text())["looks_incomplete"]:
        fails.append("a short game was not flagged")

    # 3. The browser must be started with HTTP/3 off.
    src = (HERE / "capture_game_files.py").read_text(encoding="utf-8")
    if '"--disable-quic"' not in src:
        fails.append("--disable-quic is missing; Mancala's file server hangs without it")

    # 4. An address with no file name is recorded but never fetched.
    fet = load("fetch_game_assets")
    if not fet.is_secret("https://x.com/launch?authToken=AAA"):
        fails.append("an account token was not recognised")
    if fet.is_secret("https://cdn.x.com/a.png?sig=abc"):
        fails.append("a plain CDN signature was treated as a credential")
    if fet.safe_name("33:1") != "33_1":
        fails.append("a Live Vegas id with a colon was not made safe for Windows")

    for f in fails:
        print("FAIL:", f)
    print(f"\n{'FAILED' if fails else 'all checks passed'}"
          f" ({len(fails)} problem{'' if len(fails) == 1 else 's'})")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
