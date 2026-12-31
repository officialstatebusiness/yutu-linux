"""The commands of `yutu-terrace` and the menu's own process, without the toolkit: every decision of app.py, and App
itself with stand-ins for the window, the stage and the compositor. The sheets' own logic, the tile file, the live
file, the dock's app list and the focus model are the real ones, in a temporary home folder. What a screen shows is
checked in the VM (vm/checks), not here.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_cli.py"
"""

import ast
import configparser
import json
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import test_proto  # noqa: E402  (its folders on sys.path, its main loop stand-in and its temporary home)

from moonmirror import home  # noqa: E402
from moonterrace import app as APP  # noqa: E402
from moonterrace import awake as AWAKE  # noqa: E402
from moonterrace import launch as LA  # noqa: E402
from moonterrace import layout  # noqa: E402
from moonterrace import links as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import proto as P  # noqa: E402
from moonterrace import sheets as S  # noqa: E402
from moonterrace import stage as ST  # noqa: E402
from moonterrace import stores as STORES  # noqa: E402
from moonterrace import theme as TH  # noqa: E402
from yutudock import apps as dock_apps  # noqa: E402
from yutudock import hypr  # noqa: E402
from yutupad import keys as K  # noqa: E402

PACKAGE = os.path.join(HERE, "..")
BIN = os.path.join(PACKAGE, "bin", "yutu-terrace")
EDITOR, READER = "org.example.Editor", "org.example.Reader"
ENTRY = "[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n"


# ================================================================ the command line

class FakeIO(object):
    def __init__(self, replies=(), up=True, starts=True):
        self.replies = list(replies)
        self.up, self.starts = up, starts
        self.calls, self.lines, self.notices = [], [], []
        self.link_code = 0
        self.handed, self.hands = None, []

    def hand_over(self, word):
        self.hands.append(word)
        return self.handed

    def running(self):
        return self.up

    def ask(self, line, timeout_s):
        self.calls.append(("ask", line, timeout_s))
        reply = self.replies.pop(0) if self.replies else None
        if reply == "gone":
            self.up = False
            return None
        return reply

    def start_menu(self):
        self.calls.append(("start",))
        self.up = self.starts
        return self.starts

    def daemon(self):
        self.calls.append(("daemon",))
        return 0

    def run_tile(self, target):
        self.calls.append(("tile", target))
        return 0

    def run_spec(self, text):
        self.calls.append(("spec", text))
        return 0

    def link_tile(self, text):
        self.calls.append(("link", text))
        return self.link_code

    def notice(self, text):
        self.notices.append(text)

    def out(self, text):
        self.lines.append(text)

    def err(self, text):
        self.lines.append(text)


class TestCommands(unittest.TestCase):
    def go(self, io, *argv):
        with mock.patch.object(sys, "stderr"):
            return P.main(list(argv), {}, io)

    def test_asks_a_running_menu(self):
        for word in ("show", "toggle", "search", "link"):
            io = FakeIO(["ok"])
            self.assertEqual(self.go(io, word), 0)
            self.assertEqual(io.calls, [("ask", word, P.ANSWER_S if word == "search" else P.SHOW_S)])
            self.assertEqual(self.go(FakeIO(["no"]), word), 1)

    def test_starts_the_menu_first(self):
        io = FakeIO(["ok"], up=False)
        self.assertEqual(self.go(io, "toggle"), 0)
        self.assertEqual(io.calls, [("start",), ("ask", "toggle", P.SHOW_S)])
        self.assertEqual(self.go(FakeIO(up=False, starts=False), "show"), 1)

    def test_a_key_that_could_not_open_the_menu_tells_the_person(self):
        """A key and a button have no terminal: a menu that cannot start, does not answer or cannot show itself says so
        in a notice. A plain "no" is an answer, and the dock opens its own grid after a search."""
        for word in ("show", "toggle", "link", "search"):
            told = [] if word == "search" else [M.TEXT_MENU_NOTICE]
            for io in (FakeIO(up=False, starts=False), FakeIO([None]), FakeIO([M.REPLY_FAILED])):
                self.assertEqual((self.go(io, word), io.notices), (1, told), word)
            io = FakeIO(["no"])
            self.assertEqual((self.go(io, word), io.notices), (1, []))
            io = FakeIO(["ok"])
            self.assertEqual((self.go(io, word), io.notices), (0, []))

    def test_the_notice(self):
        with mock.patch("subprocess.run") as run:
            P.notice(M.TEXT_MENU_NOTICE)
        argv = run.call_args[0][0]
        self.assertEqual((argv[0], argv[argv.index("-a") + 1], argv[-1]),
                         ("notify-send", "Game menu", "The game menu could not start."))
        for error in (FileNotFoundError(2, "x"), subprocess.TimeoutExpired("x", 1)):
            with mock.patch("subprocess.run", side_effect=error):
                P.notice("x")                                # nothing to show it with: no error either

    def test_an_old_failure_does_not_refuse_the_start(self):
        """systemd's count of starts covers 90 s. As in Moon Mirror's switch, crashes older than 60 s do not matter."""
        for age, want in ((61, ["show", "reset-failed", "start"]), (30, ["show", "start"])):
            shown = "ActiveState=failed\nStateChangeTimestampMonotonic=%d\n" % ((1000 - age) * 1000000)
            done = types.SimpleNamespace(returncode=0, stdout=shown.encode())
            with mock.patch("subprocess.run", return_value=done) as run, \
                    mock.patch.object(home.shutil, "which", return_value="/usr/bin/systemctl"), \
                    mock.patch.object(home.time, "monotonic", return_value=1000.0):
                self.assertTrue(P.CommandIO({}).start_menu())
            self.assertEqual([c[0][0][2] for c in run.call_args_list], want, age)
            self.assertTrue(all(c[0][0][-1] == M.SERVICE for c in run.call_args_list))
        with mock.patch.dict(sys.modules, {"moonmirror": None}), mock.patch("subprocess.run", return_value=done) as run:
            self.assertTrue(P.CommandIO({}).start_menu())            # without Moon Mirror it starts all the same
        self.assertEqual(run.call_count, 1)

    def test_a_toggle_is_never_sent_twice_to_the_same_menu(self):
        io = FakeIO([None, "ok"])
        self.assertEqual(self.go(io, "toggle"), 1)
        self.assertEqual(len(io.calls), 1)
        io = FakeIO(["gone", "ok"])                 # it was just ending: a new one is started
        self.assertEqual(self.go(io, "toggle"), 0)

    def test_hide_and_leave(self):
        for word, reply in (("hide", "ok"), ("leave", "done")):
            io = FakeIO(up=False)
            self.assertEqual(self.go(io, word), 0)
            self.assertEqual(io.calls, [])
            self.assertEqual(self.go(FakeIO([reply]), word), 0)
            self.assertEqual(self.go(FakeIO(["no"]), word), 1)
            self.assertEqual(self.go(FakeIO([None]), word), 1)
            self.assertEqual(self.go(FakeIO(["gone"]), word), 0)

    def test_stats(self):
        io = FakeIO(['{"state": "hidden"}'])
        self.assertEqual((self.go(io, "stats"), io.lines), (0, ['{"state": "hidden"}']))
        self.assertEqual(self.go(FakeIO(), "stats"), 1)

    def test_run(self):
        for target, how in (("t0123abcd", "tile"), ("@desktop", "tile"), ("app:" + EDITOR, "spec")):
            io = FakeIO()
            self.assertEqual(self.go(io, "run", target), 0)
            self.assertEqual(io.calls, [(how, target)])

    def test_link_tells_the_running_menu(self):
        io = FakeIO()
        self.assertEqual(self.go(io, "link", "app:" + EDITOR), 0)
        self.assertEqual(io.calls, [("link", "app:" + EDITOR), ("ask", "reload", P.RELOAD_S)])
        for code in (1, 2):
            io = FakeIO()
            io.link_code = code
            self.assertEqual(self.go(io, "link", "x"), code)
            self.assertEqual(len(io.calls), 1)

    def test_wrong_words(self):
        for argv in ((), ("open",), ("show", "now"), ("run",), ("link", "a", "b"), ("stats", "x"), ("ping",)):
            self.assertEqual(self.go(FakeIO(), *argv), 2, argv)

    def test_help_and_daemon(self):
        io = FakeIO()
        self.assertEqual(self.go(io, "--help"), 0)
        for word in M.COMMANDS:
            self.assertIn("yutu-terrace " + word, io.lines[0])
        self.assertEqual(self.go(io, "daemon"), 0)
        self.assertEqual(io.calls, [("daemon",)])


class TestRedTrial(unittest.TestCase):
    """The red menu trial (28 Dec 2026): its switch hands show, toggle and search over; off, nothing changes."""

    def test_handed_over_when_the_red_menu_took_it(self):
        for word in ("show", "toggle", "search"):
            io = FakeIO(up=True)
            io.handed = 0
            self.assertEqual(P.main([word], io=io), 0)
            self.assertEqual(io.hands, [word])
            self.assertEqual(io.calls, [], "the built-in menu is not asked as well")

    def test_the_built_in_menu_answers_when_the_red_one_could_not(self):
        for handed in (None, 1, 3):
            io = FakeIO(replies=["ok"], up=True)
            io.handed = handed
            self.assertEqual(P.main(["toggle"], io=io), 0)
            self.assertEqual(io.calls, [("ask", "toggle", P.SHOW_S)])

    def test_other_commands_are_never_handed_over(self):
        for argv in (["hide"], ["leave"], ["link"], ["stats"], ["daemon"]):
            io = FakeIO(replies=["ok", "{}"], up=True)
            io.handed = 0
            P.main(argv, io=io)
            self.assertEqual(io.hands, [], argv)


class TestLauncher(test_proto.Runtime):
    def run_bin(self, *argv):
        return subprocess.run([sys.executable, "-I", BIN] + list(argv), env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30)

    def test_file(self):
        self.assertTrue(os.stat(BIN).st_mode & stat.S_IXUSR)
        with open(BIN) as f:
            self.assertEqual(f.readline(), "#!/usr/bin/python3 -I\n")

    def test_commands_without_a_menu(self):
        self.assertEqual(self.run_bin("stats").returncode, 1)
        self.assertEqual(self.run_bin("leave").returncode, 0)
        self.assertEqual(self.run_bin("nonsense").returncode, 2)

    def test_link_writes_the_tile_file(self):
        self.assertEqual(self.run_bin("link", "app:" + EDITOR).returncode, 0)
        self.assertIsNotNone(L.find(L.load(self.env)[0], M.LinkSpec(M.KIND_APP, ref=EDITOR)))

    def test_plain_commands_load_no_toolkit(self):
        code = ("import sys, runpy\nsys.argv = [%r] + sys.argv[1:]\n"
                "try:\n    runpy.run_path(%r, run_name='__main__')\nexcept SystemExit:\n    pass\n"
                "print(sorted(m for m in sys.modules if m.split('.')[0] == 'gi' or m.endswith(('.app', '.stage', "
                "'.sheets', '.status', '.reader'))))" % (BIN, BIN))
        for argv in (("stats",), ("link", "app:" + EDITOR), ("run", "app:" + READER), ("leave",)):
            out = subprocess.run([sys.executable, "-I", "-c", code] + list(argv), env=self.env, timeout=30,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode()
            self.assertEqual(out.strip().splitlines()[-1], "[]", argv)

    def test_app_imports_no_toolkit_at_the_top(self):
        for name in ("app.py", "proto.py"):
            with open(os.path.join(PACKAGE, "lib", "moonterrace", name)) as f:
                tree = ast.parse(f.read())
            for node in tree.body:
                names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                         [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                self.assertFalse([n for n in names if n.split(".")[0] == "gi"], name)


class TestUnits(unittest.TestCase):
    def read(self, name):
        parser = configparser.RawConfigParser(strict=True)
        parser.optionxform = str
        with open(os.path.join(PACKAGE, "systemd", name)) as f:
            parser.read_file(f)
        return parser

    def test_service(self):
        u = self.read("yutu-terrace.service")
        unit, service = dict(u["Unit"]), dict(u["Service"])
        for key, value in (("PartOf", "graphical-session.target"), ("ConditionEnvironment", "WAYLAND_DISPLAY"),
                           ("StartLimitIntervalSec", "90"), ("StartLimitBurst", "3"),
                           ("OnFailure", "yutu-terrace-fallback.service")):
            self.assertEqual(unit[key], value)
        for key, value in (("Type", "notify"), ("NotifyAccess", "main"),
                           ("ExecStart", "/usr/local/bin/yutu-terrace daemon"), ("Restart", "on-failure"),
                           ("RestartSec", "2"), ("RestartMode", "direct"), ("TimeoutStartSec", "180"), ("TimeoutStopSec", "5"),
                           ("Environment", "GSK_RENDERER=gl"), ("MemoryHigh", "300M"), ("MemoryMax", "400M")):
            self.assertEqual(service[key], value)
        for key in ("After", "Wants", "Requires"):
            self.assertNotIn(key, unit)
        self.assertFalse(u.has_section("Install"))

    def crashes_until_the_desktop(self, life, first):
        """How many crashes systemd's start limit lets happen when the first copy lives `first` seconds and every later
        one `life`; None = it never gives up. A window begins at the first start that is counted, and the limit counts
        starts, not crashes."""
        u = self.read("yutu-terrace.service")
        interval, burst = float(u["Unit"]["StartLimitIntervalSec"]), int(u["Unit"]["StartLimitBurst"])
        pause = float(u["Service"]["RestartSec"])
        now = began = 0.0
        starts = 1
        for crash in range(1, 200):
            now += (first if crash == 1 else life) + pause
            if now > began + interval:
                began, starts = now, 1
            elif starts < burst:
                starts += 1
            else:
                return crash
        return None

    def test_three_crashes_within_a_minute_end_in_the_desktop(self):
        for tenths in range(1, 281):                         # up to 28 s: crash, 2 + 28, crash, 2 + 28, crash = 60 s
            life = tenths / 10.0
            self.assertEqual(self.crashes_until_the_desktop(life, life), 3, life)
            self.assertEqual(self.crashes_until_the_desktop(life, 3600.0), 4, life)
        self.assertIsNone(self.crashes_until_the_desktop(120.0, 120.0))       # a crash now and then is no reason

    def test_fallback(self):
        u = self.read("yutu-terrace-fallback.service")
        self.assertEqual(u["Service"]["Type"], "oneshot")
        self.assertEqual(u["Service"]["ExecStart"], "/usr/local/bin/moonmirror home desktop --live")
        self.assertFalse(u.has_section("Install"))


# ================================================================ decisions

class TestKeys(unittest.TestCase):
    def test_arrows_and_pages_mean_the_same_everywhere(self):
        for name, action in (("Left", K.ACT_LEFT), ("Right", K.ACT_RIGHT), ("Up", K.ACT_UP), ("Down", K.ACT_DOWN),
                             ("Page_Up", K.ACT_PAGE_BACK), ("Page_Down", K.ACT_PAGE_ON), ("Return", K.ACT_OPEN),
                             ("KP_Enter", K.ACT_OPEN)):
            for context in ("home", "sheet", "search", "move"):
                self.assertEqual(APP.action_for_key(name, False, False, context), action)

    def test_escape(self):
        self.assertEqual(APP.action_for_key("Escape", False, False, "home"), K.ACT_MENU)
        for context in ("sheet", "search", "move"):
            self.assertEqual(APP.action_for_key("Escape", False, False, context), K.ACT_BACK)

    def test_space_is_text_in_search(self):
        self.assertEqual(APP.action_for_key("space", False, False, "home"), K.ACT_OPTIONS)
        for context in ("sheet", "search", "move"):
            self.assertIsNone(APP.action_for_key("space", False, False, context))

    def test_home_and_end(self):
        self.assertEqual(APP.action_for_key("Home", False, False, "home"), APP.ACT_FIRST)
        self.assertEqual(APP.action_for_key("End", False, False, "home"), APP.ACT_LAST)
        self.assertIsNone(APP.action_for_key("End", False, False, "search"))

    def test_nothing_with_ctrl_or_alt(self):
        self.assertIsNone(APP.action_for_key("Left", True, False, "home"))
        self.assertIsNone(APP.action_for_key("Return", False, True, "home"))
        self.assertIsNone(APP.action_for_key("a", False, False, "home"))
        self.assertIsNone(APP.action_for_key(None, False, False, "home"))

    def test_typed_text(self):
        self.assertEqual(APP.typed_text(ord("a"), False, False), "a")
        self.assertEqual(APP.typed_text(0xE9, False, False), "\u00e9")
        for code in (0, 8, 13, 27, 127, 0xD800, 0x110000, None):
            self.assertEqual(APP.typed_text(code, False, False), "", code)
        self.assertEqual(APP.typed_text(ord("a"), True, False), "")


class TestLifeDecisions(unittest.TestCase):
    def test_live_after(self):
        for event, mode, state, want in (
                ("start", None, "off", ("starting", False)), ("map", "menu", "starting", ("starting", False)),
                ("map", "menu", "hidden", ("shown", False)), ("drawn", "menu", "starting", ("shown", True)),
                ("drawn", "desktop", "shown", ("shown", False)), ("drawn", None, "shown", ("shown", False)),
                ("hide", "menu", "shown", ("hidden", False)), ("stop", "menu", "shown", ("off", False))):
            self.assertEqual(APP.live_after(event, mode, state), want, (event, mode, state))
            self.assertIn(want[0], home.MENU_STATES)
        with self.assertRaises(ValueError):
            APP.live_after("nap", None, "off")

    def test_may_hide(self):
        self.assertTrue(APP.may_hide("desktop", 0))
        self.assertTrue(APP.may_hide(None, None))
        self.assertTrue(APP.may_hide("menu", 2))
        self.assertFalse(APP.may_hide("menu", 0))
        self.assertFalse(APP.may_hide("menu", None))

    def test_window_events(self):
        def go(line, shown, windows, mode="menu", waiting=False):
            return APP.on_window_event(line, APP.WindowState(mode, shown, windows, waiting))
        self.assertEqual(go("openwindow>>1,1,c,t", True, 1), "hide")
        self.assertIsNone(go("openwindow>>1,1,c,t", True, 1, waiting=True))
        self.assertIsNone(go("closewindow>>1", True, 1))
        self.assertEqual(go("closewindow>>1", False, 0), "show")
        self.assertIsNone(go("closewindow>>1", False, 1))
        self.assertEqual(go("workspace>>3", False, 0), "show")
        self.assertEqual(go("workspace>>3", True, 2), "hide")
        self.assertIsNone(go("closewindow>>1", False, None))
        self.assertIsNone(go("focusedmon>>A,1", False, 0))
        for shown in (True, False):
            for mode in ("desktop", None):
                self.assertIsNone(go("closewindow>>1", shown, 0, mode))
                self.assertIsNone(go("openwindow>>1,1,c,t", shown, 1, mode))

    def test_idle_plan(self):
        self.assertEqual(APP.idle_plan("desktop", 0, False), "exit")
        self.assertEqual(APP.idle_plan("desktop", 1, False), "free")
        self.assertEqual(APP.idle_plan("menu", 0, False), "free")
        self.assertEqual(APP.idle_plan("desktop", 0, True), "keep")

    def test_layers_and_input(self):
        self.assertEqual(APP.layer_change("openlayer>>yutu-grid"), (True, "yutu-grid"))
        self.assertEqual(APP.layer_change("closelayer>>x"), (False, "x"))
        self.assertIsNone(APP.layer_change("openwindow>>x"))
        self.assertEqual(APP.input_plan(False, False, set()), (True, True))       # not active yet
        self.assertEqual(APP.input_plan(False, True, {"yutu-quick-panel"}), (False, False))
        self.assertEqual(APP.input_plan(False, True, set()), (True, False))       # the lock screen
        self.assertEqual(APP.input_plan(False, True, None), (False, False))       # no events: any loss counts
        self.assertEqual(APP.input_plan(True, True, None), (True, True))
        self.assertEqual(APP.input_plan(False, False, set(), locked=True), (True, False))      # locked before that

    def test_the_layer_names_are_the_real_ones(self):
        with open(os.path.join(PACKAGE, "..", "quick-moon", "lib", "quickmoon", "app.py")) as f:
            self.assertIn('"%s"' % APP.QUICK_LAYER, f.read())


class TestTileDecisions(unittest.TestCase):
    def setUp(self):
        self.app = M.Tile("t00000001", M.KIND_APP, ref=EDITOR)
        self.apps = {EDITOR: types.SimpleNamespace(name="Editor", icon="editor", folded_into="")}
        self.plan = M.LaunchPlan("t00000001", "Editor", ("x",))

    def test_open_plan(self):
        self.assertEqual(APP.open_plan(self.app, self.plan, []), "start")
        self.assertEqual(APP.open_plan(self.app, self.plan, ["0x1"]), "focus")
        self.assertEqual(APP.open_plan(self.app, self.plan._replace(argv=(), problem="x"), ["0x1"]), "relink")
        self.assertEqual(APP.open_plan(self.app, None, []), "relink")
        folder = M.Tile("t2", M.KIND_PLACE, ref="/x")
        self.assertEqual(APP.open_plan(folder, self.plan, ["0x1"]), "start")
        action = M.Tile("t3", M.KIND_ACTION, ref=M.ACTION_APPEARANCE)
        self.assertEqual(APP.open_plan(action, self.plan, ["0x1"]), "focus")

    def test_watch(self):
        self.assertTrue(APP.wants_watch(self.app))
        self.assertTrue(APP.wants_watch(M.Tile("t", M.KIND_ACTION, ref=M.ACTION_STORES)))
        self.assertFalse(APP.wants_watch(M.Tile("t", M.KIND_ACTION, ref=M.ACTION_DESKTOP)))

    def test_rows_and_the_game_stores_tile(self):
        doc = L.empty_doc()
        self.assertEqual(APP.rows_of(doc, {}, False), ((), ()))
        self.assertEqual(APP.rows_of(doc, {}, True), ((APP.NO_GAMES_TILE,), ()))
        self.assertEqual(APP.rows_of(doc, {"k": 1}, True), ((), ()))
        doc, tile_id = L.add(doc, M.LinkSpec(M.KIND_APP, ref=EDITOR), 1)
        rows = APP.rows_of(doc, {}, True)
        self.assertEqual(APP.place_of(rows, tile_id), (1, 0))
        self.assertIsNone(APP.place_of(rows, "t9"))

    def test_game_stores_is_on_the_screen_once(self):
        doc = L.empty_doc()
        doc, one = L.add(doc, M.LinkSpec(M.KIND_APP, ref=EDITOR), 1)
        for spec in (M.LinkSpec(M.KIND_APP, ref="org.yutu.GameStores"), M.LinkSpec(M.KIND_ACTION, ref=M.ACTION_STORES)):
            both, stores = L.add(doc, spec, 1)
            both, two = L.add(both, M.LinkSpec(M.KIND_APP, ref=READER), 1)
            play, apps = APP.rows_of(both, {}, True)
            self.assertEqual((play, [t.id for t in apps]), ((APP.NO_GAMES_TILE,), [one, two]))
            self.assertEqual([t.id for t in APP.rows_of(both, {"k": 1}, True)[1]], [one, stores, two])
            for tile, index, want in ((one, 1, [stores, two, one]), (two, 0, [two, one, stores]),
                                      (one, 0, [stores, one, two]), (two, 1, [one, stores, two])):
                moved = L.move(both, tile, APP.stored_place(both, tile, apps, index))
                self.assertEqual(set(moved.rows[1].tiles), set(want))
                self.assertEqual([t.id for t in APP.rows_of(moved, {}, True)[1]], [t for t in want if t != stores])

    def test_carried(self):
        self.assertEqual(APP.carried("abcd", 0, 2), tuple("bcad"))
        self.assertEqual(APP.carried("abcd", 3, 0), tuple("dabc"))
        for start in range(4):
            for now in range(4):
                moved = APP.carried("abcd", start, now)
                self.assertEqual(APP.carried(moved, now, start), tuple("abcd"))

    def test_view(self):
        view = APP.view_of(self.app, {}, self.apps, APP.Facts(running={EDITOR: ["0x1"]}), 0)
        self.assertEqual((view["title"], view["running"], view["broken"], view["app_icon"]),
                         ("Editor", True, False, "editor"))
        self.assertEqual(set(view), set(ST.TileView._fields))
        broken = APP.view_of(self.app, {}, self.apps, APP.Facts({"t00000001": M.TEXT_GONE}), 0)
        self.assertEqual((broken["info"], broken["broken"]), (M.TEXT_GONE, True))
        for has_store, words in ((True, M.TEXT_NO_GAMES), (False, M.TEXT_NO_STORES)):
            stores = APP.view_of(APP.NO_GAMES_TILE, {}, {}, APP.Facts(has_store=has_store), 0)
            self.assertEqual((stores["title"], stores["info"]), (M.TEXT_GAME_STORES, words))

    def test_the_line_says_running_or_new_first(self):
        facts = APP.Facts(running={EDITOR: ["0x1"]})
        new = self.app._replace(new=True)
        self.assertEqual(APP.view_of(new, {}, self.apps, facts, 0)["info"], "Running \u00b7 App")
        self.assertEqual(APP.view_of(new, {}, self.apps, APP.Facts(), 0)["info"], "New \u00b7 App")
        self.assertEqual(APP.view_of(self.app, {}, self.apps, APP.Facts(), 0)["info"], "App")

    def test_not_played_yet_only_where_the_store_says_so(self):
        tile = M.Tile("t", M.KIND_GAME, M.SOURCE_CLIENT, "", "7")
        game = M.Game(key="client:7", source=M.SOURCE_CLIENT, runner="", ref="7", title="Copper Orchard")
        for never, words in ((False, "Game"), (True, M.TEXT_NOT_PLAYED)):
            games = {game.key: game._replace(never=never)}
            self.assertEqual(APP.view_of(tile, games, {}, APP.Facts(), 0)["info"], words)

    def test_two_games_with_one_title_say_where_they_are_from(self):
        one = M.Game("client:7", M.SOURCE_CLIENT, "", "7", "Copper Orchard")
        two = M.Game("launcher/a:cop", M.SOURCE_LAUNCHER, "a", "cop", "Copper orchard", last_played=1000)
        games = {g.key: g for g in (one, two)}
        tiles = [M.Tile("t", M.KIND_GAME, g.source, g.runner, g.ref) for g in (one, two)]

        def info(tile, twins):
            return APP.view_of(tile, games, {}, APP.Facts(twins=twins), 1000)["info"]
        twins = M.same_titles(games)
        self.assertEqual([info(t, twins) for t in tiles],
                         ["Game, from the game store app", "Last played today \u00b7 Game, from the game launcher"])
        self.assertEqual([info(t, frozenset()) for t in tiles], ["Game", "Last played today"])
        self.assertEqual(info(tiles[0]._replace(title="The old one"), twins), "Game")    # told apart by its name

    def test_game_mode_says_whether_it_is_on(self):
        tile = M.Tile("t", M.KIND_ACTION, ref=M.ACTION_GAME_MODE)
        for on, words in ((True, M.TEXT_GAME_MODE_ON), (False, M.TEXT_GAME_MODE_OFF)):
            view = APP.view_of(tile, {}, {}, APP.Facts(game_mode=on), 0)
            self.assertEqual((view["info"], view["running"]), (words, on))

    def test_why_a_tile_cannot_open(self):
        store = M.Tile("t", M.KIND_GAME, M.SOURCE_CLIENT, "", "7")
        menu = M.Tile("t", M.KIND_GAME, M.SOURCE_MENU, "", "org.x.Kiln")
        talk = M.Tile("t", M.KIND_ACTION, ref=M.ACTION_TALK)
        for tile, problem, words in (
                (store, LA.REASON_GONE, "Not found now. Is its drive plugged in?"),
                (menu, LA.REASON_GONE, "No longer on this computer"), (self.app, "", "No longer on this computer"),
                (menu, LA.REASON_SHELL, LA.REASON_SHELL), (talk, LA.REASON_TALK, LA.REASON_TALK),
                (M.Tile("t", "odd", raw={"kind": "odd"}), LA.REASON_BROKEN, M.TEXT_NOT_READ)):
            self.assertEqual(APP.problem_words(tile, problem), words)

    def test_an_app_that_is_gone_is_broken(self):
        with mock.patch.object(LA, "plan", return_value=self.plan):
            self.assertEqual(APP.check_tile(self.app, {}, self.apps).problem, "")
            self.assertEqual(APP.check_tile(self.app, {}, {}).problem, LA.REASON_GONE)
            action = M.Tile("t", M.KIND_ACTION, ref=M.ACTION_AI)
            self.assertEqual(APP.check_tile(action, {}, {}, which=lambda _p: None).argv, ())
            self.assertEqual(APP.check_tile(action, {}, {}, which=lambda _p: "/x").argv, ("x",))

    def test_running_windows(self):
        apps = self.apps
        clients = [{"address": "0x2", "class": EDITOR, "title": "b", "focusHistoryID": 3},
                   {"address": "0x1", "class": EDITOR, "title": "a", "focusHistoryID": 1}, {"class": "z"}, None]
        fake = types.SimpleNamespace(class_index=lambda a: {}, app_for_window=lambda c, _t, _i, _a: c)
        self.assertEqual(APP.running_windows(clients, apps, fake), {EDITOR: ["0x1", "0x2"]})
        self.assertEqual(APP.running_windows(None, apps, fake), {})

    def test_windows_of_store_games(self):
        game = M.Game(key="client:7", source=M.SOURCE_CLIENT, runner="", ref="7", title="Copper Orchard")
        games, cls = {game.key: game}, STORES.CLIENT_WINDOW % "7"
        self.assertEqual(APP.window_id_of(M.Tile("t", M.KIND_GAME, M.SOURCE_CLIENT, "", "7"), {}), game.key)
        self.assertIsNone(APP.window_id_of(M.Tile("t", M.KIND_PLACE, ref="/x"), {}))
        clients = [{"address": "0x1", "class": cls.upper(), "focusHistoryID": 0},
                   {"address": "0x2", "class": "orchard.x86_64", "focusHistoryID": 1}]
        self.assertEqual(APP.running_windows(clients, self.apps, dock_like(), games, {"0x2": game.key}),
                         {game.key: ["0x1", "0x2"]})

    def test_which_new_window_can_be_the_game(self):
        game = M.Game(key="client:7", source=M.SOURCE_CLIENT, runner="", ref="7", title="Copper Orchard")
        other = game._replace(key="client:8", ref="8")
        games = {game.key: game, other.key: other}
        shortcut = types.SimpleNamespace(exec="x " + STORES.CLIENT_LINK % "7", folded_into="")
        apps = dict(self.apps, **{"Copper": shortcut, STORES.CLIENT_PROGRAM: shortcut})

        def can(cls):
            return APP.may_be_game(game.key, cls, "T", games, apps, dock_like(apps))
        for cls in (STORES.CLIENT_WINDOW % "7", "orchard.x86_64", "Copper"):
            self.assertTrue(can(cls), cls)
        for cls in ("", STORES.CLIENT_WINDOW % "8", STORES.CLIENT_PROGRAM, STORES.CLIENT_SANDBOX_ID,
                    STORES.LAUNCHER_PROGRAM, EDITOR):
            self.assertFalse(can(cls), cls)

    def test_opened_window(self):
        self.assertEqual(APP.opened_window("openwindow>>ab12,1,Some.App,A, title\n"),
                         ("0xab12", "Some.App", "A, title"))
        for bad in ("closewindow>>ab12", "openwindow>>", "openwindow>>ab,1", "x"):
            self.assertIsNone(APP.opened_window(bad), bad)


def dock_like(apps=()):
    """The dock's window lookup, by exact name only."""
    return types.SimpleNamespace(class_index=lambda _a: {},
                                 app_for_window=lambda c, _t, _i, _a: c if c in apps else None)


class TestScreen(unittest.TestCase):
    def test_monitor(self):
        text = json.dumps([{"width": 2560, "height": 1600, "scale": 1.6, "focused": False},
                           {"width": 1080, "height": 1920, "scale": 1.0, "transform": 1, "focused": True}])
        self.assertEqual(APP.monitor_size(text), (1920, 1080, 1.0))
        self.assertEqual(APP.monitor_size('[{"width": 2560, "height": 1600, "scale": 1.6}]'), (1600, 1000, 1.6))
        for bad in ("", None, "{}", "[]", "[{}]", "[3]", "no", '[{"width": 10, "height": 10}]'):
            self.assertIsNone(APP.monitor_size(bad), bad)
            self.assertEqual(APP.monitor_name(bad), "")
        self.assertEqual(APP.monitor_name('[{"name": "A-1"}, {"name": "B-2", "focused": true}]'), "B-2")

    def test_windows(self):
        self.assertEqual(APP.windows_in('{"id": 1, "windows": 2}'), 2)
        for bad in ("", None, "[]", "{}", '{"windows": true}', '{"windows": -1}', "unknown request"):
            self.assertIsNone(APP.windows_in(bad), bad)

    def test_3d(self):
        self.assertTrue(APP.has_3d("GskNglRenderer", ["card0", "renderD128"]))
        self.assertFalse(APP.has_3d("GskCairoRenderer", ["renderD128"]))
        self.assertFalse(APP.has_3d("GskNglRenderer", ["card0"]))

    def test_drawing_with_the_processor_is_not_3d(self):
        """A virtual machine without 3D has a card in /dev/dri and the GL renderer all the same."""
        for driver in ("llvmpipe (LLVM 23.1.7, 256 bits)", "softpipe", "SWRast"):
            self.assertFalse(APP.has_3d("GskGLRenderer", ["renderD128"], driver), driver)
        for driver in ("virgl", "", None):
            self.assertTrue(APP.has_3d("GskGLRenderer", ["renderD128"], driver), driver)

    def test_the_driver_is_only_a_name(self):
        gone = []
        gdk = types.SimpleNamespace(GLContext=types.SimpleNamespace(clear_current=lambda: gone.append(1)))
        context = mock.MagicMock()
        win = types.SimpleNamespace(get_surface=lambda: types.SimpleNamespace(create_gl_context=lambda: context))
        ask = mock.MagicMock(return_value=b"llvmpipe (LLVM 1)")
        with mock.patch("ctypes.CDLL", lambda _name: types.SimpleNamespace(glGetString=ask)):
            self.assertEqual((APP.gl_driver(win, gdk), gone), ("llvmpipe (LLVM 1)", [1]))
        with mock.patch("ctypes.CDLL", side_effect=OSError):
            self.assertEqual((APP.gl_driver(win, gdk), gone), ("", [1, 1]))
        self.assertEqual(APP.gl_driver(types.SimpleNamespace(get_surface=lambda: None), gdk), "")

    def test_minute(self):
        self.assertEqual(APP.ms_to_minute(120.0), 60020)
        self.assertEqual(APP.ms_to_minute(179.5), 520)

    def test_merge(self):
        got = APP.merge_stats("shown", 9, [{"timers": 1, "frames_total": 5}, {"timers": 2, "frames_total": 3}, None])
        self.assertEqual((got["timers"], got["frames_total"], got["rss_kb"], got["watches"]), (3, 5, 9, 0))
        self.assertEqual(set(got), set(M.STATS_KEYS))

    def test_portals(self):
        for before in ({}, {"GDK_DEBUG": "frames"}, {"GDK_DEBUG": "no-portals"}):
            env = dict(before)
            old = APP.portals_off(env)
            self.assertIn("no-portals", env["GDK_DEBUG"].split(","))
            APP.portals_back(env, old)
            self.assertEqual(env, before)


# ================================================================ App with stand-ins

class Window(object):
    def __init__(self):
        self.mapped, self.active, self.classes, self.signals = False, False, set(), {}
        self.surface, self.clock = Signals(), Signals()

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: None

    def connect(self, name, fn):
        self.signals[name] = fn

    def add_css_class(self, name):
        self.classes.add(name)

    def remove_css_class(self, name):
        self.classes.discard(name)

    def present(self):
        self.mapped = True

    def set_visible(self, on):
        self.mapped = on

    def get_mapped(self):
        return self.mapped

    def is_active(self):
        return self.active

    def get_surface(self):
        return self.surface

    def get_frame_clock(self):
        return self.clock


class Signals(object):
    def __init__(self):
        self.handlers, self.last = {}, 0

    def connect(self, name, fn):
        self.last += 1
        self.handlers[self.last] = (name, fn)
        return self.last

    def disconnect(self, handler):
        del self.handlers[handler]

    def emit(self, *args):
        for _name, fn in list(self.handlers.values()):
            fn(self, *args)


class Layer(object):
    """The layer-shell calls the menu makes."""
    Layer = types.SimpleNamespace(OVERLAY="overlay")
    Edge = types.SimpleNamespace(TOP=0, BOTTOM=1, LEFT=2, RIGHT=3)
    KeyboardMode = types.SimpleNamespace(EXCLUSIVE="exclusive", ON_DEMAND="on-demand", NONE="none")

    def __init__(self):
        self.set, self.edges = {}, set()

    def init_for_window(self, _win):
        pass

    def set_anchor(self, _win, edge, on):
        (self.edges.add if on else self.edges.discard)(edge)

    def __getattr__(self, name):
        if not name.startswith("set_"):
            raise AttributeError(name)
        return lambda _win, value: self.set.__setitem__(name[4:], value)


class Recorder(object):
    """A part that only notes its calls."""

    def __init__(self, *args):
        self.args, self.calls = args, []
        self.widget = mock.MagicMock()

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args):
            self.calls.append((name,) + args)
        return call

    def names(self):
        return [c[0] for c in self.calls]

    def stats(self):
        return {}


class Stage(Recorder):
    def leave(self, done):
        self.calls.append(("leave",))
        self.done = done


class Sheets(object):
    """The real logic of the sheets without its widgets."""

    def __init__(self, _tk, host, environ):
        self.flow = S.Flow(host, environ, which=lambda _p: "/bin/x")
        self.widget = mock.MagicMock()
        self.hints, self.told = [], False
        for name in ("context", "handle", "type_text", "open_menu", "open_tile_menu", "open_link", "open_search",
                     "starting", "still_starting", "failed", "end_card", "refresh", "close", "card_kind"):
            setattr(self, name, getattr(self.flow, name))
        self.card, self.toast = self.flow.note, self.flow.show_toast

    def set_metrics(self, m):
        self.flow.metrics = m

    def set_theme(self, _theme):
        pass

    def hint(self, context, source, off=frozenset()):
        self.hints.append((context, source, off))

    def no_pad(self):
        self.told = True

    def stats(self):
        return {}


class Reader(object):
    available = True

    def __init__(self, _tk, on_action, on_home, on_pads, in_game, home_setting):
        self.on_action, self.on_home, self.on_pads = on_action, on_home, on_pads
        self.in_game, self.home_setting = in_game, home_setting
        self.pads, self.state = 0, ""

    def start(self):
        if self.available:
            self.state = "started"

    def stop(self):
        if self.state == "started":
            self.state = ""

    def guard(self):
        self.state = "guarding"

    def close(self):
        self.state = "closed"

    def stats(self):
        return {}


class Worker(object):
    """Runs its jobs when the test says so; one that fails gives None, as the real one does."""
    errors = []

    def __init__(self, _name, post):
        self.post, self.jobs, self.stopped = post, [], False

    def submit(self, fn, done=None, key=None):
        self.jobs = [j for j in self.jobs if key is None or j[2] != key]
        self.jobs.append((fn, done, key))

    def run(self):
        while self.jobs:
            fn, done, _key = self.jobs.pop(0)
            try:
                result = fn()
            except Exception as e:  # noqa: BLE001
                Worker.errors.append(e)
                result = None
            if done is not None:
                self.post(done, result)

    def stop(self, _wait):
        self.stopped = True


class Hypr(object):
    focus_cmd, ok = staticmethod(hypr.focus_cmd), staticmethod(hypr.ok)

    def __init__(self):
        self.sent, self.windows, self.open, self.answer, self.locked = [], 0, [], "ok", "false"
        self.monitors = [{"name": "A-1", "width": 1920, "height": 1080, "scale": 1.0, "focused": True}]

    def request(self, line, _environ=None, _timeout=None):
        if line == "j/activeworkspace":
            return json.dumps({"windows": self.windows})
        if line == "j/monitors":
            return json.dumps(self.monitors)
        if line == "locked":
            return self.locked
        self.sent.append(line)
        return self.answer

    def clients(self, _environ=None):
        return self.open

    def socket_dir(self, _environ=None):
        return None


class AppCase(test_proto.Runtime):
    MODE = "menu"

    def setUp(self):
        super(AppCase, self).setUp()
        folder = os.path.join(self.env["XDG_DATA_HOME"], "applications")
        os.makedirs(folder)
        for app_id, name in ((EDITOR, "Editor"), (READER, "Reader")):
            with open(os.path.join(folder, app_id + ".desktop"), "w") as f:
                f.write(ENTRY % (name, name.lower(), name.lower()))
        doc = L.empty_doc()._replace(first_run_done=True)
        doc, self.editor = L.add(doc, M.LinkSpec(M.KIND_APP, ref=EDITOR), 1)
        doc, self.reader_tile = L.add(doc, M.LinkSpec(M.KIND_APP, ref=READER), 1)
        doc, self.desktop = L.add(doc, M.LinkSpec(M.KIND_ACTION, ref=M.ACTION_DESKTOP), 1)
        L.save(doc, self.env)
        home.update_live(self.env, mode=self.MODE, menu="starting", covering=False)
        Worker.errors = []
        self.glib = test_proto.FakeGLib()
        self.layer = Layer()
        self.hypr = Hypr()
        self.app = self.make()
        self.sheets, self.stage = self.app.sheets, self.app.stage

    def make(self, **parts):
        gtk = mock.MagicMock()
        self.win = Window()
        gtk.Window = lambda **_k: self.win
        gdk = mock.MagicMock()
        gdk.ModifierType = types.SimpleNamespace(CONTROL_MASK=4, ALT_MASK=8, SUPER_MASK=64)
        gdk.keyval_name = lambda v: v if len(v) > 1 else v
        gdk.keyval_to_unicode = lambda v: ord(v) if len(v) == 1 else {"space": 32}.get(v, 0)
        gio = mock.MagicMock()
        tk = types.SimpleNamespace(Gtk=gtk, Gdk=gdk, GLib=self.glib, Gio=gio, LS=self.layer)
        module = types.SimpleNamespace
        given = dict(home=home, Worker=Worker, dock_apps=dock_apps, hypr=self.hypr, Reader=Reader, theme=TH,
                     sheets=module(Sheets=Sheets), status=module(Status=Recorder),
                     stage=module(Stage=Stage, StageOptions=ST.StageOptions, TileView=ST.TileView))
        given.update(parts)
        self.now = 1000.0
        app = APP.App(tk, module(**given), self.env, clock=lambda: self.now, wall=lambda: 1766200000.0,
                      which=lambda _p: "/bin/x")
        return app

    def settle(self):
        """Let the worker and the main loop finish what they have."""
        for _ in range(6):
            self.app.worker.run()
            self.glib.run_idles()
        self.assertEqual(Worker.errors, [])

    def ask(self, line):
        got = []
        self.app.handle(P.parse_request(line), lambda text: got.append(text) or True)
        return got

    def show(self, windows=0):
        self.hypr.windows = windows
        self.app.show()
        self.win.active = True
        self.app.on_active()
        self.win.clock.emit()
        self.settle()

    def key(self, name):
        self.app.on_key(None, name, 0, 0)
        self.app.on_key_up(None, name, 0, 0)

    def live(self):
        return home.read_live(self.env)

    def titles(self):
        return [t.id for t in self.app.rows[1]]


class TestWindow(AppCase):
    def test_surface(self):
        self.assertEqual(self.layer.set["namespace"], M.NAMESPACE)
        self.assertEqual((self.layer.set["layer"], self.layer.set["exclusive_zone"]), ("overlay", -1))
        self.assertEqual(self.layer.edges, {0, 1, 2, 3})
        self.assertFalse(self.win.mapped)

    def test_show_wait_is_answered_after_the_first_frame(self):
        got = self.ask("show wait")
        self.assertEqual((got, self.win.mapped, self.live().covering), ([], True, False))
        self.win.clock.emit()
        self.assertEqual(got, ["drawn"])
        self.assertEqual(self.live(), home.Live("menu", "shown", True))
        self.assertEqual(self.ask("show wait"), ["drawn"])
        self.assertEqual(self.layer.set["keyboard_mode"], "exclusive")

    def test_software_drawing_is_flat_and_the_driver_is_asked_once(self):
        asked = []
        with mock.patch.object(APP, "gl_driver", lambda *_a: asked.append(1) or "llvmpipe"), \
                mock.patch.object(APP.os, "listdir", lambda _p: ["renderD128"]):
            self.show()
            self.app.load_look()
        flat = [c[1].flat for c in self.stage.calls if c[0] == "set_options"]
        self.assertEqual((asked, set(flat)), ([1], {True}))
        self.app.driver = "virgl"
        with mock.patch.object(APP.os, "listdir", lambda _p: ["renderD128"]):
            self.app.set_options()
        self.assertFalse(self.stage.calls[-1][1].flat)

    def test_a_row_that_was_empty_goes_to_its_first_tile(self):
        """The first run: the games come in while only the Link tile stands there."""
        self.app.show()
        self.assertEqual((self.app.rows[0], self.app.nav.index(0)), ((), 0))
        self.settle()                                        # the scan: no games, so the Game stores tile
        self.assertEqual([t.id for t in self.app.rows[0]], [APP.NO_GAMES_ID])
        self.assertEqual(self.app.nav.index(0), 0)
        self.app.nav.focus(0, 1)                             # now the Link tile was chosen: it stays
        self.app.refresh_rows()
        self.assertEqual(self.app.nav.index(0), 1)

    def test_leave_before_the_first_frame(self):
        waiting = self.ask("show wait")
        left = self.ask("leave")
        self.stage.done()
        self.assertEqual((waiting, left, self.win.mapped), (["no"], ["done"], False))
        self.assertEqual(self.live().menu, "hidden")

    def test_leave_settles_first_and_has_a_limit(self):
        self.show()
        left = self.ask("leave")
        self.assertEqual((left, self.win.mapped), ([], True))
        self.glib.advance(APP.LEAVE_MAX_MS)                  # the stage never answered
        self.assertEqual((left, self.win.mapped, self.live().covering), (["done"], False, False))
        self.assertEqual(self.ask("leave"), ["done"])

    def test_the_live_file_is_written_before_the_answer(self):
        self.show()
        seen = []
        self.app.handle(P.Request("leave"), lambda text: seen.append((text, self.live().menu)))
        self.stage.done()
        self.assertEqual(seen, [("done", "hidden")])

    def test_show_while_leaving(self):
        self.show()
        left = self.ask("leave")
        old_done = self.stage.done
        got = self.ask("show wait")
        self.assertEqual((left, self.win.mapped), (["done"], True))
        self.win.clock.emit()
        self.assertEqual(got, ["drawn"])
        old_done()                                           # a late callback of the first leave
        self.assertTrue(self.win.mapped)

    def test_hide_is_refused_over_an_empty_screen(self):
        self.show()
        self.assertEqual((self.ask("hide"), self.ask("toggle"), self.win.mapped), (["no"], ["no"], True))
        self.hypr.windows = 1
        self.assertEqual((self.ask("hide"), self.win.mapped), (["ok"], False))
        self.assertEqual((self.ask("toggle"), self.win.mapped), (["ok"], True))

    def test_nothing_is_left_running_when_hidden(self):
        self.show(windows=1)
        self.assertIn("clock", self.app.timers)
        self.assertGreater(len(self.app.timers), 0)
        self.app.finish_hide()
        self.assertEqual(list(self.app.timers._ids), ["idle"])
        self.assertEqual(len(self.glib.timers), 1)
        self.assertEqual((self.win.clock.handlers, self.win.surface.handlers), ({}, {}))
        self.assertEqual((self.app.library_monitors, self.app.gate, self.app.reader.state), ([], None, "guarding"))
        self.assertIn("stop", self.stage.names())
        self.assertIn("stop", self.app.status.names())
        self.assertFalse(self.win.mapped)

    def test_every_answer(self):
        self.assertEqual(self.ask("ping"), ["pong"])
        self.assertEqual(json.loads(self.ask("stats")[0])["state"], "hidden")
        self.assertEqual(self.ask("reload"), ["ok"])
        self.assertEqual(self.ask("failed t0123abcd No"), ["ok"])
        self.assertEqual(self.ask("search"), ["ok"])
        self.assertEqual(self.app.context(), "search")
        self.assertEqual(self.ask("link"), ["ok"])
        self.assertEqual(self.app.context(), "sheet")
        self.assertEqual(json.loads(self.ask("stats")[0])["state"], "shown")

    def test_a_menu_that_cannot_show_itself_says_so_before_it_ends(self):
        for words in (("show",), ("toggle",), ("link",), ("search",), ("show wait",), ("show wait", "show")):
            self.app = self.make()
            self.app.stage.set_metrics = mock.Mock(side_effect=RuntimeError("x"))
            with mock.patch("traceback.print_exc"):
                got = self.ask(words[0])
            self.assertEqual((got, self.app.closed, self.app.code), ([M.REPLY_FAILED], True, 1), words)

    def test_a_plain_window_is_never_the_home(self):
        """Without the layer-shell library the menu's own window would count as the one in front: it would hide, come
        back and hide again for ever, over a desktop whose bar is gone."""
        self.app.tk.LS = None
        with mock.patch("traceback.print_exc"):
            got = self.ask("show")
        self.assertEqual((got, self.app.closed, self.app.code, self.win.mapped), ([M.REPLY_FAILED], True, 1, False))
        self.app = self.make()
        self.app.tk.LS = None
        self.assertEqual(self.ask("show wait"), [M.REPLY_FAILED])
        self.assertTrue(self.app.closed)

    def test_the_menus_own_window_events_end_a_plain_window_in_menu_mode(self):
        self.show()                                          # it came up over the desktop; then the mode changed
        self.app.tk.LS = None
        self.hypr.windows = 1
        self.app.on_event("openwindow>>1,1,yutu-terrace,T")
        self.glib.advance(APP.SETTLE_MS)
        self.assertEqual((self.app.closed, self.app.code), (True, 1))       # the fallback brings the desktop
        self.assertEqual(self.live().covering, False)

    def test_the_hint_line_promises_only_what_works(self):
        self.show()                                          # game-menu mode, no window: there is nothing to go back to
        self.assertEqual(self.sheets.hints[-1], ("home", "keys", {K.ACT_BACK, K.ACT_OPTIONS}))       # on "+"
        self.key("Down")
        self.assertEqual(self.sheets.hints[-1][2], {K.ACT_BACK})
        self.app.on_wheel(1)
        self.app.on_wheel(1)
        self.app.on_wheel(1)                                 # past the last tile: its "+"
        self.assertEqual(self.sheets.hints[-1][2], {K.ACT_BACK, K.ACT_OPTIONS})
        self.app.finish_hide()
        self.show(windows=1)
        self.app.on_tile_focus(1, 0)
        self.assertEqual(self.sheets.hints[-1][2], frozenset())
        self.key("space")
        self.assertEqual(self.sheets.hints[-1][0], "sheet")
        self.key("Escape")
        self.assertEqual(self.sheets.hints[-1][0], "home")

    def plug(self, count):
        """What the pad reader says when the number of pads changes."""
        self.app.reader.pads = count
        self.app.reader.on_pads(count)

    def test_the_last_pad_going_takes_its_hints_along(self):
        self.plug(2)
        self.show()
        self.app.act(K.ACT_DOWN, "pad")
        self.assertEqual(self.sheets.hints[-1][1], "pad")
        self.plug(1)                                         # the other pad is still there
        self.assertEqual(self.sheets.hints[-1][1], "pad")
        self.plug(0)                                         # unplugged, or its battery is empty
        self.assertEqual(self.sheets.hints[-1][1], "keys")
        self.plug(1)
        self.app.act(K.ACT_UP, "pad")                        # it is back: its first press brings its hints
        self.assertEqual(self.sheets.hints[-1][1], "pad")

    def test_a_pad_that_went_while_hidden_leaves_no_hints(self):
        self.plug(1)
        self.show(windows=1)
        self.app.act(K.ACT_DOWN, "pad")
        self.app.finish_hide()
        self.plug(0)
        self.show(windows=1)                                 # SUPER + H: no key reaches the menu itself
        self.assertEqual(self.sheets.hints[-1][1], "keys")

    def test_the_text_size_of_the_look(self):
        self.show(windows=1)
        self.assertEqual(self.app.metrics.text, 1.0)
        before = self.app.metrics.info_px
        with open(M.look_path(self.env), "w") as f:
            json.dump({"fonts": {"size": 14}}, f)
        self.app.look_dirty = True
        self.app.finish_hide()
        self.show(windows=1)                                 # the same screen, larger words
        self.assertGreater(self.app.metrics.text, 1.0)
        self.assertGreater(self.app.metrics.info_px, before)
        self.assertEqual(self.sheets.flow.metrics, self.app.metrics)

    def test_a_show_that_fails_ends_the_process(self):
        self.stage.set_metrics = mock.Mock(side_effect=RuntimeError("x"))
        with mock.patch("traceback.print_exc"):
            self.app.show()
        self.assertEqual((self.app.closed, self.app.code, self.live().menu), (True, 1, "off"))

    def test_quit(self):
        self.show()
        self.app.quit(0)
        self.app.quit(1)
        self.assertEqual((self.app.code, self.win.mapped, self.live()), (0, False, home.Live("menu", "off", False)))
        self.assertEqual((self.glib.timers, self.app.monitors, self.app.reader.state), ({}, [], "closed"))
        self.assertTrue(self.app.worker.stopped)


class TestLife(AppCase):
    def events(self, *lines):
        for line in lines:
            self.app.on_event(line)
        self.glib.advance(APP.SETTLE_MS)

    def test_follows_the_windows_in_menu_mode(self):
        self.show()
        self.hypr.windows = 1
        self.events("openwindow>>1,1,some.app,T")
        self.assertFalse(self.win.mapped)
        self.hypr.windows = 0
        self.events("closewindow>>1")
        self.assertTrue(self.win.mapped)

    def test_back_is_offered_only_while_there_is_something_behind_the_menu(self):
        self.show(windows=1)
        self.assertNotIn(K.ACT_BACK, self.sheets.hints[-1][2])
        self.hypr.windows = 0                                # the last window closes under the shown menu
        self.events("closewindow>>1")
        self.assertTrue(self.win.mapped)
        self.assertFalse(self.app.can_hide)
        self.assertIn(K.ACT_BACK, self.sheets.hints[-1][2])
        self.key("Escape")
        self.assertTrue(self.win.mapped)

    def test_a_game_frees_the_covers_and_its_end_brings_the_menu_back(self):
        self.app.finish_hide()
        self.hypr.windows = 0
        with mock.patch.object(LA, "read_game_active", return_value=True):
            self.app.on_game_file()
        self.assertIn("free_covers", self.stage.names())
        self.assertFalse(self.win.mapped)
        with mock.patch.object(LA, "read_game_active", return_value=False):
            self.app.on_game_file()
        self.assertTrue(self.win.mapped)

    def test_a_game_that_starts_from_the_menu_frees_the_covers_at_the_hide(self):
        self.show()
        with mock.patch.object(LA, "read_game_active", return_value=True):
            self.app.on_game_file()
        self.assertNotIn("free_covers", self.stage.names())
        self.app.finish_hide()
        self.assertIn("free_covers", self.stage.names())

    def test_five_minutes_hidden_in_menu_mode(self):
        self.show(windows=1)
        self.app.finish_hide()
        self.glib.advance(M.EXIT_IDLE_S * 1000)
        self.assertIn("free_covers", self.stage.names())
        self.assertFalse(self.app.closed)
        self.assertEqual(self.glib.timers, {})

    def test_quick_settings_get_the_keyboard(self):
        self.show()
        self.assertEqual(self.app.reader.state, "started")
        self.app.act(K.ACT_QUICK, "pad")
        self.assertEqual((self.layer.set["keyboard_mode"], self.app.reader.state), ("on-demand", ""))
        self.assertIn("run @quick-settings", self.hypr.sent[-1])
        self.app.on_event("openlayer>>" + APP.QUICK_LAYER)
        self.win.active = False
        self.app.on_active()
        self.glib.advance(APP.QUICK_WAIT_MS)
        self.assertEqual(self.layer.set["keyboard_mode"], "on-demand")
        self.app.on_event("closelayer>>" + APP.QUICK_LAYER)
        self.assertEqual((self.layer.set["keyboard_mode"], self.app.reader.state), ("exclusive", "started"))

    def test_quick_settings_that_never_come(self):
        self.show()
        self.app.act(K.ACT_QUICK, "keys")
        self.glib.advance(APP.QUICK_WAIT_MS)
        self.assertEqual((self.layer.set["keyboard_mode"], self.app.reader.state), ("exclusive", "started"))

    def test_quick_settings_that_never_came_do_not_spoil_the_next_show(self):
        self.show(windows=1)
        self.app.act(K.ACT_QUICK, "pad")
        self.app.finish_hide()
        self.show(windows=1)
        self.glib.advance(5000)
        self.assertEqual((self.layer.set["keyboard_mode"], self.app.reader.state), ("exclusive", "started"))

    def test_the_status_tools_never_hold_up_an_opening(self):
        self.assertIs(self.app.status.args[1], self.app.status_worker)
        self.app.status_worker.submit(lambda: self.fail("still hanging"))
        self.show()
        self.key("Down")
        self.key("Return")
        self.settle()                                        # only the menu's own worker runs
        self.assertEqual(self.hypr.sent, [LA.exec_request(self.editor)])
        self.app.quit(0)
        self.assertTrue(self.app.status_worker.stopped)

    def test_the_first_run_card_waits_for_the_home_screen(self):
        self.show()
        self.app.first_card = M.TEXT_FIRST_ALL
        self.key("r")
        self.app.show_first_card()
        self.assertEqual((self.app.context(), self.sheets.card_kind()), ("search", ""))
        self.key("Escape")
        self.glib.advance(0)
        self.assertEqual((self.sheets.card_kind(), self.app.first_card), ("note", ""))

    def test_the_first_run_card_never_replaces_a_starting_card(self):
        self.show()
        self.key("Down")
        self.app.first_card = M.TEXT_FIRST_ALL
        self.app.act(K.ACT_OPEN)
        self.app.show_first_card()                           # while the tile is looked at
        self.assertEqual(self.sheets.card_kind(), "")
        self.settle()
        self.app.show_first_card()
        self.assertEqual(self.sheets.card_kind(), "starting")
        self.app.on_event("openwindow>>1,1,%s,T" % EDITOR.lower())
        self.show()
        self.assertEqual(self.sheets.card_kind(), "note")    # told at the next show

    def test_the_first_run_card(self):
        L.save(L.load(self.env)[0]._replace(first_run_done=False), self.env)
        games = []
        scan = mock.patch.object(APP.LIB, "refresh",
                                 side_effect=lambda _e: types.SimpleNamespace(games=tuple(games), new=tuple(games)))
        scan.start()
        self.addCleanup(scan.stop)
        self.show()
        self.assertFalse(L.load(self.env)[0].first_run_done)     # no game yet: the first one is still to come
        self.assertEqual(self.app.context(), "home")             # and nothing to say
        games += [M.Game("client:%d" % i, M.SOURCE_CLIENT, "", str(i), "Game %d" % i) for i in range(40)]
        self.app.look_at_library()
        self.settle()
        self.assertTrue(L.load(self.env)[0].first_run_done)
        self.assertEqual(len(self.app.rows[0]), M.FIRST_RUN_GAMES)
        self.assertEqual(self.sheets.flow.card.text, M.TEXT_FIRST_SOME % M.FIRST_RUN_GAMES)     # the true count
        self.key("x")
        self.assertEqual(self.app.context(), "home")

    def test_new_games_that_stay_in_search_are_told(self):
        games = tuple(M.Game("client:%d" % i, M.SOURCE_CLIENT, "", str(i), "Game %d" % i) for i in range(60))
        with mock.patch.object(APP.LIB, "refresh", return_value=types.SimpleNamespace(games=games, new=games)):
            self.show()
        self.assertEqual(len(self.app.rows[0]), M.FIRST_RUN_GAMES)
        self.assertEqual(self.sheets.flow.toast.text, "%d more new games are in Search." % (60 - M.FIRST_RUN_GAMES))

    def test_the_line_when_no_game_is_linked(self):
        game = M.Game("client:1", M.SOURCE_CLIENT, "", "1", "Game")
        with mock.patch.object(APP.LIB, "refresh", return_value=types.SimpleNamespace(games=(game,), new=())):
            self.show()
            self.app.on_tile_focus(0, 0)
        self.assertEqual(self.stage.calls[-1], ("set_title", M.TEXT_LINK_A_TILE, M.TEXT_NONE_LINKED))
        self.app.on_tile_focus(1, len(self.app.rows[1]))
        self.assertEqual(self.stage.calls[-1], ("set_title", M.TEXT_LINK_A_TILE, ""))

    def test_game_mode_is_told_while_the_menu_shows(self):
        P.link_tile("action:" + M.ACTION_GAME_MODE, self.env)
        self.app.doc_dirty = True
        self.show()
        for on, words in ((True, M.TEXT_GAME_MODE_ON), (False, M.TEXT_GAME_MODE_OFF)):
            with mock.patch.object(LA, "read_game_active", return_value=on):
                self.app.on_game_file()
            self.assertEqual((self.sheets.flow.toast.text, self.app.views[1][-1].info, self.app.views[1][-1].running),
                             (words, words, on))

    def test_the_first_locked_screen_is_never_worked_with_the_pad(self):
        self.hypr.locked = "true"
        self.app.reader.on_home()
        self.assertFalse(self.win.mapped)                    # Home on a locked computer does nothing
        self.app.show()                                      # shown for another reason, never active
        self.assertNotEqual(self.app.reader.state, "started")
        self.app.on_active()
        self.assertNotEqual(self.app.reader.state, "started")
        self.hypr.locked = "false"
        self.win.active = True
        self.app.on_active()
        self.assertEqual(self.app.reader.state, "started")

    def test_a_lock_right_after_the_show_rests_the_pad(self):
        self.app.show()
        self.assertEqual(self.app.reader.state, "started")
        self.hypr.locked = "true"                            # before the window ever had the keyboard
        row = self.app.nav.focus_row
        self.app.act(K.ACT_DOWN, "pad")
        self.assertEqual((self.app.reader.state, self.app.nav.focus_row), ("guarding", row))
        self.win.active, self.hypr.locked = True, "false"
        self.app.on_active()
        self.assertEqual(self.app.reader.state, "started")

    def bus(self):
        """The session bus: every call is kept; `answer` gives the last Inhibit its cookie."""
        calls, waiting = [], []
        bus = mock.MagicMock()

        def call(_name, _path, _face, method, args, _kind, _flags, _ms, _cancel, done):
            calls.append((method, args[1]))
            if method == "Inhibit":
                waiting.append(done)
        bus.call = call
        bus.call_finish = lambda result: result
        self.app.tk.Gio.bus_get_sync.return_value = bus

        def answer(cookie):
            waiting.pop(0)(bus, types.SimpleNamespace(unpack=lambda: (cookie,)))
        return calls, answer

    def test_the_pad_keeps_the_screen_on_while_it_is_used(self):
        calls, answer = self.bus()
        self.show(windows=1)
        self.key("Down")
        self.assertEqual(calls, [])                          # keys count as use by themselves
        self.app.act(K.ACT_RIGHT, "pad")
        self.app.act(K.ACT_RIGHT, "pad")
        answer(7)
        self.assertEqual([m for m, _a in calls], ["Inhibit"])
        self.assertIn("awake", self.app.timers)
        self.glib.advance(AWAKE.HOLD_S * 1000)               # left alone: the screen dims and locks as ever
        self.assertEqual(calls[1:], [("UnInhibit", (7,))])
        self.assertNotIn("awake", self.app.timers)
        self.app.act(K.ACT_LEFT, "pad")
        answer(8)
        self.app.finish_hide()
        self.assertEqual(calls[-1], ("UnInhibit", (8,)))
        self.assertEqual(list(self.app.timers._ids), ["idle"])

    def test_an_answer_after_the_hide_is_given_back(self):
        calls, answer = self.bus()
        self.show(windows=1)
        self.app.act(K.ACT_DOWN, "pad")
        self.app.finish_hide()
        answer(9)
        self.assertEqual(calls[-1], ("UnInhibit", (9,)))

    def test_the_end_of_the_menu_gives_the_screen_back(self):
        calls, answer = self.bus()
        self.show(windows=1)
        self.app.act(K.ACT_DOWN, "pad")
        answer(11)
        order = []
        bus = self.app.awake.bus
        bus.flush_sync = lambda _cancel: order.append(list(calls))
        self.app.quit(0)                                     # without a hide before it
        self.assertEqual([c for c in calls if c[0] == "UnInhibit"], [("UnInhibit", (11,))])
        self.assertEqual(order, [calls])                     # sent before the connection goes
        self.assertEqual(self.glib.timers, {})

    def test_no_idle_service_changes_nothing(self):
        self.app.tk.Gio.bus_get_sync.side_effect = self.glib.Error("no bus")
        self.show(windows=1)
        self.app.act(K.ACT_DOWN, "pad")
        self.assertEqual(self.app.nav.focus_row, 1)

    def test_without_the_pad_library(self):
        self.app = self.make(Reader=type("NoLibrary", (Reader,), {"available": False}))
        self.show()
        self.assertTrue(self.app.sheets.told)
        self.assertEqual(self.app.reader.state, "guarding")  # Home still works
        self.key("Down")
        self.key("Right")
        self.assertEqual((self.app.nav.focus_row, self.app.nav.index()), (1, 1))

    def test_without_the_pad_package(self):
        self.app = self.make(Reader=None)
        self.show(windows=1)
        self.app.finish_hide()
        self.assertFalse(self.win.mapped)

    def test_home_button(self):
        self.app.reader.on_home()
        self.assertTrue(self.win.mapped)
        self.assertEqual(self.app.reader.home_setting(), M.home_setting({}, "home.pad_home"))
        self.hypr.windows = 1
        self.app.reader.on_home()
        self.assertFalse(self.win.mapped)


class TestLostScreen(AppCase):
    """The screen the menu is on goes away, and the compositor closes the surface with it."""

    def test_the_menu_comes_back(self):
        for lose in (lambda: self.app.on_close_request(), lambda: self.app.on_event("monitorremoved>>A-1")):
            self.show()
            self.assertTrue(self.live().covering)
            lose()
            self.assertEqual((self.win.mapped, self.live()), (False, home.Live("menu", "hidden", False)))
            got = self.ask("show wait") if lose.__code__.co_names[-1] == "on_event" else []
            self.glib.advance(APP.AGAIN_MS[0])
            self.assertTrue(self.win.mapped)
            self.win.clock.emit()
            self.assertEqual((self.live().covering, got), (True, ["drawn"] if got else []))
            self.app.finish_hide()

    def test_another_screen_changes_nothing(self):
        self.show()
        self.app.on_event("monitorremoved>>B-2")
        self.app.on_event("monitoradded>>B-2")
        self.assertEqual((self.win.mapped, "again" in self.app.timers), (True, False))

    def test_without_any_screen_it_waits_for_one_and_does_not_poll(self):
        self.show()
        self.app.on_close_request()
        self.hypr.monitors = []
        self.glib.advance(60000)
        self.assertFalse(self.win.mapped)
        self.assertNotIn("again", self.app.timers)
        self.hypr.monitors = [{"name": "B-2", "width": 1280, "height": 800, "scale": 1.0, "focused": True}]
        self.app.on_event("monitoradded>>B-2")
        self.glib.advance(APP.AGAIN_MS[0])
        self.assertEqual((self.win.mapped, self.app.monitor_name, self.app.screen[:2]), (True, "B-2", (1280, 800)))

    def test_a_window_in_front_or_the_desktop_keeps_it_away(self):
        self.show()
        self.app.on_close_request()
        self.hypr.windows = 1
        self.glib.advance(APP.AGAIN_MS[0])
        self.assertFalse(self.win.mapped)
        self.hypr.windows = 0
        self.app.show()
        self.ask("leave")                                    # it was asked to go: it stays gone
        self.app.on_close_request()
        self.glib.advance(60000)
        self.assertFalse(self.win.mapped)
        home.update_live(self.env, mode="desktop")
        self.app.show()
        self.app.on_close_request()
        self.glib.advance(60000)
        self.assertFalse(self.win.mapped)

    def test_a_surface_that_never_stays_ends_the_process_for_the_fallback(self):
        self.show()
        for ms in APP.AGAIN_MS:
            self.app.on_close_request()
            self.glib.advance(ms)
            self.assertTrue(self.win.mapped)
        self.app.on_close_request()
        self.assertEqual((self.app.closed, self.app.code), (True, 1))

    def test_a_plain_window_is_only_asked_to_hide(self):
        self.show()
        self.app.tk.LS = None
        self.app.on_close_request()
        self.assertTrue(self.win.mapped)                     # nothing is behind it
        self.hypr.windows = 1
        self.app.on_close_request()
        self.assertFalse(self.win.mapped)


class TestEventLine(AppCase):
    """The compositor's event line: read on, survive a title that is not text, and come back after a loss."""

    def stream(self, *results):
        self.reads = 0
        left = list(results)

        def finish(_result):
            what = left.pop(0)
            if isinstance(what, Exception):
                raise what
            return what, len(what or "")

        def read_on(*_args):
            self.reads += 1
        stream = types.SimpleNamespace(read_line_finish_utf8=finish, read_line_async=read_on)
        self.app.events = (None, stream)
        return stream

    def test_lines(self):
        bad = self.glib.Error("title")
        bad.domain = "g_convert_error"
        stream = self.stream("closelayer>>x", bad, None)
        self.app.on_event_line(stream, None)
        self.app.on_event_line(stream, None)
        self.assertEqual((self.reads, self.app.events is None), (2, False))
        self.app.on_event_line(stream, None)
        self.assertEqual((self.reads, self.app.events), (2, None))

    def test_retries_get_slower_and_end_with_the_process(self):
        tried = []
        self.app.connect_events = lambda: (tried.append(self.glib.now), self.app.retry_events())
        self.app.retry_events()
        self.glib.advance(50000)
        self.assertEqual(tried, [1000, 3000, 8000, 18000, 48000])
        self.app.quit(0)
        self.glib.advance(100000)
        self.assertEqual(len(tried), 5)

    def test_a_folder_is_never_watched_twice_or_after_a_hide(self):
        self.app.watch_library([self.root], self.app.showing)
        self.assertEqual(self.app.library_monitors, [])      # hidden
        self.show(windows=1)
        self.app.finish_hide()
        showing = self.app.showing
        self.app.show()
        self.app.watch_library([self.root], showing)         # an answer for the showing before
        self.assertEqual(self.app.library_monitors, [])
        self.app.watch_library([self.root], self.app.showing)
        self.assertEqual(len(self.app.library_monitors), 1)
        self.app.library_monitors[0].set_rate_limit.assert_called_once_with(10000)
        self.app.finish_hide()
        self.assertEqual(self.app.library_monitors, [])


class TestDesktopMode(AppCase):
    MODE = "desktop"

    def test_never_covers_and_hides_freely(self):
        self.show()
        self.assertEqual(self.live(), home.Live("desktop", "shown", False))
        self.key("Escape")
        self.assertEqual(self.app.context(), "sheet")
        self.key("Escape")
        self.app.act(K.ACT_BACK, "pad")
        self.stage.done()
        self.assertFalse(self.win.mapped)

    def open_editor(self):
        self.show()
        self.key("Down")
        self.key("Return")
        self.settle()
        self.assertEqual(self.sheets.card_kind(), "starting")

    def test_no_window_in_time_shows_the_desktop(self):
        self.open_editor()
        self.glib.advance(M.START_APP_S * 1000)
        self.assertFalse(self.win.mapped)

    def test_a_closed_starting_card_never_hides_the_menu_later(self):
        self.open_editor()
        self.app.act(K.ACT_BACK, "pad")
        self.key("r")
        self.glib.advance(M.START_APP_S * 1000)
        self.assertEqual((self.win.mapped, self.app.context(), self.app.watch), (True, "search", None))

    def test_an_action_without_a_card_does_not_hide_a_search_either(self):
        self.show()
        self.app.run_named(M.ACTION_AI)
        self.settle()
        self.assertEqual((self.sheets.card_kind(), len(self.hypr.sent)), ("", 1))
        self.key("r")
        self.glib.advance(M.START_APP_S * 1000)
        self.assertEqual((self.win.mapped, self.app.context()), (True, "search"))

    def test_ends_after_five_minutes_without_a_pad(self):
        self.show()
        self.app.finish_hide()
        self.app.reader.pads = 1
        self.glib.advance(M.EXIT_IDLE_S * 1000)
        self.assertFalse(self.app.closed)
        self.app.reader.pads = 0
        self.app.reader.on_pads(0)
        self.glib.advance(M.EXIT_IDLE_S * 1000)
        self.assertEqual((self.app.closed, self.app.code), (True, 0))

    def test_windows_change_nothing(self):
        self.app.finish_hide()
        self.app.on_event("closewindow>>1")
        self.glib.advance(APP.SETTLE_MS)
        self.assertFalse(self.win.mapped)


class TestUse(AppCase):
    def setUp(self):
        super(TestUse, self).setUp()
        self.show()
        self.key("Down")

    def test_moves_and_repeat(self):
        self.app.on_key(None, "Right", 0, 0)
        self.assertEqual(self.app.nav.index(), 1)
        self.app.on_key(None, "Right", 0, 0)                 # the toolkit's own repeat does not count
        self.assertEqual(self.app.nav.index(), 1)
        self.glib.advance(APP.repeat_delay_ms(0))
        self.assertEqual(self.app.nav.index(), 2)
        self.app.on_key_up(None, "Right", 0, 0)
        self.glib.advance(3000)
        self.assertEqual(self.app.nav.index(), 2)

    def test_open_an_app(self):
        self.key("Return")
        self.settle()
        self.assertEqual(self.hypr.sent, [LA.exec_request(self.editor)])
        self.assertEqual(self.sheets.flow.card.kind, "starting")
        self.app.on_event("openwindow>>1,1,%s,T" % EDITOR.lower())
        self.assertFalse(self.win.mapped)

    def test_a_crash_is_told_apart_while_a_window_is_waited_for(self):
        """The mark is there exactly as long as the menu waits, however the wait ends."""
        def seen():
            self.app.on_event("openwindow>>1,1,%s,T" % EDITOR.lower())

        def failed():
            self.app.on_failed(self.editor, "No.")
        for end in (seen, failed, self.app.finish_hide, lambda: self.app.quit(0)):
            self.show()
            self.assertFalse(APP.was_opening(self.env))
            self.app.open_id(self.editor)
            self.settle()
            self.assertIsNotNone(self.app.watch)
            self.assertTrue(APP.was_opening(self.env))
            end()
            self.assertFalse(APP.was_opening(self.env))
            self.sheets.end_card()

    def test_pressed_twice_opens_once(self):
        self.app.act(K.ACT_OPEN)
        self.app.act(K.ACT_OPEN)
        self.settle()
        self.assertEqual(len(self.hypr.sent), 1)

    def test_a_press_from_before_a_hide_opens_nothing(self):
        self.hypr.windows = 1
        self.app.act(K.ACT_OPEN)
        self.app.finish_hide()
        self.app.show()
        self.settle()
        self.assertEqual((self.hypr.sent, self.app.context()), ([], "home"))

    def test_an_open_window_is_focused(self):
        self.hypr.open = [{"address": "0xab12", "class": EDITOR, "title": "T", "focusHistoryID": 0}]
        self.key("Return")
        self.settle()
        self.assertEqual(self.hypr.sent, [hypr.focus_cmd("0xab12")])
        self.assertFalse(self.win.mapped)

    def focusing(self, answer="ok"):
        """What the menu holds when the compositor is asked to focus a window, and its answer to that."""
        seen, request = [], self.hypr.request

        def ask(line, *more):
            if line == hypr.focus_cmd("0xab12"):
                seen.append((self.win.mapped, self.app.tk.Gdk.Display.get_default.return_value.sync.call_count))
                self.hypr.sent.append(line)
                return answer
            return request(line, *more)
        self.hypr.request = ask
        self.hypr.open = [{"address": "0xab12", "class": EDITOR, "title": "T", "focusHistoryID": 1},
                          {"address": "0xcd34", "class": "a.game", "title": "T", "focusHistoryID": 0}]
        self.hypr.windows = 2
        self.key("Return")
        self.settle()
        return seen

    def test_the_menu_lets_go_of_the_keyboard_before_it_asks_for_a_window(self):
        """The compositor focuses no window while a surface holds the keyboard, though it answers "ok"."""
        self.assertEqual(self.focusing(), [(False, 1)])
        self.assertEqual((self.hypr.sent, self.win.mapped), ([hypr.focus_cmd("0xab12")], False))

    def test_a_window_that_does_not_come_is_started_again(self):
        self.assertEqual(self.focusing("no such window"), [(False, 1)])
        self.assertEqual(self.hypr.sent, [hypr.focus_cmd("0xab12"), LA.exec_request(self.editor)])
        self.assertEqual((self.win.mapped, self.sheets.card_kind()), (True, "starting"))

    def test_a_failure_offers_the_tiles_link(self):
        self.key("Return")
        self.settle()
        self.ask("failed %s %s" % (self.editor, LA.REASON_BROKEN))
        self.key("Right")
        self.key("Return")
        self.assertEqual((self.sheets.flow.page.name, self.sheets.flow.page.tile_id), ("link", self.editor))

    def test_a_refused_shut_down_is_told(self):
        self.app.run_named(M.POWER_SHUTDOWN)
        sent = LA.exec_request("@shutdown")
        self.assertEqual(self.hypr.sent, [sent])
        self.ask("failed @shutdown " + LA.REASON_REFUSED)
        self.assertEqual((self.sheets.card_kind(), self.sheets.flow.card.reason), ("failed", LA.REASON_REFUSED))
        self.key("Return")                                   # "Try again"
        self.assertEqual(self.hypr.sent, [sent, sent])

    def test_a_window_action_that_fails_is_told(self):
        self.app.run_named(M.ACTION_APPEARANCE)
        self.settle()
        self.ask("failed @appearance " + LA.REASON_MISSING)
        self.assertEqual((self.sheets.card_kind(), self.sheets.flow.card.text), ("failed", "Appearance could not start."))
        self.assertIsNone(self.app.watch)

    def test_quick_settings_that_fail_are_told(self):
        self.app.quick_settings()
        self.ask("failed @quick-settings " + LA.REASON_MISSING)
        self.assertEqual(self.sheets.card_kind(), "failed")

    def test_a_second_press_on_the_ai_workspace_goes_to_its_window(self):
        """Its set-up window exists once: a second start brings no new window to wait for."""
        folder = os.path.join(self.env["XDG_DATA_HOME"], "applications")
        with open(os.path.join(folder, "org.yutu.AiCode.desktop"), "w") as f:
            f.write(ENTRY % ("AI Code", "yutu-ai", "x"))
        self.app.look_at_library()
        self.settle()
        self.hypr.open = [{"address": "0xc1", "class": "org.yutu.AiCode", "title": "T", "focusHistoryID": 0}]
        self.app.run_named(M.ACTION_AI)
        self.settle()
        self.assertEqual((self.hypr.sent, self.win.mapped), ([hypr.focus_cmd("0xc1")], False))

    def test_a_failure_and_try_again(self):
        self.key("Return")
        self.settle()
        self.ask("failed %s It closed with an error." % self.editor)
        self.assertEqual((self.sheets.flow.card.kind, self.sheets.flow.card.reason),
                         ("failed", "It closed with an error."))
        self.assertIsNone(self.app.watch)
        self.key("Return")
        self.settle()
        self.assertEqual(len(self.hypr.sent), 2)

    def test_try_again_is_always_about_the_card_on_screen(self):
        self.key("Return")
        self.settle()
        self.app.on_event("openwindow>>1,1,%s,T" % EDITOR.lower())
        self.show()                                          # back from the editor
        gone = M.LinkSpec(M.KIND_APP, ref="org.example.Gone")
        self.app.open_spec(gone)
        self.settle()
        self.assertEqual(self.sheets.card_kind(), "failed")
        self.key("Return")
        self.settle()
        self.assertEqual((len(self.hypr.sent), self.sheets.card_kind()), (1, "failed"))      # looked for again
        self.key("Escape")
        self.hypr.answer = None
        self.app.run_named(M.POWER_RESTART)
        self.assertEqual(self.sheets.flow.card.reason, APP.REASON_NO_ANSWER)
        self.key("Return")
        self.assertEqual(self.hypr.sent[1:], [LA.exec_request("@" + M.POWER_RESTART)] * 2)

    def test_try_again_of_an_action_that_cannot_be_planned(self):
        bad = M.LaunchPlan(tile_id="@game-mode", title="Game mode", argv=(), card=False, problem="x")
        with mock.patch.object(LA, "plan_target", return_value=bad) as plan:
            self.app.run_named(M.ACTION_GAME_MODE)
            self.key("Return")
        self.assertEqual((plan.call_count, self.sheets.card_kind(), self.hypr.sent), (2, "failed", []))

    def test_after_east_the_tile_opens_again(self):
        self.key("Return")
        self.settle()
        self.app.act(K.ACT_BACK, "pad")
        self.assertEqual(self.app.context(), "home")
        self.key("Return")
        self.settle()
        self.assertEqual((len(self.hypr.sent), self.sheets.card_kind()), (2, "starting"))

    def test_an_open_appearance_window_is_focused(self):
        folder = os.path.join(self.env["XDG_DATA_HOME"], "applications")
        with open(os.path.join(folder, "org.yutu.MoonMirror.desktop"), "w") as f:
            f.write(ENTRY % ("Appearance", "moonmirror", "x"))
        self.app.look_at_library()
        self.settle()
        self.hypr.sent = []
        self.app.run_named(M.ACTION_APPEARANCE)
        self.settle()
        self.assertEqual(self.hypr.sent, [LA.exec_request("@appearance")])
        self.app.finish_hide()
        self.hypr.open = [{"address": "0xc1", "class": "org.yutu.MoonMirror", "title": "T", "focusHistoryID": 0}]
        self.show()
        self.app.run_named(M.ACTION_APPEARANCE)              # Menu > Appearance; a tile goes the same way
        self.settle()
        self.assertEqual((self.hypr.sent[1:], self.win.mapped), ([hypr.focus_cmd("0xc1")], False))

    def late(self):
        self.key("Return")
        self.settle()
        self.glib.advance(M.START_APP_S * 1000)

    def test_no_window_in_time_keeps_the_menu_in_menu_mode(self):
        self.late()
        self.assertEqual((self.win.mapped, self.app.context(), self.sheets.card_kind()), (True, "sheet", "still"))
        self.assertEqual(self.sheets.flow.card.text, "Still starting Editor")
        self.assertNotIn("start", self.app.timers)           # the person decides; nothing runs meanwhile
        self.key("Right")
        self.key("Return")                                   # "Close"
        self.assertEqual((self.win.mapped, self.app.context(), self.app.watch), (True, "home", None))

    def test_a_window_that_comes_late_still_hides_the_menu(self):
        self.late()
        self.app.on_event("openwindow>>1,1,%s,T" % EDITOR.lower())
        self.assertEqual((self.win.mapped, self.app.watch), (False, None))

    def test_a_late_window_under_another_name_hides_the_menu_too(self):
        self.late()
        self.app.watch.plan = self.app.watch.plan._replace(expect=("the.name.it.should.have",))
        self.hypr.windows = 1
        self.app.on_event("openwindow>>1,1,other.name,T")
        self.assertTrue(self.win.mapped)
        self.glib.advance(APP.SETTLE_MS)
        self.assertFalse(self.win.mapped)

    def test_keep_waiting(self):
        self.late()
        self.key("Return")
        self.assertEqual((self.sheets.card_kind(), "start" in self.app.timers), ("starting", True))
        self.assertEqual(len(self.hypr.sent), 1)             # no second copy
        self.glib.advance(M.START_APP_S * 1000)
        self.assertEqual(self.sheets.card_kind(), "still")
        self.app.act(K.ACT_BACK, "pad")
        self.assertEqual((self.app.context(), self.app.watch, self.app.late), ("home", None, False))

    def test_the_compositor_does_not_answer(self):
        self.hypr.answer = None
        self.key("Return")
        self.settle()
        self.assertEqual(self.sheets.flow.card.reason, APP.REASON_NO_ANSWER)

    def test_a_broken_link_opens_the_link_sheet(self):
        os.unlink(os.path.join(self.env["XDG_DATA_HOME"], "applications", EDITOR + ".desktop"))
        self.app.look_at_library()
        self.settle()
        self.assertEqual(self.app.broken, {self.editor: M.TEXT_GONE})
        view = self.app.views[1][0]
        self.assertEqual((view.title, view.info), ("Editor", M.TEXT_GONE))       # its last name, not an id
        self.key("Return")
        self.settle()
        page = self.sheets.flow.page
        self.assertEqual((self.hypr.sent, page.tile_id), ([], self.editor))
        self.assertEqual((page.title, page.reason), ("Change link: Editor", M.TEXT_GONE))

    def test_a_link_that_broke_since_the_last_look_is_told_too(self):
        os.unlink(os.path.join(self.env["XDG_DATA_HOME"], "applications", EDITOR + ".desktop"))
        self.app.apps = {}
        self.key("Return")
        self.settle()
        self.assertEqual((self.sheets.flow.page.reason, self.app.views[1][0].broken), (M.TEXT_GONE, True))

    def test_plus_in_the_apps_row_opens_the_apps(self):
        self.app.games = {"client:1": M.Game("client:1", M.SOURCE_CLIENT, "", "1", "Game")}
        for row, tab in ((1, M.TAB_APPS), (0, M.TAB_GAMES)):
            self.app.open_at(row, len(self.app.rows[row]))
            self.assertEqual(self.sheets.flow.page.tab, tab)

    def test_search_opens_a_folder_and_an_action(self):
        folder = os.path.join(self.env["HOME"], "Downloads")
        os.makedirs(folder, exist_ok=True)
        self.app.open_spec(M.LinkSpec(M.KIND_PLACE, ref=folder))
        self.settle()
        self.assertEqual(self.hypr.sent, [P.spec_request("place:downloads")])
        self.app.end_watch()
        self.app.open_spec(M.LinkSpec(M.KIND_ACTION, ref=M.ACTION_QUICK))
        self.assertEqual(self.hypr.sent[1:], [LA.exec_request("@quick-settings")])
        self.app.open_spec(M.LinkSpec(M.KIND_PLACE, ref="/etc"))     # not one of the known folders
        self.settle()
        self.assertEqual(len(self.hypr.sent), 2)

    def test_relink_to_a_thing_that_has_a_tile_goes_there(self):
        before = L.load(self.env)[0]
        self.app.link("app:" + READER, self.editor)
        self.settle()
        self.assertEqual(L.load(self.env)[0], before)
        self.assertEqual((self.app.nav.index(), self.sheets.flow.toast.text, self.sheets.flow.toast.undo),
                         (1, M.TEXT_ALREADY, False))

    def test_linking_what_has_a_tile_says_so(self):
        before = L.load(self.env)[0]
        self.app.link("app:" + READER)
        self.settle()
        self.assertEqual(L.load(self.env)[0], before)
        self.assertEqual((self.app.nav.index(), self.sheets.flow.toast),
                         (1, S.Toast("Already in your game menu", False)))
        self.app.link("action:" + M.ACTION_QUICK)            # and a new one still offers Undo
        self.settle()
        self.assertEqual(self.sheets.flow.toast, S.Toast("Linked. Undo is in the menu.", True))

    def test_the_twins_are_worked_out_with_every_scan(self):
        self.assertEqual(self.app.facts().twins, frozenset())
        games = {g.key: g for g in (M.Game("client:7", M.SOURCE_CLIENT, "", "7", "Copper Orchard"),
                                    M.Game("launcher/a:c", M.SOURCE_LAUNCHER, "a", "c", "Copper Orchard"))}
        self.app.got_library(APP.Found(games, self.app.apps, self.app.doc, 0, 0, {}, True))
        self.assertEqual(self.app.facts().twins, frozenset(games))

    def test_relink_keeps_the_owners_name_only_for_a_broken_tile(self):
        for broken, title in (({}, ""), ({self.editor: "x"}, "Mine")):
            L.edit(lambda doc: L.relink(L.rename(doc, self.editor, "Mine"), self.editor,
                                        M.LinkSpec(M.KIND_APP, ref=EDITOR), True), self.env)
            self.app.reload_doc()
            self.app.broken = broken
            self.app.link("action:" + M.ACTION_QUICK, self.editor)
            self.settle()
            self.assertEqual(self.app.doc.tiles[self.editor].title, title)
            self.app.undo()
            self.settle()

    def test_go_to_desktop_is_asked_of_moon_mirror(self):
        self.app.run_named(M.ACTION_DESKTOP)
        self.assertEqual(self.hypr.sent, [LA.exec_request("@desktop")])
        self.assertIsNone(self.app.watch)

    def test_search_opens_by_typing_and_finds(self):
        self.key("r")
        self.assertEqual((self.app.context(), self.sheets.flow.search.text), ("search", "r"))
        self.assertIn("sink", self.stage.names())
        self.key("e")
        self.key("BackSpace")
        self.key("space")
        self.assertEqual(self.sheets.flow.search.text, "r ")
        self.key("Escape")
        self.assertEqual((self.app.context(), self.stage.names()[-2:]), ("home", ["rise", "set_title"]))

    def test_link_and_undo(self):
        spec = M.LinkSpec(M.KIND_ACTION, ref=M.ACTION_APPEARANCE)
        self.app.link(spec)
        self.settle()
        tile_id = L.find(self.app.doc, spec)
        self.assertEqual(self.app.tile_at(self.app.nav.focus_row, self.app.nav.index()).id, tile_id)
        self.assertTrue(self.app.doc.tiles[tile_id].new)
        self.app.undo()
        self.settle()
        self.assertIsNone(L.find(L.load(self.env)[0], spec))

    def test_unlink_and_undo_put_the_tile_back(self):
        before = self.titles()
        self.app.unlink(self.reader_tile)
        self.settle()
        self.assertEqual(self.titles(), [self.editor, self.desktop])
        self.app.undo()
        self.settle()
        self.assertEqual((self.titles(), [t for t in L.load(self.env)[0].rows[1].tiles]), (before, before))

    def test_relink_and_undo(self):
        self.app.link("place:" + self.env["HOME"], self.editor)
        self.settle()
        self.assertEqual(self.app.doc.tiles[self.editor].kind, M.KIND_PLACE)
        self.app.undo()
        self.settle()
        self.assertEqual((self.app.doc.tiles[self.editor].ref, self.titles()[0]), (EDITOR, self.editor))

    def test_move(self):
        self.app.start_move(self.editor)
        self.assertEqual(self.app.context(), "move")
        self.key("Right")
        self.assertEqual(self.titles(), [self.reader_tile, self.editor, self.desktop])
        self.key("Escape")
        self.assertEqual((self.titles()[0], self.app.nav.index()), (self.editor, 0))
        self.app.start_move(self.editor)
        self.key("Right")
        self.key("Right")
        self.key("Return")
        self.settle()
        self.assertEqual(list(L.load(self.env)[0].rows[1].tiles), [self.reader_tile, self.desktop, self.editor])

    def test_move_with_the_mouse_alone(self):
        self.app.start_move(self.editor)
        self.app.on_wheel(1)
        self.app.on_wheel(1)
        self.app.on_wheel(-1)
        self.assertEqual(self.titles(), [self.reader_tile, self.editor, self.desktop])
        self.app.on_tile_options(1, 0)                       # a right-click puts it back
        self.assertEqual((self.app.context(), self.titles()[0]), ("home", self.editor))
        self.app.start_move(self.editor)
        self.app.on_wheel(1)
        self.app.on_tile_open(1, 1)                          # a click drops it
        self.settle()
        self.assertEqual((self.app.context(), self.hypr.sent), ("home", []))
        self.assertEqual(list(L.load(self.env)[0].rows[1].tiles), [self.reader_tile, self.editor, self.desktop])

    def test_what_changed_during_a_move_shows_after_it(self):
        for ref, look, end in ((M.ACTION_APPEARANCE, self.app.look_at_library, "Escape"),
                               (M.ACTION_AI, self.app.on_doc_changed, "Return")):
            before = len(self.titles())
            self.app.start_move(self.editor)
            P.link_tile("action:" + ref, self.env)
            self.app.doc_dirty = True
            look()
            self.settle()
            self.assertEqual((self.app.context(), len(self.titles())), ("move", before))
            self.key(end)                                    # put back, and dropped where it was
            self.assertEqual((self.app.context(), len(self.titles())), ("home", before + 1))

    def test_a_move_that_cannot_be_saved_goes_back(self):
        before = self.titles()
        self.app.start_move(self.editor)
        self.key("Right")
        with mock.patch.object(L, "edit", side_effect=OSError(28, "full")):
            self.key("Return")
            self.app.worker.run()
            self.glib.run_idles()
        self.assertEqual(self.titles(), before)

    def test_rename_in_the_sheet(self):
        self.key("space")
        at = [i.do for i in self.sheets.flow.page.items].index("rename")
        for _ in range(at):
            self.key("Down")
        self.key("Return")
        self.assertEqual(self.app.context(), "search")       # letters are text here
        self.key("x")                                        # the old name is selected: typing replaces it
        self.key("y")
        self.key("Return")
        self.settle()
        self.assertEqual(L.load(self.env)[0].tiles[self.editor].title, "xy")

    def test_a_change_that_cannot_be_saved(self):
        with mock.patch.object(L, "edit", side_effect=OSError(28, "full")):
            self.app.rename(self.editor, "X")
            self.app.worker.run()
            self.glib.run_idles()
        self.assertEqual(self.sheets.flow.toast.text, APP.TEXT_NOT_SAVED)

    def test_the_mouse(self):
        self.app.on_tile_focus(1, 1)
        self.app.on_wheel(1)
        self.assertEqual(self.app.nav.index(), 2)
        self.app.on_hover(1, 0)
        self.assertEqual(self.stage.calls[-1], ("set_title", "Editor", self.stage.calls[-1][2]))
        self.app.on_tile_options(1, 0)
        self.assertEqual(self.sheets.flow.page.tile_id, self.editor)

    def test_a_tile_linked_from_outside_shows(self):
        P.link_tile("action:" + M.ACTION_APPEARANCE, self.env)
        self.ask("reload")
        self.glib.advance(APP.FILES_MS)
        self.assertEqual(len(self.titles()), 4)

    def test_menu_search_sinks_the_rows(self):
        self.sheets.flow._to_search()
        self.assertEqual((self.app.context(), self.app.sunk), ("search", True))


class TestStoreGame(AppCase):
    """A store starts its games itself: the menu has to find out which window is the game's."""

    def setUp(self):
        super(TestStoreGame, self).setUp()
        self.game = M.Game(key="client:7", source=M.SOURCE_CLIENT, runner="", ref="7", title="Copper Orchard")
        scan = mock.patch.object(APP.LIB, "refresh", return_value=types.SimpleNamespace(games=(self.game,), new=()))
        scan.start()
        self.addCleanup(scan.stop)
        doc, self.tile = L.add(L.load(self.env)[0], M.LinkSpec(M.KIND_GAME, M.SOURCE_CLIENT, "", "7"), 1)
        L.save(doc, self.env)
        self.app.reload_doc()
        self.show()
        self.key("Home")                                     # Play was empty: the focus was on its Link tile
        self.request = LA.exec_request(self.tile)

    def window(self, address, cls):
        self.hypr.windows += 1
        self.hypr.open.append({"address": "0x" + address, "class": cls, "title": "T",
                               "focusHistoryID": -len(self.hypr.open)})
        self.app.on_event("openwindow>>%s,1,%s,T" % (address, cls))
        self.glib.advance(APP.SETTLE_MS)
        self.settle()

    def close(self, address):
        self.hypr.windows -= 1
        self.hypr.open = [c for c in self.hypr.open if c["address"] != "0x" + address]
        self.app.on_event("closewindow>>" + address)
        self.glib.advance(APP.SETTLE_MS)
        self.settle()

    def running(self):
        return [v.running for v in self.app.views[0]]

    def test_a_running_game_has_its_dot_and_is_gone_back_to(self):
        self.key("Return")
        self.settle()
        self.assertEqual((self.hypr.sent, self.sheets.card_kind()), ([self.request], "starting"))
        self.window("a1", STORES.CLIENT_PROGRAM)             # the store itself comes up first
        self.assertFalse(self.win.mapped)
        self.window("b2", "orchard.x86_64")
        self.app.toggle()                                    # the Home button, held during the game
        self.settle()
        self.assertEqual(self.running(), [True])
        self.key("Return")
        self.settle()
        self.assertEqual((self.hypr.sent[1:], self.win.mapped), ([hypr.focus_cmd("0xb2")], False))
        self.close("b2")
        self.app.toggle()
        self.settle()
        self.assertEqual((self.running(), self.app.game_windows), ([False], {}))
        self.key("Return")
        self.settle()
        self.assertEqual(self.hypr.sent[2:], [self.request])

    def test_a_game_started_elsewhere_is_known_by_its_class(self):
        self.window("b2", STORES.CLIENT_WINDOW % "7")
        self.app.toggle()
        self.settle()
        self.assertEqual(self.running(), [True])

    def test_a_game_that_failed_waits_for_no_window(self):
        self.key("Return")
        self.settle()
        self.ask("failed %s It closed with an error." % self.tile)
        self.window("b2", "something")
        self.assertEqual(self.app.game_windows, {})

    def test_the_window_of_the_next_tile_is_not_the_game(self):
        self.key("Return")
        self.settle()
        self.window("a1", STORES.CLIENT_PROGRAM)
        self.close("a1")                                     # the game was closed again; the menu is back
        self.now += 60
        self.key("Down")
        self.key("Return")
        self.settle()
        self.assertEqual(self.hypr.sent[-1], LA.exec_request(self.editor))
        self.window("b2", "nobody.knows")
        self.assertEqual((self.app.game_windows, self.app.game_start), ({}, None))

    def test_a_start_that_nobody_answered_waits_for_no_window(self):
        self.hypr.answer = None
        self.key("Return")
        self.settle()
        self.assertIsNone(self.app.game_start)

    def test_a_window_long_after_the_start_is_not_the_game(self):
        self.key("Return")
        self.settle()
        self.now += APP.LEARN_S + 1
        self.window("b2", "something")
        self.assertEqual((self.app.game_windows, self.app.game_start), ({}, None))


class TestHost(AppCase):
    def test_the_sheets_find_everything_they_ask_for(self):
        with open(S.__file__) as f:
            tree = ast.parse(f.read())
        asked = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                owner = node.value
                if (isinstance(owner, ast.Name) and owner.id == "host") or (
                        isinstance(owner, ast.Attribute) and owner.attr == "host"):
                    asked.add(node.attr)
        self.assertGreater(len(asked), 8)
        host = APP.Host(self.app)
        self.app.stage.picture = lambda *_a: None
        for name in sorted(asked | {"act", "worker"}):
            self.assertTrue(hasattr(host, name), name)

    def test_the_parts_have_every_method_app_calls(self):
        """Against the real classes: a renamed method would only show on a screen otherwise."""
        from moonterrace import status
        from yutupad import reader
        real = {"stage": ST.Stage, "sheets": S.Sheets, "status": status.Status, "reader": reader.Reader}
        with open(APP.__file__) as f:
            tree = ast.parse(f.read())
        seen = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                    and node.value.attr in real and isinstance(node.value.value, ast.Name)
                    and node.value.value.id == "self"):
                seen.add((node.value.attr, node.attr))
        for part, name in sorted(seen):
            if name not in ("widget", "Stage", "Sheets", "Status"):
                self.assertTrue(hasattr(real[part], name), "%s.%s" % (part, name))
        self.assertGreater(len(seen), 25)


class TestStart(AppCase):
    def setUp(self):
        super(TestStart, self).setUp()
        quiet = mock.patch.object(sys, "stderr")             # "the window manager is not known"
        quiet.start()
        self.addCleanup(quiet.stop)

    def run_app(self):
        loop = mock.MagicMock()
        self.glib.MainLoop = lambda: loop
        self.glib.unix_signal_add = lambda *_a: 1
        sock = self.bind()
        inbox = P.EarlyInbox(sock).start()
        return sock, inbox

    def test_shows_itself_only_when_no_window_is_open(self):
        for windows, shown in ((0, True), (2, False)):
            self.app = self.make()
            sock, inbox = self.run_app()
            self.hypr.windows = windows
            self.app.run(sock, inbox)
            self.assertEqual(self.win.mapped, shown)
            self.assertEqual(self.live().menu, "starting" if shown else "hidden")
            self.app.quit(0)

    def test_a_crash_that_took_it_off_the_screen_brings_it_back_over_a_window(self):
        home.update_live(self.env, mode="menu")
        for covered in (False, True):
            self.app = self.make()
            sock, inbox = self.run_app()
            self.hypr.windows = 1
            self.app.run(sock, inbox, covered)
            self.assertEqual(self.win.mapped, covered)
            self.app.quit(0)

    def test_a_hide_while_it_loads_cancels_the_return_over_a_window(self):
        for words, shown in ((("hide",), False), (("leave",), False), (("hide", "show"), True), (("show", "hide"), False)):
            home.update_live(self.env, mode="menu")
            APP.note_return(self.env, True)
            self.app = self.make()
            sock, inbox = self.run_app()
            self.hypr.windows = 1
            for word in words:
                self.assertIn(P.ask(word, 3, self.env), ("ok", "done"))
            self.app.run(sock, inbox, True)
            self.assertEqual(self.win.mapped, shown, words)
            if not shown:
                self.assertEqual((self.live().menu, APP.owes_return(self.env)), ("hidden", False), words)
            self.app.quit(0)

    def test_a_hide_while_it_loads_never_leaves_an_empty_screen(self):
        home.update_live(self.env, mode="menu")
        sock, inbox = self.run_app()
        self.assertEqual(P.ask("hide", 3, self.env), "ok")
        self.app.run(sock, inbox, True)
        self.assertTrue(self.win.mapped)
        self.app.quit(0)

    def test_the_debt_goes_when_it_is_drawn_hidden_or_ended_well(self):
        for how in ("drawn", "hidden", "ended"):
            APP.note_return(self.env, True)
            self.assertTrue(APP.owes_return(self.env))
            self.app = self.make()
            if how == "drawn":
                self.show()
            elif how == "hidden":
                self.app.live("hide")
            else:
                self.app.quit(0)
            self.assertFalse(APP.owes_return(self.env), how)
            self.app.quit(0)

    def test_a_menu_that_fails_on_the_screen_is_owed_a_return(self):
        for covering in (True, False):
            APP.note_return(self.env, False)
            home.update_live(self.env, mode="menu")
            self.app = self.make()
            if covering:
                self.show(windows=1)
            self.app.quit(1)
            self.assertEqual((APP.owes_return(self.env), self.live().covering), (covering, False))

    def test_a_request_from_the_loading_time_is_done(self):
        home.update_live(self.env, mode="desktop")
        sock, inbox = self.run_app()
        self.assertEqual(P.ask("search", 3, self.env), "ok")
        self.app.run(sock, inbox)
        self.assertEqual((self.win.mapped, self.app.context()), (True, "search"))
        self.app.quit(0)
        self.assertFalse(os.path.exists(M.socket_path(self.env)))

    def test_a_kept_request_that_fails_is_told(self):
        """Its command had its "ok" while the menu was still loading."""
        for word, told in (("show", 1), ("search", 0)):
            home.update_live(self.env, mode="desktop")
            self.app = self.make()
            self.app.stage.set_metrics = mock.Mock(side_effect=RuntimeError("x"))
            sock, inbox = self.run_app()
            self.assertEqual(P.ask(word, 3, self.env), "ok")
            with mock.patch.object(P, "notice") as notice, mock.patch("traceback.print_exc"):
                self.app.run(sock, inbox)
            self.assertEqual((notice.call_count, self.app.code), (told, 1), word)

    def test_a_menu_that_gave_up_does_nothing_more(self):
        """home.py's `show wait` is kept as a plain show too: that one must not run in a closed menu."""
        for broken in ("library", "drawing"):
            self.app = self.make()
            if broken == "library":
                self.app.tk.LS = None
            else:
                self.app.stage.set_metrics = mock.Mock(side_effect=[RuntimeError("x"), None, None])
            sock, inbox = self.run_app()
            waiting = self.client("show wait\n")
            self.assertEqual(P.ask("ping", 3, self.env), "pong")
            with mock.patch.object(P, "notice") as notice, mock.patch("traceback.print_exc"):
                self.app.run(sock, inbox)
            self.assertEqual((self.answer(waiting), notice.call_count), ("failed\n", 0), broken)
            self.assertEqual((self.app.closed, self.app.code, self.win.mapped, self.live().menu),
                             (True, 1, False, "off"), broken)
            self.assertEqual(len(self.app.timers), 0)

    def test_hidden_start_guards_the_home_button_and_counts_down(self):
        home.update_live(self.env, mode="desktop")
        sock, inbox = self.run_app()
        self.app.run(sock, inbox)
        self.assertEqual((self.win.mapped, self.app.reader.state), (False, "guarding"))
        self.assertIn("idle", self.app.timers)
        self.app.quit(0)


class TestMain(test_proto.Runtime):
    def test_a_second_copy_ends_at_once(self):
        self.bind()
        with mock.patch.object(sys, "stderr"), mock.patch.object(P, "sd_notify") as notify:
            self.assertEqual(APP.main(self.env), 0)
        notify.assert_called_once_with("READY=1", self.env)

    def test_ready_comes_before_the_toolkit_and_a_failure_leaves_nothing(self):
        order = []

        def broken():
            order.append(("toolkit", home.read_live(self.env).menu, P.ask("ping", 3, self.env)))
            raise ImportError("no toolkit here")
        with mock.patch.object(sys, "stderr"), mock.patch("signal.signal"), \
                mock.patch.object(P, "sd_notify", side_effect=lambda text, _env: order.append(text)), \
                mock.patch.object(APP, "load_layer_shell", side_effect=lambda: order.append("layer")), \
                mock.patch.object(APP, "load_toolkit", side_effect=broken):
            with self.assertRaises(ImportError):
                APP.main(self.env)
        self.assertEqual(order, ["READY=1", "layer", ("toolkit", "starting", "pong")])
        self.assertEqual(home.read_live(self.env).menu, "off")
        self.assertFalse(P.running(self.env))
        self.assertNotIn("GDK_DEBUG", self.env)

    def test_the_menu_is_told_that_it_was_on_the_screen(self):
        for menu, covering in (("shown", True), ("hidden", False)):
            APP.note_return(self.env, False)
            home.update_live(self.env, mode="menu", menu=menu, covering=covering)
            app = mock.Mock(closed=False)
            app.run.return_value = 0
            with mock.patch.object(sys, "stderr"), mock.patch("signal.signal"), mock.patch.object(P, "sd_notify"), \
                    mock.patch.object(APP, "load_layer_shell"), mock.patch.object(APP, "load_toolkit"), \
                    mock.patch.object(APP, "load_parts"), mock.patch.object(APP, "App", return_value=app):
                self.assertEqual(APP.main(self.env), 0)
            self.assertIs(app.run.call_args[0][2], covering)
            self.assertFalse(home.read_live(self.env).covering)

    def start(self, app=None, load=None):
        """One start of main(), with a stand-in for everything that needs a display."""
        with mock.patch.object(sys, "stderr"), mock.patch("signal.signal"), mock.patch.object(P, "sd_notify"), \
                mock.patch.object(APP, "load_layer_shell"), mock.patch.object(APP, "load_toolkit", side_effect=load), \
                mock.patch.object(APP, "load_parts"), mock.patch.object(APP, "App", return_value=app):
            return APP.main(self.env)

    def test_a_second_crash_before_the_first_frame_does_not_forget_the_first(self):
        home.update_live(self.env, mode="menu", menu="shown", covering=True)         # it crashed on the screen
        for _again in range(2):                                                      # ... and again while it starts
            with self.assertRaises(ImportError):
                self.start(load=ImportError)
            self.assertFalse(home.read_live(self.env).covering)
        app = mock.Mock(closed=True)
        app.run.return_value = 0
        self.assertEqual(self.start(app), 0)
        self.assertIs(app.run.call_args[0][2], True)

    def test_a_crash_while_something_opens_does_not_come_back_over_it(self):
        for how in ("crash", "error"):                       # killed, or ended with code 1, which leaves the return mark
            home.update_live(self.env, mode="menu", menu="shown", covering=how == "crash")
            APP.note_return(self.env, how == "error")
            APP.note_opening(self.env, True)
            with self.assertRaises(ImportError):             # and once more while it starts
                self.start(load=ImportError)
            for _again in range(2):
                app = mock.Mock(closed=False)
                app.run.return_value = 0
                self.assertEqual(self.start(app), 0)
                self.assertIs(app.run.call_args[0][2], False, how)
                self.assertFalse(APP.was_opening(self.env) or APP.owes_return(self.env), how)

    def test_a_first_start_that_fails_owes_nothing(self):
        home.update_live(self.env, mode="menu", menu="starting", covering=False)
        with self.assertRaises(ImportError):
            self.start(load=ImportError)
        self.assertFalse(APP.owes_return(self.env))

    def test_a_stop_while_it_loads_ends_the_debt(self):
        home.update_live(self.env, mode="menu", menu="shown", covering=True)
        handlers = {}

        def stop_now():
            self.assertTrue(APP.owes_return(self.env))
            handlers[APP.signal.SIGTERM]()
            raise ImportError("the real one does not come this far")
        with mock.patch.object(sys, "stderr"), mock.patch("signal.signal", handlers.__setitem__), \
                mock.patch.object(P, "sd_notify"), mock.patch.object(APP, "load_layer_shell"), \
                mock.patch.object(APP.os, "_exit"), mock.patch.object(APP, "load_toolkit", side_effect=stop_now):
            with self.assertRaises(ImportError):
                APP.main(self.env)
        self.assertFalse(APP.owes_return(self.env))

    def test_a_key_pressed_while_a_broken_menu_loads_is_told(self):
        def broken():
            self.assertEqual(P.ask("toggle", 3, self.env), "ok")
            raise ImportError("no toolkit here")
        with mock.patch.object(sys, "stderr"), mock.patch("signal.signal"), mock.patch.object(P, "sd_notify"), \
                mock.patch.object(APP, "load_layer_shell"), mock.patch.object(P, "notice") as notice, \
                mock.patch.object(APP, "load_toolkit", side_effect=broken):
            with self.assertRaises(ImportError):
                APP.main(self.env)
        notice.assert_called_once_with(M.TEXT_MENU_NOTICE)


if __name__ == "__main__":
    unittest.main()
