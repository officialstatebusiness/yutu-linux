"""The settings window's preview as data (preview_scene.py): what it draws for a look, the corner shapes, the
cairo and SVG output. No GTK, no display. Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import copy
import os
import sys
import time
import tracemalloc
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import look as L  # noqa: E402
from moonmirror import preview_scene as PS  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

W, H = 1920, 1080          # scale 1: every text step is real text


def rects(ops, kind="rect"):
    return [op for op in ops if op[0] == kind]


def texts(ops):
    return [op[3] for op in ops if op[0] == "text"]


def colours(ops):
    for op in ops:
        paint = {"rect": 7, "stroke": 7, "circle": 4, "text": 5}.get(op[0])
        if paint is None:
            continue
        p = op[paint]
        if isinstance(p, tuple):
            for _off, c, _a in p[5]:
                yield c
        else:
            yield p


class RecordingCairo(object):
    """Just enough of a cairo context and module to count what paint() does."""
    FONT_SLANT_NORMAL, FONT_WEIGHT_NORMAL, FONT_WEIGHT_BOLD = 0, 0, 1

    def __init__(self):
        self.calls = []
        self.depth = 0

    class LinearGradient(object):
        def __init__(self, *a):
            self.stops = []

        def add_color_stop_rgba(self, *a):
            self.stops.append(a)

    def __getattr__(self, name):
        def call(*a):
            self.calls.append(name)
            if name == "save":
                self.depth += 1
            elif name == "restore":
                self.depth -= 1
        return call

    def count(self, name):
        return self.calls.count(name)


class Scene(unittest.TestCase):
    def test_every_shipped_look_draws_in_and_out_of_game_mode(self):
        presets = L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE})
        self.assertGreater(len(presets), 5)
        for name, path in presets.items():
            look = L.load(path)
            for game in (False, True):
                ops = PS.scene(look, 640, 360, game=game)
                self.assertEqual(ops[0][0], "clip", name)
                self.assertGreater(len(ops), 20, name)
                for c in colours(ops):
                    self.assertTrue(L.HEX.match(c) and len(c) == 7, (name, c))

    def test_colours_come_from_the_token_roles(self):
        look = L.defaults()
        look["colors"].update(background="#0E1420", surface="#1F4E8C", text="#F4F1EA")
        look["colors"]["muted"] = "#5A5F66"          # too dark to read: the guard lifts it
        r = T.build(look)["roles"]
        used = set(colours(PS.scene(look, W, H)))
        self.assertIn(r["primary"], used)
        self.assertIn(r["canvas"], used)
        self.assertNotIn("#5A5F66", used)
        self.assertIn(r["muted"], used)

    def find_bar(self, ops, alpha):
        return [op for op in rects(ops) if abs(op[8] - alpha) < 1e-9 and op[3] > W * 0.5]

    def test_bar_position_and_switch(self):
        look = L.defaults()
        look["bar"]["opacity"] = 0.77                # a value nothing else uses, to find the bar
        top = self.find_bar(PS.scene(look, W, H), 0.77)
        self.assertEqual(len(top), 1)
        self.assertLess(top[0][2], 60)
        look["bar"]["position"] = "bottom"
        bottom = self.find_bar(PS.scene(look, W, H), 0.77)
        self.assertGreater(bottom[0][2], H - 100)
        look["bar"]["enabled"] = False
        self.assertEqual(self.find_bar(PS.scene(look, W, H), 0.77), [])

    def test_bar_shows_its_real_items(self):
        look = L.defaults()
        look["bar"]["workspace_style"] = "numbers"
        t = texts(PS.scene(look, W, H))
        self.assertIn(PS.SEAL, t)
        self.assertIn(PS.CLOCK, t)
        self.assertIn("1", t)
        look["bar"]["center"] = []
        self.assertNotIn(PS.CLOCK, texts(PS.scene(look, W, H)))

    def test_camera_eye_is_truthful(self):
        look = L.defaults()
        self.assertNotIn(PS.EYE, texts(PS.scene(look, W, H)))
        look["gaze"]["enabled"] = True
        self.assertIn(PS.EYE, texts(PS.scene(look, W, H)))
        look["gaze"]["enabled"] = False
        look["privacy"]["enabled"] = True
        self.assertIn(PS.EYE, texts(PS.scene(look, W, H)))
        look["bar"]["right"] = ["gaze"]               # listed by hand too: still one eye
        self.assertEqual(texts(PS.scene(look, W, H)).count(PS.EYE), 1)

    def shelf(self, look, **kw):
        """The dock's shelf: the one filled rect with its radius in the look's background colour."""
        look = copy.deepcopy(look)
        look["windows"]["shadow"] = False            # a window's shadow can have the same shape and colour
        canvas = T.build(look)["roles"]["canvas"]
        found = [op for op in rects(PS.scene(look, W, H, **kw)) if op[5] == PS.DOCK_RADIUS and op[7] == canvas]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def test_the_dock_is_yutus_own_always_at_the_bottom_and_solid(self):
        look = L.defaults()
        look["dock"]["enabled"] = False
        self.assertIsNone(self.shelf(look))
        look["dock"].update(enabled=True, icon_size=56, pinned=["a", "b", "c"])
        roles = T.build(look)["roles"]
        for side in ("bottom", "left", "right"):              # an old look's side means nothing to this dock
            look["dock"]["position"] = side
            _k, x, y, w, h, _r, _p, paint, alpha = self.shelf(look)
            self.assertEqual((paint, alpha), (roles["canvas"], 1.0))
            self.assertAlmostEqual(x + w / 2.0, W / 2.0)
            self.assertAlmostEqual(y + h, H - PS.DOCK_MARGIN)
            self.assertAlmostEqual(h, 56 + PS.DOCK_THICK)
        small = self.shelf(look)
        look["dock"]["icon_size"] = 96
        self.assertAlmostEqual(self.shelf(look)[4] - small[4], 40)
        self.assertGreater(self.shelf(look)[3], small[3])
        look["dock"]["icon_size"] = 56
        look["dock"]["pinned"] = ["a"]
        self.assertAlmostEqual(small[3] - self.shelf(look)[3], 2 * (56 + PS.DOCK_CELL_PAD + PS.DOCK_GAP))
        look["dock"]["pinned"] = []                            # still there: the app grid button
        self.assertAlmostEqual(self.shelf(look)[3], 56 + PS.DOCK_CELL_PAD + 2 * PS.DOCK_PAD_X)

    def test_the_dock_has_the_sizes_of_the_real_one(self):
        lib = os.path.join(HERE, "..", "..", "full-moon", "system", "usr", "local", "lib", "yutu-dock")
        sys.path.insert(0, lib)
        try:
            from yutudock import apps, style
        finally:
            sys.path.remove(lib)
        self.assertEqual(PS.DOCK_ICON, apps.DEFAULT_ICON_SIZE)
        css = style.css(None, 56)
        self.assertIn("border-radius: %dpx; padding: 6px %dpx;" % (PS.DOCK_RADIUS, PS.DOCK_PAD_X), css)
        self.assertIn("margin: 0 8px %dpx 8px" % PS.DOCK_MARGIN, css)
        self.assertIn("min-width: %dpx" % (56 + PS.DOCK_CELL_PAD - 8), css)       # and 4 px on each side

    def test_the_dock_stands_above_a_bar_at_the_bottom(self):
        look = L.defaults()
        look["dock"]["enabled"] = True
        look["bar"].update(position="bottom", opacity=0.77)
        ops = PS.scene(look, W, H)
        bar, shelf = self.find_bar(ops, 0.77)[0], self.shelf(look)
        self.assertLessEqual(shelf[2] + shelf[4], bar[2])
        lowest = max(op[2] + op[4] for op in ops if op[0] == "stroke" and op[4] > 200)      # the windows
        self.assertLessEqual(lowest, shelf[2])

    def test_no_camera_eye_on_the_dock(self):
        # Yutu's dock has no place for the eye, so the picture must not show one there.
        look = L.defaults()
        look["dock"]["enabled"], look["bar"]["enabled"] = True, False
        before = PS.scene(look, W, H)
        look["privacy"]["enabled"] = look["gaze"]["enabled"] = True
        self.assertEqual(PS.scene(look, W, H), before)

    def test_widgets(self):
        look = L.defaults()
        look["widgets"]["show"] = ["clock"]
        look["widgets"]["corner"] = "bottom-left"
        self.assertEqual(texts(PS.scene(look, W, H)).count(PS.CLOCK), 2)      # the bar's and the widget's

    def test_corners_follow_the_look(self):
        look = L.defaults()
        look["windows"]["active_opacity"] = 0.83
        look["windows"]["rounding"] = 30
        look["windows"]["rounding_power"] = 4.0
        body = [op for op in rects(PS.scene(look, W, H)) if abs(op[8] - 0.83) < 1e-9]
        self.assertTrue(body)
        self.assertEqual(body[0][5], 30)
        self.assertEqual(body[0][6], 4.0)

    def test_picture_or_colours(self):
        look = L.defaults()
        ops = PS.scene(look, 640, 360, picture_exists=lambda p: True)
        self.assertEqual([op[5] for op in ops if op[0] == "image"], [look["wallpaper"]["file"]])
        self.assertEqual([op for op in PS.scene(look, 640, 360, picture_exists=lambda p: False)
                          if op[0] == "image"], [])
        look["wallpaper"]["kind"] = "shader"
        self.assertEqual([op for op in PS.scene(look, 640, 360, picture_exists=lambda p: True)
                          if op[0] == "image"], [])

    def test_game_mode_drops_screen_effects(self):
        from moonmirror import cli
        look = cli.set_screen_mix(L.defaults(), "Tea Light")
        warm = [op for op in rects(PS.scene(look, W, H)) if op[7] == "#FFB060"]
        self.assertTrue(warm)
        self.assertEqual([op for op in rects(PS.scene(look, W, H, game=True)) if op[7] == "#FFB060"], [])

    def test_fits_any_area(self):
        for w, h in ((640, 360), (300, 300), (1000, 200), (1, 1)):
            ops = PS.scene(L.defaults(), w, h)
            _, x, y, cw, ch, _r = ops[0]
            self.assertGreaterEqual(x, -1e-6)
            self.assertGreaterEqual(y, -1e-6)
            self.assertLessEqual(x + cw, max(1, w) + 1e-6)
            self.assertLessEqual(y + ch, max(1, h) + 1e-6)

    def test_small_text_becomes_bars(self):
        ops = PS.scene(L.defaults(), 160, 90)
        for op in ops:
            if op[0] == "text":
                self.assertGreaterEqual(op[4], PS.MIN_TEXT)


class Shapes(unittest.TestCase):
    def test_round_corner_is_a_circle(self):
        for x, y in PS.corner_points(0, 0, 10, 2.0, 0):
            self.assertAlmostEqual(x * x + y * y, 100, places=6)

    def test_squircle_sits_outside_the_circle(self):
        mid = PS.corner_points(0, 0, 10, 4.0, 0)[5]          # 45 degrees
        self.assertGreater(mid[0] ** 2 + mid[1] ** 2, 100)
        self.assertAlmostEqual(abs(mid[0]) ** 4 + abs(mid[1]) ** 4, 10 ** 4, places=4)

    def test_outline(self):
        self.assertEqual(len(PS.outline(0, 0, 10, 10, 0)), 4)
        pts = PS.outline(0, 0, 100, 50, 80, 2.0)               # radius capped at half the height
        self.assertTrue(all(0 - 1e-9 <= x <= 100 + 1e-9 and 0 - 1e-9 <= y <= 50 + 1e-9 for x, y in pts))


class Output(unittest.TestCase):
    def test_paint_draws_every_step(self):
        look = L.defaults()
        look["dock"]["enabled"] = True
        ops = PS.scene(look, W, H, picture_exists=lambda p: True)
        cr = RecordingCairo()
        seen = []

        def source(_cr, path, x, y, w, h):
            seen.append(path)
            return True
        PS.paint(cr, ops, RecordingCairo, source)
        self.assertEqual(cr.count("fill"), len(rects(ops)) + len(rects(ops, "circle")))
        self.assertEqual(cr.count("stroke"), len(rects(ops, "stroke")))
        self.assertEqual(cr.count("show_text"), len(texts(ops)))
        self.assertEqual(cr.count("clip"), 2)                 # the screen, and the picture
        self.assertEqual(seen, [look["wallpaper"]["file"]])
        self.assertEqual(cr.depth, 0)
        cr2 = RecordingCairo()
        PS.paint(cr2, ops, RecordingCairo)                    # no picture loader: still draws the rest
        self.assertEqual(cr2.count("paint"), 0)

    def test_squircle_paths_are_lines(self):
        cr = RecordingCairo()
        PS.paint(cr, [("rect", 0, 0, 100, 100, 20, 4.0, "#112233", 1.0)], RecordingCairo)
        self.assertEqual(cr.count("arc"), 0)
        self.assertGreater(cr.count("line_to"), 20)
        cr = RecordingCairo()
        PS.paint(cr, [("rect", 0, 0, 100, 100, 20, 2.0, "#112233", 1.0)], RecordingCairo)
        self.assertEqual(cr.count("arc"), 4)

    def test_svg_is_well_formed(self):
        for name, path in L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}).items():
            ops = PS.scene(L.load(path), 640, 360, picture_exists=lambda p: True)
            root = ET.fromstring(PS.to_svg(ops, 640, 360))
            self.assertTrue(root.tag.endswith("svg"), name)

    def test_cheap_and_keeps_nothing(self):
        look = L.defaults()
        look["dock"]["enabled"] = True
        PS.scene(look, 640, 360)
        t0 = time.perf_counter()
        for _ in range(50):
            PS.scene(look, 640, 360)
        per = (time.perf_counter() - t0) / 50
        self.assertLess(per, 0.05)                           # a redraw stays far under one frame at 20 fps
        tracemalloc.start()
        PS.scene(look, 640, 360)
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(200):
            PS.scene(look, 640, 360)
        grown = tracemalloc.get_traced_memory()[0] - before
        tracemalloc.stop()
        self.assertLess(grown, 64 * 1024)


if __name__ == "__main__":
    unittest.main()
