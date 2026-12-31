"""Every right-side bar icon keeps its place from the bar's first frame (render.waybar_config / waybar_css).

Build #14 pictures 40-43 and 02-03: the power-mode item (hidden by Waybar until the power daemon answers) and the
tray (hidden until an app adds an icon; Askaroo came seconds after the keyboard) appeared up to 15 s late, the
icons beside them moved, and early clicks landed on the wrong icon. Picture 24: the session glyph sat higher.
"""

import copy
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402
from moonmirror import sky  # noqa: E402
from moonmirror import tokens as T  # noqa: E402

PRESETS = os.path.join(HERE, "..", "share", "presets")
BACKLIGHT = mock.patch.object(R, "BACKLIGHT_FINDER", lambda: True)          # a laptop: every item is there


def bar_conf(look):
    text = R.render(look).files["waybar/config.jsonc"]
    return json.loads(text.split("\n", 1)[1])[0]


def css(look):
    return R.render(look).files["waybar/style.css"]


# ---------------------------------------------------------------- how wide a side bar really gets
# The toolkit makes the bar as wide as its widest item, whatever "width" asks for. So the tests add up, from the
# style sheet itself, everything that stands beside a sign: frames, margins, padding, set widths and the sign.

_SIDES = ("top", "right", "bottom", "left")
# Widths in em. The moons were measured in a picture (17 px at 14 px); letters are the interface font's, rounded up.
_EM = {"C": 0.75, "P": 0.65, "U": 0.76, "R": 0.66, "A": 0.70, "M": 0.92, "G": 0.76, "%": 0.86, "a": 0.58, "y": 0.58,
       "°": 0.42, " ": 0.3}


def _em(ch):
    if ch.isdigit():
        return 0.65
    return _EM.get(ch, 1.2 if ord(ch) > 0xFFFF or ch in "◔◑◕♪⏸⏻●○" else 1.0)


def _rules(text):
    """[(selector parts, (ids, classes, tags), {property: value})] in the sheet's order; no :hover, no @keyframes."""
    text = re.sub(r"@keyframes [^{]+\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))
    out = []
    for heads, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        decl = [tuple(x.strip() for x in d.split(":", 1)) for d in body.split(";") if ":" in d]
        for head in heads.split(","):
            if ":" in head:
                continue
            parts = [(re.match(r"[a-z*]*", w).group(0), set(re.findall(r"#([\w-]+)", w)),
                      set(re.findall(r"\.([\w-]+)", w)))
                     for w in head.split()]
            out.append((parts, (sum(len(p[1]) for p in parts), sum(len(p[2]) for p in parts),
                                sum(p[0] not in ("", "*") for p in parts)), decl))
    return out


def _is(node, part):
    tag, ids, classes = part
    return tag in ("", "*", node[0]) and ids <= {node[1]} and classes <= set(node[2])


def _hits(path, parts):
    if not _is(path[-1], parts[-1]):
        return False
    left = list(parts[:-1])
    for node in reversed(path[:-1]):
        if left and _is(node, left[-1]):
            left.pop()
    return not left


def _style(rules, path):
    """The properties that count for the last node of path, sides spelled out: {"margin-left": "4px", ...}."""
    out = {}
    for _spec, _i, decl in sorted((spec, i, decl) for i, (parts, spec, decl) in enumerate(rules) if _hits(path, parts)):
        for key, val in decl:
            if key in ("margin", "padding"):
                v = val.split()
                out.update({"%s-%s" % (key, side): v[i % len(v)] if len(v) != 3 else v[(0, 1, 2, 1)[i]]
                            for i, side in enumerate(_SIDES)})
            elif key == "border":
                out.update({"border-" + side: val for side in _SIDES})
            else:
                out[key] = val
    return out


def _px(val):
    m = re.match(r"(\d+)px", val or "")
    return int(m.group(1)) if m else 0


def _beside(st):
    """What stands left and right of the content: margin, frame and padding."""
    return sum(_px(st.get("%s-%s" % (key, side))) for key in ("margin", "border", "padding")
               for side in ("left", "right"))


def _text_px(text, size):
    """The widest line of a label. <small> and x-small are Pango's steps of 1.2."""
    width = 0
    for line in text.split("\n"):
        total, step = 0, size
        for tag, ch in re.findall(r"(<[^>]+>)|(.)", line):
            if tag:
                step = {"<small>": size / 1.2, "<span size='x-small'>": size / 1.44}.get(tag, size)
            else:
                total += _em(ch) * step
        width = max(width, total)
    return width


_WORST = {"{icon}": "🌕", "{capacity}": "100", "{usage}": "100", "{percentage}": "100", "{temperatureC}": "100",
          "{:%H": "00", "{:%I": "00", "{:%d": "00", "%M}": "00", "%b": "May", "}": ""}


def _labels(mid, conf):
    """Every text the item can show, with its widest numbers."""
    if mid == "tray":
        return []
    if mid == "custom/gpu":
        line = subprocess.run(conf["exec"].replace("moonmirror gpu --bar", "cat"), shell=True, check=True,
                              input=json.dumps({"text": "GPU ●", "tooltip": "Graphics card 0000:01:00.0"},
                                               ensure_ascii=False).encode("utf-8"), stdout=subprocess.PIPE).stdout
        return [json.loads(line.decode("utf-8"))["text"]]
    if "exec" in conf:
        return ["🌕"]                                                    # one sign: the moon, the bell, the pad, the eye
    out = []
    for key, val in conf.items():
        if re.match(r"format(-(?!icons)[a-z-]+)?$", key):
            for field, worst in _WORST.items():
                val = val.replace("🌕" if field == "{icon:.1}" else field, worst)
            out.append(val.replace("{icon:.1", "🌕"))
    return out


def bar_width(look):
    """(pixels, the item that needs them) of a side bar."""
    b, rules = bar_conf(look), _rules(css(look))
    window = ("window", "waybar", ("yutu-bar",))
    best = (0, "")
    for side in ("left", "center", "right"):
        group = ("box", "", ("modules-" + side,))
        frame = _beside(_style(rules, [window])) + _beside(_style(rules, [window, group]))
        for mid in b["modules-" + side]:
            mid = b[mid]["modules"][0] if mid.startswith("group/") else mid
            name = mid.replace("hyprland/", "").replace("/", "-")
            path = [window, group, ("box" if name == "workspaces" else "label", name, ("module",))]
            conf = b.get(mid, {})
            if name == "workspaces":
                kinds = [path + [("button", "", c)] for c in ((), ("empty",), ("active",), ("urgent",))]
                labels, around = list(conf["format-icons"].values()), _beside(_style(rules, path))
            else:
                kinds, around, labels = [path], 0, _labels(mid, conf)
            for kind in kinds:
                st = _style(rules, kind)
                size = _px(st.get("font-size") or _style(rules, [window]).get("font-size"))
                content = max([_px(st.get("min-width"))] + [_text_px(t, size) for t in labels])
                if name == "tray":
                    content = max(content, conf["icon-size"])
                best = max(best, (frame + around + _beside(st) + content, "%s %s" % (name, " ".join(kind[-1][2]))))
    return best


class LateItemsHaveSlots(unittest.TestCase):
    def test_power_and_tray_sit_in_groups(self):
        b = bar_conf(L.defaults())
        right = b["modules-right"]
        for m in ("power-profiles-daemon", "tray"):
            self.assertNotIn(m, right)
        for m, group in (("power", "group/slot-power"), ("tray", "group/slot-tray")):
            self.assertIn(group, right)
            self.assertEqual(b[group], {"orientation": "inherit", "modules": [R.MODULE_IDS[m]]})
            self.assertIn(R.MODULE_IDS[m], b)            # the module's own settings stay at the top level
        # Order kept: the group takes the item's place.
        self.assertEqual(right[:5], ["group/slot-power", "pulseaudio", "network", "battery", "group/slot-tray"])

    def test_no_group_when_item_not_used(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["right"] = ["audio", "network"]
        b = bar_conf(look)
        self.assertNotIn("group/slot-power", b)
        self.assertNotIn("group/slot-tray", b)

    def test_the_bell_has_its_place_before_its_first_answer(self):
        b = bar_conf(L.defaults())
        self.assertIn("group/slot-notify", b["modules-right"])
        self.assertNotIn("custom/notify", b["modules-right"])
        self.assertEqual(b["group/slot-notify"], {"orientation": "inherit", "modules": ["custom/notify"]})
        px = T.build(R.effective(L.defaults()))["bar_icon_px"]
        self.assertIn("#slot-notify { min-width: %dpx; }" % (px + 2 * T.S2), css(L.defaults()))

    def test_every_preset_lists_only_known_ids(self):
        for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json")):
            look = L.load(os.path.join(PRESETS, name))
            if not look["bar"]["enabled"]:
                continue
            b = bar_conf(look)
            for side in ("modules-left", "modules-center", "modules-right"):
                for mid in b[side]:
                    if mid.startswith("group/"):
                        self.assertIn(mid, b, (name, mid))
                        self.assertEqual(b[mid]["orientation"], "inherit", name)
                    self.assertNotIn(mid, ("tray", "power-profiles-daemon", "custom/notify"), name)

    def test_slot_sizes(self):
        look = L.defaults()
        px = T.build(R.effective(look))["bar_icon_px"]
        text = css(look)
        self.assertIn("#slot-power { min-width: %dpx; }" % (px + 2 * T.S2), text)
        tray = R.TRAY_SLOTS * px + (R.TRAY_SLOTS - 1) * R.ICON_GAP + 2 * T.S2
        self.assertIn("#slot-tray { min-width: %dpx; }" % tray, text)

    def test_vertical_bar_uses_height(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["position"] = "left"
        text = css(look)
        self.assertIn("#slot-power { min-height:", text)
        self.assertNotIn("#slot-power { min-width:", text)

    def test_terminal_style_leaves_room_for_brackets(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["style"] = "terminal"
        px = T.build(R.effective(look))["bar_icon_px"]
        line = [r for r in css(look).split("\n") if r.startswith("#slot-power")][0]
        width = int(line.split("min-width: ")[1].split("px")[0])
        self.assertGreater(width, px + 2 * T.S2)


class StatusIconsHaveCells(unittest.TestCase):
    def test_every_icon_is_at_least_one_icon_wide(self):
        look = L.defaults()
        px = T.build(R.effective(look))["bar_icon_px"]
        rule = [r for r in css(look).split("\n") if r.startswith("#pulseaudio, #network")][0]
        self.assertIn("min-width: %dpx" % px, rule)
        for mid in ("#power-profiles-daemon", "#custom-notify", "#custom-session", "#bluetooth"):
            self.assertIn(mid, rule)

    def test_session_glyph_uses_the_icon_font(self):
        rule = [r for r in css(L.defaults()).split("\n") if '"%s"' % T.ICON_FONT in r][0]
        for mid in ("session", "notify", "quick"):
            self.assertIn("window#waybar.yutu-bar #custom-" + mid, rule)

    def test_the_sliders_look_like_the_other_icons(self):
        # "quick" is not in look.BAR_MODULES, and the shared colour rule was made from that list.
        rule = [r for r in css(L.defaults()).split("\n") if "#custom-quick" in r and "color:" in r][0]
        self.assertIn("#network", rule)


class NetworkOnEveryLook(unittest.TestCase):
    """The bar is where the owner sees and chooses Wi-Fi, so a look must not leave the network icon out."""

    WAITING = set()          # every look has it; nothing may be added here

    def test_ember_tea_has_the_network_icon(self):
        look = L.load(os.path.join(PRESETS, "ember-tea.json"))
        b = bar_conf(look)
        right = b["modules-right"]
        self.assertEqual(right.count("network"), 1)
        # Same place as in the other looks: right after the sound (a laptop's brightness may follow it).
        self.assertEqual(right[:3], ["clock", "pulseaudio", "network"])
        self.assertLess(right.index("network"), right.index("battery"))
        self.assertIn("wifi", b["network"]["on-click"])          # a click opens the network page

    def test_no_other_look_loses_it(self):
        missing = set()
        for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json")):
            look = L.load(os.path.join(PRESETS, name))
            if not look["bar"]["enabled"]:
                continue
            b = bar_conf(look)
            if "network" not in b["modules-left"] + b["modules-center"] + b["modules-right"]:
                missing.add(name)
        self.assertLessEqual(missing, self.WAITING)

    def test_an_own_bar_without_it_gets_it(self):
        look = copy.deepcopy(L.defaults())
        look["bar"]["right"] = ["audio", "battery"]
        b = bar_conf(look)
        self.assertEqual(b["modules-right"].count("network"), 1)
        self.assertLess(b["modules-right"].index("network"), b["modules-right"].index("bluetooth"))
        self.assertIn("wifi", b["network"]["on-click"])

    def test_listed_anywhere_it_keeps_its_place_and_comes_once(self):
        for side in ("left", "center", "right"):
            look = copy.deepcopy(L.defaults())
            look["bar"]["right"] = ["audio"]
            look["bar"][side] = ["network", "audio"]
            b = bar_conf(look)
            everything = b["modules-left"] + b["modules-center"] + b["modules-right"]
            self.assertEqual(everything.count("network"), 1, side)
            self.assertEqual(b["modules-" + side][0], "network", side)


class AlwaysThere(unittest.TestCase):
    """What every bar carries at the end of its right side, in one order, whatever the look lists."""

    def test_every_look(self):
        seen = 0
        for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json")):
            look = L.load(os.path.join(PRESETS, name))
            if not look["bar"]["enabled"]:
                continue
            b = bar_conf(look)
            self.assertEqual(b["modules-right"][-4:],
                             ["bluetooth", "group/slot-notify", "custom/quick", "custom/session"], name)
            everything = b["modules-left"] + b["modules-center"] + b["modules-right"]
            self.assertEqual(len(everything), len(set(everything)), name)
            seen += 1
        self.assertGreater(seen, 10)


class SideBar(unittest.TestCase):
    """A bar at the left or right edge keeps the thickness the look asks for (E5: 147 px instead of 44), and every
    item stands in its middle (the bell and the power button hung at the edge)."""

    def side(self, name="ember-tea.json", **bar):
        look = L.load(os.path.join(PRESETS, name))
        look["bar"].update({"position": "left"}, **bar)
        return look

    def test_nothing_on_it_is_a_long_line(self):
        for style in L.BAR_STYLES:
            look = self.side(style=style)
            look["bar"]["right"] = ["clock", "power", "cpu", "memory", "media", "battery", "window"]
            b = bar_conf(look)
            self.assertNotIn("hyprland/window", b)                       # a title can only be one long line
            self.assertEqual(b["custom/yutu"]["format"], "玉\n兔", style)
            self.assertEqual(b["clock"]["format"], "{:%H\n%M}", style)
            self.assertEqual(b["mpris"]["format"], "♪", style)
            # The lattice's two frames leave no room for the sign, even on a bar of 44.
            self.assertEqual(b["battery"]["format"], "{icon}\n<span size='x-small'>{capacity}</span>"
                             if style == "lattice" else "{icon}\n<small>{capacity}%</small>", style)
            for mid in ("cpu", "memory"):
                self.assertEqual(b[mid]["format"].count("\n"), 1, (style, mid))
                self.assertNotIn(" ", b[mid]["format"], (style, mid))
            for mid in ("custom/yutu", "clock", "battery", "cpu", "memory"):
                self.assertEqual(b[mid]["justify"], "center", (style, mid))

    def test_a_flat_bar_keeps_its_lines(self):
        look = self.side()
        look["bar"].update(position="top", right=["clock", "battery", "window"])
        b = bar_conf(look)
        self.assertEqual(b["custom/yutu"]["format"], "玉兔")
        self.assertIn("hyprland/window", b)
        self.assertNotIn("\n", b["clock"]["format"] + b["battery"]["format"])

    def test_every_item_is_centred_in_every_style(self):
        for style in L.BAR_STYLES:
            for pos in ("left", "right"):
                look = self.side(style=style, position=pos)
                text = css(look)
                rule = [r for r in text.split("\n") if "#custom-session" in r and "min-width" in r and "icon" not in r
                        and r.startswith("window#waybar.yutu-bar #custom-")]
                self.assertEqual(len(rule), 1, (style, pos))
                for mid in ("#custom-notify", "#custom-quick", "#custom-session", "#custom-gaze"):
                    self.assertIn("window#waybar.yutu-bar " + mid, rule[0], (style, pos))
                room = int(rule[0].split("min-width: ")[1].split("px")[0])
                self.assertLessEqual(room, look["bar"]["height"], style)
                self.assertGreaterEqual(room, T.build(R.effective(look))["bar_icon_px"], style)
                # After the style's own padding, which is meant for a flat bar: above and below, nothing at the sides.
                last = [r for r in text.split("\n") if r.startswith("window#waybar.yutu-bar .module {")][-1]
                self.assertIn("padding: %dpx 0; margin: 0;" % T.S1, last, style)
            flat = css(self.side(style=style, position="top"))
            self.assertNotIn("window#waybar.yutu-bar .module { padding: %dpx 0; margin: 0; }" % T.S1, flat, style)

    def test_no_look_makes_the_bar_wider_than_it_asks(self):
        # Every look, moved to either side, with every kind of sign for the desktops.
        seen = 0
        with BACKLIGHT:
            for name in sorted(n for n in os.listdir(PRESETS) if n.endswith(".json")):
                if not L.load(os.path.join(PRESETS, name))["bar"]["enabled"]:
                    continue
                for pos in ("left", "right"):
                    for ws in ("moons", "tea", "numbers", "dots"):
                        look = self.side(name, position=pos, workspace_style=ws)
                        px, item = bar_width(look)
                        self.assertLessEqual(px, look["bar"]["height"], (name, pos, ws, item))
                        self.assertGreaterEqual(px, look["bar"]["height"] - 3, (name, pos, ws))   # the cells fill it
                        seen += 1
        self.assertGreater(seen, 100)

    def test_no_style_and_no_item_makes_the_default_bar_wider(self):
        for style in L.BAR_STYLES:
            for ws in ("moons", "tea", "numbers", "dots"):
                look = copy.deepcopy(L.defaults())
                look["bar"].update(position="left", style=style, workspace_style=ws, center=["clock", "moonphase"])
                look["bar"].update(right=[
                    "cpu", "memory", "temperature", "gpu", "media", "gamemode", "battery", "power", "askaroo", "tray"])
                px, item = bar_width(look)
                self.assertLessEqual(px, look["bar"]["height"], (style, ws, item))

    def test_the_sum_sees_what_was_too_wide(self):
        # The sum itself: with a flat bar's padding on the active desktop the default look needs 41 px and its frame.
        look = copy.deepcopy(L.defaults())
        look["bar"]["position"] = "left"
        rules = _rules(css(look) + "window#waybar.yutu-bar #workspaces button.active { padding: 0 12px; }")
        path = [("window", "waybar", ("yutu-bar",)), ("box", "", ("modules-left",)), ("box", "workspaces", ("module",)),
                ("button", "", ("active",))]
        self.assertEqual(_beside(_style(rules, path)), 24)
        self.assertEqual(round(_text_px("🌕", 14)), 17)

    def test_a_narrow_bar_keeps_the_number_and_a_wide_one_the_sign(self):
        look = copy.deepcopy(L.defaults())
        look["bar"].update(position="left", right=["cpu", "memory", "battery", "temperature"])
        b = bar_conf(look)
        self.assertEqual(b["battery"]["format"], "{icon}\n<span size='x-small'>{capacity}</span>")
        self.assertIn("{capacity}%", b["battery"]["tooltip-format"])          # the hover text keeps the whole word
        self.assertEqual((b["cpu"]["format"], b["memory"]["format"]), ("CPU\n{usage}", "RAM\n{percentage}"))
        self.assertEqual(b["temperature"]["format"], "{temperatureC}°")
        look["bar"]["height"] = 44
        b = bar_conf(look)
        self.assertEqual(b["battery"]["format"], "{icon}\n<small>{capacity}%</small>")
        self.assertEqual(b["cpu"]["format"], "CPU\n{usage}%")
        look["bar"].update(height=32, position="top")
        b = bar_conf(look)
        self.assertEqual(b["battery"]["format"], "{icon} <small>{capacity}%</small>")
        self.assertEqual((b["cpu"]["format"], b["temperature"]["format"]), ("CPU {usage}%", "{temperatureC}°C"))

    def test_the_graphics_item_stands_on_two_lines(self):
        look = copy.deepcopy(L.defaults())
        look["bar"].update(position="left", right=["gpu"])
        conf = bar_conf(look)["custom/gpu"]
        self.assertEqual(_labels("custom/gpu", conf), ["GPU\n●"])
        self.assertEqual(conf["justify"], "center")
        with open(sky.__file__, encoding="utf-8") as f:                    # the text the command really gives
            self.assertIn('"text": "GPU ●"', f.read())
        look["bar"]["position"] = "top"
        self.assertEqual(bar_conf(look)["custom/gpu"]["exec"], "moonmirror gpu --bar")

    def test_slots_and_tray_have_the_side_bars_gaps(self):
        look = self.side()
        px = T.build(R.effective(look))["bar_icon_px"]
        gap = 2 * T.S1 + T.S1
        self.assertEqual(bar_conf(look)["tray"]["spacing"], gap)
        self.assertIn("#slot-notify { min-height: %dpx; }" % (px + 2 * T.S1), css(look))
        self.assertIn("#slot-tray { min-height: %dpx; }" % (R.TRAY_SLOTS * px + gap + 2 * T.S1), css(look))


class NoEmptyTitle(unittest.TestCase):
    """E19: with no window open an underlined piece with nothing in it stood beside the desktops."""

    def test_the_empty_title_takes_no_place_in_any_style(self):
        for style in L.BAR_STYLES:
            look = copy.deepcopy(L.defaults())
            look["bar"].update(style=style, left=["yutu", "workspaces", "window"])
            lines = css(look).split("\n")
            at = [i for i, r in enumerate(lines) if r.startswith("window#waybar.yutu-bar.empty #window {")]
            self.assertEqual(len(at), 1, style)
            for part in ("min-width: 0;", "padding: 0;", "margin: 0;", "border: none;", "background: transparent;",
                         "box-shadow: none;"):
                self.assertIn(part, lines[at[0]], style)
            styled = [i for i, r in enumerate(lines) if r.startswith("window#waybar.yutu-bar .module")]
            self.assertTrue(all(i < at[0] for i in styled), style)

    def test_no_empty_brackets(self):
        look = copy.deepcopy(L.defaults())
        look["bar"].update(style="terminal", left=["window"])
        b = bar_conf(look)
        self.assertEqual(b["hyprland/window"]["format"], "{title}")
        self.assertTrue(b["clock"]["format"].startswith("["))            # the others keep theirs


class SkelStyle(unittest.TestCase):
    def test_fallback_style_has_cells_and_power_font(self):
        path = os.path.join(HERE, "..", "..", "full-moon", "skel", ".config", "waybar", "style.css")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("min-width: 16px;", text)
        self.assertIn('#custom-power {\n    font-family: "%s"' % T.ICON_FONT, text)


if __name__ == "__main__":
    unittest.main()
