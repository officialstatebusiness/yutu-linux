"""Built-in actions, power items and the Places tab (design 3.3, 3.5, 5.6). No GTK, temporary folders only.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_actions.py"
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import actions as A  # noqa: E402
from moonterrace import model as M  # noqa: E402


class ActionTable(unittest.TestCase):
    def test_order_and_titles_follow_the_actions_tab(self):
        self.assertEqual(tuple(a.name for a in A.ACTIONS),
                         tuple(n for n in M.ACTION_NAMES if n not in M.RETIRED_ACTIONS))
        self.assertEqual([a.title for a in A.ACTIONS],
                         ["Desktop", "Appearance", "Game stores", "AI Code", "Quick settings", "Game mode"])

    def test_commands_of_5_6(self):
        self.assertEqual(A.argv_for("desktop"), ("moonmirror", "home", "desktop"))
        self.assertEqual(A.argv_for("appearance"), ("moonmirror",))
        self.assertEqual(A.argv_for("game-stores"), ("yutu-stores", "window"))
        self.assertEqual(A.argv_for("ai-workspace"), ("yutu-ai", "here", "--window"))
        self.assertEqual(A.argv_for("quick-settings"), ("yutu-quick", "panel", "toggle"))

    def test_talk_is_not_offered_but_a_saved_tile_stays_readable(self):
        """He cannot understand speech yet, so nothing offers it; a tile of an older file says why."""
        self.assertIsNone(A.get("talk"))
        self.assertIsNone(A.argv_for("talk"))
        self.assertIn("talk", M.ACTION_NAMES)

    def test_game_mode_switches_on_or_off(self):
        self.assertEqual(A.argv_for("game-mode"), ("moonmirror", "game", "on"))
        self.assertEqual(A.argv_for("game-mode", game_active=True), ("moonmirror", "game", "off"))
        self.assertEqual(A.argv_for("game-mode", game_active="yes"), ("moonmirror", "game", "on"))

    def test_every_argv_is_a_list_never_a_shell_line(self):
        for a in A.ACTIONS:
            self.assertIsInstance(a.argv, tuple)
            self.assertTrue(M.valid_command(a.argv), a)
            for word in a.argv:
                self.assertNotIn(" ", word)
            self.assertNotIn(a.argv[0], ("sh", "bash", "dash", "zsh"))

    def test_unknown_names(self):
        for bad in ("", "Desktop", "nope", None, 3, "../desktop"):
            self.assertIsNone(A.get(bad))
            self.assertIsNone(A.argv_for(bad))
            self.assertIsNone(A.power_argv(bad))
        self.assertEqual(A.title_for("nope"), "")
        self.assertEqual(A.title_for(None), "")

    def test_power_items(self):
        self.assertEqual(A.power_argv("sleep"), ("systemctl", "suspend"))
        self.assertEqual(A.power_argv("restart"), ("systemctl", "reboot"))
        self.assertEqual(A.power_argv("shutdown"), ("systemctl", "poweroff"))
        self.assertEqual(A.title_for("shutdown"), "Shut down")
        self.assertEqual(A.title_for("sleep"), "Sleep")
        self.assertEqual(A.title_for("talk"), "Talk to Askaroo")


class Places(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(os.path.join(self.home, ".config"))
        self.env = {"HOME": self.home}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, mode="w"):
        with open(os.path.join(self.home, ".config", "user-dirs.dirs"), mode) as f:
            f.write(text)

    def make(self, *names):
        for name in names:
            os.makedirs(os.path.join(self.home, name))

    def test_defaults_without_the_file(self):
        got = A.place_table(self.env)
        self.assertEqual([t for t, _p in got], ["Home", "Documents", "Downloads", "Pictures", "Music", "Videos"])
        self.assertEqual(got[0][1], self.home)
        self.assertEqual(got[2][1], self.home + "/Downloads")

    def test_reads_the_owner_folders(self):
        self.write('# made by hand\nXDG_DOCUMENTS_DIR="$HOME/Papers"\nXDG_DOWNLOAD_DIR="/srv/in"\n'
                   'XDG_MUSIC_DIR="$HOME/My \\"Songs\\""\n')
        got = dict(A.place_table(self.env))
        self.assertEqual(got["Documents"], self.home + "/Papers")
        self.assertEqual(got["Downloads"], "/srv/in")
        self.assertEqual(got["Music"], self.home + '/My "Songs"')
        self.assertEqual(got["Pictures"], self.home + "/Pictures")

    def test_hostile_values_fall_back(self):
        self.write('XDG_DOCUMENTS_DIR="$HOME/../../etc"\nXDG_DOWNLOAD_DIR=relative/path\n'
                   'XDG_PICTURES_DIR="pics"\nXDG_MUSIC_DIR="$HOME"\nXDG_VIDEOS_DIR="/a/\x01b"\n'
                   'XDG_DESKTOP_DIR="$(rm -rf /)"\n=\n\x00\xff garbage\n')
        got = dict(A.place_table(self.env))
        self.assertEqual(got["Documents"], self.home + "/Documents")
        self.assertEqual(got["Downloads"], self.home + "/Downloads")
        self.assertEqual(got["Pictures"], self.home + "/Pictures")
        self.assertEqual(got["Music"], self.home + "/Music")
        self.assertEqual(got["Videos"], self.home + "/Videos")
        for _t, p in got.items():
            self.assertTrue(M.valid_place(p), p)

    def test_binary_and_huge_files(self):
        self.write(b"\xff\xfe\x00" * 100, "wb")
        self.assertEqual(len(A.place_table(self.env)), 6)
        self.write("#" * (M.MAX_SMALL_FILE_BYTES + 10) + '\nXDG_DOCUMENTS_DIR="/x"\n')
        self.assertEqual(dict(A.place_table(self.env))["Documents"], self.home + "/Documents")

    def test_a_folder_instead_of_the_file(self):
        os.mkdir(os.path.join(self.home, ".config", "user-dirs.dirs"))
        self.assertEqual(len(A.place_table(self.env)), 6)

    def test_pipe_instead_of_the_file_does_not_block(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no named pipes")
        os.mkfifo(os.path.join(self.home, ".config", "user-dirs.dirs"))
        self.assertEqual(len(A.place_table(self.env)), 6)

    def test_bad_home(self):
        for env in ({"HOME": "relative"}, {}, {"HOME": "/a/../b"}):
            self.assertEqual((A.place_choices(env), A.place_table(env)), ((), ()))

    def test_trailing_slash_on_home(self):
        got = A.place_choices({"HOME": self.home + "/"})
        self.assertEqual(got[0][1], self.home)

    def test_only_folders_that_exist_are_offered(self):
        self.make("Documents", "Papers", "Pictures")
        with open(os.path.join(self.home, "Videos"), "w"):
            pass                                             # a file is not a folder
        self.write('XDG_DOCUMENTS_DIR="$HOME/Papers"\nXDG_MUSIC_DIR="$HOME"\n')
        self.assertEqual(A.place_choices(self.env), (("Home", self.home), ("Documents", self.home + "/Papers"),
                                                     ("Pictures", self.home + "/Pictures")))
        os.rmdir(os.path.join(self.home, "Pictures"))
        self.assertEqual([t for t, _p in A.place_choices(self.env)], ["Home", "Documents"])
        # a tile and `run place:pictures` still know which folder is meant, so they can say that it is gone
        self.assertEqual(A.place_path("pictures", self.env), self.home + "/Pictures")
        self.assertEqual(dict(A.place_table(self.env))["Pictures"], self.home + "/Pictures")


if __name__ == "__main__":
    unittest.main()
