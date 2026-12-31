"""How viewer tracking (gaze.py), the tracking wallpapers (gaze-dragon, gaze-lion, glow-field) and the hologram
screen effect are wired into look, render, apply, desk, the command line, the settings window and the presets.
Pure functions and a local Unix socket only: no GTK, no GL, no camera, nothing in the real home folder.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import contextlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))

from moonmirror import app as APP  # noqa: E402  (no GTK import at module level)
from moonmirror import apply as A  # noqa: E402
from moonmirror import cli  # noqa: E402
from moonmirror import desk as D  # noqa: E402
from moonmirror import gaze as GZ  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402

UNIT = "moonmirror-gaze.service"
NEW_PRESETS = {"panlong.json": ("Panlong 蟠龙", "gaze-dragon"), "liuguang.json": ("Liuguang 流光", "glow-field")}


def shader_look(name="gaze-dragon", gaze=False, **wallpaper):
    look = L.defaults()
    look["wallpaper"].update(kind="shader", shader=name, **wallpaper)
    look["gaze"]["enabled"] = gaze
    return L.clean(look)


def waybar(rendered):
    text = rendered.files["waybar/config.jsonc"]
    return json.loads(text.split("\n", 1)[1])


class ShareEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mmg")
        self.patch = mock.patch.dict(os.environ, {"MOONMIRROR_SHARE": SHARE, "HOME": self.tmp,
                                                  "XDG_RUNTIME_DIR": self.tmp})
        self.patch.start()
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "HYPRLAND_INSTANCE_SIGNATURE"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)


# ---------------------------------------------------------------- look

class LookKeys(unittest.TestCase):
    def test_gaze_keys_are_settings_and_off(self):
        for key in GZ.SCHEMA_ADDITIONS:
            self.assertIn(key, L.SCHEMA)
        self.assertIn("gaze", L.GROUPS)
        d = L.defaults()
        self.assertFalse(d["gaze"]["enabled"])           # camera off until the owner switches it on
        self.assertEqual(d["gaze"]["fov"], GZ.DEFAULT_FOV)
        self.assertEqual(L.SCHEMA["gaze.enabled"][2], "Track where I sit (uses the camera)")
        self.assertEqual(L.kind_of("gaze.enabled"), "switch")
        self.assertEqual(L.kind_of("gaze.fov"), "number")

    def test_wallpaper_keys(self):
        d = L.defaults()
        self.assertEqual(d["wallpaper"]["glow_style"], "still")
        self.assertFalse(d["wallpaper"]["animate"])       # still by default (owner rule)
        self.assertEqual(L.kind_of("wallpaper.glow_style"), "choice")
        self.assertEqual(tuple(L.SCHEMA["wallpaper.glow_style"][1].options), ("still", "spin", "breathe", "chase"))
        self.assertTrue(L.check_value("wallpaper.live_scale", 0.25))
        self.assertFalse(L.check_value("wallpaper.live_scale", 0.1))
        self.assertFalse(L.check_value("wallpaper.live_scale", 1.5))

    def test_new_shaders_selectable_and_shipped(self):
        for s in ("gaze-dragon", "gaze-lion", "glow-field"):
            self.assertIn(s, L.SHADERS)
            self.assertIn(s, L.TRACKING_SHADERS)
            self.assertTrue(os.path.isfile(os.path.join(SHARE, "shaders", s + ".frag")), s)
        self.assertEqual(L.kind_of("wallpaper.shader"), "choice")
        self.assertTrue(L.check_value("wallpaper.shader", "my-own-shader"))      # still any safe name
        self.assertFalse(L.check_value("wallpaper.shader", "../etc/passwd"))

    def test_bad_values_fall_back(self):
        notes = []
        look = L.clean({"gaze": {"enabled": "yes", "fov": 500, "device": "/etc/passwd"},
                        "wallpaper": {"glow_style": "strobe", "live_scale": 0}}, notes)
        self.assertFalse(look["gaze"]["enabled"])
        self.assertEqual(look["gaze"]["fov"], GZ.DEFAULT_FOV)
        self.assertEqual(look["gaze"]["device"], "auto")
        self.assertEqual(look["wallpaper"]["glow_style"], "still")
        self.assertEqual(look["wallpaper"]["live_scale"], 0.5)
        self.assertEqual(len(notes), 5)

    def test_old_look_without_gaze_loads_quietly(self):
        notes = []
        look = L.clean({"name": "Old", "wallpaper": {"kind": "shader", "shader": "moon-tide"}, "version": 2}, notes)
        self.assertEqual(notes, [])
        self.assertFalse(look["gaze"]["enabled"])

    def test_cli_set_parses_gaze(self):
        self.assertIs(L.parse_value("gaze.enabled", "off"), False)
        self.assertIs(L.parse_value("gaze.enabled", "on"), True)
        self.assertEqual(L.parse_value("wallpaper.glow_style", "breathe"), "breathe")


# ---------------------------------------------------------------- apply: when the camera unit runs

class GazeUnitRules(ShareEnv):
    def test_off_by_default(self):
        self.assertFalse(A.needs_gaze(L.defaults()))
        self.assertFalse(A.needs_gaze(shader_look("gaze-dragon")))        # tracking wallpaper, switch off

    def test_on_only_with_a_tracking_wallpaper(self):
        for s in ("gaze-dragon", "gaze-lion", "glow-field"):
            self.assertTrue(A.needs_gaze(shader_look(s, gaze=True)), s)
        for s in ("moon-tide", "koi-pond", "neon-rain"):
            self.assertFalse(A.needs_gaze(shader_look(s, gaze=True)), s)
        look = shader_look("gaze-dragon", gaze=True)
        look["wallpaper"]["kind"] = "image"
        self.assertFalse(A.needs_gaze(look))

    def test_own_shader_that_reads_u_view_counts(self):
        path = os.path.join(self.tmp, "mine.frag")
        with open(path, "w") as f:
            f.write("// follows u_view\nvoid main() { o = vec4(u_view * u_track, 1.0); }\n")
        look = shader_look("moon-tide", gaze=True, shader_file=path)
        self.assertTrue(A.needs_gaze(look))
        with open(path, "w") as f:
            f.write("// mentions u_view only in a comment\nvoid main() { o = vec4(u_bg, 1.0); }\n")
        self.assertFalse(A.needs_gaze(look))

    def test_never_in_game_or_always_light(self):
        look = shader_look("gaze-dragon", gaze=True)
        self.assertFalse(A.needs_gaze(look, game=True))
        look["performance"]["lite_desktop"] = True
        self.assertFalse(A.needs_gaze(look))

    def test_needs_somewhere_to_show_the_eye(self):
        look = shader_look("gaze-dragon", gaze=True)
        look["bar"]["enabled"] = False
        look["dock"]["enabled"] = False
        self.assertFalse(A.needs_gaze(look))
        look["dock"]["enabled"] = True
        self.assertTrue(A.needs_gaze(look))

    def _apply(self, look, game=False):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"
        runner = mock.Mock()
        runner.run.return_value = 1
        runner.running.return_value = False
        with mock.patch.object(A, "on_battery", return_value=False):
            A.apply(look, game=game, runner=runner)
        return runner

    def test_apply_starts_and_stops_the_unit(self):
        on = shader_look("gaze-dragon", gaze=True)
        self._apply(on).run.assert_any_call(["systemctl", "--user", "start", UNIT])
        self._apply(on, game=True).run.assert_any_call(["systemctl", "--user", "stop", UNIT])
        self._apply(shader_look("gaze-dragon")).run.assert_any_call(["systemctl", "--user", "stop", UNIT])
        self._apply(L.defaults()).run.assert_any_call(["systemctl", "--user", "stop", UNIT])
        # The desk stays up in game mode (paused), as before.
        self._apply(on, game=True).run.assert_any_call(["systemctl", "--user", "start", "moonmirror-desk.service"])

    def test_unit_file_is_shipped_with_the_others(self):
        self.assertTrue(os.path.isfile(os.path.join(HERE, "..", "systemd", UNIT)))


# ---------------------------------------------------------------- render: the camera eye on the bar

class BarEye(ShareEnv):
    def test_eye_first_on_the_right_when_on(self):
        look = shader_look("gaze-dragon", gaze=True)
        look["bar"]["left"] = ["yutu", "gaze", "workspaces"]       # placed elsewhere: moved, not doubled
        bar = waybar(R.render(look))[0]
        self.assertEqual(bar["modules-right"][0], "custom/gaze")
        self.assertNotIn("custom/gaze", bar["modules-left"])
        conf = bar["custom/gaze"]
        self.assertEqual(conf["exec"], "moonmirror gaze --bar")
        self.assertEqual(conf["on-click"], "moonmirror gaze off")
        self.assertEqual(conf["signal"], GZ.BAR_SIGNAL)
        self.assertEqual(conf["interval"], "once")                  # no polling
        self.assertTrue(conf["hide-empty-text"])                   # hidden while the camera is closed
        self.assertNotEqual(GZ.BAR_SIGNAL, 8)                       # 8 is game mode's

    def test_eye_survives_every_bar_style(self):
        look = shader_look("gaze-dragon", gaze=True)
        for style in L.BAR_STYLES:
            look["bar"]["style"] = style
            bar = waybar(R.render(look))[0]
            self.assertEqual(bar["modules-right"][0], "custom/gaze", style)
            self.assertTrue(bar["custom/gaze"]["hide-empty-text"], style)

    def test_no_eye_when_off(self):
        bar = waybar(R.render(shader_look("gaze-dragon")))[0]
        self.assertNotIn("custom/gaze", bar["modules-right"])

    def test_eye_on_the_dock_without_a_bar(self):
        look = shader_look("gaze-dragon", gaze=True)
        look["bar"]["enabled"] = False
        look["dock"]["enabled"] = True
        bars = waybar(R.render(look))
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["modules-right"], ["custom/gaze"])
        self.assertIn("custom/gaze", bars[0])

    def test_eye_css_uses_the_urgent_colour(self):
        look = shader_look("gaze-dragon", gaze=True)
        css = R.render(look).files["waybar/style.css"]
        self.assertIn(("#custom-gaze.on { color: %s;" % look["colors"]["urgent"][:7]).upper(), css.upper())

    def test_bar_status_texts(self):
        st = GZ.bar_status(os.path.join(self.tmp, "none.state"))
        self.assertEqual(st["text"], "")
        GZ.write_state(os.path.join(self.tmp, "s.state"), True, "")
        st = GZ.bar_status(os.path.join(self.tmp, "s.state"))
        self.assertEqual(st["text"], GZ.EYE)
        self.assertEqual(st["class"], "on")


# ---------------------------------------------------------------- desk: shader text and redraw pacing

class DeskShaders(ShareEnv):
    def test_headers_have_the_contract_uniforms(self):
        for h in (D.SHADER_HEADER_GL, D.SHADER_HEADER_GLES):
            self.assertIn("uniform vec3 u_view;", h)
            self.assertIn("uniform float u_track;", h)
            self.assertTrue(h.endswith("#line 1\n"))
        self.assertIn("u_view", D.UNIFORMS)
        self.assertIn("u_track", D.UNIFORMS)
        self.assertEqual(D.NO_VIEW, (0.0, 0.0, 2.2, 0.0))

    def test_glow_style_define(self):
        src = D.shader_source(shader_look("glow-field"))
        for i, style in enumerate(L.GLOW_STYLES):
            text = D.compose_shader(shader_look("glow-field", glow_style=style), src)
            self.assertIn("#define GLOW_STYLE %d\n#line 1\n" % i, text)
            self.assertTrue(text.startswith("#version 330 core\n"))
            self.assertNotIn("QUALITY", text.split("#line 1")[0])      # glow-field is cheap: never scaled
        self.assertFalse(D.costly(src))

    def test_quality_define_only_for_live_frames_of_costly_shaders(self):
        for name in ("gaze-dragon", "gaze-lion"):
            src = D.shader_source(shader_look(name))
            self.assertTrue(D.costly(src), name)
            still = D.compose_shader(shader_look(name), src, es=True)
            live = D.compose_shader(shader_look(name), src, es=True, live=True)
            self.assertTrue(still.startswith("#version 300 es\nprecision highp float;\n"))
            self.assertNotIn("#define QUALITY", still.split("#line 1")[0])
            self.assertIn("#define QUALITY 0\n#line 1\n", live)
            self.assertNotIn("GLOW_STYLE", live.split("#line 1")[0])

    def test_plain_shaders_get_no_defines(self):
        for name in ("moon-tide", "koi-pond", "neon-rain"):
            look = shader_look(name)
            src = D.shader_source(look)
            self.assertFalse(D.costly(src))
            self.assertEqual(D.compose_shader(look, src, live=True), D.SHADER_HEADER_GL + src)

    def test_defines_only_behind_an_ifndef(self):
        # A shader that names QUALITY without an #ifndef switch (or only in a comment) is left alone, so
        # the desk can never cause a "macro redefined" compile error.
        self.assertFalse(D.costly("#define QUALITY 2\nvoid main() {}\n"))
        self.assertFalse(D.costly("// #ifndef QUALITY\nvoid main() {}\n"))
        self.assertTrue(D.costly("  #  ifndef QUALITY\n#define QUALITY 1\n#endif\n"))

    def test_tracking_shaders_fit_the_read_limit(self):
        for name in L.TRACKING_SHADERS:
            self.assertLess(os.path.getsize(os.path.join(SHARE, "shaders", name + ".frag")), 64 * 1024)

    def test_live_size(self):
        self.assertIsNone(D.live_size(2560, 1600, 1.0))
        self.assertEqual(D.live_size(2560, 1600, 0.5), (1280, 800))
        self.assertEqual(D.live_size(1920, 1080, 0.25), (480, 270))
        self.assertEqual(D.live_size(1, 1, 0.25), (1, 1))

    def test_gl_int(self):
        class Arr:
            def __init__(self, v):
                self.flat = v
        self.assertEqual(D.gl_int(7), 7)
        self.assertEqual(D.gl_int(Arr([3])), 3)


class Pacing(unittest.TestCase):
    def test_at_most_track_fps(self):
        p = D.ViewPacer(20)
        self.assertEqual(p.delay(100.0), 0.0)            # first move: draw at once
        p.drawn(100.0)
        self.assertAlmostEqual(p.delay(100.01), 0.04)   # 50 ms apart at 20 fps
        self.assertEqual(p.delay(100.06), 0.0)

    def test_a_burst_is_one_redraw(self):
        # 30 positions a second for one second, the desk side as on_gaze does it: a redraw is either done
        # now or one timer is waiting (later positions only update the view it will draw).
        p = D.ViewPacer(D.TRACK_FPS)
        draws, waiting_until = 0, None
        for i in range(30):
            now = i / 30.0
            if waiting_until is not None and now >= waiting_until:
                p.drawn(waiting_until)
                draws += 1
                waiting_until = None
            if waiting_until is None:
                wait = p.delay(now)
                if wait <= 0:
                    p.drawn(now)
                    draws += 1
                else:
                    waiting_until = now + wait
        self.assertLessEqual(draws, D.TRACK_FPS + 1)
        self.assertGreaterEqual(draws, D.TRACK_FPS // 2)


class DeskSocket(ShareEnv):
    def test_burst_gives_the_newest_position_and_cleans_up(self):
        path = GZ.socket_path()
        listener = GZ.Listener(path)
        try:
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            snd = GZ.Sender(path)
            for i in range(10):
                snd.send(GZ.format_message((i / 10.0, 0.1, 2.0), True))
            snd.send("garbage\n")
            snd.close()
            self.assertEqual(listener.read_latest(), (0.9, 0.1, 2.0, 1.0))
            self.assertIsNone(listener.read_latest())            # drained: nothing waiting
        finally:
            listener.close()
        self.assertFalse(os.path.exists(path))                   # socket file removed on teardown

    def test_stop_message_is_the_still_pose(self):
        self.assertEqual(GZ.parse_message(GZ.STOP_MESSAGE), D.NO_VIEW)


# ---------------------------------------------------------------- command line and settings window

class CommandLine(ShareEnv):
    def test_gaze_bar_prints_hidden_module(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["gaze", "--bar"]), 0)
        self.assertEqual(json.loads(out.getvalue())["text"], "")

    def test_help_mentions_gaze(self):
        self.assertIn("moonmirror gaze", cli.__doc__)

    def test_hologram_mix(self):
        look = L.defaults()
        cli.set_screen_mix(look, "Hologram")
        self.assertTrue(look["screen_fx"]["enabled"])
        self.assertGreater(look["screen_fx"]["holo"], 0)


class SettingsWindow(ShareEnv):
    def test_gaze_keys_on_the_wallpaper_page(self):
        keys = APP.keys_for("wallpaper")
        for key in ("gaze.enabled", "gaze.fov", "wallpaper.glow_style", "wallpaper.live_scale", "wallpaper.shader"):
            self.assertIn(key, keys)
        self.assertIn("screen_fx.holo", APP.keys_for("effects"))
        self.assertIn("never saved or sent", APP.GAZE_PRIVACY)

    def test_camera_problem_is_a_cheap_look_at_sys_and_the_state_file(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        state = os.path.join(tmp, "yutu-gaze.state")
        look = shader_look("gaze-dragon")
        self.assertEqual(APP.camera_problem(look, sys_root=tmp, state_file=state), "missing")   # no /sys node
        node = os.path.join(tmp, "sys", "class", "video4linux", "video0")
        os.makedirs(node)
        with open(os.path.join(node, "index"), "w") as f:
            f.write("0\n")
        self.assertIsNone(APP.camera_problem(look, sys_root=tmp, state_file=state))         # no state file yet
        GZ.write_state(state, False, "missing")          # old news: the camera was plugged in since
        self.assertIsNone(APP.camera_problem(look, sys_root=tmp, state_file=state))
        GZ.write_state(state, False, "busy")
        self.assertEqual(APP.camera_problem(look, sys_root=tmp, state_file=state), "busy")
        look["gaze"]["device"] = "/dev/video7"           # a named camera that is not there
        self.assertEqual(APP.camera_problem(look, sys_root=tmp, state_file=state), "missing")

    def test_no_camera_lines(self):
        look = shader_look("gaze-dragon")
        self.assertEqual(APP.gaze_hint(look, "missing"),
                         "No camera found. The wallpaper stays still and faces forward.")
        self.assertIn("No camera found", APP.gaze_hint(L.defaults(), "missing"))   # said even before switching on
        self.assertIn("No camera found", APP.privacy_hint(L.defaults(), "missing"))
        self.assertIn("never hides the screen", APP.privacy_hint(L.defaults(), "missing"))
        off = shader_look("gaze-dragon")
        off["gaze"]["enabled"] = False
        self.assertIsNone(APP.gaze_hint(off, "busy"))     # a last-run reason only while the switch is on
        on = shader_look("gaze-dragon")
        on["gaze"]["enabled"] = True
        self.assertIn("in use by another program", APP.gaze_hint(on, "busy"))
        self.assertIsNone(APP.gaze_hint(on, None))

    def test_hints(self):
        self.assertIn("Gaze Dragon", APP.gaze_hint(L.defaults()))
        look = shader_look("gaze-dragon")
        self.assertIsNone(APP.gaze_hint(look))
        look["bar"]["enabled"] = False
        self.assertIn("bar", APP.gaze_hint(look))
        look["performance"]["lite_desktop"] = True
        self.assertIn("Always light", APP.gaze_hint(look))


class CameraSwitchIsTheOwners(ShareEnv):
    """Review fixes: a look (preset, import, a settings window's older copy) never turns the camera on."""

    def test_applying_a_look_keeps_the_switch(self):
        preset = shader_look("gaze-dragon", gaze=True)          # e.g. an imported look saved with it on
        self.assertFalse(L.keep_camera_switch(preset, L.defaults())["gaze"]["enabled"])
        on = shader_look("glow-field", gaze=True)
        self.assertTrue(L.keep_camera_switch(shader_look("gaze-dragon"), on)["gaze"]["enabled"])

    def test_cli_use_never_switches_the_camera_on(self):
        mine = os.path.join(L.data_home(), "yutu", "looks", "camlook", "look.json")
        os.makedirs(os.path.dirname(mine))
        look = shader_look("gaze-dragon", gaze=True)
        look["name"] = "Camlook"
        L.save(look, mine)
        with mock.patch.object(cli, "_apply_now") as applied, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["use", "Camlook"]), 0)
        self.assertFalse(L.load()["gaze"]["enabled"])
        self.assertFalse(applied.call_args[0][0]["gaze"]["enabled"])

    def test_settings_window_does_not_undo_the_bar_off_click(self):
        window = shader_look(gaze=True)        # window opened with the camera on, then the bar's eye clicked
        disk = shader_look(gaze=False)
        self.assertFalse(APP.camera_switch_for_save(window, disk, True))
        self.assertFalse(window["gaze"]["enabled"])
        window = shader_look(gaze=True)        # switched on in the window itself: kept
        self.assertTrue(APP.camera_switch_for_save(window, disk, False))
        self.assertTrue(window["gaze"]["enabled"])
        window = shader_look(gaze=False)       # switched off in the window: kept off
        self.assertFalse(APP.camera_switch_for_save(window, shader_look(gaze=True), True))


# ---------------------------------------------------------------- the two new looks

class NewLooks(ShareEnv):
    def test_presets_load_clean_with_camera_off(self):
        names = L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE})
        for fn, (name, shader) in NEW_PRESETS.items():
            notes = []
            path = os.path.join(SHARE, "presets", fn)
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            for group, values in raw.items():
                if isinstance(values, dict):
                    for key in values:
                        self.assertIn("%s.%s" % (group, key), L.SCHEMA, fn)
            look = L.load(path, notes)
            self.assertEqual(notes, [], fn)
            self.assertEqual(look["name"], name)
            self.assertIn(name, names)
            self.assertEqual(look["wallpaper"]["kind"], "shader")
            self.assertEqual(look["wallpaper"]["shader"], shader)
            self.assertFalse(look["wallpaper"]["animate"], fn)     # still by default
            self.assertFalse(look["gaze"]["enabled"], fn)          # camera off until switched on
            self.assertFalse(A.needs_gaze(look), fn)
            look["gaze"]["enabled"] = True
            self.assertTrue(A.needs_gaze(look), fn)                # one switch away from tracking
            for game in (False, True):
                R.render(look, game=game)
            self.assertTrue(R.effective(look, game=True)["wallpaper"].get("paused"), fn)

    def test_liuguang_is_the_readable_hologram(self):
        look = L.load(os.path.join(SHARE, "presets", "liuguang.json"))
        fx = look["screen_fx"]
        self.assertTrue(fx["enabled"])
        self.assertGreater(fx["holo"], 0.0)
        self.assertLessEqual(fx["holo"], 0.6)        # measured text contrast 11:1 or better at 0.6
        self.assertFalse(fx["motion"])               # still: costs nothing while the screen is still
        self.assertEqual(look["wallpaper"]["glow_style"], "still")
        r = R.render(look)
        self.assertTrue(any(k.startswith("hypr/yutu-screen-") for k in r.files))
        self.assertFalse(any(k.startswith("hypr/yutu-screen-") for k in R.render(look, game=True).files))


class Packages(unittest.TestCase):
    def test_detector_package_listed(self):
        path = os.path.join(HERE, "..", "..", "full-moon", "packages.txt")
        with open(path, encoding="utf-8") as f:
            pkgs = [line.strip() for line in f if line.strip() and not line.startswith("#")]
        self.assertIn("gst-plugin-opencv", pkgs)
        for need in ("gst-plugins-good", "gst-python", "python-gobject", "python-opengl"):
            self.assertIn(need, pkgs)


if __name__ == "__main__":
    unittest.main()
