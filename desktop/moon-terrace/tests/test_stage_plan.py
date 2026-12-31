"""stage.py: everything the tile stage decides, and the widgets on a small stand-in toolkit (no screen, no gi)."""

import math
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "quick-moon", "lib"))

from moonterrace import layout as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import nav as N  # noqa: E402
from moonterrace import stage as S  # noqa: E402
from moonterrace import theme as T  # noqa: E402

SIZES = ((1920, 1080), (1280, 800), (3440, 1440), (5120, 1440))
FRAME = 1000.0 / 60


# ---------------------------------------------------------------- a small matrix of our own

def matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def identity():
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def css_matrix(name, args):
    """The matrix of one step as the style sheet language of the web defines it, which the toolkit follows."""
    m = identity()
    if name == "translate":
        m[0][3], m[1][3] = args
    elif name == "translate_3d":
        m[0][3], m[1][3], m[2][3] = args
    elif name == "perspective":
        m[3][2] = -1.0 / args[0]
    elif name == "scale":
        m[0][0], m[1][1] = args
    elif name == "rotate_3d":
        c, s = math.cos(math.radians(args[0])), math.sin(math.radians(args[0]))
        if args[1] == "y":
            m[0][0], m[0][2], m[2][0], m[2][2] = c, s, -s, c
        else:
            m[1][1], m[1][2], m[2][1], m[2][2] = c, -s, s, c
    else:
        raise AssertionError(name)
    return m


def solve(m, v):
    """The vector that `m` turns into `v`."""
    rows = [list(row) + [value] for row, value in zip(m, v)]
    for i in range(4):
        best = max(range(i, 4), key=lambda r: abs(rows[r][i]))
        rows[i], rows[best] = rows[best], rows[i]
        rows[i] = [value / rows[i][i] for value in rows[i]]
        for r in range(4):
            if r != i:
                rows[r] = [a - rows[r][i] * b for a, b in zip(rows[r], rows[i])]
    return [row[4] for row in rows]


def whole(steps):
    m = identity()
    for name, args in steps:
        m = matmul(m, css_matrix(name, args))
    return m


def corners(steps, w, h):
    m = whole(steps)
    out = []
    for x, y in ((0, 0), (w, 0), (w, h), (0, h)):
        v = [row[0] * x + row[1] * y + row[3] for row in m]
        out.append((v[0] / v[3], v[1] / v[3]))
    return out


# ---------------------------------------------------------------- helpers

def ring(prefix, n):
    return tuple("%s%d" % (prefix, i) for i in range(n)) + (S.LINK_KEY,)


class Bench(object):
    """A Planner driven by a Nav, as app.py and the Stage do it."""

    def __init__(self, games=30, apps=8, size=(1920, 1080), depth=M.DEPTH_DEEP, motion=True, speed=1.0):
        self.m = L.metrics(*size)
        self.nav = N.Nav([games, apps])
        self.keys = [ring("g", games), ring("a", apps)]
        self.p = S.Planner(self.m, depth, motion, speed)
        self.now = 0.0
        self.p.sync(self.keys, self.nav.indexes, 0, 0.0)

    def move(self, step):
        row = self.nav.focus_row
        old = self.nav.index()
        mv = self.nav.move(step)
        steps = {row: S.step_of(mv, old, self.nav.index(), len(self.keys[row]))}
        self.p.sync(self.keys, self.nav.indexes, self.nav.focus_row, self.now, steps)

    def frame(self, ms=0.0):
        self.now += ms
        return self.p.frame(self.now)

    def rest(self):
        """Run to the end; the number of frames it took."""
        count = 0
        while self.p.moving(self.now):
            self.frame(FRAME)
            count += 1
            if count > 1000:
                raise AssertionError("it never comes to rest")
        return count

    def expected(self, depth=M.DEPTH_DEEP):
        """{(row, key): Place} straight from layout.places and nav.visible."""
        out = {}
        for r in (0, 1):
            n = len(self.keys[r])
            for offset in range(-((n - 1) // 2), n // 2 + 1):
                if abs(offset) <= self.m.rows[r].half:
                    key = self.keys[r][(self.nav.index(r) + offset) % n]
                    out[(r, key)] = L.place_at(self.m, r, depth, offset, offset == 0 and r == self.nav.focus_row)
        return out


def by_key(frame):
    return {(d.row, d.key): d for d in frame.draws}


class Curves(unittest.TestCase):
    def test_ends_and_direction(self):
        for curve in (S.MOONRISE, S.TIDE):
            values = [S.bezier(curve, i / 50.0) for i in range(51)]
            self.assertEqual((values[0], values[-1]), (0.0, 1.0))
            self.assertEqual(values, sorted(values))
        self.assertGreater(S.bezier(S.MOONRISE, 0.3), 0.6)          # it starts fast
        self.assertLess(S.bezier(S.TIDE, 0.2), 0.2)                 # it starts slowly

    def test_eased(self):
        self.assertEqual([S.eased(a, 100) for a in (-5, 0, 100, 900)], [0.0, 0.0, 1.0, 1.0])
        self.assertEqual(S.eased(0, 0), 1.0)

    def test_the_clock(self):
        self.assertEqual(S.frame_step_ms(None, 10 ** 9), S.FIRST_FRAME_MS)
        self.assertEqual(S.frame_step_ms(1000, 9000), 8.0)
        self.assertEqual(S.frame_step_ms(9000, 1000), 0.0)
        self.assertEqual(S.frame_step_ms(0, 60 * 10 ** 6), S.MAX_FRAME_MS)

    def test_percentile(self):
        self.assertEqual(S.percentile([], 0.95), 0.0)
        self.assertEqual(S.percentile(list(range(1, 101)), 0.95), 95)


class Steps(unittest.TestCase):
    def test_the_step_of_a_move(self):
        mv = M.NavMove
        self.assertEqual(S.step_of(mv(M.NAV_MOVE, 0, 3, 4, False), 3, 4, 10), 1)
        self.assertEqual(S.step_of(mv(M.NAV_MOVE, 0, 9, 0, True), 9, 0, 10), 1)
        self.assertEqual(S.step_of(mv(M.NAV_MOVE, 0, 0, 9, True), 0, 9, 10), -1)
        self.assertEqual(S.step_of(None, 0, 9, 10), -1)
        self.assertEqual(S.step_of(mv(M.NAV_ROW, 1, 0, 1, False), 0, 9, 10), -1)
        self.assertEqual(S.step_of(None, 4, 4, 10), 0)
        self.assertEqual(S.step_of(None, 0, 9, 10, clicked=3), 3)

    def test_a_ring_of_two_keeps_the_direction_pressed(self):
        nav = N.Nav([1, 1])
        for step in (1, 1, -1, -1):
            old = nav.index()
            self.assertEqual(S.step_of(nav.move(step), old, nav.index(), 2), step)

    def test_offsets_are_nav_s(self):
        for n in range(1, 14):
            nav = N.Nav([n, 1])
            for _ in range(n + 1):
                mine = {i: S.ring_offset(i, nav.index(0), n + 1) for i in range(n + 1)}
                for offset, index in nav.visible(0, 4):
                    if index is not None:                            # None: a short ring has no tile there
                        self.assertEqual(mine[index], offset)
                nav.move(1)


class Transform(unittest.TestCase):
    def check(self, m, place, tilt):
        want = L.project(m, place, tilt)
        got = corners(S.transform_steps(m, place, tilt), place.w, place.h)
        for (ax, ay), (bx, by) in zip(want, got):
            self.assertLess(max(abs(ax - bx), abs(ay - by)), 0.01, (place, tilt))

    def test_the_steps_draw_what_layout_projects(self):
        count = 0
        for size in SIZES:
            m = L.metrics(*size)
            for depth in M.DEPTHS:
                for row in (0, 1):
                    half = m.rows[row].half
                    for offset in range(-half - 1, half + 2):
                        for lifted in ((False, True) if offset == 0 else (False,)):
                            place = L.place_at(m, row, depth, offset, lifted)
                            for tilt in (None, M.Tilt(5.0, 0.0, 1.02), M.Tilt(-4.0, 6.0, 1.0), M.Tilt(3.0, -6.0, 1.05)):
                                self.check(m, place, tilt)
                                count += 1
        self.assertGreater(count, 500)

    def test_a_real_pointer_tilt_and_places_between(self):
        m = L.metrics(1920, 1080)
        table, lifted = S.place_table(m, 0, M.DEPTH_DEEP)
        for pos in (-2.7, -0.4, 0.3, 1.5):
            place = S.place_between(table, lifted, pos, max(0.0, 1 - abs(pos)))
            box = L.drawn_box(m, place)
            tilt = L.pointer_tilt(lifted, box[0] + 5, box[1] + 5, M.DEPTH_DEEP, m)
            self.check(m, place, tilt)

    def test_the_offset_moves_the_picture_straight_down(self):
        m = L.metrics(1920, 1080)
        place = L.place_at(m, 0, M.DEPTH_DEEP, 2, False)
        a = corners(S.transform_steps(m, place), place.w, place.h)
        b = corners(S.transform_steps(m, place, None, 17.0), place.w, place.h)
        for (ax, ay), (bx, by) in zip(a, b):
            self.assertAlmostEqual(ax, bx, 6)
            self.assertAlmostEqual(ay + 17.0, by, 6)

    def test_the_way_back_from_the_screen_finds_the_tile(self):
        """What of a tile is drawn is asked with a place on the screen, at depth 0, sent back through the transform."""
        m = L.metrics(1280, 800)
        worst = 0.0
        for offset, lifted in ((-3, False), (3, False), (1, False), (0, True)):
            place = L.place_at(m, 0, M.DEPTH_DEEP, offset, lifted)
            full = whole(S.transform_steps(m, place))
            flat = S.level([v for row in full for v in row])
            flat = [flat[i:i + 4] for i in range(0, 16, 4)]
            for x, y in ((0, 0), (place.w, 0), (place.w, place.h), (0, place.h)):
                seen = [row[0] * x + row[1] * y + row[3] for row in full]
                here = [row[0] * x + row[1] * y + row[3] for row in flat]
                for i in (0, 1):
                    self.assertAlmostEqual(seen[i] / seen[3], here[i] / here[3], 6)
                spot = [seen[0] / seen[3], seen[1] / seen[3], 0.0, 1.0]
                back = solve(flat, spot)
                self.assertAlmostEqual(back[0] / back[3], x, 4)
                self.assertAlmostEqual(back[1] / back[3], y, 4)
                back = solve(full, spot)
                worst = max(worst, abs(back[0] / back[3] - x), abs(back[1] / back[3] - y))
        self.assertGreater(worst, 10)                                # what it was with the depth left in

    def test_flat_has_no_third_dimension(self):
        m = L.metrics(1920, 1080)
        for offset in range(-4, 5):
            names = [n for n, _a in S.transform_steps(m, L.place_at(m, 0, M.DEPTH_FLAT, offset, False))]
            self.assertNotIn("perspective", names)
            self.assertNotIn("rotate_3d", names)

    def test_a_place_is_as_large_as_its_widget(self):
        m = L.metrics(1280, 800)
        for row in (0, 1):
            place = L.place_at(m, row, M.DEPTH_DEEP, 1, False)
            self.assertEqual((place.w, place.h), (m.rows[row].tile_w, m.rows[row].tile_h))

    def test_whole_places_are_layout_s_own(self):
        m = L.metrics(1920, 1080)
        table, lifted = S.place_table(m, 0, M.DEPTH_GENTLE)
        for o in range(-4, 5):
            self.assertEqual(S.place_between(table, lifted, float(o), 0.0), table[o])
        self.assertEqual(S.place_between(table, lifted, 0.0, 1.0), lifted)
        S.place_between(table, lifted, 99.0, 0.0)                    # past the table: held at its end

    def test_the_shadow_lies_on_the_terrace_under_its_tile(self):
        m = L.metrics(1920, 1080)
        for depth in M.DEPTHS:
            for offset, lift in ((0, 1.0), (0, 0.0), (-3, 0.0), (2, 0.0)):
                place = L.place_at(m, 0, depth, offset, bool(lift))
                d = S.Draw(0, 0, "g0", 0, offset, place, S.NO_TILT, 0.0, bool(lift), lift)
                (_n, (x, y)), (_s, (sx, _sy)) = S.shadow_steps(m, d)
                left, _t, right, _b = L.drawn_box(m, place)
                wide = sx * m.rows[0].tile_w
                self.assertAlmostEqual(y + S.shadow_height(m) / 2.0, m.rows[0].terrace_y, 6)
                self.assertAlmostEqual(x + wide / 2.0, (left + right) / 2.0, 6)
                self.assertAlmostEqual(wide / (right - left), 1.16 if lift else 0.92, 6)


class Pool(unittest.TestCase):
    def test_a_tile_keeps_its_slot(self):
        a = S.assign_slots({}, [(0, "x"), (0, "y"), (1, "x")])
        b = S.assign_slots(a, [(0, "y"), (1, "x"), (0, "z")])
        self.assertEqual((a[(0, "y")], a[(1, "x")]), (b[(0, "y")], b[(1, "x")]))
        self.assertEqual(b[(0, "z")], a[(0, "x")])                   # a slot its own row used
        slots = [v for k, v in b.items() if k[0] != "free"]
        self.assertEqual(len(slots), len(set(slots)))

    def test_every_slot_is_in_the_book_once(self):
        book = {}
        for i in range(60):
            book = S.assign_slots(book, [(r, "%d" % (i + j)) for r in (0, 1) for j in range(i % 13)])
            slots = [k[1] if k[0] == "free" else v for k, v in book.items()]
            self.assertEqual(sorted(slots), list(range(M.TILE_POOL)))

    def test_more_tiles_than_slots(self):
        book = S.assign_slots({}, [(0, str(i)) for i in range(40)])
        self.assertEqual(sorted(v for k, v in book.items() if k[0] == 0), list(range(24)))


class AtRest(unittest.TestCase):
    def test_a_settled_frame_is_layout_s(self):
        for size in SIZES:
            for depth in M.DEPTHS:
                for games in (0, 1, 5, 8, 9, 40):
                    b = Bench(games, 8, size, depth)
                    b.move(1)
                    b.rest()
                    got = by_key(b.frame())
                    want = b.expected(depth)
                    self.assertEqual(set(got), set(want), (size, games))
                    for key, place in want.items():
                        self.assertEqual(got[key].place, place)
                        self.assertEqual((got[key].tilt, got[key].dy), (S.NO_TILT, 0.0))

    def test_one_tile_is_lifted(self):
        b = Bench()
        lifted = [d for d in b.frame().draws if d.lifted]
        self.assertEqual([(d.row, d.offset, d.lift) for d in lifted], [(0, 0, 1.0)])


class Moving(unittest.TestCase):
    def test_a_move_ends_and_nothing_moves_after_it(self):
        b = Bench()
        self.assertFalse(b.p.moving(b.now))
        b.move(1)
        self.assertTrue(b.p.moving(b.now))
        self.assertLessEqual(b.rest() * FRAME, M.MOVE_MS + 2 * FRAME)
        a, c = b.frame(), b.frame(5000.0)
        self.assertEqual(a, c)

    def test_a_move_starts_where_the_tiles_are(self):
        b = Bench(speed=1.0)
        before = by_key(b.frame())
        b.move(1)
        after = by_key(b.frame())
        for key in set(before) & set(after):
            self.assertAlmostEqual(before[key].place.x, after[key].place.x, 6)
        b.frame(80.0)
        mid = by_key(b.frame())
        b.move(1)                                                    # pressed again half way
        again = by_key(b.frame())
        for key in set(mid) & set(again):
            self.assertAlmostEqual(mid[key].place.x, again[key].place.x, 6)
        self.assertLessEqual(b.rest() * FRAME, M.MOVE_MS + 2 * FRAME)       # nothing queued up

    def test_slots_do_not_change_under_a_tile(self):
        b = Bench()
        last = by_key(b.frame())
        for i in range(80):
            if i % 7 == 0:
                b.move(1 if i % 3 else -1)
            now = by_key(b.frame(FRAME))
            for key in set(last) & set(now):
                self.assertEqual(last[key].slot, now[key].slot)
            last = now

    def test_never_more_than_the_pool_never_twice_never_touching(self):
        for size in SIZES:
            for depth in M.DEPTHS:
                for games in (1, 2, 3, 6, 8, 9, 10, 30):
                    b = Bench(games, 8, size, depth)
                    for press in (1, 1, 1, -1, -1, 1):
                        b.move(press)
                        for _ in range(5):
                            f = b.frame(FRAME)
                            self.assertLessEqual(len(f.draws), M.TILE_POOL)
                            self.assertEqual(len({d.slot for d in f.draws}), len(f.draws))
                            self.assertEqual(len(by_key(f)), len(f.draws))
                            boxes = sorted(L.drawn_box(b.m, d.place) for d in f.draws if d.row == 0)
                            for left, right in zip(boxes, boxes[1:]):
                                self.assertGreater(right[0] - left[2], 0.0, (size, depth, games))

    def test_the_seam_takes_120_ms_out_then_in(self):
        b = Bench(5)                                                 # six places: -2 .. 3
        far = [d for d in b.frame().draws if d.row == 0 and d.offset == -2][0]
        b.move(1)
        scales, sides = [], []
        for _ in range(13):
            d = by_key(b.frame())[(0, far.key)]
            scales.append(d.place.scale)
            sides.append(d.place.x > b.m.axis_x)
            b.now += 10.0
        self.assertAlmostEqual(scales[0], 1.0, 3)
        self.assertEqual(scales[:7], sorted(scales[:7], reverse=True))
        self.assertLessEqual(min(scales), 0.05)
        self.assertEqual(scales[6:], sorted(scales[6:]))
        self.assertAlmostEqual(scales[12], 1.0, 3)
        self.assertEqual((sides[0], sides[5], sides[7], sides[12]), (False, False, True, True))

    def test_a_long_ring_has_no_seam(self):
        b = Bench(30)
        b.move(1)
        for _ in range(16):
            self.assertTrue(all(d.place.scale >= 1.0 - 1e-9 for d in b.frame(FRAME).draws))

    def test_the_way_round_the_end(self):
        b = Bench(30)
        b.move(-1)                                                   # from the first tile to the Link tile
        b.frame(FRAME)
        link = by_key(b.frame())[(0, S.LINK_KEY)]
        self.assertEqual(link.offset, 0)
        self.assertLess(link.place.x + link.place.w / 2.0, b.m.axis_x)       # it comes from the left
        b.rest()
        self.assertTrue(by_key(b.frame())[(0, S.LINK_KEY)].lifted)

    def test_changing_the_row_turns_nothing(self):
        b = Bench()
        b.nav.change_row(1)
        b.p.sync(b.keys, b.nav.indexes, 1, b.now)
        self.assertFalse(b.p.turning(b.now))
        a = by_key(b.frame(60.0))
        self.assertTrue(0.0 < a[(0, "g0")].lift < 1.0 and 0.0 < a[(1, "a0")].lift < 1.0)
        self.assertTrue(a[(1, "a0")].lifted)
        b.rest()
        a = by_key(b.frame())
        self.assertEqual((a[(0, "g0")].lift, a[(1, "a0")].lift), (0.0, 1.0))

    def test_motion_off_jumps(self):
        b = Bench(motion=False)
        for act in (lambda: b.move(1), lambda: b.p.nudge(1, b.now), lambda: b.p.show(b.now),
                    lambda: b.p.sink(True, b.now), lambda: b.p.sink(False, b.now),
                    lambda: b.p.hover((0, "g2"), M.Tilt(0.0, 0.0, 1.03), b.now)):
            act()
            self.assertFalse(b.p.moving(b.now))
        frame = b.frame()
        self.assertIsNone(frame.glint)
        self.assertEqual(by_key(frame)[(0, "g2")].tilt.scale, 1.03)
        self.assertEqual({k: d.place for k, d in by_key(frame).items()}, b.expected())

    def test_the_speed_of_the_look(self):
        fast, slow = Bench(speed=2.0), Bench(speed=0.5)
        fast.move(1)
        slow.move(1)
        self.assertLess(fast.rest() * FRAME, 140)
        self.assertGreater(slow.rest() * FRAME, 460)

    def test_a_new_screen_size_jumps(self):
        b = Bench()
        b.move(1)
        b.frame(40.0)
        b.m = L.metrics(1280, 800)
        b.p.configure(b.m, M.DEPTH_FLAT, True, 1.0)
        self.assertFalse(b.p.moving(b.now))
        self.assertEqual({k: d.place for k, d in by_key(b.frame()).items()}, b.expected(M.DEPTH_FLAT))


class Content(unittest.TestCase):
    def change(self, b, keys, index):
        b.keys[0] = keys
        b.nav.set_lengths([len(k) - 1 for k in b.keys], keep=(0, index))
        b.p.sync(b.keys, b.nav.indexes, b.nav.focus_row, b.now)

    def test_a_new_tile_rises_into_its_place(self):
        b = Bench(4)
        self.change(b, ("g0", "new", "g1", "g2", "g3", S.LINK_KEY), 0)
        d = by_key(b.frame())[(0, "new")]
        self.assertLess(d.place.scale, 0.1)
        self.assertGreater(d.dy, 0.0)
        b.rest()
        self.assertEqual({k: d.place for k, d in by_key(b.frame()).items()}, b.expected())

    def test_a_removed_tile_is_gone_and_the_others_close_up(self):
        b = Bench(4)
        before = by_key(b.frame())
        self.change(b, ("g0", "g2", "g3", S.LINK_KEY), 0)
        now = by_key(b.frame())
        self.assertNotIn((0, "g1"), now)
        self.assertAlmostEqual(now[(0, "g2")].place.x, before[(0, "g2")].place.x, 6)
        b.rest()
        self.assertEqual({k: d.place for k, d in by_key(b.frame()).items()}, b.expected())

    def test_a_carried_tile_stays_on_the_axis(self):
        b = Bench(8)
        b.nav.start_carry()
        mv = b.nav.carry(1)
        self.assertEqual(mv.kind, M.NAV_MOVE)
        b.keys[0] = ("g1", "g0") + b.keys[0][2:]
        b.p.sync(b.keys, b.nav.indexes, 0, b.now)
        for _ in range(16):
            d = by_key(b.frame(FRAME))[(0, "g0")]
            self.assertAlmostEqual(d.place.x + d.place.w / 2.0, b.m.axis_x, delta=1.0)
            self.assertTrue(d.lifted)
        b.rest()
        self.assertEqual({k: d.place for k, d in by_key(b.frame()).items()}, b.expected())

    def test_any_change_at_any_time_comes_to_rest_in_place(self):
        state = 7
        b = Bench(6)
        for i in range(200):
            state = (state * 1103515245 + 12345) % 2 ** 31
            pick = (state >> 8) % 5
            tiles = list(b.keys[0][:-1])
            if pick < 2:
                b.move(1 if pick else -1)
            elif pick == 2 and len(tiles) < 14:
                tiles.insert((state >> 12) % (len(tiles) + 1), "n%d" % i)
                self.change(b, tuple(tiles) + (S.LINK_KEY,), 0)
            elif pick == 3 and len(tiles) > 1:
                del tiles[(state >> 12) % len(tiles)]
                self.change(b, tuple(tiles) + (S.LINK_KEY,), 0)
            f = b.frame(((state >> 16) % 5) * FRAME)
            self.assertEqual(len(by_key(f)), len(f.draws))
            self.assertLessEqual(len(f.draws), M.TILE_POOL)
            if i % 10 == 9:
                b.rest()
                self.assertEqual({k: d.place for k, d in by_key(b.frame()).items()}, b.expected())


class OtherMotions(unittest.TestCase):
    def test_the_show_is_over_in_300_ms_and_goes_outward(self):
        for speed in (0.25, 1.0, 4.0):
            b = Bench(speed=speed)
            b.p.show(b.now)
            if speed == 1.0:
                f = [d for d in b.frame(40.0).draws if d.row == 0 and d.offset >= 0]
                f.sort(key=lambda d: d.offset)
                self.assertEqual([d.dy for d in f], sorted(d.dy for d in f))
                self.assertGreater(f[-1].dy, f[0].dy)
            self.assertLessEqual(b.rest() * FRAME, M.SHOW_MS_MAX + FRAME)
            self.assertTrue(all(d.dy == 0.0 for d in b.frame().draws))

    def test_the_nudge(self):
        b = Bench()
        b.p.nudge(-1, b.now)
        top = min(d.dy for d in b.frame(80.0).draws if d.row == 0)
        self.assertAlmostEqual(top, -L.nudge_px(b.m), delta=0.1)
        self.assertTrue(all(d.dy == 0.0 for d in b.frame().draws if d.row == 1))
        b.rest()
        self.assertTrue(all(d.dy == 0.0 for d in b.frame().draws))

    def test_the_sink_and_back(self):
        b = Bench()
        b.p.sink(True, b.now)
        self.assertTrue(b.p.down)
        self.assertLessEqual(b.rest() * FRAME, M.SHEET_OUT_MS + FRAME)
        f = b.frame()
        self.assertFalse(f.rows_shown)
        self.assertGreaterEqual(b.m.rows[0].lift_top + f.rows_dy, b.m.height)
        b.p.sink(False, b.now)
        self.assertTrue(b.frame(FRAME).rows_shown)
        b.rest()
        self.assertEqual(b.frame().rows_dy, 0.0)

    def test_hover_leans_and_ends(self):
        b = Bench()
        tilt = M.Tilt(3.0, -4.0, 1.04)
        self.assertTrue(b.p.hover((0, "g1"), tilt, b.now))
        part = by_key(b.frame(30.0))[(0, "g1")].tilt
        self.assertTrue(0.0 < part.rx < 3.0)
        self.assertLessEqual(b.rest() * FRAME, M.HOVER_MS + FRAME)
        self.assertEqual(by_key(b.frame())[(0, "g1")].tilt, tilt)
        self.assertFalse(b.p.moving(b.now))                          # a resting pointer costs nothing
        self.assertFalse(b.p.hover((0, "g1"), tilt, b.now))
        self.assertTrue(b.p.hover(None, S.NO_TILT, b.now))
        b.rest()
        self.assertEqual(by_key(b.frame())[(0, "g1")].tilt, S.NO_TILT)

    def test_the_light_crosses_once(self):
        b = Bench()
        self.assertIsNone(b.frame().glint)
        b.move(1)
        parts = []
        while b.p.moving(b.now):
            f = b.frame(FRAME)
            if f.glint:
                self.assertEqual(f.glint[0], by_key(f)[(0, "g1")].slot)
                parts.append(f.glint[1])
        self.assertEqual(parts, sorted(parts))
        self.assertGreater(len(parts), 5)
        self.assertIsNone(b.frame().glint)


class Pointer(unittest.TestCase):
    def test_every_tile_is_hit_at_its_middle(self):
        for depth in M.DEPTHS:
            b = Bench(depth=depth)
            f = b.frame()
            for d in f.draws:
                left, top, right, bottom = L.drawn_box(b.m, d.place)
                x, y = (left + right) / 2.0, (top + bottom) / 2.0
                if 0 <= x < b.m.width:
                    self.assertEqual(S.hit(b.m, f.draws, x, y), d)
            self.assertIsNone(S.hit(b.m, f.draws, b.m.axis_x, b.m.title.y + 2))

    def test_the_wheel_s_row(self):
        m = L.metrics(1920, 1080)
        for r in (0, 1):
            self.assertEqual(S.row_at(m, m.rows[r].axis_y), r)
        self.assertIsNone(S.row_at(m, 2))
        self.assertEqual([S.wheel_step(*d) for d in ((0, 1), (0, -1), (1, 0), (-2, 1), (0, 0))], [1, -1, 1, -1, 0])

    def test_only_a_real_move_counts(self):
        self.assertFalse(S.pointer_moved(None, 5, 5))
        self.assertFalse(S.pointer_moved((5, 5), 5.2, 5))
        self.assertTrue(S.pointer_moved((5, 5), 7, 5))

    def test_the_card_is_on_the_axis(self):
        for size in SIZES:
            m = L.metrics(*size)
            r = S.card_place(m)
            self.assertAlmostEqual(r.x + r.w / 2.0, m.axis_x, delta=1)
            self.assertAlmostEqual(r.y + r.h / 2.0, m.height / 2.0, delta=1)
            self.assertTrue(r.x >= 0 and r.w <= m.width)


def tile(kind=M.KIND_APP, tid="t1", ref="org.example.Notes", **more):
    return M.Tile(tid, kind, **dict({"ref": ref}, **more))


class Faces(unittest.TestCase):
    def face(self, view, icon=True, home=""):
        return S.face_of(view, lambda value: icon, home)

    def test_games_show_their_cover_only(self):
        f = self.face(S.TileView(tile(M.KIND_GAME), title="Night Walk", new=True))
        self.assertEqual((f.mode, f.name, f.dot, f.label), (S.FACE_COVER, "", "new", "Night Walk, New"))

    def test_apps_show_icon_and_name(self):
        f = self.face(S.TileView(tile(), app_icon="notes", title="Notes", running=True, new=True))
        self.assertEqual((f.mode, f.icon, f.name, f.dot), (S.FACE_ICON, ("theme", "notes"), "Notes", "running"))
        self.assertEqual(f.label, "Notes, Running")
        self.assertEqual(self.face(S.TileView(tile(), app_icon="notes", title="Notes"), icon=False).mode, S.FACE_COVER)
        self.assertEqual(self.face(S.TileView(tile(), app_icon="/x/y.png")).icon, ("file", "/x/y.png"))

    def test_places_and_actions_have_drawn_icons(self):
        self.assertEqual(self.face(S.TileView(tile(M.KIND_PLACE, ref="/home/a")), home="/home/a").icon,
                         ("drawn", "home"))
        self.assertEqual(self.face(S.TileView(tile(M.KIND_PLACE, ref="/home/a/b")), home="/home/a").icon,
                         ("drawn", "folder"))
        for ref, name in S.ACTION_ICONS.items():
            self.assertEqual(self.face(S.TileView(tile(M.KIND_ACTION, ref=ref))).icon, ("drawn", name))
            self.assertTrue(S.icon_steps(name))

    def test_a_chosen_picture_a_broken_link_and_the_link_tile(self):
        self.assertEqual(self.face(S.TileView(tile(picture=M.PICTURE_DRAWN), app_icon="notes")).mode, S.FACE_COVER)
        f = self.face(S.TileView(tile(M.KIND_GAME), title="Night Walk", broken=True, running=True))
        self.assertEqual((f.mode, f.name, f.dot, f.label), (S.FACE_WORD, "Change link", "", "Night Walk, Change link"))
        f = self.face(S.LINK_VIEW)
        self.assertEqual((f.kind, f.icon, f.label), ("link", ("drawn", "plus"), M.TEXT_LINK_TILE_NAME))

    def test_the_drawings_stay_on_their_grid(self):
        from quickmoon import icons
        for name, steps in S.ICONS.items():
            x1, y1, x2, y2 = icons.bounds(steps)
            self.assertTrue(x1 >= 0 and y1 >= 0 and x2 <= 24 and y2 <= 24, name)
            self.assertGreater(max(x2 - x1, y2 - y1), 12, name)

    def test_a_picture_s_key(self):
        c = dict(M.DEFAULT_COLORS)
        t = tile()
        a = S.art_key(t, None, "notes", "Notes", c, 10, 20, 14)
        self.assertEqual(a, S.art_key(t, None, "notes", "Notes", dict(c), 10, 20, 14))
        self.assertFalse(a.startswith("/"))
        others = {a, S.art_key(t, None, "notes", "Note", c, 10, 20, 14),
                  S.art_key(t, None, "notes", "Notes", c, 11, 20, 14),
                  S.art_key(t, None, "notes", "Notes", dict(c, primary="#123456"), 10, 20, 14),
                  S.art_key(t._replace(picture=M.PICTURE_DRAWN), None, "notes", "Notes", c, 10, 20, 14),
                  S.art_key(t, None, "notes", "Notes", c, 10, 20, 18)}
        self.assertEqual(len(others), 6)

    def test_a_cover_is_decoded_as_large_as_it_is_lifted(self):
        m = L.metrics(1920, 1080)
        w, h = S.cover_size(m, 0)
        self.assertTrue(m.rows[0].tile_w * 0.9 < w <= m.rows[0].lift_w and h <= m.rows[0].lift_h)
        self.assertAlmostEqual(S.cover_size(m, 0, 2.0)[0], 2 * w, delta=2)
        self.assertEqual(S.cover_size(m, 0, 3.0), S.cover_size(m, 0, 2.0))


    def test_a_name_on_a_cover_is_never_under_14_px_on_the_screen(self):
        for size in ((1280, 720), (1366, 768), (1920, 1080), (2560, 1440), (3840, 2160)):
            for scale in (1.0, 1.5, 2.0):
                m = L.metrics(*size)._replace(scale=scale)
                for row in (0, 1):
                    shown = m.rows[row].tile_w / float(S.cover_size(m, row)[0])        # the resting tile
                    self.assertGreaterEqual(S.cover_name_px(m, row) * shown, M.MIN_TEXT_PX, (size, scale, row))


class Pixels(unittest.TestCase):
    def test_the_shadow(self):
        data = S.shadow_pixels("#204060", 0.6)
        w, h = S.SHADOW_PX
        self.assertEqual(len(data), w * h * 4)
        self.assertEqual(data[3], 0)                                 # clear in the corner
        mid = ((h // 2) * w + w // 2) * 4
        self.assertGreater(data[mid + 3], 120)
        for i in range(0, len(data), 4):
            self.assertLessEqual(max(data[i:i + 3]), data[i + 3])    # already multiplied

    def test_the_light(self):
        for kind in (T.GLINT_HIGHLIGHT, T.GLINT_SCAN):
            data, w, h = S.glint_pixels(kind, "#00E5FF")
            self.assertEqual(len(data), w * h * 4)
            start, end = S.glint_box(kind, 200, 300, 0.0), S.glint_box(kind, 200, 300, 1.0)
            self.assertTrue(start[0] + start[2] <= 0 or start[1] + start[3] <= 0)
            self.assertTrue(end[0] >= 200 or end[1] >= 300)


class Meter(unittest.TestCase):
    def frames(self, meter, ms, count=5):
        meter.moves()
        for _ in range(count):
            meter.before(0.0)
            meter.after(ms / 1000.0)

    def test_two_slow_moves_in_a_row(self):
        m = S.FrameMeter()
        got = []
        for ms in (20, 5, 20, 20):
            self.frames(m, ms)
            got.append(m.judge())
        self.assertEqual(got, [False, False, False, True])

    def test_a_move_of_one_frame_is_not_judged(self):
        m = S.FrameMeter()
        for _ in range(4):
            self.frames(m, 90, 1)
            self.assertFalse(m.judge())

    def test_frames_since_it_settled(self):
        m = S.FrameMeter()
        self.frames(m, 4)
        self.assertEqual((m.total, m.since_settle), (5, 5))
        m.settles()
        m.before(0.0)
        m.after(0.004)
        self.assertEqual((m.total, m.since_settle), (6, 0))
        m.after(0.004)                                               # one frame for something else
        self.assertEqual(m.since_settle, 1)
        self.assertEqual(m.p95(), 4.0)


class Jobs(unittest.TestCase):
    def test_asked_once_answered_to_all(self):
        j = S.JobBook()
        self.assertTrue(j.add("a", "job", 1))
        self.assertFalse(j.add("a", "job", 2))
        self.assertEqual(j.job("a"), "job")
        self.assertEqual(j.take("a", j.turn), (1, 2))
        self.assertEqual((j.take("a", j.turn), len(j)), ((), 0))

    def test_what_was_dropped_is_not_delivered(self):
        j = S.JobBook(2)
        j.add("a", "job", 1)
        old = j.turn
        self.assertEqual(j.drop_all(), (1,))
        j.add("a", "job", 2)
        self.assertEqual(j.take("a", old), ())
        self.assertEqual(j.take("a", j.turn), (2,))
        j.add("a", 0, 0)
        j.add("b", 0, 0)
        self.assertEqual((j.full("c"), j.full("a")), (True, False))


class Leaving(unittest.TestCase):
    def test_the_way_out(self):
        self.assertEqual(S.leave_step(S.LEAVE_SETTLE, True, True, 0), S.LEAVE_SETTLE)
        self.assertEqual(S.leave_step(S.LEAVE_SETTLE, False, False, 10), S.LEAVE_SETTLE)
        self.assertEqual(S.leave_step(S.LEAVE_SETTLE, False, True, 10), S.LEAVE_LAST)
        self.assertEqual(S.leave_step(S.LEAVE_SETTLE, False, False, S.LEAVE_WAIT_MS), S.LEAVE_LAST)
        self.assertEqual(S.leave_step(S.LEAVE_LAST, False, False, 0), S.LEAVE_DONE)


# ================================================================ the widgets, on a stand-in toolkit


class W(object):
    """Any widget: it remembers what it was given."""

    def __init__(self, *args, **props):
        self.args, self.props = args, props
        self.classes, self.kids, self.handlers = set(), [], {}
        self.shown, self.mapped, self.calls, self.transforms = True, False, [], {}
        self.ticks, self.next_id = {}, 0

    def add_css_class(self, c):
        self.classes.add(c)

    def remove_css_class(self, c):
        self.classes.discard(c)

    def set_visible(self, on):
        self.shown = on

    def get_visible(self):
        return self.shown

    def get_mapped(self):
        return self.mapped

    def connect(self, name, handler):
        self.next_id += 1
        self.handlers[self.next_id] = (name, handler)
        return self.next_id

    def disconnect(self, i):
        del self.handlers[i]

    def emit(self, name, *args):
        return [h(self, *args) for n, h in list(self.handlers.values()) if n == name]

    def put(self, child, x, y):
        self.kids.append(child)

    def move(self, child, x, y):
        self.calls.append(("move", (child, x, y)))

    add_overlay = append = set_child = lambda self, child: self.kids.append(child)

    def add_controller(self, c):
        self.kids.append(c)

    def set_child_transform(self, child, t):
        self.transforms[id(child)] = t

    def add_tick_callback(self, cb):
        self.next_id += 1
        self.ticks[self.next_id] = cb
        return self.next_id

    def remove_tick_callback(self, i):
        del self.ticks[i]

    def get_frame_clock(self):
        return CLOCK

    def set_text(self, text):
        self.text = text

    def set_paintable(self, p):
        self.paintable = p

    def get_current_button(self):
        return self.button

    def __getattr__(self, name):
        if name.startswith(("set_", "queue_", "update_")):
            return lambda *a: self.calls.append((name, a))
        raise AttributeError(name)


class Clock(W):
    us = 0

    def get_frame_time(self):
        return self.us


CLOCK = Clock()


class Const(object):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return name


class Transformed(object):
    def __init__(self, steps=()):
        self.steps = steps

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a: Transformed(self.steps + ((name, a),))

    def to_matrix(self):
        """The toolkit's matrix has its rows and columns the other way round."""
        m = whole([(name, args[0].at if isinstance(args[0], Point) else args) for name, args in self.steps])
        return types.SimpleNamespace(get_value=lambda row, column: m[column][row])


class Matrix(object):
    def init_from_float(self, numbers):
        self.numbers = numbers
        return self


class Point(object):
    def init(self, *a):
        self.at = a
        return self


def fake_tk(motion=True):
    settings = types.SimpleNamespace(get_property=lambda name: motion)
    flags = types.SimpleNamespace(BOTH_AXES=1, DISCRETE=2)

    class Scroll(W):
        new = classmethod(lambda cls, f: cls(f))

    class IconTheme(object):
        get_for_display = staticmethod(lambda d: types.SimpleNamespace(has_icon=lambda n: n == "notes"))

    Gtk = types.SimpleNamespace(
        Overlay=W, Fixed=W, Box=W, Picture=W, Image=W, Label=W, DrawingArea=W, GestureClick=W,
        EventControllerMotion=W, EventControllerScroll=Scroll, EventControllerScrollFlags=flags, IconTheme=IconTheme,
        Orientation=Const(), Align=Const(), Overflow=Const(), ContentFit=Const(), AccessibleRole=Const(),
        AccessibleProperty=Const(), Settings=types.SimpleNamespace(get_default=lambda: settings))
    Gdk = types.SimpleNamespace(
        MemoryTexture=types.SimpleNamespace(new=lambda *a: ("texture", a[0], a[1])),
        Texture=types.SimpleNamespace(new_from_filename=lambda p: ("file", p)), MemoryFormat=Const(),
        Display=types.SimpleNamespace(get_default=lambda: None))
    idle = []
    GLib = types.SimpleNamespace(Bytes=types.SimpleNamespace(new=bytes), idle_add=lambda f, *a: idle.append((f, a)))
    Gio = types.SimpleNamespace(FileIcon=types.SimpleNamespace(new=lambda f: f),
                                File=types.SimpleNamespace(new_for_path=lambda p: p))
    Graphene = types.SimpleNamespace(Point=Point, Point3D=Point, Matrix=Matrix,
                                     Vec3=types.SimpleNamespace(x_axis=lambda: "x", y_axis=lambda: "y"))
    return types.SimpleNamespace(Gtk=Gtk, Gdk=Gdk, GLib=GLib, Gio=Gio, Graphene=Graphene,
                                 Gsk=types.SimpleNamespace(Transform=types.SimpleNamespace(new=Transformed)),
                                 Pango=types.SimpleNamespace(EllipsizeMode=Const()), idle=idle)


class OnScreen(unittest.TestCase):
    def setUp(self):
        self.build()

    def build(self, motion=True, games=12):
        CLOCK.handlers, CLOCK.us = {}, 0
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = {"HOME": folder.name}
        self.tk = fake_tk(motion)
        self.told = []
        self.nav = N.Nav([games, 3])
        calls = types.SimpleNamespace(
            open=self.on_open, options=lambda *a: self.told.append(("options",) + a), focus=self.on_focus,
            wheel=self.on_wheel, hover=lambda *a: self.told.append(("hover",) + a),
            slow=lambda: self.told.append(("slow",)))
        self.st = S.Stage(self.tk, calls, self.env)
        self.made = []
        self.st._make = lambda job: self.made.append(job[0]) or S.Art("art %d" % len(self.made), False)
        self.m = L.metrics(1920, 1080)
        self.rows = (tuple(S.TileView(tile(M.KIND_GAME, "g%d" % i, "g%d" % i), title="Game %d" % i)
                           for i in range(games)),
                     (S.TileView(tile(tid="a0"), app_icon="notes", title="Notes"),
                      S.TileView(tile(M.KIND_PLACE, "a1", "/x"), title="Work"),
                      S.TileView(tile(M.KIND_ACTION, "a2", M.ACTION_DESKTOP), title="Desktop")))
        self.st.set_theme(T.make(M.DEFAULT_COLORS, {}), {})
        self.st.set_metrics(self.m)
        self.st.set_options(S.StageOptions())
        self.st.set_rows(self.rows)
        self.st.sync(self.nav, None, False)
        self.addCleanup(self.st.stop)

    def on_open(self, row, index):
        self.told.append(("open", row, index))
        self.st.sync(self.nav, self.nav.focus(row, index))

    def on_focus(self, row, index):
        self.told.append(("focus", row, index))
        self.st.sync(self.nav, self.nav.focus(row, index))

    def on_wheel(self, step):
        self.told.append(("wheel", step))
        self.st.sync(self.nav, self.nav.move(step))

    def show(self):
        self.st.widget.mapped = True
        self.st.widget.emit("map")
        self.ended = []
        self.st.show(lambda: self.ended.append("shown"))

    def pictures(self):
        self.st.decoder.join(5)
        todo, self.tk.idle[:] = list(self.tk.idle), []
        for f, a in todo:
            f(*a)

    def run_frames(self, limit=200):
        """Call the frame callback until it takes itself off."""
        count = 0
        while self.st.widget.ticks:
            count += 1
            self.assertLess(count, limit)
            CLOCK.us += 16667
            CLOCK.emit("before-paint")
            for i, cb in list(self.st.widget.ticks.items()):
                if not cb(self.st.widget, CLOCK):
                    self.st.widget.ticks.pop(i, None)
            CLOCK.emit("after-paint")
        return count

    def spot(self, row, offset):
        d = [d for d in self.st._frame.draws if (d.row, d.offset) == (row, offset)][0]
        left, top, right, bottom = L.drawn_box(self.m, d.place)
        return (left + right) / 2.0, (top + bottom) / 2.0

    def controller(self, signal):
        return [k for k in self.st.widget.kids if any(n == signal for n, _h in k.handlers.values())][0]

    def test_hidden_it_does_nothing(self):
        self.assertEqual((self.st.widget.ticks, len(self.st.jobs), self.made), ({}, 0, []))
        self.st.sync(self.nav, self.nav.move(1))
        self.st.nudge(1)
        self.assertEqual((self.st.widget.ticks, len(self.st.jobs)), ({}, 0))

    def test_show_settles_and_the_callback_goes(self):
        self.show()
        self.assertEqual(len(self.st.widget.ticks), 1)
        self.assertLess(self.run_frames(), 21)
        self.assertEqual(self.ended, ["shown"])
        self.assertEqual(self.st.stats()["timers"], 0)
        self.assertEqual(self.st.stats()["frames_since_settle"], 0)

    def test_twenty_four_tiles_are_made_once(self):
        self.show()
        kids = list(self.st.rows.kids)
        for _ in range(30):
            self.st.sync(self.nav, self.nav.move(1))
            self.run_frames()
        self.assertEqual(self.st.rows.kids, kids)
        self.assertEqual(len(self.st.tiles), M.TILE_POOL)

    def test_one_callback_however_often_a_key_is_pressed(self):
        self.show()
        for _ in range(5):
            self.st.sync(self.nav, self.nav.move(1))
            self.assertEqual(len(self.st.widget.ticks), 1)
        self.run_frames()

    def test_the_transforms_are_the_planned_steps(self):
        d = self.st._frame.draws[0]
        t = self.st.rows.transforms[id(self.st.tiles[d.slot].widget)]
        want = S.transform_steps(self.m, d.place, d.tilt, d.dy)
        (name, (flat,)), = t.steps
        self.assertEqual(name, "matrix")
        numbers = S.level([v for row in zip(*whole(want)) for v in row])
        for got, number in zip(flat.numbers, numbers):
            self.assertAlmostEqual(got, number, 6)
        with self.assertRaises(ValueError):
            S.apply_steps(self.tk, (("turn", ()),))

    def test_pictures_come_once_and_from_the_cache_after_that(self):
        self.show()
        self.pictures()
        first = len(self.made)
        self.assertGreater(first, 4)
        shown = [t for t in self.st.tiles if t.key and t.key[0] == 0 and t.key[1] != S.LINK_KEY]
        self.assertTrue(all(t.has_art for t in shown))
        self.run_frames()
        for step in (1, -1):
            self.st.sync(self.nav, self.nav.move(step))
            self.run_frames()
            self.pictures()
        self.assertLessEqual(len(self.made), first + 2)

    def test_stop_ends_everything_and_can_be_called_twice(self):
        self.show()
        self.st.sync(self.nav, self.nav.move(1))
        self.st.stop()
        self.st.stop()
        self.assertEqual((self.st.widget.ticks, len(self.st.jobs), self.st.decoder.pending()), ({}, 0, 0))
        self.assertEqual(self.ended, [])
        self.pictures()                                              # late ones are dropped
        self.assertFalse(any(t.has_art for t in self.st.tiles))
        self.st.widget.emit("unmap")
        self.assertEqual(CLOCK.handlers, {})

    def test_freed_pictures_come_back_at_the_next_show(self):
        self.show()
        self.run_frames()
        self.pictures()
        self.st.free_covers()                                        # on screen: they stay
        self.assertTrue(any(t.has_art for t in self.st.tiles))
        self.st.stop()
        self.st.free_covers()
        self.assertEqual((len(self.st.cache), any(t.has_art for t in self.st.tiles)), (0, False))
        self.show()
        self.pictures()
        self.assertTrue(any(t.has_art for t in self.st.tiles))

    def test_leave_ends_with_the_plain_wallpaper(self):
        self.show()
        self.run_frames()
        self.pictures()
        self.st.leave(lambda: self.ended.append("left"))
        self.pictures()
        self.assertEqual(self.ended, ["shown"])
        self.run_frames()
        self.assertEqual(self.ended, ["shown", "left"])
        self.assertEqual(self.st.backdrop.paintable, self.st._plain.texture)
        self.st.stop()
        self.assertNotEqual(self.st.backdrop.paintable, "art %d" % len(self.made))

    def test_leave_does_not_wait_for_ever_and_ends_at_once_when_not_on_screen(self):
        self.show()
        self.run_frames()
        self.st.leave(lambda: self.ended.append("left"))
        self.assertLess(self.run_frames(), 40)
        self.assertEqual(self.ended[-1], "left")
        self.st.stop()
        self.st.widget.mapped = False
        self.st.leave(lambda: self.ended.append("again"))
        self.assertEqual(self.ended[-1], "again")

    def test_motion_off_needs_no_callback(self):
        self.build(motion=False)
        self.show()
        self.assertEqual((self.st.widget.ticks, self.ended), ({}, ["shown"]))
        self.st.sync(self.nav, self.nav.move(1))
        self.assertEqual(self.st.widget.ticks, {})

    def test_search_takes_the_place_of_rows_and_title(self):
        self.show()
        self.run_frames()
        self.st.sink()
        self.run_frames()
        self.assertEqual((self.st.rows.shown, self.st.title.shown, self.st.info.shown), (False, False, False))
        self.st.rise()
        self.run_frames()
        self.assertEqual((self.st.rows.shown, self.st.title.shown), (True, True))

    def test_the_pointer(self):
        self.show()
        self.run_frames()
        motion = self.controller("motion")
        x, y = self.spot(0, 1)
        motion.emit("enter", x, y)
        motion.emit("motion", x, y)
        self.assertEqual(self.told, [])                              # it only rests there
        motion.emit("motion", x + 3, y)
        self.assertEqual(self.told, [("hover", 0, 1)])
        self.run_frames()
        x, y = self.spot(1, 0)
        motion.emit("motion", x, y)
        self.assertEqual(self.told[1:], [("focus", 1, 0), ("hover", 1, 0)])
        self.run_frames()
        motion.emit("leave")
        self.assertEqual(self.told[-1], ("hover", 1, None))
        self.run_frames()

    def test_a_key_ends_the_hover(self):
        self.show()
        self.run_frames()
        motion = self.controller("motion")
        x, y = self.spot(0, 1)
        motion.emit("enter", 1, 1)
        motion.emit("motion", x, y)
        self.st.sync(self.nav, self.nav.move(1))
        self.run_frames()
        self.assertTrue(all(d.tilt == S.NO_TILT for d in self.st._frame.draws))

    def test_clicks(self):
        self.show()
        self.run_frames()
        click = self.controller("pressed")
        x, y = self.spot(0, 2)
        click.button = 3
        click.emit("pressed", 1, x, y)
        click.emit("released", 1, x, y)
        click.button = 1
        click.emit("pressed", 1, 1, 1)
        click.emit("released", 1, x, y)                              # pressed elsewhere: nothing
        click.emit("pressed", 1, x, y)
        click.emit("released", 1, x, y)
        self.assertEqual(self.told, [("options", 0, 2), ("open", 0, 2)])
        self.assertAlmostEqual(self.st.planner._rows[0].turn, 2.0, 6)
        self.run_frames()

    def test_the_wheel_turns_the_row_under_the_pointer(self):
        self.show()
        self.run_frames()
        self.controller("motion").emit("enter", 400, self.m.rows[1].axis_y)
        self.assertEqual(self.controller("scroll").emit("scroll", 0, 1), [True])
        self.assertEqual(self.told, [("focus", 1, 0), ("wheel", 1)])
        self.assertEqual(self.nav.index(1), 1)

    def test_slow_frames_are_told_once(self):
        self.show()
        self.run_frames()
        for _ in range(4):
            self.st.meter.moves()
            for _ in range(5):
                self.st.meter.before(0.0)
                self.st.meter.after(0.05)
            self.st._judge()
        self.assertEqual(self.told, [("slow",)])

    def test_the_first_showing_is_not_a_slow_move(self):
        """Its first frame loads the drawing programs (1.4 s in the test machine). Then one slow move is one, not two."""
        def slow_frames(count=5):
            for _ in range(count):
                self.st.meter.before(0.0)
                self.st.meter.after(0.05)
        self.show()
        slow_frames(100)
        self.run_frames()
        self.st.meter.moves()
        slow_frames()
        self.st._judge()
        self.assertEqual(self.told, [])
        slow_frames()
        self.st._judge()
        self.assertEqual(self.told, [("slow",)])

    def test_a_tile_has_a_clear_frame_round_its_plate(self):
        got = []
        snapshot = types.SimpleNamespace(append_texture=lambda t, r: got.append((t, r.at)),
                                         push_opacity=lambda v: groups.append(v), pop=lambda: groups.append("end"))
        groups = []
        self.tk.Graphene.Rect = Point
        W.do_snapshot = lambda w, s: got.append("the tile")
        self.addCleanup(delattr, W, "do_snapshot")
        tile = self.st.tiles[0].widget
        tile.get_width, tile.get_height = lambda: 100, lambda: 60
        tile.turned = False
        tile.do_snapshot(snapshot)
        self.assertEqual((got, groups), (["the tile"], []))          # it faces us: drawn as it is
        del got[:]
        tile.queue_draw = lambda: groups.append("again")
        tile.turn(True)
        tile.turn(True)
        tile.do_snapshot(snapshot)
        self.assertEqual(groups, ["again", S.ONE_PICTURE, "end"])
        self.assertTrue(0.998 < S.ONE_PICTURE < 1)
        (clear, (x, y, w, h)), after = got
        self.assertEqual((clear[-1] if isinstance(clear[-1], bytes) else clear, after), (clear, "the tile"))
        self.assertTrue(x <= -1 and y <= -1 and x + w >= 101 and y + h >= 60 + T.EDGE_U + 1)

    def test_only_the_turned_tiles_are_drawn_as_one_picture(self):
        self.show()
        front = [t for t in self.st.tiles if t.key == (0, "g0")][0]
        side = [t for t in self.st.tiles if t.key == (0, "g2")][0]
        self.assertEqual((front.widget.turned, side.widget.turned), (False, True))

    def test_what_the_tiles_show(self):
        self.show()
        faces = {t.key: t for t in self.st.tiles if t.key}
        link = faces[(0, S.LINK_KEY)] if (0, S.LINK_KEY) in faces else faces[(1, S.LINK_KEY)]
        self.assertIn("link", link.widget.classes)
        self.assertEqual(faces[(1, "a0")].name.text, "Notes")
        self.assertIn("lifted", faces[(0, "g0")].widget.classes)
        broken = (self.rows[0][0]._replace(broken=True, new=False),) + self.rows[0][1:]
        self.st.set_rows((broken, self.rows[1]))
        self.assertIn("broken", faces[(0, "g0")].widget.classes)
        self.assertEqual(faces[(0, "g0")].name.text, M.TEXT_CHANGE_LINK)
        self.st.set_rows(self.rows)
        self.assertNotIn("broken", faces[(0, "g0")].widget.classes)

    def test_a_picture_for_a_sheet(self):
        got = []
        self.st.picture(tile(), None, "notes", 40, 40, got.append)
        self.pictures()
        self.assertEqual(got, ["art 1"])
        self.st.picture(tile(), None, "notes", 40, 40, got.append)   # at once now
        self.assertEqual(got, ["art 1", "art 1"])

    def test_a_game_with_only_an_icon(self):
        """On the stage nothing else says its name, so its cover is drawn with it; in a sheet's row the name stands
        beside the picture, so there the icon does."""
        view = S.TileView(tile(M.KIND_GAME, "g0", "g0"), app_icon="notes", title="Night Walk")
        jobs = []
        self.st._make = lambda job: jobs.append(job) or S.Art("art", False)
        self.show()
        self.st.set_rows(((view,), ()))
        self.pictures()
        self.st.picture(view.tile, None, "notes", 40, 40, lambda _art: None)
        self.pictures()
        mine = [j for j in jobs if j[0] == "art" and j[4] == "Night Walk" or j[0] == "art" and j[-2:] == (40, 40)]
        self.assertEqual([j[6] for j in mine], [S.cover_name_px(self.m, 0), 0])
        asked = []

        def pick(_tile, _game, _icon, _environ, named):
            asked.append(named)
            return M.Cover(M.COVER_DRAWN, "") if named else M.Cover(M.COVER_ICON, "/icon.png")
        with mock.patch.object(S.C, "pick", pick), \
                mock.patch.object(S.C, "decode_default", lambda path, _w, _h: path), \
                mock.patch.object(S.peakcard, "ensure", lambda *_a, **k: "/drawn-%d.png" % k["name_px"]), \
                mock.patch.object(self.st, "_art", lambda picture, whole: (picture, whole)):
            made = [S.Stage._make(self.st, j) for j in mine]
        self.assertEqual((asked, made), ([True, False], [("/drawn-%d.png" % mine[0][6], False), ("/icon.png", True)]))

    def test_the_answers_for_stats(self):
        self.assertLessEqual(set(self.st.stats()), set(M.STATS_KEYS))


class Source(unittest.TestCase):
    def test_every_class_it_uses_is_in_the_style_sheet(self):
        with open(S.__file__, encoding="utf-8") as fh:
            text = fh.read()
        css = T.css(T.make(M.DEFAULT_COLORS, {}), L.metrics(1920, 1080))
        for name in set(re.findall(r'"(yt-[a-z-]+)"', text)):
            self.assertIn("." + name, css)

    def test_no_toolkit_is_loaded(self):
        self.assertNotIn("gi", sys.modules)
        self.assertNotIn("cairo", sys.modules)


if __name__ == "__main__":
    unittest.main()
