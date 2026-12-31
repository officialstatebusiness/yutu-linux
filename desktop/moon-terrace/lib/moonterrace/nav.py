"""The focus model of the game menu (design 3.1, 3.4 Move, 4.1, 4.2): ring rows, the seam, what each row
remembers, the nudge at the top and bottom, Move mode and the timing of a held direction.

Pure: the standard library and `model` only. No GTK, no clock, no timer, no queue: the caller passes every press
and every repeat, and each call changes the state at once (a new press retargets the row; nothing queues up).

A row of n tiles is a ring of n + 1 places: indexes 0..n-1 are the tiles and index n is the Link tile ("+"),
which closes the ring and marks the seam. The tile after the Link tile is the first one again.

NavMove fields: for NAV_MOVE, `row` is the row and `old`/`new` are indexes in it; for NAV_ROW and NAV_NUDGE,
`old`/`new` are row numbers and `row` is the row in focus afterwards (a nudge has old == new == row); NAV_NONE
means nothing changed.
"""

import math
import numbers

from . import model as M


def _int(value, what):
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError("%s is not a whole number: %r" % (what, value))
    return int(value)


def _check_lengths(lengths):
    if isinstance(lengths, (str, bytes, dict)):
        raise ValueError("lengths must be a sequence of whole numbers")
    try:
        out = [_int(n, "length") for n in lengths]
    except TypeError:
        raise ValueError("lengths must be a sequence of whole numbers")
    if not out:
        raise ValueError("no rows")
    if len(out) > M.MAX_ROWS:
        raise ValueError("too many rows: %d" % len(out))
    for n in out:
        if not 0 <= n <= M.MAX_TILES_PER_ROW:
            raise ValueError("a row length outside 0..%d: %d" % (M.MAX_TILES_PER_ROW, n))
    return out


class Nav(object):
    """Which tile of which row is on the axis. `lengths` = tiles per row, the Link tile not counted."""

    def __init__(self, lengths, focus_row=0):
        self._lengths = _check_lengths(lengths)
        row = _int(focus_row, "focus_row")
        if not 0 <= row < len(self._lengths):
            raise ValueError("bad focus row: %r" % (focus_row,))
        self._focus = row
        self._index = [0] * len(self._lengths)     # each row remembers its own axis index
        self._carry = None                         # (row, index the tile started at) while moving a tile

    # ------------------------------------------------------------ reading

    @property
    def focus_row(self):
        return self._focus

    @property
    def lengths(self):
        return tuple(self._lengths)

    @property
    def indexes(self):
        """The remembered axis index of every row."""
        return tuple(self._index)

    @property
    def carrying(self):
        return self._carry is not None

    def _row(self, row):
        if row is None:
            return self._focus
        r = _int(row, "row")
        if not 0 <= r < len(self._lengths):
            raise ValueError("bad row: %r" % (row,))
        return r

    def index(self, row=None):
        return self._index[self._row(row)]

    def ring_len(self, row):
        return self._lengths[self._row(row)] + 1

    def is_link(self, row, index):
        return index == self._lengths[self._row(row)]

    # ------------------------------------------------------------ moving

    def _none(self):
        r = self._focus
        return M.NavMove(M.NAV_NONE, r, self._index[r], self._index[r])

    def move(self, step):
        """Along the focused row, wrapping round the ring; `wrapped` is True when it crosses the seam. While a
        tile is being moved this carries it instead."""
        step = _int(step, "step")
        if self._carry is not None:
            return self.carry(step)
        row = self._focus
        size = self._lengths[row] + 1
        old = self._index[row]
        if step == 0 or size == 1:
            return self._none()
        raw = old + step
        new = raw % size
        if new == old:
            return self._none()
        self._index[row] = new
        return M.NavMove(M.NAV_MOVE, row, old, new, not 0 <= raw < size)

    def change_row(self, step):
        """Up (-1) or down (+1). Past the top or bottom row: a nudge of 4u and nothing else."""
        step = _int(step, "step")
        if step == 0 or self._carry is not None:
            return self._none()
        old = self._focus
        new = old + step
        if not 0 <= new < len(self._lengths):
            return M.NavMove(M.NAV_NUDGE, old, old, old)
        self._focus = new
        return M.NavMove(M.NAV_ROW, new, old, new)

    def page(self, direction, whole):
        """A screenful (`whole` places, RowMetrics.whole) along the focused row. DECIDED: a page stops at the
        seam (the first tile going back, the Link tile going on) instead of wrapping, like Home and End."""
        direction = _int(direction, "direction")
        whole = max(1, _int(whole, "whole"))
        if direction == 0 or self._carry is not None:
            return self._none()
        row = self._focus
        last = self._lengths[row]
        old = self._index[row]
        new = min(old + whole, last) if direction > 0 else max(old - whole, 0)
        if new == old:
            return self._none()
        self._index[row] = new
        return M.NavMove(M.NAV_MOVE, row, old, new)

    def first(self):
        """Home: the first tile of the focused row."""
        return self._jump(0)

    def last(self):
        """End: the Link tile of the focused row."""
        return self._jump(self._lengths[self._focus])

    def _jump(self, new):
        if self._carry is not None:
            return self._none()
        row = self._focus
        old = self._index[row]
        if new == old:
            return self._none()
        self._index[row] = new
        return M.NavMove(M.NAV_MOVE, row, old, new)

    def focus(self, row, index):
        """A pointer click, or back to the tile that was opened. A place that does not exist (a stale click)
        changes nothing."""
        row = _int(row, "row")
        index = _int(index, "index")
        if self._carry is not None or not 0 <= row < len(self._lengths):
            return self._none()
        if not 0 <= index <= self._lengths[row]:
            return self._none()
        if row != self._focus:
            old_row = self._focus
            self._focus = row
            self._index[row] = index
            return M.NavMove(M.NAV_ROW, row, old_row, row)
        old = self._index[row]
        if index == old:
            return self._none()
        self._index[row] = index
        return M.NavMove(M.NAV_MOVE, row, old, index)

    def set_lengths(self, lengths, keep=None):
        """After a link or unlink. Remembered indexes are clamped to their rings; `keep=(row, index)` sets one
        row's index (clamped; a row that does not exist is ignored). A tile being moved is put down where it is.
        Raises ValueError like the constructor."""
        new = _check_lengths(lengths)
        old_index = self._index
        self._lengths = new
        self._index = [min(old_index[r], n) if r < len(old_index) else 0 for r, n in enumerate(new)]
        self._focus = min(self._focus, len(new) - 1)
        self._carry = None
        if keep is not None:
            row, index = keep
            row = _int(row, "row")
            index = _int(index, "index")
            if 0 <= row < len(new):
                self._index[row] = max(0, min(index, new[row]))

    def visible(self, row, half):
        """(offset, index or None) for offsets -half..half around the row's axis. A ring of L places fills
        offsets -(L-1)//2 .. L//2 and leaves the rest None, so no tile is ever drawn twice."""
        r = self._row(row)
        half = max(0, min(_int(half, "half"), M.MAX_TILES_PER_ROW + 1))
        size = self._lengths[r] + 1
        lo = -((size - 1) // 2)
        hi = size // 2
        axis = self._index[r]
        return tuple((off, (axis + off) % size if lo <= off <= hi else None) for off in range(-half, half + 1))

    # ------------------------------------------------------------ Move (3.4)

    def start_carry(self):
        """Pick up the tile on the axis of the focused row. False on the Link tile, which stays at the seam."""
        if self._carry is not None:
            return False
        row = self._focus
        index = self._index[row]
        if index >= self._lengths[row]:
            return False
        self._carry = (row, index)
        return True

    def carry(self, step):
        """Left and right carry the tile along its row. Move stops at the Link tile (12.1): the tile goes no
        further than the last place before the seam, nor back past the first, and never wraps round the ring
        (design 3.4 and 12.1 win over CONTRACT.md's "wraps among the real tiles")."""
        step = _int(step, "step")
        if self._carry is None:
            return self._none()
        row = self._carry[0]
        n = self._lengths[row]
        old = self._index[row]
        if step == 0 or n <= 1:
            return self._none()
        new = max(0, min(old + step, n - 1))
        if new == old:
            return self._none()
        self._index[row] = new
        return M.NavMove(M.NAV_MOVE, row, old, new)

    def drop(self):
        """South: put the tile down here. (row, old_index, new_index), or None when nothing is carried."""
        if self._carry is None:
            return None
        row, start = self._carry
        self._carry = None
        return row, start, self._index[row]

    def cancel(self):
        """East: put the tile back where it was. (row, index), or None when nothing is carried."""
        if self._carry is None:
            return None
        row, start = self._carry
        self._carry = None
        self._index[row] = start
        return row, start

# ---------------------------------------------------------------- a held direction (4.2)

REPEAT_DELAY_MS = M.REPEAT_DELAY_MS        # 380: before the first repeat
REPEAT_START_MS = M.REPEAT_START_MS        # 110: then every 110 ms ...
REPEAT_MIN_MS = M.REPEAT_MIN_MS            # ... speeding up to every 50 ms
REPEAT_STEP_MS = M.REPEAT_STEP_MS          # 15 ms faster each time (DECIDED in CONTRACT.md)
_MAX_HELD_MS = 10 ** 9


def repeat_delay_ms(n):
    """The wait before repeat n (0-based) of a held direction: 380, then 110, 95, 80, 65, 50, 50 ..."""
    n = _int(n, "n")
    if n <= 0:
        return REPEAT_DELAY_MS
    return max(REPEAT_MIN_MS, REPEAT_START_MS - REPEAT_STEP_MS * (n - 1))


def repeat_at_ms(n):
    """How long after the press repeat n (0-based) is due: 380, 490, 585, 665, 730, 780, 830 ..."""
    n = max(0, min(_int(n, "n"), _MAX_HELD_MS))
    total = 0
    i = 0
    while i <= n:
        d = repeat_delay_ms(i)
        if d == REPEAT_MIN_MS and i > 0:
            return total + d * (n - i + 1)
        total += d
        i += 1
    return total


def repeats_due(held_ms):
    """How many repeats are due once a direction has been held for `held_ms` (0 for anything not a number)."""
    if isinstance(held_ms, bool) or not isinstance(held_ms, numbers.Real):
        return 0
    held = float(held_ms)
    if math.isnan(held) or held < REPEAT_DELAY_MS:
        return 0
    held = min(held, float(_MAX_HELD_MS))
    count = 0
    total = 0
    while True:
        d = repeat_delay_ms(count)
        if d == REPEAT_MIN_MS and count > 0:
            return count + int((held - total) // d)
        if total + d > held:
            return count
        total += d
        count += 1
