"""The sheets of the game menu (design 3.2 to 3.6 and 4.3): the menu, the tile menu, the Link sheet, search, the
"Starting" card, the toast with its Undo, and the hint line.

  rows, words, order     pure functions at the top (link_rows, search_results, menu_items, picture_rows ...)
  Flow                   what is open, what is selected and what a press does. Plain Python: no toolkit
  Sheets                 the widgets. It draws what the Flow says and hands mouse input back to it

The keyboard and the pad never reach a widget here: app.py turns both into the words of yutupad.keys and calls
`handle(action)`; typed characters come through `type_text(text)`. So no widget takes the focus.

Move is app.py's own (nav carries the tile); the tile menu only starts it. Nothing here writes a file, starts a program
or reads the tile file: every press ends in a call on `host` (CONTRACT.md 10.3). A row whose program or
folder is missing is not shown.

What runs: nothing while a sheet is open and still. A sheet slides once when it opens and once when it closes (the
toolkit's own frame callback, which ends with the slide); the toast has one 5 s timeout. `close()` ends both.
"""

import html
import os
import shutil
import typing

from yutupad import glyphs
from yutupad import keys as K
from quickmoon import icons as I

from . import actions as A
from . import covers
from . import layout
from . import library
from . import links
from . import model as M
from . import status
from . import theme

CONTEXT_HOME = glyphs.CONTEXT_HOME
CONTEXT_SHEET = glyphs.CONTEXT_SHEET
CONTEXT_SEARCH = glyphs.CONTEXT_SEARCH
CONTEXT_LINK = "link"                                # the Link sheet's own hints
SOURCE_PAD = "pad"
SOURCE_KEYS = "keys"
KEY_ESC = "Esc"                                      # as glyphs.KEY_HINTS writes it

ERASE = "\b"                                         # type_text() takes it for the Backspace key

# Words the design does not name (the rest come from model).
TEXT_MENU = "Menu"
TEXT_UP = "Up one folder"
TEXT_NO_PICTURES = "No pictures here."
TEXT_NOTHING_HERE = "Nothing to show."

MAX_PICTURE_ROWS = 500
MAX_FOLDER_ENTRIES = 5000                            # a folder is read no further than this
PICTURE_ENDINGS = (".png", ".jpg", ".jpeg")

# u sizes (1u = height / 1080)
SHEET_PAD_U = 16
SHEET_SIDE_U = 32
SHEET_HEAD_U = 44
SHEET_TABS_U = 48
SHEET_REASON_U = 40                                  # two small lines: why a tile cannot open
ROW_PICTURE_U = 40
ROW_ICON_U = 24
CARD_W_U = 560
GRID_COLS = 6
GRID_ROWS = 3
CELL_EDGE_U = 6                                      # theme.py pads a result by its plate's edge
CELL_GAP_U = 6
GRID_TOP_GAP_U = 64                                  # from the info line to the first row of results

# What choosing a row does.
DO_NOTHING = "nothing"
DO_BACK = "back"
DO_LINK = "link"
DO_TAB_LINK = "open-link"
DO_SEARCH = "search"
DO_RUN = "run"
DO_CONFIRM = "confirm"
DO_OPEN_TILE = "open-tile"
DO_OPEN_SPEC = "open-spec"
DO_MOVE = "move"
DO_PICTURE = "picture"
DO_SET_PICTURE = "set-picture"
DO_FILES = "files"
DO_RELINK = "relink"
DO_RENAME = "rename"
DO_SAVE_NAME = "save-name"
DO_UNLINK = "unlink"
DO_UNDO = "undo"


# ---------------------------------------------------------------- records

class LinkRow(typing.NamedTuple):
    """One row of the Link sheet. `spec` is a model.LinkSpec."""
    spec: M.LinkSpec
    title: str
    kind_word: str
    linked: bool


class Result(typing.NamedTuple):
    """One search result: a linked tile (`tile_id`), or something found on the computer (tile_id None)."""
    tile_id: typing.Optional[str]
    spec: M.LinkSpec
    title: str
    kind_word: str


class PictureRow(typing.NamedTuple):
    kind: str                                        # "up", "folder" or "picture"
    title: str
    path: str


class Item(typing.NamedTuple):
    """One row of an open sheet."""
    do: str
    title: str
    arg: typing.Any = None
    note: str = ""                                   # small words at the right
    linked: bool = False                             # shows the tick
    thumb: tuple = ()                                # see thumb_for_spec()


class Card(typing.NamedTuple):
    kind: str                                        # "note", "starting", "still" (it takes long) or "failed"
    text: str
    reason: str = ""
    buttons: typing.Tuple[str, ...] = ()
    at: int = 0
    tile_id: typing.Optional[str] = None             # the tile that "Change link" is about


class Toast(typing.NamedTuple):
    text: str
    undo: bool                                       # it can be undone: both menus start with Undo meanwhile
    button: bool = False                             # and the note shows the Undo button, for the mouse


class Grid(typing.NamedTuple):
    cols: int
    rows: int
    cell_w: int
    cell_h: int
    gap: int
    top: int


# ---------------------------------------------------------------- pure: small helpers

def _env(environ):
    return os.environ if environ is None else environ


def _which(environ):
    path = _env(environ).get("PATH")
    return lambda program: shutil.which(program, path=path)


def _dock():
    try:
        from yutudock import apps as dock_apps
    except ImportError:
        return None
    return dock_apps


def clamp(value, low, high):
    return max(low, min(high, value))


def scroll_top(index, top, fit, count):
    """The first row on screen so that `index` is among the `fit` rows shown, moving as little as possible."""
    fit = max(1, fit)
    top = clamp(top, 0, max(0, count - fit))
    if index < top:
        top = index
    elif index >= top + fit:
        top = index - fit + 1
    return max(0, top)


def bold(text):
    """Label markup for a name that comes from a file: nothing in it is read as markup."""
    return "<b>%s</b>" % html.escape(M.clean_title(text), quote=False)


def initial(title):
    """The first letter or digit of a title, for letter_jump."""
    for ch in title.casefold():
        if ch.isalnum():
            return ch
    return ""


def letter_jump(results, index, step):
    """The triggers (4.1): from `index` to the first result with the next first letter (`step` > 0), or to the first
    one with the last first letter before this one. Stays where it is at either end."""
    count = len(results)
    if not count:
        return 0
    index = clamp(index, 0, count - 1)
    first = [initial(r.title) for r in results]
    if step > 0:
        i = index
        while i < count and first[i] == first[index]:
            i += 1
        return i if i < count else index
    i = index
    while i > 0 and first[i - 1] == first[index]:
        i -= 1
    if i == 0:
        return 0
    i -= 1
    while i > 0 and first[i - 1] == first[i]:
        i -= 1
    return i


# ---------------------------------------------------------------- pure: what a tile or a link is called

def _game_of(kind, source, runner, ref, games):
    if kind != M.KIND_GAME:
        return None
    try:
        return games.get(M.game_key(source, runner, ref))
    except ValueError:
        return None


def tile_words(tile, games, apps):
    """The name of a tile as the menu shows it."""
    app = apps.get(tile.ref) if tile.raw is None and tile.kind == M.KIND_APP else None
    game = _game_of(tile.kind, tile.source, tile.runner, tile.ref, games) if tile.raw is None else None
    return links.tile_title(tile, game, app.name if app is not None else "")


def tile_for(spec, picture=M.PICTURE_AUTO):
    """A stand-in model.Tile of a link that has no tile, for its picture only. It is never stored."""
    return M.Tile("t00000000", spec.kind, spec.source, spec.runner, spec.ref, tuple(spec.argv), picture=picture)


# ---------------------------------------------------------------- pure: pictures of rows

def _folder():
    return [("M", 3, 6.5), ("L", 9, 6.5), ("L", 11, 9), ("L", 21, 9), ("L", 21, 18.5), ("L", 3, 18.5), ("Z",), ("S",)]


def _bag():
    return [("M", 5.5, 8.5), ("L", 18.5, 8.5), ("L", 19.5, 20), ("L", 4.5, 20), ("Z",), ("S",),
            ("M", 8.5, 8.5), ("L", 8.5, 7.5), ("A", 12, 7.5, 3.5, 180, 360), ("L", 15.5, 8.5), ("S",)]


def _brackets():
    return [("M", 8, 7), ("L", 3, 12), ("L", 8, 17), ("S",), ("M", 16, 7), ("L", 21, 12), ("L", 16, 17), ("S",),
            ("M", 13.5, 5.5), ("L", 10.5, 18.5), ("S",)]


def _up():
    return [("M", 12, 19), ("L", 12, 5), ("M", 6, 11), ("L", 12, 5), ("L", 18, 11), ("S",)]


DRAWN = {
    "folder": _folder, "up": _up, "tick": I.check, "game": I.game, "app": I.display,
    M.ACTION_DESKTOP: I.display, M.ACTION_APPEARANCE: I.settings, M.ACTION_STORES: _bag, M.ACTION_AI: _brackets,
    M.ACTION_QUICK: I.wifi, M.ACTION_GAME_MODE: I.game, M.ACTION_TALK: I.mic,
}


def drawn_steps(name):
    """The steps of a line icon by name; the plain app icon for a name that has none."""
    return DRAWN.get(name, I.display)()


def thumb_for_spec(spec, games, apps, tile=None):
    """What stands at the left of a row: ("drawn", icon name), ("app", Icon value of the menu entry) or
    ("picture", tile, game, app icon) for host.picture()."""
    tile = tile or tile_for(spec)
    if tile.picture != M.PICTURE_AUTO:
        return ("picture", tile, _game_of(spec.kind, spec.source, spec.runner, spec.ref, games), "")
    if spec.kind == M.KIND_GAME:
        game = _game_of(spec.kind, spec.source, spec.runner, spec.ref, games)
        return ("picture", tile, game, game.icon if game is not None else "")
    if spec.kind == M.KIND_APP:
        app = apps.get(spec.ref)
        return ("app", app.icon if app is not None else "")
    if spec.kind == M.KIND_ACTION:
        return ("drawn", spec.ref)
    return ("drawn", "folder")


# ---------------------------------------------------------------- pure: the Link sheet (3.3)

def _shown_apps(apps):
    dock_apps = _dock()
    if dock_apps is None:
        return []
    return [a for a in dock_apps.grid_apps(apps) if M.valid_app_id(a.id)]


def link_rows(tab, games, apps, doc, environ=None, which=None):
    """The rows of one tab of the Link sheet, as LinkRow: what is not linked yet first, then what is, with its tick.
    Games: last played first, as the library sorts them. Apps: the app grid's own list. Places: the folders that
    exist. Actions: those whose program is installed. A thing stands in one tab only: a menu entry marked as a game
    under Games, an action that has an app entry under Apps. Two games with one title say where each is from."""
    ticks = links.linked_specs(doc)
    found = []
    if tab == M.TAB_GAMES:
        twins = M.same_titles(games)
        for g in library.sort_recent(games.values()):
            found.append((M.LinkSpec(M.KIND_GAME, g.source, g.runner, g.ref), g.title, M.game_words(g, twins)))
    elif tab == M.TAB_APPS:
        entries = set(g.ref for g in games.values() if g.source == M.SOURCE_MENU)
        for a in _shown_apps(apps):
            if a.id not in entries:
                found.append((M.LinkSpec(M.KIND_APP, ref=a.id), a.name, M.KIND_WORDS[M.KIND_APP]))
    elif tab == M.TAB_PLACES:
        for title, path in A.place_choices(environ):
            found.append((M.LinkSpec(M.KIND_PLACE, ref=path), title, M.KIND_WORDS[M.KIND_PLACE]))
    elif tab == M.TAB_ACTIONS:
        for action in _loose_actions(apps, which or _which(environ)):
            found.append((M.LinkSpec(M.KIND_ACTION, ref=action.name), action.title, M.KIND_WORDS[M.KIND_ACTION]))
    out = []
    for spec, title, words in found:
        try:
            text = M.link_spec(spec)
        except ValueError:
            continue
        out.append(LinkRow(spec, M.clean_title(title) or spec.ref, words, text in ticks))
    return tuple(sorted(out, key=lambda r: r.linked))


def _loose_actions(apps, which):
    """The actions that can be offered: the program is installed, and no app entry on this computer is the same."""
    shown = set(a.id for a in _shown_apps(apps))
    return [a for a in A.ACTIONS if which(a.argv[0]) and M.ACTION_APPS.get(a.name) not in shown]


def first_tab(tile, games, row=""):
    """The tab the Link sheet opens on: the kind of the tile being changed; Apps from the "+" of the Apps row; else
    Games, or Apps with no games."""
    if tile is not None:
        tab = {M.KIND_GAME: M.TAB_GAMES, M.KIND_APP: M.TAB_APPS, M.KIND_PLACE: M.TAB_PLACES,
               M.KIND_ACTION: M.TAB_ACTIONS}.get(tile.kind)
        if tab and (tab != M.TAB_GAMES or games):
            return tab
    return M.TAB_GAMES if games and row != M.ROW_APPS else M.TAB_APPS


# ---------------------------------------------------------------- pure: search (3.2)

class _Words(typing.NamedTuple):
    """What the dock's scorer reads of an app, for things that are not apps."""
    name: str
    generic: str = ""
    comment: str = ""
    keywords: tuple = ()
    id: str = ""


class Found(typing.NamedTuple):
    result: Result
    words: _Words


def _app_words(title, app):
    if app is None:
        return _Words(title)
    return _Words(title, app.generic, app.comment, tuple(app.keywords) + (app.name,), app.id)


def search_index(doc, games, apps, environ=None, which=None):
    """Everything search can find, as four groups of Found: linked tiles, games with no tile, apps with no tile, then
    the folders that exist and the actions whose program is installed. A to Z in each. One thing is listed once: a
    menu entry marked as a game not again as an app, an action with an app entry only as the app."""
    linked, taken, entries, twins = [], set(), set(), M.same_titles(games)
    for row in doc.rows:
        for tid in row.tiles:
            tile = doc.tiles.get(tid)
            if tile is None or not M.openable(tile):
                continue                             # a broken tile is mended from its own place in the row
            spec = M.spec_of(tile)
            taken.add(M.link_spec(spec))
            same = M.same_thing(spec)
            if same.kind == M.KIND_APP or same.source == M.SOURCE_MENU:
                entries.add(same.ref)
            title = tile_words(tile, games, apps)
            words = _app_words(title, apps.get(spec.ref) if spec.kind == M.KIND_APP else None)
            kind = M.KIND_WORDS[spec.kind]
            if spec.kind == M.KIND_GAME and not tile.title:         # a name the person gave tells them apart
                kind = M.game_words(games.get(M.game_key(spec.source, spec.runner, spec.ref)), twins)
            linked.append(Found(Result(tid, spec, title, kind), words))
    loose = []
    for g in games.values():
        spec = M.LinkSpec(M.KIND_GAME, g.source, g.runner, g.ref)
        if "game:" + g.key in taken or (g.source == M.SOURCE_MENU and g.ref in entries):
            continue
        if g.source == M.SOURCE_MENU:
            entries.add(g.ref)
        title = M.clean_title(g.title) or g.ref
        loose.append(Found(Result(None, spec, title, M.game_words(g, twins)), _Words(title)))
    others = []
    for a in _shown_apps(apps):
        if a.id not in entries:
            title = M.clean_title(a.name) or a.id
            others.append(Found(Result(None, M.LinkSpec(M.KIND_APP, ref=a.id), title, M.KIND_WORDS[M.KIND_APP]),
                                _app_words(title, a)))
    rest = [(M.LinkSpec(M.KIND_PLACE, ref=path), title) for title, path in A.place_choices(environ)]
    rest += [(M.LinkSpec(M.KIND_ACTION, ref=a.name), a.title) for a in _loose_actions(apps, which or _which(environ))
             if M.ACTION_APPS.get(a.name) not in entries]
    more = [Found(Result(None, spec, title, M.KIND_WORDS[spec.kind]), _Words(title)) for spec, title in rest
            if M.link_spec(spec) not in taken]
    return tuple(tuple(sorted(group, key=lambda f: f.result.title.casefold()))
                 for group in (linked, loose, others, more))


def search_filter(index, text):
    """The results of search_index() that match `text`: the groups keep their order, the best match is first in each.
    With nothing typed: everything."""
    text = M.clean_title(text)
    dock_apps = _dock()
    out = []
    for group in index:
        if not text:
            out += [f.result for f in group]
            continue
        scored = []
        for i, f in enumerate(group):
            if dock_apps is not None:
                points = dock_apps.score(f.words, text)
            else:
                points = 1 if text.casefold() in f.words.name.casefold() else 0
            if points:
                scored.append((-points, i, f.result))
        out += [r for _p, _i, r in sorted(scored, key=lambda s: s[:2])]
    return tuple(out)


def search_results(text, doc, games, apps, environ=None, which=None):
    """Search in one step: linked tiles, then games, then every other installed app, then folders and actions."""
    return search_filter(search_index(doc, games, apps, environ, which), text)


# ---------------------------------------------------------------- pure: the menu and the tile menu (3.4, 3.5)

def menu_items(environ=None, which=None):
    """The menu's rows in the design's order; one whose program is missing is left out. Sleep, Restart and Shut down
    open the question first."""
    which = which or _which(environ)

    def there(argv):
        return bool(argv) and bool(which(argv[0]))
    out = [Item(DO_TAB_LINK, M.TEXT_LINK_A_TILE), Item(DO_SEARCH, M.TEXT_SEARCH)]
    for name, title in ((M.ACTION_DESKTOP, M.TEXT_GO_TO_DESKTOP), (M.ACTION_APPEARANCE, M.TEXT_APPEARANCE),
                        (M.ACTION_QUICK, M.TEXT_QUICK_SETTINGS)):
        if there(A.argv_for(name)):
            out.append(Item(DO_RUN, title, name))
    for name in M.POWER_ACTIONS:
        if there(A.power_argv(name)):
            out.append(Item(DO_CONFIRM, A.POWER_TITLES[name], name))
    return tuple(out)


def tile_menu_items(tile, has_keyboard, movable=True):
    """The rows of the tile menu. Rename stays without a keyboard and says why it does nothing (3.4). A tile the menu
    cannot read keeps only what works on it. `movable` is False when there is nowhere to move to."""
    out = []
    if tile.raw is None:
        out.append(Item(DO_OPEN_TILE, M.TEXT_OPEN, tile.id))
    if movable:
        out.append(Item(DO_MOVE, M.TEXT_MOVE, tile.id))
    if tile.raw is None:
        out.append(Item(DO_PICTURE, M.TEXT_CHANGE_PICTURE, tile.id))
    out.append(Item(DO_RELINK, M.TEXT_CHANGE_LINK, tile.id))
    if tile.raw is None:
        out.append(Item(DO_RENAME, M.TEXT_RENAME, tile.id) if has_keyboard
                   else Item(DO_NOTHING, M.TEXT_RENAME, tile.id, note=M.TEXT_RENAME_NEEDS_KEYS))
    out.append(Item(DO_UNLINK, M.TEXT_UNLINK, tile.id))
    return tuple(out)


def picture_items(tile):
    """Change picture: Automatic, Choose a file, Drawn cover; the tick is on what the tile uses now."""
    now = tile.picture
    return (Item(DO_SET_PICTURE, M.TEXT_AUTOMATIC, M.PICTURE_AUTO, linked=now == M.PICTURE_AUTO),
            Item(DO_FILES, M.TEXT_CHOOSE_FILE, None, linked=now not in (M.PICTURE_AUTO, M.PICTURE_DRAWN)),
            Item(DO_SET_PICTURE, M.TEXT_DRAWN_COVER, M.PICTURE_DRAWN, linked=now == M.PICTURE_DRAWN))


def picture_folder(environ=None):
    """Where "Choose a file" starts: Pictures, else the home folder, else "/"."""
    places = dict(A.place_choices(environ))
    return places.get(M.PLACE_TITLES["pictures"]) or places.get(M.PLACE_TITLES[M.PLACE_HOME]) or "/"


def picture_rows(folder):
    """The rows of "Choose a file" for one folder: up, its folders, then the PNG and JPEG files a tile can use, A to Z,
    at most MAX_PICTURE_ROWS. Hidden names, and names that could not be kept in the tile file, are left out. It
    looks into each picture's first bytes, so it runs on the worker."""
    if not M.valid_place(folder):
        return ()
    out = []
    if folder != "/":
        out.append(PictureRow("up", TEXT_UP, os.path.dirname(folder)))
    folders, files = [], []
    try:
        with os.scandir(folder) as entries:
            for n, entry in enumerate(entries):
                if n >= MAX_FOLDER_ENTRIES:
                    break
                name = entry.name
                path = os.path.join(folder, name)
                title = M.clean_title(name)
                if name.startswith(".") or not title or not M.valid_place(path):
                    continue
                try:
                    name.encode("utf-8")
                    if entry.is_dir():
                        folders.append(PictureRow("folder", title, path))
                    elif name.lower().endswith(PICTURE_ENDINGS):
                        files.append(PictureRow("picture", title, path))
                except (OSError, UnicodeError):
                    continue
    except OSError:
        return tuple(out)
    by_name = (lambda r: (r.title.casefold(), r.path))
    out += sorted(folders, key=by_name)
    for row in sorted(files, key=by_name):
        if len(out) >= MAX_PICTURE_ROWS:
            break
        if covers.acceptable(row.path):
            out.append(row)
    return tuple(out[:MAX_PICTURE_ROWS])


def file_items(rows):
    out = []
    for r in rows:
        if r.kind == "picture":
            spec = M.LinkSpec(M.KIND_PLACE)
            out.append(Item(DO_SET_PICTURE, r.title, r.path, thumb=("picture", tile_for(spec, r.path), None, "")))
        else:
            out.append(Item(DO_FILES, r.title, r.path, thumb=("drawn", "up" if r.kind == "up" else "folder")))
    return tuple(out)


# ---------------------------------------------------------------- pure: sizes

def _px(units, m):
    return max(1, int(units * m.u + 0.5))


def sheet_fit(m, head, reason=False):
    """How many rows fit in a sheet. `head`: it has a line of tabs or a text field under its title. `reason`: it also
    says why a tile cannot open."""
    used = (2 * SHEET_PAD_U + SHEET_HEAD_U + (SHEET_TABS_U if head else 0) + (SHEET_REASON_U if reason else 0)
            + 2 * SHEET_PAD_U)
    room = m.height - m.status.h - m.hint.h - _px(used, m)
    return max(3, room // m.sheet_row_h)


def search_grid(m):
    """The flat grid of 3.2: the Apps row's wide tiles, 6 by 3 at 1080p, fewer where they do not fit."""
    row = m.rows[layout.ROW_APPS]
    top = m.info.y + m.info.h + _px(GRID_TOP_GAP_U, m)
    cols = (m.width - 2 * m.margin + row.gap) // (row.tile_w + row.gap)
    rows = (m.hint.y - top + row.gap) // (row.tile_h + row.gap)
    return Grid(clamp(cols, 1, GRID_COLS), clamp(rows, 1, GRID_ROWS), row.tile_w, row.tile_h, row.gap, top)


def cell_at(grid, x, y):
    """The place in the grid under a point (from the grid's own corner), or None between two cells."""
    if x < 0 or y < 0:
        return None
    col, dx = divmod(int(x), grid.cell_w + grid.gap)
    row, dy = divmod(int(y), grid.cell_h + grid.gap)
    if col >= grid.cols or row >= grid.rows or dx >= grid.cell_w or dy >= grid.cell_h:
        return None
    return row * grid.cols + col


def name_line(m):
    """The height of the name under a result."""
    return int(m.rows[layout.ROW_APPS].name_px * 1.4)


def cell_picture(m, grid):
    """(width, height) of the picture in a result: what the plate's own edge and the name leave over."""
    edge = 2 * _px(CELL_EDGE_U, m)
    return max(16, grid.cell_w - edge), max(16, grid.cell_h - edge - name_line(m) - 2 * _px(CELL_GAP_U, m))


def icon_name(icon, has_icon):
    """The icon of an app by name: its own when there is one, else the first general one there is. Never the whole list
    to the toolkit: that looks for every name in one theme before it goes on to the next, so a general icon of the
    look's theme would win over the app's own, which stands in the common theme."""
    dock_apps = _dock()
    names = ([icon] if icon else []) + list(dock_apps.GENERIC_ICONS if dock_apps else ())
    return next((n for n in names if has_icon(n)), names[0] if names else "")


def slide_ms(opening, motion=True, speed=1.0):
    """240 ms in, 160 ms out (6.4), divided by the look's speed; 0 with motion off: a jump cut."""
    if not motion:
        return 0
    try:
        speed = clamp(float(speed), 0.25, 4.0)
    except (TypeError, ValueError):
        speed = 1.0
    return int(round((M.SHEET_IN_MS if opening else M.SHEET_OUT_MS) / speed))


# ---------------------------------------------------------------- pure: the hint line (4.3)

def glyph_steps(glyph):
    """A yutupad.glyphs drawing made for 24 units, as quickmoon.icons steps. The outline has room for its line."""
    def fit(v):
        return 12 + (v - 12) * 0.92
    out = []
    if isinstance(glyph, glyphs.Bar):                # the filled one is pressed; .other is the outline beside it
        for b, how in ((glyph, "F"), (glyph.other, "S")):
            if b is None:
                continue
            r = b.h / 2.0
            y = b.y + r
            out += [("M", fit(b.x + r), y - r), ("L", fit(b.x + b.w - r), y - r),
                    ("A", fit(b.x + b.w - r), y, r, -90, 90), ("L", fit(b.x + r), y + r),
                    ("A", fit(b.x + r), y, r, 90, 270), ("Z",), (how,)]
        return out
    for dot in glyph:
        out += [("O", fit(dot.cx), fit(dot.cy), dot.r * 0.92), ("F",) if dot.filled else ("S",)]
    return out


_WORD_ACTIONS = {glyphs.WORD_OPEN: K.ACT_OPEN, glyphs.WORD_BACK: K.ACT_BACK, glyphs.WORD_OPTIONS: K.ACT_OPTIONS}


def hint_parts(context, source, off=frozenset()):
    """((steps or None, label markup), ...) for the hint line: the pad's drawings, or the names of the keys. `off`: the
    actions of yutupad.keys that do nothing at this moment; the line does not promise them."""
    linking = context == CONTEXT_LINK
    if linking:
        context = CONTEXT_SHEET
    out = []
    for h in glyphs.pad_hints(context, 24) if source == SOURCE_PAD else glyphs.key_hints(context):
        word = h.word
        if source != SOURCE_PAD and h.glyph == KEY_ESC and context not in (CONTEXT_SHEET, CONTEXT_SEARCH,
                                                                           glyphs.CONTEXT_MOVE):
            word = glyphs.WORD_MENU                  # on the home screen Esc opens the menu (4.1)
        if _WORD_ACTIONS.get(word) in off:
            continue
        if linking and word == glyphs.WORD_OPEN:
            word = M.HINT_LINK
        if source == SOURCE_PAD:
            out.append((glyph_steps(h.glyph), html.escape(word)))
        else:
            out.append((None, "%s  %s" % (bold(h.glyph), html.escape(word)) if h.glyph else html.escape(word)))
    if linking:
        out.append((None, html.escape(M.HINT_TABS)))
    return tuple(out)


# ---------------------------------------------------------------- what is open and what a press does

class Page(object):
    """One sheet. Sheets opened from a sheet lie on top of it, so Back goes one step."""

    def __init__(self, name, title, items=(), index=0, empty="", tabs=(), tab="", tile_id=None, field=None,
                 tall=False, reason="", usual=""):
        self.name = name
        self.title = title
        self.items = tuple(items)
        self.index = index
        self.top = 0
        self.empty = empty                           # the line shown when there are no rows
        self.tabs = tuple(tabs)
        self.tab = tab
        self.tile_id = tile_id
        self.field = field                           # the text being typed (Rename), or None
        self.marked = bool(field)                    # it is selected: the first key replaces it
        self.usual = usual                           # the name the tile has with an empty field
        self.reason = reason                         # why the tile cannot open; it stands under the title
        self.tall = tall                             # keeps its full height, so it does not jump between tabs


class Search(object):
    def __init__(self, text):
        self.text = text
        self.index = ()
        self.results = ()
        self.at = 0
        self.top = 0                                 # the first row of the grid on screen


class Flow(object):
    """What is open. `host` is app.py's side (CONTRACT.md 10.3); `changed()` is called after every change."""

    def __init__(self, host, environ=None, changed=None, which=None):
        self.host = host
        self.environ = environ
        self.changed = changed or (lambda: None)
        self.which = which or _which(environ)
        self.metrics = layout.metrics(1920, 1080)
        self.pages = []
        self.search = None
        self.card = None
        self.toast = None
        self.source = SOURCE_KEYS
        self.by_mouse = False                        # the last thing chosen here was clicked
        self._files_turn = 0
        self._told = CONTEXT_HOME

    # ------------------------------------------------------------ what app.py asks

    @property
    def page(self):
        return self.pages[-1] if self.pages else None

    @property
    def typing(self):
        """True while typed characters are wanted: search, and the name in Rename."""
        if self.card is not None:
            return False
        if self.page is not None:
            return self.page.field is not None
        return self.search is not None

    def context(self):
        """Rename counts as "search": there too the letters and Space are text, not commands (4.1)."""
        if self.typing:
            return CONTEXT_SEARCH
        if self.card is not None or self.pages:
            return CONTEXT_SHEET
        return CONTEXT_HOME

    def card_kind(self):
        """The card on screen: "note", "starting", "still", "failed", or "" for none."""
        return self.card.kind if self.card is not None else ""

    def hint_context(self, context):
        """The hints of a sheet for Rename, which has no Options; the Link sheet has its own."""
        if self.card is None and self.page is not None and self.page.name == "link":
            return CONTEXT_LINK
        return CONTEXT_SHEET if context == CONTEXT_SEARCH and self.pages else context

    def hint_off(self):
        """What does nothing in what is open here: a card without buttons only closes, an empty list opens nothing."""
        if self.card is not None:
            nothing = not self.card.buttons
        elif self.page is not None:
            nothing = not self.page.items
        else:
            nothing = self.search is not None and not self.search.results
        return frozenset((K.ACT_OPEN, K.ACT_OPTIONS)) if nothing else frozenset()

    def fit(self, page=None):
        page = page or self.page
        return sheet_fit(self.metrics, bool(page.tabs) or page.field is not None, bool(page.reason))

    def _doc(self):
        return self.host.doc or links.empty_doc()

    def _games(self):
        return self.host.games or {}

    def _apps(self):
        return self.host.apps or {}

    # ------------------------------------------------------------ opening

    def _opened(self):
        self._told = self.context()
        self.changed()

    def _push(self, page, over):
        self.card = None
        if not over:
            self.pages = []
        self.pages.append(page)
        page.top = scroll_top(page.index, 0, self.fit(page), len(page.items))
        self._opened()

    def _undo_item(self):
        """While "Linked." or "Unlinked." shows, both menus start with Undo, so a pad and the keyboard reach it."""
        return (Item(DO_UNDO, M.TEXT_UNDO),) if self.toast is not None and self.toast.undo else ()

    def open_menu(self):
        self._push(Page("menu", TEXT_MENU, self._undo_item() + menu_items(self.environ, self.which)), False)

    def _movable(self, tile_id):
        return any(tile_id in row.tiles and len(row.tiles) > 1 for row in self._doc().rows)

    def open_tile_menu(self, tile_id, movable=None):
        tile = self._doc().tiles.get(tile_id)
        if tile is None:
            return
        if movable is None:
            movable = self._movable(tile_id)
        items = self._undo_item() + tile_menu_items(tile, bool(self.host.has_keyboard), movable)
        self._push(Page("tile", tile_words(tile, self._games(), self._apps()), items, tile_id=tile_id), False)

    def open_link(self, relink=None, over=False, row=""):
        """`row`: the id of the row whose "+" was pressed. A tile that cannot open is named with the reason."""
        tile = self._doc().tiles.get(relink) if relink else None
        title, reason = M.TEXT_CHANGE_LINK if relink else M.TEXT_LINK_A_TILE, ""
        if tile is not None:
            reason = self.host.problem(relink)
            if reason:
                title = "%s: %s" % (title, tile_words(tile, self._games(), self._apps()))
        page = Page("link", title, tabs=M.LINK_TABS, tab=first_tab(tile, self._games(), row), tile_id=relink,
                    tall=True, reason=reason)
        self._fill_link(page)
        self._push(page, over)

    def _fill_link(self, page):
        games, apps = self._games(), self._apps()
        rows = link_rows(page.tab, games, apps, self._doc(), self.environ, self.which)
        page.items = tuple(Item(DO_LINK, r.title, r.spec, r.kind_word, r.linked, thumb_for_spec(r.spec, games, apps))
                           for r in rows)
        no_games = M.TEXT_NO_GAMES if self.host.has_store else M.TEXT_NO_STORES
        page.empty = no_games if page.tab == M.TAB_GAMES else TEXT_NOTHING_HERE
        page.index = clamp(page.index, 0, max(0, len(page.items) - 1))
        page.top = scroll_top(page.index, page.top, self.fit(page), len(page.items))

    def open_search(self, text=""):
        self.card = None
        self.pages = []
        self.search = Search("")
        self.search.index = search_index(self._doc(), self._games(), self._apps(), self.environ, self.which)
        self._set_search(M.clean_title(text))
        self._opened()

    def _set_search(self, text):
        s = self.search
        s.text = text
        s.results = search_filter(s.index, text)
        s.at = s.top = 0

    def confirm(self, name, over=False):
        """Sleep, Restart or Shut down asks once (3.5). Cancel is selected, so a double press does nothing."""
        if name not in M.TEXT_CONFIRM:
            return
        self._push(Page("confirm", M.TEXT_CONFIRM[name], (Item(DO_RUN, A.POWER_TITLES[name], name),
                                                          Item(DO_BACK, M.TEXT_CANCEL)), index=1), over)

    def starting(self, title):
        self.pages = []
        self.card = Card("starting", M.TEXT_STARTING % M.clean_title(title))
        self._opened()

    def still_starting(self, title):
        """The time is up and no window has come: it may take long, so the person decides."""
        self.pages = []
        self.card = Card("still", M.TEXT_STILL_STARTING % M.clean_title(title),
                         buttons=(M.TEXT_KEEP_WAITING, M.TEXT_CLOSE))
        self._opened()

    def failed(self, title, reason, tile_id=None):
        """`tile_id`: the stored tile it was opened from; its link can be changed right there."""
        self.pages = []
        change = (M.TEXT_CHANGE_LINK,) if tile_id in self._doc().tiles else ()
        self.card = Card("failed", M.TEXT_COULD_NOT_START % M.clean_title(title), " ".join(str(reason or "").split()),
                         (M.TEXT_TRY_AGAIN,) + change + (M.TEXT_CLOSE,), tile_id=tile_id if change else None)
        self._opened()

    def note(self, text):
        self.card = Card("note", text)
        self._opened()

    def end_card(self):
        if self.card is not None and self.card.kind != "note":
            self.card = None
            self._opened()

    def show_toast(self, text, undo=False):
        """A pad and the keyboard cannot press a button in the note, so for them it says where Undo is."""
        undo = bool(undo)
        words = "%s %s" % (text, M.TEXT_UNDO_IN_MENU) if undo and not self.by_mouse else text
        self.toast = Toast(words, undo, undo and self.by_mouse)
        self.refresh()                               # "Linked." and "Unlinked." mean the tiles have changed

    def toast_over(self):
        if self.toast is not None:
            self.toast = None
            self.changed()

    def refresh(self):
        """The tiles, games or apps have changed: search and the Link sheet show it and keep their place."""
        doc = self._doc()
        if self.search is not None:
            s, at, top = self.search, self.search.at, self.search.top
            s.index = search_index(doc, self._games(), self._apps(), self.environ, self.which)
            self._set_search(s.text)
            s.at = clamp(at, 0, max(0, len(s.results) - 1))
            s.top = top
            self._keep_in_grid()
        for page in self.pages:
            if page.name == "link":
                self._fill_link(page)
        if any(p.tile_id is not None and p.tile_id not in doc.tiles for p in self.pages):
            self.pages = []                          # the tile it was about is gone
            self._tell()
        self.changed()

    def close(self):
        """The menu hides: everything shuts at once, and app.py is not called back."""
        self._files_turn += 1
        self.pages = []
        self.search = self.card = self.toast = None
        self._told = CONTEXT_HOME
        self.changed()

    def _tell(self):
        """After something shut by itself: tell app.py when the home screen is in use again."""
        now = self.context()
        if now != self._told:
            self._told = now
            if now == CONTEXT_HOME:
                self.host.sheet_closed()

    def _shut(self):
        self._files_turn += 1
        self.pages = []
        self.card = None
        self._tell()
        self.changed()

    # ------------------------------------------------------------ presses

    def handle(self, action):
        """One word of yutupad.keys. True when it was used here; False on the home screen, which is app.py's."""
        self.by_mouse = False
        if self.context() == CONTEXT_HOME:
            return False
        if action == K.ACT_QUICK:
            self.host.run(M.ACTION_QUICK)
        elif self.card is not None:
            self._card_press(action)
        elif self.pages:
            self._page_press(action)
        else:
            self._search_press(action)
        return True

    def back(self):
        """One step back; with nothing left open, the home screen."""
        self._files_turn += 1
        if self.card is not None:
            self.card = None
        elif self.pages:
            self.pages.pop()
        else:
            self.search = None
        self._tell()
        self.changed()

    def _card_press(self, action):
        card = self.card
        if card.kind == "note":
            self.back()                              # it goes at the first press, whichever it is (3.6)
        elif action == K.ACT_BACK:
            self.back()
        elif card.buttons:
            if action == K.ACT_OPEN:
                self.press_button(card.at)
            elif action in (K.ACT_LEFT, K.ACT_UP, K.ACT_RIGHT, K.ACT_DOWN):
                step = -1 if action in (K.ACT_LEFT, K.ACT_UP) else 1
                self.card = card._replace(at=clamp(card.at + step, 0, len(card.buttons) - 1))
                self.changed()

    def press_button(self, at):
        card = self.card
        if card is None or not 0 <= at < len(card.buttons):
            return
        word = card.buttons[at]
        if word == M.TEXT_KEEP_WAITING:
            self.host.keep_waiting()                 # the "Starting" card takes this one's place
            return
        self.back()
        if word == M.TEXT_TRY_AGAIN:
            self.host.retry()
        elif word == M.TEXT_CHANGE_LINK:
            self.open_link(card.tile_id, over=True)

    def _select(self, index):
        page = self.page
        index = clamp(index, 0, max(0, len(page.items) - 1))
        top = scroll_top(index, page.top, self.fit(), len(page.items))
        if (index, top) != (page.index, page.top):
            page.index, page.top = index, top
            self.changed()

    def _page_press(self, action):
        page = self.page
        fit = self.fit()
        if action == K.ACT_UP:
            self._select(page.index - 1)
        elif action == K.ACT_DOWN:
            self._select(page.index + 1)
        elif action == K.ACT_PAGE_BACK:
            self._select(page.index - fit)
        elif action == K.ACT_PAGE_ON:
            self._select(page.index + fit)
        elif action in (K.ACT_LETTER_BACK, K.ACT_LETTER_ON):
            self._select(letter_jump(page.items, page.index, 1 if action == K.ACT_LETTER_ON else -1))
        elif action in (K.ACT_LEFT, K.ACT_RIGHT) and page.tabs:
            at = page.tabs.index(page.tab) + (1 if action == K.ACT_RIGHT else -1)
            self.choose_tab(clamp(at, 0, len(page.tabs) - 1))
        elif action == K.ACT_BACK:
            self.back()
        elif action == K.ACT_MENU and self.pages[0].name == "menu":
            self._shut()
        elif action == K.ACT_OPEN and page.index < len(page.items):
            self.choose(page.items[page.index])

    def choose_tab(self, at):
        page = self.page
        if page is None or not 0 <= at < len(page.tabs) or page.tabs[at] == page.tab:
            return
        page.tab = page.tabs[at]
        page.index = page.top = 0
        self._fill_link(page)
        self.changed()

    def choose(self, item):
        """What a row of a sheet does. The sheet shuts before `host` is called, so app.py sees the home screen (or
        search) in use again."""
        host, page = self.host, self.page
        do, arg = item.do, item.arg
        if do == DO_NOTHING:
            return
        if do == DO_BACK:
            self.back()
        elif do == DO_TAB_LINK:
            self.open_link(over=True)
        elif do == DO_RELINK:
            self.open_link(arg, over=True)
        elif do == DO_CONFIRM:
            self.confirm(arg, over=True)
        elif do == DO_PICTURE:
            tile = self._doc().tiles.get(arg)
            if tile is not None:
                self._push(Page("picture", M.TEXT_CHANGE_PICTURE, picture_items(tile), tile_id=arg), True)
        elif do == DO_FILES:
            self._open_folder(arg or picture_folder(self.environ), page.tile_id)
        elif do == DO_RENAME:
            tile = self._doc().tiles.get(arg)
            if tile is not None:
                name = tile_words(tile, self._games(), self._apps())
                usual = tile_words(tile._replace(title=""), self._games(), self._apps())
                self._push(Page("rename", M.TEXT_RENAME, (Item(DO_SAVE_NAME, M.TEXT_RENAME, arg),
                                                          Item(DO_BACK, M.TEXT_CANCEL)), empty=M.TEXT_AUTO_NAME,
                                tile_id=arg, field=name, usual=usual), True)
        elif do == DO_SEARCH:
            self._to_search()
        else:
            field, tile_id = page.field, page.tile_id
            self._shut()
            if do == DO_LINK:
                host.link(arg, tile_id)
            elif do == DO_RUN:
                host.run(arg)
            elif do == DO_OPEN_TILE:
                host.open(arg)
            elif do == DO_OPEN_SPEC:
                host.open_spec(arg)
            elif do == DO_MOVE:
                host.start_move(arg)
            elif do == DO_SET_PICTURE:
                host.set_picture(tile_id, arg)
            elif do == DO_SAVE_NAME:
                tile = self._doc().tiles.get(arg)
                name = M.clean_title(field)          # nothing typed goes back to the name the tile has by itself
                if tile is not None and name != tile_words(tile, self._games(), self._apps()):
                    host.rename(arg, name)
            elif do == DO_UNLINK:
                host.unlink(arg)
            elif do == DO_UNDO:
                self.undo()

    def _to_search(self):
        """Menu > Search. app.py opens it the way the North button does, because the rows must sink with it."""
        was = self.search
        self._shut()
        if was is not None:
            return                                   # the menu lay over an open search
        act = getattr(self.host, "act", None)
        if callable(act):
            act(K.ACT_SEARCH, self.source)
        if self.search is None:
            self.open_search()

    def undo(self):
        self.toast = None
        self.changed()
        self.host.undo()

    def _open_folder(self, folder, tile_id):
        """One folder of "Choose a file", read on the worker. An answer that comes after Back is dropped."""
        self._files_turn += 1
        turn = self._files_turn
        page = Page("files", M.clean_title(os.path.basename(folder)) or folder, tile_id=tile_id, tall=True)
        if self.page is not None and self.page.name == "files":
            self.pages.pop()
        self._push(page, True)

        def read(rows):
            if turn != self._files_turn or self.page is not page:
                return
            page.items = file_items(rows or ())
            page.empty = TEXT_NO_PICTURES
            page.index = 1 if len(page.items) > 1 and rows[0].kind == "up" else 0
            self.changed()
        worker = getattr(self.host, "worker", None)
        if worker is not None and hasattr(worker, "submit"):
            worker.submit(lambda: picture_rows(folder), read, key="picture-rows")
        else:
            read(picture_rows(folder))

    # ------------------------------------------------------------ search

    def _keep_in_grid(self):
        s, grid = self.search, search_grid(self.metrics)
        s.top = scroll_top(s.at // grid.cols, s.top, grid.rows, -(-len(s.results) // grid.cols))

    def _go(self, at):
        s = self.search
        before = (s.at, s.top)
        s.at = clamp(at, 0, max(0, len(s.results) - 1))
        self._keep_in_grid()
        if before != (s.at, s.top):
            self.changed()

    def _search_press(self, action):
        s, grid = self.search, search_grid(self.metrics)
        last_row = max(0, len(s.results) - 1) // grid.cols
        if action == K.ACT_LEFT:
            self._go(s.at - 1)
        elif action == K.ACT_RIGHT:
            self._go(s.at + 1)
        elif action == K.ACT_UP and s.at >= grid.cols:
            self._go(s.at - grid.cols)
        elif action == K.ACT_DOWN and s.at // grid.cols < last_row:
            self._go(s.at + grid.cols)
        elif action == K.ACT_PAGE_BACK:
            self._go(s.at - grid.cols * min(grid.rows, s.at // grid.cols))
        elif action == K.ACT_PAGE_ON:
            self._go(s.at + grid.cols * min(grid.rows, last_row - s.at // grid.cols))
        elif action in (K.ACT_LETTER_BACK, K.ACT_LETTER_ON):
            self._go(letter_jump(s.results, s.at, 1 if action == K.ACT_LETTER_ON else -1))
        elif action == K.ACT_BACK:
            self.back()
        elif action == K.ACT_MENU:
            self.open_menu()
        elif action in (K.ACT_OPEN, K.ACT_OPTIONS) and s.at < len(s.results):
            result = s.results[s.at]
            if action == K.ACT_OPTIONS:
                self._result_menu(result)
            elif result.tile_id is not None:
                self.host.open(result.tile_id)
            else:
                self.host.open_spec(result.spec)

    def _result_menu(self, result):
        """West in search (3.2): "Add to game menu", as in the dock, or the tile menu (without Move) of a linked one."""
        if result.tile_id is not None:
            self.open_tile_menu(result.tile_id, movable=False)
            return
        self._push(Page("result", result.title, (Item(DO_LINK, M.TEXT_ADD_TO_MENU, result.spec),
                                                 Item(DO_OPEN_SPEC, M.TEXT_OPEN, result.spec))), False)

    def type_text(self, text):
        """Typed characters; ERASE takes the last one away. Used only while `typing`."""
        if not self.typing or not isinstance(text, str):
            return
        page = self.page
        old = new = page.field if page is not None else self.search.text
        if page is not None and page.marked and text:
            page.marked, new = False, ""             # it was selected: a key replaces it, Backspace clears it
            text = text.lstrip(ERASE + "\x7f")
        for ch in text:
            if ch in (ERASE, "\x7f"):
                new = new[:-1]
            elif ch.isprintable() and len(new) < M.MAX_TITLE:
                new += ch
        if new == old:
            return
        if page is not None:
            page.field = new
        else:
            self._set_search(new)
        self.changed()

    # ------------------------------------------------------------ the mouse

    def click_row(self, at):
        page = self.page
        if page is None or self.card is not None or not 0 <= page.top + at < len(page.items) or at >= self.fit():
            return
        self.by_mouse = True
        self._select(page.top + at)
        self.choose(page.items[page.index])

    def hover_row(self, at):
        page = self.page
        if page is not None and 0 <= at < self.fit() and page.top + at < len(page.items):
            self._select(page.top + at)

    def _cell(self, at):
        s = self.search
        if s is None or self.pages or self.card is not None or at is None:
            return None
        at += s.top * search_grid(self.metrics).cols
        return at if at < len(s.results) else None

    def click_cell(self, at, options=False):
        """A click on a result; beside the results it leaves search, as a click beside a sheet does (4.1)."""
        index = self._cell(at)
        if index is not None:
            self._go(index)
            self._search_press(K.ACT_OPTIONS if options else K.ACT_OPEN)
        elif not options and self.search is not None and not self.pages and self.card is None:
            self.back()

    def hover_cell(self, at):
        index = self._cell(at)
        if index is not None:
            self._go(index)

    def click_beside(self):
        if self.card is not None:
            self.back()
        elif self.pages:
            self._shut()

    def wheel(self, step):
        """The wheel turns the list, three rows (or one line of results) at a time; the selection stays on screen."""
        step = 1 if step > 0 else -1
        if self.card is not None:
            return
        if self.pages:
            page, fit = self.page, self.fit()
            top = clamp(page.top + 3 * step, 0, max(0, len(page.items) - fit))
            if top != page.top:
                page.top, page.index = top, clamp(page.index, top, top + fit - 1)
                self.changed()
        elif self.search is not None:
            s, grid = self.search, search_grid(self.metrics)
            top = clamp(s.top + step, 0, max(0, -(-len(s.results) // grid.cols) - grid.rows))
            if top != s.top:
                s.top = top
                s.at = clamp(s.at, top * grid.cols, min(len(s.results), (top + grid.rows) * grid.cols) - 1)
                self.changed()


# ---------------------------------------------------------------- the widgets

def _set_class(widget, name, on):
    (widget.add_css_class if on else widget.remove_css_class)(name)


class _Thumb(object):
    """The picture at the left of a row or on top of a result. The three kinds lie over each other in a box of fixed
    size, so a picture's own size never moves the row."""

    def __init__(self, tk, w, h, icon):
        Gtk = tk.Gtk
        self.tk = tk
        self.size = (w, h)
        self.now = None
        self.widget = Gtk.Overlay()
        base = Gtk.Box()
        base.set_size_request(w, h)
        self.widget.set_child(base)
        self.picture = Gtk.Picture()
        self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.image = Gtk.Image()
        self.image.set_pixel_size(min(w, h, max(icon, int(min(w, h) * 0.8))))
        self.drawn = status.Drawn(tk, icon)
        for w_ in (self.picture, self.image, self.drawn.widget):
            w_.set_visible(False)
            self.widget.add_overlay(w_)

    def _only(self, widget):
        for w in (self.picture, self.image, self.drawn.widget):
            w.set_visible(w is widget)

    def show(self, thumb, ask):
        """`ask(tile, game, app_icon, w, h, deliver)` is host.picture."""
        if thumb == self.now:
            return
        self.clear()
        self.now = thumb
        self.widget.set_visible(bool(thumb))
        if not thumb:
            return
        if thumb[0] == "drawn":
            self._draw(thumb[1])
        elif thumb[0] == "app":
            Gio = self.tk.Gio
            icon = thumb[1]
            if os.path.isabs(icon):
                gicon = Gio.FileIcon.new(Gio.File.new_for_path(icon))
            else:
                gicon = Gio.ThemedIcon.new_from_names([icon_name(icon, self._has_icon)])
            self.image.set_from_gicon(gicon)
            self._only(self.image)
        else:
            _word, tile, game, app_icon = thumb

            def deliver(texture):
                if self.now is not thumb:
                    return                           # the row shows something else by now
                if texture is None:
                    self._draw("game" if tile.kind == M.KIND_GAME else "app")
                    return
                self.picture.set_paintable(texture)
                self._only(self.picture)
            ask(tile, game, app_icon, self.size[0], self.size[1], deliver)

    def _has_icon(self, name):
        Gtk, Gdk = self.tk.Gtk, self.tk.Gdk
        return Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).has_icon(name)

    def _draw(self, name):
        self.drawn.set(drawn_steps(name))
        self._only(self.drawn.widget)

    def clear(self):
        """Lets the picture go (a closed sheet keeps none)."""
        self.now = None
        self.picture.set_paintable(None)
        self._only(None)


class _Row(object):
    def __init__(self, tk, m):
        Gtk = tk.Gtk
        self.widget = Gtk.Box(spacing=_px(12, m))
        self.widget.add_css_class("yt-row")
        self.widget.set_size_request(-1, m.sheet_row_h)
        side = _px(ROW_PICTURE_U, m)
        self.thumb = _Thumb(tk, side, side, _px(ROW_ICON_U, m))
        self.thumb.widget.set_valign(Gtk.Align.CENTER)
        self.name = _label(tk, "yt-row-name")
        self.name.set_hexpand(True)
        self.name.set_max_width_chars(1)             # the sheet gives the width, never the name
        self.tick = status.Drawn(tk, _px(20, m), drawn_steps("tick"))
        self.tick.widget.add_css_class("yt-row-kind")
        self.kind = _label(tk, "yt-row-kind", 1.0)
        for w in (self.thumb.widget, self.name, self.tick.widget, self.kind):
            self.widget.append(w)

    def show(self, item, selected, ask):
        self.name.set_text(item.title)
        self.kind.set_text(item.note)
        self.tick.widget.set_visible(item.linked)
        self.thumb.show(item.thumb, ask)
        _set_class(self.widget, "linked", item.linked)
        _set_class(self.widget, "lifted", selected)


class _Cell(object):
    def __init__(self, tk, m, grid):
        Gtk = tk.Gtk
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.widget.add_css_class("yt-result")
        self.widget.set_size_request(grid.cell_w, grid.cell_h)
        self.widget.set_overflow(Gtk.Overflow.HIDDEN)
        w, h = cell_picture(m, grid)
        self.thumb = _Thumb(tk, w, h, _px(56, m))
        self.thumb.widget.set_halign(Gtk.Align.CENTER)
        self.name = _label(tk, "yt-row-name", 0.5)
        self.name.set_size_request(w, name_line(m))
        self.name.set_max_width_chars(1)
        self.name.set_margin_top(_px(CELL_GAP_U, m))
        self.name.set_margin_bottom(_px(CELL_GAP_U, m))      # as far from the plate's rim as from the picture
        self.widget.append(self.thumb.widget)
        self.widget.append(self.name)


def field_markup(page, colors):
    """The text field of Rename: the old name selected, else what is typed with the cursor after it; with nothing
    typed the name that comes by itself, muted."""
    if page.field and page.marked:
        back = colors["primary_strong"]
        return '<span background="%s" foreground="%s">%s</span>' % (
            back, theme.readable(back, colors["text"], colors["canvas"]), html.escape(page.field, quote=False))
    if page.field:
        return html.escape(page.field, quote=False) + "|"
    muted = theme.readable(colors["raised"], colors["muted"], colors["text"])
    return '|<span foreground="%s">%s</span>' % (muted, html.escape(page.usual, quote=False))


def _label(tk, css, xalign=0.0, end=True):
    lb = tk.Gtk.Label(label="", xalign=xalign)
    lb.add_css_class(css)
    lb.set_ellipsize(tk.Pango.EllipsizeMode.END if end else tk.Pango.EllipsizeMode.START)
    return lb


def _layer(tk):
    """The box that holds everything here. It covers the screen, but a click where nothing lies goes through to the
    tiles under it."""
    class Layer(tk.Gtk.Overlay):
        def do_contains(self, _x, _y):
            return False
    return Layer()


class Sheets(object):
    """`.widget` goes over the whole stage. Everything is made once, at the first use, and re-used."""

    def __init__(self, tk, host, environ=None):
        self.tk = tk
        self.host = host
        self.flow = Flow(host, environ, self._paint)
        self.widget = _layer(tk)
        self.motion, self.speed = True, 1.0
        self.toast_id = 0
        self.asked = CONTEXT_HOME                    # the context app.py last asked hints for ("move" is its own)
        self.told_no_pad = False
        self.built = False
        self.parts = []
        self.hinted = None
        self.off = frozenset()                       # what app.py says does nothing on the home screen now
        self.colors = M.DEFAULT_COLORS
        self.pointer = None
        self.turned = 0.0

    # ------------------------------------------------------------ what app.py calls

    def context(self):
        return self.flow.context()

    @property
    def typing(self):
        return self.flow.typing

    def card_kind(self):
        return self.flow.card_kind()

    def handle(self, action):
        return self.flow.handle(action)

    def type_text(self, text):
        self.flow.type_text(text)

    def refresh(self):
        self.flow.refresh()

    def open_menu(self):
        self.pointer = None
        self.flow.open_menu()

    def open_tile_menu(self, tile_id):
        self.pointer = None
        self.flow.open_tile_menu(tile_id)

    def open_link(self, relink=None, row=""):
        self.pointer = None
        self.flow.open_link(relink, row=row)

    def open_search(self, text=""):
        self.pointer = None
        self.flow.open_search(text)

    def confirm(self, power_name):
        self.flow.confirm(power_name)

    def starting(self, title):
        self.flow.starting(title)

    def still_starting(self, title):
        self.flow.still_starting(title)

    def failed(self, title, reason, tile_id=None):
        self.flow.failed(title, reason, tile_id)

    def end_card(self):
        self.flow.end_card()

    def card(self, text):
        self.flow.note(text)

    def toast(self, text, undo=False):
        self._end_toast_timer()
        self.flow.show_toast(text, undo)
        self.toast_id = self.tk.GLib.timeout_add(int(M.UNDO_S * 1000), self._toast_over)

    def no_pad(self):
        """The one line about a missing pad library, once in this process (3.6)."""
        if not self.told_no_pad:
            self.told_no_pad = True
            self.toast(M.TEXT_NO_PAD)

    def hint(self, context, source, off=frozenset()):
        """`off`: the actions that do nothing on the home screen right now (hint_parts)."""
        self.asked, self.off = context, off
        self.flow.source = source
        self._paint()

    def close(self):
        """The menu hides: no timeout, no slide and no picture is left."""
        self._end_toast_timer()
        self.asked = CONTEXT_HOME
        self.pointer = None
        self.turned = 0.0
        if not self.built:                           # nothing has been opened or shown yet
            return
        motion, self.motion = self.motion, False     # what is open shuts with a jump
        self.flow.close()
        self.motion = motion
        for revealer in (self.sheet, self.toast_box):
            revealer.set_visible(False)              # one that was already sliding out ends when it is unmapped
            revealer.set_visible(True)
        self._free()

    def set_metrics(self, m):
        if m == self.flow.metrics and self.built:
            return
        self.flow.metrics = m
        for page in self.flow.pages:
            page.top = scroll_top(page.index, page.top, self.flow.fit(page), len(page.items))
        if self.flow.search is not None:
            self.flow._keep_in_grid()
        if self.built:
            self._free()
            for part in self.parts:
                self.widget.remove_overlay(part)
            self.parts = []
            self.built = False
            self.hinted = None
        self._paint()

    def set_theme(self, theme):
        self.motion = bool(getattr(theme, "motion", True))
        self.speed = getattr(theme, "speed", 1.0)
        self.colors = M.clean_colors(getattr(theme, "colors", None))

    def stats(self):
        moving = 0
        if self.built:
            moving = sum(1 for r in (self.sheet, self.toast_box) if r.get_reveal_child() != r.get_child_revealed())
        return {"timers": (1 if self.toast_id else 0) + moving, "watches": 0}

    # ------------------------------------------------------------ the toast's one timeout

    def _toast_over(self):
        self.toast_id = 0
        self.flow.toast_over()
        return False                                 # GLib.SOURCE_REMOVE

    def _end_toast_timer(self):
        if self.toast_id:
            self.tk.GLib.source_remove(self.toast_id)
            self.toast_id = 0

    def _toast_clicked(self):
        self._end_toast_timer()
        self.flow.undo()

    # ------------------------------------------------------------ building

    def _add(self, widget):
        self.widget.add_overlay(widget)
        self.parts.append(widget)
        return widget

    def _build(self):
        self.built = True
        m = self.flow.metrics
        self._build_search(m)
        Gtk = self.tk.Gtk
        self.beside = self._add(Gtk.Box())           # takes the click beside a sheet or a card
        self.beside.set_visible(False)
        status.on_click(self.tk, self.beside, self.flow.click_beside)
        self._build_sheet(m)
        self._build_card(m)
        self._build_toast(m)
        self._build_hint(m)

    def _build_sheet(self, m):
        tk, Gtk = self.tk, self.tk.Gtk
        self.sheet = self._add(Gtk.Revealer(halign=Gtk.Align.END, valign=Gtk.Align.CENTER))
        self.sheet.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.sheet.connect("notify::child-revealed", self._slid)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.add_css_class("yt-sheet")
        outer.set_size_request(m.sheet_w, -1)
        outer.set_margin_end(_px(SHEET_SIDE_U, m))
        self.sheet_title = _label(tk, "yt-row-name")
        self.sheet_title.set_max_width_chars(1)
        self.sheet_title.set_size_request(-1, _px(SHEET_HEAD_U, m))
        self.sheet_title.set_margin_start(_px(12, m))
        self.sheet_reason = _label(tk, "yt-row-kind")
        self.sheet_reason.set_wrap(True)
        self.sheet_reason.set_max_width_chars(1)
        self.sheet_reason.set_ellipsize(tk.Pango.EllipsizeMode.NONE)
        self.sheet_reason.set_size_request(-1, _px(SHEET_REASON_U, m))
        self.sheet_reason.set_margin_start(_px(12, m))
        self.tab_box = Gtk.Box(spacing=_px(4, m), homogeneous=True)
        self.tab_box.set_size_request(-1, _px(SHEET_TABS_U, m))
        self.tabs = []
        for i, title in enumerate(M.LINK_TABS):
            tab = Gtk.Box(valign=Gtk.Align.CENTER)
            tab.add_css_class("yt-tab")
            text = Gtk.Label(label=title)
            text.set_hexpand(True)
            tab.append(text)
            tab.set_size_request(-1, _px(SHEET_TABS_U - 8, m))
            status.on_click(tk, tab, lambda i=i: self.flow.choose_tab(i))
            self.tab_box.append(tab)
            self.tabs.append(tab)
        self.field = _label(tk, "yt-row-name", end=False)
        self.field.set_max_width_chars(1)
        self.field.set_size_request(-1, _px(SHEET_TABS_U, m))
        self.field.set_margin_start(_px(12, m))
        self.empty = _label(tk, "yt-row-kind")
        self.empty.set_wrap(True)
        self.empty.set_max_width_chars(1)
        self.empty.set_ellipsize(tk.Pango.EllipsizeMode.NONE)
        self.empty.set_size_request(-1, m.sheet_row_h)
        self.empty.set_margin_start(_px(12, m))
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.rows = [_Row(tk, m) for _ in range(sheet_fit(m, False))]
        for row in self.rows:
            self.list.append(row.widget)
        for w in (self.sheet_title, self.sheet_reason, self.tab_box, self.field, self.empty, self.list):
            outer.append(w)
        self.sheet.set_child(outer)
        self._pointer(self.list, lambda x, y: int(y) // m.sheet_row_h if y >= 0 else None, self.flow.click_row,
                      self.flow.hover_row)

    def _build_search(self, m):
        tk, Gtk = self.tk, self.tk.Gtk
        grid = search_grid(m)
        self.search = self._add(Gtk.Overlay())       # a click beside the results lands here; the strip stays free
        head = m.status.y + m.status.h
        self.search.set_margin_top(head)
        self.search.set_visible(False)
        self.typed = _label(tk, "yt-title", 0.5, end=False)
        self.typed.add_css_class("yt-search")
        self.found = _label(tk, "yt-info", 0.5)
        for label, rect in ((self.typed, m.title), (self.found, m.info)):
            label.set_halign(Gtk.Align.CENTER)
            label.set_valign(Gtk.Align.START)
            label.set_margin_top(max(0, rect.y - head))
            label.set_max_width_chars(1)
            label.set_size_request(rect.w, rect.h)
            self.search.add_overlay(label)
        self.grid = Gtk.Grid(halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        self.grid.set_margin_top(grid.top - head)
        self.grid.set_row_spacing(grid.gap)
        self.grid.set_column_spacing(grid.gap)
        self.grid.set_size_request(grid.cols * (grid.cell_w + grid.gap) - grid.gap, -1)
        self.cells = [_Cell(tk, m, grid) for _ in range(grid.cols * grid.rows)]
        for i, cell in enumerate(self.cells):
            self.grid.attach(cell.widget, i % grid.cols, i // grid.cols, 1, 1)
        self.search.add_overlay(self.grid)
        left = (m.width - (grid.cols * (grid.cell_w + grid.gap) - grid.gap)) // 2
        self._pointer(self.search, lambda x, y: cell_at(grid, x - left, y - (grid.top - head)), self.flow.click_cell,
                      self.flow.hover_cell, lambda at: self.flow.click_cell(at, options=True))

    def _build_card(self, m):
        tk, Gtk = self.tk, self.tk.Gtk
        self.card_box = self._add(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER,
                                          valign=Gtk.Align.CENTER))
        self.card_box.add_css_class("yt-card")
        self.card_box.set_size_request(_px(CARD_W_U, m), -1)
        self.card_box.set_visible(False)
        self.card_title = Gtk.Label(label="", xalign=0.5)
        self.card_title.add_css_class("yt-row-name")
        self.card_reason = Gtk.Label(label="", xalign=0.5)
        self.card_reason.add_css_class("yt-row-kind")
        for label in (self.card_title, self.card_reason):
            label.set_wrap(True)
            label.set_justify(Gtk.Justification.CENTER)
            label.set_max_width_chars(40)
            self.card_box.append(label)
        self.card_reason.set_margin_top(_px(8, m))
        self.card_buttons = Gtk.Box(spacing=_px(12, m), halign=Gtk.Align.CENTER)
        self.card_buttons.set_margin_top(_px(20, m))
        self.buttons = []
        for text, css in ((M.TEXT_TRY_AGAIN, "primary"), (M.TEXT_KEEP_WAITING, "primary"),
                          (M.TEXT_CHANGE_LINK, None), (M.TEXT_CLOSE, None)):
            b = self._button(text, css, lambda text=text: self._card_button(text))
            self.card_buttons.append(b)
            self.buttons.append((text, b))
        self.card_box.append(self.card_buttons)

    def _card_button(self, text):
        card = self.flow.card
        if card is not None and text in card.buttons:
            self.flow.press_button(card.buttons.index(text))

    def _button(self, text, css, fn):
        b = self.tk.Gtk.Box()
        b.add_css_class("yt-button")
        if css:
            b.add_css_class(css)
        b.append(self.tk.Gtk.Label(label=text))
        status.on_click(self.tk, b, fn)
        return b

    def _build_toast(self, m):
        Gtk = self.tk.Gtk
        self.toast_box = self._add(Gtk.Revealer(halign=Gtk.Align.CENTER, valign=Gtk.Align.END))
        self.toast_box.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        self.toast_box.set_margin_bottom(m.hint.h + _px(16, m))
        box = Gtk.Box(spacing=_px(16, m))
        box.add_css_class("yt-toast")
        self.toast_text = Gtk.Label(label="")
        self.toast_undo = self._button(M.TEXT_UNDO, "primary", self._toast_clicked)
        box.append(self.toast_text)
        box.append(self.toast_undo)
        self.toast_box.set_child(box)

    def _build_hint(self, m):
        Gtk = self.tk.Gtk
        self.hint_box = self._add(Gtk.Box(spacing=_px(28, m), halign=Gtk.Align.CENTER, valign=Gtk.Align.END))
        self.hint_box.add_css_class("yt-hint")
        self.hint_box.set_size_request(-1, m.hint.h)
        self.hint_box.set_can_target(False)
        self.hints = []
        for _ in range(6):
            part = Gtk.Box(spacing=_px(8, m), valign=Gtk.Align.CENTER)
            icon = status.Drawn(self.tk, m.hint_px + 2)
            text = Gtk.Label(label="")
            part.append(icon.widget)
            part.append(text)
            part.set_visible(False)
            self.hint_box.append(part)
            self.hints.append((part, icon, text))

    def _pointer(self, widget, place_of, click, hover, options=None):
        """Click, hover and wheel for a list whose rows are re-used: the place comes from the point, not from the row's
        widget. A sheet that opens under a resting pointer must not move the selection, so the first point only counts
        as where the pointer rests."""
        Gtk = self.tk.Gtk
        for button, fn in ((1, click), (3, options)):
            if fn is not None:
                g = Gtk.GestureClick()
                g.set_button(button)
                g.connect("released", lambda _g, _n, x, y, fn=fn: self._clicked(fn, place_of(x, y)))
                widget.add_controller(g)
        motion = Gtk.EventControllerMotion()

        def moved(_c, x, y):
            before, self.pointer = self.pointer, (x, y)
            at = place_of(x, y)
            if before is not None and before != (x, y) and at is not None:
                hover(at)
        motion.connect("motion", moved)
        widget.add_controller(motion)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._scrolled)
        widget.add_controller(scroll)

    def _clicked(self, fn, at):
        if at is not None or fn == self.flow.click_cell:
            self.pointer = None                      # what opens next lies under a resting pointer
            fn(at)

    def _scrolled(self, _c, _dx, dy):
        self.turned += dy
        if abs(self.turned) >= 1:                    # a touchpad sends many small steps
            step, self.turned = self.turned, 0.0
            self.flow.wheel(step)
        return True

    # ------------------------------------------------------------ painting

    def _free(self):
        for part in self.rows + self.cells:
            part.thumb.clear()

    def _slid(self, *_a):
        if not self.sheet.get_child_revealed() and not self.flow.pages:
            for row in self.rows:
                row.thumb.clear()

    def _slide(self, revealer, on):
        if revealer.get_reveal_child() != on:
            revealer.set_transition_duration(slide_ms(on, self.motion, self.speed))
            revealer.set_reveal_child(on)

    def _paint(self):
        flow = self.flow
        if not self.built:
            self._build()
        self.beside.set_visible(bool(flow.pages) or flow.card is not None)
        self._paint_sheet(flow)
        self._paint_search(flow)
        self._paint_card(flow)
        if flow.toast is None:
            self._end_toast_timer()
        else:
            self.toast_text.set_text(flow.toast.text)
            self.toast_undo.set_visible(flow.toast.button)
        self._slide(self.toast_box, flow.toast is not None)
        self._paint_hint(flow)

    def _paint_sheet(self, flow):
        page = flow.page
        if page is not None:                         # a sheet that slides out keeps what it showed
            self.sheet_title.set_markup(bold(page.title))
            self.tab_box.set_visible(bool(page.tabs))
            for tab, title in zip(self.tabs, page.tabs):
                _set_class(tab, "on", title == page.tab)
            self.sheet_reason.set_visible(bool(page.reason))
            self.sheet_reason.set_text(page.reason)
            self.field.set_visible(page.field is not None)
            if page.field is not None:
                self.field.set_markup(field_markup(page, self.colors))
            self.empty.set_visible(bool(page.empty) and (not page.items or page.field == ""))
            self.empty.set_text(page.empty)
            fit = flow.fit()
            shown = page.items[page.top:page.top + fit]
            for i, row in enumerate(self.rows):
                row.widget.set_visible(i < len(shown))
                if i < len(shown):
                    row.show(shown[i], page.top + i == page.index, self.host.picture)
                else:
                    row.thumb.clear()
            self.list.set_size_request(-1, fit * flow.metrics.sheet_row_h if page.tall and page.items else -1)
        self._slide(self.sheet, page is not None)

    def _paint_search(self, flow):
        s = flow.search
        self.search.set_visible(s is not None)
        if s is None:
            for cell in self.cells:
                cell.thumb.clear()
            return
        self.typed.set_text(s.text + "|" if s.text else M.TEXT_SEARCH)
        self.found.set_text(s.results[s.at].kind_word if s.at < len(s.results) else M.TEXT_NO_RESULTS)
        doc, games, apps = flow._doc(), flow._games(), flow._apps()
        first = s.top * search_grid(flow.metrics).cols
        for i, cell in enumerate(self.cells):
            at = first + i
            on = at < len(s.results)
            _set_class(cell.widget, "lifted", on and at == s.at)
            cell.widget.set_visible(on)              # only the last ones hide, so the others stay in place
            if on:
                r = s.results[at]
                cell.name.set_text(r.title)
                cell.thumb.show(thumb_for_spec(r.spec, games, apps, doc.tiles.get(r.tile_id)), self.host.picture)
            else:
                cell.thumb.clear()

    def _paint_card(self, flow):
        card = flow.card
        self.card_box.set_visible(card is not None)
        if card is None:
            return
        self.card_title.set_text(card.text)
        self.card_reason.set_text(card.reason)
        self.card_reason.set_visible(bool(card.reason))
        self.card_buttons.set_visible(bool(card.buttons))
        for text, b in self.buttons:
            b.set_visible(text in card.buttons)
            _set_class(b, "lifted", text in card.buttons and card.buttons.index(text) == card.at)

    def _paint_hint(self, flow):
        """The hints follow what is open here; on the home screen they are what app.py asked for (Move has its own)."""
        context, off = flow.context(), flow.hint_off()
        if context == CONTEXT_HOME:
            context = self.asked if self.asked == glyphs.CONTEXT_MOVE else CONTEXT_HOME
            off = self.off
        now = (flow.hint_context(context), flow.source, off)
        if now == self.hinted:
            return
        self.hinted = now
        parts = hint_parts(*now)
        for i, (part, icon, text) in enumerate(self.hints):
            part.set_visible(i < len(parts))
            if i < len(parts):
                steps, words = parts[i]
                icon.widget.set_visible(steps is not None)
                if steps is not None:
                    icon.set(steps)
                text.set_markup(words)
