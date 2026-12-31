"""Icon tests: every drawing stays on the 24 px grid and replays on a cairo-like recorder."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from quickmoon import icons as I  # noqa: E402

VARIANTS = [("volume", 0, False), ("volume", 20, False), ("volume", 50, False), ("volume", 90, False),
            ("volume", 50, True), ("mic", False), ("mic", True), ("brightness",), ("wifi", 10, False),
            ("wifi", 60, False), ("wifi", 100, False), ("wifi", 100, True), ("wifi", None), ("wired",), ("bluetooth",), ("dnd",),
            ("contrast",), ("game",), ("lock",), ("power",), ("restart",), ("settings",), ("chevron", "left"),
            ("chevron", "right"), ("check",), ("caps", True), ("caps", False), ("moon", "crescent"),
            ("moon", "half"), ("moon", "gibbous"), ("password",), ("headphones",), ("keyboard",), ("mouse",),
            ("phone",), ("display",), ("logout",), ("bell",), ("close",), ("refresh",)]


class Recorder:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        return lambda *a: self.log.append((name,) + a)


class Icons(unittest.TestCase):
    def test_every_icon_known(self):
        self.assertEqual({v[0] for v in VARIANTS}, set(I.ICONS))

    def test_inside_grid(self):
        for v in VARIANTS:
            x0, y0, x1, y1 = I.bounds(I.ops(*v))
            pad = I.STROKE / 2
            self.assertGreaterEqual(x0 - pad, 0.5, v)
            self.assertGreaterEqual(y0 - pad, 0.5, v)
            self.assertLessEqual(x1 + pad, 23.5, v)
            self.assertLessEqual(y1 + pad, 23.5, v)

    def test_draws_something_and_ends_clean(self):
        for v in VARIANTS:
            steps = I.ops(*v)
            self.assertTrue(any(s[0] in ("S", "F") for s in steps), v)
            self.assertIn(steps[-1][0], ("S", "F", "alpha"), v)      # nothing left unpainted

    def test_states_differ(self):
        self.assertNotEqual(I.ops("volume", 50, False), I.ops("volume", 50, True))
        self.assertNotEqual(I.ops("wifi", 100, False), I.ops("wifi", 100, True))
        self.assertNotEqual(I.ops("moon", "crescent"), I.ops("moon", "gibbous"))

    def test_unknown_strength_shows_none(self):
        steps = I.ops("wifi", None)
        self.assertEqual(len({s[1] for s in steps[:-1] if s[0] == "alpha"}), 1, "no arc stands out from the others")
        for level in (0, 40, 75, 100):
            self.assertNotEqual(steps, I.ops("wifi", level))

    def test_paint_replays(self):
        cr = Recorder()
        I.paint(cr, I.ops("wifi", 50, False), 20, (1, 1, 1, 1))
        names = [e[0] for e in cr.log]
        self.assertEqual(names[0], "save")
        self.assertEqual(names[-1], "restore")
        self.assertIn(("scale", 20 / 24.0, 20 / 24.0), cr.log)
        self.assertIn("arc", names)
        self.assertIn("fill", names)
        # dim arcs use lower alpha, then alpha goes back to full
        alphas = [e[4] for e in cr.log if e[0] == "set_source_rgba"]
        self.assertIn(0.3, alphas)
        self.assertEqual(alphas[-1], 1.0)


if __name__ == "__main__":
    unittest.main()
