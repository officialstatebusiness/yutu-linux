"""Theme tests: colours come from the files Moon Mirror writes; the CSS follows DESIGN.md tokens."""

import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from quickmoon import theme as T  # noqa: E402

MM_GTK4 = """/* Made by Moon Mirror (Yutu). */
@define-color accent_bg_color #8E2A2A;
@define-color accent_fg_color #F6EFE2;
@define-color accent_color #C9A45C;
@define-color window_bg_color #F3EBDD;
@define-color view_bg_color #F3EBDD;
@define-color window_fg_color #2B2622;
@define-color headerbar_bg_color #F4EDE0;
@define-color card_bg_color #F5EFE4;
@define-color destructive_bg_color #A3322B;
"""

LOOK = {"colors": {"background": "#F3EBDD", "surface": "#8E2A2A", "text": "#2B2622", "muted": "#7A6E62",
                   "accent": "#C9A45C", "accent2": "#5F8A6B", "accent3": "#B0503A", "urgent": "#A3322B"},
        "windows": {"rounding": 18}, "animations": {"style": "calm", "speed": 2.0}, "bar": {"position": "bottom"}}


class Parse(unittest.TestCase):
    def test_define_colors(self):
        c = T.parse_gtk_colors(MM_GTK4 + "@define-color x @accent_color;\n@define-color y rgba(255, 0, 16, 0.5);\n"
                                         "@define-color z mix(@a, @b, 0.5);\n")
        self.assertEqual(c["window_bg_color"], "#F3EBDD")
        self.assertEqual(c["x"], "#C9A45C")                 # reference resolved
        self.assertEqual(c["y"], "#FF0010")
        self.assertNotIn("z", c)                            # not understood: ignored, never guessed

    def test_skel_gtk_css(self):
        with open(os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "gtk-4.0", "gtk.css")) as f:
            c = T.parse_gtk_colors(f.read())
        self.assertEqual(c["accent_bg_color"], "#DCEBFA")


class Roles(unittest.TestCase):
    def test_light_look_from_files(self):
        r = T.roles(T.parse_gtk_colors(MM_GTK4), LOOK)
        self.assertFalse(r["dark"])
        self.assertEqual(r["canvas"], "#F3EBDD")
        self.assertEqual(r["primary_strong"], "#8E2A2A")
        self.assertEqual(r["secondary"], "#5F8A6B")          # only look.json has accent2 today
        self.assertLess(T.luminance(r["raised"]), T.luminance(r["canvas"]))   # light looks darken raised
        self.assertEqual(r["radius"], 18)
        self.assertEqual(r["bar_position"], "bottom")
        self.assertEqual(T.duration(r, T.STANDARD_MS), 120)  # speed 2 = twice as fast

    def test_yutu_role_lines_win(self):
        gtk = T.parse_gtk_colors(MM_GTK4 + "@define-color yutu_secondary #123456;\n")
        self.assertEqual(T.roles(gtk, LOOK)["secondary"], "#123456")

    def test_defaults_without_files(self):
        r = T.roles({}, {})
        self.assertFalse(r["dark"])
        self.assertEqual(r["canvas"], "#F3F8FD")
        self.assertEqual(r["radius"], T.DEFAULT_ROUNDING)
        self.assertTrue(r["motion"])

    def test_contrast_guard(self):
        # text nearly the same as the background: replaced by something readable
        r = T.roles({"window_bg_color": "#202020", "window_fg_color": "#2A2A2A"}, {})
        self.assertGreaterEqual(T.contrast(r["text"], r["canvas"]), 4.5)
        for look in (LOOK, {}):
            r = T.roles({}, look)
            self.assertGreaterEqual(T.contrast(r["on_secondary"], r["secondary"]), 3.0)
            self.assertGreaterEqual(T.contrast(r["on_primary_strong"], r["primary_strong"]), 3.0)
            self.assertGreaterEqual(T.contrast(r["primary"], r["canvas"]), 2.9)

    def test_motion_off(self):
        r = T.roles({}, {"animations": {"style": "off"}})
        self.assertEqual(T.duration(r, T.QUICK_MS), 0)
        self.assertIn("transition: none", T.css(r))

    def test_bad_values_ignored(self):
        r = T.roles({}, {"windows": {"rounding": "big"}, "animations": {"speed": -1}, "bar": {"position": "middle"},
                         "colors": {"accent": "not a colour"}})
        self.assertEqual(r["radius"], T.DEFAULT_ROUNDING)
        self.assertEqual(r["speed"], 1.0)
        self.assertEqual(r["bar_position"], "top")
        self.assertEqual(r["primary"], T.DEFAULT_LOOK["accent"])


class Files(unittest.TestCase):
    def test_reads_config_home(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "gtk-4.0"))
            os.makedirs(os.path.join(home, "yutu"))
            with open(os.path.join(home, "gtk-4.0", "gtk.css"), "w") as f:
                f.write(MM_GTK4)
            with open(os.path.join(home, "yutu", "look.json"), "w") as f:
                json.dump(LOOK, f)
            r = T.load({"XDG_CONFIG_HOME": home})
            self.assertEqual(r["canvas"], "#F3EBDD")
            self.assertEqual(r["radius"], 18)
            with open(os.path.join(home, "yutu", "look-colors.json"), "w") as f:
                json.dump({"canvas": "#101010", "secondary": "#00AA55", "bogus": "#FFFFFF"}, f)
            r = T.load({"XDG_CONFIG_HOME": home})
            self.assertEqual((r["canvas"], r["secondary"]), ("#101010", "#00AA55"))
            self.assertTrue(r["dark"])
            with open(os.path.join(home, "yutu", "look.json"), "w") as f:
                f.write("{broken")
            self.assertEqual(T.load({"XDG_CONFIG_HOME": home})["radius"], T.DEFAULT_ROUNDING)


class Css(unittest.TestCase):
    def setUp(self):
        self.css = T.css(T.roles({}, LOOK))

    def test_tokens_only(self):
        # every px size is on the 4 px grid, or one of the DESIGN type sizes, or a radius from the scale
        r = 18
        allowed_odd = {1, 2, 6, 12, 14, 18, 999, r - 4, r, r + 4}
        for n in map(int, re.findall(r"(\d+)px", self.css)):
            self.assertTrue(n % 4 == 0 or n in allowed_odd, "%dpx is off the grid" % n)

    def test_no_raw_colours_outside_definitions(self):
        body = "\n".join(l for l in self.css.splitlines() if not l.startswith("@define-color"))
        self.assertIsNone(re.search(r"#[0-9A-Fa-f]{3,8}\b", body))
        for name in re.findall(r"@(qm_[a-z_]+)", body):
            self.assertIn("@define-color %s " % name, self.css)

    def test_radius_scale(self):
        self.assertIn("border-radius: 22px", self.css)    # sheet r + 4
        self.assertIn("border-radius: 18px", self.css)    # cards r
        self.assertIn("border-radius: 14px", self.css)    # controls r - 4

    def test_braces_balance(self):
        self.assertEqual(self.css.count("{"), self.css.count("}"))


class PanelOpaque(unittest.TestCase):
    """The panel must hide what is behind it (build #9/#10: Askaroo's bubble showed through at 0.94)."""

    @staticmethod
    def sheet_rule(css):
        return re.search(r"\n\.yq-sheet \{(.*?)\}", css, re.S).group(1)

    def check(self, css):
        rule = self.sheet_rule(css)
        bg = re.search(r"background-color:\s*([^;]+);", rule).group(1).strip()
        m = re.fullmatch(r"alpha\(@qm_canvas,\s*([\d.]+)\)", bg)
        self.assertTrue(bg == "@qm_canvas" or (m and float(m.group(1)) >= 0.97), bg)
        self.assertNotIn("opacity", rule)

    def test_every_look_light_and_dark(self):
        dark = {"colors": {"background": "#0E1420", "text": "#F4F1EA"}}
        for gtk, look in (({}, {}), ({}, LOOK), ({}, dark), (T.parse_gtk_colors(MM_GTK4), {}),
                          ({}, {"animations": {"style": "off"}})):
            r = T.roles(gtk, look)
            self.check(T.css(r))
        self.assertGreaterEqual(T.PANEL_ALPHA, 0.97)
        self.assertFalse(T.roles({}, LOOK)["dark"])
        self.assertTrue(T.roles({}, dark)["dark"])



class NoBoxRoundThePanel(unittest.TestCase):
    """Build #14, pictures 42-45: a square dark box round the rounded panel. A CSS shadow reaching past the CSS
    margin is cut off square at the layer surface's edge."""

    @staticmethod
    def block(css, selector):
        return re.search(re.escape(selector) + r" \{(.*?)\}", css, re.S).group(1)

    def test_panel_sheet_has_no_margin_or_outer_shadow(self):
        sheet = self.block(T.css(T.roles({}, {})), "\n.yq-sheet")
        self.assertRegex(sheet, r"margin: 0;")
        self.assertNotIn("box-shadow", sheet)
        self.assertRegex(sheet, r"background-color: @qm_canvas;")     # still fully solid

    def test_pill_shadow_fades_inside_its_margin(self):
        osd = self.block(T.css(T.roles({}, {})), "\n.yq-osd")
        top, right, bottom, left = (int(v) for v in re.search(r"margin: (\d+)px (\d+)px (\d+)px (\d+)px;",
                                                              osd).groups())
        dx, dy, blur = (int(v) for v in re.search(r"box-shadow: (-?\d+)p?x? (-?\d+)px (\d+)px", osd).groups())
        reach = blur                                    # GTK's blur reaches about the blur radius
        self.assertLessEqual(reach - dy, top)
        self.assertLessEqual(reach + dy, bottom)
        self.assertLessEqual(reach + abs(dx), min(left, right))

if __name__ == "__main__":
    unittest.main()
