"""One-click layouts and the window style (moonmirror/layouts.py, render.window_style_lines, cli verbs)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from moonmirror import layouts as LY, look as L, render as R  # noqa: E402

HYPR = os.path.join(os.path.dirname(__file__), "..", "..", "full-moon", "skel", ".config", "hypr")


def fresh():
    return L.defaults()


def applied(look, changes):
    for k, v in changes.items():
        if k != "dock.enabled":
            L.set_key(look, k, v)
    return look


class Layouts(unittest.TestCase):
    def test_taskbar_and_dock(self):
        look = fresh()
        t = LY.layout_changes(look, "taskbar")
        self.assertEqual(t["bar.position"], "bottom")
        self.assertEqual(t["bar.center"][0], "windows")
        self.assertEqual(t["bar.right"][-1], "clock")
        self.assertIs(t["dock.enabled"], False)
        d = LY.layout_changes(applied(look, t), "dock")
        self.assertEqual((d["bar.position"], d["bar.center"][0], d["dock.enabled"]), ("top", "clock", True))
        self.assertNotIn("clock", d["bar.right"])
        self.assertNotIn("windows", d["bar.center"] + d["bar.right"])

    def test_every_value_is_allowed(self):
        look = fresh()
        for name in LY.LAYOUTS:
            for key, value in LY.layout_changes(look, name).items():
                self.assertTrue(L.check_value(key, value), (name, key, value))
                if key != "dock.enabled":
                    L.set_key(look, key, value)

    def test_the_persons_own_items_stay(self):
        look = fresh()
        L.set_key(look, "bar.right", ["audio", "cpu", "clock"])
        L.set_key(look, "bar.center", ["media"])
        t = LY.layout_changes(look, "taskbar")
        self.assertEqual(t["bar.right"], ["audio", "cpu", "clock"])
        self.assertEqual(t["bar.center"], ["windows", "media"])

    def test_only_bar_and_dock_change_so_the_game_menu_keeps_its_key_and_pad(self):
        for name in LY.LAYOUTS:
            self.assertEqual(set(LY.layout_changes(fresh(), name)), set(LY.LAYOUT_KEYS))
            self.assertFalse(any(k.startswith("home.") for k in LY.LAYOUT_KEYS))
        with open(os.path.join(HYPR, "yutu-terrace.lua"), encoding="utf-8") as fh:
            self.assertIn('hl.bind("SUPER + H"', fh.read(), "the menu key is its own file, untouched by layouts")

    def test_which_layout_now_and_back_again(self):
        look = fresh()
        self.assertIsNone(LY.layout_now(look, False))
        t = LY.layout_changes(look, "taskbar")
        applied(look, t)
        self.assertEqual(LY.layout_now(look, False), "taskbar")
        applied(look, LY.layout_changes(look, "dock"))
        self.assertEqual(LY.layout_now(look, True), "dock")
        self.assertIsNone(LY.layout_now(look, False), "dock layout with the dock off is the person's own")

    def test_set_words(self):
        self.assertEqual(LY.set_words({"bar.center": ["windows"], "dock.enabled": False, "bar.position": "bottom"}),
                         ["bar.center", '["windows"]', "bar.position", "bottom", "dock.enabled", "false"])

    def test_the_bar_draws_the_open_windows(self):
        self.assertEqual(R.MODULE_IDS["windows"], "wlr/taskbar")
        conf = R._module_conf("windows", R.effective(fresh()))
        self.assertEqual(conf["on-click"], "activate")
        self.assertIn("{title}", conf["tooltip-format"])


class WindowStyle(unittest.TestCase):
    def test_default_and_choices(self):
        self.assertEqual(L.get_key(fresh(), "windows.style"), "tiling")
        self.assertEqual(L.WINDOW_STYLES, ("tiling", "floating"))
        self.assertEqual(LY.next_style("tiling"), "floating")
        self.assertEqual(LY.next_style("floating"), "tiling")

    def test_the_rule_only_when_floating(self):
        self.assertEqual(R.window_style_lines("tiling"), [])
        lines = "\n".join(R.window_style_lines("floating"))
        self.assertIn('match = { class = ".*" }', lines)
        self.assertIn("float = true", lines)

    def test_open_windows(self):
        clients = json.dumps([
            {"address": "0xa1", "class": "kitty", "floating": False, "workspace": {"id": 1}},
            {"address": "0xa2", "class": "org.yutu.MoonMirror", "floating": True, "workspace": {"id": 1}},
            {"address": "0xa3", "class": "firefox", "floating": True, "workspace": {"id": 2}},
            {"address": "0xa4", "class": "game", "floating": False, "fullscreen": 2, "workspace": {"id": 3}},
            {"address": "0xa5", "class": "notes", "floating": False, "workspace": {"id": -98}},
            {"address": "bad; rm", "class": "x", "floating": False, "workspace": {"id": 1}},
        ])
        fl = LY.restyle_argv(clients, "floating")
        self.assertEqual(fl, [["hyprctl", "dispatch", 'hl.dsp.window.float({ action = "set", window = "address:0xa1" })']])
        ti = LY.restyle_argv(clients, "tiling")
        self.assertEqual(ti, [["hyprctl", "dispatch", 'hl.dsp.window.float({ action = "unset", window = "address:0xa3" })']])
        self.assertEqual(LY.restyle_argv("not json", "tiling"), [])
        self.assertEqual(LY.restyle_argv(None, "floating"), [])

    def test_the_key(self):
        with open(os.path.join(HYPR, "hyprland.lua"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('hl.bind(mainMod .. " + SHIFT + V", spawn("moonmirror windows toggle")', text)

    def test_restyle_asks_the_window_manager(self):
        class Runner(object):
            def __init__(self):
                self.ran = []

            def read(self, argv):
                return json.dumps([{"address": "0xb1", "class": "kitty", "floating": False, "workspace": {"id": 1}}])

            def run(self, argv):
                self.ran.append(argv)
                return 0
        r = Runner()
        self.assertEqual(LY.restyle_windows("floating", r), 1)
        self.assertEqual(r.ran[0][:2], ["hyprctl", "dispatch"])


if __name__ == "__main__":
    unittest.main()
