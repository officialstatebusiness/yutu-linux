"""The updater behind the downloads screen: plain figures in status.json, a pause while a game runs, nothing
installed that is not exactly the listed file. A real local web server; time is made up so nothing waits."""

import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import updater as U, updates  # noqa: E402


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


class Files(http.server.BaseHTTPRequestHandler):
    files, asked = {}, []

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = self.files.get(self.path)
        rng = self.headers.get("Range")
        Files.asked.append((self.path, rng))
        if body is None:
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        start = int(rng[6:-1]) if rng and rng.startswith("bytes=") and rng.endswith("-") else 0
        self.send_response(206 if start else 200)
        if start:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(body) - 1, len(body)))
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        self.wfile.write(body[start:])


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.5                  # every look at the clock is half a second later
        return self.t

    def sleep(self, s):
        self.t += s


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Files)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        Files.files, Files.asked = {"/system.tar": os.urandom(300 * 1024), "/game.pak": os.urandom(90 * 1024)}, []
        self.env = {"YUTU_MENU_UPDATE_STATUS": os.path.join(self.tmp.name, "run", "status.json"),
                    "YUTU_UPDATE_CACHE": os.path.join(self.tmp.name, "cache")}
        self.clock, self.playing, self.seen, self.ran = Clock(), [], [], []
        self.old_chunk, U.CHUNK = U.CHUNK, 8 * 1024

    def tearDown(self):
        U.CHUNK = self.old_chunk
        self.httpd.shutdown(); self.httpd.server_close(); self.tmp.cleanup()

    def item(self, path, name, sha=None, size=None):
        body = Files.files[path]
        return {"name": name, "url": self.base + path, "size": len(body) if size is None else size,
                "sha256": sha or hashlib.sha256(body).hexdigest()}

    def manifest(self, *items):
        path = os.path.join(self.tmp.name, "list.json")
        with open(path, "w") as fh:
            json.dump({"version": 1, "items": list(items)}, fh)
        return path

    def updater(self, game=None):
        def run(cmd, check=False):
            self.ran.append(cmd)
            return type("R", (), {"returncode": 0})()
        u = U.Updater(self.env, game=game or (lambda: False), clock=self.clock, sleep=self.clock.sleep, wall=lambda: 1766600000 + self.clock.t, run=run)
        write = u.write

        def watched(*a, **k):
            before = u.last_write
            write(*a, **k)
            if u.last_write != before:
                with open(self.env["YUTU_MENU_UPDATE_STATUS"]) as fh:
                    self.seen.append(json.load(fh))
        u.write = watched
        return u


class Updates(Case):
    def test_downloads_with_plain_figures_then_installs(self):
        ok, words = self.updater().update(self.manifest(self.item("/system.tar", "System files"), self.item("/game.pak", "A game")),
                                          ["install-step", "--yes"])
        self.assertTrue(ok, words)
        states = [s["state"] for s in self.seen]
        self.assertEqual((states[0], states[-2], states[-1]), ("downloading", "installing", "done"))
        figures = [s["items"][0]["done"] for s in self.seen if s["state"] == "downloading"]
        self.assertEqual(figures, sorted(figures), "the figures only go up")
        self.assertGreater(len(set(figures)), 3, "the screen gets news while it downloads")
        self.assertEqual(self.seen[-1]["items"], [{"name": "System files", "done": 300 * 1024, "total": 300 * 1024},
                                                   {"name": "A game", "done": 90 * 1024, "total": 90 * 1024}])
        for s in self.seen:
            self.assertEqual(set(s), {"version", "state", "updated", "items"}, "only what the interface in updates.py names")
        cache = self.env["YUTU_UPDATE_CACHE"]
        files = self.ran[0][2:]
        self.assertEqual(self.ran[0][:2], ["install-step", "--yes"])
        self.assertEqual([read(f) for f in files], [Files.files["/system.tar"], Files.files["/game.pak"]])
        self.assertTrue(all(os.path.dirname(f) == cache for f in files))
        # and the screen reads it
        view = updates.view(self.env, "linux", game=False, now=1766600000 + self.clock.t)
        self.assertEqual(view["headline"], "The last update finished.")
        self.assertEqual(view["bars"][0]["percent"], 100)

    def test_waits_while_a_game_runs_and_carries_on_where_it_stopped(self):
        state = {"n": 0}

        def game():                                 # a game starts part-way through, and is closed a while later
            state["n"] += 1
            return 4 <= state["n"] < 9
        ok, words = self.updater(game).update(self.manifest(self.item("/system.tar", "System files")))
        self.assertTrue(ok, words)
        states = [s["state"] for s in self.seen]
        self.assertIn("waiting", states)
        first_wait = states.index("waiting")
        self.assertEqual(states[first_wait:].count("downloading") >= 1 and states[-1], "done")
        paused_at = self.seen[first_wait]["items"][0]["done"]
        self.assertTrue(0 < paused_at < 300 * 1024, paused_at)
        waits = [s["updated"] for s in self.seen if s["state"] == "waiting"]
        self.assertGreaterEqual(len(waits), 2, "a fresh 'waiting' at least every 10 seconds, so the screen never calls it stopped")
        self.assertTrue(all(b - a <= U.BEAT + 1 for a, b in zip(waits, waits[1:])))
        self.assertEqual([r for _p, r in Files.asked], [None, "bytes=%d-" % paused_at], "the second request carries on, it does not start again")
        with open(os.path.join(self.env["YUTU_UPDATE_CACHE"], "0-system.tar"), "rb") as fh:
            self.assertEqual(fh.read(), Files.files["/system.tar"])

    def test_a_game_already_running_means_nothing_is_fetched_yet(self):
        state = {"n": 0}

        def game():
            state["n"] += 1
            return state["n"] < 5
        self.assertTrue(self.updater(game).update(self.manifest(self.item("/game.pak", "A game")))[0])
        self.assertEqual(self.seen[1]["state"], "waiting")
        self.assertEqual(self.seen[1]["items"][0]["done"], 0)
        self.assertEqual(len(Files.asked), 1, "one download, after the game closed")

    def test_the_wrong_file_is_never_installed(self):
        ok, words = self.updater().update(self.manifest(self.item("/game.pak", "A game", sha="0" * 64)), ["install-step"])
        self.assertFalse(ok)
        self.assertIn("sha256", words)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.seen[-1]["state"], "failed")
        self.assertEqual(os.listdir(self.env["YUTU_UPDATE_CACHE"]), [], "the bad file is not kept")
        ok, words = self.updater().update(self.manifest(self.item("/game.pak", "A game", size=1000)), ["install-step"])
        self.assertFalse(ok)
        self.assertEqual(self.ran, [])

    def test_the_list_cannot_name_a_command_or_come_over_plain_http(self):
        bad = self.manifest(dict(self.item("/game.pak", "A game"), then=["rm", "-rf", "/"]))
        self.assertTrue(self.updater().update(bad)[0])
        self.assertEqual(self.ran, [], "nothing in the list is ever run")
        ok, words = self.updater().update(self.base + "/list.json")
        self.assertFalse(ok)
        self.assertIn("https", words)
        for item in ({"name": "x", "url": "file:///etc/passwd", "size": 1, "sha256": "0" * 64}, {"name": "x", "url": self.base + "/game.pak"}):
            self.assertFalse(self.updater().update(self.manifest(item))[0])

    def test_no_source_says_idle(self):
        ok, words = self.updater().update("")
        self.assertTrue(ok)
        self.assertEqual(self.seen[-1]["state"], "idle")
        self.assertEqual(updates.view(self.env, "linux", game=False)["headline"], "No update is running.")

    def test_a_server_that_ignores_carry_on_starts_the_file_again(self):
        os.makedirs(self.env["YUTU_UPDATE_CACHE"])
        with open(os.path.join(self.env["YUTU_UPDATE_CACHE"], "0-game.pak.part"), "wb") as fh:
            fh.write(b"not the start of the file")       # left from an earlier run that someone else's file overwrote
        old = Files.do_GET

        def whole(handler):
            handler.headers.replace_header("Range", "") if handler.headers.get("Range") else None
            return old(handler)
        Files.do_GET = whole
        try:
            self.assertTrue(self.updater().update(self.manifest(self.item("/game.pak", "A game")))[0])
        finally:
            Files.do_GET = old
        with open(os.path.join(self.env["YUTU_UPDATE_CACHE"], "0-game.pak"), "rb") as fh:
            self.assertEqual(fh.read(), Files.files["/game.pak"])


if __name__ == "__main__":
    unittest.main()
