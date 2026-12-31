"""Colours from the wallpaper (wallcolors.py; docs/ROADMAP.md "Extra features", stage A).
Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import look as L  # noqa: E402
from moonmirror import tokens as T  # noqa: E402
from moonmirror import wallcolors as W  # noqa: E402


def picture(*parts):
    """Pixels: (count, (r, g, b)) parts."""
    out = []
    for n, c in parts:
        out.extend([c] * n)
    return out


NIGHT_SEA = picture((3000, (12, 24, 60)), (600, (30, 160, 170)), (300, (240, 190, 60)), (100, (200, 40, 90)))
PALE_SAND = picture((3000, (236, 226, 200)), (500, (215, 190, 150)), (200, (120, 170, 210)))
GREY = picture((2000, (128, 128, 128)), (2000, (90, 90, 90)))
EVERYTHING = [(r, g, b) for r in range(0, 256, 17) for g in range(0, 256, 17) for b in range(0, 256, 17)]


class Palette(unittest.TestCase):
    def check_readable(self, c):
        bg = c["background"]
        self.assertGreaterEqual(T.contrast(c["text"], bg), 7.0)
        self.assertGreaterEqual(T.contrast(c["muted"], bg), T.TEXT_MIN)
        for k in ("accent", "accent2", "accent3", "urgent"):
            self.assertGreaterEqual(T.contrast(c[k], bg), T.MARK_MIN, k)
        self.assertGreaterEqual(T.contrast(c["text"], c["surface"]), T.TEXT_MIN)

    def test_every_key_is_a_valid_look_colour(self):
        c = W.palette(NIGHT_SEA)
        self.assertEqual(set(c), set(W.KEYS))
        for k, v in c.items():
            self.assertTrue(L.check_value("colors." + k, v), (k, v))

    def test_dark_picture_gives_a_dark_look_and_light_a_light_one(self):
        self.assertTrue(T.is_dark(W.palette(NIGHT_SEA)["background"]))
        self.assertFalse(T.is_dark(W.palette(PALE_SAND)["background"]))

    def test_forced_mode_wins(self):
        self.assertFalse(T.is_dark(W.palette(NIGHT_SEA, dark=False)["background"]))
        self.assertTrue(T.is_dark(W.palette(PALE_SAND, dark=True)["background"]))

    def test_always_readable(self):
        for pic in (NIGHT_SEA, PALE_SAND, GREY, EVERYTHING):
            for dark in (None, True, False):
                self.check_readable(W.palette(pic, dark))

    def test_accents_come_from_the_picture_and_differ(self):
        c = W.palette(NIGHT_SEA)
        hues = [W._hsv(c[k])[0] for k in ("accent", "accent2", "accent3")]
        for i in range(3):
            for j in range(i + 1, 3):
                self.assertGreaterEqual(W._hue_gap(hues[i], hues[j]), W.MIN_HUE_GAP - 10)
        teal = W._hsv(T.to_hex(30, 160, 170))[0]
        self.assertLess(W._hue_gap(hues[0], teal), 15)       # the commonest bright colour leads

    def test_grey_picture_still_gets_three_accents(self):
        c = W.palette(GREY)
        self.assertEqual(len({c["accent"], c["accent2"], c["accent3"]}), 3)

    def test_see_through_pixels_are_skipped(self):
        pic = [(255, 0, 0, 0)] * 5000 + [(10, 20, 40, 255)] * 100
        self.assertTrue(T.is_dark(W.palette(pic)["background"]))
        with self.assertRaises(ValueError):
            W.palette([(1, 2, 3, 0)] * 10)


class Command(unittest.TestCase):
    def run_cmd(self, words, look=None, pixels=NIGHT_SEA):
        said, saved, applied = [], [], []
        look = look or {"wallpaper": {"kind": "image", "file": "/w.png"}, "colors": {"accent": "#111111"}}
        code = W.main(words, look, saved.append, lambda: applied.append(1), out=said.append,
                      reader=lambda p: (said.append("read " + p), pixels)[1])
        return code, said, saved, applied

    def test_shows_only_without_apply(self):
        code, said, saved, applied = self.run_cmd([])
        self.assertEqual(code, 0)
        self.assertIn("read /w.png", said)
        self.assertEqual((saved, applied), ([], []))
        self.assertTrue(any("--apply" in s for s in said))

    def test_apply_saves_every_colour_and_applies(self):
        code, said, saved, applied = self.run_cmd(["--apply"])
        self.assertEqual(code, 0)
        self.assertEqual(set(saved[0]), {"colors." + k for k in W.KEYS})
        self.assertEqual(applied, [1])
        self.assertTrue(any("colors.accent #111111" in s for s in said))   # how to go back

    def test_named_file_and_moving_wallpapers(self):
        code, said, _, _ = self.run_cmd(["/pic.jpg"])
        self.assertIn("read /pic.jpg", said)
        code, said, _, _ = self.run_cmd([], look={"wallpaper": {"kind": "shader"}})
        self.assertEqual(code, 1)
        self.assertIn("not a picture", said[0])

    def test_bad_words(self):
        for words in (["--light", "--dark"], ["a", "b"], ["--now"]):
            self.assertEqual(self.run_cmd(words)[0], 2, words)

    def test_unreadable_picture(self):
        def bad(p):
            raise OSError("broken")
        said = []
        code = W.main([], {"wallpaper": {"kind": "image", "file": "/x"}}, None, None, out=said.append, reader=bad)
        self.assertEqual(code, 1)
        self.assertIn("broken", said[0])


if __name__ == "__main__":
    unittest.main()
