"""The settings window's own code (app.py) run against a stand-in for GTK, so every page, row builder, the
search, saving, undo and the camera rules run here without a display. It cannot show how the window
looks or catch a wrong GTK call name; the VM screenshot does that.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import json
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import app as APP  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402

# ---------------------------------------------------------------- a stand-in for gi.repository

_CLASSES = {}
DEFAULTS = {"text": "", "active": False, "selected": 0, "value": 0, "expanded": False, "selected_row": None,
            "collapsed": False}


class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return fake_class(cls.__name__ + "." + name)


class Fake(object, metaclass=_Meta):
    """Any widget, enum or helper: remembers set_x/get_x, children and signal handlers."""

    def __init__(self, *args, **props):
        self._props = dict(props)
        self._signals = {}
        self._children = []

    def __getattr__(self, name):
        if name.startswith("__") or name.startswith("_"):
            raise AttributeError(name)

        def method(*args, **kw):
            return self._call(name, args)
        return method

    def _call(self, name, args):
        if name == "connect":
            self._signals.setdefault(args[0], []).append((args[1], args[2:]))
            return len(self._signals)
        if name.startswith("set_") and len(args) == 1:
            if name in ("set_label", "set_icon_name"):          # a button shows its words or its icon, never both
                self._props.pop("icon_name" if name == "set_label" else "label", None)
            self._props[name[4:]] = args[0]
            return None
        if name.startswith("get_") and not args:
            prop = name[4:]
            return self._props.get(prop, DEFAULTS.get(prop, Fake()))
        if name in ("append", "add", "add_row", "add_suffix", "add_prefix", "pack_start", "pack_end",
                    "add_top_bar", "add_toast"):
            self._children.append(args[0])
        return Fake()

    def emit(self, signal, *args):
        for cb, extra in list(self._signals.get(signal, [])):
            cb(self, *(args + tuple(extra)))

    def walk(self):
        yield self
        for name in ("child", "content", "sidebar"):
            c = self._props.get(name)
            if isinstance(c, Fake):
                yield from c.walk()
        for c in self._children:
            if isinstance(c, Fake):
                yield from c.walk()


def fake_class(name):
    if name not in _CLASSES:
        _CLASSES[name] = _Meta(name, (Fake,), {})
    return _CLASSES[name]


class StringList(Fake):
    @classmethod
    def new(cls, words):
        out = cls()
        out.words = list(words)
        return out

    def append(self, word):
        self.words.append(word)

    def remove(self, i):
        del self.words[i]


class ListBox(Fake):
    def append(self, row):
        self._children.append(row)

    def get_row_at_index(self, i):
        return self._children[i] if 0 <= i < len(self._children) else None

    def select_row(self, row):
        self._props["selected_row"] = row
        self.emit("row-selected", row)


class Namespace(types.ModuleType):
    def __init__(self, name, special=None):
        super().__init__(name)
        self._special = special or {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._special.get(name) or fake_class(self.__name__ + "." + name)


class GLibStandIn(types.ModuleType):
    SOURCE_REMOVE = False

    class Error(Exception):
        pass

    def __init__(self):
        super().__init__("GLib")
        self.timeouts = {}
        self.next_id = 1

    def timeout_add(self, ms, fn):
        self.next_id += 1
        self.timeouts[self.next_id] = fn
        return self.next_id

    def source_remove(self, sid):
        self.timeouts.pop(sid, None)

    def idle_add(self, fn):
        fn()
        return 0

    @staticmethod
    def markup_escape_text(text):
        return text

    def run_timeouts(self):
        while self.timeouts:
            sid = sorted(self.timeouts)[0]
            self.timeouts.pop(sid)()


def install_fake_gi():
    glib = GLibStandIn()
    gtk = Namespace("Gtk", {"ListBox": ListBox, "StringList": StringList})
    repo = types.ModuleType("gi.repository")
    for name, mod in (("Gtk", gtk), ("GLib", glib), ("Adw", Namespace("Adw")), ("Gdk", Namespace("Gdk")),
                      ("Gio", Namespace("Gio")), ("Pango", Namespace("Pango")),
                      ("GdkPixbuf", Namespace("GdkPixbuf"))):
        setattr(repo, name, mod)
    gi = types.ModuleType("gi")
    gi.require_version = lambda *a: None
    gi.repository = repo
    return {"gi": gi, "gi.repository": repo}, glib


class SettingsWindow(unittest.TestCase):
    def switch_askaroo(self, on):
        self.askaroo = on
        return True

    def setUp(self):
        self.dock, self.askaroo = {"enabled": True, "icon_size": 56}, True
        self.tmp = tempfile.mkdtemp()
        env = {"HOME": self.tmp, "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
               "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "MOONMIRROR_SHARE": SHARE,
               "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run")}
        modules, self.glib = install_fake_gi()
        self.patches = [
            mock.patch.dict(os.environ, env),
            mock.patch.dict(sys.modules, modules),
            mock.patch.object(APP.A, "apply"),
            mock.patch.object(APP.A, "try_apply", return_value=""),
            mock.patch.object(APP.A, "restore"),
            # The dock on the screen and Askaroo: what they say, and what they are told.
            mock.patch.object(APP.A, "dock_settings", side_effect=lambda: dict(self.dock)),
            mock.patch.object(APP.A, "set_dock", side_effect=lambda **kw: self.dock.update(kw)),
            mock.patch.object(APP.A, "askaroo_shown", side_effect=lambda: self.askaroo),
            mock.patch.object(APP.A, "show_askaroo", side_effect=self.switch_askaroo),
            mock.patch.object(APP.G, "read_state", return_value={"active": False}),
            mock.patch.object(APP.G, "hold"),
            mock.patch.object(APP.G, "force_off"),
            # A camera is there unless a test says otherwise (never the development computer's own /sys).
            mock.patch.object(APP, "camera_problem", return_value=None),
            # The game menu is installed and this is no USB drive, unless a test says otherwise.
            mock.patch.object(APP.A, "menu_installed", return_value=True),
            mock.patch.object(APP.A, "live_usb", return_value=False),
        ]
        for p in self.patches:
            p.start()
        self.apply = APP.A.try_apply
        self.App, self.Window, self.Preview = APP._classes()
        self.Window.work = lambda _win, job, done: done(job())          # at once, no thread
        self.dialogs = dialogs = []

        class Dialog(Fake):
            """A question: `answer` presses one of its buttons."""

            def __init__(self, **props):
                super().__init__(**props)
                self.words, self.off = {}, {}

            def present(self, _win):
                dialogs.append(self)

            def add_response(self, rid, words):
                self.words[rid] = words

            def set_response_enabled(self, rid, on):
                self.off[rid] = not on

            def answer(self, rid):
                assert rid in self.words and not self.off.get(rid), rid
                self.emit("response", rid)
        sys.modules["gi.repository"].Adw._special["AlertDialog"] = Dialog

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.tmp)

    def window(self, look=None, section=None):
        if look is not None:
            L.save(look)
        return self.Window(self.App(), section)

    def saved(self):
        with open(L.look_path(), encoding="utf-8") as f:
            return json.load(f)

    @staticmethod
    def toast(win):
        return win.toasts._children[-1]._props if win.toasts._children else {}

    @staticmethod
    def notices(win):
        """The reasons on the page why rows do nothing, with the words on their buttons."""
        out = []
        for w in win.scroller.walk():
            if w._props.get("visible") is True and w._props.get("css_classes") == ["dim-label"] and w._children:
                b = w._children[0]._props
                if "title" in w._props:
                    out.append((w._props["title"], b.get("label") if b.get("visible", True) else None, w._children[0]))
        return out

    # ---------------------------------------------------------------- pages
    def test_opens_on_the_overview_with_the_six_cards(self):
        win = self.window()
        self.assertEqual(win.current, S.OVERVIEW)
        for key in ("appearance.mode", "wallpaper.animate", "gaze.enabled", "bar.position", "dock.enabled",
                    "performance.quality", "pointer.trail", "privacy.enabled", "privacy.shoulder",
                    "home.start_in", "home.material"):
            self.assertIn(key, win.built, key)
        self.assertEqual(self.window(section="performance").current, "games")      # old section name

    def test_every_setting_gets_a_widget_somewhere(self):
        win = self.window()
        shown = set()
        for pid in S.PAGE_IDS:
            win.select_sidebar(pid)
            self.assertEqual(win.current, pid)
            for key in S.keys_for(pid):
                self.assertIn(key, win.built, "%s: no widget for %s" % (pid, key))
            shown |= set(win.built)
        self.assertEqual(shown & set(L.SCHEMA), set(L.SCHEMA) - set(S.HIDDEN))

    def test_rows_grey_out_and_undo_arrows(self):
        win = self.window(section="privacy")
        _r, widget, _setter, _reset = win.built["privacy.lock_seconds"]
        self.assertFalse(widget._props["sensitive"])
        win.change("privacy.lock_when_away", True)
        self.assertTrue(widget._props["sensitive"])
        self.assertIsNone(win.built["privacy.enabled"][3])          # camera switch: no undo arrow
        reset = win.built["privacy.lock_when_away"][3]
        self.assertTrue(reset._props["visible"])
        win.revert_key("privacy.lock_when_away")
        self.assertFalse(win.look["privacy"]["lock_when_away"])
        self.assertFalse(reset._props["visible"])

    def test_switch_signal_reaches_the_look_and_is_saved(self):
        win = self.window(section="privacy")
        widget = win.built["privacy.shoulder"][1]
        widget._props["active"] = False
        widget.emit("notify::active", None)
        self.assertFalse(win.look["privacy"]["shoulder"])
        self.glib.run_timeouts()
        self.assertFalse(self.saved()["privacy"]["shoulder"])
        self.assertTrue(self.apply.called)

    def test_change_waits_then_saves_once(self):
        win = self.window(section="windows")
        for v in (14, 16, 18, 20):
            win.change("windows.rounding", v)
        self.assertEqual(len(self.glib.timeouts), 1)            # one pending save, not four
        self.glib.run_timeouts()
        self.assertEqual(self.saved()["windows"]["rounding"], 20)
        self.assertEqual(self.apply.call_count, 1)
        self.assertTrue(win.undo_btn._props["sensitive"])

    def test_bad_value_is_refused(self):
        win = self.window()
        win.change("bar.height", 999)
        self.assertEqual(win.look["bar"]["height"], L.defaults()["bar"]["height"])
        self.assertEqual(self.glib.timeouts, {})

    def test_undo_changes(self):
        win = self.window(section="windows")
        win.change("windows.rounding", 3)
        win.change_many(S.macro_changes("spacing", "spacious"))
        self.glib.run_timeouts()                                             # saved, so the undo is saved too
        self.assertEqual(self.saved()["windows"]["rounding"], 3)
        win.on_undo_all(None)
        self.assertEqual(win.look["windows"]["rounding"], L.defaults()["windows"]["rounding"])
        self.assertEqual(win.look["windows"]["gaps_out"], L.defaults()["windows"]["gaps_out"])
        self.glib.run_timeouts()
        self.assertEqual(self.saved()["windows"]["rounding"], L.defaults()["windows"]["rounding"])
        self.assertFalse(win.undo_btn._props["sensitive"])

    def test_closing_saves_what_is_pending(self):
        win = self.window()
        win.change("bar.height", 40)
        self.assertFalse(os.path.exists(L.look_path()))
        self.assertFalse(win.on_close(win))
        self.assertEqual(self.saved()["bar"]["height"], 40)

    # ---------------------------------------------------------------- the game menu's page
    @staticmethod
    def buttons(win):
        return [w for w in win.scroller.walk() if w._props.get("label") in ("Link tiles", "Open the game menu")]

    @staticmethod
    def sidebar_pages(win):
        return [r.page_id for r in win.sidebar._children]

    @staticmethod
    def titles(win):
        return [w._props.get("title") for w in win.scroller.walk()]

    def test_without_the_game_menu_nothing_of_it_shows(self):
        APP.A.menu_installed.return_value = False
        win = self.window()
        self.assertNotIn("game-menu", self.sidebar_pages(win))
        self.assertEqual(self.sidebar_pages(win), [S.OVERVIEW] + [p for p in S.PAGE_IDS if p != "game-menu"])
        self.assertNotIn("Home", self.titles(win))
        self.assertIn("Privacy", self.titles(win))                           # the other cards are there
        self.assertEqual(self.buttons(win), [])
        self.assertFalse([k for k in win.built if k.startswith("home.")])
        for text in ("game menu", "tile material", "home.start_in"):
            win.search.set_text(text)
            win.on_search(win.search)
            self.assertFalse([k for k in win.built if k.startswith("home.")], text)

    def test_asking_for_the_missing_page_by_name_says_so_and_shows_the_overview(self):
        APP.A.menu_installed.return_value = False
        with mock.patch.object(self.Window, "say") as say:
            win = self.window(section="game-menu")                           # `moonmirror open game-menu`
            say.assert_called_once_with("The game menu is not installed on this computer")
            self.assertEqual(win.current, S.OVERVIEW)
            win.select_sidebar("bar")
            win.select_sidebar("game-menu")                                  # the same words with the window open
            self.assertEqual(say.call_count, 2)
            self.assertEqual(win.current, S.OVERVIEW)

    def test_with_the_game_menu_its_page_and_card_show(self):
        win = self.window()
        self.assertIn("game-menu", self.sidebar_pages(win))
        self.assertIn("Home", self.titles(win))
        win.search.set_text("tile material")
        win.on_search(win.search)
        self.assertIn("home.material", win.built)

    def test_start_in_on_the_usb_drive_says_it_is_always_the_desktop(self):
        win = self.window(section="game-menu")
        widget = win.built["home.start_in"][1]
        self.assertEqual((widget._props["sensitive"], widget._props["subtitle"]), (True, "The next time you log in"))
        APP.A.live_usb.return_value = True
        win = self.window(section="game-menu")
        for page in ("game-menu", S.OVERVIEW):
            win.select_sidebar(page)
            widget = win.built["home.start_in"][1]
            self.assertFalse(widget._props["sensitive"], page)
            self.assertEqual(widget._props["subtitle"], "Yutu on the USB drive always starts in the desktop")
        win.change("bar.height", 40)                                         # no later update switches it on again
        self.assertFalse(widget._props["sensitive"])
        self.assertTrue(win.built["home.material"][1]._props["sensitive"])   # the menu itself works there

    def test_the_tiles_group_says_when_the_look_draws_them_flat(self):
        win = self.window(section="game-menu")
        hint = [item for kind, item in win.live_rows if kind == "tiles"][0]
        self.assertFalse(hint._props["visible"])
        win.change("performance.lite_desktop", True)
        self.assertTrue(hint._props["visible"])
        self.assertIn("Always light is on, so tiles are drawn flat", hint._props["title"])
        win.change("performance.lite_desktop", False)
        self.assertFalse(hint._props["visible"])

    def test_game_menu_buttons_ask_the_game_menu(self):
        GLib = sys.modules["gi.repository"].GLib
        started, waiting = [], []

        class Subprocess(object):
            code = 0

            @classmethod
            def new(cls, argv, _flags):
                if cls.code is None:                     # the program is gone
                    raise GLib.Error("no such file")
                started.append(argv)
                return cls()

            def wait_check_async(self, _cancel, done):
                waiting.append(lambda: done(self, None))

            def wait_check_finish(self, _res):
                if self.code:
                    raise GLib.Error("exit status %d" % self.code)
                return True
        gio = sys.modules["gi.repository"].Gio
        gio.Subprocess = Subprocess
        gio.SubprocessFlags = types.SimpleNamespace(STDOUT_SILENCE=1, STDERR_SILENCE=2)
        win = self.window(section="game-menu")
        found = self.buttons(win)
        self.assertEqual([b._props["label"] for b in found], ["Link tiles", "Open the game menu"])
        with mock.patch.object(win, "say") as say:
            for b in found:
                b.emit("clicked")
            self.assertEqual(started, [["yutu-terrace", "link"], ["yutu-terrace", "show"]])
            self.assertEqual(len(waiting), 2)
            waiting.pop()()                                                  # the menu took it: no message
            self.assertFalse(say.called)
            Subprocess.code = 1                                              # it could not start, or does not answer
            waiting.pop()()
            say.assert_called_once_with("The game menu could not be opened", urgent=True)
            win.select_sidebar(S.OVERVIEW)
            self.assertEqual([b._props["label"] for b in self.buttons(win)], ["Link tiles"])
            Subprocess.code = None
            self.buttons(win)[0].emit("clicked")
            self.assertEqual(say.call_count, 2)
            self.assertEqual(waiting, [])

    def test_putting_on_a_look_keeps_the_owners_settings(self):
        start = L.defaults()
        start["home"]["start_in"] = "menu"
        win = self.window(start, section="looks")
        preset = L.defaults()
        preset["name"], preset["home"]["material"], preset["bar"]["height"] = "Other", "paper", 50
        win.use_look(preset)
        self.assertEqual(self.dialogs, [])                                   # nothing of the owner's is at stake
        self.assertEqual(win.look["name"], "Other")
        self.assertEqual(win.look["bar"]["height"], 50)
        self.assertEqual(win.look["home"]["material"], "auto")
        self.assertEqual(win.look["home"]["start_in"], "menu")
        self.assertEqual(self.toast(win)["button_label"], "Undo")
        win.toasts._children[-1].emit("button-clicked")
        self.assertEqual((win.look["name"], win.look["bar"]["height"]), (start["name"], start["bar"]["height"]))
        self.assertEqual(win.look["home"]["start_in"], "menu")

    def test_a_shortened_list_stays_short_on_a_fresh_computer(self):
        win = self.window(section="advanced")
        self.assertFalse(os.path.exists(L.look_path()))
        for item in [d for d in win.look["performance"]["drop"] if d not in ("blur", "shadow")]:
            win.toggle_in_list("performance.drop", item, False)
        self.glib.run_timeouts()
        self.assertEqual(self.saved()["performance"]["drop"], ["blur", "shadow"])
        win.use_look(L.load_preset("Ink Wash"))
        self.glib.run_timeouts()
        self.assertEqual(win.look["performance"]["drop"], ["blur", "shadow"])
        self.assertEqual(self.saved()["performance"]["drop"], ["blur", "shadow"])

    def test_undo_changes_covers_the_owners_settings_too(self):
        win = self.window(section="bar")
        win.change("dock.enabled", False)
        win.change("home.start_in", "menu")
        self.glib.run_timeouts()
        self.assertFalse(self.dock["enabled"])
        win.on_undo_all(None)
        self.glib.run_timeouts()
        self.assertTrue(self.dock["enabled"])
        self.assertEqual(win.look["home"]["start_in"], "desktop")

    def test_a_key_that_is_in_use_is_not_taken(self):
        win = self.window(section="games")
        with mock.patch.object(win, "say") as say:
            win.change("performance.panic_key", "SUPER + H")
        self.assertIn("SUPER+H already does something else", say.call_args[0][0])
        self.assertEqual(win.look["performance"]["panic_key"], "SUPER + CTRL + 0")
        self.assertEqual(win.built["performance.panic_key"][1]._props["text"], "SUPER + CTRL + 0")
        self.assertEqual(self.glib.timeouts, {})

    # ---------------------------------------------------------------- camera rules
    def test_eye_click_while_the_window_is_open(self):
        start = L.defaults()
        start["gaze"]["enabled"] = True
        start["privacy"]["enabled"] = True
        win = self.window(start)
        disk = L.load()
        disk["gaze"]["enabled"] = False                  # the bar's eye: both off, behind the window's back
        disk["privacy"]["enabled"] = False
        L.save(disk)
        win.change("bar.height", 30)
        self.glib.run_timeouts()
        self.assertFalse(self.saved()["gaze"]["enabled"])
        self.assertFalse(self.saved()["privacy"]["enabled"])
        self.assertFalse(win.look["privacy"]["enabled"])

    def test_a_look_or_undo_never_turns_the_camera_on(self):
        win = self.window(section="looks")
        preset = L.defaults()
        preset["gaze"]["enabled"] = True
        preset["privacy"]["enabled"] = True
        win.use_look(preset)
        self.assertFalse(win.look["gaze"]["enabled"])
        self.assertFalse(win.look["privacy"]["enabled"])
        win.change("privacy.enabled", True)          # the owner's own switch
        win.on_undo_all(None)
        self.assertTrue(win.look["privacy"]["enabled"])

    # ---------------------------------------------------------------- search, looks, preview
    def test_search_shows_real_rows(self):
        win = self.window()
        win.search.set_text("blur")
        win.on_search(win.search)
        self.assertIn("windows.blur", win.built)
        win.search.set_text("zzzqqq")
        win.on_search(win.search)
        self.assertEqual(win.built, {})
        win.search.set_text("")
        win.on_search(win.search)
        self.assertEqual(win.current, S.OVERVIEW)

    def test_looks_mix_accent_and_reset(self):
        win = self.window(section="looks")
        win.use_mix("Tea Light")
        self.assertTrue(win.look["screen_fx"]["enabled"])
        win.pick_accent("#3FA77A")
        self.assertEqual(win.look["colors"]["accent"], "#3FA77A")
        win.select_sidebar(S.OVERVIEW)
        win.store_look("Mine")
        self.assertTrue(os.path.isfile(L.own_looks()["Mine"]))
        win.reset_all()
        self.assertEqual(win.look["name"], L.defaults()["name"])
        self.assertFalse(win.look["screen_fx"]["enabled"])

    def test_files_lists_and_hints(self):
        win = self.window(section="wallpaper")
        win.set_file("wallpaper.file", "/x/clip.webm")
        self.assertEqual(win.look["wallpaper"]["kind"], "video")
        self.assertEqual(win.built["wallpaper.file"][1]._props["subtitle"], "Clip")
        win.select_sidebar(S.OVERVIEW)
        name = [item for kind, item in win.live_rows if kind == "wallpaper-name"][0]
        self.assertEqual(name._props["subtitle"], "Clip")
        win.select_sidebar("sounds")
        win.toggle_in_list("widgets.show", "clock", True)
        self.assertEqual(win.look["widgets"]["show"], ["clock"])
        self.assertEqual(win.built["widgets.show"][1]._props["subtitle"], "Clock")
        win.set_list("bar.right", ["audio"])                  # bar items: saved and the page rebuilt
        self.assertEqual(win.look["bar"]["right"], ["audio"])
        win.select_sidebar("privacy")
        hint = [item for kind, item in win.live_rows if kind == "privacy"][0]
        self.assertFalse(hint._props["visible"])
        win.change("privacy.enabled", True)
        win.change("bar.enabled", False)
        self.assertTrue(hint._props["visible"])               # no bar and no dock: nowhere for the eye
        self.assertIn("Turn on the bar:", APP.privacy_hint(win.look))
        self.assertNotIn("dock", APP.privacy_hint(win.look))  # the dock on the screen has no eye

    def test_the_bar_switch_of_the_game_menu_is_told_from_other_changes(self):
        win = self.window(section="game-menu")
        win.change("home.menu_hides_bar", False)
        win.commit()
        win.change("home.menu_hides_bar", True)
        win.commit()
        was = self.apply.call_args[1]["was"]                  # apply.keep_bar stops the bar by this
        self.assertFalse(was["home"]["menu_hides_bar"])
        win.change("home.tilt", False)
        win.commit()
        self.assertTrue(self.apply.call_args[1]["was"]["home"]["menu_hides_bar"])

    def test_the_privacy_page_says_where_the_camera_rests(self):
        look = L.defaults()
        self.assertIsNone(APP.privacy_hint(look, menu=True))  # switched off: nothing to say
        look["privacy"]["enabled"] = True
        for hides in (True, False):
            look["home"]["menu_hides_bar"] = hides
            self.assertIn("While the game menu is your home it rests", APP.privacy_hint(look, menu=True))
            self.assertIsNone(APP.privacy_hint(look, menu=False))
        win = self.window(look, section="privacy")
        hint = [item for kind, item in win.live_rows if kind == "privacy"][0]
        self.assertTrue(hint._props["visible"])
        self.assertIn("guards the desktop only", hint._props["title"])
        self.assertIn("No camera", APP.privacy_hint(look, "missing", menu=True))

    def test_no_camera_says_so_under_both_switches_and_checks_only_when_needed(self):
        APP.camera_problem.return_value = "missing"
        win = self.window(section="wallpaper")
        hint = [item for kind, item in win.live_rows if kind == "gaze"][0]
        self.assertTrue(hint._props["visible"])
        self.assertEqual(hint._props["title"], "No camera found. The wallpaper stays still and faces forward.")
        self.assertEqual(APP.camera_problem.call_count, 1)        # once for the page shown
        win.change("wallpaper.speed", 1.5)
        win.change("wallpaper.speed", 1.25)
        self.assertEqual(APP.camera_problem.call_count, 1)        # other edits do not look again
        APP.camera_problem.return_value = None                    # a camera was plugged in
        win.change("gaze.enabled", True)                          # turning the switch looks again
        self.assertEqual(APP.camera_problem.call_count, 2)
        self.assertNotIn("No camera", hint._props["title"])
        APP.camera_problem.return_value = "missing"
        win.select_sidebar("privacy")                             # the privacy switch shares the check
        self.assertEqual(APP.camera_problem.call_count, 3)
        hint = [item for kind, item in win.live_rows if kind == "privacy"][0]
        self.assertTrue(hint._props["visible"])
        self.assertTrue(hint._props["title"].startswith("No camera found. The privacy screen"))

    # ---------------------------------------------------------------- putting on a look asks before it replaces
    def test_a_look_asks_before_it_replaces_own_changes(self):
        win = self.window(section="looks")
        keys = ["windows.rounding", "windows.gaps_in", "bar.height", "bar.font_size", "windows.border_size",
                "windows.gaps_out", "wallpaper.speed", "colors.accent"]
        values = [31, 3, 41, 15, 7, 33, 2.0, "#112233"]
        win.change_many(list(zip(keys, values)))
        win.use_look(L.load_preset("Ink Wash"))
        self.assertEqual(win.look["name"], "Yuehua 月华")                      # nothing happens before the answer
        dlg = self.dialogs[-1]
        self.assertEqual(dlg.words, {"cancel": "Cancel", "keep": "Keep mine", "look": "Use the look's"})
        self.assertEqual(sum(S.full_label(k) in dlg._props["body"] for k in keys), 6)
        self.assertIn("and 2 more", dlg._props["body"])
        dlg.answer("cancel")
        self.assertEqual((win.look["name"], win.look["windows"]["rounding"]), ("Yuehua 月华", 31))
        win.use_look(L.load_preset("Ink Wash"))
        self.dialogs[-1].answer("keep")
        self.assertEqual(win.look["name"], "Ink Wash")
        self.assertEqual([L.get_key(win.look, k) for k in keys], values)
        self.assertEqual(win.look["colors"]["background"], L.load_preset("Ink Wash")["colors"]["background"])
        win.toasts._children[-1].emit("button-clicked")                      # Undo stays
        self.assertEqual((win.look["name"], win.look["windows"]["rounding"]), ("Yuehua 月华", 31))
        win.use_look(L.load_preset("Ink Wash"))
        self.dialogs[-1].answer("look")
        self.assertEqual(win.look["windows"]["rounding"], L.load_preset("Ink Wash")["windows"]["rounding"])

    def test_an_imported_look_asks_too_and_lands_on_no_other(self):
        win = self.window(section="looks")
        mine = L.defaults()
        mine["bar"]["height"] = 44
        L.save_own(mine, "Mine")
        theirs = os.path.join(self.tmp, "theirs.json")
        mine["name"], mine["bar"]["height"] = "Mine", 60
        L.save(mine, theirs)
        win.change("bar.height", 50)
        picked = types.SimpleNamespace(open_finish=lambda _r: types.SimpleNamespace(get_path=lambda: theirs))
        opened = []
        sys.modules["gi.repository"].Gtk._special["FileDialog"] = type("FileDialog", (Fake,), {
            "open": lambda _s, _w, _c, done: opened.append(done)})
        win.do_import()
        opened[-1](picked, None)
        self.assertEqual(sorted(L.own_looks()), ["Mine", "Mine 2"])          # the earlier look is untouched
        self.assertEqual(L.load(L.own_looks()["Mine"])["bar"]["height"], 44)
        self.assertTrue([t for t in win.toasts._children if "named Mine 2" in t._props["title"]])
        self.assertIn("Bar thickness", self.dialogs[-1]._props["body"])
        self.dialogs[-1].answer("look")
        self.assertEqual((win.look["name"], win.look["bar"]["height"]), ("Mine 2", 60))
        with open(theirs, "w", encoding="utf-8") as f:
            f.write("no look at all")
        opened[-1](picked, None)
        self.assertEqual(self.toast(win)["title"], "This file is not a look, or it is damaged")

    # ---------------------------------------------------------------- own looks: a name, no overwriting, delete
    def save_dialog(self, name):
        """Type a name into the open save question."""
        dlg = self.dialogs[-1]
        entry = dlg._props["extra_child"]
        entry._props["text"] = name
        entry.emit("changed")
        return dlg

    def test_saving_asks_for_a_name_and_never_lands_on_another_look(self):
        win = self.window(section="looks")
        win.change("bar.height", 44)
        [b for b in win.scroller.walk() if b._props.get("header_suffix")][0]._props["header_suffix"].emit("clicked")
        dlg = self.dialogs[-1]
        self.assertEqual(dlg._props["extra_child"]._props["text"], "Yuehua 月华 2")
        dlg = self.save_dialog("Full Moon")                                  # a ready-made look's name is never taken
        self.assertTrue(dlg.off["save"])
        self.assertEqual(dlg._props["body"], "That name is taken. Pick another one.")
        self.assertTrue(self.save_dialog("a/b").off["save"])
        self.assertTrue(self.save_dialog("").off["save"])
        self.save_dialog("Evening").answer("save")
        self.assertEqual(L.load(L.own_looks()["Evening"])["bar"]["height"], 44)
        self.assertEqual(win.look["name"], "Evening")                        # it is the look in use now
        win.change("bar.height", 50)
        win.save_mine()
        self.save_dialog("evening").answer("save")                           # an own look has it: ask
        self.assertEqual(self.dialogs[-1].words["other"], "Use another name")
        self.dialogs[-1].answer("other")
        self.assertEqual(self.dialogs[-1]._props["extra_child"]._props["text"], "evening 2")
        self.dialogs[-1].answer("cancel")
        self.assertEqual(L.load(L.own_looks()["Evening"])["bar"]["height"], 44)
        win.save_mine()
        self.save_dialog("evening").answer("save")
        self.dialogs[-1].answer("replace")
        self.assertEqual(L.load(L.own_looks()["Evening"])["bar"]["height"], 50)
        self.assertEqual(list(L.own_looks()), ["Evening"])

    def test_own_looks_stand_first_and_can_be_deleted(self):
        win = self.window(section="looks")
        self.assertNotIn("Your looks", self.titles(win))
        win.change("bar.height", 44)
        win.store_look("Evening")
        titles = [t for t in self.titles(win) if t in ("Your looks", "Ready-made looks")]
        self.assertEqual(titles, ["Your looks", "Ready-made looks"])
        saves = [w for w in win.scroller.walk() if getattr(w._props.get("header_suffix"), "_props", {}).get("label")
                 == "Save as my look"]
        self.assertEqual(len(saves), 1)
        bins = [w for w in win.scroller.walk() if str(w._props.get("tooltip_text")).startswith("Delete")]
        self.assertEqual([b._props["tooltip_text"] for b in bins], ["Delete Evening"])     # only own looks
        bins[0].emit("clicked")
        self.assertIn("keeps looking the way it does now", self.dialogs[-1]._props["body"])
        self.dialogs[-1].answer("cancel")
        self.assertIn("Evening", L.own_looks())
        bins[0].emit("clicked")
        self.dialogs[-1].answer("delete")
        self.assertEqual(L.own_looks(), {})
        self.assertEqual((win.look["name"], win.look["bar"]["height"]), ("Evening", 44))       # it stays on

    def test_a_look_that_is_saved_nowhere_is_not_replaced_without_a_question(self):
        win = self.window(section="looks")
        win.store_look("Mine")
        win.change("windows.rounding", 31)
        win.change("colors.accent", "#112233")
        win.delete_look("Mine")
        self.assertEqual(self.dialogs, [])
        win.use_look(L.load_preset("Ink Wash"))                              # the reviewer's case
        dlg = self.dialogs[-1]
        self.assertEqual(dlg._props["body"], "Ink Wash replaces the look you have now, which is not saved.")
        self.assertEqual(dlg.words, {"cancel": "Cancel", "look": "Use the look", "save": "Save it first"})
        dlg.answer("cancel")
        self.assertEqual((win.look["name"], win.look["windows"]["rounding"]), ("Mine", 31))
        win.use_look(L.load_preset("Ink Wash"))
        self.dialogs[-1].answer("save")
        self.assertEqual(self.dialogs[-1]._props["extra_child"]._props["text"], "Mine")
        self.dialogs[-1].answer("cancel")                                    # not saved: not replaced either
        self.assertEqual((win.look["name"], win.look["windows"]["rounding"]), ("Mine", 31))
        win.use_look(L.load_preset("Ink Wash"))
        self.dialogs[-1].answer("save")
        asked = len(self.dialogs)
        self.dialogs[-1].answer("save")
        self.assertEqual(L.load(L.own_looks()["Mine"])["windows"]["rounding"], 31)
        self.assertEqual(win.look["name"], "Ink Wash")                       # saved, so it goes on with no more words
        self.assertEqual(len(self.dialogs), asked)
        win.delete_look("Mine")
        win.use_look(L.load_preset("Neon Karst"))                            # a saved look is on: nothing at stake
        self.assertEqual((win.look["name"], len(self.dialogs)), ("Neon Karst", asked))

    def test_a_name_that_was_only_typed_is_not_a_saved_look(self):
        start = L.load_preset("Ink Wash")
        start["name"], start["bar"]["height"] = "Typed once", 44
        win = self.window(start, section="looks")
        win.use_look(L.load_preset("Ink Wash"))
        self.assertIn("which is not saved", self.dialogs[-1]._props["body"])
        self.dialogs[-1].answer("look")
        self.assertEqual((win.look["name"], win.look["bar"]["height"]),
                         ("Ink Wash", L.load_preset("Ink Wash")["bar"]["height"]))
        same = L.clean(win.look)                                             # only the name differs: nothing is lost
        win.look["name"] = "Typed again"
        win.use_look(same)
        self.assertEqual((win.look["name"], len(self.dialogs)), ("Ink Wash", 1))

    def test_saving_first_goes_on_through_the_question_about_the_name(self):
        win = self.window(section="looks")
        L.save_own(L.defaults(), "Evening")
        win.look["name"], win.look["bar"]["height"] = "Typed once", 44
        for answer, name in (("other", "evening 2"), ("replace", "Evening")):
            win.use_look(L.load_preset("Ink Wash"))
            self.dialogs[-1].answer("save")
            self.save_dialog("evening").answer("save")
            self.dialogs[-1].answer(answer)
            if answer == "other":
                self.dialogs[-1].answer("save")
            self.assertEqual(L.load(L.own_looks()[name])["bar"]["height"], 44)
            self.assertEqual(win.look["name"], "Ink Wash")
            win.look["name"], win.look["bar"]["height"] = "Typed once", 44

    def test_the_look_in_use_is_marked_and_first(self):
        win = self.window(section="looks")

        def tiles():
            out = []
            for w in win.scroller.walk():
                tip = str(w._props.get("tooltip_text"))
                if tip.startswith("Use ") or ": in use" in tip:
                    out.append(tip)
            return out
        self.assertEqual(tiles()[0], "Yuehua 月华: in use")
        self.assertEqual(sum("in use" in t for t in tiles()), 1)
        win.change("bar.height", 44)                                         # without rebuilding the page
        self.assertEqual(tiles()[0], "Yuehua 月华: in use, changed")
        win.change("bar.height", L.defaults()["bar"]["height"])
        win.use_look(L.load_preset("Neon Karst"))
        self.assertEqual(tiles()[0], "Neon Karst: in use")
        win.select_sidebar(S.OVERVIEW)
        self.assertEqual(tiles()[:2], ["Neon Karst: in use", "Use Yuehua 月华"])
        labels = [w._props.get("label") for w in win.scroller.walk()]
        self.assertIn("In use", labels)

    # ---------------------------------------------------------------- the look file has other writers
    def outside(self, key, value):
        """Another program changes one setting while the window is open."""
        look = L.load()
        L.set_key(look, key, value)
        L.save(look)

    def test_a_change_from_elsewhere_is_kept_and_shown(self):
        win = self.window(L.defaults(), section="games")
        self.outside("performance.lite_desktop", True)                       # the panic key
        win.change("performance.allow_tearing", True)                        # the monitor has not told yet
        self.glib.run_timeouts()
        self.assertTrue(self.saved()["performance"]["lite_desktop"])
        self.assertTrue(self.saved()["performance"]["allow_tearing"])
        self.assertTrue(win.built["performance.lite_desktop"][1]._props["active"])
        self.outside("performance.lite_desktop", False)
        win.monitor.emit("changed", None, None, None)
        self.assertFalse(win.built["performance.lite_desktop"][1]._props["active"])
        self.assertEqual(self.glib.timeouts, {})                             # taking over writes nothing
        win.on_undo_all(None)                                                # undoes this window's change only
        self.glib.run_timeouts()
        self.assertFalse(self.saved()["performance"]["allow_tearing"])
        self.assertFalse(self.saved()["performance"]["lite_desktop"])

    def test_a_broken_look_file_does_not_empty_the_window(self):
        start = L.defaults()
        start["bar"]["height"] = 44
        win = self.window(start)
        with open(L.look_path(), "w", encoding="utf-8") as f:
            f.write('{"bar": ')                                              # half written
        win.monitor.emit("changed", None, None, None)
        self.assertEqual(win.look["bar"]["height"], 44)
        win.change("bar.font_size", 15)
        self.glib.run_timeouts()
        self.assertEqual((self.saved()["bar"]["height"], self.saved()["bar"]["font_size"]), (44, 15))

    def test_the_file_monitor_stops_with_the_window(self):
        win = self.window()
        self.assertTrue(os.path.isdir(os.path.dirname(L.look_path())))       # GLib would poll for a missing folder
        monitor = win.monitor
        with mock.patch.object(type(monitor), "cancel", create=True) as cancel:
            self.assertFalse(win.on_close(win))
        cancel.assert_called_once_with()
        self.assertIsNone(win.monitor)

    # ---------------------------------------------------------------- a change that did not work
    def test_a_change_that_cannot_be_saved_is_put_back_and_can_be_tried_again(self):
        win = self.window(L.defaults(), section="bar")
        with mock.patch.object(APP.L, "update", side_effect=OSError("disk full")), \
                mock.patch.object(sys, "stderr"):
            win.change("bar.enabled", False)
            self.glib.run_timeouts()
        self.assertTrue(win.look["bar"]["enabled"])
        self.assertTrue(win.built["bar.enabled"][1]._props["active"])
        self.assertFalse(self.apply.called)
        toast = self.toast(win)
        self.assertEqual((toast["title"], toast["button_label"]), ("This change could not be saved.", "Try again"))
        self.assertIs(toast["priority"], sys.modules["gi.repository"].Adw.ToastPriority.HIGH)
        win.toasts._children[-1].emit("button-clicked")
        self.assertFalse(self.saved()["bar"]["enabled"])
        self.assertFalse(win.built["bar.enabled"][1]._props["active"])

    def test_a_change_that_was_not_applied_says_so(self):
        win = self.window(section="bar")
        self.apply.return_value = "Some parts did not take the change: bar."
        win.change("bar.height", 40)
        self.glib.run_timeouts()
        self.assertEqual(self.toast(win)["title"], "Some parts did not take the change: bar.")
        self.assertEqual(win.look["bar"]["height"], 40)                      # it is saved, so the row says so
        self.apply.return_value = ""
        win.toasts._children[-1].emit("button-clicked")                      # saved already: only applied once more
        self.assertEqual(self.apply.call_count, 2)
        self.assertEqual(self.saved()["bar"]["height"], 40)

    def test_closing_waits_when_the_last_change_failed(self):
        win = self.window()
        self.apply.return_value = "The change could not be applied."
        win.change("bar.height", 40)
        self.assertTrue(win.on_close(win))                                   # the message can be read
        self.assertIsNotNone(win.monitor)
        self.assertFalse(win.on_close(win))

    # ---------------------------------------------------------------- reset
    def test_reset_puts_on_the_standard_look_at_once_with_undo(self):
        win = self.window(L.load_preset("Ink Wash"))
        APP.A.restore.reset_mock()
        win.ask_reset_all()
        self.assertIn("The dock, sounds, text size", self.dialogs[-1]._props["body"])
        self.dialogs[-1].answer("cancel")
        self.assertEqual(win.look["name"], "Ink Wash")
        win.ask_reset_all()
        self.dialogs[-1].answer("reset")
        self.assertEqual(self.saved()["name"], "Yuehua 月华")                  # saved and applied, no waiting
        self.assertEqual(self.apply.call_args[0][0]["name"], "Yuehua 月华")
        self.assertFalse(APP.A.restore.called)
        self.assertTrue(win.undo_btn._props["sensitive"])
        self.assertNotIn("Log out", self.toast(win)["title"])
        win.toasts._children[-1].emit("button-clicked")
        self.glib.run_timeouts()
        self.assertEqual(self.saved()["name"], "Ink Wash")

    def test_reset_keeps_and_saves_the_camera_and_privacy_switches(self):
        start = L.load_preset("Ink Wash")
        start["privacy"].update(enabled=True, lock_when_away=True)
        start["gaze"]["enabled"] = True
        start["fonts"]["size"] = 15
        win = self.window(start, section="privacy")
        win.reset_all()
        self.assertEqual(self.saved()["name"], "Yuehua 月华")
        for key, value in (("privacy.enabled", True), ("privacy.lock_when_away", True), ("gaze.enabled", True),
                           ("fonts.size", 15)):
            self.assertEqual(L.get_key(self.saved(), key), value, key)       # still so after the next login
        self.assertTrue(win.built["privacy.enabled"][1]._props["active"])

    # ---------------------------------------------------------------- game mode is only previewed
    def test_preview_game_mode_changes_only_the_picture(self):
        APP.G.read_state.return_value = {"active": True}
        win = self.window()
        self.assertFalse(win.game_preview)                                   # not the real state
        self.assertEqual(win.game_btn._props["label"], "Preview game mode")
        for on in (True, False):
            win.game_btn._props["active"] = on
            win.game_btn.emit("toggled")
            self.assertEqual(win.game_preview, on)
        self.assertFalse(APP.G.hold.called or APP.G.force_off.called)

    # ---------------------------------------------------------------- a row that does nothing says why
    def test_a_moving_file_says_that_moving_is_off(self):
        win = self.window(section="wallpaper")
        off = "Moving wallpaper is off, so this stands still."
        self.assertNotIn(off, [n[0] for n in self.notices(win)])
        win.set_file("wallpaper.file", "/x/clip.webm")
        self.assertFalse(win.look["wallpaper"]["animate"])                   # not switched on without a word
        button = [b for title, _w, b in self.notices(win) if title == off][0]
        self.assertEqual(button._props["label"], "Turn on")
        button.emit("clicked")
        self.assertTrue(win.look["wallpaper"]["animate"])
        self.assertTrue(win.built["wallpaper.animate"][1]._props["active"])
        self.assertNotIn(off, [n[0] for n in self.notices(win)])

    def test_rows_under_always_light_are_grey_and_say_why_once(self):
        win = self.window(section="windows")
        self.assertTrue(win.built["windows.blur"][1]._props["sensitive"])
        win.change("performance.lite_desktop", True)
        self.assertFalse(win.built["windows.blur"][1]._props["sensitive"])
        self.assertTrue(win.built["windows.rounding"][1]._props["sensitive"])
        said = [n for n in self.notices(win) if n[0].startswith("Always light is on")]
        self.assertEqual(len(said), len({n[0] for n in said}))
        self.assertEqual({n[1] for n in said}, {"Turn off"})
        said[0][2].emit("clicked")
        self.assertFalse(win.look["performance"]["lite_desktop"])
        self.assertTrue(win.built["windows.blur"][1]._props["sensitive"])
        self.assertFalse([n for n in self.notices(win) if n[0].startswith("Always light")])

    def test_the_tilt_says_that_motion_is_off(self):
        win = self.window(section="game-menu")
        win.change("animations.style", "off")
        self.assertFalse(win.built["home.tilt"][1]._props["sensitive"])
        button = [b for title, _w, b in self.notices(win) if "tiles do not tilt" in title][0]
        self.assertEqual(button._props["label"], "Turn on")
        button.emit("clicked")
        self.assertNotEqual(win.look["animations"]["style"], "off")
        self.assertTrue(win.built["home.tilt"][1]._props["sensitive"])

    def test_the_way_out_belongs_to_the_reason_that_is_shown(self):
        look = L.defaults()
        look["windows"]["blur"] = True
        look["performance"].update(lite_desktop=True, quality="light")
        self.assertEqual(APP.way_out(look, "windows.blur")[:2], ("performance.lite_desktop", False))
        look["performance"]["lite_desktop"] = False
        self.assertEqual(APP.way_out(look, "windows.blur")[:2], ("performance.quality", "balanced"))
        look["performance"]["quality"] = "balanced"
        self.assertIsNone(APP.way_out(look, "windows.blur"))
        look["performance"]["quality"] = "rich"
        look["windows"]["shadow"] = False                     # Rich gives windows a shadow whatever the switch says
        self.assertEqual(APP.way_out(look, "windows.shadow")[:2], ("performance.quality", "balanced"))

    def test_moving_the_bar_changes_what_can_be_added(self):
        look = L.defaults()
        for side in ("left", "center", "right"):
            look["bar"][side] = [m for m in look["bar"][side] if m != "window"]
        win = self.window(look, section="bar")
        for position, there in (("left", False), ("top", True)):
            offered = []
            real = APP.addable_items
            with mock.patch.object(APP, "addable_items", side_effect=lambda k, l: offered.append(real(k, l)) or offered[-1]):
                win.change("bar.position", position)
                self.glib.run_timeouts()
            self.assertTrue(offered, position)                 # the page was built again
            self.assertEqual({"window" in items for items in offered}, {there}, position)

    def test_every_reason_that_can_stand_on_another_page_has_a_button(self):
        for other, bad in (("performance.lite_desktop", True), ("performance.quality", "light"),
                           ("animations.reduce_motion", True), ("animations.style", "off"),
                           ("wallpaper.animate", False)):
            blocked = 0
            for kind in ("image", "video", "shader"):
                free = L.defaults()
                free["wallpaper"].update(kind=kind, animate=True)
                free["windows"].update(blur=True, border_spin=True)
                free["screen_fx"].update(enabled=True, grain=0.4, scanlines=0.4, edge_glow=0.4)
                free["pointer"]["trail"] = [o for o in L.SCHEMA["pointer.trail"][1].options if o != "off"][0]
                free["widgets"]["show"] = ["clock", "note"]
                look = L.clean(free)
                L.set_key(look, other, bad)
                for key in L.SCHEMA:
                    if S.blocked_by(look, key) and not S.blocked_by(free, key):
                        blocked += 1
                        out = APP.way_out(look, key)
                        self.assertIsNotNone(out, (other, key, S.blocked_by(look, key)))
                        self.assertEqual(out[0], other, key)
                        L.set_key(look, *out[:2])
                        self.assertEqual(S.blocked_by(look, key), "", key)
                        L.set_key(look, other, bad)
            self.assertGreater(blocked, 0, other)

    def test_reduce_motion_can_be_turned_off_where_it_is_in_the_way(self):
        # look.py does not take the key yet (S.UPCOMING), so no real look has it on. This is the window once it does.
        added = mock.patch.dict(L.SCHEMA, {"animations.reduce_motion": L.SCHEMA["home.tilt"]})
        added.start()
        self.addCleanup(added.stop)
        for page, key in (("effects", "pointer.trail"), ("bar", "bar.motion"), ("game-menu", "home.tilt"),
                          (S.OVERVIEW, "pointer.trail")):
            start = L.defaults()
            start["animations"]["reduce_motion"] = True
            start["bar"]["style"] = S.find_row("bar.motion")[2].requires[1][0]
            win = self.window(start, section=page)
            said = [n for n in self.notices(win) if n[0].startswith("Reduce motion is on")]
            self.assertTrue(said, page)
            self.assertEqual({n[1] for n in said}, {"Turn off"}, page)
            self.assertFalse(win.built[key][1]._props["sensitive"], page)
            said[0][2].emit("clicked")
            self.assertFalse(win.look["animations"]["reduce_motion"])
            self.assertTrue(win.built[key][1]._props["sensitive"], page)

    def test_the_lit_mix_follows_every_change(self):
        win = self.window(section="effects")

        def lit():
            return [w._props["label"] for w in win.scroller.walk()
                    if w._props.get("css_classes") == ["suggested-action"]]

        def own():
            return [w._props["visible"] for w in win.scroller.walk() if w._props.get("label") == "Your own"]
        self.assertEqual((lit(), own()), (["Off"], [False]))
        win.change("screen_fx.grain", 0.37)                                  # a slider turns the effects on
        self.assertTrue(win.look["screen_fx"]["enabled"])
        self.assertEqual((lit(), own()), ([], [True]))
        win.revert_key("screen_fx.grain")
        self.assertFalse(win.look["screen_fx"]["enabled"])
        self.assertEqual((lit(), own()), (["Off"], [False]))
        win.use_mix("Tea Light")
        self.assertEqual(lit(), ["Tea Light"])

    def test_a_macro_without_a_lit_button_says_who_set_it(self):
        win = self.window(L.load_preset("Neon Karst"))
        row = [w for w in win.scroller.walk() if w._props.get("title") == "Corners"][0]
        self.assertEqual(row._props["subtitle"], "Set by the look")
        win.change_many(S.macro_changes("corners", "round"))
        self.assertEqual(row._props["subtitle"], "")
        win.change("windows.rounding", 33)
        self.assertEqual(row._props["subtitle"], "Set by you")

    # ---------------------------------------------------------------- names
    def test_cards_search_and_messages_use_full_names(self):
        win = self.window()
        self.assertEqual(win.built["bar.position"][1]._props["title"], "Bar position")
        win.change("bar.position", "bottom")
        self.assertEqual(self.toast(win)["title"], "Bar position: Bottom")
        win.search.set_text("size")
        win.on_search(win.search)
        titles = [w._props["title"] for _r, w, _s, _b in win.built.values()]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertIn("Askaroo's size", titles)
        win.select_sidebar("bar")
        self.assertEqual(win.built["bar.position"][1]._props["title"], "Position")       # its group says "Bar"

    def test_accents_and_border_colours_have_names(self):
        win = self.window(section="windows")
        tips = [str(w._props.get("tooltip_text")) for w in win.scroller.walk()]
        self.assertTrue([t for t in tips if t.startswith("Border colour 2: ")])

        def ends():
            return [w._props["sensitive"] for w in win.scroller.walk()
                    if w._props.get("tooltip_text") in ("Add a colour", "Remove the last colour")]
        self.assertEqual(ends(), [True, True])
        for _i in range(3):
            win.grow_colors("windows.border_colors", 1)
        self.assertEqual(ends(), [False, True])
        for _i in range(5):
            win.grow_colors("windows.border_colors", -1)
        self.assertEqual(ends(), [True, False])
        win.select_sidebar(S.OVERVIEW)
        self.assertFalse([w for w in win.scroller.walk() if str(w._props.get("tooltip_text")).startswith("#")])

    # ---------------------------------------------------------------- typed text, lists, files
    def typed(self, win, key, text):
        row = win.built[key][1]
        row._props["text"] = text
        row.emit("apply")
        return row._props["text"]

    def test_the_panic_key_can_be_typed_loosely(self):
        win = self.window(section="games")
        self.assertEqual(self.typed(win, "performance.panic_key", "ctrl+alt+p"), "CTRL + ALT + P")
        self.assertEqual(win.look["performance"]["panic_key"], "CTRL + ALT + P")
        with mock.patch.object(sys, "stderr"):
            self.assertEqual(self.typed(win, "performance.panic_key", "Super+"), "CTRL + ALT + P")
        self.assertEqual(self.toast(win)["title"], "This key cannot be used. Type it like Super+Ctrl+0.")
        self.assertEqual(self.typed(win, "performance.panic_key", "§§§"), "CTRL + ALT + P")
        self.assertEqual(win.look["performance"]["panic_key"], "CTRL + ALT + P")

    def test_refused_text_goes_back_with_one_plain_sentence(self):
        win = self.window(section="advanced")
        before = win.built["performance.game_classes"][1]._props["text"]
        with mock.patch.object(sys, "stderr"):
            self.assertEqual(self.typed(win, "performance.game_classes", "[broken"), before)
        toast = self.toast(win)
        self.assertEqual(toast["title"], "Up to 32 patterns, separated by commas.")
        self.assertIs(toast["priority"], sys.modules["gi.repository"].Adw.ToastPriority.HIGH)     # not behind Undo
        self.assertEqual(self.glib.timeouts, {})

    def test_the_camera_is_picked_from_a_list(self):
        self.assertEqual(S.control_for("gaze.device", S.find_row("gaze.device")[2]), "camera")
        base = os.path.join(self.tmp, "sys", "class", "video4linux")
        for node, index, name in (("video0", "0", "Front camera"), ("video1", "1", "Front camera"),
                                  ("video2", "0", "Desk camera"), ("video10", "0", "Desk camera")):
            os.makedirs(os.path.join(base, node))
            for f, text in (("index", index), ("name", name)):
                with open(os.path.join(base, node, f), "w", encoding="utf-8") as fh:
                    fh.write(text + "\n")
        self.assertEqual(APP.cameras(os.path.join(self.tmp, "nowhere")), [])
        found = APP.cameras(self.tmp)
        self.assertEqual(found, [("/dev/video0", "Front camera"), ("/dev/video2", "Desk camera"),
                                 ("/dev/video10", "Desk camera 2")])
        start = L.defaults()
        start["gaze"]["device"] = "/dev/video7"
        with mock.patch.object(APP, "cameras", return_value=found) as asked:
            win = self.window(start, section="wallpaper")
            self.assertEqual(asked.call_count, 1)
            row = win.built["gaze.device"][1]
            self.assertEqual(self.entries(row), ["Automatic", "Front camera", "Desk camera", "Desk camera 2",
                                                 "Not connected"])
            self.assertEqual(row._props["selected"], 4)
            row._props["selected"] = 2
            row.emit("notify::selected", None)
        self.assertEqual(win.look["gaze"]["device"], "/dev/video2")

    @staticmethod
    def entries(row):
        return row._props["model"].words

    def test_the_away_time_is_a_list_with_never(self):
        start = L.defaults()
        start["privacy"].update(enabled=True, away_seconds=45)               # typed in an earlier version
        win = self.window(start, section="privacy")
        row = win.built["privacy.away_seconds"][1]
        words = self.entries(row)
        self.assertEqual(words[0], "Never")
        self.assertEqual(words[row._props["selected"]], "45 seconds")
        row._props["selected"] = 0
        row.emit("notify::selected", None)
        self.assertIs(type(win.look["privacy"]["away_seconds"]), int)
        self.assertEqual(win.look["privacy"]["away_seconds"], 0)

    def test_a_value_set_elsewhere_gets_its_own_entry(self):
        win = self.window(L.defaults(), section="privacy")
        self.outside("privacy.away_seconds", 77)
        win.monitor.emit("changed", None, None, None)
        row = win.built["privacy.away_seconds"][1]
        self.assertEqual(self.entries(row)[row._props["selected"]], "77 seconds")

    def test_bar_items_that_always_show_are_locked_and_each_item_is_offered_once(self):
        with mock.patch.object(APP.R, "BACKLIGHT_FINDER", return_value=True):
            win = self.window(section="bar")
            row = win.built["bar.right"][1]
            lines = {c._props["title"]: c for c in row._children if "title" in c._props}
            for name in ("Bluetooth", "Notifications", "Power menu", "Brightness"):
                self.assertEqual(lines[name]._props["subtitle"], "Always shown", name)
                self.assertEqual(lines[name]._children, [], name)            # no button: it would do nothing
                self.assertIn(name, row._props["subtitle"])
            offered = self.entries(lines["Add an item"])
            for name in ("Clock", "Seal", "Bluetooth", "Brightness", "Camera eye"):
                self.assertNotIn(name, offered, name)                        # on the bar already
            self.assertIn("Processor", offered)
            win.set_list("bar.left", ["yutu", "notify"])                     # moved by hand: stays, cannot be removed
            left = {c._props["title"]: c for c in win.built["bar.left"][1]._children if "title" in c._props}
            tips = [b._props["tooltip_text"] for b in left["Notifications"]._children]
            self.assertEqual(tips, ["Move earlier", "Move later"])
            self.assertIn("Remove", [b._props["tooltip_text"] for b in left["Seal"]._children])

    def test_the_file_window_offers_what_fits_the_row(self):
        endings = dict(APP.file_filters("wallpaper.file"))
        self.assertIn(".mp4", endings["Pictures and videos"])
        self.assertIn(".png", endings["Pictures and videos"])
        self.assertEqual(set(endings["Moving pictures and videos"]), {".gif", ".mp4", ".webm", ".mkv", ".mov"})
        self.assertFalse(set(endings["Pictures"]) & set(endings["Moving pictures and videos"]))
        self.assertIn(".frag", dict(APP.file_filters("wallpaper.shader_file"))["Living art files"])
        self.assertIn(".ogg", dict(APP.file_filters("sounds.notify_file"))["Sounds"])
        win = self.window(section="wallpaper")
        win.set_file("wallpaper.file", "/x/letter.odt")
        self.assertEqual(self.toast(win)["title"], "This file cannot be used as a wallpaper.")
        self.assertEqual(win.look["wallpaper"]["file"], L.defaults()["wallpaper"]["file"])
        self.assertFalse(win.built["wallpaper.animate"][1]._props["sensitive"])          # a still picture
        shown = []
        sys.modules["gi.repository"].Gtk._special["FileDialog"] = type("FileDialog", (Fake,), {
            "open": lambda dlg, _w, _c, _done: shown.append(dlg)})
        win.pick_file("wallpaper.file")
        filters = shown[-1]._props["filters"]._children                      # the window really asks with them
        self.assertEqual([f._props["name"] for f in filters],
                         ["Pictures and videos", "Pictures", "Moving pictures and videos"])
        self.assertIn("mp4", filters[0]._children)
        self.assertNotIn("mp4", filters[1]._children)

    def test_theme_rows_show_the_names_the_themes_give_themselves(self):
        with mock.patch.object(APP.S, "installed_themes", return_value=["Soft_Light", "sea-dark"]), \
                mock.patch.object(APP, "theme_names", return_value=["Soft Light arrows", "Sea"]):
            win = self.window(section="advanced")
            widget, setter = win.row_theme(S.find_row("cursor.theme")[2], "sea-dark")
        self.assertEqual(self.entries(widget), ["Soft Light arrows", "Sea"])
        self.assertEqual(widget._props["selected"], 1)
        with win.quiet():
            setter("Night_Owl")                                              # set elsewhere, not installed here
        self.assertEqual(self.entries(widget)[-1], "Night Owl")
        widget._props["selected"] = 0
        widget.emit("notify::selected", None)
        self.assertEqual(win.look["cursor"]["theme"], "Soft_Light")          # the folder is what is stored

    def test_the_plain_colour_has_its_button_beside_it(self):
        win = self.window(section="wallpaper")
        self.assertFalse(win.built["colors.background"][1]._props["visible"])
        win.change("wallpaper.kind", "color")
        row = win.built["colors.background"]
        self.assertTrue(row[1]._props["visible"] and row[1]._props["sensitive"])

    def test_an_own_art_file_is_shown_when_it_is_picked(self):
        win = self.window(section="advanced")
        win.set_file("wallpaper.shader_file", "/x/mine.frag")
        self.assertEqual(win.look["wallpaper"]["kind"], "shader")

    # ---------------------------------------------------------------- the messages say it plainly
    def test_a_look_with_bad_values_gets_one_plain_sentence(self):
        os.makedirs(os.path.dirname(L.look_path()))
        with open(L.look_path(), "w", encoding="utf-8") as f:
            json.dump({"version": 2, "wallpaper": {"fps": 500, "speed": 99}, "nonsense": {}}, f)
        with mock.patch.object(APP, "detail") as detail:
            win = self.window()
        self.assertEqual([t._props["title"] for t in win.toasts._children],
                         ["Some settings in your look could not be used"])
        self.assertEqual(detail.call_count, 3)                               # the exact words are in the log
        for text in APP.CAMERA_WHY.values():
            for word in ("gst", "opencv", "("):
                self.assertNotIn(word, text)

    def test_undo_changes_says_that_the_camera_switches_stay(self):
        win = self.window(L.defaults(), section="privacy")
        win.change("privacy.enabled", True)
        self.assertFalse(win.undo_btn._props["sensitive"])                   # there is nothing it would undo
        win.change("bar.height", 40)
        self.assertTrue(win.undo_btn._props["sensitive"])
        win.on_undo_all(None)
        self.assertIn("The camera switches stay as they are", self.toast(win)["title"])
        self.assertFalse(win.undo_btn._props["sensitive"])
        win.change("bar.height", 40)
        win.change("privacy.enabled", False)
        win.on_undo_all(None)
        self.assertNotIn("camera", self.toast(win)["title"])

    def test_undo_changes_says_that_the_camera_during_games_stays(self):
        start = L.defaults()
        start["privacy"]["enabled"] = True
        win = self.window(start, section="privacy")
        win.change("privacy.in_games", True)
        self.assertFalse(win.undo_btn._props["sensitive"])                   # there is nothing it would undo
        win.change("bar.height", 40)
        win.on_undo_all(None)
        self.assertTrue(win.look["privacy"]["in_games"])
        self.assertIn("The camera switches stay as they are", self.toast(win)["title"])
        self.assertFalse(win.undo_btn._props["sensitive"])                   # not lit for good

    # ---------------------------------------------------------------- the dock and Askaroo are not in the look file
    def test_the_dock_rows_are_the_dock_on_the_screen(self):
        win = self.window(L.defaults(), section="bar")
        self.assertTrue(win.built["dock.enabled"][1]._props["active"])       # it is on the screen
        self.assertEqual(APP.slider_range(S.find_row("dock.icon_size")[2])[:2], APP.A.DOCK_ICON_RANGE)
        win.change("dock.icon_size", 72)
        win.change("dock.enabled", False)
        self.assertFalse(win.built["dock.icon_size"][1]._props["sensitive"])
        self.assertFalse(win.shown()["dock"]["enabled"])                     # the small picture follows
        before = self.saved()
        self.glib.run_timeouts()
        self.assertEqual(self.dock, {"enabled": False, "icon_size": 72})
        self.assertEqual(self.saved(), before)                               # never into look.json
        self.assertFalse(self.apply.called)
        self.assertEqual(self.toast(win)["title"], "Show the dock: Off")
        win.toasts._children[-1].emit("button-clicked")
        self.glib.run_timeouts()
        self.assertEqual(self.dock, {"enabled": True, "icon_size": 72})
        win.revert_key("dock.icon_size")
        self.glib.run_timeouts()
        self.assertEqual(self.dock["icon_size"], 56)
        self.dock["enabled"] = False                                         # changed elsewhere: read when it opens
        win.select_sidebar(S.OVERVIEW)
        self.assertFalse(win.built["dock.enabled"][1]._props["active"])
        self.assertFalse(win.undo_btn._props["sensitive"] and win.elsewhere.changed().get("dock.icon_size"))

    def test_a_dock_that_cannot_be_written_is_said(self):
        win = self.window(section="bar")
        APP.A.set_dock.side_effect = OSError("read-only")
        win.change("dock.enabled", False)
        self.glib.run_timeouts()
        self.assertTrue(win.built["dock.enabled"][1]._props["active"])
        self.assertEqual(self.toast(win)["button_label"], "Try again")

    def test_the_askaroo_switch_is_his_real_state(self):
        self.askaroo = False
        win = self.window(L.defaults(), section="sounds")
        row = win.built["askaroo.enabled"][1]
        self.assertFalse(row._props["active"])
        self.assertFalse(win.built["askaroo.size"][1]._props["sensitive"])
        self.assertFalse(win.shown()["askaroo"]["enabled"])
        before = self.saved()
        row._props["active"] = True
        row.emit("notify::active", None)
        self.glib.run_timeouts()
        APP.A.show_askaroo.assert_called_once_with(True)
        self.assertTrue(self.askaroo)
        self.assertTrue(win.built["askaroo.size"][1]._props["sensitive"])
        self.assertEqual(self.saved(), before)

    def test_askaroo_that_does_not_come_is_said_and_put_back(self):
        self.askaroo = False
        win = self.window(section="sounds")
        APP.A.show_askaroo.side_effect = lambda on: False
        win.change("askaroo.enabled", True)
        self.glib.run_timeouts()
        self.assertFalse(win.built["askaroo.enabled"][1]._props["active"])
        self.assertEqual((self.toast(win)["title"], self.toast(win)["button_label"]),
                         ("Askaroo could not be shown.", "Try again"))
        self.askaroo = None                                                  # not installed
        win.select_sidebar("bar")
        win.select_sidebar("sounds")
        row = win.built["askaroo.enabled"][1]
        self.assertFalse(row._props["sensitive"])
        self.assertEqual(row._props["subtitle"], "Askaroo is not installed, or he does not answer")
        self.assertFalse(row._props["active"])

    def test_the_askaroo_switch_is_off_while_nobody_can_say_that_he_is_on(self):
        self.assertTrue(L.defaults()["askaroo"]["enabled"])                  # the look would say On
        self.askaroo = None                                                  # not installed
        win = self.window(L.defaults(), section="sounds")
        self.assertFalse(win.built["askaroo.enabled"][1]._props["active"])
        for key in ("corner", "size", "opacity", "frame_rate"):               # what belongs to him rests too
            self.assertFalse(win.built["askaroo." + key][1]._props["sensitive"], key)
        self.assertFalse(win.shown()["askaroo"]["enabled"])                  # and the small picture leaves him out
        self.askaroo = False                                                 # there, but the start fails and he is gone
        win = self.window(L.defaults(), section="sounds")

        def fails(_on):
            self.askaroo = None
            return False
        APP.A.show_askaroo.side_effect = fails
        row = win.built["askaroo.enabled"][1]
        row._props["active"] = True
        row.emit("notify::active", None)
        self.glib.run_timeouts()
        self.assertEqual(self.toast(win)["title"], "Askaroo could not be shown.")
        self.assertEqual((row._props["active"], row._props["sensitive"]), (False, False))
        self.askaroo = True                                                  # he is there again
        win.select_sidebar("bar")
        win.select_sidebar("sounds")
        self.assertTrue(win.built["askaroo.enabled"][1]._props["active"])

    def test_the_askaroo_switch_is_off_until_he_has_answered(self):
        win = self.window(section="bar")
        win.elsewhere.values.pop("askaroo.enabled", None)
        jobs = []
        win.work = lambda job, done: jobs.append((job, done))
        win.select_sidebar("sounds")
        row = win.built["askaroo.enabled"][1]
        self.assertEqual((row._props["active"], row._props["sensitive"]), (False, False))
        self.assertEqual(row._props["subtitle"], "Checking whether Askaroo is on")
        job, done = jobs.pop()
        done(job())
        self.assertNotIn("Checking", row._props["subtitle"])
        self.assertEqual((row._props["active"], row._props["sensitive"]), (True, True))

    def test_the_question_names_what_always_light_hides(self):
        win = self.window(L.defaults(), section="looks")
        win.change_many([("widgets.show", ["clock"]), ("bar.height", 41)])
        win.use_look(L.load_preset("Ink Wash"))
        self.assertNotIn("Always light", self.dialogs[-1]._props["body"])
        self.dialogs[-1].answer("cancel")
        win.use_look(L.load_preset("Featherweight"))
        self.assertTrue(self.dialogs[-1]._props["body"].endswith(
            " Always light is on in this look, so these have no effect until you turn it off: Desktop widgets."))

    def test_the_askaroo_switch_rests_while_he_starts(self):
        self.askaroo = False
        win = self.window(section="sounds")
        jobs = []
        win.work = lambda job, done: jobs.append((job, done))
        win.change("askaroo.enabled", True)
        self.glib.run_timeouts()
        row = win.built["askaroo.enabled"][1]
        self.assertEqual((row._props["sensitive"], row._props["subtitle"]), (False, "Askaroo is starting"))
        win.on_undo_all(None)                                                # meanwhile: off again
        self.glib.run_timeouts()
        self.assertEqual(len(jobs), 1)                                       # one at a time
        job, done = jobs.pop()
        done(job())
        job, done = jobs.pop()
        done(job())
        self.assertFalse(self.askaroo)
        row = win.built["askaroo.enabled"][1]
        self.assertEqual((row._props["sensitive"], row._props["active"], row._props["subtitle"]), (True, False, ""))

    def test_a_slow_job_never_holds_the_window(self):
        del self.Window.work                                                 # the real one
        _app, Window, _p = APP._classes()
        gate, told = threading.Event(), threading.Event()
        with mock.patch.object(Window, "ask_system"):
            win = Window(self.App(), None)
        win.work(lambda: gate.wait(5) and "answer", lambda a: (self.assertEqual(a, "answer"), told.set()))
        self.assertFalse(told.is_set())                                      # it came back at once
        gate.set()
        self.assertTrue(told.wait(5))

    def test_undoing_a_wallpaper_change_rebuilds_the_rows_that_go_by_it(self):
        win = self.window(section="wallpaper")
        win.change("wallpaper.kind", "shader")
        win.revert_key("wallpaper.kind")
        row = win.built["wallpaper.kind"][1]
        self.assertEqual(self.entries(row)[row._props["selected"]], "Picture")
        win.set_file("wallpaper.file", "/x/clip.webm")
        row = win.built["wallpaper.kind"][1]
        self.assertEqual(self.entries(row), ["Video", "Plain colour", "Living art"])

    def test_the_arrow_of_a_picture_brings_its_type_back_too(self):
        first = L.defaults()["wallpaper"]["file"]
        for arrow in ("wallpaper.file", "wallpaper.kind"):
            win = self.window(section="wallpaper")
            win.set_file("wallpaper.file", "/x/clip.webm")
            win.built[arrow][3].emit("clicked")
            now = win.look["wallpaper"]
            self.assertEqual((now["kind"], now["file"]), ("image", first), arrow)
            self.assertNotIn("Video", self.entries(win.built["wallpaper.kind"][1]), arrow)
            self.assertFalse(win.undo_btn._props["sensitive"], arrow)
        start = L.defaults()
        start["wallpaper"].update(kind="video", file="/x/clip.webm")
        win = self.window(start, section="wallpaper")
        win.set_file("wallpaper.file", first)
        win.revert_key("wallpaper.file")
        self.assertEqual((win.look["wallpaper"]["kind"], win.look["wallpaper"]["file"]), ("video", "/x/clip.webm"))

    def test_the_arrow_of_a_picture_keeps_a_type_that_shows_no_file(self):
        win = self.window(section="wallpaper")
        win.set_file("wallpaper.file", "/x/clip.webm")
        win.change("wallpaper.kind", "color")                                # chosen after the picture
        win.revert_key("wallpaper.file")
        self.assertEqual(win.look["wallpaper"]["kind"], "color")
        self.assertEqual(win.look["wallpaper"]["file"], L.defaults()["wallpaper"]["file"])
        win.set_file("wallpaper.file", "/x/other.png")                       # the type fits: only the type goes back
        win.change("wallpaper.kind", "color")
        win.revert_key("wallpaper.kind")
        self.assertEqual((win.look["wallpaper"]["kind"], win.look["wallpaper"]["file"]), ("image", "/x/other.png"))

    # ---------------------------------------------------------------- narrow windows
    def test_a_narrow_window_shows_one_page_at_a_time(self):
        win = self.window(section="wallpaper")
        self.assertEqual(APP.NARROW, "max-width: 860sp")
        win.split._props["collapsed"] = True
        win.split.emit("notify::collapsed", None)
        self.assertIsNotNone(win.built["wallpaper.fit"][1]._props.get("model"))      # a list instead of buttons
        win.split._props["show_content"] = False                             # back at the list of pages
        win.search.set_text("blur")
        win.on_search(win.search)
        self.assertTrue(win.results._props["visible"])
        self.assertTrue(win.results._props["label"].startswith("Show "))
        win.results.emit("clicked")
        self.assertTrue(win.split._props["show_content"])
        win.split._props["show_content"] = False
        win.sidebar.emit("row-activated", win.sidebar._children[0])          # also for the page that is chosen already
        self.assertTrue(win.split._props["show_content"])
        win.split._props["collapsed"] = False
        win.split.emit("notify::collapsed", None)
        self.assertFalse(win.results._props["visible"])

    def test_a_narrow_header_has_no_wide_buttons(self):
        win = self.window(section="games")
        header = win.content_page._props["child"]._children[0]
        self.assertEqual({b for b in header._children}, {win.undo_btn, win.game_btn})
        names = ("Undo changes", "Preview game mode")

        def go(narrow):
            win.split._props["collapsed"] = narrow
            win.split.emit("notify::collapsed", None)
        for narrow in (False, True, False, True):                            # and back, as often as it is resized
            go(narrow)
            for b, name in zip((win.undo_btn, win.game_btn), names):
                if narrow:
                    self.assertNotIn("label", b._props)
                    self.assertTrue(b._props["icon_name"].endswith("-symbolic"))
                    self.assertTrue(b._props["tooltip_text"].startswith(name + ". "))       # the icon has a name
                else:
                    self.assertEqual(b._props["label"], name)
                    self.assertNotIn("icon_name", b._props)

    def test_preview_draws(self):
        win = self.window()

        class Cr(object):
            FONT_SLANT_NORMAL = FONT_WEIGHT_NORMAL = FONT_WEIGHT_BOLD = 0
            LinearGradient = Fake

            def __init__(self):
                self.calls = 0

            def __getattr__(self, name):
                def call(*a):
                    self.calls += 1
                return call
        cr = Cr()
        with mock.patch.dict(sys.modules, {"cairo": Cr}):
            win.preview.draw(None, cr, 400, 225)
        self.assertGreater(cr.calls, 50)


if __name__ == "__main__":
    unittest.main()
