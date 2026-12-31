"""The store client's game list (read from a made-up folder) and the menu's memory file."""

import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from yutumenu import games as G  # noqa: E402
from yutumenu import prefs as P  # noqa: E402


def manifest(game_id, name):
    return '"AppState"\n{\n\t"appid"\t\t"%s"\n\t"name"\t\t"%s"\n\t"StateFlags"\t\t"4"\n}\n' % (game_id, name)


class Games(unittest.TestCase):
    def build(self, tmp):
        root = os.path.join(tmp, "client")
        apps = os.path.join(root, "steamapps")
        other = os.path.join(tmp, "big drive", "steamapps")
        os.makedirs(apps)
        os.makedirs(other)
        with open(os.path.join(apps, "libraryfolders.vdf"), "w", encoding="utf-8") as fh:
            fh.write('"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'
                     % (root, os.path.join(tmp, "big drive")))
        for folder, game_id, name in ((apps, "100", "Night River"), (apps, "200", "Proton 9.0"),
                                      (apps, "abc", "Bad Id"), (apps, "300", ""), (other, "400", 'A "Quoted" Game'),
                                      (other, "100", "Night River (seen twice)")):
            with open(os.path.join(folder, "appmanifest_%s.acf" % game_id), "w", encoding="utf-8") as fh:
                fh.write(manifest(game_id, name.replace('"', '\\"')))
        cover_dir = os.path.join(root, "appcache", "librarycache", "100")
        os.makedirs(cover_dir)
        open(os.path.join(cover_dir, "library_600x900.jpg"), "wb").close()
        return root

    def test_find(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.build(tmp)
            found = G.find("linux", roots=[root, os.path.join(tmp, "not there")])
            self.assertEqual([g["title"] for g in found], ['A "Quoted" Game', "Night River"])
            by_id = {g["game_id"]: g for g in found}
            self.assertTrue(by_id["100"]["cover"].endswith("library_600x900.jpg"))
            self.assertIsNone(by_id["400"]["cover"])

    def test_nothing_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(G.find("linux", {"HOME": tmp}), [])

    def test_launch_is_an_argument_list(self):
        self.assertEqual(G.launch_argv("linux", "100")[0], "steam")
        self.assertEqual(G.launch_argv("mac", "100")[0], "open")
        self.assertEqual(len(G.launch_argv("linux", "100")), 2)
        for bad in ("", "12a", "1; rm -rf ~", "../1", "1" * 13):
            with self.assertRaises(ValueError):
                G.launch_argv("linux", bad)

    def test_cover_needs_a_plain_number(self):
        self.assertIsNone(G.cover_path("/tmp", "../../etc"))


class Prefs(unittest.TestCase):
    GOOD = {"settings": {"look": "ember-tea", "material": "auto", "depth": "deep", "captions": True,
                         "sounds": False, "drift": False, "pad": True},
            "rows": {"play": ["client:100"], "apps": ["app:tea", "action:desktop"]}, "pos": [0, 1], "row": 1}

    def test_round_trip_and_private_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp}
            self.assertEqual(P.load(env), {})
            self.assertTrue(P.save(self.GOOD, env))
            self.assertEqual(P.load(env), self.GOOD)
            p = P.path(env)
            self.assertEqual(p, os.path.join(tmp, ".config", "yutu-menu", "prefs.json"))
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
            self.assertEqual([n for n in os.listdir(os.path.dirname(p)) if n.endswith(".tmp")], [])

    def test_config_home_is_respected(self):
        self.assertEqual(P.path({"HOME": "/h", "XDG_CONFIG_HOME": "/c"}), "/c/yutu-menu/prefs.json")

    def test_clean_drops_what_it_does_not_know(self):
        dirty = {"settings": {"look": 7, "captions": "yes", "sounds": True, "evil": "x", "material": "m" * 99},
                 "rows": {"play": ["ok", 5, "", "x" * 999, None], "apps": "not a list", "other": ["a"]},
                 "pos": [0, -1], "row": True, "command": "rm -rf ~"}
        self.assertEqual(P.clean(dirty), {"settings": {"sounds": True}, "rows": {"play": ["ok"]}})
        self.assertEqual(P.clean("nonsense"), {})
        self.assertEqual(P.clean(None), {})
        self.assertEqual(len(P.clean({"rows": {"play": ["t%d" % i for i in range(999)]}})["rows"]["play"]), P.MAX_TILES)

    def test_broken_file_is_the_same_as_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp}
            os.makedirs(os.path.dirname(P.path(env)))
            with open(P.path(env), "w", encoding="utf-8") as fh:
                fh.write("{ this is not json")
            self.assertEqual(P.load(env), {})
            with open(P.path(env), "w", encoding="utf-8") as fh:
                json.dump(["a", "list"], fh)
            self.assertEqual(P.load(env), {})

    def test_save_fails_politely(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = os.path.join(tmp, "file-not-folder")
            open(blocker, "w").close()
            self.assertFalse(P.save(self.GOOD, {"HOME": tmp, "XDG_CONFIG_HOME": blocker}))


if __name__ == "__main__":
    unittest.main()
