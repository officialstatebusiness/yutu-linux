"""The tile file, ~/.config/yutu/terrace.json (5.2, 5.5): tolerant load, checks, locked atomic save, and the edits.

Pure: standard library, `model` and `actions` only; no GTK, nothing runs at import time but definitions. This is the only
module that opens the tile file. Looks, presets and look files never read or write it.

  load      the file, else its .bak, else nothing (the caller builds the starter set)
  save      under the lock: a file that loads cleanly becomes the .bak, then the new file is written atomically
  edit      lock, load (else the starter set), change, save, unlock: the CLI, `run` and the menu all use it

A tile that cannot be understood (unknown kind, a field that fails its check) is kept as Tile(id, kind, raw=...),
written back unchanged and shown as "Change link". A tile with an unusable id gets a new one made from the old (the same
on every load); a row with an unknown shape becomes wide; the tiles of a row that cannot be kept (a bad or repeated
id, past 8 rows) go to the end of Play (games) or Apps (the rest). Nothing here removes a tile the owner did not
unlink, except past the design's limits (200 a row) or when the tile is listed in no row at all.
"""

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import stat
import tempfile

from . import actions as A
from . import model as M

_INT_DIGITS = 20                               # a longer number in the file makes the file broken (hostile input)
_MAX_NOTES = 50
_COMMON_KEYS = ("title", "name", "picture", "added", "opened", "new")
_KIND_KEYS = {
    M.KIND_GAME: ("source", "runner", "ref"),
    M.KIND_APP: ("ref",),
    M.KIND_PLACE: ("ref",),
    M.KIND_ACTION: ("ref",),
    M.KIND_WEB: ("ref",),
    M.KIND_COMMAND: ("argv",),
}


# ---------------------------------------------------------------- from and to the JSON shape

def _note(notes, text):
    if len(notes) < _MAX_NOTES:
        notes.append(text)


def _whole(value):
    """A whole number of seconds >= 0, or None when the value is not one."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _raw_kind(obj):
    kind = obj.get("kind")
    return kind if isinstance(kind, str) and len(kind) <= 32 else ""


def _one_line(*texts):
    """No line break anywhere: the model's patterns end in "$", which also matches before one final newline."""
    return all(not isinstance(t, str) or ("\n" not in t and "\r" not in t) for t in texts)


def _good_tile_id(tid):
    """A tile id `run` can take: the model's pattern, one line, and no leading "-" (it would read as an option)."""
    return M.valid_tile_id(tid) and _one_line(tid) and not tid.startswith("-")


def _stable_id(old, taken):
    """A new tile id (the NEW_TILE_ID form) made from `old`, the same every time for the same `old` and `taken`."""
    if not isinstance(old, str):
        old = repr(old)
    digest = hashlib.sha256(old.encode("utf-8", "surrogatepass")).hexdigest()
    for at in range(0, len(digest) - 7, 8):
        tid = "t" + digest[at:at + 8]
        if tid not in taken:
            return tid
    n = int(digest[:8], 16)
    while True:                                    # never in practice: eight clashes in a row
        n = (n + 1) % (1 << 32)
        tid = "t%08x" % n
        if tid not in taken:
            return tid


def _tile_from(tid, obj):
    """One stored tile -> Tile. Anything not understood comes back as Tile(id, kind, raw=obj)."""
    kind = obj.get("kind")
    if not isinstance(kind, str) or kind not in M.KINDS:
        return M.Tile(tid, _raw_kind(obj), raw=obj)
    fields = {}
    for key in _KIND_KEYS[kind]:
        value = obj.get(key, [] if key == "argv" else "")
        if key == "argv":
            if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
                return M.Tile(tid, kind, raw=obj)
            fields["argv"] = tuple(value)
        else:
            if not isinstance(value, str):
                return M.Tile(tid, kind, raw=obj)
            fields[key] = value
    title = obj.get("title", "")
    picture = obj.get("picture", M.PICTURE_AUTO)
    added = _whole(obj.get("added", 0))
    opened = _whole(obj.get("opened", 0))
    new = obj.get("new", False)
    if (not isinstance(title, str) or not isinstance(picture, str) or added is None or opened is None
            or not isinstance(new, bool)):
        return M.Tile(tid, kind, raw=obj)
    tile = M.Tile(tid, kind, title=M.clean_title(title), picture=picture, added=added, opened=opened, new=new,
                  name=M.clean_title(obj.get("name", "")), **fields)
    if M.tile_problem(tile) or not _one_line(tile.source, tile.runner, tile.ref):
        return M.Tile(tid, kind, raw=obj)
    return tile


def _empty_rows():
    return tuple(M.Row(rid, title, shape) for rid, title, shape in M.STARTER_ROWS)


def empty_doc():
    """The two starter rows with nothing in them, first run not done."""
    return M.Doc(rows=_empty_rows(), tiles={}, unlinked=(), first_run_done=False)


def from_json(data):
    """A parsed tile file -> (Doc, notes). `notes` lists what was fixed (for logs). Raises ValueError when `data`
    is not a tile file at all (not an object, an unknown version, rows not a list or tiles not an object)."""
    if not isinstance(data, dict):
        raise ValueError("not a tile file")
    version = data.get("version", M.TILE_FILE_VERSION)
    if isinstance(version, bool) or version != M.TILE_FILE_VERSION:
        raise ValueError("unknown tile file version")
    rows_in = data.get("rows", [])
    tiles_in = data.get("tiles", {})
    if not isinstance(rows_in, list) or not isinstance(tiles_in, dict):
        raise ValueError("not a tile file")
    notes = []

    # Every step below is linear in the size of the file: a damaged or hostile file (up to 4 MiB of rows or ids)
    # must load in a moment, under the lock (5.5; hard rule 5).
    stored = {}                                    # id as written in the file -> its object
    bad_ids = []
    for tid, obj in tiles_in.items():
        if not isinstance(obj, dict):
            _note(notes, "dropped a tile entry that is not an object")
            continue
        stored[tid] = obj
        if not _good_tile_id(tid):
            bad_ids.append(tid)
    # A tile whose id cannot be used (a leading "-" would read as an option of `run`; spaces, line breaks, odd
    # characters) is kept under a new id made from the old one, so every load of the same file gives the same id
    # and the next save writes it (3.6: a tile is never removed without the owner asking).
    renamed = {}
    taken = set(tid for tid in stored if _good_tile_id(tid))
    for tid in bad_ids:
        new_id = _stable_id(tid, taken)
        taken.add(new_id)
        renamed[tid] = new_id
    if renamed:
        _note(notes, "gave %d tile(s) with an unusable id a new id" % len(renamed))

    starter_shapes = dict((rid, shape) for rid, _t, shape in M.STARTER_ROWS)
    starter_titles = dict((rid, title) for rid, title, _s in M.STARTER_ROWS)
    starter_ids = frozenset(starter_shapes)
    rows = []                                      # [id, title, shape, [tile ids]] while building
    row_ids = set()
    own_rows = 0                                   # rows other than Play and Apps kept so far
    homeless = []                                  # tiles of rows that cannot be kept: they go to Play or Apps
    used = set()

    def take(listed):
        """The usable tile ids of one row's list, at most MAX_TILES_PER_ROW, each tile once in the whole file."""
        ids = []
        skipped = over = 0
        for tid in listed:
            if not isinstance(tid, str) or tid not in stored or tid in used:
                skipped += 1
                continue
            if len(ids) >= M.MAX_TILES_PER_ROW:
                over += 1
                break
            used.add(tid)
            ids.append(renamed.get(tid, tid))
        return ids, skipped, over

    for obj in rows_in:
        if not isinstance(obj, dict):
            _note(notes, "dropped a row: not an object")
            continue
        listed = obj.get("tiles", [])
        if not isinstance(listed, list):
            listed = []
            _note(notes, "a row's tile list was not a list")
        rid = obj.get("id")
        good_id = M.valid_row_id(rid) and _one_line(rid) and rid not in row_ids
        if not good_id or (rid not in starter_ids and own_rows >= M.MAX_ROWS - len(starter_ids)):
            ids, _skipped, over = take(listed)
            homeless.extend(ids)
            _note(notes, "a row with a bad or repeated id, or over %d rows, was folded into Play and Apps"
                  % M.MAX_ROWS)
            if over:
                _note(notes, "a row held over %d tiles" % M.MAX_TILES_PER_ROW)
            continue
        row_ids.add(rid)
        if rid not in starter_ids:
            own_rows += 1
        shape = obj.get("shape")
        if shape not in M.SHAPES:
            shape = starter_shapes.get(rid, M.SHAPE_WIDE)      # DECIDED: an unknown shape becomes wide; row kept
            _note(notes, "row %s: shape reset" % rid)
        title = M.clean_title(obj.get("title")) or starter_titles.get(rid, rid)
        ids, skipped, over = take(listed)
        if skipped:
            _note(notes, "row %s: dropped %d missing or repeated tile id(s)" % (rid, skipped))
        if over:
            _note(notes, "row %s: over %d tiles" % (rid, M.MAX_TILES_PER_ROW))
        rows.append([rid, title, shape, ids])

    # Play and Apps always exist: Play first when missing, Apps right after Play.
    if M.ROW_PLAY not in row_ids:
        rows.insert(0, [M.ROW_PLAY, starter_titles[M.ROW_PLAY], starter_shapes[M.ROW_PLAY], []])
    if M.ROW_APPS not in row_ids:
        at = [r[0] for r in rows].index(M.ROW_PLAY) + 1
        rows.insert(at, [M.ROW_APPS, starter_titles[M.ROW_APPS], starter_shapes[M.ROW_APPS], []])

    by_id = dict((r[0], r) for r in rows)
    back = dict((new, old) for old, new in renamed.items())
    lost = 0
    for tid in homeless:                           # games to Play, everything else to Apps (5.2), at the end
        obj = stored[back.get(tid, tid)]
        target = by_id[M.row_for_kind(obj.get("kind"))]
        if len(target[3]) < M.MAX_TILES_PER_ROW:
            target[3].append(tid)
        else:
            lost += 1
    if lost:
        _note(notes, "dropped %d tile(s): Play or Apps already held %d" % (lost, M.MAX_TILES_PER_ROW))
    rows = [M.Row(rid, title, shape, tuple(ids)) for rid, title, shape, ids in rows]

    tiles = {}
    for row in rows:
        for tid in row.tiles:
            tile = _tile_from(tid, stored[back.get(tid, tid)])
            if tile.raw is not None:
                _note(notes, "tile %s kept as a broken link" % tid)
            tiles[tid] = tile
    dropped = len(stored) - len(tiles)
    if dropped:
        _note(notes, "dropped %d tile(s) listed in no row" % dropped)

    unlinked = []
    seen = set()
    raw_unlinked = data.get("unlinked", [])
    if isinstance(raw_unlinked, list):
        for key in raw_unlinked:
            if M.parse_game_key(key) is not None and _one_line(key) and key not in seen:
                seen.add(key)
                unlinked.append(key)
    unlinked = unlinked[-M.MAX_UNLINKED:]
    first = data.get("first_run_done", False)
    return (M.Doc(rows=tuple(rows), tiles=tiles, unlinked=tuple(unlinked), first_run_done=first is True),
            notes)


def tile_to_json(tile):
    """One Tile -> the stored object. A tile kept as `raw` is written back unchanged."""
    if tile.raw is not None:
        return tile.raw
    out = {"kind": tile.kind}
    for key in _KIND_KEYS.get(tile.kind, ()):
        value = getattr(tile, key)
        if value:
            out[key] = list(value) if key == "argv" else value
    if tile.title:
        out["title"] = tile.title
    if tile.name:
        out["name"] = tile.name
    if tile.picture:
        out["picture"] = tile.picture
    if tile.added:
        out["added"] = int(tile.added)
    if tile.opened:
        out["opened"] = int(tile.opened)
    if tile.new:
        out["new"] = True
    return out


def to_json(doc):
    """Doc -> the section 2 shape of CONTRACT.md. Only tiles that sit in a row are written."""
    rows = []
    tiles = {}
    for row in doc.rows:
        rows.append({"id": row.id, "title": row.title, "shape": row.shape, "tiles": list(row.tiles)})
        for tid in row.tiles:
            if tid in doc.tiles:
                tiles[tid] = tile_to_json(doc.tiles[tid])
    return {"version": M.TILE_FILE_VERSION, "rows": rows, "tiles": tiles,
            "unlinked": list(doc.unlinked)[-M.MAX_UNLINKED:], "first_run_done": bool(doc.first_run_done)}


# ---------------------------------------------------------------- reading and writing

def _bak_path(path):
    return path + ".bak"


def _parse_int(text):
    if len(text) > _INT_DIGITS:
        raise ValueError("number too long")
    return int(text)


def _read_bytes(path):
    """The bytes of a regular file of at most MAX_TILE_FILE_BYTES, or None. Never blocks on a pipe or device."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except (OSError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > M.MAX_TILE_FILE_BYTES:
            return None
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total > M.MAX_TILE_FILE_BYTES:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def parse_bytes(data):
    """The bytes of a tile file -> (Doc, notes), or None when they are not a usable tile file."""
    if data is None:
        return None
    try:
        parsed = json.loads(data.decode("utf-8", errors="replace"), parse_int=_parse_int)
        return from_json(parsed)
    except (ValueError, RecursionError, TypeError):
        return None


def _load_unlocked(environ):
    path = M.tile_file_path(environ)
    notes = []
    for where, p in (("file", path), ("bak", _bak_path(path))):
        got = parse_bytes(_read_bytes(p))
        if got is not None:
            return got[0], where, notes + got[1]
        notes.append("%s missing or broken" % where)
    return None, "none", notes


def load(environ=None):
    """(Doc or None, where, notes): `where` is "file", "bak" or "none". Never raises for a bad file."""
    return _load_unlocked(environ)


def _fsync_dir(folder):
    try:
        fd = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_atomic(path, data):
    """`data` (bytes) to `path`: a temporary file in the same folder, flushed, synced, mode 0600, os.replace."""
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".terrace-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _ensure_folder(environ):
    folder = os.path.dirname(M.tile_file_path(environ))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


def _write(doc, environ):
    """The save itself; the caller holds the lock."""
    path = M.tile_file_path(environ)
    folder = _ensure_folder(environ)
    data = (json.dumps(to_json(doc), ensure_ascii=False, separators=(",", ":"), sort_keys=False) + "\n")
    data = data.encode("utf-8")
    if len(data) > M.MAX_TILE_FILE_BYTES:
        raise OSError(errno.EFBIG, "the tile file would be too big")
    current = _read_bytes(path)
    if current is not None and parse_bytes(current) is not None:
        _write_atomic(_bak_path(path), current)       # a broken file never replaces a good .bak
    _write_atomic(path, data)
    _fsync_dir(folder)
    return path


@contextlib.contextmanager
def locked(environ=None):
    """Hold ~/.config/yutu/terrace.lock (exclusive). Raises OSError when the lock cannot be taken."""
    _ensure_folder(environ)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(M.tile_lock_path(environ), flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def save(doc, environ=None):
    """Save under the lock with one .bak; returns the path. Raises OSError only when it cannot write."""
    if not isinstance(doc, M.Doc):
        raise TypeError("not a Doc")
    with locked(environ):
        return _write(doc, environ)


def edit(change, environ=None, starter=None):
    """Lock, load (else starter(), else an empty two-row Doc), doc = change(doc), save, unlock. Returns the Doc.
    Nothing is written when `change` hands back the very Doc it was given from a clean file."""
    with locked(environ):
        doc, where, _notes = _load_unlocked(environ)
        if doc is None:
            doc = starter() if starter is not None else None
            if not isinstance(doc, M.Doc):
                doc = empty_doc()
        new = change(doc)
        if not isinstance(new, M.Doc):
            raise TypeError("change() must return a Doc")
        if new is doc and where == "file":
            return doc
        _write(new, environ)
        return new


# ---------------------------------------------------------------- the starter set (3.1, 5.2 item 6)

def _categories(app):
    value = getattr(app, "categories", ())
    if isinstance(value, str):
        return [c for c in value.split(";") if c]
    if isinstance(value, (list, tuple, set, frozenset)):
        return [c for c in value if isinstance(c, str)]
    return []


def _is_shown(app):
    """Whether the app grid shows this entry: a hidden one never becomes a starter tile."""
    try:
        from yutudock import apps as dock_apps
    except ImportError:
        return not getattr(app, "nodisplay", False)
    return dock_apps.shown(app) if isinstance(app, dock_apps.App) else not getattr(app, "nodisplay", False)


def starter_app_ids(apps):
    """STARTER_APPS resolved against {id: app}: the fixed id when installed, else the first id (A to Z) that the app
    grid shows and whose Categories hold the role's category. Missing roles are left out; no id twice."""
    if not isinstance(apps, dict):
        return ()
    installed = sorted(i for i in apps if M.valid_app_id(i))
    out = []
    for _role, fixed, category in M.STARTER_APPS:
        pick = None
        if fixed:
            if fixed in apps and M.valid_app_id(fixed):
                pick = fixed
        elif category:
            for app_id in installed:
                app = apps[app_id]
                if app_id not in out and category in _categories(app) and _is_shown(app):
                    pick = app_id
                    break
        if pick and pick not in out:
            out.append(pick)
    return tuple(out)


def _game_spec(game):
    return M.LinkSpec(M.KIND_GAME, game.source, game.runner, game.ref)


def starter_doc(games, app_ids, now):
    """Play: up to FIRST_RUN_GAMES of `games` (already sorted most recent first); Apps: `app_ids`, then the starter
    actions (AI Code, Desktop). first_run_done is True once there is a game."""
    doc = empty_doc()
    count = 0
    for game in games or ():
        if count >= M.FIRST_RUN_GAMES:
            break
        try:
            doc, tid = add(doc, _game_spec(game), now)
        except (ValueError, AttributeError, TypeError):
            continue
        if tid is not None:
            count += 1
    for app_id in app_ids or ():
        try:
            doc, _tid = add(doc, M.LinkSpec(M.KIND_APP, ref=app_id), now)
        except ValueError:
            continue
    for name in M.STARTER_ACTIONS:
        doc, _tid = add(doc, M.LinkSpec(M.KIND_ACTION, ref=name), now)
    return doc._replace(first_run_done=count > 0)


# ---------------------------------------------------------------- edits (each returns a new Doc)

def _norm_spec(spec):
    if not isinstance(spec, M.LinkSpec):
        raise ValueError("not a link spec")
    return spec._replace(argv=tuple(spec.argv or ()))


def _row_index(doc, row_id):
    for i, row in enumerate(doc.rows):
        if row.id == row_id:
            return i
    raise KeyError(row_id)


def _where(doc, tile_id):
    """(row index, place in the row) of a tile. Raises KeyError for a tile that is in no row."""
    if tile_id not in doc.tiles:
        raise KeyError(tile_id)
    for i, row in enumerate(doc.rows):
        if tile_id in row.tiles:
            return i, row.tiles.index(tile_id)
    raise KeyError(tile_id)


def _set_row(doc, index, tiles):
    rows = list(doc.rows)
    rows[index] = rows[index]._replace(tiles=tuple(tiles))
    return tuple(rows)


def _game_key_of(tile):
    if tile.kind != M.KIND_GAME or tile.raw is not None:
        return None
    try:
        return M.game_key(tile.source, tile.runner, tile.ref)
    except ValueError:
        return None


def _without_unlinked(unlinked, key):
    return tuple(k for k in unlinked if k != key) if key else tuple(unlinked)


def _check_spec(spec):
    probe = M.Tile("t00000000", spec.kind, spec.source, spec.runner, spec.ref, spec.argv)
    if M.tile_problem(probe) or not _one_line(spec.kind, spec.source, spec.runner, spec.ref):
        raise ValueError("not a valid link: %s" % (M.tile_problem(probe) or "line break"))


def _same(tile, spec):
    return tile.raw is None and M.same_thing(M.spec_of(tile)) == M.same_thing(spec)


def add(doc, spec, now, title="", first=False):
    """Link `spec` into its row (games: Play, everything else: Apps), at the front when `first`. Returns
    (Doc, tile id); the same spec already in that row gives back its id; a full row gives (doc, None). Raises
    ValueError for a spec that fails its check."""
    spec = _norm_spec(spec)
    _check_spec(spec)
    rid = M.row_for_kind(spec.kind)
    if rid not in [r.id for r in doc.rows]:              # a Doc built by hand; a loaded one always has both
        for sid, stitle, sshape in M.STARTER_ROWS:
            if sid == rid:
                doc = doc._replace(rows=tuple(doc.rows) + (M.Row(sid, stitle, sshape),))
    ri = _row_index(doc, rid)
    row = doc.rows[ri]
    for tid in row.tiles:
        tile = doc.tiles.get(tid)
        if tile is not None and _same(tile, spec):
            return doc, tid
    if len(row.tiles) >= M.MAX_TILES_PER_ROW:
        return doc, None
    tid = M.new_tile_id(set(doc.tiles))
    tile = M.Tile(tid, spec.kind, spec.source, spec.runner, spec.ref, spec.argv, title=M.clean_title(title),
                  added=max(0, int(now)))
    tiles = dict(doc.tiles)
    tiles[tid] = tile
    order = (tid,) + row.tiles if first else row.tiles + (tid,)
    return (doc._replace(rows=_set_row(doc, ri, order), tiles=tiles,
                         unlinked=_without_unlinked(doc.unlinked, _game_key_of(tile))), tid)


def unlink(doc, tile_id):
    """Take a tile out. A game's key goes into `unlinked`, so it is not added again by itself."""
    ri, at = _where(doc, tile_id)
    tile = doc.tiles[tile_id]
    tiles = dict(doc.tiles)
    del tiles[tile_id]
    order = doc.rows[ri].tiles[:at] + doc.rows[ri].tiles[at + 1:]
    unlinked = doc.unlinked
    key = _game_key_of(tile)
    if key:
        unlinked = (_without_unlinked(unlinked, key) + (key,))[-M.MAX_UNLINKED:]
    return doc._replace(rows=_set_row(doc, ri, order), tiles=tiles, unlinked=unlinked)


def restore(doc, tile, row_id, index):
    """The 5 s Undo after Unlink: `tile` back into `row_id` at `index` (clamped). If the same link is in that row
    again meanwhile, or the row is full, the Doc comes back unchanged."""
    ri = _row_index(doc, row_id)
    row = doc.rows[ri]
    if tile.raw is None:
        for tid in row.tiles:
            other = doc.tiles.get(tid)
            if other is not None and _same(other, M.spec_of(tile)):
                return doc
    if len(row.tiles) >= M.MAX_TILES_PER_ROW:
        return doc
    if not _good_tile_id(tile.id) or tile.id in doc.tiles:
        tile = tile._replace(id=M.new_tile_id(set(doc.tiles)))
    at = max(0, min(int(index), len(row.tiles)))
    tiles = dict(doc.tiles)
    tiles[tile.id] = tile
    order = row.tiles[:at] + (tile.id,) + row.tiles[at:]
    return doc._replace(rows=_set_row(doc, ri, order), tiles=tiles,
                        unlinked=_without_unlinked(doc.unlinked, _game_key_of(tile)))


def move(doc, tile_id, index):
    """Move a tile to `index` (clamped) within its own row."""
    ri, at = _where(doc, tile_id)
    order = list(doc.rows[ri].tiles)
    del order[at]
    to = max(0, min(int(index), len(order)))
    order.insert(to, tile_id)
    return doc._replace(rows=_set_row(doc, ri, order))


def _replace_tile(doc, tile):
    tiles = dict(doc.tiles)
    tiles[tile.id] = tile
    return doc._replace(tiles=tiles)


def rename(doc, tile_id, title):
    """The owner's own title ("" goes back to the automatic one). A tile kept as raw is left as it is."""
    _where(doc, tile_id)
    tile = doc.tiles[tile_id]
    if tile.raw is not None:
        return doc
    return _replace_tile(doc, tile._replace(title=M.clean_title(title)))


def set_picture(doc, tile_id, value):
    """"" (automatic), "drawn" or a full path. Raises ValueError for anything else."""
    _where(doc, tile_id)
    if not M.valid_picture(value):
        raise ValueError("not a picture value")
    tile = doc.tiles[tile_id]
    if tile.raw is not None:
        return doc
    return _replace_tile(doc, tile._replace(picture=value))


def relink(doc, tile_id, spec, repair=False):
    """Change what a tile opens; its id stays. `repair`: its link was broken, so the owner's own title and picture stay
    with it; a tile that worked gets those of the new thing. When the new kind belongs in the other row the tile goes
    to the end of that row; if that row is full, or a tile opens `spec` already, the Doc comes back unchanged."""
    spec = _norm_spec(spec)
    _check_spec(spec)
    ri, at = _where(doc, tile_id)
    if find(doc, spec) is not None:
        return doc
    old = doc.tiles[tile_id]
    if old.raw is not None:
        title = M.clean_title(old.raw.get("title", ""))
        picture = old.raw.get("picture", M.PICTURE_AUTO)
        added = _whole(old.raw.get("added", 0)) or 0
    else:
        title, picture, added = (old.title, old.picture, old.added) if repair else ("", M.PICTURE_AUTO, old.added)
    if not M.valid_picture(picture):
        picture = M.PICTURE_AUTO
    tile = M.Tile(tile_id, spec.kind, spec.source, spec.runner, spec.ref, spec.argv, title=title, picture=picture,
                  added=added)
    target = _row_index(doc, M.row_for_kind(spec.kind))
    rows = doc.rows
    if target != ri and doc.rows[ri].id in (M.ROW_PLAY, M.ROW_APPS):
        if len(doc.rows[target].tiles) >= M.MAX_TILES_PER_ROW:
            return doc
        rows = _set_row(doc, ri, doc.rows[ri].tiles[:at] + doc.rows[ri].tiles[at + 1:])
        rows = list(rows)
        rows[target] = rows[target]._replace(tiles=rows[target].tiles + (tile_id,))
        rows = tuple(rows)
    out = _replace_tile(doc, tile)._replace(rows=rows)
    return out._replace(unlinked=_without_unlinked(out.unlinked, _game_key_of(tile)))


def mark_opened(doc, tile_id, now):
    """Note when Yutu last opened the tile (5.3) and clear its "new" mark."""
    _where(doc, tile_id)
    tile = doc.tiles[tile_id]
    if tile.raw is not None:
        return doc
    return _replace_tile(doc, tile._replace(opened=max(0, int(now)), new=False))


def _linked_keys(doc):
    keys = set()
    for row in doc.rows:
        for tid in row.tiles:
            tile = doc.tiles.get(tid)
            key = _game_key_of(tile) if tile is not None else None
            if key:
                keys.add(key)
    return keys


def first_run(doc, games, now):
    """When first_run_done is False: link up to FIRST_RUN_GAMES of `games` (most recent first) that are not linked
    or unlinked. It is done once a game is linked: with no game at all it waits for the first one, so the card comes
    then and the first store does not flood the row. The caller shows first_show_words() when this linked a game."""
    if doc.first_run_done:
        return doc
    linked = _linked_keys(doc)
    skip = set(doc.unlinked)
    count = 0
    for game in games or ():
        if count >= M.FIRST_RUN_GAMES:
            break
        key = getattr(game, "key", None)
        if key in linked or key in skip:
            continue
        try:
            doc, tid = add(doc, _game_spec(game), now)
        except (ValueError, AttributeError, TypeError):
            continue
        if tid is None:
            break
        linked.add(key)
        count += 1
    return doc._replace(first_run_done=True) if linked else doc


def _to_add(doc, new_games):
    skip = _linked_keys(doc) | set(doc.unlinked)
    return [g for g in new_games or () if getattr(g, "key", None) not in skip]


def left_over(doc, new_games):
    """How many of `new_games` auto_add() would leave to Search."""
    return max(0, len(_to_add(doc, new_games)) - M.FIRST_RUN_GAMES)


def auto_add(doc, new_games, now):
    """"Add new games automatically": the new games that are neither linked nor unlinked go first in Play with the
    "new" mark, at most FIRST_RUN_GAMES of them. The first of `new_games` ends up first."""
    linked = _linked_keys(doc)
    for game in reversed(_to_add(doc, new_games)[:M.FIRST_RUN_GAMES]):
        key = getattr(game, "key", None)
        if key in linked:
            continue
        try:
            doc, tid = add(doc, _game_spec(game), now, first=True)
        except (ValueError, AttributeError, TypeError):
            continue
        if tid is not None:
            doc = _replace_tile(doc, doc.tiles[tid]._replace(new=True))
            linked.add(key)
    return doc


def remember_names(doc, games, apps):
    """Keep in each tile what the computer calls its game or app now, so that it still has its name when that is gone.
    `games`: {key: Game}; `apps`: {id: app}. The very Doc comes back when nothing changed."""
    tiles = {}
    for tid, tile in doc.tiles.items():
        name = ""
        if tile.raw is None and tile.kind == M.KIND_GAME:
            name = M.clean_title(getattr(games.get(_game_key_of(tile)), "title", ""))
        elif tile.raw is None and tile.kind == M.KIND_APP:
            name = M.clean_title(getattr(apps.get(tile.ref), "name", ""))
        if name and name not in (tile.name, M.TEXT_UNNAMED_GAME):
            tiles[tid] = tile._replace(name=name)
    return doc._replace(tiles=dict(doc.tiles, **tiles)) if tiles else doc


def find(doc, spec):
    """The id of the first tile (rows in order) that opens `spec`, or None."""
    try:
        spec = _norm_spec(spec)
    except ValueError:
        return None
    for row in doc.rows:
        for tid in row.tiles:
            tile = doc.tiles.get(tid)
            if tile is not None and _same(tile, spec):
                return tid
    return None


def linked_specs(doc):
    """{"KIND:REF", ...} of every understood, linkable tile in a row (the ticks of the Link sheet); for an action that
    is an app too, both."""
    out = set()
    for row in doc.rows:
        for tid in row.tiles:
            tile = doc.tiles.get(tid)
            if tile is None or tile.raw is not None or tile.kind not in M.LINKABLE_KINDS:
                continue
            try:
                spec = M.spec_of(tile)
                out.update((M.link_spec(spec), M.link_spec(M.same_thing(spec))))
            except ValueError:
                continue
    return out


def _place_title(path):
    """What the Places tab calls a standard folder, gone or not (the home folder is not called by the person's user
    name), else the last part of the path."""
    for title, known in A.place_table():
        if known == path:
            return title
    return M.clean_title(os.path.basename(path.rstrip("/"))) or "/"


def tile_title(tile, game=None, app_name=""):
    """Own title, else the game's, the app's, the folder's, the action's, else the name it had last. Never empty, and
    never an id: a person cannot read one."""
    unknown = {M.KIND_GAME: M.TEXT_UNKNOWN_GAME, M.KIND_APP: M.TEXT_UNKNOWN_APP}.get(tile.kind, M.TEXT_UNKNOWN_LINK)
    if tile.raw is not None:
        return M.clean_title(tile.raw.get("title", "")) or M.clean_title(tile.raw.get("name", "")) or unknown
    if tile.title:
        return tile.title
    if tile.kind == M.KIND_GAME and game is not None:
        title = M.clean_title(getattr(game, "title", ""))
        if title:
            return title
    if tile.kind == M.KIND_APP and app_name:
        title = M.clean_title(app_name)
        if title:
            return title
    if tile.kind == M.KIND_PLACE and tile.ref:
        return _place_title(tile.ref)
    if tile.kind == M.KIND_ACTION:
        title = M.ACTION_TITLES.get(tile.ref, "")
        if title:
            return title
    return tile.name or unknown
