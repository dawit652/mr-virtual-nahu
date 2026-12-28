# Game load results

Snapshot from 28 Dec 2026. The inspector (`serve.py` and `index.html`) opened games one at a
time on the owner's PC, signed in, with no bets. The only clicks were on intro screens
("Continue", "PLAY") and the Live Vegas "Stay in the Game" prompt. No bet, spin or deal button
was pressed, and the balance was never changed.

## What loads fully

| Provider | Listed | Checked by hand | Result |
|---|---|---|---|
| InOut | 90 | Fish Road, Joker Clash, Chicken Road Vegas, Aviafly, Rump and Halloween, Chicken Zombies, Twist New Year, Drop The Billionaire, Mines, Roulette, Sugar Daddy, Fish Boom, Avia Wheel | All reached their game screen. Fish Boom was refused once ("Couldn't launch that game right now") and loaded on the second try. |
| Mancala | 117 | Buccaneer Royale | Reached the game screen. The first load took about 5 minutes because its images download slowly. |
| 2J | 154 | Horse Racing, Sabong | Both reached the game. Horse Racing is drawn by the game and shows "Balance should be more than Br50 to play". |
| Live Vegas | 53 | Blackjack A, Live Roulette | **Do not load fully** (see below). |
| behulusport.com's own games | 11 | Aviator, Keno, Fast Keno, New Keno, Slots, Dice, Spin, Poker | Load inside the inspector, signed out so they cannot bet. Roulette and the two bingo games only link to the site. |

All 260 InOut, Mancala and Live Vegas launch requests returned a game address in one pass.

## Live Vegas tables stay stuck

- Blackjack A connects and its video plays, but the table details never arrive (limits show
  0 - 0 and the round shows 0), so it stays on its title screen.
- Live Roulette does the same, and shows "Still with us, Player?" over the table within about
  10 seconds. "Stay in the Game" clears it only for a moment. Auto Roulette (33:1) behaves the
  same way.
- The cause is not known. The balance of Br0 is a guess.

## Video files (.m3u8 and .ts)

None of the games checked uses them.

- Live Vegas sends its live video over a WebSocket into a `blob:` video element (nanoStream
  H5Live, `nano.js`). Its player also contains HLS code, possibly for iPhones. Not tested.
- 2J draws its games itself (canvas). No video.
- InOut and Mancala games are drawn by the game. No video.

## Game list

`results/games.csv` lists all 414 provider games with provider, id, name, category and the load
status of each. It holds no launch URL or session value, because those carry the account's token.

## Notes

- 2J allows one game session per account at a time. Opening two at once shows
  "Login anomaly (Error Code: 500004)".
- The one-by-one loop took about 1½ to 2 minutes per game.

## Opened one by one with no refusal (2J, 28 of 320 so far)

AVIATOR (2036), FORTUNE RABBIT (1051), NEON GOLD (1089), CRASH II (2026), GOLDEN CENTURY (1039),
MONEY MANIA (1033), Fortune Tiger (1036), Golden Ox (1037), GOLDEN BUFFALO (1048),
FORTUNE GEMS (1059), RISING FORTUNES (1023), LABUBU'S LUCKY BOX (1079), RAILROAD RICHES (1056),
KING KONG (1072), WILD BANDITO (1081), FISHDOM (4001), FORTUNE MOUSE (1054),
JIN JI MAHJONG (1032), FORTUNE GARUDA 500 (1095), SUPER ACE (1047), KANGAROO HEIST (1088),
WILD BOUNTY SHOWDOWN (1082), GATES OF OLYMPUS (1044), TRUMP IT (1066), LUCKY NEKO (1083),
PANDA MAGIC (1085), TRI-BALL LIGHTNING (1084), COIN STRIKE 2 (1092).

The InOut games were opened by the same loop before the PC shut down on 28 Dec; that log was
lost. This list is updated when the run finishes.

## Clips

`results/clips/` holds short animated GIFs recorded from the inspector's player while a game
runs: a few frames a second or two apart, taken as screenshots of the page. They are made here,
not downloaded from the game companies. One clip per game is slow to make, so they cover the
games worth watching rather than all 414.
