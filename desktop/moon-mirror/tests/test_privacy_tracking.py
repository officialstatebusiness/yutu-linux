"""How the privacy screen and the tracking wallpaper share the camera tracker (gaze.py), the new look keys
(privacy, appearance, quality, panic key, theming defaults), the apply units, the command line and the
Shishi look. Generated data, fakes and temp folders only: no camera, no GTK, no Hyprland, nothing in the
real home folder. Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import contextlib
import io
import itertools
import json
import os
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import apply as A  # noqa: E402
from moonmirror import cli  # noqa: E402
from moonmirror import gaze as GZ  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import privacy as PV  # noqa: E402
from moonmirror import render as R  # noqa: E402

W, H = 320, 240
GAZE_UNIT = "moonmirror-gaze.service"
PRIVACY_UNIT = "moonmirror-privacy.service"


def tracks(look):
    """Fake shader reader: the gaze-* shaders follow the viewer, the others do not."""
    return "uniform vec3 u_view;" if look["wallpaper"]["shader"].startswith("gaze-") else "void main() {}"


def make_look(gaze=False, wallpaper="gaze-dragon", privacy=False, shoulder=True, away=20, lock=False,
              in_games=False, lite=False):
    look = L.defaults()
    if wallpaper == "image":
        look["wallpaper"]["kind"] = "image"
    else:
        look["wallpaper"].update(kind="shader", shader=wallpaper)
    look["gaze"]["enabled"] = gaze
    look["privacy"].update(enabled=privacy, shoulder=shoulder, away_seconds=away, lock_when_away=lock,
                           in_games=in_games)
    look["performance"]["lite_desktop"] = lite
    return L.clean(look)


class ShareEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mmpt")
        self.patch = mock.patch.dict(os.environ, {"MOONMIRROR_SHARE": SHARE, "HOME": self.tmp,
                                                  "XDG_RUNTIME_DIR": self.tmp})
        self.patch.start()
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "HYPRLAND_INSTANCE_SIGNATURE"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)


# ---------------------------------------------------------------- look keys

class LookKeys(unittest.TestCase):
    def test_privacy_keys_wired_and_off(self):
        for key, (default, _check, _label) in PV.SCHEMA_ADDITIONS.items():
            self.assertIn(key, L.SCHEMA)
            self.assertEqual(L.SCHEMA[key][0], default)
        self.assertIn("privacy", L.GROUPS)
        self.assertNotIn("privacy", L.DROPPABLE)          # game mode never "drops" the privacy screen
        d = L.defaults()
        self.assertFalse(d["privacy"]["enabled"])
        self.assertEqual(L.clean(d, []), L.clean(d))
        notes = []
        L.clean(L.defaults(), notes)
        self.assertEqual(notes, [])

    def test_privacy_bad_values_fall_back(self):
        notes = []
        look = L.clean({"privacy": {"enabled": "yes", "away_seconds": 3, "lock_seconds": 5}}, notes)
        self.assertEqual((look["privacy"]["enabled"], look["privacy"]["away_seconds"],
                          look["privacy"]["lock_seconds"]), (False, 20, 60))
        self.assertEqual(len(notes), 3)
        self.assertEqual(L.clean({"privacy": {"away_seconds": 0}})["privacy"]["away_seconds"], 0)

    def test_new_keys_and_defaults(self):
        want = {"appearance.mode": "auto", "performance.quality": "balanced",
                "performance.panic_key": "SUPER + CTRL + 0", "cursor.theme": "Breeze_Light",
                "cursor.size": 24, "icons.theme": "Papirus-Dark"}
        for key, default in want.items():
            self.assertEqual(L.SCHEMA[key][0], default, key)
        self.assertIn("appearance", L.GROUPS)
        self.assertEqual(L.kind_of("appearance.mode"), "choice")
        self.assertEqual(L.SCHEMA["appearance.mode"][1].options, ("auto", "light", "dark"))
        self.assertEqual(L.kind_of("performance.quality"), "choice")
        self.assertEqual(L.SCHEMA["performance.quality"][1].options, ("light", "balanced", "rich"))
        self.assertEqual(L.kind_of("performance.panic_key"), "text")

    def test_panic_key_values(self):
        ok = L.SCHEMA["performance.panic_key"][1]
        for good in ("SUPER + CTRL + 0", "", "F12", "SUPER + SHIFT + ALT + CTRL + Escape", "XF86Tools"):
            self.assertTrue(ok(good), good)
        for bad in ("SUPER+0", "SUPER + ", "META + 0", 'SUPER + 0"); os.execute("x', "SUPER + a b", None, 5,
                    "SUPER + CTRL + ALT + SHIFT + SUPER + 0"):
            self.assertFalse(ok(bad), bad)

    def test_old_looks_load_quietly(self):
        notes = []
        look = L.clean({"name": "Old", "colors": {"background": "#F2EEE3"}, "version": 2}, notes)
        self.assertEqual(notes, [])
        self.assertEqual(look["appearance"]["mode"], "auto")
        self.assertEqual(look["performance"]["quality"], "balanced")

    def test_light_and_dark(self):
        dark, light = L.defaults(), L.defaults()
        dark["colors"]["background"] = "#0E1420"                         # the default look is light
        light["colors"]["background"] = "#F2EEE3"
        self.assertTrue(L.is_dark(dark))
        self.assertFalse(L.is_dark(light))
        self.assertEqual(L.icon_theme_for(dark), "Papirus-Dark")
        self.assertEqual(L.icon_theme_for(light), "Papirus-Light")     # dark icons would vanish on light
        light["appearance"]["mode"] = "dark"
        self.assertTrue(L.is_dark(light))
        self.assertEqual(L.icon_theme_for(light), "Papirus-Dark")
        dark["appearance"]["mode"] = "light"
        self.assertFalse(L.is_dark(dark))
        dark["icons"]["theme"] = "hicolor"                              # other themes are used as named
        self.assertEqual(L.icon_theme_for(dark), "hicolor")
        self.assertFalse(L.is_dark({}))                                 # missing parts: the default look

    def test_presets_never_switch_the_privacy_screen(self):
        preset = make_look(privacy=True)
        self.assertFalse(L.keep_camera_switch(preset, L.defaults())["privacy"]["enabled"])
        self.assertTrue(L.keep_camera_switch(make_look(), make_look(privacy=True))["privacy"]["enabled"])

    def test_cli_set_parses_privacy(self):
        self.assertIs(L.parse_value("privacy.enabled", "on"), True)
        self.assertEqual(L.parse_value("privacy.away_seconds", "0"), 0)
        self.assertEqual(L.parse_value("appearance.mode", "dark"), "dark")


# ---------------------------------------------------------------- who wants the tracker (look level)

class UsersWanted(unittest.TestCase):
    def expected(self, gaze, wallpaper, privacy, shoulder, away, lock, in_games, lite, game):
        wall = gaze and not lite and wallpaper.startswith("gaze-") and not game
        priv_on = privacy and (shoulder or away > 0 or lock)
        priv = priv_on and (not game or (in_games and shoulder))
        return tuple(u for u, w in ((GZ.WALLPAPER, wall), (GZ.PRIVACY, priv)) if w)

    def test_every_combination(self):
        n = 0
        for gaze, wallpaper, privacy, shoulder, away, lock, in_games, lite, game in itertools.product(
                (False, True), ("gaze-dragon", "moon-tide", "image"), (False, True), (False, True), (0, 20),
                (False, True), (False, True), (False, True), (False, True)):
            look = make_look(gaze, wallpaper, privacy, shoulder, away, lock, in_games, lite)
            want = self.expected(gaze, wallpaper, privacy, shoulder, away, lock, in_games, lite, game)
            self.assertEqual(GZ.users_wanted(look, game, tracks), want,
                             (gaze, wallpaper, privacy, shoulder, away, lock, in_games, lite, game))
            n += 1
        self.assertEqual(n, 768)

    def test_eye_place(self):
        self.assertIsNone(GZ.indicator_place(make_look()))
        self.assertEqual(GZ.indicator_place(make_look(privacy=True)), "bar")
        self.assertEqual(GZ.indicator_place(make_look(gaze=True)), "bar")
        look = make_look(privacy=True)
        look["bar"]["enabled"] = False
        self.assertIsNone(GZ.indicator_place(look))
        look["dock"]["enabled"] = True
        self.assertEqual(GZ.indicator_place(look), "dock")
        # Always light switches the wallpaper's tracking off, not the privacy screen.
        self.assertEqual(GZ.indicator_place(make_look(privacy=True, lite=True)), "bar")
        self.assertIsNone(GZ.indicator_place(make_look(gaze=True, lite=True)))


# ---------------------------------------------------------------- run conditions (service level)

class ConditionsTable(unittest.TestCase):
    def test_every_combination(self):
        n = 0
        for facts in itertools.product((False, True), repeat=5):
            f = dict(zip(GZ.Conditions.NAMES, facts))
            for wall_on, priv_on, in_games in itertools.product((False, True), repeat=3):
                c = GZ.Conditions(wallpaper=wall_on, privacy=priv_on, privacy_in_games=in_games)
                c.update(**f)
                wall = wall_on and not any(facts)
                priv = priv_on and not (f["locked"] or f["screen_off"] or (f["game"] and not in_games))
                want = tuple(u for u, w in ((GZ.WALLPAPER, wall), (GZ.PRIVACY, priv)) if w)
                self.assertEqual(c.users(), want, (f, wall_on, priv_on, in_games))
                self.assertEqual(c.blocked() is None, bool(want))
                if not want:
                    if not (wall_on or priv_on):
                        self.assertEqual(c.blocked(), "off")
                    else:
                        self.assertIn(c.blocked(), GZ.Conditions.NAMES)
                        self.assertTrue(getattr(c, c.blocked()))
                self.assertEqual(c.needs_polling(),
                                 f["locked"] or f["screen_off"] or (f["no_desk"] and wall_on))
                n += 1
        self.assertEqual(n, 256)

    def test_privacy_ignores_windows_and_the_desk(self):
        c = GZ.Conditions(wallpaper=True, privacy=True)
        c.update(covered=True, no_desk=True)
        self.assertEqual(c.users(), (GZ.PRIVACY,))
        c.configure(privacy=False)
        self.assertEqual(c.blocked(), "covered")
        self.assertFalse(c.configure(privacy=False))


# ---------------------------------------------------------------- the service with fakes

class FakeSender:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)
        return True

    def rebound(self):
        return False

    def close(self):
        self.closed = True


class FakePresence:
    def __init__(self):
        self.updates = []
        self.closes = 0

    def update(self, faces, main, now):
        self.updates.append((faces, main, now))

    def close(self):
        self.closes += 1


class FakeCapture:
    made = []

    def __init__(self, on_frame, on_error):
        self.on_frame, self.on_error = on_frame, on_error
        self.opened = self.closed = False
        self.fps = []
        FakeCapture.made.append(self)

    def open(self):
        self.opened = True

    def set_fps(self, fps):
        self.fps.append(fps)

    def close(self):
        self.closed = True


def face(cx, w=60):
    return (cx - w / 2.0, 70, w, w)


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class ServiceSharing(unittest.TestCase):
    def setUp(self):
        FakeCapture.made = []
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.state = os.path.join(self.dir, GZ.STATE_NAME)
        self.clock = Clock()
        self.sender = FakeSender()
        self.presence = FakePresence()
        self.pokes = 0

    def make(self, wallpaper=True, privacy=True, in_games=False):
        def bar():
            self.pokes += 1
        svc = GZ.Service({"fov": 70, "mirror": False, "screen_h_mm": 215.4},
                         lambda f, e: FakeCapture(f, e), self.sender, self.state, clock=self.clock, bar=bar,
                         log=lambda text: None, presence=self.presence)
        svc.cond.configure(wallpaper=wallpaper, privacy=privacy, privacy_in_games=in_games)
        return svc

    def state_now(self):
        return GZ.read_state(self.state)

    def frame(self, svc, faces, dt=1 / 15.0):
        self.clock.t += dt
        svc.capture.on_frame(faces, W, H, self.clock.t)

    def test_privacy_alone_runs_while_windows_cover_the_desktop(self):
        svc = self.make(wallpaper=False)
        svc.update(covered=True, no_desk=True)
        self.assertIsNotNone(svc.capture)
        st = self.state_now()
        self.assertEqual((st["camera"], st["uses"]), ("on", [GZ.PRIVACY]))
        self.assertIn("privacy screen", GZ.bar_status(self.state)["tooltip"])
        self.assertEqual(svc.capture.fps, [GZ.FPS_PRIVACY])
        n = len(self.sender.sent)
        self.frame(svc, [face(160)])
        self.frame(svc, [face(160), face(260, 40)])
        self.assertEqual(self.presence.updates[-2][:2], (1, True))
        self.assertEqual(self.presence.updates[-1][:2], (2, True))
        self.assertEqual(len(self.sender.sent), n)              # the desk gets no positions
        self.assertIsNone(svc.tracker)

    def test_both_then_covered_keeps_privacy_and_stops_the_wallpaper(self):
        svc = self.make()
        svc.update(covered=False)
        self.assertEqual(svc.users, (GZ.WALLPAPER, GZ.PRIVACY))
        self.assertEqual(self.state_now()["uses"], [GZ.WALLPAPER, GZ.PRIVACY])
        self.frame(svc, [face(160)])
        self.assertTrue(self.sender.sent[-1].endswith(" 1\n"))
        cap = svc.capture
        pokes = self.pokes
        svc.update(covered=True)
        self.assertIs(svc.capture, cap)                          # camera stays open: no blink
        self.assertFalse(cap.closed)
        self.assertEqual(self.sender.sent[-1], GZ.STOP_MESSAGE)  # wallpaper eases back to its still pose
        self.assertIsNone(svc.tracker)
        self.assertEqual(self.state_now()["uses"], [GZ.PRIVACY])
        self.assertEqual(self.pokes, pokes + 1)                  # tooltip refreshed
        n = len(self.sender.sent)
        for _ in range(20):
            self.frame(svc, [face(150 + random.random() * 20)])
        self.assertEqual(len(self.sender.sent), n)               # nothing more to the desk while covered
        self.assertEqual(len(self.presence.updates), 21)
        svc.update(covered=False)                                # desktop back: positions again
        self.frame(svc, [face(160)])
        self.assertTrue(self.sender.sent[-1].endswith(" 1\n"))
        self.assertEqual(len(FakeCapture.made), 1)

    def test_game_closes_unless_in_games(self):
        for in_games, stays in ((False, False), (True, True)):
            FakeCapture.made = []
            svc = self.make(in_games=in_games)
            svc.update(game=False)
            svc.update(game=True)
            self.assertEqual(svc.capture is not None, stays, in_games)
            self.assertEqual(self.state_now()["camera"], "on" if stays else "off")
            self.assertIsNone(svc.tracker)                       # the wallpaper never tracks in a game
            if not stays:
                self.assertEqual(self.state_now()["reason"], "game")

    def test_lock_and_screen_off_close_for_both(self):
        for cond in ("locked", "screen_off"):
            svc = self.make(in_games=True)
            svc.update(**{cond: False})
            closes = self.presence.closes
            svc.update(**{cond: True})
            self.assertIsNone(svc.capture, cond)
            self.assertGreater(self.presence.closes, closes)     # the privacy screen clears by itself
            self.assertEqual(self.state_now(), {"camera": "off", "reason": cond, "pid": 0, "uses": []})

    def test_privacy_switched_off_while_covered_closes_the_camera(self):
        svc = self.make()
        svc.update(covered=True)
        self.assertIsNotNone(svc.capture)
        svc.configure(privacy=False)
        self.assertIsNone(svc.capture)
        self.assertEqual(self.state_now()["reason"], "covered")

    def test_wallpaper_only_never_feeds_the_privacy_screen(self):
        svc = self.make(privacy=False)
        svc.update(covered=False)
        self.frame(svc, [face(160), face(60, 40)])
        self.assertEqual(self.presence.updates, [])
        self.assertEqual(svc.capture.fps, [GZ.FPS_FACE])

    def test_privacy_rate_drops_when_nobody_is_there(self):
        svc = self.make(wallpaper=False)
        svc.update(covered=False)
        cap = svc.capture
        self.frame(svc, [face(160)])
        for _ in range(int((GZ.SEARCH_AFTER + 1) * GZ.FPS_PRIVACY)):
            self.frame(svc, [], 1 / GZ.FPS_PRIVACY)
        self.assertEqual(cap.fps[-1], GZ.FPS_SEARCH)
        self.frame(svc, [face(160)])
        self.assertEqual(cap.fps[-1], GZ.FPS_PRIVACY)
        self.assertGreaterEqual(GZ.FPS_PRIVACY, 5.0)             # privacy.py's 0.4 s trigger needs ~5

    def test_eye_is_truthful_under_random_changes(self):
        rnd = random.Random(7)
        for in_games in (False, True):
            svc = self.make(in_games=in_games)
            for _ in range(400):
                if rnd.random() < 0.2:
                    svc.configure(wallpaper=rnd.random() < 0.5, privacy=rnd.random() < 0.5)
                else:
                    svc.update(**{rnd.choice(GZ.Conditions.NAMES): rnd.random() < 0.5})
                if svc.capture is not None and rnd.random() < 0.5:
                    self.frame(svc, [face(160)] * rnd.randint(0, 2))
                st = self.state_now()
                self.assertEqual(st["camera"] == "on", svc.capture is not None)
                self.assertEqual(tuple(st["uses"]), svc.cond.users() if svc.capture else ())
                self.assertEqual(svc.tracker is not None, GZ.WALLPAPER in svc.cond.users())
                self.assertEqual(GZ.bar_status(self.state)["text"] == GZ.EYE, svc.capture is not None)
            svc.stop()
            self.assertEqual(self.state_now()["camera"], "off")

    def test_stop_silences_the_privacy_screen(self):
        svc = self.make()
        svc.update(covered=True)
        closes = self.presence.closes
        svc.stop()
        self.assertGreater(self.presence.closes, closes)
        self.assertEqual(self.sender.sent[-1], GZ.STOP_MESSAGE)

    def test_presence_of(self):
        self.assertEqual(GZ.presence_of([], W), (0, False))
        self.assertEqual(GZ.presence_of([face(160)], W), (1, True))
        self.assertEqual(GZ.presence_of([face(20, 30)], W), (1, False))       # at the edge: not the user
        self.assertEqual(GZ.presence_of([face(160, 40), face(300, 80)], W), (2, False))  # biggest at edge
        self.assertEqual(GZ.presence_of([face(160, 80), face(300, 40)], W), (2, True))
        self.assertEqual(GZ.presence_of([(0, 0, 0, 0)], W), (0, False))       # broken boxes do not count

    def test_real_presence_sender_round_trip(self):
        path = os.path.join(self.dir, PV.SOCKET_NAME)
        import socket
        rx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        rx.bind(path)
        rx.setblocking(False)
        self.addCleanup(rx.close)
        self.presence = PV.PresenceSender(path)
        svc = self.make(wallpaper=False)
        svc.update(covered=True)
        self.frame(svc, [face(160)])
        self.assertEqual(PV.parse_presence(rx.recv(64)), (1, True))
        svc.stop()
        self.assertIsNone(self.presence.sock)


# ---------------------------------------------------------------- apply: units and the eye

class ApplyUnits(ShareEnv):
    def run_apply(self, look, game=False):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"
        runner = mock.Mock()
        runner.run.return_value = 1
        runner.running.return_value = False
        with mock.patch.object(A, "on_battery", return_value=False):
            A.apply(look, game=game, runner=runner)
        return [c.args[0] for c in runner.run.call_args_list if c.args[0][:2] == ["systemctl", "--user"]]

    def test_privacy_unit_follows_the_switch(self):
        self.assertIn(["systemctl", "--user", "stop", PRIVACY_UNIT], self.run_apply(make_look()))
        on = make_look(privacy=True)
        self.assertIn(["systemctl", "--user", "start", PRIVACY_UNIT], self.run_apply(on))
        self.assertIn(["systemctl", "--user", "start", PRIVACY_UNIT], self.run_apply(on, game=True))
        nothing = make_look(privacy=True, shoulder=False, away=0, lock=False)
        self.assertIn(["systemctl", "--user", "stop", PRIVACY_UNIT], self.run_apply(nothing))

    def test_privacy_unit_starts_before_the_tracker(self):
        calls = self.run_apply(make_look(gaze=True, privacy=True))
        units = [c[3] for c in calls]
        self.assertLess(units.index(PRIVACY_UNIT), units.index(GAZE_UNIT))

    def test_tracker_never_runs_without_the_eye_on_the_bar(self):
        """Truthful indicator: whenever apply starts the tracker, the bar or dock config it wrote has the eye."""
        for gaze, wallpaper, privacy, in_games, bar, dock, game in itertools.product(
                (False, True), ("gaze-dragon", "image"), (False, True), (False, True), (False, True),
                (False, True), (False, True)):
            look = make_look(gaze=gaze, wallpaper=wallpaper, privacy=privacy, in_games=in_games)
            look["bar"]["enabled"], look["dock"]["enabled"] = bar, dock
            if A.needs_gaze(look, game):
                text = R.render(look, game).files["waybar/config.jsonc"]
                self.assertIn('"custom/gaze"', text, (gaze, wallpaper, privacy, in_games, bar, dock, game))

    def test_tracker_for_the_privacy_screen(self):
        look = make_look(wallpaper="image", privacy=True)
        # render.py places the eye for the privacy screen too (no stand-in: the real path is checked).
        self.assertEqual(R.gaze_indicator(R.effective(look)), "bar")
        self.assertTrue(A.needs_gaze(look))                             # any wallpaper, windows or not
        self.assertFalse(A.needs_gaze(look, game=True))                 # games: only with in_games
        self.assertTrue(A.needs_gaze(make_look(privacy=True, in_games=True), game=True))
        self.assertFalse(A.needs_gaze(make_look(privacy=True, in_games=True, shoulder=False), game=True))
        self.assertTrue(A.needs_gaze(make_look(privacy=True, lite=True)))   # not an effect
        off = make_look(privacy=True)
        off["bar"]["enabled"] = off["dock"]["enabled"] = False
        self.assertFalse(A.needs_gaze(off))                             # nowhere to show the eye

    def test_wallpaper_rules_unchanged(self):
        self.assertTrue(A.needs_gaze(make_look(gaze=True)))
        self.assertFalse(A.needs_gaze(make_look(gaze=True), game=True))
        self.assertFalse(A.needs_gaze(make_look(gaze=True, wallpaper="moon-tide")))
        self.assertFalse(A.needs_gaze(make_look(gaze=True, in_games=True), game=True))


# ---------------------------------------------------------------- command line

class CommandLine(ShareEnv):
    def test_privacy_entry(self):
        self.assertIn("moonmirror privacy", cli.__doc__)
        with mock.patch.object(PV, "main", return_value=0) as run:
            self.assertEqual(cli.main(["privacy"]), 0)
        run.assert_called_once_with()

    def test_panic_toggles_always_light(self):
        self.assertIn("moonmirror panic", cli.__doc__)
        L.save(L.defaults())
        out = io.StringIO()
        with mock.patch.object(cli, "_apply_now") as applied, \
                mock.patch.object(A.Runner, "run", return_value=0) as ran, contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["panic"]), 0)
            self.assertTrue(L.load()["performance"]["lite_desktop"])
            self.assertTrue(applied.call_args[0][0]["performance"]["lite_desktop"])
            self.assertEqual(ran.call_args[0][0][0], "notify-send")
            self.assertEqual(cli.main(["panic"]), 0)
            self.assertFalse(L.load()["performance"]["lite_desktop"])

    def test_panic_keeps_the_privacy_screen(self):
        look = make_look(privacy=True)
        cli.toggle_panic(look)
        self.assertTrue(look["performance"]["lite_desktop"])
        self.assertTrue(A.needs_privacy(look))

    def test_eye_click_turns_both_camera_features_off(self):
        L.save(make_look(gaze=True, privacy=True))
        runner = mock.Mock()
        runner.run.return_value = 1
        runner.running.return_value = False
        with mock.patch.object(A, "on_battery", return_value=False):
            self.assertEqual(GZ.switch_off(runner=runner), 0)
        look = L.load()
        self.assertFalse(look["gaze"]["enabled"])
        self.assertFalse(look["privacy"]["enabled"])
        self.assertEqual(runner.run.call_args_list[0].args[0], ["systemctl", "--user", "stop", GAZE_UNIT])
        self.assertEqual(GZ.read_state(GZ.state_path())["camera"], "off")


# ---------------------------------------------------------------- the lion look

class ShishiLook(ShareEnv):
    PATH = os.path.join(SHARE, "presets", "shishi.json")

    def test_loads_clean_still_and_camera_off(self):
        with open(self.PATH, encoding="utf-8") as f:
            raw = json.load(f)
        for group, values in raw.items():
            if isinstance(values, dict):
                for key in values:
                    self.assertIn("%s.%s" % (group, key), L.SCHEMA)
        notes = []
        look = L.load(self.PATH, notes)
        self.assertEqual(notes, [])
        self.assertEqual(look["name"], "Shishi 石狮")
        self.assertIn("Shishi 石狮", L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE}))
        self.assertEqual((look["wallpaper"]["kind"], look["wallpaper"]["shader"]), ("shader", "gaze-lion"))
        self.assertFalse(look["wallpaper"]["animate"])
        self.assertFalse(look["gaze"]["enabled"])
        self.assertFalse(look["privacy"]["enabled"])
        self.assertFalse(A.needs_gaze(look))
        look["gaze"]["enabled"] = True
        self.assertTrue(A.needs_gaze(look))                    # one switch away from following you
        for game in (False, True):
            R.render(look, game=game)
        self.assertTrue(L.is_dark(look))
        self.assertEqual(L.icon_theme_for(look), "Papirus-Dark")

    def test_readable_text(self):
        def lum(h):
            def ch(v):
                v /= 255.0
                return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
            r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
            return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)

        def contrast(a, b):
            la, lb = sorted((lum(a), lum(b)), reverse=True)
            return (la + 0.05) / (lb + 0.05)
        c = L.load(self.PATH)["colors"]
        self.assertGreaterEqual(contrast(c["text"], c["background"]), 7.0)
        self.assertGreaterEqual(contrast(c["text"], c["surface"]), 4.5)
        self.assertGreaterEqual(contrast(c["muted"], c["background"]), 4.5)


if __name__ == "__main__":
    unittest.main()
