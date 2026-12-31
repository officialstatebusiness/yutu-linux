"""Shipped notification (mako) and typing (fcitx5) settings in the Full Moon skel.

Build #13 click test: the "Save a report" popup was see-through (the window behind showed through
its words) and cut to one line with "..."; fcitx5 asked "Enable Cloudpinyin" at first login, which
would send typing to an online service. These checks keep the fixes in place.

Run: python3 -m unittest discover -s desktop/full-moon/tests
"""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(os.path.dirname(HERE), "skel", ".config")


def read(*parts):
    with open(os.path.join(CONFIG, *parts), encoding="utf-8") as f:
        return f.read()


def ini_sections(text):
    """{section: {key: value}}; keys before any [section] go under ''."""
    out, cur = {"": {}}, ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[(.+)\]", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, {})
            continue
        k, _, v = line.partition("=")
        out[cur][k.strip()] = v.strip()
    return out


class Mako(unittest.TestCase):
    def setUp(self):
        self.cfg = ini_sections(read("mako", "config"))

    def test_every_background_is_solid(self):
        for section, keys in self.cfg.items():
            bg = keys.get("background-color")
            if bg is None:
                continue
            self.assertRegex(bg, r"^#[0-9A-Fa-f]{6}([Ff]{2})?$", "see-through background in [%s]" % section)
        self.assertIn("background-color", self.cfg[""])

    def test_room_for_two_lines_and_wrapping(self):
        top = self.cfg[""]
        self.assertGreaterEqual(int(top["width"]), 360)
        # mako ellipsizes text that does not fit in `height` (default 100 px): leave room for
        # the app name, the title and a few wrapped lines of text.
        self.assertGreaterEqual(int(top.get("height", "100")), 200)

    def test_theme_colours_kept(self):
        top = self.cfg[""]
        self.assertEqual(top["background-color"].upper()[:7], "#F3F8FD")
        self.assertEqual(top["text-color"].upper(), "#16283C")

    def test_history_is_long_enough_for_the_panels_list(self):
        # Left alone, the program keeps 5. Moon Mirror writes the same number (test_tokens.py holds the two together).
        self.assertEqual(self.cfg[""].get("max-history"), "50")

    def test_do_not_disturb_still_there(self):
        self.assertEqual(self.cfg["mode=do-not-disturb"].get("invisible"), "1")
        self.assertEqual(self.cfg["mode=do-not-disturb urgency=high"].get("invisible"), "0")


class Fcitx5(unittest.TestCase):
    def test_cloud_addon_disabled(self):
        cfg = ini_sections(read("fcitx5", "config"))
        self.assertIn("cloudpinyin", cfg.get("Behavior/DisabledAddons", {}).values())
        self.assertNotIn("cloudpinyin", cfg.get("Behavior/EnabledAddons", {}).values())

    def test_pinyin_never_asks(self):
        cfg = ini_sections(read("fcitx5", "conf", "pinyin.conf"))[""]
        self.assertEqual(cfg.get("CloudPinyinEnabled"), "False")
        self.assertEqual(cfg.get("FirstRun"), "False")

    def test_existing_settings_kept(self):
        cfg = ini_sections(read("fcitx5", "config"))
        self.assertEqual(cfg["Hotkey/TriggerKeys"].get("0"), "Super+space")
        self.assertEqual(cfg["Behavior"].get("ShareInputState"), "All")


class InputStart(unittest.TestCase):
    """Build #17, boot of 02:50 on 20 Dec: the keyboard (input method) icon never reached the bar's tray, while the
    boots of 03:14 and 03:30 had it. fcitx5 now starts only once the tray's StatusNotifierWatcher is on the bus
    (gdbus wait, bounded), and starts anyway when there is no tray. Check on build #18, in each of 3 boots
    (vm/out pictures plus, over ssh as the desktop user, about a minute after login):
        gdbus call --session -d org.kde.StatusNotifierWatcher -o /StatusNotifierWatcher \
            -m org.freedesktop.DBus.Properties.Get org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems
    must list two items (Askaroo's and fcitx5's), the bar picture must show the keyboard icon left of Askaroo's,
    and `pgrep -a fcitx5` must show exactly one fcitx5."""

    def start_command(self):
        lua = read("hypr", "yutu-input.lua")
        code = "\n".join(line for line in lua.splitlines() if not line.lstrip().startswith("--"))   # no comments
        m = re.search(r'hl\.on\("hyprland\.start",\s*function\(\)(.*?)\bend\)', code, re.S)
        self.assertIsNotNone(m, "no hyprland.start handler in yutu-input.lua")
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
        return "".join(parts)

    def test_waits_for_the_tray_before_fcitx5(self):
        cmd = self.start_command()
        wait = re.search(r"gdbus wait --session --timeout (\d+) org\.kde\.StatusNotifierWatcher", cmd)
        self.assertIsNotNone(wait, cmd)
        self.assertLessEqual(int(wait.group(1)), 60, "a look without a bar must not hold back typing for long")
        start = cmd.find("fcitx5 -d")
        self.assertGreater(start, wait.end(), "fcitx5 must start after the wait")
        between = cmd[wait.end():start]
        self.assertIn(";", between)                       # fcitx5 starts even when the wait times out or fails
        self.assertNotIn("&&", between)
        self.assertEqual(cmd.count("fcitx5 -d"), 1)


if __name__ == "__main__":
    unittest.main()
