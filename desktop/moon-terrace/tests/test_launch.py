"""Opening a tile (design 5.6, 3.6; 12.1 "Launch" and "Imports"): the store link is never wrapped, menu-entry games
become yutu-game plus arguments, no shell anywhere, only a tile id reaches the compositor, the `run` helper and the
"Starting" card's watch. Fake stores, fake menu entries, fake processes and temporary folders only: no program is
started and no socket is opened.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_launch.py"
"""

import ast
import importlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)

from moonterrace import launch as LA  # noqa: E402
from moonterrace import links as L  # noqa: E402
from moonterrace import model as M  # noqa: E402

NOW = 1766200000
SHELLS = ("sh", "bash", "dash", "zsh", "fish")
REQUEST = 'dispatch hl.dsp.exec_cmd("yutu-terrace run %s")'  # brandlint: ok (the compositor's function name)


class FakeStores(object):
    """Stands in for stores.py with the contract's signatures."""

    def __init__(self, argv=("store-client", "store://run/440"), windows=("Store_Game_440", "Big Game*")):
        self.argv = argv
        self.windows = windows
        self.calls = []

    def launch_argv(self, source, runner, ref, environ=None):
        self.calls.append((source, runner, ref))
        if source == M.SOURCE_MENU or not M.valid_ref(source, runner, ref):
            return None
        return self.argv

    def expected_windows(self, source, runner, ref):
        return self.windows


class FakeLibrary(object):
    """Stands in for library.py: find_menu_entry and menu_exec_argv."""

    def __init__(self, entries):
        self.entries = entries

    def find_menu_entry(self, app_id, environ=None):
        if app_id in self.entries:
            return ("/apps/%s.desktop" % app_id, self.entries[app_id])
        return None

    def menu_exec_argv(self, entry, path=""):
        text = entry.get("Exec", "")
        words = [w for w in text.split() if not w.startswith("%")]
        return words or None


class FakeProc(object):
    def __init__(self, status=None):
        self.status = status
        self.pid = 4242
        self.waited = []

    def wait(self, timeout=None):
        self.waited.append(timeout)
        if self.status is None:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.status


def tile(kind, ref="", source="", runner="", argv=(), tid="t00000001", **kw):
    return M.Tile(tid, kind, source, runner, ref, tuple(argv), **kw)


class Patched(unittest.TestCase):
    def setUp(self):
        self.stores = FakeStores()
        self.library = FakeLibrary({
            "org.example.Racer": {"Name": "Racer", "Exec": "racer-bin --fast %U", "StartupWMClass": "RacerWin",
                                  "Path": "/"},
            "org.example.Wrapped": {"Name": "Wrapped", "Exec": "yutu-game wrapped-bin"},
            "org.example.Dash": {"Name": "Dash", "Exec": "-h"},
            "org.example.Empty": {"Name": "Empty", "Exec": "%U"},
        })
        p1 = mock.patch.object(LA, "_stores", lambda: self.stores)
        p2 = mock.patch.object(LA, "_library", lambda: self.library)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)


class StoreGames(Patched):
    def test_store_link_is_never_wrapped(self):
        for source, runner in (("client", ""), ("launcher", "a"), ("launcher", "side")):
            p = LA.plan(tile("game", "440", source, runner))
            self.assertEqual(p.argv, ("store-client", "store://run/440"))
            self.assertNotIn("yutu-game", p.argv)
            self.assertEqual(p.timeout_s, 45.0)
            self.assertTrue(p.card)
            self.assertEqual(p.expect, ("store_game_440", "big game*"))
            self.assertEqual(p.problem, "")

    def test_a_store_argv_that_wraps_or_uses_a_shell_is_refused(self):
        for bad in (("yutu-game", "store-client", "x"), ("/usr/bin/yutu-game", "x"), ("sh", "-c", "x"),
                    ("/bin/bash", "-c", "x"), ("prime-run", "store-client"), ("-x",), (), None, "store-client run",
                    ("ok", 5)):
            self.stores.argv = bad
            p = LA.plan(tile("game", "440", "client"))
            self.assertEqual(p.argv, (), bad)
            self.assertTrue(p.problem)

    def test_bad_ids_never_reach_the_store(self):
        p = LA.plan(tile("game", "4 4", "client"))
        self.assertEqual(p.argv, ())
        self.assertEqual(self.stores.calls, [])

    def test_odd_window_classes_are_cleaned(self):
        self.stores.windows = ["Ok", 5, "", "a,b", "x" * 300, "OK"] + ["w%d" % i for i in range(40)]
        p = LA.plan(tile("game", "1", "client"))
        self.assertEqual(p.expect[0], "ok")
        self.assertEqual(len(p.expect), LA.MAX_EXPECT)
        self.assertNotIn("a,b", p.expect)


class MenuGames(Patched):
    def test_menu_game_becomes_yutu_game_plus_arguments(self):
        p = LA.plan(tile("game", "org.example.Racer", "menu"))
        self.assertEqual(p.argv, ("yutu-game", "racer-bin", "--fast"))
        self.assertEqual(p.timeout_s, 45.0)
        self.assertEqual(p.expect, ("racerwin",))
        self.assertEqual(p.title, "Racer")
        self.assertEqual(self.stores.calls, [])

    def test_given_entry_and_game_window(self):
        g = M.Game("menu:org.example.X", "menu", "", "org.example.X", "Xgame", window="XWin")
        p = LA.plan(tile("game", "org.example.X", "menu"), game=g, entry={"Exec": "x-bin"})
        self.assertEqual(p.argv, ("yutu-game", "x-bin"))
        self.assertEqual(p.expect, ("xwin",))
        self.assertEqual(p.title, "Xgame")

    def test_not_wrapped_twice(self):
        p = LA.plan(tile("game", "org.example.Wrapped", "menu"))
        self.assertEqual(p.argv, ("yutu-game", "wrapped-bin"))

    def test_gone_or_unsafe_entries(self):
        for ref in ("org.example.Missing", "org.example.Dash", "org.example.Empty"):
            p = LA.plan(tile("game", ref, "menu"))
            self.assertEqual(p.argv, (), ref)
            self.assertTrue(p.problem)

    def test_a_shell_line_in_the_entry_is_refused_and_said_so(self):
        """5.6 "never a shell line", 12.1 "no shell anywhere": refused, with a true reason (not "gone"), and no
        wrapper such as env lets one through."""
        shell_lines = ("sh -c start", "/bin/bash -lc start", "env A=1 sh -c start", "env -i A=1 B=2 bash x.sh",
                       "env -u HOME -- C=3 zsh -c start", "env -S start", "env --split-string=a",
                       "yutu-game sh -c start", "yutu-game env A=1 dash -c start", "nice -n 5 bash -c start",
                       "/usr/bin/env fish", "busybox sh")
        for i, line in enumerate(shell_lines):
            self.library.entries["org.example.S%d" % i] = {"Name": "Shell", "Exec": line}
            p = LA.plan(tile("game", "org.example.S%d" % i, "menu"))
            self.assertEqual(p.argv, (), line)
            self.assertEqual(p.problem, LA.REASON_SHELL, line)
        self.library.entries["org.example.P"] = {"Name": "Card", "Exec": "env A=1 prime-run game-bin"}
        p = LA.plan(tile("game", "org.example.P", "menu"))
        self.assertEqual((p.argv, p.problem), ((), LA.REASON_WRAPPER))
        self.assertEqual(LA.plan(tile("game", "org.example.Missing", "menu")).problem, LA.REASON_GONE)

    def test_env_and_plain_programs_still_start(self):
        """Settings through env are fine; a word that merely names a shell is not a shell line."""
        for i, (line, want) in enumerate((
                ("env A=1 game-bin --fast", ("yutu-game", "env", "A=1", "game-bin", "--fast")),
                ("game-bin --level fish", ("yutu-game", "game-bin", "--level", "fish")),
                ("game-bin --mode sh --c", ("yutu-game", "game-bin", "--mode", "sh", "--c")))):
            self.library.entries["org.example.G%d" % i] = {"Name": "Game", "Exec": line}
            p = LA.plan(tile("game", "org.example.G%d" % i, "menu"))
            self.assertEqual((p.argv, p.problem), (want, ""), line)
        self.library.entries["org.example.E"] = {"Name": "Empty env", "Exec": "env A=1"}
        self.assertEqual(LA.plan(tile("game", "org.example.E", "menu")).problem, LA.REASON_GONE)


class OtherKinds(Patched):
    def test_app(self):
        p = LA.plan(tile("app", "org.example.Files"))
        self.assertEqual(p.argv, ("yutu-dock", "open", "org.example.Files"))
        self.assertEqual((p.timeout_s, p.card, p.expect), (8.0, True, ()))

    def test_place(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            p = LA.plan(tile("place", d))
            self.assertEqual(p.argv, ("gio", "open", d))
            self.assertEqual(p.timeout_s, 8.0)
            gone = LA.plan(tile("place", os.path.join(d, "gone")))
            self.assertEqual(gone.argv, ())
            self.assertEqual(gone.problem, LA.REASON_GONE)

    def test_actions_have_no_card(self):
        p = LA.plan(tile("action", "desktop"))
        self.assertEqual(p.argv, ("moonmirror", "home", "desktop"))
        self.assertFalse(p.card)
        self.assertEqual(LA.plan(tile("action", "game-mode"), game_active=True).argv, ("moonmirror", "game", "off"))
        self.assertEqual(LA.plan(tile("action", "game-mode")).argv, ("moonmirror", "game", "on"))

    def test_broken_and_later_kinds(self):
        cases = [tile("web", "https://example.org/"), tile("command", argv=("tool",)),
                 tile("hologram", raw={"kind": "hologram"}), tile("app", "../x"), tile("place", "relative"),
                 tile("action", "format-disk")]
        for t in cases:
            p = LA.plan(t)
            self.assertEqual(p.argv, (), t)
            self.assertTrue(p.problem)

    def test_plan_target(self):
        self.assertEqual(LA.plan_target("@sleep").argv, ("systemctl", "suspend"))
        self.assertEqual(LA.plan_target("@shutdown").argv, ("systemctl", "poweroff"))
        self.assertEqual(LA.plan_target("@desktop").title, "Desktop")
        self.assertFalse(LA.plan_target("@desktop").card)
        self.assertEqual(LA.plan_target("@game-mode", game_active=True).argv[-1], "off")
        for bad in ("@nope", "t00000001", "", None, "@", "@@sleep"):
            self.assertEqual(LA.plan_target(bad).argv, ())


class NoShell(unittest.TestCase):
    SOURCES = ("launch.py", "actions.py", "links.py")

    def test_no_shell_eval_or_exec_in_the_source(self):
        for name in self.SOURCES:
            path = os.path.join(LIB, "moonterrace", name)
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.keyword) and node.arg == "shell":
                    self.fail("%s: shell= keyword" % name)
                if isinstance(node, ast.Call):
                    fn = node.func
                    if isinstance(fn, ast.Name) and fn.id in ("eval", "exec", "compile"):
                        self.fail("%s: %s()" % (name, fn.id))
                    if isinstance(fn, ast.Attribute) and fn.attr in ("system", "popen", "spawnl", "execl",
                                                                       "getoutput", "getstatusoutput"):
                        self.fail("%s: .%s()" % (name, fn.attr))

    def test_default_spawn_passes_a_list(self):
        seen = {}

        def fake_popen(args, **kw):
            seen["args"] = args
            seen["kw"] = kw
            return FakeProc()

        with mock.patch.object(subprocess, "Popen", fake_popen):
            LA.spawn_default(("racer-bin", "--a b; rm -rf /"), None)
        self.assertEqual(seen["args"], ["racer-bin", "--a b; rm -rf /"])
        self.assertNotIn("shell", seen["kw"])
        self.assertTrue(seen["kw"]["start_new_session"])
        for key in ("stdin", "stdout", "stderr"):
            self.assertEqual(seen["kw"][key], subprocess.DEVNULL)

    def test_no_plan_starts_with_a_shell(self):
        stores = FakeStores()
        with mock.patch.object(LA, "_stores", lambda: stores):
            plans = [LA.plan(tile("action", n)) for n in M.ACTION_NAMES if n not in M.RETIRED_ACTIONS]
            retired = [LA.plan(tile("action", n)) for n in M.RETIRED_ACTIONS]
            plans += [LA.plan_target("@" + n) for n in M.POWER_ACTIONS]
            plans.append(LA.plan(tile("game", "1", "client")))
        for p in plans:
            self.assertTrue(p.argv)
            self.assertNotIn(os.path.basename(p.argv[0]), SHELLS)
            self.assertNotIn("-c", p.argv[:2])
        self.assertEqual([(p.argv, p.problem) for p in retired], [((), LA.REASON_TALK)])


class Compositor(unittest.TestCase):
    def test_only_a_tile_id_reaches_the_compositor(self):
        self.assertEqual(LA.exec_request("t1a2b3c4d"), REQUEST % "t1a2b3c4d")
        self.assertEqual(LA.exec_request("@desktop"), REQUEST % "@desktop")
        for bad in ("t1; rm -rf ~", 't1")', "../t1", "/usr/bin/x", "-h", "--help", "", None, "a b", "@nope",
                    "x" * 33, "t1\n", "$(x)", "`x`", "store-client store://run/440"):
            with self.assertRaises(ValueError):
                LA.exec_request(bad)

    def test_request_carries_nothing_but_the_id(self):
        line = LA.exec_request("t00000abc")
        inner = line.split('"')[1]
        self.assertEqual(inner.split(), ["yutu-terrace", "run", "t00000abc"])


class RunHelper(Patched):
    def setUp(self):
        Patched.setUp(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = os.path.join(self.tmp.name, "home")
        run = os.path.join(self.tmp.name, "run")
        os.makedirs(home)
        os.makedirs(run)
        self.env = {"HOME": home, "XDG_RUNTIME_DIR": run}
        doc = L.empty_doc()
        doc, self.game = L.add(doc, M.LinkSpec("game", "client", "", "440"), NOW)
        doc, self.menu = L.add(doc, M.LinkSpec("game", "menu", "", "org.example.Racer"), NOW)
        doc, self.mode = L.add(doc, M.LinkSpec("action", ref="game-mode"), NOW)
        doc, self.gone = L.add(doc, M.LinkSpec("place", ref="/no/such/folder/here"), NOW)
        L.save(doc, self.env)
        self.started = []
        self.sent = []
        self.proc = FakeProc()
        quiet = mock.patch.object(sys, "stderr", io.StringIO())     # run_tile's own messages for a person
        quiet.start()
        self.addCleanup(quiet.stop)

    def spawn(self, argv, cwd=None):
        self.started.append((tuple(argv), cwd))
        return self.proc

    def send(self, tid, reason):
        self.sent.append((tid, reason))
        return True

    def run_it(self, target, now=NOW + 100):
        return LA.run_tile(target, self.env, spawn=self.spawn, send=self.send, now=now)

    def test_started_and_noted(self):
        self.assertEqual(self.run_it(self.game), 0)
        self.assertEqual(self.started, [(("store-client", "store://run/440"), None)])
        self.assertEqual(self.proc.waited, [M.RUN_WAIT_S])
        doc = L.load(self.env)[0]
        self.assertEqual(doc.tiles[self.game].opened, NOW + 100)
        self.assertEqual(self.sent, [])

    def test_menu_game_runs_in_its_folder(self):
        self.assertEqual(self.run_it(self.menu), 0)
        self.assertEqual(self.started, [(("yutu-game", "racer-bin", "--fast"), "/")])

    def test_handed_to_a_running_copy(self):
        self.proc = FakeProc(0)
        self.assertEqual(self.run_it(self.game), 0)
        self.assertEqual(self.sent, [])

    def test_early_failure_is_reported(self):
        self.proc = FakeProc(127)
        self.assertEqual(self.run_it(self.game), 1)
        self.assertEqual(self.sent, [(self.game, LA.REASON_MISSING)])
        self.proc = FakeProc(3)
        self.run_it(self.game)
        self.assertEqual(self.sent[-1][1], LA.REASON_ENDED)
        self.assertNotIn("3", self.sent[-1][1])                      # the code goes to the log only
        self.proc = FakeProc(-9)
        self.run_it(self.game)
        self.assertEqual(self.sent[-1][1], LA.REASON_STOPPED)

    def test_start_error(self):
        def boom(argv, cwd=None):
            raise FileNotFoundError(2, "no such file")
        self.assertEqual(LA.run_tile(self.game, self.env, spawn=boom, send=self.send), 1)
        self.assertEqual(self.sent, [(self.game, LA.REASON_MISSING)])

    def test_the_systems_own_words_go_to_the_log_only(self):
        def boom(argv, cwd=None):
            raise OSError(8, "Exec format error", "/x/game")
        self.assertEqual(LA.run_tile(self.game, self.env, spawn=boom, send=self.send), 1)
        self.assertEqual(self.sent, [(self.game, LA.REASON_NOT_RUN)])

    def test_only_what_started_was_played(self):
        def tile_now():
            return L.load(self.env)[0].tiles[self.game]
        L.edit(lambda doc: doc._replace(tiles=dict(doc.tiles, **{self.game: doc.tiles[self.game]._replace(
            new=True, opened=0)})), self.env)
        self.proc = FakeProc(1)
        self.assertEqual(self.run_it(self.game), 1)
        self.assertEqual((tile_now().opened, tile_now().new), (0, True))
        self.proc = FakeProc(None)
        self.assertEqual(self.run_it(self.game), 0)
        self.assertEqual((tile_now().opened > 0, tile_now().new), (True, False))

    def test_broken_or_unknown_tiles_start_nothing(self):
        self.assertEqual(self.run_it(self.gone), 1)
        self.assertEqual(self.run_it("t0000beef"), 1)
        self.assertEqual(self.started, [])
        self.assertEqual([s[0] for s in self.sent], [self.gone, "t0000beef"])

    def test_bad_targets(self):
        for bad in ("../x", "-h", "", "a b", None, "@nope"):
            self.assertEqual(self.run_it(bad), 2)
        self.assertEqual(self.started, [])
        self.assertEqual(self.sent, [])

    def test_a_tile_written_as_dash_x_still_opens(self):
        """A hand-written tile "-x" loads under a new id that the compositor request and `run` both take."""
        data = L.to_json(L.load(self.env)[0])
        data["rows"][1]["tiles"].append("-x")
        data["tiles"]["-x"] = {"kind": "action", "ref": "desktop"}
        with open(M.tile_file_path(self.env), "w") as f:
            json.dump(data, f)
        doc = L.load(self.env)[0]
        tid = doc.rows[1].tiles[-1]
        self.assertNotEqual(tid, "-x")
        self.assertEqual(LA.exec_request(tid), REQUEST % tid)
        self.assertEqual(self.run_it(tid), 0)
        self.assertEqual(self.started, [(("moonmirror", "home", "desktop"), None)])
        self.assertEqual(self.run_it("-x"), 2)

    def test_a_shell_line_entry_is_reported_not_started(self):
        self.library.entries["org.example.Racer"] = {"Name": "Racer", "Exec": "env A=1 sh -c racer-bin"}
        self.assertEqual(self.run_it(self.menu), 1)
        self.assertEqual(self.started, [])
        self.assertEqual(self.sent, [(self.menu, LA.REASON_SHELL)])

    def test_menu_items_by_name(self):
        self.assertEqual(self.run_it("@sleep"), 0)
        self.assertEqual(self.started, [(("systemctl", "suspend"), None)])
        self.proc = FakeProc(1)
        self.assertEqual(self.run_it("@desktop"), 1)
        self.assertEqual(self.run_it("@shutdown"), 1)
        self.assertEqual(self.sent, [("@desktop", LA.REASON_ENDED), ("@shutdown", LA.REASON_REFUSED)])

    def write_game_state(self, data, mode="w"):
        folder = os.path.join(self.env["XDG_RUNTIME_DIR"], "moonmirror")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "game.json"), mode) as f:
            f.write(data)

    def test_game_mode_follows_game_json(self):
        self.write_game_state(json.dumps({"active": True, "holders": {"manual": 1}}))
        self.run_it(self.mode)
        self.assertEqual(self.started[-1][0], ("moonmirror", "game", "off"))
        for bad in ('{"active": "yes"}', "[true]", "{", "\x00\xff"):
            self.write_game_state(bad)
            self.run_it(self.mode)
            self.assertEqual(self.started[-1][0], ("moonmirror", "game", "on"), bad)

    def test_huge_game_json_reads_as_off(self):
        self.write_game_state('{"active": true, "pad": "' + "x" * (M.MAX_SMALL_FILE_BYTES + 1) + '"}')
        self.assertFalse(LA.read_game_active(self.env))

    def test_no_tile_file(self):
        for path in (M.tile_file_path(self.env), M.tile_file_path(self.env) + ".bak"):
            if os.path.exists(path):
                os.remove(path)
        self.assertEqual(self.run_it(self.game), 1)


class FailedLine(unittest.TestCase):
    def test_line_fits_the_socket(self):
        line = LA.failed_request("t00000001", "\U0001F600" * 400 + "\nsecond line")
        self.assertTrue(line.startswith("failed t00000001 "))
        self.assertLessEqual(len((line + "\n").encode("utf-8")), M.MAX_REQUEST_BYTES)
        self.assertNotIn("\n", line)

    def test_reason_is_one_short_line(self):
        r = LA.clean_reason("a\tb\n\x1b[31mc" + "x" * 500)
        self.assertLessEqual(len(r), LA.MAX_REASON)
        self.assertNotIn("\n", r)
        self.assertNotIn("\x1b", r)

    def test_a_failure_reaches_the_menu_over_its_socket(self):
        """Tiles, and the built-in targets as well: without them "Shut down" that fails would fail in silence."""
        with tempfile.TemporaryDirectory() as folder:
            env = {"XDG_RUNTIME_DIR": folder}
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(server.close)
            server.settimeout(2)                                           # so the thread ends by itself
            server.bind(M.socket_path(env))
            server.listen(1)

            def answer(got):
                try:
                    one, _where = server.accept()
                    with one:
                        one.settimeout(5)
                        got.append(one.recv(M.MAX_REQUEST_BYTES))
                        one.sendall(b"ok\n")
                except OSError:
                    pass
            for target in ("t00000001", "@" + M.POWER_SHUTDOWN, "@" + M.POWER_SLEEP, "@" + M.ACTION_QUICK):
                got = []
                thread = threading.Thread(target=answer, args=(got,))
                thread.start()
                sent = LA.send_failed(target, "It did not start", env, timeout=5)
                thread.join(8)
                self.assertTrue(sent, target)
                self.assertEqual(got, [("failed %s It did not start\n" % target).encode()])
            self.assertFalse(LA.send_failed("@format-the-drive", "x", env))

    def test_no_runtime_folder_sends_nothing(self):
        self.assertFalse(LA.send_failed("t00000001", "x", {"HOME": "/nowhere"}))
        self.assertFalse(LA.send_failed("../bad", "x", {"XDG_RUNTIME_DIR": "/nowhere"}))


class Watch(unittest.TestCase):
    def game_plan(self, expect=("racerwin",)):
        return M.LaunchPlan("t1", "Racer", ("yutu-game", "racer"), M.START_GAME_S, expect, True)

    def test_seen_when_the_window_opens(self):
        w = LA.StartWatch(self.game_plan(), 100.0)
        self.assertEqual(w.state, LA.WATCH_WAITING)
        self.assertEqual(w.feed("activewindow>>racerwin,Racer", 101), "waiting")
        self.assertEqual(w.feed("openwindow>>55aa,1,otherwin,Other", 102), "waiting")
        self.assertEqual(w.feed("openwindow>>55ab,1,RacerWin,Racer, the game", 103), "seen")
        self.assertEqual(w.feed("openwindow>>55ab,1,x,y", 104), "seen")

    def test_prefix_and_any(self):
        w = LA.StartWatch(self.game_plan(("big game*",)), 0)
        self.assertEqual(w.feed("openwindow>>1,1,Big Game 2,t", 1), "seen")
        app = M.LaunchPlan("t2", "Files", ("yutu-dock", "open", "org.example.Files"), M.START_APP_S, (), True)
        w = LA.StartWatch(app, 0)
        self.assertEqual(w.feed("openwindow>>1,1,anything,t", 1), "seen")

    def test_time_limits_45_and_8(self):
        w = LA.StartWatch(self.game_plan(), 100.0)
        self.assertFalse(w.expired(144.9))
        self.assertAlmostEqual(w.remaining(130.0), 15.0)
        self.assertTrue(w.expired(145.0))
        self.assertEqual(w.state, LA.WATCH_TIMEOUT)
        self.assertEqual(w.feed("openwindow>>1,1,racerwin,t", 146), "timeout")
        app = M.LaunchPlan("t2", "Files", ("yutu-dock", "open", "x"), M.START_APP_S, (), True)
        w = LA.StartWatch(app, 0.0)
        self.assertFalse(w.expired(7.9))
        self.assertEqual(w.feed("openwindow>>1,1,x,t", 8.0), "timeout")

    def test_fail_and_broken_plans(self):
        w = LA.StartWatch(self.game_plan(), 0)
        self.assertEqual(w.fail("It closed\nwith an error."), "failed")
        self.assertEqual(w.reason, "It closed with an error.")
        self.assertEqual(w.feed("openwindow>>1,1,racerwin,t", 1), "failed")
        broken = M.LaunchPlan("t3", "Gone", (), problem=LA.REASON_GONE)
        self.assertEqual(LA.StartWatch(broken, 0).state, "failed")

    def test_hostile_event_lines(self):
        w = LA.StartWatch(self.game_plan(()), 0)
        for line in (None, b"openwindow>>1,1,a,b", "openwindow>>", "openwindow>>1", "x" * 10000,
                     "openwindow>>1,1,a" + "b" * LA.MAX_EVENT_LINE):
            self.assertEqual(w.feed(line, 1), "waiting", line if not isinstance(line, str) else line[:30])


class Imports(unittest.TestCase):
    def test_pure_modules_import_without_gtk(self):
        blocked = ("gi", "cairo", "Gtk", "GLib")

        class Blocker(object):
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in blocked:
                    raise ImportError("blocked for the test: %s" % name)
                return None

            find_module = None

        names = ("moonterrace.model", "moonterrace.links", "moonterrace.actions", "moonterrace.launch")
        saved = dict((n, sys.modules.get(n)) for n in names + blocked)
        saved_attrs = {}
        pkg = sys.modules["moonterrace"]
        for n in names:
            saved_attrs[n] = getattr(pkg, n.split(".")[1], None)
        blocker = Blocker()
        sys.meta_path.insert(0, blocker)
        try:
            for n in names + blocked:
                sys.modules.pop(n, None)
            for n in names:
                mod = importlib.import_module(n)
                self.assertTrue(hasattr(mod, "__file__"))
            for n in blocked:
                self.assertNotIn(n, sys.modules)
        finally:
            sys.meta_path.remove(blocker)
            for n, mod in saved.items():
                if mod is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = mod
            for n, mod in saved_attrs.items():
                if mod is not None:
                    setattr(pkg, n.split(".")[1], mod)


if __name__ == "__main__":
    unittest.main()
