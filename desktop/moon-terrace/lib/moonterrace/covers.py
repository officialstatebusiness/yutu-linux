"""Cover pictures, from the computer only (5.4): the lookup order, the size limits, the 48-picture cache and
the decoding worker.

Order: the picture the owner chose; the store steps in the order `stores.cover_candidates` gives them (the
owner's custom art, the client's cache in both layouts, the launcher's cache); a large icon for the menu entry;
the drawn cover last. A game's tile skips the icon: the drawn cover carries its name, an icon alone does not. A file over 20 MiB or 4096 px a side is skipped, judged from the file header without
decoding the picture. Pictures are decoded on one worker thread at the size the tile needs, never larger.

Never the network: this module imports no network module (a test reads its imports). No GTK at import time:
the picture library is imported inside `decode_default` only.
"""

import collections
import os
import re
import stat
import struct
import threading

from . import model
from . import stores

HEADER_BYTES = 64 * 1024           # at most this much of a file is read to learn its size
MAX_QUEUE = 96
MAX_JPEG_SEGMENTS = 256
ICON_SIZES = ("512x512", "256x256", "192x192", "128x128", "96x96", "64x64", "48x48")
ICON_EXTS = (".png", ".jpg", ".jpeg")
_ICON_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,254}$")
_STORE_KINDS = (model.COVER_OWNER_ART, model.COVER_STORE_CACHE, model.COVER_LAUNCHER_CACHE)
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_NO_LENGTH = frozenset(range(0xD0, 0xD8)) | {0x01, 0xD8}

DRAWN = model.Cover(model.COVER_DRAWN, "")


# ---------------------------------------------------------------- icons

def _data_dirs(environ):
    env = os.environ if environ is None else environ
    dirs = [model.data_home(environ)]
    for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d and model.valid_place(d) and d not in dirs:
            dirs.append(d)
    return dirs


def _extra_icon_dirs(environ):
    try:
        found = stores.extra_icon_dirs(environ)
    except Exception:                        # another module's trouble never stops the menu: no extra folders
        return []
    return [d for d in (found or []) if isinstance(d, str) and model.valid_place(d)]


def _is_picture_file(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def icon_paths(icon, environ=None):
    """Existing PNG or JPEG pictures for a menu entry's Icon value, largest first: an absolute path as is, else
    the hicolor theme of every data folder and of the sandbox export folders, then the pixmaps folders.
    Scalable icons are left out (their size cannot be read from a header)."""
    if not isinstance(icon, str) or not icon:
        return []
    if icon.startswith("/"):
        ok = model.valid_place(icon) and icon.lower().endswith(ICON_EXTS) and _is_picture_file(icon)
        return [icon] if ok else []
    if not _ICON_NAME.match(icon) or icon in (".", ".."):
        return []
    names = [icon] if icon.lower().endswith(ICON_EXTS) else [icon + ext for ext in ICON_EXTS]
    roots = [os.path.join(d, "icons") for d in _data_dirs(environ)]
    for d in _extra_icon_dirs(environ):
        roots.extend([os.path.join(d, "icons"), d] if os.path.basename(d) != "icons" else [d])
    out = []
    for size in ICON_SIZES:
        for root in roots:
            for name in names:
                p = os.path.join(root, "hicolor", size, "apps", name)
                if p not in out and _is_picture_file(p):
                    out.append(p)
    for d in _data_dirs(environ):
        for name in names:
            p = os.path.join(d, "pixmaps", name)
            if p not in out and _is_picture_file(p):
                out.append(p)
    return out


# ---------------------------------------------------------------- the order of 5.4

def _store_candidates(game, environ):
    try:
        found = stores.cover_candidates(game, environ)
    except Exception:                        # a store reader failing means no store pictures, never a crash
        return []
    out = []
    for c in found or []:
        if isinstance(c, model.Cover) and c.kind in _STORE_KINDS and model.valid_place(c.path):
            out.append(c)
    return out


def candidates(tile, game=None, app_icon="", environ=None, named=True):
    """The covers to try for `tile`, in the order of 5.4, the drawn cover always last. A tile set to the drawn
    cover gets only that. `named`: the picture must say what a game is called, so its icon is no choice; False where
    the name stands beside the picture (a row of a sheet). Paths may not exist: `acceptable` checks them."""
    picture = getattr(tile, "picture", model.PICTURE_AUTO)
    if picture == model.PICTURE_DRAWN:
        return [DRAWN]
    out = []
    if picture and model.valid_place(picture):
        out.append(model.Cover(model.COVER_CHOSEN, picture))
    if game is not None:
        out.extend(_store_candidates(game, environ))
    if game is None or not named:
        icon = app_icon or (getattr(game, "icon", "") if game is not None else "")
        out.extend(model.Cover(model.COVER_ICON, p) for p in icon_paths(icon, environ))
    out.append(DRAWN)
    return out


# ---------------------------------------------------------------- size from the header

def _png_size(head):
    if len(head) < 24 or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def _jpeg_size(fh, budget):
    """Walk the JPEG markers with seeks, reading only marker headers, at most `budget` bytes in all."""
    used = 2
    for _ in range(MAX_JPEG_SEGMENTS):
        b = fh.read(2)
        used += 2
        if len(b) != 2 or b[0] != 0xFF:
            return None
        marker = b[1]
        while marker == 0xFF:                      # fill bytes before a marker
            nxt = fh.read(1)
            used += 1
            if not nxt or used > budget:
                return None
            marker = nxt[0]
        if used > budget:
            return None
        if marker in _NO_LENGTH:
            continue
        if marker in (0xD9, 0xDA):                # end of picture or start of scan before any frame header
            return None
        raw = fh.read(2)
        used += 2
        if len(raw) != 2:
            return None
        length = struct.unpack(">H", raw)[0]
        if length < 2:
            return None
        if marker in _SOF:
            body = fh.read(5)
            used += 5
            if len(body) != 5 or used > budget:
                return None
            h, w = struct.unpack(">HH", body[1:5])
            return (w, h)
        fh.seek(length - 2, os.SEEK_CUR)
    return None


def _open_regular(path):
    """An open binary file for a regular file at a full path, never through a final link and never blocking on
    a pipe; None otherwise. Returns (file, size)."""
    if not model.valid_place(path):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return None
        return os.fdopen(fd, "rb"), st.st_size
    except OSError:
        os.close(fd)
        return None


def _probe(path):
    """(bytes, width, height) from the header, or None."""
    opened = _open_regular(path)
    if opened is None:
        return None
    fh, size = opened
    try:
        with fh:
            head = fh.read(24)
            if head.startswith(_PNG_SIG):
                wh = _png_size(head)
            elif head[:2] == b"\xff\xd8":
                fh.seek(2)
                wh = _jpeg_size(fh, HEADER_BYTES)
            else:
                wh = None
    except (OSError, ValueError, struct.error):
        return None
    if not wh or wh[0] < 1 or wh[1] < 1:
        return None
    return size, wh[0], wh[1]


def image_size(path):
    """(width, height) of a PNG or JPEG file read from its header (at most 64 KiB read), else None."""
    found = _probe(path)
    return (found[1], found[2]) if found else None


def acceptable(path):
    """True for a regular PNG or JPEG file of at most 20 MiB and at most 4096 px a side."""
    found = _probe(path)
    if not found:
        return False
    size, w, h = found
    return 0 < size <= model.MAX_COVER_BYTES and w <= model.MAX_COVER_SIDE and h <= model.MAX_COVER_SIDE


def pick(tile, game=None, app_icon="", environ=None, named=True):
    """The first acceptable cover in the order of 5.4, else the drawn cover (path "": peakcard draws it)."""
    for c in candidates(tile, game, app_icon, environ, named):
        if c.kind == model.COVER_DRAWN:
            return c
        if acceptable(c.path):
            return c
    return DRAWN


# ---------------------------------------------------------------- the 48-picture cache

def cache_key(path, w, h, mtime):
    """One cache entry per file, tile size and file time."""
    return "%dx%d@%r:%s" % (int(w), int(h), mtime, path)


class CoverCache(object):
    """Decoded pictures by key, at most `limit`: putting one more drops the least recently used. Not locked:
    the menu uses it from its main loop only."""

    def __init__(self, limit=model.MAX_COVERS):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit must be a whole number of at least 1")
        self.limit = limit
        self._items = collections.OrderedDict()

    def get(self, key, default=None):
        if key not in self._items:
            return default
        self._items.move_to_end(key)
        return self._items[key]

    def put(self, key, value):
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)

    def drop_all(self):
        self._items.clear()

    def keys(self):
        """Least recently used first."""
        return list(self._items)

    def __contains__(self, key):
        return key in self._items

    def __len__(self):
        return len(self._items)


# ---------------------------------------------------------------- decoding on a worker

def decode_default(path, w, h):
    """Decode a picture no larger than w x h (keeping its shape, never scaled up). The picture library is
    imported here, so nothing else in this module needs it. Not run by the unit tests."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    size = image_size(path)
    if not size:
        return None
    if size[0] <= w and size[1] <= h:
        return GdkPixbuf.Pixbuf.new_from_file(path)
    return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, int(w), int(h), True)


class Decoder(object):
    """One worker thread that decodes requested pictures and calls `deliver(key, picture or None)` on that
    thread. The thread starts with the first request and ends as soon as its queue is empty, so nothing runs
    while idle. At most 96 requests wait; past that the oldest is dropped. A repeated key is not queued twice."""

    def __init__(self, deliver, decode=None):
        self._deliver = deliver
        self._decode = decode or decode_default
        self._lock = threading.Lock()
        self._queue = collections.OrderedDict()
        self._thread = None
        self._generation = 0

    def request(self, key, path, w, h):
        with self._lock:
            if key in self._queue:
                return
            self._queue[key] = (path, w, h)
            while len(self._queue) > MAX_QUEUE:
                self._queue.popitem(last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="cover-decoder", daemon=True)
                self._thread.start()

    def cancel_all(self):
        """Forget every waiting request; a picture being decoded now is not delivered."""
        with self._lock:
            self._queue.clear()
            self._generation += 1

    def pending(self):
        with self._lock:
            return len(self._queue)

    def join(self, timeout=None):
        """Wait for the worker to finish (tests and shutdown)."""
        with self._lock:
            t = self._thread
        if t is not None:
            t.join(timeout)

    def _run(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                key, (path, w, h) = self._queue.popitem(last=False)
                generation = self._generation
            picture = None
            try:
                if acceptable(path):
                    picture = self._decode(path, w, h)
            except Exception:                # a picture that will not decode is shown as the drawn cover
                picture = None
            with self._lock:
                stale = generation != self._generation
            if not stale:
                try:
                    self._deliver(key, picture)
                except Exception:
                    pass
