"""Screen maths of the game menu (design 3.1, 6.2; 12.1 rows "Layout" and "Imports"). No GTK, no files.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_layout.py"
"""

import ast
import importlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)

from moonterrace import layout as L  # noqa: E402
from moonterrace import model as M  # noqa: E402

SIZES = ((1920, 1080), (1280, 800), (1366, 768), (2560, 1440), (3440, 1440))
DEPTHS = (M.DEPTH_DEEP, M.DEPTH_GENTLE, M.DEPTH_FLAT)
GTK_NAMES = ("gi", "gi.repository", "cairo", "Gtk", "GLib", "Gsk", "Gdk")


def boxes(m, row, depth, focused, tilt_for=None):
    """[(place, (left, top, right, bottom))] for every place of a row."""
    out = []
    for p in L.places(m, row, depth, focused):
        out.append((p, L.drawn_box(m, p, tilt_for(p) if tilt_for else None)))
    return out


class EveryScreenSize(unittest.TestCase):
    """The checks of 12.1 "Layout" at the five screen sizes, for Deep, Gentle and Flat."""

    def test_text_never_under_14_px(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for px in (m.title_px, m.info_px, m.hint_px) + tuple(r.name_px for r in m.rows):
                self.assertGreaterEqual(px, 14, (w, h))
            # the title box holds its text
            self.assertGreaterEqual(m.title.h, m.title_px)
            self.assertGreaterEqual(m.info.h, m.info_px)

    def test_larger_words_for_the_largest_text_size(self):
        self.assertEqual([L.text_factor(v) for v in (None, "x", True, float("nan"), 0, 9, 11, 400)],
                         [1.0] * 7 + [L.MAX_TEXT])
        self.assertTrue(1.0 < L.text_factor(13) < L.MAX_TEXT)
        for w, h in SIZES:
            a, b = L.metrics(w, h), L.metrics(w, h, text=L.MAX_TEXT)
            self.assertEqual((a.text, b.text), (1.0, L.MAX_TEXT))
            self.assertEqual(a, L.metrics(w, h, text=0.5)._replace(text=1.0))
            for name in ("info_px", "hint_px"):
                self.assertGreater(getattr(b, name), getattr(a, name), (w, h, name))
            self.assertGreater(b.rows[1].name_px, a.rows[1].name_px)
            self.assertGreaterEqual(b.title_px, a.title_px)
            self.assertGreaterEqual(b.sheet_row_h, a.sheet_row_h)
            self.assertLessEqual(b.hint_px * L.LINE_HEIGHT, b.hint.h, (w, h))

    def test_fixed_parts_inside_the_screen_and_its_margins(self):
        for (w, h), text in [(s, t) for s in SIZES for t in (1.0, L.MAX_TEXT)]:
            m = L.metrics(w, h, text=text)
            for r in (m.status, m.title, m.info, m.free_band, m.hint):
                self.assertGreaterEqual(r.x, 0)
                self.assertGreaterEqual(r.y, 0)
                self.assertLessEqual(r.x + r.w, w, (w, h, r))
                self.assertLessEqual(r.y + r.h, h, (w, h, r))
                self.assertGreater(r.h, 0, (w, h, r))
            for r in (m.title, m.info):
                self.assertEqual(r.x, m.margin)
                self.assertEqual(r.x + r.w, w - m.margin)
            self.assertEqual(m.status.y, 0)
            self.assertEqual(m.hint.y + m.hint.h, h)
            self.assertEqual(m.axis_x, w // 2)
            # top to bottom: status, title, info, Play row, Play terrace, Apps row, Apps terrace, free band, hints
            play, apps = m.rows
            self.assertLessEqual(m.status.y + m.status.h, m.title.y, (w, h))
            self.assertLess(m.title.y + m.title.h, m.info.y + 1)
            self.assertLessEqual(m.info.y + m.info.h, play.lift_top)
            self.assertLessEqual(play.rest_bottom, play.terrace_y)
            self.assertLess(play.terrace_y, apps.lift_top)
            self.assertLessEqual(apps.rest_bottom, apps.terrace_y)
            self.assertLessEqual(apps.terrace_y, m.free_band.y)
            self.assertEqual(m.free_band.y + m.free_band.h, m.hint.y)

    def test_tiles_inside_the_screen(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            top = m.status.y + m.status.h
            bottom = m.hint.y
            room = min(m.axis_x, w - m.axis_x)
            for depth in DEPTHS:
                for row in (0, 1):
                    whole, half = L.row_reach(m, row, depth)
                    self.assertGreaterEqual(whole, m.rows[row].whole)
                    self.assertLessEqual(half, m.rows[row].half)
                    for focused in (False, True):
                        n_whole = 0
                        for p, (x0, y0, x1, y1) in boxes(m, row, depth, focused,
                                                         lambda p: L.pointer_tilt(p, p.x, p.y, depth)):
                            self.assertGreaterEqual(y0, top, (w, h, depth, p))
                            self.assertLessEqual(y1, bottom, (w, h, depth, p))
                            # every drawn place shows at least part of itself
                            self.assertLess(m.axis_x - room, x1)
                            self.assertGreater(m.axis_x + room, x0)
                        for p, (x0, y0, x1, y1) in boxes(m, row, depth, focused):
                            if x0 >= -0.5 and x1 <= w + 0.5:
                                n_whole += 1
                        self.assertGreaterEqual(n_whole, m.rows[row].whole, (w, h, depth, row))
                    # one place further out than `half` is off the screen (unless the widget pool caps it)
                    if m.rows[row].half < L.MAX_HALF:
                        p = L.place_at(m, row, depth, m.rows[row].half + 1, False)
                        self.assertGreaterEqual(L.drawn_box(m, p)[0], w - 0.5, (w, h, depth, row))

    def test_drawn_gaps_and_no_overlap(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            rest = 32 * m.u
            beside = 12 * m.u
            for depth in DEPTHS:
                for row in (0, 1):
                    for focused in (False, True):
                        bs = boxes(m, row, depth, focused)
                        for (pa, a), (pb, b) in zip(bs, bs[1:]):
                            gap = b[0] - a[2]
                            if pa.lifted or pb.lifted:
                                self.assertGreaterEqual(gap, beside - 1.0, (w, h, depth, pa.offset))
                            else:
                                self.assertAlmostEqual(gap, rest, delta=1.0, msg=(w, h, depth, pa.offset))
                            self.assertGreater(gap, 0)

    def test_pointer_lift_keeps_the_12u_gap(self):
        tilted = 0
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in DEPTHS:
                for row in (0, 1):
                    for focused in (False, True):
                        bs = boxes(m, row, depth, focused)
                        for i, (p, _b) in enumerate(bs):
                            for px, py in ((p.x + p.w, p.y), (p.x, p.y), (p.x + p.w, p.y + p.h), (p.x, p.y + p.h)):
                                t = L.pointer_tilt(p, px, py, depth, m)
                                tilted += abs(t.ry) > 1.0
                                hovered = L.drawn_box(m, p, t)
                                if i > 0:
                                    self.assertGreaterEqual(hovered[0] - bs[i - 1][1][2], 12 * m.u - 1.0,
                                                            (w, h, depth, p.offset, t))
                                if i + 1 < len(bs):
                                    self.assertGreaterEqual(bs[i + 1][1][0] - hovered[2], 12 * m.u - 1.0,
                                                            (w, h, depth, p.offset, t))
        self.assertGreater(tilted, 100)          # the guard holds tiles back, it does not stop tilting

    def test_pointer_tilt_leans_toward_the_cursor_on_the_drawn_tile(self):
        """4.2: the tile tilts toward the cursor. Measured on the tile as drawn, so a pointer right of the drawn
        centre never tilts a tile away from it, off the axis included."""
        checked = 0
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in (M.DEPTH_DEEP, M.DEPTH_GENTLE):
                for row in (0, 1):
                    for p in L.places(m, row, depth, False):
                        b = L.drawn_box(m, p)
                        cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
                        hw, hh = (b[2] - b[0]) / 2.0, (b[3] - b[1]) / 2.0
                        mid = L.pointer_tilt(p, cx, cy, depth, m)
                        self.assertAlmostEqual(mid.ry, 0.0, places=6, msg=(w, h, depth, row, p.offset))
                        self.assertAlmostEqual(mid.rx, 0.0, places=6, msg=(w, h, depth, row, p.offset))
                        right = L.pointer_tilt(p, cx + 0.2 * hw, cy, depth, m)
                        left = L.pointer_tilt(p, cx - 0.2 * hw, cy, depth, m)
                        below = L.pointer_tilt(p, cx, cy + 0.2 * hh, depth, m)
                        self.assertGreaterEqual(right.ry, 0.0, (w, h, depth, row, p.offset, right))
                        self.assertLessEqual(left.ry, 0.0, (w, h, depth, row, p.offset, left))
                        self.assertAlmostEqual(below.rx, 0.2 * M.MAX_TILT_DEG, places=6)
                        checked += 1
        self.assertGreater(checked, 50)
        # the case that leaned the wrong way: Deep, 1080p, Play, offset 3 (drawn centre ~1729, resting 1766)
        m = L.metrics(1920, 1080)
        p = L.place_at(m, 0, M.DEPTH_DEEP, 3, False)
        b = L.drawn_box(m, p)
        cx = (b[0] + b[2]) / 2.0
        self.assertLess(cx, p.x + p.w / 2.0 - 20)
        t = L.pointer_tilt(p, cx + 0.2 * (b[2] - b[0]) / 2.0, (b[1] + b[3]) / 2.0, M.DEPTH_DEEP, m)
        self.assertAlmostEqual(t.ry, 0.2 * M.MAX_TILT_DEG, delta=0.05)

    def test_rows_never_overlap(self):
        def tilt_any(depth):
            return lambda p: L.pointer_tilt(p, p.x + p.w, p.y + p.h, depth)
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in DEPTHS:
                play_low = max(b[3] for f in (False, True) for t in (None, tilt_any(depth))
                               for _p, b in boxes(m, 0, depth, f, t))
                apps_high = min(b[1] for f in (False, True)
                                for t in (None, lambda p: L.pointer_tilt(p, p.x, p.y, depth))
                                for _p, b in boxes(m, 1, depth, f, t))
                self.assertLess(play_low, apps_high, (w, h, depth))

    def test_no_turn_over_12_and_no_tilt_over_6(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in DEPTHS:
                for row in (0, 1):
                    for off in range(-L.MAX_OFFSET, L.MAX_OFFSET + 1, 7):
                        p = L.place_at(m, row, depth, off, False)
                        self.assertLessEqual(abs(p.turn), 12.0)
                        for px, py in ((p.x - 5000, p.y - 5000), (p.x + 5000, p.y + 5000), (p.x, p.y)):
                            t = L.pointer_tilt(p, px, py, depth)
                            self.assertLessEqual(abs(t.rx), 6.0)
                            self.assertLessEqual(abs(t.ry), 6.0)
                            self.assertLessEqual(abs(p.turn + t.ry), 12.0 + 1e-9)

    def test_lifted_tile_clear_of_the_title(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in DEPTHS:
                for row in (0, 1):
                    lifted = [p for p in L.places(m, row, depth, True) if p.lifted]
                    self.assertEqual(len(lifted), 1)
                    p = lifted[0]
                    for tilt in (None, L.pointer_tilt(p, p.x + p.w / 2.0, p.y - 9999, depth),
                                 L.pointer_tilt(p, p.x + p.w / 2.0, p.y + 9999, depth)):
                        top = L.drawn_box(m, p, tilt)[1]
                        self.assertGreaterEqual(top, m.info.y + m.info.h, (w, h, depth, row))
                        self.assertGreater(top, m.title.y + m.title.h)

    def test_only_the_focused_row_lifts_one_tile(self):
        m = L.metrics(1920, 1080)
        for depth in DEPTHS:
            self.assertEqual([p.offset for p in L.places(m, 0, depth, True) if p.lifted], [0])
            self.assertEqual([p for p in L.places(m, 0, depth, False) if p.lifted], [])
            offs = [p.offset for p in L.places(m, 1, depth, False)]
            self.assertEqual(offs, list(range(-3, 4)))

    def test_positions_do_not_move_when_focus_changes_rows(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for depth in DEPTHS:
                a = [(p.x, p.turn, p.z) for p in L.places(m, 0, depth, True) if not p.lifted]
                b = [(p.x, p.turn, p.z) for p in L.places(m, 0, depth, False) if p.offset != 0]
                self.assertEqual(a, b)

    def test_tile_pool_is_enough(self):
        for w, h in SIZES + ((5120, 1440), (7680, 1080)):
            m = L.metrics(w, h)
            self.assertLessEqual(sum(2 * r.half + 1 for r in m.rows), M.TILE_POOL)
            for r in m.rows:
                self.assertLessEqual(r.whole, 2 * r.half + 1)


class NumbersOf31(unittest.TestCase):
    """The table of 3.1, both columns, and the counts under it."""

    def test_1920x1080(self):
        m = L.metrics(1920, 1080)
        self.assertEqual(m.u, 1.0)
        self.assertEqual((m.status.y, m.status.h, m.margin), (0, 56, 64))
        self.assertEqual((m.title_px, m.title.y, m.title.y + m.title.h), (40, 88, 136))
        self.assertEqual((m.info_px, m.info.y, m.info.y + m.info.h), (18, 144, 168))
        play, apps = m.rows
        self.assertEqual((play.shape, play.tile_w, play.tile_h, play.gap, play.rest_top, play.rest_bottom),
                         (M.SHAPE_TALL, 224, 336, 32, 284, 620))
        self.assertEqual((play.lift_w, play.lift_h, play.lift_top, play.terrace_y), (255, 383, 192, 644))
        self.assertEqual((apps.shape, apps.tile_w, apps.tile_h, apps.gap, apps.rest_top, apps.rest_bottom),
                         (M.SHAPE_WIDE, 256, 160, 32, 708, 868))
        self.assertEqual((apps.lift_w, apps.lift_h, apps.lift_top, apps.terrace_y), (292, 182, 664, 884))
        self.assertEqual((m.free_band.y, m.free_band.y + m.free_band.h), (892, 1016))
        self.assertEqual((m.hint_px, m.hint.y, m.hint.y + m.hint.h), (14, 1016, 1080))
        self.assertEqual((play.name_px, m.sheet_w, m.sheet_row_h, m.camera), (18, 560, 56, 1200))
        # 7 whole tall tiles and a 45 px sliver each side; 5 whole wide tiles and a cut one each side
        self.assertEqual((play.whole, play.half), (7, 4))
        self.assertEqual((apps.whole, apps.half), (5, 3))
        bs = boxes(m, 0, M.DEPTH_DEEP, False)
        self.assertAlmostEqual(1920 - bs[-1][1][0], 45, delta=1.0)
        self.assertAlmostEqual(bs[0][1][2], 45, delta=1.0)
        ab = boxes(m, 1, M.DEPTH_DEEP, False)
        self.assertLess(ab[-1][1][0], 1920)
        self.assertGreater(ab[-1][1][2], 1920)
        self.assertLessEqual(ab[-2][1][2], 1920)

    def test_1280x800(self):
        m = L.metrics(1280, 800)
        self.assertAlmostEqual(m.u, 0.74, places=2)
        self.assertEqual((m.status.y, m.status.h, m.margin), (0, 44, 48))
        self.assertEqual((m.title_px, m.title.y, m.title.y + m.title.h), (30, 64, 100))
        self.assertEqual((m.info_px, m.info.y, m.info.y + m.info.h), (14, 106, 124))
        play, apps = m.rows
        self.assertEqual((play.tile_w, play.tile_h, play.gap, play.rest_top, play.rest_bottom),
                         (166, 249, 24, 210, 459))
        self.assertEqual((play.lift_w, play.lift_h, play.lift_top, play.terrace_y), (189, 284, 142, 477))
        self.assertEqual((apps.tile_w, apps.tile_h, apps.gap, apps.rest_top, apps.rest_bottom),
                         (190, 119, 24, 524, 643))
        self.assertEqual((apps.lift_w, apps.lift_h, apps.lift_top, apps.terrace_y), (216, 135, 492, 655))
        self.assertEqual((m.free_band.y, m.free_band.y + m.free_band.h), (661, 752))
        self.assertEqual((m.hint_px, m.hint.y, m.hint.y + m.hint.h), (14, 752, 800))
        # 5 whole and a cut tile each side, in both rows
        self.assertEqual((play.whole, play.half), (5, 3))
        self.assertEqual((apps.whole, apps.half), (5, 3))

    def test_drawn_lift_matches_the_table(self):
        for (w, h) in ((1920, 1080), (1280, 800)):
            m = L.metrics(w, h)
            for row in (0, 1):
                rm = m.rows[row]
                for depth in (M.DEPTH_DEEP, M.DEPTH_GENTLE):
                    p = L.place_at(m, row, depth, 0, True)
                    x0, y0, x1, y1 = L.drawn_box(m, p)
                    self.assertAlmostEqual(x1 - x0, rm.lift_w, delta=1.0)
                    self.assertAlmostEqual(y1 - y0, rm.lift_h, delta=1.0)
                    self.assertAlmostEqual(y0, rm.lift_top, delta=1.0)

    def test_text_steps_scale_with_u(self):
        self.assertEqual(L.text_px(40, 1.0), 40)
        self.assertEqual(L.text_px(40, 0.74), 30)
        self.assertEqual(L.text_px(18, 0.74), 14)
        self.assertEqual(L.text_px(12, 1.0), 14)
        self.assertEqual(L.u_of(1080), 1.0)
        self.assertAlmostEqual(L.u_of(800), 0.7407, places=4)
        self.assertEqual(L.nudge_px(L.metrics(1920, 1080)), 4)
        self.assertEqual(L.nudge_px(L.metrics(2560, 1440)), 5)


class NumbersOf62(unittest.TestCase):

    def test_depth_table(self):
        self.assertEqual(L.DEPTH_PARAMS[M.DEPTH_DEEP], (1200, 2.5, 12, 20, 147, 0, 0.18))
        self.assertEqual(L.DEPTH_PARAMS[M.DEPTH_GENTLE], (1200, 1.25, 6, 10, 147, 0, 0.18))
        self.assertEqual(L.DEPTH_PARAMS[M.DEPTH_FLAT], (0, 0, 0, 0, 0, 1.08, 0.12))
        self.assertAlmostEqual(L.lift_factor(M.DEPTH_DEEP), 1.14, places=2)
        self.assertAlmostEqual(L.lift_factor(M.DEPTH_GENTLE), 1.14, places=2)
        self.assertEqual(L.lift_factor(M.DEPTH_FLAT), 1.08)

    def test_solved_positions_deep_1080(self):
        m = L.metrics(1920, 1080)
        for lifted in (False, True):
            play = L.solve_offsets(m, 0, M.DEPTH_DEEP, lifted)
            apps = L.solve_offsets(m, 1, M.DEPTH_DEEP, lifted)
            for got, want in zip(play, (259, 526, 806, 1102)):
                self.assertAlmostEqual(got, want, delta=1.0)
            for got, want in zip(apps, (291, 593, 909)):
                self.assertAlmostEqual(got, want, delta=1.0)
            self.assertEqual((len(play), len(apps)), (4, 3))
        # the places use the same centres (a box is snapped to whole px)
        for p in L.places(m, 0, M.DEPTH_DEEP, True):
            if p.offset > 0:
                want = (259, 526, 806, 1102)[p.offset - 1]
                self.assertAlmostEqual(p.x + p.w / 2.0 - m.axis_x, want, delta=1.0)
            elif p.offset < 0:
                want = (259, 526, 806, 1102)[-p.offset - 1]
                self.assertAlmostEqual(m.axis_x - (p.x + p.w / 2.0), want, delta=1.0)

    def test_flat_spacing_is_tile_plus_gap(self):
        m = L.metrics(1920, 1080)
        self.assertEqual(tuple(round(x, 6) for x in L.solve_offsets(m, 0, M.DEPTH_FLAT, False)),
                         (256.0, 512.0, 768.0, 1024.0))
        self.assertEqual(tuple(round(x, 6) for x in L.solve_offsets(m, 1, M.DEPTH_FLAT, False)),
                         (288.0, 576.0, 864.0))

    def test_turn_and_set_back_per_place(self):
        m = L.metrics(1920, 1080)
        for depth, step, most, back in ((M.DEPTH_DEEP, 2.5, 12, 20), (M.DEPTH_GENTLE, 1.25, 6, 10),
                                        (M.DEPTH_FLAT, 0, 0, 0)):
            for k in range(1, 8):
                right = L.place_at(m, 0, depth, k, False)
                left = L.place_at(m, 0, depth, -k, False)
                self.assertAlmostEqual(left.turn, min(step * k, most))      # + for tiles left of the axis
                self.assertAlmostEqual(right.turn, -min(step * k, most))
                self.assertAlmostEqual(right.z, -back * k)
                self.assertEqual(right.lifted, False)
                self.assertEqual(right.camera, 1200 if depth != M.DEPTH_FLAT else 0)
            # side tiles face the axis: the outer edge is drawn taller than the inner one
            p = L.place_at(m, 0, depth, 3, False)
            tl, tr, br, bl = L.project(m, p)
            if depth == M.DEPTH_FLAT:
                self.assertAlmostEqual(br[1] - tr[1], bl[1] - tl[1])
            else:
                self.assertGreater(br[1] - tr[1], bl[1] - tl[1])

    def test_lifted_tile(self):
        m = L.metrics(1920, 1080)
        for depth in (M.DEPTH_DEEP, M.DEPTH_GENTLE):
            p = L.place_at(m, 0, depth, 0, True)
            self.assertEqual((p.turn, p.scale), (0.0, 1.0))             # faces front; size from the perspective
            self.assertAlmostEqual(p.z, 147)
            x0, y0, x1, y1 = L.drawn_box(m, p)
            self.assertAlmostEqual((x1 - x0) / 224.0, 1.14, places=2)
            rest = L.drawn_box(m, L.place_at(m, 0, depth, 0, False))
            rise = (rest[1] + rest[3]) / 2.0 - (y0 + y1) / 2.0
            self.assertAlmostEqual(rise, 0.18 * (y1 - y0), delta=1.0)  # rises 18% of its height
        p = L.place_at(m, 0, M.DEPTH_FLAT, 0, True)
        self.assertEqual((p.camera, p.z, p.turn), (0, 0.0, 0.0))
        self.assertAlmostEqual(p.scale, 1.08)
        x0, y0, x1, y1 = L.drawn_box(m, p)
        self.assertAlmostEqual(x1 - x0, 224 * 1.08)
        self.assertAlmostEqual(y1 - y0, 336 * 1.08)
        self.assertAlmostEqual((284 + 620) / 2.0 - (y0 + y1) / 2.0, 0.12 * 336 * 1.08)

    def test_pointer_tilt(self):
        m = L.metrics(1920, 1080)
        p = L.place_at(m, 0, M.DEPTH_DEEP, 0, False)
        t = L.pointer_tilt(p, p.x + p.w, p.y + p.h / 2.0, M.DEPTH_DEEP)
        self.assertEqual((t.rx, t.ry, t.scale), (0.0, 6.0, 1.06))
        t = L.pointer_tilt(p, p.x + p.w / 2.0, p.y, M.DEPTH_GENTLE)
        self.assertEqual((t.rx, t.ry), (-6.0, 0.0))
        t = L.pointer_tilt(p, p.x + p.w * 0.75, p.y + p.h / 2.0, M.DEPTH_DEEP)
        self.assertAlmostEqual(t.ry, 3.0)
        self.assertEqual(L.pointer_tilt(p, p.x, p.y, M.DEPTH_FLAT), M.Tilt(0.0, 0.0, 1.06))   # lift only
        lifted = L.place_at(m, 0, M.DEPTH_DEEP, 0, True)
        self.assertEqual(L.pointer_tilt(lifted, 0, 0, M.DEPTH_DEEP).scale, 1.0)
        # a side tile at 12 degrees cannot be tilted past 12
        far = L.place_at(m, 0, M.DEPTH_DEEP, -5, False)
        self.assertEqual(far.turn, 12.0)
        self.assertEqual(L.pointer_tilt(far, far.x + 9999, far.y, M.DEPTH_DEEP).ry, 0.0)
        self.assertEqual(L.pointer_tilt(far, far.x - 9999, far.y, M.DEPTH_DEEP).ry, -6.0)
        self.assertEqual(L.pointer_tilt(p, float("nan"), 0, M.DEPTH_DEEP), M.Tilt(0.0, 0.0, 1.06))


class FlatAndChecks(unittest.TestCase):

    def test_flat_needed(self):
        self.assertFalse(L.flat_needed(M.DEPTH_DEEP, "full", False, True, False))
        self.assertFalse(L.flat_needed(M.DEPTH_GENTLE, "balanced", False, True, False))
        self.assertTrue(L.flat_needed(M.DEPTH_FLAT, "full", False, True, False))
        self.assertTrue(L.flat_needed(M.DEPTH_DEEP, "light", False, True, False))
        self.assertTrue(L.flat_needed(M.DEPTH_DEEP, "full", True, True, False))
        self.assertTrue(L.flat_needed(M.DEPTH_DEEP, "full", False, False, False))
        self.assertTrue(L.flat_needed(M.DEPTH_DEEP, "full", False, True, True))
        with self.assertRaises(ValueError):
            L.flat_needed("tilted", "full", False, True, False)

    def test_too_slow(self):
        self.assertTrue(L.too_slow(12.5, 13))
        self.assertFalse(L.too_slow(12.0, 30))
        self.assertFalse(L.too_slow(30, 11.9))
        self.assertFalse(L.too_slow(None, 30))
        self.assertFalse(L.too_slow(float("nan"), float("nan")))

    def test_bad_input(self):
        for args in ((319, 1080), (1920, 239), (0, 0), (-1920, 1080), ("1920", 1080), (None, 1080),
                     (True, 1080), (float("nan"), 1080), (float("inf"), 1080), (20000, 1080)):
            with self.assertRaises(ValueError, msg=args):
                L.metrics(*args)
        for scale in (0, -1, float("nan"), "2", 9):
            with self.assertRaises(ValueError):
                L.metrics(1920, 1080, scale)
        self.assertEqual(L.metrics(1920.0, 1080.0, 2).scale, 2.0)
        m = L.metrics(1920, 1080)
        for row in (2, -1, True, "0", None):
            with self.assertRaises(ValueError):
                L.places(m, row, M.DEPTH_DEEP, True)
        for depth in ("", "DEEP", None, ["deep"]):
            with self.assertRaises(ValueError):
                L.places(m, 0, depth, True)
        for off in (L.MAX_OFFSET + 1, 1.0, True):
            with self.assertRaises(ValueError):
                L.place_at(m, 0, M.DEPTH_DEEP, off, False)


class Imports(unittest.TestCase):
    """12.1 "Imports": layout and nav import with no GTK present."""

    def test_import_with_gtk_absent(self):
        saved = {}
        for name in GTK_NAMES:
            saved[name] = sys.modules.get(name)
            sys.modules[name] = None                     # any import of it now fails
        own = {n: sys.modules.pop(n) for n in ("moonterrace.layout", "moonterrace.nav") if n in sys.modules}
        try:
            lay = importlib.import_module("moonterrace.layout")
            nav = importlib.import_module("moonterrace.nav")
            self.assertEqual(lay.metrics(1920, 1080).rows[0].tile_w, 224)
            self.assertEqual(nav.Nav([3, 2]).ring_len(0), 4)
        finally:
            for name, mod in saved.items():
                if mod is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = mod
            sys.modules.update(own)

    def test_no_gtk_import_anywhere_in_the_source(self):
        for name in ("layout.py", "nav.py"):
            with open(os.path.join(LIB, "moonterrace", name), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                else:
                    continue
                for mod in mods:
                    self.assertNotIn(mod.split(".")[0], ("gi", "cairo", "threading", "subprocess", "socket"),
                                     name)


if __name__ == "__main__":
    unittest.main()
