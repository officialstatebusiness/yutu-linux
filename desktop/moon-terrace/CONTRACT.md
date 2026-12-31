# Game menu: the contract between modules

Part 1 (sections 0 to 7, the core without the toolkit) written 20 Dec 2026, brought in line with the committed
code on 22 Dec 2026. **Part 2 (sections 8 to 15) is the visible part.**
Design: `docs/HOME-AND-DESKTOP-DESIGN.md`. In part 1 a section number means the design unless it says "Part 2"; in
part 2 it means this file unless it says "of the design". If this file and the design disagree, the design wins; report the difference. Shared names live in
`lib/moonterrace/model.py`: import them, never retype a word, an id, a path or a limit. Lines marked
**DECIDED:** close a border the design leaves open.

## 0. Rules for every module

- Runs on the test machine's interpreter (3.9, standard library only) and on the current one (3.13+): no `match`,
  no `X | Y` annotations evaluated at run time, no `tomllib`, no dataclass slots. Records are `typing.NamedTuple`.
- **Pure** modules (`model layout nav links library stores launch actions`, `moonmirror/home.py`,
  `yutupad/keys.py guide.py glyphs.py`) import with no GTK, GLib or cairo. `covers` and `peakcard` may use them
  only inside the one function that needs them. Nothing runs at import time but definitions.
- Every function that touches the environment takes `environ=None` (None = `os.environ`) and computes paths
  through the `model` path helpers. Tests pass a fake environ whose HOME is a temporary folder.
- Programs are argument lists only: never `shell=True`, `os.system`, `eval`, `exec`, or one command string.
- Every file read is treated as hostile: size-capped before reading (`MAX_SMALL_FILE_BYTES`, `MAX_LIST_FILE_BYTES`,
  `MAX_TILE_FILE_BYTES`), decoded as UTF-8 with `errors="replace"`, parsed tolerantly; a bad file is the same as a
  missing one. Names from disk are checked with the `model` validators before use; nothing builds a path from
  disk text without `os.path.basename` or a validator, and nothing follows ".." out of a folder it was given.
- Files called atomic are written to `tempfile.mkstemp(dir=<same folder>)`, flushed, `os.fsync`-ed, then
  `os.replace`-d into place; mode 0600 for files under `~/.config`, `~/.local/state` and the runtime folder.
- No timers, threads, polling or watches unless named below. Nothing grows without the limit named for it.
- No company, store, console, operating-system or pad-maker name anywhere, except in `stores.py` (10.1). The
  words a person sees come from `model.TEXT_*`, `TAB_*`, `HINT_*`, `*_TITLES`, `*_ITEMS`, `KIND_WORDS`, `KEY_HINTS`.
- Raise only what is listed. "Returns None" means: missing, unreadable or not valid; never an exception for bad data.

## 1. Neutral ids (5.3)

| Name | Value | Meaning |
|---|---|---|
| `SOURCE_CLIENT` | `client` | the store client |
| `SOURCE_LAUNCHER` | `launcher` | the multi-store launcher, with a runner from `RUNNERS = ("a", "b", "c", "side")` |
| `SOURCE_MENU` | `menu` | menu entries whose Categories hold `Game` |

- Only `stores.py` knows what `client`, `launcher` and the runners stand for.
- **Game key** (library index, unlinked list, link specs): `client:ID`, `launcher/RUNNER:ID`, `menu:MENU_ID`.
  `model.game_key(source, runner, ref)` builds it (raises `ValueError`); `model.parse_game_key(key)` reads it.
- **DECIDED:** a menu game's ref is checked as a menu id (`SAFE_ID`, the dock's rule, which allows "+"); store game
  ids use `GAME_ID` `[A-Za-z0-9._-]{1,128}`. Reason: a menu entry's id is a menu id, not a store id.
- **Link spec** (`yutu-terrace link KIND:REF`): `game:<game key>`, `app:MENU_ID`, `place:/full/path`,
  `action:NAME`. `model.parse_link_spec` and `model.link_spec`. Web and command tiles cannot be linked from the
  command line (`LINKABLE_KINDS`).

## 2. Tiles and the tile file (5.1, 5.5)

Kinds `KIND_GAME game`, `KIND_APP app`, `KIND_PLACE place`, `KIND_ACTION action`, `KIND_WEB web` (stage 2),
`KIND_COMMAND command` (stage 3). `OPENABLE_KINDS` = the stage 1 four.
**DECIDED:** web and command tiles are kept and checked on load, but stage 1 shows them as "Change link". Reason: the
design keeps every tile it cannot use and never removes one without asking.

| Kind | `source` | `runner` | `ref` | `argv` |
|---|---|---|---|---|
| game | `client`, `launcher` or `menu` | runner for `launcher`, else "" | store game id or menu id | () |
| app | "" | "" | menu id (`SAFE_ID`) | () |
| place | "" | "" | full normal path (`valid_place`) | () |
| action | "" | "" | one of `ACTION_NAMES` | () |
| web | "" | "" | http or https address (`valid_web`) | () |
| command | "" | "" | "" | program and arguments (`valid_command`) |

Path `~/.config/yutu/terrace.json` (`model.tile_file_path`), one backup `terrace.json.bak` beside it, lock file
`~/.config/yutu/terrace.lock` (`model.tile_lock_path`, `fcntl.flock`, exclusive). Exact shape:

```
{"version": 1,
 "rows": [{"id": "play", "title": "Play", "shape": "tall", "tiles": ["t1a2b3c4d"]},
          {"id": "apps", "title": "Apps", "shape": "wide", "tiles": ["t0f9e8d7c"]}],
 "tiles": {"t1a2b3c4d": {"kind": "game", "source": "client", "ref": "440", "added": 1766200000, "new": true},
           "t0f9e8d7c": {"kind": "app", "ref": "org.yutu.MoonMirror", "opened": 1766200500}},
 "unlinked": ["client:570"],
 "first_run_done": true}
```

- Tile keys: `kind` (required), `source`, `runner`, `ref`, `argv` (list), `title` (the owner's own), `name` (what the
  computer called the game or app when it was last there, so a broken tile still has its name), `picture`, `added`,
  `opened` (whole seconds since the epoch), `new` (bool). Empty strings, 0, false and empty lists are left out on save.
- `picture`: `""` (`PICTURE_AUTO`, the order of 5.4), `"drawn"` (`PICTURE_DRAWN`) or a full path (`valid_place`).
- Limits: `MAX_ROWS` 8, `MAX_TILES_PER_ROW` 200, `MAX_TITLE` 80 (titles go through `clean_title`; a longer
  name is cut to 80 with an ellipsis as its last letter),
  `MAX_UNLINKED` 2000 (oldest dropped), `MAX_TILE_FILE_BYTES` 4 MiB (bigger = broken).
- Load: the file, else `.bak`, else nothing (the caller builds the starter set). Rows: valid unique ids, a known
  shape, unique tile ids that exist in `tiles` (a tile id appears in one row only; first wins); rows `play` and
  `apps` always exist after a load (added empty). A tile whose kind is unknown or whose fields fail their check is
  kept as `Tile(id, kind, raw=<the stored object>)`, written back unchanged, shown as "Change link".
  The action `talk` (`RETIRED_ACTIONS`) stays a valid name, but nothing offers it while Askaroo cannot understand speech.
- An id that `run` cannot take (a leading "-", a bad pattern) is renamed on load to "t" + the first 8 hex digits of
  its SHA-256, the same on every load, in `rows` and `tiles` alike. A row with an unknown shape keeps its tiles and gets
  the shape `wide` (the starter rows get their own). The tiles of a row with a bad or repeated id, and of a 9th or
  later row, go to the end of Play (games) or Apps (the rest); only what is past 200 tiles in that row is dropped.
- **DECIDED:** a tile listed in no row is dropped on load, and unknown extra keys of an understood tile are dropped.
  Reason: neither can be seen or used, and keeping them would let the file grow.
- **DECIDED:** the time a tile was last opened is kept in the tile as `opened` (written by `run`). Reason: 5.3 needs
  "the time Yutu last opened the tile" and the tile file is already locked and atomic.
- Save: under the lock; if the current file loads cleanly it becomes `.bak` (copy to a temp file, `os.replace`);
  then the new file is written atomically. A broken file never replaces a good `.bak`.
- Looks, presets and look files never read or write it. Only `links.py` opens it.
- Tile ids: loaded ids must match `TILE_ID`; new ones come from `model.new_tile_id(taken)` ("t" + 8 hex digits).
- The Link tile ("+") is never stored: it is the last place of every ring (`nav`).
- Games go to row `play`, everything else to `apps` (`model.row_for_kind`).
- **DECIDED:** "No games found" (3.6): when row `play` holds no tiles and the library found no games, the
  stage shows one extra `game-stores` action tile before the Link tile, plus `TEXT_NO_STORES` (no store is set up) or
  `TEXT_NO_GAMES` (a store, but no game); it is not stored and `nav` counts it like a tile. Meanwhile the Game stores
  tile of the Apps row is not shown; it keeps its place in the file. Reason: it must vanish by itself once games
  appear. With games found but none linked, the Play row's "+" says `TEXT_NONE_LINKED`.
- Look keys of the "Game menu" page (8.4): `model.HOME_KEYS`, with the values `menu desktop last`,
  `hold game`, `wallpaper plain`, `MATERIALS` and `DEPTHS`. **DECIDED:** these spellings; Moon Mirror's look.py
  uses the same. Reason: home.py, the dock and the menu all read them and nobody else had fixed them.

## 3. State, cache and other files (9.2 and the rest)

| Path | Writer | Readers | Shape |
|---|---|---|---|
| `~/.local/state/yutu/home.json` | `moonmirror home` only | home.py | `{"mode": "menu"}` or `"desktop"` |
| `$XDG_RUNTIME_DIR/yutu/home.json` | home.py's `update_live` (runner and menu) | dock, home.py, app.py | `{"mode": "menu", "menu": "shown", "covering": true}` |
| `$XDG_RUNTIME_DIR/yutu/home.lock` | home.py | | the lock for the file above |
| `~/.cache/yutu/terrace/library.json` | library.py | library.py | `{"version": 1, "games": [<Game as object>], "gone": ["client:570"]}`; `gone` = keys seen once and not found now, optional, at most 4000 |
| `~/.cache/yutu/terrace/peaks/<64 hex>.png` | peakcard.py | stage.py | one drawn cover |
| `~/.cache/yutu/terrace/backdrop/` | theme.py | stage.py | at most `MAX_BACKDROPS` 8 pictures |
| `~/.cache/yutu/desk-frame/<16 hex>.png` | desk.py | theme.py | one still frame per moving wallpaper (Part 2, 13.4) |
| `$XDG_RUNTIME_DIR/yutu-terrace.sock` | app.py listens | CLI, home.py | the socket (section 5) |
| `$XDG_RUNTIME_DIR/yutu-terrace.back` | app.py only | app.py | empty; there while a menu that crashed on the screen has not come back (9.3) |
| `$XDG_RUNTIME_DIR/yutu-terrace.opening` | app.py only | app.py | empty; there while the menu waits for the window of what it has started (9.3) |
| `~/.config/yutu/look.json`, `look-colors.json` | Moon Mirror | app.py, theme.py | read only |
| `$XDG_RUNTIME_DIR/moonmirror/game.json` | Moon Mirror | app.py, launch.py | read only (`model.game_state_path`) |

- **DECIDED:** the live file also holds `mode`, the mode in force now. Reason: `--live` (9.3, 9.5) changes the
  live mode without the saved one, and `pieces()` must see it. `menu` is one of `off starting shown hidden`;
  a missing or unreadable live file reads as `Live(mode=None, menu="off", covering=False)` and the dock shows.
- **DECIDED:** with no `XDG_RUNTIME_DIR`, the live state and the socket are unavailable (reads give the default,
  writes are skipped). Reason: a stale file in a shared folder could hide the dock.
- **DECIDED:** when the library cache is missing or broken, the scan becomes the baseline and no game counts as
  new. "New" = in neither `games` nor `gone`, so a game whose drive was away for a while does not come back as new.
  Reason: a wiped cache must never flood the Play row.
- **DECIDED:** peak cards are pruned to `MAX_PEAK_CARDS` 512, oldest first, after each new card. Reason: no
  cache may grow without a limit, and a card is cheap to draw again.
- **DECIDED:** besides the runner, the menu writes `menu` and `covering` on every show and hide (`covering` = shown,
  drawn and the live mode is `menu`). Reason: a game hides the menu in game-menu mode without any switch.

## 4. Who may read and write where

| Module | Reads | Writes |
|---|---|---|
| model, layout, nav, glyphs, keys | nothing | nothing |
| links | tile file, `.bak` | tile file, `.bak`, lock, temp files in `~/.config/yutu` |
| library | menu entry folders (dock's `app_dirs` + `stores.extra_menu_dirs`), what stores.py reads, its cache | its cache file only |
| stores | the store client's and the launcher's folders, the sandbox export folders | nothing |
| covers | a chosen picture, `stores.cover_candidates`, icon folders (`stores.extra_icon_dirs` too) | nothing |
| peakcard | the peaks folder | the peaks folder |
| launch | tile file (through links), menu entries (through library), `game.json` | tile file through `links.edit`; the socket |
| actions | `~/.config/user-dirs.dirs` | nothing |
| home.py | the two home files, the look dict it is given | the two home files and the lock |
| yutupad/guide | `/sys/class/input/event*/device/...`, `/dev/input/event*` (read only, no grab) | nothing |

No module reads or writes anywhere else, and none touches the network.

## 5. Command words and the socket (10.1)

`bin/yutu-terrace` words are `model.COMMAND_*`: `daemon show hide toggle search link run leave stats`.
`run`, `link` and `stats` never load GTK (`NO_GTK_COMMANDS`).

| Command | Does |
|---|---|
| `daemon` | the service (app.py) |
| `show`, `hide`, `toggle`, `search` | one socket request; `show` and `toggle` start the service first when it is not running. A menu that cannot start, does not answer or answers `failed` is told in one desktop notice (`TEXT_MENU_NOTICE`), because a key has no terminal; not for `search`, after which the dock opens its own grid |
| `link KIND:REF` | `links.edit` adds the tile, then sends `reload` (no error when the menu is not running); `link` alone opens the Link sheet |
| `run TARGET` | `launch.run_tile(TARGET)`; a run spec (`model.valid_run_spec`) goes to `proto.run_spec` (Part 2, 9.2) |
| `leave` | sends `leave` and waits for `done` (the menu's half of the switch to the desktop, 9.4) |
| `stats` | sends `stats`, prints the JSON line |

- **DECIDED:** `leave` = settle the tiles, wash out to the plain wallpaper, unmap, then answer `done`. Reason: the
  design lists the word without a job, and 9.4 needs exactly this step from the runner.
- **DECIDED:** `run @NAME` runs a built-in action or power item (`@desktop`, `@sleep`, ...;
  `model.valid_run_target`), so the menu's own items also start through the compositor and never inside the
  menu's service. Reason: 5.6 says nothing the owner opens belongs to the menu.

Socket: `model.socket_path()`, folder owner-only. One request line (at most `MAX_REQUEST_BYTES` 512, UTF-8),
one reply line, then close.

| Request | Reply |
|---|---|
| `show` / `hide` / `toggle` / `search` / `link` / `reload` | `ok` (`no` if refused); those that show the menu answer after that has worked, `failed` when it did not |
| `show wait` | `drawn` once the first frame after the show is drawn (at once if already drawn); `failed` when it cannot be the home |
| `leave` | `done` after the surface is unmapped |
| `ping` | `pong` (home.py's 3 s hang check) |
| `stats` | one JSON object with the keys `model.STATS_KEYS` |
| `failed TARGET REASON` | `ok`; the card shows the failure. TARGET: a tile id or `@NAME`, as `run` was given it |

## 6. Imports (no cycles)

```
model      <- standard library only
layout     <- model                     nav      <- model
links      <- model                     actions  <- model
stores     <- model
library    <- model, stores; yutudock.apps and yutudock.launch inside functions only
peakcard   <- model; cairo inside draw_png only
covers     <- model, stores; the image decoder (GTK) inside decode_default only
launch     <- model, links, actions; stores and library inside functions only
app/stage/sheets/theme/status <- anything above, yutupad, yutudock, quickmoon, moonmirror.home; the toolkit through `tk`
proto      <- model, links, launch; app inside `daemon` only
moonmirror/home.py <- standard library only (never moonterrace, never GTK)
yutupad/keys <- standard library;  guide <- keys;  glyphs <- keys
```

- **DECIDED:** `library` reuses the dock's pure readers (`yutudock.apps.parse_desktop`, `app_dirs`, `SAFE_ID`,
  `yutudock.launch.exec_argv`) instead of a second menu-entry parser. Reason: one reader, one set of rules.
  `bin/yutu-terrace` puts `/usr/local/lib/yutu-dock`, `/usr/local/lib/moonmirror`, `/usr/local/lib/yutu-pad` and
  `/usr/local/lib/quickmoon` (or the repo folders beside it) on `sys.path`; the package itself is staged to `/usr/local/lib/moonterrace`.
- Tests: `desktop/moon-terrace/tests/test_<module>.py` add `../lib`, and for library and launch also
  `desktop/full-moon/system/usr/local/lib/yutu-dock`, to `sys.path` (pattern of `quick-moon/tests`). home.py
  tests: `desktop/moon-mirror/tests/test_home.py`. Pad tests: `desktop/full-moon/tests/test_yutupad.py`.

## 7. Module by module

### layout.py: pure screen maths (3.1, 6.2; tests 12.1 "Layout")

- `DepthParams(camera_u, turn_step, max_turn, setback_u, lift_z_u, lift_scale, rise)` (NamedTuple) and
  `DEPTH_PARAMS = {deep: (1200, 2.5, 12, 20, 147, 0, 0.18), gentle: (1200, 1.25, 6, 10, 147, 0, 0.18),
  flat: (0, 0, 0, 0, 0, 1.08, 0.12)}`; `lift_scale` 0 = from the perspective (1200 / (1200 - 147) = 1.14).
- `u_of(height) -> float`: height / 1080. `text_px(step, u, text=1.0) -> int`: `round(step * u)`, never under
  14, then times `text`. `text_factor(size) -> float`: 1.0 to `MAX_TEXT` 1.3 from the look's `fonts.size`.
- `metrics(width, height, scale=1.0, text=1.0) -> model.Metrics`: every number of 3.1 in whole logical px (`scale` is
  kept for the stage, which snaps to device px; `text` is the factor of the words). On a low screen the title keeps its size. Raises `ValueError` for a size under 320x240 or not a number.
- `solve_offsets(metrics, row, depth, lifted) -> tuple of float`: centre distance from the axis of places
  1..`half`, solved on screen so the drawn gap is 32u between resting tiles and at least 12u beside the lifted one
  (D4). Deep at 1920x1080 gives 259, 526, 806, 1102 (Play) and 291, 593, 909 (Apps), each within 1 px.
- `places(metrics, row, depth, focused) -> tuple of model.Place`: offsets `-half..half` in order; offset 0 is
  lifted only when `focused` (only the row in use has a lifted tile). `row` 0 = Play, 1 = Apps.
- `place_at(metrics, row, depth, offset, lifted) -> model.Place`.
- `pointer_tilt(place, x, y, depth, metrics=None) -> model.Tilt`: toward the pointer, at most 6° each way, scale 1.06;
  Flat gives no turn, lift only. **The stage must pass `metrics`**: only then are the lift and then the turn held back
  so that the gap to the neighbours stays 12u or more and the whole turn stays within 12°.
- `project(metrics, place, tilt=None)`: the four drawn corners (top left, top right, bottom right, bottom left) in screen
  px, the reference for the stage's transform (Part 2, 10.2). `drawn_box(metrics, place, tilt=None)`; `row_reach(metrics, row,
  depth) -> (whole, half)`; `lift_factor(depth)`; `nudge_px(metrics)`.
- `flat_needed(depth, quality, always_light, has_3d, slow) -> bool`: True for depth flat, quality "light",
  "Always light", no 3D (safe start, some VMs) or `slow`. `too_slow(avg_ms_a, avg_ms_b) -> bool`: both of the last
  two moves averaged over `FLAT_FRAME_MS` 12 ms.
- Never: a turn over `MAX_TURN_DEG`, a tilt over `MAX_TILT_DEG`, text under 14 px, overlapping tiles, a lifted
  tile that reaches the title box. Raises `ValueError` for a bad row or depth.

### nav.py: pure focus model (3.1, 3.4 Move, 4.1, 4.2; tests "Navigation")

- `class Nav(lengths, focus_row=0)`: `lengths` = tiles per row, the Link tile not counted. Raises `ValueError`
  for no rows or a length outside 0..200. A ring has `lengths[row] + 1` places; index `lengths[row]` is the Link
  tile (the seam). Each row remembers its own axis index.
- `.focus_row`; `.index(row=None) -> int`; `.ring_len(row) -> int`; `.is_link(row, index) -> bool`.
- `.move(step) -> NavMove`: along the focused row, wrapping (`wrapped` True when it crosses the seam).
- `.change_row(step) -> NavMove`: `NAV_ROW`, or `NAV_NUDGE` (old == new) past the top or bottom row (4u bump).
- `.page(direction, whole) -> NavMove`: `whole` places (`RowMetrics.whole`), stopping at the seam. `.first()`, `.last()`
  (Link tile). For `NAV_ROW` and `NAV_NUDGE`, `old` and `new` are ROW numbers; for the others, ring indexes.
- `.focus(row, index) -> NavMove`: pointer click, or back to the tile that was opened.
- `.set_lengths(lengths, keep=None)`: after a link or unlink; indexes are clamped; `keep=(row, index)` sets one.
- `.visible(row, half) -> tuple of (offset, index or None)` for offsets `-half..half`: a ring of L places fills
  offsets `-(L-1)//2 .. L//2` around the axis and leaves the rest None, so no tile is drawn twice.
- Move mode: `.start_carry() -> bool` (False on the Link tile), `.carry(step) -> NavMove` (stops at the first and
  the last real tile and never wraps), `.drop() -> (row, old_index, new_index)`, `.cancel() -> (row, index)`, both None
  when nothing is carried; `.carrying` bool. `.move()` carries while carrying; `.set_lengths()` ends a carry.
- `.lengths`, `.indexes`; `repeat_at_ms(n)`, `repeats_due(held_ms)`.
- `repeat_delay_ms(n) -> int`: delay before repeat n (0-based) of a held direction: 380, then 110, 95, 80, 65, 50,
  50 ... (`REPEAT_*`). **DECIDED:** 15 ms steps. Reason: the design says only "speeding up to every 50 ms".
- Never: a clock, a timer or a queue; the caller passes time and repeats.

### links.py: the tile file (5.2, 5.5; tests "Tile file")

- `from_json(data) -> (Doc, notes)` (raises `ValueError` for data that is no tile file; `load` then falls
  back); `to_json(doc) -> dict` (section 2 shape; `raw` tiles verbatim).
- `load(environ=None) -> (Doc or None, where, notes)`: `where` is `"file"`, `"bak"` or `"none"`.
- `save(doc, environ=None) -> str` (the path): locked, `.bak`, atomic. Raises `OSError` only when it cannot write.
- `locked(environ=None)`: context manager holding the lock.
- `edit(change, environ=None, starter=None) -> Doc`: lock, load (else `starter()`, else an empty two-row Doc),
  `change(doc) -> Doc`, save, unlock. The CLI, `run` and the menu all write through it.
- `starter_app_ids(apps) -> tuple of str`: `STARTER_APPS` resolved against `{id: app}` (objects with
  `.categories`, as `yutudock.apps.App`): the fixed id when installed, else the first installed id (A to Z) that the app
  grid shows and whose Categories hold the role's category; missing roles are left out.
- `starter_doc(games, app_ids, now) -> Doc`: Play row = up to `FIRST_RUN_GAMES` 12 of `games` (already sorted most
  recent first), Apps row = `app_ids` then `STARTER_ACTIONS` (AI Code, Desktop); `first_run_done` True.
- `add(doc, spec, now, title="", first=False) -> (Doc, tile_id or None)`: into `row_for_kind`; at the front when
  `first`; the same spec already in that row returns its id; a full row returns None; a game leaves `unlinked`.
- `unlink(doc, tile_id) -> Doc`: a game's key goes into `unlinked`. `restore(doc, tile, row_id, index) -> Doc`
  (the 5 s Undo; the menu keeps the Tile meanwhile).
- `move(doc, tile_id, index) -> Doc`; `rename(doc, tile_id, title) -> Doc`; `set_picture(doc, tile_id, value)`;
  `relink(doc, tile_id, spec, repair=False) -> Doc` (the very Doc when a tile opens `spec` already; the own title and
  picture stay only with `repair`, for a broken tile); `mark_opened(doc, tile_id, now) -> Doc` (also clears `new`).
- `first_run(doc, games, now) -> Doc`: when `first_run_done` is False: link up to 12 most recent; it is done once a
  game is linked (the caller shows `first_show_words(linked, found)`).
- `auto_add(doc, new_games, now) -> Doc`: new games not linked and not unlinked go first in Play with `new`, at most
  `FIRST_RUN_GAMES` 12; `left_over(doc, new_games) -> int`: how many stay in Search (`more_games_words`).
- `remember_names(doc, games, apps) -> Doc`: fills the `name` of each tile that is there now.
- `find(doc, spec) -> tile_id or None`; `linked_specs(doc) -> set of str` (`link_spec` texts, for the ticks).
- `tile_title(tile, game=None, app_name="") -> str`: own title, else the game's, the app's, the known folder's title or
  the path's last part, the action's title, the `name` it had last, else `TEXT_UNKNOWN_GAME`, `TEXT_UNKNOWN_APP` or
  `TEXT_UNKNOWN_LINK`; never empty and never an id.
- Raises `KeyError` for an unknown tile id or row id, `ValueError` for a spec that fails its check.
- Never mutates a Doc; never removes a tile the owner did not unlink; never re-adds an unlinked game by itself.

### library.py: games found on the computer (5.2 item 6, 5.3; tests "Library and stores")

- `menu_dirs(environ=None) -> list`: `yutudock.apps.app_dirs(environ)` plus `stores.extra_menu_dirs(environ)`
  not already in it.
- `find_menu_entry(app_id, environ=None) -> (path, entry) or None`; `menu_exec_argv(entry, path="") -> list or None`.
- `find_menu_games(environ=None) -> list of Game`: shown entries whose Categories hold `Game`, minus those
  `stores.is_duplicate_entry` names and minus those `launch.menu_game_argv` refuses (a shell line, the strong-card
  wrapper): they stay in the Apps tab, where the dock opens them; `icon` and `window` (StartupWMClass) filled.
- `read_all(environ=None) -> list of Game`: the three sources, `dedupe`, `sort_recent`, at most
  `MAX_LIBRARY_GAMES` 2000. Budget: 500 games in 50 ms.
- `dedupe(games) -> list`: one per key; `sort_recent(games) -> list`: last played first, then title A to Z, key.
- `load_cache(environ=None) -> list or None`; `save_cache(games, environ=None, gone=())` (atomic). Menu entries in
  sub-folders have the dock's ids ("sub-name"); `find_menu_entry` finds them too.
- `refresh(environ=None) -> model.Scan`: `read_all`, compare with the cache (`baseline` when there is none), save.
- `index(games) -> {key: Game}`.
- `class ReadGate(min_gap_s=REREAD_MIN_S)`: `.want(event, path, known_keys, now) -> bool`: True only for a create
  or move-in event (`"created"`, `"moved"`), whose `stores.record_key(path)` is not already known (None = not a
  record = False), and at most once per 10 s. Change events are always False.
- `last_played_words(then, now, never=False) -> str`: `TEXT_LAST_PLAYED` with today / yesterday / N days (to 13) / N weeks
  (to 8) / N months (to 11) / over a year; with `then` 0 `TEXT_NOT_PLAYED` when the
  store itself says so (`Game.never`), else the kind word "Game".
  Callers pass `game.last_played or tile.opened` (5.3: the store's time, else when Yutu last opened the tile).
- Never: watch anything itself (app.py owns the watches, only while shown), run a program, write but its cache.

### stores.py: the only file with store details (5.3, 5.4, 5.6; 10.1)

- `find_client_games(environ=None) -> list of Game`: every library folder, installed records only (state flag 4),
  tools skipped; `last_played` from the client's account config where it exists.
- `find_launcher_games(environ=None) -> list of Game`: its four installed lists, titles from its title caches (else
  the install folder's name, else `TEXT_UNNAMED_GAME`),
  runner codes `a b c side`; `hint` = what `cover_candidates` needs later (opaque, at most `MAX_HINT`).
- `extra_menu_dirs(environ=None) -> list`, `extra_icon_dirs(environ=None) -> list`: the sandbox export folders.
- `is_duplicate_entry(app_id, entry, path="") -> bool`: a menu entry that opens a store game link, a shortcut the
  launcher wrote, the store apps' own entries, or their compatibility-tool manager. `library` also leaves out Yutu's
  own starter ids.
- `launch_argv(source, runner, ref, environ=None) -> tuple or None`: what starts a store game (client or launcher
  link, as 5.6 says, never wrapped in `yutu-game`). None for `menu` or an invalid ref.
- `expected_windows(source, runner, ref) -> tuple of str`: always `()` today: the first new window ends the "Starting"
  card. Client ids are digits only.
- `cover_candidates(game, environ=None) -> list of model.Cover`: steps 2 to 4 of 5.4 in order (`COVER_OWNER_ART`,
  `COVER_STORE_CACHE` both layouts, `COVER_LAUNCHER_CACHE`); paths may not exist; covers.py checks them.
- `watch_dirs(environ=None) -> list`: the folders whose new records mean a new game.
- `record_key(path) -> str or None`: the game key a record file stands for.
- `parse_keyvalues(text) -> dict`: the small reader for the client's text files; nesting depth at most 32;
  `{}` for garbage; never raises.
- Never: write, run, download, read outside the store and export folders, or let a store word leave this file
  except inside opaque `hint` text and argv.

### covers.py: covers from the computer (5.4; tests "Covers")

- `icon_paths(icon, environ=None) -> list`: a large picture for a menu entry's Icon (an absolute path as is; else
  the icon folders of the data dirs and `stores.extra_icon_dirs`, largest size first).
- `candidates(tile, game=None, app_icon="", environ=None, named=True) -> list of model.Cover`: 5.4 order: the chosen
  picture, `stores.cover_candidates(game)`, `icon_paths`, then `COVER_DRAWN` (path ""). `PICTURE_DRAWN` gives only drawn.
  `named`: the picture has to carry the name (a game's tile has none under it), so a game's bare icon is left out.
- `image_size(path) -> (w, h) or None`: from the PNG or JPEG header, reading at most 64 KiB.
- `acceptable(path) -> bool`: a regular file, at most 20 MiB, at most 4096 px a side.
- `pick(tile, game=None, app_icon="", environ=None) -> model.Cover`: the first acceptable, else drawn.
- `class CoverCache(limit=MAX_COVERS)`: `.get(key)`, `.put(key, value)` (least recently used goes past 48),
  `.drop_all()`, `.keys()`, `len()`. `cache_key(path, w, h, mtime) -> str`.
- `pick` returns `Cover("drawn", "")` for a drawn cover: the caller then runs `peakcard.ensure`. Icons are PNG or JPEG only.
- `class Decoder(deliver, decode=None)`: `.request(key, path, w, h)`, `.cancel_all()`, `.pending()`,
  `.join(timeout)`. One worker thread, started
  on the first request and ending when its queue (at most 96) is empty; `deliver(key, picture or None)` is called
  on that thread (app.py hands it to the main loop). `decode_default(path, w, h)`: decodes at tile size, never larger.
- Never imports a network module (`socket`, `http`, `urllib`, `ssl`, `ftplib`, ...); a test checks `sys.modules`.

### peakcard.py: drawn covers (5.4; tests "Drawn covers")

- `PathOp(op, pts)`: op in `M L C Q Z`, pts a tuple of (x, y). `peak(x0, x1, base, h, lean=0.0, rng=None)` and
  `cloud(x, y, s, flip=False) -> tuple of PathOp`: the same numbers as `branding/tools/make_wallpaper.py`.
- `seed(title) -> int` (from the SHA-256 of the cleaned title). `contrast(a, b) -> float` (WCAG ratio).
- `CardSpec(title, w, h, background, layers, cloud, text_color, text_box)`; `spec(title, colors, w, h) -> CardSpec`:
  pure; colours from `model.clean_colors`; title contrast 4.5:1 or more; no seal. `name_px`: the smallest size of
  the name (14, more with large text; 0 = none, the tile writes it): at most three lines, then an ellipsis.
- `card_path(title, colors, w, h, environ=None, name_px=14) -> str`: `peaks_dir/<sha256 of title, colours, sizes>.png`.
- `ensure(title, colors, w, h, environ=None, draw=None, name_px=14) -> str or None`: draws once (atomic), prunes to 512.
- `draw_png(spec, path)`: cairo, imported inside; no SVG step.

### launch.py: tile to what runs (5.6, 3.6; tests "Launch")

- `plan(tile, game=None, environ=None, game_active=False, entry=None) -> model.LaunchPlan`:

| Tile | argv | timeout | card |
|---|---|---|---|
| client or launcher game | `stores.launch_argv(...)` as is | 45 s | yes |
| menu game | `("yutu-game",) + exec argv of its entry` | 45 s | yes |
| app | `("yutu-dock", "open", ID)` | 8 s | yes |
| place | `("gio", "open", PATH)` | 8 s | yes |
| action | `actions.argv_for(name, game_active)` | 8 s | no |
| anything else, or not `openable` | () with `problem` set | | |

  `expect` = `stores.expected_windows` for store games, `(game.window.lower(),)` for a menu game with one, else ().
  `problem` is a sentence for the owner: `REASON_SHELL` (the entry's Exec is a shell line: refused, never started),
  `REASON_WRAPPER` (it asks for the strong card), `REASON_TALK`, `REASON_GONE` (also a place that is no folder), `REASON_BROKEN`,
  `REASON_NOT_YET`. An entry that already starts with `yutu-game` is not wrapped twice.
  **DECIDED:** places open with `gio open`; action tiles show no "Starting" card. Reasons: it is always installed
  with GLib and opens the owner's file manager; actions change Yutu itself and have no window to wait for.
- `plan_target(target, environ=None, game_active=False) -> LaunchPlan`: `@NAME` items (`actions.argv_for` or
  `actions.power_argv`).
- `exec_request(target) -> str`: the one compositor request line app.py sends, same form as the dock's launch
  request, running `yutu-terrace run TARGET`. Raises `ValueError` unless `model.valid_run_target(target)`.
- `run_tile(target, environ=None, spawn=None, send=None, now=None) -> int`: the `run` command: load the tile file,
  `plan`, start argv in its own session (stdin, stdout, stderr to the null device),
  wait at most `RUN_WAIT_S` 8 s for the child with one blocking wait, then `links.edit(mark_opened)`; an early non-zero
  exit (or a start error) sends `failed TARGET REASON` instead, for `@NAME` too (reason at most 160 characters, one
  plain sentence; codes and the system's own words go to the log only). Returns 0 when started, 1 when not,
  2 for a bad target.
- `class StartWatch(plan, started_at)`: `.feed(event_line, now) -> state`, `.fail(reason)`, `.expired(now) ->
  bool`, `.state` in `WATCH_WAITING`, `WATCH_SEEN`, `WATCH_FAILED`, `WATCH_TIMEOUT` (module constants
  `"waiting" "seen" "failed" "timeout"`). Seen = an `openwindow` event whose class matches `expect` (any class
  when ()). No timer inside; app.py owns the one timeout. Also `.remaining(now)`, `.deadline`, `.reason`,
  `.wait_on()` (its time is up, but it goes on with no limit).
- `read_game_active(environ=None) -> bool`; `failed_request(tile_id, reason) -> str`; `send_failed(tile_id, reason,
  environ=None, timeout=1.0) -> bool`; `spawn_default(argv, cwd=None)`; `wait_exit(proc, timeout)`;
  `reason_for_status(status)`; `reason_for_error(error)`; `parse_open_window(line)`; `clean_reason(text)`.
- Never: a shell; `yutu-game` around a store link; the menu or a store under the strong-card wrapper; any program that queries the graphics cards.

### actions.py: built-in actions and places (3.3, 3.5, 5.6)

- `ACTIONS`: tuple of `model.Action` in `ACTION_NAMES` order, without `RETIRED_ACTIONS`, with these argv:
  `desktop ("moonmirror", "home", "desktop")`; `appearance ("moonmirror",)`; `game-stores ("yutu-stores",
  "window")`; `ai-workspace ("yutu-ai", "here", "--window")`; `quick-settings ("yutu-quick", "panel", "toggle")`;
  `game-mode ("moonmirror", "game", "on")` or `"off"` when game mode is on. `talk` has
  none: he cannot understand speech yet. `model.ACTION_APPS`: the actions that open the one window of an app.
- `get(name) -> Action or None`; `argv_for(name, game_active=False) -> tuple or None`; `title_for(name) -> str`.
- `power_argv(name) -> tuple or None`: `sleep ("systemctl", "suspend")`, `restart ("systemctl", "reboot")`,
  `shutdown ("systemctl", "poweroff")`; the menu asks once first (`TEXT_CONFIRM`).
- `place_table(environ=None) -> tuple of (title, path)`: `PLACE_KEYS` order; Home, then each folder from
  `user-dirs.dirs` (only `"$HOME/..."` or absolute values, each passing `valid_place`), else `$HOME/<Title>`. Names
  only, whether the folder exists or not: a tile whose folder was deleted keeps its title (`links.tile_title`), and
  `place_path(key)` still finds it, so opening it can say that it is gone.
- `place_choices(environ=None)`: those of them that exist. It alone decides that a folder can be offered; the Link
  sheet, search and "Choose a file" take its answer as it is.
- **DECIDED:** "Game mode" turns game mode on, or off when it is on. Reason: Moon Mirror has `on` and `off`, no
  toggle, and a tile that could only switch on would be a trap.

### desktop/moon-mirror/lib/moonmirror/home.py: the switch (9; tests "Home")

- Constants: `MODE_MENU "menu"`, `MODE_DESKTOP "desktop"`, `MENU_OFF "off"`, `MENU_STARTING "starting"`,
  `MENU_SHOWN "shown"`, `MENU_HIDDEN "hidden"`, `GRACE_S 4.0`, `ANSWER_S 3.0`, `CRASH_LIMIT 3`,
  `CRASH_WINDOW_S 60`, `NOTICE` = "The game menu could not start. You are on the desktop."
- Records: `Live(mode, menu, covering)`, `Pieces(bar, dock, desk)`, `Now(mode, menu, covering, bar_up)`,
  `Facts(menu_running, menu_drawn, menu_answers, crashes, at_login, live_only, keep_bar, keep_dock, desk_wanted,
  bar_wanted)`, `Step(action, arg="", timeout_s=0.0, on_fail=())`.
- Steps (`STEP_*`): `save-mode`, `live-mode`, `start-menu`, `show-menu` (`show wait`, timeout 0 = no limit),
  `cover`, `uncover`, `stop-bar`, `start-bar` (waits for the bar's layer to open), `stop-desk`, `start-desk`,
  `leave-menu` (`leave`, then `done` within 3 s), `stop-menu`, `notice`. No step reloads anything.
- `saved_path(environ=None)`, `live_path(environ=None)`, `lock_path(environ=None)`.
- `read_saved(environ=None) -> str or None`; `write_saved(mode, environ=None)` (atomic; raises `ValueError` for a
  bad mode). `read_live(environ=None) -> Live`; `update_live(environ=None, mode=None, menu=None, covering=None)
  -> Live` (locked, atomic, the `game.py` hold and release pattern).
- `start_mode(start_in, saved) -> str`: `last` gives the saved mode, desktop when none.
- `pieces(eff, live, saved=None) -> Pieces`: desktop mode: today's `want_bar` rule, the dock shown, the desk as
  the look says; menu mode: the bar only when `home.menu_hides_bar` is off, the dock shown only while not
  covering or when `home.menu_hides_dock` is off, no desk. Pure: reads only `eff` and its arguments.
- `plan(now, want, facts) -> tuple of Step`: pure. To the menu: start, `show-menu` (`GRACE_S` at login, with an
  `on_fail` that raises the bar and keeps waiting with no limit), `cover`, stop bar and desk. To the desktop:
  `start-bar`, `live-mode`, `uncover`, `leave-menu` (always asked, because systemd may start a crashed menu again meanwhile;
  on fail `stop-menu`, but only for a menu that was on screen), `start-bar` once more when the bar was up at the start
  (a second key press may have stopped it meanwhile), desk. `crashes >= 3` or a menu that does not answer:
  the desktop with `live-mode` only and `notice`. Every path, failures included, ends with a bar or a menu.
- `run(steps, io, environ=None, clock=None) -> bool`: `io` has `service(verb, unit, timeout_s=0.0) -> bool`,
  `ask_menu(line, timeout_s) ->
  str or None`, `start_bar(timeout_s) -> bool`, `stop_bar() -> bool`, `desk(on) -> bool`, `notice(text) -> bool`.
- A failed step with `on_fail` runs that branch INSTEAD of the remaining steps. `stop-menu` gives the unit `STOP_S` 1 s,
  then kills it. A menu counts as hung only when it is on screen (`covering` or `shown`) and silent on `ping`; a silent menu
  that is still starting is never stopped. Successful steps write the live file: `cover` = shown + covering, `leave-menu` =
  hidden, `stop-menu` = off.
- `login_start(eff, io=None, environ=None) -> bool`: the first switch of a session (Part 2, 11.4). `gather(eff, io, environ, at_login,
  live_only) -> (Now, Facts)`; `home_switch(eff, name, default=True)`; `start_in(eff)`; `bar_wanted(eff)`; `desk_wanted(eff)`;
  `class SystemIO(run=None, spawn=None, environ=None, clock=None)`. Its `clear_old_failure(unit)` runs before `start-menu`
  and before the start by `yutu-terrace show` and the like: when `crashes(unit)` found a failure more than `CRASH_WINDOW_S` old,
  `systemctl --user reset-failed`, because systemd's count of starts (90 s) would still refuse the start.
- `main(argv=None, io=None, environ=None, eff=None) -> int`: `moonmirror home menu|desktop|toggle|status [--live]`.
- Never: GTK, a look file write, a compositor reload, a watchdog timer.

### desktop/full-moon/system/usr/local/lib/yutu-pad/yutupad/keys.py: button map and repeat (4.1, 4.4)

- Kernel input codes: `EV_KEY 1`, `EV_ABS 3`; `BTN_SOUTH 0x130`, `BTN_EAST 0x131`, `BTN_NORTH 0x133`,
  `BTN_WEST 0x134`, `BTN_TL 0x136`, `BTN_TR 0x137`, `BTN_TL2 0x138`, `BTN_TR2 0x139`, `BTN_SELECT 0x13a` (View),
  `BTN_START 0x13b`, `BTN_MODE 0x13c` (Home), `BTN_DPAD_UP..RIGHT 0x220..0x223`; `ABS_X 0`, `ABS_Y 1`,
  `ABS_HAT0X 0x10`, `ABS_HAT0Y 0x11`.
- Actions (`ACT_*`): `up down left right open back options search menu quick page-back page-on letter-back
  letter-on home`. South open, East back, West options, North search, Start menu, View quick, shoulders page,
  triggers letter, Home home.
- `action_for_button(code) -> str or None`; `action_for_hat(code, value) -> str or None`;
  `stick_action(x, y, lo, hi) -> str or None` (dead zone: half of each half range); `REPEATING` frozenset.
- `action_for_event(ev_type, code, value) -> str or None`; `decode_events(data)`.
- `IGNORED_PADS = frozenset({(0x28DE, 0x11FF)})` (the store client's virtual pad); `ignored(vendor, product)`.
- `HOME_HOLD_MS 1000`; `home_decision(in_game, setting, held_ms) -> "show" | "wait" | "ignore"`: not in a game:
  show; in a game with `hold`: show at 1000 ms, wait before; `game`: ignore.
- `REPEAT_*` and `repeat_delay_ms(n)`: the same numbers as `nav` (a moonterrace test compares them).
  **DECIDED:** two copies. Reason: quick settings use the pad without the game menu, and nav must not need yutupad.

### yutupad/guide.py: the masked Home-button file (4.4, 6.5)

- `EVIOCSMASK = 0x40104593`; `key_bitmap(codes) -> bytes` (96 bytes, one bit per key code);
  `mask_struct(ev_type, size, address) -> bytes` (`struct.pack("=IIQ", ...)`).
- `pad_nodes(sys_root="/sys", dev_root="/dev") -> list of (path, vendor, product)`: event devices with
  `BTN_SOUTH` in their key capabilities, `keys.ignored` ones left out, at most 16.
- `open_masked(path, opener=os.open, ioctl=fcntl.ioctl, dev_root="/dev", need_char=True) -> int`: read
  only, non-blocking, close-on-exec; only
  `BTN_MODE` key events pass, every other event type is masked off. Raises `OSError`.
- `parse_events(data) -> list of (type, code, value)` (whole `input_event` records only); `home_changes(events)`: the Home
  button's presses and releases among them.
- Never: grab a device, write to one, or keep a pad file open while the pad library owns it.

### yutupad/glyphs.py: the diamond hints (3.7, 4.3)

- `Dot(cx, cy, r, filled)`, `Bar(x, y, w, h, radius, other=None)`, `Hint(glyph, word)`.
- `diamond(filled, size) -> tuple of Dot`: north, east, south, west; `filled` one of `south east west north`.
- `bar(side, size) -> Bar` (left = View, right = Start; `.other` = the outline beside it).
  `pad_hints(context, size=14) -> tuple of Hint`; `key_hints(context) -> tuple`.
  Contexts: `home`, `sheet`, `search`, `move`. Home words: Open, Back, Options, Search, then the bar with Menu
  and the bar with Quick settings; keyboard: the four of `model.KEY_HINTS`. In `move`: Drop, Back.
- Never: letters, colours or shapes of any pad maker.

---------------------------------------------------------------------------------------------------
# Part 2: the visible part

Fixed 22 Dec 2026. Part 1's modules, `home.py` and `yutupad`'s `keys guide glyphs` are finished: use them as they are
and report a needed change instead of making it. New names in `model.py` for part 2: `REQUEST_LINK`, `valid_run_spec`,
`spec_tile_id`, `RUN_SPEC_KINDS`, `TEXT_NO_RESULTS`, `desk_frames_dir`, `desk_frame_path`.

## 8. Who owns what

| Package | Files | Tests |
|---|---|---|
| shell | `desktop/moon-terrace/`: `bin/yutu-terrace`, `lib/moonterrace/app.py`, `proto.py`, `systemd/yutu-terrace.service`, `systemd/yutu-terrace-fallback.service`, `README.md` | `test_proto.py`, `test_cli.py` |
| stage | `lib/moonterrace/stage.py`, `theme.py` | `test_stage_plan.py`, `test_theme.py` |
| sheets | `lib/moonterrace/sheets.py`, `status.py` | `test_sheets_plan.py`, `test_status.py` |
| pad | in `desktop/full-moon/`: `system/usr/local/lib/yutu-pad/yutupad/reader.py`, `system/etc/udev/rules.d/71-yutu-pad.rules`, `skel/.config/hypr/yutu-terrace.lua`, two edits in `skel/.config/hypr/hyprland.lua` (the `pcall(dofile, ...)` line; the `yutu-dock-glass` rule goes), `packages.txt` (`libmanette`) | `desktop/full-moon/tests/test_yutupad_reader.py`, `test_terrace_session.py` |
| dock-quick | `yutudock/apps.py app.py style.py`; `quickmoon/commands.py app.py`; `tea/applications/org.yutu.GameStores.desktop` | the dock's tests, `desktop/quick-moon/tests`, the `tea/tests` that check that entry |
| mirror | `moonmirror/look.py tokens.py settings_spec.py apply.py render.py cli.py app.py desk.py`; `desktop/moon-mirror/share/applications/org.yutu.MoonMirror.desktop` | `desktop/moon-mirror/tests` |
| packaging | `os/build.sh` (staging only); `askaroo/sync/lint/brandlint.py terms.json allow.json`; `docs/OMEN-FIRST-RUN.md CUSTOMIZATION-PARITY.md ROADMAP.md` | new files in `os/archiso/tests`; the lint's own |

Staged places: `bin/yutu-terrace` to `/usr/local/bin/`, `lib/moonterrace/` to
`/usr/local/lib/moonterrace/moonterrace/`, the units to `/etc/systemd/user/` beside the dock's. `tests/` is not
staged.

## 9. The program: proto.py and app.py

### 9.1 Rules for toolkit modules

- `app stage sheets status theme` and `yutupad/reader` import **no `gi` at the top**, so all of them import on the
  test machine. Decisions are functions and `NamedTuple`s at the top of the file, tested without the toolkit.
- Classes that need the toolkit take `tk`, one `types.SimpleNamespace` made once by `app.load_toolkit()`: `Gtk Gdk Gsk
  Graphene GLib Gio Pango GdkPixbuf LS` (`LS` is None without layer-shell). They never import `gi` themselves; the one exception is the pad
  library, which `reader.start()` loads because it may be missing. Plain GTK4, no libadwaita.
- **Threads.** Every widget call, `Nav`, the current `Doc` and all callbacks: the main thread. app.py makes one
  `quickmoon.worker.Worker("yutu-terrace", post)` (`post` = `GLib.idle_add`) for file work and tools:
  `library.refresh`, `links.edit`, `yutudock.apps.scan`, status values, `launch.plan` for the broken marks.
  `home.update_live` is called on the main thread (a tiny file in memory), so a slow tool never delays `drawn` or
  `done`. Stage's `covers.Decoder` has its own thread. Nobody else makes a thread. A result that arrives
  after a hide or a newer request is dropped (each caller keeps a counter).
- Visible classes have `stats() -> dict` with the keys of `model.STATS_KEYS` they can answer. app.py merges them;
  `timers` and `watches` are the sums of what is alive right now, so the VM check can see a leak.

### 9.2 proto.py (pure; never loads GTK)

- `class Request(NamedTuple)`: `word`, `args` (tuple of str). `parse_request(line) -> Request or None` (over
  `MAX_REQUEST_BYTES`, unknown word or wrong arguments = None; `failed` keeps its reason as one argument).
- `bind_server(environ=None) -> socket or None`: listening stream socket, mode 0600; None when another copy answers. A
  dead socket file is replaced. `sd_notify(message, environ=None) -> bool`.
- `ask(line, timeout_s, environ=None) -> str or None`: one request, one reply; None = no menu or no answer in time.
- `class EarlyInbox(sock)`: `.start()`, `.stop() -> (requests, waiting)`. The thread that answers while GTK loads:
  `ping` = `pong`; `stats` = the JSON with `state` `starting`; `show toggle search link` = `ok`, the last one is kept
  (app.py tells it in a notice when that menu cannot be shown after all);
  `hide` and `leave` drop the kept one, give `ok` / `done` and set `.hidden` (no return after a crash; a later `show`
  clears it); `reload` and `failed` = `ok`. A `show wait` stays open.
  `stop()` ends the thread and hands over the kept requests and the open `show wait` connections.
- `class Server(GLib, sock, handle, waiting=())`: watches on the main loop; `handle(request, reply)` where
  `reply(text)` may be called later, once. At most 8 clients (the 9th gets `no`), no timers; a client that hangs up is
  forgotten silently. `.stop()`.
- `run_spec(text, environ=None) -> int`: `run` for something without a tile: a `model.Tile` with id
  `model.spec_tile_id(text)`, then `launch.plan`, `spawn_default`, `wait_exit(proc, RUN_WAIT_S)`, `send_failed`; the
  same return values as `run_tile`. Writes no tile file.
- `spec_request(text) -> str`: like `launch.exec_request`, for `yutu-terrace run KIND:REF`. Raises `ValueError` unless
  `valid_run_spec`.
- `main(argv=None, environ=None, io=None) -> int`: the command line. Exit codes: 0 done, 1 refused or not possible, 2
  wrong words. `notice(text) -> bool`: one desktop notice.

| Command | With no menu running | Waits |
|---|---|---|
| `show`, `toggle`, `search`, `link` (alone) | `systemctl --user start yutu-terrace.service` first | `SHOW_S` 10 s for the reply (it comes when the menu is up); `search` 3 s |
| `hide`, `leave` | 0, nothing to do | 3 s (`ok`, `done`) |
| `stats` | 1 | 1 s |
| `link KIND:REF` | works without it | file lock only. 0 = added or already there, 1 = cannot save or row full, 2 = bad spec |
| `run ...` | works without it | at most `RUN_WAIT_S` |

- `bin/yutu-terrace`: finds the package, puts `/usr/local/lib/moonterrace`, `yutu-dock`, `moonmirror`, `yutu-pad` and
  `quickmoon` (or the repo folders) on `sys.path`, then `sys.exit(proto.main())`. It loads nothing else; `daemon`
  calls `app.main()`.

### 9.3 app.py

`main() -> int`, in this order (the pattern of `quickmoon/app.py`): `bind_server` (None: `READY=1`, return 0); live
file `starting`, covering false; `READY=1`; `EarlyInbox`; layer-shell library; portals off; `load_toolkit()`; the
window; `Server` takes over.

- **The window.** Layer-shell: namespace `model.NAMESPACE`, overlay layer, four edges, exclusive zone -1, keyboard
  EXCLUSIVE while shown. Hidden = unmapped, never a clear surface. While shown but not the active window (quick
  settings is open on top) the keyboard mode is ON_DEMAND and the pad reader is stopped; both come back when it is
  active again.
- **It alone owns** the window, `Nav`, the `Doc`, the keyboard, the actions, the worker, the pad reader, the file
  monitors, the compositor's event connection, the clock timeout, the 5-minute timeout, the `StartWatch` timeout, and
  all writes of the live file by the menu.
- **Actions.** Keyboard, pad and mouse all give the words `yutupad.keys.ACT_*` to `App.act(action, source)`.
  `context()` is `"move"` while `nav.carrying`, else `sheets.context()`. Not `home`: `sheets.handle(action)` (Move is
  app.py's own). `home`: `nav`, then `stage.sync`.
- **Pure functions to test:** `action_for_key(name, ctrl, alt, context) -> action or None`; `live_after(event, mode,
  state) -> (menu, covering)`; `may_hide(mode, windows_on_workspace) -> bool`; `on_window_event(line, state) -> "hide"
  | "show" | None`; `idle_plan(mode, pads, game) -> "free" | "exit" | "keep"`; `open_plan(tile, plan, running) ->
  "focus" | "start" | "relink"`.
- **Opening a tile.** Broken (`plan.problem`): the Link sheet to relink it, with its name and the reason
  (`problem_words`). Its window is open already: the menu hides first, one display sync, then the dock's
  `yutudock.hypr` focus request, because the compositor gives no window the keyboard while the menu holds it; when that
  is refused, game-menu mode has the menu back and the program is started. Else `hypr.request(launch.exec_request(id))` (search results: `proto.spec_request`),
  a `StartWatch`, and the card when `plan.card`. app.py never starts a program itself. Window seen: the menu hides.
  Time over: in desktop mode it hides; in game-menu mode the card becomes "Still starting NAME" with "Keep waiting" and
  "Close", with no timer, and any window that comes still hides the menu.
- **A plain window** (`LS` None) may open over the desktop, but is never the home: in game-menu mode, and for `show
  wait`, it answers `failed` and ends with code 1. It would count itself as the window in front.
- **The lock screen.** The pad is read from its own file, so app.py asks the compositor (`locked`): Home does nothing on a
  locked screen, and a menu that never had the keyboard rests the pad.
- **Idle.** `awake.py`: the first pad action takes one inhibitor of `org.freedesktop.ScreenSaver`; it goes `HOLD_S` 180 s
  after the last one, and at once on hide and quit. Keys and the mouse count as use by themselves.
- **`hide`, `toggle` and East on the home screen** hide in desktop mode; in game-menu mode only when a window is open
  on the workspace, else `no` and nothing happens (the screen would be empty). Esc on the home screen opens the menu.
- **It shows itself** when the live mode is `menu` and no window is open on the workspace: checked when a window closes,
  when a game ends, and at its own start (a restart after a crash). A restart after a crash that took the menu off the
  screen shows it over open windows too: the live state still says `covering`, or `model.back_mark_path()` is there.
  main() makes that empty file before it clears `covering`; it goes at the first drawn frame, a hide or a clean end, so
  a second crash before the first frame does not leave an empty screen. An end with code 1 on the screen makes it too.
  Two things cancel that return over an open window: a `hide` or `leave` asked while it loads, and
  `model.opening_mark_path()`, there while the menu waited for the window of what it had started as it crashed.
- **Known gap:** `systemctl --user stop yutu-terrace` typed in the 2 s between a crash and the next start leaves
  `covering` true, because no process is there to clear it: no menu, no bar, the dock hidden. SUPER + SHIFT + H or the next
  start of the menu puts it right. `moonmirror home` clears it itself when it stops the menu.
- **`show wait`** is answered `drawn` after the first frame that follows the map (the frame clock's `after-paint`), at
  once when that has happened. A hide or `leave` before it answers `no`.

### 9.4 What each part stops when the menu hides

app.py calls these in this order, then unmaps. All are safe to call twice.

| Call | Stops |
|---|---|
| `sheets.close()` | the toast's 5 s timeout, the slide callback, open sheets and search |
| `stage.stop()` | the tick callback, waiting picture requests (`Decoder.cancel_all`) |
| `status.stop()` | its bus signal subscriptions |
| `reader.stop()`, then `reader.guard()` | the pad library; then one masked file per pad |
| app.py itself | the idle inhibitor and its timeout, the clock timeout, the `StartWatch` timeout, the library monitors and `ReadGate` |

What stays while hidden: the socket, the event connection, the monitors of `game.json`, the look files and the tile
file, the masked files, one 5-minute one-shot. That one-shot calls `stage.free_covers()` and, in desktop mode with no
pad, ends the process with exit code 0. A game starting frees the covers at once. On SIGTERM the window is unmapped
and the process ends within 1 s, live file `off`.

## 10. The parts on screen

### 10.1 theme.py

- `read_colors(environ=None) -> dict`: `clean_colors(look-colors.json)` plus `dark` (bool). `read_look(environ=None)
  -> dict`. A missing file gives the defaults.
- `class Theme(NamedTuple)`: `colors dark material tokens depth tilt motion speed quality always_light backdrop
  clock_24h`; `load(environ=None) -> Theme`. Read from the look: `model.home_setting(...)`, `name`,
  `performance.quality`, `performance.lite_desktop` ("Always light"), `animations.style` (`off` = no motion),
  `animations.speed`, `bar.clock_24h`.
- `material_tokens(material, colors) -> dict` (12.2). `css(theme, metrics) -> str`: one style sheet, classes of 12.1,
  sizes in px. No transition of opacity, no alpha under 1 on any surface.
- `backdrop_path(theme, look, w, h, environ=None) -> str`; `ensure_backdrop(..., draw=None) -> str or None`: on the
  stage's decoder thread; the still wallpaper (or `model.desk_frame_path(look["wallpaper"])`) with a 45% wash of
  `canvas`, opaque, pruned to `MAX_BACKDROPS`. None = `canvas`.

### 10.2 stage.py

- **The way to the screen.** `apply_steps` hands the toolkit a turned tile's transform without its depth (`level`): the same
  picture, but the toolkit's way back from the screen to the tile is then exact, so nothing of a tile stays undrawn. A turned
  tile is drawn as one picture (`tile_class`), so its slanted edges have no steps; the tile that faces us is drawn as it is.
- `class TileView(NamedTuple)`: `tile game app_icon title info running new broken is_link`. app.py builds them; the
  stage reads no file but pictures. The accessible name says Running or New too; the two dots differ in shape.
- `class StageOptions(NamedTuple)`: `depth tilt motion speed flat`; `flat` = `layout.flat_needed(...)`.
- `class Stage(tk, calls, environ=None)`; `calls` has `open(row, index)`, `options(row, index)`, `focus(row, index)`,
  `wheel(step)`, `hover(row, index or None)`, `slow()`. `.widget`; `.set_metrics(m)`; `.set_options(o)`;
  `.set_theme(theme, look)` (colours for drawn covers, the glint, the backdrop);
  `.set_rows(rows)` (tuple of tuples of TileView, Link tile left out); `.sync(nav, move=None, animate=True)`: draw
  what `nav` says, animating the `NavMove`; `.set_title(title, info)`; `.nudge(step)`; `.show(done)`, `.leave(done)`
  (settle, wash out to the plain wallpaper, then `done()`); `.sink()`, `.rise()` (search); `.picture(tile, game,
  app_icon, w, h, deliver)` (`deliver(texture or None)` on the main thread; for sheets); `.stop()`; `.free_covers()`;
  `.stats()`.
- The pool is `TILE_POOL` widgets made once. One tick callback for all motion; it removes itself when the last motion
  settles. A new move starts from where the tiles are now and never queues. `layout.too_slow` after a move calls
  `slow()`: flat until the next show.
- Pictures: `covers.pick`, for `COVER_DRAWN` `peakcard.ensure`, then `covers.decode_default`: all three inside the
  `decode` function the stage gives `Decoder` (its `path` argument is then the stage's own job key). The plain plate
  shows until the picture comes.
- **The transform (settled).** `transform_steps(metrics, place, tilt=None) -> tuple of (name, args)` and
  `apply_steps(tk, steps)` build, in this order:

```
translate(axis_x, rows[place.row].axis_y)            the row's vanishing point
perspective(place.camera)                            left out when camera is 0
translate_3d(x + w/2 - axis_x, y + h/2 - axis_y - rise, z)
rotate_3d(+(place.turn + tilt.ry), Y axis)           left out when 0
rotate_3d(-tilt.rx, X axis)                          MINUS: the toolkit's X turn runs the other way
scale(place.scale * tilt.scale)
translate(-w/2, -h/2)
```

  The toolkit follows the CSS signs (y down, z to the viewer). With them this chain equals `layout.project()` to 1e-9
  px for every place of both rows, all depths and three sizes. `test_stage_plan.py` repeats that with its own small
  matrix code (limit 0.01 px). The child is allocated `w` x `h` at 0, 0. Not yet seen on a screen: check 1 of
  `vm/checks/terrace-stage0.py`.

### 10.3 sheets.py

- `class Sheets(tk, host, environ=None)`: `.widget`; `.context() -> "home" | "sheet" | "search"` (the words of
  `glyphs`); `.handle(action) -> bool`; `.type_text(text)`; `.close()`; `.set_metrics(m)`; `.set_theme(t)`;
  `.stats()`; and `.open_menu()`, `.open_tile_menu(tile_id)`, `.open_link(relink=None, row="")` (a tile id = Change link; `row` = whose "+"),
  `.open_search(text="")`, `.confirm(power_name)`, `.starting(title)`, `.still_starting(title)`, `.failed(title, reason, tile_id=None)` (a stored tile: "Change link"),
  `.end_card()`,
  `.toast(text, undo=False)` (`undo`: both menus start with Undo while it shows; the note has the Undo button after a click, and says
  `TEXT_UNDO_IN_MENU` after a pad or a key, which cannot press it), `.card(text)` (first show; goes at the next press), `.hint(context, source, off=frozenset())` (`source` =
  `pad` or `keys`, words from `glyphs`; `off` = the `ACT_*` that do nothing now, left out of the line), `.no_pad()` (`TEXT_NO_PAD`, once per process, at the first show).
- `host` is app.py's side: `.doc`, `.games` ({key: Game}), `.apps` ({id: yutudock App}), `.has_keyboard`,
  `.open(tile_id)`, `.open_spec(spec)`, `.link(spec, relink=None)`, `.unlink(tile_id)`, `.undo()`, `.rename(tile_id,
  title)`, `.set_picture(tile_id, value)`, `.start_move(tile_id)`, `.run(name)` (an action or power name, sent as
  `@NAME`), `.retry()`, `.keep_waiting()`, `.has_store`, `.problem(tile_id) -> str` (why it cannot open), `.sheet_closed()`, `.picture(...)` (= the stage's).
- Pure and tested: `link_rows(tab, games, apps, doc, environ) -> tuple of LinkRow(spec, title, kind_word, linked)`,
  what is not linked yet first, each thing in one tab only; `kind_word` is `KIND_WORDS`, and for games that share
  their title (`model.same_titles`) `model.game_words`: "Game, from the game launcher". The info line says the same;
  `search_results(text, doc, games, apps, environ) -> tuple of Result(tile_id or None, spec, title, kind_word)` in the
  order linked, games, apps, then the folders that exist and the actions whose program is there; `letter_jump(results, index, step) -> index`; `menu_items(...)`; `tile_menu_items(tile,
  has_keyboard)`; `picture_rows(folder) -> tuple`.
- `ACTIONS` tab and menu items whose program is missing are left out. Lists make widgets only for the rows on screen.
- **Choose a file** is a list inside the sheet (folders, PNG and JPEG files, starting in Pictures, at most 500 rows,
  read on the worker). Reason: a file window would open under the menu, and a pad could not use it.

### 10.4 status.py

- `class Status(tk, worker, on_settings, on_menu, environ=None)`: `.widget`, `.start()`, `.stop()`, `.minute(now)`,
  `.set_theme(t)`, `.stats()`. app.py calls `minute()` from its one clock timeout, on the minute. The readers are
  quick settings' (`network_summary`, `bluetooth_state`, `get_volume`, `battery`), on the worker.
- Every icon and the seal chip have an accessible name, the same words as their tooltip. The battery's percent stands
  beside its icon (`beside(icon)`). A value that cannot be read has no icon, no name and no number.
- Pure: `clock_text(now, clock_24h)`; `strip_items(values) -> tuple of (icon, words)`; `class Fresh`: `.may_read(name,
  now)`: at most one read of a value a minute; a signal that comes sooner is served at the next `minute()`. Icons are
  `quickmoon.icons` (drawn in code; no icon font, no emoji).

### 10.5 yutupad/reader.py

- `class Reader(tk, on_action, on_home, on_pads, in_game, home_setting)`: `on_action(action)`; `on_home()`: the Home
  button's job is due (never sent through `on_action`; app.py shows or hides the menu); `on_pads(count)`; `in_game()
  -> bool` and `home_setting() -> "hold" | "game"` are asked at each press. `.available` (False: no pad library),
  `.pads`, `.files`, `.start()`, `.stop()`, `.guard()`, `.unguard()`, `.close()`. Of `tk` it uses only
  `GLib` and `Gio`, so quick settings can pass a small namespace.
- `start()` opens the pad library, `stop()` closes it. `guard()` opens one `guide.open_masked` file per
  `guide.pad_nodes()` and a directory watch on `/dev/input` for pads that come and go; `start()` calls `unguard()`
  first, so library and files are never open together.
- Held directions repeat by one-shot timeouts (`keys.repeat_delay_ms`), cancelled at release and by `stop()`. A held
  Home button in a game: one 1 s one-shot.
- Pads in `keys.IGNORED_PADS` are dropped in both ways. Its values pass through `keys.*`; no second button table.
- **No pad library:** `available` is False, `pads` still counts them (`guide.pad_nodes`), `start()` does nothing,
  nothing is raised; the masked files still work, so the Home button still shows the menu.
- Quick settings use the same class: `start()` when the panel opens, `close()` when it closes, no `guard()`.

## 11. States, units and keys

### 11.1 The socket as home.py speaks it

| home.py sends | Expects | Within | Else |
|---|---|---|---|
| `ping` | `pong` | 3 s | hung, only when on screen |
| `show wait` | `drawn` | 4 s at login, else no limit | at login: raises the bar, asks again |
| `leave` | `done` | 3 s | stops the unit (1 s, then kill); a menu still starting is left alone |

`leave` while GTK loads or while hidden is `done` at once. After `leave` the process stays, hidden. The menu itself
never changes the mode: "Go to desktop" sends `run @desktop` through the compositor.

### 11.2 The live file `$XDG_RUNTIME_DIR/yutu/home.json`

| Field | Values | Written by |
|---|---|---|
| `mode` | `menu`, `desktop` | home.py; `session_start` at login. Never the menu |
| `menu` | `off`, `starting`, `shown`, `hidden` | app.py; home.py after `cover`, `leave`, `stop` |
| `covering` | bool | both: shown, drawn and `mode` is `menu` |

Always through `home.update_live(...)`. app.py writes `starting` at its start, `shown` or `hidden` at every change
(**before** it answers `drawn` or `done`), `off` at a clean end. Watched by the dock (11.5) and quick settings' tile
(only while the panel is open).

### 11.3 Units, keys, the rule

- `yutu-terrace.service`: `Type=notify`, `NotifyAccess=main`, `ExecStart=/usr/local/bin/yutu-terrace daemon`,
  `Restart=on-failure`, `RestartSec=2`, `RestartMode=direct` (else every crash runs the fallback), `StartLimitIntervalSec=90`, `StartLimitBurst=3`
  (starts are counted, not crashes: the desktop comes after the third crash of a fresh menu, the fourth of one that ran
  for long; uneven crashes with a pause of about 90 s after every third one never reach it),
  `OnFailure=yutu-terrace-fallback.service`, `ConditionEnvironment=WAYLAND_DISPLAY`,
  `PartOf=graphical-session.target`, `TimeoutStartSec=180`, **`TimeoutStopSec=5`**, `Environment=GSK_RENDERER=gl`,
  `MemoryHigh=300M`, `MemoryMax=400M`. No `After=`, no `[Install]`.
- `yutu-terrace-fallback.service`: `Type=oneshot`, `ExecStart=/usr/local/bin/moonmirror home desktop --live`. The
  notice comes from home.py.
- `yutu-terrace.lua`: `SUPER + H` = `yutu-terrace toggle` ("Game menu"; a notice when it is not installed); `SUPER + SHIFT + H` = `moonmirror home
  toggle` ("Switch between game menu and desktop"); one `hl.layer_rule` for `^yutu-terrace$` with `no_anim = true` and
  no blur.
- `71-yutu-pad.rules`: on `add` of an `event*` input node with `ID_INPUT_JOYSTICK=1`, except the ignored virtual pad:
  `TAG+="systemd"`, `ENV{SYSTEMD_USER_WANTS}+="yutu-terrace.service"`.

### 11.4 Login (mirror)

`session_start` must not wait for the menu:

1. `mode = home.start_mode(home.start_in(eff), home.read_saved())`; on the live USB (`/run/archiso` exists) or without
   `yutu-terrace` on the path always `desktop`.
2. `home.update_live(mode=mode, menu="starting" if mode == "menu" else "off", covering=False)`, before anything is
   started.
3. `apply(...)`: `home.pieces(eff, live)` in place of `want_bar` and for the desk unit. **At login in menu mode it
   starts neither the bar nor the desk**; later calls never stop a bar that runs while the menu is not covering.
4. Menu mode: **spawn** `moonmirror home login` in its own session and go on. `cli.py` sends that word to
   `home.login_start(eff)`, which owns the 4 s grace. It is not in the usage text. Desktop mode with a pad in
   `guide.pad_nodes()`: `systemctl --user start --no-block yutu-terrace.service`.

### 11.5 The dock and quick settings (dock-quick)

- `apps.menu_hides(look, live, waited) -> bool` beside `other_dock_on`: False when `home.menu_hides_dock` is off; True
  when `covering`; True when `mode` is `menu`, `menu` is `starting` and not `waited`; else False. A missing or bad
  file shows the dock.
- `waited` starts False and becomes True for good when the live mode is `desktop`, at the first `shown` or `hidden`, or
  when one `home.GRACE_S` (4 s) one-shot fires; the one-shot starts with the first `starting` in mode `menu`. An unknown
  mode leaves it open. So the dock does not flash before the menu at login, comes up when the menu is slow, and neither
  a later restart nor a switch from the desktop hides it before the menu has drawn.
- `app.py` watches the live file with a third monitor (make the folder first). `apps.py` itself puts the moonmirror
  folder on `sys.path`; if `moonmirror.home` cannot be imported, the dock always shows.
- Live mode `menu`: `grid toggle` and `grid open` run `yutu-terrace search` (asynchronous child); exit code not 0
  opens the grid. `grid close` stays.
- "Add to game menu" (`model.TEXT_ADD_TO_MENU`) in the dock's and the grid's right-click menus runs `yutu-terrace link
  app:ID`; not shown when the command is missing.
- Quick settings' "Game menu" tile: on when the live mode is `menu`; a press runs `moonmirror home menu` or `desktop`
  detached; hidden when `yutu-terrace` is missing.

## 12. Looks: classes and tokens

### 12.1 CSS classes (theme.py defines them; stage, sheets, status and app use only these)

| Class | On |
|---|---|
| `yt-window`, `mat-porcelain` `mat-lacquer` `mat-paper` `mat-neon` | the window |
| `yt-backdrop` `yt-terrace` `yt-shadow` | behind the tiles |
| `yt-tile` + `game app place action link` + `lifted` `broken` | one tile; inside: `yt-plate` `yt-name` `yt-dot` (+ `running` or `new`) |
| `yt-title` `yt-info` `yt-status` `yt-seal` `yt-clock` `yt-hint` | the lines round the rows |
| `yt-sheet` `yt-tab` (+ `on`) `yt-row` (+ `linked`) `yt-row-name` `yt-row-kind` | sheets and menus; the row in use has `lifted` |
| `yt-search` `yt-result` `yt-card` `yt-toast` `yt-button` (+ `primary` or `danger`) | search, cards, toast |

Colours in the sheet: `@define-color yt_<role>` for the ten `COLOR_ROLES`, plus `yt_plate yt_plate_edge yt_rim
yt_plate_text`.

### 12.2 Tokens shared with Moon Mirror

- `look-colors.json` (written by `render.look_colors_json`) keeps exactly these keys in stage 1: `note`, the ten
  `COLOR_ROLES`, `dark`, `icons`.
- The material table stands twice, in `theme.material_tokens(material, colors)` and `tokens.tile_material(material,
  roles)`: Moon Mirror needs it for its preview and must not import the menu. (`tokens.MATERIALS` already means
  something else.) Keys: `plate edge rim rim_px plate_text corner glint`; `glint` is `highlight`, `scan` or `none`;
  `corner` a colour or "". `mix(a, b, t)` = `round(a*(1-t) + b*t)` per channel, upper-case hex.

| Material | plate | edge | rim | px | corner | glint |
|---|---|---|---|---|---|---|
| porcelain | the lighter of `text` and `canvas` | plate to black 0.18 | `primary_strong` | 2 | | highlight |
| lacquer | `primary_strong` to black 0.25 | `primary_strong` to black 0.47 | `highlight` | 2 | | highlight |
| paper | `raised` | plate to black 0.28 | `raised` to `text` 0.35 | 1 | | none |
| neon | `raised` | plate to black 0.30 | `primary` | 2 | `highlight` | scan |

  `plate_text`: whichever of `text` and `canvas` has the higher contrast on the plate. Both tests check, for
  `DEFAULT_COLORS`: porcelain `#F4F1EA #C8C6C0 #1F4E8C`, lacquer `#173A69 #10294A #B87333`, paper `#1C222D #141820
  #686A6F`; and neon with `raised` `#16131D`: `#16131D #0F0D14`.

## 13. Settings

### 13.1 Who reads what (names, defaults and values: `model.HOME_KEYS`)

| Key | Default | Kept | Read by |
|---|---|---|---|
| `home.start_in` | `desktop` | yes | home.py, `apply.session_start` |
| `home.menu_hides_bar` | true | yes | home.py `pieces()` |
| `home.menu_hides_dock` | true | yes | dock, home.py |
| `home.auto_add_games` | true | yes | app.py |
| `home.pad_home` | `hold` | yes | app.py, for the reader |
| `home.backdrop` | `wallpaper` | yes | theme.py |
| `home.material` | `auto` | yes | theme.py |
| `home.depth` | `deep` | yes | theme.py |
| `home.tilt` | true | yes | theme.py |
| `home.drift` | false | yes | nobody in stage 1 |

- `look.py`: all ten in `SCHEMA` (a moon-mirror test compares them with `model.HOME_KEYS`), group `home`; `OWNER_KEYS`
  holds the "Kept" column of 8.2 of the design, these included; `merge_preset(preset, current)` replaces
  `keep_camera_switch` in `cli.use` and `app.use_look`. The old name stays as a thin call while its tests need it.
- `settings_spec.py`: page id `game-menu`, title `Game menu`; `home` still leads to Overview. `home.drift` goes into
  `HIDDEN` with the reason "stage 2" (a switch that does nothing must not show). Buttons: "Link tiles" = `yutu-terrace
  link`; "Open the game menu" = `yutu-terrace show`; the page, the Home
  card, their search results and both buttons are hidden when the command is missing; on the live USB Start in is
  greyed out.
- app.py re-reads the look when its file changes: at once while shown, else at the next show.

### 13.2 Defaults that change (7.2 of the design)

`bar.opacity` 1.0, `bar.height` 32, `windows.blur` false, `tokens.SURFACE_ALPHA` 1.0; the dock's shelf solid. Shipped
looks are not touched.

### 13.3 Taken keys

`_TAKEN_KEYS` gains `SUPER + H`, `SUPER + SHIFT + H`, `ALT + F4`. If `performance.panic_key` already holds one of
them it is cleared, and the owner is told once (4.5 of the design).

### 13.4 The still frame of a moving wallpaper

- desk.py writes one PNG when a moving wallpaper stops or changes: `~/.cache/yutu/desk-frame/<id>.png`, `id` = first
  16 hex digits of SHA-256 of `kind + "\n" + source`; source = `shader_file` or else `shader` for `shader`, `file` for
  `video` and `gif`. Atomic, at most 8 files (oldest go), at most 500 ms, never a reason to fail a stop.
- `model.desk_frame_path(wallpaper)` is the menu's copy. Both tests use: `shader`, `moon-tide` = `6babf74d112e9eed`;
  `video`, `/home/someone/a.mp4` = `9dcf091d8c3e5c62`.

## 14. Open points of part 1, settled

| Point | Settled |
|---|---|
| The toolkit's signs against `layout.project()` | 10.2: Y turn as is, X turn negated |
| A slow menu must not hold up the login | 11.4: `home login` is a spawned process; the unit is READY before GTK loads |
| The dock showing before the menu draws | 11.4 step 2 and 11.5: `starting` hides it for at most 4 s, once |
| A failed start shown twice | The dock only shows failures of apps it started itself, so only the card speaks. `yutu-dock open` leaves with a code that is not 0, and `run` turns that into `failed`. The card's sentence is then the plain one of `launch.reason_for_status`, not the dock's longer one |
| The unit's stop time limit | `TimeoutStopSec=5`; the process ends itself within 1 s, home.py kills it after `STOP_S` 1 s |
| A missing pad library | 10.5: keyboard and mouse work, the Home button still works, `TEXT_NO_PAD` shows once, at the first show |

## 15. Still open (nobody decides these alone)

- Whether the window under quick settings gets the keyboard back by itself on the real compositor: check 4 of
  `vm/checks/terrace-stage0.py`.
- Nothing in part 2 has run on a screen. The default for "Start in" stays `desktop` until the checks on the laptop
  have passed (8.4 of the design).

Note, 31 Dec 2026: `DEFAULT_COLORS` now hold the light "Yuehua" colours (canvas `#F3F8FD`, text `#16283C`, primary
`#3A8AC7`). The worked colour values above were computed from the earlier Full Moon colours and still hold for that look.
