"""The one still frame the desk leaves for the game menu's backdrop (docs/HOME-AND-DESKTOP-DESIGN.md 4.2, contract
13.4): where it goes, when it is due, how it is written and tidied. The picture itself comes from the toolkit
and is not made here. Run: python3 -m unittest discover -s desktop/moon-mirror/tests -p test_desk_frame.py"""

import ast
import os
import shutil
import stat
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
TERRACE_LIB = os.path.join(HERE, "..", "..", "moon-terrace", "lib")

from moonmirror import desk as D  # noqa: E402
from moonmirror import look as L  # noqa: E402


def wall(**kw):
    look = L.defaults()
    look["wallpaper"].update(kw)
    return look


class Where(unittest.TestCase):
    def test_ids_of_the_contract(self):
        self.assertEqual(D.frame_id("shader", "moon-tide"), "6babf74d112e9eed")
        self.assertEqual(D.frame_id("video", "/home/someone/a.mp4"), "9dcf091d8c3e5c62")

    def test_the_menu_looks_in_the_same_place(self):
        sys.path.insert(0, TERRACE_LIB)
        try:
            from moonterrace import model
        finally:
            sys.path.remove(TERRACE_LIB)
        walls = [{"kind": "shader", "shader": "moon-tide", "shader_file": ""},
                 {"kind": "shader", "shader": "moon-tide", "shader_file": "/home/someone/own.frag"},
                 {"kind": "video", "file": "/home/someone/a.mp4"}, {"kind": "gif", "file": "/home/someone/月.gif"},
                 {"kind": "image", "file": "/home/someone/a.png"}, {"kind": "color"}, {"kind": "video", "file": ""},
                 {"kind": "shader"}, {}, None]
        envs = [{"HOME": "/home/someone"}, {"HOME": "/home/someone", "XDG_CACHE_HOME": "/var/cache/x"},
                {"HOME": "/home/someone", "XDG_CACHE_HOME": "not/absolute"}, {}]
        for env in envs:
            for w in walls:
                self.assertEqual(D.frame_path(w, env), model.desk_frame_path(w, env), (w, env))
        self.assertEqual(D.frame_path(walls[0], envs[0]),
                         "/home/someone/.cache/yutu/desk-frame/6babf74d112e9eed.png")


class When(unittest.TestCase):
    def test_only_when_a_moving_wallpaper_stops_or_changes(self):
        tide, stars = wall(kind="shader", shader="moon-tide"), wall(kind="shader", shader="ink-stars")
        self.assertTrue(D.frame_due(tide, None))
        self.assertTrue(D.frame_due(tide, stars))
        self.assertTrue(D.frame_due(tide, wall(kind="image")))
        recoloured = wall(kind="shader", shader="moon-tide")
        recoloured["colors"]["accent"] = "#112233"
        self.assertFalse(D.frame_due(tide, recoloured))
        for still in (wall(kind="image", file="/x/a.png"), wall(kind="color"), wall(kind="video", file="")):
            self.assertFalse(D.frame_due(still, None))
            self.assertFalse(D.frame_due(still, tide))

    def test_size(self):
        self.assertEqual(D.frame_size(1600, 900), (1600, 900, 1.0))
        self.assertEqual(D.frame_size(3840, 2160)[:2], (1600, 900))
        self.assertEqual(D.frame_size(1080, 1920)[:2], (900, 1600))
        self.assertEqual(D.frame_size(800, 600)[:2], (800, 600))          # never blown up
        self.assertIsNone(D.frame_size(0, 900))
        self.assertLessEqual(D.FRAME_BUDGET_S, 0.5)


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.folder = os.path.join(self.tmp, "yutu", "desk-frame")
        self.path = os.path.join(self.folder, "0123456789abcdef.png")

    def test_written_in_one_move_and_private(self):
        self.assertTrue(D.save_frame(self.path, b"one"))
        self.assertTrue(D.save_frame(self.path, b"two"))
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"two")
        self.assertEqual(os.listdir(self.folder), ["0123456789abcdef.png"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_a_failure_is_only_a_no(self):
        self.assertFalse(D.save_frame(self.path, b""))
        self.assertFalse(D.save_frame(self.path, None))
        self.assertFalse(os.path.exists(self.folder))
        with open(os.path.join(self.tmp, "yutu"), "w", encoding="utf-8"):
            pass                                                          # a file where the folder should be
        self.assertFalse(D.save_frame(self.path, b"x"))

    def test_a_failed_move_leaves_nothing_behind(self):
        with mock.patch.object(D.os, "replace", side_effect=OSError("full")):
            self.assertFalse(D.save_frame(self.path, b"x"))
        self.assertEqual(os.listdir(self.folder), [])

    def test_eight_newest_stay(self):
        os.makedirs(self.folder)
        for i in range(12):
            p = os.path.join(self.folder, "%016x.png" % i)
            with open(p, "wb") as f:
                f.write(b"x")
            os.utime(p, (1000 + i, 1000 + i))
        for name in (".%016x.77.tmp" % 3, "holiday.png"):
            with open(os.path.join(self.folder, name), "wb") as f:
                f.write(b"x")
        self.assertTrue(D.save_frame(self.path, b"new"))
        names = set(os.listdir(self.folder))
        self.assertIn("holiday.png", names)                              # not ours: not touched
        self.assertEqual(names - {"holiday.png"},
                         {"0123456789abcdef.png"} | {"%016x.png" % i for i in range(5, 12)})
        self.assertEqual(D.prune_frames(os.path.join(self.tmp, "nowhere")), [])


class Wiring(unittest.TestCase):
    """keep_frame() must see the old look and the old windows: it comes first in every way out."""

    def test_order(self):
        with open(D.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        found = {n.name: ast.dump(n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for name in ("on_quit", "on_reload", "on_look_changed"):
            text = found[name]
            self.assertIn("attr='keep_frame'", text, name)
            self.assertLess(text.index("attr='keep_frame'"), text.index("attr='teardown'"), name)
            if name != "on_quit":
                self.assertLess(text.index("attr='keep_frame'"), text.index("attr='look', ctx=Store()"), name)
        self.assertIn("Try(", found["keep_frame"])


class Clock(unittest.TestCase):
    def test_the_24_hour_switch_reaches_the_widget(self):
        look, evening = L.defaults(), time.mktime((2026, 12, 22, 18, 5, 0, 0, 0, -1))
        self.assertEqual(D.clock_text(look, evening), time.strftime("18:05\n%a %d %b", time.localtime(evening)))
        look["bar"]["clock_24h"] = False
        self.assertTrue(D.clock_text(look, evening).startswith(time.strftime("06:05 %p\n", time.localtime(evening))))


class StillPicture(unittest.TestCase):
    """The desk's own update_running() with stand-ins for the toolkit: what a paused moving wallpaper shows."""

    def setUp(self):
        self.timers = {}

        class Application:
            def __init__(self, **_kw):
                pass

            def run(self, _argv):
                return self

        def timeout_add(ms, fn, *args):
            self.timers[len(self.timers) + 1] = fn
            return len(self.timers)
        glib = mock.Mock(timeout_add=timeout_add, source_remove=lambda i: self.timers.pop(i))
        repo = types.ModuleType("gi.repository")
        repo.Gtk = mock.Mock(Application=Application)
        repo.GLib = glib
        for name in ("Gdk", "GdkPixbuf", "Gio", "Gtk4LayerShell"):
            setattr(repo, name, mock.Mock())
        gi = types.ModuleType("gi")
        gi.require_version = lambda *_a: None
        gi.repository = repo
        with mock.patch.dict(sys.modules, {"gi": gi, "gi.repository": repo}), \
                mock.patch.object(D.L, "load", return_value=L.defaults()), \
                mock.patch.object(D.G, "read_state", return_value={"active": False}):
            self.desk = D.main()

    def gif(self):
        pic = mock.Mock(shown=None)
        pic.get_paintable.side_effect = lambda: pic.shown
        pic.set_paintable.side_effect = lambda p: setattr(pic, "shown", p)
        frames = mock.Mock()
        frames.get_delay_time.return_value = 100
        self.desk.walls = [("win", "gif", [pic, "anim", frames])]
        return pic, frames

    def test_a_moving_picture_that_does_not_move_shows_its_first_frame(self):
        pic, frames = self.gif()
        self.desk.update_running()                                   # "Moving wallpaper" is off, as shipped
        self.assertIsNotNone(pic.shown)
        self.assertFalse(frames.advance.called)
        self.assertEqual(self.timers, {})
        self.desk.update_running()
        self.assertEqual(pic.set_paintable.call_count, 1)            # once: nothing is drawn again while it is still

    def test_it_still_moves_when_switched_on(self):
        pic, _ = self.gif()
        self.desk.look["wallpaper"]["animate"] = True
        self.desk.update_running()
        self.assertIsNotNone(pic.shown)
        self.assertEqual(len(self.timers), 1)
        self.desk.game = True
        self.desk.update_running()
        self.assertEqual(self.timers, {})

    def test_always_light_and_quality_light_stop_it_and_hide_the_widgets(self):
        self.desk.build_widgets = mock.Mock()
        self.desk.look["widgets"]["show"] = ["clock"]
        for change, moves in (({}, True), ({"lite_desktop": True}, False), ({"quality": "light"}, False),
                              ({"quality": "light", "drop": ["blur"]}, True)):
            self.desk.look["performance"] = dict(L.defaults()["performance"], **change)
            self.desk.look["wallpaper"].update(kind="color", animate=True)
            self.desk.build_widgets.reset_mock()
            self.desk.build()
            self.assertEqual(self.desk.build_widgets.called, moves, change)
            self.desk.look["wallpaper"]["kind"] = "gif"
            pic, _ = self.gif()
            self.desk.update_running()
            self.assertIsNotNone(pic.shown)
            self.assertEqual(len(self.timers), 1 if moves else 0, change)

    def test_a_video_plays_to_its_first_picture_and_stops(self):
        media = mock.Mock()
        self.desk.walls = [("win", "video", media)]
        self.desk.unseen = {media: 7}
        self.desk.update_running()
        self.assertTrue(media.play.called)
        self.assertFalse(media.pause.called)
        self.desk.on_first_picture(media)
        media.disconnect.assert_called_once_with(7)
        self.assertEqual(media.pause.call_count, 1)
        media.play.reset_mock()
        self.desk.update_running()                                   # seen: from now on paused is paused
        self.assertFalse(media.play.called)
        self.assertEqual(self.timers, {})

    def test_a_video_that_moves_goes_on_after_its_first_picture(self):
        media = mock.Mock()
        self.desk.look["wallpaper"]["animate"] = True
        self.desk.walls, self.desk.unseen = [("win", "video", media)], {media: 7}
        self.desk.update_running()
        self.desk.on_first_picture(media)
        self.assertFalse(media.pause.called)


if __name__ == "__main__":
    unittest.main()
