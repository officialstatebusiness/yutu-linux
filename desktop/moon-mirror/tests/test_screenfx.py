"""Screen FX tests (pure Python; no GPU here). Run: python3 -m unittest discover -s tests"""

import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
FX_DIR = os.path.join(HERE, "..", "share", "screen-fx")

from moonmirror import look as L  # noqa: E402
from moonmirror import screenfx as F  # noqa: E402

COLORS = {"background": "#0E1420", "accent": "#E0367A", "accent2": "#2EC4B6", "accent3": "#F4A259"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def every_effect(**extra):
    fx = {"enabled": True}
    fx.update({n: 0.5 for n in F.EFFECTS})
    fx.update(extra)
    return fx


class Settings(unittest.TestCase):
    def test_defaults_are_all_off(self):
        d = F.defaults()
        self.assertFalse(d["enabled"])
        self.assertFalse(d["motion"])
        self.assertEqual(F.active(d), [])
        self.assertIsNone(F.build_shader(d, COLORS, FX_DIR))
        self.assertEqual(F.hypr_options(d, "/x.frag"), {})
        self.assertEqual(F.damage_tracking(d), 2)

    def test_bad_values_fall_back(self):
        notes = []
        fx = F.normalize({"enabled": "yes", "scanlines": 7, "edge_glow_style": "disco",
                          "scanline_gap": 2.5, "grain": True, "warm_night": 1, "unknown": 1}, notes)
        self.assertFalse(fx["enabled"])
        self.assertEqual(fx["scanlines"], 0.0)
        self.assertEqual(fx["edge_glow_style"], "still")
        self.assertEqual(fx["scanline_gap"], 3)
        self.assertEqual(fx["grain"], 0.0)
        self.assertEqual(fx["warm_night"], 1.0)
        self.assertNotIn("unknown", fx)
        self.assertEqual(len(notes), 5)
        self.assertEqual(F.normalize(None), F.defaults())

    def test_master_switch(self):
        fx = every_effect(enabled=False)
        self.assertEqual(F.active(fx), [])

    def test_game_battery_and_lite(self):
        fx = every_effect(motion=True, edge_glow_style="chase")
        self.assertTrue(F.uses_time(fx))
        self.assertFalse(F.effective(fx, on_battery=True)["motion"])
        self.assertTrue(F.effective(fx, on_battery=True)["enabled"])
        g = F.effective(fx, game=True, drops=["screen_fx_motion"])
        self.assertTrue(g["enabled"])
        self.assertFalse(g["motion"])
        self.assertFalse(F.effective(fx, game=True, drops=["screen_fx"])["enabled"])
        self.assertTrue(F.effective(fx, game=False, drops=["screen_fx"])["enabled"])
        self.assertFalse(F.effective(fx, lite=True)["enabled"])

    def test_time_only_when_something_moves(self):
        self.assertFalse(F.uses_time({"enabled": True, "edge_glow": 0.5, "motion": True}))   # still style
        self.assertTrue(F.uses_time({"enabled": True, "edge_glow": 0.5, "motion": True,
                                     "edge_glow_style": "breathe"}))
        self.assertTrue(F.uses_time({"enabled": True, "grain": 0.2, "motion": True}))
        self.assertFalse(F.uses_time({"enabled": True, "grain": 0.2}))
        self.assertFalse(F.uses_time({"enabled": True, "scanlines": 0.5, "motion": True}))

    def test_damage_tracking(self):
        self.assertEqual(F.damage_tracking({"enabled": True, "warm_night": 0.5}), 2)
        self.assertEqual(F.damage_tracking({"enabled": True, "crt_curve": 0.5}), 1)
        self.assertEqual(F.damage_tracking({"enabled": True, "chromatic": 0.5}), 1)
        self.assertEqual(F.damage_tracking({"enabled": True, "grain": 0.5, "motion": True}), 0)
        self.assertEqual(F.hypr_options({"enabled": True, "warm_night": 0.5}, "/a.frag"),
                         {"decoration": {"screen_shader": "/a.frag"}})
        self.assertEqual(F.hypr_options({"enabled": True, "crt_curve": 0.5}, "/a.frag")["debug"],
                         {"damage_tracking": 1})
        self.assertEqual(F.hypr_options({"enabled": True, "crt_curve": 0.5}, None), {})

    def test_mixes_are_valid(self):
        for name, mix in F.MIXES.items():
            notes = []
            F.normalize(mix, notes)
            self.assertEqual(notes, [], name)
            self.assertTrue(F.active(mix), name)
            self.assertFalse(F.uses_time(mix), name)     # ready-made mixes never force full redraws

    def test_droppable_names(self):
        self.assertEqual(F.DROPPABLE, ("screen_fx", "screen_fx_motion"))


class Shader(unittest.TestCase):
    def test_each_effect_builds(self):
        for name in F.EFFECTS:
            src = F.build_shader({"enabled": True, name: 0.7}, COLORS, FX_DIR)
            self.assertIsNotNone(src, name)
            self.assertTrue(src.startswith("#version 300 es\n"), name)
            self.assertIn("precision highp float;", src)
            self.assertIn("precision highp int;", src)   # the uint hash needs 32 bits
            self.assertIn("in vec2 v_texcoord;", src)
            self.assertIn("uniform sampler2D tex;", src)
            self.assertIn("fragColor = vec4(", src)
            self.assertEqual(src.count("{"), src.count("}"), name)
            self.assertEqual(src.count("("), src.count(")"), name)
            self.assertNotIn("uniform float time", src, name)
            self.assertIn("float T = 0.0;", src)
            # only the snippets that are used are included
            for other, meta in F.EFFECTS.items():
                if other != name:
                    first_line = read(os.path.join(FX_DIR, meta["file"])).split("\n")[0] + "\n"
                    if first_line.strip() and meta["file"] != F.EFFECTS[name]["file"]:
                        self.assertNotIn(first_line, src, (name, other))

    def test_all_effects_with_motion(self):
        src = F.build_shader(every_effect(motion=True, edge_glow_style="spin"), COLORS, FX_DIR)
        self.assertIn("uniform float time;", src)
        self.assertIn("float T = time;", src)
        self.assertEqual(src.count("void main()"), 1)
        # every snippet function is called once from main
        for fn in ("yfx_curve_uv", "yfx_chromatic(tex", "yfx_warm_night(c", "yfx_rice_paper(c",
                   "yfx_scanlines(c", "yfx_grain(c", "yfx_ink_vignette(c", "yfx_soft_vignette(c",
                   "yfx_edge_glow(c", "yfx_holo(c"):
            self.assertEqual(src.split("void main()")[1].count(fn), 1, fn)

    def test_colours_come_from_the_look(self):
        src = F.build_shader({"enabled": True, "edge_glow": 0.5}, {"accent": "#FF0000"}, FX_DIR)
        self.assertIn("const vec3 YFX_A1 = vec3(1.0000, 0.0000, 0.0000);", src)
        # bad or hostile colour text never reaches the shader
        src = F.build_shader({"enabled": True, "edge_glow": 0.5},
                             {"accent": "#FFF); } void main(){", "accent2": 7}, FX_DIR)
        self.assertNotIn("void main(){", src)
        self.assertIn("const vec3 YFX_A1 = vec3(0.2275, 0.5412, 0.7804);", src)   # #3A8AC7 default

    def test_numbers_are_plain_constants(self):
        src = F.build_shader({"enabled": True, "scanlines": 0.25, "scanline_gap": 4}, COLORS, FX_DIR)
        self.assertIn("yfx_scanlines(c, px, 0.2500, 4.0000, YFX_A1);", src)
        src = F.build_shader({"enabled": True, "edge_glow": 1, "edge_glow_style": "chase",
                              "edge_glow_width": 20}, COLORS, FX_DIR)
        self.assertIn("1.0000, 20.0000, 3, T,", src)

    def test_missing_snippet_means_no_shader(self):
        tmp = tempfile.mkdtemp()
        try:
            shutil.copy(os.path.join(FX_DIR, "common.frag"), tmp)
            self.assertIsNone(F.build_shader({"enabled": True, "grain": 0.5}, COLORS, tmp))
            self.assertIsNone(F.build_shader({"enabled": True, "grain": 0.5}, COLORS, "/nonexistent"))
        finally:
            shutil.rmtree(tmp)

    def test_default_folder_follows_share_env(self):
        old = os.environ.get("MOONMIRROR_SHARE")
        os.environ["MOONMIRROR_SHARE"] = os.path.join(HERE, "..", "share")
        try:
            self.assertIsNotNone(F.build_shader({"enabled": True, "warm_night": 0.4}, COLORS))
        finally:
            if old is None:
                del os.environ["MOONMIRROR_SHARE"]
            else:
                os.environ["MOONMIRROR_SHARE"] = old

    def test_filename_changes_with_content(self):
        a = F.build_shader({"enabled": True, "warm_night": 0.4}, COLORS, FX_DIR)
        b = F.build_shader({"enabled": True, "warm_night": 0.5}, COLORS, FX_DIR)
        self.assertRegex(F.shader_filename(a), r"^yutu-screen-[0-9a-f]{10}\.frag$")
        self.assertEqual(F.shader_filename(a), F.shader_filename(a))
        self.assertNotEqual(F.shader_filename(a), F.shader_filename(b))


class Hologram(unittest.TestCase):
    """The whole-screen hologram foil (holo.frag) and its viewer position."""

    def test_off_by_default_and_registered(self):
        self.assertEqual(F.defaults()["holo"], 0.0)
        self.assertIn("screen_fx.holo", F.SCHEMA)
        self.assertIn("holo", F.COLOR_ORDER)
        self.assertFalse(F.EFFECTS["holo"]["warps"])        # reads only its own pixel: damage tracking stays 2
        self.assertTrue(F.EFFECTS["holo"]["moves"])
        self.assertIn("ALU", F.EFFECTS["holo"]["cost"])
        self.assertNotIn("screen_shader", str(F.hypr_options({"enabled": True, "holo": 0.0}, "/a.frag")))

    def test_still_unless_motion(self):
        fx = {"enabled": True, "holo": 0.6}
        self.assertFalse(F.uses_time(fx))
        self.assertEqual(F.damage_tracking(fx), 2)
        self.assertEqual(F.hypr_options(fx, "/a.frag"), {"decoration": {"screen_shader": "/a.frag"}})
        src = F.build_shader(fx, COLORS, FX_DIR)
        self.assertIn("float T = 0.0;", src)
        self.assertNotIn("uniform float time", src)
        fx["motion"] = True
        self.assertTrue(F.uses_time(fx))
        self.assertEqual(F.damage_tracking(fx), 0)
        self.assertFalse(F.effective(fx, on_battery=True)["motion"])
        self.assertFalse(F.effective(fx, game=True, drops=["screen_fx_motion"])["motion"])

    def test_call_and_order(self):
        src = F.build_shader({"enabled": True, "holo": 0.45, "rice_paper": 0.3, "scanlines": 0.2}, COLORS, FX_DIR)
        main = src.split("void main()")[1]
        self.assertIn("c = yfx_holo(c, uv, size, 0.4500, T, YFX_VIEW);", main)
        self.assertLess(main.index("yfx_rice_paper(c"), main.index("yfx_holo(c"))
        self.assertLess(main.index("yfx_holo(c"), main.index("yfx_scanlines(c"))
        self.assertIn("vec3 yfx_film(float opd)", src)
        # the view constant and the foil code appear only when the foil is on
        other = F.build_shader({"enabled": True, "warm_night": 0.5}, COLORS, FX_DIR)
        self.assertNotIn("YFX_VIEW", other)
        self.assertNotIn("yfx_holo", other)

    def test_view_is_a_clean_constant(self):
        src = F.build_shader({"enabled": True, "holo": 0.5}, COLORS, FX_DIR)
        self.assertIn("const vec3 YFX_VIEW = vec3(0.0000, 0.0000, 2.2000);", src)    # still, straight on
        src = F.build_shader({"enabled": True, "holo": 0.5}, COLORS, FX_DIR, view=(0.33, -0.27, 1.9))
        self.assertIn("const vec3 YFX_VIEW = vec3(0.3000, -0.3000, 2.0000);", src)   # rounded to VIEW_STEP
        for bad in (None, "1 2 3", (1, 2), ("x", 0, 2), (float("nan"), 0, 2), (0, float("inf"), 2),
                    ["0); } void main() {", 0, 2]):
            self.assertEqual(F.holo_view(bad), F.DEFAULT_VIEW, bad)
        self.assertEqual(F.holo_view((99, -99, 99)), (1.5, -1.5, 6.0))
        self.assertEqual(F.holo_view((0, 0, -5)), (0.0, 0.0, 0.5))
        self.assertEqual(F.holo_view((-0.01, -0.01, 2.2)), (0.0, 0.0, 2.0))    # no "-0.0000" in the source
        # a different (rounded) position gives a different file name, the same one gives the same name
        a = F.build_shader({"enabled": True, "holo": 0.5}, COLORS, FX_DIR, view=(0.31, 0, 2.2))
        b = F.build_shader({"enabled": True, "holo": 0.5}, COLORS, FX_DIR, view=(0.29, 0, 2.2))
        c = F.build_shader({"enabled": True, "holo": 0.5}, COLORS, FX_DIR, view=(0.52, 0, 2.2))
        self.assertEqual(F.shader_filename(a), F.shader_filename(b))
        self.assertNotEqual(F.shader_filename(a), F.shader_filename(c))

    def test_view_ignored_without_the_foil(self):
        a = F.build_shader({"enabled": True, "grain": 0.5}, COLORS, FX_DIR)
        b = F.build_shader({"enabled": True, "grain": 0.5}, COLORS, FX_DIR, view=(1.0, 0.5, 1.0))
        self.assertEqual(a, b)

    def test_hologram_mix_is_still(self):
        mix = F.MIXES["Hologram"]
        self.assertGreater(mix["holo"], 0)
        self.assertGreater(mix["edge_glow"], 0)
        self.assertEqual(mix["edge_glow_style"], "still")
        self.assertFalse(F.uses_time(mix))
        self.assertEqual(F.damage_tracking(mix), 2)

    def test_snippet_reads_no_other_pixels(self):
        text = read(os.path.join(FX_DIR, "holo.frag"))
        self.assertNotIn("texture(", text)        # no warping: safe with partial (damage-tracked) repaints
        self.assertIn("vec3 yfx_holo(vec3 c, vec2 uv, vec2 size, float s, float t, vec3 view)", text)


class Snippets(unittest.TestCase):
    def test_snippets_are_plain_functions(self):
        files = sorted(f for f in os.listdir(FX_DIR) if f.endswith(".frag"))
        self.assertEqual(set(files), {"common.frag"} | {m["file"] for m in F.EFFECTS.values()})
        for name in files:
            text = read(os.path.join(FX_DIR, name))
            text.encode("ascii")                                    # plain ASCII for every GL driver
            self.assertNotIn("#version", text, name)
            self.assertNotRegex(text, r"\buniform\b", name)        # the composer owns all uniforms
            self.assertNotRegex(text, r"\btime\b", name)           # time only ever arrives as an argument
            self.assertNotRegex(text, r"\bfor\s*\(|\bwhile\s*\(", name)   # no loops
            self.assertEqual(text.count("{"), text.count("}"), name)
            for fn in re.findall(r"^\w+\s+(\w+)\s*\(", text, re.M):
                self.assertTrue(fn.startswith("yfx_"), (name, fn))


class LookSchema(unittest.TestCase):
    def test_paste_into_look_py(self):
        src = "{\n" + F.look_schema_source() + "}"
        entries = eval(src, vars(L))   # look.py's own _num/_one_of/_bool helpers
        self.assertEqual(set(entries), set(F.SCHEMA))
        for key, (default, check, label) in entries.items():
            self.assertTrue(check(default), key)
            self.assertEqual(default, F.SCHEMA[key][0])
        self.assertFalse(entries["screen_fx.scanlines"][1](2.0))
        self.assertFalse(entries["screen_fx.edge_glow_style"][1]("disco"))
        self.assertFalse(entries["screen_fx.scanline_gap"][1](2.5))


if __name__ == "__main__":
    unittest.main()
