#!/usr/bin/env python3
"""Every tea tool has a short manual page, the built pages are up to date, and each page names exactly the
options its tool's --help names (so the two cannot drift apart). The pages are linted when mandoc or groff
is installed (the CI docs job installs mandoc)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TEA = os.path.dirname(HERE)
BIN = os.path.join(TEA, "bin")
MAN = os.path.join(TEA, "man")
sys.path.insert(0, MAN)
import mkman  # noqa: E402

# Tools whose help lists subcommands with options of their own: each subcommand's --help is read too.
SUBCOMMANDS = {
    "yutu-ai": ["setup", "window", "status", "here", "new", "doctor", "terminal", "link", "unlink", "manual"],
    "yutu-bench": ["summary", "compare", "run", "mark", "diff"],
}
# Words in a help text that look like options but are not the tool's own.
NOT_OPTIONS = {
    "yutu-game": {"--its-options"},
}
UNIVERSAL = {"--help", "--version"}
OPTION = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
PAGE_SECTIONS = ("SYNOPSIS", "COMMANDS", "OPTIONS")


def tools():
    return sorted(f for f in os.listdir(BIN)
                  if os.path.isfile(os.path.join(BIN, f)) and os.access(os.path.join(BIN, f), os.X_OK))


def interpreter(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        first = f.readline()
    return [sys.executable] if "python" in first else ["bash"]


class ManPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.env = dict(os.environ, NO_COLOR="1", HOME=cls.tmp.name, TERM="dumb", COLUMNS="100",
                       XDG_CONFIG_HOME=os.path.join(cls.tmp.name, "config"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def help_text(self, tool, *sub):
        path = os.path.join(BIN, tool)
        r = subprocess.run(interpreter(path) + [path] + list(sub) + ["--help"], capture_output=True, text=True,
                           env=self.env, stdin=subprocess.DEVNULL, timeout=30)
        self.assertEqual(r.returncode, 0, "%s %s --help failed: %s" % (tool, " ".join(sub), r.stderr))
        self.assertTrue(r.stdout.strip(), "%s %s --help printed nothing" % (tool, " ".join(sub)))
        return r.stdout

    def page_source(self, tool):
        with open(os.path.join(MAN, "src", tool + ".md"), encoding="utf-8") as f:
            return f.read()

    def page_sections(self, tool):
        out, current = {}, None
        for line in self.page_source(tool).split("\n"):
            if line.startswith("## "):
                current = line[3:].strip().upper()
                out[current] = ""
            elif current:
                out[current] += line + "\n"
        return out

    def test_every_tool_has_a_page(self):
        missing = [t for t in tools() if not os.path.exists(os.path.join(MAN, "src", t + ".md"))]
        self.assertEqual(missing, [], "write tea/man/src/NAME.md for these, then run: python3 tea/man/mkman.py")
        extra = sorted(f[:-3] for f in os.listdir(os.path.join(MAN, "src")) if f[:-3] not in tools())
        self.assertEqual(extra, [], "pages for tools that do not exist")

    def test_built_pages_are_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(MAN, "mkman.py"), "--check"], capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_every_page_has_the_basic_sections(self):
        for tool in tools():
            sections = self.page_sections(tool)
            self.assertIn("SYNOPSIS", sections, tool)
            self.assertIn("DESCRIPTION", sections, tool)
            self.assertIn("OPTIONS", sections, tool)

    def test_help_and_page_name_the_same_options(self):
        for tool in tools():
            with self.subTest(tool=tool):
                helps = [self.help_text(tool)] + [self.help_text(tool, s) for s in SUBCOMMANDS.get(tool, [])]
                in_help = set(OPTION.findall("\n".join(helps))) - NOT_OPTIONS.get(tool, set()) - UNIVERSAL
                sections = self.page_sections(tool)
                in_page = set(OPTION.findall("\n".join(sections.get(s, "") for s in PAGE_SECTIONS))) - UNIVERSAL
                self.assertEqual(sorted(in_help - in_page), [], "%s: in --help but not in its page" % tool)
                self.assertEqual(sorted(in_page - in_help), [], "%s: in its page but not in --help" % tool)

    def test_every_subcommand_is_in_the_page(self):
        for tool, subs in SUBCOMMANDS.items():
            commands = self.page_sections(tool).get("COMMANDS", "")
            for s in subs:
                self.assertIn("`%s" % s, commands, "%s: subcommand %s has no entry" % (tool, s))

    def test_help_never_acts(self):
        """--help on a tool that systemd runs must print help and change nothing (it used to run the tool)."""
        for tool in ("yutu-firstboot", "yutu-boottime", "yutu-mirrors"):
            path = os.path.join(BIN, tool)
            log = os.path.join(self.tmp.name, tool + ".log")
            env = dict(self.env, YUTU_BOOTTIME_LOG=log, YUTU_BOOTTIME_WAIT="0",
                       YUTU_MIRRORLIST=os.path.join(self.tmp.name, "mirrorlist"), YUTU_REFLECTOR="false",
                       YUTU_MIRRORS_MANUAL=os.path.join(self.tmp.name, "absent"),
                       PATH=os.path.join(self.tmp.name, "no-tools") + ":/usr/bin:/bin")
            r = subprocess.run(["bash", path, "--help"], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(r.returncode, 0, tool)
            self.assertIn(tool, r.stdout)
            self.assertFalse(os.path.exists(log), tool)
            r = subprocess.run(["bash", path, "--bogus"], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(r.returncode, 2, tool)
            self.assertIn("--help", r.stderr)

    def test_converter_escapes(self):
        name, roff = mkman.convert("# x-y - a \\ b\n## OPTIONS\n`--opt`\n: .starts with a dot\n\n    'quoted\n")
        self.assertEqual(name, "x-y")
        self.assertIn("x\\-y \\- a \\e b", roff)
        self.assertIn("\\fB\\-\\-opt\\fR", roff)
        self.assertIn("\\&.starts with a dot", roff)
        self.assertIn("\\&'quoted", roff)
        with self.assertRaises(ValueError):
            mkman.convert("no title\n")

    def mkman(self, *args):
        return subprocess.run([sys.executable, os.path.join(MAN, "mkman.py")] + list(args), capture_output=True,
                              text=True)

    def test_converter_failures_are_clear(self):
        for args, rc, text in ((["--out"], 2, "--out needs a folder"), (["--bogus"], 2, "unknown option --bogus"),
                               (["--out", "/proc/no-such-place"], 1, "cannot write the pages to /proc/no-such-place")):
            r = self.mkman(*args)
            self.assertEqual(r.returncode, rc, args)
            self.assertIn(text, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        bad = os.path.join(MAN, "src", "zz-test-bad.md")
        with open(bad, "w") as f:
            f.write("no title line\n")
        try:
            out = os.path.join(self.tmp.name, "out")
            r = self.mkman("--out", out)
            self.assertEqual(r.returncode, 1)
            self.assertIn("zz-test-bad.md: first line must be", r.stderr)
            self.assertIn("nothing was written", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertFalse(os.path.exists(out))
        finally:
            os.remove(bad)

    def test_pages_lint_clean(self):
        pages = sorted(os.path.join(MAN, "man1", f) for f in os.listdir(os.path.join(MAN, "man1")))
        if shutil.which("mandoc"):
            r = subprocess.run(["mandoc", "-T", "lint", "-W", "warning"] + pages, capture_output=True, text=True)
            self.assertEqual(r.stdout + r.stderr, "", "mandoc found problems")
        elif shutil.which("groff"):
            for p in pages:
                r = subprocess.run(["groff", "-man", "-ww", "-z", p], capture_output=True, text=True)
                self.assertEqual(r.stderr, "", p)
        else:
            self.skipTest("no mandoc or groff here (the CI docs job installs mandoc)")


if __name__ == "__main__":
    unittest.main()
