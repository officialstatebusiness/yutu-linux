#!/usr/bin/env python3
"""The running dock without a screen: a stand-in `gi` package, the real yutudock/app.py.

It checks our own decisions: when the dock hides for the game menu, the one wait at login, where the app grid's
key goes, "Add to game menu", the name above an icon, the icons' size on a small screen, the search results that
open the quick settings panel, and that every monitor and timer is stopped. It cannot prove the toolkit calls
themselves; those are checked in the VM.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "system", "usr", "local", "lib", "yutu-dock"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "moon-mirror", "lib"))

from moonmirror import home  # noqa: E402
from yutudock import app as APP  # noqa: E402
from yutudock import apps as A  # noqa: E402
from yutudock import hypr as H  # noqa: E402
from yutudock import proto as P  # noqa: E402
from yutudock import style as S  # noqa: E402


class Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("new") or name.startswith("get"):
            return lambda *a, **k: cls()
        return Const(name)


class Const(int):
    """A flag or an enum value: compares by name, can be combined and nested."""
    def __new__(cls, name):
        c = super().__new__(cls, sum(map(ord, name)))
        c.name = name
        return c

    def __eq__(self, other):
        return getattr(other, "name", None) == self.name

    def __hash__(self):
        return hash(self.name)

    def __or__(self, _other):
        return self

    def __call__(self, *a, **k):
        return None

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Const(name)


class W(metaclass=Meta):
    """Any widget or object; remembers children, text, signals and whether it is shown."""

    def __init__(self, *a, label="", **kw):
        self.text, self.kids, self.parent, self.signals, self.visible = label, [], None, {}, True
        self.tip, self.spoken, self.controllers = "", "", []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("get_first") or name.startswith("get_next") or name == "get_surface":
            return lambda *a, **k: None
        return lambda *a, **k: W()

    def connect(self, sig, cb, *_extra):
        self.signals.setdefault(sig, []).append(cb)

    def emit(self, sig, *args):
        for cb in self.signals.get(sig, []):
            cb(self, *args)

    def append(self, child):
        child.parent = self
        self.kids.append(child)

    set_child = append

    def remove(self, child):
        self.kids.remove(child)
        child.parent = None

    def get_first_child(self):
        return self.kids[0] if self.kids else None

    def get_next_sibling(self):
        i = self.parent.kids.index(self) + 1
        return self.parent.kids[i] if i < len(self.parent.kids) else None

    def get_parent(self):
        return self.parent

    def set_tooltip_text(self, t):
        self.tip = t

    def update_property(self, _props, values):
        self.spoken = values[0]

    def add_controller(self, c):
        self.controllers.append(c)

    def hover(self, sig):
        for c in self.controllers:
            c.emit(sig)

    def set_label(self, t):
        self.text = t

    def set_text(self, t):
        self.text = t

    def get_text(self):
        return self.text

    def set_visible(self, v):
        self.visible = v

    def get_visible(self):
        return self.visible

    def present(self):
        self.visible = True

    def get_width(self):
        return 400

    def has_icon(self, _n):
        return True

    def get_n_items(self):
        return 0


class Window(W):
    def __init__(self, *a, title="", **kw):
        super().__init__()
        self.title, self.visible = title, False


class Popover(W):
    LAST = None

    def __init__(self, *a, **kw):
        super().__init__()
        self.open, self.offset = False, (0, 0)

    def set_offset(self, x, y):
        self.offset = (x, y)

    def set_parent(self, w):
        assert self.parent is None, "still on another widget"
        self.parent = w

    def unparent(self):
        self.parent = None

    def popup(self):
        self.open = True
        if self.signals:                 # a menu; the name above an icon listens to nothing
            Popover.LAST = self

    def popdown(self):
        self.open = False
        self.emit("closed")

    def entries(self):
        return [b.text for b in self.kids[0].kids if type(b).__name__ == "Button"]

    def press(self, text):
        next(b for b in self.kids[0].kids if b.text == text).emit("clicked")


class Module(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("KEY_") or name.startswith("STYLE_"):
            return 800
        cls = Meta(name, (W,), {})
        setattr(self, name, cls)
        return cls


class Screen(W):
    def __init__(self, width):
        super().__init__()
        self.width = width

    def get_geometry(self):
        return types.SimpleNamespace(width=self.width)

    def resize(self, width):
        self.width = width
        self.emit("notify::geometry", None)


class Screens(W):
    def __init__(self, *widths):
        super().__init__()
        self.items = [Screen(w) for w in widths]

    def get_n_items(self):
        return len(self.items)

    def get_item(self, i):
        return self.items[i]


class GLibError(Exception):
    message = "no"


class World:
    """What the stand-in toolkit remembers: timers, monitors and started commands."""

    def __init__(self):
        self.timers, self.monitors, self.children, self.next_id = {}, [], [], 0
        self.refuse = False          # Subprocess.new fails (the program is missing)
        self.dock = None
        self.screens = Screens()     # no known screen; a test puts its own here

    def timeout_add(self, ms, fn, *_a):
        self.next_id += 1
        self.timers[self.next_id] = (ms, fn)
        return self.next_id

    def source_remove(self, i):
        del self.timers[i]           # KeyError: stopped twice, or never started

    def fire(self, ms):
        for i, (t, fn) in list(self.timers.items()):
            if t == ms:
                del self.timers[i]
                fn()

    def install(self):
        world = self
        Gtk, Gdk, Gio, Pango, LS = (Module(n) for n in ("Gtk", "Gdk", "Gio", "Pango", "Gtk4LayerShell"))
        Gtk.Window, Gtk.Popover, Gtk.init = Window, Popover, lambda *a: None
        shown_on = W()
        shown_on.get_monitors = lambda: world.screens
        Gdk.Display = types.SimpleNamespace(get_default=lambda: shown_on)
        LS.is_supported = lambda: True
        for name in ("init_for_window", "set_namespace", "set_layer", "set_anchor", "set_keyboard_mode",
                     "auto_exclusive_zone_enable", "set_exclusive_zone"):
            setattr(LS, name, lambda *a: None)

        class Monitor(W):
            def __init__(self, path):
                super().__init__()
                self.path, self.cancelled = path, False
                world.monitors.append(self)

            def cancel(self):
                self.cancelled = True

        class Subprocess:
            def __init__(self, argv):
                self.argv, self.code, self.done = argv, None, None

            @staticmethod
            def new(argv, _flags):
                if world.refuse:
                    raise GLibError("not found")
                child = Subprocess(argv)
                world.children.append(child)
                return child

            def wait_async(self, _cancel, cb):
                self.done = cb

            def end(self, code):
                self.code = code
                self.done(self, None)

            def wait_finish(self, _res):
                return True

            def get_if_exited(self):
                return True

            def get_exit_status(self):
                return self.code

        Gio.Subprocess = Subprocess
        Gio.File = types.SimpleNamespace(new_for_path=lambda p: types.SimpleNamespace(
            monitor_file=lambda *_a: Monitor(p)))

        class Loop:
            def run(self):
                world.dock = sys._getframe(1).f_locals["dock"]

            def quit(self):
                pass
        GLib = types.SimpleNamespace(
            timeout_add=self.timeout_add, timeout_add_seconds=lambda s, fn: self.timeout_add(s * 1000, fn),
            source_remove=self.source_remove, idle_add=lambda fn, *a: fn(*a), SOURCE_REMOVE=False, Error=GLibError,
            PRIORITY_DEFAULT=0, MainLoop=Loop)
        gi = types.ModuleType("gi")
        gi.require_version = lambda *a: None
        repo = types.ModuleType("gi.repository")
        repo.Gtk, repo.Gdk, repo.Gio, repo.Pango, repo.Gtk4LayerShell, repo.GLib = Gtk, Gdk, Gio, Pango, LS, GLib
        return {"gi": gi, "gi.repository": repo}


CHANGED = Const("RENAMED")


class DockAndGameMenu(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = {"HOME": self.tmp, "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"), "PATH": "/usr/bin:/bin",
               "XDG_DATA_DIRS": os.path.join(self.tmp, "usr")}
        os.makedirs(env["XDG_RUNTIME_DIR"])
        folder = os.path.join(self.tmp, "usr", "applications")
        os.makedirs(folder)
        with open(os.path.join(folder, "org.example.Tea.desktop"), "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Tea\nExec=tea\nIcon=tea\n")
        self.world = World()
        self.said = []
        self.menu_installed = True
        self.windows = []
        self.pages = A.panel_pages(lambda p: "/usr/local/bin/" + p)
        real = A.can_add_to_menu
        for p in (mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.dict(sys.modules, self.world.install()),
                  mock.patch.object(P, "send", lambda *a, **k: False),
                  mock.patch.object(H, "clients", lambda *a, **k: list(self.windows)),
                  mock.patch.object(A, "panel_pages", lambda w=None: self.pages),
                  mock.patch.object(A, "can_add_to_menu",
                                    lambda i: real(i, lambda _p: "/x" if self.menu_installed else None))):
            p.start()
            self.addCleanup(p.stop)

    def start(self, keep_running=True):
        """The dock as app.main() makes it. main() goes on to its end when the stand-in loop returns, so the
        stop is held back while a test still uses the dock."""
        with mock.patch.object(sys, "stderr"), mock.patch.object(APP, "sd_notify") as told, \
                mock.patch.object(os, "chmod"):
            if keep_running:
                loop = sys.modules["gi.repository"].GLib.MainLoop

                def run(_self):
                    d = sys._getframe(1).f_locals["dock"]
                    self.world.dock, self.stop = d, d.stop
                    d.stop = lambda: None
                loop.run = run
            self.assertEqual(APP.main(), 0)
        told.assert_called_with("READY=1")
        self.dock = self.world.dock
        self.dock.notify = lambda title, *a, **k: self.said.append(title)
        return self.dock

    def live(self, **fields):
        home.update_live(**fields)
        for m in self.world.monitors:
            if m.path == home.live_path() and not m.cancelled:
                m.emit("changed", None, None, CHANGED)

    def shown(self):
        return self.dock.win.get_visible()

    def grid_shown(self):
        return self.dock.grid is not None and self.dock.grid.win.get_visible()

    # ---- hiding

    def test_no_live_file_shows_the_dock_and_watches_three_files(self):
        self.start()
        self.assertTrue(self.shown())
        self.assertEqual([os.path.basename(m.path) for m in self.world.monitors],
                         ["dock.json", "look.json", "home.json"])
        self.assertTrue(os.path.isdir(os.path.dirname(home.live_path())))
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()])

    def test_hides_while_the_menu_covers(self):
        self.start()
        self.live(mode="menu", menu="shown", covering=True)
        self.assertFalse(self.shown())
        self.live(menu="hidden", covering=False)
        self.assertTrue(self.shown())
        self.live(mode="desktop", menu="shown", covering=False)          # the menu over the desktop, for a moment
        self.assertTrue(self.shown())

    def test_the_owner_can_keep_it(self):
        os.makedirs(os.path.dirname(A.look_path()))
        with open(A.look_path(), "w", encoding="utf-8") as f:
            json.dump({"home": {"menu_hides_dock": False}}, f)
        self.start()
        self.live(mode="menu", menu="shown", covering=True)
        self.assertTrue(self.shown())

    def test_login_no_flash_before_the_menu(self):
        home.update_live(mode="menu", menu="starting", covering=False)
        self.start()
        self.assertFalse(self.shown())
        self.assertIn(4000, [ms for ms, _f in self.world.timers.values()])
        self.live(menu="shown", covering=True)
        self.assertFalse(self.shown())
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()], "the one-shot is stopped")

    def test_login_with_a_slow_menu_then_a_restart(self):
        home.update_live(mode="menu", menu="starting", covering=False)
        self.start()
        self.world.fire(4000)
        self.assertTrue(self.shown())
        self.live(menu="shown", covering=True)
        self.assertFalse(self.shown())
        self.live(menu="off", covering=False)
        self.live(menu="starting")
        self.assertTrue(self.shown(), "a restart of the menu never hides the dock again")
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()])

    def test_first_switch_from_the_desktop_hides_only_after_the_menu_has_drawn(self):
        home.update_live(mode="desktop", menu="off", covering=False)
        self.start()
        self.live(mode="menu")
        self.live(menu="starting")
        self.assertTrue(self.shown(), "nothing is drawn yet")
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()])
        self.live(menu="shown", covering=True)
        self.assertFalse(self.shown())

    def test_login_where_the_dock_is_up_before_the_live_file(self):
        self.start()
        self.live(mode="menu", menu="starting", covering=False)
        self.assertFalse(self.shown(), "no live file yet does not end the wait")
        self.assertIn(4000, [ms for ms, _f in self.world.timers.values()])

    def test_login_wait_ends_when_the_owner_goes_to_the_desktop(self):
        home.update_live(mode="menu", menu="starting", covering=False)
        self.start()
        self.live(mode="desktop")
        self.assertTrue(self.shown())
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()], "the one-shot is stopped")
        self.live(mode="menu")
        self.assertTrue(self.shown())

    def test_hint_waits_until_the_dock_is_seen(self):
        home.update_live(mode="menu", menu="shown", covering=True)
        self.start()
        self.world.fire(8000)
        self.assertEqual(self.said, [])
        self.assertTrue(A.hint_due())

    def test_everything_stops(self):
        home.update_live(mode="menu", menu="starting", covering=False)
        self.start()
        self.stop()
        self.assertTrue(all(m.cancelled for m in self.world.monitors))
        self.assertNotIn(4000, [ms for ms, _f in self.world.timers.values()])

    # ---- the app grid's key

    def test_grid_key_on_the_desktop(self):
        self.start()
        self.dock.grid_command(None)
        self.assertTrue(self.grid_shown())
        self.dock.grid_command(None)
        self.assertFalse(self.grid_shown())
        self.assertEqual(self.world.children, [])

    def test_grid_key_in_game_menu_mode_is_the_search(self):
        self.start()
        self.live(mode="menu", menu="shown", covering=True)
        self.dock.grid_command(None)
        self.dock.grid_command(True)                                     # pressed again before the menu answered
        self.assertEqual([c.argv for c in self.world.children], [["yutu-terrace", "search"]])
        self.world.children[0].end(0)
        self.assertFalse(self.grid_shown())
        self.dock.grid_command(None)
        self.assertEqual(len(self.world.children), 2)
        self.world.children[1].end(1)                                    # the menu said no: the grid after all
        self.assertTrue(self.grid_shown())
        self.dock.grid_command(None)
        self.assertFalse(self.grid_shown(), "an open grid still closes")
        self.assertEqual(self.dock.children, set())

    def test_grid_opens_when_the_menu_is_missing_and_closes_when_it_covers(self):
        self.start()
        self.live(mode="menu", menu="off", covering=False)
        self.world.refuse = True
        with mock.patch.object(sys, "stderr"):
            self.dock.grid_command(None)
        self.assertTrue(self.grid_shown())
        self.live(menu="shown", covering=True)
        self.assertFalse(self.grid_shown(), "never one full-screen launcher on another")

    # ---- Add to game menu

    def item(self, **more):
        return dict({"key": "k", "app_id": "org.example.Tea", "name": "Tea", "icon": "", "pinned": False,
                     "windows": [], "focused": False}, **more)

    def test_add_from_the_dock_and_the_grid(self):
        self.start()
        self.dock.open_menu(self.item(), W())
        self.assertEqual(Popover.LAST.entries(), ["Open", "Keep in dock", "Add to game menu"])
        Popover.LAST.press("Add to game menu")
        self.assertEqual(self.world.children[0].argv, ["yutu-terrace", "link", "app:org.example.Tea"])
        self.world.children[0].end(0)
        self.dock.grid_command(True)
        self.dock.grid.pin_menu(self.dock.apps["org.example.Tea"], W())
        self.assertEqual(Popover.LAST.entries(), ["Open", "Keep in dock", "Add to game menu"])
        Popover.LAST.press("Add to game menu")
        self.world.children[1].end(1)
        self.assertEqual(self.said, ["Tea is in the game menu.", "Tea could not be added to the game menu."])

    def test_no_entry_that_cannot_work(self):
        self.start()
        self.dock.open_menu(self.item(app_id=None, windows=["0x1"]), W())
        self.assertNotIn("Add to game menu", Popover.LAST.entries())
        self.menu_installed = False
        self.dock.open_menu(self.item(), W())
        self.assertNotIn("Add to game menu", Popover.LAST.entries())

    # ---- the name above an icon

    def buttons(self):
        return [b for b in self.dock.shelf.kids if b.controllers]

    def open_windows(self, n, cls="org.example.Tea"):
        self.windows = [{"address": "0x%d" % i, "class": cls if n == 1 else "%s%d" % (cls, i), "title": "t",
                         "workspace": {"id": 1}} for i in range(n)]
        self.dock.schedule_refresh()
        self.world.fire(APP.REFRESH_MS)

    def test_the_name_stands_above_the_dock_while_the_pointer_is_there(self):
        self.start()
        self.dock.set_pinned("org.example.Tea", True)
        apps_button, tea = self.buttons()
        self.assertEqual((apps_button.spoken, tea.spoken), ("All apps", "Tea"), "every icon has a name")
        self.assertEqual((apps_button.tip, tea.tip), ("", ""), "a tooltip would lie over the icons")
        pop = self.dock.name_pop
        tea.hover("enter")
        self.assertTrue(pop.open)
        self.assertIs(pop.parent, tea)
        self.assertEqual(self.dock.name_label.text, "Tea\nRight-click for more")
        apps_button.hover("enter")                                       # the next icon, before "leave" came
        tea.hover("leave")
        self.assertIs(pop.parent, apps_button)
        apps_button.hover("leave")
        self.assertFalse(pop.open)
        self.assertIsNone(pop.parent)
        self.open_windows(1)
        self.buttons()[1].hover("enter")
        self.assertEqual(self.dock.name_label.text, "Tea  (open)\nRight-click for Close and more")

    def test_the_name_ends_above_the_shelf(self):
        """Its surface is the label alone (a shadow or a margin would reach down over the icon and take the pointer
        from it), and it stands higher over the button than the shelf's top padding and rim."""
        rules = dict(re.findall(r"^(.+?) \{(.*)\}$", S.css(), re.M))
        name = rules["popover.dock-name > contents"]
        self.assertEqual(re.findall(r"box-shadow: ([^;]+);", name), ["none"])
        self.assertEqual(re.findall(r"margin: ([^;]+);", name), ["0"])
        shelf = rules[".dock-shelf"]
        top = sum(int(re.search(r"(?:^|[ ;])%s: (\d+)px" % prop, shelf).group(1)) for prop in ("padding", "border"))
        self.assertEqual(top, 7)
        self.start()
        x, y = self.dock.name_pop.offset
        self.assertEqual(x, 0)
        self.assertGreater(-y, top)

    def test_the_name_makes_room(self):
        self.start()
        self.open_windows(1)
        tea = self.buttons()[1]
        pop = self.dock.name_pop
        tea.hover("enter")
        self.dock.open_menu(self.item(), tea)
        self.assertFalse(pop.open, "the right-click menu takes its place")
        tea.hover("enter")
        self.assertFalse(pop.open)
        Popover.LAST.popdown()
        tea.hover("enter")
        self.assertTrue(pop.open)
        self.open_windows(0)                                             # the row is built again
        self.assertIsNone(pop.parent, "it does not hang on a button that is gone")
        self.buttons()[0].hover("enter")
        self.live(mode="menu", menu="shown", covering=True)
        self.assertFalse(pop.open, "the dock hides, the name with it")

    # ---- icons that fit the screen

    def test_a_full_row_gets_smaller_icons_and_the_saved_size_stays(self):
        self.world.screens = Screens(1366)
        self.start()
        self.assertEqual(self.dock.size, 56)
        self.open_windows(24)
        self.assertEqual(self.dock.size, A.fit_icon_size(56, 24, 1366))
        self.assertLess(self.dock.size, 56)
        self.assertEqual(self.dock.cfg["icon_size"], 56)
        self.dock.set_pinned("org.example.Tea", True)
        self.assertEqual(A.load_config()["icon_size"], 56)
        self.open_windows(3)
        self.assertEqual(self.dock.size, 56)

    def test_icons_do_not_grow_under_the_pointer(self):
        self.world.screens = Screens(1366)
        self.start()
        self.open_windows(24)
        small = self.dock.size
        self.dock.on_pointer_enter()
        self.open_windows(3)
        self.assertEqual(self.dock.size, small)
        self.dock.on_pointer_leave()
        self.assertEqual(self.dock.size, 56)

    def test_another_screen_size_measures_the_row_again(self):
        self.world.screens = Screens(2560)
        self.start()
        self.open_windows(24)
        self.assertEqual(self.dock.size, 56)
        self.world.screens.items[0].resize(1366)
        self.world.fire(APP.REFRESH_MS)
        small = self.dock.size
        self.assertLess(small, 56)
        self.world.screens.items = [Screen(2560)]
        self.world.screens.emit("items-changed", 0, 1, 1)
        self.world.fire(APP.REFRESH_MS)
        self.assertEqual(self.dock.size, 56)
        self.world.screens.items[0].resize(1366)                         # the new screen is listened to as well
        self.world.fire(APP.REFRESH_MS)
        self.assertEqual(self.dock.size, small)
        self.assertNotIn(APP.REFRESH_MS, [ms for ms, _f in self.world.timers.values()], "nothing keeps running")

    # ---- the search finds the quick settings panel's pages

    def search(self, words):
        self.dock.grid_command(True)
        self.dock.grid.entry.set_text(words)
        self.dock.grid.on_search(self.dock.grid.entry)
        return self.dock.grid.shown

    def test_pages_only_for_a_search(self):
        self.start()
        self.assertEqual(self.search(""), ["org.example.Tea"])
        self.assertEqual(self.search("volume"), ["panel:sound"])
        page = self.dock.grid.tiles["panel:sound"]
        self.assertEqual(page.tip, "Sound\nVolume, speakers and microphone")
        self.assertEqual(page.controllers, [], "no right-click menu: it cannot be kept in the dock")
        self.assertTrue(self.dock.grid.tiles["org.example.Tea"].controllers)

    def test_enter_opens_the_page_and_a_failure_is_said(self):
        self.start()
        self.search("wifi")
        self.dock.grid.on_enter(None)
        self.assertFalse(self.grid_shown())
        self.assertEqual([c.argv for c in self.world.children], [["yutu-quick", "panel", "open", "wifi"]])
        self.world.children[0].end(0)
        self.assertEqual(self.said, [])
        self.search("wifi")
        self.dock.grid.on_enter(None)
        self.world.children[1].end(1)
        self.assertEqual(self.said, ["Quick settings did not open"])

    def test_nothing_found_says_what_to_do(self):
        self.start()
        self.assertEqual(self.search("zzzz"), [])
        self.assertTrue(self.dock.grid.empty.visible)
        self.assertEqual(self.dock.grid.empty.text, A.empty_text("zzzz", self.pages))
        self.search("tea")
        self.assertFalse(self.dock.grid.empty.visible)


if __name__ == "__main__":
    unittest.main()
