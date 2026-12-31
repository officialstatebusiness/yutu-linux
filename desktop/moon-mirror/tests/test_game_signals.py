"""Game mode must be undone however a game run ends: stop signals, Ctrl+C, a crash, a killed wrapper.

The real `moonmirror game run` with a temporary HOME and an empty PATH (no helper programs), and a tiny
python child as the game. Nothing outside the temporary folder is touched."""

import contextlib
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "lib"))

from moonmirror import game as G  # noqa: E402

# The wrapper gets the signal settings of a fresh login, whatever the test runner itself ignores.
WRAPPER = """
import os, runpy, signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.signal(signal.SIGHUP, signal.SIG_DFL)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""

# The game and a helper it starts (same process group): each notes the stop signals it gets, then ends.
GAME = """
import os, signal, subprocess, sys, time
box, role = sys.argv[1], sys.argv[2]
got = []
for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(s, lambda n, f: got.append(n))
def note(name, text):
    with open(os.path.join(box, name + ".tmp"), "w") as f:
        f.write(text)
    os.replace(os.path.join(box, name + ".tmp"), os.path.join(box, name))
if role == "game":
    subprocess.Popen([sys.executable, sys.argv[0], box, "helper"] if sys.argv[0] != "-c"
                     else [sys.executable, "-c", os.environ["FAKE_GAME"], box, "helper"])
note(role + ".pid", str(os.getpid()))
end = time.time() + 30
while not got and time.time() < end:
    time.sleep(0.02)
time.sleep(0.3)                                    # "saving": a second signal would be noted too
note(role + ".got", " ".join(str(int(n)) for n in got))
"""


class Run(unittest.TestCase):
    def setUp(self):
        self.box = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.box, True)
        os.makedirs(os.path.join(self.box, "run"))
        os.makedirs(os.path.join(self.box, "no-programs"))
        self.env = {"HOME": self.box, "XDG_RUNTIME_DIR": os.path.join(self.box, "run"),
                    "PATH": os.path.join(self.box, "no-programs"),
                    "MOONMIRROR_SHARE": os.path.join(ROOT, "share"), "FAKE_GAME": GAME}
        self.addCleanup(self.end_game)

    def argv(self, *game):
        return [sys.executable, "-c", WRAPPER, os.path.join(ROOT, "bin", "moonmirror"),
                "game", "run", "--", sys.executable, "-c", *game]

    def read(self, name):
        try:
            with open(os.path.join(self.box, name)) as f:
                return f.read()
        except OSError:
            return None

    def wait_for(self, name):
        end = time.time() + 15
        while time.time() < end:
            text = self.read(name)
            if text is not None:
                return text
            time.sleep(0.02)
        self.fail("the game never wrote " + name)

    def end_game(self):
        for name in ("game.pid", "helper.pid"):      # only what this test started, if a failure left it
            pid = self.read(name)
            if pid and self.read(name[:-3] + "got") is None:
                with contextlib.suppress(OSError):
                    os.kill(int(pid), signal.SIGKILL)

    def active(self):
        return G.read_state(self.env)["active"]

    def start(self):
        p = subprocess.Popen(self.argv(GAME, self.box, "game"), env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        self.addCleanup(p.stderr.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.wait_for("game.pid")
        self.wait_for("helper.pid")
        self.assertTrue(self.active())
        return p

    def stop_with(self, sig):
        p = self.start()
        p.send_signal(sig)                           # to the wrapper alone, as a store app or systemd may
        p.wait(timeout=15)
        self.assertEqual(p.returncode, 128 + sig)
        self.assertEqual(self.read("game.got"), str(int(sig)))       # the wrapper waited for the game
        self.assertEqual(self.wait_for("helper.got"), str(int(sig)))
        self.assertFalse(self.active())
        err = p.stderr.read().decode()
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_sigterm(self):
        self.stop_with(signal.SIGTERM)

    def test_sighup(self):
        self.stop_with(signal.SIGHUP)

    def test_sigint(self):
        self.stop_with(signal.SIGINT)

    def test_ctrl_c_at_a_terminal(self):
        argv = self.argv(GAME, self.box, "game")
        pid, tty = pty.fork()
        if pid == 0:
            os.execve(argv[0], argv, self.env)
        self.addCleanup(os.close, tty)
        out, status = b"", None
        try:
            self.wait_for("game.pid")
            self.wait_for("helper.pid")
            os.write(tty, b"\x03")
            end = time.time() + 15
            while status is None and time.time() < end:
                if select.select([tty], [], [], 0.02)[0]:
                    try:
                        out += os.read(tty, 4096)
                    except OSError:                  # Linux: the other end has closed
                        time.sleep(0.02)
                done, st = os.waitpid(pid, os.WNOHANG)
                if done:
                    status = st
            while select.select([tty], [], [], 0)[0]:
                try:
                    more = os.read(tty, 4096)
                except OSError:
                    break
                if not more:
                    break
                out += more
        finally:
            if status is None:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        text = out.decode("utf-8", "replace")
        self.assertNotIn("Traceback", text)
        self.assertTrue(os.WIFEXITED(status), status)
        self.assertEqual(os.WEXITSTATUS(status), 130, text)
        # once from the terminal, not a second time from the wrapper
        self.assertEqual(self.read("game.got"), str(int(signal.SIGINT)))
        self.assertIn("Ctrl+C", text)
        self.assertFalse(self.active())

    def test_a_crash_is_128_plus_the_signal(self):
        crash = "import os, resource, signal; resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); " \
                "os.kill(os.getpid(), signal.SIGSEGV)"
        r = subprocess.run(self.argv(crash), env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=30, check=False)
        self.assertEqual(r.returncode, 139, r.stderr)
        self.assertIn("SIGSEGV", r.stderr)
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertFalse(self.active())

    def test_an_ordinary_end_keeps_the_games_status(self):
        r = subprocess.run(self.argv("raise SystemExit(3)"), env=self.env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
        self.assertFalse(self.active())

    def watch(self, events):
        """Run the watcher against a stand-in desktop: `events` is what each wait sees (b"" = nothing for
        as long as asked), then the desktop quits. The clock moves only while the watcher waits."""
        clock = [1000.0]
        queue = list(events)

        class Desktop:
            def connect(self, path):
                pass

            def recv(self, size):
                return queue.pop(0) if queue else b""

            def close(self):
                pass

        def wait(socks, _w, _x, timeout):
            if queue and not queue[0]:
                queue.pop(0)
                clock[0] += timeout
                return [], [], []
            clock[0] += 5                            # the next event comes five seconds later
            return socks, [], []

        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(G, "hypr_socket", lambda environ=None: self.box), \
                mock.patch.object(G.socket, "socket", lambda *a: Desktop()), \
                mock.patch.object(G.select, "select", wait), \
                mock.patch.object(G.time, "monotonic", lambda: clock[0]):
            self.assertEqual(G.watch(), 0)

    def killed_wrapper(self):
        p = self.start()
        p.kill()                                     # SIGKILL: the wrapper cannot clean up
        p.wait(timeout=15)
        self.assertTrue(self.active())

    def test_killed_wrapper_on_a_quiet_desktop(self):
        self.killed_wrapper()
        self.watch([b""])
        self.assertFalse(self.active())

    def test_killed_wrapper_on_a_busy_desktop(self):
        self.killed_wrapper()
        self.watch([b"activewindow>>kitty,shell\n"] * 24)       # two minutes, never a quiet one
        self.assertFalse(self.active())


if __name__ == "__main__":
    unittest.main()
