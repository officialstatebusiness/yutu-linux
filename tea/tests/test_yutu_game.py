#!/usr/bin/env python3
"""yutu-game: hands the game to Moon Mirror's game layer when present, else to gamemoderun, else runs it
as is; arguments arrive untouched in every case."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-game")
ODD = ["my game", "--flag=a b", "$HOME", "*", ""]


class YutuGame(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp.name, "log")
        bare = os.path.join(self.tmp.name, "bare")
        os.makedirs(bare)
        for tool in ("bash", "sed", "printf", "cat"):
            for d in ("/usr/bin", "/bin"):
                if os.path.exists(os.path.join(d, tool)) and not os.path.exists(os.path.join(bare, tool)):
                    os.symlink(os.path.join(d, tool), os.path.join(bare, tool))
        self.path = self.bin + ":" + bare
        self.tool("game", 'printf "game:%s\\n" "$@" >> "$YG_LOG"\nexit 7\n')

    def tearDown(self):
        self.tmp.cleanup()

    def tool(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + body)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_game(self, *args):
        env = dict(os.environ, PATH=self.path, YG_LOG=self.log)
        return subprocess.run(["/bin/bash", "-euo", "pipefail", SCRIPT] + list(args), capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL)

    def logged(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().split("\n")[:-1]

    def test_help(self):
        for args in ([], ["-h"], ["--help"]):
            r = self.run_game(*args)
            self.assertEqual(r.returncode, 0)
            self.assertIn("yutu-game %command%", r.stdout)
            self.assertIn("--dry-run", r.stdout)
            self.assertFalse(r.stdout.startswith("#"), "comment marks must be stripped")
            self.assertNotIn("set -u", r.stdout)
        self.assertEqual(self.logged(), [])

    def test_plain_run_passes_arguments_and_exit_code(self):
        r = self.run_game("game", *ODD)
        self.assertEqual(r.returncode, 7)
        self.assertEqual(self.logged(), ["game:" + a for a in ODD])

    def test_gamemoderun_when_no_moon_mirror(self):
        self.tool("gamemoderun", 'printf "gamemoderun\\n" >> "$YG_LOG"\nexec "$@"\n')
        r = self.run_game("game", *ODD)
        self.assertEqual(r.returncode, 7)
        self.assertEqual(self.logged(), ["gamemoderun"] + ["game:" + a for a in ODD])

    def test_moon_mirror_game_layer_wins(self):
        self.tool("gamemoderun", 'printf "gamemoderun\\n" >> "$YG_LOG"\nexec "$@"\n')
        self.tool("moonmirror", '[ "$1" = --version ] && exit 0\nprintf "mm:%s\\n" "$@" >> "$YG_LOG"\n')
        r = self.run_game("game", *ODD)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.logged(), ["mm:" + a for a in ["game", "run", "--", "game"] + ODD])

    def test_dry_run(self):
        r = self.run_game("--dry-run", "game", "x")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "would run: game x\n")
        self.assertEqual(self.logged(), [])
        r = self.run_game("--dry-run")
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: yutu-game --dry-run", r.stderr)
        self.tool("moonmirror", 'printf "mm:%s\\n" "$@" >> "$YG_LOG"\n')
        self.run_game("--dry-run", "game", "a b")
        self.assertEqual(self.logged(), ["mm:game", "mm:plan", "mm:--", "mm:game", "mm:a b"])

    def test_missing_game_is_a_clear_error(self):
        self.tool("moonmirror", 'printf "mm:%s\\n" "$@" >> "$YG_LOG"\n')
        r = self.run_game("no-such-game", "x")
        self.assertEqual(r.returncode, 127)
        self.assertIn('cannot find the game "no-such-game"', r.stderr)
        self.assertIn("yutu-game %command%", r.stderr)
        self.assertEqual(self.logged(), [], "nothing may start for a game that is not there")

    def test_an_option_in_place_of_the_game(self):
        for word in ("--bogus", "-a", "-c"):     # -a and -c are options of exec itself
            r = self.run_game(word, "game")
            self.assertEqual(r.returncode, 2, word)
            self.assertIn("the game comes first", r.stderr)
        self.assertEqual(self.logged(), [])

    def test_game_given_by_path(self):
        path = os.path.join(self.bin, "game")
        r = self.run_game(path, "a b")
        self.assertEqual(r.returncode, 7)
        self.assertEqual(self.logged(), ["game:a b"])

    def plain_file(self, name):
        """A game that lost its "runnable" mark, as after unpacking some archives."""
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n")
        os.chmod(path, 0o644)
        return path

    def test_game_not_marked_runnable_says_so(self):
        self.tool("moonmirror", 'printf "mm:%s\\n" "$@" >> "$YG_LOG"\n')
        path = self.plain_file("locked")
        for word in (path, "locked"):          # given by path, and found on PATH
            r = self.run_game(word)
            self.assertEqual(r.returncode, 126, word + ": " + r.stderr)
            self.assertIn("not marked as runnable", r.stderr)
            self.assertIn('chmod +x "%s"' % path, r.stderr)
        self.assertEqual(self.logged(), [], "game mode must not start for a game that cannot run")

    def test_a_folder_in_place_of_the_game(self):
        r = self.run_game(self.tmp.name)
        self.assertEqual(r.returncode, 126, r.stderr)
        self.assertIn("is a folder", r.stderr)
        self.assertNotIn("chmod", r.stderr)

    def test_broken_moon_mirror_does_not_stop_the_game(self):
        self.tool("moonmirror", "echo Traceback >&2\nexit 1\n")
        r = self.run_game("game", *ODD)
        self.assertEqual(r.returncode, 7, r.stderr)
        self.assertEqual(self.logged(), ["game:" + a for a in ODD])
        self.assertIn("Moon Mirror does not start", r.stderr)

    def test_broken_moon_mirror_still_uses_gamemoderun(self):
        self.tool("moonmirror", "exit 1\n")
        self.tool("gamemoderun", 'printf "gamemoderun\\n" >> "$YG_LOG"\nexec "$@"\n')
        r = self.run_game("game")
        self.assertEqual(r.returncode, 7, r.stderr)
        self.assertEqual(self.logged(), ["gamemoderun", "game:"])


if __name__ == "__main__":
    unittest.main()
