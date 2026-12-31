"""Drawn covers (peakcard.py; design 5.4, tests 12.1 "Drawn covers" and "Imports").
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p test_peakcard.py"""

import ast
import importlib
import importlib.util
import json
import os
import random
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)

from moonterrace import model  # noqa: E402
from moonterrace import peakcard as P  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
WALLPAPER = os.path.join(REPO, "branding", "tools", "make_wallpaper.py")
MIRROR_LIB = os.path.join(REPO, "desktop", "moon-mirror", "lib")
PRESETS = os.path.join(REPO, "desktop", "moon-mirror", "share", "presets")
PEAKCARD_FILE = os.path.join(LIB, "moonterrace", "peakcard.py")
TOKEN = re.compile(r"[MLCQZ]|-?\d+(?:\.\d+)?")


def load_wallpaper():
    """The original make_wallpaper.py, loaded from its file path (it only defines things at import)."""
    spec = importlib.util.spec_from_file_location("yutu_wallpaper_original", WALLPAPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def svg_ops(d):
    """SVG path text to [(op, [number text, ...]), ...]."""
    out = []
    for tok in TOKEN.findall(d):
        if tok in "MLCQZ":
            out.append((tok, []))
        else:
            out[-1][1].append(tok)
    return out


def look_colors():
    """{look name: the colour roles look-colors.json would hold} for every shipped preset, built the way
    Moon Mirror builds look-colors.json (render.look_colors_json)."""
    if MIRROR_LIB not in sys.path:
        sys.path.insert(0, MIRROR_LIB)
    from moonmirror import look as L
    from moonmirror import render as R
    out = {}
    for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json") and not n.startswith(".")):
        look = L.load(os.path.join(PRESETS, name))
        data = json.loads(R.look_colors_json(R.effective(look)))
        out[look.get("name", name)] = {r: data[r] for r in model.COLOR_ROLES}
    return out


def all_points(card):
    for _, ops in card.layers:
        for op in ops:
            for pt in op.pts:
                yield pt


def cloud_points(card):
    for op in card.cloud[2]:
        for pt in op.pts:
            yield pt


def shapes(card):
    return (card.layers, card.cloud)


class WallpaperShapes(unittest.TestCase):
    """The copied peak() and cloud() give the same points as make_wallpaper.py."""

    @classmethod
    def setUpClass(cls):
        cls.W = load_wallpaper()

    def same(self, svg_text, ops):
        want = svg_ops(svg_text)
        self.assertEqual([o for o, _ in want], [op.op for op in ops])
        for (o, nums), op in zip(want, ops):
            mine = [self.W.f(v) for pt in op.pts for v in pt]
            self.assertEqual(nums, mine, "%s %r" % (o, op.pts))

    def test_peak_without_rng(self):
        for x0, x1, base, h, lean in ((0, 300, 1500, 400, 0.0), (-200, 37.3, 1562, 222.2, 0.08),
                                      (1000.5, 1400.25, 900, 61, -0.08)):
            self.same(self.W.peak(x0, x1, base, h, lean), P.peak(x0, x1, base, h, lean))

    def test_peak_with_rng_every_variant(self):
        kinds = set()
        for s in range(600):
            arg = random.Random(10000 + s)
            x0 = arg.uniform(-300, 3800)
            w = arg.uniform(40, 500)
            base, h, lean = arg.uniform(200, 2000), arg.uniform(30, 700), arg.uniform(-0.08, 0.08)
            r1, r2 = random.Random(s), random.Random(s)
            text = self.W.peak(x0, x0 + w, base, h, lean, r1)
            ops = P.peak(x0, x0 + w, base, h, lean, r2)
            self.same(text, ops)
            self.assertEqual(r1.random(), r2.random(), "both copies draw the same numbers from rng")
            kinds.add(len(ops))
        self.assertEqual(kinds, {4, 5}, "the plain, shoulder and slanted shapes were all compared")

    def test_cloud(self):
        for x, y, s, flip in ((820, 520, 1.25, False), (1700, 300, 0.9, True), (3300, 330, 0.85, True),
                              (1500, 640, 0.7, False), (12.5, 77.7, 0.31, True)):
            text = self.W.cloud(x, y, s, flip=flip)
            d = re.search(r'd="([^"]*)"', text).group(1)
            self.same(d, P.cloud(x, y, s, flip))

    def test_layer_of_the_wallpaper_rebuilt(self):
        # The wallpaper's own karst layer, rebuilt from the copy with the same random stream, gives its text.
        rng = random.Random(1969)
        want = self.W.layer(random.Random(1969), 1500, 0, 220, 560, 150, 280, True)
        parts = svg_ops(want)
        self.assertEqual(parts[0][0], "M")
        x, cx, cy, r = -200, self.W.MOON[0], self.W.MOON[1], self.W.MOON[2]
        ops = []
        while x < self.W.W + 100:
            w = rng.uniform(150, 280)
            h = rng.uniform(220, 560)
            if rng.random() < 0.18:
                h *= 1.35
            if abs(x + w / 2 - cx) < r * 1.1:
                h = min(h, max(60, 1500 - (cy + r * 0.55)))
            ops.extend(P.peak(x, x + w, 1502, h, rng.uniform(-0.08, 0.08), rng))
            x += w * rng.uniform(0.55, 1.0)
        rest = parts[5:]                     # after the ground strip (M L L L Z)
        self.assertEqual(len(rest), len(ops))
        for (o, nums), op in zip(rest, ops):
            self.assertEqual(o, op.op)
            self.assertEqual(nums, [self.W.f(v) for pt in op.pts for v in pt])


class Cards(unittest.TestCase):

    def test_one_title_always_gives_the_same_card(self):
        colors = model.DEFAULT_COLORS
        for title in ("Moon Garden", "x", "A long title that will need two lines on the card", ""):
            a = P.spec(title, colors, 600, 900)
            b = P.spec(title, dict(colors), 600, 900)
            self.assertEqual(a, b)
            self.assertEqual(P.seed(title), P.seed(title))
        # the cleaned title is what counts: extra spaces and control characters make no new card
        self.assertEqual(P.spec("Moon  Garden\n", colors, 600, 900), P.spec("Moon Garden", colors, 600, 900))

    def test_two_titles_never_share_one(self):
        seen = {}
        n = 5000
        for i in range(n):
            title = "Game %d" % i if i % 2 else "T%05x" % i
            card = P.spec(title, model.DEFAULT_COLORS, 120, 180)
            key = repr(shapes(card))
            self.assertNotIn(key, seen, "%r and %r share a card" % (title, seen.get(key)))
            seen[key] = title
        self.assertEqual(len(seen), n)

    def test_seed_is_the_sha256_of_the_cleaned_title(self):
        import hashlib
        want = int.from_bytes(hashlib.sha256("Moon Garden".encode("utf-8")).digest(), "big")
        self.assertEqual(P.seed(" Moon   Garden "), want)

    def test_contrast_numbers(self):
        self.assertAlmostEqual(P.contrast("#000000", "#FFFFFF"), 21.0, places=6)
        self.assertAlmostEqual(P.contrast("#FFFFFF", "#000000"), 21.0, places=6)
        self.assertAlmostEqual(P.contrast("#777777", "#777777"), 1.0, places=6)
        self.assertAlmostEqual(P.contrast("#767676", "#FFFFFF"), 4.54, places=2)

    def test_contrast_in_all_16_looks(self):
        looks = look_colors()
        self.assertEqual(len(looks), 17)
        for name, colors in looks.items():
            for w, h in ((600, 900), (920, 430), (64, 64)):
                card = P.spec("Moon Garden", colors, w, h)
                self.assertEqual(card.background, colors["canvas"], name)
                self.assertGreaterEqual(P.contrast(card.text_color, card.background), 4.5, (name, w, h))
                self.assertIn(card.text_color, (colors["text"], colors["muted"], "#000000", "#FFFFFF"))
                for color in [c for c, _ in card.layers] + [card.cloud[0]]:
                    self.assertRegex(color, r"^#[0-9A-F]{6}$")

    def test_contrast_with_any_colours(self):
        rng = random.Random(5)
        for _ in range(400):
            colors = {r: "#%06X" % rng.randrange(1 << 24) for r in model.COLOR_ROLES}
            card = P.spec("Moon", colors, 100, 150)
            self.assertGreaterEqual(P.contrast(card.text_color, card.background), 4.5, colors)
        bad = {"canvas": "#808080", "text": "#808080", "muted": "#818181"}
        card = P.spec("Moon", bad, 100, 150)
        self.assertGreaterEqual(P.contrast(card.text_color, card.background), 4.5)

    def test_title_band_is_plain_and_everything_is_on_the_card(self):
        for i in range(300):
            w, h = (600, 900) if i % 2 else (920, 430)
            card = P.spec("Card %d" % i, model.DEFAULT_COLORS, w, h)
            box = card.text_box
            self.assertGreaterEqual(box.x, 0)
            self.assertLessEqual(box.x + box.w, w)
            self.assertLessEqual(box.y + box.h, h)
            self.assertGreater(box.h, h * 0.2)
            for x, y in all_points(card):
                self.assertLessEqual(y, box.y + 1e-9, "a peak reaches the title band")
                self.assertGreaterEqual(y, 0)
            for x, y in cloud_points(card):
                self.assertLess(y, box.y)
                self.assertGreaterEqual(y, 0)
            self.assertEqual(card.title, "Card %d" % i)
            self.assertEqual(len(card.layers), 3)

    def test_bad_sizes(self):
        for w, h in ((0, 100), (15, 100), (100, 4097), (True, 100), (100.0, 100), ("100", 100)):
            with self.assertRaises(ValueError):
                P.spec("x", {}, w, h)
        P.spec("x", {}, 16, 4096)

    def test_hostile_colours_take_the_default(self):
        card = P.spec("x", {"canvas": "red; drop", "primary": 7, "text": None}, 100, 100)
        self.assertEqual(card.background, model.DEFAULT_COLORS["canvas"])
        card = P.spec("x", "not a dict", 100, 100)
        self.assertEqual(card.background, model.DEFAULT_COLORS["canvas"])


class Files(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.tmp.name}
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def draw(self, card, path):
        self.calls.append((card.title, path))
        with open(path, "wb") as fh:
            fh.write(b"card " + card.title.encode("utf-8"))

    def test_card_path(self):
        a = P.card_path("Moon", {}, 600, 900, self.env)
        folder = os.path.join(self.tmp.name, ".cache", "yutu", "terrace", "peaks")
        self.assertEqual(os.path.dirname(a), folder)
        self.assertRegex(os.path.basename(a), r"^[0-9a-f]{64}\.png$")
        self.assertEqual(a, P.card_path("Moon", {}, 600, 900, self.env))
        self.assertEqual(a, P.card_path(" Moon ", {}, 600, 900, self.env))
        others = {P.card_path("Moon2", {}, 600, 900, self.env), P.card_path("Moon", {}, 601, 900, self.env),
                  P.card_path("Moon", {"canvas": "#000000"}, 600, 900, self.env),
                  P.card_path("../../x", {}, 600, 900, self.env)}
        self.assertEqual(len(others), 4)
        self.assertNotIn(a, others)
        for p in others:
            self.assertEqual(os.path.dirname(p), folder)

    def test_ensure_draws_once_atomically(self):
        p = P.ensure("Moon", {}, 60, 90, self.env, draw=self.draw)
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(len(self.calls), 1)
        self.assertNotEqual(self.calls[0][1], p, "drawn to a temp file first")
        self.assertEqual(os.path.dirname(self.calls[0][1]), os.path.dirname(p))
        self.assertEqual(P.ensure("Moon", {}, 60, 90, self.env, draw=self.draw), p)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(os.listdir(os.path.dirname(p)), [os.path.basename(p)])
        self.assertEqual(os.stat(os.path.dirname(p)).st_mode & 0o777, 0o700)

    def test_failed_draw_leaves_nothing(self):
        def broken(card, path):
            with open(path, "wb") as fh:
                fh.write(b"half")
            raise RuntimeError("no drawing library")
        self.assertIsNone(P.ensure("Moon", {}, 60, 90, self.env, draw=broken))
        self.assertEqual(os.listdir(model.peaks_dir(self.env)), [])
        self.assertIsNone(P.ensure("Moon", {}, 0, 90, self.env, draw=self.draw))

    def test_linked_peaks_folder_is_refused(self):
        elsewhere = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(os.path.dirname(model.peaks_dir(self.env)))
        os.symlink(elsewhere, model.peaks_dir(self.env))
        self.assertIsNone(P.ensure("Moon", {}, 60, 90, self.env, draw=self.draw))
        self.assertEqual(os.listdir(elsewhere), [])

    def test_pruned_to_512_oldest_first(self):
        folder = model.peaks_dir(self.env)
        os.makedirs(folder)
        for i in range(520):
            name = os.path.join(folder, "%064x.png" % i)
            with open(name, "wb") as fh:
                fh.write(b"x")
            os.utime(name, (1000000 + i, 1000000 + i))
        keep = os.path.join(folder, "notes.txt")
        with open(keep, "w") as fh:
            fh.write("not a card")
        p = P.ensure("Moon", {}, 60, 90, self.env, draw=self.draw)
        names = [n for n in os.listdir(folder) if n.endswith(".png")]
        self.assertEqual(len(names), model.MAX_PEAK_CARDS)
        self.assertEqual(model.MAX_PEAK_CARDS, 512)
        self.assertIn(os.path.basename(p), names)
        for i in range(9):
            self.assertNotIn("%064x.png" % i, names, "the oldest go first")
        self.assertIn("%064x.png" % 9, names)
        self.assertTrue(os.path.exists(keep))


class FakeContext(object):
    """Records what paint() does, standing in for a cairo context."""

    def __init__(self):
        self.source = None
        self.size = 10.0
        self.texts = []
        self.fills = []
        self.pos = (0.0, 0.0)

    def __getattr__(self, name):
        return lambda *a, **k: None

    def set_source_rgba(self, r, g, b, a=1.0):
        self.source = "#%02X%02X%02X" % (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

    def set_font_size(self, size):
        self.size = size

    def text_extents(self, text):
        return types.SimpleNamespace(x_advance=len(text) * self.size * 0.55)

    def move_to(self, x, y):
        self.pos = (x, y)

    def get_current_point(self):
        return self.pos

    def fill(self):
        self.fills.append(self.source)

    def show_text(self, text):
        self.texts.append((text, self.source, self.pos, self.size))


class Paint(unittest.TestCase):

    def lines(self, title, w, h, **more):
        fake = types.ModuleType("cairo")
        for name in ("LINE_CAP_ROUND", "LINE_JOIN_ROUND", "FONT_SLANT_NORMAL", "FONT_WEIGHT_BOLD"):
            setattr(fake, name, 0)
        cr = FakeContext()
        with mock.patch.dict(sys.modules, {"cairo": fake}):
            P.paint(cr, P.spec(title, model.DEFAULT_COLORS, w, h)._replace(**more))
        return [t for t, _c, _p, _s in cr.texts], [s for _t, _c, _p, s in cr.texts]

    def test_a_long_name_stays_readable(self):
        name = "The Very Long Journey Across The Seventeen Moonlit Terraces And Back Again Before Dawn"
        for w, h in ((151, 227), (213, 320), (300, 450)):
            words, sizes = self.lines(name, w, h)
            self.assertGreaterEqual(min(sizes), model.MIN_TEXT_PX, (w, h))
            self.assertLessEqual(len(words), 3)
        words, _sizes = self.lines(name, 151, 227)
        self.assertTrue(words[-1].endswith("\u2026"))
        self.assertTrue(name.startswith(" ".join(words)[:-1].rstrip()))
        self.assertGreaterEqual(min(self.lines(name, 151, 227, name_px=18)[1]), 18)
        self.assertEqual(self.lines(name, 151, 227, name_px=0)[0], [])       # the tile writes the name itself

    def test_the_name_keeps_the_size_it_was_asked_for(self):
        """The card is drawn larger than the tile shows it, so the caller says how small a name may get."""
        name = "The Very Long Journey Across The Seventeen Moonlit Terraces And Back Again Before Dawn"
        for px in (14, 17, 22):
            self.assertGreaterEqual(min(self.lines(name, 172, 258, name_px=px)[1]), px)
        with tempfile.TemporaryDirectory() as home:
            env, cards = {"HOME": home}, []

            def draw(card, path):
                cards.append(card)
                raise OSError("not drawn here")
            for px in (0, 17):
                P.ensure(name, model.DEFAULT_COLORS, 172, 258, env, draw, name_px=px)
            self.assertEqual([c.name_px for c in cards], [0, 17])
            paths = {P.card_path(name, model.DEFAULT_COLORS, 172, 258, env, px) for px in (0, 14, 17)}
            self.assertEqual(len(paths), 3)                                  # and one never stands in for another

    def test_paint_takes_the_context_and_writes_the_title_in_the_box(self):
        fake = types.ModuleType("cairo")
        for name in ("LINE_CAP_ROUND", "LINE_JOIN_ROUND", "FONT_SLANT_NORMAL", "FONT_WEIGHT_BOLD"):
            setattr(fake, name, 0)
        saved = sys.modules.get("cairo")
        sys.modules["cairo"] = fake
        try:
            card = P.spec("A very long title for a small card indeed", model.DEFAULT_COLORS, 300, 450)
            cr = FakeContext()
            P.paint(cr, card)
        finally:
            if saved is None:
                del sys.modules["cairo"]
            else:
                sys.modules["cairo"] = saved
        self.assertTrue(cr.texts)
        self.assertLessEqual(len(cr.texts), 3)
        self.assertEqual(cr.fills[0], card.background)
        self.assertEqual(cr.fills[1:4], [c for c, _ in card.layers])
        box = card.text_box
        for text, color, (x, y), size in cr.texts:
            self.assertEqual(color, card.text_color)
            self.assertGreaterEqual(x, box.x - 1e-6)
            self.assertLessEqual(x + len(text) * size * 0.55, box.x + box.w + 1e-6)
            self.assertGreater(y, box.y)
            self.assertLessEqual(y, box.y + box.h)
        self.assertEqual(" ".join(t for t, _, _, _ in cr.texts), card.title)


class Imports(unittest.TestCase):

    def test_no_cairo_or_gtk_at_import(self):
        blocked = ("cairo", "gi", "gtk")

        class Block(object):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in blocked:
                    raise ImportError("blocked in this test: " + name)
                return None

            find_module = None

        saved = sys.modules.pop("moonterrace.peakcard")
        gone = {n: sys.modules.pop(n) for n in list(sys.modules) if n.split(".")[0] in blocked}
        sys.meta_path.insert(0, Block())
        try:
            fresh = importlib.import_module("moonterrace.peakcard")
            self.assertTrue(callable(fresh.spec))
            fresh.spec("x", {}, 32, 32)
        finally:
            del sys.meta_path[0]
            sys.modules["moonterrace.peakcard"] = saved
            sys.modules.update(gone)

    def test_cairo_only_inside_the_drawing_functions(self):
        with open(PEAKCARD_FILE, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        top_names = {(a.name if isinstance(n, ast.Import) else (n.module or "")).split(".")[0]
                     for n in top for a in n.names}
        self.assertTrue(top_names <= {"hashlib", "json", "math", "os", "random", "re", "stat", "tempfile",
                                      "typing", ""}, top_names)
        inside = set()
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef):
                for n in ast.walk(fn):
                    if isinstance(n, ast.Import):
                        inside.update((fn.name, a.name) for a in n.names)
        self.assertEqual(inside, {("paint", "cairo"), ("draw_png", "cairo")})


if __name__ == "__main__":
    unittest.main()
