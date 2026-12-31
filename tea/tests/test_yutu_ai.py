#!/usr/bin/env python3
"""Tests for yutu-ai with a fake HOME. Runs anywhere (including macOS):
    python3 tea/tests/test_yutu_ai.py
The real installer is never downloaded or run: every outside command goes
through a fake runner that records it."""

import configparser
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-ai")
SKEL = os.path.join(HERE, "..", "..", "desktop", "full-moon", "skel", ".config", "yutu", "ai")
DESKTOP = os.path.join(HERE, "..", "..", "desktop", "moon-mirror", "share", "applications",
                       "org.yutu.AiCode.desktop")

DOCK = os.path.join(HERE, "..", "..", "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-dock")


def load():
    loader = importlib.machinery.SourceFileLoader("yutu_ai", SCRIPT)
    spec = importlib.util.spec_from_loader("yutu_ai", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


AI = load()


class Result:
    def __init__(self, returncode=0, stdout=""):
        self.returncode, self.stdout = returncode, stdout


class FakeRun:
    """Records commands. Never runs anything."""
    def __init__(self, rc=0, stdout="", make_file=True):
        self.calls, self.rc, self.stdout, self.make_file = [], rc, stdout, make_file

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        if self.make_file and "-o" in argv:          # pretend curl wrote the script
            with open(argv[argv.index("-o") + 1], "w") as f:
                f.write("echo fake\n")
        return Result(self.rc, self.stdout)


def which_from(names):
    return lambda name, path=None: ("/usr/bin/" + name) if name in names else None


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="yutu-ai-test-")
        self.env = {"HOME": self.home, "PATH": "/usr/bin", "YUTU_AI_SKEL": SKEL}
        self.out = []

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def say(self, *a):
        self.out.append(" ".join(str(x) for x in a))

    def claude_md(self):
        return os.path.join(self.home, ".claude", "CLAUDE.md")


class TestNamesAndPaths(FakeHome):
    def test_project_names(self):
        for good in ("demo", "my-app", "App_2", "v1.0"):
            self.assertTrue(AI.valid_project_name(good), good)
        for bad in ("", "../x", "a/b", ".hidden", "-x", "a..b", "x" * 65, "a b", "$(rm)", "~x"):
            self.assertFalse(AI.valid_project_name(bad), bad)

    def test_dirs_follow_env(self):
        self.assertEqual(AI.ai_dir(self.env), os.path.join(self.home, ".config", "yutu", "ai"))
        env = dict(self.env, XDG_CONFIG_HOME="/tmp/x", CLAUDE_CONFIG_DIR="/tmp/c")
        self.assertEqual(AI.ai_dir(env), "/tmp/x/yutu/ai")
        self.assertEqual(AI.assistant_config_dir(env), "/tmp/c")
        env = dict(self.env, XDG_CONFIG_HOME="relative")      # ignored, not absolute
        self.assertEqual(AI.ai_dir(env), os.path.join(self.home, ".config", "yutu", "ai"))

    def test_import_path(self):
        p = os.path.join(self.home, ".config", "yutu", "ai", "AGENTS.md")
        self.assertEqual(AI.import_path(p, self.env), "@~/.config/yutu/ai/AGENTS.md")
        self.assertEqual(AI.import_path("/opt/my docs/A.md", self.env), "@/opt/my\\ docs/A.md")


class TestBlock(unittest.TestCase):
    BLOCK = AI.BLOCK_BEGIN + "\nx\n" + AI.BLOCK_END + "\n"

    def test_add_to_empty_and_idempotent(self):
        t = AI.add_block("", self.BLOCK)
        self.assertEqual(t, self.BLOCK)
        self.assertEqual(AI.add_block(t, self.BLOCK), t)

    def test_keeps_user_text_and_replaces_old_block(self):
        user = "# mine\nbe brief"
        t = AI.add_block(user, self.BLOCK)
        self.assertTrue(t.startswith("# mine\nbe brief\n\n"))
        newer = AI.BLOCK_BEGIN + "\ny\n" + AI.BLOCK_END + "\n"
        t2 = AI.add_block(t + "more of mine\n", newer)
        self.assertIn("\ny\n", t2)
        self.assertNotIn("\nx\n", t2)
        self.assertIn("more of mine", t2)
        self.assertEqual(t2.count(AI.BLOCK_BEGIN), 1)

    def test_remove_round_trip(self):
        user = "# mine\nbe brief\n"
        self.assertEqual(AI.remove_block(AI.add_block(user, self.BLOCK)), user)
        self.assertEqual(AI.remove_block(user), user)


class TestLink(FakeHome):
    def test_link_fresh_home(self):
        lines = AI.link(self.env)
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".config/yutu/ai/AGENTS.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".config/yutu/ai/commands.json")))
        with open(self.claude_md()) as f:
            text = f.read()
        self.assertIn("@~/.config/yutu/ai/AGENTS.md", text)
        self.assertTrue(AI.is_linked(self.env))
        self.assertTrue(any("linked" in l for l in lines))
        self.assertFalse(os.path.exists(self.claude_md() + ".yutu-backup"))   # nothing to back up
        self.assertIn("already linked", AI.link(self.env)[-1])

    def test_link_keeps_existing_and_backs_up_once(self):
        os.makedirs(os.path.dirname(self.claude_md()))
        with open(self.claude_md(), "w") as f:
            f.write("# my rules\n")
        AI.link(self.env)
        with open(self.claude_md() + ".yutu-backup") as f:
            self.assertEqual(f.read(), "# my rules\n")
        with open(self.claude_md()) as f:
            self.assertTrue(f.read().startswith("# my rules\n"))
        AI.unlink(self.env)
        with open(self.claude_md()) as f:
            self.assertEqual(f.read(), "# my rules\n")

    def test_unlink_removes_file_we_made(self):
        AI.link(self.env)
        AI.unlink(self.env)
        self.assertFalse(os.path.exists(self.claude_md()))
        self.assertIn("nothing to do", AI.unlink(self.env)[0])

    def test_settings_file_that_is_not_utf8_is_left_alone(self):
        os.makedirs(os.path.dirname(self.claude_md()))
        raw = b"# r\xe8gles\n"                                  # Latin-1 text from another editor
        with open(self.claude_md(), "wb") as f:
            f.write(raw)
        for action in ("link", "unlink"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(AI.main([action], env=self.env), 1, action)
            self.assertIn("is not plain UTF-8 text, so yutu-ai will not change it", err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
        with open(self.claude_md(), "rb") as f:
            self.assertEqual(f.read(), raw)                      # not a byte changed
        self.assertFalse(os.path.exists(self.claude_md() + ".yutu-backup"))
        self.assertFalse(AI.is_linked(self.env))                 # status still answers
        with contextlib.redirect_stdout(io.StringIO()):
            AI.main(["status"], env=self.env)

    def test_settings_path_that_is_a_folder(self):
        os.makedirs(self.claude_md())
        for action in ("link", "unlink"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(AI.main([action], env=self.env), 1, action)
            self.assertIn("is a folder, not a file", err.getvalue())

    def test_remove_still_removes_when_the_settings_file_cannot_be_changed(self):
        os.makedirs(os.path.dirname(self.claude_md()))
        with open(self.claude_md(), "wb") as f:
            f.write(b"\xff\xfe")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            AI.remove_assistant(self.env)                        # does not raise
        self.assertIn("removed, but the Yutu block stays in the settings file", err.getvalue())

    def test_unlink_that_cannot_write_is_a_clear_error(self):
        AI.link(self.env)
        with open(self.claude_md(), "a") as f:
            f.write("# my own line\n")
        from unittest import mock
        err = io.StringIO()
        with mock.patch.object(AI, "write_atomic", side_effect=PermissionError(13, "Permission denied",
                                                                                self.claude_md())), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(AI.main(["unlink"], env=self.env), 1)
        self.assertEqual(err.getvalue().strip(), "yutu-ai: %s: permission denied" % self.claude_md())

    def test_user_manual_not_overwritten_unless_refresh(self):
        d = AI.ai_dir(self.env)
        os.makedirs(d)
        with open(os.path.join(d, "AGENTS.md"), "w") as f:
            f.write("my edits")
        AI.link(self.env)
        with open(os.path.join(d, "AGENTS.md")) as f:
            self.assertEqual(f.read(), "my edits")
        AI.link(self.env, refresh=True)
        with open(os.path.join(d, "AGENTS.md.bak")) as f:
            self.assertEqual(f.read(), "my edits")
        with open(os.path.join(d, "AGENTS.md")) as f:
            self.assertIn("moonmirror", f.read())


class TestNewProject(FakeHome):
    def test_python_project(self):
        run = FakeRun()
        path, notes = AI.new_project("demo", "python", env=self.env, run=run, which=which_from({"git"}))
        self.assertEqual(path, os.path.join(self.home, "Projects", "demo"))
        for f in ("main.py", "README.md", ".gitignore", "AGENTS.md", "CLAUDE.md"):
            self.assertTrue(os.path.isfile(os.path.join(path, f)), f)
        self.assertEqual(run.calls, [["/usr/bin/git", "init", "-q", "-b", "main", path]])
        with open(os.path.join(path, "CLAUDE.md")) as f:
            self.assertEqual(f.read(), "@AGENTS.md\n")
        with open(os.path.join(path, ".gitignore")) as f:
            self.assertIn(".venv/", f.read())
        with open(os.path.join(path, "main.py")) as f:
            compile(f.read(), "main.py", "exec")

    def test_kinds_and_modes(self):
        for kind in AI.PROJECT_KINDS:
            files = AI.starter_files("x", kind)
            self.assertIn("AGENTS.md", files)
        self.assertEqual(AI.starter_files("x", "shell")["main.sh"][1], 0o755)
        self.assertIn("index.html", AI.starter_files("x", "web"))
        self.assertEqual(set(AI.starter_files("x", "empty")), {"README.md", ".gitignore", "AGENTS.md", "CLAUDE.md"})

    def test_refuses_bad_names_and_nonempty(self):
        with self.assertRaises(ValueError):
            AI.new_project("../evil", env=self.env, run=FakeRun(), which=which_from(set()))
        with self.assertRaises(ValueError):
            AI.new_project("ok", "rust", env=self.env, run=FakeRun(), which=which_from(set()))
        os.makedirs(os.path.join(self.home, "Projects", "busy"))
        open(os.path.join(self.home, "Projects", "busy", "f"), "w").close()
        with self.assertRaises(FileExistsError):
            AI.new_project("busy", env=self.env, run=FakeRun(), which=which_from(set()))

    def test_without_git(self):
        run = FakeRun()
        _, notes = AI.new_project("nogit", env=self.env, run=run, which=which_from(set()))
        self.assertEqual(run.calls, [])
        self.assertIn("not installed", notes[0])

    @unittest.skipUnless(shutil.which("git"), "git not installed")
    def test_real_git_init(self):
        import subprocess
        path, _ = AI.new_project("realgit", env=self.env, run=subprocess.run)
        self.assertTrue(os.path.isdir(os.path.join(path, ".git")))


class TestSetup(FakeHome):
    def base(self, **kw):
        args = dict(env=self.env, out=self.say, which=which_from({"curl", "bash"}),
                    is_tty=True, euid=1000, machine="x86_64")
        args.update(kw)
        return args

    def test_no_means_nothing_runs(self):
        for answer in ("no", "", "y", "YES please", "sure"):
            run = FakeRun()
            rc = AI.setup(run=run, ask=lambda _p, a=answer: a, **self.base())
            self.assertEqual(rc, 1, answer)
            self.assertEqual(run.calls, [], answer)
        self.assertFalse(os.path.exists(self.claude_md()))

    def test_eof_cancels(self):
        def eof(_p):
            raise EOFError
        run = FakeRun()
        self.assertEqual(AI.setup(run=run, ask=eof, **self.base()), 1)
        self.assertEqual(run.calls, [])

    def test_yes_downloads_then_runs_official_installer(self):
        run = FakeRun()
        rc = AI.setup(run=run, ask=lambda _p: " Yes ", **self.base())
        self.assertEqual(rc, 0)
        curl, bash = run.calls
        self.assertEqual(curl[0], "/usr/bin/curl")
        self.assertEqual(curl[-1], "https://claude.ai/install.sh")
        self.assertIn("=https", curl)
        self.assertEqual(bash[0], "/usr/bin/bash")
        self.assertEqual(bash[1], curl[curl.index("-o") + 1])
        self.assertFalse(os.path.exists(bash[1]))          # temp script cleaned up
        self.assertTrue(AI.is_linked(self.env))
        self.assertFalse(any("sudo" in a for c in run.calls for a in c))

    def test_failed_download_does_not_run_bash(self):
        run = FakeRun(rc=22, make_file=False)
        self.assertEqual(AI.setup(run=run, ask=lambda _p: "yes", **self.base()), 1)
        self.assertEqual(len(run.calls), 1)

    def test_refusals_before_asking(self):
        def never(_p):
            raise AssertionError("must not ask")
        cases = (dict(euid=0), dict(machine="i686"), dict(which=which_from({"bash"})), dict(is_tty=False))
        for c in cases:
            run = FakeRun()
            self.assertEqual(AI.setup(run=run, ask=never, **self.base(**c)), 1, c)
            self.assertEqual(run.calls, [], c)

    def test_dry_run(self):
        run = FakeRun()
        rc = AI.setup(run=run, ask=lambda _p: "yes", dry_run=True, **self.base())
        self.assertEqual(rc, 0)
        self.assertEqual(run.calls, [])
        self.assertFalse(os.path.exists(self.claude_md()))

    def test_already_installed_skips_installer(self):
        run = FakeRun(stdout="9.9.9 (Claude Code)\n")
        rc = AI.setup(run=run, ask=lambda _p: "yes", **self.base(which=which_from({"curl", "bash", "claude"})))
        self.assertEqual(rc, 0)
        self.assertEqual(run.calls, [["/usr/bin/claude", "--version"]])
        self.assertTrue(any("already installed" in l for l in self.out))


class TestHereAndTerminal(FakeHome):
    def test_terminal_argv(self):
        self.assertEqual(AI.terminal_argv("kitty", "/p", ["/c"]), ["kitty", "--class", "org.yutu.AiCode", "--directory", "/p", "--title", "Yutu AI", "/c"])
        self.assertEqual(AI.terminal_argv("foot", "/p", ["/c"])[:4], ["foot", "--app-id=org.yutu.AiCode", "--working-directory=/p", "--title=Yutu AI"])
        self.assertEqual(AI.terminal_argv("alacritty", "/p", ["/c", "x"])[-3:], ["-e", "/c", "x"])
        with self.assertRaises(ValueError):
            AI.terminal_argv("sh -c", "/p", ["/c"])

    def test_window_opens_projects(self):
        seen = []
        rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty"}),
                     popen=lambda argv, **kw: seen.append((argv, kw)), out=self.say, is_tty=True)
        self.assertEqual(rc, 0)
        proj = os.path.join(self.home, "Projects")
        self.assertTrue(os.path.isdir(proj))
        argv, kw = seen[0]
        self.assertEqual(argv, ["kitty", "--class", "org.yutu.AiCode", "--directory", proj, "--title", "Yutu AI", "/usr/bin/claude"])
        self.assertTrue(kw["start_new_session"])

    def test_window_without_assistant_offers_setup(self):
        seen = []
        AI.here(None, window=True, env=self.env, which=which_from({"kitty", "yutu-ai"}),
                popen=lambda argv, **kw: seen.append(argv), out=self.say, is_tty=False)
        self.assertEqual(seen[0][-2:], ["/usr/bin/yutu-ai", "setup"])

    def _window(self, proc, notified):
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append((summary, body)) or True
        try:
            return AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty"}),
                           popen=lambda argv, **kw: proc, out=self.say, is_tty=False, wait=0.01)
        finally:
            AI.notify = orig

    def test_window_that_cannot_start_is_reported(self):
        class Dies:
            def wait(self, timeout=None):
                return 1
        notified = []
        self.assertEqual(self._window(Dies(), notified), 1)
        self.assertEqual(notified[0][0], "AI Code could not open its window.")

    def test_window_still_running_is_success(self):
        import subprocess

        class Runs:
            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("kitty", timeout)
        notified = []
        self.assertEqual(self._window(Runs(), notified), 0)
        self.assertEqual(notified, [])

    def test_window_that_ended_well_is_success(self):
        class Quick:
            def wait(self, timeout=None):
                return 0
        notified = []
        self.assertEqual(self._window(Quick(), notified), 0)
        self.assertEqual(notified, [])

    def test_terminal_missing_at_start_is_reported(self):
        def boom(argv, **kw):
            raise FileNotFoundError(argv[0])
        notified = []
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append(summary) or True
        try:
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty"}),
                         popen=boom, out=self.say, is_tty=False, wait=0.01)
        finally:
            AI.notify = orig
        self.assertEqual(rc, 1)
        self.assertEqual(notified, ["AI Code could not open its window."])

    def test_real_short_lived_terminal(self):
        """A real child that fails at once (like a terminal without OpenGL) is noticed within the wait."""
        import subprocess
        import sys
        notified = []
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append(summary) or True
        try:
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty"}),
                         popen=lambda argv, **kw: subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"],
                                                                   **kw),
                         out=self.say, is_tty=False, wait=5)
        finally:
            AI.notify = orig
        self.assertEqual(rc, 1)
        self.assertEqual(len(notified), 1)

    def test_graphics_3d_ok(self):
        tmp = tempfile.mkdtemp()
        try:
            cmdline_file = os.path.join(tmp, "cmdline")
            with open(cmdline_file, "w") as f:
                f.write("archisobasedir=yutu quiet splash\n")
            self.assertTrue(AI.graphics_3d_ok(cmdline_file, "x", find=lambda p: ["/dev/dri/renderD128"]))
            self.assertFalse(AI.graphics_3d_ok(cmdline_file, "x", find=lambda p: []))         # no render device
            with open(cmdline_file, "w") as f:
                f.write("archisobasedir=yutu nomodeset quiet\n")                  # the safe start
            self.assertFalse(AI.graphics_3d_ok(cmdline_file, "x", find=lambda p: ["/dev/dri/renderD128"]))
            self.assertTrue(AI.graphics_3d_ok(os.path.join(tmp, "none"), "x", find=lambda p: ["r"]))
        finally:
            shutil.rmtree(tmp)

    def test_terminal_order_puts_foot_first_always(self):
        """Build #14: with a render device but no 3D, kitty was tried first and drew a blank window for up to
        3 s. foot is first whatever the graphics; kitty only when foot is missing."""
        allt = which_from({"kitty", "foot", "alacritty"})
        self.assertEqual(AI.terminal_order(allt, gl_ok=True), ["foot", "kitty", "alacritty"])
        self.assertEqual(AI.terminal_order(allt, gl_ok=False), ["foot", "kitty", "alacritty"])
        self.assertEqual(AI.find_terminal(which_from({"kitty", "foot"}), gl_ok=True), "foot")
        self.assertEqual(AI.find_terminal(which_from({"kitty"}), gl_ok=True), "kitty")
        self.assertEqual(AI.find_terminal(which_from({"kitty"}), gl_ok=False), "kitty")
        self.assertIsNone(AI.find_terminal(which_from(set()), gl_ok=True))

    def test_foot_quits_then_kitty_opens_with_the_same_app_id(self):
        """The fallback still works the other way round: when foot quits at once, kitty opens AI Code, silently."""
        import subprocess

        class Dies:
            def wait(self, timeout=None):
                return 1

        class Runs:
            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("foot", timeout)
        seen, notified = [], []
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append(summary) or True
        try:
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty", "foot"}),
                         popen=lambda argv, **kw: seen.append(argv) or (Dies() if argv[0] == "foot" else Runs()),
                         out=self.say, is_tty=False, wait=0.01, gl_ok=True)
        finally:
            AI.notify = orig
        self.assertEqual(rc, 0)
        self.assertEqual([a[0] for a in seen], ["foot", "kitty"])
        self.assertIn("--app-id=org.yutu.AiCode", seen[0])
        self.assertEqual(seen[1][:3], ["kitty", "--class", "org.yutu.AiCode"])
        self.assertEqual(seen[1][-1], "/usr/bin/claude")
        self.assertEqual(notified, [])

    def test_foot_is_tried_first_with_or_without_3d(self):
        for gl in (True, False):
            seen = []
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty", "foot"}),
                         popen=lambda argv, **kw: seen.append(argv), out=self.say, is_tty=False, gl_ok=gl)
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen), 1, gl)
            self.assertEqual(seen[0][:2], ["foot", "--app-id=org.yutu.AiCode"])

    def test_all_terminals_fail_one_lasting_notice(self):
        class Dies:
            def wait(self, timeout=None):
                return 1
        seen, notified = [], []
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append((summary, body, kw)) or True
        try:
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude", "kitty", "foot"}),
                         popen=lambda argv, **kw: seen.append(argv) or Dies(), out=self.say, is_tty=False,
                         wait=0.01, gl_ok=True)
        finally:
            AI.notify = orig
        self.assertEqual(rc, 1)
        self.assertEqual(len(seen), 2)
        self.assertEqual(len(notified), 1)
        self.assertTrue(notified[0][2].get("urgent"))

    def test_no_terminal_at_all_is_notified(self):
        notified = []
        orig = AI.notify
        AI.notify = lambda summary, body="", which=None, run=None, **kw: notified.append(body) or True
        try:
            rc = AI.here(None, window=True, env=self.env, which=which_from({"claude"}), out=self.say,
                         is_tty=False, gl_ok=True)
        finally:
            AI.notify = orig
        self.assertEqual(rc, 1)
        self.assertIn("foot", notified[0])

    def test_plain_terminal_keeps_its_own_class(self):
        seen = []
        rc = AI.open_plain_terminal(None, self.env, which=which_from({"kitty", "foot"}),
                                    popen=lambda argv, **kw: seen.append(argv), gl_ok=True)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [["foot", "--working-directory=" + self.home]])
        seen.clear()
        AI.open_plain_terminal(None, self.env, which=which_from({"kitty", "foot"}),
                               popen=lambda argv, **kw: seen.append(argv), gl_ok=False)
        self.assertEqual(seen, [["foot", "--working-directory=" + self.home]])
        seen.clear()
        AI.open_plain_terminal(None, self.env, which=which_from({"kitty"}),
                               popen=lambda argv, **kw: seen.append(argv), gl_ok=True)
        self.assertEqual(seen, [["kitty", "--directory", self.home]])
        self.assertEqual(AI.terminal_argv("alacritty", "/p", [], title=None, app_id=None), ["alacritty", "--working-directory", "/p"])
        self.assertEqual(AI.terminal_argv("foot", "/p", ["d"], title=None, hold=True)[-2:], ["--hold", "d"])

    def test_urgent_notice_stays(self):
        seen = []
        AI.notify("x", "y", which=which_from({"notify-send"}), run=lambda argv, **kw: seen.append(argv),
                  urgent=True)
        self.assertIn("--urgency=critical", seen[0])
        self.assertIn("--expire-time=0", seen[0])
        self.assertEqual(seen[0][-2:], ["x", "y"])

    def test_notify_without_tool(self):
        self.assertFalse(AI.notify("x", "y", which=which_from(set())))
        seen = []
        self.assertTrue(AI.notify("x", "y", which=which_from({"notify-send"}),
                                  run=lambda argv, **kw: seen.append(argv)))
        self.assertEqual(seen[0][0], "/usr/bin/notify-send")
        self.assertEqual(seen[0][-2:], ["x", "y"])

    def test_in_terminal_execs_with_extra_args(self):
        seen = []
        cwd = os.getcwd()
        try:
            rc = AI.here(self.home, extra=["--continue"], env=self.env, which=which_from({"claude"}),
                         execv=lambda p, a: seen.append((p, a)), out=self.say, is_tty=True)
            self.assertEqual(os.path.realpath(os.getcwd()), os.path.realpath(self.home))
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [("/usr/bin/claude", ["/usr/bin/claude", "--continue"])])

    def test_missing_folder(self):
        self.assertEqual(AI.here(os.path.join(self.home, "nope"), env=self.env, which=which_from({"claude"}),
                                 out=self.say, is_tty=True), 1)

    def test_finds_local_bin_launcher(self):
        lb = os.path.join(self.home, ".local", "bin")
        os.makedirs(lb)
        p = os.path.join(lb, "claude")
        with open(p, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(p, 0o755)
        self.assertEqual(AI.find_assistant(self.env, which_from(set())), p)


class TestSetupWindowParts(FakeHome):
    """D27: the first click on AI Code opens a small window, not a terminal page that asks for typed words."""

    def pretend_installed(self):
        launcher, program = AI.own_install(self.env)
        os.makedirs(os.path.dirname(launcher), exist_ok=True)
        os.makedirs(os.path.join(program, "versions"), exist_ok=True)
        with open(launcher, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(launcher, 0o755)
        return launcher, program

    def state(self, **kw):
        args = dict(env=self.env, which=which_from({"curl", "bash"}), live=False, euid=1000, machine="x86_64")
        args.update(kw)
        return AI.window_state(**args)

    def test_agreement_sentences_are_the_terminal_pages_own(self):
        page = " ".join((AI.SETUP_TEXT % {"name": "", "url": "", "docs": "", "prog": ""}).split())
        page = page.replace("type yes", "press Install").replace(" * ", " ")
        for note in AI.WINDOW_NOTES:
            self.assertIn(note, page)
        self.assertIn(AI.INSTALL_URL, " ".join(AI.WINDOW_STEPS))

    def test_first_view_offers_install_and_cancel(self):
        v = AI.window_view(self.state())
        self.assertEqual((v["main"], v["leave"], v["remove"]), (("install", "Install", True), "Cancel", False))
        self.assertTrue(v["explain"])
        self.assertFalse(v["live"])
        self.assertTrue(AI.window_view(self.state(live=True))["live"])

    def test_view_when_installed_offers_open_and_remove(self):
        self.pretend_installed()
        v = AI.window_view(self.state())
        self.assertEqual((v["main"], v["leave"], v["remove"]), (("open", "Open", True), "Close", True))
        self.assertFalse(v["explain"])

    def test_a_copy_from_elsewhere_is_not_offered_for_removal(self):
        v = AI.window_view(self.state(which=which_from({"claude"})))
        self.assertEqual((v["main"][0], v["remove"]), ("open", False))

    def test_what_stops_an_install_is_said_in_plain_words(self):
        for kw in (dict(euid=0), dict(machine="i686"), dict(which=which_from({"bash"}))):
            v = AI.window_view(self.state(**kw))
            self.assertTrue(v["problem"], kw)
            self.assertFalse(v["main"][2], kw)
        self.assertIn("(curl)", v["problem"])

    def test_no_commands_to_type_in_the_window(self):
        shown = list(AI.WINDOW_STEPS + AI.WINDOW_NOTES) + [AI.WINDOW_INTRO, AI.WINDOW_LIVE, AI.WINDOW_READY,
                                                             AI.WINDOW_LATER]
        shown += list(AI.JOB_TEXT.values()) + list(AI.PROBLEM_TEXT.values())
        for text in shown:
            for word in ("sudo", "pacman", "rm -", "yutu-ai", "type yes", "~/", "bash"):
                self.assertNotIn(word, text)

    def test_install_job(self):
        run = FakeRun()

        def installer(argv, **kw):
            if argv[0].endswith("bash"):
                self.pretend_installed()
            return run(argv, **kw)
        self.assertEqual(AI.window_job("install", self.env, installer, which_from({"curl", "bash"})), "installed")
        self.assertEqual([c[0] for c in run.calls], ["/usr/bin/curl", "/usr/bin/bash"])
        self.assertTrue(AI.is_linked(self.env))

    def test_install_job_failures_are_told_apart(self):
        which = which_from({"curl", "bash"})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(AI.window_job("install", self.env, FakeRun(rc=6, make_file=False), which), "download")
            self.assertEqual(AI.window_job("install", self.env,
                                           lambda a, **k: FakeRun(rc=int(a[0].endswith("bash")))(a), which),
                             "installer")
        self.assertEqual(AI.window_job("install", self.env, FakeRun(), which), "not found")
        self.assertFalse(AI.is_linked(self.env))
        self.pretend_installed()
        env = dict(self.env, YUTU_AI_SKEL=os.path.join(self.home, "none"))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(AI.window_job("install", env, FakeRun(), which), "no manual")

    def test_installer_that_ends_badly_after_adding_it(self):
        """The window says "ready" when the assistant is there, so the sentence under it must fit that."""
        which = which_from({"curl", "bash"})
        for cancel, key in ((False, "installer late"), (True, "stopped late")):
            launcher, _program = AI.own_install(self.env)
            self.assertFalse(os.path.lexists(launcher))

            class Run(FakeRun):
                cancelled = False

                def __call__(run, argv, **kw):
                    r = super().__call__(argv, **kw)
                    if argv[0].endswith("bash"):
                        self.pretend_installed()
                        run.cancelled, r.returncode = cancel, 1
                    return r
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(AI.window_job("install", self.env, Run(), which), key)
            self.assertEqual(AI.window_view(self.state())["main"][0], "open")
            self.assertNotIn("try again", AI.JOB_TEXT[key])
            self.assertTrue(AI.is_linked(self.env))
            self.assertTrue(os.path.isfile(AI.remove_entry(self.env)))
            AI.remove_assistant(self.env)

    def test_the_way_back_to_remove(self):
        entry = AI.remove_entry(self.env)
        AI.add_remove_entry(self.env)
        self.assertFalse(os.path.exists(entry))                     # nothing to remove, no entry
        launcher, _program = self.pretend_installed()
        self.assertNotIn(AI.WINDOW_LATER, AI.window_view(self.state())["text"])     # not there: not promised
        AI.add_remove_entry(self.env)
        self.assertIn(AI.WINDOW_LATER, AI.window_view(self.state())["text"])
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        cp.read(entry, encoding="utf-8")
        e = cp["Desktop Entry"]
        self.assertIn('"%s"' % e["Name"], AI.WINDOW_LATER)
        self.assertEqual((e["Exec"], e["TryExec"], e["Terminal"]), ("yutu-ai window", launcher, "false"))
        self.assertEqual(AI.build_parser().parse_args(e["Exec"].split()[1:]).action, "window")
        AI.remove_assistant(self.env)
        self.assertFalse(os.path.lexists(entry))

    def test_all_apps_shows_the_entry_only_while_there_is_something_to_remove(self):
        """Read by the desktop's own menu code, the way All apps does it."""
        sys.path.insert(0, DOCK)
        self.addCleanup(sys.path.remove, DOCK)
        from yutudock import apps as dock
        folder = os.path.dirname(AI.remove_entry(self.env))
        self.assertIn(folder, dock.app_dirs(self.env))
        launcher, _program = self.pretend_installed()
        AI.add_remove_entry(self.env)

        def names():
            return [a.name for a in dock.grid_apps(dock.scan(self.env, [folder]), which=which_from({"yutu-ai"}))]
        self.assertEqual(names(), [AI.REMOVE_NAME])
        os.unlink(launcher)
        self.assertEqual(names(), [])

    def test_no_entry_when_the_folder_cannot_be_written(self):
        self.pretend_installed()
        env = dict(self.env, XDG_DATA_HOME=os.path.join(self.home, "file"))
        open(env["XDG_DATA_HOME"], "w").close()
        with contextlib.redirect_stderr(io.StringIO()):
            AI.add_remove_entry(env)
        self.assertNotIn(AI.WINDOW_LATER, AI.window_view(self.state(env=env))["text"])

    def test_remove_job_keeps_what_is_the_persons(self):
        launcher, program = self.pretend_installed()
        AI.link(self.env)
        with open(os.path.join(self.home, ".claude", "history"), "w") as f:
            f.write("mine")
        other = os.path.join(self.home, ".local", "bin", "other")
        open(other, "w").close()
        self.assertEqual(AI.window_job("remove", self.env, which=which_from(set())), "removed")
        self.assertFalse(os.path.lexists(launcher) or os.path.lexists(program))
        self.assertFalse(AI.is_linked(self.env))
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".claude", "history")))
        self.assertTrue(os.path.isfile(other))
        self.assertEqual(AI.window_job("remove", self.env, which=which_from(set())), "removed")    # nothing left

    def test_remove_never_follows_a_link(self):
        _launcher, program = AI.own_install(self.env)
        target = os.path.join(self.home, "target")
        os.makedirs(target)
        os.makedirs(os.path.dirname(program))
        os.symlink(target, program)
        AI.remove_assistant(self.env)
        self.assertFalse(os.path.lexists(program))
        self.assertTrue(os.path.isdir(target))
        with self.assertRaises(OSError):
            AI.remove_assistant({"HOME": "relative"})

    def test_remove_is_honest_about_another_copy(self):
        self.pretend_installed()
        self.assertEqual(AI.window_job("remove", self.env, which=which_from({"claude"})), "other copy")

    def test_runner_stops_the_command_and_starts_no_other(self):
        run = AI.JobRunner()
        self.assertEqual(run([sys.executable, "-c", "raise SystemExit(3)"], check=False).returncode, 3)
        self.assertEqual(run(["/nonexistent/program"]).returncode, 127)
        codes = []
        t = threading.Thread(target=lambda: codes.append(
            run([sys.executable, "-c", "import time; time.sleep(60)"]).returncode))
        t.start()
        for _ in range(500):
            if run._proc is not None:
                break
            time.sleep(0.01)
        run.cancel()
        t.join(20)
        self.assertFalse(t.is_alive())
        self.assertEqual(codes, [1])
        self.assertEqual(run([sys.executable, "-c", "raise SystemExit(0)"]).returncode, 1)

    def test_stopped_job(self):
        run = AI.JobRunner()
        run.cancel()
        self.assertEqual(AI.window_job("install", self.env, run, which_from({"curl", "bash"})), "stopped")


# ---- a stand-in for the window library: enough to press the buttons. It cannot prove that the real library
# has these calls or how the window looks; that is for the test machine.
class Thing:
    def __init__(self, *_a, **kw):
        self.props, self.kids, self.calls = dict(kw), [], {}

    def __getattr__(self, name):
        if name.startswith("set_"):
            return lambda *v: self.props.__setitem__(name[4:], v[0])
        if name.startswith("__") or not name.split("_")[0] in ("add", "append", "present", "grab"):
            raise AttributeError(name)
        return lambda *a: self.kids.extend(a)

    def connect(self, signal, fn):
        self.calls[signal] = fn

    def press(self):
        if not (self.props.get("sensitive", True) and self.props.get("visible", True)):
            raise AssertionError("this button cannot be pressed: %r" % self.props)
        self.calls["clicked"](self)

    def close(self):
        self.closed = True
        self.calls["close-request"](self)


class FakeApp:
    last = None

    def __init__(self, **kw):
        self.props = kw

    def get_active_window(self):
        return FakeApp.last

    def run(self, _argv):
        self.do_activate()
        self.do_activate()                 # a second click on the icon
        return 0


class Names:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (Thing,), {})


class Enum:
    def __getattr__(self, name):
        return Enum()


class TestSetupWindow(FakeHome):
    """The window itself, on the stand-in: every button once."""

    def setUp(self):
        super().setUp()
        self.idle, self.dialogs, self.windows = [], [], []
        test = self
        self.pretend_installed = lambda: TestSetupWindowParts.pretend_installed(self)

        class Window(Thing):
            def __init__(self, **kw):
                super().__init__(**kw)
                test.windows.append(self)
                FakeApp.last = self

        class Dialog(Thing):
            def present(self, _parent):
                test.dialogs.append(self)
        gtk = Names(init_check=lambda: True, Orientation=Enum(), PolicyType=Enum(), Align=Enum())
        adw = Names(ApplicationWindow=Window, AlertDialog=Dialog, Application=FakeApp, ResponseAppearance=Enum())
        glib = types.SimpleNamespace(idle_add=self.idle.append, SOURCE_REMOVE=False)
        repo = types.ModuleType("gi.repository")
        repo.Gtk, repo.Adw, repo.GLib, repo.Gio = gtk, adw, glib, Names(ApplicationFlags=Enum())
        gi = types.ModuleType("gi")
        gi.require_version, gi.repository = (lambda *_a: None), repo
        self.gtk = gtk
        saved = {n: sys.modules.get(n) for n in ("gi", "gi.repository")}
        sys.modules.update({"gi": gi, "gi.repository": repo})
        keep = {n: getattr(AI, n) for n in ("setup_problem", "window_job", "LIVE_MARK", "find_assistant")}
        FakeApp.last = None

        def back():
            for n, m in saved.items():
                if m is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = m
            for n, v in keep.items():
                setattr(AI, n, v)
        self.addCleanup(back)
        AI.setup_problem = lambda *a, **k: ""
        AI.LIVE_MARK = os.path.join(self.home, "none")
        real_find = AI.find_assistant
        AI.find_assistant = lambda env=None, which=None: real_find(env, which_from(set()))   # never this computer's

    def open(self):
        self.assertEqual(AI.run_window(self.env), 0)
        self.assertEqual(len(self.windows), 1)              # the second click made no second window
        return self.windows[0]

    def finish(self, win):
        for _ in range(500):
            if self.idle:
                break
            time.sleep(0.01)
        self.idle.pop(0)()
        self.assertEqual(win.busy, "")

    def test_nothing_happens_before_install_is_pressed(self):
        jobs = []
        AI.window_job = lambda *a: jobs.append(a) or "stopped"
        win = self.open()
        self.assertEqual(win.main_btn.props["label"], "Install")
        self.assertFalse(win.spinner.props["visible"])
        win.leave_btn.press()
        self.assertTrue(win.closed)
        self.assertEqual(jobs, [])
        self.assertFalse(os.path.exists(self.claude_md()))

    def test_install_then_remove(self):
        def job(what, _env, _run):
            if what == "install":
                self.pretend_installed()
                return "installed"
            AI.remove_assistant(self.env)
            return "removed"
        AI.window_job = job
        win = self.open()
        win.main_btn.press()
        self.assertFalse(win.main_btn.props["sensitive"])
        self.assertTrue(win.spinner.props["visible"])
        self.assertEqual(win.leave_btn.props["label"], "Cancel")
        self.finish(win)
        self.assertEqual(win.status.props["label"], AI.JOB_TEXT["installed"])
        self.assertEqual(win.main_btn.props["label"], "Open")
        win.remove_btn.press()
        self.assertEqual(win.busy, "")                                       # it asks first
        self.dialogs[0].calls["response"](None, "cancel")
        self.assertEqual(win.busy, "")
        self.dialogs[0].calls["response"](None, "remove")
        self.finish(win)
        self.assertEqual(win.status.props["label"], AI.JOB_TEXT["removed"])
        self.assertEqual(win.main_btn.props["label"], "Install")

    def test_cancel_and_close_stop_the_job(self):
        for how in ("cancel", "close"):
            self.windows.clear()
            FakeApp.last = None
            go = threading.Event()
            AI.window_job = lambda _w, _e, run: go.wait(20) and ("stopped" if run.cancelled else "installed")
            win = self.open()
            win.main_btn.press()
            runner = win.runner
            win.leave_btn.press() if how == "cancel" else win.close()
            self.assertTrue(runner.cancelled)
            go.set()
            self.finish(win)
            self.assertEqual(win.status.props["label"], AI.JOB_TEXT["stopped"])

    def test_a_crash_in_a_job_does_not_leave_the_window_busy(self):
        def job(*_a):
            raise ValueError("made up")
        AI.window_job = job
        win = self.open()
        with contextlib.redirect_stderr(io.StringIO()):
            win.main_btn.press()
            self.finish(win)
        self.assertEqual(win.status.props["label"], AI.JOB_TEXT["broken"])
        self.assertTrue(win.main_btn.props["sensitive"])

    def test_no_screen(self):
        self.gtk.init_check = lambda: False
        with self.assertRaises(RuntimeError):
            AI.run_window(self.env)


class TestFirstClick(FakeHome):
    def test_first_click_opens_the_window_and_no_terminal(self):
        shown, seen = [], []
        rc = AI.here(None, window=True, env=self.env, which=which_from({"foot", "yutu-ai"}), out=self.say,
                     popen=lambda argv, **kw: seen.append(argv), is_tty=False,
                     setup_window=lambda env: shown.append(env) or 0)
        self.assertEqual((rc, shown, seen), (0, [self.env], []))

    def test_terminal_page_only_when_no_window_can_be_shown(self):
        for error in (ImportError("x"), ValueError("x"), RuntimeError("x")):
            def broken(_env, e=error):
                raise e
            seen = []
            rc = AI.here(None, window=True, env=self.env, which=which_from({"foot", "yutu-ai"}), out=self.say,
                         popen=lambda argv, **kw: seen.append(argv), is_tty=False, setup_window=broken)
            self.assertEqual(rc, 0)
            self.assertEqual(seen[0][-2:], ["/usr/bin/yutu-ai", "setup"])

    def test_once_installed_the_assistant_opens(self):
        def never(_env):
            raise AssertionError("must not show the set-up")
        seen = []
        AI.here(None, window=True, env=self.env, which=which_from({"foot", "claude"}), out=self.say,
                popen=lambda argv, **kw: seen.append(argv), is_tty=False, setup_window=never)
        self.assertEqual(seen[0][-1], "/usr/bin/claude")

    def test_opening_an_older_set_up_adds_the_way_back_to_remove(self):
        TestSetupWindowParts.pretend_installed(self)
        AI.here(None, window=True, env=self.env, which=which_from({"foot"}), out=self.say,
                popen=lambda argv, **kw: None, is_tty=False)
        self.assertTrue(os.path.isfile(AI.remove_entry(self.env)))

    def test_the_command_line_uses_the_window(self):
        orig = AI.here
        got = {}
        AI.here = lambda *a, **kw: got.update(kw) or 0
        try:
            AI.main(["here", "--window"], env=self.env)
        finally:
            AI.here = orig
        self.assertIs(got["setup_window"], AI.run_window)


class TestDoctorAndCli(FakeHome):
    def test_doctor(self):
        rep = AI.doctor_report(which_from({"git", "python3", "gcc", "make", "rg"}))
        bad = {r["tool"] for r in rep if not r["ok"]}
        self.assertIn("build tools", bad)                     # pkg-config missing
        self.assertNotIn("git", bad)
        hint = AI.install_hint(rep)
        self.assertTrue(hint.startswith("sudo pacman -S --needed "))
        self.assertIn("base-devel", hint)
        self.assertNotIn("ripgrep", hint)
        self.assertEqual(AI.install_hint(AI.doctor_report(lambda n, path=None: "/x")), "")

    def test_parser(self):
        p = AI.build_parser()
        a = p.parse_args(["new", "demo", "--kind", "web"])
        self.assertEqual((a.action, a.name, a.kind), ("new", "demo", "web"))
        self.assertTrue(p.parse_args(["doctor", "--window"]).window)
        self.assertEqual(p.parse_args(["terminal"]).action, "terminal")
        a = p.parse_args(["here", "--window"])
        self.assertTrue(a.window)
        self.assertIsNone(a.folder)
        a = p.parse_args(["here", "/tmp", "--", "--continue"])
        self.assertEqual(a.folder, "/tmp")
        self.assertIn("--continue", a.extra)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                p.parse_args(["new", "demo", "--kind", "rust"])

    def test_cli_new_and_manual(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = AI.main(["new", "cli-demo", "--kind", "empty", "--in", self.home], env=self.env)
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "cli-demo", "README.md")))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(AI.main(["new", "../x"], env=self.env), 2)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(AI.main(["manual", "--json"], env=self.env), 0)
        self.assertEqual(json.loads(buf.getvalue())["format"], "yutu-ai-commands")


class TestShippedFiles(unittest.TestCase):
    def test_manual_and_commands(self):
        with open(os.path.join(SKEL, "AGENTS.md")) as f:
            text = f.read()
        self.assertLess(len(text.splitlines()), 200)        # memory docs: keep under 200 lines
        for word in ("moonmirror set", "moonmirror save", "snapper", "gongfu --revert --apply", "Never weaken security"):
            self.assertIn(word, text)
        with open(os.path.join(SKEL, "commands.json")) as f:
            data = json.load(f)
        tools = {c["tool"] for c in data["commands"]}
        self.assertTrue({"moonmirror", "gongfu", "moonphase", "tieguanyin", "snapper"} <= tools)
        for c in data["commands"]:
            self.assertIsInstance(c["run"], list)
            if c["needs_root"]:
                self.assertTrue(c["changes"], c)

    def test_desktop_file(self):
        with open(DESKTOP) as f:
            text = f.read()
        self.assertIn("Exec=yutu-ai here --window", text)
        self.assertIn("Terminal=false", text)


if __name__ == "__main__":
    unittest.main()
