#!/usr/bin/env python3
"""Tests for how the Yutu login screen behaves when something goes wrong (no GTK needed; runs on macOS too):
    python3 desktop/full-moon/tests/test_yutu_greeter_window.py

Covers: the game session is offered only with its app present, a session that ends at once is not remembered,
"Change name" after a typed user name, and plain words on the screen with the details in the journal.
The window's own code runs here on stand-in widgets; how it looks is only checked by eye.
"""

import concurrent.futures
import importlib
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM = os.path.join(HERE, "..", "system")
SESSIONS = os.path.join(SYSTEM, "usr", "share", "wayland-sessions")
sys.path.insert(0, os.path.join(SYSTEM, "usr", "local", "lib", "yutu-greeter"))

from yutu_greeter import core  # noqa: E402


# ---------------------------------------------------------------- stand-in widgets

class Widget:
    """Any widget: keeps children, label, text, classes, handlers; every other call does nothing."""

    def __init__(self, *args, **kw):
        self.kw, self.children, self.classes, self.handlers = kw, [], set(), {}
        self.label, self.text, self.sensitive, self.shown = kw.get("label", ""), "", True, None
        if kw.get("child") is not None:
            self.children.append(kw["child"])

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None

    def append(self, child):
        self.children.append(child)

    set_child = add_overlay = set_start_widget = set_center_widget = set_end_widget = set_popover = append

    def remove(self, child):
        self.children.remove(child)

    def get_first_child(self):
        return self.children[0] if self.children else None

    def get_child(self):
        return Widget()

    def set_label(self, text):
        self.label = text

    def set_text(self, text):
        self.text = text

    def get_text(self):
        return self.text

    def set_sensitive(self, on):
        self.sensitive = on

    def add_css_class(self, name):
        self.classes.add(name)

    def remove_css_class(self, name):
        self.classes.discard(name)

    def set_visible_child_name(self, name):
        self.shown = name

    def get_visible_child_name(self):
        return self.shown

    def set_reveal_child(self, on):
        self.revealed = on

    def connect(self, signal, fn, *args):
        self.handlers[signal] = (fn, args)

    def click(self):
        if self.sensitive:
            fn, args = self.handlers["clicked"]
            fn(self, *args)

    def everything(self):
        out = [self]
        for c in self.children:
            out += c.everything()
        return out


class Namespace:
    """Gtk, Gdk, GLib, Gio: every class is Widget, every constant a string."""

    def __init__(self, **own):
        self.__dict__.update(own)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return mock.MagicMock(name=name)


class InlineWorker:
    """Runs the request at once instead of on a thread."""

    def submit(self, fn, *args):
        fut = concurrent.futures.Future()
        try:
            fut.set_result(fn(*args))
        except Exception as e:      # noqa: BLE001
            fut.set_exception(e)
        return fut


class Service(core.DemoGreetd):
    """The stand-in login service, with the replies a test asks for."""
    begin_error = None
    start_error = None
    broken = False

    def create_session(self, username):
        if self.begin_error:
            return {"type": "error", "error_type": "error", "description": self.begin_error}
        return super().create_session(username)

    def answer(self, response):
        if self.broken:
            raise core.GreetdError("greetd closed the connection")
        return super().answer(response)

    def start_session(self, cmd, env):
        if self.start_error:
            return {"type": "error", "error_type": "error", "description": self.start_error}
        return super().start_session(cmd, env)


class WindowCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.state_file = os.path.join(self.d, "state.json")
        self.timers = []
        self.idle = []
        gtk = Namespace(**{n: type(n, (Widget,), {}) for n in (
            "ApplicationWindow", "Box", "Button", "CenterBox", "DrawingArea", "Entry", "Label", "MenuButton",
            "Overlay", "PasswordEntry", "Picture", "Popover", "Revealer", "Stack", "EventControllerKey")})
        glib = Namespace(
            Error=type("Error", (Exception,), {}),
            idle_add=lambda fn, *a: self.idle.append((fn, a)),
            timeout_add=lambda *a: 1,
            timeout_add_seconds=lambda s, fn, *a: self.timers.append((s, fn, a)))

        def no_bus(*_a):
            raise glib.Error("no bus here")
        gio = Namespace(bus_get_sync=no_bus)
        gi = types.ModuleType("gi")
        gi.require_version = lambda *a: None
        repo = types.ModuleType("gi.repository")
        repo.Gtk, repo.GLib, repo.Gio = gtk, glib, gio
        repo.Gdk = Namespace(KEY_Escape=0xff1b)
        gi.repository = repo
        fakes = {"cairo": mock.MagicMock(), "gi": gi, "gi.repository": repo}
        with mock.patch.dict(sys.modules, fakes):
            sys.modules.pop("yutu_greeter.ui", None)
            self.ui = importlib.import_module("yutu_greeter.ui")
        self.addCleanup(sys.modules.pop, "yutu_greeter.ui", None)

        self.journal = []
        self.users = []
        self.sessions = [core.Session("hyprland", "Full Moon", "", ["desk"], []),
                         core.Session("yutu-moon-gate", "Moon Gate", "", ["gate"], [])]
        real_load, real_save = core.load_state, core.save_state
        for name, fake in (
                ("load_config", lambda: {k: dict(v) for k, v in core.DEFAULTS.items()}),
                ("load_state", lambda: real_load(self.state_file)),
                ("save_state", lambda s: real_save(s, self.state_file)),
                ("list_users", lambda: self.users),
                ("list_sessions", lambda: self.sessions),
                ("_boot_id", lambda: "this-boot"),
                ("log_detail", self.journal.append)):
            p = mock.patch.object(core, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def open(self, service=None):
        self.app = Widget()
        with mock.patch.object(self.ui.concurrent.futures, "ThreadPoolExecutor", lambda **k: InlineWorker()):
            g = self.ui.Greeter(self.app, service or Service())
        self.settle()
        return g

    def settle(self, limit=50):
        """Let the main loop work through what is waiting; a circle that never ends fails the test."""
        while self.idle:
            limit -= 1
            self.assertGreater(limit, 0, "the login screen goes round and round")
            fn, args = self.idle.pop(0)
            fn(*args)

    def type_in(self, g, text):
        (g.visible if g.prompt.shown == "visible" else g.secret).set_text(text)
        g._on_submit()
        self.settle()

    def labels(self, widget):
        return [w.label for w in widget.everything() if w.label]

    def saved(self):
        with open(self.state_file) as fh:
            return json.load(fh)

    def save(self, **state):
        with open(self.state_file, "w") as fh:
            json.dump(state, fh)


# ---------------------------------------------------------------- D24: the way back to the name

class ChangeNameTest(WindowCase):
    def test_button_after_a_typed_name(self):
        g = self.open()
        self.assertEqual(g.prompt.shown, "visible")            # no accounts listed: asks for the name
        self.assertNotIn("Change name", self.labels(g.name_slot))
        self.type_in(g, "sofja")
        self.assertEqual(g.prompt.shown, "secret")
        self.assertEqual(self.labels(g.name_slot), ["sofja", "Change name"])
        self.assertTrue(g.change_btn.sensitive)
        g.change_btn.click()
        self.assertEqual(g.prompt.shown, "visible")
        self.assertIsNone(g.user)
        self.assertFalse(g.login.active)                       # the half-made login is given back
        self.assertEqual(self.labels(g.name_slot), [])         # the old name does not stay behind
        self.type_in(g, "sofia")
        self.assertEqual(self.labels(g.name_slot), ["sofia", "Change name"])
        self.type_in(g, "demo")
        self.assertEqual(self.saved()["user"], "sofia")

    def test_escape_does_the_same(self):
        g = self.open()
        self.type_in(g, "sofja")
        g._on_key(None, 0xff1b, 0, 0)
        self.assertEqual(g.prompt.shown, "visible")
        self.assertIsNone(g.user)
        self.assertEqual(self.labels(g.name_slot), [])

    def test_wrong_answer_names_both_possible_mistakes(self):
        g = self.open()
        self.type_in(g, "sofja")
        self.type_in(g, "nope")
        self.assertEqual(g.message.label, "Wrong user name or password. Try again.")
        self.assertIn("Change name", self.labels(g.name_slot))
        g.change_btn.click()
        self.assertEqual(g.message.label, "")

    def test_not_while_the_service_is_checking(self):
        g = self.open()
        self.type_in(g, "sofja")
        g._set_busy(True)
        self.assertFalse(g.change_btn.sensitive)
        g._change_name()
        self.assertEqual(g.user.name, "sofja")

    def test_listed_people_have_no_such_button(self):
        self.users = [core.User("sofia", "Sofia", "/nonexistent", 1000)]
        g = self.open()
        self.assertEqual(self.labels(g.name_slot), ["Sofia"])
        self.type_in(g, "nope")
        self.assertEqual(g.message.label, "Wrong password. Try again.")
        g._on_key(None, 0xff1b, 0, 0)
        self.assertEqual(g.user.name, "sofia")                 # Escape only empties the field


# ---------------------------------------------------------------- D25: plain words, details in the journal

class PlainWordsTest(WindowCase):
    def test_service_gone(self):
        self.users = [core.User("sofia", "Sofia", "/nonexistent", 1000)]
        service = Service()
        g = self.open(service)
        service.broken = True
        self.type_in(g, "demo")
        self.assertEqual(g.message.label, core.SERVICE_GONE)
        self.assertEqual(self.journal, ["login service: GreetdError: greetd closed the connection"])
        self.assertEqual(g.prompt.shown, "none")
        self.assertEqual([t[1] for t in self.timers], [g._quit_failed])   # then the text login takes over

    def test_another_session_is_only_suggested_when_there_is_one(self):
        self.users = [core.User("sofia", "Sofia", "/nonexistent", 1000)]
        service = Service()
        service.start_error = "exec: not found"
        g = self.open(service)
        self.type_in(g, "demo")
        self.assertEqual(g.message.label, core.START_FAILED)
        self.assertEqual(self.journal, ["session did not start: exec: not found"])
        self.assertEqual(g.prompt.shown, "secret")             # ready for another try
        del self.sessions[1:]
        service = Service()
        service.start_error = "exec: not found"
        g = self.open(service)
        self.type_in(g, "demo")
        self.assertEqual(g.message.label, core.START_FAILED_ONLY)

    def test_failure_before_any_question_waits_before_the_next_try(self):
        self.users = [core.User("sofia", "Sofia", "/nonexistent", 1000)]
        service = Service()
        service.begin_error = "pam: Critical error"
        g = self.open(service)                                 # settle() fails if this goes round without a pause
        self.assertEqual(g.message.label, "Could not log in. Try again, or restart the computer.")
        self.assertEqual(self.journal, ["login failed: pam: Critical error"])
        self.assertEqual(len(self.timers), 1)
        service.begin_error = None
        _s, fn, args = self.timers.pop()
        self.assertFalse(fn(*args))
        self.settle()
        self.assertEqual(g.prompt.shown, "secret")
        self.assertTrue(g.login.active)


class JournalTest(unittest.TestCase):
    def test_detail_is_written_on_one_line(self):
        with mock.patch.object(core.syslog, "openlog") as opened, \
                mock.patch.object(core.syslog, "syslog") as wrote:
            core.log_detail("two\nlines")
        self.assertEqual(opened.call_args[0][0], "yutu-greeter")
        self.assertEqual(wrote.call_args[0][1], "two lines")


# ---------------------------------------------------------------- D11: the game session

class GameSessionTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def test_offered_only_when_its_app_is_there(self):
        self.assertEqual(core.list_sessions((SESSIONS,), path_env=self.d), [])
        app = os.path.join(self.d, core._read_desktop_entry(
            os.path.join(SESSIONS, "yutu-moon-gate.desktop"))["TryExec"])
        with open(app, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(app, 0o755)
        self.assertEqual([s.id for s in core.list_sessions((SESSIONS,), path_env=self.d)], ["yutu-moon-gate"])

    def test_the_check_asks_for_what_the_session_needs(self):
        with open(os.path.join(SYSTEM, "usr", "local", "bin", "yutu-moon-gate"), encoding="utf-8") as fh:
            script = fh.read()
        needed = core._read_desktop_entry(os.path.join(SESSIONS, "yutu-moon-gate.desktop"))["TryExec"]
        self.assertIn("command -v %s " % needed, script)


class EndedAtOnceTest(unittest.TestCase):
    desk = core.Session("hyprland", "Full Moon", "", ["desk"], [])
    gate = core.Session("yutu-moon-gate", "Moon Gate", "", ["gate"], [])

    def choose(self, state, default="hyprland", now=110.0, boot="b1"):
        return core.choose_session([self.desk, self.gate], state, default, now, boot)

    def test_a_session_that_worked_is_remembered(self):
        for now in (100.0 + core.ENDED_AT_ONCE, 9999.0):
            state = {"session": "yutu-moon-gate", "started": ["b1", 100.0]}
            self.assertEqual(self.choose(state, now=now), (self.gate, None))
        self.assertEqual(self.choose({"session": "yutu-moon-gate"}), (self.gate, None))   # older state file
        self.assertEqual(self.choose({}), (self.desk, None))

    def test_a_session_that_ended_at_once_is_not(self):
        state = {"session": "yutu-moon-gate", "started": core.start_mark(100.0, "b1")}
        self.assertEqual(self.choose(state), (self.desk, self.gate))
        self.assertEqual(self.choose(state, default="yutu-moon-gate"), (self.desk, self.gate))
        self.assertEqual(core.ended_text(self.gate, self.desk),
                         "Moon Gate closed right after it opened. Full Moon is chosen now.")

    def test_the_desktop_itself_stays_chosen(self):
        state = {"session": "hyprland", "started": ["b1", 100.0]}
        self.assertEqual(self.choose(state), (self.desk, self.desk))
        self.assertNotIn("chosen", core.ended_text(self.desk, self.desk))

    def test_another_boot_or_a_broken_file_never_counts(self):
        for mark in (["b0", 100.0], ["b1", 200.0], ["b1", "x"], ["b1", True], ["b1"], "x", None, 5):
            state = {"session": "yutu-moon-gate", "started": mark}
            self.assertEqual(self.choose(state), (self.gate, None), mark)
        self.assertEqual(self.choose({"session": "yutu-moon-gate", "started": ["", 100.0]}, boot=""),
                         (self.gate, None))                    # no boot id to compare


class EndedAtOnceWindowTest(WindowCase):
    def setUp(self):
        super().setUp()
        self.users = [core.User("sofia", "Sofia", "/nonexistent", 1000)]

    def test_says_why_and_forgets_it(self):
        g = self.open()
        self.assertEqual(g.message.label, "")
        g._on_session(None, self.sessions[1])
        self.type_in(g, "demo")
        self.assertEqual(self.saved()["session"], "yutu-moon-gate")
        self.assertEqual(self.saved()["started"][0], "this-boot")

        g = self.open()                                        # the login screen is back within seconds
        self.assertEqual(g.session.id, "hyprland")
        self.assertEqual(g.session_label.label, "Full Moon")
        self.assertEqual(g.message.label, "Moon Gate closed right after it opened. Full Moon is chosen now.")
        self.assertTrue(g.reveal.revealed)
        self.assertEqual(self.saved(), {"user": "sofia", "session": ""})

        g = self.open()                                        # and the time after that: nothing left over
        self.assertEqual((g.session.id, g.message.label), ("hyprland", ""))

    def test_a_long_session_is_offered_again(self):
        self.save(user="sofia", session="yutu-moon-gate", started=["this-boot", -1000.0])
        g = self.open()
        self.assertEqual((g.session.id, g.message.label), ("yutu-moon-gate", ""))


if __name__ == "__main__":
    unittest.main(verbosity=1)
