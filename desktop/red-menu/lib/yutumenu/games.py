"""Installed games from the store client's own folders, read from the disk only (no network).

This is the ONLY file in the menu that knows the store client's folder names, file names and link form.
Everything else calls it "the store client". The person's own game names and cover pictures are read from
their own computer at run time; nothing of that is shipped with the menu.
"""

import os
import re

MAX_MANIFEST_BYTES = 256 * 1024
GAME_ID = re.compile(r"^[0-9]{1,12}$")

# Runtime pieces the client installs beside games. They are not games, so they get no tile.
_NOT_GAMES = ("proton", "steam linux runtime", "steamworks common", "steam controller configs")

_PAIR = re.compile(r'^\s*"([^"]+)"\s+"((?:[^"\\]|\\.)*)"\s*$')


def client_roots(platform, environ=None):
    """The folders the client may live in, for this kind of computer."""
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    if platform == "mac":
        return [os.path.join(home, "Library", "Application Support", "Steam")]
    return [os.path.join(home, ".local", "share", "Steam"),
            os.path.join(home, ".steam", "steam"),
            os.path.join(home, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")]


def parse_pairs(text):
    """Top-level "key" "value" pairs of the client's text files -> {key: value} (first one wins)."""
    out = {}
    for line in (text or "").splitlines():
        m = _PAIR.match(line)
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2).replace('\\"', '"').replace("\\\\", "\\")
    return out


def _read(path, cap=MAX_MANIFEST_BYTES):
    try:
        if os.path.getsize(path) > cap:
            return ""
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def library_folders(root):
    """The client's main game folder plus any extra ones the person added on other drives."""
    main = os.path.join(root, "steamapps")
    out = [main]
    for line in _read(os.path.join(main, "libraryfolders.vdf")).splitlines():
        m = _PAIR.match(line)
        if m and m.group(1) == "path":
            extra = os.path.join(m.group(2).replace("\\\\", "\\"), "steamapps")
            if extra not in out:
                out.append(extra)
    return out


def cover_path(root, game_id):
    """The tall cover the client already keeps on the disk for a game, or None."""
    if not GAME_ID.match(game_id):
        return None
    cache = os.path.join(root, "appcache", "librarycache")
    for candidate in (os.path.join(cache, game_id, "library_600x900.jpg"),
                      os.path.join(cache, game_id + "_library_600x900.jpg")):
        if os.path.isfile(candidate):
            return candidate
    folder = os.path.join(cache, game_id)
    try:
        for sub in sorted(os.listdir(folder)):
            candidate = os.path.join(folder, sub, "library_600x900.jpg")
            if os.path.isfile(candidate):
                return candidate
    except OSError:
        pass
    return None


def find(platform, environ=None, roots=None):
    """[{"game_id", "title", "cover"}] for every installed game, A to Z. Duplicates (the same game seen
    through two links to one folder) are listed once."""
    seen, games = set(), []
    for root in (roots if roots is not None else client_roots(platform, environ)):
        if not os.path.isdir(root):
            continue
        for folder in library_folders(root):
            try:
                names = sorted(os.listdir(folder))
            except OSError:
                continue
            for name in names:
                if not (name.startswith("appmanifest_") and name.endswith(".acf")):
                    continue
                pairs = parse_pairs(_read(os.path.join(folder, name)))
                game_id, title = pairs.get("appid", ""), pairs.get("name", "").strip()
                if not GAME_ID.match(game_id) or not title or game_id in seen:
                    continue
                if title.lower().startswith(_NOT_GAMES):
                    continue
                seen.add(game_id)
                games.append({"game_id": game_id, "title": title[:120], "cover": cover_path(root, game_id)})
    games.sort(key=lambda g: g["title"].casefold())
    return games


def launch_argv(platform, game_id):
    """The program and arguments that ask the client to start a game."""
    if not GAME_ID.match(game_id):
        raise ValueError(game_id)
    link = "steam://rungameid/" + game_id
    if platform == "mac":
        return ["open", link]
    return ["steam", link]
