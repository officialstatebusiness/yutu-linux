"""The menu's web server: who may ask it for what. A real server on a free local port, a made-up computer behind it."""

import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import server as S  # noqa: E402

WEB = os.path.join(HERE, "..", "web")


class FakeSystem:
    def __init__(self, picture=None):
        self.acts = []
        self.picture = picture

    def state(self):
        return {"mode": "linux", "items": [], "starter": {"play": [], "apps": []}, "prefs": {}, "status": self.status(), "features": {}}

    def status(self):
        return {"volume": {"level": 40, "muted": False}}

    def busy(self):
        return True

    def wifi(self, rescan=False):
        return {"on": True, "networks": [], "rescan": rescan}

    def icon_file(self, item_id):
        return self.picture if item_id == "app:tea" else None

    def cover_file(self, item_id):
        return None

    def act(self, op, args):
        self.acts.append((op, args))
        if op == "boom":
            raise RuntimeError("secret-detail")
        return {"ok": True}


class Case(unittest.TestCase):
    dev = False
    demo = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.picture = os.path.join(self.tmp.name, "tea.png")
        with open(self.picture, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n")
        self.system = FakeSystem(self.picture)
        self.controls = []
        self.menu = S.MenuServer(self.system, WEB, port=0, dev=self.dev, demo=self.demo,
                                 on_control=lambda word: self.controls.append(word) or True)
        self.thread = threading.Thread(target=self.menu.serve, daemon=True)
        self.thread.start()
        self.host = "127.0.0.1:%d" % self.menu.port

    def tearDown(self):
        self.menu.httpd.shutdown()
        self.menu.httpd.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def ask(self, method, path, headers=None, body=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.menu.port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", self.host if host is None else host)
            data = b""
            if body is not None:
                data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            if method == "POST":
                conn.putheader("Content-Length", str(len(data)))
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            conn.endheaders()
            if data:
                conn.send(data)
            r = conn.getresponse()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
        finally:
            conn.close()

    @property
    def cookie(self):
        return {"Cookie": "yutu=" + self.menu.token}

    @property
    def page(self):
        return {"X-Yutu-Token": self.menu.token, "Content-Type": "application/json", "Cookie": "yutu=" + self.menu.token}


class TheDoor(Case):
    def test_page_needs_the_start_key(self):
        self.assertEqual(self.ask("GET", "/")[0], 403)
        self.assertEqual(self.ask("GET", "/?k=wrong")[0], 403)
        code, headers, _ = self.ask("GET", "/?k=" + self.menu.key)
        self.assertEqual(code, 303)
        self.assertEqual(headers["location"], "/")
        self.assertIn("yutu=" + self.menu.token, headers["set-cookie"])
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertIn("SameSite=Strict", headers["set-cookie"])

    def test_cookie_beside_other_sites_cookies(self):
        # cookies other programs on this computer set for 127.0.0.1 come along too; they must not hide ours
        for other in ('theme={"dark":true}', "greeting=hello world", "name=Zo\u00eb", 'odd="x'):
            for both in (other + "; yutu=" + self.menu.token, "yutu=" + self.menu.token + "; " + other):
                code, _, _ = self.ask("GET", "/", {"Cookie": both})
                self.assertEqual(code, 200, both)
        code, _, _ = self.ask("GET", "/", {"Cookie": 'theme={"dark":true}; yutu=wrong'})
        self.assertEqual(code, 403)

    def test_page_with_the_cookie(self):
        code, headers, body = self.ask("GET", "/", self.cookie)
        self.assertEqual(code, 200)
        text = body.decode("utf-8")
        self.assertIn(self.menu.token, text)
        self.assertNotIn(S.TOKEN_MARK, text)
        self.assertNotIn(self.menu.key, text)
        policy = headers["content-security-policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("'unsafe-eval'", policy)
        self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_the_camera_worker_has_its_own_tight_policy(self):
        code, headers, _ = self.ask("GET", "/js/vision-worker.js", self.cookie)
        self.assertEqual(code, 200)
        self.assertEqual(headers["content-security-policy"], S.VISION_POLICY)

    def test_only_the_speech_worker_may_build_functions_from_text(self):
        path = os.path.join(self.menu.web_dir, "vendor", "vosk", "worker.js")
        if not os.path.isfile(path):
            self.skipTest("speech parts not fetched (tools/get-senses.py)")
        code, headers, _ = self.ask("GET", "/vendor/vosk/worker.js", self.cookie)
        self.assertEqual(code, 200)
        self.assertIn("'unsafe-eval'", headers["content-security-policy"])
        self.assertIn("default-src 'none'", headers["content-security-policy"])

    def test_recordings_need_the_page_token(self):
        self.assertEqual(self.ask("POST", "/api/record?kind=points", self.cookie, {"a": 1})[0], 403)

    def test_other_names_for_this_computer_are_refused(self):
        for host in ("evil.example", "evil.example:%d" % self.menu.port, "127.0.0.1", "", "127.0.0.1:1"):
            self.assertEqual(self.ask("GET", "/api/status", self.cookie, host=host)[0], 403, host)
            self.assertEqual(self.ask("POST", "/api/act", self.page, {"op": "volume"}, host=host)[0], 403, host)
        self.assertEqual(self.ask("GET", "/api/status", self.cookie, host="localhost:%d" % self.menu.port)[0], 200)

    def test_listens_on_this_computer_only(self):
        self.assertEqual(self.menu.httpd.server_address[0], "127.0.0.1")


class Questions(Case):
    def test_need_the_token(self):
        for path in ("/api/state", "/api/status", "/api/load", "/api/wifi", "/api/icon?id=app:tea"):
            self.assertEqual(self.ask("GET", path)[0], 403, path)
            self.assertEqual(self.ask("GET", path, {"Cookie": "yutu=guess"})[0], 403, path)
            self.assertEqual(self.ask("GET", path, self.cookie)[0], 200, path)

    def test_says_when_the_computer_is_busy(self):
        code, _headers, body = self.ask("GET", "/api/load", self.cookie)
        self.assertEqual((code, json.loads(body)), (200, {"busy": True}))

    def test_answers(self):
        code, headers, body = self.ask("GET", "/api/status", self.cookie)
        self.assertEqual(json.loads(body)["volume"]["level"], 40)
        self.assertIn("application/json", headers["content-type"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertTrue(json.loads(self.ask("GET", "/api/wifi?rescan=1", self.cookie)[2])["rescan"])
        self.assertFalse(json.loads(self.ask("GET", "/api/wifi", self.cookie)[2])["rescan"])
        self.assertEqual(self.ask("GET", "/api/nothing", self.cookie)[0], 404)

    def test_pictures(self):
        code, headers, body = self.ask("GET", "/api/icon?id=app%3Atea", self.cookie)
        self.assertEqual((code, headers["content-type"]), (200, "image/png"))
        self.assertEqual(self.ask("GET", "/api/icon?id=app%3Aother", self.cookie)[0], 404)
        self.assertEqual(self.ask("GET", "/api/cover?id=app%3Atea", self.cookie)[0], 404)

    def test_a_picture_that_is_not_a_picture_is_not_sent(self):
        self.system.picture = os.path.abspath(__file__)
        self.assertEqual(self.ask("GET", "/api/icon?id=app%3Atea", self.cookie)[0], 404)

    def test_only_the_pages_own_files(self):
        self.assertEqual(self.ask("GET", "/js/menu.js")[0], 200)
        self.assertEqual(self.ask("GET", "/css/menu.css")[0], 200)
        for path in ("/../lib/yutumenu/server.py", "/..%2f..%2fbin/yutu-menu", "/js/../../bin/yutu-menu", "/js", "/nothing.js",
                     "//etc/passwd", "/%2e%2e/%2e%2e/etc/passwd"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)


class Actions(Case):
    def test_cookie_alone_is_not_enough(self):
        headers = {"Content-Type": "application/json", "Cookie": "yutu=" + self.menu.token}
        self.assertEqual(self.ask("POST", "/api/act", headers, {"op": "volume", "args": {"level": 10}})[0], 403)
        self.assertEqual(self.system.acts, [])

    def test_a_form_post_from_another_site_is_refused(self):
        headers = dict(self.page, **{"Content-Type": "text/plain"})
        self.assertEqual(self.ask("POST", "/api/act", headers, {"op": "volume"})[0], 415)
        headers = dict(self.page, Origin="https://evil.example")
        self.assertEqual(self.ask("POST", "/api/act", headers, {"op": "volume"})[0], 403)
        self.assertEqual(self.system.acts, [])

    def test_the_pages_own_request_goes_through(self):
        headers = dict(self.page, Origin="http://" + self.host)
        code, _, body = self.ask("POST", "/api/act", headers, {"op": "volume", "args": {"level": 10}})
        self.assertEqual((code, json.loads(body)), (200, {"ok": True}))
        self.assertEqual(self.system.acts, [("volume", {"level": 10})])

    def test_bad_bodies(self):
        for body in (b"not json", b"[1,2]", b'{"op": 5}', b'{"op": "' + b"x" * 50 + b'"}', b"x" * (S.MAX_BODY + 1)):
            self.assertEqual(self.ask("POST", "/api/act", self.page, body)[0], 400, body[:20])
        self.assertEqual(self.system.acts, [])

    def test_an_action_that_breaks_does_not_take_the_service_down(self):
        code, _, body = self.ask("POST", "/api/act", self.page, {"op": "boom"})
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(body)["ok"])
        self.assertNotIn("secret-detail", body.decode("utf-8"))
        self.assertEqual(self.ask("GET", "/api/status", self.cookie)[0], 200)

    def test_control_needs_the_start_key(self):
        self.assertEqual(self.ask("POST", "/control", self.page, {"do": "quit"})[0], 403)
        self.assertEqual(self.controls, [])
        key = {"X-Yutu-Key": self.menu.key, "Content-Type": "application/json"}
        self.assertEqual(json.loads(self.ask("POST", "/control", key, {"do": "toggle"})[2]), {"ok": True})
        self.assertEqual(json.loads(self.ask("POST", "/control", key, {"do": "format-disk"})[2]), {"ok": False})
        self.assertEqual(self.controls, ["toggle"])
        # "ping" is how a second start finds the first: a running menu always says yes, and it is not passed on.
        self.assertEqual(json.loads(self.ask("POST", "/control", key, {"do": "ping"})[2]), {"ok": True})
        self.assertEqual(self.controls, ["toggle"])
        self.assertEqual(self.ask("POST", "/elsewhere", self.page, {})[0], 404)


class Recordings(Case):
    """Calibration recordings (camera video and hand points): kept in the person's settings, and Forget removes them."""

    def setUp(self):
        super().setUp()
        self.system.env = {"HOME": self.tmp.name, "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "config")}
        self.folder = os.path.join(self.tmp.name, "config", "yutu-menu", "recordings")

    def save(self, kind, data):
        return self.ask("POST", "/api/record?kind=" + kind, self.page, data)[0]

    def forget(self, headers):
        code, _, body = self.ask("POST", "/api/forget-recordings", headers)
        return code, json.loads(body) if code == 200 else None

    def test_saved_then_forgotten(self):
        self.assertEqual(self.save("video", b"a video"), 200)
        self.assertEqual(self.save("points", b"{}"), 200)
        self.assertEqual(sorted(os.path.splitext(n)[1] for n in os.listdir(self.folder)), [".json", ".webm"])
        with open(os.path.join(self.folder, "other.txt"), "w") as fh:
            fh.write("not a recording")
        self.assertEqual(self.forget(self.page), (200, {"ok": True, "removed": 2, "left": 0}))
        self.assertEqual(os.listdir(self.folder), ["other.txt"])

    def test_nothing_to_forget(self):
        self.assertEqual(self.forget(self.page), (200, {"ok": True, "removed": 0, "left": 0}))

    def test_forget_needs_the_page(self):
        self.assertEqual(self.save("video", b"a video"), 200)
        for headers in (None, self.cookie, {"X-Yutu-Token": "guess"}, dict(self.page, Origin="https://evil.example")):
            self.assertEqual(self.forget(headers)[0], 403, headers)
        self.assertEqual(len(os.listdir(self.folder)), 1)


class TestMode(Case):
    dev = True

    def test_page_opens_without_the_key(self):
        code, _, body = self.ask("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(self.menu.token, body.decode("utf-8"))
        self.assertEqual(self.menu.url(), "http://127.0.0.1:%d/" % self.menu.port)

    def test_actions_still_need_the_token(self):
        self.assertEqual(self.ask("POST", "/api/act", {"Content-Type": "application/json"}, {"op": "volume"})[0], 403)


class Speed(Case):
    dev = True

    def test_answers_on_a_kept_open_connection_come_at_once(self):
        # the page asks for its scripts over a few kept-open connections: each answer must not wait for the last one's
        # acknowledgement (about 40 ms each before, so the page took half a second longer to start)
        conn = http.client.HTTPConnection("127.0.0.1", self.menu.port, timeout=5)
        times = []
        try:
            for name in ["data", "layout", "menu", "gl", "deco", "office", "finder", "cockpit", "notes", "extras"]:
                start = time.perf_counter()
                conn.request("GET", "/js/%s.js" % name, headers={"Host": self.host})
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 200)
                times.append((time.perf_counter() - start) * 1000)
        finally:
            conn.close()
        self.assertLess(sorted(times[1:])[len(times[1:]) // 2], 20, "ms per answer: %s" % ", ".join("%.0f" % t for t in times))


class StandInMode(Case):
    dev = True
    demo = True

    def test_page_keeps_the_mark_so_it_uses_its_stand_in(self):
        self.assertIn(S.TOKEN_MARK, self.ask("GET", "/")[2].decode("utf-8"))


class KeptAliveTest(Case):
    def test_replies_on_one_connection_do_not_wait(self):
        # The page loads ~70 files over a few kept-alive connections. With Nagle's rule on, each reply after the
        # first waited for a delayed acknowledgement (40 ms or more), so ten files took 0.4 s; now well under.
        import time
        conn = http.client.HTTPConnection("127.0.0.1", self.menu.port, timeout=5)
        try:
            start = time.monotonic()
            for _ in range(10):
                conn.putrequest("GET", "/js/gl.js", skip_host=True)
                conn.putheader("Host", self.host)
                conn.endheaders()
                r = conn.getresponse()
                self.assertEqual(r.status, 200)
                r.read()
            took = time.monotonic() - start
        finally:
            conn.close()
        self.assertLess(took, 0.2, "ten replies on one connection took %.0f ms" % (took * 1000))


if __name__ == "__main__":
    unittest.main()
