"""The default look draws every window solid (build #14: the moon showed through unfocused windows at 0.97).
Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SKEL = os.path.join(HERE, "..", "..", "full-moon", "skel", ".config")
ENV = {"HOME": "/nonexistent", "MOONMIRROR_SHARE": os.path.join(HERE, "..", "share")}

from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import tokens as T  # noqa: E402


def opacities(lua):
    m = re.search(r"active_opacity = ([\d.]+), inactive_opacity = ([\d.]+),", lua)
    return float(m.group(1)), float(m.group(2))


class DefaultLookIsSolid(unittest.TestCase):
    def check(self, look):
        eff = R.effective(look)
        self.assertEqual(opacities(R.hyprland_lua(look, eff)), (1.0, 1.0))
        self.assertIn("dim_inactive = false", R.hyprland_lua(look, eff))
        self.assertRegex(R.kitty_conf(eff), r"(?m)^background_opacity 1$")

    def test_defaults(self):
        self.assertEqual(L.defaults()["windows"]["inactive_opacity"], 1.0)
        self.check(L.defaults())

    def test_every_surface_is_solid(self):
        look = L.defaults()
        self.assertEqual(look["bar"]["opacity"], 1.0)
        self.assertFalse(look["windows"]["blur"])
        self.assertEqual(T.SURFACE_ALPHA, 1.0)
        look["dock"]["enabled"] = True
        eff = R.effective(look)
        self.assertIn("blur = { enabled = false", R.hyprland_lua(look, eff))
        self.assertRegex(R.fuzzel_ini(eff), r"(?m)^background=[0-9a-fA-F]{6}ff$")
        self.assertEqual(R.dock_alpha(1.0), 1.0)
        self.assertAlmostEqual(R.dock_alpha(0.92), 0.82)       # a look's own see-through bar is as before
        self.assertEqual(R.dock_alpha(0.2), 0.5)

    def test_full_moon_preset(self):
        # What the smoke test restores and what a new user starts with.
        self.check(L.load_preset("Full Moon", environ=ENV))

    def test_see_through_look_keeps_its_kitty_alpha(self):
        look = L.load_preset("Neon Karst", environ=ENV)
        self.assertLess(look["windows"]["inactive_opacity"], 1.0)
        self.assertIn("background_opacity %s" % R.num(T.SURFACE_ALPHA), R.kitty_conf(R.effective(look)))   # solid now

    def test_a_strongly_see_through_look_says_what_it_wants_behind_it(self):
        # Blur is off by default now: a look with the desktop showing through must name it, one way or the other.
        folder = os.path.join(ENV["MOONMIRROR_SHARE"], "presets")
        for name in sorted(n for n in os.listdir(folder) if n.endswith(".json")):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = json.load(f)
            look = L.clean(data)
            if look["windows"]["inactive_opacity"] < 0.97 or look["bar"]["opacity"] < 0.85:
                self.assertIsInstance(L.get_key(data, "windows.blur"), bool, name)

    def test_skel_files_match(self):
        with open(os.path.join(SKEL, "hypr", "hyprland.lua"), encoding="utf-8") as f:
            lua = f.read()
        self.assertRegex(lua, r"(?m)^\s*active_opacity\s*=\s*1\.0,")
        self.assertRegex(lua, r"(?m)^\s*inactive_opacity\s*=\s*1\.0,")
        with open(os.path.join(SKEL, "kitty", "kitty.conf"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^background_opacity\s+1\.0$")


if __name__ == "__main__":
    unittest.main()
