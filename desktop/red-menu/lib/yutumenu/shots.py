"""Pictures of the screen, kept in the person's own pictures folder.

On Linux the picture is taken by `grim`, started from an argument list. On the Mac test stand nothing of the screen
is captured: a plainly labelled stand-in picture is drawn here instead, so the gallery can be tried.

The page can ask for a picture (now, or a few seconds from now so that the menu can step aside first), list the
pictures, and fetch one by a name that must be in that list. It never gives a path, a program or a file name of its own.
"""

import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import zlib

FOLDER = "Game Menu"
NAME = re.compile(r"(shot|standin)-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)\d\d(?:-(\d{1,2}))?\.png")
DELAYS = (0, 5, 10)
MAX_BYTES = 60 * 1024 * 1024
LISTED = 60

_lock = threading.Lock()
_state = {"pending": False, "error": ""}


def pictures_dir(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    base = env.get("XDG_PICTURES_DIR") or ""
    if not base:                                        # where the desktop says pictures go, if it says
        config = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        try:
            with open(os.path.join(config, "user-dirs.dirs"), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    found = re.match(r'\s*XDG_PICTURES_DIR="(.*)"\s*$', line)
                    if found:
                        base = found.group(1).replace("$HOME", home)
        except OSError:
            pass
    if not os.path.isabs(base) or os.path.normpath(base) == os.path.normpath(home):
        base = os.path.join(home, "Pictures")
    return os.path.join(base, FOLDER)


def _shown(folder, env):
    home = env.get("HOME") or os.path.expanduser("~")
    return "~" + folder[len(home):] if folder.startswith(home + os.sep) else folder


def _found(folder):
    """The menu's own pictures in the folder, newest first: (name, match). Links and other files are not offered."""
    out = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                match = NAME.fullmatch(entry.name)
                if match and entry.is_file(follow_symlinks=False):
                    out.append((entry.name, match))
    except OSError:
        return []
    out.sort(key=lambda f: (f[1].group(2, 3, 4), f[0].split("-", 2)[2].split(".")[0].split("-")[0], int(f[1].group(7) or 0)), reverse=True)
    return out


def listing(system):
    env = system.env
    folder = pictures_dir(env)
    shots = [{"id": name, "standin": m.group(1) == "standin", "at": "%s-%s-%s %s:%s" % m.group(2, 3, 4, 5, 6)}
             for name, m in _found(folder)[:LISTED]]
    return {"shots": shots, "folder": _shown(folder, env), "pending": _state["pending"], "error": _state["error"]}


def file_for(system, shot_id):
    folder = pictures_dir(system.env)
    for name, _match in _found(folder):
        if name == shot_id:                             # the path is made from the folder's own entry, not the question
            return os.path.join(folder, name)
    return None


# ---- the stand-in picture ----------------------------------------------------------------------------------
_FONT = {                                               # five wide, seven high; only the letters that are written
    "A": "01110 10001 10001 11111 10001 10001 10001", "C": "01110 10001 10000 10000 10000 10001 01110",
    "D": "11110 10001 10001 10001 10001 10001 11110", "E": "11111 10000 10000 11110 10000 10000 11111",
    "I": "11111 00100 00100 00100 00100 00100 11111", "N": "10001 11001 10101 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "R": "11110 10001 10001 11110 10100 10010 10001", "S": "01111 10000 10000 01110 00001 00001 11110",
    "T": "11111 00100 00100 00100 00100 00100 00100", "U": "10001 10001 10001 10001 10001 10001 01110",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "-": "00000 00000 00000 11111 00000 00000 00000",
}


def standin_png(width=640, height=360, seed=None):
    rand = random.Random(seed)
    rows = [bytearray(bytes((22, 3, 10)) * width) for _ in range(height)]

    def block(x, y, size, colour):
        for yy in range(y, min(height, y + size)):
            rows[yy][x * 3:(x + size) * 3] = bytes(colour) * max(0, min(size, width - x))

    for _ in range(160):
        block(rand.randrange(width - 2), rand.randrange(height - 2), rand.choice((1, 1, 2)), (200, 170, 180))
    for line, words, size, colour in ((110, "STAND-IN PICTURE", 6, (255, 255, 255)), (200, "NOT YOUR SCREEN", 5, (255, 90, 100))):
        left = (width - (len(words) * 6 - 1) * size) // 2
        for i, letter in enumerate(words):
            for gy, bits in enumerate(_FONT.get(letter, "").split()):
                for gx, bit in enumerate(bits):
                    if bit == "1":
                        block(left + (i * 6 + gx) * size, line + gy * size, size, colour)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# ---- taking one --------------------------------------------------------------------------------------------
def _keep(folder, tmp, prefix):
    """Give the finished file its name without ever writing over an older picture."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(100):
        name = os.path.join(folder, "%s-%s%s.png" % (prefix, stamp, "-%d" % n if n else ""))
        try:
            os.close(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            continue
        os.replace(tmp, name)
        os.chmod(name, 0o600)
        return os.path.basename(name)
    raise OSError("too many pictures in one second")


def capture(system, run=subprocess.run):
    standin = getattr(system, "mode", "") != "linux"
    folder = pictures_dir(system.env)
    tmp = None
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".taking-", suffix=".png")
        with os.fdopen(fd, "wb") as fh:
            if standin:
                fh.write(standin_png())
        if not standin:
            done = run(["grim", "-t", "png", tmp], env=system.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=20, check=False)
            with open(tmp, "rb") as fh:
                if done.returncode != 0 or fh.read(8) != b"\x89PNG\r\n\x1a\n":
                    return {"ok": False, "error": "The computer could not take the picture."}
        name = _keep(folder, tmp, "standin" if standin else "shot")
        tmp = None
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "error": "The picture could not be saved."}
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return {"ok": True, "id": name, "standin": standin, "folder": _shown(folder, system.env)}


def take(system, args, run=subprocess.run, which=shutil.which):
    delay = args.get("delay", 0) if isinstance(args, dict) else 0
    if type(delay) is not int or delay not in DELAYS:
        return {"ok": False, "error": "Unknown delay."}
    standin = getattr(system, "mode", "") != "linux"
    if not standin and not which("grim"):
        return {"ok": False, "error": "The screen picture tool (grim) is not installed."}
    with _lock:
        if _state["pending"]:
            return {"ok": False, "error": "A picture is already on its way."}
        _state["pending"], _state["error"] = True, ""

    def work():
        result = {"ok": False, "error": "The picture could not be saved."}
        try:
            result = capture(system, run)
        finally:
            _state["error"] = "" if result["ok"] else result["error"]
            _state["pending"] = False
        return result

    if not delay:
        return work()
    timer = threading.Timer(delay, work)
    timer.daemon = True
    timer.start()
    return {"ok": True, "pending": True, "delay": delay, "standin": standin}
