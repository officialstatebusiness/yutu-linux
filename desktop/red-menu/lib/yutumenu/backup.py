"""Save-game copies and the memory stick.

Two things for the page, both reached through the ordinary action line (/api/act, so the token and header rules
of the server apply):
  - a list of dated copies of a save folder, to go back to an earlier one;
  - copying the menu's settings and those copies to a removable drive, and back.

Rules kept here:
  - The page sends ids, never paths. Every id is looked up again in a list this file makes itself.
  - Links are never followed below a folder we trust: not when reading a save, a stick, or writing back.
  - A save is never deleted. Going back first copies what is there now; files that only exist now stay.
  - On the Mac test stand everything happens in a made-up folder: no real drive and no real save is touched.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time

from . import games, prefs

COPY_FOLDER = "YutuMenuCopy"
COPY_FILE = "copy.json"
PAGE_KEYS = {"yutu-menu-studio-1": "Looks and styles from the Look studio", "yutu-menu-extras-1": "Home-screen switches",
             "yutu-menu-recent": "Recently played list", "yutu-menu-season-1": "Seasonal looks switch",
             "yutu-menu-folders-1": "Your folders", "yutu-menu-notes-1": "Your game notes"}
MAX_PAGE_VALUE = 20000
MAX_COPY_JSON = 200 * 1024
MAX_FILES = 5000
MAX_BYTES = 512 * 1024 * 1024
MAX_DEPTH = 20
SPARE = 20 * 1024 * 1024
MAX_FOLDERS = 100
STAMP = re.compile(r"^[0-9]{8}-[0-9]{6}(-[0-9]{1,3})?$")
KEY = re.compile(r"^[0-9a-f]{16}$")
# Folders beside the saves that are never offered: the system's own, and anything holding secrets.
NOT_SAVES = {"applications", "autostart", "baloo", "containers", "desktop-directories", "evolution", "flatpak", "fonts", "gnome-shell",
             "gnupg", "gvfs-metadata", "icc", "icons", "keyrings", "kscreen", "kwalletd", "mime", "nano", "nautilus", "pipewire",
             "pki", "recently-used.xbel", "sddm", "sounds", "themes", "trash", "wallpapers", "xorg", "yutu-menu", "zsh"}
WHY = {"asked": "Saved by you", "before": "Kept before going back", "stick": "From a memory stick", "export": "Made for a memory stick"}


class Refused(Exception):
    """Something we will not do; the words go to the person."""


def _short(text):
    return hashlib.sha1(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _words(text):
    return " ".join(str(text or "").split())[:80]


def _is_dir(path):
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def inside(base, parts):
    """base/part/part... only when every step below base is a real folder (no links), else None."""
    path = base
    for part in parts:
        if part in ("", ".", "..") or os.sep in part:
            return None
        path = os.path.join(path, part)
        if not _is_dir(path):
            return None
    return path


def _subdirs(path):
    try:
        with os.scandir(path) as it:
            return sorted(e.name for e in it if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def walk(top):
    """([(relative parts, size)], links left out). Raises Refused when the folder is too large or unreadable."""
    files, links, total = [], 0, 0
    stack = [()]
    while stack:
        rel = stack.pop()
        try:
            with os.scandir(os.path.join(top, *rel)) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            raise Refused("A folder inside could not be read, so nothing was copied.")
        for entry in entries:
            if entry.is_symlink():
                links += 1
            elif entry.is_dir(follow_symlinks=False):
                if len(rel) >= MAX_DEPTH:
                    raise Refused("The folders inside go too deep to copy.")
                stack.append(rel + (entry.name,))
            elif entry.is_file(follow_symlinks=False):
                size = entry.stat(follow_symlinks=False).st_size
                total += size
                files.append((rel + (entry.name,), size))
                if len(files) > MAX_FILES or total > MAX_BYTES:
                    raise Refused("This folder is too large to be a save folder (over %d files or %d MB)." % (MAX_FILES, MAX_BYTES >> 20))
    return files, links


def _open_read(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("not a plain file")
    return os.fdopen(fd, "rb")


def _write_file(src, dst):
    """Copy one plain file so that dst is either the whole new file or what it was before."""
    folder = os.path.dirname(dst)
    with _open_read(src) as inp:
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".yutu-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def _room(folder, need):
    if shutil.disk_usage(folder).free < need + SPARE:
        raise Refused("There is not enough free space.")


def _read_json(path, cap=MAX_COPY_JSON):
    try:
        with _open_read(path) as fh:
            raw = fh.read(cap + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= cap else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".yutu-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _new_stamp(folder):
    base = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1, 1000):
        stamp = base if n == 1 else "%s-%d" % (base, n)
        if not os.path.lexists(os.path.join(folder, stamp)) and not os.path.lexists(os.path.join(folder, stamp + ".partial")):
            return stamp
    raise Refused("Too many copies in one second. Try again.")


def _when(stamp):
    try:
        return time.strftime("%d %b %Y, %H:%M", time.strptime(stamp[:15], "%Y%m%d-%H%M%S"))
    except ValueError:
        return stamp


def _make_copy(source, box, info, stamp=None):
    """Copy the folder `source` to box/<stamp>/files with a note beside it. All or nothing."""
    files, links = walk(source)
    if not files:
        raise Refused("There are no files in that folder to copy.")
    os.makedirs(box, mode=0o700, exist_ok=True)
    _room(box, sum(size for _rel, size in files))
    stamp = stamp or _new_stamp(box)
    part = os.path.join(box, stamp + ".partial")
    if os.path.isdir(part) and not os.path.islink(part):
        shutil.rmtree(part)          # our own half-made copy (a stick pulled out, a crash): never a real save
    os.mkdir(part, 0o700)
    try:
        for rel, _size in files:
            dst = os.path.join(part, "files", *rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            _write_file(os.path.join(source, *rel), dst)
        note = dict(info, at=stamp, files=len(files), bytes=sum(size for _rel, size in files), links=links)
        _write_json(os.path.join(part, "info.json"), note)
        os.rename(part, os.path.join(box, stamp))
    except BaseException as e:
        shutil.rmtree(part, ignore_errors=True)          # only our own unfinished copy
        if isinstance(e, OSError):
            raise Refused("Copying failed (%s), so no copy was made." % (e.strerror or "error"))
        raise
    return stamp, note


def _same_files(a, b):
    """True when folder a holds exactly the files of folder b, byte for byte (links left out, as copies leave them out)."""
    try:
        fa, _la = walk(a)
        fb, _lb = walk(b)
    except Refused:
        return False
    if sorted(fa) != sorted(fb):
        return False
    for rel, _size in fa:
        try:
            with _open_read(os.path.join(a, *rel)) as x, _open_read(os.path.join(b, *rel)) as y:
                while True:
                    p, q = x.read(1 << 20), y.read(1 << 20)
                    if p != q:
                        return False
                    if not p:
                        break
        except OSError:
            return False
    return True


def _copies(box):
    """The finished copies in one box, newest first: [(stamp, info)]."""
    out = []
    for name in _subdirs(box):
        if STAMP.match(name) and inside(box, (name, "files")):
            out.append((name, _read_json(os.path.join(box, name, "info.json"), 8192) or {}))
    return sorted(out, reverse=True)


# ---------------------------------------------------------------- removable drives and running games

def removable_from_lsblk(text):
    """[{"id","name","path","size","readonly"}] from `lsblk -J -b`: mounted volumes of removable or USB drives only."""
    try:
        tree = json.loads(text).get("blockdevices") or []
    except (ValueError, AttributeError):
        return []
    found = []

    def yes(v):
        return v is True or v == "1" or v == 1

    def visit(node, removable):
        removable = removable or yes(node.get("rm")) or node.get("tran") == "usb"
        mount = node.get("mountpoint")
        if removable and isinstance(mount, str) and mount.startswith(("/run/media/", "/media/", "/mnt/")):
            label = _words(node.get("label")) or os.path.basename(mount) or "Drive"
            try:
                size = int(node.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            found.append({"id": _short("%s|%s|%s|%d" % (node.get("name"), mount, label, size)), "name": label, "path": mount,
                          "size": size, "readonly": yes(node.get("ro"))})
        for child in node.get("children") or []:
            visit(child, removable)

    for node in tree:
        visit(node, False)
    return found


def linux_drives():
    if not shutil.which("lsblk"):
        return []
    try:
        p = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,RM,RO,TRAN,LABEL,SIZE,MOUNTPOINT"], capture_output=True,
                           text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return removable_from_lsblk(p.stdout) if p.returncode == 0 else []


def linux_running(folder, game_id, proc="/proc"):
    """True: something is using the folder, or the game's process is there. False: none seen. None: cannot tell."""
    try:
        pids = [n for n in os.listdir(proc) if n.isdigit() and n != str(os.getpid())]
    except OSError:
        return None
    mark = ("AppId=%s" % game_id).encode("ascii") if game_id else None
    real = os.path.realpath(folder)
    for pid in pids:
        base = os.path.join(proc, pid)
        if mark:
            try:
                with open(os.path.join(base, "cmdline"), "rb") as fh:
                    if mark in fh.read(65536).split(b"\0"):
                        return True
            except OSError:
                pass
        links = [os.path.join(base, "cwd")]
        try:
            links += [os.path.join(base, "fd", n) for n in os.listdir(os.path.join(base, "fd"))]
        except OSError:
            pass                                     # another person's process: not our game
        for link in links:
            try:
                target = os.readlink(link)
            except OSError:
                continue
            if target == real or target.startswith(real + os.sep):
                return True
    return False


# ---------------------------------------------------------------- the service

class Backup:
    def __init__(self, mode="linux", environ=None, drives=None, running=None, standin_root=None):
        env = dict(os.environ if environ is None else environ)
        self.settings_env = env
        self.standin = mode == "mac"
        if self.standin:
            home = env.get("HOME") or os.path.expanduser("~")
            self.root = standin_root or os.path.join(home, "Library", "Caches", "yutu-menu-test", "stand-in")
            env = {"HOME": os.path.join(self.root, "home")}
            drives = self._standin_drives
            running = running or (lambda folder, game_id: None)
        self.env = env
        self.home = env.get("HOME") or os.path.expanduser("~")
        self.data_home = env.get("XDG_DATA_HOME") or os.path.join(self.home, ".local", "share")
        self.config_home = env.get("XDG_CONFIG_HOME") or os.path.join(self.home, ".config")
        self.store = os.path.join(self.data_home, "yutu-menu", "save-backups")
        self.list_file = os.path.join(self.config_home, "yutu-menu", "save-folders.json")
        self.drives = drives or linux_drives
        self.running = running or linux_running
        self.lock = threading.Lock()

    def _standin_drives(self):
        """Test stand: one pretend stick (a folder) and one pretend save folder, made on first use."""
        stick = os.path.join(self.root, "stick")
        os.makedirs(stick, exist_ok=True)
        return [{"id": _short("stand-in"), "name": "Stand-in memory stick (a folder on this computer, not a real drive)", "path": stick,
                 "size": 0, "readonly": False}]

    def _standin_saves(self):
        practice = os.path.join(self.data_home, "Practice game (stand-in)")
        if not os.path.lexists(practice):
            os.makedirs(practice)
            with open(os.path.join(practice, "slot1.sav"), "w", encoding="utf-8") as fh:
                fh.write("A made-up save for trying the menu.\n")

    # ---- save folders -------------------------------------------------------------------------
    def _add_candidate(self, out, seen, base, parts, title, known=False, game_id=None):
        real_base = os.path.realpath(base)
        path = inside(real_base, parts)
        if path is None or path in seen:
            return
        seen.add(path)
        key = _short(os.path.relpath(os.path.join(base, *parts), self.home))
        out[key] = {"id": key, "path": path, "title": _words(title), "known": known, "game_id": game_id}

    def candidates(self):
        """{id: folder}. The only folders the menu will ever read saves from or write them to."""
        if self.standin:
            self._standin_saves()
        out, seen = {}, set()
        roots = [] if self.standin else games.client_roots("linux", self.env)
        real_roots = [os.path.realpath(r) for r in roots if os.path.isdir(r)]
        titles = {} if self.standin else {g["game_id"]: g["title"] for g in games.find("linux", self.env)}
        for root in roots:
            users = os.path.join(root, "userdata")
            for user in _subdirs(os.path.realpath(users)):
                for game_id, title in titles.items():
                    self._add_candidate(out, seen, users, (user, game_id, "remote"), title, True, game_id)
            if not os.path.isdir(root):
                continue
            for library in games.library_folders(root):
                for game_id, title in titles.items():
                    base = os.path.join(library, "compatdata", game_id, "pfx", "drive_c", "users")
                    real = os.path.realpath(base)
                    for user in _subdirs(real):
                        if user == "Public":
                            continue
                        for places in (("Saved Games",), ("Documents",), ("AppData", "Roaming"), ("AppData", "Local"), ("AppData", "LocalLow")):
                            at = inside(real, (user,) + places)
                            for name in _subdirs(at) if at else []:
                                if name.casefold() in ("microsoft", "temp", "my music", "my pictures", "my videos"):
                                    continue
                                self._add_candidate(out, seen, base, (user,) + places + (name,), "%s: %s" % (title, name), False, game_id)

        def usable(path, name):
            real = os.path.realpath(path)
            return (name.casefold() not in NOT_SAVES and not name.startswith(".")
                    and not any(r == real or r.startswith(real + os.sep) for r in real_roots))

        for name in _subdirs(os.path.realpath(self.data_home)):
            if usable(os.path.join(self.data_home, name), name):
                self._add_candidate(out, seen, self.data_home, (name,), name)
        engine = os.path.join(self.config_home, "unity3d")
        for maker in _subdirs(os.path.realpath(engine)):
            for name in _subdirs(os.path.join(os.path.realpath(engine), maker)):
                self._add_candidate(out, seen, engine, (maker, name), name)
        return out

    def _added(self):
        data = _read_json(self.list_file, 32768) or {}
        ids = data.get("folders")
        return [i for i in ids if isinstance(i, str) and KEY.match(i)][:MAX_FOLDERS] if isinstance(ids, list) else []

    def _box(self, key):
        if not isinstance(key, str) or not KEY.match(key):
            raise Refused("That save folder is not on the list.")
        return os.path.join(self.store, key)

    def _folder(self, key):
        """A listed (known or added) folder that is there now."""
        found = self.candidates().get(key) if isinstance(key, str) else None
        if found is None or not (found["known"] or key in self._added()):
            raise Refused("That save folder is not on the list, or is not on this computer now.")
        return found

    def saves_list(self, _args):
        found, added = self.candidates(), self._added()
        stored = [k for k in _subdirs(self.store) if KEY.match(k)]
        keys = [k for k, f in found.items() if f["known"] or k in added]
        keys += [k for k in added + stored if k not in keys]
        out = []
        for key in dict.fromkeys(keys):
            folder = found.get(key)
            listed = bool(folder) and (folder["known"] or key in added)
            copies = [{"id": stamp, "when": _when(stamp), "why": WHY.get(info.get("why"), "Copy"), "files": info.get("files"),
                       "bytes": info.get("bytes")} for stamp, info in _copies(os.path.join(self.store, key))]
            title = folder["title"] if folder else next((_words(i.get("title")) for _s, i in _copies(os.path.join(self.store, key))), "Missing folder")
            out.append({"id": key, "title": title or "Save folder", "listed": listed, "here": bool(folder), "known": bool(folder and folder["known"]),
                        "backups": copies})
        out.sort(key=lambda f: f["title"].casefold())
        return {"ok": True, "folders": out, "standin": self.standin}

    def saves_candidates(self, _args):
        added = self._added()
        free = [{"id": k, "title": f["title"]} for k, f in self.candidates().items() if not f["known"] and k not in added]
        return {"ok": True, "folders": sorted(free, key=lambda f: f["title"].casefold()), "standin": self.standin}

    def saves_add(self, args):
        key = args.get("id")
        if not isinstance(key, str) or key not in self.candidates():
            raise Refused("That folder is not one the menu offered.")
        ids = self._added()
        if key not in ids:
            if len(ids) >= MAX_FOLDERS:
                raise Refused("The list is full.")
            _write_json(self.list_file, {"folders": ids + [key]})
        return {"ok": True}

    def saves_forget(self, args):
        """Takes a folder off the list. The folder and its copies stay."""
        _write_json(self.list_file, {"folders": [i for i in self._added() if i != args.get("id")]})
        return {"ok": True}

    def saves_backup(self, args):
        folder = self._folder(args.get("folder"))
        _stamp, note = _make_copy(folder["path"], self._box(folder["id"]), {"why": "asked", "title": folder["title"]})
        words = "Copied %d file%s." % (note["files"], "" if note["files"] == 1 else "s")
        if note["links"]:
            words += " %d link%s left out." % (note["links"], " was" if note["links"] == 1 else "s were")
        return {"ok": True, "words": words}

    def saves_restore(self, args):
        if args.get("sure") is not True:
            raise Refused("Going back was not confirmed.")
        folder = self._folder(args.get("folder"))
        box, stamp = self._box(folder["id"]), args.get("backup")
        if not isinstance(stamp, str) or not STAMP.match(stamp) or not inside(box, (stamp, "files")):
            raise Refused("That copy is not there.")
        if self.running(folder["path"], folder["game_id"]) is True:
            raise Refused("The game seems to be running. Close it, then try again.")
        source, target = os.path.join(box, stamp, "files"), folder["path"]
        wanted, _links = walk(source)
        now_files, _now_links = walk(target)
        if now_files:                                 # keep what is there now; if that fails, nothing changes
            _make_copy(target, box, {"why": "before", "title": folder["title"]})
        _room(target, sum(size for _rel, size in wanted))
        done = skipped = 0
        try:
            for rel, _size in wanted:
                at = target
                for part in rel[:-1]:
                    at = os.path.join(at, part)
                    if not os.path.lexists(at):
                        os.mkdir(at)
                    if not _is_dir(at):
                        at = None
                        break
                dst = os.path.join(at, rel[-1]) if at else None
                if dst is None or os.path.islink(dst) or os.path.isdir(dst):
                    skipped += 1
                    continue
                _write_file(os.path.join(source, *rel), dst)
                done += 1
        except OSError as e:
            raise Refused("Going back stopped part way (%s). What you had is in the copy 'Kept before going back'." % (e.strerror or "error"))
        kept = {rel for rel, _size in wanted}
        newer = sum(1 for rel, _size in now_files if rel not in kept)
        words = "Went back: %d file%s written." % (done, "" if done == 1 else "s")
        if newer:
            words += " %d newer file%s left where %s." % (newer, " was" if newer == 1 else "s were", "it is" if newer == 1 else "they are")
        if skipped:
            words += " %d skipped because a link or folder is in the way." % skipped
        return {"ok": True, "words": words}

    # ---- the memory stick ---------------------------------------------------------------------
    def stick_drives(self, _args):
        return {"ok": True, "standin": self.standin,
                "drives": [{k: d[k] for k in ("id", "name", "size", "readonly")} for d in self.drives()]}

    def _drive(self, drive_id):
        for drive in self.drives():
            if drive["id"] == drive_id:
                return drive
        raise Refused("That drive is not there any more.")

    def _page(self, page):
        out = {}
        for key in PAGE_KEYS:
            value = page.get(key) if isinstance(page, dict) else None
            if isinstance(value, str) and len(value) <= MAX_PAGE_VALUE:
                try:
                    json.loads(value)
                except ValueError:
                    continue
                out[key] = value
        return out

    def stick_export(self, args):
        drive = self._drive(args.get("drive"))
        if drive["readonly"]:
            raise Refused("That drive cannot be written to.")
        top = os.path.join(drive["path"], COPY_FOLDER)
        saves = os.path.join(top, "saves")
        for folder in (top, saves):
            if not os.path.lexists(folder):
                os.mkdir(folder)
            if not _is_dir(folder):
                raise Refused("Something on the drive is in the way of the %s folder." % COPY_FOLDER)
        copied, fresh, missed = 0, 0, 0
        if args.get("saves") is True:
            # first "Copy now" for every listed save folder that is on this computer (as the rescue screen does), so the
            # stick gets the saves as they are this minute and not only the copies someone remembered to make
            for folder in self.saves_list({})["folders"]:
                if not (folder["listed"] and folder["here"]):
                    continue
                try:
                    found = self._folder(folder["id"])
                    box = self._box(folder["id"])
                    newest = _copies(box)[:1]
                    if newest and _same_files(found["path"], os.path.join(box, newest[0][0], "files")):
                        continue                         # nothing changed since the last copy: no second, identical one
                    _make_copy(found["path"], box, {"why": "export", "title": found["title"]})
                    fresh += 1
                except (Refused, OSError):
                    missed += 1                          # empty, too large or unreadable: the others still go
            for key in _subdirs(self.store):
                if not KEY.match(key):
                    continue
                box = os.path.join(saves, key)
                for stamp, info in _copies(os.path.join(self.store, key)):
                    if os.path.lexists(os.path.join(box, stamp)):
                        continue
                    if os.path.lexists(box) and not _is_dir(box):
                        raise Refused("Something on the drive is in the way of the saves.")
                    _make_copy(os.path.join(self.store, key, stamp, "files"), box,
                               {"why": info.get("why"), "title": _words(info.get("title"))}, stamp)
                    copied += 1
        data = {"yutu_menu_copy": 1, "made": time.strftime("%Y-%m-%d %H:%M"), "prefs": prefs.load(self.settings_env),
                "page": self._page(args.get("page"))}
        target = os.path.join(top, COPY_FILE)
        if os.path.lexists(target):                  # keep the earlier settings on the stick too
            os.replace(target, os.path.join(top, "copy-%s.json" % time.strftime("%Y%m%d-%H%M%S")))
        _write_json(target, data)
        words = "Copied the settings and %d new save cop%s to the drive." % (copied, "y" if copied == 1 else "ies")
        if fresh:
            words += " %d save folder%s copied as %s now first." % (fresh, "" if fresh == 1 else "s", "it is" if fresh == 1 else "they are")
        if missed:
            words += " %d save folder%s could not be copied (empty, too large or not readable)." % (missed, "" if missed == 1 else "s")
        return {"ok": True, "words": words}

    def _read_stick(self, args):
        drive = self._drive(args.get("drive"))
        top = inside(drive["path"], (COPY_FOLDER,))
        data = _read_json(os.path.join(top, COPY_FILE)) if top else None
        if data is None or data.get("yutu_menu_copy") != 1:
            raise Refused("There is no menu copy on that drive.")
        new = []                                     # save copies on the stick that this computer does not have
        saves = inside(top, ("saves",))
        for key in _subdirs(saves) if saves else []:
            if KEY.match(key):
                for stamp, info in _copies(os.path.join(saves, key)):
                    if not os.path.lexists(os.path.join(self.store, key, stamp)):
                        new.append((key, stamp, info, os.path.join(saves, key, stamp, "files")))
        stamp = _short(json.dumps([data, [(k, s) for k, s, _i, _p in new]], sort_keys=True))
        return data, new, stamp

    def stick_look(self, args):
        """What bringing the copy back would change. Changes nothing."""
        data, new, mark = self._read_stick(args)
        now, coming = prefs.load(self.settings_env), prefs.clean(data.get("prefs"))
        changes = []
        for name, value in sorted(coming.get("settings", {}).items()):
            old = now.get("settings", {}).get(name)
            if old != value:
                changes.append("Setting %s: %s becomes %s" % (name, _say(old), _say(value)))
        if "rows" in coming and coming.get("rows") != now.get("rows"):
            changes.append("Home screen tiles: replaced with the list on the drive")
        here = self._page(args.get("page"))
        for key, value in self._page(data.get("page")).items():
            if key not in here or json.loads(here[key]) != json.loads(value):
                changes.append(PAGE_KEYS[key] + ": replaced")
        if new:
            changes.append("%d save cop%s added to the list (your save folders are not touched)" % (len(new), "y is" if len(new) == 1 else "ies are"))
        return {"ok": True, "changes": changes, "made": _words(data.get("made")), "mark": mark, "saveCopies": len(new)}

    def stick_import(self, args):
        if args.get("sure") is not True:
            raise Refused("Bringing back was not confirmed.")
        data, new, mark = self._read_stick(args)
        if args.get("mark") != mark:
            raise Refused("The drive has changed since you looked. Look again.")
        keep = os.path.join(os.path.dirname(prefs.path(self.settings_env)), "before-import")
        os.makedirs(keep, mode=0o700, exist_ok=True)
        _write_json(os.path.join(keep, _new_stamp(keep) + ".json"),
                    {"yutu_menu_copy": 1, "prefs": prefs.load(self.settings_env), "page": self._page(args.get("page"))})
        added = 0
        for key, stamp, info, files in new:
            _make_copy(files, os.path.join(self.store, key), {"why": "stick", "title": _words(info.get("title"))}, stamp)
            added += 1
        coming = prefs.clean(data.get("prefs"))
        if coming:
            merged = prefs.load(self.settings_env)
            for name, value in coming.items():
                merged[name] = dict(merged.get(name, {}), **value) if name == "settings" else value
            if not prefs.save(merged, self.settings_env):
                raise Refused("The settings could not be saved.")
        return {"ok": True, "page": self._page(data.get("page")),
                "words": "Brought back the settings and %d save cop%s. What you had before is kept." % (added, "y" if added == 1 else "ies")}


def _say(value):
    return "not set" if value is None else "on" if value is True else "off" if value is False else str(value)[:40]


OPS = ("saves_list", "saves_candidates", "saves_add", "saves_forget", "saves_backup", "saves_restore",
       "stick_drives", "stick_look", "stick_export", "stick_import")


def attach(system, service=None):
    """Give the computer behind the menu these actions (system.act looks for op_<name>)."""
    box = service or Backup(mode=getattr(system, "mode", "linux"), environ=getattr(system, "env", None))

    def make(name):
        def run(args):
            with box.lock:
                try:
                    return getattr(box, name)(args if isinstance(args, dict) else {})
                except Refused as e:
                    return {"ok": False, "error": str(e)}
                except OSError as e:
                    return {"ok": False, "error": "That did not work: %s." % (e.strerror or "error")}
        return run

    for name in OPS:
        setattr(system, "op_" + name, make(name))
    return box
