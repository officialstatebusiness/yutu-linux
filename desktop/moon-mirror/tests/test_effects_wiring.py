"""How the effects modules (screenfx, pointerfx, barstyles, new looks) are wired into look, render, apply, the
command line and the settings window. Pure functions only; nothing touches the real home folder."""

import os
import shutil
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
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import screenfx as SFX  # noqa: E402

LUA = "hypr/yutu-look.lua"


def fx_look(**fx):
    look = L.defaults()
    look["screen_fx"].update(enabled=True, **fx)
    return L.clean(look)


def shader_files(rendered):
    return [k for k in rendered.files if k.startswith("hypr/yutu-screen-")]


class ShareEnv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patch = mock.patch.dict(os.environ, {"MOONMIRROR_SHARE": SHARE, "HOME": self.tmp})
        self.patch.start()
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)


class LookKeys(unittest.TestCase):
    def test_new_keys_off_by_default(self):
        d = L.defaults()
        self.assertFalse(d["screen_fx"]["enabled"])
        self.assertFalse(d["screen_fx"]["motion"])
        self.assertEqual(d["pointer"]["trail"], "off")
        self.assertEqual(d["pointer"]["click"], "off")
        self.assertEqual(d["animations"]["open_style"], "auto")
        self.assertEqual(d["bar"]["style"], "floating")

    def test_every_screenfx_key_is_in_look(self):
        for key in SFX.SCHEMA:
            self.assertIn(key, L.SCHEMA)
            self.assertEqual(L.SCHEMA[key][0], SFX.SCHEMA[key][0])

    def test_new_drops_are_game_mode_defaults(self):
        for d in ("screen_fx", "screen_fx_motion", "pointer_fx", "bar_motion"):
            self.assertIn(d, L.DROPPABLE)
            self.assertIn(d, L.defaults()["performance"]["drop"])

    def test_old_saved_look_gets_new_drops_once(self):
        old = {"version": 1, "performance": {"drop": ["blur"]}}
        self.assertEqual(L.clean(old)["performance"]["drop"],
                         ["blur", "screen_fx", "screen_fx_motion", "pointer_fx", "bar_motion"])
        # A version-2 look keeps the owner's own choice (e.g. screen effects kept on in games).
        mine = {"version": 2, "performance": {"drop": ["blur"]}}
        self.assertEqual(L.clean(mine)["performance"]["drop"], ["blur"])

    def test_bad_values_fall_back(self):
        notes = []
        look = L.clean({"version": 2, "screen_fx": {"grain": 7, "edge_glow_style": "rm -rf"},
                        "pointer": {"trail": "$(boom)", "fps": 500}, "bar": {"style": "nope", "glow": -1},
                        "animations": {"open_style": "spin"}}, notes)
        self.assertEqual(look["screen_fx"]["grain"], 0.0)
        self.assertEqual(look["screen_fx"]["edge_glow_style"], "still")
        self.assertEqual(look["pointer"]["trail"], "off")
        self.assertEqual(look["pointer"]["fps"], 60)
        self.assertEqual(look["bar"]["style"], "floating")
        self.assertEqual(look["animations"]["open_style"], "auto")
        self.assertEqual(len(notes), 7)

    def test_new_shaders_listed_and_present(self):
        for s in ("shanshui-mist", "plum-fall", "koi-pond", "neon-rain"):
            self.assertIn(s, L.SHADERS)
            self.assertTrue(os.path.isfile(os.path.join(SHARE, "shaders", s + ".frag")))

    def test_every_new_key_has_a_control(self):
        for key in L.SCHEMA:
            if key.split(".")[0] in ("screen_fx", "pointer") or key in ("bar.glow", "bar.motion",
                                                                         "animations.open_style"):
                self.assertIn(L.kind_of(key), ("choice", "number", "switch"), key)


class RenderScreenFx(ShareEnv):
    def test_off_means_no_shader_at_all(self):
        r = R.render(L.defaults())
        self.assertEqual(shader_files(r), [])
        self.assertNotIn("screen_shader", r.files[LUA])
        self.assertNotIn("damage_tracking", r.files[LUA])

    def test_enabled_but_all_zero_is_off(self):
        r = R.render(fx_look())
        self.assertEqual(shader_files(r), [])

    def test_still_effect(self):
        r = R.render(fx_look(warm_night=0.5))
        names = shader_files(r)
        self.assertEqual(len(names), 1)
        path = os.path.join(self.tmp, ".config", names[0])
        self.assertIn('screen_shader = "%s"' % path, r.files[LUA])
        self.assertNotIn("damage_tracking", r.files[LUA])          # Hyprland's default (2)
        self.assertNotIn("uniform float time", r.files[names[0]])

    def test_warp_asks_for_monitor_damage(self):
        r = R.render(fx_look(crt_curve=0.4))
        self.assertIn("debug = { damage_tracking = 1 }", r.files[LUA])

    def test_motion_only_when_asked_and_not_on_battery(self):
        look = fx_look(edge_glow=0.5, edge_glow_style="spin")
        self.assertNotIn("damage_tracking = 0", R.render(look).files[LUA])
        look["screen_fx"]["motion"] = True
        r = R.render(look)
        self.assertIn("debug = { damage_tracking = 0 }", r.files[LUA])
        self.assertIn("uniform float time", r.files[shader_files(r)[0]])
        r = R.render(look, on_battery=True)
        self.assertNotIn("damage_tracking = 0", r.files[LUA])
        self.assertEqual(len(shader_files(r)), 1)                   # still drawn, just not moving

    def test_game_mode_drops_shader_and_lite_too(self):
        look = fx_look(scanlines=0.5, crt_curve=0.3)
        look["screen_fx"]["motion"] = True
        g = R.render(look, game=True)
        self.assertEqual(shader_files(g), [])
        self.assertNotIn("screen_shader", g.files[LUA])
        self.assertNotIn("damage_tracking", g.files[LUA])
        look["performance"]["lite_desktop"] = True
        self.assertEqual(shader_files(R.render(look)), [])

    def test_game_can_keep_still_effects_if_owner_unticks(self):
        look = fx_look(warm_night=0.5, grain=0.3)
        look["screen_fx"]["motion"] = True
        look["performance"]["drop"] = ["screen_fx_motion"]
        g = R.render(look, game=True)
        self.assertEqual(len(shader_files(g)), 1)
        self.assertNotIn("damage_tracking = 0", g.files[LUA])

    def test_neon_karst_uses_still_effects(self):
        look = L.load_preset("Neon Karst")
        self.assertEqual(look["bar"]["style"], "neon")
        r = R.render(look)
        self.assertEqual(len(shader_files(r)), 1)
        self.assertNotIn("damage_tracking = 0", r.files[LUA])
        self.assertEqual(shader_files(R.render(look, game=True)), [])


class RenderOther(ShareEnv):
    def test_open_style(self):
        look = L.defaults()
        look["animations"]["open_style"] = "fold"
        lua = R.render(look).files[LUA]
        self.assertIn('leaf = "windowsIn"', lua)
        self.assertIn('style = "gnomed"', lua)
        look["animations"]["open_style"] = "rise"
        self.assertIn('style = "slide bottom"', R.render(look).files[LUA])
        look["animations"]["style"] = "off"
        self.assertNotIn("windowsIn", R.render(look).files[LUA])

    def test_pointer_lua_and_game_drop(self):
        look = L.defaults()
        look["pointer"]["click"] = "ripple"
        self.assertIn("non_consuming = true", R.render(look).files[LUA])
        self.assertNotIn("non_consuming", R.render(look, game=True).files[LUA])
        self.assertNotIn("non_consuming", R.render(L.defaults()).files[LUA])

    def test_every_bar_style_renders(self):
        for style in L.BAR_STYLES:
            for pos in ("top", "left"):
                look = L.defaults()
                look["bar"]["style"] = style
                look["bar"]["position"] = pos
                r = R.render(look)
                css = r.files["waybar/style.css"]
                self.assertEqual(css.count("{"), css.count("}"), style)
                self.assertIn("window#waybar.yutu-bar", css)
                self.assertNotIn("window#yutu-bar", css)

    def test_glass_blur_rule_only_with_blur(self):
        look = L.defaults()
        look["bar"]["style"] = "glass"
        self.assertNotIn('namespace = "^yutu-bar$"', R.render(look).files[LUA])     # blur is off by default
        look["windows"]["blur"] = True
        self.assertIn('namespace = "^yutu-bar$"', R.render(look).files[LUA])
        self.assertNotIn("yutu-bar-glass", R.render(look, game=True).files[LUA])

    def test_bar_motion_dropped_in_games(self):
        look = L.defaults()
        look["bar"]["style"] = "neon"
        look["bar"]["motion"] = "flash"
        self.assertIn("@keyframes", R.render(look).files["waybar/style.css"])
        self.assertNotIn("@keyframes", R.render(look, game=True).files["waybar/style.css"])

    def test_terminal_style_changes_labels(self):
        look = L.defaults()
        look["bar"]["style"] = "terminal"
        self.assertIn("yutu:~$", R.render(look).files["waybar/config.jsonc"])

    def test_all_presets_render(self):
        for name in L.list_presets():
            look = L.load_preset(name)
            for game in (False, True):
                R.render(look, game=game)


class ApplyWiring(ShareEnv):
    def test_stale_shaders_removed_and_pointer_unit(self):
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "x"
        runner = mock.Mock()
        runner.run.return_value = 1
        runner.running.return_value = False
        hypr = os.path.join(self.tmp, ".config", "hypr")
        with mock.patch.object(A, "on_battery", return_value=False):
            A.apply(fx_look(warm_night=0.3), runner=runner)
            first = [n for n in os.listdir(hypr) if n.startswith("yutu-screen-")]
            self.assertEqual(len(first), 1)
            look = fx_look(warm_night=0.6)
            look["pointer"]["trail"] = "ink"
            A.apply(look, runner=runner)
            second = [n for n in os.listdir(hypr) if n.startswith("yutu-screen-")]
            self.assertEqual(len(second), 1)
            self.assertNotEqual(first, second)
            runner.run.assert_any_call(["systemctl", "--user", "start", "moonmirror-pointer.service"])
            A.apply(L.defaults(), runner=runner)
            self.assertEqual([n for n in os.listdir(hypr) if n.startswith("yutu-screen-")], [])
            runner.run.assert_any_call(["systemctl", "--user", "stop", "moonmirror-pointer.service"])

    def test_stale_cleanup_touches_only_its_pattern(self):
        hypr = os.path.join(self.tmp, ".config", "hypr")
        os.makedirs(hypr)
        for n in ("yutu-screen-old.frag", "my-shader.frag", "yutu-look.lua"):
            open(os.path.join(hypr, n), "w").close()
        self.assertEqual(A.remove_stale_screen_shaders({}), ["hypr/yutu-screen-old.frag"])
        self.assertEqual(sorted(os.listdir(hypr)), ["my-shader.frag", "yutu-look.lua"])


class CliAndApp(unittest.TestCase):
    def test_screen_mix(self):
        look = L.defaults()
        look["screen_fx"]["grain"] = 0.9
        cli.set_screen_mix(look, "tea light")
        look = L.clean(look)
        self.assertTrue(look["screen_fx"]["enabled"])
        self.assertEqual(look["screen_fx"]["warm_night"], 0.6)
        self.assertEqual(look["screen_fx"]["grain"], 0.0)
        cli.set_screen_mix(look, "off")
        self.assertFalse(look["screen_fx"]["enabled"])
        with self.assertRaises(KeyError):
            cli.set_screen_mix(look, "no such mix")
        for name in SFX.MIXES:
            notes = []
            L.clean(cli.set_screen_mix(L.defaults(), name), notes)
            self.assertEqual(notes, [], name)

    def test_effects_section(self):
        keys = APP.keys_for("effects")
        self.assertEqual(keys[0], "animations.open_style")
        self.assertIn("screen_fx.motion", keys)
        self.assertIn("pointer.trail", keys)
        self.assertNotIn("animations.open_style", APP.keys_for("animations"))
        self.assertIn("animations.speed", APP.keys_for("animations"))
        self.assertIn("bar.glow", APP.keys_for("bar"))
        self.assertIn("effects", [s[0] for s in APP.SECTIONS])


if __name__ == "__main__":
    unittest.main()


class LabelContrastTest(unittest.TestCase):
    def test_label_reads_on_dark_surface_with_dark_text(self):
        from moonmirror import render as R
        self.assertEqual(R.readable_on("#3A2A2C", "#231A1B", "#F1E9E1"), "#F1E9E1")
        self.assertEqual(R.readable_on("#2A0E4A", "#F7F2FF", "#07040F"), "#F7F2FF")

