"""Pointer effects tests: the pure parts only (no GTK, no Hyprland).
Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import os
import random
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import pointerfx as F  # noqa: E402

LOOK = {"colors": {"accent": "#6E9BD1", "accent2": "#5FA37E", "accent3": "#B87333", "text": "#F4F1EA"},
        "performance": {"lite_desktop": False}}


def look_with(**pointer):
    d = dict(LOOK)
    d["pointer"] = pointer
    return d


class Settings(unittest.TestCase):
    def test_defaults_are_off(self):
        s = F.settings(LOOK)
        self.assertEqual((s["trail"], s["click"], s["size"], s["fps"]), ("off", "off", 1.0, 60))
        self.assertFalse(F.enabled(s))

    def test_bad_values_fall_back(self):
        s = F.settings(look_with(trail="rm -rf /", click=7, size=99, fps=144, color="$(x)"))
        self.assertEqual((s["trail"], s["click"], s["size"], s["fps"]), ("off", "off", 1.0, 60))
        self.assertEqual(s["rgba"], F.hex_rgba("#6E9BD1"))

    def test_good_values_and_colours(self):
        s = F.settings(look_with(trail="ink", click="ink-drop", size=2, fps=30, color="cinnabar"))
        self.assertEqual((s["trail"], s["click"], s["size"], s["fps"]), ("ink", "ink-drop", 2.0, 30))
        self.assertEqual(s["rgba"], F.hex_rgba("#D2452F"))
        self.assertEqual(F.settings(look_with(color="accent2"))["rgba"], F.hex_rgba("#5FA37E"))

    def test_lite_desktop_turns_everything_off(self):
        d = look_with(trail="comet", click="ripple")
        d["performance"] = {"lite_desktop": True}
        self.assertFalse(F.enabled(F.settings(d)))

    def test_not_a_look(self):
        self.assertFalse(F.enabled(F.settings(None)))
        self.assertFalse(F.enabled(F.settings({"pointer": "x"})))

    def test_schema_additions_shape(self):
        for key, (default, check, label) in F.SCHEMA_ADDITIONS.items():
            self.assertTrue(key.startswith("pointer."))
            self.assertTrue(check(default), key)
            self.assertTrue(label)
        self.assertFalse(F.SCHEMA_ADDITIONS["pointer.size"][1](True))
        self.assertFalse(F.SCHEMA_ADDITIONS["pointer.fps"][1](45.5))


class Lua(unittest.TestCase):
    def test_nothing_when_off(self):
        self.assertEqual(F.hyprland_lua(F.settings(LOOK)), "")

    def test_clicks_only(self):
        lua = F.hyprland_lua(F.settings(look_with(click="ripple")))
        self.assertIn('hl.bind("mouse:272", mmPointerClick(272), { non_consuming = true })', lua)
        self.assertIn('hl.bind("mouse:273", mmPointerClick(273), { non_consuming = true })', lua)
        self.assertIn('"moonmirror-pointer click %d %d %d"', lua)
        self.assertIn("no_anim = true", lua)
        self.assertNotIn("hl.timer", lua)

    def test_trail_only(self):
        lua = F.hyprland_lua(F.settings(look_with(trail="neon")))
        self.assertIn('hl.timer(', lua)
        self.assertIn('type = "repeat"', lua)
        self.assertIn('hl.dsp.event("moonmirror-pointer move")', lua)
        self.assertNotIn("hl.bind", lua)

    def test_lua_balanced(self):
        lua = F.hyprland_lua(F.settings(look_with(trail="ink", click="burst")))
        self.assertEqual(lua.count("("), lua.count(")"))
        self.assertEqual(lua.count("{"), lua.count("}"))
        words = re.findall(r"[A-Za-z_]+", lua)
        self.assertEqual(words.count("function") + words.count("if"), words.count("end"))


class Parsing(unittest.TestCase):
    def test_events(self):
        self.assertEqual(F.parse_event("custom>>moonmirror-pointer click 272 812 400\n"),
                         ("click", 272, 812, 400))
        self.assertEqual(F.parse_event("custom>>moonmirror-pointer click 273 -1920 5"),
                         ("click", 273, -1920, 5))
        self.assertEqual(F.parse_event("custom>>moonmirror-pointer move"), ("move",))
        self.assertEqual(F.parse_event("monitoradded>>DP-1"), ("monitors",))
        self.assertEqual(F.parse_event("configreloaded>>"), ("monitors",))

    def test_events_rejected(self):
        for line in ("custom>>someone-else move", "custom>>moonmirror-pointer click 999 1 2",
                     "custom>>moonmirror-pointer click 272 a b", "custom>>moonmirror-pointer click 272 1",
                     "custom>>moonmirror-pointer click 272 99999999 1", "openwindow>>a,b,c,d", "", "custom>>"):
            self.assertIsNone(F.parse_event(line), line)

    def test_cursorpos(self):
        self.assertEqual(F.parse_cursorpos("812, 400"), (812, 400))
        self.assertEqual(F.parse_cursorpos("-5, 3\n"), (-5, 3))
        for bad in (None, "", "ok", "1,", "1.5, 2", "unknown request"):
            self.assertIsNone(F.parse_cursorpos(bad))

    def test_monitors(self):
        mons = [{"name": "eDP-1", "x": 0, "y": 0, "width": 2560, "height": 1600, "scale": 1.6, "transform": 0},
                {"name": "DP-1", "x": 1600, "y": 0, "width": 1920, "height": 1080, "scale": 1, "transform": 1},
                {"name": "off", "x": 0, "y": 0, "width": 1, "height": 1, "scale": 1, "disabled": True},
                {"broken": True}]
        rects = F.monitor_rects(mons)
        self.assertEqual(rects, [("eDP-1", 0.0, 0.0, 1600.0, 1000.0), ("DP-1", 1600.0, 0.0, 1080.0, 1920.0)])
        self.assertEqual(F.locate(rects, 1700, 1500), ("DP-1", 100, 1500))
        self.assertEqual(F.locate(rects, 10, 10), ("eDP-1", 10, 10))
        self.assertIsNone(F.locate(rects, 10, 1500))
        self.assertEqual(F.monitor_rects("nope"), [])

    def test_request_path(self):
        env = {"HYPRLAND_INSTANCE_SIGNATURE": "abc", "XDG_RUNTIME_DIR": "/run/user/1000"}
        self.assertEqual(F.hypr_request_path(env), "/run/user/1000/hypr/abc/.socket.sock")
        self.assertIsNone(F.hypr_request_path({}))
        self.assertIsNone(F.hypr_request_path({"HYPRLAND_INSTANCE_SIGNATURE": "../x"}))
        self.assertIsNone(F.hypr_request(None, "cursorpos"))


class Gate(unittest.TestCase):
    def test_sleeps_until_woken(self):
        g = F.MotionGate()
        self.assertIsNone(g.feed((1, 1), 0.0))
        self.assertFalse(g.active)

    def test_moves_then_stops_after_half_a_second_still(self):
        g = F.MotionGate()
        g.wake(0.0)
        self.assertIsNone(g.feed((0, 0), 0.0))          # first sample: no line from an old spot
        self.assertEqual(g.feed((10, 0), 1 / 60), (0, 0))
        t = 1 / 60
        while g.active and t < 2:
            t += 1 / 60
            g.feed((10, 0), t)
        self.assertFalse(g.active)
        self.assertAlmostEqual(t, 1 / 60 + 0.5, delta=1 / 30)

    def test_lost_position_stops(self):
        g = F.MotionGate()
        g.wake(0.0)
        g.feed(None, 0.1)
        self.assertFalse(g.active)

    def test_frame_interval_capped(self):
        self.assertEqual(F.frame_interval_ms(60), 17)
        self.assertEqual(F.frame_interval_ms(30), 33)
        self.assertEqual(F.frame_interval_ms(240), 17)
        self.assertEqual(F.frame_interval_ms(1), 33)

    def test_needs_frames(self):
        g = F.MotionGate()
        self.assertFalse(F.needs_frames(g, []))
        self.assertTrue(F.needs_frames(g, [F.P("comet", 0, 0, 0, 1, 1)]))
        g.wake(0)
        self.assertTrue(F.needs_frames(g, []))


class Particles(unittest.TestCase):
    def run_until_gone(self, parts, start, limit=3.0):
        t = start
        while parts and t < start + limit:
            t += 1 / 60
            parts = F.step(parts, t, 1 / 60)
            for prim in F.shapes(parts, t, (1, 0, 0, 1)):
                col = prim[-1]
                self.assertTrue(all(0.0 <= c <= 1.0 for c in col), prim)
                self.assertTrue(all(v == v for v in prim[1:-1]), prim)      # no NaN
        return parts, t

    def test_every_trail_spawns_and_fades(self):
        for style in F.TRAILS[1:]:
            parts = F.trail_spawn(style, (0, 0), (60, 0), 0.0, 1 / 60, 1.0, random.Random(1))
            self.assertTrue(parts, style)
            self.assertTrue(F.shapes(parts, 0.0, (1, 0, 0, 1)), style)
            parts, t = self.run_until_gone(parts, 0.0)
            self.assertEqual(parts, [], style)
            self.assertLess(t, 1.2, style)

    def test_every_click_spawns_and_fades(self):
        for style in F.CLICKS[1:]:
            parts = F.click_spawn(style, 100, 100, 0.0, 1.0, random.Random(2))
            self.assertTrue(parts, style)
            parts, t = self.run_until_gone(parts, 0.0)
            self.assertEqual(parts, [], style)
            self.assertLess(t, 1.2, style)

    def test_off_spawns_nothing(self):
        self.assertEqual(F.trail_spawn("off", (0, 0), (9, 9), 0, 0.016, 1, random.Random()), [])
        self.assertEqual(F.click_spawn("off", 0, 0, 0, 1, random.Random()), [])

    def test_trail_fill_is_bounded(self):
        parts = F.trail_spawn("neon", (0, 0), (300, 0), 0.0, 1 / 60, 1.0, random.Random())
        self.assertLessEqual(len(parts), F.MAX_DABS)
        self.assertEqual((parts[-1].x, parts[-1].y), (300, 0))
        jump = F.trail_spawn("neon", (0, 0), (3000, 0), 0.0, 1 / 60, 1.0, random.Random())
        self.assertEqual(len(jump), 1)          # a jump across screens is not drawn as a line

    def test_ink_brush_thins_when_fast(self):
        slow = F.trail_spawn("ink", (0, 0), (5, 0), 0.0, 1 / 60, 1.0, random.Random())
        fast = F.trail_spawn("ink", (0, 0), (60, 0), 0.0, 1 / 60, 1.0, random.Random())
        self.assertGreater(slow[0].size, fast[0].size)
        self.assertGreaterEqual(fast[0].size, 2.0)

    def test_embers_rise(self):
        parts = F.trail_spawn("ember", (0, 0), (1, 0), 0.0, 1 / 60, 1.0, random.Random(3))
        y0 = parts[0].y
        F.step(parts, 0.3, 0.3)
        self.assertLess(parts[0].y, y0)

    def test_burst_flies_out_and_slows(self):
        parts = F.click_spawn("burst", 0, 0, 0.0, 1.0, random.Random(4))
        v0 = abs(parts[0].vx) + abs(parts[0].vy)
        F.step(parts, 0.1, 0.1)
        self.assertGreater(abs(parts[0].x) + abs(parts[0].y), 10)
        self.assertLess(abs(parts[0].vx) + abs(parts[0].vy), v0)

    def test_ripple_second_ring_waits(self):
        parts = F.click_spawn("ripple", 0, 0, 0.0, 1.0, random.Random())
        self.assertEqual(len(F.shapes(parts, 0.01, (1, 1, 1, 1))), 1)
        self.assertEqual(len(F.shapes(parts, 0.2, (1, 1, 1, 1))), 2)

    def test_ring_grows_and_fades(self):
        parts = F.click_spawn("shockwave", 0, 0, 0.0, 1.0, random.Random())
        early = [s for s in F.shapes(parts, 0.02, (1, 1, 1, 1)) if s[0] == "ring"][0]
        late = [s for s in F.shapes(parts, 0.3, (1, 1, 1, 1)) if s[0] == "ring"][0]
        self.assertGreater(late[3], early[3])
        self.assertLess(late[5][3], early[5][3])

    def test_cap(self):
        parts = []
        for i in range(40):
            F.add_capped(parts, F.click_spawn("burst", i, 0, i, 1.0, random.Random(i)))
        self.assertEqual(len(parts), F.MAX_PARTICLES)
        self.assertEqual(parts[-1].born, 39)        # the newest are kept

    def test_curves(self):
        self.assertEqual(F.ease_out(0), 0.0)
        self.assertEqual(F.ease_out(1), 1.0)
        self.assertEqual(F.ease_out(5), 1.0)
        self.assertEqual(F.fade(0), 1.0)
        self.assertEqual(F.fade(1), 0.0)
        self.assertEqual(F.fade(-1), 1.0)
        self.assertEqual(F.lerp_rgba((0, 0, 0, 1), (1, 1, 1, 1), 0.5), (0.5, 0.5, 0.5, 1.0))

    def test_split_by_monitor(self):
        rects = [("A", 0.0, 0.0, 1000.0, 800.0), ("B", 1000.0, 0.0, 1000.0, 800.0)]
        prims = [("dot", 500, 400, 3, (1, 1, 1, 1)), ("ring", 1500, 10, 5, 1, (1, 1, 1, 1)),
                 ("dot", 990, 10, 3, (1, 1, 1, 1))]
        out = F.split_by_monitor(prims, rects)
        self.assertEqual(out["A"][0], ("dot", 500, 400, 3, (1, 1, 1, 1)))
        self.assertIn(("ring", 500, 10, 5, 1, (1, 1, 1, 1)), out["B"])
        self.assertIn(("dot", -10, 10, 3, (1, 1, 1, 1)), out["B"])     # near the seam: on both
        self.assertEqual(len(out["A"]), 2)


if __name__ == "__main__":
    unittest.main()
