"""The focus model of the game menu (design 3.1, 3.4 Move, 4.1, 4.2; 12.1 row "Navigation"). No GTK, no files.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_nav.py"
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonterrace import layout as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import nav as N  # noqa: E402

SIZES = ((1920, 1080), (1280, 800), (1366, 768), (2560, 1440), (3440, 1440))


class RingsAndSeam(unittest.TestCase):

    def test_ring_has_the_link_tile_last(self):
        n = N.Nav([5, 3])
        self.assertEqual((n.ring_len(0), n.ring_len(1)), (6, 4))
        self.assertTrue(n.is_link(0, 5))
        self.assertFalse(n.is_link(0, 4))
        self.assertTrue(n.is_link(1, 3))
        self.assertEqual(n.focus_row, 0)
        self.assertEqual(n.index(), 0)

    def test_move_wraps_across_the_seam(self):
        n = N.Nav([3, 2])
        got = [n.move(1) for _ in range(4)]
        self.assertEqual([(g.kind, g.old, g.new, g.wrapped) for g in got],
                         [(M.NAV_MOVE, 0, 1, False), (M.NAV_MOVE, 1, 2, False), (M.NAV_MOVE, 2, 3, False),
                          (M.NAV_MOVE, 3, 0, True)])          # Link tile (3), then the first tile again
        back = n.move(-1)
        self.assertEqual((back.old, back.new, back.wrapped), (0, 3, True))
        self.assertTrue(n.is_link(0, n.index()))

    def test_empty_row_holds_only_the_link_tile(self):
        n = N.Nav([0, 2])
        self.assertEqual(n.ring_len(0), 1)
        self.assertEqual(n.move(1).kind, M.NAV_NONE)
        self.assertEqual(n.move(-1).kind, M.NAV_NONE)
        self.assertTrue(n.is_link(0, n.index()))
        self.assertEqual(n.visible(0, 4), tuple((o, 0 if o == 0 else None) for o in range(-4, 5)))

    def test_step_zero_and_full_loop_change_nothing(self):
        n = N.Nav([3])
        self.assertEqual(n.move(0).kind, M.NAV_NONE)
        self.assertEqual(n.move(4).kind, M.NAV_NONE)
        self.assertEqual(n.index(), 0)

    def test_no_tile_drawn_twice_at_every_screen_size(self):
        for w, h in SIZES:
            m = L.metrics(w, h)
            for length in list(range(0, 24)) + [199, 200]:
                for axis in sorted({0, length // 2, length}):
                    n = N.Nav([length, length])
                    n.focus(0, axis)
                    for row in (0, 1):
                        half = m.rows[row].half
                        vis = n.visible(row, half)
                        self.assertEqual([o for o, _i in vis], list(range(-half, half + 1)))
                        idx = [i for _o, i in vis if i is not None]
                        self.assertEqual(len(idx), len(set(idx)), (w, h, length, axis))
                        self.assertEqual(len(idx), min(length + 1, 2 * half + 1))
                        self.assertEqual(dict(vis)[0], n.index(row))

    def test_visible_follows_the_ring(self):
        n = N.Nav([5])
        n.focus(0, 4)
        self.assertEqual(n.visible(0, 4), ((-4, None), (-3, None), (-2, 2), (-1, 3), (0, 4), (1, 5), (2, 0),
                                           (3, 1), (4, None)))
        n = N.Nav([10])
        self.assertEqual(n.visible(0, 2), ((-2, 9), (-1, 10), (0, 0), (1, 1), (2, 2)))   # Link tile at -1

    def test_home_end_and_page(self):
        n = N.Nav([20])
        mv = n.page(1, 7)
        self.assertEqual((mv.kind, mv.old, mv.new), (M.NAV_MOVE, 0, 7))
        n.page(1, 7)
        mv = n.page(1, 7)
        self.assertEqual(mv.new, 20)                      # stops at the Link tile, never wraps
        self.assertEqual(n.page(1, 7).kind, M.NAV_NONE)
        self.assertEqual(n.page(-1, 7).new, 13)
        self.assertEqual(n.first().new, 0)
        self.assertEqual(n.page(-1, 7).kind, M.NAV_NONE)
        self.assertEqual(n.last().new, 20)
        self.assertEqual(n.last().kind, M.NAV_NONE)

    def test_bad_lengths(self):
        for bad in ([], [201], [-1], [1.5], [True], "12", None, [0] * (M.MAX_ROWS + 1)):
            with self.assertRaises(ValueError, msg=bad):
                N.Nav(bad)
        with self.assertRaises(ValueError):
            N.Nav([1, 1], focus_row=2)
        N.Nav([200, 0])


class WhatEachRowRemembers(unittest.TestCase):

    def test_rows_keep_their_own_index(self):
        n = N.Nav([8, 6])
        n.move(3)
        self.assertEqual(n.change_row(1), M.NavMove(M.NAV_ROW, 1, 0, 1))
        self.assertEqual(n.index(), 0)
        n.move(-1)
        self.assertEqual(n.index(), 6)                    # the Link tile of the Apps row
        n.change_row(-1)
        self.assertEqual(n.index(), 3)
        self.assertEqual(n.indexes, (3, 6))

    def test_click_focuses_and_stale_click_is_ignored(self):
        n = N.Nav([8, 6])
        self.assertEqual(n.focus(1, 4), M.NavMove(M.NAV_ROW, 1, 0, 1))
        self.assertEqual(n.index(1), 4)
        self.assertEqual(n.focus(1, 2), M.NavMove(M.NAV_MOVE, 1, 4, 2))
        self.assertEqual(n.focus(1, 7).kind, M.NAV_NONE)
        self.assertEqual(n.focus(5, 0).kind, M.NAV_NONE)
        self.assertEqual((n.focus_row, n.index()), (1, 2))

    def test_set_lengths_clamps_and_keeps(self):
        n = N.Nav([8, 6])
        n.last()
        n.change_row(1)
        n.move(4)
        n.set_lengths([3, 6])
        self.assertEqual(n.indexes, (3, 4))               # clamped to the new Link tile
        n.set_lengths([3, 6], keep=(0, 1))
        self.assertEqual(n.index(0), 1)
        n.set_lengths([3, 6], keep=(0, 99))
        self.assertEqual(n.index(0), 3)
        n.set_lengths([3, 6], keep=(9, 0))                # a row that does not exist: ignored
        self.assertEqual(n.indexes, (3, 4))
        n.set_lengths([2])
        self.assertEqual((n.focus_row, n.indexes), (0, (2,)))
        with self.assertRaises(ValueError):
            n.set_lengths([])


class NudgeAtTopAndBottom(unittest.TestCase):

    def test_nudge_changes_nothing(self):
        n = N.Nav([4, 4])
        n.move(2)
        self.assertEqual(n.change_row(-1), M.NavMove(M.NAV_NUDGE, 0, 0, 0))
        self.assertEqual((n.focus_row, n.index()), (0, 2))
        n.change_row(1)
        self.assertEqual(n.change_row(1), M.NavMove(M.NAV_NUDGE, 1, 1, 1))
        self.assertEqual(n.focus_row, 1)
        self.assertEqual(n.change_row(0).kind, M.NAV_NONE)

    def test_nudge_is_4u(self):
        self.assertEqual(M.NUDGE_U, 4)
        self.assertEqual(L.nudge_px(L.metrics(1920, 1080)), 4)
        self.assertEqual(L.nudge_px(L.metrics(1280, 800)), 3)


class MoveMode(unittest.TestCase):

    def test_link_tile_cannot_be_picked_up(self):
        n = N.Nav([3])
        n.last()
        self.assertFalse(n.start_carry())
        self.assertFalse(n.carrying)
        self.assertFalse(N.Nav([0]).start_carry())

    def test_carry_stops_at_the_link_tile(self):
        n = N.Nav([4, 2])
        n.move(2)
        self.assertTrue(n.start_carry())
        self.assertFalse(n.start_carry())                 # already carrying
        mv = n.carry(1)
        self.assertEqual(mv, M.NavMove(M.NAV_MOVE, 0, 2, 3, False))
        for _ in range(5):                                # 12.1: Move stops at the Link tile, never wraps
            self.assertEqual(n.carry(1).kind, M.NAV_NONE)
            self.assertEqual(n.index(), 3)
            self.assertFalse(n.is_link(0, n.index()))
        self.assertEqual(n.carry(7).kind, M.NAV_NONE)     # a big step stops there too
        self.assertEqual(n.move(-1).new, 2)               # left and right carry while moving
        self.assertEqual(n.change_row(1).kind, M.NAV_NONE)
        self.assertEqual(n.last().kind, M.NAV_NONE)
        self.assertEqual(n.drop(), (0, 2, 2))
        self.assertFalse(n.carrying)
        self.assertIsNone(n.drop())

    def test_carry_stops_at_the_first_tile(self):
        n = N.Nav([4])
        n.move(1)
        self.assertTrue(n.start_carry())
        self.assertEqual(n.carry(-1), M.NavMove(M.NAV_MOVE, 0, 1, 0, False))
        self.assertEqual(n.carry(-1).kind, M.NAV_NONE)    # not round to the far end of the ring
        self.assertEqual(n.carry(-9).kind, M.NAV_NONE)
        self.assertEqual(n.index(), 0)
        self.assertEqual(n.carry(9), M.NavMove(M.NAV_MOVE, 0, 0, 3, False))
        self.assertEqual(n.drop(), (0, 1, 3))

    def test_cancel_puts_it_back(self):
        n = N.Nav([5])
        n.move(1)
        n.start_carry()
        n.carry(-1)
        n.carry(-1)
        self.assertEqual(n.cancel(), (0, 1))
        self.assertEqual(n.index(), 1)
        self.assertIsNone(n.cancel())

    def test_single_tile_does_not_move(self):
        n = N.Nav([1])
        self.assertTrue(n.start_carry())
        self.assertEqual(n.carry(1).kind, M.NAV_NONE)
        self.assertEqual(n.drop(), (0, 0, 0))


class RepeatTiming(unittest.TestCase):

    def test_delays(self):
        self.assertEqual([N.repeat_delay_ms(i) for i in range(8)], [380, 110, 95, 80, 65, 50, 50, 50])
        self.assertEqual(N.repeat_delay_ms(-3), 380)
        self.assertEqual((N.REPEAT_DELAY_MS, N.REPEAT_START_MS, N.REPEAT_MIN_MS),
                         (M.REPEAT_DELAY_MS, M.REPEAT_START_MS, M.REPEAT_MIN_MS))
        self.assertEqual(M.MOVE_MS, 240)

    def test_schedule(self):
        self.assertEqual([N.repeat_at_ms(i) for i in range(8)], [380, 490, 585, 665, 730, 780, 830, 880])
        for held, want in ((0, 0), (379, 0), (380, 1), (489, 1), (490, 2), (779, 5), (780, 6), (10780, 206)):
            self.assertEqual(N.repeats_due(held), want, held)
        for n in range(0, 40):
            self.assertEqual(N.repeats_due(N.repeat_at_ms(n)), n + 1)
            self.assertEqual(N.repeats_due(N.repeat_at_ms(n) - 1), n)
        self.assertEqual(N.repeats_due(float("nan")), 0)
        self.assertEqual(N.repeats_due(None), 0)
        self.assertGreater(N.repeats_due(float("inf")), 0)


if __name__ == "__main__":
    unittest.main()
