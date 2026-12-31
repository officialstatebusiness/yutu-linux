"""The built-in actions, the power items of the menu and the folders of the Places tab (3.3, 3.5, 5.6).

Pure: standard library and `model` only, nothing runs at import time but definitions. Every program is an
argument list; nothing here starts one (`launch.py` plans, the compositor starts). The only file read is
~/.config/user-dirs.dirs, size-capped and parsed tolerantly.
"""

import os
import stat

from . import model as M

# Each action as the Actions tab lists it (3.3) and as `run` starts it (5.6). DECIDED in CONTRACT.md: "Game mode"
# switches game mode on, or off when it is already on, so argv_for() needs to know which.
_ARGV = {
    M.ACTION_DESKTOP: ("moonmirror", "home", "desktop"),
    M.ACTION_APPEARANCE: ("moonmirror",),
    M.ACTION_STORES: ("yutu-stores", "window"),
    M.ACTION_AI: ("yutu-ai", "here", "--window"),
    M.ACTION_QUICK: ("yutu-quick", "panel", "toggle"),
    M.ACTION_GAME_MODE: ("moonmirror", "game", "on"),
}
_GAME_MODE_OFF = ("moonmirror", "game", "off")

ACTIONS = tuple(M.Action(name, M.ACTION_TITLES[name], _ARGV[name]) for name in M.ACTION_NAMES
                if name not in M.RETIRED_ACTIONS)
_BY_NAME = dict((a.name, a) for a in ACTIONS)

# The menu's last three items (3.5). The menu asks once (TEXT_CONFIRM) before it sends any of them.
_POWER_ARGV = {
    M.POWER_SLEEP: ("systemctl", "suspend"),
    M.POWER_RESTART: ("systemctl", "reboot"),
    M.POWER_SHUTDOWN: ("systemctl", "poweroff"),
}
POWER_TITLES = {M.POWER_SLEEP: M.TEXT_SLEEP, M.POWER_RESTART: M.TEXT_RESTART, M.POWER_SHUTDOWN: M.TEXT_SHUT_DOWN}

# The Places tab (3.3): the key in user-dirs.dirs of each folder after Home.
_USER_DIR_KEYS = {
    "documents": "XDG_DOCUMENTS_DIR",
    "downloads": "XDG_DOWNLOAD_DIR",
    "pictures": "XDG_PICTURES_DIR",
    "music": "XDG_MUSIC_DIR",
    "videos": "XDG_VIDEOS_DIR",
}
_MAX_USER_DIR_LINES = 400


def get(name):
    """The Action called `name`, or None."""
    if not isinstance(name, str):
        return None
    return _BY_NAME.get(name)


def argv_for(name, game_active=False):
    """The program and arguments of an action, or None for an unknown name and for one that is not offered any more."""
    action = get(name)
    if action is None:
        return None
    if name == M.ACTION_GAME_MODE and game_active is True:
        return _GAME_MODE_OFF
    return action.argv


def title_for(name):
    """The words the owner sees for an action or a power item; "" for an unknown name."""
    if not isinstance(name, str):
        return ""
    return M.ACTION_TITLES.get(name) or POWER_TITLES.get(name, "")


def power_argv(name):
    """Sleep, Restart or Shut down as an argument list, or None."""
    if not isinstance(name, str):
        return None
    return _POWER_ARGV.get(name)


# ---------------------------------------------------------------- places

def _read_small(path):
    """The text of a small regular file, or None (missing, too big, not a regular file, unreadable)."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > M.MAX_SMALL_FILE_BYTES:
            return None
        data = os.read(fd, M.MAX_SMALL_FILE_BYTES + 1)
        if len(data) > M.MAX_SMALL_FILE_BYTES:
            return None
    except OSError:
        return None
    finally:
        os.close(fd)
    return data.decode("utf-8", errors="replace")


def _unquote(value):
    """A user-dirs.dirs value: "..." with the shell escapes \\" \\\\ \\$ \\` undone. None when it is not quoted."""
    value = value.strip()
    if len(value) < 2 or value[0] != '"' or value[-1] != '"':
        return None
    body = value[1:-1]
    out = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and body[i + 1] in '"\\$`':
            out.append(body[i + 1])
            i += 2
            continue
        if ch == '"':
            return None                         # an unescaped quote inside: not one value
        out.append(ch)
        i += 1
    return "".join(out)


def parse_user_dirs(text, home):
    """{XDG_..._DIR: full path} from the text of user-dirs.dirs. Only "$HOME/..." and absolute values count, and
    only those that pass model.valid_place; everything else is left out."""
    out = {}
    if not isinstance(text, str) or not M.valid_place(home):
        return out
    for n, line in enumerate(text.splitlines()):
        if n >= _MAX_USER_DIR_LINES:
            break
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        key = key.strip()
        if key not in _USER_DIR_KEYS.values():
            continue
        value = _unquote(raw)
        if value is None:
            continue
        if value == "$HOME" or value.startswith("$HOME/"):
            rest = value[len("$HOME"):].strip("/")
            path = home if not rest else (home.rstrip("/") + "/" + rest)
        elif value.startswith("/"):
            path = value
        else:
            continue
        if len(path) > 1:
            path = path.rstrip("/")
        if M.valid_place(path):
            out[key] = path
    return out


def place_path(key, environ=None):
    """The folder of a PLACE_KEYS word, or None. It may be gone: opening it says so."""
    return dict(place_table(environ)).get(M.PLACE_TITLES.get(key))


def place_choices(environ=None):
    """The part of place_table() that can be offered: the folders that exist. Nobody else has to look."""
    return tuple((title, path) for title, path in place_table(environ) if os.path.isdir(path))


def place_table(environ=None):
    """((title, path), ...) in PLACE_KEYS order: Home, then each folder from user-dirs.dirs, else $HOME/<Title>.
    () when HOME is not a full path. A folder set to the home folder itself (which the user-dirs rules read as
    "not used") falls back to $HOME/<Title>. These are names, whether the folder exists or not: a tile whose folder
    was deleted keeps its title."""
    env = os.environ if environ is None else environ
    home = env.get("HOME") or ""
    if len(home) > 1:
        home = home.rstrip("/")
    if not M.valid_place(home):
        return ()
    text = _read_small(M.user_dirs_path(environ))
    found = parse_user_dirs(text or "", home)
    out = []
    for key in M.PLACE_KEYS:
        title = M.PLACE_TITLES[key]
        if key == M.PLACE_HOME:
            out.append((title, home))
            continue
        path = found.get(_USER_DIR_KEYS[key])
        if not path or path == home:
            path = (home if home != "/" else "") + "/" + title
        out.append((title, path))
    return tuple(out)
