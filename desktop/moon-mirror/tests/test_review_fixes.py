"""Fixes from the 16 Dec 2026 review of the privacy/tokens/settings wave: the camera eye and the tracker for
the privacy screen alone, the panic key bind, the quality bundle, and a look never widening camera use.
Generated data only: no camera, no GTK, no Hyprland. Run: cd desktop/moon-mirror && python3 -m unittest
discover -s tests"""

import itertools
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import apply as A  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402


def look_with(**keys):
    look = L.defaults()
    for k, v in keys.items():
        L.set_key(look, k.replace("__", "."), v)
    return L.clean(look)


class PrivacyAloneTest(unittest.TestCase):
    def test_eye_and_tracker_for_the_privacy_screen_alone(self):
        look = look_with(privacy__enabled=True)            # default wallpaper, wallpaper camera switch off
        self.assertFalse(L.get_key(look, "gaze.enabled"))
        self.assertEqual(R.gaze_indicator(R.effective(look)), "bar")
        self.assertTrue(A.needs_gaze(look))
        self.assertIn('"custom/gaze"', R.render(look).files["waybar/config.jsonc"])

    def test_no_eye_and_no_tracker_when_both_switches_are_off(self):
        look = look_with()
        self.assertIsNone(R.gaze_indicator(R.effective(look)))
        self.assertFalse(A.needs_gaze(look))
        self.assertNotIn('"custom/gaze"', R.render(look).files["waybar/config.jsonc"])

    def test_tracker_only_with_the_eye(self):
        """Every combination: whenever apply would start the tracker, the eye is in what render wrote."""
        for gaze, priv, in_games, bar, dock, game, lite in itertools.product(*[(False, True)] * 7):
            look = look_with(gaze__enabled=gaze, privacy__enabled=priv, privacy__in_games=in_games,
                             bar__enabled=bar, dock__enabled=dock, performance__lite_desktop=lite)
            if A.needs_gaze(look, game):
                self.assertIn('"custom/gaze"', R.render(look, game).files["waybar/config.jsonc"])


class PanicKeyTest(unittest.TestCase):
    def lua(self, key):
        return R.render(look_with(performance__panic_key=key)).files["hypr/yutu-look.lua"]

    def test_default_key_is_bound(self):
        self.assertIn('hl.bind("SUPER + CTRL + 0", hl.dsp.exec_cmd("moonmirror panic")',
                      self.lua("SUPER + CTRL + 0"))

    def test_no_key(self):
        self.assertNotIn("moonmirror panic", self.lua(""))

    def test_taken_keys_are_not_bound_twice(self):
        for key in ("SUPER + S", "SUPER + L", "SUPER + Escape", "SHIFT + SUPER + S", "SUPER + space",
                    "SUPER + 5", "Print"):
            lua = self.lua(key)
            self.assertNotIn("moonmirror panic", lua, key)
            self.assertIn("already used", lua, key)


class QualityTest(unittest.TestCase):
    def test_balanced_is_the_look_as_set(self):
        look = look_with(performance__quality="balanced")
        self.assertEqual(R.effective(look)["_drops"], [])

    def test_light_drops_what_game_mode_drops(self):
        look = look_with(performance__quality="light", windows__blur=True)
        eff = R.effective(look)
        self.assertEqual(eff["_drops"], sorted(look["performance"]["drop"]))
        if "blur" in look["performance"]["drop"]:
            self.assertFalse(eff["windows"]["blur"])

    def test_rich_adds_shadows_unless_dropped(self):
        look = look_with(performance__quality="rich", windows__shadow=False)
        self.assertTrue(R.effective(look)["windows"]["shadow"])
        lite = look_with(performance__quality="rich", windows__shadow=False, performance__lite_desktop=True)
        self.assertFalse(R.effective(lite)["windows"]["shadow"])


class CameraScopeTest(unittest.TestCase):
    def test_a_look_never_turns_on_the_camera_in_games(self):
        current = look_with(privacy__enabled=True, privacy__in_games=False)
        imported = look_with(privacy__enabled=True, privacy__in_games=True, gaze__enabled=True)
        out = L.keep_camera_switch(imported, current)
        self.assertFalse(L.get_key(out, "privacy.in_games"))
        self.assertFalse(L.get_key(out, "gaze.enabled"))
        self.assertTrue(L.get_key(out, "privacy.enabled"))


if __name__ == "__main__":
    unittest.main()
