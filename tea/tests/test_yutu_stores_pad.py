"""The pad in the Game stores window (tea/bin/yutu-stores window), with a stand-in toolkit: no GTK, no pad.
Run: python3 -m unittest discover -s tea/tests

This checks our own steps (when pads are read, what each press does). That the real toolkit moves the focus as
asked can only be seen on Yutu."""

import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_yutu_stores import FakeFlatpak, S, make  # noqa: E402


def snap_of(read=S.snapshot, **fake):       # the real one: the window's tests put their own in its place
    return read(make(FakeFlatpak(remotes=["flathub"], **fake))[0], live=False)


# what the window reads when the launcher and its parts are there and the optional tool manager is not
SNAP = snap_of(apps=[S.LAUNCHER + "\tstable"], runtimes=[layer + "\t26.08" for layer in S.LAYERS])


class W:
    """Any widget: remembers its signals, children and label; every other call does nothing."""

    def __init__(self, *_a, **kw):
        self.kw, self.signals, self.children, self.parent = kw, {}, [], None
        self.label, self.pressed = kw.get("label", ""), 0
        self.visible, self.sensitive, self.mapped = kw.get("visible", True), kw.get("sensitive", True), True
        for name in ("child", "buffer"):
            if name in kw:
                self.append(kw[name])

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None

    def connect(self, signal, call):
        self.signals.setdefault(signal, []).append(call)

    def emit(self, signal, *args):
        return [call(self, *args) for call in self.signals.get(signal, [])]

    def append(self, child):
        child.parent = self
        self.children.append(child)

    set_child = set_content = add_suffix = add_prefix = add_top_bar = append

    def remove(self, child):
        self.children.remove(child)

    def get_first_child(self):
        return self.children[0] if self.children else None

    def get_next_sibling(self):
        after = self.parent.children[self.parent.children.index(self) + 1:]
        return after[0] if after else None

    def is_ancestor(self, other):
        at = self.parent
        while at is not None and at is not other:
            at = at.parent
        return at is not None

    def get_mapped(self):
        return self.mapped

    def set_visible(self, on):
        assert on is True or on is False, "the toolkit takes only a true or false here"
        self.visible = on

    def set_sensitive(self, on):
        self.sensitive = on

    def in_sight(self):
        """Every widget below this one that is shown."""
        return [w for c in self.children if c.visible for w in [c] + c.in_sight()]

    def set_label(self, text):
        self.label = text

    def activate(self):
        self.pressed += 1
        self.emit("clicked")


class Buffer(W):
    text = ""

    def set_text(self, text):
        self.text = text

    def insert(self, _at, text):
        self.text += text

    def get_line_count(self):
        return self.text.count("\n") + 1

    def get_bounds(self):
        return 0, len(self.text)

    def get_text(self, start, end, _hidden):
        return self.text[start:end]


class Adjustment:
    value, upper, page = 0.0, 1000.0, 400.0

    def get_value(self):
        return self.value

    def get_page_size(self):
        return self.page

    def set_value(self, value):
        self.value = max(0.0, min(self.upper - self.page, value))


class Scrolled(W):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.adj = Adjustment()

    def get_vadjustment(self):
        return self.adj


class Focusing(W):
    """A window or a dialog: records each move of the focus."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.moves, self.can_move = [], True

    def child_focus(self, direction):
        self.moves.append(direction)
        return self.can_move


class Dialog(Focusing):
    def present(self, window):
        self.window, window.dialog = window, self

    def close(self):
        self.window.dialog = None
        self.emit("closed")
        self.emit("response", "cancel")


class Window(Focusing):
    active, focus, dialog, shut = False, None, None, False

    def is_active(self):
        return self.active

    def get_focus(self):
        return self.focus

    def get_visible_dialog(self):
        return self.dialog

    def close(self):
        self.emit("close-request")
        self.shut = True
        self.set_active(False)

    def set_active(self, on):
        self.active = on
        self.emit("notify::is-active", None)


class Toasts(W):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.shown = []

    def add_toast(self, toast):
        self.shown.append(toast.kw["title"])


class Application(W):
    last = None

    def get_active_window(self):
        return None

    def run(self, _argv):
        Application.last = self
        self.do_activate()
        return 0


class Names:
    """A namespace of the toolkit: the classes given, W for other widgets, plain words for enum values."""

    def __init__(self, **classes):
        self.__dict__.update(classes)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (W,), {})


class FakeReader:
    """yutupad.reader.Reader as the contract describes it: only what a window may use."""
    made = []

    def __init__(self, tk, on_action, on_home, on_pads, in_game, home_setting):
        assert tk.GLib and tk.Gio and in_game() is False and home_setting() == "hold"
        self.on_action, self.on_home, self.open = on_action, on_home, False
        FakeReader.made.append(self)

    def start(self):
        self.open = True

    def close(self):
        self.open = False


class SameThread:
    def __init__(self, target, daemon):
        self.start = target


def toolkit(idle):
    way = types.SimpleNamespace(UP="up", DOWN="down", LEFT="left", RIGHT="right", TAB_FORWARD="first")
    enum = mock.MagicMock()
    names = types.ModuleType("gi.repository")
    names.GLib = types.SimpleNamespace(idle_add=idle.append, SOURCE_REMOVE=False, Error=OSError)
    names.Gio = mock.MagicMock()
    names.Gdk = names.Pango = enum
    names.Gtk = Names(DirectionType=way, TextBuffer=Buffer, ScrolledWindow=Scrolled, PolicyType=enum, Orientation=enum, Align=enum,
                      SelectionMode=enum, WrapMode=enum, Image=enum, StyleContext=enum)
    names.Adw = Names(ApplicationWindow=Window, Application=Application, Dialog=Dialog, AlertDialog=Dialog,
                      ToastOverlay=Toasts, ResponseAppearance=enum)
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_a: None
    gi.repository = names
    return {"gi": gi, "gi.repository": names}


class PadWords(unittest.TestCase):
    def test_words_are_the_pad_readers(self):
        self.assertEqual(S.load_pad_reader().__name__, "Reader")
        from yutupad import keys
        self.assertEqual({a: S.pad_step(a) for a in keys.ACTIONS if S.pad_step(a)},
                         {keys.ACT_UP: "move", keys.ACT_DOWN: "move", keys.ACT_LEFT: "move", keys.ACT_RIGHT: "move",
                          keys.ACT_OPEN: "press", keys.ACT_BACK: "back"})

    def test_a_missing_pad_package_is_quiet(self):
        with mock.patch.dict(sys.modules, {"yutupad.reader": None}):
            self.assertIsNone(S.load_pad_reader())


class WindowCase(unittest.TestCase):
    reader = FakeReader
    snap = SNAP

    def setUp(self):
        FakeReader.made = []
        self.idle, self.launched = [], []
        fakes = toolkit(self.idle)
        launched = self.launched

        class Proc:
            def wait_async(self, _cancel, _done):
                pass                                    # still running: the window says nothing more

        class Launcher:
            @staticmethod
            def new(_flags):
                return Launcher()

            def set_stderr_file_path(self, _path):
                pass

            def set_flags(self, _flags):
                pass

            def spawnv(self, argv):
                launched.append(list(argv))
                return Proc()
        fakes["gi.repository"].Gio.SubprocessLauncher = Launcher
        logs = tempfile.mkdtemp(prefix="yutu-stores-open-")
        self.addCleanup(shutil.rmtree, logs, ignore_errors=True)
        patch_log = mock.patch.object(S, "open_log_path", lambda env=None: os.path.join(logs, "open.log"))
        patch_log.start()
        self.addCleanup(patch_log.stop)
        made = []
        real = Window.__init__

        def note(win, *a, **kw):
            made.append(win)
            real(win, *a, **kw)
        for patch in (mock.patch.dict(sys.modules, fakes), mock.patch.object(Window, "__init__", note),
                      mock.patch.object(S, "snapshot", lambda _st: self.read()),
                      mock.patch.object(S.threading, "Thread", SameThread),
                      mock.patch.object(S, "load_pad_reader", lambda: self.reader)):
            patch.start()
            self.addCleanup(patch.stop)
        self.assertEqual(S.run_window(), 0)
        self.win, = made
        self.drain()

    def read(self):
        if self.snap is None:
            raise ValueError("a broken flatpak")
        return dict(self.snap)

    def drain(self):
        while self.idle:
            self.idle.pop(0)()

    def activate(self):
        self.win.set_active(True)
        self.drain()
        return FakeReader.made[0].on_action if FakeReader.made else None


class PadInTheWindow(WindowCase):
    def test_pads_are_read_only_while_the_window_is_active(self):
        self.assertEqual(FakeReader.made, [], "not in front yet: nothing is loaded")
        press = self.activate()
        pad, = FakeReader.made
        self.assertTrue(pad.open)
        self.win.set_active(False)                      # a game, the game menu or quick settings came in front
        self.assertFalse(pad.open)
        press("down")
        self.assertEqual(self.win.moves, [])
        self.win.set_active(True)
        self.win.set_active(False)                      # gone again before the idle call came
        self.drain()
        self.assertFalse(pad.open)
        self.activate()
        self.assertTrue(pad.open)
        self.assertEqual(len(FakeReader.made), 1, "one reader, opened again")
        pad.on_home()
        self.assertFalse(self.win.shut, "Home belongs to the game menu")
        self.win.emit("close-request")
        self.assertFalse(pad.open, "closed with the window, whatever the toolkit says about it afterwards")

    def test_moves_and_presses(self):
        press = self.activate()
        win = self.win
        press("open")
        self.assertEqual(win.moves, ["first"], "nothing has the focus: the first control gets it, nothing is pressed")
        win.focus = win.main_btn
        for word in ("up", "down", "left", "right"):
            press(word)
        self.assertEqual(win.moves[1:], ["up", "down", "left", "right"])
        with mock.patch.object(win, "start") as start:
            press("open")
        start.assert_called_once_with("update")
        for word in ("menu", "options", "search", "quick", "page-on", "letter-back"):
            press(word)
        self.assertEqual((len(win.moves), win.main_btn.pressed), (5, 1))

    def test_a_press_on_a_row_opens_what_its_button_opens(self):
        press = self.activate()
        rows = self.win.list.children
        self.win.focus = rows[1]
        press("open")
        self.assertEqual(self.launched, [["flatpak", "run", S.LAUNCHER]])
        self.win.focus = rows[2]                        # not added yet: no button, nothing to open
        press("open")
        self.assertEqual(len(self.launched), 1)

    def test_a_control_that_is_no_longer_on_screen_takes_no_press(self):
        """The focus can stay on a button that was hidden, such as Stop when the job ended."""
        press = self.activate()
        win = self.win
        win.focus = win.cancel_btn
        win.focus.mapped = False
        with mock.patch.object(win, "on_cancel") as stop:
            press("open")
            self.assertEqual((win.cancel_btn.pressed, win.moves), (0, ["first"]), "the first control gets the focus")
            press("down")
            self.assertEqual(win.moves, ["first", "first"])
            win.focus.mapped = True
            press("open")
            stop.assert_called_once_with()

    def test_text_past_the_last_control_can_be_reached(self):
        press = self.activate()
        win = self.win
        win.focus = win.main_btn
        press("down")
        self.assertEqual(win.page.adj.value, 0, "a control took the focus: the toolkit scrolls to it")
        win.can_move = False
        press("down")
        self.assertEqual(win.page.adj.value, 100)
        press("right")
        self.assertEqual(win.page.adj.value, 100)
        press("up")
        self.assertEqual(win.page.adj.value, 0)

    def test_tips_are_read_and_closed(self):
        press = self.activate()
        win = self.win
        win.open_tips()
        area = win.tips
        press("down")
        press("down")
        press("up")
        self.assertEqual(area.adj.value, 100)
        press("open")
        self.assertEqual((win.moves, win.dialog.moves), ([], []))
        press("back")
        self.assertIsNone(win.dialog)
        self.assertIsNone(win.tips)
        self.assertFalse(win.shut, "back closes the tips, not the window")
        press("down")
        self.assertEqual(win.moves, ["first"])

    def test_the_question_about_removing(self):
        press = self.activate()
        win = self.win
        win.focus = win.remove_btn
        with mock.patch.object(win, "start") as start:
            press("open")
            ask = win.dialog
            press("open")                               # the focus is still behind the question
            self.assertEqual((ask.moves, win.moves, win.remove_btn.pressed), (["first"], [], 1))
            keep = W()
            ask.append(keep)
            win.focus = keep
            press("right")
            self.assertEqual((ask.moves[1:], win.moves), (["right"], []))
            press("open")
            self.assertEqual(keep.pressed, 1)
            press("back")
            self.assertIsNone(win.dialog)
            self.assertFalse(win.shut)
            start.assert_not_called()

    def test_back_closes_the_window_but_never_a_running_job(self):
        press = self.activate()
        win = self.win
        win.busy, win.runner = True, mock.Mock()
        press("back")
        self.assertFalse(win.shut)
        win.runner.cancel.assert_not_called()
        self.assertEqual(win.toasts.shown, ["Still working. Press Stop first to close this window."])
        win.busy, win.runner = False, None
        press("back")
        self.assertTrue(win.shut)
        self.assertFalse(FakeReader.made[0].open)


class Jobs(WindowCase):
    """What stands under the big button while something runs and after it."""
    snap = snap_of()

    def shown(self):
        win = self.win
        self.assertTrue(win.prog_box.visible)
        return [w.visible for w in (win.bar, win.line_label, win.cancel_btn, win.details)]

    def run_job(self, what, fake, during=None):
        """Run a job against a pretend flatpak; `during` is called after each command. -> the lines under the bar"""
        win, under = self.win, []

        class Runner(S.StreamRunner):
            def __call__(runner, argv, **kw):
                if not kw.get("capture_output"):
                    runner.on_command(argv)
                    runner.on_line("Installing app/raw/words 2/5 45%")
                    runner.on_line("Fetching raw/words")            # no numbers: the line under the bar stays
                    self.drain()
                    under.append(win.line_label.label)
                    self.assertEqual(self.shown(), [True] * 4)
                    if during:
                        during()
                res = fake(argv, **kw)
                if runner.cancelled:
                    res.returncode = 1
                return res
        with mock.patch.object(S, "StreamRunner", Runner), \
                mock.patch.object(S.shutil, "which", lambda name, path=None: "/usr/bin/" + name):
            win.start(what)
            self.drain()
        self.assertFalse(win.busy)
        self.assertEqual(self.shown(), [False, False, False, True], "nothing runs: no bar, no Stop; Details stay")
        self.assertEqual(win.line_label.label, "")
        return under

    def test_plain_steps_under_the_bar_and_raw_lines_in_the_details(self):
        under = self.run_job("setup", FakeFlatpak())
        self.assertEqual(under, ["Step 1 of 3: Adding the app source (part 2 of 5, 45%)",
                                 "Step 2 of 3: Downloading and installing (part 2 of 5, 45%)",
                                 "Step 3 of 3: Adding the performance overlay and game scaler (part 2 of 5, 45%)"])
        self.assertIn("Installing app/raw/words 2/5 45%\nFetching raw/words\n", self.win.log.text)
        self.assertEqual(self.win.step_label.label, 'Done. Press "Open" next to the stores to sign in.')

    def test_stop_claims_nothing_and_reads_the_list_again(self):
        self.snap = snap_of(apps=[S.LAUNCHER + "\tstable"])
        self.run_job("setup", FakeFlatpak(), during=lambda: self.win.on_cancel())
        self.assertEqual(self.win.step_label.label, "Stopped. What was already added stays.")
        self.assertIn(self.win.list.children[1], self.win.open_buttons, "the list shows what is there now")

    def test_a_missing_part_is_not_done(self):
        self.run_job("setup", FakeFlatpak(branch=None))
        self.assertEqual(self.win.step_label.label, "Added, but one part is missing. The games work without it.")

    def test_a_failure_names_the_internet_only_with_a_reason(self):
        self.run_job("setup", FakeFlatpak(fail={"install"}))
        self.assertEqual(self.win.step_label.label, "That did not finish. Details below.")

    def test_no_room_shows_only_the_sentence(self):
        win = self.win
        with mock.patch.object(S, "free_bytes", lambda _p: 1024 ** 3), mock.patch.object(win, "start") as start:
            win.main_btn.activate()
            start.assert_not_called()
            self.assertEqual(self.shown(), [False] * 4)
            self.assertIn("Not enough free space", win.step_label.label)
            for app in (S.LAUNCHER, S.PROTON_MANAGER):  # a set-up that stopped half-way: a large download is left
                win.step_label.label = ""
                self.snap = snap_of(apps=[app + "\tstable"])
                win.refresh()
                self.drain()
                win.main_btn.activate()
                start.assert_not_called()
                self.assertIn("Not enough free space", win.step_label.label)
            self.snap = snap_of(apps=[S.LAUNCHER + "\tstable", S.PROTON_MANAGER + "\tstable"])
            win.refresh()
            self.drain()
            win.main_btn.activate()                     # only the small parts are missing: 3 GB is not true for them
            start.assert_called_once_with("setup")
        self.run_job("setup", FakeFlatpak())            # and a job brings the bar, Stop and Details back


class FailedCheck(WindowCase):
    snap = snap_of(apps=[S.LAUNCHER + "\tstable"], fail={"list"})

    def labels(self):
        return [w.label for w in self.win.in_sight() if w.label]

    def test_try_again_and_nothing_to_add(self):
        win = self.win
        for snap in (self.snap, None):                  # None: reading it broke altogether
            self.snap = snap
            with mock.patch("sys.stderr"):
                win.refresh()
                self.drain()
            labels = self.labels()
            self.assertIn('Could not check what is installed. Press "Try again".', labels)
            self.assertIn("Try again", labels)
            self.assertNotIn(S.ADD, labels)
            self.assertNotIn(S.REMOVE, labels)
            self.assertEqual(win.list.visible, snap is not None, "never an empty frame")
        self.snap = SNAP
        win.focus = win.main_btn
        self.activate()("open")                         # the pad presses it too
        self.assertEqual((win.main_btn.label, win.main_btn.sensitive), ("Checking...", False))
        self.drain()
        self.assertEqual((win.main_btn.label, win.main_btn.sensitive, win.list.visible), (S.UPDATE, True, True))


class ButtonWords(WindowCase):
    def test_every_button_that_a_sentence_names_exists(self):
        found = set()
        for self.snap in (snap_of(), SNAP, snap_of(fail={"list"})):
            self.win.refresh()
            self.drain()
            found |= {w.label for w in [*self.win.in_sight(), self.win.cancel_btn] if type(w).__name__ == "Button"}
        self.assertEqual(found, set(S.BUTTONS))


class WithoutThePadPackage(WindowCase):
    reader = None

    def test_the_window_works_without_it(self):
        self.activate()
        self.assertIsNone(self.win.pad)
        self.win.set_active(False)
        self.win.close()
        self.assertTrue(self.win.shut)


if __name__ == "__main__":
    unittest.main()
