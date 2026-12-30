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


def run_capture(cap, per_try, provider="mancala", out=None, tries=2):
    """Call main() all the way through, with the browser replaced.

    per_try is the resource list each successive try returns, so a game that
    loads more on a second attempt can be told from one that is simply small.
    """
    cap.find_browser = lambda explicit=None: r"C:\fake\msedge.exe"
    seq = list(per_try)
    calls = {"n": 0}

    def fake(a, browser, allowed):
        got = seq[min(calls["n"], len(seq) - 1)]
        calls["n"] += 1
        return got, 1, {}, len(got), 42.0, "the game went quiet"

    cap.capture_once = fake
    sys.argv = ["capture", "--provider", provider, "--id", "g1", "--name", "Game One",
                "--out", str(out), "--tries", str(tries)]
    return cap.main(), calls["n"]


def svgs(n, rules=True, core=True):
    """n .svg files for a Mancala game.

    core picks the engine: /prod/core/ is the one rules.css was measured on,
    and /prod/mm1g/ is a newer one that lays its files out differently.
    """
    base = "https://perfecttlos.com/prod/" + ("core" if core else "mm1g")
    out = [{"url": f"{base}/a{i}.svg", "type": "svg", "download": True} for i in range(n)]
    if rules:
        out.append({"url": f"{base}/css/rules.css", "type": "css", "download": True})
    return out


def error_page(n=4, favicon=False):
    """What a game whose server refused looks like: only Cloudflare's own files.

    favicon adds the one the browser asks for regardless, which a real refusal
    carried and which once hid it.
    """
    out = [{"url": f"https://perfecttlos.com/cdn-cgi/styles/e{i}.css", "type": "css",
            "download": True} for i in range(n)]
    if favicon:
        out.append({"url": "https://perfecttlos.com/favicon.ico", "type": "ico",
                    "download": True})
    return out


def read(out):
    """The one manifest the run wrote, whichever provider it was for."""
    written = sorted(out.glob("*.json"))
    if len(written) != 1:
        raise AssertionError(f"expected one manifest in {out}, found {len(written)}")
    return json.loads(written[0].read_text())


def main() -> int:
    cap = load("capture_game_files")
    fails = []

    # 1. A full game: manifest written, one try, exit 0.
    out = pathlib.Path(tempfile.mkdtemp())
    code, tries = run_capture(cap, [svgs(32)], out=out)
    m = read(out)
    if code != 0:
        fails.append(f"a full game should exit 0, got {code}")
    if tries != 1:
        fails.append(f"a full game should need 1 try, took {tries}")
    if m["looks_incomplete"] or m["unconfirmed"]:
        fails.append("a full game was flagged")
    if m["stopped_because"] != "the game went quiet":
        fails.append("stopped_because was not recorded")

    # 2. Short first, fuller second: the fuller try is kept, exit 0.
    out2 = pathlib.Path(tempfile.mkdtemp())
    code, tries = run_capture(cap, [svgs(5), svgs(30)], out=out2)
    m2 = read(out2)
    if code != 0:
        fails.append(f"a game that loaded on the second try should exit 0, got {code}")
    if tries != 2:
        fails.append(f"it should have tried twice, took {tries}")
    kept = sum(1 for r in m2["resources"] if r["type"] == "svg")
    if kept != 30:
        fails.append(f"the fuller try should be kept, got {kept} svg files")

    # 3a. Lots of files, equal tries, but the late-stage file never arrived.
    #     Two real games looked like this: every early shared file, no rules.css
    #     and no buttons. That is evidence, so equal tries must not soften it.
    outm = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [svgs(40, rules=False)], out=outm)
    mm = read(outm)
    if code != 3:
        fails.append(f"a game missing its late-stage file should exit 3, got {code}")
    if not mm["looks_incomplete"]:
        fails.append("a game missing its late-stage file was not called part-loaded")
    if mm["unconfirmed"]:
        fails.append("a missing late-stage file is evidence, so it must not be unconfirmed")
    if mm["looks_incomplete"] and "rules.css" not in mm["looks_incomplete"]:
        fails.append("the reason should name the file that never arrived")

    # 3b. The same shape on a newer engine, where rules.css is not used at all.
    #     Three complete games looked like this, so the marker must not fire.
    oute = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [svgs(40, rules=False, core=False)], out=oute)
    me = read(oute)
    if code == 3:
        fails.append("a newer-engine game was wrongly called part-loaded")
    if me["looks_incomplete"]:
        fails.append("the marker fired on an engine it was not measured on")

    # 3c. Every file from the host's error page: the game never opened.
    outx = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [error_page()], out=outx)
    mx = read(outx)
    if code != 5:
        fails.append(f"a game whose server refused should exit 5, got {code}")
    if not mx["never_opened"]:
        fails.append("a game whose server refused was not recorded as never opened")

    #     The same refusal with the favicon the browser always asks for.
    outf = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [error_page(3, favicon=True)], out=outf)
    if code != 5:
        fails.append(f"a refusal carrying a favicon should still exit 5, got {code}")

    # 3d. A complete game that merely includes one of those files is still fine.
    outb = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [svgs(32) + error_page(1)], out=outb)
    mb = read(outb)
    if code != 0:
        fails.append(f"one error-page file in a full game should still exit 0, got {code}")
    if mb["never_opened"]:
        fails.append("a full game was wrongly called never opened")

    # 3e. A short count off a SINGLE try is not settled either. The runner on the
    #     device uses --tries 1, so this was calling small games part-loaded.
    out1 = pathlib.Path(tempfile.mkdtemp())
    code, n = run_capture(cap, [svgs(4)], out=out1, tries=1)
    m1 = read(out1)
    if n != 1:
        fails.append(f"--tries 1 should capture once, did {n}")
    if code != 4:
        fails.append(f"a short count off one try should exit 4, got {code}")
    if m1["looks_incomplete"]:
        fails.append("a short count off one try must not be called part-loaded")

    # 3e2. The engine rules must actually fire on the addresses the games use.
    #      c99155f matched none of 32 real InOut games, because it looked for the
    #      bare domain while every game sits on its own subdomain.
    for host, should in (("wheel.golden-eggs.games", True),
                         ("plinko.golden-eggs.games", True),
                         ("golden-eggs.games", True),
                         ("games.golden-eggs.games", False),
                         ("api.golden-eggs.games", False),
                         ("cdn.golden-eggs.games", False),
                         ("evil-golden-eggs.games", False)):
        one = [{"url": f"https://{host}/a.png", "type": "png", "download": True}]
        if bool(cap.signature_for("inout", one)) != should:
            fails.append(f"the InOut rule should {'' if should else 'not '}apply to {host}")
    core = [{"url": "https://perfecttlos.com/prod/core/a.svg", "type": "svg",
             "download": True}]
    if not cap.engine_matches(cap.LATE_MARKERS["mancala"]["only_when"], core):
        fails.append("the Mancala marker should apply to a /prod/core/ game")

    # 3i. 2J: a game with only the shared hosts' .doj files stopped early, a
    #     full one passes, and the /web-games/ engine is not judged.
    def doj(n, host, path="/g/"):
        return [{"url": f"https://{host}{path}{i}.doj", "type": "doj", "download": True}
                for i in range(n)]
    page = [{"url": "https://game.wlfun777.link/g/index.js", "type": "js", "download": True}]
    early = page + doj(5, "game1.wlfun777.link")
    for label, files, want_code in (
            ("an early stop", early, 3),
            ("a complete game", page + doj(46, "game.wlfun777.link"), 0),
            ("the web-games engine",
             [{"url": "https://game.wlfun777.link/web-games/aviator/a.js",
               "type": "js", "download": True}], 4)):
        d = pathlib.Path(tempfile.mkdtemp())
        code, _ = run_capture(cap, [files], provider="2j", out=d, tries=1)
        if code != want_code:
            fails.append(f"2J {label} should exit {want_code}, got {code}")

    # 3f. InOut's limit comes from its smallest complete game, 2 .png files.
    def pngs(n, extra=(), host="wheel.golden-eggs.games"):
        # A real InOut game is served from its own subdomain, not the bare
        # domain. Using the bare domain here once hid a rule that never fired.
        return ([{"url": f"https://{host}/p{i}.png", "type": "png",
                  "download": True} for i in range(n)]
                + [{"url": u, "type": "json", "download": True} for u in extra])

    outp = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [pngs(2)], provider="inout", out=outp)
    if read(outp)["looks_incomplete"] or code == 3:
        fails.append("the smallest complete InOut game was flagged")

    outq = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [pngs(1), pngs(0)], provider="inout", out=outq)
    if code != 3:
        fails.append(f"an InOut load that stopped at once should exit 3, got {code}")

    # 3g. A sign the game got well under way is recorded, never used to accuse.
    outr = pathlib.Path(tempfile.mkdtemp())
    run_capture(cap, [pngs(1, extra=["https://api.golden-eggs.games/api/tournaments/list"])],
                provider="inout", out=outr, tries=1)
    if read(outr)["got_far"] != ["/api/tournaments/"]:
        fails.append("the sign that a game got under way was not recorded")

    # 3h. InOut's older engine carries no .png at all, so the limit measured on
    #     the newer one must not be used on it. Cryptos looked like this.
    outo = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [[{"url": "https://games.golden-eggs.games/bundle.js",
                                  "type": "js", "download": True}]],
                          provider="inout", out=outo, tries=1)
    mo = read(outo)
    if code == 3:
        fails.append("a game on an unmeasured engine was called part-loaded")
    if mo["looks_incomplete"]:
        fails.append("the .png limit fired on an engine without .png files")
    if not mo["unconfirmed"] or "signature" not in mo["unconfirmed"]:
        fails.append("an unmeasured engine should be reported as unconfirmed, saying so")

    # 3. Short and identical every try: not settled either way, exit 4.
    #    A game frozen on its loading screen looks exactly like a small one here,
    #    so it must not be passed as whole.
    out3 = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [svgs(4)], out=out3)
    m3 = read(out3)
    if code != 4:
        fails.append(f"a short game with equal tries should exit 4, got {code}")
    if m3["looks_incomplete"]:
        fails.append("a short game with equal tries should not be called part-loaded")
    if not m3["unconfirmed"]:
        fails.append("a short game with equal tries was not recorded as unconfirmed")
    if m3["unconfirmed"] and "frozen" not in m3["unconfirmed"]:
        fails.append("the unconfirmed note should say a frozen game looks the same")

    # 4. Short and different each time: genuinely part-loaded, exit 3.
    out4 = pathlib.Path(tempfile.mkdtemp())
    code, _ = run_capture(cap, [svgs(3), svgs(7)], out=out4)
    m4 = read(out4)
    if code != 3:
        fails.append(f"a part-loaded game should exit 3, got {code}")
    if not m4["looks_incomplete"]:
        fails.append("a part-loaded game was not flagged")
    if m4["files_per_try"] != [4, 8]:  # each try also carries rules.css
        fails.append(f"files_per_try should record both tries, got {m4['files_per_try']}")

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
