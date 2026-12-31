"""Shared records, constants, words and small checks for the game menu (CONTRACT.md is the rule book).

Pure: standard library only, no file access, no GTK, nothing runs at import time but definitions. Every other
module of the menu imports its shared names from here, so two modules never spell one thing two ways.
Section numbers are those of docs/HOME-AND-DESKTOP-DESIGN.md.
"""

import hashlib
import os
import re
import typing

# ---------------------------------------------------------------- the program and its command words (10.1)

PROGRAM = "yutu-terrace"
NAMESPACE = "yutu-terrace"                   # the surface's layer namespace and the compositor rule's name
SERVICE = "yutu-terrace.service"
SOCKET_NAME = "yutu-terrace.sock"            # in $XDG_RUNTIME_DIR, like the dock's socket
BACK_MARK_NAME = "yutu-terrace.back"
OPENING_MARK_NAME = "yutu-terrace.opening"

COMMAND_DAEMON = "daemon"
COMMAND_SHOW = "show"
COMMAND_HIDE = "hide"
COMMAND_TOGGLE = "toggle"
COMMAND_SEARCH = "search"
COMMAND_LINK = "link"                        # link KIND:REF
COMMAND_RUN = "run"                          # run TILE_ID
COMMAND_LEAVE = "leave"
COMMAND_STATS = "stats"
COMMANDS = (COMMAND_DAEMON, COMMAND_SHOW, COMMAND_HIDE, COMMAND_TOGGLE, COMMAND_SEARCH, COMMAND_LINK, COMMAND_RUN,
            COMMAND_LEAVE, COMMAND_STATS)
NO_GTK_COMMANDS = frozenset((COMMAND_RUN, COMMAND_LINK, COMMAND_STATS))

# One request line in, one reply line out, over the socket (proto.py speaks it; CONTRACT.md "Socket").
REQUEST_SHOW = "show"
REQUEST_HIDE = "hide"
REQUEST_TOGGLE = "toggle"
REQUEST_SEARCH = "search"
REQUEST_LEAVE = "leave"
REQUEST_RELOAD = "reload"
REQUEST_STATS = "stats"
REQUEST_PING = "ping"
REQUEST_FAILED = "failed"                    # failed TILE_ID REASON
REQUEST_LINK = "link"                        # open the Link sheet (`yutu-terrace link` with nothing after it)
WAIT_WORD = "wait"                           # "show wait": reply only once the first frame is drawn
REPLY_OK = "ok"
REPLY_DRAWN = "drawn"
REPLY_DONE = "done"
REPLY_PONG = "pong"
REPLY_NO = "no"                              # refused: a rule says no; nothing is wrong
REPLY_FAILED = "failed"                      # it was tried and could not be done
MAX_REQUEST_BYTES = 512
STATS_KEYS = ("state", "frames_total", "frames_since_settle", "frame_ms_p95", "covers", "timers", "watches",
              "pad_files", "rss_kb")

# ---------------------------------------------------------------- where games come from (5.3)

SOURCE_CLIENT = "client"                     # the store client
SOURCE_LAUNCHER = "launcher"                 # the multi-store launcher; needs a runner
SOURCE_MENU = "menu"                         # menu entries whose Categories hold Game
SOURCES = (SOURCE_CLIENT, SOURCE_LAUNCHER, SOURCE_MENU)
RUNNERS = ("a", "b", "c", "side")            # the launcher's runners; only stores.py knows what they stand for

# ---------------------------------------------------------------- tiles (5.1, 5.5)

KIND_GAME = "game"
KIND_APP = "app"
KIND_PLACE = "place"
KIND_ACTION = "action"
KIND_WEB = "web"
KIND_COMMAND = "command"
KINDS = (KIND_GAME, KIND_APP, KIND_PLACE, KIND_ACTION, KIND_WEB, KIND_COMMAND)
OPENABLE_KINDS = frozenset((KIND_GAME, KIND_APP, KIND_PLACE, KIND_ACTION))     # stage 1; others show "Change link"
LINKABLE_KINDS = frozenset((KIND_GAME, KIND_APP, KIND_PLACE, KIND_ACTION))     # what `link KIND:REF` takes now

ROW_PLAY = "play"
ROW_APPS = "apps"
SHAPE_TALL = "tall"                          # 2:3
SHAPE_WIDE = "wide"                          # 16:10
SHAPES = (SHAPE_TALL, SHAPE_WIDE)
STARTER_ROWS = ((ROW_PLAY, "Play", SHAPE_TALL), (ROW_APPS, "Apps", SHAPE_WIDE))

PICTURE_AUTO = ""                            # the lookup order of 5.4
PICTURE_DRAWN = "drawn"                      # always the drawn cover
# any other picture value is the full path of a file the owner chose

TILE_FILE_VERSION = 1

# ---------------------------------------------------------------- limits (5.4, 5.5, 6.1, 6.6)

MAX_ROWS = 8
MAX_TILES_PER_ROW = 200
MAX_TITLE = 80
MAX_UNLINKED = 2000
MAX_PATH = 1024
MAX_WEB = 2048
MAX_ARGV = 64
MAX_ARG = 4096
MAX_HINT = 2048
MAX_TILE_FILE_BYTES = 4 * 1024 * 1024
MAX_SMALL_FILE_BYTES = 1024 * 1024           # one manifest, one menu entry, one state file, user-dirs.dirs
MAX_LIST_FILE_BYTES = 32 * 1024 * 1024       # the launcher's lists and title caches; the library cache
FIRST_RUN_GAMES = 12
MAX_LIBRARY_GAMES = 2000
LIBRARY_BUDGET_MS = 50                       # for 500 games
REREAD_MIN_S = 10.0                          # at most one library re-read per 10 s while shown
MAX_COVERS = 48
MAX_COVER_BYTES = 20 * 1024 * 1024
MAX_COVER_SIDE = 4096
MAX_PEAK_CARDS = 512
MAX_BACKDROPS = 8
TILE_POOL = 24

# ---------------------------------------------------------------- time (3.3, 3.6, 4.2, 6.4, 6.5)

MOVE_MS = 240
SEAM_MS = 120
SHEET_IN_MS = 240
SHEET_OUT_MS = 160
SHOW_MS_MAX = 300
HOVER_MS = 120
REPEAT_DELAY_MS = 380
REPEAT_START_MS = 110
REPEAT_MIN_MS = 50
REPEAT_STEP_MS = 15                          # DECIDED: 110, 95, 80, 65, 50, 50 ... (the design says "speeding up")
UNDO_S = 5.0
START_GAME_S = 45.0
START_APP_S = 8.0
RUN_WAIT_S = 8.0                             # `run` waits this long for an early failure, then leaves
FLAT_FRAME_MS = 12.0
EXIT_IDLE_S = 300.0
HOME_HOLD_MS = 1000

# ---------------------------------------------------------------- drawing rules shared by several modules

U_BASE = 1080                                # one u is height / 1080
MIN_TEXT_PX = 14
MAX_TURN_DEG = 12.0
MAX_TILT_DEG = 6.0
POINTER_LIFT = 1.06
NUDGE_U = 4                                  # the bump at the top and bottom row (4.2)
DEPTH_FLAT = "flat"
DEPTH_GENTLE = "gentle"
DEPTH_DEEP = "deep"
DEPTHS = (DEPTH_FLAT, DEPTH_GENTLE, DEPTH_DEEP)
MATERIAL_AUTO = "auto"
MATERIAL_PORCELAIN = "porcelain"
MATERIAL_LACQUER = "lacquer"
MATERIAL_PAPER = "paper"
MATERIAL_NEON = "neon"
MATERIALS = (MATERIAL_AUTO, MATERIAL_PORCELAIN, MATERIAL_LACQUER, MATERIAL_PAPER, MATERIAL_NEON)
MATERIAL_FOR_LOOK = {
    "Yuehua": MATERIAL_PORCELAIN,   # the default look: white, soft light-blue glow (31 Dec 2026)
    "Full Moon": MATERIAL_PORCELAIN, "Jade Night": MATERIAL_PORCELAIN, "Jinli": MATERIAL_PORCELAIN,
    "Qingci": MATERIAL_PORCELAIN, "Featherweight": MATERIAL_PORCELAIN,
    "Qiqi": MATERIAL_LACQUER, "Ember Tea": MATERIAL_LACQUER, "Panlong": MATERIAL_LACQUER, "Shishi": MATERIAL_LACQUER,
    "Shanshui": MATERIAL_PAPER, "Ink Wash": MATERIAL_PAPER, "Meihua": MATERIAL_PAPER,
    "Neon Karst": MATERIAL_NEON, "Yeyu": MATERIAL_NEON, "Liuguang": MATERIAL_NEON,
    "Chihe": MATERIAL_NEON,         # the red-core look: neon plates in the game menu (28 Dec 2026)
}
COLOR_ROLES = ("canvas", "raised", "overlay", "text", "muted", "primary", "primary_strong", "secondary",
               "highlight", "danger")
DEFAULT_COLORS = {"canvas": "#F3F8FD", "raised": "#E4E9EE", "overlay": "#DBDFE4", "text": "#16283C",
                  "muted": "#4C6178", "primary": "#3A8AC7", "primary_strong": "#DCEBFA", "secondary": "#2B6FAB",
                  "highlight": "#39739F", "danger": "#B23A33"}

# ---------------------------------------------------------------- the look keys of the "Game menu" page (8.4)

START_MENU = "menu"
START_DESKTOP = "desktop"
START_LAST = "last"
PAD_HOME_HOLD = "hold"
PAD_HOME_GAME = "game"
BACKDROP_WALLPAPER = "wallpaper"
BACKDROP_PLAIN = "plain"
# key -> (default, allowed values or None for a switch). Moon Mirror's look.py owns the real table; these match it.
HOME_KEYS = {
    "home.start_in": (START_DESKTOP, (START_MENU, START_DESKTOP, START_LAST)),
    "home.menu_hides_bar": (True, None),
    "home.menu_hides_dock": (True, None),
    "home.auto_add_games": (True, None),
    "home.pad_home": (PAD_HOME_HOLD, (PAD_HOME_HOLD, PAD_HOME_GAME)),
    "home.backdrop": (BACKDROP_WALLPAPER, (BACKDROP_WALLPAPER, BACKDROP_PLAIN)),
    "home.material": (MATERIAL_AUTO, MATERIALS),
    "home.depth": (DEPTH_DEEP, DEPTHS),
    "home.tilt": (True, None),
    "home.drift": (False, None),
}

# ---------------------------------------------------------------- built-in actions and places (3.3, 5.6)

ACTION_DESKTOP = "desktop"
ACTION_APPEARANCE = "appearance"
ACTION_STORES = "game-stores"
ACTION_AI = "ai-workspace"
ACTION_QUICK = "quick-settings"
ACTION_GAME_MODE = "game-mode"
ACTION_TALK = "talk"
ACTION_NAMES = (ACTION_DESKTOP, ACTION_APPEARANCE, ACTION_STORES, ACTION_AI, ACTION_QUICK, ACTION_GAME_MODE,
                ACTION_TALK)
# Askaroo cannot understand speech yet, so "talk" is offered nowhere. The name stays known: a tile saved earlier still
# loads, and says so when it is opened.
RETIRED_ACTIONS = frozenset((ACTION_TALK,))
# The actions that an app entry opens too: one thing, listed once (as the app) and never on two tiles.
ACTION_APPS = {ACTION_APPEARANCE: "org.yutu.MoonMirror", ACTION_STORES: "org.yutu.GameStores",
               ACTION_AI: "org.yutu.AiCode"}
POWER_SLEEP = "sleep"
POWER_RESTART = "restart"
POWER_SHUTDOWN = "shutdown"
POWER_ACTIONS = (POWER_SLEEP, POWER_RESTART, POWER_SHUTDOWN)

# `yutu-terrace run TARGET`: TARGET is a tile id, or "@" + an action or power name for the menu's own items, so
# the menu never starts a program itself (5.6). DECIDED in CONTRACT.md.
RUN_ACTION_PREFIX = "@"
# `yutu-terrace run KIND:REF` opens something found by search that has no tile yet; proto.py handles these. A folder
# goes by its word ("place:downloads"), never by its path: a path may hold signs a request must not carry.
RUN_SPEC_KINDS = frozenset((KIND_GAME, KIND_APP))

PLACE_HOME = "home"
PLACE_KEYS = (PLACE_HOME, "documents", "downloads", "pictures", "music", "videos")

# The starter Apps row (3.1): (role, fixed menu id, or "" to take the first shown entry with this category).
STARTER_APPS = (("files", "", "FileManager"), ("browser", "org.yutu.WebBrowser", ""),
                ("terminal", "kitty", ""), ("askaroo", "org.yutu.Askaroo", ""),
                ("stores", "org.yutu.GameStores", ""), ("appearance", "org.yutu.MoonMirror", ""))
STARTER_ACTIONS = (ACTION_AI, ACTION_DESKTOP)

# ---------------------------------------------------------------- words the owner sees (2, 3, 4.3, 9.5)

TEXT_GAME_MENU = "Game menu"
TEXT_APPEARANCE = "Appearance"
TEXT_GAME_STORES = "Game stores"
TEXT_LINK_TILE_NAME = "Link"                                # the "+" tile's name for screen readers
# the menu (3.5)
TEXT_LINK_A_TILE = "Link a tile"
TEXT_SEARCH = "Search"
TEXT_GO_TO_DESKTOP = "Go to desktop"
TEXT_QUICK_SETTINGS = "Quick settings"
TEXT_SLEEP = "Sleep"
TEXT_RESTART = "Restart"
TEXT_SHUT_DOWN = "Shut down"
MENU_ITEMS = (TEXT_LINK_A_TILE, TEXT_SEARCH, TEXT_GO_TO_DESKTOP, TEXT_APPEARANCE, TEXT_QUICK_SETTINGS, TEXT_SLEEP,
              TEXT_RESTART, TEXT_SHUT_DOWN)
TEXT_CONFIRM = {POWER_SLEEP: "Sleep now?", POWER_RESTART: "Restart now?", POWER_SHUTDOWN: "Shut down now?"}
TEXT_CANCEL = "Cancel"
# the tile menu (3.4)
TEXT_OPEN = "Open"
TEXT_MOVE = "Move"
TEXT_CHANGE_PICTURE = "Change picture"
TEXT_CHANGE_LINK = "Change link"
TEXT_RENAME = "Rename"
TEXT_UNLINK = "Unlink"
TILE_MENU_ITEMS = (TEXT_OPEN, TEXT_MOVE, TEXT_CHANGE_PICTURE, TEXT_CHANGE_LINK, TEXT_RENAME, TEXT_UNLINK)
TEXT_AUTOMATIC = "Automatic"
TEXT_CHOOSE_FILE = "Choose a file"
TEXT_DRAWN_COVER = "Drawn cover"
PICTURE_ITEMS = (TEXT_AUTOMATIC, TEXT_CHOOSE_FILE, TEXT_DRAWN_COVER)
TEXT_RENAME_NEEDS_KEYS = "Rename needs a keyboard."
# the Link sheet (3.3)
TAB_GAMES = "Games"
TAB_APPS = "Apps"
TAB_PLACES = "Places"
TAB_ACTIONS = "Actions"
LINK_TABS = (TAB_GAMES, TAB_APPS, TAB_PLACES, TAB_ACTIONS)
ACTION_TITLES = {ACTION_DESKTOP: "Desktop", ACTION_APPEARANCE: "Appearance", ACTION_STORES: "Game stores",
                 ACTION_AI: "AI Code", ACTION_QUICK: "Quick settings", ACTION_GAME_MODE: "Game mode",
                 ACTION_TALK: "Talk to Askaroo"}
PLACE_TITLES = {PLACE_HOME: "Home", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures",
                "music": "Music", "videos": "Videos"}
KIND_WORDS = {KIND_GAME: "Game", KIND_APP: "App", KIND_PLACE: "Folder", KIND_ACTION: "Action",
              KIND_WEB: "Web page", KIND_COMMAND: "Command"}
# where a game is from: shown only for games whose title another game has too (same_titles, game_words)
GAME_WORDS = {SOURCE_CLIENT: "Game, from the game store app", SOURCE_LAUNCHER: "Game, from the game launcher",
              SOURCE_MENU: "Game, installed as an app"}
GAME_WORDS_SIDE = "Game, added to the launcher"             # the launcher's own list of games added by hand
# toasts and cards (3.3, 3.4, 3.6)
TEXT_LINKED = "Linked."
TEXT_UNLINKED = "Unlinked."
TEXT_UNDO = "Undo"
TEXT_UNDO_IN_MENU = "Undo is in the menu."      # after "Linked." and "Unlinked." for a pad and the keyboard
TEXT_FIRST_ALL = "Your games are here. Link more with the + tile."
TEXT_FIRST_SOME = "Your %d latest games are here. Find the rest in Search, or link them with the + tile."
TEXT_FIRST_ONE = "Your latest game is here. Find the rest in Search, or link them with the + tile."
TEXT_MORE_GAMES = "%d more new games are in Search."
TEXT_ONE_MORE_GAME = "1 more new game is in Search."
# an empty Play row: no store yet, a store but no game, games but none of them linked
TEXT_NO_STORES = "No games found yet. Set up Game stores."
TEXT_NO_GAMES = "Install a game in your store; it shows up here."
TEXT_NONE_LINKED = "Press the + tile to add your games."
TEXT_STARTING = "Starting %s"
TEXT_STILL_STARTING = "Still starting %s"
TEXT_KEEP_WAITING = "Keep waiting"
TEXT_COULD_NOT_START = "%s could not start."
TEXT_TRY_AGAIN = "Try again"
TEXT_CLOSE = "Close"
TEXT_ALREADY = "Already in your game menu"
TEXT_AUTO_NAME = "Leave empty for the usual name"
# what a tile that cannot open says of itself (3.6), and its name when even that is not known
TEXT_GONE_STORE = "Not found now. Is its drive plugged in?"
TEXT_GONE = "No longer on this computer"
TEXT_NOT_READ = "This link cannot be opened"
TEXT_UNNAMED_GAME = "Unnamed game"            # a store keeps it without any name
TEXT_UNKNOWN_GAME = "Unknown game"
TEXT_UNKNOWN_APP = "Unknown app"
TEXT_UNKNOWN_LINK = "Unknown link"
TEXT_NO_RESULTS = "Nothing found."
TEXT_ADD_TO_MENU = "Add to game menu"
TEXT_NO_PAD = "Controllers are not available. Use the keyboard and mouse."
TEXT_MENU_NOTICE = "The game menu could not start."      # the desktop notice after a key or button that did nothing
# the info line (3.1)
TEXT_LAST_PLAYED = "Last played %s"
TEXT_NOT_PLAYED = "Not played yet"             # only where the store itself says so
TEXT_RUNNING = "Running"
TEXT_NEW = "New"
TEXT_GAME_MODE_ON = "Game mode is on"
TEXT_GAME_MODE_OFF = "Game mode is off"
TEXT_TODAY = "today"
TEXT_YESTERDAY = "yesterday"
TEXT_DAYS_AGO = "%d days ago"
TEXT_WEEKS_AGO = "%d weeks ago"
TEXT_MONTHS_AGO = "%d months ago"
TEXT_OVER_A_YEAR = "over a year ago"
# the hint line (4.3): pad words, then keyboard words
HINT_OPEN = "Open"
HINT_BACK = "Back"
HINT_OPTIONS = "Options"
HINT_SEARCH = "Search"
HINT_MENU = "Menu"
HINT_QUICK = "Quick settings"
HINT_LINK = "Link"                            # the Link sheet: South links, and left and right change the tab
HINT_TABS = "Left and right: next tab"
KEY_HINTS = (("Enter", "Open"), ("Esc", "Back"), ("Space", "Options"), ("", "Type to search"))

# ---------------------------------------------------------------- paths (computed from the environment only)

def _env(environ):
    return os.environ if environ is None else environ


def _xdg(env, name, *fallback):
    value = env.get(name) or ""
    if os.path.isabs(value):                 # the base-directory spec: relative values are ignored
        return value
    return os.path.join(env.get("HOME") or "/", *fallback)


def config_home(environ=None):
    return _xdg(_env(environ), "XDG_CONFIG_HOME", ".config")


def cache_home(environ=None):
    return _xdg(_env(environ), "XDG_CACHE_HOME", ".cache")


def data_home(environ=None):
    return _xdg(_env(environ), "XDG_DATA_HOME", ".local", "share")


def runtime_dir(environ=None):
    """$XDG_RUNTIME_DIR, or None when it is not set (then the socket and the live state are not available)."""
    value = _env(environ).get("XDG_RUNTIME_DIR") or ""
    return value if os.path.isabs(value) else None


def tile_file_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "terrace.json")


def tile_lock_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "terrace.lock")


def cache_dir(environ=None):
    return os.path.join(cache_home(environ), "yutu", "terrace")


def library_cache_path(environ=None):
    return os.path.join(cache_dir(environ), "library.json")


def peaks_dir(environ=None):
    return os.path.join(cache_dir(environ), "peaks")


def backdrop_dir(environ=None):
    return os.path.join(cache_dir(environ), "backdrop")


def desk_frames_dir(environ=None):
    """Where moonmirror-desk leaves one still frame of a moving wallpaper for the menu's backdrop."""
    return os.path.join(cache_home(environ), "yutu", "desk-frame")


def desk_frame_path(wallpaper, environ=None):
    """The still frame of a look's "wallpaper" group: <16 hex of sha256(kind + newline + source)>.png, or None for a
    wallpaper that does not move (its own file is the backdrop) or has no source. Moon Mirror's desk.py computes
    the same path (CONTRACT.md 9.6); both are tested against the same examples."""
    if not isinstance(wallpaper, dict):
        return None
    kind = wallpaper.get("kind")
    if kind == "shader":
        source = wallpaper.get("shader_file") or wallpaper.get("shader")
    elif kind in ("video", "gif"):
        source = wallpaper.get("file")
    else:
        return None
    if not isinstance(source, str) or not source:
        return None
    digest = hashlib.sha256((kind + "\n" + source).encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return os.path.join(desk_frames_dir(environ), digest + ".png")


def look_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look.json")


def look_colors_path(environ=None):
    return os.path.join(config_home(environ), "yutu", "look-colors.json")


def user_dirs_path(environ=None):
    return os.path.join(config_home(environ), "user-dirs.dirs")


def socket_path(environ=None):
    run = runtime_dir(environ)
    return os.path.join(run, SOCKET_NAME) if run else None


def back_mark_path(environ=None):
    """An empty file that is there while a menu that crashed on the screen still has to come back (app.py only)."""
    run = runtime_dir(environ)
    return os.path.join(run, BACK_MARK_NAME) if run else None


def opening_mark_path(environ=None):
    """An empty file that is there while the menu waits for the window of what it has started (app.py only)."""
    run = runtime_dir(environ)
    return os.path.join(run, OPENING_MARK_NAME) if run else None


def game_state_path(environ=None):
    """Moon Mirror's game.json (read only here); the same place moonmirror/game.py uses."""
    run = runtime_dir(environ) or "/tmp/moonmirror-%d" % os.getuid()
    return os.path.join(run, "moonmirror", "game.json")


# ---------------------------------------------------------------- records

class Tile(typing.NamedTuple):
    """One tile. `ref` is the game id, menu id, folder path, action name or web address; a command keeps its
    program and arguments in `argv` and has ref "". `raw` is set only for a tile that could not be understood:
    it holds the stored object, which is written back unchanged and shown as a broken link."""
    id: str
    kind: str
    source: str = ""
    runner: str = ""
    ref: str = ""
    argv: typing.Tuple[str, ...] = ()
    title: str = ""
    picture: str = PICTURE_AUTO
    added: int = 0
    opened: int = 0
    new: bool = False
    raw: typing.Optional[dict] = None
    name: str = ""                           # what the computer called it last, for when it is gone; `title` is the
                                             # owner's own name


class Row(typing.NamedTuple):
    id: str
    title: str
    shape: str
    tiles: typing.Tuple[str, ...] = ()       # tile ids in order; the Link tile is never stored


class Doc(typing.NamedTuple):
    """The tile file in memory. Never changed in place: every edit returns a new Doc."""
    rows: typing.Tuple[Row, ...]
    tiles: typing.Dict[str, Tile]
    unlinked: typing.Tuple[str, ...] = ()    # game keys the owner unlinked, oldest first
    first_run_done: bool = False
    version: int = TILE_FILE_VERSION


class LinkSpec(typing.NamedTuple):
    kind: str
    source: str = ""
    runner: str = ""
    ref: str = ""
    argv: typing.Tuple[str, ...] = ()


class Game(typing.NamedTuple):
    """A game found on the computer. `hint` is opaque data that only stores.py fills and reads (never shown)."""
    key: str
    source: str
    runner: str
    ref: str
    title: str
    last_played: int = 0                     # seconds since the epoch, 0 = unknown
    icon: str = ""                           # a menu entry's Icon value
    window: str = ""                         # a menu entry's StartupWMClass
    hint: str = ""
    never: bool = False                      # the store itself says that it was never played


class Scan(typing.NamedTuple):
    games: typing.Tuple[Game, ...]
    new: typing.Tuple[Game, ...]             # found now, not in the previous cache
    baseline: bool                           # True when there was no usable cache: nothing counts as new


class Action(typing.NamedTuple):
    name: str
    title: str
    argv: typing.Tuple[str, ...]


class LaunchPlan(typing.NamedTuple):
    """What opening one tile does. argv () with a problem means the tile is a broken link."""
    tile_id: str
    title: str
    argv: typing.Tuple[str, ...] = ()
    timeout_s: float = START_APP_S
    expect: typing.Tuple[str, ...] = ()      # lower-case window classes; a trailing "*" is a prefix; () = any
    card: bool = True                        # show the "Starting" card
    problem: str = ""


class Cover(typing.NamedTuple):
    kind: str                                # one of COVER_KINDS
    path: str


COVER_CHOSEN = "chosen"
COVER_OWNER_ART = "owner-art"
COVER_STORE_CACHE = "store-cache"
COVER_LAUNCHER_CACHE = "launcher-cache"
COVER_ICON = "icon"
COVER_DRAWN = "drawn"
COVER_KINDS = (COVER_CHOSEN, COVER_OWNER_ART, COVER_STORE_CACHE, COVER_LAUNCHER_CACHE, COVER_ICON, COVER_DRAWN)


class Rect(typing.NamedTuple):
    x: int
    y: int
    w: int
    h: int


class RowMetrics(typing.NamedTuple):
    shape: str
    tile_w: int
    tile_h: int
    gap: int                                 # drawn gap between resting tiles
    rest_top: int
    rest_bottom: int
    lift_w: int
    lift_h: int
    lift_top: int
    terrace_y: int
    axis_y: int                              # the row's centre line, the perspective origin
    whole: int                               # whole tiles on screen (a "screenful" for Page Up and Down)
    half: int                                # places drawn each side of the axis, cut ones included
    name_px: int                             # name under an app tile


class Metrics(typing.NamedTuple):
    width: int
    height: int
    scale: float
    u: float
    axis_x: int
    margin: int
    camera: int                              # perspective distance in px (Deep and Gentle)
    status: Rect
    title: Rect
    title_px: int
    info: Rect
    info_px: int
    rows: typing.Tuple[RowMetrics, ...]      # (Play, Apps)
    free_band: Rect
    hint: Rect
    hint_px: int
    sheet_w: int
    sheet_row_h: int
    text: float = 1.0                        # how much larger the words are (layout.text_factor)


class Place(typing.NamedTuple):
    """Where one tile is drawn. x, y, w, h: its resting box in screen px before any transform; then, about the
    box's own centre: turn about the vertical axis (degrees, + for tiles left of the axis), z toward the viewer
    (px, negative = set back), rise (px up) and scale; camera 0 means no perspective (Flat)."""
    row: int
    offset: int
    x: int
    y: int
    w: int
    h: int
    turn: float
    z: float
    rise: float
    scale: float
    camera: int
    lifted: bool


class Tilt(typing.NamedTuple):
    rx: float                                # degrees about the horizontal axis
    ry: float                                # degrees about the vertical axis
    scale: float


class NavMove(typing.NamedTuple):
    kind: str                                # one of NAV_KINDS
    row: int
    old: int
    new: int
    wrapped: bool = False


NAV_MOVE = "move"
NAV_ROW = "row"
NAV_NUDGE = "nudge"
NAV_NONE = "none"
NAV_KINDS = (NAV_MOVE, NAV_ROW, NAV_NUDGE, NAV_NONE)

# ---------------------------------------------------------------- small checks

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}\Z")     # same rule as the dock's menu ids
GAME_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z")
TILE_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")                  # what a load accepts
NEW_TILE_ID = re.compile(r"^t[0-9a-f]{8}\Z")                     # what new_tile_id makes
ROW_ID = re.compile(r"^[a-z0-9-]{1,32}\Z")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}\Z")
_WEB = re.compile(r"^https?://[^/\s?#@]+(?:[/?#][^\s]*)?$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def valid_kind(kind):
    return kind in KINDS


def valid_app_id(text):
    return isinstance(text, str) and bool(SAFE_ID.match(text))


def valid_game_id(text):
    return isinstance(text, str) and bool(GAME_ID.match(text))


def valid_tile_id(text):
    return isinstance(text, str) and bool(TILE_ID.match(text))


def valid_row_id(text):
    return isinstance(text, str) and bool(ROW_ID.match(text))


def valid_action(name):
    return name in ACTION_NAMES


def valid_run_target(text):
    """A tile id, or "@" + an action name or a power name."""
    if isinstance(text, str) and text.startswith(RUN_ACTION_PREFIX):
        return text[1:] in ACTION_NAMES or text[1:] in POWER_ACTIONS
    return valid_tile_id(text)


def valid_run_spec(text):
    """"game:<game key>", "app:MENU_ID" or "place:WORD" (a word of PLACE_KEYS): what `run` takes for a search result
    that has no tile. These hold no space, quote or shell sign, so the text is safe inside one compositor request."""
    if run_place(text):
        return True
    spec = parse_link_spec(text)
    return spec is not None and spec.kind in RUN_SPEC_KINDS


def run_place(text):
    """The folder word of "place:WORD", or ""."""
    kind, _, word = text.partition(":") if isinstance(text, str) else ("", "", "")
    return word if kind == KIND_PLACE and word in PLACE_KEYS else ""


def spec_tile_id(text):
    """The stand-in tile id of a run spec, always the same for the same text: `run` names it in a `failed` request
    and the "Starting" card waits under it. It is never stored. Raises ValueError for anything `run` cannot take."""
    if not valid_run_spec(text):
        raise ValueError("not a run spec: %r" % (text,))
    return "t" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def valid_place(path):
    """A full, already normal path: starts with one "/", no "." or ".." parts, no control characters."""
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or len(path) > MAX_PATH:
        return False
    if _CONTROL.search(path):
        return False
    return os.path.normpath(path) == path


def valid_picture(value):
    return value in (PICTURE_AUTO, PICTURE_DRAWN) or valid_place(value)


def valid_web(url):
    return isinstance(url, str) and len(url) <= MAX_WEB and not _CONTROL.search(url) and bool(_WEB.match(url))


def valid_command(argv):
    """A program and its arguments as a list, never one shell line."""
    if not isinstance(argv, (list, tuple)) or not 1 <= len(argv) <= MAX_ARGV:
        return False
    for a in argv:
        if not isinstance(a, str) or not a or len(a) > MAX_ARG or "\x00" in a:
            return False
    return not argv[0].startswith("-")


def clean_title(text):
    """Control characters out, runs of spaces to one; "" for anything not text. A name over MAX_TITLE characters is
    cut and ends in an ellipsis, MAX_TITLE long at most, so cutting it again changes nothing."""
    if not isinstance(text, str):
        return ""
    text = " ".join(_CONTROL.sub(" ", text).split())
    return text if len(text) <= MAX_TITLE else text[:MAX_TITLE - 1].rstrip() + "\u2026"


def valid_ref(source, runner, ref):
    """The id rules of a game: menu ids for menu entries, game ids for the two stores."""
    if source == SOURCE_MENU:
        return runner == "" and valid_app_id(ref)
    if source == SOURCE_CLIENT:
        return runner == "" and valid_game_id(ref)
    if source == SOURCE_LAUNCHER:
        return runner in RUNNERS and valid_game_id(ref)
    return False


def game_key(source, runner, ref):
    """"client:ID", "launcher/RUNNER:ID" or "menu:MENU_ID". Raises ValueError for anything invalid."""
    if not valid_ref(source, runner, ref):
        raise ValueError("not a game: %r %r %r" % (source, runner, ref))
    return "%s%s:%s" % (source, "/" + runner if runner else "", ref)


def parse_game_key(key):
    """game_key() backwards: (source, runner, ref), or None."""
    if not isinstance(key, str) or ":" not in key or len(key) > 160:
        return None
    head, _, ref = key.partition(":")
    source, _, runner = head.partition("/")
    return (source, runner, ref) if valid_ref(source, runner, ref) else None


def parse_link_spec(text):
    """`yutu-terrace link KIND:REF` -> LinkSpec, or None. A game's REF is its game key ("game:client:123")."""
    if not isinstance(text, str) or ":" not in text or len(text) > MAX_PATH + 16:
        return None
    kind, _, ref = text.partition(":")
    if kind not in LINKABLE_KINDS:
        return None
    if kind == KIND_GAME:
        parts = parse_game_key(ref)
        return LinkSpec(kind, parts[0], parts[1], parts[2]) if parts else None
    ok = {KIND_APP: valid_app_id, KIND_PLACE: valid_place, KIND_ACTION: valid_action}[kind](ref)
    return LinkSpec(kind, "", "", ref) if ok else None


def link_spec(spec):
    """LinkSpec -> "KIND:REF" text (parse_link_spec backwards). Raises ValueError for a kind `link` cannot take."""
    if spec.kind not in LINKABLE_KINDS:
        raise ValueError("cannot be linked from the command line: %r" % (spec.kind,))
    if spec.kind == KIND_GAME:
        return "game:" + game_key(spec.source, spec.runner, spec.ref)
    return "%s:%s" % (spec.kind, spec.ref)


def same_thing(spec):
    """The spec under which one thing is counted once: an action that an app entry opens too stands for that app."""
    app_id = ACTION_APPS.get(spec.ref) if spec.kind == KIND_ACTION else None
    return LinkSpec(KIND_APP, ref=app_id) if app_id else spec


def same_titles(games):
    """The keys of the games ({key: Game}) that show the same title as another one."""
    by_title = {}
    for game in games.values():
        by_title.setdefault((clean_title(game.title) or game.ref).casefold(), []).append(game.key)
    return frozenset(key for keys in by_title.values() if len(keys) > 1 for key in keys)


def game_words(game, twins):
    """"Game"; for a game in `twins` (same_titles) also where it is from, so that two rows can be told apart."""
    if game is None or game.key not in twins:
        return KIND_WORDS[KIND_GAME]
    return GAME_WORDS_SIDE if game.runner == "side" else GAME_WORDS.get(game.source, KIND_WORDS[KIND_GAME])


def first_show_words(linked, found):
    """The first card: `linked` of the `found` games have a tile now."""
    if linked >= found:
        return TEXT_FIRST_ALL
    return TEXT_FIRST_ONE if linked == 1 else TEXT_FIRST_SOME % linked


def more_games_words(count):
    return TEXT_ONE_MORE_GAME if count == 1 else TEXT_MORE_GAMES % count


def spec_of(tile):
    return LinkSpec(tile.kind, tile.source, tile.runner, tile.ref, tuple(tile.argv))


def tile_problem(tile):
    """"" when the tile is understood and every field passes its check, else a short reason (for logs only)."""
    if tile.raw is not None:
        return "not understood"
    if not valid_tile_id(tile.id):
        return "bad tile id"
    if tile.kind == KIND_GAME:
        ok = valid_ref(tile.source, tile.runner, tile.ref)
    elif tile.kind == KIND_APP:
        ok = valid_app_id(tile.ref)
    elif tile.kind == KIND_PLACE:
        ok = valid_place(tile.ref)
    elif tile.kind == KIND_ACTION:
        ok = valid_action(tile.ref)
    elif tile.kind == KIND_WEB:
        ok = valid_web(tile.ref)
    elif tile.kind == KIND_COMMAND:
        ok = valid_command(tile.argv)
    else:
        return "unknown kind"
    if not ok:
        return "bad reference"
    if len(tile.title) > MAX_TITLE or not valid_picture(tile.picture):
        return "bad title or picture"
    return ""


def openable(tile):
    """True when stage 1 can open it; anything else shows "Change link"."""
    return tile.kind in OPENABLE_KINDS and tile_problem(tile) == ""


def row_for_kind(kind):
    return ROW_PLAY if kind == KIND_GAME else ROW_APPS


def new_tile_id(taken, randbytes=os.urandom):
    """"t" + 8 hex digits, not in `taken`. Raises RuntimeError after 64 clashes (never in practice)."""
    for _ in range(64):
        tid = "t" + randbytes(4).hex()
        if tid not in taken:
            return tid
    raise RuntimeError("no free tile id")


def clean_colors(data):
    """{role: "#RRGGBB"} for every COLOR_ROLES role: the value from `data` when it is a colour, else the default."""
    out = dict(DEFAULT_COLORS)
    if isinstance(data, dict):
        for role in COLOR_ROLES:
            v = data.get(role)
            if isinstance(v, str) and _HEX.match(v):
                out[role] = v.upper()
    return out


def material_for(look_name, setting):
    """The material to draw: the owner's choice, or for "auto" the look's own (porcelain for an unknown look)."""
    if setting in MATERIALS and setting != MATERIAL_AUTO:
        return setting
    return MATERIAL_FOR_LOOK.get(look_name, MATERIAL_PORCELAIN)


def home_setting(look, key):
    """A home.* value from a look dict (nested {"home": {...}} or flat {"home.x": ...}); the default when it is
    missing or not allowed."""
    default, allowed = HOME_KEYS[key]
    value = None
    if isinstance(look, dict):
        group = look.get("home")
        if isinstance(group, dict):
            value = group.get(key.split(".", 1)[1])
        if value is None:
            value = look.get(key)
    if allowed is None:
        return value if isinstance(value, bool) else default
    return value if value in allowed else default
