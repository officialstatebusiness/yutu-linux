"""Screen pictures: the folder, the stand-in, the Linux command (made up here), and the server's safety rules.

The server tests run against server.py with the two shots hooks in it. Until they are added to the real file, the
test adds them to a copy in memory, so the hooks themselves are checked too.
"""

import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

from yutumenu import server as S, shots  # noqa: E402
import test_server  # noqa: E402

HOOKS = (
    ("from . import prefs\n", "from . import prefs, shots\n"),
    ('            if path in ("/api/icon", "/api/cover"):\n',
     '            if path == "/api/shots":\n'
     '                return self._json(shots.listing(menu.system))\n'
     '            if path == "/api/shot":\n'
     '                found = shots.file_for(menu.system, query.get("id", [""])[0])\n'
     '                if not found:\n'
     '                    return self._send(404, "Not found")\n'
     '                return self._file(found, {".png": "image/png"}, cache="private, max-age=3600", cap=shots.MAX_BYTES)\n'
     '            if path in ("/api/icon", "/api/cover"):\n'),
    ('                result = menu.system.act(body["op"], body.get("args") or {})\n',
     '                result = (shots.take(menu.system, body.get("args")) if body["op"] == "shot-take"\n'
     '                          else menu.system.act(body["op"], body.get("args") or {}))\n'),
)


def hooked_server():
    if hasattr(S, "shots"):
        return S
    with open(S.__file__, encoding="utf-8") as fh:
        text = fh.read()
    for old, new in HOOKS:
        assert text.count(old) == 1, "hook point must occur exactly once: %r" % old
        text = text.replace(old, new)
    module = types.ModuleType("yutumenu.server_with_shots")
    module.__package__ = "yutumenu"
    exec(compile(text, S.__file__, "exec"), module.__dict__)
    return module


class Computer:
    def __init__(self, home, mode="mac"):
        self.env = {"HOME": home}
        self.mode = mode


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        shots._state.update(pending=False, error="")

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_and_configured_folder(self):
        self.assertEqual(shots.pictures_dir({"HOME": self.home}), os.path.join(self.home, "Pictures", "Game Menu"))
        os.makedirs(os.path.join(self.home, ".config"))
        with open(os.path.join(self.home, ".config", "user-dirs.dirs"), "w", encoding="utf-8") as fh:
            fh.write('# x\nXDG_PICTURES_DIR="$HOME/Bilder"\n')
        self.assertEqual(shots.pictures_dir({"HOME": self.home}), os.path.join(self.home, "Bilder", "Game Menu"))
        self.assertEqual(shots.pictures_dir({"HOME": self.home, "XDG_PICTURES_DIR": "relative"}),
                         os.path.join(self.home, "Pictures", "Game Menu"))

    def test_mac_draws_a_stand_in_and_runs_nothing(self):
        computer = Computer(self.home)
        run = mock.Mock(side_effect=AssertionError("the Mac screen must not be captured"))
        first = shots.take(computer, {}, run=run)
        second = shots.take(computer, {"delay": 0}, run=run)
        self.assertTrue(first["ok"] and first["standin"] and second["ok"])
        self.assertNotEqual(first["id"], second["id"])
        listed = shots.listing(computer)
        self.assertEqual([s["id"] for s in listed["shots"]], [second["id"], first["id"]])
        self.assertTrue(listed["folder"].startswith("~"))
        path = shots.file_for(computer, first["id"])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(len(os.listdir(os.path.dirname(path))), 2, "no temporary files left")

    def test_linux_uses_grim_from_an_argument_list(self):
        seen = []

        def run(argv, **kw):
            seen.append((argv, kw))
            with open(argv[-1], "wb") as fh:
                fh.write(shots.standin_png(20, 20))
            return subprocess.CompletedProcess(argv, 0)

        result = shots.take(Computer(self.home, "linux"), {}, run=run, which=lambda n: "/usr/bin/" + n)
        self.assertTrue(result["ok"])
        self.assertTrue(result["id"].startswith("shot-"))
        self.assertEqual(seen[0][0][:3], ["grim", "-t", "png"])
        self.assertNotIn("shell", seen[0][1])

    def test_linux_failures_say_so_and_leave_nothing(self):
        computer = Computer(self.home, "linux")
        self.assertIn("grim", shots.take(computer, {}, which=lambda n: None)["error"])
        for run in (lambda argv, **kw: subprocess.CompletedProcess(argv, 1),
                    mock.Mock(side_effect=subprocess.TimeoutExpired("grim", 20)),
                    mock.Mock(side_effect=OSError())):
            self.assertFalse(shots.take(computer, {}, run=run, which=lambda n: n)["ok"])
            self.assertEqual(os.listdir(shots.pictures_dir(computer.env)), [])
            self.assertFalse(shots._state["pending"])

    def test_delay_is_from_a_short_list_and_one_at_a_time(self):
        computer = Computer(self.home)
        for bad in (-1, 3, "5", True, 5.0, None):
            self.assertFalse(shots.take(computer, {"delay": bad})["ok"], bad)
        with mock.patch.object(shots.threading, "Timer") as timer:
            self.assertTrue(shots.take(computer, {"delay": 5})["pending"])
            self.assertFalse(shots.take(computer, {})["ok"])
            self.assertEqual(timer.call_args[0][0], 5)
            timer.call_args[0][1]()
        self.assertEqual(len(shots.listing(computer)["shots"]), 1)
        self.assertFalse(shots.listing(computer)["pending"])

    def test_only_its_own_plain_files_are_offered(self):
        computer = Computer(self.home)
        folder = shots.pictures_dir(computer.env)
        os.makedirs(folder)
        secret = os.path.join(self.home, "secret.png")
        for name in (secret, os.path.join(folder, "holiday.png")):
            with open(name, "wb") as fh:
                fh.write(b"x")
        os.symlink(secret, os.path.join(folder, "shot-20260101-000000.png"))
        os.mkdir(os.path.join(folder, "shot-20260101-000001.png"))
        self.assertEqual(shots.listing(computer)["shots"], [])
        for asked in ("holiday.png", "shot-20260101-000000.png", "../../secret.png", secret, "", "."):
            self.assertIsNone(shots.file_for(computer, asked), asked)


class Served(test_server.Case):
    def setUp(self):
        self.real = test_server.S
        test_server.S = hooked_server()
        try:
            super().setUp()
        finally:
            test_server.S = self.real
        shots._state.update(pending=False, error="")
        self.system.env = {"HOME": self.tmp.name}
        self.system.mode = "mac"

    def post(self, headers):
        return self.ask("POST", "/api/act", headers=headers, body={"op": "shot-take", "args": {"delay": 0}})

    def test_token_and_header_rules(self):
        token = self.menu.token
        json_type = {"Content-Type": "application/json"}
        for path in ("/api/shots", "/api/shot?id=x"):
            self.assertEqual(self.status("GET", path), 403, path)
        self.assertEqual(self.status_of(self.post(json_type)), 403)
        self.assertEqual(self.status_of(self.post(dict(json_type, Cookie="yutu=" + token))), 403)
        self.assertEqual(shots.listing(self.system)["shots"], [])

        self.assertEqual(self.status_of(self.post(dict(json_type, **{"X-Yutu-Token": token}))), 200)
        self.assertEqual(self.system.acts, [], "the picture op is not passed on to the computer")
        name = shots.listing(self.system)["shots"][0]["id"]
        cookie = {"Cookie": "yutu=" + token}
        self.assertEqual(self.status("GET", "/api/shots", cookie), 200)
        self.assertEqual(self.status("GET", "/api/shot?id=" + name, cookie), 200)
        for bad in ("..%2F..%2Fetc%2Fpasswd", "%2Fetc%2Fpasswd", "nothing.png"):
            self.assertEqual(self.status("GET", "/api/shot?id=" + bad, cookie), 404, bad)

    # ask() in test_server returns (status, headers, body)
    def status_of(self, answer):
        return answer[0]

    def status(self, method, path, headers=None):
        return self.ask(method, path, headers=headers)[0]


if __name__ == "__main__":
    unittest.main()
