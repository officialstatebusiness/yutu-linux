"""The search box's file finder: what it lists, what it never lists, and what it will open."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import find, system  # noqa: E402


class Spawn:
    def __init__(self):
        self.ran = []

    def start(self, argv, **more):
        self.ran.append(argv)
        return True, ""


class Fake:
    def __init__(self, home, real_files=True):
        self.env = {"HOME": home}
        self.real_files = real_files
        self.spawner = Spawn()
        self.on_hide = None


class FindCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self.tmp.name)
        self.sys = Fake(self.home)
        for name in ("Documents/tea notes.txt", "Documents/deep/more/tea list.pdf", "Documents/.tea secret.txt",
                     "Documents/.hid/tea inside.txt", "Documents/tea.sh", "Documents/tea.desktop", "Desktop/tea desk.txt",
                     "tea home.txt", "Pictures/tea.png"):
            self.make(name)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, name):
        path = os.path.join(self.home, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        return path

    def names(self, query="tea"):
        return sorted(f["name"] for f in find.search(self.sys, query)["files"])

    def test_only_own_folders_and_safe_kinds(self):
        self.assertEqual(self.names(), ["tea list.pdf", "tea notes.txt", "tea.png"])

    def test_answer_has_no_paths(self):
        for f in find.search(self.sys, "tea")["files"]:
            self.assertEqual(sorted(f), ["id", "kind", "name", "where"])
            self.assertNotIn(os.sep, f["id"] + f["name"] + f["where"])

    def test_links_are_skipped(self):
        outside = self.make("outside/tea private.txt")
        os.symlink(outside, os.path.join(self.home, "Documents", "tea link.txt"))
        os.symlink(os.path.dirname(outside), os.path.join(self.home, "Documents", "tea folder"))
        os.symlink(os.path.dirname(outside), os.path.join(self.home, "Music"))
        self.assertNotIn("tea private.txt", self.names())
        self.assertNotIn("tea link.txt", self.names())

    def test_short_or_empty_query(self):
        self.assertEqual(self.names("t"), [])
        self.assertEqual(self.names("   "), [])

    def test_bounds(self):
        for n in range(40):
            self.make("Downloads/tea %02d.txt" % n)
        answer = find.search(self.sys, "tea")
        self.assertEqual(len(answer["files"]), find.MAX_RESULTS)
        self.assertTrue(answer["more"])
        ticks = iter(range(0, 1000, 10))
        slow = find.search(self.sys, "tea", clock=lambda: next(ticks))
        self.assertEqual(slow["files"], [])
        self.assertTrue(slow["more"])

    def test_count_bound(self):
        old, find.MAX_SEEN = find.MAX_SEEN, 1
        try:
            self.assertTrue(find.search(self.sys, "tea")["more"])
        finally:
            find.MAX_SEEN = old

    def test_open_by_id_only(self):
        one = find.search(self.sys, "tea notes")["files"][0]
        self.assertTrue(find.open_file(self.sys, {"id": one["id"]})["ok"])
        self.assertEqual(self.sys.spawner.ran, [["xdg-open", os.path.join(self.home, "Documents", "tea notes.txt")]])
        for bad in ({}, {"id": "file:nothing"}, {"id": "/etc/passwd"}, {"id": 5}, {"path": "/etc/passwd"}, None):
            self.assertFalse(find.open_file(self.sys, bad)["ok"])
        self.assertEqual(len(self.sys.spawner.ran), 1)

    def test_swapped_for_a_link_is_refused(self):
        one = find.search(self.sys, "tea notes")["files"][0]
        path = os.path.join(self.home, "Documents", "tea notes.txt")
        os.unlink(path)
        os.symlink(self.make("tea home.txt"), path)
        self.assertFalse(find.open_file(self.sys, {"id": one["id"]})["ok"])
        self.assertEqual(self.sys.spawner.ran, [])

    def test_folder_names_from_the_desktop_settings(self):
        self.make(".config/user-dirs.dirs")
        with open(os.path.join(self.home, ".config/user-dirs.dirs"), "w", encoding="utf-8") as fh:
            fh.write('XDG_DOCUMENTS_DIR="$HOME/Papers"\nXDG_PICTURES_DIR="$HOME/"\nXDG_MUSIC_DIR="$HOME/../.."\n')
        self.make("Papers/tea paper.txt")
        self.assertEqual(self.names(), ["tea paper.txt"])

    def test_test_stand_never_sees_real_files(self):
        stand = Fake(self.home, real_files=False)
        answer = find.search(stand, "tea")
        self.assertTrue(answer["standIn"])
        self.assertEqual([f["name"] for f in answer["files"]], ["Tea notes.txt"])
        self.assertTrue(find.open_file(stand, {"id": answer["files"][0]["id"]})["simulated"])
        self.assertEqual(stand.spawner.ran, [])

    def test_mac_is_a_test_stand(self):
        self.assertFalse(find.real(system.MacSystem({"HOME": self.home})))
        self.assertFalse(find.real(object()))


if __name__ == "__main__":
    unittest.main()
