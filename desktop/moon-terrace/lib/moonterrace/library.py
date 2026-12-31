"""Games found on the computer: one list from the three sources, its cache, duplicate removal and new-game marks.

Design 5.2 item 6, 5.3 and 10.1. Pure: standard library only, no GTK. The store details live in stores.py; this file
knows only the neutral sources of `model`. Menu entries are read with the dock's own pure readers
(yutudock.apps, yutudock.launch), imported inside the functions that need them. Writes nothing but its cache;
watches nothing (app.py owns the watches, only while the menu is shown); runs no program.
"""

import collections
import datetime
import json
import os
import shutil
import tempfile

from . import model
from . import stores

CACHE_VERSION = 1
MAX_MENU_FILES = 5000                        # entries looked at per menu folder, its sub-folders included
MAX_MENU_DEPTH = 8                           # sub-folder levels below a menu folder
MAX_WINDOW = 256
# keys of games seen before and missing from the latest scan (a second disk not mounted, a list cut short, a source
# that failed), kept in the cache so a game that comes back is not new; the most recently missed first
MAX_GONE = 2 * model.MAX_LIBRARY_GAMES


def _env(environ):
    return os.environ if environ is None else environ


def _dock():
    """(yutudock.apps, yutudock.launch), or (None, None) when the dock's package is not on the path."""
    try:
        from yutudock import apps as dock_apps
        from yutudock import launch as dock_launch
    except ImportError:
        return None, None
    return dock_apps, dock_launch


# ---------------------------------------------------------------- menu entries (5.3 row 3)

def menu_dirs(environ=None):
    """The dock's menu entry folders, then the sandbox export folders not already among them."""
    dock_apps, _l = _dock()
    out = list(dock_apps.app_dirs(_env(environ))) if dock_apps else []
    for d in stores.extra_menu_dirs(environ):
        if d not in out:
            out.append(d)
    return out


def _parse_entry(path, dock_apps):
    text = stores.read_text(path, model.MAX_SMALL_FILE_BYTES, follow=True)
    if text is None:
        return None
    entry = dock_apps.parse_desktop(text)
    return entry or None


def _menu_files(root, want=None):
    """(menu id, path) of the menu entries in one menu folder and its sub-folders, with the dock's ids (sub-folders
    join with "-", so applications/sub/chess.desktop is "sub-chess"). A folder's own files A to Z come before its
    sub-folders A to Z; links to folders are never followed; at most MAX_MENU_DEPTH levels and MAX_MENU_FILES
    entries. With `want`, only the sub-folders that can hold that id are opened and only that id is given."""
    out, todo = [], collections.deque([(root, "", 0)])
    seen = 0
    while todo and len(out) < MAX_MENU_FILES:
        folder, prefix, depth = todo.popleft()
        files, subs = [], []
        try:
            with os.scandir(folder) as it:
                for e in it:
                    seen += 1
                    if seen > MAX_MENU_FILES * 4:
                        break                # a hostile folder: stop reading names
                    name = e.name
                    if name.endswith(".desktop"):
                        files.append(name)
                    elif depth < MAX_MENU_DEPTH:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                subs.append(name)
                        except OSError:
                            pass
        except OSError:
            continue
        for name in sorted(files):
            app_id = prefix + name[:-len(".desktop")]
            if want is None or app_id == want:
                out.append((app_id, os.path.join(folder, name)))
                if len(out) >= MAX_MENU_FILES:
                    break
        for name in sorted(subs):
            sub = prefix + name + "-"
            if want is None or want.startswith(sub):
                todo.append((os.path.join(folder, name), sub, depth + 1))
    return out


def find_menu_entry(app_id, environ=None):
    """(path, {key: value}) of a menu entry with the dock's id (sub-folders join with "-"; the first folder wins),
    or None."""
    dock_apps, _l = _dock()
    if dock_apps is None or not model.valid_app_id(app_id):
        return None
    for d in menu_dirs(environ):
        path = os.path.join(d, app_id + ".desktop")
        if not os.path.lexists(path):
            if "-" not in app_id:
                continue
            found = _menu_files(d, want=app_id)
            if not found:
                continue
            path = found[0][1]
        entry = _parse_entry(path, dock_apps)
        return (path, entry) if entry else None
    return None


def menu_exec_argv(entry, path=""):
    """The program and arguments of a menu entry's Exec (the dock's rules), or None."""
    _a, dock_launch = _dock()
    if dock_launch is None or not isinstance(entry, dict):
        return None
    argv = dock_launch.exec_argv(entry, path)
    if not argv or argv[0].startswith("-"):
        return None
    return argv


def _clean_field(text, limit):
    if not isinstance(text, str) or len(text) > limit or model._CONTROL.search(text):
        return ""
    return text


def find_menu_games(environ=None):
    """Shown menu entries whose Categories hold Game and that the menu can start, minus store duplicates and Yutu's
    own starter apps."""
    from . import launch                     # it imports this module when it needs it
    dock_apps, dock_launch = _dock()
    if dock_apps is None:
        return []
    env = _env(environ)
    path_var = env.get("PATH") or ""

    def which(prog):
        return shutil.which(prog, path=path_var)

    own = frozenset(fixed for _role, fixed, _cat in model.STARTER_APPS if fixed)
    games, taken = [], set()
    for d in menu_dirs(environ):
        for app_id, path in _menu_files(d):
            if app_id in taken or not model.valid_app_id(app_id):
                continue
            taken.add(app_id)                # the first folder that has an id wins, as in the dock
            entry = _parse_entry(path, dock_apps)
            if not entry or "Game" not in dock_apps._list(entry.get("Categories", "")):
                continue
            if app_id in own or stores.is_duplicate_entry(app_id, entry, path):
                continue
            app = dock_apps.App(app_id, entry, path)
            if not dock_apps.shown(app, which=which) or launch.menu_game_argv(menu_exec_argv(entry, path))[0] is None:
                continue                     # what the menu would refuse to start (a shell line) stays with the apps
            games.append(model.Game(key=model.game_key(model.SOURCE_MENU, "", app_id), source=model.SOURCE_MENU,
                                    runner="", ref=app_id, title=model.clean_title(app.name) or app_id,
                                    icon=_clean_field(app.icon, model.MAX_PATH),
                                    window=_clean_field(app.wmclass, MAX_WINDOW)))
            if len(games) >= model.MAX_LIBRARY_GAMES:
                return games
    return games


# ---------------------------------------------------------------- one list

def dedupe(games):
    """One game per key; the first one wins (client, then launcher, then menu)."""
    out, seen = [], set()
    for g in games:
        if g.key not in seen:
            seen.add(g.key)
            out.append(g)
    return out


def sort_recent(games):
    """Last played first, then title A to Z, then key."""
    return sorted(games, key=lambda g: (-int(g.last_played or 0), g.title.casefold(), g.key))


def read_all(environ=None):
    """Every game of the three sources, duplicates removed, most recent first, at most MAX_LIBRARY_GAMES.
    A source that fails gives no games; it never stops the others."""
    found = []
    for source in (stores.find_client_games, stores.find_launcher_games, find_menu_games):
        try:
            found.extend(source(environ))
        except Exception:                    # hostile data must never stop the menu; the source counts as empty
            continue
    return sort_recent(dedupe(found))[:model.MAX_LIBRARY_GAMES]


def index(games):
    return {g.key: g for g in games}


# ---------------------------------------------------------------- the cache (~/.cache/yutu/terrace/library.json)

def _game_from(obj):
    if not isinstance(obj, dict):
        return None
    source, runner, ref = obj.get("source"), obj.get("runner", ""), obj.get("ref")
    if not model.valid_ref(source, runner, ref):
        return None
    key = model.game_key(source, runner, ref)
    if obj.get("key") != key:
        return None
    title = model.clean_title(obj.get("title"))
    played = obj.get("last_played", 0)
    if not title or isinstance(played, bool) or not isinstance(played, int) or not 0 <= played < (1 << 40):
        return None
    hint = obj.get("hint", "")
    if not isinstance(hint, str) or len(hint) > model.MAX_HINT:
        return None
    return model.Game(key=key, source=source, runner=runner, ref=ref, title=title, last_played=played,
                      never=obj.get("never") is True and not played,
                      icon=_clean_field(obj.get("icon", ""), model.MAX_PATH),
                      window=_clean_field(obj.get("window", ""), MAX_WINDOW), hint=hint)


def _read_cache(environ):
    """(games, gone keys) of the cache, or None when it is missing or broken. Bad entries are left out; a cache
    written before "gone" existed has none."""
    data = stores.read_json(model.library_cache_path(environ), model.MAX_LIST_FILE_BYTES)
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION or not isinstance(data.get("games"), list):
        return None
    out = []
    for obj in data["games"][:model.MAX_LIBRARY_GAMES]:
        g = _game_from(obj)
        if g is not None:
            out.append(g)
    gone = data.get("gone")
    return dedupe(out), _clean_gone(gone if isinstance(gone, list) else ())


def _clean_gone(keys):
    out, seen = [], set()
    for k in keys:
        if len(out) >= MAX_GONE:
            break
        if isinstance(k, str) and k not in seen and model.parse_game_key(k) is not None:
            seen.add(k)
            out.append(k)
    return out


def load_cache(environ=None):
    """The cached list, or None when it is missing or broken. Bad entries are left out."""
    got = _read_cache(environ)
    return None if got is None else got[0]


def save_cache(games, environ=None, gone=()):
    """Writes the list atomically (temporary file in the same folder, then os.replace). Raises OSError. `gone`:
    keys of games seen before and missing now (at most MAX_GONE), so they do not count as new when they return."""
    path = model.library_cache_path(environ)
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    data = {"version": CACHE_VERSION, "games": [dict(g._asdict()) for g in list(games)[:model.MAX_LIBRARY_GAMES]],
            "gone": _clean_gone(gone)}
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".library-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def refresh(environ=None):
    """Reads every source, compares with the cache and saves the new list when it changed. With no usable cache
    the scan is the baseline and no game counts as new (a wiped cache must never flood the Play row). A game counts
    as new only when no earlier scan saw it: games missing from one scan (a disk mounted late, a list cut short, a
    source that failed) are kept as "gone" keys, so their return floods nothing either."""
    games = read_all(environ)
    cached = _read_cache(environ)
    if cached is None:
        new, baseline, old, old_gone, gone = (), True, None, None, []
    else:
        old, old_gone = cached
        known = set(g.key for g in old)
        known.update(old_gone)
        new, baseline = tuple(g for g in games if g.key not in known), False
        now = set(g.key for g in games)
        gone = _clean_gone([g.key for g in old if g.key not in now] + [k for k in old_gone if k not in now])
    if cached is None or list(old) != list(games) or old_gone != gone:
        try:
            save_cache(games, environ, gone)
        except OSError:
            pass                             # the next show tries again; the list itself is still good
    return model.Scan(games=tuple(games), new=new, baseline=baseline)


# ---------------------------------------------------------------- re-reads while shown (5.3 "When it reads")

EVENT_CREATED = "created"
EVENT_MOVED = "moved"


class ReadGate(object):
    """Decides whether one file event is worth a library re-read. Only create and move-in events of a record whose
    game is not known yet; each record at most once (a download that rewrites its record keeps the menu asleep);
    at most one re-read per `min_gap_s`. No clock and no timer inside: the caller passes `now`."""

    def __init__(self, min_gap_s=model.REREAD_MIN_S):
        self.min_gap_s = float(min_gap_s)
        self._last = None
        self._asked = set()

    def want(self, event, path, known_keys, now):
        if event not in (EVENT_CREATED, EVENT_MOVED):
            return False
        key = stores.record_key(path)
        if key is None or key in known_keys or key in self._asked:
            return False
        if self._last is not None and 0 <= now - self._last < self.min_gap_s:
            return False
        self._last = now
        if len(self._asked) >= model.MAX_LIBRARY_GAMES:
            self._asked.clear()
        self._asked.add(key)
        return True


# ---------------------------------------------------------------- the info line (3.1)

def last_played_words(then, now, never=False):
    """"Last played today / yesterday / N days ago / N weeks ago / N months ago / over a year ago", counted in
    calendar days of local time. When `then` is 0 (not known): "Not played yet" if the store says so (`never`), else
    only "Game"."""
    unknown = model.TEXT_NOT_PLAYED if never else model.KIND_WORDS[model.KIND_GAME]
    try:
        then, now = int(then or 0), int(now)
    except (TypeError, ValueError):
        return unknown
    if then <= 0:
        return unknown
    try:
        days = (datetime.date.fromtimestamp(now) - datetime.date.fromtimestamp(then)).days
    except (OverflowError, OSError, ValueError):
        return unknown
    if days <= 0:
        words = model.TEXT_TODAY
    elif days == 1:
        words = model.TEXT_YESTERDAY
    elif days <= 13:
        words = model.TEXT_DAYS_AGO % days
    elif days < 63:
        words = model.TEXT_WEEKS_AGO % (days // 7)
    elif days < 365:
        words = model.TEXT_MONTHS_AGO % min(11, max(2, days // 30))
    else:
        words = model.TEXT_OVER_A_YEAR
    return model.TEXT_LAST_PLAYED % words

