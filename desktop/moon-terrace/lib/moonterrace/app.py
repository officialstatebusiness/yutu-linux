"""The game menu's own process: one layer-shell surface, its life cycle, its keys and everything it waits for.

The top half is decisions only: small functions and records, tested without the toolkit. The bottom half is App,
which owns the window, the focus model, the tile document and every timer, watch and connection of the menu, and
main(), which brings it up in this order: socket, live file "starting", READY, EarlyInbox, layer-shell library,
portals off, toolkit, window, Server. READY goes out before any toolkit library is read, so neither a key press nor
the login ever waits for the toolkit.

Rules this file keeps (CONTRACT.md 9.3 and 9.4):

* hidden means unmapped. While hidden there is no clock, no pad library, no library watch and no frame; what stays
  is the socket, the compositor's event line, the monitors of game.json, the look files and the tile file, one
  masked file per pad and one 5-minute one-shot;
* every timeout is a named one-shot in Timers and every monitor is in one of two lists, so `stats` can count them
  and quit() can stop them;
* file work and tools run on one worker; its results come back on the main loop, and a result for a showing that is
  over touches no widget;
* the menu starts no program itself: it asks the window manager for `yutu-terrace run ...`.

No `gi` is imported at the top: load_toolkit() does it once and hands the modules round as `tk`.
"""

import json
import os
import shutil
import signal
import sys
import time
import traceback
import types
import typing

from yutupad import keys as K

from . import actions as A
from . import launch as LA
from . import layout
from . import library as LIB
from . import links as L
from . import model as M
from . import proto as P
from . import redtrial
from . import stores as ST
from .awake import Awake
from .nav import Nav, repeat_delay_ms

# ---------------------------------------------------------------- words and numbers of this file

ACT_FIRST = "first"                          # Home and End on a keyboard; a pad has no such button
ACT_LAST = "last"

HOME, SHEET, SEARCH, MOVE = "home", "sheet", "search", "move"        # yutupad.glyphs' contexts
FROM_KEYS, FROM_PAD, FROM_MOUSE = "keys", "pad", "mouse"

HIDDEN, SHOWN, LEAVING = "hidden", "shown", "leaving"

SETTLE_MS = 60                               # one look at the windows per burst of compositor events
FILES_MS = 200                               # one read per burst of file events
LEAVE_MAX_MS = 700                           # the settle takes 300 ms at most; a lost callback never holds the switch
QUICK_WAIT_MS = 1500                         # quick settings were asked for: how long their surface may take
RETRY_MS = (1000, 2000, 5000, 10000, 30000)  # the event line, when the compositor is not there
AGAIN_MS = (300, 1000, 2000, 5000)           # back on screen after the surface was lost with its screen
LEARN_S = 180.0                              # after a store's link was sent: how long a new window may be the game's
REQUEST_S = 0.5
MAX_WATCHES = 32
MAX_BURST = 32

NO_GAMES_ID = "no-games"
NO_GAMES_TILE = M.Tile(NO_GAMES_ID, M.KIND_ACTION, ref=M.ACTION_STORES)      # shown, never stored
ROW_IDS = (M.ROW_PLAY, M.ROW_APPS)

REASON_NO_ANSWER = "The desktop did not answer."
TEXT_ROW_FULL = "This row is full."
TEXT_NOT_SAVED = "Your change could not be saved."

# Yutu surfaces that take the keyboard and may open above the menu.
QUICK_LAYER = "yutu-quick-panel"
TAKING_LAYERS = frozenset((QUICK_LAYER, "yutu-grid", "launcher"))
ASKED = "?"                                  # stands in for a surface that was asked for and has not opened yet

# Built-in actions that open a window; the others have none to wait for. Each has one window only: starting it again
# may bring no new window, so an open one is focused.
ONE_WINDOW = M.ACTION_APPS
WINDOW_ACTIONS = frozenset(ONE_WINDOW)
# The cards of an opening that is still waited for.
STARTING_CARDS = ("starting", "still")


# ---------------------------------------------------------------- keys (design 4.1)

_ENTER = ("Return", "KP_Enter", "ISO_Enter")
_KEYS = {"Left": K.ACT_LEFT, "KP_Left": K.ACT_LEFT, "Right": K.ACT_RIGHT, "KP_Right": K.ACT_RIGHT,
         "Up": K.ACT_UP, "KP_Up": K.ACT_UP, "Down": K.ACT_DOWN, "KP_Down": K.ACT_DOWN,
         "Page_Up": K.ACT_PAGE_BACK, "KP_Page_Up": K.ACT_PAGE_BACK,
         "Page_Down": K.ACT_PAGE_ON, "KP_Page_Down": K.ACT_PAGE_ON}
_HOME_KEYS = {"Home": ACT_FIRST, "KP_Home": ACT_FIRST, "End": ACT_LAST, "KP_End": ACT_LAST,
              "space": K.ACT_OPTIONS, "KP_Space": K.ACT_OPTIONS, "Menu": K.ACT_OPTIONS}


def action_for_key(name, ctrl, alt, context):
    """The action of a key (its toolkit name), or None: a key that means nothing here, or text to type. Esc on the
    home screen opens the menu, everywhere else it goes back. Space is the tile menu on the home screen only, since
    in search and in a sheet it is typed. While a tile is carried only the moves, Enter and Esc count."""
    if ctrl or alt or not isinstance(name, str):
        return None
    if name in _ENTER:
        return K.ACT_OPEN
    if name == "Escape":
        return K.ACT_MENU if context == HOME else K.ACT_BACK
    if name in _KEYS:
        return _KEYS[name]
    if context == HOME:
        return _HOME_KEYS.get(name)
    return None


def typed_text(code, ctrl, alt):
    """The character a key types (its Unicode number, 0 for none), or ""."""
    if ctrl or alt or not isinstance(code, int) or not 32 <= code <= 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return ""
    ch = chr(code)
    return ch if ch.isprintable() else ""


# ---------------------------------------------------------------- the live file, showing and hiding

def live_after(event, mode, state):
    """(menu, covering) for the live file after "start", "map", "drawn", "hide" or "stop". `state`: what the file
    says of the menu now. The first showing stays "starting" until it is drawn, because home.py never stops a slow
    start but does stop a menu that is "shown" and silent."""
    if event == "start":
        return "starting", False
    if event == "map":
        return ("starting" if state == "starting" else "shown"), False
    if event == "drawn":
        return "shown", mode == M.START_MENU
    if event == "hide":
        return "hidden", False
    if event == "stop":
        return "off", False
    raise ValueError("not an event: %r" % (event,))


def owes_return(environ):
    """Whether a menu that crashed on the screen has not come back yet. `covering` in the live file cannot say it: it
    is false from the next start to the first drawn frame, and that start may crash too."""
    path = M.back_mark_path(environ)
    return bool(path) and os.path.lexists(path)


def note_return(environ, owed):
    """Set or take away the mark that owes_return() reads."""
    _mark(M.back_mark_path(environ), owed)


def was_opening(environ):
    """Whether the menu crashed while it waited for the window of what it had started. That window takes the front, so
    the menu is owed no return over it."""
    path = M.opening_mark_path(environ)
    return bool(path) and os.path.lexists(path)


def note_opening(environ, waits):
    """Set or take away the mark that was_opening() reads."""
    _mark(M.opening_mark_path(environ), waits)


def _mark(path, on):
    """Make or remove one empty file. Without a place for it the menu does as if there were none."""
    if not path:
        return
    try:
        if on:
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
        else:
            os.unlink(path)
    except OSError:
        pass


def may_hide(mode, windows_on_workspace):
    """Whether a person may hide the menu: always in desktop mode; in game-menu mode only when a window is open on
    the workspace, else the screen would be empty. An unknown number (None) counts as none."""
    return mode != M.START_MENU or bool(windows_on_workspace)


def shows_at_start(mode, windows_on_workspace, covered=False):
    """At its own start (a restart after a crash) the menu shows itself in game-menu mode when no window is open, or
    when it was the picture on the screen as it crashed (`covered`): neither it nor the bar would be there."""
    return mode == M.START_MENU and (covered or not windows_on_workspace)


class WindowState(typing.NamedTuple):
    mode: typing.Optional[str]
    shown: bool
    windows: typing.Optional[int]            # open on the workspace after the event; None = not known
    waiting: bool = False                    # a "Starting" watch decides about new windows


_COMES = frozenset(("openwindow", "workspace"))
_GOES = frozenset(("closewindow", "movewindow", "workspace"))
WINDOW_EVENTS = _COMES | _GOES


def event_name(line):
    return line.partition(">>")[0] if isinstance(line, str) else ""


def on_window_event(line, state):
    """What one compositor event does to the menu: "hide", "show" or None. Only in game-menu mode, where the menu is
    the home: it is on screen exactly while no window is in front (design 9.1)."""
    name = event_name(line)
    if state.mode != M.START_MENU or state.windows is None:
        return None
    if state.shown:
        return "hide" if name in _COMES and state.windows > 0 and not state.waiting else None
    return "show" if name in _GOES and state.windows == 0 else None


def idle_plan(mode, pads, game):
    """After 5 minutes hidden: "keep" during a game (its covers went when it began), "exit" in desktop mode with no
    pad, else "free" the covers."""
    if game:
        return "keep"
    if mode != M.START_MENU and not pads:
        return "exit"
    return "free"


def layer_change(line):
    """"openlayer>>NAME" or "closelayer>>NAME" -> (True or False, NAME); None for any other event."""
    name = event_name(line)
    if name not in ("openlayer", "closelayer"):
        return None
    return name == "openlayer", line.partition(">>")[2].strip()


class Input(typing.NamedTuple):
    exclusive: bool                          # hold the keyboard, or only take it on demand
    pad: bool                                # read the pad


def input_plan(active, was_active, above, locked=False):
    """Who gets the input while the menu is shown. `above`: the surfaces of TAKING_LAYERS open now, or None when the
    compositor's events are not available; then losing the keyboard is the only sign of one. Losing it with nothing
    above (the lock screen) keeps the claim, so the keyboard comes back, but the pad rests meanwhile. `locked`: the
    compositor says that the screen is locked; that counts for a window that never had the keyboard, which cannot
    lose it."""
    away = (bool(was_active) or locked) and not active
    covered = away if above is None else bool(above)
    return Input(exclusive=not covered, pad=not covered and not away)


# ---------------------------------------------------------------- tiles

def open_plan(tile, plan, running):
    """How a tile opens: "relink" when its link is broken, "focus" when its window is open already, else "start"."""
    if plan is None or plan.problem or not plan.argv:
        return "relink"
    if running and tile.kind != M.KIND_PLACE:
        return "focus"
    return "start"


def wants_watch(tile):
    """Whether a window is expected after opening `tile` (for how long: its plan says)."""
    return tile.kind != M.KIND_ACTION or tile.ref in WINDOW_ACTIONS


def opens_stores(tile):
    return tile.raw is None and M.same_thing(M.spec_of(tile)) == M.same_thing(M.spec_of(NO_GAMES_TILE))


def rows_of(doc, games, scanned):
    """The tiles of the two rows the screen has, in order, without the Link tiles. When a scan found no games and
    Play is empty, one Game stores tile stands there (design 3.6); it is not stored, and the one of the Apps row is
    left out meanwhile, so that it is not on the screen twice."""
    by_id = dict((row.id, row) for row in doc.rows)
    out = []
    stand_in = False
    for row_id in ROW_IDS:
        row = by_id.get(row_id)
        tiles = [doc.tiles[t] for t in row.tiles if t in doc.tiles] if row is not None else []
        if row_id == M.ROW_PLAY and not tiles and scanned and not games:
            tiles, stand_in = [NO_GAMES_TILE], True
        elif stand_in:
            tiles = [t for t in tiles if not opens_stores(t)]
        out.append(tuple(tiles))
    return tuple(out)


def stored_place(doc, tile_id, shown, index):
    """The place in the tile file for a tile that was dropped at `index` among the tiles `shown` (the others of its
    row, as on screen): a tile that is not shown now (rows_of) keeps its place."""
    stored = next([t for t in row.tiles if t != tile_id] for row in doc.rows if tile_id in row.tiles)
    others = [t.id for t in shown if t.id != tile_id]
    return stored.index(others[index]) if index < len(others) else len(stored)


def place_of(rows, tile_id):
    """(row, index) of a tile, or None."""
    for r, tiles in enumerate(rows):
        for i, tile in enumerate(tiles):
            if tile.id == tile_id:
                return r, i
    return None


def carried(tiles, start, now):
    """The row while a tile is moved: the one from place `start` stands at `now`."""
    out = list(tiles)
    if 0 <= start < len(out):
        out.insert(max(0, min(now, len(out) - 1)), out.pop(start))
    return tuple(out)


def game_of(tile, games):
    if tile.kind != M.KIND_GAME or tile.raw is not None:
        return None
    try:
        return games.get(M.game_key(tile.source, tile.runner, tile.ref))
    except ValueError:
        return None


def window_id_of(tile, apps):
    """Under which name running_windows() lists the windows of what a tile opens: the dock's id of an app, a menu game
    or an action with one window; the game key of a store's game (it holds a ":", which no menu id does). None when
    they cannot be told. The default browser counts as Yutu's own browser entry, under which the dock files it."""
    if tile.raw is not None:
        return None
    if tile.kind == M.KIND_ACTION:
        return ONE_WINDOW.get(tile.ref)
    if tile.kind == M.KIND_GAME and tile.source != M.SOURCE_MENU:
        try:
            return M.game_key(tile.source, tile.runner, tile.ref)
        except ValueError:
            return None
    if tile.kind not in (M.KIND_APP, M.KIND_GAME):
        return None
    app = apps.get(tile.ref)
    return (getattr(app, "folded_into", "") or tile.ref) if app is not None else tile.ref


def tile_name(tile, games, apps):
    if tile.id == NO_GAMES_ID:
        return M.TEXT_GAME_STORES
    app = apps.get(tile.ref) if tile.kind == M.KIND_APP else None
    return L.tile_title(tile, game_of(tile, games), getattr(app, "name", ""))


class Facts(typing.NamedTuple):
    """What the words of a tile need to know beside the tile."""
    broken: dict = {}                        # tile id -> why it cannot open (problem_words)
    running: dict = {}                       # running_windows()
    game_mode: bool = False
    has_store: bool = True                   # a game store is set up on this computer
    twins: frozenset = frozenset()           # model.same_titles(): these games say where they are from


def problem_words(tile, problem):
    """Why a tile cannot open, for a person: one short line."""
    if problem in (LA.REASON_SHELL, LA.REASON_WRAPPER, LA.REASON_TALK):
        return problem
    if not M.openable(tile):
        return M.TEXT_NOT_READ
    if tile.kind == M.KIND_GAME and tile.source != M.SOURCE_MENU:
        return M.TEXT_GONE_STORE
    return M.TEXT_GONE


def is_running(tile, apps, facts):
    if tile.kind == M.KIND_ACTION and tile.ref == M.ACTION_GAME_MODE:
        return facts.game_mode
    return window_id_of(tile, apps) in facts.running


def info_words(tile, game, now, facts, running=False):
    """The line under the title. "Running" or "New" comes first; the dot on the tile says the same."""
    if tile.id == NO_GAMES_ID:
        return M.TEXT_NO_GAMES if facts.has_store else M.TEXT_NO_STORES
    if tile.id in facts.broken:
        return facts.broken[tile.id]
    if tile.kind == M.KIND_ACTION and tile.ref == M.ACTION_GAME_MODE:
        words, running = M.TEXT_GAME_MODE_ON if facts.game_mode else M.TEXT_GAME_MODE_OFF, False
    elif tile.kind == M.KIND_GAME:
        words = LIB.last_played_words((game.last_played if game is not None else 0) or tile.opened, now,
                                      never=game is not None and game.never)
        if not tile.title and game is not None and game.key in facts.twins:
            plain, more = M.KIND_WORDS[M.KIND_GAME], M.game_words(game, facts.twins)
            words = more if words == plain else words + " \u00b7 " + more
    else:
        words = M.KIND_WORDS.get(tile.kind, "")
    first = M.TEXT_RUNNING if running else M.TEXT_NEW if tile.new else ""
    return " \u00b7 ".join(w for w in (first, words) if w)


def icon_of(tile, games, apps):
    """The Icon value of the menu entry behind a tile, for covers.pick; "" when there is none."""
    game = game_of(tile, games)
    if game is not None:
        return game.icon
    ref = tile.ref if tile.kind == M.KIND_APP else M.ACTION_APPS.get(tile.ref) if tile.kind == M.KIND_ACTION else ""
    return getattr(apps.get(ref), "icon", "") or ""


def view_of(tile, games, apps, facts, now):
    """The fields of stage.TileView for one tile, as a dict."""
    game, running = game_of(tile, games), is_running(tile, apps, facts)
    return {"tile": tile, "game": game, "app_icon": icon_of(tile, games, apps), "title": tile_name(tile, games, apps),
            "info": info_words(tile, game, now, facts, running), "running": running,
            "new": bool(tile.new), "broken": tile.id in facts.broken, "is_link": False}


def check_tile(tile, games, apps, environ=None, game_active=False, which=shutil.which):
    """launch.plan for one tile, with what only the menu can tell: a store game or an app that is no longer
    installed, and an action whose program is missing, are broken links too. Reads files; runs on the worker."""
    game = game_of(tile, games)
    plan = LA.plan(tile, game, environ, game_active)
    plan = plan._replace(title=tile_name(tile, games, apps))
    if plan.problem:
        return plan
    gone = ((tile.kind == M.KIND_GAME and tile.source != M.SOURCE_MENU and game is None)
            or (tile.kind == M.KIND_APP and tile.ref not in apps)
            or (tile.kind == M.KIND_ACTION and which(plan.argv[0]) is None))
    return plan._replace(argv=(), problem=LA.REASON_GONE) if gone else plan


def broken_tiles(doc, games, apps, environ=None, which=shutil.which):
    """{tile id: problem_words} of the tiles whose link is broken (design 3.6). Reads files; runs on the worker."""
    out = {}
    for row in doc.rows:
        for tile_id in row.tiles:
            tile = doc.tiles.get(tile_id)
            problem = check_tile(tile, games, apps, environ, which=which).problem if tile is not None else ""
            if problem:
                out[tile_id] = problem_words(tile, problem)
    return out


def store_classes(games):
    """{window class: game key} for the store client's games that run through its compatibility layer."""
    return dict(((ST.CLIENT_WINDOW % g.ref).lower(), g.key) for g in games.values() if g.source == M.SOURCE_CLIENT)


def opened_window(line):
    """"openwindow>>ADDRESS,WORKSPACE,CLASS,TITLE" -> (address as in the window list, class, title), or None."""
    parts = line.rstrip("\n").partition(">>")[2].split(",", 3)
    if event_name(line) != LA.OPEN_WINDOW_EVENT or len(parts) < 3 or not parts[0].strip():
        return None
    return window_address(parts[0]), parts[2].strip(), parts[3] if len(parts) > 3 else ""


def window_address(text):
    """The events leave the "0x" out that the window list and the focus request have."""
    text = text.strip()
    return text if text.startswith("0x") else "0x" + text


def may_be_game(key, window_class, title, games, apps, dock_apps):
    """Whether a new window can be that of the store game `key`, whose link was just sent. Its class says so, or the
    window belongs to nothing else that is known: not to the store itself, which often opens first, and not to an app."""
    known = store_classes(games).get(window_class.lower())
    if known is not None:
        return known == key
    if (not window_class or window_class.lower().startswith((ST.CLIENT_PROGRAM, ST.LAUNCHER_PROGRAM))
            or ST.is_duplicate_entry(window_class, None)):
        return False
    app_id = dock_apps.app_for_window(window_class, title, dock_apps.class_index(apps), apps)
    if app_id is None:
        return True                          # a game mostly has no menu entry; if so, it is the store's own shortcut
    return (not ST.is_duplicate_entry(app_id, None)
            and ST.is_duplicate_entry(app_id, {"Exec": getattr(apps.get(app_id), "exec", "")}))


def running_windows(clients, apps, dock_apps, games=None, seen=None):
    """{window_id_of: [window address, ...]}, the window used last first, from the compositor's window list. `seen`:
    {address: game key} of windows that came up after a store's link was sent (App.learn_window)."""
    index = dock_apps.class_index(apps)
    classes, seen = store_classes(games or {}), seen or {}
    found = {}
    for c in clients or ():
        if not isinstance(c, dict) or not isinstance(c.get("address"), str):
            continue
        cls = c.get("class") or c.get("initialClass") or ""
        app_id = seen.get(c["address"])
        if app_id is None and isinstance(cls, str):
            app_id = classes.get(cls.lower()) or dock_apps.app_for_window(cls, c.get("title"), index, apps)
        if app_id:
            used = c.get("focusHistoryID")
            found.setdefault(app_id, []).append((used if isinstance(used, int) and used >= 0 else 1 << 30,
                                                 c["address"]))
    return dict((k, [address for _used, address in sorted(v)]) for k, v in found.items())


def as_spec(value):
    """A link from a sheet: a model.LinkSpec, or its "KIND:REF" text. None for anything else."""
    return value if isinstance(value, M.LinkSpec) else M.parse_link_spec(value)


# ---------------------------------------------------------------- edits of the tile document, and their Undo

def mark_new(doc, tile_id):
    tiles = dict(doc.tiles)
    tiles[tile_id] = tiles[tile_id]._replace(new=True)
    return doc._replace(tiles=tiles)


def undo_link(doc, tile_id, unlinked_before):
    """Take a tile out again that was just linked. Its game only counts as unlinked if it did before."""
    if tile_id not in doc.tiles:
        return doc
    out = L.unlink(doc, tile_id)
    added = [k for k in out.unlinked if k not in doc.unlinked and k not in unlinked_before]
    return out._replace(unlinked=tuple(k for k in out.unlinked if k not in added))


def undo_relink(doc, tile, row_id, index, unlinked_before):
    """Give a tile its earlier link and place back; the Doc comes back unchanged when that is not possible."""
    if tile.id not in doc.tiles:
        return doc
    out = L.restore(undo_link(doc, tile.id, unlinked_before), tile, row_id, index)
    return out if tile.id in out.tiles else doc


class Found(typing.NamedTuple):
    """What one look at the computer gave (read_library)."""
    games: dict
    apps: dict
    doc: M.Doc
    first: int                               # how many games the first run linked now
    more: int                                # how many new games were left to Search
    broken: dict                             # broken_tiles()
    has_store: bool


def read_library(environ, auto_add, now, which=shutil.which):
    """Games, apps and the tile document, with the first run or the new games linked. Runs on the worker. With "Add new
    games automatically" off nothing is linked, whenever the first game comes."""
    scan = LIB.refresh(environ)
    games, apps = LIB.index(scan.games), P.scan_apps(environ)
    told = {"first": 0, "more": 0}

    def change(doc):
        new = doc
        if auto_add and not doc.first_run_done:
            new = L.first_run(doc, scan.games, now)
            told["first"] = len(new.tiles) - len(doc.tiles)
        elif auto_add and scan.new:
            told["more"] = L.left_over(doc, scan.new)
            new = L.auto_add(doc, scan.new, now)
        return L.remember_names(new, games, apps)

    try:
        doc = L.edit(change, environ, starter=lambda: P.starter(environ, now))
    except OSError:                          # it cannot be saved: show what there is
        doc = L.load(environ)[0] or change(P.starter(environ, now))
    return Found(games, apps, doc, told["first"], told["more"], broken_tiles(doc, games, apps, environ, which),
                 bool(ST.client_roots(environ) or ST.launcher_roots(environ)))


def spec_text(spec, environ):
    """What `run` takes for a search result without a tile: "game:..." or "app:...", and a folder by its word. Raises
    ValueError for anything else."""
    if spec.kind == M.KIND_PLACE:
        for word in M.PLACE_KEYS:
            if A.place_path(word, environ) == spec.ref:
                return "%s:%s" % (M.KIND_PLACE, word)
    return M.link_spec(spec)


# ---------------------------------------------------------------- the screen and the compositor's answers

def _json(text, kind):
    try:
        data = json.loads(text) if text else None
    except ValueError:
        return None
    return data if isinstance(data, kind) else None


def windows_in(text):
    """The number of windows in a "j/activeworkspace" answer, or None."""
    data = _json(text, dict)
    n = data.get("windows") if data else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None


def _monitor_in_use(text):
    """The monitor in use from a "j/monitors" answer, as its dict; None when there is none."""
    monitors = [m for m in _json(text, list) or [] if isinstance(m, dict)]
    monitors.sort(key=lambda m: m.get("focused") is not True)
    return monitors[0] if monitors else None


def monitor_size(text):
    """(width, height, scale) in logical pixels of the monitor in use, from a "j/monitors" answer; None when it does
    not say. The first frame is laid out from this; the surface's own size corrects it if it differs."""
    m = _monitor_in_use(text)
    if m is None:
        return None
    try:
        w, h = int(m["width"]), int(m["height"])
        scale = float(m.get("scale") or 1.0)
        if int(m.get("transform") or 0) % 2:
            w, h = h, w
        size = int(round(w / scale)), int(round(h / scale)), scale
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return size if size[0] >= 320 and size[1] >= 240 and 0.25 <= scale <= 8 else None


def monitor_name(text):
    """The name of the monitor in use, as the monitor events write it; "" when it is not known."""
    name = (_monitor_in_use(text) or {}).get("name")
    return name if isinstance(name, str) else ""


SOFTWARE_DRIVERS = ("llvmpipe", "softpipe", "swrast", "software")


def has_3d(renderer, nodes, driver=""):
    """Whether tiles can be drawn with depth: the toolkit does not draw with the processor only, the kernel offers a
    graphics card to draw with (`nodes`: the names in /dev/dri), and `driver`, the name of what really draws, is not
    one that computes every pixel. A virtual machine without 3D has a card in /dev/dri all the same; there the try-out
    of stage 0 took 210 ms a frame (design 6.2 and 11)."""
    return ("Cairo" not in (renderer or "") and any(n.startswith("renderD") for n in nodes)
            and not any(word in (driver or "").lower() for word in SOFTWARE_DRIVERS))


def gl_driver(win, gdk):
    """The name of what draws `win`, from a drawing context of its own; "" when it cannot be asked."""
    try:
        import ctypes
        context = win.get_surface().create_gl_context()
        context.realize()
        context.make_current()
        try:
            for lib in ("libOpenGL.so.0", "libGL.so.1", "libGLESv2.so.2"):
                try:
                    ask = ctypes.CDLL(lib).glGetString
                except (OSError, AttributeError):
                    continue
                ask.restype, ask.argtypes = ctypes.c_char_p, [ctypes.c_uint]
                name = ask(0x1F01)                   # GL_RENDERER
                if name:
                    return name.decode("ascii", "replace")[:160]
        finally:
            gdk.GLContext.clear_current()
    except Exception:                        # noqa: BLE001 - only a name: without it the slow frames decide
        pass
    return ""


def ms_to_minute(now):
    """Milliseconds until just after the next full minute."""
    return int((60.0 - now % 60.0) * 1000) + 20


_ADDED = ("covers", "timers", "watches", "pad_files")
_LARGEST = ("frames_total", "frames_since_settle", "frame_ms_p95")


def merge_stats(state, rss, parts):
    """One answer for `stats`: things that are alive are added up; the frame numbers are the largest any part saw
    (the window counts every frame, the stage only those of its own motion)."""
    out = {"state": state, "rss_kb": rss}
    for key in _ADDED + _LARGEST:
        values = [p[key] for p in parts if isinstance(p, dict) and isinstance(p.get(key), (int, float))]
        out[key] = (sum(values) if key in _ADDED else max(values)) if values else 0
    return out


# ================================================================ with the toolkit

NO_PORTALS = "no-portals"


def portals_off(environ):
    """The toolkit asks the desktop portal for settings when it opens the display and waits up to 25 s for one that
    is itself still starting (first seconds of a session). The menu needs none. Returns what to put back."""
    old = environ.get("GDK_DEBUG")
    flags = [f for f in (old or "").split(",") if f]
    if NO_PORTALS not in flags:
        environ["GDK_DEBUG"] = ",".join(flags + [NO_PORTALS])
    return old


def portals_back(environ, old):
    if old is None:
        environ.pop("GDK_DEBUG", None)
    else:
        environ["GDK_DEBUG"] = old


def load_layer_shell():
    """The layer-shell library must be loaded before the toolkit itself (as in the dock and quick settings)."""
    if not sys.platform.startswith("linux"):
        return False
    import ctypes
    for name in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
        try:
            ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
            return True
        except OSError:
            continue
    return False


def load_toolkit():
    """The one place of the menu that imports the toolkit: `tk` for every module. Plain GTK 4, no libadwaita."""
    import gi
    for name, version in (("Gtk", "4.0"), ("Gdk", "4.0"), ("Gsk", "4.0"), ("Graphene", "1.0"),
                          ("GdkPixbuf", "2.0"), ("Pango", "1.0")):
        gi.require_version(name, version)
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gsk, Gtk, Pango
    try:
        gi.require_foreign("cairo")          # the status icons and the hint line draw with it
    except ImportError:
        pass
    return types.SimpleNamespace(Gtk=Gtk, Gdk=Gdk, Gsk=Gsk, Graphene=Graphene, GLib=GLib, Gio=Gio, Pango=Pango,
                                 GdkPixbuf=GdkPixbuf, LS=LS)


class NoReader(object):
    """Stands in when the pad package itself is missing: the keyboard and the mouse do everything."""
    available, pads, files = False, 0, 0

    def start(self):
        pass

    stop = guard = unguard = close = start

    def stats(self):
        return {}


def load_parts():
    """The other modules App works with. Tests hand in their own."""
    from moonmirror import home
    from quickmoon.worker import Worker
    from yutudock import apps as dock_apps
    from yutudock import hypr

    from . import sheets, stage, status, theme
    try:
        from yutupad.reader import Reader
    except ImportError:
        Reader = None
    return types.SimpleNamespace(home=home, Worker=Worker, dock_apps=dock_apps, hypr=hypr, Reader=Reader,
                                 sheets=sheets, stage=stage, status=status, theme=theme)


class Timers(object):
    """Named one-shots on the main loop. Setting a name again replaces it; a fired one is gone before it runs."""

    def __init__(self, GLib):
        self._glib = GLib
        self._ids = {}

    def set(self, name, ms, fn):
        self.cancel(name)

        def fire(*_):
            self._ids.pop(name, None)
            fn()
            return self._glib.SOURCE_REMOVE
        if ms >= 60 * 1000 and name != "clock":          # wakes together with other long timeouts
            self._ids[name] = self._glib.timeout_add_seconds(int(ms // 1000), fire)
        else:
            self._ids[name] = self._glib.timeout_add(max(0, int(ms)), fire)

    def cancel(self, name):
        source = self._ids.pop(name, 0)
        if source:
            self._glib.source_remove(source)

    def cancel_all(self):
        for name in list(self._ids):
            self.cancel(name)

    def __contains__(self, name):
        return name in self._ids

    def __len__(self):
        return len(self._ids)


class Host(object):
    """app.py's side of the sheets (CONTRACT.md 10.3)."""

    def __init__(self, app):
        self._app = app
        self.open = app.open_id
        self.open_spec = app.open_spec
        self.link = app.link
        self.unlink = app.unlink
        self.undo = app.undo
        self.rename = app.rename
        self.set_picture = app.set_picture
        self.start_move = app.start_move
        self.run = app.run_named
        self.retry = app.retry
        self.keep_waiting = app.keep_waiting
        self.sheet_closed = app.sheet_closed
        self.act = app.act                   # Menu > Search goes the way of the Search button: the rows sink with it
        self.worker = app.worker             # "Choose a file" reads its folder there

    @property
    def doc(self):
        return self._app.doc

    @property
    def games(self):
        return self._app.games

    @property
    def apps(self):
        return self._app.apps

    @property
    def has_store(self):
        return self._app.has_store

    def problem(self, tile_id):
        """Why a tile cannot open, or ""."""
        return self._app.broken.get(tile_id, "")

    @property
    def has_keyboard(self):
        return self._app.has_keyboard()

    def picture(self, *args):
        return self._app.stage.picture(*args)


class App(object):
    def __init__(self, tk, parts, environ=None, clock=time.monotonic, wall=time.time, which=shutil.which):
        self.tk, self.parts = tk, parts
        self.environ = os.environ if environ is None else environ
        self.clock, self.wall, self.which = clock, wall, which
        self.timers = Timers(tk.GLib)
        self.loop = None
        self.server = None
        self.code = 0
        self.closed = False

        # what is on screen
        self.state = HIDDEN
        self.drawn = False
        self.live_menu = "starting"
        self.showing = 0                     # goes up at every show and hide: older results touch no widget
        self.leave_token = 0
        self.wait_drawn = []                 # replies of `show wait`
        self.wait_left = []                  # replies of `leave`
        self.metrics = None
        self.screen = None                   # (width, height, scale) the metrics were made for
        self.text = 1.0                      # ... and the text factor
        self.frames = 0
        self.frame_clock = None              # (clock, handler) while shown
        self.surface = None                  # (surface, handler) while shown
        self.monitor_name = ""               # the monitor it was shown on
        self.lost = False                    # the surface went with its screen; it comes back by itself
        self.lost_tries = 0
        self.slow = False
        self.driver = None                   # what draws; asked once in the life of the process
        self.sunk = False
        self.hinted = None
        self.can_hide = True                 # may_hide() when the windows last changed: is there a "Back"?
        self.source = FROM_KEYS

        # what it shows
        self.look, self.theme = {}, None
        self.look_dirty = False
        self.doc_dirty = False
        self.doc = L.load(self.environ)[0] or P.starter(self.environ, wall())
        self.games = LIB.index(LIB.load_cache(self.environ) or ())
        self.apps = P.scan_apps(self.environ)
        self.scanned = False                 # a scan has been done: "no games" and broken links can be told
        self.has_store = True
        self.twins = M.same_titles(self.games)
        self.broken = {}
        self.running = {}
        self.rows = rows_of(self.doc, self.games, False)
        self.views = None
        self.nav = Nav([len(r) for r in self.rows])
        self.hover = None                    # (row, index) under the pointer
        self.carry = None                    # (row, start, tile id) while a tile is moved
        self.behind = False                  # something changed while a tile was carried: the rows do not show it yet
        self.first_card = ""                 # what nobody has been told yet: the first run linked games ...
        self.more_words = ""                 # ... or a scan left new games to Search
        self.pad_told = False

        # opening
        self.opening = 0
        self.busy_with = None                # the tile whose plan is being made
        self.watch = None
        self.late = False                    # its time is up and the person was asked: "Still starting"
        self.window_came = False
        self.last_start = None               # (what `run` was given, title, what opens it again, stored tile or None)
        self.again = None                    # what "Try again" of the failure card on screen does
        self.game_start = None               # (game key, until when a new window may be its) after a store's link
        self.game_windows = {}               # {window address: game key}, until the window closes
        self.undo_change = None              # (change, tile id to focus)

        # input
        self.held = set()                    # keys that are down
        self.was_active = False
        self.above = set()
        self.input = None
        self.awake = Awake(tk, self.timers)

        # connections
        self.events = None                   # (connection, stream) of the compositor's event line
        self.events_off = None               # its Gio.Cancellable
        self.events_try = 0
        self.burst = []
        self.monitors = []                   # for the whole life
        self.library_monitors = []           # only while shown
        self.gate = None
        self.game_active = LA.read_game_active(self.environ)

        self.worker = parts.Worker(M.PROGRAM, self.post)
        # The status strip's tools may hang for seconds (no Bluetooth service); an opening tile never waits for them.
        self.status_worker = parts.Worker(M.PROGRAM + "-status", self.post)
        self.build()

    # ------------------------------------------------------------ small helpers

    def post(self, fn, result):
        def deliver(*_):
            if not self.closed:
                fn(result)
            return self.tk.GLib.SOURCE_REMOVE
        self.tk.GLib.idle_add(deliver)

    def request(self, line):
        return self.parts.hypr.request(line, self.environ, REQUEST_S)

    def mode(self):
        return self.parts.home.read_live(self.environ).mode

    def windows(self):
        """How many windows are open on the workspace in use, or None."""
        return windows_in(self.request("j/activeworkspace"))

    def locked(self):
        """Whether the compositor says that the screen is locked. No answer counts as no."""
        return (self.request("locked") or "").strip() == "true"

    def unfit(self):
        """Without the layer-shell library the menu is a window like any other. It can be opened over the desktop, but
        it cannot be the home: it would count itself as the window in front, hide, and come back for ever."""
        return self.tk.LS is None and self.mode() == M.START_MENU

    def live(self, event):
        self.live_menu, covering = live_after(event, self.mode(), self.live_menu)
        try:
            self.parts.home.update_live(self.environ, menu=self.live_menu, covering=covering)
        except OSError as e:
            sys.stderr.write("%s: the live state cannot be written: %s\n" % (M.PROGRAM, e))
        if event in ("drawn", "hide"):       # it is back, or nobody wants it on the screen
            note_return(self.environ, False)

    # ------------------------------------------------------------ the window

    def build(self):
        Gtk, Gdk, LS = self.tk.Gtk, self.tk.Gdk, self.tk.LS
        self.provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        win = self.win = Gtk.Window(title=M.TEXT_GAME_MENU)
        win.add_css_class("yt-window")
        win.set_decorated(False)
        if LS is not None:
            LS.init_for_window(win)
            LS.set_namespace(win, M.NAMESPACE)
            LS.set_layer(win, LS.Layer.OVERLAY)
            for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                LS.set_anchor(win, edge, True)
            LS.set_exclusive_zone(win, -1)
            LS.set_keyboard_mode(win, LS.KeyboardMode.EXCLUSIVE)
        else:
            sys.stderr.write("%s: the layer-shell library is not available; the menu opens as a window\n" % M.PROGRAM)
            win.fullscreen()

        calls = types.SimpleNamespace(open=self.on_tile_open, options=self.on_tile_options, focus=self.on_tile_focus,
                                      wheel=self.on_wheel, hover=self.on_hover, slow=self.on_slow)
        self.stage = self.parts.stage.Stage(self.tk, calls, self.environ)
        self.status = self.parts.status.Status(self.tk, self.status_worker, self.quick_settings, self.on_seal,
                                                self.environ)
        self.sheets = self.parts.sheets.Sheets(self.tk, Host(self), self.environ)
        over = Gtk.Overlay()
        over.set_child(self.stage.widget)
        self.status.widget.set_valign(Gtk.Align.START)
        over.add_overlay(self.status.widget)
        over.add_overlay(self.sheets.widget)
        win.set_child(over)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        keys.connect("key-released", self.on_key_up)
        win.add_controller(keys)
        win.connect("notify::is-active", self.on_active)
        win.connect("close-request", self.on_close_request)

        self.reader = self.make_reader()
        self.load_look()
        self.watch_files()

    def make_reader(self):
        if self.parts.Reader is None:
            return NoReader()
        return self.parts.Reader(self.tk, lambda action: self.act(action, FROM_PAD), self.on_home_button,
                                 self.on_pads, lambda: self.game_active, self.pad_home)

    def has_keyboard(self):
        seat = self.tk.Gdk.Display.get_default().get_default_seat()
        return seat is not None and bool(seat.get_capabilities() & self.tk.Gdk.SeatCapabilities.KEYBOARD)

    # ------------------------------------------------------------ looks and sizes

    def pad_home(self):
        """`home.pad_home`, asked by the reader at each press; the look is read again only if it changed."""
        look = self.parts.theme.read_look(self.environ) if self.look_dirty else self.look
        return M.home_setting(look, "home.pad_home")

    def load_look(self):
        self.look_dirty = False
        self.look = self.parts.theme.read_look(self.environ)
        self.theme = self.parts.theme.load(self.environ)
        for material in M.MATERIALS:
            self.win.remove_css_class("mat-" + material)
        self.win.add_css_class("mat-" + self.theme.material)
        self.stage.set_theme(self.theme, self.look)
        self.sheets.set_theme(self.theme)
        self.status.set_theme(self.theme)
        self.text = self.parts.theme.text_factor(self.look)
        if self.metrics is not None and self.metrics.text != self.text:
            self.lay_out(self.screen)
        if self.metrics is not None:
            self.load_css()
            self.set_options()

    def load_css(self):
        text = self.parts.theme.css(self.theme, self.metrics)
        if hasattr(self.provider, "load_from_string"):   # 4.12 and newer
            self.provider.load_from_string(text)
        else:
            self.provider.load_from_data(text, -1)

    def set_screen(self, screen):
        """Lay everything out for (width, height, scale); nothing when that is what it is laid out for."""
        if screen != self.screen:
            self.lay_out(screen)

    def lay_out(self, screen):
        try:
            metrics = layout.metrics(*screen, text=self.text)
        except ValueError:
            return
        self.screen, self.metrics = screen, metrics
        self.load_css()
        self.stage.set_metrics(metrics)
        self.sheets.set_metrics(metrics)
        self.status.set_metrics(metrics)

    def set_options(self):
        """Depth and motion for the stage, from the look, the drawing in use and the system's own setting."""
        renderer = self.win.get_renderer()
        try:
            nodes = os.listdir("/dev/dri")
        except OSError:
            nodes = ()
        t = self.theme
        if self.driver is None and self.win.get_surface() is not None:
            self.driver = gl_driver(self.win, self.tk.Gdk)
        flat = layout.flat_needed(t.depth, t.quality, t.always_light,
                                  has_3d(type(renderer).__name__ if renderer is not None else "", nodes, self.driver),
                                  self.slow)
        settings = self.tk.Gtk.Settings.get_default()
        moves = settings is None or settings.get_property("gtk-enable-animations")
        self.stage.set_options(self.parts.stage.StageOptions(depth=t.depth, tilt=t.tilt,
                                                             motion=bool(t.motion and moves), speed=t.speed,
                                                             flat=flat))

    def on_slow(self):
        """Two moves in a row were slow: flat until the menu is next shown (design 6.2)."""
        if not self.slow:
            self.slow = True
            self.set_options()

    def on_layout(self, surface, width, height):
        """The surface got its size. Not laid out again inside this signal: the toolkit is allocating right now."""
        scale = float(surface.get_scale()) if hasattr(surface, "get_scale") else self.screen[2]
        if (width, height) != self.screen[:2]:
            self.timers.set("screen", 0, lambda: self.on_new_size((width, height, scale)))

    def on_new_size(self, screen):
        if self.state == HIDDEN:
            return
        self.set_screen(screen)
        self.stage.sync(self.nav, None, False)

    # ------------------------------------------------------------ show

    def show(self, reply=None):
        """Bring the menu on screen; `reply` hears "ok" once that worked, or "failed". A menu that cannot do that ends
        with an error: systemd starts it again, and after three times the fallback brings the desktop up, so the
        screen is never left bare. True when it is on screen."""
        if self.state == LEAVING:
            self.finish_hide()
        try:
            if self.unfit():
                raise RuntimeError("the menu cannot be the home without the layer-shell library")
            if self.state != SHOWN:
                self._show()
        except Exception:
            traceback.print_exc()
            self.give_up(reply)
            return False
        if reply is not None:
            reply(M.REPLY_OK)
        return True

    def give_up(self, reply=None):
        """It cannot be shown. Everybody who waits hears it before the socket goes: no answer at all would make the
        command start the menu once more."""
        waiting, self.wait_drawn = self.wait_drawn, []
        for tell in waiting + ([reply] if reply is not None else []):
            tell(M.REPLY_FAILED)
        self.quit(1)

    def _show(self):
        self.timers.cancel("idle")
        self.timers.cancel("again")
        self.lost = False
        self.showing += 1
        self.state, self.drawn, self.slow = SHOWN, False, False
        self.hover, self.hinted = None, None
        self.can_hide = may_hide(self.mode(), self.windows())
        if self.look_dirty:
            self.load_look()
        monitors = self.request("j/monitors")
        self.monitor_name = monitor_name(monitors)
        self.set_screen(monitor_size(monitors) or self.screen or (1920, 1080, 1.0))
        self.win.realize()
        self.set_options()
        if self.doc_dirty:
            self.reload_doc()
        self.refresh_rows(animate=False)

        self.live("map")
        self.was_active = False
        self.input = None
        self.claim_input()
        self.connect_surface()
        self.win.present()
        self.win.queue_draw()
        self.stage.show(lambda: None)
        self.status.start()
        self.on_minute()
        if self.reader.pads and self.reader.available:
            self.source = FROM_PAD
        self.sync_hint()
        if not self.reader.available and not self.pad_told:
            self.pad_told = True
            self.sheets.no_pad()
        self.show_first_card()
        self.show_more_words()

        self.gate = LIB.ReadGate()
        self.look_at_library()
        self.look_at_windows()
        showing = self.showing
        self.worker.submit(lambda: ST.watch_dirs(self.environ),
                           lambda dirs: self.watch_library(dirs or (), showing), key="watch-dirs")

    def connect_surface(self):
        surface = self.win.get_surface()
        if surface is not None:
            self.surface = (surface, surface.connect("layout", self.on_layout))
        clock = self.win.get_frame_clock()
        if clock is not None:
            self.frame_clock = (clock, clock.connect("after-paint", self.on_painted))

    def disconnect_surface(self):
        for pair in (self.surface, self.frame_clock):
            if pair is not None:
                pair[0].disconnect(pair[1])
        self.surface = self.frame_clock = None

    def on_painted(self, _clock):
        """One frame was drawn. The first one after the window is mapped answers `show wait`."""
        self.frames += 1
        if self.state != SHOWN or self.drawn or not self.win.get_mapped():
            return
        self.drawn = True
        self.live("drawn")
        waiting, self.wait_drawn = self.wait_drawn, []
        for reply in waiting:
            reply(M.REPLY_DRAWN)

    def on_minute(self):
        now = self.wall()
        self.status.minute(now)
        self.timers.set("clock", ms_to_minute(now), self.on_minute)

    def show_first_card(self):
        """Only on the home screen with nothing being opened; else sync_hint asks again when that is so."""
        self.timers.cancel("first")
        if (self.first_card and self.state == SHOWN and self.context() == HOME and self.busy_with is None
                and self.watch is None):
            words, self.first_card = self.first_card, ""
            self.sheets.card(words)

    def show_more_words(self):
        if self.more_words and self.state == SHOWN:
            words, self.more_words = self.more_words, ""
            self.toast(words)

    # ------------------------------------------------------------ hide

    def settle(self):
        """The tiles settle and the wash goes until only the plain wallpaper is left; then the window unmaps."""
        self.state = LEAVING
        self.leave_token += 1
        token = self.leave_token
        self.sheets.close()
        self.release_keys()
        self.timers.set("leave", LEAVE_MAX_MS, self.finish_hide)
        self.stage.leave(lambda: self.finish_hide() if token == self.leave_token else None)

    def finish_hide(self):
        """Unmapped, with everything of CONTRACT.md 9.4 stopped in that order. Safe to call twice."""
        if self.state == HIDDEN:
            return
        self.state, self.drawn = HIDDEN, False
        self.showing += 1
        self.leave_token += 1
        self.opening += 1
        self.busy_with = None
        self.again = None
        self.carry = None
        self.behind = False                  # the next show builds the rows anew
        self.lost_tries = 0
        self.nav.cancel()
        self.sheets.close()
        self.stage.stop()
        self.status.stop()
        self.reader.stop()
        self.reader.guard()
        self.awake.release()
        self.end_watch()
        self.release_keys()
        for name in ("clock", "leave", "screen", "quick", "look", "doc", "first"):
            self.timers.cancel(name)
        self.above.discard(ASKED)            # the timer that takes it back is gone
        self.stop_library_watch()
        self.disconnect_surface()
        self.sunk = False                    # stage.show() brings the rows back
        self.input = None
        self.undo_change = None
        self.win.set_visible(False)
        self.live("hide")
        not_drawn, self.wait_drawn = self.wait_drawn, []
        left, self.wait_left = self.wait_left, []
        for reply in not_drawn:
            reply(M.REPLY_NO)
        for reply in left:
            reply(M.REPLY_DONE)
        if self.game_active:
            self.stage.free_covers()
        self.arm_idle()

    def surface_lost(self):
        """The screen the menu was on went away and took the surface along. In game-menu mode it comes back on the
        screen that is left. When that fails over and over the process ends with an error, so that systemd and the
        fallback bring the desktop up."""
        if self.state == HIDDEN:
            return
        tries, leaving = self.lost_tries, self.state == LEAVING
        self.finish_hide()
        if leaving or self.mode() != M.START_MENU:
            return
        if tries >= len(AGAIN_MS):
            self.quit(1)
            return
        self.lost, self.lost_tries = True, tries + 1
        self.timers.set("again", AGAIN_MS[tries], self.show_again)

    def show_again(self):
        """Back on screen after a loss, unless a window is in front now. With no screen at all it waits for one."""
        if not self.lost or self.state != HIDDEN:
            return
        if self.mode() != M.START_MENU or self.windows():
            self.lost = False
        elif _json(self.request("j/monitors"), list) != []:
            self.show()

    def on_monitor_event(self, added, name):
        self.lost_tries = 0
        if added:
            if self.lost:
                self.timers.set("again", AGAIN_MS[0], self.show_again)
        elif self.state != HIDDEN and self.monitor_name in ("", name):
            self.surface_lost()

    def ask_hide(self, reply=None):
        """A person asks to hide it (a key, East, the Home button, `hide`, `toggle`)."""
        windows = self.windows()
        self.can_hide = may_hide(self.mode(), windows)
        allowed = self.state != SHOWN or self.can_hide
        if reply is not None:
            reply(M.REPLY_OK if allowed else M.REPLY_NO)
        if allowed and self.state == SHOWN:
            if windows:
                self.finish_hide()           # something is behind it: straight back to that
            else:
                self.settle()

    def toggle(self, reply=None):
        if self.state == SHOWN:
            self.ask_hide(reply)
        else:
            self.show(reply)

    def arm_idle(self):
        self.timers.set("idle", M.EXIT_IDLE_S * 1000, self.on_idle)

    def arm_exit(self):
        """While hidden, something changed that may allow the process to end now (a pad went, a game ended, the
        mode became desktop): 5 minutes from here, unless that count runs already."""
        if (self.state == HIDDEN and "idle" not in self.timers
                and idle_plan(self.mode(), self.reader.pads, self.game_active) == "exit"):
            self.arm_idle()

    def on_idle(self):
        if self.state != HIDDEN:
            return
        what = idle_plan(self.mode(), self.reader.pads, self.game_active)
        if what == "free":
            self.stage.free_covers()
        elif what == "exit":
            self.quit(0)

    # ------------------------------------------------------------ input

    def context(self):
        return MOVE if self.nav.carrying else self.sheets.context()

    def claim_input(self):
        """Hold or share the keyboard and read or rest the pad, as input_plan says."""
        if self.state != SHOWN:
            return
        above = self.above if self.events is not None or self.above else None
        old = self.input
        plan = input_plan(self.win.is_active(), self.was_active, above)
        if plan.pad and (old is None or not old.pad) and not self.win.is_active() and self.locked():
            plan = input_plan(False, False, above, locked=True)
        self.input = plan
        LS = self.tk.LS
        if LS is not None and (old is None or old.exclusive != plan.exclusive):
            LS.set_keyboard_mode(self.win, LS.KeyboardMode.EXCLUSIVE if plan.exclusive else LS.KeyboardMode.ON_DEMAND)
        if old is None or old.pad != plan.pad:
            if not plan.pad:
                self.reader.stop()
            else:
                self.reader.start()
                if not self.reader.available:
                    self.reader.guard()      # no pad library: the Home button still hides the menu

    def on_active(self, *_):
        if self.state != SHOWN:
            return
        if self.win.is_active():
            self.was_active = True
        else:
            self.release_keys()
        self.claim_input()

    def on_layer(self, opened, namespace):
        if namespace not in TAKING_LAYERS:
            return
        self.above.discard(ASKED)
        self.timers.cancel("quick")
        if opened:
            self.above.add(namespace)
        else:
            self.above.discard(namespace)
            self.was_active = False          # claim the keyboard afresh, whoever the compositor gave it to
        self.claim_input()

    def rest_pad(self):
        """The screen is locked: only the Home button is watched, until the keyboard comes back (on_active)."""
        if self.input is not None:
            self.input = self.input._replace(pad=False)
        self.reader.stop()
        self.reader.guard()

    def quick_settings(self, *_):
        """View, or a click on the status strip. The keyboard is shared before the panel is asked for: it could not
        take it from a surface that holds it."""
        if self.state != SHOWN:
            return
        self.above.add(ASKED)
        self.claim_input()
        self.timers.set("quick", QUICK_WAIT_MS, self.on_no_quick)
        target = M.RUN_ACTION_PREFIX + M.ACTION_QUICK
        if self.watch is None:               # else a program that is starting is the one to be told about
            self.last_start = (target, M.TEXT_QUICK_SETTINGS, self.quick_settings, None)
        self.request(LA.exec_request(target))

    def on_no_quick(self):
        self.above.discard(ASKED)
        self.was_active = False
        self.claim_input()

    def release_keys(self):
        self.held.clear()
        self.timers.cancel("repeat")

    def on_key(self, _controller, keyval, _code, state):
        if self.state != SHOWN:
            return True
        Gdk = self.tk.Gdk
        name = Gdk.keyval_name(keyval) or ""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt = bool(state & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK))
        context = self.context()
        action = action_for_key(name, ctrl, alt, context)
        if action is not None:
            if keyval not in self.held:      # the toolkit repeats a held key at its own pace; ours is below
                self.held.add(keyval)
                self.timers.cancel("repeat")
                if action in K.REPEATING:
                    self.repeat(action, 0)
                self.act(action, FROM_KEYS)
            return True
        text = "\b" if name == "BackSpace" else typed_text(Gdk.keyval_to_unicode(keyval), ctrl, alt)
        if context == HOME and text.isalnum():
            self.note_source(FROM_KEYS)
            self.open_search(text)
            self.sync_hint()
        elif context == SHEET and text and self.sheets.card_kind() == "note":
            self.act(K.ACT_BACK, FROM_KEYS)  # the first card goes at any press
        elif context == SEARCH and text:     # search, and the name in Rename
            self.note_source(FROM_KEYS)
            self.sheets.type_text(text)
            self.sync_hint()
        return True                          # nothing in this window takes the keyboard for itself

    def on_key_up(self, _controller, keyval, _code, _state):
        if keyval in self.held:
            self.held.discard(keyval)
            self.timers.cancel("repeat")

    def repeat(self, action, n):
        def again():
            if self.state == SHOWN and self.held:
                self.repeat(action, n + 1)
                self.act(action, FROM_KEYS)
        self.timers.set("repeat", repeat_delay_ms(n), again)

    def on_close_request(self, *_):
        """Nobody can close a layer surface but the compositor, when its screen goes. A plain window can be closed."""
        if self.tk.LS is not None:
            self.surface_lost()
        else:
            self.ask_hide()
        return True                          # never destroyed: it is shown again

    def on_seal(self, *_):
        self.act(K.ACT_MENU, FROM_MOUSE)

    def on_home_button(self):
        """The pad's Home button; the reader has kept its rule (a 1 s hold during a game). The pad is read from its
        own file, so the lock screen does not stop it: that is asked here."""
        if self.locked():
            return
        red = redtrial.pad_handover(self.game_active)
        if red and self.state != SHOWN and redtrial.spawn(red):
            return                           # the red menu trial has the button (redtrial.py)
        self.source = FROM_PAD
        self.toggle()

    def on_pads(self, count):
        if not count:
            if self.source == FROM_PAD:      # no pad to press: the hint line names the keys again
                self.source = FROM_KEYS
                self.paint_hint()
            self.arm_exit()

    # ------------------------------------------------------------ actions

    def note_source(self, source):
        if source in (FROM_KEYS, FROM_PAD):
            self.source = source

    def sync_hint(self):
        """The hint line and the rows follow what is open."""
        if self.state != SHOWN:
            return
        context = self.context()
        if self.sunk and context == HOME:
            self.sunk = False
            self.stage.rise()
            self.set_title()
        if self.late and self.sheets.card_kind() != "still":
            self.end_watch()                 # the card was closed: nobody waits any more, and no timer runs for it
        self.paint_hint()
        if self.first_card and context == HOME:
            self.timers.set("first", 0, self.show_first_card)

    def paint_hint(self):
        """The hint line names only what works now; asked for again when any of that changes."""
        now = (self.context(), self.source, self.hint_off())
        if self.state == SHOWN and now != self.hinted:
            self.hinted = now
            self.sheets.hint(*now)

    def hint_off(self):
        """The buttons that do nothing on the home screen now: Back over an empty screen in game-menu mode, and
        Options on a tile that has no menu."""
        off = set()
        if self.context() == HOME:
            if not self.can_hide:
                off.add(K.ACT_BACK)
            tile = self.tile_at(self.nav.focus_row, self.nav.index())
            if tile is None or tile.id == NO_GAMES_ID:
                off.add(K.ACT_OPTIONS)
        return frozenset(off)

    def act(self, action, source=FROM_KEYS):
        """One action from the keyboard, the pad or the mouse (the words of yutupad.keys)."""
        if self.state != SHOWN:
            return
        if source == FROM_PAD:
            if not self.win.is_active() and self.locked():
                self.rest_pad()              # locked before the menu ever had the keyboard: nothing told of it
                return
            self.awake.pressed()
        self.note_source(source)
        context = self.context()
        if action == K.ACT_QUICK:
            self.quick_settings()
        elif context == MOVE:
            self.act_move(action)
        elif context == HOME:
            self.act_home(action)
        else:
            self.sheets.handle(action)
        self.sync_hint()

    def act_home(self, action):
        nav = self.nav
        if action == K.ACT_LEFT:
            self.moved(nav.move(-1))
        elif action == K.ACT_RIGHT:
            self.moved(nav.move(1))
        elif action in (K.ACT_UP, K.ACT_DOWN):
            step = -1 if action == K.ACT_UP else 1
            move = nav.change_row(step)
            if move.kind == M.NAV_NUDGE:
                self.stage.nudge(step)
            else:
                self.moved(move)
        elif action in (K.ACT_PAGE_BACK, K.ACT_PAGE_ON):
            self.moved(nav.page(-1 if action == K.ACT_PAGE_BACK else 1, self.metrics.rows[nav.focus_row].whole))
        elif action == ACT_FIRST:
            self.moved(nav.first())
        elif action == ACT_LAST:
            self.moved(nav.last())
        elif action == K.ACT_OPEN:
            self.open_at(nav.focus_row, nav.index())
        elif action == K.ACT_OPTIONS:
            self.options_at(nav.focus_row, nav.index())
        elif action == K.ACT_SEARCH:
            self.open_search("")
        elif action == K.ACT_MENU:
            self.sheets.open_menu()
        elif action == K.ACT_BACK:
            self.ask_hide()

    def moved(self, move):
        self.hover = None
        if move.kind in (M.NAV_MOVE, M.NAV_ROW):
            self.stage.sync(self.nav, move)
        self.set_title()

    def open_search(self, text):
        if not self.sunk:
            self.sunk = True
            self.stage.sink()
        self.sheets.open_search(text)

    def sheet_closed(self):
        self.sync_hint()

    # ---- the pointer (the stage reports it). While a tile is moved: the wheel carries it, a click drops it, a
    # right-click puts it back

    def on_tile_open(self, row, index):
        if self.context() == MOVE:
            self.act(K.ACT_OPEN, FROM_MOUSE)
            return
        if self.context() != HOME or self.state != SHOWN:
            return
        self.moved(self.nav.focus(row, index))
        self.open_at(row, index)
        self.sync_hint()

    def on_tile_options(self, row, index):
        if self.context() == MOVE:
            self.act(K.ACT_BACK, FROM_MOUSE)
            return
        if self.context() != HOME or self.state != SHOWN:
            return
        self.moved(self.nav.focus(row, index))
        self.options_at(row, index)
        self.sync_hint()

    def on_tile_focus(self, row, index):
        if self.context() == HOME and self.state == SHOWN:
            self.moved(self.nav.focus(row, index))

    def on_wheel(self, step):
        """The wheel turns the row under the pointer."""
        if self.context() == MOVE and step:
            self.act(K.ACT_RIGHT if step > 0 else K.ACT_LEFT, FROM_MOUSE)
            return
        if self.context() != HOME or self.state != SHOWN or not step:
            return
        row = self.hover[0] if self.hover is not None else self.nav.focus_row
        if row != self.nav.focus_row:
            self.moved(self.nav.focus(row, self.nav.index(row)))
        self.moved(self.nav.move(1 if step > 0 else -1))

    def on_hover(self, row, index):
        self.hover = None if index is None else (row, index)
        self.set_title()

    # ------------------------------------------------------------ rows and the title line

    def tile_at(self, row, index):
        """The tile at a place, or None for the Link tile and for places that are not there (any more)."""
        tiles = self.rows[row] if 0 <= row < len(self.rows) else ()
        return tiles[index] if 0 <= index < len(tiles) else None

    def set_title(self):
        if self.state == HIDDEN or self.sunk:
            return
        row, index = self.hover or (self.nav.focus_row, self.nav.index())
        tile = self.tile_at(row, index)
        if tile is None:
            alone = row == layout.ROW_PLAY and self.games and not self.rows[row]
            self.stage.set_title(M.TEXT_LINK_A_TILE, M.TEXT_NONE_LINKED if alone else "")
        else:
            view = view_of(tile, self.games, self.apps, self.facts(), self.wall())
            self.stage.set_title(view["title"], view["info"])
        self.paint_hint()

    def facts(self):
        return Facts(self.broken, self.running, self.game_active, self.has_store, self.twins)

    def push_rows(self):
        """Give the stage the rows as they are now; True when that changed anything."""
        now, facts = self.wall(), self.facts()
        make = self.parts.stage.TileView
        views = tuple(tuple(make(**view_of(t, self.games, self.apps, facts, now)) for t in tiles)
                      for tiles in self.rows)
        if views == self.views:
            return False
        self.views = views
        self.stage.set_rows(views)
        return True

    def refresh_rows(self, focus=None, animate=True):
        """The document, the games or the marks changed: rebuild the rows. Every row stays on the tile it was on
        (or on its Link tile); `focus` names a tile to go to. A row that was empty until now goes to its first tile:
        nobody chose the Link tile there. A tile being moved is put down."""
        before = [self.tile_at(r, self.nav.index(r)) for r in range(len(self.rows))]
        empty = [not tiles for tiles in self.rows]
        self.carry, self.behind = None, False
        self.nav.cancel()
        self.rows = rows_of(self.doc, self.games, self.scanned)
        lengths = [len(tiles) for tiles in self.rows]
        self.nav.set_lengths(lengths)
        for r, tile in enumerate(before):
            at = place_of(self.rows, tile.id) if tile is not None else (r, 0 if empty[r] else lengths[r])
            if at is not None and at[0] == r:
                self.nav.set_lengths(lengths, keep=at)
        move = None
        at = place_of(self.rows, focus) if focus else None
        if at is not None:
            move = self.nav.focus(*at)
        if self.state != SHOWN:
            return
        if self.push_rows() or move is not None or not animate:
            self.stage.sync(self.nav, move, animate)
        self.set_title()

    # ------------------------------------------------------------ opening (design 5.6, 3.6)

    def open_at(self, row, index):
        if self.nav.is_link(row, index):
            self.sheets.open_link(row=ROW_IDS[row])
            return
        tile = self.tile_at(row, index)
        if tile is not None:
            self.open_tile(tile)

    def options_at(self, row, index):
        tile = self.tile_at(row, index)
        if tile is not None and tile.id != NO_GAMES_ID:
            self.sheets.open_tile_menu(tile.id)

    def open_id(self, tile_id):
        tile = self.doc.tiles.get(tile_id)
        if tile is not None:
            self.open_tile(tile)

    def open_spec(self, spec):
        """A search result: its tile when it has one, else the thing itself."""
        spec = as_spec(spec)
        if spec is None:
            return
        tile_id = L.find(self.doc, spec)
        if tile_id is not None:
            self.open_id(tile_id)
            return
        if spec.kind == M.KIND_ACTION:
            self.run_named(spec.ref)
            return
        try:
            text = spec_text(spec, self.environ)
            self.begin(P.spec_tile(text, self.environ), P.spec_request(text))
        except ValueError:
            pass                             # nothing else is found by search

    def open_tile(self, tile):
        if tile.id == NO_GAMES_ID:
            self.run_named(M.ACTION_STORES)
        else:
            self.begin(tile, LA.exec_request(tile.id))

    def run_named(self, name):
        """An action or a power item of the menu, as `@NAME`."""
        if name == M.ACTION_QUICK:
            self.quick_settings()
            return
        target = M.RUN_ACTION_PREFIX + name
        if name in ONE_WINDOW:               # it may be open already: that is looked up on the worker
            self.begin(M.Tile(name, M.KIND_ACTION, ref=name), LA.exec_request(target), target)
            return
        plan = LA.plan_target(target, self.environ, self.game_active)
        if plan.problem or not plan.argv:
            self.failed(plan.title or name, plan.problem or LA.REASON_BROKEN, lambda: self.run_named(name))
            return
        self.start(M.Tile(target, M.KIND_ACTION, ref=name), plan, LA.exec_request(target),
                   lambda: self.run_named(name))

    def failed(self, title, reason, again, tile_id=None):
        """The failure card. `again` is what its "Try again" does: always the thing the card names. `tile_id`: the
        stored tile it was opened from, whose link the card offers to change."""
        self.again = again
        self.sheets.failed(title, reason, tile_id)
        self.sync_hint()

    def waiting(self):
        """Whether an opening is still in front of the person: its card is up, or it has none. A person who has closed
        the card has moved on; the window is still waited for, but nothing else depends on it."""
        return self.watch is not None and (not self.watch.plan.card or self.sheets.card_kind() in STARTING_CARDS)

    def begin(self, tile, request, target=None):
        """Look at the tile and its windows on the worker, then focus, start or relink. `target`: what `run` is given
        when that is not the tile's id; a failure comes back under it."""
        target = target or tile.id
        if self.busy_with == target or (self.waiting() and self.watch.plan.tile_id == target):
            return                           # pressed twice
        self.opening += 1
        self.busy_with = target
        mine, games, apps, active = self.opening, self.games, self.apps, self.game_active
        window_id, seen = window_id_of(tile, apps), dict(self.game_windows)

        def again():
            self.begin(tile, request, target)

        def job():
            plan = check_tile(tile, games, apps, self.environ, active, self.which)._replace(tile_id=target)
            windows = []
            if not plan.problem and window_id:
                found = running_windows(self.parts.hypr.clients(self.environ), apps, self.parts.dock_apps, games, seen)
                windows = found.get(window_id, [])
            return plan, windows

        def done(result):
            if mine != self.opening:
                return
            self.busy_with = None
            if self.state != SHOWN:
                return
            plan, windows = result if result is not None else (None, [])
            how = open_plan(tile, plan, windows)
            if how == "relink":
                if tile.id in self.doc.tiles:
                    words = problem_words(tile, plan.problem if plan else "")
                    if self.broken.get(tile.id) != words:
                        self.broken = dict(self.broken, **{tile.id: words})
                        self.refresh_rows()
                    self.sheets.open_link(tile.id)
                    self.sync_hint()
                else:
                    self.failed(tile_name(tile, games, apps), plan.problem if plan else LA.REASON_GONE, again)
                return
            if how == "focus" and self.go_to(windows[0]):
                return
            if self.state != SHOWN:          # that window did not take the front, and the menu is not wanted back
                self.request(request)
                return
            if tile.kind == M.KIND_ACTION and tile.ref == M.ACTION_QUICK:
                self.quick_settings()
            else:
                self.start(tile, plan, request, again)
        self.worker.submit(job, done)

    def go_to(self, address):
        """Bring an open window to the front. The menu goes first, and the compositor must have seen that: while a
        surface holds the keyboard it gives it to no window, though it answers "ok". When the window does not come,
        game-menu mode has the menu back."""
        self.finish_hide()
        display = self.tk.Gdk.Display.get_default()
        if display is not None:
            display.sync()
        hypr = self.parts.hypr
        try:
            if hypr.ok(self.request(hypr.focus_cmd(address))):
                return True
        except ValueError:
            pass
        if self.mode() == M.START_MENU:
            self.show()
        return self.closed

    def start(self, tile, plan, request, again):
        """Ask the window manager to run it, and wait for its window with one timeout."""
        self.end_watch()
        stored = tile.id if tile.id in self.doc.tiles else None
        self.last_start = (plan.tile_id, plan.title, again, stored)
        self.window_came = False
        # only the thing opened last may claim a window that nobody knows
        store_game = tile.kind == M.KIND_GAME and tile.source != M.SOURCE_MENU
        self.game_start = (window_id_of(tile, self.apps), self.clock() + LEARN_S) if store_game else None
        if wants_watch(tile):
            self.watch = LA.StartWatch(plan, self.clock())
            note_opening(self.environ, True)
            self.timers.set("start", plan.timeout_s * 1000, self.on_start_timeout)
        if plan.card:
            self.sheets.starting(plan.title)
        if not self.parts.hypr.ok(self.request(request)):
            self.end_watch()
            self.game_start = None
            self.failed(plan.title, REASON_NO_ANSWER, again, stored)
        self.sync_hint()

    def end_watch(self):
        if self.watch is not None:
            note_opening(self.environ, False)
        self.watch = None
        self.late = False
        self.timers.cancel("start")

    def on_start_timeout(self):
        """No window in time. In desktop mode, or when another window came up under the menu meanwhile (the program may
        well have opened one that does not say whose it is), the menu makes room. Else, over an empty screen, the card
        asks whether to go on waiting, and the window is still watched for. A person who has closed the card, or has
        opened something else meanwhile, keeps the menu."""
        card = self.sheets.card_kind() == "starting"
        in_front = card or (self.waiting() and self.context() == HOME)
        if card and self.mode() == M.START_MENU and not self.window_came:
            self.late = True
            self.watch.wait_on()
            self.sheets.still_starting(self.watch.plan.title)
            self.sync_hint()
            return
        self.end_watch()
        if card:
            self.sheets.end_card()
        if self.state == SHOWN and in_front and (self.mode() != M.START_MENU or self.window_came):
            self.finish_hide()
        self.sync_hint()

    def keep_waiting(self):
        """"Keep waiting" on the "Still starting" card: the same time once more."""
        if self.watch is None:
            self.sheets.end_card()
            return
        self.late = False
        self.timers.set("start", self.watch.plan.timeout_s * 1000, self.on_start_timeout)
        self.sheets.starting(self.watch.plan.title)
        self.sync_hint()

    def learn_window(self, line):
        """A store starts its games itself, and their windows do not say which game they are. So the windows that come
        up after its link was sent are remembered as that game's, until they close."""
        if event_name(line) == "closewindow":
            self.game_windows.pop(window_address(line.partition(">>")[2]), None)
            return
        if self.game_start is None:
            return
        key, until = self.game_start
        if self.clock() > until:
            self.game_start = None
            return
        window = opened_window(line)
        if window is not None and may_be_game(key, window[1], window[2], self.games, self.apps, self.parts.dock_apps):
            self.game_windows[window[0]] = key

    def on_failed(self, tile_id, reason):
        """`failed TILE_ID REASON` from the `run` helper."""
        if self.state != SHOWN or self.last_start is None or self.last_start[0] != tile_id:
            return
        self.end_watch()
        self.game_start = None               # no window of it will come
        _target, title, again, stored = self.last_start
        self.failed(title, reason or LA.REASON_STOPPED, again, stored)

    def retry(self):
        self.sheets.end_card()
        if self.again is not None:
            self.again()
        self.sync_hint()

    # ------------------------------------------------------------ linking (design 3.3, 3.4, 5.2)

    def edit(self, change, done=None):
        """links.edit on the worker; `done()` on the main loop afterwards, with self.doc already the new one."""
        def got(doc):
            if doc is None:
                if self.state == SHOWN:
                    self.sheets.toast(TEXT_NOT_SAVED)
                    self.refresh_rows()      # a moved tile goes back to where the file has it
                return
            self.doc = doc
            focus = done() if done is not None else None
            self.refresh_rows(focus)
            self.refresh_sheets()
            self.sync_hint()
        self.worker.submit(lambda: L.edit(change, self.environ, lambda: P.starter(self.environ)), got)

    def link(self, spec, relink=None):
        spec = as_spec(spec)
        if spec is None:
            return
        now, box, repair = self.wall(), {}, relink in self.broken

        def change(doc):
            box["before"] = doc
            other = L.find(doc, spec) if relink is not None else None
            if other is not None:            # one thing, one tile: go to the one it has
                box["id"], box["other"], box["changed"] = other, True, False
                return doc
            if relink is not None:
                box["id"] = relink
                box["place"] = next((row.id, row.tiles.index(relink)) for row in doc.rows if relink in row.tiles)
                new = L.relink(doc, relink, spec, repair)
            else:
                new, box["id"] = L.add(doc, spec, now)
                if new is not doc:
                    new = mark_new(new, box["id"])
            box["changed"] = new is not doc
            return new

        def done():
            tile_id, before = box["id"], box["before"]
            if box.get("other"):
                self.toast(M.TEXT_ALREADY)
                return tile_id
            if tile_id is None or (relink is not None and not box["changed"]):
                self.toast(TEXT_ROW_FULL)
                return None
            self.broken = dict((k, v) for k, v in self.broken.items() if k != tile_id)
            if not box["changed"]:
                self.toast(M.TEXT_ALREADY)
            elif relink is not None:
                old, (row_id, index) = before.tiles[relink], box["place"]
                self.offer_undo(M.TEXT_LINKED, lambda d: undo_relink(d, old, row_id, index, before.unlinked), relink)
            else:
                self.offer_undo(M.TEXT_LINKED, lambda d: undo_link(d, tile_id, before.unlinked), None)
            return tile_id
        self.edit(change, done)

    def unlink(self, tile_id):
        box = {}

        def change(doc):
            box["tile"] = doc.tiles[tile_id]
            box["place"] = next((row.id, row.tiles.index(tile_id)) for row in doc.rows if tile_id in row.tiles)
            return L.unlink(doc, tile_id)

        def done():
            tile, (row_id, index) = box["tile"], box["place"]
            self.offer_undo(M.TEXT_UNLINKED, lambda d: L.restore(d, tile, row_id, index), tile_id)
        self.edit(change, done)

    def toast(self, text, undo=False):
        if self.state == SHOWN:
            self.sheets.toast(text, undo=undo)

    def offer_undo(self, text, change, tile_id):
        self.undo_change = (change, tile_id) if self.state == SHOWN else None
        self.toast(text, True)

    def undo(self):
        if self.undo_change is None:
            return
        (change, tile_id), self.undo_change = self.undo_change, None
        self.edit(change, lambda: tile_id)

    def rename(self, tile_id, title):
        self.edit(lambda doc: L.rename(doc, tile_id, title))

    def set_picture(self, tile_id, value):
        self.edit(lambda doc: L.set_picture(doc, tile_id, value))

    def start_move(self, tile_id):
        at = place_of(self.rows, tile_id)
        if at is None or self.state != SHOWN:
            return
        if self.sheets.context() != HOME:
            self.sheets.close()
        self.moved(self.nav.focus(*at))
        if self.nav.start_carry():
            self.carry = (at[0], at[1], tile_id)
        self.sync_hint()

    def act_move(self, action):
        row, start, tile_id = self.carry
        plain = self.rows[row] if self.nav.index(row) == start else carried(self.rows[row], self.nav.index(row), start)
        if action in (K.ACT_LEFT, K.ACT_RIGHT):
            move = self.nav.carry(-1 if action == K.ACT_LEFT else 1)
            if move.kind == M.NAV_MOVE:
                self.set_row(row, carried(plain, start, move.new))
                self.stage.sync(self.nav, move)
        elif action == K.ACT_OPEN:
            _row, _old, new = self.nav.drop()
            self.carry = None
            if new != start:
                shown = self.rows[row]
                self.edit(lambda doc: L.move(doc, tile_id, stored_place(doc, tile_id, shown, new)))
            else:
                self.catch_up()
        elif action == K.ACT_BACK:
            self.nav.cancel()
            self.carry = None
            self.set_row(row, plain)
            self.stage.sync(self.nav, None)
            self.catch_up()

    def catch_up(self):
        """What changed while a tile was carried is shown now."""
        if self.doc_dirty:
            self.reload_doc()
        if self.behind:
            self.refresh_rows()

    def refresh_sheets(self):
        """An open Link sheet or search shows the new tiles, games and apps too."""
        if self.state == SHOWN and self.sheets.context() != HOME:
            self.sheets.refresh()

    def set_row(self, row, tiles):
        rows = list(self.rows)
        rows[row] = tiles
        self.rows = tuple(rows)
        self.push_rows()

    # ------------------------------------------------------------ what is on the computer

    def look_at_library(self):
        """Read the games, the apps and the tile file on the worker (at start, at each show, and when a new game
        comes in while shown). A result after the menu was hidden is kept for the next show."""
        auto = M.home_setting(self.look, "home.auto_add_games")
        self.worker.submit(lambda: read_library(self.environ, auto, self.wall(), self.which), self.got_library,
                           key="library")

    def got_library(self, found):
        if found is None:
            return
        self.games, self.apps, self.doc, self.broken = found.games, found.apps, found.doc, found.broken
        self.twins = M.same_titles(self.games)
        self.has_store = found.has_store
        self.scanned = True
        self.doc_dirty = False
        if found.first:
            self.first_card = M.first_show_words(found.first, len(found.games))
        if found.more:
            self.more_words = M.more_games_words(found.more)
        if self.nav.carrying:
            self.behind = True
        else:
            self.refresh_rows()
        self.refresh_sheets()
        self.show_first_card()
        self.show_more_words()

    def look_at_windows(self):
        """Which tiles are running: the jade dots."""
        apps, games, seen = self.apps, self.games, dict(self.game_windows)
        self.worker.submit(lambda: running_windows(self.parts.hypr.clients(self.environ), apps, self.parts.dock_apps,
                                                   games, seen), self.got_windows, key="windows")

    def got_windows(self, found):
        if found is None or found == self.running:
            return
        self.running = found
        self.show_marks()

    def show_marks(self):
        """What is running, or game mode, changed: the dots and the line under the title."""
        if self.nav.carrying:
            self.behind = True
        elif self.state == SHOWN and self.push_rows():
            self.stage.sync(self.nav, None, False)
            self.set_title()

    def reload_doc(self):
        """The tile file changed on disk (`run` noted a time, `link` added a tile)."""
        self.doc_dirty = False
        doc = L.load(self.environ)[0]
        if doc is not None and doc != self.doc:
            self.doc = doc
            self.refresh_rows()
            self.refresh_sheets()

    # ---- files

    def monitor(self, path, changed):
        """Watch one file. Its folder is made first: a missing one would be looked for again every few seconds."""
        Gio = self.tk.Gio
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        except OSError:
            return
        m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        m.connect("changed", lambda *_: changed())
        self.monitors.append(m)

    def watch_files(self):
        self.monitor(M.look_path(self.environ), self.on_look_file)
        self.monitor(M.look_colors_path(self.environ), self.on_look_file)
        self.monitor(M.tile_file_path(self.environ), self.on_tile_file)
        if M.runtime_dir(self.environ):
            self.monitor(M.game_state_path(self.environ), self.on_game_file)

    def on_look_file(self):
        self.look_dirty = True
        if self.state == SHOWN:
            self.timers.set("look", FILES_MS, self.on_look_changed)

    def on_look_changed(self):
        if self.state == SHOWN:
            self.load_look()
            self.stage.sync(self.nav, None, False)

    def on_tile_file(self):
        self.doc_dirty = True
        if self.state == SHOWN:
            self.timers.set("doc", FILES_MS, self.on_doc_changed)

    def on_doc_changed(self):
        if self.state == SHOWN and not self.nav.carrying and self.doc_dirty:
            self.reload_doc()

    def on_game_file(self):
        active = LA.read_game_active(self.environ)
        if active == self.game_active:
            return
        self.game_active = active
        if self.state != HIDDEN:
            self.show_marks()
            self.toast(M.TEXT_GAME_MODE_ON if active else M.TEXT_GAME_MODE_OFF)
            return
        if active:
            self.stage.free_covers()
        elif self.mode() == M.START_MENU and self.windows() == 0:
            self.show()
        else:
            self.arm_exit()

    def watch_library(self, dirs, showing):
        """New records in the stores' folders, only while shown (design 5.3)."""
        if showing != self.showing or self.state != SHOWN:
            return
        Gio = self.tk.Gio
        for folder in list(dirs)[:MAX_WATCHES]:
            m = Gio.File.new_for_path(folder).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            # Plain changes cannot be left out, only made rare: a download that keeps writing its record is told of
            # once in 10 s. New and renamed files still come at once.
            m.set_rate_limit(int(M.REREAD_MIN_S * 1000))
            m.connect("changed", self.on_library_file)
            self.library_monitors.append(m)

    def stop_library_watch(self):
        for m in self.library_monitors:
            m.cancel()
        self.library_monitors = []
        self.gate = None

    def on_library_file(self, _monitor, file, other, event):
        kinds = self.tk.Gio.FileMonitorEvent
        if event == kinds.CREATED:
            what, at = LIB.EVENT_CREATED, file
        elif event == kinds.MOVED_IN:
            what, at = LIB.EVENT_MOVED, file
        elif event == kinds.RENAMED:         # written under another name first, then renamed into place
            what, at = LIB.EVENT_MOVED, other
        else:
            return
        path = at.get_path() if at is not None else None
        if self.gate is not None and path and self.gate.want(what, path, self.games, self.clock()):
            self.look_at_library()

    # ------------------------------------------------------------ the compositor's events

    def connect_events(self):
        folder = self.parts.hypr.socket_dir(self.environ)
        if folder is None:
            sys.stderr.write("%s: the window manager is not known; the menu cannot follow windows\n" % M.PROGRAM)
            return
        Gio = self.tk.Gio
        self.events_off = Gio.Cancellable()
        address = Gio.UnixSocketAddress.new(os.path.join(folder, ".socket2.sock"))
        Gio.SocketClient().connect_async(address, self.events_off, self.on_events_connected)

    def on_events_connected(self, client, result):
        try:
            conn = client.connect_finish(result)
        except self.tk.GLib.Error:
            self.retry_events()
            return
        self.events_try = 0
        self.events = (conn, self.tk.Gio.DataInputStream.new(conn.get_input_stream()))
        self.read_event()

    def read_event(self):
        self.events[1].read_line_async(self.tk.GLib.PRIORITY_DEFAULT, self.events_off, self.on_event_line)

    def on_event_line(self, stream, result):
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except self.tk.GLib.Error as e:      # one window title that is not text must not end the line
            if self.events is not None and getattr(e, "domain", "") == "g_convert_error":
                self.read_event()
                return
            line = None
        if self.closed:
            return
        if line is None:
            self.events = None
            self.above.clear()
            self.game_windows.clear()        # their closing would be missed
            self.retry_events()
            return
        self.on_event(line)
        if self.events is not None:
            self.read_event()

    def retry_events(self):
        if self.closed:
            return
        ms = RETRY_MS[min(self.events_try, len(RETRY_MS) - 1)]
        self.events_try += 1
        self.timers.set("events", ms, self.connect_events)

    def on_event(self, line):
        layer = layer_change(line)
        if layer is not None:
            self.on_layer(*layer)
            return
        name = event_name(line)
        if name in ("monitoradded", "monitorremoved"):
            self.on_monitor_event(name == "monitoradded", line.partition(">>")[2].strip())
            return
        if name not in WINDOW_EVENTS:
            return
        self.learn_window(line)
        if self.watch is not None:
            self.window_came = self.window_came or name == LA.OPEN_WINDOW_EVENT
            if self.watch.feed(line, self.clock()) == LA.WATCH_SEEN:
                self.end_watch()
                self.sheets.end_card()
                self.finish_hide()
        self.burst = (self.burst + [line])[-MAX_BURST:]
        if "settle" not in self.timers:
            self.timers.set("settle", SETTLE_MS, self.on_windows_settled)

    def on_windows_settled(self):
        """A burst of window events is over: does the menu come, go or stay?"""
        burst, self.burst = self.burst, []
        if self.state == SHOWN and self.unfit():
            self.give_up()                   # the mode changed under a plain window
            return
        if self.state == SHOWN:
            self.look_at_windows()
        mode = self.mode()
        if mode != M.START_MENU:
            self.arm_exit()
            return
        # When its time is up, a window that comes is its own even if it does not say so.
        now = WindowState(mode, self.state == SHOWN, self.windows(), self.waiting() and not self.late)
        self.can_hide = may_hide(mode, now.windows)
        for line in burst:
            what = on_window_event(line, now)
            if what == "hide":
                self.finish_hide()
                return
            if what == "show":
                self.show()
                return
        self.paint_hint()

    # ------------------------------------------------------------ the socket

    def handle(self, request, reply):
        word = request.word
        if word == M.REQUEST_PING:
            reply(M.REPLY_PONG)
        elif word == M.REQUEST_STATS:
            reply(P.stats_line(self.stats()))
        elif word == M.REQUEST_SHOW and request.args:
            # Only home.py asks this, to make the menu the home; the mode may be written later.
            if self.tk.LS is None:
                reply(M.REPLY_FAILED)
                if self.unfit():
                    self.give_up()
                return
            # first: a menu that is just leaving finishes that and answers its waiters
            if not self.show():
                reply(M.REPLY_FAILED)
            elif self.drawn:
                reply(M.REPLY_DRAWN)
            else:
                self.wait_drawn.append(reply)
        elif word in (M.REQUEST_SHOW, M.REQUEST_SEARCH, M.REQUEST_LINK):
            if self.show(reply) and word != M.REQUEST_SHOW and not self.nav.carrying:
                if word == M.REQUEST_SEARCH:
                    self.open_search("")
                else:
                    self.sheets.open_link()
                self.sync_hint()
        elif word == M.REQUEST_TOGGLE:
            self.toggle(reply)
        elif word == M.REQUEST_HIDE:
            self.ask_hide(reply)
        elif word == M.REQUEST_LEAVE:
            if self.state == HIDDEN:
                reply(M.REPLY_DONE)
                return
            self.wait_left.append(reply)
            if self.state == SHOWN:
                self.settle()
        elif word == M.REQUEST_RELOAD:
            reply(M.REPLY_OK)
            self.on_tile_file()
        elif word == M.REQUEST_FAILED:
            reply(M.REPLY_OK)
            self.on_failed(*request.args)
        else:
            reply(M.REPLY_NO)

    def stats(self):
        parts = [{"frames_total": self.frames, "timers": len(self.timers),
                  "watches": (len(self.monitors) + len(self.library_monitors) + (self.events is not None)
                              + (self.server.watches if self.server is not None else 0))}]
        for part in (self.stage, self.sheets, self.status, self.reader):
            parts.append(part.stats())
        return merge_stats("shown" if self.state != HIDDEN else "hidden", P.rss_kb(), parts)

    # ------------------------------------------------------------ the process

    def run(self, sock, inbox, covered=False):
        """Take the socket over from the thread, do what was asked meanwhile, and stay. `covered`: see
        shows_at_start()."""
        GLib = self.tk.GLib
        self.loop = GLib.MainLoop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self.on_signal)
        self.connect_events()
        requests, waiting = inbox.stop()
        self.server = P.Server(GLib, sock, self.handle, waiting)
        for request in requests:
            if self.closed:                  # a `show wait` failed: home.py heard it, and nothing may show any more
                break
            self.handle(request, lambda text, word=request.word: tell_late(word, text))
        if self.state == HIDDEN and not self.closed:
            if shows_at_start(self.mode(), self.windows(), covered and not inbox.hidden):
                self.show()
            else:
                self.live("hide")
                self.reader.guard()
                self.arm_idle()
                self.look_at_library()
        if not self.closed:
            self.loop.run()
        return self.code

    def on_signal(self, *_):
        self.quit(0)
        return self.tk.GLib.SOURCE_REMOVE

    def quit(self, code):
        """Off the screen first, then everything else; safe to call twice. systemd hears of it before the socket
        goes, so a `systemctl start` that comes now waits for the end and starts a new copy."""
        if self.closed:
            return
        self.closed = True
        self.code = code
        P.sd_notify("STOPPING=1", self.environ)
        self.state = HIDDEN
        self.showing += 1
        self.win.set_visible(False)
        display = self.tk.Gdk.Display.get_default()
        if display is not None:
            display.flush()
        if code == 0:
            note_return(self.environ, False)
            note_opening(self.environ, False)
        elif self.parts.home.read_live(self.environ).covering:       # it fails on the screen: the next start is owed
            note_return(self.environ, True)
        self.live("stop")
        P.remove_socket(self.environ)
        if self.server is not None:
            self.server.stop()
        self.awake.release()
        self.awake.flush()
        self.timers.cancel_all()
        for m in self.monitors + self.library_monitors:
            m.cancel()
        self.monitors, self.library_monitors = [], []
        if self.events_off is not None:
            self.events_off.cancel()
        self.events = None
        for stop in (self.sheets.close, self.stage.stop, self.status.stop, self.reader.close):
            try:
                stop()
            except Exception:                # it is ending: the rest must still be let go
                traceback.print_exc()
        self.disconnect_surface()
        self.worker.stop(0.2)
        self.status_worker.stop(0.2)
        if self.loop is not None and self.loop.is_running():
            self.loop.quit()


def tell_late(word, text):
    """The answer to a request from the loading time. Its command has had its "ok" long ago, so a menu that could not
    be shown after all is told in a notice, as the command would (proto._ask_started)."""
    if text == M.REPLY_FAILED and word != M.REQUEST_SEARCH:
        P.notice(M.TEXT_MENU_NOTICE)
    return True


def main(environ=None):
    """`yutu-terrace daemon`. 0 at a clean end (and when another copy runs already), 1 when it cannot work."""
    env = os.environ if environ is None else environ
    from moonmirror import home
    began = time.monotonic()

    def step(what):
        sys.stderr.write("%s: start-up: %s after %.3f s\n" % (M.PROGRAM, what, time.monotonic() - began))

    def note(event):
        menu, covering = live_after(event, None, "off")
        try:
            home.update_live(env, menu=menu, covering=covering)
        except OSError:
            pass

    try:
        sock = P.bind_server(env)
    except OSError as e:
        sys.stderr.write("%s: cannot listen: %s\n" % (M.PROGRAM, e))
        return 1
    if sock is None:
        sys.stderr.write("%s: already running\n" % M.PROGRAM)
        P.sd_notify("READY=1", env)
        return 0

    def stopped(*_):                         # a stop while the toolkit loads
        note("stop")
        note_return(env, False)
        P.remove_socket(env)
        os._exit(0)

    signal.signal(signal.SIGTERM, stopped)
    signal.signal(signal.SIGINT, stopped)
    covered = home.read_live(env).covering or owes_return(env)       # true only after a crash
    if was_opening(env):
        covered = False                      # what it had started takes the front; an empty screen still shows the menu
        note_return(env, False)
        note_opening(env, False)
    if covered:
        note_return(env, True)               # before "start" clears `covering`: this start may crash as well
    note("start")
    P.sd_notify("READY=1", env)
    inbox = P.EarlyInbox(sock).start()
    app = None
    try:
        load_layer_shell()
        old = portals_off(env)
        try:
            tk = load_toolkit()
            step("toolkit loaded")
            if not tk.Gtk.init_check():
                sys.stderr.write("%s: no display\n" % M.PROGRAM)
                return 1
        finally:
            portals_back(env, old)
        if tk.LS is not None and not tk.LS.is_supported():
            tk.LS = None
        app = App(tk, load_parts(), env)
        step("window built")
        return app.run(sock, inbox, covered)
    finally:
        requests, waiting = inbox.stop()     # empty when the App took them over
        if not waiting:                      # else home.py asked: it sees the end and says so itself
            for request in requests:
                tell_late(request.word, M.REPLY_FAILED)
        if app is None or not app.closed:
            note("stop")
            P.remove_socket(env)
