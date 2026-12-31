"""The safety net, the updates screen and the report. Temporary folders only; no browser, no real menu."""

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import care, report, safety, updates  # noqa: E402


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        self.env = {"HOME": os.path.join(self.root, "home"), "USER": "somebody", "XDG_RUNTIME_DIR": os.path.join(self.root, "run")}
        os.makedirs(self.env["HOME"])

    def put(self, path, text=""):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


class Gate(Temp):
    def setUp(self):
        Temp.setUp(self)
        self.here = os.path.join(self.root, "usr", "bin")
        os.makedirs(self.here)
        self.put("usr/lib/yutu-menu/installed-stamp", "one")
        self.asked, self.ran, self.answer, self.clock = [], [], None, 1000.0

    def keep_previous(self, care_js=True):
        for part in ("bin/yutu-menu", "lib/yutumenu/__init__.py", "web/index.html") + (("web/js/care.js",) if care_js else ()):
            self.put("usr/lib/yutu-menu/previous/" + part)

    def start(self, *args):
        def ask(*a):
            self.asked.append(a)
            return self.answer
        self.clock += 60
        safety.gate(["yutu-menu"] + list(args), self.here, self.env, ask=ask, run=lambda *a: self.ran.append(a), now=self.clock)

    def test_asks_only_after_two_unconfirmed_starts(self):
        self.keep_previous()
        self.start()
        self.start()
        self.assertEqual(self.asked, [])
        self.start()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.ran, [])                      # no answer: nothing changes

    def test_a_confirmed_start_clears_the_count(self):
        for _ in range(4):
            self.start()
            safety.confirm(self.env)
        self.assertEqual(self.asked, [])

    def test_hidden_checks_and_double_presses_are_not_counted(self):
        for word in (["run", "--hidden"], ["check"], ["show"], ["hide"], ["--help"]):
            self.start(*word)
        self.assertEqual(safety.load(self.env)["unconfirmed"], 0)
        safety.gate(["yutu-menu"], self.here, self.env, now=5000.0)
        safety.gate(["yutu-menu"], self.here, self.env, now=5002.0)
        self.assertEqual(safety.load(self.env)["unconfirmed"], 1)

    def test_going_back_is_a_choice_and_reversible(self):
        self.keep_previous()
        self.answer = "previous"
        for _ in range(3):
            self.start("--verbose")
        _exe, argv, env = self.ran[-1]
        self.assertTrue(argv[1].endswith(os.path.join("previous", "bin", "yutu-menu")))
        self.assertEqual(argv[2:], ["--verbose"])
        self.assertNotIn("YUTU_MENU_WEB", env)
        ran = len(self.ran)
        safety.gate(["yutu-menu"], os.path.dirname(argv[1]), self.env, run=lambda *a: self.ran.append(a))
        self.assertEqual(len(self.ran), ran)                 # the kept launcher does not hand over again
        self.assertTrue(safety.choose("current", self.here, self.env))
        del self.ran[:]
        self.start()
        self.assertEqual(self.ran, [])

    def test_a_new_update_gets_its_chance(self):
        self.keep_previous()
        safety.choose("previous", self.here, self.env)
        self.put("usr/lib/yutu-menu/installed-stamp", "two")
        self.start()
        self.assertEqual(self.ran, [])
        self.assertEqual(safety.load(self.env)["use"], "current")

    def test_an_old_previous_version_is_not_counted(self):
        self.keep_previous(care_js=False)
        safety.choose("previous", self.here, self.env)
        for _ in range(5):
            self.start()
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.ran), 5)

    def test_nothing_to_go_back_to(self):
        self.assertFalse(safety.choose("previous", self.here, self.env))


class Screen(Temp):
    def setUp(self):
        Temp.setUp(self)
        for part in ("bin/yutu-menu", "lib/yutumenu/__init__.py", "web/index.html"):
            self.put("prev/" + part)
        self.env["YUTU_MENU_PREVIOUS"] = os.path.join(self.root, "prev")
        self.screen = safety.Rescue(self.root, self.env)
        thread = threading.Thread(target=self.screen.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(self.screen.httpd.server_close)
        self.addCleanup(self.screen.httpd.shutdown)

    def ask(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.screen.port, timeout=5)
        try:
            conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers or {})
            r = conn.getresponse()
            return r.status, r.read().decode("utf-8")
        finally:
            conn.close()

    def test_page_needs_the_key_and_choices_need_the_token(self):
        self.assertEqual(self.ask("GET", "/")[0], 403)
        status, page = self.ask("GET", "/?k=" + self.screen.key)
        self.assertEqual(status, 200)
        self.assertIn("Go back to the previous version", page)
        self.assertEqual(self.ask("GET", "/?k=" + self.screen.key, {"Host": "elsewhere"})[0], 403)
        self.assertEqual(self.ask("POST", "/choose", {}, {"what": "previous"})[0], 403)
        good = {"X-Yutu-Token": self.screen.token}
        self.assertEqual(self.ask("POST", "/choose", good, {"what": "/bin/sh", "sure": True})[0], 400)
        for what in ("previous", "shutdown", "save:local"):                 # every action asks first
            self.assertEqual(self.ask("POST", "/choose", good, {"what": what})[0], 400)
        self.assertEqual(self.ask("POST", "/choose", good, {"what": "save:/etc", "sure": True})[0], 400)
        self.assertIsNone(self.screen.answer)
        self.assertEqual(self.ask("POST", "/choose", good, {"what": "previous", "sure": True})[0], 200)
        self.assertTrue(self.screen.done.wait(2))
        self.assertEqual(self.screen.answer, "previous")


class RescueFiles(Temp):
    """Saving files and shutting down from the rescue screen, with only the files the installer would copy."""

    def setUp(self):
        Temp.setUp(self)
        self.here = os.path.join(self.root, "usr", "bin")
        os.makedirs(self.here)
        source = os.path.join(HERE, "..", "lib", "yutumenu")
        rescue = os.path.join(self.root, "usr", "lib", "yutu-menu", "rescue")
        os.makedirs(rescue)
        for name in ("safety.py", "report.py", "backup.py", "games.py", "prefs.py"):
            shutil.copy(os.path.join(source, name), rescue)
        self.put("home/.config/yutu-menu/prefs.json", json.dumps({"settings": {"look": "red-core"}}))
        self.put("home/.local/share/Some game/slot1.sav", "progress")
        self.put("stick/YutuMenuCopy/copy.json", json.dumps({"yutu_menu_copy": 1, "page": {"yutu-menu-folders-1": "[1]"}}))
        _module, probe = safety.saver(self.here, self.env)
        backup = safety.load_backup(self.here)
        self.assertTrue(backup.__file__.startswith(rescue))
        self.stick = os.path.join(self.root, "stick")
        drives = lambda: [{"id": "0123456789abcdef", "name": "Test <stick>", "path": self.stick, "size": 0, "readonly": False}]
        box = backup.Backup(mode="linux", environ=self.env, drives=drives, running=lambda *a: None)
        folder = next(k for k, f in box.candidates().items() if f["title"] == "Some game")
        box.saves_add({"id": folder})
        patch = mock.patch.object(safety, "saver", lambda here, env: (backup, box))
        patch.start()
        self.addCleanup(patch.stop)
        self.box, self.folder = box, folder

    def files(self):
        return {os.path.join(d, n) for d, _dirs, names in os.walk(self.root) for n in names if "__pycache__" not in d}

    def test_save_on_this_computer_adds_and_never_removes(self):
        before = self.files()
        words = safety.save_files(self.here, self.env)
        self.assertIn("Game save folders copied: 1.", words)
        self.assertIn("Menu settings copied.", words)
        safety.save_files(self.here, self.env)
        after = self.files()
        self.assertTrue(before <= after)
        kept = os.path.join(self.box.data_home, "yutu-menu", "settings-backups")
        self.assertEqual(len(os.listdir(kept)), 2)
        self.assertEqual(len(os.listdir(os.path.join(self.box.store, self.folder))), 2)

    def test_save_to_a_stick_keeps_what_was_there(self):
        before = len(self.files())
        self.assertIn("to the drive", safety.save_files(self.here, self.env, "0123456789abcdef"))
        self.assertGreater(len(self.files()), before)
        top = os.path.join(self.stick, "YutuMenuCopy")
        with open(os.path.join(top, "copy.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["prefs"]["settings"]["look"], "red-core")
        self.assertEqual(data["page"], {"yutu-menu-folders-1": "[1]"})
        self.assertEqual(len([n for n in os.listdir(top) if n.endswith(".json")]), 2)
        self.assertIn("Not finished", safety.save_files(self.here, self.env, "f" * 16))

    def test_screen_offers_saving_and_escapes_drive_names(self):
        screen = safety.Rescue(self.here, self.env)
        self.addCleanup(screen.httpd.server_close)
        page = screen.page()
        for words in ("Save my files on this computer", "Save my files to Test &lt;stick&gt;", "Shut down", "No, go back"):
            self.assertIn(words, page)

    def test_terminal_asks_before_doing(self):
        self.assertFalse(safety.sure("Go?", ask=lambda _q: ""))
        self.assertTrue(safety.sure("Go?", ask=lambda _q: " Y "))
        with mock.patch.object(safety, "sure", lambda q: False), mock.patch.object(safety, "save_files") as save, \
                mock.patch.object(safety, "shut_down") as down, mock.patch("sys.stdout"):
            self.assertEqual(safety.main(["--save"], self.here), 1)
            self.assertEqual(safety.main(["--shutdown"], self.here), 1)
        save.assert_not_called()
        down.assert_not_called()

    def test_shut_down_is_one_fixed_program_and_the_mac_pretends(self):
        ran = []

        def run(argv, **kw):
            ran.append((argv, kw.get("shell")))
            return mock.Mock(returncode=0)
        self.assertIn("pretends", safety.shut_down(self.env, "darwin", run))
        self.assertEqual(ran, [])
        self.assertEqual(safety.shut_down(self.env, "linux", run), "Shutting down.")
        self.assertEqual(ran, [(["systemctl", "poweroff"], None)])

    def test_missing_parts_are_said_plainly(self):
        mock.patch.stopall()
        with mock.patch.object(safety, "load_backup", side_effect=ImportError):
            self.assertIn("not possible", safety.save_files(self.here, self.env))
            self.assertEqual(safety.drive_list(self.here, self.env), [])

    def test_rescue_start_choice(self):
        with mock.patch.object(safety, "main", return_value=0) as main:
            with self.assertRaises(SystemExit):
                safety.gate(["yutu-menu", "rescue"], self.here, self.env)
        main.assert_called_once_with([], self.here)


class Updates(Temp):
    def look(self, data, mode="linux", game=False, now=1000):
        self.env["YUTU_MENU_UPDATE_STATUS"] = os.path.join(self.root, "status.json")
        if data is not None:
            self.put("status.json", data if isinstance(data, str) else json.dumps(data))
        return updates.view(self.env, mode, game=game, now=now)

    def news(self, state="downloading", updated=999, **item):
        return {"version": 1, "state": state, "updated": updated, "items": [dict({"name": "System", "done": 50, "total": 200}, **item)]}

    def test_nothing_connected_shows_no_bars(self):
        view = self.look(None)
        self.assertEqual((view["bars"], view["stand_in"]), ([], False))

    def test_the_mac_stand_in_says_so(self):
        view = self.look(None, mode="mac")
        self.assertTrue(view["stand_in"])
        self.assertIn("Nothing is being downloaded", view["headline"])

    def test_bars_come_from_the_numbers(self):
        self.assertEqual(self.look(self.news())["bars"][0]["percent"], 25)
        self.assertIsNone(self.look(self.news(total=None))["bars"][0]["percent"])
        self.assertIsNone(self.look(self.news(done="lots"))["bars"][0]["percent"])

    def test_waiting_for_a_game(self):
        self.assertIn("Waiting: a game", self.look(self.news("waiting"), game=True)["headline"])
        still = self.look(self.news(), game=True)
        self.assertEqual(still["headline"], "Downloading.")
        self.assertIn("has not stopped", still["note"])

    def test_old_news_and_bad_files_are_not_dressed_up(self):
        self.assertIn("No news", self.look(self.news(updated=100))["headline"])
        for bad in ("{", "[]", json.dumps({"version": 2})):
            self.assertEqual(self.look(bad)["bars"], [])

    def test_game_is_seen_in_the_process_list(self):
        def no_tool(*_a, **_k):
            raise OSError
        proc = os.path.join(self.root, "proc")
        self.put("proc/12/environ", "HOME=/x\0SteamAppId=0\0")
        self.assertFalse(updates.game_running(proc, no_tool))
        self.put("proc/13/environ", "SteamAppId=440\0")
        self.assertTrue(updates.game_running(proc, no_tool))


class Report(Temp):
    def test_saved_here_without_secrets(self):
        home = self.env["HOME"]
        self.put("home/.config/yutu-menu/prefs.json", json.dumps({"settings": {"look": "red-core", "wifiPassword": "hunter2abc"},
                                                                   "rows": {"play": ["app:private"]}}))
        self.put("home/.config/yutu-menu/senses-log.txt", "10:00:00 menu heard {\"words\": \"my diary\"}\n10:00:01 menu error \"camera gone\"\n")
        safety.log(self.env, "broke in %s/x by somebody password=hunter2 token: Abc123Abc123Abc123Abc123Abc123 /?k=zzz" % home)
        made = report.save(self.env, "linux")
        self.assertTrue(made["ok"])
        self.assertTrue(made["where"].startswith("~" + os.sep))
        path = home + made["where"][1:]
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for bad in (home, "somebody", "hunter2", "Abc123Abc", "zzz", "diary", "app:private"):
            self.assertNotIn(bad, text)
        for good in ("look: red-core", "camera gone", "broke in ~/x"):
            self.assertIn(good, text)

    def test_only_the_newest_are_kept(self):
        for _ in range(report.KEPT + 3):
            self.assertTrue(report.save(self.env)["ok"])
        self.assertEqual(len(os.listdir(report.folder(self.env))), report.KEPT)


class PageWords(Temp):
    def test_the_page_can_only_pick_a_word(self):
        class System:
            env, mode = self.env, "mac"
        safety.save(dict(safety.load(self.env), unconfirmed=2), self.env)
        self.assertTrue(care.act(System(), "care-start-ok", {})["ok"])
        self.assertEqual(safety.load(self.env)["unconfirmed"], 0)
        made = care.act(System(), "care-report", {"where": "/etc"})
        self.assertTrue(made["where"].startswith("~"))
        self.assertFalse(care.act(System(), "care-run", {})["ok"])


if __name__ == "__main__":
    unittest.main()
