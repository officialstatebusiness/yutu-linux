"""yutu-emoji: the emoji and symbol picker (docs/ROADMAP.md "Extra features", stage A item 8).
Run: python3 -m unittest discover -s tea/tests"""

import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
YUTU = os.path.abspath(os.path.join(HERE, "..", ".."))
TOOL = os.path.join(YUTU, "tea", "bin", "yutu-emoji")
HYPR = os.path.join(YUTU, "desktop", "full-moon", "skel", ".config", "hypr")

loader = importlib.machinery.SourceFileLoader("yutu_emoji", TOOL)
spec = importlib.util.spec_from_loader("yutu_emoji", loader)
E = importlib.util.module_from_spec(spec)
loader.exec_module(E)


class Done:
    def __init__(self, code=0, out=""):
        self.returncode, self.stdout = code, out


class Runner:
    """Stands in for subprocess.run: the launcher 'picks' `choice`."""
    def __init__(self, choice="", launcher_code=0, copy_fails=False, no_launcher=False):
        self.calls, self.choice, self.code = [], choice, launcher_code
        self.copy_fails, self.no_launcher = copy_fails, no_launcher

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[0] == "fuzzel":
            if self.no_launcher:
                raise FileNotFoundError(cmd[0])
            self.menu = kw.get("input", "")
            return Done(self.code, self.choice)
        if cmd[0] == "wl-copy" and self.copy_fails:
            raise subprocess.CalledProcessError(1, cmd)
        return Done()


class List(unittest.TestCase):
    def test_has_the_everyday_ones(self):
        chars = {c for c, _ in E.entries()}
        for c in ("\U0001F407", "\U0001F315", "\U0001F375", "\u2764", "\U0001F600", "\u2192"):
            self.assertIn(c, chars)
        self.assertGreater(len(chars), 1000)

    def test_names_are_lower_case_and_lines_split_back(self):
        for c, n in E.entries():
            self.assertEqual(n, n.lower())
            self.assertEqual(E.picked_char("%s  %s\n" % (c, n)), c)

    def test_search_whole_words_first(self):
        hits = E.search(E.entries(), ["moon"])
        self.assertTrue(all("moon" in n for _, n in hits))
        self.assertIn("moon", hits[0][1].split())
        self.assertEqual(E.search(E.entries(), ["no such thing at all"]), [])


class Pick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.tmp.name}

    def tearDown(self):
        self.tmp.cleanup()

    def test_copies_remembers_and_says_so(self):
        run = Runner("\U0001F407  rabbit\n")
        self.assertEqual(E.pick(run, self.env), 0)
        cmds = [c[0][0] for c in run.calls]
        self.assertEqual(cmds, ["fuzzel", "wl-copy", "notify-send"])
        self.assertEqual(run.calls[1][0], ["wl-copy", "--", "\U0001F407"])
        self.assertEqual(E.read_recent(E.state_file(self.env)), ["\U0001F407"])
        run2 = Runner("")
        E.pick(run2, self.env)
        self.assertTrue(run2.menu.startswith("\U0001F407  rabbit\n"))      # picked before: first

    def test_escape_does_nothing(self):
        run = Runner("", launcher_code=1)
        self.assertEqual(E.pick(run, self.env), 0)
        self.assertEqual([c[0][0] for c in run.calls], ["fuzzel"])
        self.assertFalse(os.path.exists(E.state_file(self.env)))

    def test_plain_reason_when_something_is_missing(self):
        self.assertEqual(E.pick(Runner(no_launcher=True), self.env), 1)
        self.assertEqual(E.pick(Runner("x  y", copy_fails=True), self.env), 1)
        self.assertFalse(os.path.exists(E.state_file(self.env)))

    def test_recent_list_is_capped(self):
        path = E.state_file(self.env)
        for c, _ in E.entries()[:E.RECENT_MAX + 10]:
            E.remember(path, c)
        self.assertEqual(len(E.read_recent(path)), E.RECENT_MAX)


class OffByDefault(unittest.TestCase):
    def test_no_key_runs_it(self):
        for name in os.listdir(HYPR):
            with open(os.path.join(HYPR, name), encoding="utf-8") as f:
                self.assertNotIn("yutu-emoji", f.read(), name)


if __name__ == "__main__":
    unittest.main()
