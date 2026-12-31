# The red menu (a trial)

A second game menu, shown in Yutu's own web view window: white with a soft light-blue glow, or the black and red
electric "Red core" look. The built-in menu (`desktop/moon-terrace`) is lighter and stays the standard one; this
one is there to try.

- **Switch, off by default:** `yutu-red-menu trial on` / `off` / `status`. With it on, SUPER + H, the pad's Home
  button, the dock and `yutu-terrace show|toggle|search` open this menu (`moonterrace/redtrial.py`).
- **Falls back by itself:** when the web view is missing, the page has not loaded in 8 s, it draws fewer than 20
  frames a second, the web part stops, or a game is running, the built-in menu opens instead. No error page.
- **Closed during games:** opening a game ends the window's process, so all of the web part's memory is given back;
  a game started any other way (Moon Mirror's game state) closes it too.
- **Locked down:** only its own page from the menu's server on 127.0.0.1; every other address is blocked twice
  (content filter + navigation check), no outside links, no new windows, memory-only storage, camera, microphone and
  every other permission refused (`lib/yutumenu/webview.py`). Programs start only from the menu's own list of tiles,
  never from a name the page sends (`lib/yutumenu/system.py`).

| Path | What |
|---|---|
| `web/` | the page, its pictures and videos (copied unchanged from the web test menu except names: see below) |
| `lib/yutumenu/` | the menu's server and the computer behind it; `webview.py` the window; `trial.py` the switch |
| `bin/yutu-red-menu` | the command |
| `tests/` | `python3 -m unittest discover -s tests` and `node tests/NAME_test.js` |

Changed from the web test menu, nothing else: no hand-tracking or speech files (the `vendor/` folder: camera and
microphone stay off), no outside product names on screen or in code (except a few names that only match programs and store
folders), the command and its folders renamed so both
can live on one computer.

NOT YET RUN ON LINUX (written 28 Dec 2026): the test machine checks it and measures it beside the built-in menu.

## Default look (31 Dec 2026)

The menu starts in "Yuehua": white with light blue and a soft ambient glow, moving effects off. The black and red
electric "Red core" look is unchanged: pick it under Appearance, Look. Yuehua lives in `web/css/frost.css`,
`YM.LOOKS.yuehua` (`web/js/data.js`) and the BASE settings in `web/js/studio.js`.
