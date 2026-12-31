"""The tile stage of the game menu (design 3.1, 4.2 and 6, CONTRACT.md 10.2): two ring rows of tiles, the title and
the info line on the axis, the terrace lines, the shadows and the backdrop.

Two halves:

  1. Decisions, without the toolkit and tested on their own: where a tile is between two places, which tile sits in
     which of the 24 pool slots, what moves in this frame and when nothing moves any more (`Planner`), what a tile
     shows (`face_of`), what the pointer is over (`hit`), the transform as plain steps (`transform_steps`), and the
     frame times (`FrameMeter`).
  2. `Stage`: the widgets. They are made once. One tick callback moves them; it takes itself off when the Planner
     says that nothing moves. No timer, no thread of its own (pictures use covers.Decoder, whose thread ends when its
     list is empty), and no file access but pictures, on that thread.

How a row moves. A row is a strip of places; the tile `offset` places from the axis is drawn at `offset + turn`, and
`turn` runs to 0 within 240 ms. A new move adds its step to the turn that is left, so it starts from where the tiles
are now and nothing queues up. All tiles of a row share that one number, so they can never run into each other. A
short ring (every tile on screen) has a seam: a tile that crosses it shrinks away on one side, then grows in on the
other. The maths of a place is layout.py's; this file only blends between two of its places.

Time is the Planner's own: milliseconds that pass only while the callback runs.
"""

import collections
import math
import os
import sys
import time
import typing

from . import covers as C
from . import layout as L
from . import links
from . import model as M
from . import peakcard
from . import theme as T

MOONRISE = (0.22, 1.0, 0.36, 1.0)            # moves and opens
TIDE = (0.45, 0.0, 0.25, 1.0)                # closes
WAVE_DELAY_MS = 15                           # the rise at show: each place starts this much after the one inside it
WAVE_PLACES = 4
WAVE_U = 28                                  # how far below its place a tile starts
SOFT_PX = 2                                  # the clear frame round a tile, so that a slanted edge has no steps
ONE_PICTURE = 0.999                          # solid to the eye, but the toolkit draws such a group as one picture
SHADOW_H_U = 28
SHADOW_REST, SHADOW_LIFTED = 0.92, 1.16      # its width, as a share of the drawn tile
SHADOW_ALPHA, SHADOW_ALPHA_LIFTED = 0.60, 0.42
SHADOW_PX = (64, 16)                         # the ready-made picture; it is stretched
ICON_U = 64
CARD_U = (560, 180)                          # the "Starting" card (3.6)
MIN_GROW = 0.02                              # a scale of 0 has no inverse, which the toolkit needs for picking
FIRST_FRAME_MS = 1000.0 / 60                 # what the first frame of a motion counts for
MAX_FRAME_MS = 250.0                         # a longer pause between two frames is not motion
LEAVE_WAIT_MS = 400.0                        # how long the last frame waits for the plain wallpaper
MIN_FRAMES_TO_JUDGE = 3
FRAME_SAMPLES = 240
MAX_JOBS = 80                                # pictures asked for and not here yet; under covers.MAX_QUEUE
MAX_PICTURE_SCALE = 2.0
EPS = 1e-6
LINK_KEY = "+"                               # no tile id can be this
NO_TILT = M.Tilt(0.0, 0.0, 1.0)

# ================================================================ records


class TileView(typing.NamedTuple):
    """What one tile shows. app.py builds them; the Link tile is left out of the rows (the stage adds it)."""
    tile: M.Tile
    game: typing.Optional[M.Game] = None
    app_icon: str = ""                       # a menu entry's Icon value
    title: str = ""
    info: str = ""
    running: bool = False
    new: bool = False
    broken: bool = False
    is_link: bool = False


LINK_VIEW = TileView(M.Tile(LINK_KEY, "link"), title=M.TEXT_LINK_TILE_NAME, is_link=True)


class StageOptions(typing.NamedTuple):
    depth: str = M.DEPTH_DEEP
    tilt: bool = True
    motion: bool = True
    speed: float = 1.0
    flat: bool = False                       # layout.flat_needed(...)


class Face(typing.NamedTuple):
    kind: str                                # the CSS class of the tile's kind
    mode: str                                # FACE_COVER, FACE_ICON or FACE_WORD
    icon: typing.Tuple[str, str]             # ("theme" | "file" | "drawn", value), or ("", "")
    name: str
    dot: str                                 # "running", "new" or ""
    label: str                               # for screen readers


FACE_COVER, FACE_ICON, FACE_WORD = "cover", "icon", "word"


class Draw(typing.NamedTuple):
    """One tile of one frame."""
    slot: int
    row: int
    key: str
    index: int                               # its place in the ring; the Link tile is the last
    offset: int                              # where it is going, in places from the axis
    place: M.Place                           # where it is now (its scale includes growing in)
    tilt: M.Tilt
    dy: float
    lifted: bool                             # it has the focus rim
    lift: float                              # 0 resting .. 1 lifted


class Frame(typing.NamedTuple):
    draws: typing.Tuple[Draw, ...]           # in slot order
    rows_dy: float                           # both rows together, while search takes their place
    rows_shown: bool
    glint: typing.Optional[typing.Tuple[int, float]]          # (slot, 0..1)


class Art(typing.NamedTuple):
    texture: object
    whole: bool                              # an icon: show all of it instead of filling the cover
    path: str = ""                           # the backdrop's file


# ================================================================ curves and small maths


def bezier(curve, t):
    """cubic-bezier(x1, y1, x2, y2) at the time share t."""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    x1, y1, x2, y2 = curve

    def at(a, b, s):
        return ((1.0 - 3.0 * b + 3.0 * a) * s + (3.0 * b - 6.0 * a)) * s * s + 3.0 * a * s

    lo, hi, s = 0.0, 1.0, t
    for _ in range(24):
        x = at(x1, x2, s)
        if abs(x - t) < 1e-6:
            break
        if x < t:
            lo = s
        else:
            hi = s
        s = (lo + hi) / 2.0
    return at(y1, y2, s)


def eased(age, duration, curve=MOONRISE):
    """0..1 after `age` ms of a motion of `duration` ms; exactly 1 from its end on."""
    if duration <= 0.0 or age >= duration:
        return 1.0
    return bezier(curve, max(0.0, age) / duration)


def _lerp(a, b, t):
    return a + (b - a) * t


def frame_step_ms(last_us, now_us):
    """How far the stage's clock goes on in this frame; `last_us` is None for the first frame of a motion."""
    if last_us is None:
        return FIRST_FRAME_MS
    return min(MAX_FRAME_MS, max(0.0, (now_us - last_us) / 1000.0))


def percentile(values, share):
    """The value that `share` (0..1) of `values` do not exceed; 0.0 for none."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, int(math.ceil(share * len(ordered))) - 1))]


def shortest_step(old, new, ring):
    """The signed number of places from ring index `old` to `new`, the short way round."""
    step = (new - old) % ring
    return step - ring if step > ring - step else step


def step_of(move, old, new, ring, clicked=None):
    """How many places a row turns, with its direction. `move` is the NavMove, which knows the direction and whether
    the seam was crossed; `clicked` is the offset at which the pointer hit the tile that is now on the axis. Without
    either it is the short way."""
    if old == new:
        return 0
    if clicked:
        return clicked
    if move is None or move.kind != M.NAV_MOVE or (move.old, move.new) != (old, new):
        return shortest_step(old, new, ring)
    step = new - old
    if move.wrapped:
        step += ring if step < 0 else -ring
    return step


def ring_offset(index, axis, ring):
    """The place of ring index `index`, from -(ring-1)//2 to ring//2 (nav.visible's rule)."""
    offset = (index - axis) % ring
    return offset - ring if offset > ring // 2 else offset


# ================================================================ where a tile is (6.2)


def place_table(metrics, row, depth):
    """{offset: resting Place} two places further out than the row shows, and the lifted one on the axis."""
    reach = metrics.rows[row].half + 2
    table = {o: L.place_at(metrics, row, depth, o, False) for o in range(-reach, reach + 1)}
    return table, L.place_at(metrics, row, depth, 0, True)


def place_between(table, lifted, pos, lift):
    """The Place at the position `pos` (a number of places from the axis, not a whole one while the row turns), with
    the share `lift` of the lifted tile's height, size and nearness. At a whole position it is layout's own Place."""
    reach = max(table)
    pos = max(-float(reach), min(float(reach), pos))
    low = min(int(math.floor(pos)), reach - 1)
    t = pos - low
    if t < EPS:
        out = table[low]
    elif t > 1.0 - EPS:
        out = table[low + 1]
    else:
        a, b = table[low], table[low + 1]
        out = a._replace(offset=int(math.floor(pos + 0.5)), x=_lerp(a.x, b.x, t), turn=_lerp(a.turn, b.turn, t),
                         z=_lerp(a.z, b.z, t))
    if lift <= EPS:
        return out
    if lift >= 1.0 - EPS and out.offset == 0 and abs(pos) < EPS:
        return lifted
    rest = table[0]
    return out._replace(z=out.z + (lifted.z - rest.z) * lift, rise=lifted.rise * lift,
                        scale=_lerp(rest.scale, lifted.scale, lift))


def transform_steps(metrics, place, tilt=None, dy=0.0):
    """The transform of a tile's widget as (name, arguments), in the order they are applied to the transform
    (CONTRACT.md 10.2). The widget is `w` x `h` px at 0, 0. The numbers are the same as layout.project()'s; `dy`
    moves the finished picture down. The toolkit's X turn runs the other way from layout's pitch, hence the minus."""
    axis_y = metrics.rows[place.row].axis_y
    tilt = tilt or NO_TILT
    steps = [("translate", (float(metrics.axis_x), float(axis_y) + dy))]
    if place.camera:
        steps.append(("perspective", (float(place.camera),)))
    steps.append(("translate_3d", (place.x + place.w / 2.0 - metrics.axis_x,
                                   place.y + place.h / 2.0 - axis_y - place.rise, float(place.z))))
    yaw = place.turn + tilt.ry
    if abs(yaw) > EPS:
        steps.append(("rotate_3d", (yaw, "y")))
    if abs(tilt.rx) > EPS:
        steps.append(("rotate_3d", (-tilt.rx, "x")))
    grow = place.scale * tilt.scale
    if abs(grow - 1.0) > EPS:
        steps.append(("scale", (grow, grow)))
    steps.append(("translate", (-place.w / 2.0, -place.h / 2.0)))
    return tuple(steps)


def shadow_steps(metrics, draw):
    """The shadow of a drawn tile, lying on its row's terrace line: under the tile as seen, wider when it is lifted.
    The shadow's widget is tile_w x shadow_height()."""
    rm = metrics.rows[draw.row]
    left, _top, right, _bottom = L.drawn_box(metrics, draw.place)
    width = (right - left) * _lerp(SHADOW_REST, SHADOW_LIFTED, draw.lift)
    return (("translate", ((left + right - width) / 2.0, rm.terrace_y - shadow_height(metrics) / 2.0)),
            ("scale", (max(width / rm.tile_w, MIN_GROW), 1.0)))


def shadow_height(metrics):
    return max(4, int(math.floor(SHADOW_H_U * metrics.u + 0.5)))


def card_place(metrics):
    """Where the "Starting" card stands: centred on the axis and on the screen, over both rows. The height is the
    least one; a card with more words grows evenly up and down."""
    w = min(int(CARD_U[0] * metrics.u + 0.5), metrics.width - 2 * metrics.margin)
    h = int(CARD_U[1] * metrics.u + 0.5)
    return M.Rect(metrics.axis_x - w // 2, (metrics.height - h) // 2, w, h)


def cover_size(metrics, row, scale=None):
    """The px a cover is decoded at: the plate less its rim, as large as it is drawn when lifted, in device px."""
    rm = metrics.rows[row]
    rim = 2 * max(1, int(math.floor(T.EDGE_U * metrics.u + 0.5)))
    k = max(1.0, min(MAX_PICTURE_SCALE, metrics.scale if scale is None else scale))
    return (max(peakcard.MIN_SIDE, int(math.ceil((rm.tile_w - rim) * rm.lift_w / float(rm.tile_w) * k))),
            max(peakcard.MIN_SIDE, int(math.ceil((rm.tile_h - rim) * rm.lift_h / float(rm.tile_h) * k))))


def cover_name_px(metrics, row):
    """The smallest name on a drawn cover, in the px of cover_size(): MIN_TEXT_PX on the resting tile."""
    rm = metrics.rows[row]
    rim = 2 * max(1, int(math.floor(T.EDGE_U * metrics.u + 0.5)))
    return int(math.ceil(M.MIN_TEXT_PX * cover_size(metrics, row)[0] / float(rm.tile_w - rim)))


# ================================================================ the pool


def assign_slots(before, wanted, size=M.TILE_POOL):
    """{key: slot} for `wanted` (a sequence of keys): a tile keeps its slot for as long as it is wanted, a new one
    takes a free slot, one last used by its own row first (its widget has the right size). `before` is the last
    answer, whose free slots stay in it as {("free", slot): row}. Tiles past the pool's size are left out."""
    out = {}
    free = {}
    for key, slot in before.items():
        if key[0] == "free":
            free[key[1]] = slot                     # here the value is the row that used it last
    used = set()
    for key in wanted:
        if key in before:
            out[key] = before[key]
            used.add(before[key])
    for key, slot in before.items():
        if key[0] != "free" and slot not in used:
            free[slot] = key[0]
    for slot in range(size):
        if slot not in used and slot not in free:
            free[slot] = None
    for key in wanted:
        if key in out or not free:
            continue
        slot = min(free, key=lambda s: (free[s] != key[0], s))
        del free[slot]
        out[key] = slot
    out.update((("free", slot), row) for slot, row in free.items())
    return out


# ================================================================ what moves


class _Row(object):
    """One row in motion. `turn` is what is left of the way at `since`; `slide` {key: places} is the same for single
    tiles (after a link, an unlink or while one is carried); `seam` {key: (since, shift, rises)}."""

    def __init__(self):
        self.keys = None
        self.axis = 0
        self.turn = 0.0
        self.since = 0.0
        self.slide = {}
        self.seam = {}
        self.focus_from = 0.0
        self.focus_to = 0.0
        self.focus_since = 0.0


class _Spot(typing.NamedTuple):
    key: str
    index: int
    offset: int
    pos: float
    grow: float
    rises: bool


class Planner(object):
    """Which tile sits in which slot and where, at any moment. Pure: the caller passes the time in ms. Every motion
    has an end, `moving(now)` is False from then on, and `frame` is then exactly layout.places()."""

    def __init__(self, metrics, depth=M.DEPTH_DEEP, motion=True, speed=1.0):
        self._rows = [_Row(), _Row()]
        self._slots = {}
        self._focus_row = 0
        self._lifted = None                          # (row, key) of the lifted tile
        self._synced = False
        self._reset_motion()
        self.configure(metrics, depth, motion, speed)

    # ------------------------------------------------------------ settings

    def _reset_motion(self):
        self._until = 0.0
        self._tilts = {}                             # {(row, key): (from, to, since)}
        self._glint = None                           # (row, key, since)
        self._nudge = None                           # (row, step, since)
        self._wave = None                            # since
        self._sink = (0.0, 0.0, 0.0, 0.0)            # from, to, since, ms

    def configure(self, metrics, depth, motion, speed):
        """A new screen size, depth or motion setting: everything jumps to its place."""
        speed = speed if isinstance(speed, (int, float)) and speed > 0 else 1.0
        self.metrics = metrics
        self.depth = depth
        self.motion = bool(motion)
        self.move_ms = M.MOVE_MS / speed
        self.seam_ms = M.SEAM_MS / speed
        self.out_ms = M.SHEET_OUT_MS / speed
        self.hover_ms = M.HOVER_MS / speed
        self.wave_scale = min(1.0, 1.0 / speed)      # shown or hidden within SHOW_MS_MAX, however slow the look is
        self._tables = [place_table(metrics, r, depth) for r in range(len(self._rows))]
        # On a very wide screen the outermost place is not at the edge: a tile there grows in instead of popping up.
        self._soft_edge = []
        for r in range(len(self._rows)):
            outer = self._tables[r][0][metrics.rows[r].half + 1]
            left = L.drawn_box(metrics, outer)[0]
            self._soft_edge.append(left < metrics.width - 1.0)
        self.settle()

    def settle(self):
        """End every motion now."""
        down = self._sink[1]
        self._reset_motion()
        self._sink = (down, down, 0.0, 0.0)
        for row in self._rows:
            row.turn, row.slide, row.seam = 0.0, {}, {}
            row.focus_from = row.focus_to

    def _runs(self, now, ms):
        self._until = max(self._until, now + ms)

    def moving(self, now):
        return now < self._until

    def turning(self, now):
        """True while a row turns, so nothing can be under the pointer yet."""
        return any((abs(r.turn) > EPS or r.slide or r.seam) and now < r.since + self.move_ms for r in self._rows)

    # ------------------------------------------------------------ rows

    @property
    def synced(self):
        return self._synced

    @property
    def focus_row(self):
        return self._focus_row

    def axis_index(self, row):
        return self._rows[row].axis

    def rest_place(self, draw):
        """layout's own Place of a drawn tile once its row is at rest, for layout.pointer_tilt."""
        table, lifted = self._tables[draw.row]
        return lifted if draw.lifted else table.get(draw.offset, table[0])

    def _short(self, r):
        """True when every tile of the ring has a place on screen, so the ring has a seam."""
        return len(self._rows[r].keys) <= 2 * self.metrics.rows[r].half + 1

    def _left(self, row, now):
        return 1.0 - eased(now - row.since, self.move_ms)

    def _spots(self, r, now):
        """The tiles of a row that have a place on screen now."""
        row = self._rows[r]
        if not row.keys:
            return []
        ring = len(row.keys)
        half = self.metrics.rows[r].half
        left = self._left(row, now)
        turn = row.turn * left
        if self._short(r):
            offsets = range(-((ring - 1) // 2), ring // 2 + 1)
        else:
            edge = half + 1 - EPS
            offsets = range(int(math.ceil(-edge - turn)), int(math.floor(edge - turn)) + 1)
        out = []
        for offset in offsets:
            index = (row.axis + offset) % ring
            key = row.keys[index]
            pos = offset + turn + row.slide.get(key, 0.0) * left
            grow, rises = 1.0, False
            mark = row.seam.get(key)
            if mark is not None:
                since, shift, rises = mark
                part = (now - since) / (self.seam_ms / 2.0)
                if part < 1.0 and abs(shift) > EPS:
                    pos, grow = pos + shift, 1.0 - max(0.0, part)
                elif part < 2.0:
                    grow = max(0.0, part - 1.0)
            if self._soft_edge[r]:
                grow = min(grow, max(0.0, half + 1 - abs(pos)))
            out.append(_Spot(key, index, offset, pos, grow, rises and grow < 1.0))
        return out

    def sync(self, rows, axes, focus_row, now, steps=None, animate=True):
        """What nav says now: `rows` the keys of each ring (the Link tile last), `axes` the index on each axis,
        `steps` {row: places the row turns, with direction}. Rows that did not change keep moving undisturbed."""
        animate = bool(animate and self.motion and self._synced)
        for r, row in enumerate(self._rows):
            keys = tuple(rows[r]) if r < len(rows) else ()
            axis = max(0, min(axes[r] if r < len(axes) else 0, len(keys) - 1))
            if keys != row.keys or axis != row.axis:
                if animate and row.keys and keys:
                    self._turn_row(r, keys, axis, now, (steps or {}).get(r))
                else:
                    row.keys, row.axis, row.turn, row.slide, row.seam = keys, axis, 0.0, {}, {}
            goal = 1.0 if r == focus_row else 0.0
            if goal != row.focus_to or not animate:
                row.focus_from = self._focus(row, now) if animate else goal
                row.focus_to, row.focus_since = goal, now
                if animate:
                    self._runs(now, self.move_ms)
        self._focus_row = focus_row
        self._synced = True
        row = self._rows[focus_row]
        lifted = (focus_row, row.keys[row.axis]) if row.keys else None
        if lifted != self._lifted:
            self._lifted = lifted
            self._glint = (lifted[0], lifted[1], now) if animate and lifted else None
        elif not animate:
            self._glint = None

    def _turn_row(self, r, keys, axis, now, step):
        row = self._rows[r]
        ring = len(keys)
        before = {s.key: s for s in self._spots(r, now)}
        left = self._left(row, now)
        same = keys == row.keys
        old_keys = set(row.keys)
        slide = {k: v * left for k, v in row.slide.items() if abs(v * left) > EPS} if same else {}
        if same:
            step = step if step else shortest_step(row.axis, axis, ring)
            most = 2 * self.metrics.rows[r].half + 2
            turn = max(-float(most), min(float(most), row.turn * left + step))
        else:
            turn = self._common_shift(before, keys, axis)
        row.keys, row.axis = keys, axis
        row.turn, row.since, row.slide = turn, now, slide
        short = self._short(r)
        half_seam = self.seam_ms / 2.0
        seam = {}
        for index, key in enumerate(keys):
            offset = ring_offset(index, axis, ring)
            was = before.get(key)
            if was is None:
                if same:
                    continue                             # it comes in from the edge with the row
                if key not in old_keys:
                    seam[key] = (now - half_seam, 0.0, True)             # a new tile rises into its place
                elif abs(turn) < EPS and offset:
                    slide[key] = math.copysign(1.0, offset)              # pushed in from the edge
                continue
            shift = was.pos - (offset + turn + slide.get(key, 0.0))
            if same and not short:
                shift = 0.0                              # a long ring changes sides past the edge of the screen
            if abs(shift) > EPS and not same and abs(was.pos - offset) <= 1.25:
                slide[key], shift = shift, 0.0           # a neighbour: it slides, whatever the others do
            if abs(shift) > EPS:
                seam[key] = (now - (1.0 - was.grow) * half_seam, shift, False)
            elif was.grow < 1.0 and key in row.seam:
                seam[key] = (now - (1.0 + was.grow) * half_seam, 0.0, was.rises)
        row.seam = seam
        self._runs(now, max(self.move_ms, self.seam_ms if seam else 0.0))

    def _common_shift(self, before, keys, axis):
        """After a link, an unlink or a carry: the way most of the tiles on screen have to go."""
        counts = collections.Counter()
        for index, key in enumerate(keys):
            if key in before:
                counts[round(before[key].pos - ring_offset(index, axis, len(keys)), 3)] += 1
        if not counts:
            return 0.0
        most = max(counts.values())
        return float(min((s for s, n in counts.items() if n == most), key=abs))

    def _focus(self, row, now):
        return _lerp(row.focus_from, row.focus_to, eased(now - row.focus_since, self.move_ms))

    # ------------------------------------------------------------ the other motions

    def hover(self, target, tilt, now):
        """The pointer is over `target` (row, key), or over nothing (None). The tile leans within 120 ms; every
        pointer move starts that again from where it is, so frames are drawn only while the pointer moves."""
        ms = self.hover_ms if self.motion else 0.0
        changed = False
        for key in list(self._tilts):
            if key != target and self._tilts[key][1] != NO_TILT:
                self._tilts[key] = (self._tilt(key, now), NO_TILT, now)
                changed = True
        if target is not None:
            current = self._tilts.get(target)
            if current is None or current[1] != tilt:
                self._tilts[target] = (self._tilt(target, now), tilt, now)
                changed = True
        if not ms:
            self._tilts = {k: (to, to, now) for k, (_f, to, _s) in self._tilts.items() if to != NO_TILT}
        elif changed:
            self._runs(now, ms)
        return changed

    def _tilt(self, key, now):
        mark = self._tilts.get(key)
        if mark is None:
            return NO_TILT
        start, goal, since = mark
        t = eased(now - since, self.hover_ms if self.motion else 0.0)
        return goal if t >= 1.0 else M.Tilt(*(_lerp(a, b, t) for a, b in zip(start, goal)))

    def nudge(self, step, now):
        """The 4u bump past the top or bottom row."""
        if self.motion and step:
            self._nudge = (self._focus_row, 1 if step > 0 else -1, now)
            self._runs(now, self.out_ms)

    def show(self, now):
        """The tiles rise into their places in a short wave, from the axis outward: 300 ms at most."""
        self.settle()
        self._sink = (0.0, 0.0, 0.0, 0.0)
        if self.motion:
            self._wave = now
            self._runs(now, M.SHOW_MS_MAX * self.wave_scale)

    def sink(self, down, now):
        """Both rows go down past the edge of the screen (search, or the end), or come back."""
        goal = 1.0 if down else 0.0
        if goal == self._sink[1]:
            return
        full = (M.SHEET_OUT_MS if down else M.MOVE_MS) * self.wave_scale
        self._sink = (self._sunk(now), goal, now, full if self.motion else 0.0)
        if self.motion:
            self._runs(now, full)

    def _sunk(self, now):
        start, goal, since, ms = self._sink
        return _lerp(start, goal, eased(now - since, ms, TIDE if goal else MOONRISE))

    @property
    def down(self):
        return self._sink[1] > 0.0

    # ------------------------------------------------------------ one frame

    def frame(self, now):
        m = self.metrics
        spots = []
        wanted = []
        for r in range(len(self._rows)):
            for s in self._spots(r, now):
                spots.append((r, s))
                wanted.append((r, s.key))
        self._slots = assign_slots(self._slots, wanted)
        u = m.u
        wave_ms = (M.SHOW_MS_MAX - WAVE_PLACES * WAVE_DELAY_MS) * self.wave_scale
        draws = []
        for r, s in spots:
            slot = self._slots.get((r, s.key))
            if slot is None:
                continue
            row = self._rows[r]
            lift = self._focus(row, now) * max(0.0, 1.0 - abs(s.pos))
            table, lifted_place = self._tables[r]
            place = place_between(table, lifted_place, s.pos, lift)
            if s.grow < 1.0:
                place = place._replace(scale=place.scale * max(MIN_GROW, s.grow))
            dy = WAVE_U * u * (1.0 - s.grow) if s.rises else 0.0
            if self._wave is not None:
                delay = min(abs(s.offset), WAVE_PLACES) * WAVE_DELAY_MS * self.wave_scale
                dy += WAVE_U * u * (1.0 - eased(now - self._wave - delay, wave_ms))
            if self._nudge is not None and self._nudge[0] == r:
                part = (now - self._nudge[2]) / self.out_ms
                if 0.0 < part < 1.0:
                    dy += self._nudge[1] * L.nudge_px(m) * math.sin(math.pi * part)
            draws.append(Draw(slot, r, s.key, s.index, s.offset, place, self._tilt((r, s.key), now), dy,
                              (r, s.key) == self._lifted, lift))
        draws.sort()
        glint = None
        if self._glint is not None:
            part = (now - self._glint[2]) / self.move_ms
            slot = self._slots.get(self._glint[:2])
            if part < 1.0 and slot is not None:
                glint = (slot, bezier(MOONRISE, part))
            else:
                self._glint = None
        sunk = self._sunk(now)
        if not self.moving(now):
            self._tidy()
        return Frame(tuple(draws), sunk * (m.height - m.rows[0].lift_top + WAVE_U * u), sunk < 1.0 - EPS, glint)

    def _tidy(self):
        """Every motion has ended: nothing of it is kept."""
        for row in self._rows:
            row.turn, row.slide, row.seam = 0.0, {}, {}
        self._tilts = {k: v for k, v in self._tilts.items() if v[1] != NO_TILT}
        self._glint = self._nudge = self._wave = None


# ================================================================ pointer


def _inside(points, x, y):
    """True when (x, y) lies in the four-cornered shape `points` (in order round it)."""
    side = 0
    for i in range(4):
        (ax, ay), (bx, by) = points[i], points[(i + 1) % 4]
        cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        if abs(cross) < EPS:
            continue
        if side == 0:
            side = 1 if cross > 0 else -1
        elif (cross > 0) != (side > 0):
            return False
    return True


def hit(metrics, draws, x, y):
    """The Draw under the pointer as it is drawn (turned, lifted, tilted), or None."""
    for d in sorted(draws, key=lambda d: -d.lift):
        if _inside(L.project(metrics, d.place, d.tilt), x, y - d.dy):
            return d
    return None


def row_at(metrics, y):
    """The row the wheel turns at the height y: from the top of its lifted tile to its terrace line; else None."""
    for r, rm in enumerate(metrics.rows):
        if rm.lift_top <= y <= rm.terrace_y:
            return r
    return None


def wheel_step(dx, dy):
    """One place on or back for one notch of the wheel, whichever way it turned more; 0 for none."""
    turn = dx if abs(dx) > abs(dy) else dy
    return 0 if abs(turn) < 0.01 else (1 if turn > 0 else -1)


def pointer_moved(last, x, y):
    """True for a real move. The toolkit also reports the pointer when the tiles move under it, and when the menu
    appears under a pointer that rests: neither may lift a tile or change the row."""
    return last is not None and (abs(x - last[0]) > 0.5 or abs(y - last[1]) > 0.5)


# ================================================================ what a tile shows (3.1, 3.6, 5.4)

# Line drawings in the step format of quickmoon.icons (24 x 24 units); it also paints them.
ICONS = {
    "plus": (("M", 12, 5), ("L", 12, 19), ("M", 5, 12), ("L", 19, 12), ("S",)),
    "folder": (("M", 3.5, 18), ("L", 3.5, 6), ("L", 9, 6), ("L", 11, 8.5), ("L", 20.5, 8.5), ("L", 20.5, 18), ("Z",),
               ("S",)),
    "home": (("M", 3.5, 11.5), ("L", 12, 4), ("L", 20.5, 11.5), ("M", 6, 9.5), ("L", 6, 19.5), ("L", 18, 19.5),
             ("L", 18, 9.5), ("M", 10, 19.5), ("L", 10, 14), ("L", 14, 14), ("L", 14, 19.5), ("S",)),
    "desk": (("M", 3.5, 5), ("L", 20.5, 5), ("L", 20.5, 16.5), ("L", 3.5, 16.5), ("Z",), ("M", 3.5, 8),
             ("L", 20.5, 8), ("M", 9.5, 14), ("L", 14.5, 14), ("M", 12, 16.5), ("L", 12, 20), ("M", 8.5, 20),
             ("L", 15.5, 20), ("S",)),
    "look": (("O", 12, 9.5, 6), ("S",), ("M", 12, 15.5), ("L", 12, 20), ("M", 8.5, 20), ("L", 15.5, 20),
             ("M", 9, 11.5), ("A", 12, 9.5, 3.2, 150, 270), ("S",)),
    "stall": (("M", 4, 10), ("L", 5.5, 5), ("L", 18.5, 5), ("L", 20, 10), ("Z",), ("M", 6, 10), ("L", 6, 19.5),
              ("L", 18, 19.5), ("L", 18, 10), ("M", 10, 19.5), ("L", 10, 15), ("L", 14, 15), ("L", 14, 19.5), ("S",)),
    "spark": (("M", 8, 7), ("L", 3.5, 12), ("L", 8, 17), ("M", 16, 7), ("L", 20.5, 12), ("L", 16, 17),
              ("M", 12, 8), ("L", 13.2, 10.8), ("L", 16, 12), ("L", 13.2, 13.2), ("L", 12, 16), ("L", 10.8, 13.2),
              ("L", 8, 12), ("L", 10.8, 10.8), ("Z",), ("S",)),
    "talk": (("M", 4, 5.5), ("L", 20, 5.5), ("L", 20, 15.5), ("L", 12, 15.5), ("L", 7.5, 19.5), ("L", 7.5, 15.5),
             ("L", 4, 15.5), ("Z",), ("M", 8, 10.5), ("L", 16, 10.5), ("S",)),
}
ACTION_ICONS = {M.ACTION_DESKTOP: "desk", M.ACTION_APPEARANCE: "look", M.ACTION_STORES: "stall",
                M.ACTION_AI: "spark", M.ACTION_QUICK: "settings", M.ACTION_GAME_MODE: "game", M.ACTION_TALK: "talk"}
_TILE_CLASSES = (M.KIND_GAME, M.KIND_APP, M.KIND_PLACE, M.KIND_ACTION)


def icon_steps(name):
    """The drawing of a built-in icon: ours, else quick settings' (the pad and the three sliders)."""
    if name in ICONS:
        return ICONS[name]
    from quickmoon import icons
    return icons.ops(name)


def face_of(view, has_icon, home=""):
    """What one tile shows. Games: the cover only. Apps, places and actions: an icon with the name under it, unless
    the owner chose a picture. Broken: grey, with "Change link". `has_icon(value)` says whether an app's icon can be
    shown; an app without one gets a drawn cover."""
    tile = view.tile
    if view.is_link:
        return Face("link", FACE_ICON, ("drawn", "plus"), "", "", view.title or M.TEXT_LINK_TILE_NAME)
    kind = tile.kind if tile.kind in _TILE_CLASSES else M.KIND_APP
    if view.broken:
        label = "%s, %s" % (view.title, M.TEXT_CHANGE_LINK) if view.title else M.TEXT_CHANGE_LINK
        return Face(kind, FACE_WORD, ("", ""), M.TEXT_CHANGE_LINK, "", label)
    dot = "running" if view.running else "new" if view.new else ""
    word = {"running": M.TEXT_RUNNING, "new": M.TEXT_NEW}.get(dot)
    label = "%s, %s" % (view.title, word) if word else view.title
    if kind == M.KIND_GAME or tile.picture != M.PICTURE_AUTO:
        return Face(kind, FACE_COVER, ("", ""), "", dot, label)
    if view.app_icon and has_icon(view.app_icon):
        icon = ("file" if view.app_icon.startswith("/") else "theme", view.app_icon)
    elif kind == M.KIND_PLACE:
        icon = ("drawn", "home" if home and tile.ref == home else "folder")
    elif kind == M.KIND_ACTION:
        icon = ("drawn", ACTION_ICONS.get(tile.ref, "desk"))
    else:
        return Face(kind, FACE_COVER, ("", ""), "", dot, label)
    return Face(kind, FACE_ICON, icon, view.title, dot, label)


def art_key(tile, game, app_icon, title, colors, w, h, name_px):
    """One picture, by everything that decides how it comes out. It never starts with "/", so covers.Decoder does not
    take it for a file."""
    return "art:%r" % ((tile.picture, game.key if game is not None else "", app_icon, title,
                        tuple(colors[r] for r in M.COLOR_ROLES), int(w), int(h), int(name_px)),)


# ================================================================ pictures made here


def shadow_pixels(color, alpha, w=SHADOW_PX[0], h=SHADOW_PX[1]):
    """The soft shadow: an ellipse of `color`, `alpha` strong in the middle and clear at its edge. w x h pixels, four
    bytes each (red, green, blue, alpha), the colours already multiplied by the alpha."""
    red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    out = bytearray()
    for y in range(h):
        for x in range(w):
            dx = (x + 0.5) / w * 2.0 - 1.0
            dy = (y + 0.5) / h * 2.0 - 1.0
            a = alpha * max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy))
            out += bytes((int(red * a + 0.5), int(green * a + 0.5), int(blue * a + 0.5), int(255 * a + 0.5)))
    return bytes(out)


def glint_pixels(kind, color, size=48):
    """(bytes, width, height) of the light that crosses a lifting tile, in the form of shadow_pixels: a slanted soft
    band for `highlight`, one line of `color` for `scan`."""
    if kind == T.GLINT_SCAN:
        return bytes(int(color[i:i + 2], 16) for i in (1, 3, 5)) + b"\xff", 1, 1
    out = bytearray()
    for y in range(size):
        for x in range(size):
            across = (x + 0.5) / size + 0.18 * ((y + 0.5) / size - 0.5)
            a = 0.5 * max(0.0, 1.0 - abs(across - 0.5) / 0.15)
            v = int(255 * a + 0.5)
            out += bytes((v, v, v, v))
    return bytes(out), size, size


def glint_box(kind, w, h, part):
    """(x, y, width, height) of that light on a w x h tile, at the share `part` of its one way across."""
    if kind == T.GLINT_SCAN:
        return 0.0, _lerp(-4.0, float(h), part), w, 2
    return _lerp(-float(w), float(w), part), 0.0, w, h


# ================================================================ frames, pictures under way, the way out


class FrameMeter(object):
    """Counts the frames drawn and times them. `judge` closes one move and says whether tiles must go flat: the last
    two moves both averaged more than 12 ms a frame (6.2)."""

    def __init__(self):
        self.total = 0
        self.since_settle = 0
        self._times = collections.deque(maxlen=FRAME_SAMPLES)
        self._move = []
        self._averages = collections.deque(maxlen=2)
        self._start = None
        self._moving = False
        self._settling = False

    def before(self, now_s):
        self._start = now_s

    def after(self, now_s):
        self.total += 1
        self.since_settle += 1
        if self._moving and self._start is not None:
            ms = max(0.0, (now_s - self._start) * 1000.0)
            self._times.append(ms)
            if len(self._move) < FRAME_SAMPLES:
                self._move.append(ms)
        self._start = None
        if self._settling:                           # the frame in which the last tile came to rest
            self._settling = self._moving = False
            self.since_settle = 0

    def moves(self):
        self._moving, self._settling = True, False

    def settles(self):
        self._settling = self._moving

    def stops(self):
        """The menu hides: no frame comes any more."""
        self._start, self._moving, self._settling = None, False, False
        self._move = []

    def judge(self):
        if len(self._move) < MIN_FRAMES_TO_JUDGE:
            self._move = []
            return False
        self._averages.append(sum(self._move) / len(self._move))
        self._move = []
        return len(self._averages) == 2 and L.too_slow(*self._averages)

    def forget_moves(self):
        self._averages.clear()
        self._move = []

    def p95(self):
        return round(percentile(self._times, 0.95), 2)


class JobBook(object):
    """The pictures asked for and not here yet: {key: (job, callbacks)}. Used on the main thread; the decoder's
    thread only calls `job`. `turn` changes when everything is dropped, so a late picture can be told apart."""

    def __init__(self, limit=MAX_JOBS):
        self.limit = limit
        self.turn = 0
        self._jobs = {}

    def __len__(self):
        return len(self._jobs)

    def full(self, key):
        return key not in self._jobs and len(self._jobs) >= self.limit

    def add(self, key, job, callback):
        """True when the picture has to be asked for, False when it is already under way."""
        entry = self._jobs.get(key)
        if entry is not None:
            entry[1].append(callback)
            return False
        self._jobs[key] = (job, [callback])
        return True

    def job(self, key):
        entry = self._jobs.get(key)
        return entry[0] if entry is not None else None

    def take(self, key, turn):
        """The callbacks waiting for a picture that has arrived; () when nobody waits any more."""
        if turn != self.turn or key not in self._jobs:
            return ()
        return tuple(self._jobs.pop(key)[1])

    def drop_all(self):
        """Forget everything; the callbacks that will not be answered."""
        waiting = tuple(cb for _job, callbacks in self._jobs.values() for cb in callbacks)
        self._jobs = {}
        self.turn += 1
        return waiting


LEAVE_SETTLE, LEAVE_LAST, LEAVE_DONE = "settle", "last", "done"


def leave_step(state, moving, ready, waited_ms):
    """The way out, one frame at a time: the tiles settle; the wash goes, in one jump, once the plain wallpaper is
    here (or was waited for long enough); that picture is drawn for one frame; done."""
    if state == LEAVE_SETTLE:
        return LEAVE_SETTLE if moving or not (ready or waited_ms >= LEAVE_WAIT_MS) else LEAVE_LAST
    return LEAVE_DONE


# ================================================================ the widgets


def apply_steps(tk, steps):
    """transform_steps() as the toolkit's own transform."""
    point, point3 = tk.Graphene.Point, tk.Graphene.Point3D
    axes = {"x": tk.Graphene.Vec3.x_axis, "y": tk.Graphene.Vec3.y_axis}
    t = tk.Gsk.Transform.new()
    for name, args in steps:
        if name == "translate":
            t = t.translate(point().init(*args))
        elif name == "perspective":
            t = t.perspective(args[0])
        elif name == "translate_3d":
            t = t.translate_3d(point3().init(*args))
        elif name == "rotate_3d":
            t = t.rotate_3d(args[0], axes[args[1]]())
        elif name == "scale":
            t = t.scale(*args)
        else:
            raise ValueError("unknown step: %r" % (name,))
    if any(name == "perspective" for name, _args in steps):
        m = t.to_matrix()
        flat = tk.Graphene.Matrix().init_from_float(level([m.get_value(r, c) for r in range(4) for c in range(4)]))
        t = tk.Gsk.Transform.new().matrix(flat)
    return t


def level(m):
    """The 4 x 4 numbers `m` without their depth: a flat tile lands on the same places of the screen, at depth 0.
    The toolkit asks the way back, from the screen to the tile, to know what of a tile has to be drawn, and asks it
    for depth 0. With the depth left in, the answer is some px off: tiles at the screen's edge stay without their
    picture, and a tile drawn anew in part keeps a blank band."""
    return [1.0 if i == 10 else 0.0 if i // 4 == 2 or i % 4 == 2 else v for i, v in enumerate(m)]


def soft_box(w, h, edge):
    """(x, y, width, height) of the clear frame round a tile of w x h whose plate has a lower edge of `edge` px."""
    return -SOFT_PX, -SOFT_PX, w + 2 * SOFT_PX, h + edge + 2 * SOFT_PX


def tile_class(tk, clear):
    """The widget class of a tile. The parts of a turned tile are cut off at their bounds, and a cut line that is
    nearly level shows steps. So a turned tile is drawn into one picture first (the toolkit does that for a group
    that is not quite opaque), and `clear`, an empty texture, makes that picture a little larger than the plate: the
    plate's own edge lies inside it and turns smoothly. A tile that faces us needs none of this and stays sharp."""
    base = tk.Gtk.Overlay

    class Tile(base):
        edge = 0
        turned = False

        def turn(self, turned):
            if turned != self.turned:
                self.turned = turned
                self.queue_draw()

        def do_snapshot(self, snapshot):
            if not self.turned:
                base.do_snapshot(self, snapshot)
                return
            snapshot.push_opacity(ONE_PICTURE)
            box = soft_box(self.get_width(), self.get_height(), self.edge)
            snapshot.append_texture(clear, tk.Graphene.Rect().init(*box))
            base.do_snapshot(self, snapshot)
            snapshot.pop()
    return Tile


class _PoolTile(object):
    """One of the 24 tile widgets, with everything any tile can show; what it does not show is hidden."""

    def __init__(self, tk, kind):
        Gtk = tk.Gtk
        self.tk = tk
        self.widget = kind(accessible_role=Gtk.AccessibleRole.BUTTON)
        self.widget.add_css_class("yt-tile")
        self.widget.set_can_target(False)                    # the stage finds the tile itself (hit)
        self.plate = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.plate.add_css_class("yt-plate")
        self.cover = Gtk.Picture()
        self.cover.add_css_class("yt-cover")
        self.cover.set_can_shrink(True)
        self.cover.set_overflow(Gtk.Overflow.HIDDEN)
        self.cover.set_hexpand(True)
        self.cover.set_vexpand(True)
        self.face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.face.set_valign(Gtk.Align.CENTER)
        self.face.set_vexpand(True)
        self.image = Gtk.Image()
        self.drawing = Gtk.DrawingArea()
        self.drawing.set_halign(Gtk.Align.CENTER)
        self.drawing.set_draw_func(self._draw)
        self.name = Gtk.Label()
        self.name.add_css_class("yt-name")
        self.name.set_ellipsize(tk.Pango.EllipsizeMode.END)
        self.name.set_hexpand(True)
        for child in (self.image, self.drawing, self.name):
            self.face.append(child)
        self.plate.append(self.cover)
        self.plate.append(self.face)
        self.widget.set_child(self.plate)
        for which, align in (("first", Gtk.Align.START), ("last", Gtk.Align.END)):
            corner = Gtk.Box()
            corner.add_css_class("yt-corner")
            corner.add_css_class(which)
            corner.set_halign(align)
            corner.set_valign(align)
            self.widget.add_overlay(corner)
        # The light that crosses the tile: a picture moved inside a frame that cuts it off at the tile's edge.
        self.light_frame = Gtk.Overlay()
        self.light_frame.add_css_class("yt-glint")
        self.light_frame.set_overflow(Gtk.Overflow.HIDDEN)
        self.light_frame.set_child(Gtk.Box())
        self.light_path = Gtk.Fixed()
        self.light = Gtk.Picture()
        self.light.set_can_shrink(True)
        self.light.set_content_fit(Gtk.ContentFit.FILL)
        self.light_path.put(self.light, 0, 0)
        self.light_frame.add_overlay(self.light_path)
        self.light_frame.set_visible(False)
        self.widget.add_overlay(self.light_frame)
        self.dot = Gtk.Box()
        self.dot.add_css_class("yt-dot")
        self.dot.set_halign(Gtk.Align.END)
        self.dot.set_valign(Gtk.Align.START)
        self.widget.add_overlay(self.dot)
        self.widget.set_visible(False)
        self.shadow = Gtk.Picture()
        self.shadow.add_css_class("yt-shadow")
        self.shadow.set_can_shrink(True)
        self.shadow.set_can_target(False)
        self.shadow.set_content_fit(Gtk.ContentFit.FILL)
        self.shadow.set_visible(False)
        self.steps = ()
        self.classes = set()
        self.forget()

    def forget(self):
        """It holds no tile."""
        self.key = None                                      # (row, key)
        self.view = None
        self.face_now = None
        self.art = None                                      # the key of the picture it shows or waits for
        self.has_art = False
        self.last = None                                     # the transform it has
        self.last_shadow = None
        self.shadow_high = None

    def set_class(self, name, on):
        if on and name not in self.classes:
            self.widget.add_css_class(name)
            self.classes.add(name)
        elif not on and name in self.classes:
            self.widget.remove_css_class(name)
            self.classes.discard(name)

    def _draw(self, area, cr, w, h, *_data):
        if not self.steps:
            return
        from quickmoon import icons
        c = area.get_color() if hasattr(area, "get_color") else area.get_style_context().get_color()
        size = min(w, h)
        cr.translate((w - size) / 2.0, (h - size) / 2.0)
        icons.paint(cr, self.steps, size, (c.red, c.green, c.blue, 1.0))

    def show_art(self, art):
        Gtk = self.tk.Gtk
        self.has_art = art is not None
        self.cover.set_paintable(art.texture if art is not None else None)
        if art is not None:
            self.cover.set_content_fit(Gtk.ContentFit.SCALE_DOWN if art.whole else Gtk.ContentFit.COVER)


class Stage(object):
    """The rows on screen. `calls` has open(row, index), options(row, index), focus(row, index), wheel(step),
    hover(row, index or None) and slow(). app.py calls set_metrics, set_options, set_theme and set_rows, then sync()
    for every change of nav. After set_rows, sync() must follow: the rows move only there."""

    def __init__(self, tk, calls, environ=None):
        Gtk = tk.Gtk
        self.tk = tk
        self.calls = calls
        self.environ = environ
        env = os.environ if environ is None else environ
        self._home = os.path.normpath(env.get("HOME") or "/")
        self.metrics = None
        self.options = StageOptions()
        self.theme = None
        self.look = {}
        self.planner = None
        self.meter = FrameMeter()
        self._views = ((), ())
        self._nav = None                                     # (rows of keys, axes, focus row) of the last sync
        self._frame = None
        self._clock = 0.0                                    # ms; runs only with the tick callback
        self._last_us = None
        self._tick_id = 0
        self._paint = ()                                     # (frame clock, handler ids) while mapped
        self._shown = False                                  # between show() and stop(); nothing moves outside it
        self._done = None                                    # what to call when the show or the leave is over
        self._leave = None                                   # LEAVE_*, while on the way out
        self._leave_from = 0.0
        self._plain = None
        self._plain_waits = False
        self._slow_told = False
        self._rising = False                                 # the tiles are coming up after show()
        self._pointer = None
        self._pointer_acts = False                           # a call to app.py comes from the pointer
        self._clicked = None                                 # (row, index, offset) of the click being handled
        self._pressed = None
        self._hovered = None                                 # (row, key)
        self._icon_theme = None
        self._shadows = (None, None)
        self._light = None
        self._backdrop = None                                # the Art of the washed wallpaper
        self.cache = C.CoverCache()
        self.jobs = JobBook()
        self.decoder = C.Decoder(self._on_worker)

        self.widget = Gtk.Overlay()
        self.widget.set_overflow(Gtk.Overflow.HIDDEN)
        self.backdrop = Gtk.Picture()
        self.backdrop.add_css_class("yt-backdrop")
        self.backdrop.set_can_shrink(True)
        self.backdrop.set_content_fit(Gtk.ContentFit.FILL)
        self.backdrop.set_hexpand(True)
        self.backdrop.set_vexpand(True)
        self.widget.set_child(self.backdrop)
        # An overlay child: a tile past the edge of the screen never makes the window larger.
        self.sheet = Gtk.Fixed()
        self.rows = Gtk.Fixed()
        self.sheet.put(self.rows, 0, 0)
        self.widget.add_overlay(self.sheet)
        self.lines = []
        for _ in range(2):
            line = Gtk.Box()
            line.add_css_class("yt-terrace")
            self.rows.put(line, 0, 0)
            self.lines.append(line)
        kind = tile_class(tk, self._texture(bytes(4), 1, 1))
        self.tiles = [_PoolTile(tk, kind) for _ in range(M.TILE_POOL)]
        for tile in self.tiles:
            self.rows.put(tile.shadow, 0, 0)
        for tile in self.tiles:
            self.rows.put(tile.widget, 0, 0)
        self.title = self._line("yt-title")
        self.info = self._line("yt-info")
        self._rows_at = 0.0

        self.widget.connect("map", self._on_map)
        self.widget.connect("unmap", self._on_unmap)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_enter)
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.widget.add_controller(motion)
        click = Gtk.GestureClick()
        click.set_button(0)                                  # every button; the handler reads which
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self.widget.add_controller(click)
        wheel = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.BOTH_AXES | Gtk.EventControllerScrollFlags.DISCRETE)
        wheel.connect("scroll", self._on_scroll)
        self.widget.add_controller(wheel)

    def _line(self, css_class):
        label = self.tk.Gtk.Label()
        label.add_css_class(css_class)
        label.set_ellipsize(self.tk.Pango.EllipsizeMode.END)
        label.set_can_target(False)
        self.sheet.put(label, 0, 0)
        return label

    # ------------------------------------------------------------ settings

    def set_metrics(self, m):
        """A new screen size: everything jumps to its place there."""
        self.metrics = m
        width = m.rows[0].tile_w
        for line, rm in zip(self.lines, m.rows):
            line.set_size_request(m.width, 1)
            self.rows.move(line, 0, rm.terrace_y)
        for label, box in ((self.title, m.title), (self.info, m.info)):
            label.set_size_request(box.w, box.h)
            self.sheet.move(label, box.x, box.y)
        icon = int(ICON_U * m.u + 0.5)
        for tile in self.tiles:
            tile.image.set_pixel_size(icon)
            tile.drawing.set_content_width(icon)
            tile.drawing.set_content_height(icon)
            tile.face.set_spacing(max(1, int(10 * m.u + 0.5)))
            tile.widget.set_size_request(width, m.rows[0].tile_h)
            tile.widget.edge = max(1, int(math.ceil(T.EDGE_U * m.u)))
        self._configure()
        self._ask_backdrop()

    def set_options(self, o):
        self.options = o
        if not o.flat:
            self._slow_told = False
        self._configure()

    def _motion(self):
        """The look's motion switch and the system's own setting for reduced motion."""
        if not self.options.motion:
            return False
        settings = self.tk.Gtk.Settings.get_default()
        return settings is None or bool(settings.get_property("gtk-enable-animations"))

    def _configure(self):
        if self.metrics is None:
            return
        o = self.options
        depth = M.DEPTH_FLAT if o.flat else o.depth
        if self.planner is None:
            self.planner = Planner(self.metrics, depth, self._motion(), o.speed)
        else:
            self.planner.configure(self.metrics, depth, self._motion(), o.speed)
        for tile in self.tiles:                              # sizes may differ: nothing it was given still counts
            tile.forget()
        self.meter.forget_moves()
        if self._nav is not None:
            self.planner.sync(self._nav[0], self._nav[1], self._nav[2], self._clock, animate=False)
            self._draw()

    def set_theme(self, theme, look):
        """Colours for drawn covers, the shadows, the light on a lifting tile and the backdrop. The style sheet
        itself is app.py's to load (theme.css)."""
        old = self.theme
        self.theme, self.look = theme, look
        if old is None or old.colors != theme.colors or old.tokens != theme.tokens:
            shade = T.mix(theme.colors["canvas"], T.BLACK, 0.6)
            self._shadows = tuple(self._texture(shadow_pixels(shade, a), *SHADOW_PX)
                                  for a in (SHADOW_ALPHA, SHADOW_ALPHA_LIFTED))
            self._light = None
            if theme.tokens["glint"] != T.GLINT_NONE:
                self._light = self._texture(*glint_pixels(theme.tokens["glint"], theme.tokens["rim"]))
            for tile in self.tiles:
                tile.shadow_high = None
                tile.light.set_paintable(self._light)
                tile.art = None                              # drawn covers take the look's colours
        if self._frame is not None:
            self._draw()
        self._ask_backdrop()

    def _texture(self, data, w, h):
        Gdk = self.tk.Gdk
        return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8A8_PREMULTIPLIED, self.tk.GLib.Bytes.new(data),
                                     w * 4)

    # ------------------------------------------------------------ what is shown

    def set_rows(self, rows):
        """Tuple of tuples of TileView. A tile on screen shows its new face at once; the rows move with sync()."""
        self._views = tuple(tuple(r) for r in rows)
        if self._frame is None:
            return
        for tile in self.tiles:
            if tile.key is not None:
                view = self._view(*tile.key)
                if view is not None and view != tile.view:
                    self._bind(tile, tile.key, view)

    def _view(self, row, key):
        if key == LINK_KEY:
            return LINK_VIEW
        if row < len(self._views):
            for view in self._views[row]:
                if view.tile.id == key:
                    return view
        return None

    def sync(self, nav, move=None, animate=True):
        """Draw what `nav` says, moving there. `move` is the NavMove, which knows the direction."""
        if self.planner is None:
            return
        rows = tuple(tuple(v.tile.id for v in views) + (LINK_KEY,) for views in self._views[:2])
        rows += ((LINK_KEY,),) * (2 - len(rows))
        axes = tuple(nav.indexes[:2])
        focus = min(nav.focus_row, len(rows) - 1)
        steps = {}
        if self._nav is not None:
            for r, keys in enumerate(rows):
                if keys == self._nav[0][r] and r < len(axes):
                    clicked = self._clicked[2] if self._clicked and self._clicked[:2] == (r, axes[r]) else None
                    steps[r] = step_of(move if move is not None and move.row == r else None, self._nav[1][r], axes[r],
                                       len(keys), clicked)
        if move is not None and not self._pointer_acts and move.kind in (M.NAV_MOVE, M.NAV_ROW):
            self._unhover(tell=False)                        # keys or a pad: the pointer counts again once it moves
        changed = self._nav != (rows, axes, focus)
        self._nav = (rows, axes, focus)
        if changed and self._tick_id:
            self._judge()                                    # a move that a new one replaces was a move too
        self.planner.sync(rows, axes, focus, self._clock, steps, animate and self._shown and self._leave is None)
        self._draw()
        self._run()

    def set_title(self, title, info):
        self.title.set_text(title)
        self.info.set_text(info)

    def nudge(self, step):
        if self.planner is not None and self._shown:
            self.planner.nudge(step, self._clock)
            self._run()

    # ------------------------------------------------------------ show, leave, search

    def show(self, done=None):
        """The menu appears: the tiles rise in a short wave. `done()` once they are in place."""
        self._shown = True
        self._end_leave()
        self._slow_told = False
        self._rising = True
        self.meter.forget_moves()
        self._pointer = None
        self._lines_shown(True)
        self._done = done
        self._ask_backdrop()
        if self.planner is None:
            return self._finish()
        self.planner.show(self._clock)
        self._draw()
        self._ask_missing()
        self._run()
        if not self._tick_id:
            self._finish()

    def leave(self, done=None):
        """The menu goes: the rows sink, then the plain wallpaper stands for one frame, then `done()`."""
        self._unhover(tell=False)
        self._done = done
        if self.planner is None or not self._shown or not self.widget.get_mapped():
            if self.planner is not None:
                self.planner.settle()
            return self._finish()
        self._lines_shown(False)
        self._leave, self._leave_from = LEAVE_SETTLE, self._clock
        self._plain, self._plain_waits = None, True
        self.planner.sink(True, self._clock)
        w, h = self._screen_px()
        self._ask("plain", ("plain",), w, h, self._plain_here)
        self._run()

    def _plain_here(self, art):
        if self._leave is not None:
            self._plain, self._plain_waits = art, False

    def _end_leave(self):
        """Back from the way out, or never there: the washed backdrop again."""
        if self._leave is not None:
            self._leave, self._plain, self._plain_waits = None, None, False
            self._show_backdrop()

    def sink(self):
        """Search takes the rows' place, and the typed text the title's."""
        if self.planner is not None:
            self._unhover(tell=False)
            self._lines_shown(False)
            self.planner.sink(True, self._clock)
            self._draw()
            self._run()

    def rise(self):
        if self.planner is not None and self._leave is None:
            self._lines_shown(True)
            self.planner.sink(False, self._clock)
            self._draw()
            self._run()

    def _lines_shown(self, on):
        self.title.set_visible(on)
        self.info.set_visible(on)

    def _finish(self):
        done, self._done = self._done, None
        if done is not None:
            done()

    def stop(self):
        """The menu is hidden: no callback, no picture under way, every tile at rest. `done` is not called."""
        self._shown = False
        if self._tick_id:
            self.widget.remove_tick_callback(self._tick_id)
            self._tick_id = 0
        self._last_us = None
        self._done = None
        self.decoder.cancel_all()
        self.jobs.drop_all()
        for tile in self.tiles:
            if not tile.has_art:
                tile.art = None                              # asked for again at the next show
        self._unhover(tell=False)
        self._pointer = self._pressed = None
        self._end_leave()
        self.meter.stops()
        if self.planner is not None:
            self.planner.settle()

    def free_covers(self):
        """Five minutes hidden, or a game starts: every picture goes. show() asks for them again."""
        if self._shown:
            return                                           # they are on screen
        self.cache.drop_all()
        for tile in self.tiles:
            tile.art = None
            tile.show_art(None)
        self._backdrop = None
        self.backdrop.set_paintable(None)

    def stats(self):
        return {"frames_total": self.meter.total, "frames_since_settle": self.meter.since_settle,
                "frame_ms_p95": self.meter.p95(), "covers": len(self.cache), "timers": 1 if self._tick_id else 0,
                "watches": 0}

    # ------------------------------------------------------------ frames

    def _on_map(self, *_args):
        self._on_unmap()
        clock = self.widget.get_frame_clock()
        if clock is not None:
            self._paint = (clock, (clock.connect("before-paint", self._before_paint),
                                   clock.connect("after-paint", self._after_paint)))

    def _on_unmap(self, *_args):
        if self._paint:
            clock, handlers = self._paint
            for handler in handlers:
                clock.disconnect(handler)
            self._paint = ()

    def _before_paint(self, _clock):
        self.meter.before(time.perf_counter())

    def _after_paint(self, _clock):
        self.meter.after(time.perf_counter())

    def _active(self):
        return self._leave in (LEAVE_SETTLE, LEAVE_LAST) or self.planner.moving(self._clock)

    def _run(self):
        """Start the one frame callback when something moves and it does not run yet."""
        if self._shown and not self._tick_id and self._active():
            self._last_us = None
            self.meter.moves()
            self._tick_id = self.widget.add_tick_callback(self._tick)

    def _tick(self, _widget, clock):
        try:
            now_us = clock.get_frame_time()
            self._clock += frame_step_ms(self._last_us, now_us)
            self._last_us = now_us
            self._draw()
            if self._leave is not None:
                self._leave_on()
            if self._active():
                return True
        except Exception as e:                               # a frame that fails must not fail again 60 times a second
            sys.stderr.write("yutu-terrace: the tiles could not be drawn: %s\n" % e)
        self._tick_id = 0                                    # returning False takes the callback off
        self._last_us = None
        self.meter.settles()
        self._judge()
        self._rising = False
        self._finish()
        return False

    def _leave_on(self):
        state = leave_step(self._leave, self.planner.moving(self._clock), not self._plain_waits,
                           self._clock - self._leave_from)
        if state == LEAVE_LAST and self._leave == LEAVE_SETTLE and self._plain is not None:
            self.backdrop.set_paintable(self._plain.texture)
        self._leave = state

    def _judge(self):
        if self._rising:                                     # the first frames also load the drawing programs and the
            self.meter.forget_moves()                        # pictures: they say nothing about how a move will go
            return
        if self.meter.judge() and not self._slow_told and not self.options.flat:
            self._slow_told = True                           # once; show() and set_options() clear it
            self.calls.slow()

    def _draw(self):
        """Give every widget what the Planner says for this moment; what has not changed is not touched."""
        if self.planner is None or not self.planner.synced:
            return
        m = self.metrics
        frame = self._frame = self.planner.frame(self._clock)
        used = set()
        for d in frame.draws:
            tile = self.tiles[d.slot]
            used.add(d.slot)
            key = (d.row, d.key)
            if tile.key != key or tile.art is None:
                view = self._view(*key)
                if view is None:
                    view = tile.view if tile.key == key else None
                if view is not None:
                    self._bind(tile, key, view)
            steps = transform_steps(m, d.place, d.tilt, d.dy)
            if steps != tile.last:
                tile.last = steps
                tile.widget.turn(any(name == "rotate_3d" for name, _args in steps))
                self.rows.set_child_transform(tile.widget, apply_steps(self.tk, steps))
            steps = shadow_steps(m, d)
            if steps != tile.last_shadow:
                tile.last_shadow = steps
                self.rows.set_child_transform(tile.shadow, apply_steps(self.tk, steps))
            high = d.lift > 0.5
            if high != tile.shadow_high:
                tile.shadow_high = high
                tile.shadow.set_paintable(self._shadows[1 if high else 0])
            tile.set_class("lifted", d.lifted)
            self._light_on(tile, d, frame.glint)
            if not tile.widget.get_visible():
                tile.widget.set_visible(True)
                tile.shadow.set_visible(True)
        for slot, tile in enumerate(self.tiles):
            if slot not in used and tile.widget.get_visible():
                tile.widget.set_visible(False)
                tile.shadow.set_visible(False)
                tile.light_frame.set_visible(False)
        if frame.rows_dy != self._rows_at:
            self._rows_at = frame.rows_dy
            self.sheet.set_child_transform(self.rows, apply_steps(self.tk, (("translate", (0.0, frame.rows_dy)),)))
        if self.rows.get_visible() != frame.rows_shown:
            self.rows.set_visible(frame.rows_shown)

    def _light_on(self, tile, d, glint):
        on = glint is not None and glint[0] == d.slot and self._light is not None
        if on:
            x, y, w, h = glint_box(self.theme.tokens["glint"], d.place.w, d.place.h, glint[1])
            tile.light.set_size_request(w, h)
            tile.light_path.set_child_transform(tile.light, apply_steps(self.tk, (("translate", (x, y)),)))
        if tile.light_frame.get_visible() != on:
            tile.light_frame.set_visible(on)

    # ------------------------------------------------------------ faces and pictures

    def _has_icon(self, value):
        if value.startswith("/"):
            return M.valid_place(value) and os.path.isfile(value)
        if self._icon_theme is None:
            Gtk, Gdk = self.tk.Gtk, self.tk.Gdk
            self._icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        return self._icon_theme.has_icon(value)

    def _bind(self, tile, key, view):
        """The widget `tile` shows the tile `view` from now on."""
        tk = self.tk
        rm = self.metrics.rows[key[0]]
        if tile.key is None or tile.key[0] != key[0]:
            tile.widget.set_size_request(rm.tile_w, rm.tile_h)
            tile.shadow.set_size_request(rm.tile_w, shadow_height(self.metrics))
        if tile.key != key:
            tile.last = tile.last_shadow = tile.shadow_high = None
        face = face_of(view, self._has_icon, self._home)
        if face != tile.face_now:
            for kind in _TILE_CLASSES + ("link",):
                tile.set_class(kind, kind == face.kind)
            tile.set_class("broken", face.mode == FACE_WORD)
            tile.cover.set_visible(face.mode == FACE_COVER)
            tile.face.set_visible(face.mode != FACE_COVER)
            where, value = face.icon
            tile.image.set_visible(where in ("theme", "file"))
            if where == "theme":
                tile.image.set_from_icon_name(value)
            elif where == "file":
                tile.image.set_from_gicon(tk.Gio.FileIcon.new(tk.Gio.File.new_for_path(value)))
            tile.drawing.set_visible(where == "drawn")
            tile.steps = icon_steps(value) if where == "drawn" else ()
            tile.drawing.queue_draw()
            tile.name.set_text(face.name)
            tile.name.set_visible(bool(face.name))
            tile.dot.set_visible(bool(face.dot))
            for word in ("running", "new"):
                if word == face.dot:
                    tile.dot.add_css_class(word)
                else:
                    tile.dot.remove_css_class(word)
            tile.widget.update_property([tk.Gtk.AccessibleProperty.LABEL], [face.label])
        tile.key, tile.view, tile.face_now = key, view, face
        if face.mode != FACE_COVER or self.theme is None:
            tile.art = ""
            return
        if not self._shown:
            tile.art = None                                  # no picture work while hidden: show() asks
            return
        w, h = cover_size(self.metrics, key[0])
        name_px = cover_name_px(self.metrics, key[0])
        wanted = art_key(view.tile, view.game, view.app_icon, view.title, self.theme.colors, w, h, name_px)
        if wanted == tile.art:
            return
        tile.art = wanted
        tile.show_art(None)                                  # the plain plate until the picture is here
        self._ask_art(wanted, view.tile, view.game, view.app_icon, view.title, w, h, name_px,
                      lambda art, t=tile, k=wanted: self._cover_here(t, k, art))

    def _cover_here(self, tile, key, art):
        if tile.art == key:
            tile.show_art(art)

    def _ask_missing(self):
        """At show: the pictures that were freed or stopped while the menu was hidden."""
        for tile in self.tiles:
            if tile.key is not None and tile.art is None and tile.view is not None:
                self._bind(tile, tile.key, tile.view)

    def picture(self, tile, game, app_icon, w, h, deliver):
        """A cover for a sheet: `deliver(texture or None)` on the main thread, at once when it is in the cache. A
        picture that is still under way when the menu hides is not delivered. The name stands beside it there, so a
        game's icon will do and a drawn cover has no words (name_px 0)."""
        if self.theme is None:
            deliver(None)
            return
        k = max(1.0, min(MAX_PICTURE_SCALE, self.metrics.scale if self.metrics is not None else 1.0))
        w, h = max(peakcard.MIN_SIDE, int(w * k + 0.5)), max(peakcard.MIN_SIDE, int(h * k + 0.5))
        title = links.tile_title(tile, game)
        self._ask_art(art_key(tile, game, app_icon, title, self.theme.colors, w, h, 0), tile, game, app_icon, title,
                      w, h, 0, lambda art: deliver(art.texture if art is not None else None))

    def _ask_art(self, key, tile, game, app_icon, title, w, h, name_px, callback):
        art = self.cache.get(key)
        if art is not None:
            callback(art)
            return
        self._ask(key, ("art", tile, game, app_icon, title, dict(self.theme.colors), name_px), w, h, callback)

    def _ask_backdrop(self):
        """The washed wallpaper for this look and screen; the background colour shows until it is here. Asked for at
        every show, because a new still frame may have been saved meanwhile: when it is the same file that is on
        screen already, nothing is decoded again."""
        if not self._shown or self.metrics is None or self.theme is None:
            return
        if self.theme.backdrop == M.BACKDROP_PLAIN:
            self._backdrop_here(None)
            return
        w, h = self._screen_px()
        self._ask("backdrop:%d:%d:%r" % (w, h, (self.theme.colors["canvas"], self.look.get("wallpaper"))),
                  ("backdrop",), w, h, self._backdrop_here)

    def _backdrop_here(self, art):
        if art is not None and art.texture is None:
            return                                           # the one that is shown
        self._backdrop = art
        if self._leave is None:
            self._show_backdrop()

    def _show_backdrop(self):
        self.backdrop.set_paintable(self._backdrop.texture if self._backdrop is not None else None)

    def _screen_px(self):
        k = max(1.0, min(MAX_PICTURE_SCALE, self.metrics.scale))
        return int(self.metrics.width * k + 0.5), int(self.metrics.height * k + 0.5)

    def _ask(self, key, job, w, h, callback):
        if self.jobs.full(key):
            # Never in practice. Nobody is left waiting: all get the plain plate, and only this one is asked for.
            self.decoder.cancel_all()
            for waiting in self.jobs.drop_all():
                waiting(None)
        if self.jobs.add(key, job + (self.theme, self.look, w, h), callback):
            self.decoder.request(key, key, w, h)

    # The decoder's own thread runs the next two. Its first step takes `key` for a file, finds none and delivers None
    # here; the picture is then found, drawn or decoded in this call, still on that thread.

    def _on_worker(self, key, _none):
        turn = self.jobs.turn
        job = self.jobs.job(key)
        if job is None:
            return
        try:
            art = self._make(job)
        except Exception as e:                               # a picture that cannot be made is a plain plate
            sys.stderr.write("yutu-terrace: a picture could not be made: %s\n" % e)
            art = None
        self.tk.GLib.idle_add(self._arrived, turn, key, art)

    def _make(self, job):
        theme, look, w, h = job[-4:]
        if job[0] == "backdrop":
            path = T.ensure_backdrop(theme, look, w, h, self.environ)
            if not path:
                return None
            shown = self._backdrop
            if shown is not None and shown.path == path:
                return Art(None, False, path)
            return Art(self.tk.Gdk.Texture.new_from_filename(path), False, path)
        if job[0] == "plain":
            colors = theme.colors if theme is not None else M.DEFAULT_COLORS
            return self._art(T.plain_picture(look, colors, w, h, self.environ), False)
        _art, tile, game, app_icon, title, colors, name_px = job[:7]
        cover = C.pick(tile, game, app_icon, self.environ, named=name_px > 0)
        if cover.kind != M.COVER_DRAWN:
            art = self._art(C.decode_default(cover.path, w, h), cover.kind == M.COVER_ICON)
            if art is not None:
                return art
        path = peakcard.ensure(title, colors, w, h, self.environ, name_px=name_px)
        return self._art(C.decode_default(path, w, h), False) if path else None

    def _art(self, picture, whole):
        """A decoded picture as a texture (made on the decoder's thread; it never changes afterwards)."""
        if picture is None:
            return None
        Gdk = self.tk.Gdk
        form = Gdk.MemoryFormat.R8G8B8A8 if picture.get_has_alpha() else Gdk.MemoryFormat.R8G8B8
        return Art(Gdk.MemoryTexture.new(picture.get_width(), picture.get_height(), form, picture.read_pixel_bytes(),
                                         picture.get_rowstride()), whole)

    def _arrived(self, turn, key, art):
        """On the main thread again."""
        waiting = self.jobs.take(key, turn)
        if waiting and art is not None and key.startswith("art:"):
            self.cache.put(key, art)
        for callback in waiting:
            callback(art)
        return False

    # ------------------------------------------------------------ pointer (4.1, 4.2)

    def _under(self, x, y):
        """The tile under the pointer, or None; also None while the rows are away."""
        if self._frame is None or self._leave is not None or self.planner.down:
            return None
        return hit(self.metrics, self._frame.draws, x, y)

    def _tell(self, call, *args):
        """A call to app.py that comes from the pointer."""
        self._pointer_acts = True
        try:
            call(*args)
        finally:
            self._pointer_acts = False

    def _on_enter(self, _controller, x, y):
        if self._pointer is None:
            self._pointer = (x, y)                           # where it rests; only a move counts

    def _on_motion(self, _controller, x, y):
        last, moved = self._pointer, pointer_moved(self._pointer, x, y)
        if last is None or moved:
            self._pointer = (x, y)
        if not moved or self.planner is None or self.planner.turning(self._clock):
            return
        d = self._under(x, y)
        if d is None:
            self._unhover()
            return
        if d.row != self.planner.focus_row:                  # moving to the other row changes the row, turns nothing
            self._tell(self.calls.focus, d.row, self.planner.axis_index(d.row))
            d = self._under(x, y) or d
        tilt = L.pointer_tilt(self.planner.rest_place(d), x, y, self.planner.depth, self.metrics)
        if not self.options.tilt or not self.planner.motion:
            tilt = tilt._replace(rx=0.0, ry=0.0)             # it lifts, but does not lean
        target = (d.row, d.key)
        self.planner.hover(target, tilt, self._clock)
        if target != self._hovered:
            self._hovered = target
            self._tell(self.calls.hover, d.row, d.index)
        self._draw()
        self._run()

    def _on_leave(self, _controller):
        self._unhover()

    def _unhover(self, tell=True):
        if self._hovered is None or self.planner is None:
            return
        row = self._hovered[0]
        self._hovered = None
        self.planner.hover(None, NO_TILT, self._clock)
        if tell:
            self._tell(self.calls.hover, row, None)
        self._draw()
        self._run()

    def _on_pressed(self, _gesture, _count, x, y):
        d = self._under(x, y)
        self._pressed = (d.row, d.key) if d is not None else None

    def _on_released(self, gesture, _count, x, y):
        pressed, self._pressed = self._pressed, None
        d = self._under(x, y)
        if d is None or (d.row, d.key) != pressed:
            return
        button = gesture.get_current_button()
        if button == 1:
            self._clicked = (d.row, d.index, d.offset)
            try:
                self._tell(self.calls.open, d.row, d.index)
            finally:
                self._clicked = None
        elif button == 3:
            self._tell(self.calls.options, d.row, d.index)

    def _on_scroll(self, _controller, dx, dy):
        step = wheel_step(dx, dy)
        if not step or self.planner is None or self.planner.down or self._pointer is None:
            return False
        row = row_at(self.metrics, self._pointer[1])
        if row is None:
            return False
        if row != self.planner.focus_row:
            self._tell(self.calls.focus, row, self.planner.axis_index(row))
        self.calls.wheel(step)
        return True
