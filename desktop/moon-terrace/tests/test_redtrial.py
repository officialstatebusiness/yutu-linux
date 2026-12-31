"""The red menu trial's switch as the built-in menu reads it (moonterrace/redtrial.py)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from moonterrace import redtrial as R  # noqa: E402

RED_LIB = os.path.join(os.path.dirname(__file__), "..", "..", "red-menu", "lib")


def which_all(name):
    return "/usr/local/bin/" + name


def which_none(_name):
    return None


class Switch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.tmp.name, "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "cfg")}

    def tearDown(self):
        self.tmp.cleanup()

    def turn(self, word):
        os.makedirs(os.path.dirname(R.path(self.env)), exist_ok=True)
        with open(R.path(self.env), "w") as fh:
            fh.write(word)

    def test_off_by_default(self):
        self.assertFalse(R.is_on(self.env))
        for word in ("show", "toggle", "search"):
            self.assertIsNone(R.handover(word, self.env, which_all))

    def test_on_hands_over_show_toggle_and_search(self):
        self.turn("on\n")
        self.assertEqual(R.handover("show", self.env, which_all), ["/usr/local/bin/yutu-red-menu", "show"])
        self.assertEqual(R.handover("toggle", self.env, which_all), ["/usr/local/bin/yutu-red-menu", "toggle"])
        self.assertEqual(R.handover("search", self.env, which_all), ["/usr/local/bin/yutu-red-menu", "show"])
        for word in ("hide", "leave", "link", "run", "stats", "daemon"):
            self.assertIsNone(R.handover(word, self.env, which_all), word)

    def test_only_the_word_on_counts(self):
        for word in ("off", "yes", "", "onn"):
            self.turn(word)
            self.assertIsNone(R.handover("toggle", self.env, which_all), word)

    def test_never_when_not_installed_or_asked_back(self):
        self.turn("on")
        self.assertIsNone(R.handover("toggle", self.env, which_none))
        env = dict(self.env, YUTU_TERRACE_BUILTIN="1")
        self.assertIsNone(R.handover("toggle", env, which_all), "no back and forth when the red menu gave way")

    def test_the_pad_home_button_follows_the_switch_but_not_in_a_game(self):
        self.assertIsNone(R.pad_handover(False, self.env, which_all))
        self.turn("on")
        self.assertEqual(R.pad_handover(False, self.env, which_all), ["/usr/local/bin/yutu-red-menu", "toggle"])
        self.assertIsNone(R.pad_handover(True, self.env, which_all))

    def test_the_red_menu_writes_the_same_file(self):
        sys.path.insert(0, RED_LIB)
        try:
            from yutumenu import trial as T
        finally:
            sys.path.remove(RED_LIB)
        self.assertEqual(T.path(self.env), R.path(self.env))
        self.assertTrue(T.set_on(True, self.env))
        self.assertTrue(R.is_on(self.env))
        self.assertTrue(T.set_on(False, self.env))
        self.assertFalse(R.is_on(self.env))
        self.assertFalse(os.path.exists(R.path(self.env)), "off leaves no file behind")


class Bindings(unittest.TestCase):
    """SUPER + H runs `yutu-terrace toggle` and the pad's Home button reaches app.on_home_button: both pass the switch."""

    def test_the_key_goes_through_the_command(self):
        lua = os.path.join(os.path.dirname(__file__), "..", "..", "full-moon", "skel", ".config", "hypr", "yutu-terrace.lua")
        with open(lua, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('hl.bind("SUPER + H"', text)
        self.assertIn("yutu-terrace toggle", text)

    def test_the_home_button_asks_the_switch(self):
        app = os.path.join(os.path.dirname(__file__), "..", "lib", "moonterrace", "app.py")
        with open(app, encoding="utf-8") as fh:
            text = fh.read()
        start = text.index("def on_home_button")
        body = text[start:text.index("\n    def ", start + 10)]
        self.assertIn("redtrial.pad_handover(self.game_active)", body)
        self.assertLess(body.index("redtrial"), body.index("self.toggle()"))


if __name__ == "__main__":
    unittest.main()
