"""Bar style tests (pure functions only). Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import barstyles as B  # noqa: E402
from moonmirror import look as L  # noqa: E402

DEFAULT_COLORS = {k.split(".", 1)[1]: v[0] for k, v in L.SCHEMA.items() if k.startswith("colors.")}
# GTK3 CSS (Waybar 0.16) has none of these; a rule using them is dropped or breaks the sheet.
UNSUPPORTED = ("clip-path", "transform:", "text-transform", "calc(", "::before", "::after", "var(", "filter:",
               "backdrop-filter", "radial-gradient")


def balanced(css):
    return css.count("{") == css.count("}") and css.count("(") == css.count(")")


class BarStyleTests(unittest.TestCase):
    def test_every_style_renders_valid_looking_css(self):
        for style in B.STYLES:
            for pos in ("top", "bottom", "left", "right"):
                for motion in B.MOTIONS:
                    css = B.bar_css(style, DEFAULT_COLORS, {"position": pos, "motion": motion})
                    self.assertTrue(css.startswith("/* bar style: %s */" % style))
                    self.assertTrue(balanced(css), (style, pos, motion))
                    for bad in UNSUPPORTED:
                        self.assertNotIn(bad, css, (style, bad))
                    self.assertIn("window#waybar.yutu-bar", css)

    def test_no_infinite_animation(self):
        for style in B.STYLES:
            css = B.bar_css(style, DEFAULT_COLORS, {"motion": "flash"})
            self.assertNotIn("infinite", css)
            for m in re.finditer(r"animation: [\w-]+ \d+ms [\w-]+ (\d+)", css):
                self.assertLessEqual(int(m.group(1)), 3)

    def test_motion_off_has_no_keyframes(self):
        for style in B.STYLES:
            css = B.bar_css(style, DEFAULT_COLORS, {"motion": "off"})
            self.assertNotIn("@keyframes", css)
            self.assertIn("animation: none", css)

    def test_old_styles_untouched(self):
        for old in ("floating", "attached", "islands", "pill", "nonsense", None):
            self.assertEqual(B.bar_css(old, DEFAULT_COLORS, {}), "")
        self.assertEqual(B.base_style("pill"), "pill")
        self.assertEqual(B.base_style("pagoda"), "islands")
        self.assertEqual(B.base_style("nonsense"), "floating")
        for s in B.STYLES:
            self.assertIn(B.base_style(s), ("floating", "attached", "islands", "pill"))

    def test_bad_colors_and_opts_fall_back(self):
        evil = {"background": "red; } * { color: red", "accent": "#12345", "text": 7, "urgent": "#ABCDEF80"}
        c = B.clean_colors(evil)
        self.assertEqual(c["background"], DEFAULT_COLORS["background"])
        self.assertEqual(c["accent"], DEFAULT_COLORS["accent"])
        self.assertEqual(c["text"], DEFAULT_COLORS["text"])
        self.assertEqual(c["urgent"], "#ABCDEF")
        o = B.clean_opts({"opacity": 9, "font_size": True, "glow": -1, "motion": "spin", "position": "middle",
                          "fonts": {"mono": 'x"; } * {', "ui": "Noto Sans"}})
        self.assertEqual((o["opacity"], o["font_size"], o["glow"], o["motion"], o["position"]),
                         (0.92, 13, 0.6, "hover", "top"))
        self.assertEqual(o["fonts"]["mono"], "Sarasa Mono SC")
        for style in B.STYLES:
            css = B.bar_css(style, evil, {"fonts": {"mono": 'x"; } * {'}})
            self.assertNotIn("color: red", css)
            self.assertTrue(balanced(css))
        self.assertEqual(B.clean_opts(None)["motion"], "hover")

    def test_glow_zero_means_no_text_shadow_glow(self):
        css = B.bar_css("neon", DEFAULT_COLORS, {"glow": 0})
        self.assertIn("text-shadow: none", css)

    def test_upper_outside_fields(self):
        self.assertEqual(B.upper_outside_fields("Vol {volume}%"), "VOL {volume}%")
        self.assertEqual(B.upper_outside_fields("{:%H:%M} on {:%a}"), "{:%H:%M} ON {:%a}")
        self.assertEqual(B.upper_outside_fields("a {{b}} {c}"), "A {{B}} {c}")   # {{ }} are literal braces
        self.assertEqual(B.upper_outside_fields("broken {open"), "BROKEN {open")
        self.assertEqual(B.upper_outside_fields("玉兔 ok"), "玉兔 OK")

    def test_module_format(self):
        conf = {"format": "Vol {volume}%", "format-muted": "Muted", "on-click": "wpctl x", "format-icons": {"a": "b"}}
        t = B.module_format("terminal", "audio", conf)
        self.assertEqual(t["format"], "[Vol {volume}%]")
        self.assertEqual(t["format-muted"], "[Muted]")
        self.assertEqual(t["on-click"], "wpctl x")
        self.assertEqual(t["format-icons"], {"a": "b"})
        self.assertEqual(conf["format"], "Vol {volume}%")          # not changed in place
        tac = B.module_format("tactical", "audio", conf)
        self.assertEqual((tac["format"], tac["format-muted"]), ("VOL {volume}%", "MUTED"))
        self.assertEqual(B.module_format("terminal", "workspaces", {"format": "{icon}"}), {"format": "{icon}"})
        self.assertEqual(B.module_format("terminal", "gpu", {"exec": "x", "return-type": "json"})["format"], "[{}]")
        self.assertEqual(B.module_format("lattice", "yutu", {"format": "玉兔 Yutu"})["format"], "玉兔")
        self.assertEqual(B.module_format("floating", "audio", conf), conf)
        self.assertEqual(B.module_format("glass", "audio", conf), conf)
        self.assertEqual(B.module_format("terminal", "audio", None), {})

    def test_module_format_on_a_side_bar(self):
        # Brackets and the long labels are too wide there; the tactical capitals are not.
        conf = {"format": "Vol\n{volume}%"}
        self.assertEqual(B.module_format("terminal", "audio", conf, True), conf)
        self.assertNotIn("format", B.module_format("terminal", "gpu", {"exec": "x", "return-type": "json"}, True))
        self.assertEqual(B.module_format("tactical", "audio", conf, True)["format"], "VOL\n{volume}%")
        for style in B.STYLES:
            self.assertEqual(B.module_format(style, "yutu", {"format": "玉\n兔"}, True)["format"], "玉\n兔", style)
        # The window title is empty with no window open: never an empty pair of brackets.
        self.assertEqual(B.module_format("terminal", "window", {"format": "{title}"})["format"], "{title}")

    def test_layer_rules(self):
        self.assertEqual(B.layer_rules("neon"), [])
        self.assertEqual(B.layer_rules("glass", blur_on=False), [])
        rules = B.layer_rules("glass")
        self.assertEqual(len(rules), 1)
        self.assertIn('match = { namespace = "^yutu-bar$" }', rules[0])
        self.assertIn("blur = true", rules[0])
        self.assertTrue(rules[0].startswith("hl.layer_rule({"))

    def test_opts_from_look(self):
        eff = {"bar": {"opacity": 0.5, "font_size": 12, "position": "bottom", "glow": 0.3, "motion": "flash"},
               "fonts": {"ui": "Noto Sans", "mono": "Sarasa Mono SC", "title": "Ma Shan Zheng"},
               "animations": {"style": "calm"}, "_drops": set()}
        o = B.opts_from_look(eff)
        self.assertEqual((o["motion"], o["position"], o["glow"]), ("flash", "bottom", 0.3))
        eff["_drops"] = {"bar_motion"}
        self.assertEqual(B.opts_from_look(eff)["motion"], "off")
        eff["_drops"] = set()
        eff["animations"]["style"] = "off"
        self.assertEqual(B.opts_from_look(eff)["motion"], "off")
        self.assertEqual(B.opts_from_look({})["motion"], "hover")   # keys missing: defaults

    def test_module_ids_match_renderer(self):
        # Selectors here use #clock, #custom-yutu, #battery, #temperature, #workspaces: keep in step.
        from moonmirror import render as R
        ids = {R.MODULE_IDS[m].replace("/", "-").replace("hyprland-", "") for m in L.BAR_MODULES}
        for used in ("clock", "custom-yutu", "battery", "temperature", "workspaces"):
            self.assertIn(used, ids)


if __name__ == "__main__":
    unittest.main()
