# Game load results

How the games on behulusport.com behave when opened, and what of them can be saved.

The inspector (`serve.py` and `index.html`) opened games one at a time on the owner's PC,
signed in, with no bets. The only clicks were on intro screens ("Continue", "PLAY") and the
Live Vegas "Stay in the Game" prompt. No bet, spin or deal button was pressed, and the balance
was never changed.

Last updated 29 Dec 2026. The file-saving run was still going; the counts in
"Saving the game files" move until it finishes.

## What loads

| Provider | Games | Result |
|---|---|---|
| InOut | 92 | Reach their game screen. 13 were watched by hand. Fish Boom was refused once ("Couldn't launch that game right now") and loaded on the second try. |
| Mancala | 117 | Reach their game screen. The first load can take minutes, because the images download slowly, and its server often times out and then answers. |
| 2J | 154 | Reach their game. Horse Racing is drawn by the game and shows "Balance should be more than Br50 to play". |
| Live Vegas | 53 | **Open, but stay on the title screen** (see below). |
| behulusport.com's own games | 11 | Load inside the inspector, signed out so they cannot bet. Roulette and the two bingo games only link to the site. |

Every one of the 416 provider games was opened at least once, and no launch was refused outright.
2J Fishing (4000) failed once with a name-lookup error and opened on a later try.

InOut's catalogue grows: it listed 90 games on 27 Dec and 92 from about 16:08 on 28 Dec, adding
Dragon Pots (`dragon-pots-v3`) and Pharaoh Pots (`pharaoh-pots-v1`). Re-read the provider lists
rather than trusting an older count.

## Live Vegas tables stay stuck

- Blackjack A connects and its video plays, but the table details never arrive (limits show
  0 - 0 and the round shows 0), so it stays on its title screen.
- Live Roulette does the same, and shows "Still with us, Player?" over the table within about
  10 seconds. "Stay in the Game" clears it only for a moment. Auto Roulette (33:1) behaves the
  same way.
- The cause is not known. The balance of Br0 is a guess.

## No game has a video file (.m3u8 or .ts)

Confirmed by recording every file each game fetches, not just by watching:

- Live Vegas sends its live video over a WebSocket into a `blob:` video element (nanoStream
  H5Live, `nano.js`). It is a live broadcast, so there is no clip to download. Its player also
  contains HLS code, possibly for iPhones. Not tested.
- 2J, InOut and Mancala draw their games themselves, on a canvas. No video.

The only `.m3u8` and `.ts` files anywhere on the PC come from the owner's own race recorder, not
from these games.

## Saving the game files

Each game's files are recorded and downloaded on the owner's PC by `tools/capture_game_files.py`
and `tools/fetch_game_assets.py`. What that gets, and what it cannot:

- **Saved:** the code, pictures, sounds, fonts and data each game fetches. Every file's bytes
  are kept once, keyed by its address, so the files a provider's games share are not stored
  twice. 53 Live Vegas tables came to only 47.7 MB for this reason.
- **Not saved, by choice:** each game's launch address, which carries the account's session
  token, and every address that is not a file. A login, API or tracking address is listed in the
  record but never requested again, because asking for it a second time would act on the account.
- **Not possible:** the games will not run from these files. Every spin and result comes from
  the provider's own server, so the files are for looking at and listening to, not for playing
  offline.
- 2J's pictures and data arrive as `.doj` files in a scrambled format, and will not open as
  ordinary images.

Rough sizes, measured: Live Vegas about 3.4 MB a table, InOut 7 to 32 MB a game, Mancala about
10 MB, 2J 24 to 28 MB. All 416 games would come to roughly 7 GB and one to two days of
continuous running.

Nothing downloaded is committed here. `assets/` and `manifests/` are git-ignored, because the
files belong to the game companies and this repository is public.

## The records in this folder

- `results/games.csv` — all 416 provider games with provider, id, name, category and load status.
- `results/game-files.csv` — per game, how many files it fetched and how many bytes, plus
  anything that genuinely could not be saved.
- `results/clips/` — short animated GIFs recorded from the inspector's player while a game runs,
  made here from screenshots rather than downloaded. One per game is slow to make, so they cover
  a few games rather than all of them.

Neither CSV holds a launch URL or session value.

## Notes

- 2J allows one game session per account at a time. Opening two at once shows
  "Login anomaly (Error Code: 500004)".
- Opening games one by one took about 1½ to 2 minutes each, and slowed to about 10 minutes when
  it ran at the same time as the file downloads, which share the connection.
- The loop kept its progress in the browser page's storage, which did not survive the PC being
  restarted; that log was lost twice. A future run should write its progress to a file.
- Mancala carries other studios' games and serves some of them from other hosts
  (`originals.technology`, `cdn.akamaipics2.com`).
