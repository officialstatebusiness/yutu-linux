"""The tile file (design 5.2, 5.5; 12.1 "Tile file"): save and load, the .bak and starter fallbacks, unknown kinds
kept, limits, id and path checks, the lock, and hostile files. Temporary folders and fake data only.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_links.py"
"""

import fcntl
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import links as L  # noqa: E402
from moonterrace import model as M  # noqa: E402

NOW = 1766200000


def game(ref, source="client", runner="", title="", played=0):
    return M.Game(M.game_key(source, runner, ref), source, runner, ref, title or "Game " + ref, played)


class App(object):
    def __init__(self, categories):
        self.categories = categories


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home}
        self.path = M.tile_file_path(self.env)

    def tearDown(self):
        self.tmp.cleanup()

    def write_raw(self, data, path=None, mode="w"):
        path = path or self.path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as f:
            f.write(data)

    def write_json(self, obj, path=None):
        self.write_raw(json.dumps(obj), path)

    def sample(self):
        doc = L.empty_doc()
        doc, g = L.add(doc, M.LinkSpec("game", "client", "", "440"), NOW)
        doc, a = L.add(doc, M.LinkSpec("app", ref="org.example.Files"), NOW)
        doc, p = L.add(doc, M.LinkSpec("place", ref="/home/owner/Music"), NOW, title="Songs")
        doc, x = L.add(doc, M.LinkSpec("action", ref="desktop"), NOW)
        return doc, (g, a, p, x)


class SaveAndLoad(Base):
    def test_round_trip(self):
        doc, (g, a, p, x) = self.sample()
        doc = L.mark_opened(doc, a, NOW + 5)
        L.save(doc, self.env)
        got, where, _notes = L.load(self.env)
        self.assertEqual(where, "file")
        self.assertEqual(got.rows, doc.rows)
        self.assertEqual(got.tiles, doc.tiles)
        self.assertEqual(got.tiles[a].opened, NOW + 5)
        self.assertEqual(got.tiles[p].title, "Songs")
        self.assertEqual([r.id for r in got.rows], ["play", "apps"])
        self.assertEqual(got.rows[0].tiles, (g,))
        self.assertEqual(got.rows[1].tiles, (a, p, x))

    def test_exact_shape_and_left_out_empties(self):
        doc, (g, a, _p, _x) = self.sample()
        data = L.to_json(doc)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["rows"][0], {"id": "play", "title": "Play", "shape": "tall", "tiles": [g]})
        self.assertEqual(data["tiles"][g], {"kind": "game", "source": "client", "ref": "440", "added": NOW})
        self.assertEqual(data["tiles"][a], {"kind": "app", "ref": "org.example.Files", "added": NOW})
        self.assertEqual(data["unlinked"], [])
        self.assertFalse(data["first_run_done"])

    def test_atomic_owner_only_and_no_leftovers(self):
        doc, _ids = self.sample()
        L.save(doc, self.env)
        L.save(doc, self.env)
        folder = os.path.dirname(self.path)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(folder)), ["terrace.json", "terrace.json.bak", "terrace.lock"])

    def test_good_file_becomes_bak(self):
        doc, (g, _a, _p, _x) = self.sample()
        L.save(doc, self.env)
        doc2 = L.unlink(doc, g)
        L.save(doc2, self.env)
        with open(self.path + ".bak") as f:
            self.assertIn(g, json.load(f)["tiles"])
        with open(self.path) as f:
            self.assertNotIn(g, json.load(f)["tiles"])

    def test_broken_file_never_replaces_a_good_bak(self):
        doc, (g, _a, _p, _x) = self.sample()
        L.save(doc, self.env)
        L.save(doc, self.env)
        self.write_raw('{"rows": [tru')
        L.save(L.empty_doc(), self.env)
        with open(self.path + ".bak") as f:
            self.assertIn(g, json.load(f)["tiles"])

    def test_missing_everything(self):
        self.assertEqual(L.load(self.env)[:2], (None, "none"))


class Fallback(Base):
    def test_broken_file_falls_back_to_bak(self):
        doc, (g, _a, _p, _x) = self.sample()
        self.write_json(L.to_json(doc), self.path + ".bak")
        self.write_raw('{"version": 1, "rows": [')
        got, where, _n = L.load(self.env)
        self.assertEqual(where, "bak")
        self.assertIn(g, got.tiles)

    def test_both_broken_gives_none_and_edit_builds_the_starter(self):
        self.write_raw("not json")
        self.write_raw("\x00\x01", self.path + ".bak")
        self.assertEqual(L.load(self.env)[:2], (None, "none"))
        starter = lambda: L.starter_doc([game("10"), game("20")], ("org.example.Files",), NOW)  # noqa: E731
        got = L.edit(lambda d: d, self.env, starter=starter)
        self.assertEqual(len(got.rows[0].tiles), 2)
        self.assertTrue(got.first_run_done)
        self.assertEqual(L.load(self.env)[1], "file")

    def test_edit_without_starter_gives_two_empty_rows(self):
        got = L.edit(lambda d: d, self.env)
        self.assertEqual([(r.id, r.shape, r.tiles) for r in got.rows], [("play", "tall", ()), ("apps", "wide", ())])

    def test_hostile_files(self):
        cases = [b"", b"[]", b"null", b'"text"', b"{" * 100000, b'{"version": 2, "rows": [], "tiles": {}}',
                 b'{"version": true}', b'{"rows": {}, "tiles": {}}', b'{"rows": [], "tiles": []}',
                 b'{"rows": [], "tiles": {}, "x": 1' + b"9" * 5000 + b"}", b"\xff\xfe\xfd",
                 b'{"rows": [], "tiles": {}, "first_run_done": 1' + b"0" * 40 + b"}"]
        for data in cases:
            self.write_raw(data, mode="wb")
            doc, where, _n = L.load(self.env)
            self.assertIsNone(doc, data[:40])
            self.assertEqual(where, "none")

    def test_too_big_is_broken(self):
        big = b'{"rows": [], "tiles": {}, "pad": "' + b"x" * M.MAX_TILE_FILE_BYTES + b'"}'
        self.write_raw(big, mode="wb")
        self.assertEqual(L.load(self.env)[1], "none")

    def test_folder_and_pipe_in_place_of_the_file(self):
        os.makedirs(self.path)
        self.assertEqual(L.load(self.env)[1], "none")
        os.rmdir(self.path)
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.path)
            self.assertEqual(L.load(self.env)[1], "none")      # and it did not block

    def test_empty_object_is_a_usable_file(self):
        self.write_raw("{}")
        doc, where, _n = L.load(self.env)
        self.assertEqual(where, "file")
        self.assertEqual([r.id for r in doc.rows], ["play", "apps"])


class Tolerance(Base):
    def test_unknown_kinds_and_bad_tiles_are_kept_unchanged(self):
        odd = {"kind": "hologram", "beam": [1, 2, {"x": "y"}]}
        bad_app = {"kind": "app", "ref": "../../etc/passwd"}
        bad_place = {"kind": "place", "ref": "relative/folder"}
        bad_game = {"kind": "game", "source": "client", "ref": "1;2"}
        wrong_type = {"kind": "place", "ref": "/ok", "added": "yesterday"}
        web = {"kind": "web", "ref": "https://example.org/x"}
        data = {"version": 1, "rows": [{"id": "apps", "title": "Apps", "shape": "wide",
                                        "tiles": ["k1", "k2", "k3", "k4", "k5", "k6"]}],
                "tiles": {"k1": odd, "k2": bad_app, "k3": bad_place, "k4": bad_game, "k5": wrong_type, "k6": web}}
        self.write_json(data)
        doc, where, notes = L.load(self.env)
        self.assertEqual(where, "file")
        self.assertEqual(doc.tiles["k1"].raw, odd)
        self.assertEqual(doc.tiles["k1"].kind, "hologram")
        for k in ("k2", "k3", "k4", "k5"):
            self.assertIsNotNone(doc.tiles[k].raw, k)
            self.assertFalse(M.openable(doc.tiles[k]))
        self.assertIsNone(doc.tiles["k6"].raw)                 # a stage 2 kind is understood, shown as Change link
        self.assertFalse(M.openable(doc.tiles["k6"]))
        self.assertTrue(notes)
        L.save(doc, self.env)
        with open(self.path) as f:
            back = json.load(f)
        for k, obj in (("k1", odd), ("k2", bad_app), ("k3", bad_place), ("k4", bad_game), ("k5", wrong_type)):
            self.assertEqual(back["tiles"][k], obj)
        self.assertEqual(back["rows"][1]["tiles"], ["k1", "k2", "k3", "k4", "k5", "k6"])

    def test_rows_are_checked(self):
        data = {"rows": [{"id": "play", "shape": "round", "tiles": ["a1", "a1", "missing", 5]},
                         {"id": "play", "shape": "tall", "tiles": []},
                         {"id": "../x", "shape": "tall", "tiles": []},
                         {"id": "mine", "shape": "hexagon", "tiles": []},
                         {"id": "extra", "shape": "wide", "tiles": ["a1", "b2"]},
                         "not a row"],
                "tiles": {"a1": {"kind": "action", "ref": "desktop"}, "b2": {"kind": "action", "ref": "talk"},
                          "orphan": {"kind": "action", "ref": "talk"}, "bad id!": {"kind": "app", "ref": "x"}}}
        self.write_json(data)
        doc, _w, _n = L.load(self.env)
        self.assertEqual([r.id for r in doc.rows], ["play", "apps", "mine", "extra"])
        self.assertEqual(doc.rows[0].shape, "tall")
        self.assertEqual(doc.rows[2].shape, "wide")            # an unknown shape: the row stays, made wide
        self.assertEqual(doc.rows[0].tiles, ("a1",))
        self.assertEqual(doc.rows[3].tiles, ("b2",))           # a tile sits in one row only; first wins
        self.assertNotIn("orphan", doc.tiles)                  # in no row: dropped
        self.assertNotIn("bad id!", doc.tiles)

    def test_limits(self):
        rows = [{"id": "r%d" % i, "shape": "wide", "tiles": []} for i in range(12)]
        tiles = {}
        ids = []
        for i in range(M.MAX_TILES_PER_ROW + 30):
            tid = "t%08x" % i
            tiles[tid] = {"kind": "action", "ref": "desktop", "title": "x" * 300}
            ids.append(tid)
        rows.insert(0, {"id": "apps", "shape": "wide", "tiles": ids})
        unlinked = ["client:%d" % i for i in range(M.MAX_UNLINKED + 50)] + ["bogus", "client:1;2"]
        self.write_json({"rows": rows, "tiles": tiles, "unlinked": unlinked, "first_run_done": True})
        doc, _w, _n = L.load(self.env)
        self.assertEqual(len(doc.rows), M.MAX_ROWS)
        self.assertEqual([r.id for r in doc.rows][:3], ["play", "apps", "r0"])   # a missing Play goes first
        self.assertEqual(len(doc.rows[1].tiles), M.MAX_TILES_PER_ROW)
        self.assertEqual(len(doc.tiles), M.MAX_TILES_PER_ROW)
        self.assertTrue(all(len(t.title) == M.MAX_TITLE for t in doc.tiles.values()))
        self.assertEqual(len(doc.unlinked), M.MAX_UNLINKED)
        self.assertEqual(doc.unlinked[0], "client:50")         # the oldest went
        self.assertTrue(doc.first_run_done)

    def test_line_breaks_in_ids(self):
        self.write_json({"rows": [{"id": "apps", "shape": "wide", "tiles": ["a1\n", "a2"]},
                                  {"id": "x\n", "shape": "wide", "tiles": []}],
                         "tiles": {"a1\n": {"kind": "action", "ref": "talk"},
                                   "a2": {"kind": "app", "ref": "org.example.Files\n"}},
                         "unlinked": ["client:1\n", "client:2"]})
        doc, _w, _n = L.load(self.env)
        self.assertEqual([r.id for r in doc.rows], ["play", "apps"])
        kept, a2 = doc.rows[1].tiles                           # "a1\n" is kept under a new id (3.6)
        self.assertEqual(a2, "a2")
        self.assertTrue(M.NEW_TILE_ID.match(kept))
        self.assertEqual(doc.tiles[kept].ref, "talk")
        self.assertNotIn("a1\n", doc.tiles)
        self.assertIsNotNone(doc.tiles["a2"].raw)
        self.assertEqual(doc.unlinked, ("client:2",))

    def test_many_rows_load_in_a_moment(self):
        """A damaged file of nothing but rows must not hang the load (it runs under the lock). 20,000 rows took
        about 5 s when every row was compared with every row kept before it."""
        import time
        rows = [{"id": "r%d" % i, "shape": "wide"} for i in range(20000)]
        data = json.dumps({"rows": rows, "tiles": {}}).encode("utf-8")
        start = time.monotonic()
        got = L.parse_bytes(data)
        took = time.monotonic() - start
        self.assertIsNotNone(got)
        self.assertEqual(len(got[0].rows), M.MAX_ROWS)
        self.assertEqual([r.id for r in got[0].rows][:4], ["play", "apps", "r0", "r1"])
        self.assertLess(took, 1.0)

    def test_tiles_of_rows_that_cannot_stay_are_kept_in_play_or_apps(self):
        """3.6: a tile is never removed without the owner asking. A row with an unknown shape stays (made wide);
        the tiles of a 9th row, or of a row with a bad or repeated id, go to the end of Play (games) or Apps."""
        tiles = {"g1": {"kind": "game", "source": "client", "ref": "440"},
                 "a1": {"kind": "action", "ref": "desktop"},
                 "m1": {"kind": "action", "ref": "talk"},
                 "x1": {"kind": "hologram"},
                 "b1": {"kind": "app", "ref": "org.example.Files"},
                 "d1": {"kind": "action", "ref": "appearance"}}
        rows = [{"id": "play", "shape": "tall", "tiles": []}, {"id": "apps", "shape": "wide", "tiles": ["a1"]},
                {"id": "mine", "shape": "square", "tiles": ["m1"]}]
        rows += [{"id": "r%d" % i, "shape": "wide", "tiles": []} for i in range(5)]       # 8 rows now
        rows.append({"id": "ninth", "shape": "wide", "tiles": ["g1", "x1"]})
        rows.append({"id": "BAD ID", "shape": "wide", "tiles": ["b1"]})
        rows.append({"id": "mine", "shape": "wide", "tiles": ["d1"]})                      # repeated id
        self.write_json({"rows": rows, "tiles": tiles})
        doc, where, _n = L.load(self.env)
        self.assertEqual(where, "file")
        self.assertEqual(len(doc.rows), M.MAX_ROWS)
        by_id = dict((r.id, r) for r in doc.rows)
        self.assertEqual(by_id["mine"].shape, "wide")
        self.assertEqual(by_id["mine"].tiles, ("m1",))
        self.assertNotIn("ninth", by_id)
        self.assertEqual(by_id["play"].tiles, ("g1",))
        self.assertEqual(by_id["apps"].tiles, ("a1", "x1", "b1", "d1"))
        self.assertEqual(sorted(doc.tiles), sorted(tiles))
        self.assertEqual(doc.tiles["x1"].raw, {"kind": "hologram"})
        L.save(doc, self.env)                                  # and a save keeps every one of them
        with open(self.path) as f:
            self.assertEqual(sorted(json.load(f)["tiles"]), sorted(tiles))

    def test_a_tile_id_run_cannot_take_gets_a_stable_new_id(self):
        """A tile "-x" would read as an option of `yutu-terrace run`: it is kept under a new id, the same on every
        load, so it opens (or shows Change link) like any other tile."""
        obj = {"kind": "app", "ref": "org.example.Files", "title": "Files"}
        self.write_json({"rows": [{"id": "apps", "shape": "wide", "tiles": ["-x", "--help", "ok1"]}],
                         "tiles": {"-x": obj, "--help": {"kind": "action", "ref": "talk"},
                                   "ok1": {"kind": "action", "ref": "desktop"}}})
        doc, _w, _n = L.load(self.env)
        first, second, ok1 = doc.rows[1].tiles
        self.assertEqual(ok1, "ok1")
        for tid in (first, second):
            self.assertTrue(M.NEW_TILE_ID.match(tid), tid)
            self.assertTrue(M.valid_run_target(tid))
            self.assertTrue(M.openable(doc.tiles[tid]))
        self.assertNotEqual(first, second)
        self.assertEqual(doc.tiles[first].ref, "org.example.Files")
        self.assertEqual(doc.tiles[first].title, "Files")
        self.assertNotIn("-x", doc.tiles)
        again, _w, _n = L.load(self.env)
        self.assertEqual(again.rows[1].tiles, doc.rows[1].tiles)   # the same ids on every load
        L.save(doc, self.env)
        with open(self.path) as f:
            back = json.load(f)
        self.assertEqual(back["rows"][1]["tiles"], [first, second, "ok1"])
        self.assertEqual(back["tiles"][first], obj)

    def test_undo_never_brings_back_an_id_run_cannot_take(self):
        doc = L.empty_doc()
        t = M.Tile("-x", "action", ref="desktop")
        got = L.restore(doc, t, "apps", 0)
        (tid,) = got.rows[1].tiles
        self.assertTrue(M.NEW_TILE_ID.match(tid))

    def test_titles_are_cleaned(self):
        self.write_json({"rows": [{"id": "apps", "shape": "wide", "tiles": ["a1"]}],
                         "tiles": {"a1": {"kind": "app", "ref": "org.example.Files",
                                          "title": "  Two\n\tlines\u202e here  "}}})
        doc, _w, _n = L.load(self.env)
        self.assertEqual(doc.tiles["a1"].title, "Two lines here")

    def test_extra_keys_of_an_understood_tile_are_dropped(self):
        self.write_json({"rows": [{"id": "apps", "shape": "wide", "tiles": ["a1"]}],
                         "tiles": {"a1": {"kind": "app", "ref": "org.example.Files", "source": "client",
                                          "secret": "x" * 1000}}})
        doc, _w, _n = L.load(self.env)
        self.assertEqual(L.tile_to_json(doc.tiles["a1"]), {"kind": "app", "ref": "org.example.Files"})


class Checks(unittest.TestCase):
    def check(self, spec):
        with self.assertRaises(ValueError):
            L.add(L.empty_doc(), spec, NOW)

    def test_ids_and_paths(self):
        self.check(M.LinkSpec("app", ref="-rf"))
        self.check(M.LinkSpec("app", ref="a/b"))
        self.check(M.LinkSpec("app", ref=""))
        self.check(M.LinkSpec("game", "client", "", "x" * 129))
        self.check(M.LinkSpec("game", "client", "", "1 2"))
        self.check(M.LinkSpec("game", "launcher", "zz", "abc"))
        self.check(M.LinkSpec("game", "elsewhere", "", "abc"))
        self.check(M.LinkSpec("place", ref="relative"))
        self.check(M.LinkSpec("place", ref="/a/../etc"))
        self.check(M.LinkSpec("place", ref="/a/./b"))
        self.check(M.LinkSpec("place", ref="//host/share"))
        self.check(M.LinkSpec("action", ref="format-disk"))
        self.check(M.LinkSpec("web", ref="file:///etc/passwd"))
        self.check(M.LinkSpec("web", ref="javascript:alert(1)"))
        self.check(M.LinkSpec("command", argv=()))
        self.check(M.LinkSpec("command", argv=("-x", "y")))
        self.check("app:org.example.Files")
        self.check(M.LinkSpec("app", ref="org.example.Files\n"))            # "$" alone would let this through
        self.check(M.LinkSpec("game", "client", "", "440\n"))
        self.check(M.LinkSpec("action", ref="talk\n"))
        ok, tid = L.add(L.empty_doc(), M.LinkSpec("game", "client", "", "a" * 128), NOW)
        self.assertIsNotNone(tid)
        ok, tid = L.add(L.empty_doc(), M.LinkSpec("web", ref="https://example.org/"), NOW)
        self.assertIsNotNone(tid)
        ok, tid = L.add(L.empty_doc(), M.LinkSpec("command", argv=("tool", "--flag")), NOW)
        self.assertEqual(ok.tiles[tid].argv, ("tool", "--flag"))

    def test_set_picture(self):
        doc, tid = L.add(L.empty_doc(), M.LinkSpec("action", ref="talk"), NOW)
        for bad in ("relative.png", "/a/../b.png", "auto", None):
            with self.assertRaises(ValueError):
                L.set_picture(doc, tid, bad)
        self.assertEqual(L.set_picture(doc, tid, "drawn").tiles[tid].picture, "drawn")
        self.assertEqual(L.set_picture(doc, tid, "/pics/a.png").tiles[tid].picture, "/pics/a.png")

    def test_unknown_ids(self):
        doc = L.empty_doc()
        for fn in (lambda: L.unlink(doc, "t00000001"), lambda: L.move(doc, "nope", 0),
                   lambda: L.rename(doc, "nope", "x"), lambda: L.mark_opened(doc, "nope", NOW),
                   lambda: L.restore(doc, M.Tile("t1", "action", ref="talk"), "nowhere", 0)):
            with self.assertRaises(KeyError):
                fn()


class Edits(Base):
    def test_add_places_and_dedupes(self):
        doc, (g, a, p, x) = self.sample()
        same, tid = L.add(doc, M.LinkSpec("app", ref="org.example.Files"), NOW)
        self.assertEqual(tid, a)
        self.assertIs(same, doc)
        doc2, front = L.add(doc, M.LinkSpec("app", ref="org.example.Other"), NOW, first=True)
        self.assertEqual(doc2.rows[1].tiles[0], front)
        self.assertTrue(M.NEW_TILE_ID.match(front))
        self.assertEqual(doc.rows[1].tiles, (a, p, x))         # never changed in place

    def test_full_row(self):
        doc = L.empty_doc()
        for i in range(M.MAX_TILES_PER_ROW):
            doc, tid = L.add(doc, M.LinkSpec("app", ref="org.example.A%d" % i), NOW)
            self.assertIsNotNone(tid)
        doc2, tid = L.add(doc, M.LinkSpec("app", ref="org.example.Late"), NOW)
        self.assertIsNone(tid)
        self.assertIs(doc2, doc)

    def test_unlink_and_undo(self):
        doc, (g, _a, _p, _x) = self.sample()
        tile = doc.tiles[g]
        gone = L.unlink(doc, g)
        self.assertNotIn(g, gone.tiles)
        self.assertEqual(gone.unlinked, ("client:440",))
        back = L.restore(gone, tile, "play", 0)
        self.assertEqual(back.rows[0].tiles, (g,))
        self.assertEqual(back.unlinked, ())

    def test_unlinked_game_not_added_again_by_itself(self):
        doc, (g, _a, _p, _x) = self.sample()
        doc = L.unlink(doc, g)
        doc = L.auto_add(doc, [game("440"), game("441")], NOW)
        keys = [M.game_key(doc.tiles[t].source, "", doc.tiles[t].ref) for t in doc.rows[0].tiles]
        self.assertEqual(keys, ["client:441"])
        self.assertTrue(doc.tiles[doc.rows[0].tiles[0]].new)
        again, tid = L.add(doc, M.LinkSpec("game", "client", "", "440"), NOW)    # the owner links it himself
        self.assertNotIn("client:440", again.unlinked)

    def test_auto_add_puts_new_games_first_in_order(self):
        doc, (g, _a, _p, _x) = self.sample()
        doc = L.auto_add(doc, [game("1"), game("2"), game("440")], NOW)
        refs = [doc.tiles[t].ref for t in doc.rows[0].tiles]
        self.assertEqual(refs, ["1", "2", "440"])
        self.assertFalse(doc.tiles[g].new)

    def test_move_rename_mark_opened(self):
        doc, (_g, a, p, x) = self.sample()
        doc = L.move(doc, x, 0)
        self.assertEqual(doc.rows[1].tiles, (x, a, p))
        doc = L.move(doc, x, 99)
        self.assertEqual(doc.rows[1].tiles, (a, p, x))
        doc = L.rename(doc, a, "  My files\n")
        self.assertEqual(doc.tiles[a].title, "My files")
        self.assertEqual(L.tile_title(doc.tiles[a]), "My files")
        doc = L.rename(doc, a, "")
        self.assertEqual(L.tile_title(doc.tiles[a], app_name="Files"), "Files")
        n = L.auto_add(doc, [game("7")], NOW)
        t7 = n.rows[0].tiles[0]
        n = L.mark_opened(n, t7, NOW + 60)
        self.assertEqual((n.tiles[t7].opened, n.tiles[t7].new), (NOW + 60, False))

    def test_relink_moves_between_rows_and_keeps_names(self):
        doc, (g, a, _p, _x) = self.sample()
        doc = L.rename(doc, a, "Mine")
        doc = L.set_picture(doc, a, "drawn")
        spec = M.LinkSpec("game", "launcher", "b", "abc")
        mended = L.relink(doc, a, spec, repair=True)
        self.assertIn(a, mended.rows[0].tiles)
        self.assertNotIn(a, mended.rows[1].tiles)
        t = mended.tiles[a]
        self.assertEqual((t.kind, t.runner, t.title, t.picture), ("game", "b", "Mine", "drawn"))
        t = L.relink(doc, a, spec).tiles[a]                  # it worked: the new thing brings its own name and picture
        self.assertEqual((t.kind, t.title, t.picture), ("game", "", ""))

    def test_relink_never_makes_a_second_tile_for_one_thing(self):
        doc, (g, a, _p, _x) = self.sample()
        self.assertIs(L.relink(doc, a, M.spec_of(doc.tiles[g])), doc)
        self.assertIs(L.relink(doc, a, M.spec_of(doc.tiles[a])), doc)

    def test_relink_fixes_a_broken_tile(self):
        self.write_json({"rows": [{"id": "apps", "shape": "wide", "tiles": ["k1"]}],
                         "tiles": {"k1": {"kind": "hologram", "title": "Old one"}}})
        doc, _w, _n = L.load(self.env)
        doc = L.relink(doc, "k1", M.LinkSpec("action", ref="talk"))
        self.assertIsNone(doc.tiles["k1"].raw)
        self.assertEqual(doc.tiles["k1"].title, "Old one")
        self.assertTrue(M.openable(doc.tiles["k1"]))

    def test_find_and_linked_specs(self):
        doc, (g, a, p, x) = self.sample()
        self.assertEqual(L.find(doc, M.LinkSpec("place", ref="/home/owner/Music")), p)
        self.assertIsNone(L.find(doc, M.LinkSpec("place", ref="/elsewhere")))
        self.assertEqual(L.linked_specs(doc), {"game:client:440", "app:org.example.Files",
                                               "place:/home/owner/Music", "action:desktop"})

    def test_tile_titles(self):
        self.assertEqual(L.tile_title(M.Tile("t1", "place", ref="/home/owner/Music")), "Music")
        self.assertEqual(L.tile_title(M.Tile("t1", "place", ref="/")), "/")
        self.assertEqual(L.tile_title(M.Tile("t1", "action", ref="ai-workspace")), "AI Code")
        self.assertEqual(L.tile_title(M.Tile("t1", "game", "client", "", "440"), game("440", title="Moon")), "Moon")

    def test_a_title_is_never_an_id(self):
        gone = M.Tile("t9", "game", "client", "", "440")
        self.assertEqual(L.tile_title(gone), "Unknown game")
        self.assertEqual(L.tile_title(M.Tile("t9", "app", ref="org.example.Files")), "Unknown app")
        self.assertEqual(L.tile_title(M.Tile("t9", "hologram", raw={"kind": "hologram"})), "Unknown link")
        self.assertEqual(L.tile_title(gone._replace(name="Moon")), "Moon")

    def test_the_last_name_is_kept_in_the_file(self):
        doc, (g, a, _p, _x) = self.sample()
        named = types.SimpleNamespace(name="Files")
        doc = L.remember_names(doc, {"client:440": game("440", title="Moon")}, {"org.example.Files": named})
        self.assertEqual((doc.tiles[g].name, doc.tiles[a].name, doc.tiles[g].title), ("Moon", "Files", ""))
        self.assertIs(L.remember_names(doc, {}, {}), doc)                     # gone now: the names stay
        self.assertTrue(L.save(doc, self.env))
        back = L.load(self.env)[0]
        self.assertEqual((L.tile_title(back.tiles[g]), L.tile_title(back.tiles[a])), ("Moon", "Files"))

    def test_the_home_folder_is_called_home(self):
        with mock.patch.dict(os.environ, {"HOME": "/home/sam"}):
            self.assertEqual(L.tile_title(M.Tile("t1", "place", ref="/home/sam")), "Home")

    def test_a_standard_folder_that_is_gone_keeps_its_title(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, ".config"))
            with open(os.path.join(home, ".config", "user-dirs.dirs"), "w") as f:
                f.write('XDG_DOCUMENTS_DIR="$HOME/Papers"\n')
            tile = M.Tile("t1", "place", ref=os.path.join(home, "Papers"))
            env = {"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}
            with mock.patch.dict(os.environ, env):
                self.assertFalse(os.path.isdir(tile.ref))
                self.assertEqual(L.tile_title(tile), "Documents")

    def test_a_renamed_tile_keeps_its_text(self):
        doc, tid = L.add(L.empty_doc(), M.LinkSpec("app", ref="org.example.Files"), NOW)
        for name in ("n" * 80, "Long name " * 20):
            doc = L.rename(doc, tid, name)
            kept = doc.tiles[tid].title
            self.assertEqual(kept, M.clean_title(name))
            for _ in range(3):                                 # written and read again, and renamed to what it shows
                doc = L.rename(L.from_json(json.loads(json.dumps(L.to_json(doc))))[0], tid, kept)
                self.assertEqual((doc.tiles[tid].title, doc.tiles[tid].raw), (kept, None))
                self.assertEqual(L.tile_title(doc.tiles[tid]), kept)
            self.assertEqual(L.tile_title(M.Tile("t1", "place", ref="/home/sam/Boats")), "Boats")

    def test_a_flood_of_new_games_stays_small(self):
        doc, (g, a, _p, _x) = self.sample()
        new = [game(str(i), played=100 - i) for i in range(1000, 1060)]
        out = L.auto_add(doc, new, NOW)
        self.assertEqual(len(out.rows[0].tiles), len(doc.rows[0].tiles) + M.FIRST_RUN_GAMES)
        self.assertEqual(out.tiles[out.rows[0].tiles[0]].ref, "1000")
        self.assertEqual(L.left_over(doc, new), 60 - M.FIRST_RUN_GAMES)
        self.assertEqual(L.left_over(doc, new[:5]), 0)


class Starter(unittest.TestCase):
    def test_starter_apps(self):
        apps = {"org.yutu.WebBrowser": App([]), "zz.files": App(["System", "FileManager"]),
                "aa.files": App("Utility;FileManager;"), "org.example.Term": App(["TerminalEmulator"]),
                "kitty": App(["TerminalEmulator"]),
                "org.yutu.MoonMirror": App([]), "bad id": App(["FileManager"])}
        self.assertEqual(L.starter_app_ids(apps), ("aa.files", "org.yutu.WebBrowser", "kitty",
                                                   "org.yutu.MoonMirror"))
        self.assertEqual(L.starter_app_ids({}), ())
        self.assertEqual(L.starter_app_ids(None), ())

    def test_the_starter_row_picks_no_hidden_entry(self):
        """With the menu entries this system ships: the terminal of the app grid, not the hidden one."""
        full_moon = os.path.join(HERE, "..", "..", "full-moon")
        with mock.patch.object(sys, "path", [os.path.join(full_moon, "system", "usr", "local", "lib", "yutu-dock")]
                               + sys.path):
            from yutudock import apps as dock_apps
        folder = os.path.join(HERE, "..", "..", "..", "tea", "applications")
        apps = dock_apps.scan({"HOME": "/nowhere"}, dirs=[folder])
        self.assertTrue(apps["foot"].nodisplay)
        ids = L.starter_app_ids(apps)
        self.assertIn("kitty", ids)
        self.assertNotIn("foot", ids)
        hidden = dock_apps.App("aa.files", {"Name": "Files", "Exec": "x", "Type": "Application", "NoDisplay": "true",
                                            "Categories": "FileManager;"})
        self.assertEqual(L.starter_app_ids({"aa.files": hidden}), ())

    def test_starter_doc(self):
        games = [game(str(i), played=100 - i) for i in range(20)] + [M.Game("x", "client", "", "1 2", "Bad")]
        doc = L.starter_doc(games, ("org.example.Files", "org.yutu.MoonMirror"), NOW)
        self.assertEqual(len(doc.rows[0].tiles), M.FIRST_RUN_GAMES)
        self.assertEqual([doc.tiles[t].ref for t in doc.rows[0].tiles], [str(i) for i in range(12)])
        apps = [(doc.tiles[t].kind, doc.tiles[t].ref) for t in doc.rows[1].tiles]
        self.assertEqual(apps, [("app", "org.example.Files"), ("app", "org.yutu.MoonMirror"),
                                ("action", "ai-workspace"), ("action", "desktop")])
        self.assertTrue(doc.first_run_done)

    def test_first_run_once(self):
        doc = L.empty_doc()
        doc, _t = L.add(doc, M.LinkSpec("game", "client", "", "3"), NOW)
        doc = doc._replace(unlinked=("client:4",))
        games = [game(str(i)) for i in range(30)]
        done = L.first_run(doc, games, NOW)
        refs = [done.tiles[t].ref for t in done.rows[0].tiles]
        self.assertEqual(len(refs), 1 + M.FIRST_RUN_GAMES)
        self.assertNotIn("4", refs)
        self.assertEqual(refs.count("3"), 1)
        self.assertTrue(done.first_run_done)
        self.assertIs(L.first_run(done, [game("99")], NOW), done)

    def test_the_first_run_waits_for_the_first_game(self):
        doc = L.first_run(L.empty_doc(), [], NOW)
        self.assertFalse(doc.first_run_done)
        self.assertTrue(L.first_run(doc, [game("1")], NOW).first_run_done)


class Lock(Base):
    def test_lock_is_exclusive(self):
        with L.locked(self.env):
            fd = os.open(M.tile_lock_path(self.env), os.O_RDWR)
            try:
                with self.assertRaises(OSError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
        fd = os.open(M.tile_lock_path(self.env), os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # free again afterwards
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def test_edit_holds_the_lock_while_changing(self):
        seen = []

        def change(doc):
            fd = os.open(M.tile_lock_path(self.env), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                seen.append("free")
            except OSError:
                seen.append("held")
            finally:
                os.close(fd)
            return L.add(doc, M.LinkSpec("action", ref="talk"), NOW)[0]

        L.edit(change, self.env)
        self.assertEqual(seen, ["held"])
        self.assertEqual(len(L.load(self.env)[0].rows[1].tiles), 1)

    def test_link_as_lock_file_is_refused(self):
        os.makedirs(os.path.dirname(self.path))
        target = os.path.join(self.tmp.name, "elsewhere")
        os.symlink(target, M.tile_lock_path(self.env))
        with self.assertRaises(OSError):
            with L.locked(self.env):
                pass
        self.assertFalse(os.path.exists(target))


if __name__ == "__main__":
    unittest.main()
