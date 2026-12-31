"""Design tokens (tokens.py) and how render.py / barstyles.py use them (docs/DESIGN.md section 2 and the
acceptance checks in section 5). Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)

from moonmirror import barstyles as B  # noqa: E402
from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

SHARE = os.path.abspath(os.path.join(HERE, "..", "share"))
PRESETS = os.path.join(SHARE, "presets")
HYPRLOCK = os.path.abspath(os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "hypr", "hyprlock.conf"))
QUICK_LIB = os.path.abspath(os.path.join(HERE, "..", "..", "quick-moon", "lib"))
LUA = "hypr/yutu-look.lua"

HEX_IN_TEXT = re.compile(r"#([0-9A-Fa-f]{6})(?:[0-9A-Fa-f]{2})?\b")
RGBA_CSS = re.compile(r"rgba\((\d+), (\d+), (\d+), [\d.]+\)")
RGBA_HYPR = re.compile(r"rgba\(([0-9a-f]{6})[0-9a-f]{2}\)")
HEX8_BARE = re.compile(r"^[a-z-]+=([0-9a-f]{6})[0-9a-f]{2}$", re.M)


def presets():
    out = []
    for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json") and not n.startswith(".")):
        out.append((name, L.load(os.path.join(PRESETS, name))))
    return out


def colours_in(text):
    """Every colour a rendered file uses, as #RRGGBB."""
    found = {"#" + h.upper() for h in HEX_IN_TEXT.findall(text)}
    found |= {"#%02X%02X%02X" % tuple(int(x) for x in m) for m in RGBA_CSS.findall(text)}
    found |= {"#" + h.upper() for h in RGBA_HYPR.findall(text)}
    found |= {"#" + h.upper() for h in HEX8_BARE.findall(text)}
    return found


class Scales(unittest.TestCase):
    def test_type_and_grid(self):
        self.assertEqual(T.TYPE["body"], 14)
        self.assertEqual(sorted(T.TYPE.values()), [12, 14, 18, 24, 40, 72])
        self.assertEqual(T.SPACE, (4, 8, 12, 16, 24, 32))
        for v in T.SPACE:
            self.assertEqual(v % 4, 0)
        tok = T.build(L.defaults())
        self.assertEqual(tok["type"]["body"], 14)             # the default look is the 1.0 scale
        look = L.defaults()
        look["fonts"]["size"] = L.SCHEMA["fonts.size"][0] * 2
        self.assertEqual(T.build(look)["type"]["body"], 28)    # everything scales from fonts.size

    def test_radii_follow_window_rounding(self):
        self.assertEqual(T.radii(12), {"none": 0, "control": 8, "card": 12, "sheet": 16, "pill": 999, "inner": 8})
        self.assertEqual(T.radii(0)["control"], 0)
        self.assertEqual(T.radii(40, height=34)["card"], 17)  # never more than half the bar
        self.assertEqual(T.radii("bad")["card"], T.DEFAULT_ROUNDING)
        for rounding in (0, 4, 12, 16, 18, 40):
            look = L.defaults()
            look["windows"]["rounding"] = rounding
            css = R.render(look).files["waybar/style.css"]
            bar = min(rounding, look["bar"]["height"] // 2)
            self.assertIn("window#waybar.yutu-bar { background:", css)
            self.assertRegex(css, r"window#waybar\.yutu-bar \{[^}]*border-radius: %dpx;" % bar)
            # The seal sits 4 px inside the bar: concentric radius.
            self.assertRegex(css, r"#custom-yutu \{[^}]*border-radius: %dpx;" % max(0, bar - 4))
            files = R.render(look).files
            self.assertIn("radius=%d" % rounding, files["fuzzel/fuzzel.ini"])
            self.assertIn("border-radius=%d" % rounding, files["mako/config"])

    def test_motion_rule(self):
        m = T.motion("calm", 1.0)
        self.assertEqual((m["quick"], m["standard"], m["exit"]), (120, 240, 160))
        for style in T.FEELS:
            for speed in (0.25, 0.5, 1.0, 1.7, 4.0):
                m = T.motion(style, speed)
                self.assertTrue(m["on"])
                self.assertLess(m["exit"], m["standard"], (style, speed))     # closing is always faster
        for off in (T.motion("off"), T.motion("calm", 1.0, reduce=True)):
            self.assertEqual((off["on"], off["quick"], off["standard"], off["exit"]), (False, 0, 0, 0))
        self.assertEqual(T.css_transition(T.motion("off")), "transition: none;")
        self.assertIn("120ms %s" % T.CSS_EASE, T.css_transition(T.motion("calm")))
        self.assertEqual(set(L.ANIMATION_STYLES) - {"off"}, set(T.FEELS))

    def test_hyprland_uses_the_motion_tokens(self):
        lua = R.render(L.defaults()).files[LUA]
        self.assertIn('leaf = "windowsIn", enabled = true, speed = 2.4, bezier = "moonrise"', lua)
        self.assertIn('leaf = "windowsOut", enabled = true, speed = 1.6, bezier = "moonrise"', lua)
        self.assertIn('leaf = "border", enabled = true, speed = 1.2, bezier = "moonrise"', lua)
        self.assertIn('leaf = "layersOut", enabled = true, speed = 1.6', lua)
        self.assertNotIn("spring", lua)                       # one curve in the default feel
        curves = set(re.findall(r'hl\.curve\("([\w-]+)"', lua))
        self.assertEqual(curves, {"moonrise"})
        # Every leaf the skel hyprland.lua sets explicitly is set again (a child set there ignores its parent).
        for leaf in ("global", "border", "windows", "windowsIn", "windowsOut", "fadeIn", "fadeOut", "fade",
                     "layers", "layersIn", "layersOut", "workspaces"):
            self.assertIn('leaf = "%s"' % leaf, lua)

    def test_reduced_motion_stops_everything(self):
        look = L.defaults()
        look["animations"]["reduce_motion"] = True      # not in look.SCHEMA yet: a look may carry it
        look["pointer"]["trail"] = "comet"
        look["bar"]["style"] = "neon"
        look["bar"]["motion"] = "flash"
        r = R.render(look)
        self.assertIn("animations = { enabled = false }", r.files[LUA])
        self.assertNotIn("hl.animation", r.files[LUA])
        css = r.files["waybar/style.css"]
        self.assertNotIn("@keyframes", css)
        self.assertNotIn("ms cubic-bezier", css)
        self.assertIn("$yutu_motion = 0", r.files["hypr/yutu-lock-look.conf"])
        self.assertIn(("org.gnome.desktop.interface", "enable-animations", "false"), r.gsettings)
        self.assertIn("gtk-enable-animations=0", r.files["gtk-4.0/settings.ini"])
        self.assertEqual(r.effective["pointer"]["trail"], "off")


class Contrast(unittest.TestCase):
    def test_ratio_maths(self):
        self.assertAlmostEqual(T.contrast("#FFFFFF", "#000000"), 21.0, places=3)
        self.assertAlmostEqual(T.contrast("#777777", "#777777"), 1.0, places=3)
        self.assertEqual(T.ensure_contrast("#F4F1EA", "#0E1420", 4.5), "#F4F1EA")     # already fine: unchanged
        fixed = T.ensure_contrast("#20252C", "#0E1420", 4.5)
        self.assertGreaterEqual(T.contrast(fixed, "#0E1420"), 4.5)

    def test_every_look_passes_the_guard(self):
        looks = presets()
        self.assertGreaterEqual(len(looks), 14)
        for name, look in looks + [("defaults", L.defaults())]:
            tok = T.build(look)
            self.assertEqual(T.check(tok["roles"]), [], name)

    def test_a_bad_look_is_fixed_not_rendered_unreadable(self):
        look = L.defaults()
        look["colors"].update({"background": "#808080", "text": "#8A8A8A", "muted": "#858585",
                               "accent": "#7F7F80", "accent3": "#828282"})
        r = T.build(look)["roles"]
        self.assertEqual(T.check(r), [])
        self.assertTrue(any(role == "text" for role, _, _ in r["adjusted"]))

    def test_light_looks_darken_raised_surfaces(self):
        light = dict(L.defaults()["colors"], background="#F2EEE3", text="#1B1B1B", muted="#6E6A61")
        r = T.roles(light)
        self.assertFalse(r["dark"])
        self.assertLess(T.luma(r["raised"]), T.luma(r["canvas"]))
        self.assertLess(T.luma(r["overlay"]), T.luma(r["raised"]))


class RenderedLooks(unittest.TestCase):
    """DESIGN 5.2: every look renders, passes the contrast guard, and uses only token colours."""

    def test_all_looks_render_with_token_colours_only(self):
        checked = 0
        for name, look in presets():
            for game in (False, True):
                look = dict(look)
                look["bar"] = dict(look["bar"], style="floating")   # extra bar styles draw their own art
                r = R.render(look, game=game)
                tok = T.build(r.effective)
                allowed = T.all_colors(tok["roles"])
                for path in ("waybar/style.css", "mako/config", "fuzzel/fuzzel.ini", "kitty/yutu-look.conf",
                             "gtk-3.0/gtk.css", "gtk-4.0/gtk.css", "yutu/login-colors.css",
                             "yutu/look-colors.json", "hypr/yutu-lock-look.conf"):
                    extra = colours_in(r.files[path]) - allowed
                    self.assertEqual(extra, set(), (name, game, path))
                checked += 1
        self.assertGreaterEqual(checked, 28)

    def test_every_bar_style_renders_for_every_look(self):
        for name, look in presets():
            for style in L.BAR_STYLES:
                look = dict(look)
                look["bar"] = dict(look["bar"], style=style)
                css = R.render(look).files["waybar/style.css"]
                self.assertEqual(css.count("{"), css.count("}"), (name, style))

    def test_no_colour_or_radius_numbers_in_the_renderers(self):
        for mod in ("render.py", "barstyles.py"):
            with open(os.path.join(LIB, "moonmirror", mod), encoding="utf-8") as f:
                src = f.read()
            self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", src), [], mod)
            self.assertEqual(re.findall(r"border-radius: \d+px", src), [], mod)
            self.assertEqual(re.findall(r"\d+ms", src), [], mod)

    def test_brush_font_only_on_the_seal(self):
        title = L.SCHEMA["fonts.title"][0]
        for name, look in presets():
            for style in L.BAR_STYLES:
                look = dict(look)
                look["bar"] = dict(look["bar"], style=style)
                css = R.render(look).files["waybar/style.css"]
                font = look["fonts"]["title"]
                for rule in css.split("\n"):
                    if '"%s"' % font in rule or '"%s"' % title in rule:
                        self.assertIn("#custom-yutu", rule, (name, style, rule))
                self.assertRegex(css, r"#clock \{[^}]*font-feature-settings: \"tnum\"")


class CleanBar(unittest.TestCase):
    def conf(self, look=None):
        text = R.render(look or L.defaults()).files["waybar/config.jsonc"]
        return json.loads(text.split("\n", 1)[1])[0]

    def test_status_items_are_icons_with_tooltips(self):
        bar = self.conf()
        for mod in ("pulseaudio", "network", "battery", "power-profiles-daemon"):
            conf = bar[mod]
            for key, val in conf.items():
                if key.startswith("format") and isinstance(val, str):
                    words = re.sub(r"</?small>", "", re.sub(r"\{[^}]*\}", "", val))   # battery: <small> percent
                    self.assertIsNone(re.search(r"[A-Za-z]{2,}", words), (mod, key, val))
            self.assertTrue(any(k.startswith("tooltip-format") for k in conf), mod)
            self.assertIn("yutu-bar-open", conf["on-click"], mod)
            self.assertIn("yutu-quick panel toggle", conf["on-click"], mod)   # fallback without the helper
        self.assertIn("osd volume up", bar["pulseaudio"]["on-scroll-up"])
        self.assertIn("wpctl", bar["pulseaudio"]["on-click-right"])      # still works without the panel

    def test_seal_and_clock(self):
        bar = self.conf()
        self.assertEqual(bar["custom/yutu"]["format"], "玉兔")
        self.assertEqual(bar["clock"]["format"], "{:%a %d %b  %H:%M}")      # "Fri 18 Dec  09:27"

    def test_no_emoji_and_no_moon_phase_twice(self):
        look = L.defaults()
        look["bar"]["workspace_style"] = "dots"
        text = R.render(look).files["waybar/config.jsonc"]
        # Icon-font glyphs live in the private use area (U+F0000-U+FFFFD); nothing else that high.
        self.assertFalse([ch for ch in text if 0x1F000 <= ord(ch) < 0xF0000], "emoji in the bar")
        self.assertNotIn("Half Moon", text)
        bar = self.conf(look)
        self.assertNotIn("persistent-workspaces", bar["hyprland/workspaces"])   # dots: only workspaces in use

    def test_quick_module(self):
        conf = R._module_conf("quick", R.effective(L.defaults()))
        # Through the helper, so a panel that cannot open says so; the bare panel command is the fallback.
        self.assertEqual(conf["on-click"], "if command -v yutu-bar-open >/dev/null; then yutu-bar-open; "
                                           "else yutu-quick panel toggle; fi")
        self.assertEqual(conf["tooltip-format"], "Quick settings")
        self.assertEqual(R.MODULE_IDS["quick"], "custom/quick")

    def test_bar_margin_is_the_window_gap(self):
        look = L.defaults()
        look["windows"]["gaps_out"] = 12
        bar = self.conf(look)
        self.assertEqual((bar["margin-top"], bar["margin-left"], bar["margin-right"]), (12, 12, 12))

    def test_bar_styles_read_the_tokens(self):
        c = {k.split(".", 1)[1]: v[0] for k, v in L.SCHEMA.items() if k.startswith("colors.")}
        css = B.bar_css("glass", c, {"rounding": 20})
        self.assertIn("border-radius: 16px", css)                 # control/inner radius from the base
        self.assertIn("120ms %s" % T.CSS_EASE, B.bar_css("neon", c, {}))
        self.assertIn("60ms", B.bar_css("neon", c, {"speed": 2.0}))
        c["accent3"] = "#B87333"                 # a seal colour that needs no contrast help
        seal = B.bar_css("lattice", c, {})
        self.assertIn("background: %s" % c["accent3"].upper(), seal)   # the seal is the highlight role


class Hooks(unittest.TestCase):
    def test_lock_variables_match_hyprlock_conf(self):
        files = R.render(L.defaults()).files
        text = files["hypr/yutu-lock-look.conf"]
        ours = dict(re.findall(r"^\$(\w+) = (.*)$", text, re.M))
        if os.path.isfile(HYPRLOCK):
            with open(HYPRLOCK, encoding="utf-8") as f:
                theirs = set(re.findall(r"^\$(yutu_\w+)\s*=", f.read(), re.M))
            self.assertEqual(set(ours), theirs)
        self.assertNotIn("#", "".join(ours.values()))
        for k in ("yutu_canvas", "yutu_scrim", "yutu_raised", "yutu_seal_text", "yutu_shadow"):
            self.assertRegex(ours[k], r"^rgba\([0-9a-f]{8}\)$")
        self.assertRegex(ours["yutu_danger_hex"], r"^[0-9A-F]{6}$")
        q, s, e = (int(ours["yutu_speed_" + n]) for n in ("quick", "standard", "exit"))
        self.assertTrue(q >= 1 and s >= 2 and 1 <= e < s)

    def test_lock_background_escapes_hash(self):
        look = L.defaults()
        look["wallpaper"]["file"] = "/home/a/pics/#1.png"
        text = R.render(look).files["hypr/yutu-lock-look.conf"]
        self.assertIn("$yutu_lock_background = /home/a/pics/##1.png", text)
        look["wallpaper"]["kind"] = "shader"
        self.assertIn("$yutu_lock_background = screenshot", R.render(look).files["hypr/yutu-lock-look.conf"])

    def test_look_colors_json(self):
        data = json.loads(R.render(L.defaults()).files["yutu/look-colors.json"])
        for k in ("canvas", "raised", "overlay", "text", "muted", "primary", "primary_strong", "secondary",
                  "highlight", "danger"):
            self.assertRegex(data[k], r"^#[0-9A-F]{6}$", k)
        self.assertIs(data["dark"], False)              # the default look is white
        self.assertIn("Made by Moon Mirror", data["note"])       # apply.py's own-file mark

    def test_quick_panel_reads_our_roles(self):
        if not os.path.isdir(QUICK_LIB):
            self.skipTest("quick-moon not in this tree")
        sys.path.insert(0, QUICK_LIB)
        try:
            from quickmoon import theme as Q
        except ImportError as e:
            self.skipTest("quickmoon.theme: %s" % e)
        finally:
            sys.path.remove(QUICK_LIB)
        look = L.load(os.path.join(PRESETS, "meihua.json"))
        ours = json.loads(R.render(look).files["yutu/look-colors.json"])
        gtk = {"yutu_" + k: v for k, v in ours.items() if isinstance(v, str) and v.startswith("#")}
        r = Q.roles(gtk, {})
        for k in ("canvas", "text", "muted", "primary", "highlight", "danger"):
            self.assertEqual(r[k], ours[k], k)

    def test_login_colors(self):
        css = R.render(L.defaults()).files["yutu/login-colors.css"]
        for name in ("window_bg_color", "window_fg_color", "accent_color", "accent_bg_color", "destructive_bg_color",
                     "yutu_muted", "yutu_secondary", "yutu_highlight", "yutu_raised", "yutu_overlay"):
            self.assertRegex(css, r"@define-color %s #[0-9A-F]{6};" % name)

    def test_gtk4_css_variables(self):
        css = R.render(L.defaults()).files["gtk-4.0/gtk.css"]
        for var in ("--window-bg-color", "--headerbar-bg-color", "--card-bg-color", "--popover-bg-color",
                    "--dialog-bg-color", "--accent-bg-color", "--destructive-bg-color"):
            self.assertIn(var + ":", css)
        self.assertNotIn(":root", R.render(L.defaults()).files["gtk-3.0/gtk.css"])     # GTK 3 has no variables

    def test_mako_modes(self):
        mako = R.render(L.defaults()).files["mako/config"]
        for line in ("[mode=yutu-game]", "[mode=do-not-disturb]", "[mode=do-not-disturb urgency=high]",
                     "on-notify=none"):
            self.assertIn(line, mako)
        self.assertNotIn("default-timeout=0", mako)          # urgent ones time out too (10 s)

    def test_mako_solid_and_tall_enough_for_every_look(self):
        """Build #13: notifications showed the window behind them and cut text with '...'. Every look, with and
        without game mode, renders a fully solid background and room for text to wrap (same as the skel file)."""
        checked = 0
        for name, look in presets():
            for game in (False, True):
                cfg = dict(line.split("=", 1) for line in R.render(look, game=game).files["mako/config"]
                           .split("\n\n")[0].splitlines() if "=" in line and not line.startswith("#"))
                self.assertRegex(cfg["background-color"], r"^#[0-9A-F]{6}FF$", (name, game))
                self.assertEqual(cfg["height"], "240", (name, game))
                self.assertEqual(cfg["width"], "380", (name, game))
                checked += 1
        self.assertGreater(checked, 0)

    def test_fuzzel_terminal_works_without_3d(self):
        ini = R.render(L.defaults()).files["fuzzel/fuzzel.ini"]
        self.assertIn("terminal=foot\n", ini)
        self.assertNotIn("kitty", ini)

    def test_askaroo_bubble_follows_the_look(self):
        look = L.load(os.path.join(PRESETS, "shanshui.json"))
        out = R.render(look).askaroo
        tok = T.build(R.effective(look))
        self.assertEqual(out["theme.background"], tok["roles"]["raised"].lower())
        self.assertEqual(out["theme.accent"], tok["roles"]["primary"].lower())
        self.assertEqual(out["yutuCorner"], look["askaroo"]["corner"])
        look["askaroo"]["follow_look"] = False                # a look may say Askaroo keeps his own theme
        self.assertNotIn("theme.accent", R.render(look).askaroo)

    def test_privacy_line_only_when_on(self):
        self.assertNotIn("moonmirror-privacy", R.render(L.defaults()).files[LUA])
        look = L.defaults()
        look["privacy"] = {"enabled": True}
        lua = R.render(look).files[LUA]
        self.assertIn('namespace = "^moonmirror-privacy$"', lua)
        self.assertIn('hl.bind("SUPER + Escape"', lua)


if __name__ == "__main__":
    unittest.main()


class EverydayControlsTest(unittest.TestCase):
    def test_bar_always_has_bluetooth_notifications_and_power(self):
        text = R.waybar_config(R.effective(L.defaults()))
        b = json.loads(text[text.index("["):])[0]
        for mid, place in (("network", None), ("bluetooth", None), ("custom/notify", "group/slot-notify"),
                           ("custom/quick", None), ("custom/session", None)):
            self.assertIn(place or mid, b["modules-right"])
            self.assertIn("yutu-bar-open", b[mid]["on-click"])

    def test_sections(self):
        eff = R.effective(L.defaults())
        self.assertIn("yutu-bar-open wifi", R._module_conf("network", eff)["on-click"])
        self.assertIn("yutu-bar-open sound", R._module_conf("audio", eff)["on-click"])
        self.assertIn("yutu-bar-open bluetooth", R._module_conf("bluetooth", eff)["on-click"])
        self.assertIn("yutu-dock grid toggle", R._module_conf("yutu", eff)["on-click"])
        self.assertIn("yutu-bar-open power", R._module_conf("power", eff)["on-click"])
        self.assertIn("yutu-bar-open power", R._module_conf("battery", eff)["on-click"])
        self.assertIn("yutu-bar-open session", R._module_conf("session", eff)["on-click"])

    def test_power_names_are_the_quick_panels(self):
        path = os.path.join(HERE, "..", "..", "quick-moon", "lib", "quickmoon", "commands.py")
        with open(path, encoding="utf-8") as f:
            panel = f.read()
        for name in R.POWER_NAMES.values():
            self.assertIn('"%s"' % name, panel)
        self.assertEqual(list(R.POWER_NAMES.values()), ["Quiet", "Balanced", "Full speed"])

    def test_notices_are_kept_and_both_files_agree(self):
        """The panel says that closed notices wait in its list; the notice program keeps only 5 when left alone."""
        with open(os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "mako", "config"), encoding="utf-8") as f:
            skel = f.read()
        for text in (R.render(L.defaults()).files["mako/config"], skel):
            top = text.split("\n[", 1)[0].splitlines()              # a setting for all, so above the first section
            self.assertEqual([line for line in top if line.startswith("max-history=")], ["max-history=50"])
