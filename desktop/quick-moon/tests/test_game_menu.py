"""The "Game menu" tile and the pad in quick settings, with the stand-in toolkit of test_app_smoke.py.
Run: python3 -m unittest discover -s desktop/quick-moon/tests"""

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

import test_app_smoke as smoke  # noqa: E402
from quickmoon import app as A  # noqa: E402
from quickmoon import commands as C  # noqa: E402


class FakeReader:
    """yutupad.reader.Reader as the contract describes it: only what quick settings may use."""
    made = []

    def __init__(self, tk, on_action, on_home, on_pads, in_game, home_setting):
        self.on_action, self.on_home, self.open, self.starts = on_action, on_home, False, 0
        self.tk = tk
        assert in_game() is False and home_setting() == "hold"
        FakeReader.made.append(self)

    def start(self):
        self.open = True
        self.starts += 1

    def close(self):
        self.open = False


class Decisions(unittest.TestCase):
    def test_pad_step(self):
        for d in ("up", "down", "left", "right"):
            self.assertEqual(A.pad_step(d), ("move", d))
        self.assertEqual(A.pad_step("left", on_slider=True), ("slide", -5))
        self.assertEqual(A.pad_step("right", on_slider=True), ("slide", 5))
        self.assertEqual(A.pad_step("up", on_slider=True), ("move", "up"))
        self.assertEqual(A.pad_step("open")[0], "press")
        self.assertEqual(A.pad_step("back")[0], "back")
        self.assertEqual(A.pad_step("quick")[0], "close")
        self.assertEqual(A.PAD_SLIDE, C.STEP)

    def test_words_are_the_pad_readers(self):
        C.add_library("yutupad")
        from yutupad import keys
        used = {a for a in keys.ACTIONS if A.pad_step(a) != (None, None)}
        self.assertEqual(used, {keys.ACT_UP, keys.ACT_DOWN, keys.ACT_LEFT, keys.ACT_RIGHT, keys.ACT_OPEN,
                                keys.ACT_BACK, keys.ACT_QUICK})

    def test_the_reader_is_found_or_quietly_missing(self):
        self.assertEqual(A.load_pad_reader().__name__, "Reader")
        with mock.patch.dict(sys.modules, {"yutupad.reader": None}):
            self.assertIsNone(A.load_pad_reader())

    def test_tile_places(self):
        self.assertEqual(A.tile_places(6), [(0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1), (0, 2, 1), (1, 2, 1)])
        self.assertEqual(A.tile_places(7)[4:], [(0, 2, 1), (1, 2, 1), (0, 3, 2)], "game mode | game menu, then sound")


class Panel(unittest.TestCase):
    setUpClass = classmethod(lambda cls: cls.build({"yutu-idle", "yutu-terrace", "moonmirror"}))
    tearDownClass = classmethod(lambda cls: (cls.patch.stop(), smoke.AppSmoke.tearDownClass.__func__(cls)))

    @classmethod
    def build(cls, installed):
        def runner():
            run = plain()
            run.installed = installed
            return run
        plain = smoke.recorded_runner
        FakeReader.made = []
        cls.patch = mock.patch.object(A, "load_pad_reader", lambda: FakeReader)
        cls.patch.start()
        with mock.patch.object(smoke, "recorded_runner", runner):
            smoke.AppSmoke.setUpClass.__func__(cls)

    def setUp(self):
        self.app.close_panel()
        self.run_fake.spawned.clear()
        self.home = C.home_module()
        self.home.update_live(mode="desktop", menu="off", covering=False)

    def open(self):
        self.app.dispatch(("panel", "open"))
        smoke.drain(self.app)

    def test_tile_follows_the_mode_and_switches(self):
        app = self.app
        self.open()
        self.assertTrue(app.t_menu.visible)
        self.assertEqual(app.t_menu.title.text, "Game menu")
        self.assertEqual(app.t_menu.sub.text, "Off")
        self.home.update_live(mode="menu")
        app.menu_watch.emit("changed")
        smoke.drain(app)
        self.assertEqual(app.t_menu.sub.text, "On")
        self.assertIn("on", app.t_menu.css)
        app.on_menu_tile()
        smoke.drain(app)
        self.assertFalse(app.panel_open)
        self.assertEqual(self.run_fake.spawned, [("moonmirror", "home", "desktop")])
        self.home.update_live(mode="desktop")
        self.open()
        app.on_menu_tile()
        smoke.drain(app)
        self.assertEqual(self.run_fake.spawned[-1], ("moonmirror", "home", "menu"))

    def test_nothing_stays_open_with_the_panel_closed(self):
        app = self.app
        self.open()
        watch, pad = app.menu_watch, FakeReader.made[0]
        self.assertTrue(pad.open)
        with mock.patch.object(watch, "cancel", create=True) as cancel:
            app.close_panel()
        cancel.assert_called_once_with()
        self.assertIsNone(app.menu_watch)
        self.assertFalse(pad.open)
        app.start_pad()                                   # the idle call of a panel that is closed again
        self.assertFalse(pad.open)
        self.open()
        self.assertTrue(pad.open)
        self.assertEqual(len(FakeReader.made), 1, "one reader, opened again")

    def test_pad_moves_presses_and_goes_back(self):
        app = self.app
        Gtk = sys.modules["gi.repository"].Gtk
        self.open()
        press = app.pad.on_action
        moves = []

        class Focus:
            def __init__(self, kind=None):
                self.pressed, self.kind = 0, kind

            def get_mapped(self):
                return True

            def activate(self):
                self.pressed += 1
        button = Focus()
        at = [None]
        with mock.patch.object(app.panel, "get_focus", lambda: at[0], create=True), \
                mock.patch.object(app.panel, "child_focus", moves.append, create=True):
            press("down")
            self.assertEqual(moves, [Gtk.DirectionType.TAB_FORWARD], "no focus yet: the first control")
            at[0] = button
            press("down")
            press("left")
            self.assertEqual(moves[1:], [Gtk.DirectionType.DOWN, Gtk.DirectionType.LEFT])
            press("open")
            self.assertEqual(button.pressed, 1)
            for word in ("menu", "options", "search", "page-on", "letter-back"):
                press(word)
            self.assertEqual((len(moves), button.pressed), (3, 1))
            at[0] = app.vol_scale
            app.vol_scale.value = 40
            with mock.patch.object(app.vol_scale, "get_mapped", lambda: True, create=True):
                press("right")
            self.assertEqual(app.vol_scale.value, 45)
            at[0] = button
            app.go("sound")
            press("back")
            self.assertEqual(app.stack.child_name, "main")
            press("back")
            self.assertFalse(app.panel_open)
            press("down")
            self.assertEqual(len(moves), 3, "closed: nothing moves")
        self.open()
        press("quick")
        self.assertFalse(app.panel_open)
        self.open()
        app.pad.on_home()
        self.assertFalse(app.panel_open)


class PanelWithoutTheGameMenu(Panel):
    setUpClass = classmethod(lambda cls: cls.build({"yutu-idle"}))

    def test_tile_follows_the_mode_and_switches(self):
        self.open()
        self.assertFalse(self.app.t_menu.visible)
        self.assertIsNone(self.app.t_menu.parent, "no tile and no hole")
        self.assertIsNone(self.app.menu_watch)
        self.app.on_menu_tile()
        smoke.drain(self.app)
        self.assertEqual(self.run_fake.spawned, [])

    def test_nothing_stays_open_with_the_panel_closed(self):
        self.open()
        self.app.close_panel()
        self.assertFalse(FakeReader.made[0].open)


if __name__ == "__main__":
    unittest.main()
