"""Tests for the Chinese looks: the six new presets, four new shader wallpapers and two still SVG wallpapers.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests
Pure file checks only (the Mac has no GTK or GL); the shaders were also compiled and drawn as GLSL ES 3.00
in a WebGL2 page on the Mac by hand, see docs-new-looks.md."""

import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
SHARE = os.path.join(HERE, "..", "share")

from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402

NEW_PRESETS = {
    "yuehua.json": "Yuehua 月华",     # the default: white with a soft light-blue glow (31 Dec 2026)
    "shanshui.json": "Shanshui 山水",
    "meihua.json": "Meihua 梅花",
    "jinli.json": "Jinli 锦鲤",
    "yeyu.json": "Yeyu 夜雨",
    "qiqi.json": "Qiqi 漆器",
    "qingci.json": "Qingci 青瓷",
    "chihe.json": "Chihe 赤核",      # the red-core look (28 Dec 2026)
}
NEW_SHADERS = ("shanshui-mist", "plum-fall", "koi-pond", "neon-rain", "red-core")
NEW_SVGS = ("moonglow.svg", "lacquer-lattice.svg", "celadon-crackle.svg")
UNIFORMS = {"u_time", "u_res", "u_bg", "u_c1", "u_c2", "u_c3"}
# Words GLSL reserves (GLSL 3.30 / GLSL ES 3.00 keywords and reserved-for-future words) that are easy to
# pick by accident as a variable name. Using one is a compile error on some drivers.
RESERVED = ("half", "patch", "sample", "input", "output", "filter", "common", "partition", "active",
            "fixed", "superp", "namespace", "using", "external", "interface", "noinline", "public",
            "static", "extern", "union", "enum", "typedef", "template", "this", "packed", "goto",
            "inline", "volatile", "class", "long", "short", "double", "unsigned", "cast", "sizeof",
            "precise", "buffer", "shared", "coherent", "restrict", "resource", "subroutine")


def shader_text(name):
    with open(os.path.join(SHARE, "shaders", name + ".frag"), encoding="utf-8") as f:
        return f.read()


def strip_comments(src):
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


class NewPresetTests(unittest.TestCase):
    def test_every_new_preset_is_valid_today(self):
        for fn, name in NEW_PRESETS.items():
            path = os.path.join(SHARE, "presets", fn)
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            notes = []
            look = L.clean(raw, notes)
            self.assertEqual(notes, [], fn)                 # nothing dropped or replaced
            self.assertEqual(look["name"], name, fn)
            self.assertTrue(L.NAME_OK.match(name), fn)
            self.assertTrue(re.search(r"[一-鿿]", name), fn)   # has its Chinese characters
            # every key in the file is a known setting (clean() would drop unknown ones silently)
            for group, values in raw.items():
                if isinstance(values, dict):
                    for key in values:
                        self.assertIn("%s.%s" % (group, key), L.SCHEMA, fn)

    def test_presets_render_normal_and_in_game_mode(self):
        for fn in NEW_PRESETS:
            look = L.load(os.path.join(SHARE, "presets", fn))
            self.assertIn("hypr/yutu-look.lua", R.render(look).files)
            eff = R.effective(look, game=True)
            if look["wallpaper"]["kind"] == "shader":
                self.assertTrue(eff["wallpaper"].get("paused"), fn)   # moving wallpaper stops in games
            self.assertFalse(eff["windows"]["blur"], fn)
            self.assertFalse(eff["windows"]["border_spin"], fn)
            R.render(look, game=True)

    def test_shader_presets_point_at_shipped_shaders(self):
        for fn in NEW_PRESETS:
            look = L.load(os.path.join(SHARE, "presets", fn))
            if look["wallpaper"]["kind"] == "shader":
                self.assertIn(look["wallpaper"]["shader"], NEW_SHADERS, fn)
                self.assertTrue(os.path.isfile(os.path.join(SHARE, "shaders", look["wallpaper"]["shader"] + ".frag")))
                self.assertLessEqual(look["wallpaper"]["fps"], 30, fn)   # moving looks stay at a low cap

    def test_names_do_not_clash_with_other_looks(self):
        presets = L.list_presets({"HOME": "/nonexistent", "MOONMIRROR_SHARE": SHARE})
        for name in NEW_PRESETS.values():
            self.assertIn(name, presets)
        slugs = [L.slug(n) for n in presets]
        self.assertEqual(len(slugs), len(set(slugs)))


class NewShaderTests(unittest.TestCase):
    def test_files_exist_with_main_and_output(self):
        for s in NEW_SHADERS:
            src = strip_comments(shader_text(s))
            self.assertRegex(src, r"\bvoid\s+main\s*\(\s*\)", s)
            self.assertRegex(src, r"\bo\s*=\s*vec4\(", s)
            self.assertNotIn("#version", src, s)          # desk.py adds the header
            self.assertNotRegex(src, r"\buniform\b", s)   # only the uniforms desk.py provides
            self.assertNotRegex(src, r"\btexture\w*\s*\(", s)
            self.assertEqual(src.count("{"), src.count("}"), s)
            self.assertEqual(src.count("("), src.count(")"), s)
            self.assertLess(len(shader_text(s).encode()), 64 * 1024, s)   # desk.py reads at most 64 KiB

    def test_only_known_uniforms(self):
        for s in NEW_SHADERS:
            used = set(re.findall(r"\bu_\w+", strip_comments(shader_text(s))))
            self.assertTrue(used <= UNIFORMS, (s, used - UNIFORMS))
            self.assertIn("u_time", used, s)
            self.assertIn("u_res", used, s)

    def test_cost_is_written_down(self):
        for s in NEW_SHADERS:
            head = shader_text(s).split("\n", 12)
            self.assertTrue(any("Cost" in line for line in head[:12]), s)

    def test_no_reserved_words_as_names(self):
        for s in NEW_SHADERS:
            src = strip_comments(shader_text(s))
            for word in RESERVED:
                self.assertNotRegex(src, r"\b%s\b" % word, (s, word))

    def test_loops_are_small_and_fixed(self):
        for s in NEW_SHADERS:
            src = strip_comments(shader_text(s))
            loops = re.findall(r"for\s*\(\s*int\s+\w+\s*=\s*0\s*;\s*\w+\s*<\s*([^;]+);", src)
            self.assertEqual(len(loops), src.count("for ("), s)    # every loop has this simple shape
            for bound in loops:
                self.assertRegex(bound.strip(), r"^\d+$", (s, bound))  # constant bound
                self.assertLessEqual(int(bound), 9, s)
            self.assertNotIn("while", src, s)

    def test_smoothstep_edges_in_order(self):
        # smoothstep(a, b, x) with a >= b is undefined in GLSL; check the ones written with plain numbers.
        for s in NEW_SHADERS:
            for a, b in re.findall(r"smoothstep\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*,", strip_comments(shader_text(s))):
                self.assertLess(float(a), float(b), (s, a, b))


class NewWallpaperSvgTests(unittest.TestCase):
    def test_svgs_are_self_contained_drawings(self):
        for fn in NEW_SVGS:
            path = os.path.join(SHARE, "wallpapers", fn)
            root = ET.parse(path).getroot()
            self.assertTrue(root.tag.endswith("svg"), fn)
            self.assertEqual(root.get("viewBox"), "0 0 3840 2160", fn)
            tags = {el.tag.split("}")[-1] for el in root.iter()}
            for banned in ("text", "image", "script", "foreignObject", "style"):
                self.assertNotIn(banned, tags, fn)        # no fonts, no outside pictures, nothing that runs
            with open(path, encoding="utf-8") as f:
                body = f.read()
            self.assertNotRegex(body, r"(?i)https?://(?!www\.w3\.org/2000/svg)", fn)


class NewFilesWordingTests(unittest.TestCase):
    def test_no_lanterns(self):
        files = [os.path.join(SHARE, "shaders", s + ".frag") for s in NEW_SHADERS]
        files += [os.path.join(SHARE, "presets", p) for p in NEW_PRESETS]
        files += [os.path.join(SHARE, "wallpapers", w) for w in NEW_SVGS]
        for path in files:
            with open(path, encoding="utf-8") as f:
                self.assertNotIn("lantern", f.read().lower(), path)


if __name__ == "__main__":
    unittest.main()
