"""Covers from the computer (covers.py; design 5.4, tests 12.1 "Covers" and "Imports").
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p test_covers.py

The store paths come from stores.py through `cover_candidates(game, environ=None)`; here a fake with that
signature stands in, so these tests check covers.py's order and limits, not where each store keeps its files."""

import ast
import importlib
import os
import struct
import sys
import tempfile
import threading
import types
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)

from moonterrace import model  # noqa: E402

try:                                          # the real stores.py, when it is there; covers.py imports it
    from moonterrace import stores as _real_stores  # noqa: E402,F401
except ImportError:
    _fake = types.ModuleType("moonterrace.stores")
    _fake.cover_candidates = lambda game, environ=None: []
    _fake.extra_icon_dirs = lambda environ=None: []
    sys.modules["moonterrace.stores"] = _fake
    import moonterrace as _pkg  # noqa: E402
    _pkg.stores = _fake

from moonterrace import covers as C  # noqa: E402

COVERS_FILE = os.path.join(LIB, "moonterrace", "covers.py")
NETWORK = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "poplib", "imaplib", "nntplib", "telnetlib",
           "xmlrpc", "socketserver", "asyncio", "selectors", "webbrowser", "requests", "urllib3", "aiohttp",
           "httpx"}


def png_bytes(w, h, body=b""):
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return b"\x89PNG\r\n\x1a\n" + chunk + body


def jpeg_bytes(w, h, segments=()):
    out = b"\xff\xd8"
    for size in segments:                     # application segments before the frame header
        out += b"\xff\xe1" + struct.pack(">H", size + 2) + b"\0" * size
    sof = struct.pack(">BHHB", 8, h, w, 3) + b"\0" * 9
    out += b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
    return out + b"\xff\xda\0\x02" + b"\0" * 32 + b"\xff\xd9"


class FakeStores(object):
    """The contract's stores functions over a fake folder: owner art, the client cache in its newer folder
    layout and its older flat layout, then the launcher's cache, in that order."""

    def __init__(self, root):
        self.root = root
        self.icon_dirs = []
        self.calls = 0

    def paths(self, ref):
        r = self.root
        return [(model.COVER_OWNER_ART, os.path.join(r, "client", "userdata", "7", "config", "grid", ref + "p.png")),
                (model.COVER_STORE_CACHE, os.path.join(r, "client", "appcache", "librarycache", ref,
                                                       "library_600x900.jpg")),
                (model.COVER_STORE_CACHE, os.path.join(r, "client", "appcache", "librarycache",
                                                       ref + "_library_600x900.jpg")),
                (model.COVER_LAUNCHER_CACHE, os.path.join(r, "launcher", "images-cache", "ab" * 32))]

    def cover_candidates(self, game, environ=None):
        self.calls += 1
        return [model.Cover(k, p) for k, p in self.paths(game.ref)]

    def extra_icon_dirs(self, environ=None):
        return list(self.icon_dirs)


class Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.env = {"HOME": self.root, "XDG_DATA_DIRS": os.path.join(self.root, "usr", "share")}
        self.fake = FakeStores(self.root)
        self.saved = C.stores
        C.stores = self.fake
        self.game = model.Game(key="client:440", source=model.SOURCE_CLIENT, runner="", ref="440", title="Moon")
        self.tile = model.Tile(id="t00000001", kind=model.KIND_GAME, source=model.SOURCE_CLIENT, ref="440")

    def tearDown(self):
        C.stores = self.saved
        self.tmp.cleanup()

    def put(self, path, data=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(png_bytes(600, 900) if data is None else data)
        return path


class Order(Base):

    def store_path(self, i):
        return self.fake.paths("440")[i][1]

    def test_nothing_on_disk_gives_the_drawn_cover(self):
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env), model.Cover(model.COVER_DRAWN, ""))

    def test_older_flat_layout_alone(self):
        self.put(self.store_path(2), jpeg_bytes(600, 900))
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env),
                         model.Cover(model.COVER_STORE_CACHE, self.store_path(2)))

    def test_newer_layout_before_the_flat_one(self):
        self.put(self.store_path(2), jpeg_bytes(600, 900))
        self.put(self.store_path(1), jpeg_bytes(600, 900))
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env).path, self.store_path(1))

    def test_owner_art_before_both_caches(self):
        for i in (1, 2, 3):
            self.put(self.store_path(i))
        self.put(self.store_path(0))
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env),
                         model.Cover(model.COVER_OWNER_ART, self.store_path(0)))

    def test_launcher_cache_after_the_client_caches(self):
        self.put(self.store_path(3))
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env),
                         model.Cover(model.COVER_LAUNCHER_CACHE, self.store_path(3)))

    def test_chosen_picture_first(self):
        for i in range(4):
            self.put(self.store_path(i))
        chosen = self.put(os.path.join(self.root, "Pictures", "mine.png"))
        tile = self.tile._replace(picture=chosen)
        self.assertEqual(C.pick(tile, self.game, environ=self.env), model.Cover(model.COVER_CHOSEN, chosen))
        got = C.candidates(tile, self.game, environ=self.env)
        self.assertEqual([c.kind for c in got],
                         [model.COVER_CHOSEN, model.COVER_OWNER_ART, model.COVER_STORE_CACHE,
                          model.COVER_STORE_CACHE, model.COVER_LAUNCHER_CACHE, model.COVER_DRAWN])

    def test_a_missing_chosen_picture_falls_through(self):
        self.put(self.store_path(1))
        tile = self.tile._replace(picture=os.path.join(self.root, "gone.png"))
        self.assertEqual(C.pick(tile, self.game, environ=self.env).path, self.store_path(1))

    def test_drawn_setting_ignores_every_picture(self):
        for i in range(4):
            self.put(self.store_path(i))
        tile = self.tile._replace(picture=model.PICTURE_DRAWN)
        self.assertEqual(C.candidates(tile, self.game, environ=self.env), [model.Cover(model.COVER_DRAWN, "")])
        self.assertEqual(C.pick(tile, self.game, environ=self.env).kind, model.COVER_DRAWN)
        self.assertEqual(self.fake.calls, 0)

    def test_icon_after_the_stores_and_before_the_drawn_cover(self):
        icon = self.put(os.path.join(self.root, "usr", "share", "icons", "hicolor", "256x256", "apps",
                                     "org.yutu.Moon.png"), png_bytes(256, 256))
        app = model.Tile(id="t00000002", kind=model.KIND_APP, ref="org.yutu.Moon")
        self.assertEqual(C.pick(app, app_icon="org.yutu.Moon", environ=self.env),
                         model.Cover(model.COVER_ICON, icon))
        self.put(self.store_path(3))
        game = self.game._replace(icon="org.yutu.Moon")
        self.assertEqual(C.pick(self.tile, game, environ=self.env).kind, model.COVER_LAUNCHER_CACHE)
        self.assertEqual(C.candidates(self.tile, game, environ=self.env, named=False)[-2:],
                         [model.Cover(model.COVER_ICON, icon), model.Cover(model.COVER_DRAWN, "")])
        # a game's tile has no name under it: the drawn cover carries it, a small icon alone would not
        kinds = [c.kind for c in C.candidates(self.tile, game, environ=self.env)]
        self.assertEqual((model.COVER_ICON in kinds, kinds[-1]), (False, model.COVER_DRAWN))

    def test_named_decides_whether_a_games_icon_will_do(self):
        icon = self.put(os.path.join(self.root, "usr", "share", "icons", "hicolor", "256x256", "apps",
                                     "org.yutu.Moon.png"), png_bytes(256, 256))
        game = self.game._replace(icon="org.yutu.Moon")
        self.assertEqual(C.pick(self.tile, game, environ=self.env, named=True), model.Cover(model.COVER_DRAWN, ""))
        self.assertEqual(C.pick(self.tile, game, environ=self.env, named=False), model.Cover(model.COVER_ICON, icon))
        app = model.Tile(id="t00000002", kind=model.KIND_APP, ref="org.yutu.Moon")      # its name stands under it
        self.assertEqual(C.pick(app, app_icon="org.yutu.Moon", environ=self.env, named=True).kind, model.COVER_ICON)

    def test_icon_sizes_largest_first_and_export_folders(self):
        small = self.put(os.path.join(self.root, "usr", "share", "icons", "hicolor", "48x48", "apps", "moon.png"))
        big = self.put(os.path.join(self.root, ".local", "share", "icons", "hicolor", "512x512", "apps",
                                    "moon.png"))
        export = os.path.join(self.root, "exports", "share")
        mid = self.put(os.path.join(export, "icons", "hicolor", "128x128", "apps", "moon.png"))
        self.fake.icon_dirs = [export]
        self.assertEqual(C.icon_paths("moon", self.env), [big, mid, small])

    def test_hostile_icon_names(self):
        self.put(os.path.join(self.root, "usr", "share", "pixmaps", "x.png"))
        for name in ("../pixmaps/x", "-x", ".x", "a/b", "", None, 7, "x\n", "/relative/../x.png", "/no/such.png"):
            self.assertEqual(C.icon_paths(name, self.env), [], name)
        self.assertEqual(C.icon_paths("x", self.env), [os.path.join(self.root, "usr", "share", "pixmaps", "x.png")])

    def test_store_answers_are_checked(self):
        class Bad(FakeStores):
            def cover_candidates(self, game, environ=None):
                return [model.Cover(model.COVER_STORE_CACHE, "relative.png"), "junk",
                        model.Cover(model.COVER_CHOSEN, "/x.png"), model.Cover(model.COVER_STORE_CACHE, "/a/../b")]

        C.stores = Bad(self.root)
        self.assertEqual(C.candidates(self.tile, self.game, environ=self.env), [model.Cover(model.COVER_DRAWN, "")])

        class Broken(FakeStores):
            def cover_candidates(self, game, environ=None):
                raise OSError("unreadable")

        C.stores = Broken(self.root)
        self.assertEqual(C.pick(self.tile, self.game, environ=self.env).kind, model.COVER_DRAWN)


class Limits(Base):

    def test_png_and_jpeg_sizes_from_the_header(self):
        p = self.put(os.path.join(self.root, "a.png"), png_bytes(600, 900, b"not really pixels"))
        self.assertEqual(C.image_size(p), (600, 900))
        j = self.put(os.path.join(self.root, "a.jpg"), jpeg_bytes(920, 430))
        self.assertEqual(C.image_size(j), (920, 430))
        # a large metadata block before the frame header is skipped, not read
        j2 = self.put(os.path.join(self.root, "b.jpg"), jpeg_bytes(300, 450, segments=(60000, 60000, 60000)))
        self.assertEqual(C.image_size(j2), (300, 450))

    def test_pixel_limit(self):
        ok = self.put(os.path.join(self.root, "ok.png"), png_bytes(4096, 4096))
        wide = self.put(os.path.join(self.root, "wide.png"), png_bytes(4097, 10))
        tall = self.put(os.path.join(self.root, "tall.jpg"), jpeg_bytes(10, 4097))
        self.assertTrue(C.acceptable(ok))
        self.assertFalse(C.acceptable(wide))
        self.assertFalse(C.acceptable(tall))
        self.assertEqual((model.MAX_COVER_SIDE, model.MAX_COVER_BYTES), (4096, 20 * 1024 * 1024))

    def test_byte_limit(self):
        at = self.put(os.path.join(self.root, "at.png"), png_bytes(10, 10))
        over = self.put(os.path.join(self.root, "over.png"), png_bytes(10, 10))
        with open(at, "r+b") as fh:
            fh.truncate(20 * 1024 * 1024)
        with open(over, "r+b") as fh:
            fh.truncate(20 * 1024 * 1024 + 1)
        self.assertTrue(C.acceptable(at))
        self.assertFalse(C.acceptable(over))
        self.assertEqual(C.image_size(over), (10, 10), "the size is read without reading the picture")

    def test_broken_and_odd_files(self):
        r = self.root
        cases = {
            "empty.png": b"",
            "short.png": png_bytes(10, 10)[:20],
            "zero.png": png_bytes(0, 10),
            "text.png": b"hello there, not a picture",
            "nosof.jpg": b"\xff\xd8\xff\xd9",
            "badlen.jpg": b"\xff\xd8\xff\xe1\x00\x01",
            "-starts-with-dash.png": png_bytes(10, 10),
        }
        for name, data in cases.items():
            p = self.put(os.path.join(r, name), data)
            if name.startswith("-"):
                self.assertTrue(C.acceptable(p))
                continue
            self.assertFalse(C.acceptable(p), name)
            self.assertIsNone(C.image_size(p), name)
        self.assertFalse(C.acceptable(os.path.join(r, "missing.png")))
        self.assertFalse(C.acceptable(r), "a folder")
        self.assertFalse(C.acceptable("a.png"), "not a full path")
        self.assertFalse(C.acceptable(os.path.join(r, "x", "..", "-starts-with-dash.png")), "a path trick")
        self.assertFalse(C.acceptable(None))

    def test_links_and_pipes_are_skipped(self):
        real = self.put(os.path.join(self.root, "real.png"))
        link = os.path.join(self.root, "link.png")
        os.symlink(real, link)
        self.assertFalse(C.acceptable(link))
        pipe = os.path.join(self.root, "pipe.png")
        os.mkfifo(pipe)
        self.assertFalse(C.acceptable(pipe), "a pipe never blocks the lookup")

    def test_many_jpeg_segments_give_up(self):
        p = self.put(os.path.join(self.root, "many.jpg"), jpeg_bytes(10, 10, segments=[4] * 300))
        self.assertIsNone(C.image_size(p))


class Cache(unittest.TestCase):

    def test_48_least_recently_used(self):
        self.assertEqual(model.MAX_COVERS, 48)
        cache = C.CoverCache()
        for i in range(48):
            cache.put("k%d" % i, i)
        self.assertEqual(len(cache), 48)
        self.assertEqual(cache.get("k0"), 0)            # k0 is now the most recently used
        cache.put("k48", 48)
        self.assertEqual(len(cache), 48)
        self.assertIn("k0", cache)
        self.assertNotIn("k1", cache)
        self.assertIsNone(cache.get("k1"))
        for i in range(100, 200):
            cache.put("k%d" % i, i)
        self.assertEqual(len(cache), 48)
        self.assertEqual(cache.keys(), ["k%d" % i for i in range(152, 200)])
        cache.put("k152", "again")                     # replacing refreshes and never grows
        self.assertEqual(len(cache), 48)
        self.assertEqual(cache.keys()[-1], "k152")
        cache.drop_all()
        self.assertEqual(len(cache), 0)

    def test_bad_limits(self):
        for bad in (0, -1, 1.5, True, "48"):
            with self.assertRaises(ValueError):
                C.CoverCache(bad)
        small = C.CoverCache(2)
        for k in "abc":
            small.put(k, k)
        self.assertEqual(small.keys(), ["b", "c"])

    def test_cache_key(self):
        a = C.cache_key("/p/a.png", 300, 450, 1.5)
        self.assertEqual(a, C.cache_key("/p/a.png", 300, 450, 1.5))
        others = {C.cache_key("/p/b.png", 300, 450, 1.5), C.cache_key("/p/a.png", 301, 450, 1.5),
                  C.cache_key("/p/a.png", 300, 451, 1.5), C.cache_key("/p/a.png", 300, 450, 2.5)}
        self.assertEqual(len(others), 4)
        self.assertNotIn(a, others)


class Worker(Base):

    def setUp(self):
        super().setUp()
        self.got = []
        self.lock = threading.Lock()

    def deliver(self, key, picture):
        with self.lock:
            self.got.append((key, picture))

    def test_decodes_at_tile_size_then_stops(self):
        sizes = []

        def decode(path, w, h):
            sizes.append((w, h))
            return "picture of " + os.path.basename(path)

        good = self.put(os.path.join(self.root, "good.png"))
        bad = self.put(os.path.join(self.root, "bad.png"), b"junk")
        big = self.put(os.path.join(self.root, "big.png"), png_bytes(5000, 10))
        d = C.Decoder(self.deliver, decode)
        d.request("a", good, 300, 450)
        d.request("b", bad, 300, 450)
        d.request("c", big, 300, 450)
        d.join(5)
        self.assertEqual(sorted(self.got), [("a", "picture of good.png"), ("b", None), ("c", None)])
        self.assertEqual(sizes, [(300, 450)], "only the acceptable picture is decoded, at tile size")
        self.assertIsNone(d._thread, "no worker is left running while idle")

    def test_queue_limit_and_no_repeats(self):
        gate = threading.Event()

        def decode(path, w, h):
            gate.wait(5)
            return "x"

        p = self.put(os.path.join(self.root, "p.png"))
        d = C.Decoder(self.deliver, decode)
        d.request("first", p, 10, 10)
        for i in range(150):
            d.request("k%d" % i, p, 10, 10)
            d.request("k%d" % i, p, 10, 10)
        self.assertLessEqual(d.pending(), C.MAX_QUEUE)
        self.assertEqual(C.MAX_QUEUE, 96)
        gate.set()
        d.join(5)
        keys = [k for k, _ in self.got]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertLessEqual(len(keys), 97)
        self.assertIn("k149", keys, "the newest requests are kept")
        self.assertNotIn("k0", keys)

    def test_cancel_all_delivers_nothing_more(self):
        gate = threading.Event()
        started = threading.Event()

        def decode(path, w, h):
            started.set()
            gate.wait(5)
            return "x"

        p = self.put(os.path.join(self.root, "p.png"))
        d = C.Decoder(self.deliver, decode)
        for i in range(5):
            d.request("k%d" % i, p, 10, 10)
        started.wait(5)
        d.cancel_all()
        gate.set()
        d.join(5)
        self.assertEqual(self.got, [])
        self.assertEqual(d.pending(), 0)


class Imports(unittest.TestCase):

    def tree(self):
        with open(COVERS_FILE, encoding="utf-8") as fh:
            return ast.parse(fh.read())

    def test_no_network_module_anywhere_in_the_file(self):
        names = set()
        for n in ast.walk(self.tree()):
            if isinstance(n, ast.Import):
                names.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                names.add((n.module or "").split(".")[0])
            elif isinstance(n, ast.Call) and getattr(n.func, "id", "") == "__import__":
                self.fail("no dynamic imports")
            elif isinstance(n, ast.Attribute) and n.attr == "import_module":
                self.fail("no dynamic imports")
        self.assertFalse(names & NETWORK, names & NETWORK)
        self.assertEqual(names, {"collections", "os", "re", "stat", "struct", "threading", "gi"})

    def test_picture_library_only_inside_decode_default(self):
        tree = self.tree()
        top = set()
        for n in tree.body:
            if isinstance(n, ast.Import):
                top.update(a.name for a in n.names)
        self.assertNotIn("gi", top)
        inside = set()
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef):
                for n in ast.walk(fn):
                    if isinstance(n, (ast.Import, ast.ImportFrom)):
                        inside.add(fn.name)
        self.assertEqual(inside, {"decode_default"})

    def test_imports_with_no_gtk_cairo_or_network(self):
        blocked = {"gi", "cairo", "gtk"} | NETWORK
        tried = []

        class Block(object):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in blocked:
                    tried.append(name)
                    raise ImportError("blocked in this test: " + name)
                return None

        saved = sys.modules.pop("moonterrace.covers")
        gone = {n: sys.modules.pop(n) for n in list(sys.modules) if n.split(".")[0] in {"gi", "cairo", "gtk"}}
        sys.meta_path.insert(0, Block())
        try:
            fresh = importlib.import_module("moonterrace.covers")
            self.assertTrue(callable(fresh.pick))
            self.assertEqual(len(fresh.CoverCache()), 0)
        finally:
            del sys.meta_path[0]
            sys.modules["moonterrace.covers"] = saved
            sys.modules.update(gone)
        self.assertEqual([t for t in tried if t.split(".")[0] in NETWORK], [])


if __name__ == "__main__":
    unittest.main()
