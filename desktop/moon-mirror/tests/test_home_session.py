"""Login and apply with the game menu (docs/HOME-AND-DESKTOP-DESIGN.md 9.3 to 9.5, contract 11.4): which pieces
start, that a slow menu never holds up a login, that the screen is never bare, and that the camera runs only
while its eye can be seen. Nothing real is started: a recorder stands in for every program.
Run: python3 -m unittest discover -s desktop/moon-mirror/tests -p test_home_session.py"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import apply as A  # noqa: E402
from moonmirror import cli  # noqa: E402
from moonmirror import gaze as GZ  # noqa: E402
from moonmirror import home as H  # noqa: E402
from moonmirror import look as L  # noqa: E402

DESK = "moonmirror-desk.service"
LOGIN = ["moonmirror", "home", "login"]
PAD_START = ["systemctl", "--user", "start", "--no-block", "yutu-terrace.service"]


class Recorder:
    def __init__(self, running=(), missing=()):
        self.calls, self.procs, self.missing = [], set(running), set(missing)
        self.live_at = {}            # program -> the live state when it was started
        self.environ = None

    def run(self, argv, env=None):
        self.calls.append(list(argv))
        if argv[0] == "pgrep":
            return 0 if argv[-1] in self.procs else 1
        if argv == ["pkill", "-x", "waybar"]:
            self.procs.discard("waybar")
        return 0

    def spawn(self, argv):
        self.calls.append(["spawn"] + list(argv))
        if argv[0] in self.missing:
            return False
        self.live_at[" ".join(argv)] = H.read_live(self.environ)
        self.procs.add(argv[0])
        return True

    def running(self, name):
        return name in self.procs

    def did(self, *argv):
        return list(argv) in self.calls


class Session(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {"HOME": self.tmp, "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
                    "XDG_DATA_HOME": os.path.join(self.tmp, "data"), "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
                    "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"), "MOONMIRROR_SHARE": SHARE,
                    "HYPRLAND_INSTANCE_SIGNATURE": "x"}
        os.makedirs(self.env["XDG_RUNTIME_DIR"])
        for p in (mock.patch.dict(os.environ, self.env), mock.patch.object(A, "on_battery", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def look(self, start_in="desktop", **home):
        look = L.defaults()
        look["home"].update(start_in=start_in, **home)
        look["wallpaper"].update(kind="shader", shader="moon-tide")        # so the desk has something to do
        return look

    def login(self, look, menu=True, pad=False, **kw):
        L.save(look)
        rec = Recorder(**kw)
        with mock.patch.object(A, "has_menu", return_value=menu), \
                mock.patch.object(A, "pad_connected", return_value=pad):
            A.session_start(runner=rec)
        return rec


class Login(Session):
    def test_a_login_ends_a_second_dock_of_an_earlier_look(self):
        # The dock on the screen reads look.json itself and hides while a second dock is written there.
        look = self.look()
        look["dock"]["enabled"] = True
        self.login(look, menu=False)
        with open(L.look_path(), encoding="utf-8") as f:
            self.assertFalse(json.load(f)["dock"]["enabled"])

    def test_desktop(self):
        rec = self.login(self.look())
        self.assertTrue(rec.did("spawn", "waybar"))
        self.assertTrue(rec.did("systemctl", "--user", "start", DESK))
        self.assertFalse(rec.did("spawn", *LOGIN))
        self.assertFalse(rec.did(*PAD_START))
        self.assertEqual(H.read_live(), H.Live("desktop", "off", False))

    def test_game_menu(self):
        rec = self.login(self.look("menu"))
        self.assertFalse(rec.did("spawn", "waybar"))
        self.assertFalse(rec.did("systemctl", "--user", "start", DESK))
        self.assertEqual([c for c in rec.calls if c[0] == "spawn"][-1], ["spawn"] + LOGIN)
        self.assertEqual(H.read_live(), H.Live("menu", "starting", False))
        # The live state is there before anything starts, and nothing waits for the menu.
        self.assertTrue(all(s.mode == "menu" for s in rec.live_at.values()))
        self.assertFalse([c for c in rec.calls if "yutu-terrace.service" in c])

    def test_game_menu_with_the_bar_kept(self):
        rec = self.login(self.look("menu", menu_hides_bar=False))
        self.assertTrue(rec.did("spawn", "waybar"))          # home.py keeps a bar but never starts one here
        self.assertTrue(rec.did("spawn", *LOGIN))

    def test_where_i_left_off(self):
        self.assertFalse(self.login(self.look("last")).did("spawn", *LOGIN))
        H.write_saved("menu")
        self.assertTrue(self.login(self.look("last")).did("spawn", *LOGIN))
        H.write_saved("desktop")
        self.assertFalse(self.login(self.look("last")).did("spawn", *LOGIN))

    def test_without_the_game_menu_it_is_always_the_desktop(self):
        rec = self.login(self.look("menu"), menu=False, pad=True)
        self.assertTrue(rec.did("spawn", "waybar"))
        self.assertFalse(rec.did("spawn", *LOGIN))
        self.assertFalse(rec.did(*PAD_START))
        self.assertEqual(H.read_live().mode, "desktop")

    def test_a_pad_gets_the_menu_ready_on_the_desktop(self):
        self.assertTrue(self.login(self.look(), pad=True).did(*PAD_START))
        self.assertFalse(self.login(self.look("menu"), pad=True).did(*PAD_START))

    def test_the_bar_comes_when_the_switch_cannot_start(self):
        rec = self.login(self.look("menu"), missing=("moonmirror",))
        self.assertTrue(rec.did("spawn", "waybar"))
        self.assertTrue(rec.did("systemctl", "--user", "start", DESK))
        self.assertEqual(H.read_live(), H.Live("desktop", "off", False))

    def test_a_state_file_that_cannot_be_written_never_stops_a_login(self):
        with mock.patch.object(H, "update_live", side_effect=OSError("full")):
            rec = self.login(self.look("menu"))
        self.assertTrue(rec.did("spawn", "waybar"))
        self.assertTrue(rec.did("spawn", *LOGIN))

    def test_an_old_state_is_not_carried_over(self):
        H.update_live(mode="menu", menu="shown", covering=True)
        self.login(self.look())
        self.assertEqual(H.read_live(), H.Live("desktop", "off", False))

    def test_a_panic_key_on_a_new_shortcut(self):
        look = self.look()
        look["performance"]["panic_key"] = "SUPER + H"
        said = [c for c in self.login(look).calls if c[:2] == ["spawn", "notify-send"]]
        self.assertEqual(len(said), 1)
        self.assertEqual(L.load()["performance"]["panic_key"], "")
        again = self.login(L.load())
        self.assertFalse([c for c in again.calls if c[:2] == ["spawn", "notify-send"]])


class Probes(unittest.TestCase):
    def test_the_two_facts_behind_has_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": tmp}
            self.assertFalse(A.menu_installed(env))
            program = os.path.join(tmp, A.MENU_PROGRAM)
            with open(program, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
            os.chmod(program, 0o755)
            with mock.patch.object(A, "LIVE_USB_MARK", tmp):
                self.assertTrue(A.live_usb())
                self.assertTrue(A.menu_installed(env))        # it is there, but no session starts in it
                self.assertFalse(A.has_menu(env))
            with mock.patch.object(A, "LIVE_USB_MARK", os.path.join(tmp, "none")):
                self.assertFalse(A.live_usb())
                self.assertTrue(A.has_menu(env))

    def test_has_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": tmp}
            with mock.patch.object(A, "LIVE_USB_MARK", os.path.join(tmp, "archiso")):
                self.assertFalse(A.has_menu(env))
                prog = os.path.join(tmp, "yutu-terrace")
                with open(prog, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\n")
                os.chmod(prog, 0o755)
                self.assertTrue(A.has_menu(env))
                os.mkdir(os.path.join(tmp, "archiso"))
                self.assertFalse(A.has_menu(env))

    def test_pad_connected(self):
        guide = types.ModuleType("yutupad.guide")
        pkg = types.ModuleType("yutupad")
        pkg.guide = guide
        path = list(sys.path)
        with mock.patch.dict(sys.modules, {"yutupad": pkg, "yutupad.guide": guide}):
            guide.pad_nodes = lambda: [("/dev/input/event7", 1, 2)]
            self.assertTrue(A.pad_connected())
            guide.pad_nodes = lambda: []
            self.assertFalse(A.pad_connected())
            guide.pad_nodes = mock.Mock(side_effect=OSError("no"))
            self.assertFalse(A.pad_connected())
        with mock.patch.dict(sys.modules, {"yutupad": None}):
            self.assertFalse(A.pad_connected())
        self.assertEqual(sys.path, path)

    def test_the_real_pad_reader_has_what_is_asked(self):
        lib = os.path.join(HERE, "..", "..", "full-moon", "system", "usr", "local", "lib", "yutu-pad")
        self.assertTrue(A.PAD_LIB.endswith("/usr/local/lib/yutu-pad"))
        with mock.patch.object(A, "PAD_LIB", lib), mock.patch.dict(sys.modules):
            self.assertFalse(A.pad_connected())               # no /sys/class/input on the development computer
            self.assertIn("yutupad.guide", sys.modules)


class LaterApply(Session):
    def apply(self, look, live, running=(), game=False, was=None):
        H.update_live(mode=live[0], menu=live[1], covering=live[2])
        rec = Recorder(running=running)
        A.apply(look, game=game, runner=rec, was=was)
        return rec

    def stopped_bar(self, rec):
        return rec.did("pkill", "-x", "waybar")

    def test_the_game_menu_on_screen_keeps_the_bar_and_desk_away(self):
        for game in (False, True):
            rec = self.apply(self.look(), ("menu", "shown", True), game=game)
            self.assertFalse(rec.did("spawn", "waybar"))
            self.assertTrue(rec.did("systemctl", "--user", "stop", DESK))

    def test_a_switch_to_the_desktop_keeps_the_bar_it_has_just_started(self):
        # home.py starts the bar first and writes the new mode once its layer is open (up to 4 s): until then the
        # state still says the menu covers the screen. A game that closes in that time applies the look.
        for game in (False, True):
            rec = self.apply(self.look(), ("menu", "shown", True), ("waybar",), game=game)
            self.assertFalse(self.stopped_bar(rec))
            self.assertIn("waybar", rec.procs)

    def test_a_switch_that_ends_during_an_apply_keeps_its_desk(self):
        class SwitchEnds(Recorder):
            def run(self, argv, env=None):
                if argv[0] == "makoctl":                 # between the bar and the desk
                    H.update_live(mode="desktop", menu="hidden", covering=False)
                return super().run(argv, env)
        H.update_live(mode="menu", menu="shown", covering=True)
        rec = SwitchEnds(running=("waybar",))
        A.apply(self.look(), runner=rec)
        self.assertTrue(rec.did("systemctl", "--user", "start", DESK))
        self.assertFalse(rec.did("systemctl", "--user", "stop", DESK))

    def test_a_bar_that_stands_in_for_a_slow_menu_stays(self):
        rec = self.apply(self.look(), ("menu", "starting", False), ("waybar",))
        self.assertFalse(self.stopped_bar(rec))
        look = self.look()
        look["bar"]["enabled"] = look["dock"]["enabled"] = False            # the look itself wants none
        self.assertTrue(self.stopped_bar(self.apply(look, ("menu", "starting", False), ("waybar",))))

    def test_the_bar_switch_works_at_once(self):
        rec = self.apply(self.look(menu_hides_bar=False), ("menu", "shown", True))
        self.assertTrue(rec.did("spawn", "waybar"))
        kept, hides = self.look(menu_hides_bar=False), self.look()
        for menu, covering in (("hidden", False), ("shown", True)):         # hidden: a window is in front
            live = ("menu", menu, covering)
            self.assertTrue(self.stopped_bar(self.apply(hides, live, ("waybar",), was=kept)), menu)
            self.assertFalse(self.stopped_bar(self.apply(hides, live, ("waybar",), was=hides)), menu)
            self.assertFalse(self.stopped_bar(self.apply(kept, live, ("waybar",), was=hides)), menu)
        for live in (("menu", "starting", False), ("menu", "off", False), ("desktop", "shown", False)):
            self.assertFalse(self.stopped_bar(self.apply(hides, live, ("waybar",), was=kept)), live)

    def test_the_bar_switch_from_the_command_line(self):
        L.save(self.look(menu_hides_bar=False))
        H.update_live(mode="menu", menu="hidden", covering=False)
        rec = Recorder(running=("waybar",))
        with mock.patch.object(A, "Runner", return_value=rec), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["set", "home.menu_hides_bar", "true"]), 0)
        self.assertTrue(self.stopped_bar(rec))

    def test_the_desktop_with_the_menu_over_it_is_untouched(self):
        rec = self.apply(self.look(), ("desktop", "shown", False), ("waybar",))
        self.assertFalse(self.stopped_bar(rec))
        self.assertTrue(rec.did("systemctl", "--user", "start", DESK))

    def test_no_state_file_means_the_desktop(self):
        rec = Recorder()
        A.apply(self.look("menu"), runner=rec)
        self.assertTrue(rec.did("spawn", "waybar"))
        self.assertTrue(rec.did("systemctl", "--user", "start", DESK))


class Camera(LaterApply):
    """The camera runs only while its eye can be seen."""

    def cam_look(self, wallpaper=True, privacy=False, **home):
        look = self.look(**home)
        look["wallpaper"]["shader"] = "gaze-dragon"
        look["gaze"]["enabled"], look["privacy"]["enabled"] = wallpaper, privacy
        return look

    def on(self, rec):
        got = [c[2] for c in rec.calls if c[:2] == ["systemctl", "--user"] and c[-1] == GZ.UNIT]
        self.assertEqual(len(got), 1)
        return got[0] == "start"

    def test_off_behind_the_game_menu(self):
        for look in (self.cam_look(), self.cam_look(False, True), self.cam_look(True, True)):
            self.assertTrue(self.on(self.apply(look, ("desktop", "off", False))))
            self.assertFalse(self.on(self.apply(look, ("menu", "shown", True))))

    def test_off_in_game_menu_mode_with_the_bar_kept_too(self):
        # The menu's surface lies over the whole screen, the bar and its camera eye included, and nothing tells the
        # camera when the menu comes back: so it rests for the whole mode.
        for look in (self.cam_look(menu_hides_bar=False), self.cam_look(False, True, menu_hides_bar=False)):
            for live in (("menu", "shown", True), ("menu", "hidden", False), ("menu", "starting", False)):
                self.assertFalse(self.on(self.apply(look, live)), live)
                rec = Recorder()
                self.assertFalse(A.sync_camera(look, runner=rec))

    def test_it_follows_the_switch(self):
        look = self.cam_look()
        for live, wanted in ((("menu", "shown", True), False), (("desktop", "off", False), True)):
            H.update_live(mode=live[0], menu=live[1], covering=live[2])
            rec = Recorder()
            self.assertEqual(A.sync_camera(look, runner=rec), wanted)
            self.assertEqual(rec.calls, [["systemctl", "--user", "start" if wanted else "stop", GZ.UNIT]])
        rec = Recorder()
        self.assertIsNone(A.sync_camera(L.defaults(), runner=rec))      # both switches off: nothing to do
        self.assertEqual(rec.calls, [])


class Command(Session):
    def run_home(self, *words, **result):
        rec = Recorder()
        look = self.look()
        look["privacy"]["enabled"] = True
        L.save(look)
        with mock.patch.object(H, "login_start", return_value=result.get("login", True)) as login, \
                mock.patch.object(H, "main", return_value=result.get("code", 0)) as main, \
                mock.patch.object(A, "Runner", return_value=rec), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["home"] + list(words))
        return code, login, main, rec

    def test_login_goes_to_the_first_switch(self):
        code, login, main, rec = self.run_home("login")
        self.assertEqual(code, 0)
        self.assertEqual(login.call_args[0][0]["home"]["start_in"], "desktop")
        self.assertFalse(main.called)
        self.assertTrue(rec.calls)
        self.assertEqual(self.run_home("login", login=False)[0], 1)

    def test_the_other_words_go_to_home(self):
        for words in (["menu"], ["desktop", "--live"], ["toggle"]):
            code, login, main, rec = self.run_home(*words)
            self.assertEqual((code, main.call_args[0][0]), (0, words))
            self.assertFalse(login.called)
            self.assertEqual(rec.calls[-1][-1], GZ.UNIT)
        self.assertEqual(self.run_home("status")[3].calls, [])
        code, _login, _main, rec = self.run_home("sideways", code=2)
        self.assertEqual((code, rec.calls), (2, []))
        self.assertEqual(self.run_home("menu", code=1)[0], 1)

    def test_help(self):
        self.assertIn("moonmirror home menu|desktop|toggle|status", cli.__doc__)
        self.assertNotIn("home login", cli.__doc__)


if __name__ == "__main__":
    unittest.main()
