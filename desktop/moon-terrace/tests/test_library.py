"""library.py: one list from three sources, duplicates, the cache, new games, the re-read gate, the info line.
Store folders are replaced by fake source functions here (their layouts are tested in test_stores.py).
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_library.py"
"""

import datetime
import importlib
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-dock"))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import launch, library, model, stores  # noqa: E402


def G(source, runner, ref, title, played=0, **kw):
    return model.Game(model.game_key(source, runner, ref), source, runner, ref, title, played, **kw)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def entry(name, exec_line, categories="Game;", extra=""):
    return ("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nCategories=%s\n%s"
            % (name, exec_line, categories, extra))


class Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="terrace-library-")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.sys_share = os.path.join(self.tmp, "sys")
        self.env = {"HOME": self.home, "XDG_DATA_DIRS": self.sys_share, "PATH": ""}
        self.saved = (stores.SYSTEM_EXPORT_ROOT, stores.find_client_games, stores.find_launcher_games)
        stores.SYSTEM_EXPORT_ROOT = os.path.join(self.tmp, "varlib")
        self.dock = library._dock()[0]                         # the dock scans the export folders itself: same place
        self.saved_exports = self.dock.export_dirs
        self.dock.export_dirs = lambda environ=None: [os.path.dirname(d) for d in stores.extra_menu_dirs(environ)]
        self.client, self.launcher = [], []
        stores.find_client_games = lambda environ=None: list(self.client)
        stores.find_launcher_games = lambda environ=None: list(self.launcher)

    def tearDown(self):
        stores.SYSTEM_EXPORT_ROOT, stores.find_client_games, stores.find_launcher_games = self.saved
        self.dock.export_dirs = self.saved_exports
        shutil.rmtree(self.tmp, ignore_errors=True)

    def apps_dir(self):
        return os.path.join(self.home, ".local", "share", "applications")


class MenuGames(Base):

    def test_menu_dirs_add_the_export_folders_once(self):
        dirs = library.menu_dirs(self.env)
        self.assertEqual(dirs[0], self.apps_dir())
        self.assertEqual(dirs[1], os.path.join(self.sys_share, "applications"))
        for d in stores.extra_menu_dirs(self.env):
            self.assertEqual(dirs.count(d), 1)
        self.assertEqual(len(dirs), 4)

    def test_the_dock_and_the_menu_name_the_same_export_folders(self):
        stores.SYSTEM_EXPORT_ROOT = self.saved[0]              # the real one: two copies of one path must agree
        self.assertEqual([os.path.join(d, "applications") for d in self.saved_exports(self.env)],
                         stores.extra_menu_dirs(self.env))

    def test_only_shown_game_entries(self):
        a = self.apps_dir()
        write(os.path.join(a, "org.example.Chess.desktop"),
              entry("Moon Chess", "example-chess --full %U", extra="Icon=example-chess\nStartupWMClass=MoonChess\n"))
        write(os.path.join(a, "org.example.Editor.desktop"), entry("Editor", "example-edit", "Utility;"))
        write(os.path.join(a, "org.example.Hidden.desktop"), entry("Hidden", "x", extra="NoDisplay=true\n"))
        write(os.path.join(a, "org.example.Term.desktop"), entry("Term", "x", extra="Terminal=true\n"))
        write(os.path.join(a, "org.example.NoExec.desktop"), entry("No Exec", ""))
        write(os.path.join(a, "org.example.Dash.desktop"), entry("Dash", "-rf /"))
        write(os.path.join(a, "org.example.Gone.desktop"), entry("Gone", "x", extra="TryExec=not-installed-prog\n"))
        write(os.path.join(a, "-odd.desktop"), entry("Odd", "x"))
        write(os.path.join(a, "org.yutu.GameStores.desktop"), entry("Game stores", "yutu-stores window",
                                                                    "Game;Settings;"))
        write(os.path.join(a, "broken.desktop"), "\x00\xff[Desktop Entry\nName=")
        os.makedirs(os.path.join(a, "sub"))
        write(os.path.join(a, "sub", "deep.desktop"), entry("Deep", "x"))
        games = library.find_menu_games(self.env)
        self.assertEqual([(g.key, g.title, g.icon, g.window) for g in games],
                         [("menu:org.example.Chess", "Moon Chess", "example-chess", "MoonChess"),
                          ("menu:sub-deep", "Deep", "", "")])
        self.assertEqual(library.menu_exec_argv(library.find_menu_entry("org.example.Chess", self.env)[1]),
                         ["example-chess", "--full"])

    def test_every_game_found_can_be_opened(self):
        a = self.apps_dir()
        for name, line in (("Plain", "plain-game --full"), ("Quiet", "env A=1 quiet-game"),
                           ("Shell", "sh -c 'cd /x && ./game'"), ("Env", "env A=1 bash -c ./game"),
                           ("Strong", "prime-run strong-game")):
            write(os.path.join(a, "org.example.%s.desktop" % name), entry(name, line))
        games = library.find_menu_games(self.env)
        self.assertEqual(sorted(g.title for g in games), ["Plain", "Quiet"])
        for g in games:
            plan = launch.plan(model.Tile("t00000001", model.KIND_GAME, g.source, g.runner, g.ref), environ=self.env)
            self.assertEqual((plan.problem, bool(plan.argv)), ("", True), g.title)

    def test_first_folder_wins_and_exports_are_read(self):
        write(os.path.join(self.apps_dir(), "org.example.Kiln.desktop"), entry("Mine", "a"))
        write(os.path.join(self.sys_share, "applications", "org.example.Kiln.desktop"), entry("System", "b"))
        export = stores.extra_menu_dirs(self.env)[1]
        target = write(os.path.join(self.tmp, "boxed", "org.example.Boxed.desktop"), entry("Boxed", "c"))
        os.makedirs(export)
        os.symlink(target, os.path.join(export, "org.example.Boxed.desktop"))     # exports are links
        games = {g.ref: g.title for g in library.find_menu_games(self.env)}
        self.assertEqual(games, {"org.example.Kiln": "Mine", "org.example.Boxed": "Boxed"})
        self.assertEqual(library.find_menu_entry("org.example.Boxed", self.env)[0],
                         os.path.join(export, "org.example.Boxed.desktop"))

    def test_sub_folders_use_the_docks_ids(self):
        a = self.apps_dir()
        write(os.path.join(a, "sub", "chess.desktop"), entry("Sub Chess", "chess"))
        write(os.path.join(a, "sub", "inner", "go.desktop"), entry("Inner Go", "go"))
        write(os.path.join(a, "sub", "notes.desktop"), entry("Notes", "notes", "Office;"))
        write(os.path.join(a, "sub-chess.desktop"), entry("Top Chess", "top"))          # the same id: top wins
        deep = a
        for i in range(library.MAX_MENU_DEPTH + 1):
            deep = os.path.join(deep, "d%d" % i)
        write(os.path.join(deep, "far.desktop"), entry("Too Deep", "far"))
        outside = write(os.path.join(self.tmp, "elsewhere", "loop.desktop"), entry("Through A Link", "loop"))
        os.symlink(os.path.dirname(outside), os.path.join(a, "linked"))               # a link to a folder
        os.symlink(a, os.path.join(a, "sub", "back"))                                 # a loop
        games = {g.ref: g.title for g in library.find_menu_games(self.env)}
        self.assertEqual(games, {"sub-chess": "Top Chess", "sub-inner-go": "Inner Go"})
        self.assertEqual(library.find_menu_entry("sub-inner-go", self.env)[0],
                         os.path.join(a, "sub", "inner", "go.desktop"))
        self.assertEqual(library.find_menu_entry("sub-chess", self.env)[0], os.path.join(a, "sub-chess.desktop"))
        self.assertIsNone(library.find_menu_entry("linked-loop", self.env))
        self.assertIsNone(library.find_menu_entry("sub-missing", self.env))
        # the dock's own scan gives the same ids
        dock_apps = library._dock()[0]
        scanned = dock_apps.scan(self.env, dirs=[a])
        self.assertIn("sub-inner-go", scanned)
        self.assertIn("sub-chess", scanned)

    def test_find_menu_entry_rejects_odd_ids(self):
        for bad in ("../x", "-x", "", "a/b", None, "x" * 200):
            self.assertIsNone(library.find_menu_entry(bad, self.env))
        self.assertIsNone(library.find_menu_entry("org.example.Missing", self.env))

    def test_huge_entry_is_skipped(self):
        write(os.path.join(self.apps_dir(), "org.example.Big.desktop"),
              entry("Big", "x", extra="Comment=%s\n" % ("y" * model.MAX_SMALL_FILE_BYTES)))
        self.assertEqual(library.find_menu_games(self.env), [])

    def test_store_shortcuts_are_duplicates(self):
        link = " ".join(stores.launch_argv(model.SOURCE_CLIENT, "", "440", self.env))
        write(os.path.join(self.apps_dir(), "shortcut.desktop"), entry("Kiln Fortress", link))
        self.assertEqual(library.find_menu_games(self.env), [])


class OneList(Base):

    def test_dedupe_and_order(self):
        self.client = [G("client", "", "1", "Bravo", 100), G("client", "", "2", "alpha", 0)]
        self.launcher = [G("launcher", "a", "x", "Charlie", 300), G("launcher", "a", "x", "Charlie copy", 900)]
        write(os.path.join(self.apps_dir(), "org.example.Delta.desktop"), entry("Delta", "delta"))
        got = library.read_all(self.env)
        self.assertEqual([(g.key, g.title) for g in got],
                         [("launcher/a:x", "Charlie"), ("client:1", "Bravo"), ("client:2", "alpha"),
                          ("menu:org.example.Delta", "Delta")])

    def test_sort_ties_by_title_then_key(self):
        games = [G("menu", "", "b", "Same", 5), G("menu", "", "a", "same", 5), G("menu", "", "c", "Zed", 9)]
        self.assertEqual([g.ref for g in library.sort_recent(games)], ["c", "a", "b"])

    def test_limit_2000(self):
        self.client = [G("client", "", str(i), "Game %05d" % i) for i in range(2100)]
        got = library.read_all(self.env)
        self.assertEqual(len(got), model.MAX_LIBRARY_GAMES)
        self.assertEqual(got[0].title, "Game 00000")

    def test_a_failing_source_does_not_stop_the_others(self):
        def boom(environ=None):
            raise ValueError("bad data")
        stores.find_client_games = boom
        self.launcher = [G("launcher", "b", "7", "Seven")]
        self.assertEqual([g.key for g in library.read_all(self.env)], ["launcher/b:7"])

    def test_index(self):
        games = [G("client", "", "1", "One"), G("menu", "", "m", "Em")]
        self.assertEqual(library.index(games), {"client:1": games[0], "menu:m": games[1]})


class Cache(Base):

    def test_round_trip_and_file_mode(self):
        games = [G("client", "", "1", "One", 5), G("launcher", "side", "s", "Side", hint="https://a.example/x"),
                 G("menu", "", "org.example.M", "Em", icon="em", window="Em")]
        path = library.save_cache(games, self.env)
        self.assertEqual(path, model.library_cache_path(self.env))
        self.assertEqual(library.load_cache(self.env), games)
        self.assertEqual([g.never for g in library.load_cache(self.env)], [False] * 3)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["library.json"])     # no temporary file left
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["games"][0]["key"], "client:1")

    def test_never_played_is_read_back(self):
        """The menu shows the cache first: without this a new game would say "Game" until the scan is done."""
        new, known = G("client", "", "1", "One")._replace(never=True), G("client", "", "2", "Two")
        library.save_cache([new, known], self.env)
        self.assertEqual([g.never for g in library.load_cache(self.env)], [True, False])
        self.assertEqual(library.last_played_words(0, 1, never=library.load_cache(self.env)[0].never),
                         model.TEXT_NOT_PLAYED)
        path = model.library_cache_path(self.env)
        entries = [dict(new._asdict(), never=odd) for odd in (1, "true", None)]
        entries += [dict(new._asdict(), last_played=5)]                 # it was played: the flag is wrong
        for entry in entries:
            write(path, json.dumps({"version": 1, "games": [entry]}))
            self.assertEqual([g.never for g in library.load_cache(self.env)], [False], entry)

    def test_broken_cache_is_none_and_bad_entries_are_left_out(self):
        path = model.library_cache_path(self.env)
        for text in ("", "{", "[]", '{"version": 2, "games": []}', '{"version": 1, "games": {}}', "\xff" * 10):
            write(path, text)
            self.assertIsNone(library.load_cache(self.env), text)
        good = G("client", "", "1", "One")._asdict()
        bad = [dict(good, key="client:2"), dict(good, ref="../x", key="client:../x"), dict(good, title=""),
               dict(good, last_played=True), dict(good, last_played=-1), dict(good, hint="h" * 5000), "x", None,
               dict(good, source="other"), dict(good, runner="a")]
        write(path, json.dumps({"version": 1, "games": [good, good] + bad}))
        self.assertEqual(library.load_cache(self.env), [G("client", "", "1", "One")])

    def test_refresh_baseline_then_new(self):
        self.client = [G("client", "", "1", "One", 10)]
        first = library.refresh(self.env)
        self.assertTrue(first.baseline)
        self.assertEqual(first.new, ())
        self.assertEqual([g.key for g in first.games], ["client:1"])
        self.client.append(G("client", "", "2", "Two", 20))
        second = library.refresh(self.env)
        self.assertFalse(second.baseline)
        self.assertEqual([g.key for g in second.new], ["client:2"])
        self.assertEqual([g.key for g in second.games], ["client:2", "client:1"])
        third = library.refresh(self.env)
        self.assertEqual(third.new, ())

    def test_refresh_does_not_rewrite_an_unchanged_cache(self):
        self.client = [G("client", "", "1", "One")]
        library.refresh(self.env)
        path = model.library_cache_path(self.env)
        os.utime(path, (1000000, 1000000))
        library.refresh(self.env)
        self.assertEqual(os.stat(path).st_mtime, 1000000)

    def test_a_short_read_never_makes_old_games_new(self):
        first = [G("client", "", str(i), "First %d" % i) for i in range(5)]
        second = [G("client", "", str(100 + i), "Second %d" % i) for i in range(40)]
        self.client = first + second
        self.assertTrue(library.refresh(self.env).baseline)
        self.client = list(first)                       # the second library folder is not mounted yet
        short = library.refresh(self.env)
        self.assertEqual((short.new, len(short.games)), ((), 5))
        self.client = first + second                    # and now it is
        back = library.refresh(self.env)
        self.assertEqual(back.new, ())
        self.assertEqual(len(back.games), 45)

    def test_a_failing_source_never_makes_its_games_new(self):
        self.launcher = [G("launcher", "a", "x%d" % i, "L%d" % i) for i in range(12)]
        library.refresh(self.env)
        working = stores.find_launcher_games

        def boom(environ=None):
            raise ValueError("bad list")
        stores.find_launcher_games = boom
        self.assertEqual(library.refresh(self.env).games, ())
        stores.find_launcher_games = working
        again = library.refresh(self.env)
        self.assertEqual((again.new, len(again.games)), ((), 12))
        self.launcher.append(G("launcher", "a", "fresh", "Fresh"))
        self.assertEqual([g.key for g in library.refresh(self.env).new], ["launcher/a:fresh"])

    def test_gone_keys_are_kept_bounded_and_checked(self):
        path = model.library_cache_path(self.env)
        many = ["client:%d" % i for i in range(library.MAX_GONE + 50)]
        write(path, json.dumps({"version": 1, "games": [], "gone": ["../x", 5, None, "client:a b", "other:1"] + many}))
        self.client = [G("client", "", "1", "One")]
        self.assertEqual(library.refresh(self.env).new, ())             # client:1 was seen before
        with open(path, encoding="utf-8") as f:
            gone = json.load(f)["gone"]
        self.assertEqual(len(gone), library.MAX_GONE - 1)                   # read at most MAX_GONE; one came back
        self.assertEqual(gone[:2] + gone[-1:], ["client:0", "client:2", "client:%d" % (library.MAX_GONE - 1)])
        self.assertNotIn("client:1", gone)
        self.assertEqual(library.MAX_GONE, 2 * model.MAX_LIBRARY_GAMES)

    def test_wiped_cache_floods_nothing(self):
        self.client = [G("client", "", str(i), "G%d" % i) for i in range(30)]
        library.refresh(self.env)
        os.unlink(model.library_cache_path(self.env))
        again = library.refresh(self.env)
        self.assertTrue(again.baseline)
        self.assertEqual(again.new, ())


class Gate(unittest.TestCase):

    def record(self, ref):
        return "/fake/" + stores.CLIENT_MANIFEST_NAME % ref

    def test_only_create_and_move_of_unknown_records(self):
        gate = library.ReadGate()
        self.assertFalse(gate.want("changed", self.record("5"), set(), 0.0))
        self.assertFalse(gate.want("deleted", self.record("5"), set(), 0.0))
        self.assertFalse(gate.want("created", "/fake/notes.txt", set(), 0.0))
        self.assertFalse(gate.want("created", self.record("5"), {"client:5"}, 0.0))
        self.assertTrue(gate.want("moved", self.record("5"), set(), 0.0))

    def test_one_reread_per_10_seconds(self):
        gate = library.ReadGate()
        self.assertEqual(model.REREAD_MIN_S, 10.0)
        self.assertTrue(gate.want("created", self.record("1"), set(), 100.0))
        self.assertFalse(gate.want("created", self.record("2"), set(), 109.9))
        self.assertTrue(gate.want("created", self.record("2"), set(), 110.0))

    def test_100_rewrites_cause_at_most_one_reread(self):
        gate = library.ReadGate()
        hits = sum(1 for i in range(100) for ev in ("created", "moved", "changed")
                   if gate.want(ev, self.record("9"), set(), i * 7.0))
        self.assertEqual(hits, 1)


class Words(unittest.TestCase):

    def at(self, days_ago, now):
        d = datetime.date.fromtimestamp(now) - datetime.timedelta(days=days_ago)
        return int(time.mktime((d.year, d.month, d.day, 12, 0, 0, 0, 0, -1)))

    def test_last_played_words(self):
        now = int(time.mktime((2026, 12, 20, 18, 0, 0, 0, 0, -1)))
        cases = {0: "Last played today", 1: "Last played yesterday", 2: "Last played 2 days ago",
                 13: "Last played 13 days ago", 14: "Last played 2 weeks ago", 62: "Last played 8 weeks ago",
                 63: "Last played 2 months ago", 200: "Last played 6 months ago", 364: "Last played 11 months ago",
                 365: "Last played over a year ago", 4000: "Last played over a year ago"}
        for days, words in cases.items():
            self.assertEqual(library.last_played_words(self.at(days, now), now), words, days)
        for unknown in (0, None):                      # only the store can say that it was never played
            self.assertEqual(library.last_played_words(unknown, now), "Game")
            self.assertEqual(library.last_played_words(unknown, now, never=True), "Not played yet")
        self.assertEqual(library.last_played_words(now + 3600, now), "Last played today")


class Imports(unittest.TestCase):

    def test_imports_without_gtk_or_the_dock(self):
        names = ("gi", "cairo", "yutudock", "yutudock.apps", "yutudock.launch", "moonterrace.library")
        saved = {n: sys.modules.get(n) for n in names}
        try:
            for n in names[:5]:
                sys.modules[n] = None        # any import of these now fails
            sys.modules.pop("moonterrace.library", None)
            mod = importlib.import_module("moonterrace.library")
            self.assertEqual(mod.find_menu_games({"HOME": "/nonexistent-home"}), [])
            self.assertIsNone(mod.find_menu_entry("org.example.X", {"HOME": "/nonexistent-home"}))
        finally:
            for n, m in saved.items():
                if m is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = m
            import moonterrace
            moonterrace.library = sys.modules["moonterrace.library"]


if __name__ == "__main__":
    unittest.main()
