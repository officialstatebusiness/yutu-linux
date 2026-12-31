"""File search for the menu's search box: only the person's own home folders, only kinds that are safe to open.

The page asks with words and gets names and ids back. It opens one by its id; it never sends or receives a path.
Hidden files and symlinks are skipped, and the walk is bounded in time, count and depth. Anywhere but the real
Linux computer (the Mac test stand) a small stand-in folder is searched, never the computer's own files.
"""

import hashlib
import os
import re
import stat
import threading
import time
from collections import OrderedDict

from . import system as systems

MAX_SEEN = 20000          # entries looked at in one search
MAX_SECONDS = 1.5
MAX_DEPTH = 8
MAX_MATCHES = 300         # kept for sorting
MAX_RESULTS = 20
MAX_QUERY = 80
MAX_REMEMBERED = 500      # ids that can still be opened

FOLDERS = (("Documents", "XDG_DOCUMENTS_DIR"), ("Pictures", "XDG_PICTURES_DIR"), ("Downloads", "XDG_DOWNLOAD_DIR"),
           ("Music", "XDG_MUSIC_DIR"), ("Videos", "XDG_VIDEOS_DIR"))
# Only things a viewer shows. Nothing that could run: no programs, scripts, menu entries, web pages or archives.
KINDS = {
    "Document": "pdf txt md rtf odt ods odp doc docx xls xlsx ppt pptx csv epub",
    "Picture": "png jpg jpeg gif webp bmp tif tiff heic",
    "Music": "mp3 flac ogg opus wav m4a aac",
    "Video": "mp4 mkv webm mov avi m4v",
}
EXTENSIONS = {"." + ext: kind for kind, words in KINDS.items() for ext in words.split()}
STAND_IN = {"Documents": ("Tea notes.txt", "Garden plan.pdf"), "Pictures": ("Moon over the river.png",),
            "Downloads": ("Game manual.pdf",), "Music": ("Rain on bamboo.ogg",), "Videos": ("Lantern night.mp4",)}

_lock = threading.Lock()


def real(system):
    """Whether this computer's own files may be searched."""
    said = getattr(system, "real_files", None)
    return isinstance(system, systems.LinuxSystem) if said is None else bool(said)


def _stand_in(system):
    """A made-up home folder with empty files, for the test stand."""
    env_home = system.env.get("HOME") or os.path.expanduser("~")
    home = os.path.join(env_home, "Library", "Caches", "yutu-menu-test", "find-stand-in")
    try:
        for folder, names in STAND_IN.items():
            os.makedirs(os.path.join(home, folder), mode=0o700, exist_ok=True)
            for name in names:
                path = os.path.join(home, folder, name)
                if not os.path.lexists(path):
                    with open(path, "w", encoding="utf-8"):
                        pass
    except OSError:
        pass
    return home


def _user_dirs(env, home):
    """The folders the desktop was told to use (they may be named in the person's own language)."""
    out = {}
    base = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    try:
        with open(os.path.join(base, "user-dirs.dirs"), encoding="utf-8", errors="replace") as fh:
            for line in fh.read(8192).splitlines():
                found = re.match(r'\s*(XDG_[A-Z]+_DIR)="\$HOME/([^"]*)"\s*$', line)
                if found:
                    out[found.group(1)] = found.group(2)
    except OSError:
        pass
    return out


def roots(system):
    """[(label, folder)]. Each is a real folder (not a link) strictly inside the home folder."""
    if real(system):
        home = system.env.get("HOME") or os.path.expanduser("~")
        named = _user_dirs(system.env, home)
    else:
        home, named = _stand_in(system), {}
    home = os.path.realpath(home)
    out, seen = [], set()
    for label, key in FOLDERS:
        sub = named.get(key, label).strip("/")
        if not sub:                       # "$HOME/" means the folder is switched off, not "search everything"
            continue
        path = os.path.join(home, sub)
        if any(part.startswith(".") for part in sub.split("/")):
            continue
        if os.path.realpath(path) != path or not os.path.isdir(path) or path in seen:
            continue
        seen.add(path)
        out.append((label, path))
    return out


def _shown(name):
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:            # a name that is not text cannot be sent to the page
        return False
    return not name.startswith(".")


def _walk(folders, words, clock):
    """Nearest files first. Returns (matches, cut_short)."""
    matches, seen, until = [], 0, clock() + MAX_SECONDS
    queue = [(label, path, 0) for label, path in folders]
    at = 0
    while at < len(queue):
        label, folder, depth = queue[at]
        at += 1
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_SEEN or clock() > until:
                        return matches, True
                    if not _shown(entry.name):
                        continue
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if depth < MAX_DEPTH:
                                queue.append((label, entry.path, depth + 1))
                            continue
                        kind = EXTENSIONS.get(os.path.splitext(entry.name)[1].lower())
                        low = entry.name.casefold()
                        if not kind or not all(w in low for w in words) or not entry.is_file(follow_symlinks=False):
                            continue
                        when = entry.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        continue
                    matches.append((not low.startswith(words[0]), -when, entry.name, entry.path, label, kind))
                    if len(matches) >= MAX_MATCHES:
                        return matches, True
        except OSError:
            continue
    return matches, False


def search(system, query, clock=time.monotonic):
    words = str(query or "")[:MAX_QUERY].casefold().split()
    if sum(len(w) for w in words) < 2:
        return {"ok": True, "files": [], "more": False, "standIn": not real(system)}
    matches, cut = _walk(roots(system), words, clock)
    matches.sort()
    files = []
    with _lock:
        known = getattr(system, "_found_files", None)
        if known is None:
            known = system._found_files = OrderedDict()
        for _, _, name, path, label, kind in matches[:MAX_RESULTS]:
            file_id = "file:" + hashlib.sha256(os.fsencode(path)).hexdigest()[:24]
            known.pop(file_id, None)
            known[file_id] = path
            files.append({"id": file_id, "name": name, "where": label, "kind": kind})
        while len(known) > MAX_REMEMBERED:
            known.popitem(last=False)
    return {"ok": True, "files": files, "more": cut or len(matches) > MAX_RESULTS, "standIn": not real(system)}


def _still_good(system, path):
    """Looked at again at the moment of opening: the file may have been swapped since it was listed."""
    if os.path.realpath(path) != path or os.path.splitext(path)[1].lower() not in EXTENSIONS:
        return False
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
    except OSError:
        return False
    for _, root in roots(system):
        if path.startswith(root + os.sep):
            return not any(part.startswith(".") for part in path[len(root) + 1:].split(os.sep))
    return False


def open_file(system, args):
    file_id = args.get("id") if isinstance(args, dict) else None
    with _lock:
        path = getattr(system, "_found_files", {}).get(file_id) if isinstance(file_id, str) else None
    if path is None or not _still_good(system, path):
        return {"ok": False, "error": "That file is no longer there. Search again."}
    if not real(system):
        return {"ok": True, "simulated": True}
    ok, words = system.spawner.start(["xdg-open", path], wait_exit=True)
    if ok and system.on_hide:
        system.on_hide(0.5)
    return {"ok": ok, "error": "" if ok else words}
