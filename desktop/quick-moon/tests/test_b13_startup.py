"""Build #13 click test: yutu-quick.service took 52 s from start to ready, the dock 54 s.

The daemon now says READY before it reads any GTK library, and a small thread answers the socket while GTK loads
(quickmoon/early.py). Neither unit waits for anything slow."""

import os
import re
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "lib"))

from quickmoon import early as E  # noqa: E402
from quickmoon import proto as P  # noqa: E402

QUICK_UNIT = os.path.join(ROOT, "systemd", "yutu-quick.service")
DOCK_UNIT = os.path.join(ROOT, "..", "full-moon", "system", "etc", "systemd", "user", "yutu-dock.service")
ORDERING = ("After", "Before", "Wants", "Requires", "Requisite", "BindsTo", "Upholds")
SLOW = ("portal", "graphical-session", "time-sync", "time-set", "network-online", "at-spi", "a11y",
        "default.target")


def unit_lines(path):
    with open(path) as f:
        return [(k, v) for k, v in re.findall(r"^(\w+)=(.*)$", f.read(), re.M)]


class Units(unittest.TestCase):
    def check(self, path):
        lines = unit_lines(path)
        for key, value in lines:
            if key in ORDERING:
                for slow in SLOW:
                    self.assertNotIn(slow, value, "%s waits for %s: %s=%s" % (os.path.basename(path), slow,
                                                                               key, value))
        keys = dict(lines)
        self.assertEqual(keys["Type"], "notify")
        self.assertGreaterEqual(int(keys["TimeoutStartSec"]), 180)
        # PartOf only stops it with the session; it orders nothing.
        self.assertEqual(keys.get("PartOf"), "graphical-session.target")
        return keys

    def test_quick_unit_waits_for_nothing(self):
        keys = self.check(QUICK_UNIT)
        for k in ORDERING:
            self.assertNotIn(k, keys)

    def test_dock_unit_waits_for_nothing_slow(self):
        self.check(DOCK_UNIT)


class ReadyBeforeGtk(unittest.TestCase):
    """Read from the source: the order of the first steps of the daemon."""

    def setUp(self):
        with open(os.path.join(ROOT, "lib", "quickmoon", "app.py"), encoding="utf-8") as f:
            src = f.read()
        self.main = src[src.index("\ndef main():"):src.index("class App(")]
        with open(os.path.join(ROOT, "bin", "yutu-quick"), encoding="utf-8") as f:
            self.launcher = f.read()

    def test_ready_first(self):
        m = self.main
        ready = m.index('P.sd_notify("READY=1")')
        self.assertLess(m.index("P.bind_server()"), ready)
        for later in ("import gi", "load_layer_shell()", "portal_off(", "Gtk", "Adw", "import cairo"):
            self.assertLess(ready, m.index(later), later)

    def test_launcher_loads_no_gtk(self):
        """The launcher used to load gtk4-layer-shell (and with it GTK) before READY."""
        code = "\n".join(l for l in self.launcher.splitlines() if not l.lstrip().startswith("#"))
        for word in ("ctypes", "CDLL", "layer-shell", "import gi"):
            self.assertNotIn(word, code)

    def test_module_imports_are_plain_python(self):
        """Importing quickmoon.app (done before main runs) must not load GTK either."""
        with open(os.path.join(ROOT, "lib", "quickmoon", "app.py"), encoding="utf-8") as f:
            top = [l for l in f if re.match(r"^(import|from) ", l)]
        for line in top:
            self.assertNotRegex(line, r"\b(gi|cairo|ctypes)\b", line)


class Inbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir="/tmp")
        self.env = {"XDG_RUNTIME_DIR": self.tmp}
        self.sock = P.bind_server(self.env)
        self.keys = []
        self.notes = []
        self.inbox = E.EarlyInbox(self.sock, osd=lambda k, h: self.keys.append((k, h)),
                                  notify=lambda: self.notes.append(1))

    def tearDown(self):
        self.sock.close()
        try:
            os.unlink(P.socket_path(self.env))
        except OSError:
            pass

    def send(self, *words):
        self.assertTrue(P.send(words, self.env))

    def test_keys_at_once_panel_kept_notice_once(self):
        self.inbox.start()
        self.send("osd", "volume", "up")
        self.send("panel", "toggle", "wifi")
        self.send("panel", "toggle", "sound")
        for _ in range(200):
            if self.keys and self.inbox.panel == ("panel", "toggle", "sound"):
                break
            time.sleep(0.01)
        self.assertEqual(self.keys, [("volume", "up")])
        self.assertEqual(self.notes, [1])                       # one notice, not one per click
        waiting = self.inbox.stop()
        self.assertFalse(self.inbox._thread.is_alive())          # the thread is gone: nothing while idle
        self.assertEqual(waiting, [("panel", "toggle", "sound")])
        # the main loop owns the socket now: a command sent after stop() waits there for it
        self.send("osd", "caps")
        self.assertEqual(self.sock.recv(P.MAX_BYTES + 1), b"osd caps")
        self.assertEqual(self.keys, [("volume", "up")])

    def test_close_cancels_and_quit_kept(self):
        self.send("panel", "open")
        self.send("panel", "close")
        self.send("reload")
        self.send("not", "a", "command")
        self.inbox.drain()
        self.assertIsNone(self.inbox.panel)
        self.send("quit")
        self.assertEqual(self.inbox.stop(), [("quit",)])          # never started: stop() still drains

    def test_a_failing_key_never_stops_the_start(self):
        inbox = E.EarlyInbox(self.sock, osd=lambda k, h: 1 / 0, notify=lambda: 1 / 0)
        self.send("osd", "mic", "mute")
        self.send("panel", "open", "power")
        inbox.drain()
        self.assertEqual(inbox.stop(), [("panel", "open", "power")])

    def test_notice_words(self):
        ran = []
        E.notify_starting(lambda argv, timeout=None: ran.append(argv))
        self.assertEqual(ran[0][0], "notify-send")
        self.assertIn("Quick settings is starting", ran[0])
        self.assertIn("It opens in a moment.", ran[0])


class StartUpSteps(unittest.TestCase):
    """One timed journal line per start-up step, so the next VM test can say which step holds the time."""

    def test_lines_and_once_only(self):
        from quickmoon import app as A
        out, clock = [], iter([10.5, 12.0, 12.0])
        log = A.StartLog(write=out.append, clock=lambda: next(clock), started=10.0)
        log.step("socket bound")
        log.step("layer-shell loaded", " (not found)")
        log.step("socket bound")                                   # a step is written once
        self.assertEqual(out, [
            "yutu-quick: start-up: socket bound at 10.500 s, 0.500 s after the app started, "
            "0.500 s after the last step\n",
            "yutu-quick: start-up: layer-shell loaded (not found) at 12.000 s, 2.000 s after the app started, "
            "1.500 s after the last step\n"])

    def test_without_a_start_time_and_with_a_broken_stderr(self):
        from quickmoon import app as A

        def broken(_line):
            raise OSError("journal gone")
        log = A.StartLog(write=broken, clock=lambda: 3.0, started=None)
        log.started = None
        log.last = None
        self.assertEqual(log.step("READY sent"), "yutu-quick: start-up: READY sent at 3.000 s\n")

    def test_process_start_reads_proc(self):
        from quickmoon import app as A
        tmp = tempfile.mkdtemp(dir="/tmp")
        path = os.path.join(tmp, "stat")
        ticks = os.sysconf("SC_CLK_TCK")
        fields = ["S"] + ["0"] * 18 + [str(ticks * 7)] + ["0"] * 30     # field 22 (starttime) = 7 s
        with open(path, "w") as f:
            f.write("4242 (yutu quick (x)) " + " ".join(fields))
        self.assertAlmostEqual(A.process_start(path, offset=0.0), 7.0)
        self.assertAlmostEqual(A.process_start(path, offset=2.5), 4.5)     # 2.5 s asleep since boot
        self.assertGreaterEqual(A.boot_offset(), -0.01)
        self.assertIsNone(A.process_start(os.path.join(tmp, "missing")))

    def test_steps_in_order_in_main(self):
        with open(os.path.join(ROOT, "lib", "quickmoon", "app.py"), encoding="utf-8") as f:
            src = f.read()
        order = ["socket bound", "READY sent", "layer-shell loaded", "gi imported", "GTK and Adw init done",
                 "first window built", "panel built", "first panel shown"]
        at = [src.index('steps.step("%s"' % s) for s in order]
        self.assertEqual(at, sorted(at))
        main = src[src.index("\ndef main():"):]
        self.assertLess(main.index('steps.step("socket bound")'), main.index('P.sd_notify("READY=1")\n    steps'))
        self.assertLess(main.index('steps.step("gi imported")'), main.index("if LS is not None and not"))

    def test_journal_name(self):
        self.assertEqual(dict(unit_lines(QUICK_UNIT)).get("SyslogIdentifier"), "yutu-quick")


class PanelSolidFromFirstFrame(unittest.TestCase):
    """Build #13, pictures 07 and 22: the panel was see-through while Hyprland faded it in."""

    def test_panel_layer_has_no_animation(self):
        from quickmoon import app as A
        lua = os.path.join(ROOT, "..", "full-moon", "skel", ".config", "hypr", "yutu-quick.lua")
        with open(lua, encoding="utf-8") as f:
            code = "\n".join(l.split("--")[0] for l in f.read().splitlines())
        blocks = [b for b in re.findall(r"hl\.layer_rule\(\{(.*?)\}\)", code, re.S)
                  if any(re.search(p, A.PANEL_NS) for p in re.findall(r'namespace = "([^"]+)"', b))]
        self.assertTrue(blocks)
        self.assertTrue(any(re.search(r"\bno_anim\s*=\s*true", b) for b in blocks))
        for b in blocks:
            self.assertNotRegex(b, r"\b(animation|opacity|blur)\s*=")
        from quickmoon import theme as T
        self.assertEqual(T.PANEL_ALPHA, 1.0)


if __name__ == "__main__":
    unittest.main()
