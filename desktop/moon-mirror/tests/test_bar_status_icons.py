"""The bar's status icons, clock and brightness item (render._module_conf / waybar_config / waybar_css).

Owner, build #12 picture 17: the network icon was two arrows and the sound icon a small note. Now:
- network: a Wi-Fi fan whose bars follow the signal, a plug when wired, a crossed fan when offline;
- sound: a speaker with more waves by volume, a crossed speaker when muted;
- battery: a battery with its level plus the percent; brightness: a sun (laptop screens only);
- all from the icon font Yutu ships (tokens.ICON_FONT, package ttf-nerd-fonts-symbols), 1.2x the bar text,
  each with plain hover words;
- the date next to the time ("Fri 18 Dec  09:27"), 24-hour unless bar.clock_24h is off;
- every click command exactly as before (yutu-bar-open SECTION, quick panel fallback).
"""

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

PRESETS = os.path.join(HERE, "..", "share", "presets")
YUTU = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
SKEL = os.path.join(YUTU, "desktop", "full-moon", "skel", ".config")


def presets():
    return [(n, L.load(os.path.join(PRESETS, n))) for n in sorted(os.listdir(PRESETS))
            if n.endswith(".json") and not n.startswith(".")]


def bar_conf(look):
    text = R.render(look).files["waybar/config.jsonc"]
    return json.loads(text.split("\n", 1)[1])[0]


def icon_font_glyph(ch):
    return 0xF0000 <= ord(ch) <= 0xFFFFD          # the icon font's private use area, never emoji


def panel(section):
    return "if command -v yutu-bar-open >/dev/null; then yutu-bar-open %s; else yutu-quick panel toggle; fi" % section


class Backlight:
    """Patches render.BACKLIGHT_FINDER for one block."""

    def __init__(self, present):
        self.present = present

    def __enter__(self):
        self.old = R.BACKLIGHT_FINDER
        R.BACKLIGHT_FINDER = lambda: self.present

    def __exit__(self, *exc):
        R.BACKLIGHT_FINDER = self.old


class Glyphs(unittest.TestCase):
    def test_status_glyphs_come_from_the_icon_font(self):
        for key in ("audio", "audio_muted", "ethernet", "offline", "wifi_off", "charging", "plugged",
                    "bluetooth", "bluetooth_off", "bluetooth_connected"):
            self.assertTrue(icon_font_glyph(T.ICONS[key]), key)
        for key in ("audio_levels", "wifi", "battery", "brightness"):
            self.assertTrue(all(icon_font_glyph(c) for c in T.ICONS[key]), key)
            self.assertEqual(len(set(T.ICONS[key])), len(T.ICONS[key]), key)   # one shape per level

    def test_levels(self):
        self.assertEqual(len(T.ICONS["wifi"]), 5)          # empty fan, then 1-4 bars
        self.assertEqual(len(T.ICONS["audio_levels"]), 3)
        self.assertEqual(len(T.ICONS["battery"]), 11)      # empty, 10 % steps, full
        self.assertEqual(len(T.ICONS["brightness"]), 3)
        self.assertNotIn(T.ICONS["offline"], T.ICONS["wifi"])
        self.assertNotIn(T.ICONS["audio_muted"], T.ICONS["audio_levels"])

    def test_old_arrows_and_note_are_gone(self):
        conf = bar_conf(L.defaults())
        text = json.dumps({k: conf[k] for k in ("pulseaudio", "network", "battery")}, ensure_ascii=False)
        for old in ("⇄", "♪", "▂", "↯", "⊘"):
            self.assertNotIn(old, text)

    def test_icon_size_is_one_point_two(self):
        tok = T.build(R.effective(L.defaults()))
        self.assertEqual(tok["bar_icon_px"], round(tok["bar_type"]["body"] * 1.2))


class Formats(unittest.TestCase):
    def setUp(self):
        self.eff = R.effective(L.defaults())

    def test_network(self):
        c = R._module_conf("network", self.eff)
        self.assertEqual(c["format-wifi"], "{icon}")
        self.assertEqual(c["format-icons"], T.ICONS["wifi"])
        self.assertEqual(c["format-ethernet"], T.ICONS["ethernet"])
        self.assertEqual(c["format-disconnected"], T.ICONS["offline"])
        self.assertEqual(c["tooltip-format-wifi"], "Wi-Fi: {essid}, signal {signalStrength}%")
        self.assertEqual(c["tooltip-format-ethernet"], "Network cable plugged in")
        self.assertEqual(c["tooltip-format-disabled"], "Wi-Fi is off. Click for Wi-Fi settings")
        self.assertTrue(c["tooltip-format-disconnected"].startswith("Not connected"))
        # Never the interface name (build #13: "Wired network: enp0s1").
        for k, v in c.items():
            if k.startswith("tooltip"):
                self.assertNotIn("{ifname}", v, k)
                self.assertNotIn("Wired", v, k)
                # The bar knows the link, not whether the internet answers: it never says "Connected".
                self.assertNotIn("Connected", v, k)
                self.assertNotIn("turn it on", v, k)             # a click opens the page, it switches nothing

    def test_sound(self):
        c = R._module_conf("audio", self.eff)
        self.assertEqual(c["format"], "{icon:.1}")                  # the bar shows only the glyph
        self.assertEqual(c["format-muted"], "{icon:.1}")
        icons = c["format-icons"]
        self.assertEqual([i[0] for i in icons["default"]], T.ICONS["audio_levels"])
        self.assertEqual(icons["default-muted"][0], T.ICONS["audio_muted"])
        self.assertIn("Volume {volume}%", c["tooltip-format"])

    def test_icon_glyphs_are_one_character(self):
        # {icon:.1} keeps one code point, so every sound glyph must be exactly one.
        for key in ("audio_muted", "audio_none"):
            self.assertEqual(len(T.ICONS[key]), 1, key)
        for g in T.ICONS["audio_levels"]:
            self.assertEqual(len(g), 1)


    def test_battery_icon_plus_percent(self):
        c = R._module_conf("battery", self.eff)
        self.assertEqual(c["format"], "{icon} {capacity}%")
        self.assertEqual(c["format-charging"], T.ICONS["charging"] + " {capacity}%")
        self.assertEqual(c["tooltip-format-discharging"], "Battery {capacity}%, {time} left")
        self.assertIn("charging", c["tooltip-format-charging"])

    def test_battery_percent_is_small_in_every_style(self):
        for style in L.BAR_STYLES:
            look = copy.deepcopy(L.defaults())
            look["bar"]["style"] = style
            fmt = bar_conf(look)["battery"]["format"]
            self.assertIn("<small>{capacity}%</small>", fmt, style)   # never upper-cased by a style

    def test_backlight_sun(self):
        c = R._module_conf("backlight", self.eff)
        self.assertEqual(c["format-icons"], T.ICONS["brightness"])
        self.assertEqual(c["tooltip-format"], "Brightness {percent}%")
        self.assertEqual(c["on-click"], panel("display"))
        self.assertGreaterEqual(c["interval"], 60)          # follows kernel events; no fast poll

    def test_bluetooth_words_kept(self):
        c = R._module_conf("bluetooth", self.eff)
        self.assertEqual(c["tooltip-format-no-controller"], "Bluetooth is not available. Click to see why")
        self.assertEqual(c["tooltip-format-connected"], "Bluetooth: {device_alias}")
        self.assertNotEqual(c["format-on"], c["format-off"])

    def test_clicks_unchanged(self):
        want = {"audio": panel("sound"), "network": panel("wifi"), "battery": panel("power"),
                "power": panel("power"), "bluetooth": panel("bluetooth"), "notify": panel("notifications"),
                "session": panel("session"),           # its own page: shut down is not under the power modes
                "quick": "if command -v yutu-bar-open >/dev/null; then yutu-bar-open; else yutu-quick panel toggle; fi"}
        for name, cmd in want.items():
            self.assertEqual(R._module_conf(name, self.eff)["on-click"], cmd, name)
        audio = R._module_conf("audio", self.eff)
        self.assertEqual(audio["on-click-right"],
                         "yutu-quick osd volume mute 2>/dev/null || wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle")
        self.assertIn("osd volume up", audio["on-scroll-up"])



def waybar_text(fmt, **args):
    """Waybar's fmt for the fields the sound item uses ({icon:.1} keeps the first character)."""
    import re
    def sub(m):
        name, spec = m.group(1), m.group(2) or ""
        val = str(args[name])
        if spec.startswith(".") and spec[1:].isdigit():
            val = val[:int(spec[1:])]
        return val
    return re.sub(r"\{(\w+)(?::([^}]*))?\}", sub, fmt)


def pango_visible(markup):
    """The text a reader sees: Pango markup with every size='1' span (1/1024 pt) taken out."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring("<r>" + markup + "</r>")       # also proves the markup is well formed
    out = []
    def walk(el, hidden):
        hidden = hidden or el.get("size") == "1"
        if el.text and not hidden:
            out.append(el.text)
        for ch in el:
            walk(ch, hidden)
            if ch.tail and not hidden:
                out.append(ch.tail)
    walk(root, False)
    return "".join(out)


class SoundHover(unittest.TestCase):
    """Build #13 picture 22: with only the stand-in "Dummy Output" the bar said "Volume 100%" while the Sound page
    said "No speakers found". Waybar picks the icon by speaker name ("auto_null" for the stand-in)."""

    def setUp(self):
        self.c = R._module_conf("audio", R.effective(L.defaults()))
        self.icons = self.c["format-icons"]

    def show(self, icon, volume=100):
        bar = waybar_text(self.c["format"], icon=icon, volume=volume)
        tip = pango_visible(waybar_text(self.c["tooltip-format"], icon=icon, volume=volume))
        return bar, tip

    def test_no_speaker(self):
        for key in ("auto_null", "auto_null-muted"):
            bar, tip = self.show(self.icons[key])
            self.assertEqual(bar, T.ICONS["audio_none"], key)
            self.assertEqual(tip, "No speakers found", key)
        self.assertNotEqual(T.ICONS["audio_none"], T.ICONS["audio_muted"])

    def test_real_speaker(self):
        bar, tip = self.show(self.icons["default"][1], volume=40)
        self.assertEqual(bar, T.ICONS["audio_levels"][1])
        self.assertEqual(tip, "Volume 40%")

    def test_muted(self):
        bar, tip = self.show(self.icons["default-muted"], volume=40)
        self.assertEqual(bar, T.ICONS["audio_muted"])
        self.assertEqual(tip, "Muted. Volume 40%")

    def test_every_style_keeps_it(self):
        for style in L.BAR_STYLES:
            look = copy.deepcopy(L.defaults())
            look["bar"]["style"] = style
            conf = bar_conf(look)["pulseaudio"]
            self.assertIn("{icon:.1}", conf["format"], style)
            self.assertEqual(conf["format-icons"], self.icons, style)
            self.assertEqual(conf["tooltip-format"], self.c["tooltip-format"], style)


class PowerHover(unittest.TestCase):
    """The hover said "balanced", the power daemon's raw profile name; the quick settings panel has plain words."""

    def show(self, c, icon):
        return (waybar_text(c["format"], icon=icon), pango_visible(waybar_text(c["tooltip-format"], icon=icon)))

    def test_plain_names_and_the_same_moons(self):
        for style in L.BAR_STYLES:
            look = copy.deepcopy(L.defaults())
            look["bar"]["style"] = style
            c = bar_conf(look)["power-profiles-daemon"]
            self.assertNotIn("{profile}", json.dumps(c), style)
            for profile, name in (("power-saver", "Quiet"), ("balanced", "Balanced"), ("performance", "Full speed")):
                bar, tip = self.show(c, c["format-icons"][profile])
                self.assertEqual(bar.strip("[]"), T.ICONS["power"][profile], (style, profile))
                self.assertEqual(tip, "Power mode: %s. Click to change" % name, (style, profile))

    def test_an_unknown_mode_is_not_named(self):
        c = R._module_conf("power", R.effective(L.defaults()))
        self.assertEqual(self.show(c, c["format-icons"]["default"])[1], "Power mode. Click to change")


class Notify(unittest.TestCase):
    """The bell: crossed out, with words, while Do not disturb hides the notices. The real shell line is run here with
    a stand-in for the notice program's tool."""

    def setUp(self):
        self.c = R._module_conf("notify", R.effective(L.defaults()))

    def answer(self, tool):
        with tempfile.TemporaryDirectory() as d:
            for name, body in (("makoctl", tool), ("timeout", 'shift; exec "$@"')):
                path = os.path.join(d, name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\n%s\n" % body)
                os.chmod(path, 0o755)
            r = subprocess.run(["/bin/sh", "-c", self.c["exec"]], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env={"PATH": d + ":/usr/bin:/bin"}, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        return json.loads(r.stdout.decode("utf-8"))

    def test_a_bell_from_the_icon_font(self):
        for key in ("notify", "notify_off", "quick"):
            self.assertEqual(len(T.ICONS[key]), 1, key)
            self.assertTrue(icon_font_glyph(T.ICONS[key]), key)
        self.assertNotEqual(T.ICONS["notify"], T.ICONS["notify_off"])

    def test_off(self):
        self.assertEqual(self.answer('[ "$*" = mode ] && echo default'),
                         {"text": T.ICONS["notify"], "tooltip": "Notifications"})

    def test_on(self):
        self.assertEqual(self.answer('[ "$*" = mode ] && printf "default\\ndo-not-disturb\\n"'),
                         {"text": T.ICONS["notify_off"], "tooltip": "Notifications. Do not disturb is on"})

    def test_no_answer_claims_nothing(self):
        self.assertEqual(self.answer("echo no bus >&2; exit 1"),
                         {"text": T.ICONS["notify"], "tooltip": "Notifications"})

    def test_read_once_and_on_the_signal_no_polling(self):
        self.assertEqual((self.c["interval"], self.c["signal"], self.c["return-type"]), ("once", 10, "json"))
        self.assertIn("timeout 2 makoctl", self.c["exec"])
        self.assertNotIn("format", self.c)                       # a fixed format would hide the state
        self.assertNotIn("tooltip-format", self.c)
        others = {R._module_conf(m, R.effective(L.defaults())).get("signal") for m in ("gamemode", "gaze")}
        self.assertNotIn(self.c["signal"], others)


class WorkspaceWords(unittest.TestCase):
    def test_the_hover_uses_the_word_of_the_settings(self):
        for style in ("moons", "tea", "dots", "numbers"):
            look = copy.deepcopy(L.defaults())
            look["bar"]["workspace_style"] = style
            tips = bar_conf(look)["hyprland/workspaces"]["tooltips"]
            self.assertEqual(tips["default"], "Workspace {name}", style)
            if style in ("moons", "tea"):
                self.assertEqual(tips["1"], "Workspace 1 (New Moon)", style)
                self.assertEqual(tips["9"], "Workspace 9 (Mid-Autumn)", style)
        self.assertEqual(S.item_label("workspaces"), "Workspaces")


class Clock(unittest.TestCase):
    def test_date_and_24_hour_by_default(self):
        self.assertTrue(L.defaults()["bar"]["clock_24h"])
        c = R._module_conf("clock", R.effective(L.defaults()))
        self.assertEqual(c["format"], "{:%a %d %b  %H:%M}")
        self.assertIn("{calendar}", c["tooltip-format"])            # calendar tooltip kept

    def test_12_hour(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["clock_24h"] = False
        c = R._module_conf("clock", R.effective(look))
        self.assertEqual(c["format"], "{:%a %d %b  %I:%M %p}")

    def test_setting_has_a_row(self):
        self.assertIn("bar.clock_24h", [r.key for p in S.PAGES for g in p.groups for r in g.rows + g.more])


class BrightnessPlace(unittest.TestCase):
    def test_before_battery_on_a_laptop_in_every_preset(self):
        with Backlight(True):
            for name, look in presets():
                bar = look["bar"]
                if not bar["enabled"] or "battery" not in bar["left"] + bar["center"] + bar["right"]:
                    continue
                conf = bar_conf(look)
                mods = conf["modules-left"] + conf["modules-center"] + conf["modules-right"]
                self.assertEqual(mods.count("backlight"), 1, name)
                self.assertEqual(mods.index("backlight") + 1, mods.index("battery"), name)
                self.assertIn("backlight", conf, name)

    def test_not_on_a_desktop(self):
        with Backlight(False):
            conf = bar_conf(L.defaults())
            self.assertNotIn("backlight", conf["modules-right"])
            self.assertNotIn("backlight", conf)

    def test_listed_by_hand_is_kept_once(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["right"] = ["backlight", "audio", "battery"]
        with Backlight(True):
            self.assertEqual(bar_conf(look)["modules-right"].count("backlight"), 1)

    def test_has_backlight_reads_the_folder(self):
        self.assertFalse(R.has_backlight("/no/such/folder"))
        self.assertTrue(R.has_backlight(HERE))
        self.assertIn("backlight", S.ITEM_LABELS)


class Css(unittest.TestCase):
    def test_icon_font_and_size_in_every_style(self):
        for style in L.BAR_STYLES:
            look = copy.deepcopy(L.defaults())
            look["bar"]["style"] = style
            css = R.render(look).files["waybar/style.css"]
            rules = [r for r in css.split("\n") if '"%s"' % T.ICON_FONT in r]
            self.assertEqual(len(rules), 1, style)
            px = T.build(R.effective(look))["bar_icon_px"]
            self.assertIn("font-size: %dpx" % px, rules[0], style)
            for mod in ("pulseaudio", "network", "battery", "backlight", "bluetooth"):
                self.assertIn("window#waybar.yutu-bar #%s" % mod, rules[0], style)
            # Comes after the style's own rules, so a style's "* { font-family }" cannot win.
            bar_part = css.split("window#waybar.yutu-dock")[0]
            self.assertTrue(bar_part.rstrip().endswith(rules[0].strip()), style)

    def test_battery_digits_keep_the_terminal_mono_font(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["style"] = "terminal"
        css = R.render(look).files["waybar/style.css"]
        rule = [r for r in css.split("\n") if '"%s"' % T.ICON_FONT in r][0]
        self.assertIn("monospace", rule)
        css = R.render(L.defaults()).files["waybar/style.css"]
        rule = [r for r in css.split("\n") if '"%s"' % T.ICON_FONT in r][0]
        self.assertNotIn("monospace", rule)

    def test_tray_gap_matches_icon_gap(self):
        # Build #13 picture 05: keyboard and Askaroo tray icons nearly touched; other icons had wide gaps.
        eff = R.effective(L.defaults())
        tray = R._module_conf("tray", eff)
        self.assertEqual(tray["spacing"], 2 * T.S2 + T.S1)
        self.assertEqual(tray["icon-size"], T.build(eff)["bar_icon_px"])
        conf = bar_conf(L.defaults())
        self.assertEqual(conf["spacing"], T.S1)
        css = R.render(L.defaults()).files["waybar/style.css"]
        icon_rule = [r for r in css.split("\n") if r.startswith("#pulseaudio, #network")][0]
        self.assertIn("padding: 0 %dpx" % T.S2, icon_rule)
        lines = css.split("\n")
        tray_rules = [i for i, r in enumerate(lines) if r.startswith("#tray {")]
        self.assertEqual(len(tray_rules), 1)
        self.assertIn("padding: 0 %dpx" % T.S2, lines[tray_rules[0]])
        # comes after the shared module rule that also lists #tray, so it wins
        shared = [i for i, r in enumerate(lines) if "#tray," in r or "#tray {" in r and i != tray_rules[0]]
        self.assertTrue(all(i < tray_rules[0] for i in shared))

    def test_even_padding(self):
        css = R.render(L.defaults()).files["waybar/style.css"]
        rule = [r for r in css.split("\n") if r.startswith("#pulseaudio, #network")][0]
        for mod in ("#backlight", "#bluetooth", "#custom-notify", "#custom-session"):
            self.assertIn(mod, rule)


class FallbackBar(unittest.TestCase):
    """The bar shipped for a session without Appearance says the same words as the one Appearance writes."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(SKEL, "waybar", "config.jsonc"), encoding="utf-8") as f:
            cls.conf = json.loads(re.sub(r"(?m)^\s*//.*$", "", f.read()))
        cls.eff = R.effective(L.defaults())

    def test_same_words(self):
        pairs = (("bluetooth", "bluetooth"), ("network", "network"), ("power-profiles-daemon", "power"),
                 ("custom/quick", "quick"), ("custom/power", "session"), ("custom/yutu", "yutu"),
                 ("hyprland/workspaces", "workspaces"))
        for mid, name in pairs:
            mine = {k: v for k, v in R._module_conf(name, self.eff).items() if k.startswith("tooltip")}
            here = {k: v for k, v in self.conf[mid].items() if k.startswith("tooltip")}
            self.assertEqual({k: mine[k] for k in mine if k != "tooltip"},
                             {k: here[k] for k in here if k != "tooltip"}, mid)
        self.assertEqual(self.conf["power-profiles-daemon"]["format-icons"], R._power_icons())
        self.assertEqual(self.conf["power-profiles-daemon"]["format"], R.POWER_BAR_FORMAT)

    def test_same_bell(self):
        mine, here = R._module_conf("notify", self.eff), self.conf["custom/notifications"]
        for key in ("exec", "signal", "interval", "return-type"):
            self.assertEqual(here[key], mine[key], key)
        self.assertNotIn("format", here)

    def test_same_buttons(self):
        right = self.conf["modules-right"]
        self.assertIn("custom/quick", right)
        self.assertEqual(self.conf["custom/quick"]["format"], T.ICONS["quick"])
        self.assertEqual(self.conf["custom/quick"]["on-click"], "yutu-bar-open")
        self.assertEqual(self.conf["custom/power"]["on-click"], "yutu-bar-open session")
        # What comes in late stands at the left edge, where it moves nothing.
        self.assertEqual(right[:3], ["tray", "power-profiles-daemon", "custom/notifications"])

    def test_no_bluetooth_is_a_word_and_not_a_gap(self):
        self.assertTrue(self.conf["bluetooth"]["format-no-controller"])

    def test_the_icon_font_draws_the_bell_and_the_sliders(self):
        with open(os.path.join(SKEL, "waybar", "style.css"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn('#custom-notifications,\n#custom-quick,\n#custom-power {\n    font-family: "%s"' % T.ICON_FONT, text)


class Package(unittest.TestCase):
    def test_icon_font_is_installed(self):
        for rel in ("desktop/full-moon/packages.txt", "os/archiso/packages.x86_64"):
            path = os.path.join(YUTU, rel)
            if not os.path.exists(path):
                self.skipTest(rel)
            with open(path, encoding="utf-8") as f:
                self.assertIn("ttf-nerd-fonts-symbols", [ln.strip() for ln in f], rel)


if __name__ == "__main__":
    unittest.main()
