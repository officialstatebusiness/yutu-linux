#!/usr/bin/env python3
"""Tests for the Yutu login screen (no GTK needed; runs on macOS too):
    python3 desktop/full-moon/tests/test_yutu_greeter.py

Covers: greetd socket framing, the login state machine, users, sessions, settings, clock text,
the CSS (token values, colour names, contrast) and yutu-greeter-session's fallback logic (fake
cage / tuigreet). The GTK window itself is only checked by eye (yutu-greeter --demo) or in a VM.
"""

import json
import os
import re
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM = os.path.join(HERE, "..", "system")
LIB = os.path.join(SYSTEM, "usr", "local", "lib", "yutu-greeter")
SHARE = os.path.join(SYSTEM, "usr", "local", "share", "yutu-greeter")
WRAPPER = os.path.join(SYSTEM, "usr", "local", "bin", "yutu-greeter-session")
UI = os.path.join(LIB, "yutu_greeter", "ui.py")
MOON_MIRROR_LIB = os.path.join(HERE, "..", "..", "moon-mirror", "lib")
sys.path.insert(0, LIB)

from yutu_greeter import core  # noqa: E402


# ---------------------------------------------------------------- greetd socket

class FakeGreetdServer(threading.Thread):
    """Answers each request from a script of replies and records what it got."""

    def __init__(self, path, replies):
        super().__init__(daemon=True)
        self.path, self.replies, self.got = path, list(replies), []
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(1)

    def run(self):
        conn, _ = self.srv.accept()
        with conn:
            for reply in self.replies:
                head = b""
                while len(head) < 4:
                    head += conn.recv(4 - len(head))
                (n,) = struct.unpack("=I", head)
                body = b""
                while len(body) < n:
                    body += conn.recv(n - len(body))
                self.got.append(json.loads(body.decode("utf-8")))
                data = json.dumps(reply).encode("utf-8")
                conn.sendall(struct.pack("=I", len(data)) + data)


class GreetdSocketTest(unittest.TestCase):
    def test_framing_and_requests(self):
        d = tempfile.mkdtemp(prefix="g", dir="/tmp")   # AF_UNIX paths must stay short on macOS
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "s")
        srv = FakeGreetdServer(path, [
            {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "},
            {"type": "success"},
            {"type": "success"},
        ])
        srv.start()
        g = core.Greetd(path)
        login = core.Login(g)
        self.assertEqual(login.begin("sofia"), {"show": "secret", "prompt": "Password: "})
        self.assertEqual(login.answer("pässwörd"), {"show": "ready"})
        self.assertEqual(login.start(["start-hyprland"], ["XDG_SESSION_TYPE=wayland"]), {"show": "started"})
        g.close()
        srv.join(5)
        srv.srv.close()
        self.assertEqual(srv.got, [
            {"type": "create_session", "username": "sofia"},
            {"type": "post_auth_message_response", "response": "pässwörd"},
            {"type": "start_session", "cmd": ["start-hyprland"], "env": ["XDG_SESSION_TYPE=wayland"]},
        ])

    def test_no_socket_env(self):
        old = os.environ.pop("GREETD_SOCK", None)
        try:
            with self.assertRaises(core.GreetdError):
                core.Greetd()
        finally:
            if old is not None:
                os.environ["GREETD_SOCK"] = old


# ---------------------------------------------------------------- login state machine

class Scripted:
    """greetd stand-in that plays back replies and records calls."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def _next(self, call):
        self.calls.append(call)
        return self.replies.pop(0) if self.replies else {"type": "success"}

    def create_session(self, u):
        return self._next(("create", u))

    def answer(self, r):
        return self._next(("answer", r))

    def start_session(self, cmd, env):
        return self._next(("start", cmd))

    def cancel_session(self):
        self.calls.append(("cancel",))
        return {"type": "success"}


class LoginTest(unittest.TestCase):
    def test_demo_password(self):
        login = core.Login(core.DemoGreetd())
        self.assertEqual(login.begin("me")["show"], "secret")
        bad = login.answer("nope")
        self.assertEqual(bad, {"show": "failed", "auth": True, "text": "Wrong password. Try again."})
        self.assertFalse(login.active)              # session cancelled so a new one can start
        self.assertEqual(login.begin("me")["show"], "secret")
        self.assertEqual(login.answer("demo"), {"show": "ready"})
        self.assertEqual(login.start(["x"], [])["show"], "started")

    def test_passwordless_account_waits_for_click(self):
        g = core.DemoGreetd(passwordless=["yutu"])
        login = core.Login(g)
        self.assertEqual(login.begin("yutu"), {"show": "ready"})
        self.assertIsNone(g.started)                # nothing starts without the person pressing Log in

    def test_info_and_error_messages_are_answered_with_null(self):
        g = Scripted([
            {"type": "auth_message", "auth_message_type": "info", "auth_message": "Place your finger\n"},
            {"type": "auth_message", "auth_message_type": "error", "auth_message": "Account locked for 10 minutes"},
            {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "},
        ])
        step = core.Login(g).begin("me")
        self.assertEqual(step["show"], "note")
        self.assertEqual(step["text"], "Place your finger")
        self.assertFalse(step["error"])
        self.assertEqual(step["then"]["show"], "note")
        self.assertTrue(step["then"]["error"])
        self.assertEqual(step["then"]["then"], {"show": "secret", "prompt": "Password: "})
        self.assertEqual(g.calls, [("create", "me"), ("answer", None), ("answer", None)])

    def test_switching_user_cancels_first(self):
        g = Scripted([{"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}] * 2)
        login = core.Login(g)
        login.begin("a")
        login.begin("b")
        self.assertEqual(g.calls, [("create", "a"), ("cancel",), ("create", "b")])

    def test_visible_prompt_and_errors(self):
        g = Scripted([{"type": "auth_message", "auth_message_type": "visible", "auth_message": "Code:"},
                      {"type": "error", "error_type": "error", "description": "pam_open_session failed"}])
        journal = []
        login = core.Login(g, log=journal.append)
        self.assertEqual(login.begin("me"), {"show": "visible", "prompt": "Code:"})
        step = login.answer("123")
        self.assertEqual(step["show"], "failed")
        self.assertFalse(step["auth"])
        self.assertEqual(step["text"], "Could not log in. Try again, or restart the computer.")
        self.assertEqual(journal, ["login failed: pam_open_session failed"])   # the detail is kept, off the screen

    def test_start_failure(self):
        g = Scripted([{"type": "success"}, {"type": "error", "error_type": "error", "description": "x"}])
        journal = []
        login = core.Login(g, log=journal.append)
        login.begin("me")
        step = login.start(["nope"], [])
        self.assertEqual(step["show"], "failed")
        self.assertIn("pick another session", step["text"])
        self.assertEqual(journal, ["session did not start: x"])

    def test_password_prompt_detection(self):
        for p in ("Password: ", "password", "Password for sofia:", "sofia's password: ", ""):
            self.assertTrue(core.is_password_prompt(p), p)
        for p in ("Verification code:", "New password: ", "Retype new password:", "Current password:"):
            self.assertFalse(core.is_password_prompt(p), p)


# ---------------------------------------------------------------- users, avatars, sessions

class UsersTest(unittest.TestCase):
    def test_list_users(self):
        entries = [
            ("root", "x", 0, 0, "", "/root", "/bin/bash"),
            ("greeter", "x", 964, 964, "", "/", "/usr/bin/nologin"),
            ("sofia", "x", 1000, 1000, "Sofia D,,,", "/home/sofia", "/bin/bash"),
            ("svc", "x", 1001, 1001, "", "/srv", "/usr/bin/nologin"),
            ("ana", "x", 1002, 1002, "", "/home/ana", "/usr/bin/zsh"),
            ("nobody", "x", 65534, 65534, "", "/", "/usr/bin/nologin"),
        ]
        users = core.list_users(entries, (1000, 60000))
        self.assertEqual([u.name for u in users], ["sofia", "ana"])
        self.assertEqual(users[0].label, "Sofia D")
        self.assertEqual(users[1].label, "ana")
        self.assertEqual(users[1].initial, "A")

    def test_uid_range_from_login_defs(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "login.defs")
        with open(p, "w") as fh:
            fh.write("# x\nUID_MIN\t\t\t 2000\nUID_MAX 3000\n")
        self.assertEqual(core.read_uid_range(p), (2000, 3000))
        self.assertEqual(core.read_uid_range(os.path.join(d, "missing")), (1000, 60000))

    def test_avatar(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        icons, home = os.path.join(d, "icons"), os.path.join(d, "home")
        os.makedirs(icons)
        os.makedirs(home)
        u = core.User("sofia", "", home, 1000)
        self.assertIsNone(core.avatar_path(u, (icons,)))
        with open(os.path.join(home, ".face"), "wb") as fh:
            fh.write(b"png")
        self.assertEqual(core.avatar_path(u, (icons,)), os.path.join(home, ".face"))
        with open(os.path.join(icons, "sofia"), "wb") as fh:
            fh.write(b"png")
        self.assertEqual(core.avatar_path(u, (icons,)), os.path.join(icons, "sofia"))


class SessionsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def entry(self, name, body):
        with open(os.path.join(self.d, name), "w") as fh:
            fh.write(body)

    def test_list_sessions(self):
        self.entry("hyprland.desktop", "[Desktop Entry]\nName=Hyprland\nExec=/usr/bin/start-hyprland\n"
                   "Type=Application\nDesktopNames=Hyprland\n")
        self.entry("hyprland-uwsm.desktop", "[Desktop Entry]\nName=Hyprland (uwsm-managed)\n"
                   "Exec=uwsm start -e -D Hyprland hyprland.desktop\nTryExec=uwsm-not-installed-here\n")
        self.entry("yutu-moon-gate.desktop", "[Desktop Entry]\nName=Moon Gate (big-screen games)\n"
                   "Exec=/usr/local/bin/yutu-moon-gate\nDesktopNames=YutuMoonGate\n")
        self.entry("other.desktop", "[Desktop Entry]\nName=Other Desk\nComment=Hi\nExec=other-wm %U --flag 100%%\n"
                   "DesktopNames=A;B;\n[Desktop Action x]\nName=ignored\n")
        self.entry("hidden.desktop", "[Desktop Entry]\nName=H\nExec=h\nNoDisplay=true\n")
        self.entry("README.txt", "not a session")
        sessions = core.list_sessions((self.d,), path_env="/nonexistent")
        self.assertEqual([s.id for s in sessions], ["hyprland", "yutu-moon-gate", "other"])
        self.assertEqual([s.name for s in sessions], ["Full Moon", "Moon Gate", "Other Desk"])
        self.assertEqual(sessions[0].cmd, ["/usr/bin/start-hyprland"])
        self.assertEqual(sessions[2].cmd, ["other-wm", "--flag", "100%"])
        self.assertIn("XDG_CURRENT_DESKTOP=A:B", sessions[2].env())
        self.assertIn("XDG_SESSION_DESKTOP=hyprland", sessions[0].env())
        self.assertEqual(core.pick(sessions, "yutu-moon-gate").id, "yutu-moon-gate")
        self.assertEqual(core.pick(sessions, "gone").id, "hyprland")
        self.assertIsNone(core.pick([], "x"))

    def test_no_product_names_shown(self):
        for name, comment in core.SESSION_NAMES.values():
            self.assertNotRegex(name + comment, r"(?i)hyprland|gamescope|steam")  # brandlint: ok (the words this test forbids)


# ---------------------------------------------------------------- settings, memory, clock

class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def test_shipped_config_parses_to_defaults(self):
        try:
            import tomllib  # noqa: F401
        except ImportError:
            self.skipTest("tomllib needs Python 3.11+ (Arch has it)")
        cfg = core.load_config(os.path.join(SYSTEM, "etc", "greetd", "yutu-greeter.toml"))
        self.assertEqual(cfg, core.DEFAULTS)
        import tomllib
        with open(os.path.join(SYSTEM, "etc", "greetd", "config.toml"), "rb") as fh:
            gd = tomllib.load(fh)
        self.assertEqual(gd["default_session"]["command"], "/usr/local/bin/yutu-greeter-session")
        self.assertEqual(gd["default_session"]["user"], "greeter")
        live = os.path.join(HERE, "..", "..", "..", "os", "archiso", "airootfs", "etc", "greetd", "yutu-live.toml")
        with open(live, "rb") as fh:
            lv = tomllib.load(fh)
        self.assertTrue(lv["default_session"]["command"].startswith("/usr/local/bin/yutu-greeter-session "))
        self.assertEqual(lv["initial_session"]["command"], "start-hyprland")

    def test_broken_or_wrong_types_give_defaults(self):
        p = os.path.join(self.d, "c.toml")
        with open(p, "w") as fh:
            fh.write("[clock\nformat = ")
        self.assertEqual(core.load_config(p), core.DEFAULTS)
        try:
            import tomllib  # noqa: F401
        except ImportError:
            return
        with open(p, "w") as fh:
            fh.write('[clock]\nformat = 12\n[session]\ndefault = "yutu-moon-gate"\n')
        cfg = core.load_config(p)
        # a wrong type falls back to the default (24h since the 16 Dec clock change), whatever it is
        self.assertEqual(cfg["clock"]["format"], core.DEFAULTS["clock"]["format"])
        self.assertEqual(cfg["session"]["default"], "yutu-moon-gate")
        self.assertEqual(core.DEFAULTS["session"]["default"], "hyprland")   # defaults not mutated

    def test_clock_defaults_to_24h_like_bar_and_lock(self):
        # The login screen once showed "9:05" (12-hour, no AM/PM) on a US-English live system
        # while the bar and lock screen showed 21:05. The default is now 24-hour everywhere.
        self.assertEqual(core.DEFAULTS["clock"]["format"], "24h")
        self.assertFalse(core.uses_12h(core.DEFAULTS["clock"]["format"]))
        self.assertFalse(core.uses_12h())
        self.assertFalse(core.uses_12h("bogus"))          # a typo never flips to 12-hour
        tm = time.struct_time((2026, 12, 16, 21, 5, 0, 2, 350, 0))
        for fmt in ("12h", "24h", "auto"):
            text = core.clock_text(tm, core.uses_12h(fmt))
            self.assertTrue(text == "21:05" or text.endswith(" PM"), (fmt, text))
        bar = open(os.path.join(HERE, "..", "skel", ".config", "waybar", "config.jsonc")).read()
        self.assertIn("{:%H:%M}", bar)

    def test_state_roundtrip(self):
        p = os.path.join(self.d, "state.json")
        self.assertEqual(core.load_state(p), {})
        self.assertTrue(core.save_state({"user": "sofia", "session": "hyprland", "junk": 1}, p))
        self.assertEqual(core.load_state(p), {"user": "sofia", "session": "hyprland"})
        self.assertFalse(core.save_state({}, os.path.join(self.d, "missing", "state.json")))

    def test_clock(self):
        tm = time.struct_time((2026, 12, 16, 21, 5, 0, 2, 350, 0))
        self.assertEqual(core.clock_text(tm, False), "21:05")
        self.assertEqual(core.clock_text(tm, True), "9:05 PM")
        tm0 = time.struct_time((2026, 12, 16, 0, 7, 0, 2, 350, 0))
        self.assertEqual(core.clock_text(tm0, True), "12:07 AM")
        self.assertEqual(core.clock_text(tm0, False), "00:07")
        noon = time.struct_time((2026, 12, 16, 12, 30, 0, 2, 350, 0))
        self.assertEqual(core.clock_text(noon, True), "12:30 PM")
        self.assertTrue(core.uses_12h("12h"))
        self.assertFalse(core.uses_12h("24h"))
        self.assertIn("December", core.date_text(tm))
        self.assertEqual(core.date_text(tm), "Wednesday 16 December")   # lock screen: date +'%A %-d %B'
        self.assertEqual(core.ms_to_next_minute(120.0), 60050)
        self.assertEqual(core.ms_to_next_minute(179.5), 550)


# ---------------------------------------------------------------- CSS: tokens, names, contrast

def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, f):
    return tuple(round(x * (1 - f) + y * f) for x, y in zip(a, b))


def luminance(rgb):
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def resolve_colors(css):
    """@define-color table from the colour file: hex values plus mix(@a, @b|#hex, f)."""
    defs = dict(re.findall(r"@define-color\s+(\w+)\s+([^;]+);", strip_comments(css)))
    out = {}

    def val(expr):
        expr = expr.strip()
        if expr.startswith("#"):
            return hex_rgb(expr)
        if expr.startswith("@"):
            return get(expr[1:])
        m = re.match(r"mix\(([^,]+),([^,]+),([^)]+)\)$", expr)
        if m:
            return mix(val(m.group(1)), val(m.group(2)), float(m.group(3)))
        raise ValueError(expr)

    def get(name):
        if name not in out:
            out[name] = val(defs[name])
        return out[name]

    for n in defs:
        get(n)
    return out


class CssTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.colors_css = read(os.path.join(SHARE, "full-moon-colors.css"))
        cls.base_css = read(os.path.join(SHARE, "greeter.css"))
        cls.base = strip_comments(cls.base_css)
        cls.c = resolve_colors(cls.colors_css)

    def test_balanced_and_names_defined(self):
        self.assertEqual(self.base.count("{"), self.base.count("}"))
        self.assertEqual(self.base.count("("), self.base.count(")"))
        used = set(re.findall(r"@(\w+)", self.base)) - {"keyframes"}
        self.assertTrue(used)
        self.assertEqual(used - set(self.c), set(), "colour names used but not defined")
        self.assertTrue(all(n.startswith("yutu_") for n in used), "layout CSS must use roles only")

    def test_tokens_only(self):
        # docs/DESIGN.md 2.1 / 2.2: type scale, 4 px spacing grid, radius scale from r = 14
        for v in re.findall(r"font-size:\s*(\d+)px", self.base):
            self.assertIn(int(v), (12, 14, 18, 24, 40, 72))
        for prop, vals in re.findall(r"\b(margin(?:-\w+)?|padding):\s*([^;]+);", self.base):
            for v in re.findall(r"(\d+)px", vals):
                self.assertIn(int(v), (0, 4, 8, 12, 16, 24, 32), prop)
        for v in re.findall(r"border-radius:\s*(\d+)px", self.base):
            self.assertIn(int(v), (10, 14, 18, 999))
        for v in re.findall(r"(\d+)ms", self.base):
            self.assertIn(int(v), (120, 160, 240))
        self.assertEqual(set(re.findall(r"#[0-9A-Fa-f]{3,8}\b", self.base)) - {"#FFFFFF", "#000000"}, set(),
                         "no raw colours in the layout CSS")
        self.assertNotIn("Ma Shan Zheng", self.base.replace(".seal {", "SEAL{").split("SEAL{")[0])

    def test_brush_font_only_on_seal(self):
        blocks = re.findall(r"([^{}]+)\{([^}]*)\}", self.base)
        brush = [sel.strip() for sel, body in blocks if "Ma Shan Zheng" in body]
        self.assertEqual(brush, [".seal"])

    def test_full_moon_values_match_moon_mirror(self):
        try:
            sys.path.insert(0, MOON_MIRROR_LIB)
            from moonmirror import look as L
        except Exception as e:  # Moon Mirror is being edited elsewhere; drift check is best effort
            self.skipTest("moonmirror.look not importable: %s" % e)
        finally:
            if MOON_MIRROR_LIB in sys.path:
                sys.path.remove(MOON_MIRROR_LIB)
        d = {k.split(".", 1)[1]: v[0] for k, v in L.SCHEMA.items() if k.startswith("colors.")}
        c = self.c
        self.assertEqual(c["yutu_canvas"], hex_rgb(d["background"]))
        self.assertEqual(c["yutu_text"], hex_rgb(d["text"]))
        self.assertEqual(c["yutu_muted"], hex_rgb(d["muted"]))
        self.assertEqual(c["yutu_primary"], hex_rgb(d["accent"]))
        self.assertEqual(c["yutu_primary_strong"], hex_rgb(d["surface"]))
        self.assertEqual(c["yutu_secondary"], hex_rgb(d["accent2"]))
        self.assertEqual(c["yutu_highlight"], hex_rgb(d["accent3"]))
        self.assertEqual(c["yutu_danger"], hex_rgb(d["urgent"]))

    def test_dark_detection(self):
        self.assertFalse(core.is_dark_colors(self.colors_css))
        self.assertTrue(core.is_dark_colors(self.colors_css + "\n@define-color window_bg_color #0E1420;\n"))
        self.assertTrue(core.is_dark_colors(""))

    def test_raised_matches_render_lighten(self):
        self.assertEqual(self.c["yutu_raised"], hex_rgb("#E4E9EE"))
        self.assertEqual(self.c["yutu_overlay"], hex_rgb("#DBDFE4"))

    def test_contrast(self):
        c = self.c
        sky = [c["yutu_sky_top"], c["yutu_canvas"], c["yutu_sky_mid"], c["yutu_sky_low"]]
        for bg in sky:
            self.assertGreaterEqual(contrast(c["yutu_text"], bg), 7.0)        # clock, name
            self.assertGreaterEqual(contrast(c["yutu_muted"], bg), 4.5)       # date, bottom buttons
            self.assertGreaterEqual(contrast(mix(c["yutu_danger"], c["yutu_text"], 0.4), bg), 4.5)  # errors
        self.assertGreaterEqual(contrast(c["yutu_canvas"], c["yutu_highlight"]), 4.5)    # seal characters
        self.assertGreaterEqual(contrast(c["yutu_text"], c["yutu_raised"]), 4.5)         # typed text
        self.assertGreaterEqual(contrast(c["yutu_text"], c["yutu_primary_strong"]), 4.5) # Log in button
        self.assertGreaterEqual(contrast(c["yutu_text"], c["yutu_overlay"]), 4.5)        # menus
        self.assertGreaterEqual(contrast(c["yutu_muted"], c["yutu_overlay"]), 4.5)       # menu notes
        self.assertGreaterEqual(contrast(c["yutu_primary"], c["yutu_raised"]), 3.0)      # focus ring

    def test_sky_close_to_wallpaper(self):
        # the drawn sky stays near the moonglow wallpaper's own stops
        for name, want in (("yutu_sky_top", "#FFFFFF"), ("yutu_sky_mid", "#EEF6FD"), ("yutu_sky_low", "#D8EAFA")):
            got, ref = self.c[name], hex_rgb(want)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(got, ref)), 8, name)


class UiTextTest(unittest.TestCase):
    """docs/DESIGN.md 2.8: no em dashes, no exclamation marks, no product names in shown text."""

    def test_strings(self):
        src = read(UI)
        shown = re.findall(r'(?:label=|set_label\(|labelled\([^,]+,\s*|placeholder-text",\s*|'
                           r'set_placeholder_text\(|hint = |text": )"([^"]*)"', src)
        shown += [t for _, t in re.findall(r'\("(\w+)", "([^"]+)"\)', src)]
        self.assertIn("Shut down", shown)
        self.assertIn("Password", shown)
        for t in shown + [core.friendly_error(True), core.friendly_error(True, typed_name=True),
                          core.friendly_error(False), core.SERVICE_GONE, core.START_FAILED_ONLY]:
            self.assertNotIn("—", t)
            self.assertNotIn("!", t)
            self.assertNotRegex(t, r"(?i)hyprland|greetd|cage|gtk|logind")


# ---------------------------------------------------------------- yutu-greeter-session

FAKE_CAGE = """#!/bin/bash
{ echo "ARGS $*"; echo "WLR_DRM_DEVICES=${WLR_DRM_DEVICES-unset}"; echo "XKB=${XKB_DEFAULT_LAYOUT-}|${XKB_DEFAULT_VARIANT-}|${XKB_DEFAULT_OPTIONS-}"; } >> "$LOG"
[ "$CAGE_MODE" = ok ] && printf 'started\\n' > "$YUTU_GREETER_OK"
[ "$CAGE_MODE" = crash ] && exit 139
exit 0
"""
FAKE_TUI = """#!/bin/bash
echo "TUIGREET $*" >> "$LOG"
"""


class WrapperTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.log = os.path.join(self.d, "log")
        self.dri = os.path.join(self.d, "dri")
        os.makedirs(self.dri)
        self.cmdline = os.path.join(self.d, "cmdline")
        with open(self.cmdline, "w") as fh:
            fh.write("root=UUID=x rw quiet splash\n")
        self.cage = self.script("cage", FAKE_CAGE)
        self.tui = self.script("tuigreet", FAKE_TUI)
        self.greeter = self.script("yutu-greeter", "#!/bin/sh\nexit 0\n")

    def script(self, name, body):
        p = os.path.join(self.d, name)
        with open(p, "w") as fh:
            fh.write(body)
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
        return p

    def run_wrapper(self, mode="ok", args=(), **env):
        e = dict(os.environ, LOG=self.log, CAGE_MODE=mode, YUTU_CAGE=self.cage, YUTU_TUIGREET=self.tui,
                 YUTU_GREETER=self.greeter, YUTU_CMDLINE=self.cmdline, YUTU_DRI=self.dri, TMPDIR=self.d,
                 YUTU_X11_KEYBOARD=os.path.join(self.d, "00-keyboard.conf"))
        e.update(env)
        p = subprocess.run(["bash", WRAPPER] + list(args), env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
        log = read(self.log) if os.path.exists(self.log) else ""
        return p, log

    def leftovers(self):
        return [n for n in os.listdir(self.d) if n.startswith("yutu-greeter.")]

    def test_graphical_login_ok(self):
        p, log = self.run_wrapper("ok")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("ARGS -s -d -m last -- %s" % self.greeter, log)
        self.assertNotIn("TUIGREET", log)
        self.assertIn("WLR_DRM_DEVICES=unset", log)
        self.assertEqual(self.leftovers(), [])

    def test_crash_falls_back_to_text(self):
        for mode in ("crash", "quit"):     # quit = exits 0 without anyone logging in
            open(self.log, "w").close()
            p, log = self.run_wrapper(mode)
            self.assertIn("ARGS", log)
            self.assertIn("TUIGREET --time --remember --remember-session --asterisks --greeting Yutu", log)
            self.assertIn("--cmd start-hyprland", log)
            self.assertIn("text login", p.stderr)
            self.assertEqual(self.leftovers(), [])

    def test_kernel_option_forces_text(self):
        with open(self.cmdline, "w") as fh:
            fh.write("quiet yutu.greeter=text splash\n")
        _, log = self.run_wrapper("ok", ["--greeting", "Yutu live. User: yutu, no password"])
        self.assertNotIn("ARGS", log)
        self.assertIn("--greeting Yutu live. User: yutu, no password", log)

    def test_missing_cage_or_greeter(self):
        _, log = self.run_wrapper("ok", YUTU_CAGE=os.path.join(self.d, "no-cage"))
        self.assertNotIn("ARGS", log)
        self.assertIn("TUIGREET", log)
        open(self.log, "w").close()
        _, log = self.run_wrapper("ok", YUTU_GREETER=os.path.join(self.d, "no-greeter"))
        self.assertNotIn("ARGS", log)
        self.assertIn("TUIGREET", log)

    def test_no_text_login_screen_uses_the_plain_one(self):
        agreety = self.script("agreety", '#!/bin/bash\necho "AGREETY $*" >> "$LOG"\n')
        p, log = self.run_wrapper("crash", YUTU_TUIGREET=os.path.join(self.d, "no-tuigreet"), YUTU_AGREETY=agreety)
        self.assertIn("ARGS", log)                                    # the graphical screen was tried first
        self.assertIn("AGREETY --cmd start-hyprland", log)
        self.assertIn("using the plain one", p.stderr)
        with open(self.cmdline, "w") as fh:                           # also when the text login is forced
            fh.write("yutu.greeter=text\n")
        open(self.log, "w").close()
        _, log = self.run_wrapper("ok", YUTU_TUIGREET=os.path.join(self.d, "no-tuigreet"), YUTU_AGREETY=agreety)
        self.assertEqual(log.strip(), "AGREETY --cmd start-hyprland")

    def test_text_login_takes_the_screen_when_the_login_service_gives_up(self):
        import configparser
        conf = os.path.join(SYSTEM, "etc", "systemd", "system", "greetd.service.d", "yutu-text-login.conf")
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.optionxform = str
        cp.read(conf, encoding="utf-8")
        self.assertEqual(cp["Unit"]["OnFailure"], "getty@tty1.service")
        # Without direct restarts every single crash would run OnFailure and swap the screen for text.
        self.assertEqual(cp["Service"]["RestartMode"], "direct")
        self.assertNotIn("ExecStart", cp["Service"])                  # the live drop-in's ExecStart stays in charge

    def test_gpu_order(self):
        def touch(*names):
            for n in os.listdir(self.dri):
                os.remove(os.path.join(self.dri, n))
            for n in names:
                open(os.path.join(self.dri, n), "w").close()
        cases = [
            (("yutu-igpu", "yutu-gpu0"), "{0}/yutu-igpu:{0}/yutu-gpu0"),                       # laptop
            (("yutu-igpu",), "{0}/yutu-igpu"),                                                 # card gone
            (("yutu-gpu0", "yutu-gpu1", "yutu-igpu"), "{0}/yutu-gpu0:{0}/yutu-gpu1:{0}/yutu-igpu"),  # desktop
            (("yutu-gpu0", "yutu-gpu1"), "{0}/yutu-gpu0:{0}/yutu-gpu1"),
            (("card0", "card1"), "unset"),
        ]
        for names, want in cases:
            touch(*names)
            open(self.log, "w").close()
            _, log = self.run_wrapper("ok")
            self.assertIn("WLR_DRM_DEVICES=" + want.format(self.dri), log, names)

    def test_keyboard_layout(self):
        with open(os.path.join(self.d, "00-keyboard.conf"), "w") as fh:
            fh.write('Section "InputClass"\n        Identifier "system-keyboard"\n'
                     '        MatchIsKeyboard "on"\n        Option "XkbLayout" "de"\n'
                     '        Option "XkbVariant" "nodeadkeys"\n        Option "XkbOptions" "caps:escape"\nEndSection\n')
        _, log = self.run_wrapper("ok")
        self.assertIn("XKB=de|nodeadkeys|caps:escape", log)


if __name__ == "__main__":
    unittest.main(verbosity=1)
