#!/usr/bin/env python3
"""Record every file a game fetches, by loading it in Chrome with a net log.

Runs on the player's own machine with the Python standard library only.

The inspector's own /open/ link is used, so Chrome follows the redirect and
the account's launch token never leaves this machine. Chrome writes a net log
of every request, including the ones the game makes inside its frame, which a
page script cannot see. The raw net log is parsed into a manifest and then
deleted, because the launch URL inside it carries the account's token.

    python capture_game_files.py --provider inout --id plinko --name "Plinko 1000"

Writes manifests/<provider>__<id>.json for tools/fetch_game_assets.py.
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time
from urllib.parse import urlencode

# Edge comes first on purpose: Chrome 159 opens the inspector but ignores
# --load-extension, so the helper that starts the game never runs there.
CHROMES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
# A URL holding one of these is a launch or session URL: keep it out of the manifest.
# The account's own credential. A plain CDN signature (sig, X-Amz-*) is not one
# of these: those sit on real game files, so withholding them would lose files.
SECRET = re.compile(r"(?i)[?&/](token|authtoken|auth_token|jwt|access_token|refresh_token|"
                    r"session_?id|player_?id|password|secret|credential|apikey|api_key)[=/]")
# Not the game's own files: the inspector's cover art, and Chrome talking to itself.
NOT_GAME = re.compile(r"(?i)^(img\.et606\.com|icons\.golden-eggs\.games|"
                      r"static\.hotjar\.com|[\w.-]*\.?googletagmanager\.com|"
                      r"static\.cloudflareinsights\.com|cloudflarepage\.gbfa\.xyz|"
                      r"clients\d*\.google\.com|accounts\.google\.com|"
                      r"(?!fonts\.)[\w-]+\.googleapis\.com|"
                      r"(www|ssl)\.gstatic\.com|"
                      r"[\w.-]*\.?(microsoft\.com|office\.com|bing\.com|azureedge\.net|"
                      r"msn\.com|windowsupdate\.com))$")
ASSET = re.compile(r"(?i)\.(js|mjs|json|css|png|jpe?g|webp|gif|svg|avif|ico|bmp|ktx2?|basis|"
                   r"mp3|ogg|wav|m4a|aac|opus|webm|mp4|m3u8|ts|woff2?|ttf|otf|eot|"
                   r"atlas|fnt|xml|txt|wasm|bin|dat|zip|skel|"
                   r"doj|plist|pvr|astc|spine)(\?|$)")


# The hosts each provider actually serves its games from. Anything else is
# recorded as excluded rather than silently dropped, so a missing CDN shows up.
PROVIDER_HOSTS = {
    "inout": ("golden-eggs.games", "inout.games"),
    # Mancala carries other studios' games too: Beer Halla and Hyper Xplorer
    # are served from originals.technology, not Mancala's own hosts.
    "mancala": ("perfecttlos.com", "mankagcpics.com", "mancalagaming.com",
                "originals.technology", "cdn.akamaipics2.com"),
    "2j": ("wlfun777.link", "2j.com", "localus111.link"),
    "livevegas": ("livevegas.live",),
}
ALWAYS_OK = ("fonts.googleapis.com", "fonts.gstatic.com")
# What a fully loaded game of each provider looks like, so a short capture is
# flagged instead of being recorded as though it were the whole game.
# The fewest files of one type that a COMPLETE game of this provider has. Set
# from measured games, not guessed: InOut's games run from 25 to 232 files and
# from 2 to 76 .png, so the smallest complete one (Mines, 2 .png) sets the limit.
# An earlier guess of 10 would have failed Plinko, which has 4. A limit this low
# only catches a load that stopped very early, which is the honest reach of a
# count when a provider's games genuinely vary this much.
# "only_when" ties a rule to the engine it was measured on, as with LATE_MARKERS.
# It is either {"path": ...}, matched anywhere in a URL, or {"host_suffix": ...}
# with hosts to leave out, because InOut serves each game from its own subdomain
# (wheel.golden-eggs.games and so on) rather than from one address.
#
# InOut's games.golden-eggs.games engine is left out: Cryptos runs there with no
# .png files at all, so a .png limit cannot be trusted on it. A game on an engine
# with no measured signature is reported as unconfirmed rather than passed or
# accused, because its file list cannot settle the question.
LOOKS_LOADED = {
    "mancala": {"kind": "svg", "least": 20},
    # Ten complete 2J games had 46 to 100 .doj files. The /web-games/ engine
    # (Aviator) has none at all, so the rule leaves it out.
    "2j": {"kind": "doj", "least": 40,
           "only_when": {"host": "game.wlfun777.link", "not_path": "/web-games/"}},
    "inout": {"kind": "png", "least": 2,
              "only_when": {"host_suffix": ".golden-eggs.games",
                            "except_hosts": ("games.", "api.", "cdn.", "i18n.")}},
}

# Requests a game makes only after it is well under way. Seeing one is evidence
# that the game got past loading; NOT seeing one proves nothing, because
# complete games skip them too (InOut's Sugar Daddy and Twist New Year never
# asked for tournaments). So these are recorded, never used to accuse.
SIGNS_OF_PROGRESS = {"inout": ("/api/tournaments/",)}

# Files a complete game fetches near the END of its load, so their absence is
# positive evidence that the load stopped early rather than a guess from counts.
# Mancala's were found by comparing two suspect games against 60 complete ones on
# the device: both had every early shared file and none of the late ones.
# rules.css appears in at least 90% of complete Mancala games.
#
# "only_when" limits the test to one engine. Mancala has newer engines (mm1g,
# mm2g, hk1s) that lay their files out differently: Cheese Chase, Kick of Fury
# and Imperial Hoard were all complete - buttons present, jackpots and
# tournaments requested - with no rules.css at all. Applying the marker to them
# would call a finished game broken, so outside /prod/core/ it is not used and
# the count decides instead.
LATE_MARKERS = {"mancala": {"only_when": {"path": "/prod/core/"},
                            "files": ("rules.css",)}}

# Cloudflare serves its own error page from here. A game whose every file came
# from it never opened at all: its server answered with an error, so there is
# nothing to judge complete or part-loaded.
ERROR_PAGE = "/cdn-cgi/"

# The browser asks for these whatever the page is, so they say nothing about
# whether a game loaded. Bust and Win's error page listed four files, one of
# them its own favicon, which was enough to hide the refusal.
ALWAYS_ASKED = ("favicon.ico", "apple-touch-icon.png", "robots.txt")


def host_belongs(host: str, allowed) -> bool:
    host = host.split(":")[0].lower()
    return any(host == d or host.endswith("." + d) for d in tuple(allowed) + ALWAYS_OK)


def find_browser(explicit=None):
    for c in ([explicit] if explicit else []) + CHROMES:
        if c and os.path.isfile(c):
            return c
    return None


def write_helper_extension(work: pathlib.Path, inspector: str, provider: str, game_id: str,
                           delay_ms: int = 2500) -> pathlib.Path:
    """A throwaway extension that starts the game from the inspector's own page.

    serve.py only answers /open/ for a same-origin request. Rather than give
    index.html a hook that any website could aim at the player's signed-in
    account, the navigation is done by a content script that exists only in
    this capture's temporary browser profile.
    """
    ext = work / "helper"
    ext.mkdir(parents=True, exist_ok=True)
    origin = inspector.rstrip("/")
    target = f"/open/{provider}?{urlencode({'id': game_id})}"
    (ext / "manifest.json").write_text(json.dumps({
        "manifest_version": 3,
        "name": "game file capture helper",
        "version": "1.0",
        "content_scripts": [{
            "matches": [origin + "/*"],
            "js": ["go.js"],
            "run_at": "document_idle",
        }],
    }, indent=1), encoding="utf-8")
    (ext / "go.js").write_text(
        "if (location.pathname === '/') {\n"
        f"  setTimeout(function () {{ location.assign({json.dumps(target)}); }}, {delay_ms});\n"
        "}\n", encoding="utf-8")
    return ext


def urls_from_netlog(path: pathlib.Path):
    """Pull request URLs out of a Chrome net log, whole or truncated."""
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        events = json.loads(text).get("events", [])
        found = [e["params"]["url"] for e in events
                 if isinstance(e.get("params"), dict) and isinstance(e["params"].get("url"), str)]
    except json.JSONDecodeError:
        # Chrome was killed mid-write, so the JSON never closed: scrape it.
        found = re.findall(r'"url":\s*"((?:[^"\\]|\\.)*)"', text)
        found = [u.encode().decode("unicode_escape") for u in found]
    seen, out = set(), []
    for u in found:
        if u.startswith(("http://", "https://")) and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def file_names(resources) -> set:
    """The bare file name of every resource worth downloading, lowercased."""
    out = set()
    for r in resources:
        if r.get("download"):
            tail = r["url"].split("?", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]
            if tail:
                out.add(tail.lower())
    return out


def never_opened(resources) -> bool:
    """True when every file came from the host's error page, so no game loaded."""
    got = [r for r in resources if r.get("download")
           and not r["url"].split("?", 1)[0].lower().endswith(ALWAYS_ASKED)]
    return bool(got) and all(ERROR_PAGE in r["url"] for r in got)


# A file type a game must have fetched from its own host once its artwork has
# started loading. A 2J game that stopped early (Golden Ox) had only the 5 .doj
# files the numbered hosts share, and none of its own. Passing this proves only
# that the artwork started, so the count above stays as a hint.
OWN_ARTWORK = {"2j": {"kind": "doj", "host": "game.wlfun777.link"}}


def host_of(url: str) -> str:
    parts = url.split("/")
    return parts[2].lower() if len(parts) > 2 else ""


def engine_matches(rule, resources) -> bool:
    """Whether these files come from the engine a rule was measured on."""
    urls = [r["url"] for r in resources if r.get("download")]
    if "path" in rule:
        return any(rule["path"] in u for u in urls)
    if "host" in rule:
        if rule.get("not_path") and any(rule["not_path"] in u for u in urls):
            return False
        return any(host_of(u) == rule["host"] for u in urls)
    suffix = rule["host_suffix"]
    for u in urls:
        parts = u.split("/")
        host = parts[2].lower() if len(parts) > 2 else ""
        if host.endswith(suffix) or host == suffix.lstrip("."):
            if not any(host.startswith(x) for x in rule.get("except_hosts", ())):
                return True
    return False


def signature_for(provider: str, resources):
    """The count test for this game, or None when its engine has no measured one."""
    want = LOOKS_LOADED.get(provider)
    if not want:
        return None
    when = want.get("only_when")
    if when and not engine_matches(when, resources):
        return None
    return want


def short_reason(provider: str, resources):
    """(why this looks part-loaded, is that certain, could it be judged at all).

    A missing late-stage file is certain enough to act on: a game cannot be
    playable without its rules panel or its buttons, however small it is. A low
    file count is only a hint, because some games really are smaller. Neither
    test is used on an engine it was not measured on.
    """
    marker = LATE_MARKERS.get(provider)
    if marker:
        if engine_matches(marker["only_when"], resources):
            names = file_names(resources)
            missing = [m for m in marker["files"]
                       if not any(n == m or n.endswith("-" + m) or n.endswith("_" + m)
                                  for n in names)]
            if missing:
                return (f"it never fetched {', '.join(missing)}, which a fully loaded "
                        f"{provider} game on this engine asks for near the end of its "
                        f"load, so it stopped part way"), True, True

    want = signature_for(provider, resources)
    if not want:
        return "", False, False
    own = OWN_ARTWORK.get(provider)
    if own and not any(r.get("download") and r.get("type") == own["kind"]
                       and host_of(r["url"]) == own["host"] for r in resources):
        return (f"it fetched no .{own['kind']} file of its own from {own['host']}, "
                "so its artwork never started loading"), True, True
    have = sum(1 for r in resources
               if r.get("download") and r.get("type") == want["kind"])
    if have >= want["least"]:
        return "", False, True
    return (f"only {have} .{want['kind']} files, and a fully loaded {provider} game "
            f"has about {want['least']} or more"), False, True


def wait_until_quiet(netlog: pathlib.Path, min_wait: float, quiet_for: float,
                     max_wait: float) -> tuple:
    """Let the game load until it stops asking for anything new.

    Watching the net log's size does not work: a loaded game carries on
    polling its server, so the log keeps growing and every game runs to the
    ceiling. What settles is the set of addresses - a loaded game stops
    fetching files it has not fetched before - so that is what is counted.
    """
    start = last_new = time.monotonic()
    seen = 0
    while True:
        time.sleep(5)
        now = time.monotonic()
        count = len(urls_from_netlog(netlog)) if netlog.is_file() else 0
        if count > seen:
            seen, last_new = count, now
        if now - start >= max_wait:
            return now - start, "gave up waiting", seen
        if now - start >= min_wait and now - last_new >= quiet_for:
            return now - start, "the game went quiet", seen


def capture_once(a, browser: str, allowed) -> tuple:
    """Load the game once and return (resources, withheld, outside, urls_seen)."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="gamecap-"))
    try:
        netlog = work / "netlog.json"
        ext = write_helper_extension(work, a.inspector, a.provider, a.id)
        proc = subprocess.Popen(
            [browser, f"--user-data-dir={work / 'profile'}", f"--log-net-log={netlog}",
             "--no-first-run", "--no-default-browser-check",
             f"--disable-extensions-except={ext}", f"--load-extension={ext}",
             "--autoplay-policy=no-user-gesture-required", "--window-size=1280,800",
             # Keep the browser's own housekeeping out of the net log.
             # HTTP/3 hangs against Mancala's file server on this connection:
             # a game stuck at 83 files on every try reached 124 without it.
             "--disable-quic",
             "--disable-background-networking", "--disable-component-update",
             "--disable-sync", "--disable-domain-reliability", "--metrics-recording-only",
             "--disable-client-side-phishing-detection", "--no-service-autorun",
             a.inspector.rstrip("/") + "/"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            waited, why, _ = wait_until_quiet(netlog, a.min_wait, a.quiet_for, a.max_wait)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
            time.sleep(2)  # let the browser flush the log

        if not netlog.is_file():
            return None, 0, {}, 0, waited, "no net log"

        all_urls = urls_from_netlog(netlog)
        resources, withheld, outside = [], 0, {}
        for u in all_urls:
            host = u.split("/")[2].split("@")[-1]
            if u.startswith(a.inspector) or host.split(":")[0] in ("localhost", "127.0.0.1", "[::1]"):
                continue
            if NOT_GAME.match(host):
                continue
            if allowed and not host_belongs(host, allowed):
                outside[host] = outside.get(host, 0) + 1
                continue
            if SECRET.search(u):
                withheld += 1
                continue
            hit = ASSET.search(u)
            if hit:
                resources.append({"url": u, "type": hit.group(1).lower(), "download": True})
            else:
                # No file name, so this is an API, login or tracking call. It is
                # listed so the record is complete, and never fetched: asking for
                # it a second time would act on the player's account.
                resources.append({"url": u.split("?", 1)[0], "type": "endpoint", "download": False})
        return resources, withheld, outside, len(all_urls), waited, why
    finally:
        if not a.keep_netlog:
            shutil.rmtree(work, ignore_errors=True)  # the raw log holds the launch token


def main() -> int:
    p = argparse.ArgumentParser(
        epilog="Exit codes: 0 the game looks whole; 1 nothing was captured; 3 caught "
               "part-loaded, so run it again; 5 the game never opened, its server "
               "answered with an error page; 4 short, but every try listed the same "
               "number of files, which is either a small game or one frozen on its "
               "loading screen - look at the screen before calling it whole.")
    p.add_argument("--provider", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--inspector", default="http://localhost:8765")
    p.add_argument("--out", default="manifests")
    p.add_argument("--browser", default=None)
    p.add_argument("--min-wait", type=float, default=25.0,
                   help="always let the game load for at least this long")
    p.add_argument("--quiet-for", type=float, default=90.0,
                   help="treat the game as loaded once it has fetched nothing for this long")
    p.add_argument("--max-wait", type=float, default=360.0,
                   help="never wait longer than this for one game")
    p.add_argument("--keep-netlog", action="store_true")
    p.add_argument("--also-host", action="append", default=[],
                   help="another host this provider serves files from")
    p.add_argument("--tries", type=int, default=2,
                   help="load the game again if nothing was listed; a busy table "
                        "or an occupied seat often answers on a second run")
    a = p.parse_args()

    browser = find_browser(a.browser)
    if not browser:
        print("No Edge or Chrome found. Pass --browser with the full path.")
        return 1
    if "chrome" in pathlib.Path(browser).name.lower():
        print("Note: Chrome 159 ignores --load-extension, so the game may never "
              "start. Edge is preferred; pass --browser with the Edge path.")

    allowed = PROVIDER_HOSTS.get(a.provider, ()) + tuple(a.also_host)
    best, counts = None, []
    for attempt in range(max(1, a.tries)):
        got = capture_once(a, browser, allowed)
        if got[0] is None:
            print("The browser wrote no net log; nothing captured.")
            return 1
        found = sum(1 for r in got[0] if r.get("download"))
        counts.append(found)
        if best is None or found > sum(1 for r in best[0] if r.get("download")):
            best = got
        if found and not short_reason(a.provider, got[0])[0]:
            break
        if attempt + 1 < max(1, a.tries):
            print(f"  try {attempt + 1} listed {found} files, which looks short. Trying again.")
            time.sleep(8)
    resources, withheld, outside, seen, waited, why = best

    got_far = sorted({sign for sign in SIGNS_OF_PROGRESS.get(a.provider, ())
                      if any(sign in r["url"] for r in resources)})
    reason, certain, judged = short_reason(a.provider, resources)
    short_of, unconfirmed, no_game = None, None, None
    if never_opened(resources):
        no_game = ("the game never opened: every file came from the host's own error "
                   "page, so its server refused rather than served the game")
    elif not judged:
        hosts = sorted({r["url"].split("/")[2] for r in resources if r.get("download")})
        unconfirmed = ("there is no measured signature for this engine "
                       f"({', '.join(hosts[:3])}), so the file list cannot say whether "
                       "the load finished; compare it with a game known to be complete")
    elif reason and certain:
        # Evidence, not a guess: equal tries change nothing.
        short_of = reason
    elif reason:
        tops = sorted(counts, reverse=True)
        if len(tops) < 2:
            # One try says nothing either way: a provider's games may simply be
            # this size. InOut's Aviafly was called part-loaded off a single try
            # of 42 files when InOut games run that small. Leave it unsettled and
            # let whoever runs this try again.
            unconfirmed = (reason + f", on a single try of {tops[0] if tops else 0} "
                           "files. One try cannot tell a small game from a short "
                           "load: run it again")
        elif tops[0] == tops[1] and tops[0] > 0:
            # Tries that agree do NOT prove the game is small. A game frozen on
            # its loading screen returns the same count every time too: Asgard
            # Legends listed 83 three times while stuck at 5%, then 124 with
            # HTTP/3 off. So this is recorded as not settled either way.
            unconfirmed = (reason + f", and {len(tops)} tries all listed {tops[0]} files. "
                           "That is either a small game or one frozen on its loading "
                           "screen, which looks the same from here: check the screen")
        else:
            short_of = reason + "; probably caught part-loaded"

    outdir = pathlib.Path(a.out)
    outdir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{a.provider}__{a.id}")
    mf = outdir / f"{safe}.json"
    mf.write_text(json.dumps({
        "provider": a.provider, "id": a.id, "name": a.name,
        "captured": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds_watched": round(waited or 0, 1),
        "stopped_because": why,
        "urls_seen": seen,
        "urls_withheld_as_credentials": withheld,
        "hosts_not_this_provider": outside,
        "looks_incomplete": short_of,
        "unconfirmed": unconfirmed,
        "never_opened": no_game,
        "got_far": got_far,
        "files_per_try": counts,
        "resources": resources,
    }, indent=1), encoding="utf-8")

    files = sum(1 for r in resources if r.get("download"))
    print(f"{a.provider}/{a.id}: {files} files in {round(waited or 0)}s ({why}) "
          f"- {withheld} withheld as credential-bearing"
          + (f", {sum(outside.values())} from other hosts: {', '.join(sorted(outside))}"
             if outside else "") + f" -> {mf}")
    if short_of:
        print("  " + short_of)
    if unconfirmed:
        print("  " + unconfirmed)
    if no_game:
        print("  " + no_game)
    if got_far and (short_of or unconfirmed):
        print(f"  but it did ask for {', '.join(got_far)}, which a game reaches only "
              "once it is well under way")
    if not files:
        print("  still nothing after retrying. Run this game again later.")
        return 2
    return 5 if no_game else (3 if short_of else (4 if unconfirmed else 0))


if __name__ == "__main__":
    sys.exit(main())
