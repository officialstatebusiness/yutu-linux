"""Fixes from the build #9 screenshot tour in the Yutu Test VM (16-17 Dec 2026).

1. `moonmirror open SECTION` while the settings window is already open: the running window must show
   SECTION. Before, it only came to the front and stayed on its old page.
2. The "dots" and "numbers" bar styles showed all nine workspaces, because hyprland.lua made 1-9
   persistent in Hyprland itself. The bar now keeps the nine (moons, tea) on its own.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import app as APP  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402
import test_settings_window as TSW  # noqa: E402  (its GTK stand-in)


class SectionFromArgs(unittest.TestCase):
    def test_reads_the_first_plain_argument(self):
        self.assertEqual(APP.section_from_args(["moonmirror", "privacy"]), "privacy")
        self.assertIsNone(APP.section_from_args(["moonmirror"]))
        self.assertIsNone(APP.section_from_args([]))
        self.assertIsNone(APP.section_from_args(None))
        self.assertEqual(APP.section_from_args(["moonmirror", "--verbose", "bar"]), "bar")


class SecondOpenShowsTheSection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {"HOME": self.tmp, "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
               "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "MOONMIRROR_SHARE": SHARE}
        modules, _glib = TSW.install_fake_gi()
        self.patches = [
            mock.patch.dict(os.environ, env),
            mock.patch.dict(sys.modules, modules),
            mock.patch.object(APP.A, "apply"),
            mock.patch.object(APP.A, "askaroo_shown", return_value=True),
            mock.patch.object(APP.G, "read_state", return_value={"active": False}),
        ]
        for p in self.patches:
            p.start()
        self.App, self.Window, _ = APP._classes()
        self.Window.work = lambda _win, job, done: done(job())          # no thread

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.tmp)

    def test_second_open_switches_page(self):
        app = self.App()
        win = self.Window(app, None)
        self.assertEqual(win.current, S.OVERVIEW)
        app.props = types.SimpleNamespace(active_window=win)
        cmd = mock.Mock()
        cmd.get_arguments.return_value = ["moonmirror", "privacy"]
        self.assertEqual(app.do_command_line(cmd), 0)
        self.assertEqual(win.current, "privacy")
        app.open_section("performance")                 # an old section name maps to its page
        self.assertEqual(win.current, S.page_for_section("performance"))
        app.open_section(None)                          # no section: the page stays
        self.assertEqual(win.current, S.page_for_section("performance"))

    def test_first_open_builds_the_window_on_the_section(self):
        app = self.App()
        app.props = types.SimpleNamespace(active_window=None)
        cmd = mock.Mock()
        cmd.get_arguments.return_value = ["moonmirror", "wallpaper"]
        with mock.patch.object(self.Window, "present", create=True) as present:
            self.assertEqual(app.do_command_line(cmd), 0)
        present.assert_called_once()


SKEL = os.path.abspath(os.path.join(HERE, "..", "..", "full-moon", "skel", ".config"))


class WorkspacesOnlyInUseForDots(unittest.TestCase):
    def test_no_persistent_workspace_rule_in_hyprland_lua(self):
        with open(os.path.join(SKEL, "hypr", "hyprland.lua"), encoding="utf-8") as f:
            code = "\n".join(line.split("--", 1)[0] for line in f)
        self.assertNotIn("persistent", code)

    def test_skel_bar_keeps_the_nine_moons(self):
        with open(os.path.join(SKEL, "waybar", "config.jsonc"), encoding="utf-8") as f:
            self.assertIn('"persistent-workspaces"', f.read())


if __name__ == "__main__":
    unittest.main()
