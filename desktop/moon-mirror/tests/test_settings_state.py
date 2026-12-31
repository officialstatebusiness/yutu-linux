"""What the settings window remembers (settings_state.py) and its small number helpers (app.py), no GTK.
The camera switches belong to the owner: undo, looks and stale copies never turn the camera on.
Run: cd desktop/moon-mirror && python3 -m unittest discover -s tests"""

import itertools
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import app as APP  # noqa: E402  (no GTK import at module level)
from moonmirror import look as L  # noqa: E402
from moonmirror import settings_spec as S  # noqa: E402
from moonmirror import settings_state as ST  # noqa: E402


def with_switches(gaze=False, privacy=False):
    look = L.defaults()
    look["gaze"]["enabled"] = gaze
    look["privacy"]["enabled"] = privacy
    return look


class CameraSwitchesForSave(unittest.TestCase):
    def test_every_case_for_both_switches(self):
        for key in L.CAMERA_SWITCHES:
            for mine, last, disk in itertools.product((False, True), repeat=3):
                look, on_disk = L.defaults(), L.defaults()
                L.set_key(look, key, mine)
                L.set_key(on_disk, key, disk)
                saved = ST.camera_switches_for_save(look, on_disk, {key: last})
                # The window did not touch it since its last save and the disk changed: the disk wins.
                want = disk if (mine == last and disk != last) else mine
                self.assertEqual(saved[key], want, (key, mine, last, disk))
                self.assertEqual(L.get_key(look, key), want)

    def test_eye_click_turns_both_off_and_the_window_keeps_that(self):
        window = with_switches(gaze=True, privacy=True)
        disk = with_switches(False, False)                 # gaze.switch_off writes both off
        saved = ST.camera_switches_for_save(window, disk, {"gaze.enabled": True, "privacy.enabled": True})
        self.assertEqual(saved, {"gaze.enabled": False, "privacy.enabled": False})

    def test_old_wrapper_still_answers_for_the_wallpaper_switch(self):
        window = with_switches(gaze=True, privacy=True)
        self.assertFalse(APP.camera_switch_for_save(window, with_switches(False, True), True))
        self.assertTrue(window["privacy"]["enabled"])       # untouched by the wallpaper-only wrapper


class SharedFile(unittest.TestCase):
    """look.json has other writers: the panic key, the quick panel, the bar."""

    def test_only_what_changed_here_is_written(self):
        base, look = L.defaults(), L.defaults()
        self.assertEqual(ST.unsaved(look, base), {})
        look["bar"]["height"] = 40
        look["performance"]["drop"] = ["blur"]
        self.assertEqual(ST.unsaved(look, base), {"bar.height": 40, "performance.drop": ["blur"]})

    def test_every_case_of_a_change_from_elsewhere(self):
        for mine, start, disk in itertools.product((32, 40, 50), repeat=3):
            look, base, fresh, first = L.defaults(), L.defaults(), L.defaults(), L.defaults()
            look["bar"]["height"], first["bar"]["height"], fresh["bar"]["height"] = mine, start, disk     # base: 32
            moved = ST.take_over(look, base, fresh, first)
            took = mine == 32 and disk != 32
            self.assertEqual(moved, ["bar.height"] if took else [], (mine, start, disk))
            self.assertEqual(look["bar"]["height"], disk if took else mine)
            # An undo leaves what somebody else did alone, unless this window had changed the setting before.
            self.assertEqual(first["bar"]["height"], disk if took and start == 32 else start)

    def test_a_file_that_cannot_be_read_is_told_from_no_file(self):
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "look.json")
            self.assertTrue(ST.readable(path))                       # no file yet: the standard look
            for text, good in (("{}", True), ('{"bar": ', False), ("[]", False), ("", False)):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(ST.readable(path), good, text)
        finally:
            shutil.rmtree(tmp)


class System(object):
    """The dock on the screen, as apply.py answers for it."""

    def __init__(self):
        self.dock, self.broken = {"enabled": True, "icon_size": 56}, False

    def dock_settings(self):
        return dict(self.dock)

    def set_dock(self, **values):
        if self.broken:
            raise OSError("read-only")
        self.dock.update(values)


class ElsewhereRows(unittest.TestCase):
    def test_the_dock_is_read_and_written_where_it_lives(self):
        system = System()
        e = ST.Elsewhere(system)
        e.read_dock()
        self.assertEqual(e.values, {"dock.enabled": True, "dock.icon_size": 56})
        e.set("dock.icon_size", 64)
        e.set("dock.icon_size", 72)
        self.assertEqual(system.dock["icon_size"], 56)              # not before the window writes
        system.dock["enabled"] = False
        e.read_dock()                                               # what waits is not overwritten by reading
        self.assertEqual(e.values, {"dock.enabled": False, "dock.icon_size": 72})
        self.assertEqual(e.write_dock(), {})
        self.assertEqual(system.dock, {"enabled": False, "icon_size": 72})
        self.assertEqual(e.changed(), {"dock.icon_size": 56})       # the value from before the first change
        system.broken = True
        e.set("dock.enabled", True)
        self.assertEqual(e.write_dock(), {"dock.enabled": True})
        self.assertFalse(e.values["dock.enabled"])                  # shown as it is

    def test_askaroo_is_asked_told_and_undone(self):
        e = ST.Elsewhere(System())
        e.heard(True)
        e.set("askaroo.enabled", False)
        e.heard(True)                                               # an answer from before the click
        self.assertFalse(e.values["askaroo.enabled"])
        self.assertEqual(e.write_dock(), {})
        self.assertIs(e.take_askaroo(), False)
        self.assertIsNone(e.take_askaroo())
        self.assertEqual(e.changed(), {"askaroo.enabled": True})
        e.heard(None)                                               # gone: nothing to undo
        self.assertEqual(e.changed(), {})

    def test_over_shows_the_real_state_without_touching_the_look(self):
        look = L.defaults()
        e = ST.Elsewhere(System())
        e.read_dock()
        e.heard(False)
        shown = e.over(look)
        self.assertEqual((shown["dock"]["enabled"], shown["dock"]["icon_size"], shown["askaroo"]["enabled"]),
                         (True, 56, False))
        self.assertEqual(look, L.defaults())
        e.heard(None)
        self.assertFalse(e.over(look)["askaroo"]["enabled"])         # not installed, or no answer: he is not there
        self.assertTrue(look["askaroo"]["enabled"])


class SessionUndo(unittest.TestCase):
    def test_changed_and_undo_all(self):
        start = L.defaults()
        sess = ST.Session(start)
        look = L.clean(start)
        self.assertFalse(sess.has_changes(look))
        look["windows"]["rounding"] = 30
        look["bar"]["position"] = "bottom"
        self.assertEqual(sorted(sess.changed(look)), ["bar.position", "windows.rounding"])
        back = sess.undo_all(look)
        self.assertEqual(back["windows"]["rounding"], start["windows"]["rounding"])
        self.assertFalse(sess.has_changes(back))
        start["windows"]["rounding"] = 1                     # the session kept its own copy
        self.assertEqual(sess.start["windows"]["rounding"], L.defaults()["windows"]["rounding"])

    def test_undo_never_turns_the_camera_on_or_privacy_off(self):
        sess = ST.Session(with_switches(gaze=True, privacy=True))
        now = with_switches(gaze=False, privacy=False)        # switched off in the window, or by the eye
        back = sess.undo_all(now)
        self.assertFalse(back["gaze"]["enabled"])
        self.assertFalse(back["privacy"]["enabled"])
        sess = ST.Session(with_switches(False, False))
        now = with_switches(gaze=False, privacy=True)                   # privacy turned on in the window
        self.assertEqual(sess.changed(now), [])                         # an undo leaves it, so it does not count
        self.assertTrue(sess.camera_moved(now))
        back = sess.undo_all(now)
        self.assertTrue(back["privacy"]["enabled"])
        self.assertFalse(sess.camera_moved(with_switches(False, False)))

    def test_the_camera_during_games_counts_like_a_camera_switch(self):
        for start, now in ((False, True), (True, False)):
            first, look = with_switches(privacy=True), with_switches(privacy=True)
            first["privacy"]["in_games"], look["privacy"]["in_games"] = start, now
            sess = ST.Session(first)
            self.assertEqual(sess.changed(look), [], now)                # an undo leaves it, so it does not count
            self.assertFalse(sess.has_changes(look))
            self.assertTrue(sess.camera_moved(look))                     # and the message says that it stays
            self.assertIs(sess.undo_all(look)["privacy"]["in_games"], now)
            self.assertFalse(sess.camera_moved(first))

    def test_per_row_revert(self):
        sess = ST.Session(L.defaults())
        look = L.defaults()
        look["windows"]["rounding"] = 3
        look["gaze"]["enabled"] = True
        self.assertTrue(sess.can_revert("windows.rounding", look))
        self.assertFalse(sess.can_revert("bar.height", look))             # not changed
        self.assertFalse(sess.can_revert("gaze.enabled", look))           # camera: only its own switch
        self.assertEqual(sess.revert_key(look, "windows.rounding"), L.defaults()["windows"]["rounding"])
        with self.assertRaises(KeyError):
            sess.revert_key(look, "gaze.enabled")
        self.assertTrue(look["gaze"]["enabled"])

    def test_an_effect_that_shows_nothing_has_no_undo_arrow(self):
        start = L.defaults()
        start["screen_fx"]["grain"] = 0.4                            # remembered, but the effects are Off: shows 0
        sess, look = ST.Session(start), L.clean(start)
        look["screen_fx"]["grain"] = 0.0
        self.assertFalse(sess.can_revert("screen_fx.grain", look))
        look["screen_fx"].update(enabled=True, grain=0.4)
        self.assertTrue(sess.can_revert("screen_fx.grain", look))

    def test_rebase(self):
        sess = ST.Session(L.defaults())
        look = L.defaults()
        look["bar"]["height"] = 40
        sess.rebase(look)
        self.assertFalse(sess.has_changes(look))

    def test_risky_keys(self):
        for key in ST.RISKY:
            self.assertIn(key, L.SCHEMA)
            self.assertNotIn(S.control_for(key, S.find_row(key)[2]), ("slider", "spin"), key)
        self.assertTrue(ST.is_risky("bar.position"))
        self.assertFalse(ST.is_risky("bar.height"))


class NumberHelpers(unittest.TestCase):
    def row(self, key):
        return S.find_row(key)[2]

    def test_percent_rows(self):
        r = self.row("bar.opacity")
        self.assertEqual(APP.slider_range(r)[:2], (0, 100))
        self.assertEqual(APP.format_value(r, 0.92), "92%")
        self.assertEqual(APP.from_display(r, 92), 0.92)
        r = self.row("pointer.size")
        self.assertEqual(APP.slider_range(r)[:2], (50, 200))

    def test_pixels_and_digits(self):
        r = self.row("windows.rounding")
        self.assertEqual(APP.slider_range(r), (0, 40, 1, 0))
        self.assertEqual(APP.format_value(r, 12), "12 px")
        self.assertEqual(APP.from_display(r, 12.4), 12)
        self.assertIsInstance(APP.from_display(r, 12.4), int)
        r = self.row("windows.rounding_power")
        lo, hi, step, digits = APP.slider_range(r)
        self.assertEqual((lo, hi, digits), (1.0, 10.0, 1))
        self.assertAlmostEqual(step, 0.1)
        self.assertEqual(APP.format_value(r, 2.0), "Round")         # on a mark: its name
        self.assertEqual(APP.format_value(r, 4.0), "Squircle")
        self.assertEqual(APP.format_value(r, 2.5), "2.5")
        self.assertEqual(APP.format_value(self.row("fonts.size"), 11), "Default")
        self.assertEqual(APP.format_value(self.row("animations.speed"), 1.5), "1.50x")
        self.assertEqual(APP.format_value(self.row("gaze.fov"), 70), "70°")

    def test_every_slider_value_round_trips(self):
        for pid in S.PAGE_IDS:
            for r in S.rows_of(pid):
                if S.control_for(r.key, r) not in ("slider", "spin"):
                    continue
                lo, hi, step, _digits = APP.slider_range(r)
                self.assertLess(lo, hi, r.key)
                for shown in (lo, hi, APP.to_display(r, L.SCHEMA[r.key][0])):
                    v = APP.from_display(r, shown)
                    self.assertTrue(L.check_value(r.key, v) or APP.nearest_allowed(r.key, v) is not None,
                                    (r.key, shown, v))

    def test_nearest_allowed(self):
        self.assertEqual(APP.nearest_allowed("privacy.away_seconds", 0), 0)
        self.assertEqual(APP.nearest_allowed("privacy.away_seconds", 3), 5)
        self.assertEqual(APP.nearest_allowed("privacy.away_seconds", 900), 600)
        self.assertEqual(APP.nearest_allowed("privacy.lock_seconds", 2), 10)
        self.assertEqual(APP.nearest_allowed("bar.height", 30), 30)
        self.assertIsNone(APP.nearest_allowed("bar.position", "middle"))

    def test_lists_and_places(self):
        self.assertEqual(APP.move_item(["a", "b", "c"], 0, 1), ["b", "a", "c"])
        self.assertEqual(APP.move_item(["a", "b"], 1, 1), ["a", "b"])
        self.assertEqual(APP.move_item(["a"], 5, -1), ["a"])
        look = L.defaults()
        look["bar"].update(left=["yutu", "spacer"], center=[], right=["audio", "network"])
        can = APP.addable_items("bar.right", look)
        self.assertNotIn("audio", can)
        self.assertNotIn("yutu", can)                       # on the other side already
        self.assertNotIn("gaze", can)                       # the eye is placed by render.py, never by hand
        self.assertNotIn("notify", can)                     # so are the items that always show
        self.assertIn("clock", can)
        self.assertIn("spacer", can)                        # a space may be on every side
        for position in ("top", "bottom", "left", "right"):  # no room for the window title on a side bar
            look["bar"]["position"] = position
            self.assertEqual("window" in APP.addable_items("bar.right", look), position in ("top", "bottom"), position)
        look["bar"]["right"] = ["spacer"] * 12
        self.assertEqual(APP.addable_items("bar.right", look), [])          # look.py takes no more
        self.assertEqual(APP.locked_items("bar.right", look), list(APP.R.ALWAYS_RIGHT))
        self.assertEqual(APP.locked_items("bar.left", look), [])

    def test_names_people_can_read(self):
        self.assertEqual(APP.file_subtitle(""), "None")
        self.assertEqual(APP.file_subtitle("/a/b/sky.png"), "Sky")
        self.assertEqual(APP.file_subtitle("/a/full-moon-karst_night.v2.png"), "Full moon karst night.v2")
        self.assertEqual(APP.file_subtitle("/a/--.png"), "--.png")
        for value, name in (("#3FA77A", "Green"), ("#4F8FD6", "Blue"), ("#8C6BD6", "Purple"), ("#D2803A", "Orange"),
                            ("#C8505A", "Red"), ("#2FA3B3", "Teal"), ("#7C8A99", "Grey"), ("#0E1420", "Dark blue"),
                            ("#FFFFFF", "White"), ("#000000", "Black"), ("#C9CED633", "Light grey")):
            self.assertEqual(APP.colour_name(value), name, value)
        self.assertEqual(APP.numbered(["Blue", "Green", "Blue"]), ["Blue", "Green", "Blue 2"])

    def test_theme_names_come_from_the_theme(self):
        tmp = tempfile.mkdtemp()
        try:
            for folder, name in (("Soft_Light", "Soft Light arrows"), ("one", "Same"), ("two", "Same")):
                os.makedirs(os.path.join(tmp, folder))
                with open(os.path.join(tmp, folder, "index.theme"), "w", encoding="utf-8") as f:
                    f.write("[Icon Theme]\nName[de]=Anders\nName=%s\nInherits=x\n" % name)
            got = APP.theme_names("cursor.theme", ["Soft_Light", "one", "two", "not-there"], [tmp])
            self.assertEqual(got, ["Soft Light arrows", "One", "Two", "Not there"])
        finally:
            shutil.rmtree(tmp)

    def test_the_question_before_a_look_names_six(self):
        keys = ["bar.position", "bar.height"]
        self.assertEqual(APP.keep_question("Ink Wash", keys),
                         "Ink Wash would replace what you changed yourself: Bar position, Bar thickness.")
        many = [k for k in L.SCHEMA if k.startswith("windows.")][:9]
        text = APP.keep_question("Ink Wash", many)
        self.assertTrue(text.endswith(" and 3 more."), text)
        self.assertEqual(sum(S.full_label(k) in text for k in many), 6)

    def test_preview_never_under_askaroo(self):
        look = L.defaults()
        self.assertEqual(look["askaroo"]["corner"], "bottom-right")
        self.assertEqual(APP.preview_side(look), "top")
        look["askaroo"]["corner"] = "top-left"
        self.assertEqual(APP.preview_side(look), "bottom")
        look["askaroo"]["enabled"] = False
        self.assertEqual(APP.preview_side(look), "top")


if __name__ == "__main__":
    unittest.main()
