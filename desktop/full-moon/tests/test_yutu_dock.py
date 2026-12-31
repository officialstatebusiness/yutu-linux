#!/usr/bin/env python3
"""Tests for the dock and app grid (yutu-dock), the top bar's click wiring and the Hyprland session start.
No GTK needed; runs on macOS too:
    python3 -m pytest desktop/full-moon/tests/test_yutu_dock.py     (or: python3 desktop/full-moon/tests/test_yutu_dock.py)

Covers: .desktop parsing and folder precedence, which entries the grid shows, search order, window-to-app
matching, the dock's buttons (pinned, open, focused, unknown windows), click cycling, settings files, the look's
colours and the CSS, the Hyprland dispatch text (Lua form, checked values only), event parsing, a request over a
real Unix socket, the yutu-dock command (socket, start, fallback), yutu-bar-open (with a fake yutu-quick), the
bar config (every click command exists, sections are the quick panel's), the user service and hyprland.lua.
The GTK windows themselves are checked in the test VM (vm/out/check-b12).
"""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
FULL_MOON = os.path.join(HERE, "..")
SYSTEM = os.path.join(FULL_MOON, "system")
LIB = os.path.join(SYSTEM, "usr", "local", "lib", "yutu-dock")
BIN = os.path.join(SYSTEM, "usr", "local", "bin")
SKEL = os.path.join(FULL_MOON, "skel", ".config")
REPO = os.path.normpath(os.path.join(FULL_MOON, "..", ".."))
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(REPO, "desktop", "moon-mirror", "lib"))

from moonmirror import home  # noqa: E402
from yutudock import apps as A  # noqa: E402
from yutudock import hypr as H  # noqa: E402
from yutudock import launch as L  # noqa: E402
from yutudock import proto as P  # noqa: E402
from yutudock import style as S  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def entry(name, exe="x", **extra):
    lines = ["[Desktop Entry]", "Type=Application", "Name=%s" % name, "Exec=%s %%U" % exe, "Icon=%s" % exe.lower()]
    lines += ["%s=%s" % kv for kv in extra.items()]
    lines += ["", "[Desktop Action new]", "Name=Should be ignored", "Exec=nope"]
    return "\n".join(lines) + "\n"


def which_all(prog):
    return "/usr/bin/" + prog


class DesktopFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.sys1 = os.path.join(self.tmp, "local")
        self.sys2 = os.path.join(self.tmp, "usr")
        self.env = {"HOME": self.home, "XDG_DATA_DIRS": "%s:%s" % (self.sys1, self.sys2)}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_parse_only_main_group_and_unescape(self):
        e = A.parse_desktop(entry("Files", "nautilus", Keywords="folder;manager;", Comment="a\\sb"))
        self.assertEqual(e["Name"], "Files")
        self.assertEqual(e["Comment"], "a b")
        self.assertEqual(A._list(e["Keywords"]), ["folder", "manager"])
        self.assertNotIn("should", json.dumps(e).lower())

    def test_first_folder_wins_and_subfolders_join_with_dash(self):
        write(os.path.join(self.home, ".local/share/applications/firefox.desktop"), entry("My Browser", "firefox"))
        write(os.path.join(self.sys2, "applications/firefox.desktop"), entry("Browser", "firefox"))
        write(os.path.join(self.sys2, "applications/kde/thing.desktop"), entry("Thing", "thing"))
        apps = A.scan(self.env)
        self.assertEqual(apps["firefox"].name, "My Browser")
        self.assertIn("kde-thing", apps)

    def test_export_folders_come_last_and_once(self):
        user = os.path.join(self.home, ".local/share/flatpak/exports/share")
        dirs = A.app_dirs(self.env)
        self.assertEqual(dirs, [os.path.join(d, "applications") for d in (
            os.path.join(self.home, ".local/share"), self.sys1, self.sys2, user, "/var/lib/flatpak/exports/share")])
        named = dict(self.env, XDG_DATA_DIRS="%s:%s:/var/lib/flatpak/exports/share" % (user, self.sys1))
        self.assertEqual(len(A.app_dirs(named)), 4, "already named by the session: not twice")
        write(os.path.join(user, "applications/org.example.Tea.desktop"), entry("Tea", "tea"))
        write(os.path.join(user, "applications/firefox.desktop"), entry("Second", "x"))
        write(os.path.join(self.sys2, "applications/firefox.desktop"), entry("First", "x"))
        apps = A.scan(self.env, [d for d in dirs if d.startswith(self.tmp)])
        self.assertEqual(apps["org.example.Tea"].name, "Tea")
        self.assertEqual(apps["firefox"].name, "First")

    def test_shown_rules(self):
        mk = lambda **kw: A.App("a", A.parse_desktop(entry("A", "a", **kw)))  # noqa: E731
        self.assertTrue(A.shown(mk(), which_all))
        self.assertFalse(A.shown(mk(NoDisplay="true"), which_all))
        self.assertFalse(A.shown(mk(Hidden="true"), which_all))
        self.assertFalse(A.shown(mk(Terminal="true"), which_all), "terminal-only tools stay out of the grid")
        self.assertFalse(A.shown(mk(OnlyShowIn="KDE;"), which_all))
        self.assertTrue(A.shown(mk(OnlyShowIn="Hyprland;"), which_all))
        self.assertFalse(A.shown(mk(NotShowIn="Hyprland;"), which_all))
        self.assertFalse(A.shown(mk(TryExec="missing-prog"), lambda p: None))
        link = A.App("l", A.parse_desktop("[Desktop Entry]\nType=Link\nName=L\nExec=l\n"))
        self.assertFalse(A.shown(link, which_all))
        hidden = A.App("qv4l2", A.parse_desktop(entry("Qt V4L2 test Utility", "qv4l2")))
        self.assertFalse(A.shown(hidden, which_all), "helper/test tools are kept out (HIDDEN)")

    def test_grid_is_a_to_z(self):
        apps = {i: A.App(i, A.parse_desktop(entry(n, i))) for i, n in (("b", "beta"), ("a", "Alpha"), ("c", "Gamma"))}
        self.assertEqual([a.name for a in A.grid_apps(apps, which_all)], ["Alpha", "beta", "Gamma"])

    def test_everyday_apps_come_first_and_tools_last(self):
        kinds = (("AI helper", "Development;"), ("Editor", "TextEditor;Development;IDE;"), ("Console", "System;"),
                 ("Shell", "System;TerminalEmulator;Utility;"), ("Watch", "GTK;System;Monitor;"),
                 ("Folders", "System;FileManager;"), ("Report", "System;Utility;"), ("Tunes", "Audio;"), ("Zed", ""))
        apps = {n: A.App(n, A.parse_desktop(entry(n, "x", Categories=c))) for n, c in kinds}
        self.assertEqual([a.name for a in A.grid_apps(apps, which_all)],
                         ["Folders", "Report", "Tunes", "Zed", "AI helper", "Console", "Editor", "Shell", "Watch"])

    def test_shipped_grid_order(self):
        names = [a.name for a in A.grid_apps(shipped_apps(), which_all)]
        self.assertEqual(names[-3:], ["AI Code", "Code", "Terminal"])
        self.assertEqual(names[:-3], sorted(names[:-3], key=str.casefold))
        self.assertIn("Save a report", names[:-3])

    def test_typing_languages_is_shown_and_its_helpers_are_not(self):
        apps = shipped_apps()
        grid = [a.id for a in A.grid_apps(apps, which_all)]
        self.assertIn("fcitx5-configtool", grid)
        for helper in ("kbd-layout-viewer5", "org.fcitx.fcitx5-migrator"):
            self.assertFalse(A.shown(A.App(helper, A.parse_desktop(entry(helper))), which_all), helper)
        gone = A.grid_apps(apps, lambda p: None if p == "fcitx5-configtool" else "/usr/bin/" + p)
        self.assertNotIn("fcitx5-configtool", [a.id for a in gone], "not a dead button when its program is removed")

    def test_tile_tip_is_the_full_name_then_what_it_is(self):
        tip = lambda **kw: A.tile_tip(A.App("a", A.parse_desktop(entry("A very long name of an app", **kw))))  # noqa
        self.assertEqual(tip(GenericName="Tea timer", Comment="Times tea"), "A very long name of an app\nTea timer")
        self.assertEqual(tip(Comment="Times tea"), "A very long name of an app\nTimes tea")
        self.assertEqual(tip(GenericName="A very long name of an app"), "A very long name of an app")
        self.assertEqual(tip(), "A very long name of an app")


class Search(unittest.TestCase):
    def setUp(self):
        mk = lambda i, n, **kw: A.App(i, A.parse_desktop(entry(n, i, **kw)))  # noqa: E731
        self.apps = [mk("firefox", "Firefox", GenericName="Web Browser"),
                     mk("org.gnome.Nautilus", "Files", Keywords="folder;directory;"),
                     mk("steam", "Library", Comment="Play games"),
                     mk("org.gnome.TextEditor", "Text Editor"),
                     mk("org.yutu.MoonMirror", "Moon Mirror", GenericName="Look and Feel")]

    def names(self, q):
        return [a.name for a in A.search(self.apps, q)]

    def test_name_prefix_first_ties_keep_order(self):
        self.assertEqual(self.names("fi")[:2], ["Firefox", "Files"])
        self.assertEqual(self.names("fil"), ["Files"])

    def test_word_prefix_and_keywords(self):
        self.assertEqual(self.names("editor"), ["Text Editor"])
        self.assertEqual(self.names("folder"), ["Files"])
        self.assertEqual(self.names("web"), ["Firefox"])
        self.assertEqual(self.names("look"), ["Moon Mirror"])

    def test_comment_and_subsequence(self):
        self.assertEqual(self.names("games"), ["Library"])
        self.assertEqual(self.names("mnmr"), ["Moon Mirror"])

    def test_no_match_and_empty(self):
        self.assertEqual(self.names("zzzz"), [])
        self.assertEqual(len(self.names("")), len(self.apps))


class SettingsSearch(unittest.TestCase):
    """Typing an everyday word in the app grid finds Yutu's own settings."""

    def setUp(self):
        self.grid = A.grid_apps(shipped_apps(), which_all)
        self.pages = A.panel_pages(which_all)

    def find(self, words):
        return [a.id for a in A.search(self.grid + self.pages, words)]

    def test_everyday_words(self):
        for words, first in (("settings", "org.yutu.MoonMirror"), ("dark", "org.yutu.MoonMirror"),
                             ("light", "org.yutu.MoonMirror"), ("text size", "org.yutu.MoonMirror"),
                             ("preferences", "org.yutu.MoonMirror"), ("language", "fcitx5-configtool"),
                             ("keyboard", "fcitx5-configtool"), ("wifi", "panel:wifi"), ("wi-fi", "panel:wifi"),
                             ("internet", "panel:wifi"), ("bluetooth", "panel:bluetooth"), ("sound", "panel:sound"),
                             ("volume", "panel:sound"), ("display", "panel:display"), ("screen", "panel:display"),
                             ("brightness", "panel:display"), ("shutdown", "panel:session"),
                             ("shut down", "panel:session"), ("restart", "panel:session"), ("log out", "panel:session"),
                             ("power", "panel:session"), ("battery", "panel:power"),
                             ("do not disturb", "panel:notifications")):
            found = [i for i in self.find(words) if i != "org.yutu.WebBrowser"]     # "internet" is its word too
            self.assertEqual(found[:1], [first], words)

    def test_settings_lists_the_everyday_pages(self):
        found = self.find("settings")
        for page in ("wifi", "bluetooth", "sound", "display", "power", "notifications"):
            self.assertIn("panel:" + page, found)

    def test_a_page_is_found_only_for_what_it_has(self):
        """Night light is in Appearance, not on the Display page; no page has an airplane switch."""
        self.assertEqual(self.find("night light"), ["org.yutu.MoonMirror"])
        for words in ("airplane", "airplane mode"):
            self.assertEqual(self.find(words), [])
        said = {p.id: " ".join([p.name, p.comment] + list(p.keywords)).casefold() for p in self.pages}
        for page, text in said.items():
            self.assertNotIn("airplane", text, page)
            self.assertNotIn("night", text, page)

    def test_pages_are_for_the_search_only(self):
        self.assertFalse({p.id for p in self.pages} & {a.id for a in self.grid})
        for p in self.pages:
            self.assertIsNone(A.SAFE_ID.match(p.id))
            self.assertEqual(A.pin({"pinned": []}, p.id)["pinned"], [])
            self.assertFalse(A.can_add_to_menu(p.id, which_all))
            self.assertLessEqual(len(p.name), 14, "a tile shows 14 letters without shortening")
            self.assertTrue(p.comment and p.icon)

    def test_no_panel_no_pages(self):
        self.assertEqual(A.panel_pages(lambda p: None), [])

    def test_each_page_opens_a_section_the_bar_helper_knows(self):
        self.assertEqual([A.panel_argv(p) for p in self.pages],
                         [["yutu-quick", "panel", "open", p.section] for p in self.pages])
        self.assertEqual({p.section for p in self.pages}, set(SECTIONS))

    def test_nothing_found_has_a_next_step_that_works(self):
        text = A.empty_text("zzz", self.pages)
        self.assertTrue(text.startswith('No app matches "zzz".'))
        self.assertIn('type "settings" for Wi-Fi, sound, display', text)
        for name in ("Wi-Fi", "Sound", "Display"):
            self.assertIn(name, [p.name for p in self.pages if p.id in self.find("settings")])
        self.assertNotIn("Wi-Fi", A.empty_text("zzz"), "no promise when the panel is not installed")
        self.assertIn("empty the search field", A.empty_text("zzz"))


class DockItems(unittest.TestCase):
    def setUp(self):
        mk = lambda i, n, **kw: A.App(i, A.parse_desktop(entry(n, i.rsplit(".", 1)[-1].lower(), **kw)))  # noqa: E731
        self.apps = {"firefox": mk("firefox", "Firefox"),
                     "org.gnome.Nautilus": mk("org.gnome.Nautilus", "Files"),
                     "steam": mk("steam", "Library", StartupWMClass="steamwebhelper"),
                     "code-oss": mk("code-oss", "Code", StartupWMClass="code-oss"),
                     "kitty": mk("kitty", "kitty")}

    def items(self, clients, active=None, pinned=("firefox", "org.gnome.Nautilus", "not-installed")):
        return A.dock_items(list(pinned), self.apps, clients, active, which_all)

    def test_pinned_order_and_missing_left_out(self):
        its = self.items([])
        self.assertEqual([i["key"] for i in its], ["firefox", "org.gnome.Nautilus"])
        self.assertTrue(all(i["pinned"] and not i["windows"] for i in its))

    def test_open_windows_join_their_app_and_extra_apps_follow(self):
        cl = [{"address": "0x1", "class": "org.gnome.Nautilus", "title": "Home", "workspace": {"id": 1}},
              {"address": "0x2", "class": "steamwebhelper", "title": "Library", "workspace": {"id": 2}},
              {"address": "0x3", "class": "org.gnome.Nautilus", "title": "Music", "workspace": {"id": 1}},
              {"address": "0x4", "class": "SomeGame.x86_64", "title": "A Game", "workspace": {"id": 3}},
              {"address": "0x5", "class": "", "title": "", "workspace": {"id": 1}}]
        its = self.items(cl, active="0x3")
        keys = [i["key"] for i in its]
        self.assertEqual(keys, ["firefox", "org.gnome.Nautilus", "steam", "class:somegame.x86_64"])
        files = its[1]
        self.assertEqual(files["windows"], ["0x1", "0x3"])
        self.assertTrue(files["focused"])
        self.assertFalse(its[2]["pinned"])
        self.assertIsNone(its[3]["app_id"], "a window with no menu entry still gets a button")
        self.assertEqual(its[3]["name"], "A Game", "its window title, not the raw class")

    def test_class_matching(self):
        idx = A.class_index(self.apps)
        self.assertEqual(A.app_for_class("Firefox", idx), "firefox")
        self.assertEqual(A.app_for_class("code-oss", idx), "code-oss")
        self.assertEqual(A.app_for_class("nautilus", idx), "org.gnome.Nautilus")
        self.assertIsNone(A.app_for_class("", idx))
        self.assertIsNone(A.app_for_class("unknown", idx))
        # A second window of an app (its id plus one more part) joins that app: icon and name of the app.
        self.assertEqual(A.app_for_class("org.gnome.Nautilus.welcome", idx), "org.gnome.Nautilus")
        self.assertIsNone(A.app_for_class("org.gnome", idx))

    def test_window_with_no_entry_gets_a_readable_name_and_icon(self):
        """Build #12 picture 54: a letter "O" tile titled with the raw id "org.yutu.Askaroo.welcome"."""
        self.assertEqual(A.window_name("org.example.Tool.welcome", ""), "Welcome")
        self.assertEqual(A.window_name("org.example.Tool.welcome", "  Hello  there "), "Hello there")
        long_title = "A very long window title that keeps going and going"
        self.assertEqual(A.window_name("some-tool", long_title), "Tool")
        self.assertEqual(A.window_name("", long_title)[-1], "\u2026")
        self.assertEqual(A.window_name("", ""), "Window")
        self.assertEqual(A.window_name("game_app_42", long_title), "App")      # never a bare number
        self.assertEqual(A.window_name("42", ""), "Window")
        icons = A.window_icons("Org.Example.Tool")
        self.assertEqual(icons[:2], ["org.example.tool", "tool"])
        self.assertEqual(icons[2:], list(A.GENERIC_ICONS))
        cl = [{"address": "0x9", "class": "org.example.Tool.welcome", "title": "", "workspace": {"id": 1}}]
        it = self.items(cl, pinned=())[0]
        self.assertEqual(it["name"], "Welcome")
        self.assertNotIn(".", it["name"])
        with open(os.path.join(LIB, "yutudock", "app.py"), encoding="utf-8") as f:
            src = f.read()
        body = src.split("def icon_widget", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("A.GENERIC_ICONS", body, "the theme's generic app icon comes before a letter tile")
        self.assertLess(body.index("A.GENERIC_ICONS"), body.index("dock-letter"))
        self.assertIn("A.window_icons(", src)

    def test_click_walks_through_windows(self):
        it = {"windows": ["0xa", "0xb", "0xc"]}
        self.assertEqual(A.next_window(it, None), "0xa")
        self.assertEqual(A.next_window(it, "0xa"), "0xb")
        self.assertEqual(A.next_window(it, "0xc"), "0xa")
        self.assertIsNone(A.next_window({"windows": []}, None))


class Settings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {"HOME": self.tmp}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_defaults_without_file(self):
        cfg = A.load_config(self.env)
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["pinned"], A.DEFAULT_PINNED)
        self.assertEqual(cfg["icon_size"], A.DEFAULT_ICON_SIZE)

    def test_bad_values_are_cleaned(self):
        write(A.dock_config_path(self.env), json.dumps({"enabled": "yes", "icon_size": 500,
                                                       "pinned": ["ok.app", "bad id", "x\"y", 5, "ok.app"]}))
        cfg = A.load_config(self.env)
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["icon_size"], A.MAX_ICON)
        self.assertEqual(cfg["pinned"], ["ok.app"])
        write(A.dock_config_path(self.env), "not json")
        self.assertEqual(A.load_config(self.env)["pinned"], A.DEFAULT_PINNED)

    def test_pin_unpin_save_roundtrip(self):
        cfg = A.load_config(self.env)
        A.pin(cfg, "org.example.New")
        A.pin(cfg, "bad id")
        A.unpin(cfg, "kitty")
        A.save_config(cfg, self.env)
        again = A.load_config(self.env)
        self.assertIn("org.example.New", again["pinned"])
        self.assertNotIn("kitty", again["pinned"])
        self.assertNotIn("bad id", again["pinned"])

    def test_look_colours_and_other_dock(self):
        look = {"colors": {"background": "#FFFFFF", "accent2": "nope"}, "dock": {"enabled": True}}
        cols = A.look_colors(look)
        self.assertEqual(cols["background"], "#FFFFFF")
        self.assertEqual(cols["accent2"], A.DEFAULT_COLORS["accent2"])
        self.assertTrue(A.other_dock_on(look))
        self.assertFalse(A.other_dock_on({"dock": {"enabled": False}}))
        self.assertFalse(A.other_dock_on({}))
        self.assertFalse(A.other_dock_on([]))

    def test_menu_hides(self):
        live = home.Live
        on, off = {}, {"home": {"menu_hides_dock": False}}
        covering = live("menu", "shown", True)
        starting = live("menu", "starting", False)
        self.assertTrue(A.menu_hides(on, covering, True))
        self.assertTrue(A.menu_hides(on, starting, False))
        self.assertFalse(A.menu_hides(on, starting, True))
        for quiet in (None, home.DEFAULT_LIVE, live("menu", "hidden", False), live("desktop", "shown", False),
                      live("desktop", "starting", False), live("menu", "off", False)):
            self.assertFalse(A.menu_hides(on, quiet, False), quiet)
        for state in (covering, starting):
            self.assertFalse(A.menu_hides(off, state, False), "the owner keeps the dock")
        for look in ([], {"home": "x"}, {"home": {"menu_hides_dock": "no"}}):
            self.assertTrue(A.menu_hides(look, covering, True), "a broken setting is the default")
        for look in (on, off):                          # the same answer as the switch's own plan
            for state in (covering, live("menu", "hidden", False)):
                self.assertEqual(not A.menu_hides(look, state, True), home.pieces(look, state).dock)

    def test_menu_wait_happens_once(self):
        live = home.Live
        starting = live(home.MODE_MENU, home.MENU_STARTING, False)
        self.assertEqual(A.menu_wait(starting, False, False), (False, True))
        self.assertEqual(A.menu_wait(starting, False, True), (False, True))
        self.assertEqual(A.menu_wait(live("menu", home.MENU_OFF, False), False, True), (False, True))
        for state in (home.MENU_SHOWN, home.MENU_HIDDEN):
            self.assertEqual(A.menu_wait(live("menu", state, False), False, True), (True, False))
        self.assertEqual(A.menu_wait(starting, True, True), (True, False))
        for state in home.MENU_STATES:                  # a session on the desktop: the wait at login is over for good
            for waiting in (False, True):
                self.assertEqual(A.menu_wait(live(home.MODE_DESKTOP, state, False), False, waiting), (True, False))
        self.assertEqual(A.menu_wait(home.DEFAULT_LIVE, False, False), (False, False), "no live file yet: still open")
        self.assertEqual(A.menu_wait(None, False, True), (False, False))
        self.assertEqual(A.grace_ms(), 4000)

    def test_live_state_is_read_through_home(self):
        env = dict(self.env, XDG_RUNTIME_DIR=os.path.join(self.tmp, "run"))
        self.assertEqual(A.read_live(env), home.DEFAULT_LIVE)
        self.assertEqual(A.live_path(env), home.live_path(env))
        home.update_live(env, mode="menu", menu="shown", covering=True)
        self.assertTrue(A.read_live(env).covering)
        write(home.live_path(env), "{broken")
        self.assertFalse(A.menu_hides({}, A.read_live(env), False))
        with mock.patch.dict(sys.modules, {"moonmirror": None}):          # not installed: the dock always shows
            self.assertIsNone(A.read_live(env))
            self.assertIsNone(A.live_path(env))
            self.assertFalse(A.menu_hides({}, A.read_live(env), False))
            self.assertFalse(A.grid_is_search(A.read_live(env), False, None))

    def test_grid_or_search(self):
        menu, desktop = home.Live("menu", "hidden", False), home.Live("desktop", "shown", False)
        self.assertTrue(A.grid_is_search(menu, False, None))
        self.assertTrue(A.grid_is_search(menu, False, True))
        self.assertFalse(A.grid_is_search(menu, True, None), "an open grid closes")
        self.assertFalse(A.grid_is_search(menu, False, False))
        self.assertFalse(A.grid_is_search(desktop, False, None))
        self.assertFalse(A.grid_is_search(None, False, None))
        self.assertEqual(A.search_argv(), ["yutu-terrace", "search"])

    def test_add_to_game_menu(self):
        self.assertTrue(A.can_add_to_menu("org.example.Tea", which_all))
        self.assertFalse(A.can_add_to_menu("org.example.Tea", lambda _p: None))
        for bad in (None, "", "two words", "a;b"):
            self.assertFalse(A.can_add_to_menu(bad, which_all))
        self.assertEqual(A.add_to_menu_argv("org.example.Tea"), ["yutu-terrace", "link", "app:org.example.Tea"])

    def test_words_are_the_game_menus(self):
        lib = os.path.join(REPO, "desktop", "moon-terrace", "lib")
        with mock.patch.object(sys, "path", sys.path + [lib]):
            from moonterrace import model
        self.assertEqual(A.TEXT_ADD_TO_MENU, model.TEXT_ADD_TO_MENU)
        self.assertEqual(A.search_argv()[1], model.COMMAND_SEARCH)
        self.assertEqual(A.add_to_menu_argv("x")[1], model.COMMAND_LINK)

    def test_close_hint_once(self):
        self.assertTrue(A.hint_due(self.env))
        A.mark_hint_shown(self.env)
        self.assertFalse(A.hint_due(self.env))
        self.assertIn("Super + Q", A.HINT_BODY)
        self.assertIn("Close", A.HINT_BODY)


# ---------------------------------------------------------------- build #13: the default dock and window matching

def shipped_entry_files():
    """Every menu entry Yutu itself ships: tea/applications, each desktop/*/share/applications, askaroo/packaging."""
    out = []
    folders = [os.path.join(REPO, "tea", "applications"), os.path.join(REPO, "askaroo", "packaging")]
    for root, dirs, _files in os.walk(os.path.join(REPO, "desktop")):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__")]
        if os.path.basename(root) == "applications":
            folders.append(root)
    for folder in folders:
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
            if f.endswith(".desktop"):
                out.append(os.path.join(folder, f))
    return out


def shipped_apps():
    apps = {}
    for path in shipped_entry_files():
        with open(path, encoding="utf-8") as fh:
            apps[os.path.basename(path)[:-len(".desktop")]] = A.App(os.path.basename(path)[:-len(".desktop")],
                                                                     A.parse_desktop(fh.read()), path)
    return apps


class DefaultDock(unittest.TestCase):
    """Build #13: a games computer for an owner who does not use a terminal. Game stores replaces Terminal in the
    dock out of the box; Terminal stays in the grid; a dock the owner already saved is left alone."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {"HOME": self.tmp}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_game_stores_replaces_terminal(self):
        self.assertEqual(A.DEFAULT_PINNED, ["org.yutu.WebBrowser", "org.gnome.Nautilus", "steam", "org.yutu.GameStores",
                                            "org.yutu.MoonMirror", "org.gnome.TextEditor", "org.gnome.Loupe"])
        self.assertNotIn("kitty", A.DEFAULT_PINNED)
        self.assertTrue(all(A.SAFE_ID.match(p) for p in A.DEFAULT_PINNED))
        self.assertEqual(len(set(A.DEFAULT_PINNED)), len(A.DEFAULT_PINNED))

    def test_game_stores_entry_is_shipped_and_shown(self):
        apps = shipped_apps()
        self.assertIn("org.yutu.GameStores", apps, "the pinned id is the file tea ships")
        self.assertTrue(A.shown(apps["org.yutu.GameStores"], which_all))
        self.assertEqual(apps["org.yutu.GameStores"].name, "Game stores")

    def test_terminal_stays_in_the_grid(self):
        apps = shipped_apps()
        self.assertIn("kitty", apps)
        self.assertIn("kitty", [a.id for a in A.grid_apps(apps, which_all)])

    def test_default_dock_shows_game_stores_not_terminal(self):
        apps = shipped_apps()
        keys = [i["key"] for i in A.dock_items(A.load_config(self.env)["pinned"], apps, [], None, which_all)]
        self.assertIn("org.yutu.GameStores", keys)
        self.assertNotIn("kitty", keys)
        self.assertLess(keys.index("org.yutu.GameStores"), keys.index("org.yutu.MoonMirror"))

    def test_saved_pins_are_never_replaced(self):
        saved = ["firefox", "kitty", "org.gnome.Nautilus"]
        write(A.dock_config_path(self.env), json.dumps({"enabled": True, "pinned": saved, "icon_size": 56}))
        cfg = A.load_config(self.env)
        self.assertEqual(cfg["pinned"], saved, "an owner who kept Terminal keeps it, Game stores is not added")
        A.save_config(cfg, self.env)
        with open(A.dock_config_path(self.env), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["pinned"], saved)
        write(A.dock_config_path(self.env), json.dumps({"pinned": []}))
        self.assertEqual(A.load_config(self.env)["pinned"], [], "an emptied dock stays empty")


class WebBrowserPin(unittest.TestCase):
    """Coordinator's decision, 20 Dec 2026: what WE pin shows our own neutral icon and the label "Web browser"; what
    the system lists from installed apps may keep what it reports. Yutu's entry opens the default browser, whose own
    entry is folded into ours: one browser button in the dock and the grid, lit while the browser's window is open."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.usr = os.path.join(self.tmp, "usr")
        self.env = {"HOME": self.home, "XDG_DATA_DIRS": self.usr, "XDG_CONFIG_DIRS": os.path.join(self.tmp, "xdg")}
        with open(os.path.join(SYSTEM, "usr", "local", "share", "applications", A.WEB_ID + ".desktop"),
                  encoding="utf-8") as f:
            write(os.path.join(self.usr, "applications", A.WEB_ID + ".desktop"), f.read())
        write(os.path.join(self.usr, "applications", "firefox.desktop"), entry("Browser A", "firefox"))
        write(os.path.join(self.usr, "applications", "other.desktop"), entry("Browser B", "other"))
        write(os.path.join(self.usr, "applications", "org.gnome.Nautilus.desktop"), entry("Files", "nautilus"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def set_default(self, desktop_id):
        write(os.path.join(self.home, ".config", "mimeapps.list"),
              "[Default Applications]\nx-scheme-handler/https=%s.desktop;\n" % desktop_id)

    def test_default_pins_name_no_browser_of_its_own(self):
        self.assertEqual(A.DEFAULT_PINNED[0], A.WEB_ID)
        for pid in A.DEFAULT_PINNED:
            self.assertFalse(re.search(r"firefox|chrom|brave|wolf|opera|vivaldi|edge", pid, re.I), pid)

    def test_shipped_entry(self):
        app = shipped_apps()[A.WEB_ID]
        self.assertEqual(app.name, "Web browser")
        self.assertEqual(app.icon, A.WEB_ID)                    # our own drawing, checked by ShippedIcons
        self.assertEqual(app.exec, "yutu-dock web %U")
        self.assertTrue(A.shown(app, which_all))
        with open(app.path, encoding="utf-8") as f:
            self.assertNotIn("MimeType", A.parse_desktop(f.read()), "it must never become the default for links")

    def test_shipped_mimeapps_default_is_folded(self):
        env = dict(self.env, XDG_CONFIG_HOME=SKEL)              # the shipped ~/.config/mimeapps.list
        self.assertEqual(A.pick_browser(lambda d: d == "firefox", env), "firefox")

    def test_one_browser_button_in_grid_and_dock(self):
        self.set_default("firefox")
        apps = A.scan(self.env)
        self.assertEqual(apps["firefox"].folded_into, A.WEB_ID)
        grid = [a.id for a in A.grid_apps(apps, which_all)]
        self.assertIn(A.WEB_ID, grid)
        self.assertNotIn("firefox", grid, "no second entry for the same browser")
        self.assertIn("other", grid, "other browsers keep the entry the system reports")
        clients = [{"address": "0x1", "class": "firefox", "title": "A page", "workspace": {"id": 1}}]
        its = A.dock_items([A.WEB_ID, "org.gnome.Nautilus"], apps, clients, "0x1", which_all)
        self.assertEqual([i["key"] for i in its], [A.WEB_ID, "org.gnome.Nautilus"], "no extra browser button")
        self.assertEqual(its[0]["windows"], ["0x1"])
        self.assertTrue(its[0]["focused"])
        self.assertEqual((its[0]["name"], its[0]["icon"]), ("Web browser", A.WEB_ID))

    def test_a_saved_browser_pin_shows_as_ours_and_unpins_with_it(self):
        self.set_default("firefox")
        apps = A.scan(self.env)
        its = A.dock_items(["firefox", A.WEB_ID], apps, [], None, which_all)
        self.assertEqual([i["key"] for i in its], [A.WEB_ID])
        cfg = {"pinned": ["firefox", "org.gnome.Nautilus"]}
        self.assertEqual(A.unpin(cfg, A.WEB_ID, apps)["pinned"], ["org.gnome.Nautilus"])

    def test_typing_the_browsers_own_name_finds_our_button(self):
        """The folded entry is left out of the grid; its name and id still find "Web browser" (matched only,
        never shown), so a person who types the browser's name does not get an empty grid."""
        self.set_default("firefox")
        apps = A.scan(self.env)
        grid = A.grid_apps(apps, which_all)
        for typed in ("firefox", "browser a"):
            self.assertEqual([a.id for a in A.search(grid, typed)], [A.WEB_ID], typed)
        self.assertEqual(apps[A.WEB_ID].name, "Web browser")
        self.set_default("other")                                  # another default: its words, not the first one's
        grid = A.grid_apps(A.scan(self.env), which_all)
        self.assertEqual([a.id for a in A.search(grid, "browser b")], [A.WEB_ID])
        self.assertEqual([a.id for a in A.search(grid, "firefox")], ["firefox"])

    def test_another_default_browser_is_the_one_folded(self):
        self.set_default("other")
        apps = A.scan(self.env)
        self.assertEqual(apps["other"].folded_into, A.WEB_ID)
        self.assertEqual(apps["firefox"].folded_into, "")
        self.assertIn("firefox", [a.id for a in A.grid_apps(apps, which_all)])
        idx = A.class_index(apps)
        self.assertEqual(A.app_for_class("other", idx), A.WEB_ID)
        self.assertEqual(A.app_for_class("firefox", idx), "firefox")

    def test_no_default_set_falls_back_to_the_shipped_browser(self):
        apps = A.scan(self.env)
        self.assertEqual(apps["firefox"].folded_into, A.WEB_ID)

    def test_nothing_folded_without_our_entry(self):
        os.remove(os.path.join(self.usr, "applications", A.WEB_ID + ".desktop"))
        self.set_default("firefox")
        apps = A.scan(self.env)
        self.assertEqual(apps["firefox"].folded_into, "")
        self.assertIn("firefox", [a.id for a in A.grid_apps(apps, which_all)])

    def test_web_command_opens_the_default_with_links(self):
        self.set_default("other")
        calls = []
        rc = P.open_web(["https://example.org"], self.env, find=lambda d: d in ("firefox", "other"),
                        execvp=lambda prog, argv: calls.append(argv))
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [["gtk-launch", "other", "https://example.org"]])
        calls.clear()
        self.assertEqual(P.open_web([], self.env, find=lambda d: d == "firefox",
                                    execvp=lambda prog, argv: calls.append(argv)), 0)
        self.assertEqual(calls, [["gtk-launch", "firefox"]], "default not installed: the shipped browser")
        self.assertEqual(P.open_web([], self.env, find=lambda d: False, execvp=lambda *a: calls.append(a)), 1)

    def test_our_own_entry_set_as_default_is_skipped(self):
        self.set_default(A.WEB_ID)
        self.assertEqual(A.default_browsers(self.env), [])
        self.assertEqual(A.pick_browser(lambda d: d == "firefox", self.env), "firefox")


class WindowMatching(unittest.TestCase):
    """Windows whose class is not their menu entry's id still light up that entry in the dock."""

    def setUp(self):
        self.apps = shipped_apps()
        self.apps["fcitx5-configtool"] = A.App("fcitx5-configtool", A.parse_desktop(entry("Typing Languages",
                                                                                          "fcitx5-configtool")))
        self.apps["steam"] = A.App("steam", A.parse_desktop(entry("Library", "steam")))
        self.index = A.class_index(self.apps)

    def match(self, cls, title=""):
        return A.app_for_window(cls, title, self.index, self.apps)

    @unittest.skipUnless(os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "askaroo")),
                         "needs the separate askaroo folder, which is not in the public copy")
    def test_each_shipped_window_finds_its_entry(self):
        cases = {"org.yutu.GameStores": "org.yutu.GameStores",       # tea/bin/yutu-stores application_id
                 "org.yutu.MoonMirror": "org.yutu.MoonMirror",       # moonmirror/app.py application_id
                 "org.yutu.Askaroo": "org.yutu.Askaroo",
                 "org.yutu.Askaroo.welcome": "org.yutu.Askaroo.welcome",   # gtk_windows set_prgname + its entry
                 "org.yutu.Askaroo.savedLooks": "org.yutu.Askaroo",        # no entry of its own: the app's
                 "org.yutu.askaroo.game": "org.yutu.Askaroo",
                 "org.yutu.askaroo.Camera": "org.yutu.Askaroo",
                 "kitty": "kitty"}
        for cls, want in cases.items():
            if cls in self.apps:
                want = cls                        # a window that has an entry of its own (Askaroo's extra windows)
            self.assertEqual(self.match(cls, "x"), want, cls)

    def test_class_aliases(self):
        self.assertEqual(self.match("org.fcitx.fcitx5-config-qt"), "fcitx5-configtool")
        self.assertEqual(self.match("fcitx5-config-qt"), "fcitx5-configtool")
        self.assertEqual(self.match("steamwebhelper"), "steam")
        del self.apps["fcitx5-configtool"]
        idx = A.class_index(self.apps)
        self.assertNotEqual(A.app_for_class("org.fcitx.fcitx5-config-qt", idx), "fcitx5-configtool",
                            "an alias is used only when its entry is installed")

    def test_ai_code_terminal_window(self):
        self.assertEqual(self.match("kitty", "Yutu AI"), "org.yutu.AiCode")
        self.assertEqual(self.match("kitty", "  Yutu   AI "), "org.yutu.AiCode")
        self.assertEqual(self.match("kitty", "~/Projects"), "kitty", "a plain terminal stays Terminal")
        self.assertEqual(self.match("org.yutu.MoonMirror", "Yutu AI"), "org.yutu.MoonMirror",
                         "the title rule is for terminals only")
        del self.apps["org.yutu.AiCode"]
        self.assertEqual(self.match("kitty", "Yutu AI"), "kitty", "without AI Code installed: Terminal")

    def test_dock_groups_ai_code_window_under_ai_code(self):
        clients = [{"address": "0x1", "class": "kitty", "title": "Yutu AI", "workspace": {"id": 1}},
                   {"address": "0x2", "class": "kitty", "title": "bash", "workspace": {"id": 1}}]
        its = A.dock_items(["kitty"], self.apps, clients, None, which_all)
        by = {i["key"]: i["windows"] for i in its}
        self.assertEqual(by["kitty"], ["0x2"])
        self.assertEqual(by["org.yutu.AiCode"], ["0x1"])

    def test_app_ids_in_code_match_their_entries(self):
        """The window ids written in the apps' own code are the ids of the entries the dock pins."""
        checks = [(os.path.join(REPO, "tea", "bin", "yutu-stores"), "org.yutu.GameStores"),
                  (os.path.join(REPO, "desktop", "moon-mirror", "lib", "moonmirror", "app.py"), "org.yutu.MoonMirror"),
                  (os.path.join(REPO, "askaroo", "src", "askaroo", "core", "app.py"), "org.yutu.Askaroo")]
        for path, app_id in checks:
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as f:
                self.assertRegex(f.read(), r"application_id=\"%s\"|APP_ID = \"%s\"" % (re.escape(app_id),
                                                                                         re.escape(app_id)), path)
            self.assertIn(app_id, self.apps)


class ShippedIcons(unittest.TestCase):
    """Every entry Yutu ships has a picture: its own icon file in the tree, or a standard name the shipped icon
    theme (papirus-icon-theme, Papirus-Dark) has. Its StartupWMClass, when set, is its own id."""

    # all in Papirus ("code-oss": seen in the image built on 21 Dec 2026)
    THEME_NAMES = frozenset(("utilities-terminal", "applications-games", "fcitx", "document-save", "code-oss",
                             # Papirus names for the mixer and the system monitor (28 Dec 2026): not yet seen in
                             # an image; the next image check must show them
                             "multimedia-volume-control", "utilities-system-monitor"))

    def own_icon_files(self):
        found = set()
        for top in ("askaroo", "desktop", "tea"):
            for root, _dirs, files in os.walk(os.path.join(REPO, top)):
                if os.sep + "icons" + os.sep not in root + os.sep:
                    continue
                for f in files:
                    if f.endswith((".png", ".svg")):
                        found.add(f.rsplit(".", 1)[0])
        return found

    def test_every_visible_entry_has_an_icon(self):
        own = self.own_icon_files()
        for app in shipped_apps().values():
            if not A.shown(app, which_all) and not app.wmclass:
                continue                          # hidden helper entries never reach the dock or the grid
            self.assertTrue(app.icon, app.path)
            if os.path.isabs(app.icon):
                continue
            ok = app.icon in own if app.icon.startswith("org.yutu.") else app.icon in self.THEME_NAMES
            self.assertTrue(ok, "%s: Icon=%s is not shipped" % (app.path, app.icon))

    def test_startup_wm_class_is_the_entry_id(self):
        for app in shipped_apps().values():
            if app.wmclass:
                self.assertEqual(app.wmclass, app.id, app.path)


class Style(unittest.TestCase):
    def test_css_uses_the_look(self):
        css = S.css(A.look_colors({"colors": {"accent2": "#123456"}}), 64)
        self.assertIn("#123456", css)
        self.assertIn(".dock-dot.open", css)
        self.assertIn("min-width: 72px", css)        # tile = icon 64 + 16 - 8
        self.assertEqual(css.count("{"), css.count("}"))

    def test_surfaces_are_solid(self):
        css = S.css(A.DEFAULT_COLORS).splitlines()
        for start, ground in ((".dock-shelf {", "background"), ("popover.dock-menu > contents {", "background"),
                              ("window.yutu-grid {", "background"), (".dock-letter {", "surface")):
            line = [ln for ln in css if ln.startswith(start)][0]
            self.assertIn("background: %s" % S.rgba(A.DEFAULT_COLORS[ground], 1.0), line)
        self.assertNotIn("blur(", "\n".join(css))

    def test_text_stays_readable(self):
        bad = dict(A.DEFAULT_COLORS, background="#F4F1EA", text="#EEEEEE")
        self.assertEqual(S.readable_text(bad), "#0E1420")
        self.assertEqual(S.readable_text(A.DEFAULT_COLORS), A.DEFAULT_COLORS["text"])
        self.assertGreater(S.contrast("#000000", "#FFFFFF"), 20)

    def test_no_lantern_red_in_dock_shelf(self):
        css = S.css(A.DEFAULT_COLORS)
        shelf = [ln for ln in css.splitlines() if ln.startswith(".dock-shelf")][0]
        self.assertNotIn("178, 58, 51", shelf)


class Hyprland(unittest.TestCase):
    def test_dispatch_text_is_lua_and_checked(self):
        self.assertEqual(H.focus_cmd("0x55d0aa"), 'dispatch hl.dsp.focus({ window = "address:0x55d0aa" })')
        self.assertEqual(H.close_cmd("0xABC"), 'dispatch hl.dsp.window.close({ window = "address:0xABC" })')
        self.assertEqual(H.launch_cmd("org.gnome.Nautilus"),
                         'dispatch hl.dsp.exec_cmd("yutu-dock open org.gnome.Nautilus")')  # brandlint: ok
        for bad in ("", "55d0", "0x12\") os.execute(\"x", "address:0x1"):
            with self.assertRaises(ValueError):
                H.focus_cmd(bad)
            with self.assertRaises(ValueError):
                H.close_cmd(bad)
        for bad in ("", "a b", 'x");hl.dsp.exit("', "../x", "-rf"):
            with self.assertRaises(ValueError):
                H.launch_cmd(bad)

    def test_events(self):
        self.assertTrue(H.needs_refresh("openwindow>>55d0,1,kitty,~\n"))
        self.assertTrue(H.needs_refresh("closewindow>>55d0"))
        self.assertFalse(H.needs_refresh("workspacev2>>2,2"))
        self.assertEqual(H.active_from_event("activewindowv2>>55d0aa"), "0x55d0aa")
        self.assertEqual(H.active_from_event("activewindowv2>>"), "")
        self.assertEqual(H.active_from_event("activewindowv2>>zz"), "")
        self.assertIsNone(H.active_from_event("openwindow>>1,2,3,4"))

    def test_socket_dir_needs_signature(self):
        self.assertIsNone(H.socket_dir({"XDG_RUNTIME_DIR": "/run/user/1"}))
        self.assertIsNone(H.socket_dir({"HYPRLAND_INSTANCE_SIGNATURE": "../x", "XDG_RUNTIME_DIR": "/r"}))
        self.assertEqual(H.socket_dir({"HYPRLAND_INSTANCE_SIGNATURE": "abc", "XDG_RUNTIME_DIR": "/r"}), "/r/hypr/abc")

    def test_request_over_a_real_socket(self):
        tmp = tempfile.mkdtemp(dir="/tmp")
        try:
            os.makedirs(os.path.join(tmp, "hypr", "sig"))
            path = os.path.join(tmp, "hypr", "sig", ".socket.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(path)
            srv.listen(2)
            got = []

            def serve():
                for _ in range(2):
                    c, _a = srv.accept()
                    cmd = c.recv(4096).decode()
                    got.append(cmd)
                    c.sendall(json.dumps([{"address": "0x1", "class": "kitty"}]).encode() if cmd == "j/clients"
                              else b"ok")
                    c.close()
            t = threading.Thread(target=serve, daemon=True)
            t.start()
            env = {"HYPRLAND_INSTANCE_SIGNATURE": "sig", "XDG_RUNTIME_DIR": tmp}
            self.assertEqual(H.clients(env)[0]["class"], "kitty")
            self.assertTrue(H.ok(H.request(H.focus_cmd("0x1"), env)))
            t.join(2)
            self.assertEqual(got[1], 'dispatch hl.dsp.focus({ window = "address:0x1" })')
            srv.close()
        finally:
            shutil.rmtree(tmp)
        self.assertIsNone(H.request("j/clients", {"HYPRLAND_INSTANCE_SIGNATURE": "none", "XDG_RUNTIME_DIR": "/nonexistent"}))
        self.assertEqual(H.clients({}, req=lambda c, e: "garbage"), [])


class Command(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(P.parse([]), ("grid", "toggle"))
        self.assertEqual(P.parse(["grid"]), ("grid", "toggle"))
        self.assertEqual(P.parse(["grid", "open"]), ("grid", "open"))
        self.assertIsNone(P.parse(["grid", "sideways"]))
        self.assertEqual(P.decode("reload\n"), ("reload",))
        self.assertIsNone(P.decode("rm -rf"))

    def test_running_dock_answers(self):
        sent = []
        rc = P.main(["grid"], send_fn=lambda c: sent.append(c) or True, run=lambda a: 1, spawn=lambda a: False)
        self.assertEqual((rc, sent), (0, [("grid", "toggle")]))

    def test_starts_the_service_then_retries(self):
        answers = iter([False, True])
        ran = []
        rc = P.main(["grid", "open"], send_fn=lambda c: next(answers), run=lambda a: ran.append(a) or 0,
                    spawn=lambda a: False)
        self.assertEqual(rc, 0)
        self.assertEqual(ran, [["systemctl", "--user", "start", "yutu-dock.service"]])

    def test_falls_back_to_the_launcher_list(self):
        spawned = []
        rc = P.main([], send_fn=lambda c: False, run=lambda a: 1, spawn=lambda a: spawned.append(a) or True)
        self.assertEqual((rc, spawned), (0, [["fuzzel"]]))

    def test_close_and_reload_need_nothing_running(self):
        for argv in (["grid", "close"], ["reload"], ["quit"]):
            self.assertEqual(P.main(argv, send_fn=lambda c: False, run=lambda a: 1 / 0, spawn=lambda a: 1 / 0), 0)

    def test_unknown_command(self):
        self.assertEqual(P.main(["dance"], send_fn=lambda c: True), 2)

    def test_socket_roundtrip(self):
        tmp = tempfile.mkdtemp(dir="/tmp")
        try:
            env = {"XDG_RUNTIME_DIR": tmp}
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(P.sock_path(env))
            srv.listen(1)
            got = []

            def serve():
                c, _a = srv.accept()
                line = c.recv(100).decode()
                got.append(P.decode(line))
                c.sendall(b"ok\n")
                c.close()
            t = threading.Thread(target=serve, daemon=True)
            t.start()
            self.assertTrue(P.send(("grid", "open"), env))
            t.join(2)
            self.assertEqual(got, [("grid", "open")])
            srv.close()
            self.assertFalse(P.send(("grid", "open"), {"XDG_RUNTIME_DIR": "/nonexistent"}))
        finally:
            shutil.rmtree(tmp)

    def test_launcher_runs_with_isolated_python(self):
        out = subprocess.run([sys.executable, "-I", os.path.join(BIN, "yutu-dock"), "--help"],
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("yutu-dock grid", out.stdout)


class Launch(unittest.TestCase):
    """`yutu-dock open ID` (launch.py): build #12 pictures 53 and 66, Terminal and AI Code did nothing and said
    nothing. A program that ends with an error before its window shows must give a plain notice."""

    class Proc:
        def __init__(self, pid=4242):
            self.pid = pid

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = {"HOME": self.tmp, "XDG_DATA_DIRS": os.path.join(self.tmp, "usr")}
        self.apps = os.path.join(self.tmp, "usr", "applications")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_open(self, app_id, status, lines=(), popen_error=None):
        sent, spawned, fell_back = [], [], []

        def popen(argv, **kw):
            if popen_error:
                raise popen_error
            spawned.append((argv, kw))
            return self.Proc()
        rc = L.open_app(app_id, self.env, send=lambda i, r: sent.append((i, r)) or True, popen=popen,
                        fallback=lambda i: fell_back.append(i) or 0, logs=lambda tag, pid: list(lines),
                        stream=lambda tag: None if not lines else type("S", (), {
                            "fileno": lambda s: 1, "close": lambda s: None})(),
                        wait=lambda p, t: status)
        return rc, sent, spawned, fell_back

    def test_exec_field_codes_and_quotes(self):
        e = A.parse_desktop(entry("Files", "nautilus"))
        self.assertEqual(L.exec_argv(e), ["nautilus"])
        e = {"Exec": 'tool --title "Two words" %i %c --x=%f %%done', "Icon": "tool-icon", "Name": "Tool"}
        self.assertEqual(L.exec_argv(e), ["tool", "--title", "Two words", "--icon", "tool-icon", "Tool", "--x=",
                                          "%done"])
        self.assertIsNone(L.exec_argv({"Exec": 'bad "quote'}))
        self.assertIsNone(L.exec_argv({"Exec": "  "}))

    def test_what_it_starts_itself(self):
        self.assertTrue(L.watchable({"Exec": "kitty"}))
        self.assertFalse(L.watchable({"Exec": "nautilus", "DBusActivatable": "true"}))
        self.assertFalse(L.watchable({"Exec": "htop", "Terminal": "true"}))
        self.assertFalse(L.watchable({"Exec": "x", "Type": "Link"}))

    def test_plain_reasons(self):
        gl = ["OSError: Failed to create GLFWwindow", "EGL: Failed to create context"]
        self.assertEqual(L.plain_reason(1, gl), "The graphics on this computer could not draw its window.")
        self.assertIn("missing", L.plain_reason(127))
        self.assertIn("not allowed", L.plain_reason(126))
        self.assertEqual(L.plain_reason(-11), "It stopped unexpectedly.")
        self.assertEqual(L.plain_reason(3, ["Traceback (most recent call last):", "ValueError: no config"]),
                         "ValueError: no config")
        self.assertEqual(L.plain_reason(2), "It closed with an error (code 2).")
        r = L.clean("x\x1b[31m" + "y" * 400)
        self.assertLessEqual(len(r), L.MAX_REASON)
        self.assertTrue(r.isprintable())

    def test_failure_is_reported_to_the_dock(self):
        write(os.path.join(self.apps, "kitty.desktop"), entry("Terminal", "kitty"))
        rc, sent, spawned, fell_back = self.run_open("kitty", 1, ["EGL: Failed to create context"])
        self.assertEqual(rc, 1)
        self.assertEqual(spawned[0][0], ["kitty"])
        self.assertTrue(spawned[0][1]["start_new_session"])
        self.assertEqual(sent, [("kitty", "The graphics on this computer could not draw its window.")])
        self.assertEqual(fell_back, [])

    def test_running_or_handed_over_says_nothing(self):
        write(os.path.join(self.apps, "kitty.desktop"), entry("Terminal", "kitty"))
        for status in (None, 0):       # still running after the wait / a running copy took it over
            rc, sent, _sp, _fb = self.run_open("kitty", status)
            self.assertEqual((rc, sent), (0, []))

    def test_missing_program(self):
        write(os.path.join(self.apps, "gone.desktop"), entry("Gone", "gone-tool"))
        rc, sent, _sp, _fb = self.run_open("gone", None, popen_error=FileNotFoundError(2, "No such file"))
        self.assertEqual(rc, 127)              # the game menu reads the code
        self.assertIn("missing", sent[0][1])
        self.assertEqual(self.run_open("gone", None, popen_error=PermissionError(13, "no"))[0], 126)
        self.assertEqual([self.run_open("gone", s)[0] for s in (126, 127, 3, -11)], [126, 127, 1, 1])

    def test_others_go_to_gtk_launch(self):
        write(os.path.join(self.apps, "org.gnome.Nautilus.desktop"),
              entry("Files", "nautilus", DBusActivatable="true"))
        for app_id in ("org.gnome.Nautilus", "not-installed"):
            rc, sent, spawned, fell_back = self.run_open(app_id, 1)
            self.assertEqual((rc, sent, spawned, fell_back), (0, [], [], [app_id]))
        self.assertEqual(self.run_open("bad id", 1)[0], 2)

    def test_wait_uses_no_polling(self):
        p = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(3)"])
        self.assertEqual(L.wait_exit(p, 10), 3)
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            self.assertIsNone(L.wait_exit(p, 0.2))
        finally:
            p.kill()
            p.wait()

    def test_failure_message_roundtrip(self):
        self.assertEqual(P.decode_failure("failed kitty The graphics could not start.\n"),
                         ("kitty", "The graphics could not start."))
        self.assertEqual(P.decode_failure("failed kitty"), ("kitty", ""))
        for bad in ("failed", "failed bad;id x", "reload", "", None, "grid open"):
            self.assertIsNone(P.decode_failure(bad))
        self.assertIsNone(P.decode("failed kitty x"), "not one of the fixed commands")
        tmp = tempfile.mkdtemp(dir="/tmp")
        try:
            env = {"XDG_RUNTIME_DIR": tmp}
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(P.sock_path(env))
            srv.listen(1)
            got = []

            def serve():
                c, _a = srv.accept()
                got.append(P.decode_failure(c.recv(400).decode()))
                c.sendall(b"ok\n")
                c.close()
            t = threading.Thread(target=serve, daemon=True)
            t.start()
            self.assertTrue(P.send_failure("kitty", "It could not\nreach the screen.", env))
            t.join(2)
            self.assertEqual(got, [("kitty", "It could not reach the screen.")])
            srv.close()
        finally:
            shutil.rmtree(tmp)

    def test_open_command(self):
        self.assertEqual(P.main(["open"], send_fn=lambda c: 1 / 0), 2)
        self.assertEqual(P.main(["open", "a", "b"], send_fn=lambda c: 1 / 0), 2)

    def test_dock_notifies_only_without_a_new_window(self):
        with open(os.path.join(LIB, "yutudock", "app.py"), encoding="utf-8") as f:
            src = f.read()
        failed = src.split("def on_launch_failed", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.pending.pop(app_id", failed)
        self.assertIn('"%s could not start." % name', failed)
        self.assertIn("self.notify(", failed)
        self.assertIn("P.decode_failure(line)", src)
        hint = src.split("def show_hint", 1)[1].split("\n    class ", 1)[0]
        self.assertIn("self.notify(", hint, "one notification path for the hint and the failures")
        # No timer for this: launches settle on Hyprland's window events.
        prune = src.split("def prune_pending", 1)[1].split("\n        def ", 1)[0]
        self.assertNotIn("timeout_add", prune)


class DockSteadyWidth(unittest.TestCase):
    """Build #12 picture 72: the dock re-centred and shrank as apps closed, so a click at the old Files spot
    missed. While the pointer is on the dock (or its menu is used) it keeps its width."""

    def test_width_held_while_pointer_is_on_the_dock(self):
        with open(os.path.join(LIB, "yutudock", "app.py"), encoding="utf-8") as f:
            src = f.read()
        refresh = src.split("def refresh(self):", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.hold_width()", refresh)
        self.assertLess(refresh.index("self.hold_width()"), refresh.index("self.shelf.remove"))
        hold = src.split("def hold_width", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.win.set_size_request(w, -1)", hold)
        leave = src.split("def on_pointer_leave", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.release_width()", leave)
        self.assertIn("self.menus_attached or self.after_menu", leave)
        self.assertIn("Gtk.EventControllerMotion()", src)
        menu = src.split("def open_menu", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.hold_width()", menu)
        self.assertNotIn("timeout_add", hold + leave)


class DockTip(unittest.TestCase):
    def test_close_only_while_there_is_a_window(self):
        tip = lambda n: A.dock_tip({"name": "Files", "windows": ["0x%d" % i for i in range(n)]})  # noqa: E731
        self.assertEqual(tip(0), "Files\nRight-click for more")
        self.assertEqual(tip(1), "Files  (open)\nRight-click for Close and more")
        self.assertEqual(tip(3), "Files  (3 windows)\nRight-click for Close and more")


class DockFits(unittest.TestCase):
    """The row of icons never gets wider than the screen while smaller icons can prevent it."""

    def test_full_dock_on_a_small_laptop(self):
        self.assertGreater(A.dock_width(A.MAX_PINNED, A.DEFAULT_ICON_SIZE), 1366)
        size = A.fit_icon_size(A.DEFAULT_ICON_SIZE, A.MAX_PINNED, 1366)
        self.assertGreaterEqual(size, A.MIN_ICON)
        self.assertLessEqual(A.dock_width(A.MAX_PINNED, size), 1366)

    def test_as_big_as_fits(self):
        for screen in (1366, 1600, 1920, 2560):
            for count in range(0, 40):
                size = A.fit_icon_size(56, count, screen)
                self.assertTrue(A.MIN_ICON <= size <= 56)
                if size > A.MIN_ICON:
                    self.assertLessEqual(A.dock_width(count, size), screen)
                if size < 56:
                    self.assertGreater(A.dock_width(count, size + 1), screen, "not smaller than it must be")

    def test_unknown_screen_or_enough_room_changes_nothing(self):
        for screen in (0, None, 1366):
            self.assertEqual(A.fit_icon_size(56, 7, screen), 56)
        self.assertEqual(A.fit_icon_size(56, 30, 0), 56)
        self.assertEqual(A.fit_icon_size(56, 60, 800), A.MIN_ICON)

    def test_measures_are_the_style_sheets(self):
        css = S.css(icon_size=40)

        def rule(name):
            return re.search(r"^%s \{(.*?)\}$" % re.escape(name), css, re.M).group(1)

        def sides(text, prop):              # left + right of a padding or margin
            v = [int(x[:-2]) if x != "0" else 0 for x in re.search(r"(?:^|[ ;])%s: ([^;]+);" % prop, text).group(1).split()]
            return v[1] + (v[3] if len(v) == 4 else v[1])
        app, shelf, sep = rule(".dock-app"), rule(".dock-shelf"), rule(".dock-sep")
        width = int(re.search(r"min-width: (\d+)px", app).group(1))
        self.assertEqual(width + sides(app, "padding"), 40 + A.DOCK_SLOT)
        self.assertIn("border: 1px solid", shelf)
        self.assertEqual(sides(shelf, "padding") + sides(shelf, "margin") + 2, A.DOCK_ENDS)
        self.assertEqual(int(re.search(r"min-width: (\d+)px", sep).group(1)) + sides(sep, "margin"), A.DOCK_SEP)


class GridLayout(unittest.TestCase):
    """Build #12 picture 75: the tiles were left-aligned with a big empty right side, and only a small hint said
    how to leave the full-screen grid."""

    def test_columns_fit_the_screen(self):
        self.assertEqual(A.grid_columns(1280), 8)
        self.assertEqual(A.grid_columns(1920), A.GRID_MAX_COLS)
        self.assertEqual(A.grid_columns(800), 4)
        self.assertEqual(A.grid_columns(300), A.GRID_MIN_COLS)
        self.assertEqual(A.grid_columns(0), A.GRID_MAX_COLS)
        self.assertEqual(A.grid_columns(None), A.GRID_MAX_COLS)

    def test_rows_and_short_last_row(self):
        self.assertEqual(A.grid_rows(range(12), 8), [list(range(8)), list(range(8, 12))])
        self.assertEqual(A.grid_rows([], 8), [])
        self.assertEqual(A.grid_rows("abc", 0), [["a"], ["b"], ["c"]])

    def test_rows_are_centred_and_there_is_a_close_button(self):
        with open(os.path.join(LIB, "yutudock", "app.py"), encoding="utf-8") as f:
            src = f.read()
        grid = src.split("class Grid:", 1)[1]
        self.assertNotIn("FlowBox", grid, "a FlowBox leaves a short last row on the left")
        lay = grid.split("def lay_out", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("A.grid_rows(", lay)
        self.assertIn("row.set_halign(Gtk.Align.CENTER)", lay)
        self.assertIn("self.rows.set_halign(Gtk.Align.CENTER)", grid)
        self.assertIn('"window-close-symbolic"', grid)
        self.assertIn("close.set_halign(Gtk.Align.END)", grid)
        self.assertIn('close.connect("clicked", lambda *_: self.toggle(False))', grid)
        bg = grid.split("def on_background_click", 1)[1].split("\n        def ", 1)[0]
        self.assertIn("self.toggle(False)", bg)
        self.assertIn("Gtk.Button", bg, "a click on a tile or a button does not close the grid")
        css = S.css()
        self.assertIn("button.grid-close", css)
        self.assertIn(".grid-app:focus-visible", css)


SECTIONS = ("wifi", "bluetooth", "sound", "display", "power", "session", "notifications")


class BarOpen(unittest.TestCase):
    """yutu-bar-open with a fake yutu-quick, logger and notify-send on PATH."""

    def run_it(self, args, quick_script, extra_env=None, with_quick=True):
        tmp = tempfile.mkdtemp()
        try:
            log = os.path.join(tmp, "log")
            fakes = [("logger", 'echo "logger $*" >> "%s"' % log), ("notify-send", 'echo "notify $*" >> "%s"' % log)]
            if with_quick:
                fakes.append(("yutu-quick", quick_script))
            for name, body in fakes:
                p = os.path.join(tmp, name)
                write(p, "#!/bin/sh\n" + body.replace("LOG", log) + "\n")
                os.chmod(p, 0o755)
            env = {"PATH": tmp + ":/usr/bin:/bin"}
            env.update(extra_env or {})
            open(log, "a").close()
            rc = subprocess.run(["sh", os.path.join(BIN, "yutu-bar-open")] + args, env=env, timeout=10).returncode
            with open(log) as f:
                return rc, f.read()
        finally:
            shutil.rmtree(tmp)

    def test_section_opens(self):
        rc, log = self.run_it(["wifi"], 'echo "quick $*" >> LOG')
        self.assertEqual(rc, 0)
        self.assertIn("logger -t yutu-bar -- click wifi", log)
        # toggle: the same icon again closes the panel, another icon switches it to its own section
        self.assertIn("quick panel toggle wifi", log)

    def test_every_section_reaches_the_panel(self):
        for section in SECTIONS:
            rc, log = self.run_it([section], 'echo "quick $*" >> LOG')
            self.assertEqual(rc, 0)
            self.assertIn("quick panel toggle %s\n" % section, log)

    def test_old_panel_without_sections(self):
        rc, log = self.run_it(["sound"], 'echo "quick $*" >> LOG; [ $# -le 2 ]')
        self.assertEqual(rc, 0)
        self.assertIn("quick panel open\n", log)
        self.assertIn("without section sound", log)

    def test_unknown_section_opens_whole_panel(self):
        rc, log = self.run_it(["; rm -rf /"], 'echo "quick $*" >> LOG')
        self.assertEqual(rc, 0)
        self.assertIn("quick panel toggle\n", log)
        self.assertNotIn("rm -rf", log.split("click")[1] if "click" in log else "")

    def test_failure_is_never_silent(self):
        rc, log = self.run_it(["power"], "exit 1")
        self.assertEqual(rc, 1)
        self.assertIn("did not open", log)
        self.assertIn("notify -a Yutu", log)

    def test_slow_start_says_so_and_waits_once_more(self):
        # The first try "times out" (YUTU_BAR_SLOW=0 makes any failure count as slow), the second one opens:
        # a note appears at once, the same section is asked for again, and the whole panel is not used instead.
        script = 'echo "quick $*" >> LOG; [ -e LOG.once ] && exit 0; touch LOG.once; exit 1'
        rc, log = self.run_it(["sound"], script, {"YUTU_BAR_SLOW": "0"})
        self.assertEqual(rc, 0)
        # the click toggles; the retry opens (it follows a try that never reached the panel, so it must not
        # close what the click wanted open)
        self.assertEqual(log.count("quick panel toggle sound"), 1)
        self.assertEqual(log.count("quick panel open sound"), 1)
        self.assertNotIn("quick panel open\n", log)
        self.assertIn("notify -a Yutu -i dialog-information Quick settings is starting", log)

    def test_missing_panel_app_is_not_silent(self):
        rc, log = self.run_it(["wifi"], "", with_quick=False)
        self.assertEqual(rc, 1)
        self.assertIn("yutu-quick is not installed", log)
        self.assertIn("notify -a Yutu", log)


def read_jsonc(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    # Strip // comments outside strings.
    out, in_str, i = [], False, 0
    while i < len(text):
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\":
                out.append(text[i + 1])
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            out.append(ch)
        elif text.startswith("//", i):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return json.loads("".join(out))


class BarConfig(unittest.TestCase):
    def setUp(self):
        self.conf = read_jsonc(os.path.join(SKEL, "waybar", "config.jsonc"))

    def test_everyday_controls_are_on_the_bar(self):
        right = self.conf["modules-right"]
        for m in ("network", "bluetooth", "pulseaudio", "backlight", "battery", "power-profiles-daemon",
                  "custom/notifications", "custom/power", "tray"):
            self.assertIn(m, right)
        self.assertIn("clock", self.conf["modules-center"])

    def test_every_click_command_exists_and_sections_are_known(self):
        known = {"yutu-bar-open": os.path.join(BIN, "yutu-bar-open"), "yutu-dock": os.path.join(BIN, "yutu-dock"),
                 "yutu-quick": os.path.join(REPO, "desktop", "quick-moon", "bin", "yutu-quick"),
                 "moonmirror": os.path.join(REPO, "desktop", "moon-mirror", "bin", "moonmirror")}
        clicks = []
        for name, mod in self.conf.items():
            if isinstance(mod, dict):
                for k, v in mod.items():
                    if k.startswith("on-") and v != "activate":
                        clicks.append((name, v))
        self.assertGreater(len(clicks), 10)
        used_sections = set()
        for name, cmd in clicks:
            first = cmd.split()[0]
            self.assertIn(first, known, "%s runs %r" % (name, cmd))
            self.assertTrue(os.path.isfile(known[first]), known[first])
            m = re.match(r"^yutu-bar-open (\S+)$", cmd)
            if m:
                self.assertIn(m.group(1), SECTIONS)
                used_sections.add(m.group(1))
        self.assertEqual(used_sections, set(SECTIONS), "every quick panel section has a bar icon")

    def test_helpers_are_executable(self):
        for name in ("yutu-bar-open", "yutu-dock"):
            self.assertTrue(os.stat(os.path.join(BIN, name)).st_mode & stat.S_IXUSR, name)


class DockMenuSafety(unittest.TestCase):
    """app.py needs GTK, so this reads its source: the row of buttons must not be rebuilt while a right-click
    menu is still attached to one of them (opening the menu moves the keyboard to the dock, Hyprland then reports
    no window in use, and that would take the menu's button away under it)."""

    def test_refresh_waits_for_the_menu(self):
        with open(os.path.join(LIB, "yutudock", "app.py"), encoding="utf-8") as f:
            src = f.read()
        body = src.split("def refresh(self):", 1)[1].split("def ", 1)[0]
        self.assertIn("if self.menus_attached:", body)
        self.assertIn("self.refresh_pending = True", body)
        self.assertIn("self.menus_attached += 1", src)
        closed = src.split("def on_menu_closed", 1)[1].split("def toggle_grid", 1)[0]
        self.assertIn("pop.unparent()", closed)
        self.assertIn("self.refresh_pending", closed)


class SessionFiles(unittest.TestCase):
    def test_service(self):
        with open(os.path.join(SYSTEM, "etc", "systemd", "user", "yutu-dock.service")) as f:
            unit = f.read()
        self.assertIn("ExecStart=/usr/local/bin/yutu-dock daemon", unit)
        self.assertIn("Type=notify", unit)
        self.assertIn("PartOf=graphical-session.target", unit)

    def test_hyprland_start_order_and_keys(self):
        with open(os.path.join(SKEL, "hypr", "hyprland.lua"), encoding="utf-8") as f:
            lua = f.read()
        start = lua[lua.index('hl.on("hyprland.start"'):lua.index("ENVIRONMENT VARIABLES")]
        execs = re.findall(r'^\s*run\((.*)\)\s*$', start, re.M)
        self.assertGreaterEqual(len(execs), 5)
        self.assertIn("dbus-update-activation-environment --systemd", start)
        for e in execs:
            if "gsettings" in e or "script -qec 'zsh -i'" in e:   # neither opens a window or talks to the session
                continue
            self.assertTrue(e.startswith("import .."), "every start command imports the display first: " + e)
        self.assertIn("yutu-dock.service", start)
        self.assertIn('local menu     = "yutu-dock grid"', lua)
        self.assertIn('hl.bind(mainMod .. " + Q",      hl.dsp.window.close()', lua)
        self.assertIn('hl.bind(mainMod .. " + D",      spawn(menu), { description = "App launcher" })', lua)
        self.assertIn('hl.bind("ALT + F4"', lua)
        self.assertIn('namespace = "^yutu-dock$"', lua)
        self.assertNotIn("yutu-(dock|grid)", lua)  # the grid is solid, no glass blur

    def test_packages(self):
        with open(os.path.join(FULL_MOON, "packages.txt")) as f:
            pkgs = {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}
        for p in ("gtk4", "gtk4-layer-shell", "python-gobject", "gtk3", "dbus", "libnotify", "util-linux"):
            self.assertIn(p, pkgs, p)


if __name__ == "__main__":
    unittest.main()
