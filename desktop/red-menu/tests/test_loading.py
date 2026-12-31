"""The tea-house cup and real loading figures: only when a launcher reports them, and never left over the game."""

import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from yutumenu import care, loading, system as Y  # noqa: E402


def report(path, **data):
    with open(path, "w") as fh:
        json.dump(dict({"version": 1}, **data), fh)


class Figures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = os.path.join(self.tmp.name, "loading.json")
        self.env = {"YUTU_MENU_LOAD_STATUS": self.file}
        loading.end()

    def tearDown(self):
        loading.end()
        self.tmp.cleanup()

    def test_nothing_set_up_means_nothing_followed(self):
        loading.start({}, now=1000)
        self.assertFalse(loading.view({}, now=1001)["following"])
        self.assertIsNone(loading.path({"YUTU_MENU_LOAD_STATUS": "relative/path.json"}), "only a full path")

    def test_the_cup_follows_the_figures_until_ready(self):
        report(self.file, done=9, total=10, updated=990)               # left from an earlier game: not this one
        loading.start(self.env, now=1000)
        self.assertEqual(loading.view(self.env, now=1001), {"ok": True, "following": True, "percent": None, "end": None})
        report(self.file, done=412, total=1000, updated=1002)
        self.assertEqual(loading.view(self.env, now=1003)["percent"], 41)
        report(self.file, done=1000, total=1000, updated=1005)
        v = loading.view(self.env, now=1005)
        self.assertEqual((v["percent"], v["end"]), (100, "ready"))
        self.assertFalse(loading.view(self.env, now=1006)["following"], "the wait is over")

    def test_ready_or_failed_without_figures(self):
        for state in ("ready", "failed"):
            loading.start(self.env, now=1000)
            report(self.file, state=state, updated=1001)
            self.assertEqual(loading.view(self.env, now=1002)["end"], "ready")

    def test_no_news_and_too_long_step_aside_as_before(self):
        loading.start(self.env, now=1000)
        self.assertIsNone(loading.view(self.env, now=1000 + loading.NO_NEWS)["end"])
        self.assertEqual(loading.view(self.env, now=1001 + loading.NO_NEWS)["end"], "gave-up", "no report at all")
        loading.start(self.env, now=2000)
        report(self.file, done=1, total=10, updated=2001)
        self.assertEqual(loading.view(self.env, now=2002)["percent"], 10)
        self.assertEqual(loading.view(self.env, now=2002 + loading.NO_NEWS)["end"], "gave-up", "the reports stopped")
        loading.start(self.env, now=3000)
        report(self.file, done=1, total=10, updated=3000 + loading.LONGEST + 1)
        self.assertEqual(loading.view(self.env, now=3001 + loading.LONGEST)["end"], "gave-up", "never longer than LONGEST")

    def test_bad_reports_are_no_figures(self):
        loading.start(self.env, now=1000)
        for bad in ("not json", "[1]", '{"version": 2, "done": 1, "total": 2, "updated": 1001}',
                    '{"version": 1, "done": true, "total": 2, "updated": 1001}', '{"version": 1, "done": 1, "total": 0, "updated": 1001}'):
            with open(self.file, "w") as fh:
                fh.write(bad)
            v = loading.view(self.env, now=1002)
            self.assertIsNone(v["percent"], bad)
            self.assertIsNone(v["end"], bad)


class Started:
    def __init__(self):
        self.started = []

    def start(self, argv, cwd=None, wait_exit=False):
        self.started.append(argv)
        return True, ""


class Launch(unittest.TestCase):
    """The base system's launch, with one game on it and a made-up starter (nothing is run)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = os.path.join(self.tmp.name, "loading.json")
        self.sys = Y.BaseSystem(environ={"HOME": self.tmp.name})
        self.sys.spawner = Started()
        self.sys._open["game:karst"] = {"argv": ["yutu-game", "karst"]}
        self.hid = []
        self.sys.on_hide = self.hid.append
        loading.end()

    def tearDown(self):
        loading.end()
        self.tmp.cleanup()

    def game(self):
        return "game:karst"

    def test_without_a_reporting_launcher_nothing_changes(self):
        r = self.sys.act("launch", {"id": self.game(), "follow": True})
        self.assertEqual((r["ok"], r.get("follow")), (True, None))
        self.assertEqual(self.hid, [0.5], "steps aside at once, as before")

    def test_with_one_the_menu_waits_for_the_page(self):
        self.sys.env["YUTU_MENU_LOAD_STATUS"] = self.file
        self.assertEqual(self.sys.act("launch", {"id": self.game()}).get("follow"), None, "only when the page asks to follow")
        self.assertEqual(self.hid, [0.5])
        r = self.sys.act("launch", {"id": self.game(), "follow": True})
        self.assertEqual((r["ok"], r["follow"]), (True, True))
        self.assertEqual(self.hid, [0.5], "still up: the cup is filling")
        report(self.file, done=3, total=4, updated=time.time())
        self.assertEqual(care.act(self.sys, "care-launch-progress", {})["percent"], 75)
        self.assertEqual(care.act(self.sys, "care-loaded", {}), {"ok": True})
        self.assertEqual(self.hid, [0.5, 0.15])
        self.assertEqual(care.act(self.sys, "care-loaded", {}), {"ok": True})
        self.assertEqual(self.hid, [0.5, 0.15], "a second 'loaded' does not hide a menu opened again since")

    def test_a_finished_report_still_lets_the_page_step_the_menu_aside(self):
        # the real order: the page asks for progress, reads "ready", and only then says "care-loaded"
        for report in ({"done": 10, "total": 10}, {"done": 1, "total": 10, "state": "failed"}):
            self.sys.env["YUTU_MENU_LOAD_STATUS"] = self.file
            del self.hid[:]
            mark = loading.start(self.sys.env)
            with open(self.sys.env["YUTU_MENU_LOAD_STATUS"], "w") as fh:
                json.dump(dict(report, version=1, updated=time.time()), fh)
            self.assertEqual(care.act(self.sys, "care-launch-progress", {})["end"], "ready")
            self.assertTrue(loading.still(mark), "the backstop stays armed until the menu has stepped aside")
            care.act(self.sys, "care-loaded", {})
            self.assertEqual(self.hid, [0.15])

    def test_the_backstop_steps_aside_if_the_page_never_asks(self):
        self.sys.env["YUTU_MENU_LOAD_STATUS"] = self.file
        longest, loading.LONGEST = loading.LONGEST, -4.9      # the backstop fires after LONGEST + 5 seconds
        try:
            self.sys.act("launch", {"id": self.game(), "follow": True})
            deadline = time.time() + 2
            while not self.hid and time.time() < deadline:
                time.sleep(0.02)
            self.assertEqual(self.hid, [0.15])
            # and once the page has ended the wait, the backstop does nothing
            self.hid.clear()
            self.sys.act("launch", {"id": self.game(), "follow": True})
            care.act(self.sys, "care-loaded", {})
            time.sleep(0.3)
            self.assertEqual(self.hid, [0.15], "only the page's own step aside")
        finally:
            loading.LONGEST = longest


if __name__ == "__main__":
    unittest.main()
