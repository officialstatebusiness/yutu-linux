"""The only file with store details: folders, links, app ids and the small reader for the store client's text files.

Design 5.3, 5.4, 5.6 and 10.1. Every other module reaches the stores through the neutral functions below and the
neutral source codes of `model` ("client", "launcher" with runner a, b, c or side, "menu"). Pure: standard library
only, no GTK. Reads only the store client's folders, the launcher's folders and the sandbox export folders; writes
nothing, runs nothing, never touches the network. Every file is treated as hostile: size-capped, decoded with
errors replaced, parsed tolerantly; a bad file is the same as a missing one.
"""

import hashlib
import json
import os
import re
import stat

from . import model

# ---------------------------------------------------------------- the store client (5.3 row 1)

CLIENT_PROGRAM = "steam"
CLIENT_SANDBOX_ID = "com.valvesoftware.Steam"
CLIENT_DIR_NAME = "Steam"                    # under the data home, and inside the sandbox folder
CLIENT_HOME_LINK = (".steam", "steam")       # a link to the folder above
CLIENT_LINK = "steam://rungameid/%s"
CLIENT_APPS_DIR = "steamapps"
CLIENT_LIBRARY_LIST = "libraryfolders.vdf"
CLIENT_MANIFEST = re.compile(r"^appmanifest_([0-9]{1,20})\.acf$")
CLIENT_MANIFEST_NAME = "appmanifest_%s.acf"
CLIENT_ACCOUNTS_DIR = "userdata"
CLIENT_LOCAL_CONFIG = ("config", "localconfig.vdf")
# where the last-played times sit inside localconfig.vdf (keys compared without case)
CLIENT_LAST_PLAYED_PATH = ("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
CLIENT_LAST_PLAYED_KEY = "LastPlayed"
CLIENT_STATE_KEY = "AppState"
CLIENT_INSTALLED_FLAG = 4                    # StateFlags & 4
# names of the client's own tools (5.3): skipped, never shown as games
TOOL_PREFIXES = ("Proton", "Steam Linux Runtime", "Steamworks Common")
CLIENT_WINDOW = "steam_app_%s"
CLIENT_OWNER_ART = ("config", "grid", "%sp.png")
CLIENT_CACHE_NEW = ("appcache", "librarycache", "%s", "library_600x900.jpg")
CLIENT_CACHE_OLD = ("appcache", "librarycache", "%s_library_600x900.jpg")
CLIENT_OWN_ENTRIES = ("steam", CLIENT_SANDBOX_ID)
MAX_LIBRARY_FOLDERS = 32
MAX_ACCOUNTS = 16

# ---------------------------------------------------------------- the launcher (5.3 row 2)

LAUNCHER_PROGRAM = "heroic"
LAUNCHER_SANDBOX_ID = "com.heroicgameslauncher.hgl"
LAUNCHER_DIR_NAME = "heroic"                 # under the config home, and inside the sandbox folder
LAUNCHER_FLAGS = ("--no-gui", "--no-sandbox")
LAUNCHER_LINK = "heroic://launch?appName=%s&runner=%s"
# neutral runner code -> (the launcher's runner word, installed list, title cache or "")
LAUNCHER_RUNNERS = {
    "a": ("legendary", os.path.join("legendaryConfig", "legendary", "installed.json"),
          os.path.join("store_cache", "legendary_library.json")),
    "b": ("gog", os.path.join("gog_store", "installed.json"), os.path.join("store_cache", "gog_library.json")),
    "c": ("nile", os.path.join("nile_config", "nile", "installed.json"),
          os.path.join("store_cache", "nile_library.json")),
    "side": ("sideload", os.path.join("sideload_apps", "library.json"), ""),
}
LAUNCHER_IMAGES = "images-cache"
LAUNCHER_OWN_ENTRIES = (LAUNCHER_SANDBOX_ID, "heroic")
MAX_LIST_ITEMS = 20000

# the compatibility-tool manager Yutu sets up beside the stores (tea/bin/yutu-stores): an app, not a game
OTHER_STORE_APPS = ("net.davidotek.pupgui2",)

# links in a menu entry's Exec that mean "a store's own shortcut" (duplicates of a store game)
_DUPLICATE_EXEC = re.compile(r"steam://rungameid/|heroic://launch", re.IGNORECASE)

# ---------------------------------------------------------------- the sandbox export folders (5.3 row 3)

SANDBOX_USER_EXPORTS = ("flatpak", "exports", "share")           # under the data home
SYSTEM_EXPORT_ROOT = "/var/lib/flatpak"                          # tests point this at a temporary folder
SANDBOX_PROGRAM = "flatpak"


# ---------------------------------------------------------------- small helpers

def _env(environ):
    return os.environ if environ is None else environ


def _home(environ):
    home = _env(environ).get("HOME") or ""
    return home if os.path.isabs(home) and model.valid_place(os.path.normpath(home)) else None


def _isdir(path):
    try:
        return stat.S_ISDIR(os.stat(path).st_mode)
    except (OSError, ValueError):
        return False


def _real(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def read_text(path, limit=model.MAX_SMALL_FILE_BYTES, follow=False):
    """The text of a regular file of at most `limit` bytes, or None. The last part of the path is never followed as
    a link unless `follow` (menu entries in the export folders are links). Never blocks on a pipe, never raises."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    if not follow:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError, TypeError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        # one buffer of the file's size plus one byte (a file that grew past it is seen), read in place: the
        # bytes are held once, not once in pieces and again joined
        buf = bytearray(st.st_size + 1)
        view = memoryview(buf)
        got = 0
        try:
            while got < len(buf):
                n = os.readv(fd, [view[got:got + (1 << 20)]])
                if n <= 0:
                    break
                got += n
        finally:
            view.release()
        if got > st.st_size:
            return None                      # it grew while being read: read it again next time
        del buf[got:]
        return buf.decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        os.close(fd)


# Values one JSON file may hold. A parsed value costs 70 to 210 bytes (an empty record, a key and a number), so a
# 32 MiB file of tiny values would need about 1 GB, far past the menu's MemoryMax of 400M (10.1). 500000 is about
# 100 MB at worst and many times what the launcher's lists and caches or the library cache hold.
MAX_JSON_VALUES = 500000


def read_json(path, limit=model.MAX_LIST_FILE_BYTES):
    """The parsed JSON of a file, or None (missing, too big, more than MAX_JSON_VALUES values, broken)."""
    text = read_text(path, limit)
    if text is None:
        return None
    # each value after the first of a list or a record follows a comma, so this bounds the values (commas inside
    # texts only raise it); counting is cheap, and a file past it is turned away before it is parsed
    if text.count(",") + text.count("{") + text.count("[") > MAX_JSON_VALUES:
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


# Parsed results of the two big files (an account's localconfig.vdf, the launcher's title caches), kept while the
# file is unchanged so a scan at each show stays inside its budget. At most _MEMO_MAX files; cleared when full.
_MEMO = {}
_MEMO_MAX = 32


def _memo(path, limit, build):
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _MEMO.get(path)
    if hit is not None and hit[0] == sig:
        return hit[1]
    value = build(path, limit)
    if len(_MEMO) >= _MEMO_MAX:
        _MEMO.clear()
    _MEMO[path] = (sig, value)
    return value


# ---------------------------------------------------------------- the client's text files (key-values)

# One token per match and no repeated group anywhere: a pattern that repeats a group keeps a back-tracking mark per
# repeat (about 160 bytes for each character of one quoted text, gigabytes for one hostile file), while a repeated
# character class costs nothing. Groups: 1 a quoted text without a backslash, 2 a brace, 3 a comment, 4 a bare word,
# 5 the opening quote of a text that holds a backslash or never closes (finished by _closing_quote).
_TOKEN = re.compile(r'\s*(?:"([^"\\]*)"|([{}])|(//)[^\n]*|([^\s"{}]+)|("))')
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}
MAX_DEPTH = 32
MAX_KV_VALUE = 65536                         # characters of one quoted text; a longer one reads as ""
MAX_KV_ITEMS = 250000                        # keys kept from one file; past it the file counts as broken (memory)
MAX_KV_TOKENS = 4 * MAX_KV_ITEMS             # tokens read from one file; past it the file counts as broken (time)


def _unescape(text):
    if "\\" not in text:
        return text
    return _ESCAPE.sub(lambda m: _ESCAPES.get(m.group(1), m.group(1)), text)


def _closing_quote(text, start, budget):
    """(index of the quote that closes a quoted text whose first character is at `start`, quotes looked at). A quote
    closes when the run of backslashes just before it is even. The index is -1 when none closes it within `budget`
    quotes. Linear, at the speed of str.find."""
    j, steps = start, 0
    while steps < budget:
        steps += 1
        q = text.find('"', j)
        if q < 0:
            return -1, steps
        run = text[j:q]
        if (len(run) - len(run.rstrip("\\"))) % 2 == 0:
            return q, steps
        j = q + 1
    return -1, steps


def parse_keyvalues(text):
    """The client's nested "key" "value" / "key" { ... } text -> dict. The first of two equal keys wins. Nesting
    at most MAX_DEPTH. {} for anything broken or truncated (unclosed or extra braces, a key without a value, an
    unclosed quote, too deep, more than MAX_KV_ITEMS keys or MAX_KV_TOKENS tokens, not text). Never raises. Memory
    stays near the size of the text and the dict it returns, however the text is built."""
    if not isinstance(text, str):
        return {}
    return _parse(text, 0, False) or {}


def _parse(text, pos, block):
    """The reader behind parse_keyvalues, from `pos`. With `block`, `pos` is just inside an opening brace and the
    reading ends at the brace that closes it. The dict, or None for anything broken."""
    root = {}
    stack = [root]
    key = None
    items = tokens = 0
    match = _TOKEN.match
    while True:
        m = match(text, pos)
        if m is None:
            break                            # nothing but white space is left
        pos = m.end()
        tokens += 1
        if tokens > MAX_KV_TOKENS:
            return None
        kind = m.lastindex
        if kind == 2:
            if m.group(2) == "{":
                if key is None or len(stack) > MAX_DEPTH:
                    return None
                child = {}
                cur = stack[-1]
                if key not in cur:
                    cur[key] = child
                    items += 1
                    if items > MAX_KV_ITEMS:
                        return None
                stack.append(child)
                key = None
            else:
                if key is not None:
                    return None
                if len(stack) == 1:
                    return root if block else None
                stack.pop()
            continue
        if kind == 1:
            word = m.group(1)
        elif kind == 4:
            word = m.group(4)
            if word.startswith("[") and word.endswith("]"):
                continue                     # a platform condition such as [$LINUX]: ignored
        elif kind == 5:
            q, steps = _closing_quote(text, pos, MAX_KV_TOKENS - tokens + 1)
            tokens += steps - 1              # each escaped quote costs as much as a token
            if q < 0:
                return None                  # a quote that never closes (the file was cut short), or far too many
            word = _unescape(text[pos:q]) if q - pos <= MAX_KV_VALUE else ""
            pos = q + 1
        else:
            continue                         # a comment
        if len(word) > MAX_KV_VALUE:
            word = ""
        if key is None:
            key = word
        else:
            cur = stack[-1]
            if key not in cur:
                cur[key] = word
                items += 1
                if items > MAX_KV_ITEMS:
                    return None
            key = None
    if block or (pos < len(text) and not text[pos:].isspace()):
        return None                          # a block that never closes, or something no token can be
    if key is not None or len(stack) != 1:
        return None
    return root


_OPEN_BRACE = re.compile(r"\s*\{")
MAX_PATH_TRIES = 1000                        # places looked at for one part of a path before giving up


def find_block(text, path):
    """The dict at `path` (keys compared without case) of the client's text, reading only that block: the account
    config is megabytes, almost all of it other sections, and reading all of it costs about 30 ms a megabyte.
    Each part is the next place after the last where the quoted key opens a block. {} when the path is not there,
    the block is broken, or the text is not text. Never raises."""
    if not isinstance(text, str) or not path:
        return {}
    low = text.lower()
    if len(low) != len(text):
        return _walk(parse_keyvalues(text), path)    # lower case changed the length: places would not match
    pos = 0
    for part in path:
        needle = '"%s"' % part.lower()
        for _try in range(MAX_PATH_TRIES):
            i = low.find(needle, pos)
            if i < 0:
                return {}
            m = _OPEN_BRACE.match(text, i + len(needle))
            if m:
                pos = m.end()
                break
            pos = i + 1
        else:
            return {}
    return _parse(text, pos, True) or {}


def _walk(node, path):
    for part in path:
        node = _get(node, part)
    return node if isinstance(node, dict) else {}


def _get(d, name):
    """d[name], comparing keys without case (the client writes "apps" and "Apps")."""
    if not isinstance(d, dict):
        return None
    if name in d:
        return d[name]
    low = name.lower()
    for k, v in d.items():
        if k.lower() == low:
            return v
    return None


def _int(value, lo=0, hi=1 << 40):
    try:
        n = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return n if lo <= n < hi else None


# ---------------------------------------------------------------- the client's folders

def client_roots(environ=None):
    """The client's data folders that exist, each once: (path, sandboxed). The native one first."""
    home = _home(environ)
    if home is None:
        return []
    sandbox = os.path.join(home, ".var", "app", CLIENT_SANDBOX_ID)
    cands = [(os.path.join(model.data_home(environ), CLIENT_DIR_NAME), False),
             (os.path.join(home, *CLIENT_HOME_LINK), False),
             (os.path.join(sandbox, "data", CLIENT_DIR_NAME), True),
             (os.path.join(sandbox, ".local", "share", CLIENT_DIR_NAME), True)]
    out, seen = [], set()
    for path, boxed in cands:
        if not _isdir(path):
            continue
        real = _real(path)
        if real in seen:
            continue
        seen.add(real)
        out.append((path, boxed))
    return out


def _library_folders(root):
    """The root itself, then each folder its library list names (full normal paths only), at most 32."""
    out, seen = [], set()

    def add(p):
        if len(out) >= MAX_LIBRARY_FOLDERS or not model.valid_place(p) or not _isdir(p):
            return
        real = _real(p)
        if real not in seen:
            seen.add(real)
            out.append(p)

    add(os.path.normpath(root))
    kv = parse_keyvalues(read_text(os.path.join(root, CLIENT_APPS_DIR, CLIENT_LIBRARY_LIST)))
    top = _get(kv, "libraryfolders")
    if isinstance(top, dict):
        for k, v in top.items():
            if isinstance(v, dict):
                p = _get(v, "path")
            elif k.isdigit():
                p = v                        # the older list: "1" "/path"
            else:
                continue
            if isinstance(p, str):
                add(p)
    return out


def _accounts(root):
    """Account folders under userdata (digits only), A to Z, at most 16."""
    base = os.path.join(root, CLIENT_ACCOUNTS_DIR)
    try:
        names = sorted(e.name for e in os.scandir(base) if e.name.isdigit() and len(e.name) <= 20
                       and e.is_dir(follow_symlinks=False))
    except OSError:
        return []
    return [os.path.join(base, n) for n in names[:MAX_ACCOUNTS]]


def _build_last_played(path, limit):
    out = {}
    node = find_block(read_text(path, limit), CLIENT_LAST_PLAYED_PATH)
    if isinstance(node, dict):
        for app_id, data in node.items():
            if app_id.isdigit() and isinstance(data, dict):
                t = _int(_get(data, CLIENT_LAST_PLAYED_KEY))
                if t:
                    out[app_id] = t
    return out


def _last_played(root):
    out = {}
    for acct in _accounts(root):
        path = os.path.join(acct, *CLIENT_LOCAL_CONFIG)
        times = _memo(path, model.MAX_LIST_FILE_BYTES, _build_last_played) or {}
        for k, t in times.items():
            if t > out.get(k, 0):
                out[k] = t
    return out


def is_tool(name):
    return any(name.startswith(p) for p in TOOL_PREFIXES)


def _read_manifest(path, app_id):
    """(title) of an installed game's record, or None (not installed, a tool, broken, or another id)."""
    state = _get(parse_keyvalues(read_text(path)), CLIENT_STATE_KEY)
    if not isinstance(state, dict):
        return None
    own = _get(state, "appid")
    if own is not None and str(own).strip() != app_id:
        return None
    flags = _int(_get(state, "StateFlags"), 0, 1 << 32)
    if flags is None or not flags & CLIENT_INSTALLED_FLAG:
        return None
    name = _get(state, "name")
    if not isinstance(name, str) or not name.strip():
        name = _get(state, "installdir")
    if not isinstance(name, str) or is_tool(name.strip()):
        return None
    title = model.clean_title(name)
    return title or None


def find_client_games(environ=None):
    """Installed games of every library folder of every client folder (state flag 4, tools skipped)."""
    games, seen = [], set()
    for root, _boxed in client_roots(environ):
        played = _last_played(root)
        for folder in _library_folders(root):
            apps = os.path.join(folder, CLIENT_APPS_DIR)
            try:
                entries = sorted(os.scandir(apps), key=lambda e: e.name)
            except OSError:
                continue
            for e in entries:
                if len(games) >= model.MAX_LIBRARY_GAMES:
                    return games
                m = CLIENT_MANIFEST.match(e.name)
                if not m or m.group(1) in seen:
                    continue
                try:
                    if not e.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                app_id = m.group(1)
                title = _read_manifest(e.path, app_id)
                if title is None:
                    continue
                seen.add(app_id)
                games.append(model.Game(key=model.game_key(model.SOURCE_CLIENT, "", app_id),
                                        source=model.SOURCE_CLIENT, runner="", ref=app_id, title=title,
                                        last_played=played.get(app_id, 0),
                                        never=bool(played) and app_id not in played))
    return games


# ---------------------------------------------------------------- the launcher's folders

def launcher_roots(environ=None):
    """The launcher's config folders that exist, each once: (path, sandboxed). The sandboxed one first."""
    home = _home(environ)
    if home is None:
        return []
    cands = [(os.path.join(home, ".var", "app", LAUNCHER_SANDBOX_ID, "config", LAUNCHER_DIR_NAME), True),
             (os.path.join(model.config_home(environ), LAUNCHER_DIR_NAME), False)]
    out, seen = [], set()
    for path, boxed in cands:
        if _isdir(path):
            real = _real(path)
            if real not in seen:
                seen.add(real)
                out.append((path, boxed))
    return out


def _items(data):
    """The records of one of the launcher's lists: (ref from a dict key or "", record) pairs, at most 20000."""
    if isinstance(data, dict):
        for name in ("installed", "games", "library"):
            if isinstance(data.get(name), list):
                data = data[name]
                break
    out = []
    if isinstance(data, list):
        for v in data[:MAX_LIST_ITEMS]:
            if isinstance(v, dict):
                out.append(("", v))
    elif isinstance(data, dict):
        for k, v in list(data.items())[:MAX_LIST_ITEMS]:
            if isinstance(v, dict):
                out.append((k, v))
    return out


def _ref_of(key, rec):
    for name in ("app_name", "appName", "id"):
        v = rec.get(name)
        if isinstance(v, str) and v:
            return v
    return key


def _art(rec):
    """Up to two picture addresses of a record (tall art first), only http or https."""
    urls = []
    for name in ("art_square", "art_cover"):
        v = rec.get(name)
        if isinstance(v, str) and model.valid_web(v) and v not in urls:
            urls.append(v)
    return urls


def _build_titles(path, limit):
    out = {}
    for key, rec in _items(read_json(path, limit)):
        ref = _ref_of(key, rec)
        if model.valid_game_id(ref) and ref not in out:
            out[ref] = (model.clean_title(rec.get("title")), tuple(_art(rec)))
    return out


def _hint(urls):
    text = ""
    for u in urls:
        nxt = u if not text else text + "\n" + u
        if len(nxt) > model.MAX_HINT:
            break
        text = nxt
    return text


def _folder_title(rec, ref):
    """The name of the folder a game is installed in, for a game its lists have no title for; "" when that is only
    its store id again."""
    for key in ("install_path", "path", "folder_name"):
        path = rec.get(key)
        if isinstance(path, str) and path.strip("/"):
            name = model.clean_title(os.path.basename(path.rstrip("/")))
            return name if name.casefold() != ref.casefold() else ""
    return ""


def find_launcher_games(environ=None):
    """Games in the launcher's four installed lists, titles from its title caches. A game without a title is called
    after its folder until a later scan finds its name; never after its store id, which is a number or a code."""
    games, seen = [], set()
    for root, _boxed in launcher_roots(environ):
        for runner in model.RUNNERS:
            _word, listed, cache = LAUNCHER_RUNNERS[runner]
            records = _items(read_json(os.path.join(root, listed)))
            if not records:
                continue
            titles = _memo(os.path.join(root, cache), model.MAX_LIST_FILE_BYTES, _build_titles) if cache else None
            titles = titles or {}
            for key, rec in records:
                if len(games) >= model.MAX_LIBRARY_GAMES:
                    return games
                if rec.get("is_dlc") is True:
                    continue
                ref = _ref_of(key, rec)
                if not model.valid_game_id(ref):
                    continue
                gkey = model.game_key(model.SOURCE_LAUNCHER, runner, ref)
                if gkey in seen:
                    continue
                cached = titles.get(ref, ("", ()))
                title = model.clean_title(rec.get("title")) or cached[0]
                title = title or _folder_title(rec, ref) or model.TEXT_UNNAMED_GAME
                urls = _art(rec) or list(cached[1])
                seen.add(gkey)
                games.append(model.Game(key=gkey, source=model.SOURCE_LAUNCHER, runner=runner, ref=ref,
                                        title=title, hint=_hint(urls)))
    return games


# ---------------------------------------------------------------- menu entries

def extra_menu_dirs(environ=None):
    """The sandbox export folders of menu entries (the dock's scanner follows XDG_DATA_DIRS only)."""
    return [os.path.join(model.data_home(environ), *SANDBOX_USER_EXPORTS + ("applications",)),
            os.path.join(SYSTEM_EXPORT_ROOT, "exports", "share", "applications")]


def extra_icon_dirs(environ=None):
    return [os.path.join(model.data_home(environ), *SANDBOX_USER_EXPORTS + ("icons",)),
            os.path.join(SYSTEM_EXPORT_ROOT, "exports", "share", "icons")]


def is_duplicate_entry(app_id, entry, path=""):
    """True for a menu entry that is not a game of its own: a store's game link or a shortcut the launcher wrote
    (5.3 "Duplicates"), or the store apps themselves."""
    if app_id in CLIENT_OWN_ENTRIES or app_id in LAUNCHER_OWN_ENTRIES or app_id in OTHER_STORE_APPS:
        return True
    if not isinstance(entry, dict):
        return False
    text = entry.get("Exec")
    return isinstance(text, str) and bool(_DUPLICATE_EXEC.search(text))


# ---------------------------------------------------------------- starting a store game (5.6)

def _client_boxed_only(environ):
    roots = client_roots(environ)
    return bool(roots) and all(boxed for _p, boxed in roots)


def _launcher_native_only(environ):
    roots = launcher_roots(environ)
    return bool(roots) and not any(boxed for _p, boxed in roots)


def launch_argv(source, runner, ref, environ=None):
    """The store's own link as an argument list (never wrapped in yutu-game), or None for menu games and bad ids."""
    if not model.valid_ref(source, runner, ref):
        return None
    if source == model.SOURCE_CLIENT:
        if not ref.isdigit():
            return None
        link = CLIENT_LINK % ref
        if _client_boxed_only(environ):
            return (SANDBOX_PROGRAM, "run", CLIENT_SANDBOX_ID, link)
        return (CLIENT_PROGRAM, link)
    if source == model.SOURCE_LAUNCHER:
        link = LAUNCHER_LINK % (ref, LAUNCHER_RUNNERS[runner][0])
        if _launcher_native_only(environ):
            return (LAUNCHER_PROGRAM,) + LAUNCHER_FLAGS + (link,)
        return (SANDBOX_PROGRAM, "run", LAUNCHER_SANDBOX_ID) + LAUNCHER_FLAGS + (link,)
    return None


def expected_windows(source, runner, ref):
    """Window classes that mean the game's window appeared. () = any new window: a game that does not run through
    the compatibility layer names its window itself, and a menu that covered a running game for 45 s would be worse
    than one that hides a moment early."""
    return ()


# ---------------------------------------------------------------- cover pictures (5.4 steps 2 to 4)

def cover_candidates(game, environ=None):
    """Candidate files in the order of 5.4: owner art, the client's cache (both layouts), the launcher's cache.
    The files may not exist; covers.py checks them."""
    out = []
    source = getattr(game, "source", "")
    ref = getattr(game, "ref", "")
    if source == model.SOURCE_CLIENT and isinstance(ref, str) and ref.isdigit() and len(ref) <= 20:
        roots = [r for r, _b in client_roots(environ)]
        for root in roots:
            for acct in _accounts(root):
                parts = CLIENT_OWNER_ART[:-1] + (CLIENT_OWNER_ART[-1] % ref,)
                out.append(model.Cover(model.COVER_OWNER_ART, os.path.join(acct, *parts)))
        for root in roots:
            for layout in (CLIENT_CACHE_NEW, CLIENT_CACHE_OLD):
                parts = tuple(p % ref if "%s" in p else p for p in layout)
                out.append(model.Cover(model.COVER_STORE_CACHE, os.path.join(root, *parts)))
    elif source == model.SOURCE_LAUNCHER and model.valid_ref(source, getattr(game, "runner", ""), ref):
        hint = getattr(game, "hint", "")
        urls = [u for u in hint.split("\n")[:2] if model.valid_web(u)] if isinstance(hint, str) else []
        for u in urls:
            name = hashlib.sha256(u.encode("utf-8")).hexdigest()
            for root, _b in launcher_roots(environ):
                out.append(model.Cover(model.COVER_LAUNCHER_CACHE, os.path.join(root, LAUNCHER_IMAGES, name)))
    return out


# ---------------------------------------------------------------- watches (5.3 "When it reads")

def watch_dirs(environ=None):
    """Folders whose new records mean a new game: each library's record folder and the launcher's list folders."""
    out = []
    for root, _b in client_roots(environ):
        for folder in _library_folders(root):
            p = os.path.join(folder, CLIENT_APPS_DIR)
            if _isdir(p) and p not in out:
                out.append(p)
    for root, _b in launcher_roots(environ):
        for runner in model.RUNNERS:
            p = os.path.dirname(os.path.join(root, LAUNCHER_RUNNERS[runner][1]))
            if _isdir(p) and p not in out:
                out.append(p)
    return out


def record_key(path):
    """The game key one record file stands for, or None (not a record; the launcher's lists hold many games)."""
    if not isinstance(path, str):
        return None
    m = CLIENT_MANIFEST.match(os.path.basename(path))
    return model.game_key(model.SOURCE_CLIENT, "", m.group(1)) if m else None
