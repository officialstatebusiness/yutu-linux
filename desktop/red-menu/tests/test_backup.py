"""Save copies and the memory stick (lib/yutumenu/backup.py). Temporary folders only: no real drive, no real save."""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import backup as B  # noqa: E402
from yutumenu import prefs  # noqa: E402


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def get(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Box:
    """A computer with the actions attached, the way server.py will have it."""

    def __init__(self, root, running=None):
        self.home = os.path.join(root, "home")
        self.stick = os.path.join(root, "stick")
        os.makedirs(self.home)
        os.makedirs(self.stick)
        self.env = {"HOME": self.home}
        self.busy = False
        self.service = B.Backup(environ=self.env, running=running or (lambda f, g: self.busy),
                                drives=lambda: [{"id": "d1", "name": "Test stick", "path": self.stick, "size": 0, "readonly": False}])
        B.attach(self, self.service)

    def do(self, op, **args):
        return getattr(self, "op_" + op)(args)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.box = Box(os.path.join(self.root, "a"))
        self.save = os.path.join(self.box.home, ".local", "share", "Tea Game")
        put(os.path.join(self.save, "slot1.sav"), "one")
        put(os.path.join(self.save, "deep", "slot2.sav"), "two")
        self.outside = os.path.join(self.root, "outside")
        put(os.path.join(self.outside, "secret"), "secret")

    def tearDown(self):
        self.tmp.cleanup()

    def add(self):
        found = [f for f in self.box.do("saves_candidates")["folders"] if f["title"] == "Tea Game"]
        self.assertTrue(self.box.do("saves_add", id=found[0]["id"])["ok"])
        return found[0]["id"]

    def copies(self, key):
        return next(f for f in self.box.do("saves_list")["folders"] if f["id"] == key)["backups"]


class Saves(Case):
    def test_only_listed_folders(self):
        put(os.path.join(self.box.home, ".local", "share", "keyrings", "k"), "x")
        os.symlink(self.outside, os.path.join(self.box.home, ".local", "share", "linked"))
        titles = [f["title"] for f in self.box.do("saves_candidates")["folders"]]
        self.assertEqual(titles, ["Tea Game"])
        for bad in ("../..", self.save, "0" * 16, None, 5):
            self.assertFalse(self.box.do("saves_add", id=bad)["ok"])
            self.assertFalse(self.box.do("saves_backup", folder=bad)["ok"])
        key = self.box.do("saves_candidates")["folders"][0]["id"]
        self.assertFalse(self.box.do("saves_backup", folder=key)["ok"], "offered but not added")

    def test_back_up_and_return(self):
        key = self.add()
        self.assertTrue(self.box.do("saves_backup", folder=key)["ok"])
        first = self.copies(key)[0]["id"]
        put(os.path.join(self.save, "slot1.sav"), "changed")
        put(os.path.join(self.save, "slot3.sav"), "new")
        self.assertFalse(self.box.do("saves_restore", folder=key, backup=first)["ok"], "needs sure")
        res = self.box.do("saves_restore", folder=key, backup=first, sure=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(get(os.path.join(self.save, "slot1.sav")), "one")
        self.assertEqual(get(os.path.join(self.save, "slot3.sav")), "new", "a save is never deleted")
        kept = self.copies(key)[0]
        self.assertEqual(kept["why"], "Kept before going back")
        self.assertEqual(get(os.path.join(self.box.service.store, key, kept["id"], "files", "slot1.sav")), "changed")

    def test_links_are_not_followed(self):
        os.symlink(self.outside, os.path.join(self.save, "out"))
        os.symlink(os.path.join(self.outside, "secret"), os.path.join(self.save, "file-link"))
        key = self.add()
        self.assertIn("left out", self.box.do("saves_backup", folder=key)["words"])
        stamp = self.copies(key)[0]["id"]
        files = os.path.join(self.box.service.store, key, stamp, "files")
        self.assertEqual(sorted(os.listdir(files)), ["deep", "slot1.sav"])
        # a link put where a saved file or folder should go is left alone
        os.unlink(os.path.join(self.save, "slot1.sav"))
        os.symlink(os.path.join(self.outside, "secret"), os.path.join(self.save, "slot1.sav"))
        os.rename(os.path.join(self.save, "deep"), os.path.join(self.root, "moved"))
        os.symlink(self.outside, os.path.join(self.save, "deep"))
        res = self.box.do("saves_restore", folder=key, backup=stamp, sure=True)
        self.assertEqual(get(os.path.join(self.outside, "secret")), "secret")
        self.assertFalse(os.path.exists(os.path.join(self.outside, "slot2.sav")))
        self.assertIn("2 skipped", res.get("words", res.get("error")))

    def test_the_folder_itself_becomes_a_link(self):
        key = self.add()
        os.rename(self.save, self.save + ".moved")
        os.symlink(self.outside, self.save)
        self.assertFalse(self.box.do("saves_backup", folder=key)["ok"])

    def test_running_game_and_bad_copy_ids(self):
        key = self.add()
        self.box.do("saves_backup", folder=key)
        stamp = self.copies(key)[0]["id"]
        self.box.busy = True
        self.assertIn("running", self.box.do("saves_restore", folder=key, backup=stamp, sure=True)["error"])
        self.box.busy = False
        for bad in ("../x", "20000101-000000", None):
            self.assertFalse(self.box.do("saves_restore", folder=key, backup=bad, sure=True)["ok"])

    def test_nothing_changes_when_the_current_save_cannot_be_copied(self):
        key = self.add()
        self.box.do("saves_backup", folder=key)
        stamp = self.copies(key)[0]["id"]
        put(os.path.join(self.save, "slot1.sav"), "precious")
        os.chmod(os.path.join(self.save, "deep", "slot2.sav"), 0)
        if os.access(os.path.join(self.save, "deep", "slot2.sav"), os.R_OK):
            self.skipTest("running as root")
        self.assertFalse(self.box.do("saves_restore", folder=key, backup=stamp, sure=True)["ok"])
        self.assertEqual(get(os.path.join(self.save, "slot1.sav")), "precious")
        self.assertEqual(len(self.copies(key)), 1)

    def test_game_client_folder_is_known(self):
        root = os.path.join(self.box.home, ".local", "share", "Steam")
        put(os.path.join(root, "steamapps", "appmanifest_42.acf"), '"appid" "42"\n"name" "Cloud Tea"\n')
        put(os.path.join(root, "userdata", "7", "42", "remote", "a.sav"), "a")
        folders = self.box.do("saves_list")["folders"]
        self.assertEqual([(f["title"], f["known"]) for f in folders], [("Cloud Tea", True)])
        self.assertNotIn("Steam", [f["title"] for f in self.box.do("saves_candidates")["folders"]])


class Running(unittest.TestCase):
    def test_from_a_made_up_proc(self):
        with tempfile.TemporaryDirectory() as tmp:
            put(os.path.join(tmp, "proc", "99", "cmdline"), "run\0AppId=42\0")
            os.makedirs(os.path.join(tmp, "proc", "99", "fd"))
            save = os.path.join(tmp, "save")
            os.makedirs(save)
            proc = os.path.join(tmp, "proc")
            self.assertTrue(B.linux_running(save, "42", proc))
            self.assertFalse(B.linux_running(save, "4", proc))
            os.symlink(os.path.realpath(os.path.join(save, "x.sav")), os.path.join(proc, "99", "fd", "3"))
            self.assertTrue(B.linux_running(save, None, proc))
            self.assertIsNone(B.linux_running(save, None, os.path.join(tmp, "none")))


class Drives(unittest.TestCase):
    def test_only_removable(self):
        text = json.dumps({"blockdevices": [
            {"name": "nvme0n1", "rm": False, "tran": "nvme", "children": [{"name": "p2", "rm": False, "mountpoint": "/mnt/data", "size": 5}]},
            {"name": "sda", "rm": "1", "tran": "usb", "children": [{"name": "sda1", "rm": False, "mountpoint": "/run/media/me/TEA", "label": "TEA", "size": 9}]},
            {"name": "sdb", "rm": True, "mountpoint": "/"}]})
        self.assertEqual([d["name"] for d in B.removable_from_lsblk(text)], ["TEA"])
        self.assertEqual(B.removable_from_lsblk("junk"), [])


class Stick(Case):
    PAGE = {"yutu-menu-extras-1": '{"clock":false}'}

    def test_there_and_back(self):
        key = self.add()
        self.box.do("saves_backup", folder=key)
        prefs.save({"settings": {"sounds": False, "look": "red-core"}}, self.box.env)
        self.assertNotIn("path", self.box.do("stick_drives")["drives"][0])
        self.assertFalse(self.box.do("stick_export", drive=self.box.stick, page={})["ok"], "a path is not an id")
        self.assertTrue(self.box.do("stick_export", drive="d1", saves=True, page=dict(self.PAGE, other="1"))["ok"])

        other = Box(os.path.join(self.root, "b"))
        other.stick = self.box.stick
        prefs.save({"settings": {"sounds": True}}, other.env)
        look = other.do("stick_look", drive="d1", page={})
        self.assertIn("Setting sounds: on becomes off", look["changes"])
        self.assertIn("Home-screen switches: replaced", look["changes"])
        self.assertEqual(look["saveCopies"], 1)
        self.assertTrue(prefs.load(other.env)["settings"]["sounds"], "looking changes nothing")
        self.assertFalse(other.do("stick_import", drive="d1", mark="x", sure=True)["ok"])
        done = other.do("stick_import", drive="d1", mark=look["mark"], sure=True, page={})
        self.assertTrue(done["ok"], done)
        self.assertEqual(done["page"], self.PAGE)
        self.assertFalse(prefs.load(other.env)["settings"]["sounds"])
        keep = os.path.join(other.home, ".config", "yutu-menu", "before-import")
        self.assertTrue(json.loads(get(os.path.join(keep, os.listdir(keep)[0])))["prefs"]["settings"]["sounds"])
        listed = other.do("saves_list")["folders"][0]
        self.assertEqual((listed["title"], listed["here"], listed["backups"][0]["why"]), ("Tea Game", False, "From a memory stick"))

    def test_export_takes_the_saves_as_they_are_now(self):
        # nobody pressed "Copy now": the stick still gets today's save, and the export says so
        key = self.add()
        self.box.do("saves_backup", folder=key)
        put(os.path.join(self.save, "slot1.sav"), "one, played since")
        done = self.box.do("stick_export", drive="d1", saves=True, page={})
        self.assertTrue(done["ok"], done)
        self.assertIn("1 save folder copied as it is now first", done["words"])
        here = self.copies(key)
        self.assertEqual(len(here), 2, "a fresh copy beside the earlier one; nothing deleted")
        self.assertEqual(here[0]["why"], "Made for a memory stick")
        box = os.path.join(self.box.stick, B.COPY_FOLDER, "saves", key)
        on_stick = sorted(os.listdir(box))
        self.assertEqual(len(on_stick), 2)
        self.assertEqual(get(os.path.join(box, on_stick[-1], "files", "slot1.sav")), "one, played since")
        # nothing changed since: no second, identical copy, here or on the stick
        again = self.box.do("stick_export", drive="d1", saves=True, page={})
        self.assertNotIn("as it is now", again["words"])
        self.assertIn("0 new save copies", again["words"])
        self.assertEqual(len(self.copies(key)), 2)
        # settings only: the saves are left alone
        put(os.path.join(self.save, "slot1.sav"), "three")
        self.box.do("stick_export", drive="d1", saves=False, page={})
        self.assertEqual(len(self.copies(key)), 2)

    def test_export_goes_on_past_a_save_folder_it_cannot_copy(self):
        key = self.add()
        os.remove(os.path.join(self.save, "slot1.sav"))
        os.remove(os.path.join(self.save, "deep", "slot2.sav"))      # an empty save folder cannot be copied
        done = self.box.do("stick_export", drive="d1", saves=True, page={})
        self.assertTrue(done["ok"], done)
        self.assertIn("1 save folder could not be copied", done["words"])
        self.assertTrue(os.path.isfile(os.path.join(self.box.stick, B.COPY_FOLDER, "copy.json")), "the settings still went")
        self.assertEqual(self.copies(key), [])

    def test_hostile_stick(self):
        top = os.path.join(self.box.stick, B.COPY_FOLDER)
        os.symlink(self.outside, top)
        self.assertFalse(self.box.do("stick_export", drive="d1", page={})["ok"])
        self.assertEqual(os.listdir(self.outside), ["secret"])
        os.unlink(top)
        put(os.path.join(top, "copy.json"), '{"yutu_menu_copy": 1, "prefs": {"settings": {"evil": "x"}}, "page": {"bad": "1"}}')
        os.makedirs(os.path.join(top, "saves", "a" * 16, "20260101-000000"))
        os.symlink(self.outside, os.path.join(top, "saves", "a" * 16, "20260101-000000", "files"))
        look = self.box.do("stick_look", drive="d1", page={})
        self.assertEqual((look["changes"], look["saveCopies"]), ([], 0))


class Standin(unittest.TestCase):
    def test_mac_test_stand_stays_in_its_own_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = B.Backup(mode="mac", environ={"HOME": tmp})
            drive = service.stick_drives({})["drives"][0]
            self.assertIn("Stand-in", drive["name"])
            folders = service.saves_candidates({})["folders"]
            self.assertEqual([f["title"] for f in folders], ["Practice game (stand-in)"])
            self.assertTrue(service.root.startswith(tmp) and service.store.startswith(service.root))


if __name__ == "__main__":
    unittest.main()
