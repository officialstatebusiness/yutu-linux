"""The red menu trial's window (yutumenu/webview.py) and its keeper (shell.WebviewShell), without a screen."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from yutumenu import shell, webview as W  # noqa: E402

BASE = "http://127.0.0.1:47613/"


class Addresses(unittest.TestCase):
    def test_only_the_menus_own_server(self):
        self.assertEqual(W.base_of("http://127.0.0.1:47613/?k=abc"), BASE)
        for bad in ("https://127.0.0.1:47613/", "http://localhost:47613/", "http://127.0.0.1:0/", "http://127.0.0.1:99999/",
                    "http://127.0.0.1:47613", "http://127.0.0.1:47613@evil.example/", "http://127.0.0.10:1/", "file:///etc/passwd",
                    "", None):
            self.assertIsNone(W.base_of(bad), bad)

    def test_navigation_stays_home(self):
        self.assertTrue(W.allowed(BASE + "index.html", BASE))
        self.assertTrue(W.allowed("about:blank", BASE))
        for uri in ("http://127.0.0.1:47614/", "https://example.org/", "http://127.0.0.1:4761/", "file:///home/yutu/x",
                    "javascript:alert(1)", "data:text/html,hi", None):
            self.assertFalse(W.allowed(uri, BASE), uri)
        self.assertFalse(W.allowed(BASE, None))

    def test_the_filter_blocks_everything_but_the_own_server(self):
        import re
        rules = W.filter_rules(BASE)
        self.assertEqual(rules[0], {"trigger": {"url-filter": ".*"}, "action": {"type": "block"}})
        self.assertEqual(rules[1]["action"], {"type": "ignore-previous-rules"})
        own = re.compile(rules[1]["trigger"]["url-filter"])
        self.assertTrue(own.search(BASE + "art/wall-core.mp4"))
        for other in ("http://127.0.0.1:476130/", "http://127.0.0.1x47613/", "https://fonts.example/x.woff", "http://10.0.0.1:47613/"):
            self.assertIsNone(own.search(other), other)
        json.dumps(rules)


class Settings(unittest.TestCase):
    def test_no_camera_microphone_or_new_windows(self):
        s = dict(W.SETTINGS)
        self.assertIs(s["enable-media-stream"], False)
        self.assertIs(s["enable-webrtc"], False)
        self.assertIs(s["javascript-can-open-windows-automatically"], False)
        self.assertIs(s["allow-file-access-from-file-urls"], False)
        self.assertIs(s["allow-universal-access-from-file-urls"], False)
        self.assertIs(s["enable-developer-extras"], False)
        self.assertIs(s["enable-webgl"], True)

    def test_the_page_draws_through_the_web_view_only(self):
        text = open(W.__file__, encoding="utf-8").read()
        self.assertIn("NetworkSession.new_ephemeral()", text, "memory-only storage")
        self.assertIn("request.deny()", text, "every permission request refused")
        self.assertNotIn("xdg-open", text, "outside links are dropped, never opened elsewhere")


class GivingWay(unittest.TestCase):
    def test_verdict(self):
        self.assertIsNone(W.verdict(900, 58.0))
        self.assertIsNone(W.verdict(900, None))
        self.assertIn("did not finish", W.verdict(None, None))
        self.assertIn("too slow", W.verdict(900, 9.0))

    def test_numbers_from_the_environment(self):
        self.assertEqual(W.numbers_from_env({}), (W.READY_S, W.MIN_FPS, True))
        self.assertEqual(W.numbers_from_env({"YUTU_RED_MENU_READY_S": "3", "YUTU_RED_MENU_MIN_FPS": "30"}), (3.0, 30.0, True))
        self.assertEqual(W.numbers_from_env({"YUTU_RED_MENU_READY_S": "x", "YUTU_RED_MENU_MIN_FPS": "-1"}), (W.READY_S, W.MIN_FPS, True))
        self.assertEqual(W.numbers_from_env({"YUTU_RED_MENU_KEEP": "1"})[2], False)

    def test_a_running_game_and_a_foreign_address_give_way_before_any_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_RUNTIME_DIR": tmp}
            os.makedirs(os.path.join(tmp, "moonmirror"))
            with open(W.game_state_path(env), "w") as fh:
                json.dump({"active": True, "holders": {"pid:1": "game"}}, fh)
            self.assertTrue(W.game_active(W.game_state_path(env)))
            self.assertEqual(W.main([BASE], env), W.FAILED)
            self.assertEqual(json.load(open(W.start_record_path(env)))["gave_up"], "a game is running")
            self.assertEqual(W.main(["https://example.org/"], env), W.FAILED)

    def test_game_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "game.json")
            self.assertFalse(W.game_active(p))
            for data, active in (({"active": True, "holders": {}}, False), ({"active": False, "holders": {"a": 1}}, False),
                                 ({"active": True, "holders": {"a": 1}}, True), ([], False)):
                with open(p, "w") as fh:
                    json.dump(data, fh)
                self.assertEqual(W.game_active(p), active, data)

    def test_the_failure_code_matches(self):
        self.assertEqual(shell.FAILED_CODE, W.FAILED)


class Child(object):
    def __init__(self, code):
        self.code, self.done = code, threading.Event()
        self.terminated = False

    def poll(self):
        return self.code if self.done.is_set() else None

    def wait(self, timeout=None):
        self.done.wait(timeout)
        return self.code

    def terminate(self):
        self.terminated = True
        self.done.set()

    def kill(self):
        self.done.set()


class Keeper(unittest.TestCase):
    def make(self, codes, which=lambda n: "/usr/local/bin/" + n):
        started = []

        def spawn(argv, **kw):
            child = Child(codes.pop(0)) if argv[0] != "/usr/local/bin/yutu-terrace" else Child(0)
            started.append((argv, kw.get("env", {}), child))
            return child
        keeper = shell.WebviewShell(BASE + "?k=x", environ={"PATH": "/usr/bin"}, spawn=spawn, which=which, python="/usr/bin/python3")
        return keeper, started

    def test_the_window_is_its_own_process_with_isolated_python(self):
        keeper, started = self.make([0])
        self.assertTrue(keeper.show())
        argv = started[0][0]
        self.assertEqual(argv[:2], ["/usr/bin/python3", "-I"])
        self.assertTrue(argv[2].endswith("webview.py"))
        self.assertEqual(argv[3], BASE + "?k=x")
        self.assertTrue(keeper.visible())

    def test_hide_ends_the_process_and_gives_no_fallback(self):
        keeper, started = self.make([W.FAILED])
        keeper.show()
        child = started[0][2]
        child.code = 0
        keeper.hide()
        self.assertTrue(child.terminated)
        self.assertFalse(keeper.visible())
        self.assertEqual(len(started), 1)

    def test_a_failed_window_opens_the_built_in_menu_once(self):
        keeper, started = self.make([W.FAILED])
        keeper.show()
        child = started[0][2]
        child.done.set()
        for _ in range(200):
            if len(started) == 2:
                break
            threading.Event().wait(0.01)
        self.assertEqual(len(started), 2)
        argv, env, _c = started[1]
        self.assertEqual(argv, ["/usr/local/bin/yutu-terrace", "show"])
        self.assertEqual(env.get("YUTU_TERRACE_BUILTIN"), "1", "the built-in menu does not hand back")
        self.assertEqual(keeper.fallbacks, 1)

    def test_a_window_closed_normally_opens_nothing(self):
        keeper, started = self.make([0])
        keeper.show()
        started[0][2].done.set()
        threading.Event().wait(0.1)
        self.assertEqual(len(started), 1)

    def test_no_web_view_program_falls_back_at_once(self):
        def spawn(argv, **kw):
            if argv[-1] != "show":
                raise OSError("no python")
            return Child(0)
        keeper = shell.WebviewShell(BASE, environ={}, spawn=spawn, which=lambda n: "/usr/local/bin/" + n)
        self.assertTrue(keeper.show())
        self.assertEqual(keeper.fallbacks, 1)

    def test_no_built_in_menu_either(self):
        keeper, _started = self.make([0], which=lambda n: None)
        self.assertFalse(keeper.fall_back())

    def test_a_game_launch_closes_the_window(self):
        keeper, started = self.make([0])
        keeper.show()
        keeper.hide_later(0)
        for _ in range(200):
            if started[0][2].terminated:
                break
            threading.Event().wait(0.01)
        self.assertTrue(started[0][2].terminated, "system.op_launch calls on_hide: the web part is fully closed")


class Command(unittest.TestCase):
    BIN = os.path.join(os.path.dirname(__file__), "..", "bin", "yutu-red-menu")

    def run_bin(self, *words, env=None):
        e = dict(os.environ)
        e.update(env or {})
        return subprocess.run([sys.executable, self.BIN] + list(words), capture_output=True, text=True, env=e, timeout=30)

    def test_trial_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp, "XDG_CONFIG_HOME": tmp, "XDG_RUNTIME_DIR": tmp}
            self.assertIn("off", self.run_bin("trial", "status", env=env).stdout)
            self.assertIn("on", self.run_bin("trial", "on", env=env).stdout)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "yutu", "red-menu-trial")))
            self.assertIn("off", self.run_bin("trial", "off", env=env).stdout)
            self.assertFalse(os.path.exists(os.path.join(tmp, "yutu", "red-menu-trial")))

    def test_the_default_window_is_the_web_view(self):
        text = open(self.BIN, encoding="utf-8").read()
        self.assertIn('default="webview"', text)
        self.assertIn("shell.WebviewShell(menu.url())", text)


if __name__ == "__main__":
    unittest.main()


class Busy(unittest.TestCase):
    """A busy computer gets a still background (system.machine_busy, /api/load, art.js)."""

    def test_pressure_first_then_load(self):
        from yutumenu import system as Y
        files = {"/proc/pressure/cpu": "some avg10=45.10 avg60=20.00 avg300=5.00 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"}
        self.assertTrue(Y.machine_busy(files.get))
        files["/proc/pressure/cpu"] = "some avg10=3.00 avg60=2.00 avg300=1.00 total=1\n"
        self.assertFalse(Y.machine_busy(files.get))
        files = {"/proc/loadavg": "7.5 3.0 1.0 2/300 999\n"}
        self.assertTrue(Y.machine_busy(files.get, cores=8))
        self.assertFalse(Y.machine_busy(files.get, cores=16))
        self.assertFalse(Y.machine_busy({}.get))
        self.assertFalse(Y.machine_busy({"/proc/loadavg": "junk"}.get))

    def test_the_page_stills_the_background_when_busy(self):
        web = os.path.join(os.path.dirname(__file__), "..", "web", "js")
        with open(os.path.join(web, "art.js"), encoding="utf-8") as fh:
            self.assertIn("c.contains('busy')) v.pause()", fh.read())
        with open(os.path.join(web, "menu.js"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("api.load()", text)
        self.assertIn("watchLoad();", text)
