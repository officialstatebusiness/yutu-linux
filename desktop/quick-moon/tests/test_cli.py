"""Protocol, command line, worker, Hyprland add-on and unit file tests."""

import io
import os
import re
import socket
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, HERE)

from quickmoon import app as A  # noqa: E402  (imports no GTK at module level)
from quickmoon import cli  # noqa: E402
from quickmoon import proto as P  # noqa: E402
from quickmoon.worker import Worker  # noqa: E402
from fakes import FakeRunner  # noqa: E402

LUA = os.path.join(ROOT, "..", "full-moon", "skel", ".config", "hypr", "yutu-quick.lua")
UNIT = os.path.join(ROOT, "systemd", "yutu-quick.service")


def short_tmp():
    """AF_UNIX paths are limited to ~104 bytes (macOS) / 108 (Linux)."""
    d = tempfile.mkdtemp()
    if len(d) > 60:
        d = tempfile.mkdtemp(dir="/tmp")
    return d


class Grammar(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(P.parse(["panel"]), ("panel", "toggle"))
        self.assertEqual(P.parse(["OSD", "volume", "up"]), ("osd", "volume", "up"))
        self.assertEqual(P.parse(["osd", "caps"]), ("osd", "caps"))
        self.assertEqual(P.parse(["osd", "mic", "mute"]), ("osd", "mic", "mute"))

    def test_sections(self):
        for sec in P.SECTIONS:
            self.assertEqual(P.parse(["panel", "open", sec]), ("panel", "open", sec))
            self.assertEqual(P.parse(["panel", "toggle", sec]), ("panel", "toggle", sec))
            self.assertEqual(P.decode(("panel open %s" % sec).encode()), ("panel", "open", sec))
        self.assertEqual(P.parse(["panel", "open", "Network"]), ("panel", "open", "wifi"))
        self.assertEqual(P.parse(["panel", "open", "battery"]), ("panel", "open", "power"))
        self.assertIsNone(P.parse(["panel", "close", "wifi"]))
        self.assertIsNone(P.parse(["panel", "open", "wifi", "now"]))
        self.assertEqual(P.parse(["panel", "toggle", "session"]), ("panel", "toggle", "session"))
        self.assertEqual(set(P.SECTIONS), set(A.SECTION_PAGES))
        out = io.StringIO()
        cli.usage(out)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        for sec in P.SECTIONS:
            self.assertIn(sec, out.getvalue())
            self.assertTrue("| `%s` |" % sec in readme, "README.md lists %s" % sec)

    def test_section_without_app_starts_it(self):
        tries = []
        run = FakeRunner({("systemctl",): (0, "")})
        rc = cli.main(["panel", "open", "bluetooth"], run=run, send=lambda c: tries.append(c) or len(tries) > 1)
        self.assertEqual(rc, 0)
        self.assertEqual(tries[-1], ("panel", "open", "bluetooth"))

    def test_invalid(self):
        for words in (["osd", "volume"], ["osd", "volume", "up", "now"], ["osd", "caps", "on"], ["rm", "-rf"],
                      ["panel", "open", "x"], [], ["osd", "brightness", "mute"]):
            self.assertIsNone(P.parse(words), words)

    def test_decode(self):
        self.assertEqual(P.decode(b"osd volume down"), ("osd", "volume", "down"))
        self.assertIsNone(P.decode(b"x" * 200))
        self.assertIsNone(P.decode("osd volume up é".encode("utf-8")))


class Socket(unittest.TestCase):
    def setUp(self):
        self.dir = short_tmp()
        self.env = {"XDG_RUNTIME_DIR": self.dir}

    def test_round_trip_and_single_instance(self):
        self.assertFalse(P.send(("panel", "open"), self.env))      # nobody listening yet
        srv = P.bind_server(self.env)
        try:
            self.assertEqual(os.stat(P.socket_dir(self.env)).st_mode & 0o777, 0o700)
            self.assertIsNone(P.bind_server(self.env))             # a second copy refuses to start
            self.assertTrue(P.send(("osd", "volume", "up"), self.env))
            srv.settimeout(1)
            self.assertEqual(P.decode(srv.recv(P.MAX_BYTES + 1)), ("osd", "volume", "up"))
        finally:
            srv.close()
        # the socket file is left behind by a crash: the next start replaces it
        srv2 = P.bind_server(self.env)
        self.assertIsNotNone(srv2)
        srv2.close()

    def test_sd_notify(self):
        path = os.path.join(self.dir, "notify")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        s.bind(path)
        s.settimeout(1)
        try:
            self.assertTrue(P.sd_notify("READY=1", {"NOTIFY_SOCKET": path}))
            self.assertEqual(s.recv(64), b"READY=1")
        finally:
            s.close()
        self.assertFalse(P.sd_notify("READY=1", {}))


class Cli(unittest.TestCase):
    def test_sends_when_running(self):
        sent = []
        run = FakeRunner()
        self.assertEqual(cli.main(["osd", "volume", "up"], run=run, send=lambda c: sent.append(c) or True), 0)
        self.assertEqual(sent, [("osd", "volume", "up")])
        self.assertEqual(run.calls, [])                       # the app does the work

    def test_osd_without_app_still_changes_volume(self):
        run = FakeRunner({("wpctl",): (0, "Volume: 0.50\n"), ("systemctl",): (0, "")})
        self.assertEqual(cli.main(["osd", "volume", "down"], run=run, send=lambda c: False), 0)
        self.assertIn(("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"), run.calls)
        self.assertEqual(run.ran("systemctl")[0], ("systemctl", "--user", "start", "--no-block", "yutu-quick.service"))

    def test_panel_starts_app_then_retries(self):
        tries = []
        run = FakeRunner({("systemctl",): (0, "")})
        rc = cli.main(["panel", "toggle"], run=run, send=lambda c: tries.append(c) or len(tries) > 1)
        self.assertEqual(rc, 0)
        self.assertEqual(len(tries), 2)
        self.assertEqual(run.ran("systemctl")[0], ("systemctl", "--user", "start", "yutu-quick.service"))

    def test_close_without_app_is_quiet(self):
        run = FakeRunner()
        self.assertEqual(cli.main(["panel", "close"], run=run, send=lambda c: False), 0)
        self.assertEqual(run.calls, [])

    def test_bad_command(self):
        self.assertEqual(cli.main(["osd", "volume", "loud"], run=FakeRunner(), send=lambda c: True), 2)


class OsdView(unittest.TestCase):
    def test_views(self):
        self.assertEqual(A.osd_view({"kind": "volume", "level": 40, "muted": False}), (("volume", 40, False), 40, "40", False))
        self.assertEqual(A.osd_view({"kind": "volume", "level": 40, "muted": True})[2], "Muted")
        self.assertEqual(A.osd_view({"kind": "caps", "on": True})[1:3], (None, "Caps Lock on"))
        self.assertEqual(A.osd_view({"kind": "mic", "muted": True})[2], "Microphone off")
        self.assertIn(A.date_text(0).split(" ")[0], ("Thursday", "Wednesday"))

    def test_ui_text_rules(self):
        # DESIGN 2.8: no em dashes, no exclamation marks in UI strings
        with open(os.path.join(ROOT, "lib", "quickmoon", "app.py"), encoding="utf-8") as f:
            src = f.read()
        strings = re.findall(r'"([^"\n]*)"', src)
        for s in strings:
            self.assertNotIn("—", s)
            self.assertNotIn("!", s.replace("!=", ""))


class Workers(unittest.TestCase):
    def test_order_and_coalescing(self):
        got, done = [], threading.Event()
        gate = threading.Event()
        w = Worker("test", lambda fn, res: fn(res))
        w.submit(lambda: gate.wait(2) and "first", got.append)
        for v in range(5):
            w.submit(lambda v=v: v, got.append, key="slider")        # only the last waiting one survives
        w.submit(lambda: "last", lambda r: (got.append(r), done.set()))
        gate.set()
        self.assertTrue(done.wait(2))
        self.assertEqual(got, ["first", 4, "last"])
        w.stop()

    def test_error_does_not_kill_thread(self):
        done = threading.Event()
        w = Worker("test", lambda fn, res: fn(res))
        w.submit(lambda: 1 / 0)
        w.submit(lambda: "ok", lambda r: done.set())
        self.assertTrue(done.wait(2))
        w.stop()


class HyprlandAddon(unittest.TestCase):
    """No Lua on this Mac: structural checks against the 0.57 API used elsewhere in the repo."""

    def setUp(self):
        with open(LUA, encoding="utf-8") as f:
            self.src = f.read()
        self.code = "\n".join(self.strip_comment(l) for l in self.src.splitlines())

    @staticmethod
    def strip_comment(line):
        """Drop a Lua -- comment, but not a -- inside a "string" (e.g. systemctl --user)."""
        quoted = False
        for i, ch in enumerate(line):
            if ch == '"' and (i == 0 or line[i - 1] != "\\"):
                quoted = not quoted
            elif not quoted and line.startswith("--", i):
                return line[:i]
        return line

    def test_balanced(self):
        for a, b in ("()", "{}", "[]"):
            self.assertEqual(self.code.count(a), self.code.count(b), a + b)
        self.assertEqual(len(re.findall(r"\bfunction\b", self.code)) + len(re.findall(r"\bfor\b", self.code)),
                         len(re.findall(r"\bend\b", self.code)))
        self.assertEqual(self.code.count('"') % 2, 0)

    def test_only_known_api(self):
        used = set(re.findall(r"\bhl\.([a-z_.]+)\(", self.code))
        self.assertLessEqual(used, {"bind", "unbind", "dsp.exec_cmd", "layer_rule", "on", "exec_cmd"})  # brandlint: ok (compositor API name)

    def test_rebinds_what_it_unbinds(self):
        unbound = re.findall(r'hl\.unbind\("([^"]+)"\)', self.code)
        listed = re.findall(r'"(XF86[A-Za-z]+)"', self.code.split("hl.bind(")[0])
        bound = re.findall(r'hl\.bind\("([^"]+)"', self.code)
        for k in listed + unbound:
            self.assertIn(k, bound)
        for k in ("XF86AudioRaiseVolume", "XF86AudioLowerVolume", "XF86AudioMute", "XF86AudioMicMute",
                  "XF86MonBrightnessUp", "XF86MonBrightnessDown", "SUPER + S", "Caps_Lock"):
            self.assertIn(k, bound)

    def test_commands_parse(self):
        for args in re.findall(r'quick\("([^"]+)"', self.code) + re.findall(r'"yutu-quick ([a-z ]+)"', self.code):
            self.assertIsNotNone(P.parse(args.split()), args)

    def test_panel_not_blurred_or_faded(self):
        """The opaque panel gets no blur and no opacity/alpha rule; the pill keeps its glass."""
        for block in re.findall(r"hl\.layer_rule\(\{(.*?)\}\)", self.code, re.S):
            pats = re.findall(r'namespace = "([^"]+)"', block)
            if any(re.search(p, A.PANEL_NS) for p in pats):
                for key in ("blur", "opacity", "ignore_alpha", "xray"):
                    self.assertIsNone(re.search(r"\b%s\s*=" % key, block), key)
        self.assertTrue(any(re.search(p, A.OSD_NS) and "blur" in b
                            for b in re.findall(r"hl\.layer_rule\(\{(.*?)\}\)", self.code, re.S)
                            for p in re.findall(r'namespace = "([^"]+)"', b)))

    def test_namespaces_match_app(self):
        for ns in (A.PANEL_NS, A.OSD_NS, A.CATCHER_NS):
            self.assertTrue(any(re.search(pat, ns) for pat in re.findall(r'namespace = "([^"]+)"', self.code)), ns)


class Unit(unittest.TestCase):
    def test_service(self):
        with open(UNIT) as f:
            text = f.read()
        self.assertIn("Type=notify", text)
        self.assertIn("ExecStart=/usr/local/bin/yutu-quick daemon", text)
        self.assertIn("MemoryMax=", text)


if __name__ == "__main__":
    unittest.main()
