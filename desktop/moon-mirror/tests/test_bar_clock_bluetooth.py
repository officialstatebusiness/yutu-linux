"""The bar's clock and Bluetooth items (render._module_conf): build #12 click test, pictures 25 and 30.

- Every Bluetooth state Waybar knows has plain words in its tooltip, never the raw state name
  ("Bluetooth no-controller" showed in picture 25), and keeps the icon.
- The clock's calendar tooltip names Yutu's fonts instead of the generic <tt> (picture 30): the month title in
  the interface font, the space-padded grid in Yutu's fixed-width font so its columns stay in line.
"""

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import look as L  # noqa: E402
from moonmirror import render as R  # noqa: E402

STATES = ("on", "off", "disabled", "no-controller", "connected")


class BluetoothWords(unittest.TestCase):
    def setUp(self):
        self.conf = R._module_conf("bluetooth", R.effective(L.defaults()))

    def test_every_state_has_an_icon_and_words(self):
        for st in STATES:
            self.assertTrue(self.conf.get("format-" + st), st)
            words = self.conf.get("tooltip-format-" + st)
            self.assertTrue(words, st)
            self.assertNotIn("{status}", words)
            self.assertNotIn("no-controller", words)

    def test_no_raw_status_anywhere(self):
        for key, value in self.conf.items():
            if key.startswith("tooltip"):
                self.assertNotIn("{status}", value, key)

    def test_plain_words(self):
        # No adapter answers while it starts or has failed too, so the bar does not say that there is none.
        self.assertEqual(self.conf["tooltip-format-no-controller"], "Bluetooth is not available. Click to see why")
        self.assertIn("off", self.conf["tooltip-format-off"])
        self.assertIn("{device_alias}", self.conf["tooltip-format-connected"])
        self.assertIn("yutu-bar-open bluetooth", self.conf["on-click"])

    def test_the_words_say_what_the_click_does(self):
        # The click opens the page; it switches nothing.
        for key, value in self.conf.items():
            if key.startswith("tooltip"):
                self.assertNotIn("turn it on", value, key)
        for st in ("off", "disabled"):
            self.assertTrue(self.conf["tooltip-format-" + st].endswith(". Click for Bluetooth settings"), st)


class ClockCalendar(unittest.TestCase):
    """Waybar pads the calendar grid with plain spaces, so the grid needs a font whose space is as wide as a
    digit: Yutu's own fixed-width font by name (not the generic <tt>); the month title in the interface font."""

    def setUp(self):
        self.eff = R.effective(L.defaults())
        self.conf = R._module_conf("clock", self.eff)
        self.fonts = L.defaults()["fonts"] if isinstance(L.defaults().get("fonts"), dict) else {}

    def test_no_generic_tt(self):
        tip = self.conf["tooltip-format"]
        self.assertNotIn("<tt>", tip)
        self.assertIn("{calendar}", tip)

    def test_grid_in_yutus_fixed_width_font(self):
        tip = self.conf["tooltip-format"]
        m = re.search(r"font_family='([^']*)'", tip)
        self.assertTrue(m)
        self.assertTrue(m.group(1).startswith(self.fonts.get("mono", "Sarasa Mono SC")), m.group(1))
        self.assertIn("font_features='tnum'", tip)

    def test_title_in_interface_font(self):
        months = self.conf["calendar"]["format"]["months"]
        m = re.search(r"font_family='([^']*)'", months)
        self.assertTrue(m)
        self.assertTrue(m.group(1).startswith(self.fonts.get("ui", "Inter")), m.group(1))
        self.assertIn("<b>{}</b>", months)

    def test_font_name_is_escaped(self):
        import copy
        look = copy.deepcopy(L.defaults())
        if not isinstance(look.get("fonts"), dict):
            self.skipTest("look has no fonts table")
        look["fonts"]["ui"] = "Tea & <Moon>'s"
        look["fonts"]["mono"] = "Ink & 'Brush'"
        conf = R._module_conf("clock", R.effective(look))
        self.assertIn("Tea &amp; &lt;Moon&gt;&apos;s", conf["calendar"]["format"]["months"])
        self.assertIn("Ink &amp; &apos;Brush&apos;", conf["tooltip-format"])

    def test_today_marked(self):
        self.assertIn("<b>{}</b>", self.conf["calendar"]["format"]["today"])

    def test_two_short_lines_on_a_side_bar(self):
        # look-ember-tea.png: one line of date and time made a 44 px bar 147 px wide.
        for side in ("left", "right"):
            look = L.defaults()
            look["bar"]["position"] = side
            conf = R._module_conf("clock", R.effective(look))
            self.assertEqual(conf["format"], "{:%H\n%M}")
            self.assertEqual(conf["format-alt"], "{:%d\n<small>%b</small>}")           # a click never makes the bar wide either
            self.assertIn("{:%A %d %B %Y}", conf["tooltip-format"])      # the date is in the hover text
            self.assertIn("{calendar}", conf["tooltip-format"])
            look["bar"]["clock_24h"] = False
            conf = R._module_conf("clock", R.effective(look))
            self.assertEqual(conf["format"], "{:%I\n%M}")
            self.assertIn("%p", conf["tooltip-format"])                  # morning or afternoon is still told


if __name__ == "__main__":
    unittest.main()
