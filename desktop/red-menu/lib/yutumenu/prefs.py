"""What the menu remembers: its look, which tiles are on which row, and where the rows stood.

One small JSON file, ~/.config/yutu-menu/prefs.json. Loaded tolerantly (a broken file is the same as none),
cleaned before it is saved, and written so that a crash can never leave half a file.
"""

import json
import os
import tempfile

MAX_BYTES = 256 * 1024
MAX_TILES = 200
MAX_ID = 300
SETTINGS = {"look": str, "material": str, "depth": str, "captions": bool, "sounds": bool, "drift": bool, "pad": bool, "theme": str, "moving": bool, "mode": str,
            "gestures": bool, "voice": bool, "voiceName": bool, "look2": str, "kristalTrack": bool}


def path(environ=None):
    env = os.environ if environ is None else environ
    home = env.get("HOME") or os.path.expanduser("~")
    base = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(base, "yutu-menu", "prefs.json")


def clean(data):
    """Keep only what the menu understands, with sane sizes."""
    out = {}
    if not isinstance(data, dict):
        return out
    settings = data.get("settings")
    if isinstance(settings, dict):
        kept = {}
        for key, kind in SETTINGS.items():
            value = settings.get(key)
            if isinstance(value, kind) and (kind is bool or len(value) <= 40):
                kept[key] = value
        out["settings"] = kept
    rows = data.get("rows")
    if isinstance(rows, dict):
        kept = {}
        for key in ("play", "apps"):
            ids = rows.get(key)
            if isinstance(ids, list):
                kept[key] = [i for i in ids if isinstance(i, str) and 0 < len(i) <= MAX_ID][:MAX_TILES]
        out["rows"] = kept
    pos = data.get("pos")
    if isinstance(pos, list) and len(pos) == 2 and all(isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= MAX_TILES for p in pos):
        out["pos"] = pos
    if data.get("row") in (0, 1) and not isinstance(data.get("row"), bool):
        out["row"] = data["row"]
    return out


def load(environ=None):
    p = path(environ)
    try:
        if os.path.getsize(p) > MAX_BYTES:
            return {}
        with open(p, encoding="utf-8", errors="replace") as fh:
            return clean(json.load(fh))
    except (OSError, ValueError):
        return {}


def save(data, environ=None):
    """Write the cleaned data. Returns True when it is safely on the disk."""
    p = path(environ)
    text = json.dumps(clean(data), ensure_ascii=False, indent=1)
    if len(text.encode("utf-8")) > MAX_BYTES:
        return False
    folder = os.path.dirname(p)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".prefs-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        return False
    return True
