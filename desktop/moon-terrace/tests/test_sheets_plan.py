"""The sheets (design 3.2 to 3.6, 4.1 to 4.3; CONTRACT.md 10.3). No toolkit: the rows, the words and what a press does
are plain Python, and the widgets are checked against the stand-in toolkit of test_status.py.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_sheets_plan.py"
     python3 desktop/moon-terrace/tests/test_sheets_plan.py --api     prints every toolkit call the sheets make
"""

import os
import struct
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import test_status as T  # noqa: E402  (its path set-up and its stand-in toolkit)
from moonterrace import launch  # noqa: E402
from moonterrace import layout as L  # noqa: E402
from moonterrace import links  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import sheets as S  # noqa: E402
from quickmoon import icons as I  # noqa: E402
from yutudock import apps as D  # noqa: E402
from yutupad import glyphs as G  # noqa: E402
from yutupad import keys as K  # noqa: E402

SIZES = ((1920, 1080), (1280, 800), (1366, 768), (2560, 1440), (3440, 1440), (640, 480))


def game(ref, title, source="client", runner="", last=0):
    return M.Game(M.game_key(source, runner, ref), source, runner, ref, title, last)


def app(app_id, name, **more):
    return D.App(app_id, dict({"Name": name, "Exec": "true", "Type": "Application"}, **more))


GAMES = {g.key: g for g in (game("1", "Tin Comet Rally", last=50), game("2", "Salt Road Couriers", last=90),
                            game("3", "Copper Orchard"), game("org.x.Kiln", "The Ninth Kiln", "menu"))}
APPS = {a.id: a for a in (app("org.x.Files", "Files", Keywords="folder;", Icon="files"),
                          app("org.x.Terminal", "Terminal"), app("org.x.Notes", "Notes"),
                          app("org.x.Hidden", "Hidden one", NoDisplay="true"),
                          app("org.x.Kiln", "The Ninth Kiln", Categories="Game;"))}


def spec(text):
    return M.parse_link_spec(text)


def doc(*specs):
    d = links.empty_doc()
    for s in specs:
        d, _tid = links.add(d, spec(s), 100)
    return d


def everything(_program):
    return "/usr/bin/x"


def nothing(_program):
    return None


class Host(object):
    """app.py's side: it notes every call and changes `doc` the way the real one does."""

    def __init__(self, d=None):
        self.doc = d if d is not None else doc("game:client:1", "app:org.x.Files", "action:desktop")
        self.games, self.apps, self.has_keyboard = dict(GAMES), dict(APPS), True
        self.has_store, self.problems = True, {}
        self.calls = []

    def problem(self, tile_id):
        return self.problems.get(tile_id, "")

    def __getattr__(self, name):
        if name not in ("open", "open_spec", "link", "unlink", "undo", "rename", "set_picture", "start_move", "run",
                        "retry", "keep_waiting", "sheet_closed", "picture"):
            raise AttributeError(name)               # a call the contract does not name is a fault
        return lambda *a: self.calls.append((name,) + a)

    def said(self):
        """The calls that matter; the sheet closing first is checked on its own."""
        return [c for c in self.calls if c[0] not in ("sheet_closed", "picture")]


def tile_id(d, text):
    return links.find(d, spec(text))


# ---------------------------------------------------------------- pure

class LinkSheetRows(unittest.TestCase):
    def rows(self, tab, d=None, which=everything, env=None):
        return S.link_rows(tab, GAMES, APPS, d or doc(), env or {"HOME": "/nowhere"}, which)

    def test_games_last_played_first(self):
        rows = self.rows(M.TAB_GAMES)
        self.assertEqual([r.title for r in rows], ["Salt Road Couriers", "Tin Comet Rally", "Copper Orchard",
                                                   "The Ninth Kiln"])
        self.assertEqual({r.kind_word for r in rows}, {"Game"})
        self.assertEqual(rows[0].spec, spec("game:client:2"))

    def test_games_with_the_same_title_say_where_they_are_from(self):
        twin = M.Game("launcher/a:comet", M.SOURCE_LAUNCHER, "a", "comet", "Tin Comet Rally")
        games = dict(GAMES, **{twin.key: twin})
        want = {"client:1": "Game, from the game store app", twin.key: "Game, from the game launcher"}
        env = {"HOME": "/nowhere"}
        rows = S.link_rows(M.TAB_GAMES, games, APPS, doc(), env, everything)
        self.assertEqual({M.link_spec(r.spec)[5:]: r.kind_word for r in rows if r.title == "Tin Comet Rally"}, want)
        self.assertEqual({r.kind_word for r in rows if r.title != "Tin Comet Rally"}, {"Game"})
        for d in (doc(), doc("game:client:1", "game:launcher/a:comet"), doc("game:client:1")):
            found = [r for r in S.search_results("", d, games, APPS, env, everything) if r.spec.kind == M.KIND_GAME]
            self.assertEqual({M.link_spec(r.spec)[5:]: r.kind_word for r in found if r.title == "Tin Comet Rally"},
                             want)
            self.assertEqual({r.kind_word for r in found if r.title != "Tin Comet Rally"}, {"Game"})
        d = doc("game:client:1")
        d = links.rename(d, tile_id(d, "game:client:1"), "Rally at home")     # the person tells them apart already
        found = {r.title: r.kind_word for r in S.search_results("", d, games, APPS, env, everything)}
        self.assertEqual(found["Rally at home"], "Game")

    def test_what_is_linked_already_comes_last(self):
        rows = self.rows(M.TAB_GAMES, doc("game:client:2", "game:client:1"))
        self.assertEqual([(r.title, r.linked) for r in rows],
                         [("Copper Orchard", False), ("The Ninth Kiln", False), ("Salt Road Couriers", True),
                          ("Tin Comet Rally", True)])

    def test_apps_are_the_app_grids_list(self):
        rows = self.rows(M.TAB_APPS, doc("app:org.x.Notes"))
        # the app grid's own list, without the menu entry that stands under Games
        self.assertEqual(sorted(r.title for r in rows), [a.name for a in D.grid_apps(APPS) if a.id != "org.x.Kiln"])
        self.assertNotIn("Hidden one", [r.title for r in rows])
        self.assertEqual([r.title for r in rows if r.linked], ["Notes"])

    def test_one_thing_stands_in_one_tab(self):
        apps = dict(APPS, **{a.id: a for a in (app("org.yutu.MoonMirror", "Appearance"),
                                               app("org.yutu.GameStores", "Game stores"),
                                               app("org.yutu.AiCode", "AI Code"))})
        titles = []
        for tab in M.LINK_TABS:
            titles += [r.title for r in S.link_rows(tab, GAMES, apps, doc(), {"HOME": "/nowhere"}, everything)]
        self.assertEqual(sorted(titles), sorted(set(titles)))
        for title in ("Appearance", "Game stores", "AI Code", "The Ninth Kiln", "Quick settings"):
            self.assertIn(title, titles)
        d = doc("action:appearance")                                 # an older file: search knows it is the same
        found = [r for r in S.search_results("", d, GAMES, apps, {"HOME": "/nowhere"}, everything)
                 if r.title == "Appearance"]
        self.assertEqual(len(found), 1)
        self.assertIsNotNone(found[0].tile_id)

    def test_places_that_exist(self):
        with tempfile.TemporaryDirectory() as home:
            home = os.path.realpath(home)
            os.mkdir(os.path.join(home, "Pictures"))
            rows = self.rows(M.TAB_PLACES, env={"HOME": home})
        self.assertEqual([(r.title, r.spec.ref) for r in rows],
                         [("Home", home), ("Pictures", os.path.join(home, "Pictures"))])
        self.assertEqual(rows[0].kind_word, "Folder")

    def test_actions_whose_program_is_there(self):
        self.assertEqual([r.title for r in self.rows(M.TAB_ACTIONS)],
                         ["Desktop", "Appearance", "Game stores", "AI Code", "Quick settings", "Game mode"])
        self.assertEqual(self.rows(M.TAB_ACTIONS, which=nothing), ())
        only = self.rows(M.TAB_ACTIONS, which=lambda p: p == "yutu-stores")
        self.assertEqual([r.title for r in only], ["Game stores"])

    def test_every_row_can_be_linked(self):
        d = doc()
        for tab in M.LINK_TABS:
            for r in self.rows(tab):
                d, tid = links.add(d, r.spec, 1)
                self.assertIsNotNone(tid)

    def test_first_tab(self):
        t = M.Tile("t1", M.KIND_ACTION, ref="desktop")
        self.assertEqual(S.first_tab(None, GAMES), "Games")
        self.assertEqual(S.first_tab(None, {}), "Apps")
        self.assertEqual([S.first_tab(None, GAMES, row) for row in (M.ROW_PLAY, M.ROW_APPS)], ["Games", "Apps"])
        self.assertEqual(S.first_tab(t, GAMES, M.ROW_APPS), "Actions")
        self.assertEqual(S.first_tab(t, GAMES), "Actions")
        self.assertEqual(S.first_tab(M.Tile("t1", "strange", raw={}), GAMES), "Games")


class SearchResults(unittest.TestCase):
    def titles(self, text, d=None):
        return [r.title for r in S.search_results(text, d or Host().doc, GAMES, APPS, {"HOME": "/nowhere"}, nothing)]

    def test_linked_then_games_then_apps(self):
        found = S.search_results("", Host().doc, GAMES, APPS, {"HOME": "/nowhere"}, nothing)
        self.assertEqual([r.title for r in found], ["Desktop", "Files", "Tin Comet Rally", "Copper Orchard",
                                                    "Salt Road Couriers", "The Ninth Kiln", "Notes", "Terminal"])
        self.assertEqual([r.tile_id is not None for r in found], [True] * 3 + [False] * 5)
        self.assertEqual([r.kind_word for r in found][:3], ["Action", "App", "Game"])

    def test_then_the_folders_and_the_actions(self):
        with tempfile.TemporaryDirectory() as home:
            home = os.path.realpath(home)
            os.mkdir(os.path.join(home, "Downloads"))
            env = {"HOME": home}
            d = Host().doc                                           # "Desktop" is linked there
            found = S.search_results("", d, GAMES, APPS, env, everything)
            self.assertEqual([r.title for r in found][8:], ["AI Code", "Appearance", "Downloads", "Game mode",
                                                            "Game stores", "Home", "Quick settings"])
            for text, want in (("downloads", spec("place:" + os.path.join(home, "Downloads"))),
                               ("quick settings", spec("action:quick-settings"))):
                self.assertEqual(S.search_results(text, d, GAMES, APPS, env, everything)[0].spec, want)
            only = S.search_results("", d, GAMES, APPS, env, lambda p: p == "yutu-quick")
            self.assertEqual([r.title for r in only][8:], ["Downloads", "Home", "Quick settings"])

    def test_nothing_is_listed_twice(self):
        for d in (doc(), Host().doc, doc("game:menu:org.x.Kiln"), doc("app:org.x.Kiln")):
            self.assertEqual(len(self.titles("", d)), len(set(self.titles("", d))))

    def test_typed(self):
        self.assertEqual(self.titles("co"), ["Tin Comet Rally", "Copper Orchard", "Salt Road Couriers"])
        self.assertEqual(self.titles("ORCH"), ["Copper Orchard"])
        self.assertEqual(self.titles("folder"), ["Files"])           # the app's own keywords
        self.assertEqual(self.titles("zzzz"), [])

    def test_a_renamed_tile_is_found_by_both_names(self):
        d = Host().doc
        d = links.rename(d, tile_id(d, "app:org.x.Files"), "Cupboard")
        self.assertEqual(self.titles("cupb", d), ["Cupboard"])
        self.assertEqual(self.titles("files", d), ["Cupboard"])

    def test_a_result_without_a_tile_can_be_run(self):
        for r in S.search_results("", doc(), GAMES, APPS, {"HOME": "/nowhere"}, nothing):
            self.assertTrue(M.valid_run_spec(M.link_spec(r.spec)), r)

    def test_a_broken_tile_is_left_out(self):
        d = links.from_json({"version": 1, "rows": [{"id": "play", "title": "Play", "shape": "tall", "tiles": ["t1"]}],
                             "tiles": {"t1": {"kind": "strange"}}})[0]
        self.assertEqual(S.search_results("", d, {}, {}, {"HOME": "/nowhere"}, nothing), ())

    def test_letter_jump(self):
        r = [types.SimpleNamespace(title=t) for t in ("Ash", "Asp", "Birch", "\u2018Cedar", "Cork", "Ash")]
        self.assertEqual([S.letter_jump(r, i, 1) for i in range(6)], [2, 2, 3, 5, 5, 5])
        self.assertEqual([S.letter_jump(r, i, -1) for i in range(6)], [0, 0, 0, 2, 2, 3])
        self.assertEqual(S.letter_jump([], 0, 1), 0)

    def test_2000_games_stay_quick_to_type_in(self):
        import time
        many = {g.key: g for g in (game(str(i), "Game number %d of the long list" % i) for i in range(2000))}
        index = S.search_index(doc(), many, APPS)
        t = time.process_time()
        self.assertEqual(len(S.search_filter(index, "number 1999")), 1)
        self.assertLess(time.process_time() - t, 0.5)                # generous: this Mac is shared


class MenuRows(unittest.TestCase):
    def test_the_menu_in_the_designs_order(self):
        self.assertEqual(tuple(i.title for i in S.menu_items({}, everything)), M.MENU_ITEMS)

    def test_missing_programs_are_left_out(self):
        self.assertEqual([i.title for i in S.menu_items({}, nothing)], ["Link a tile", "Search"])
        got = [i.title for i in S.menu_items({}, lambda p: p == "systemctl")]
        self.assertEqual(got, ["Link a tile", "Search", "Sleep", "Restart", "Shut down"])

    def test_every_name_can_be_sent_to_the_compositor(self):
        for item in S.menu_items({}, everything):
            if item.do in (S.DO_RUN, S.DO_CONFIRM):
                self.assertTrue(launch.exec_request(M.RUN_ACTION_PREFIX + item.arg))

    def test_the_tile_menu(self):
        t = M.Tile("t1", M.KIND_APP, ref="org.x.Files")
        self.assertEqual(tuple(i.title for i in S.tile_menu_items(t, True)), M.TILE_MENU_ITEMS)
        self.assertNotIn("Move", [i.title for i in S.tile_menu_items(t, True, movable=False)])

    def test_rename_says_that_it_needs_a_keyboard(self):
        t = M.Tile("t1", M.KIND_APP, ref="org.x.Files")
        row = [i for i in S.tile_menu_items(t, False) if i.title == "Rename"][0]
        self.assertEqual((row.do, row.note), (S.DO_NOTHING, M.TEXT_RENAME_NEEDS_KEYS))

    def test_a_tile_that_is_not_understood_offers_only_what_works(self):
        t = M.Tile("t1", "strange", raw={"kind": "strange"})
        self.assertEqual([i.title for i in S.tile_menu_items(t, True)], ["Move", "Change link", "Unlink"])

    def test_change_picture_ticks_what_is_used(self):
        def ticked(value):
            t = M.Tile("t1", M.KIND_APP, ref="org.x.Files", picture=value)
            self.assertEqual(tuple(i.title for i in S.picture_items(t)), M.PICTURE_ITEMS)
            return [i.title for i in S.picture_items(t) if i.linked]
        self.assertEqual([ticked(v) for v in ("", "drawn", "/a/b.png")],
                         [["Automatic"], ["Drawn cover"], ["Choose a file"]])


def png(path, w=8, h=8):
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", w, h) + b"\x08\x06\0\0\0")


class PictureRows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)

    def test_up_then_folders_then_pictures(self):
        for name in ("b", "A", ".hidden"):
            os.mkdir(os.path.join(self.dir, name))
        for name in ("two.PNG", "one.png", ".secret.png"):
            png(os.path.join(self.dir, name))
        png(os.path.join(self.dir, "huge.png"), 5000, 10)
        for name in ("words.txt", "false.png"):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write("not a picture")
        rows = S.picture_rows(self.dir)
        self.assertEqual([(r.kind, r.title) for r in rows],
                         [("up", S.TEXT_UP), ("folder", "A"), ("folder", "b"), ("picture", "one.png"),
                          ("picture", "two.PNG")])
        self.assertEqual(rows[0].path, os.path.dirname(self.dir))
        for r in rows[3:]:
            self.assertTrue(M.valid_picture(r.path))

    def test_at_most_500_rows(self):
        for i in range(S.MAX_PICTURE_ROWS + 20):
            png(os.path.join(self.dir, "%04d.png" % i))
        self.assertEqual(len(S.picture_rows(self.dir)), S.MAX_PICTURE_ROWS)

    def test_a_folder_that_cannot_be_read_leads_back_up(self):
        self.assertEqual([r.kind for r in S.picture_rows(os.path.join(self.dir, "gone"))], ["up"])
        self.assertEqual(S.picture_rows("not/a/full/path"), ())
        self.assertEqual(S.picture_rows(self.dir + "/../x"), ())

    def test_it_starts_in_pictures(self):
        env = {"HOME": self.dir}
        self.assertEqual(S.picture_folder(env), self.dir)
        os.mkdir(os.path.join(self.dir, "Pictures"))
        self.assertEqual(S.picture_folder(env), os.path.join(self.dir, "Pictures"))
        self.assertEqual(S.picture_folder({}), "/")


class Sizes(unittest.TestCase):
    def test_the_grid_of_3_2(self):
        g = S.search_grid(L.metrics(1920, 1080))
        self.assertEqual((g.cols, g.rows, g.cell_w, g.cell_h), (6, 3, 256, 160))

    def test_sheets_and_grid_stay_on_every_screen(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for head in (False, True):
                used = S.sheet_fit(m, head) * m.sheet_row_h + S._px(
                    2 * S.SHEET_PAD_U + S.SHEET_HEAD_U + (S.SHEET_TABS_U if head else 0), m)
                self.assertLessEqual(used, h - m.status.h - m.hint.h, (w, h))
            g = S.search_grid(m)
            self.assertLessEqual(g.top + g.rows * (g.cell_h + g.gap) - g.gap, m.hint.y, (w, h))
            self.assertLessEqual(g.cols * (g.cell_w + g.gap) - g.gap, w, (w, h))
            pw, ph = S.cell_picture(m, g)
            self.assertLess(ph + S.name_line(m), g.cell_h)
            self.assertLess(pw, g.cell_w)

    def test_cell_at(self):
        g = S.Grid(3, 2, 100, 50, 10, 0)
        self.assertEqual([S.cell_at(g, *p) for p in ((0, 0), (99, 49), (110, 0), (5, 60), (319, 109))],
                         [0, 0, 1, 3, 5])
        for p in ((105, 0), (0, 55), (320, 0), (330, 0), (0, 120), (-1, 0)):
            self.assertIsNone(S.cell_at(g, *p), p)

    def test_scroll_top(self):
        self.assertEqual(S.scroll_top(0, 0, 5, 3), 0)
        self.assertEqual(S.scroll_top(5, 0, 5, 9), 1)
        self.assertEqual(S.scroll_top(1, 4, 5, 9), 1)
        self.assertEqual(S.scroll_top(8, 99, 5, 9), 4)

    def test_slides(self):
        self.assertEqual((S.slide_ms(True), S.slide_ms(False)), (240, 160))
        self.assertEqual(S.slide_ms(True, speed=2.0), 120)
        self.assertEqual(S.slide_ms(True, motion=False), 0)
        self.assertEqual(S.slide_ms(True, speed="fast"), 240)


class Hints(unittest.TestCase):
    def test_words_are_those_of_the_pad_package(self):
        for context in G.CONTEXTS:
            pad = S.hint_parts(context, "pad")
            self.assertEqual([w for _s, w in pad], [h.word for h in G.pad_hints(context)])
            self.assertTrue(all(steps for steps, _w in pad))
            keys = S.hint_parts(context, "keys")
            self.assertTrue(all(steps is None for steps, _w in keys))
        self.assertEqual([w for _s, w in S.hint_parts("home", "keys")],
                         ["<b>Enter</b>  Open", "<b>Esc</b>  Menu", "<b>Space</b>  Options", "Type to search"])
        for context in ("sheet", "search", "move"):                  # everywhere else Esc goes back
            self.assertEqual(S.hint_parts(context, "keys")[1][1], "<b>Esc</b>  Back")
        self.assertLessEqual(max(len(S.hint_parts(c, s)) for c in G.CONTEXTS for s in ("pad", "keys")), 6)

    def test_drawings_stay_inside_their_box(self):
        half = I.STROKE / 2
        drawings = [s for c in G.CONTEXTS for s, _w in S.hint_parts(c, "pad")] + [S.drawn_steps(n) for n in S.DRAWN]
        for steps in drawings:
            box = I.bounds(steps)
            self.assertGreaterEqual(min(box) - half, -0.5, steps)
            self.assertLessEqual(max(box) + half, 24.5, steps)

    def test_one_place_of_the_diamond_is_filled(self):
        steps = S.hint_parts("home", "pad")[0][0]
        self.assertEqual([s[0] for s in steps if s[0] in "SF"].count("F"), 1)

    def test_menu_and_quick_settings_have_their_own_drawing(self):
        menu, quick = [steps for steps, _w in S.hint_parts("home", "pad")[4:]]
        self.assertNotEqual(menu, quick)
        for steps in (menu, quick):
            self.assertEqual([s[0] for s in steps if s[0] in "SF"], ["F", "S"])

    def test_every_action_has_its_drawing(self):
        self.assertEqual([n for n in M.ACTION_NAMES if n not in S.DRAWN], [])


# ---------------------------------------------------------------- what a press does

class Presses(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.painted = 0
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.flow = S.Flow(self.host, {"HOME": self.home}, self.paint, everything)

    def paint(self):
        self.painted += 1

    def press(self, *actions):
        for a in actions:
            self.assertTrue(self.flow.handle(a), a)

    def pick(self, title):
        """Move to the row called `title` with the keys only, then open it."""
        titles = [i.title for i in self.flow.page.items]
        at = titles.index(title)
        while self.flow.page.index != at:
            self.press(K.ACT_DOWN if self.flow.page.index < at else K.ACT_UP)
        self.press(K.ACT_OPEN)

    def test_the_home_screen_is_not_ours(self):
        for a in K.ACTIONS:
            self.assertFalse(self.flow.handle(a))
        self.assertEqual((self.flow.context(), self.host.calls), ("home", []))

    def test_every_menu_row_works(self):
        want = {"Go to desktop": "desktop", "Appearance": "appearance", "Quick settings": "quick-settings"}
        for title, name in want.items():
            self.host.calls = []
            self.flow.open_menu()
            self.assertEqual(self.flow.context(), "sheet")
            self.pick(title)
            self.assertEqual(self.host.calls, [("sheet_closed",), ("run", name)])
            self.assertEqual(self.flow.context(), "home")

    def test_power_asks_once_and_a_double_press_does_nothing(self):
        for title, name in (("Sleep", "sleep"), ("Restart", "restart"), ("Shut down", "shutdown")):
            self.host.calls = []
            self.flow.open_menu()
            self.pick(title)
            self.assertEqual(self.flow.page.title, M.TEXT_CONFIRM[name])
            self.press(K.ACT_OPEN)                                   # the second press of a double press: Cancel
            self.assertEqual((self.host.said(), self.flow.page.name), ([], "menu"))
            self.pick(title)
            self.pick(title)
            self.assertEqual(self.host.said(), [("run", name)])

    def test_confirm_by_itself(self):
        self.flow.confirm("restart")
        self.press(K.ACT_BACK)
        self.assertEqual(self.host.calls, [("sheet_closed",)])
        self.flow.confirm("format")
        self.assertEqual(self.flow.context(), "home")

    def test_menu_opens_link_and_back_goes_one_step(self):
        self.flow.open_menu()
        self.pick("Link a tile")
        self.assertEqual((self.flow.page.title, self.flow.page.tab), ("Link a tile", "Games"))
        self.press(K.ACT_BACK)
        self.assertEqual(self.flow.page.name, "menu")
        self.press(K.ACT_BACK)
        self.assertEqual(self.host.calls, [("sheet_closed",)])

    def test_start_shuts_the_menu_it_opened(self):
        self.flow.open_menu()
        self.press(K.ACT_MENU)
        self.assertEqual(self.flow.context(), "home")

    def test_link_with_tabs(self):
        self.flow.open_link()
        self.press(K.ACT_LEFT)
        self.assertEqual(self.flow.page.tab, "Games")
        self.press(K.ACT_RIGHT, K.ACT_RIGHT, K.ACT_RIGHT, K.ACT_RIGHT)
        self.assertEqual(self.flow.page.tab, "Actions")
        self.pick("Game mode")
        self.assertEqual(self.host.calls, [("sheet_closed",), ("link", spec("action:game-mode"), None)])

    def test_no_games_says_where_to_get_them(self):
        self.host.games = {}
        self.flow.open_link()
        self.assertEqual(self.flow.page.tab, "Apps")
        self.press(K.ACT_LEFT, K.ACT_OPEN)                           # an empty list: the press does nothing
        self.assertEqual((self.flow.page.empty, self.host.calls), (M.TEXT_NO_GAMES, []))
        self.host.has_store = False                                  # "in your store" would be no help then
        self.flow.refresh()
        self.assertEqual(self.flow.page.empty, "No games found yet. Set up Game stores.")

    def test_every_tile_menu_row_works(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        want = {"Open": ("open", tid), "Move": ("start_move", tid), "Unlink": ("unlink", tid)}
        for title, call in want.items():
            self.host.calls = []
            self.flow.open_tile_menu(tid)
            self.assertEqual(self.flow.page.title, "Files")
            self.pick(title)
            self.assertEqual(self.host.calls, [("sheet_closed",), call])

    def test_a_tile_alone_in_its_row_cannot_move(self):
        self.flow.open_tile_menu(tile_id(self.host.doc, "game:client:1"))
        self.assertNotIn("Move", [i.title for i in self.flow.page.items])

    def test_an_unknown_tile_opens_nothing(self):
        self.flow.open_tile_menu("tnone")
        self.assertEqual(self.flow.context(), "home")

    def test_change_link(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.flow.open_tile_menu(tid)
        self.pick("Change link")
        self.assertEqual((self.flow.page.title, self.flow.page.tab, self.flow.page.reason),
                         ("Change link", "Apps", ""))
        self.pick("Notes")
        self.assertEqual(self.host.said(), [("link", spec("app:org.x.Notes"), tid)])

    def test_change_link_of_a_broken_tile_says_what_it_was_and_why(self):
        tid = tile_id(self.host.doc, "game:client:1")
        self.host.problems = {tid: M.TEXT_GONE_STORE}
        self.flow.open_link(tid)
        self.assertEqual((self.flow.page.title, self.flow.page.reason),
                         ("Change link: Tin Comet Rally", M.TEXT_GONE_STORE))

    def test_rename_starts_with_the_old_name_selected(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        for typed, want in (("M", "M"), ("My", "My"), ("\b", ""), ("\bZ", "Z")):
            self.host.calls = []
            self.flow.open_tile_menu(tid)
            self.pick("Rename")
            self.assertEqual((self.flow.page.field, self.flow.page.marked), ("Files", True))
            self.flow.type_text(typed)
            self.assertEqual((self.flow.page.field, self.flow.page.marked), (want, False))
            self.press(K.ACT_OPEN)
            self.assertEqual(self.host.said(), [("rename", tid, want)])

    def test_rename(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.flow.open_tile_menu(tid)
        self.pick("Rename")
        self.assertEqual((self.flow.page.field, self.flow.typing, self.flow.context()), ("Files", True, "search"))
        self.assertEqual(self.flow.hint_context("search"), "sheet")
        self.flow.type_text("\b\b\b\b\bMy caf\u00e9 \u6708\x00")
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.said(), [("rename", tid, "My caf\u00e9 \u6708")])

    def test_rename_without_a_change_writes_nothing(self):
        self.flow.open_tile_menu(tile_id(self.host.doc, "app:org.x.Files"))
        self.pick("Rename")
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.said(), [])

    def test_a_name_stops_at_80_letters(self):
        self.flow.open_tile_menu(tile_id(self.host.doc, "app:org.x.Files"))
        self.pick("Rename")
        self.flow.type_text("x" * 500)
        self.assertEqual(len(self.flow.page.field), M.MAX_TITLE)

    def test_rename_without_a_keyboard_does_nothing_but_say_so(self):
        self.host.has_keyboard = False
        self.flow.open_tile_menu(tile_id(self.host.doc, "app:org.x.Files"))
        self.pick("Rename")
        self.assertEqual((self.flow.page.name, self.host.calls), ("tile", []))

    def test_change_picture(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        for title, value in (("Automatic", ""), ("Drawn cover", "drawn")):
            self.host.calls = []
            self.flow.open_tile_menu(tid)
            self.pick("Change picture")
            self.pick(title)
            self.assertEqual(self.host.said(), [("set_picture", tid, value)])

    def test_choose_a_file_through_folders(self):
        os.makedirs(os.path.join(self.home, "Pictures", "Boats"))
        boat = os.path.join(self.home, "Pictures", "Boats", "one.png")
        png(boat)
        self.host.worker = T.FakeWorker()
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.flow.open_tile_menu(tid)
        self.pick("Change picture")
        self.pick("Choose a file")
        self.assertEqual((self.flow.page.title, self.flow.page.items), ("Pictures", ()))
        self.host.worker.run()                                       # the folder is read on the worker
        self.assertEqual(self.flow.page.items[self.flow.page.index].title, "Boats")
        self.press(K.ACT_OPEN)
        self.host.worker.run()
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.said(), [("set_picture", tid, boat)])

    def test_a_folder_that_answers_after_back_is_dropped(self):
        self.host.worker = T.FakeWorker()
        self.flow.open_tile_menu(tile_id(self.host.doc, "app:org.x.Files"))
        self.pick("Change picture")
        self.pick("Choose a file")
        self.press(K.ACT_BACK)
        before = self.flow.page.items
        self.host.worker.run()
        self.assertEqual((self.flow.page.name, self.flow.page.items), ("picture", before))

    def test_long_lists_keep_the_selection_on_screen(self):
        self.host.games = {g.key: g for g in (game(str(i), "Game %03d" % i) for i in range(200))}
        self.flow.open_link()
        fit = self.flow.fit()
        for a, n in ((K.ACT_DOWN, 30), (K.ACT_PAGE_ON, 20), (K.ACT_UP, 40), (K.ACT_PAGE_BACK, 20)):
            for _ in range(n):
                self.press(a)
                p = self.flow.page
                self.assertTrue(p.top <= p.index < p.top + fit, (p.top, p.index))
                self.assertTrue(0 <= p.top <= 200 - fit)
        self.assertEqual(self.flow.page.index, 0)

    # ---- search

    def test_search_types_and_opens(self):
        self.flow.open_search("t")
        self.assertEqual((self.flow.context(), self.flow.typing), ("search", True))
        self.flow.type_text("in")
        self.assertEqual(self.flow.search.results[0].title, "Tin Comet Rally")
        self.assertNotIn("Files", [r.title for r in self.flow.search.results])
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.calls, [("open", tile_id(self.host.doc, "game:client:1"))])
        self.flow.type_text("\b\b\b\b\b")
        self.assertEqual((self.flow.search.text, len(self.flow.search.results)), ("", 8 + 6))    # and six actions

    def test_search_opens_what_has_no_tile(self):
        self.flow.open_search("notes")
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.calls, [("open_spec", spec("app:org.x.Notes"))])

    def test_west_offers_add_to_game_menu(self):
        self.flow.open_search("notes")
        self.press(K.ACT_OPTIONS)
        self.assertEqual([i.title for i in self.flow.page.items], ["Add to game menu", "Open"])
        self.press(K.ACT_OPEN)
        self.assertEqual(self.host.calls, [("link", spec("app:org.x.Notes"), None)])
        self.assertEqual(self.flow.context(), "search")              # the results are still there
        self.host.doc = links.add(self.host.doc, spec("app:org.x.Notes"), 1)[0]
        self.flow.show_toast(M.TEXT_LINKED, True)
        self.assertIsNotNone(self.flow.search.results[0].tile_id)    # and know that it is linked now

    def test_west_on_a_linked_result_is_its_tile_menu_without_move(self):
        self.flow.open_search("files")
        self.press(K.ACT_OPTIONS)
        self.assertEqual([i.title for i in self.flow.page.items],
                         ["Open", "Change picture", "Change link", "Rename", "Unlink"])
        self.press(K.ACT_BACK, K.ACT_BACK)
        self.assertEqual(self.host.calls, [("sheet_closed",)])

    def test_the_search_grid(self):
        self.host.games = {g.key: g for g in (game(str(i), "Game %03d" % i) for i in range(100))}
        self.host.doc, self.host.apps = doc(), {}
        self.flow.open_search()
        at = lambda: (self.flow.search.at, self.flow.search.top)     # noqa: E731
        self.press(K.ACT_UP, K.ACT_LEFT)
        self.assertEqual(at(), (0, 0))
        self.press(K.ACT_RIGHT, K.ACT_DOWN, K.ACT_DOWN, K.ACT_DOWN)
        self.assertEqual(at(), (19, 1))
        self.press(K.ACT_PAGE_ON)
        self.assertEqual(at(), (37, 4))
        self.press(*[K.ACT_PAGE_ON] * 9)
        self.assertEqual(at(), (103, 15))                            # 100 games and 6 actions: 18 lines, the last 4
        self.press(K.ACT_PAGE_BACK, K.ACT_UP)
        self.assertEqual(self.flow.search.at, 79)

    def test_menu_over_search(self):
        self.flow.open_search("notes")
        self.press(K.ACT_MENU)
        self.pick("Search")
        self.assertEqual((self.flow.context(), self.flow.search.text), ("search", "notes"))

    def test_menu_search_goes_the_way_of_the_north_button(self):
        seen = []

        def act(action, source):
            seen.append((action, source, self.flow.context()))
            self.flow.open_search()
        self.host.act = act
        self.flow.open_menu()
        self.pick("Search")
        self.assertEqual(seen, [("search", "keys", "home")])
        self.assertEqual(self.flow.context(), "search")

    def test_menu_search_opens_by_itself_when_it_must(self):
        self.flow.open_menu()
        self.pick("Search")
        self.assertEqual(self.flow.context(), "search")

    # ---- cards and the toast

    def test_the_note_says_where_undo_is_for_a_pad_and_the_keyboard(self):
        self.flow.open_link()
        self.press(K.ACT_OPEN)                                       # chosen with a press
        for text in (M.TEXT_LINKED, M.TEXT_UNLINKED):
            self.flow.show_toast(text, True)
            self.assertEqual(self.flow.toast, S.Toast(text + " Undo is in the menu.", True, False))
        for open_one in (self.flow.open_menu, lambda: self.flow.open_tile_menu(self.host.doc.rows[0].tiles[0])):
            open_one()                                               # and there it is, first in both menus
            self.assertEqual(self.flow.page.items[0], S.Item(S.DO_UNDO, "Undo"))
        self.flow.show_toast(M.TEXT_ALREADY)
        self.assertEqual(self.flow.toast, S.Toast(M.TEXT_ALREADY, False, False))

    def test_the_note_has_the_undo_button_for_the_mouse(self):
        self.flow.open_link()
        self.flow.click_row(0)                                       # chosen with a click
        self.flow.show_toast(M.TEXT_LINKED, True)
        self.assertEqual(self.flow.toast, S.Toast("Linked.", True, True))
        self.flow.show_toast(M.TEXT_ALREADY)                         # nothing to undo: no button
        self.assertEqual(self.flow.toast, S.Toast(M.TEXT_ALREADY, False, False))
        self.flow.open_menu()
        self.press(K.ACT_BACK)                                       # the pad is picked up again
        self.flow.show_toast(M.TEXT_UNLINKED, True)
        self.assertFalse(self.flow.toast.button)

    def test_the_first_show_card_goes_at_the_next_press(self):
        self.flow.note(M.TEXT_FIRST_ALL)
        self.press(K.ACT_RIGHT)
        self.assertEqual((self.flow.card, self.host.calls), (None, [("sheet_closed",)]))

    def test_starting_and_its_end(self):
        self.flow.starting("Tin Comet Rally")
        self.assertEqual((self.flow.card.text, self.flow.context()), ("Starting Tin Comet Rally", "sheet"))
        self.press(K.ACT_OPEN)                                       # a second South starts nothing twice
        self.assertEqual(self.host.calls, [])
        self.flow.end_card()
        self.assertEqual((self.flow.context(), self.host.calls), ("home", []))

    def test_back_puts_the_starting_card_away(self):
        self.flow.starting("Notes")
        self.assertEqual(self.flow.card_kind(), "starting")
        self.press(K.ACT_BACK)
        self.assertEqual(self.flow.card_kind(), "")
        self.assertEqual(self.host.calls, [("sheet_closed",)])

    def test_still_starting_offers_to_wait_or_to_close(self):
        for actions, calls in (((K.ACT_OPEN,), [("keep_waiting",)]), ((K.ACT_RIGHT, K.ACT_OPEN), []),
                               ((K.ACT_BACK,), [])):
            self.host.calls = []
            self.flow.starting("Notes")
            self.flow.still_starting("Notes")
            self.assertEqual((self.flow.card_kind(), self.flow.card.text), ("still", "Still starting Notes"))
            self.press(*actions)
            self.assertEqual(self.host.said(), calls)
            if not calls:
                self.assertEqual(self.flow.card_kind(), "")

    def test_a_failure_offers_change_link_for_a_stored_tile(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.host.problems = {tid: M.TEXT_GONE}
        self.flow.failed("Files", launch.REASON_BROKEN, tid)
        self.press(K.ACT_RIGHT, K.ACT_OPEN)
        self.assertEqual((self.flow.card, self.flow.page.title), (None, "Change link: Files"))
        self.assertIn(M.TEXT_CHANGE_LINK, launch.REASON_BROKEN)      # the words are those of the menu

    def test_nothing_is_offered_twice_while_starting(self):
        self.flow.starting("Notes")
        self.assertIn(K.ACT_OPEN, self.flow.hint_off())
        self.flow.end_card()
        self.assertEqual(self.flow.hint_off(), frozenset())

    def test_failed_offers_try_again_and_close(self):
        for actions, calls in (((K.ACT_OPEN,), [("retry",)]), ((K.ACT_RIGHT, K.ACT_OPEN), []),
                               ((K.ACT_RIGHT, K.ACT_LEFT, K.ACT_OPEN), [("retry",)]), ((K.ACT_BACK,), [])):
            self.host.calls = []
            self.flow.starting("Notes")
            self.flow.failed("Notes", launch.REASON_STOPPED)
            self.assertEqual(self.flow.card_kind(), "failed")
            self.assertEqual((self.flow.card.text, self.flow.card.reason),
                             ("Notes could not start.", launch.REASON_STOPPED))
            self.press(*actions)
            self.assertEqual((self.flow.card, self.host.said()), (None, calls))

    def test_undo_is_reached_without_a_mouse(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.flow.show_toast(M.TEXT_UNLINKED, True)
        for show in (self.flow.open_menu, lambda: self.flow.open_tile_menu(tid)):
            self.host.calls = []
            self.flow.show_toast(M.TEXT_UNLINKED, True)
            show()
            self.assertEqual(self.flow.page.items[0].title, "Undo")
            self.press(K.ACT_OPEN)
            self.assertEqual((self.host.said(), self.flow.toast), ([("undo",)], None))
        self.flow.show_toast(M.TEXT_NO_PAD)
        self.flow.open_menu()
        self.assertEqual(self.flow.page.items[0].title, "Link a tile")

    def test_a_sheet_about_a_tile_that_went_away_shuts(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.flow.open_tile_menu(tid)
        self.host.doc = links.unlink(self.host.doc, tid)
        self.flow.refresh()
        self.assertEqual((self.flow.context(), self.host.calls), ("home", [("sheet_closed",)]))

    def test_close_calls_nobody(self):
        self.flow.open_search("a")
        self.flow.open_menu()
        self.flow.close()
        self.flow.close()
        self.assertEqual((self.flow.context(), self.host.calls), ("home", []))

    def test_view_opens_quick_settings_from_anywhere(self):
        self.flow.open_search()
        self.press(K.ACT_QUICK)
        self.assertEqual(self.host.calls, [("run", "quick-settings")])

    def test_random_presses_never_break_it(self):
        import random
        rng = random.Random(7)
        tid = tile_id(self.host.doc, "app:org.x.Files")
        opens = (self.flow.open_menu, self.flow.open_link, self.flow.open_search, lambda: self.flow.open_tile_menu(tid),
                 lambda: self.flow.failed("x", "y"), lambda: self.flow.type_text(rng.choice("ab \b")),
                 lambda: self.flow.click_row(rng.randrange(-1, 20)), lambda: self.flow.click_cell(rng.randrange(20)),
                 lambda: self.flow.wheel(rng.choice((-1, 1))), self.flow.click_beside, self.flow.refresh,
                 lambda: self.flow.hover_row(rng.randrange(20)), lambda: self.flow.hover_cell(rng.randrange(20)))
        for _ in range(4000):
            if rng.random() < 0.3:
                rng.choice(opens)()
            else:
                self.flow.handle(rng.choice(K.ACTIONS))
            page, s = self.flow.page, self.flow.search
            if page is not None and page.items:
                self.assertTrue(page.top <= page.index < min(len(page.items), page.top + self.flow.fit()))
            if s is not None and s.results:
                grid = S.search_grid(self.flow.metrics)
                self.assertTrue(s.top <= s.at // grid.cols < s.top + grid.rows)


# ---------------------------------------------------------------- the widgets

class Widgets(unittest.TestCase):
    def setUp(self):
        self.tk = T.toolkit()
        self.host = Host()
        self.pictures = []
        self.host.picture = lambda *a: self.pictures.append(a)
        self.sheets = S.Sheets(self.tk, self.host, {"HOME": "/nowhere", "PATH": ""})
        self.sheets.flow.which = everything
        self.sheets.set_metrics(L.metrics(1920, 1080))

    def rows(self):
        return [r for r in self.sheets.rows if r.widget.visible]

    def tap(self, widget, x=1, y=1, button=1):
        for c in widget.controllers:
            if "released" in c.signals and getattr(c, "button", 1) == button:
                c.signals["released"](c, 1, x, y)

    def test_clicks_beside_everything_reach_the_tiles(self):
        self.assertFalse(self.sheets.widget.do_contains(5, 5))
        self.assertFalse(self.sheets.beside.visible)
        self.assertFalse(self.sheets.search.visible)

    def test_a_sheet_shows_its_rows(self):
        self.sheets.open_menu()
        self.assertEqual([r.name.text for r in self.rows()], list(M.MENU_ITEMS))
        self.assertEqual([r.name.text for r in self.rows() if "lifted" in r.widget.css], ["Link a tile"])
        self.assertTrue(self.sheets.sheet.reveal and self.sheets.beside.visible)
        self.assertEqual(self.sheets.sheet.duration, 240)

    def test_widgets_only_for_the_rows_on_screen_and_none_made_later(self):
        self.host.games = {g.key: g for g in (game(str(i), "Game %03d" % i) for i in range(900))}
        made = []
        real = T.Widget.__init__

        def count(w, **kw):
            made.append(w)
            real(w, **kw)
        T.Widget.__init__ = count
        try:
            self.sheets.open_link()
            for _ in range(200):
                self.sheets.handle(K.ACT_DOWN)
            self.sheets.open_search("game")
            for _ in range(100):
                self.sheets.handle(K.ACT_DOWN)
        finally:
            T.Widget.__init__ = real
        self.assertEqual(made, [])
        self.assertLess(len(self.sheets.rows), 20)
        self.assertEqual(len(self.sheets.cells), 18)

    def test_a_late_picture_never_lands_on_another_row(self):
        self.host.games = {g.key: g for g in (game(str(i), "Game %03d" % i, last=900 - i) for i in range(60))}
        self.sheets.open_link()
        first = self.pictures[0]
        self.assertEqual((first[0].kind, first[1].title), ("game", "Game 000"))
        for _ in range(40):
            self.sheets.handle(K.ACT_DOWN)
        first[-1]("old picture")
        self.assertNotIn("old picture", [r.thumb.picture.paintable for r in self.sheets.rows])
        last = self.pictures[-1]
        last[-1]("new picture")
        self.assertIn("new picture", [r.thumb.picture.paintable for r in self.sheets.rows])
        self.sheets.close()
        last[-1]("after the hide")
        self.assertEqual({r.thumb.picture.paintable for r in self.sheets.rows}, {None})

    def test_no_picture_shows_a_drawing(self):
        self.sheets.open_link()
        self.pictures[0][-1](None)
        thumb = self.sheets.rows[0].thumb
        self.assertTrue(thumb.drawn.widget.visible)
        self.assertEqual(thumb.drawn.steps, I.game())

    def test_an_app_keeps_its_own_icon(self):
        """The toolkit looks for every name of a list in the look's theme first: a general icon there would win."""
        there = {"org.x.Own", "application-default-icon"}
        self.assertEqual(S.icon_name("org.x.Own", there.__contains__), "org.x.Own")
        self.assertEqual(S.icon_name("gone", there.__contains__), "application-default-icon")
        self.assertEqual(S.icon_name("gone", lambda _n: False), "gone")
        T.HAS_ICON.add("notes")
        self.addCleanup(T.HAS_ICON.clear)
        thumb = self.sheets.rows[0].thumb
        thumb.show(("app", "notes"), None)
        self.assertEqual(thumb.image.gicon, ("names", ("notes",)))

    def test_a_moving_selection_asks_for_no_picture_twice(self):
        self.sheets.open_link()
        n = len(self.pictures)
        self.sheets.handle(K.ACT_DOWN)
        self.sheets.handle(K.ACT_UP)
        self.assertEqual(len(self.pictures), n)

    def test_mouse_on_rows(self):
        self.sheets.open_menu()
        h = self.sheets.flow.metrics.sheet_row_h
        move = [c for c in self.sheets.list.controllers if "motion" in c.signals][0].signals["motion"]
        move(None, 5, 3 * h + 2)                                     # the sheet opened under a resting pointer
        self.assertEqual(self.sheets.flow.page.index, 0)
        move(None, 6, 3 * h + 2)
        self.assertEqual(self.sheets.flow.page.index, 3)
        self.tap(self.sheets.list, 5, 2 * h + 5)
        self.assertEqual(self.host.said(), [("run", "desktop")])

    def test_mouse_in_search(self):
        self.sheets.open_search("notes")
        g = S.search_grid(self.sheets.flow.metrics)
        top = g.top - self.sheets.flow.metrics.status.h              # the layer starts under the status strip
        left = (1920 - (g.cols * (g.cell_w + g.gap) - g.gap)) // 2
        self.tap(self.sheets.search, left + 5, top + 5, button=3)
        self.assertEqual(self.sheets.flow.page.name, "result")
        self.sheets.handle(K.ACT_BACK)
        self.tap(self.sheets.search, left + 5, top + 5)
        self.assertEqual(self.host.said(), [("open_spec", spec("app:org.x.Notes"))])
        self.tap(self.sheets.search, 2, 2)
        self.assertEqual((self.sheets.context(), self.sheets.search.visible), ("home", False))

    def test_a_click_beside_shuts_the_sheet(self):
        self.sheets.open_menu()
        self.tap(self.sheets.beside)
        self.assertEqual((self.sheets.context(), self.host.calls), ("home", [("sheet_closed",)]))

    def test_the_wheel_turns_the_list(self):
        self.host.games = {g.key: g for g in (game(str(i), "Game %03d" % i) for i in range(200))}
        self.sheets.open_link()
        scroll = [c for c in self.sheets.list.controllers if "scroll" in c.signals][0].signals["scroll"]
        for _ in range(4):
            scroll(None, 0, 0.3)
        self.assertEqual((self.sheets.flow.page.top, self.sheets.flow.page.index), (3, 3))
        for _ in range(300):
            scroll(None, 0, 1)
        self.assertEqual(self.sheets.flow.page.top, 200 - self.sheets.flow.fit())

    def test_the_toasts_one_timeout(self):
        glib = self.tk.GLib
        self.sheets.toast(M.TEXT_LINKED, True)
        self.assertEqual((self.sheets.toast_undo.visible, self.sheets.toast_text.text),
                         (False, "Linked. Undo is in the menu."))    # a button that no key reaches is not shown
        self.sheets.open_link()
        self.tap(self.sheets.list, 5, 5)
        self.host.calls = []
        for _ in range(50):
            self.sheets.toast(M.TEXT_LINKED, True)
        self.assertEqual(self.sheets.toast_text.text, "Linked.")
        self.assertEqual([ms for ms, _f in glib.timers.values()], [5000])
        self.assertTrue(self.sheets.toast_undo.visible and self.sheets.toast_box.reveal)
        glib.fire()
        self.assertEqual((glib.timers, self.sheets.toast_box.reveal), ({}, False))
        self.sheets.toast(M.TEXT_LINKED, True)
        self.tap(self.sheets.toast_undo)
        self.assertEqual((glib.timers, self.host.said()), ({}, [("undo",)]))
        self.sheets.toast(M.TEXT_UNLINKED, True)
        self.sheets.open_menu()
        self.sheets.handle(K.ACT_OPEN)                               # Undo from the menu ends the timeout too
        self.assertEqual(glib.timers, {})

    def test_hiding_leaves_nothing_running(self):
        for _ in range(300):
            self.sheets.open_link()
            self.sheets.toast(M.TEXT_LINKED, True)
            self.sheets.open_search("a")
            self.sheets.close()
            self.sheets.close()
            self.assertEqual((self.tk.GLib.timers, self.sheets.stats()), ({}, {"timers": 0, "watches": 0}))
        self.assertEqual(self.sheets.context(), "home")
        self.assertNotIn("sheet_closed", [c[0] for c in self.host.calls])

    def test_a_slide_counts_until_it_ends(self):
        self.sheets.open_menu()
        self.assertEqual(self.sheets.stats()["timers"], 1)
        self.sheets.sheet.settle()
        self.assertEqual(self.sheets.stats()["timers"], 0)

    def test_a_sheet_that_slides_out_lets_its_pictures_go_at_the_end(self):
        self.sheets.open_link()
        self.sheets.sheet.settle()
        self.pictures[0][-1]("picture")
        self.sheets.handle(K.ACT_BACK)
        self.assertEqual(self.sheets.rows[0].thumb.picture.paintable, "picture")
        self.sheets.sheet.settle()
        self.assertIsNone(self.sheets.rows[0].thumb.picture.paintable)

    def test_no_motion_is_a_jump(self):
        self.sheets.set_theme(types.SimpleNamespace(motion=False, speed=1.0))
        self.sheets.open_menu()
        self.assertEqual((self.sheets.sheet.duration, self.sheets.stats()["timers"]), (0, 0))

    def test_no_pad_is_said_once(self):
        self.sheets.no_pad()
        self.assertEqual(self.sheets.toast_text.text, M.TEXT_NO_PAD)
        self.assertFalse(self.sheets.toast_undo.visible)
        self.sheets.close()
        self.sheets.no_pad()
        self.assertEqual(self.tk.GLib.timers, {})

    def hints(self):
        return [t.text for p, _i, t in self.sheets.hints if p.visible]

    def test_hints_follow_what_is_open(self):
        self.sheets.hint("home", "pad", frozenset((K.ACT_BACK,)))    # an empty screen: nothing to go back to
        self.assertEqual(self.hints(), ["Open", "Options", "Search", "Menu", "Quick settings"])
        self.sheets.hint("home", "pad", frozenset((K.ACT_BACK, K.ACT_OPTIONS)))
        self.assertEqual(self.hints(), ["Open", "Search", "Menu", "Quick settings"])
        self.sheets.hint("home", "pad")
        self.assertEqual(self.hints(), ["Open", "Back", "Options", "Search", "Menu", "Quick settings"])
        self.sheets.starting("Notes")
        self.assertEqual(self.hints(), ["Back"])
        self.sheets.end_card()
        self.assertEqual(len(self.hints()), 6)
        self.sheets.open_link()
        self.assertEqual(self.hints(), ["Link", "Back", M.HINT_TABS])
        self.sheets.handle(K.ACT_BACK)
        self.sheets.open_menu()
        self.assertEqual(self.hints(), ["Open", "Back"])
        self.sheets.handle(K.ACT_BACK)
        self.assertEqual(len(self.hints()), 6)
        self.sheets.hint("move", "pad")
        self.assertEqual(self.hints(), ["Drop", "Back"])
        self.sheets.hint("home", "keys")
        self.assertEqual(self.hints()[0], "<b>Enter</b>  Open")
        self.assertFalse(self.sheets.hints[0][1].widget.visible)

    def test_rename_is_drawn_as_selected_and_then_says_what_empty_means(self):
        tid = tile_id(self.host.doc, "app:org.x.Files")
        self.host.doc = links.rename(self.host.doc, tid, "A <b>")
        self.sheets.open_tile_menu(tid)
        at = [i.title for i in self.sheets.flow.page.items].index("Rename")
        for _ in range(at):
            self.sheets.handle(K.ACT_DOWN)
        self.sheets.handle(K.ACT_OPEN)
        self.assertRegex(self.sheets.field.text, "^<span background=.*>A &lt;b&gt;</span>$")
        self.assertFalse(self.sheets.empty.visible)
        self.sheets.type_text("\b")
        self.assertRegex(self.sheets.field.text, r"^\|<span foreground=.*>Files</span>$")    # the usual name, muted
        self.assertEqual((self.sheets.empty.visible, self.sheets.empty.text), (True, M.TEXT_AUTO_NAME))

    def test_names_from_files_are_never_markup(self):
        self.host.games = {"client:9": game("9", "<b>Tar & <i>Feather")}
        self.host.doc = doc("game:client:9")
        self.sheets.open_tile_menu(tile_id(self.host.doc, "game:client:9"))
        self.assertEqual(self.sheets.sheet_title.text, "<b>&lt;b&gt;Tar &amp; &lt;i&gt;Feather</b>")

    def test_cards(self):
        self.sheets.starting("Notes")
        self.assertTrue(self.sheets.card_box.visible)
        self.assertFalse(self.sheets.card_buttons.visible)
        self.sheets.failed("Notes", launch.REASON_MISSING)
        self.assertEqual(self.sheets.card_reason.text, launch.REASON_MISSING)
        self.assertIn("lifted", self.sheets.buttons[0][1].css)
        self.tap(self.sheets.buttons[0][1])
        self.assertEqual((self.host.said(), self.sheets.card_box.visible), ([("retry",)], False))

    def test_a_new_screen_size_keeps_what_is_open(self):
        self.sheets.open_link()
        for w, h in SIZES:
            self.sheets.set_metrics(L.metrics(w, h))
            self.assertEqual(self.sheets.context(), "sheet")
            self.assertEqual(len(self.sheets.widget.children), len(self.sheets.parts))
            self.assertEqual(len(self.rows()), min(len(GAMES), self.sheets.flow.fit()))

    def test_only_the_themes_classes_are_used(self):
        with open(os.path.join(HERE, "..", "CONTRACT.md"), encoding="utf-8") as f:
            contract = f.read()
        self.sheets.open_link()
        self.sheets.failed("x", "y")

        def classes(w):
            out = set(w.css)
            for c in w.children:
                out |= classes(c)
            return out
        for name in classes(self.sheets.widget):
            self.assertIn("`%s`" % name, contract)


if __name__ == "__main__":
    if "--api" in sys.argv:
        unittest.main(argv=sys.argv[:1], exit=False)
        print("\n".join(sorted(T.USED)))
    else:
        unittest.main()
