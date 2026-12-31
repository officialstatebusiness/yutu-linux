"""model.py: the names part 2 shares (requests, run specs, the desk's still frame) and the look keys."""

import hashlib
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import model as M  # noqa: E402

ENV = {"HOME": "/home/someone"}


class RunSpecs(unittest.TestCase):
    def test_games_and_apps_can_be_run_without_a_tile(self):
        for text in ("game:client:440", "game:launcher/a:abc.def-1", "game:menu:org.example.Game+",
                     "app:org.yutu.MoonMirror"):
            self.assertTrue(M.valid_run_spec(text), text)

    def test_everything_else_is_refused(self):
        for text in ("", "game:", "app:", "app:-x", "app:a b", "app:a\n", 'app:a"b', "app:$(x)", "game:client:4 4",
                     "place:/home", "action:desktop", "web:https://example.org", "@desktop", "t1a2b3c4d", None, 7):
            self.assertFalse(M.valid_run_spec(text), repr(text))
            with self.assertRaises(ValueError):
                M.spec_tile_id(text)

    def test_the_stand_in_id_is_stable_and_a_valid_tile_id(self):
        text = "game:client:440"
        tid = M.spec_tile_id(text)
        self.assertEqual(tid, "t" + hashlib.sha256(text.encode()).hexdigest()[:8])
        self.assertTrue(M.NEW_TILE_ID.match(tid))
        self.assertTrue(M.valid_tile_id(tid))
        self.assertNotEqual(tid, M.spec_tile_id("game:client:441"))

    def test_a_spec_is_not_a_plain_run_target(self):
        # launch.exec_request and run_tile take tile ids and @NAME only; proto.py handles specs itself.
        self.assertFalse(M.valid_run_target("game:client:440"))


class DeskFrame(unittest.TestCase):
    """The same examples stand in CONTRACT.md 9.6 for Moon Mirror's copy of the rule."""

    def path(self, **wallpaper):
        return M.desk_frame_path(wallpaper, ENV)

    def test_examples(self):
        folder = "/home/someone/.cache/yutu/desk-frame/"
        self.assertEqual(self.path(kind="shader", shader="moon-tide", shader_file=""),
                         folder + "6babf74d112e9eed.png")
        self.assertEqual(self.path(kind="video", file="/home/someone/a.mp4"), folder + "9dcf091d8c3e5c62.png")

    def test_own_shader_file_wins(self):
        self.assertNotEqual(self.path(kind="shader", shader="moon-tide", shader_file="/x/own.frag"),
                            self.path(kind="shader", shader="moon-tide"))

    def test_still_or_broken_wallpapers_have_none(self):
        for wp in ({"kind": "image", "file": "/a.png"}, {"kind": "color"}, {"kind": "video"}, {"kind": "gif", "file": 3},
                   {}, None, []):
            self.assertIsNone(M.desk_frame_path(wp, ENV), wp)


class Titles(unittest.TestCase):
    def test_a_long_name_ends_in_an_ellipsis(self):
        for n in (1, M.MAX_TITLE - 1, M.MAX_TITLE):
            self.assertEqual(M.clean_title("x" * n), "x" * n)            # it fits: not a letter is changed
        for name in ("x" * (M.MAX_TITLE + 1), "Seventeen moonlit terraces and back " * 6, "x" * 78 + " y" * 60):
            cut = M.clean_title(name)
            self.assertLessEqual(len(cut), M.MAX_TITLE)
            self.assertTrue(cut.endswith("\u2026") and name.startswith(cut[:-1]), cut)
            self.assertFalse(cut[:-1].endswith(" "))
            self.assertEqual(M.clean_title(cut), cut)                    # cut again it stays the same

    def test_same_titles(self):
        def g(source, ref, title, runner=""):
            return M.Game(M.game_key(source, runner, ref), source, runner, ref, title)
        found = [g("client", "1", "Tin Comet"), g("launcher", "x", "TIN  COMET", "a"), g("client", "2", "Salt Road"),
                 g("launcher", "s", "Salt road", "side"), g("menu", "org.x.Kiln", "Kiln")]
        games = {one.key: one for one in found}
        twins = M.same_titles(games)
        self.assertEqual(twins, {one.key for one in found[:4]})
        words = [M.game_words(one, twins) for one in found]
        self.assertEqual(words, ["Game, from the game store app", "Game, from the game launcher",
                                 "Game, from the game store app", "Game, added to the launcher", "Game"])
        self.assertEqual((M.game_words(None, twins), M.same_titles({})), ("Game", frozenset()))


class Names(unittest.TestCase):
    def test_every_word_for_a_person_is_used(self):
        """A text nobody shows is a second name for something: it goes when its last use goes."""
        folder = os.path.dirname(M.__file__)
        text = ""
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text += f.read()
        names = [n for n in dir(M) if n.startswith(("TEXT_", "TAB_"))]
        self.assertGreater(len(names), 40)
        self.assertEqual([n for n in names if len(re.findall(r"\b%s\b" % n, text)) < 2], [])

    def test_home_keys_defaults_are_allowed_values(self):
        for key, (default, allowed) in M.HOME_KEYS.items():
            self.assertTrue(key.startswith("home."), key)
            if allowed is None:
                self.assertIsInstance(default, bool, key)
            else:
                self.assertIn(default, allowed, key)
        self.assertEqual(M.HOME_KEYS["home.start_in"][0], "desktop")

    def test_request_words_are_single_and_unique(self):
        words = (M.REQUEST_SHOW, M.REQUEST_HIDE, M.REQUEST_TOGGLE, M.REQUEST_SEARCH, M.REQUEST_LEAVE,
                 M.REQUEST_RELOAD, M.REQUEST_STATS, M.REQUEST_PING, M.REQUEST_FAILED, M.REQUEST_LINK)
        self.assertEqual(len(set(words)), len(words))
        for w in words:
            self.assertRegex(w, r"^[a-z]+$")


if __name__ == "__main__":
    unittest.main()
