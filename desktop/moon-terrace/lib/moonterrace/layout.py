"""Screen maths of the game menu (design 3.1 and 6.2): sizes, places and solved tile positions.

Pure: the standard library and `model` only. No GTK, GLib or cairo, no file access, no timers, and nothing runs
at import time but definitions. The visible part (stage.py) applies these numbers; it never works one out itself.

Units: u is one 1080th of the screen height (1.4). Every size is worked out in u and snapped to whole logical px
(half up). `scale` is the monitor's scale factor, kept for the stage, which snaps to device px.

How a Place is drawn (the stage must use the same order and signs; `project` is the reference):
  1. the resting box (x, y, w, h), in screen px;
  2. about the box's own centre: grow by `scale` (times a pointer lift), pitch by Tilt.rx about the horizontal
     axis, then turn by `turn` + Tilt.ry about the vertical axis;
  3. move up by `rise` px and toward the viewer by `z` px (negative = set back);
  4. perspective with distance `camera` px about the row's origin (axis_x, row.axis_y); camera 0 = none (Flat).
Signs: a point at local x (from the box centre) comes toward the viewer by -x * sin(turn), so a + turn brings the
left edge forward and the tile faces right (toward the axis for a tile left of it). A point at local y (down is +)
comes toward the viewer by -y * sin(rx), so a + rx brings the top edge forward.

Solved positions (D4): side tiles are placed outward from the centre tile so that the drawn gap (after the turn,
the set back and the perspective) to the inner neighbour is 32u, and at least 12u beside the lifted tile. Deep at
1920x1080 gives 259, 526, 806 and 1102 px (Play) and 291, 593 and 909 px (Apps): a unit test.
"""

import math
import numbers
import typing

from . import model as M

# ---------------------------------------------------------------- the numbers of 3.1, in u

STATUS_U = 56                 # status strip height
STATUS_MIN_PX = 44            # the 1280x800 column of 3.1 keeps 44 px
MARGIN_U = 64                 # side margin
MARGIN_MIN_PX = 48            # the 1280x800 column of 3.1 keeps 48 px
TITLE_STEP = 40               # text steps (tokens 12/14/18/24/40/72) times u, never under 14 px
INFO_STEP = 18
HINT_STEP = 14
NAME_STEP = 18                # the name under an app, place or action tile
TITLE_BOX_U = 48              # title y 88-136
INFO_BOX_U = 24               # info y 144-168
TITLE_INFO_GAP_U = 8          # 136 -> 144
INFO_LIFT_GAP_U = 24          # 168 -> 192, the top of the lifted Play tile
DEFAULT_TEXT_PT = 11.0        # Moon Mirror's default for fonts.size
MAX_TEXT = 1.3                # the largest text factor: everything still fits at 1366x768
ROW_NAME_STEP = 18            # a sheet's row, its tabs and its cards
ROW_ROOM_U = 12               # over and under the words of a row, together
LINE_HEIGHT = 1.2             # a text box is never shorter than its text times this
HINT_U = 64                   # hint line y 1016-1080
HINT_MIN_PX = 48              # the 1280x800 column of 3.1 keeps 48 px
FREE_GAP_U = 8                # Apps terrace line 884 -> free band 892
SHEET_U = 560                 # the Link sheet's width (3.3)
SHEET_ROW_U = 56              # its rows (3.3)

GAP_U = 32                    # drawn gap between resting tiles (6.2)
MIN_LIFT_GAP_U = 12           # never under this beside the lifted tile (6.2)

ROW_PLAY = 0
ROW_APPS = 1


class RowSpec(typing.NamedTuple):
    shape: str
    w: int                    # u
    h: int                    # u
    rest_top: int             # u
    terrace: int              # u


ROW_SPECS = (RowSpec(M.SHAPE_TALL, 224, 336, 284, 644),     # Play: tall 2:3 tiles, y 284-620, terrace 644
             RowSpec(M.SHAPE_WIDE, 256, 160, 708, 884))     # Apps: wide 16:10 tiles, y 708-868, terrace 884

MIN_WIDTH = 320
MIN_HEIGHT = 240
MAX_SIDE = 16384              # bigger is not a screen
MAX_SCALE = 8.0
MAX_OFFSET = 64               # place_at refuses places further out than this
# Two rows of 2 * half + 1 places must fit the fixed pool of 24 tile widgets (6.1).
MAX_HALF = (M.TILE_POOL // 2 - 1) // 2

QUALITY_LIGHT = "light"

# ---------------------------------------------------------------- the numbers of 6.2


class DepthParams(typing.NamedTuple):
    camera_u: float           # perspective distance; 0 = none
    turn_step: float          # degrees per place from the centre
    max_turn: float           # degrees
    setback_u: float          # per place
    lift_z_u: float           # how far the lifted tile comes forward
    lift_scale: float         # 0 = the size comes from the perspective (1200 / (1200 - 147) = 1.14)
    rise: float               # share of the lifted tile's own height it rises by


DEPTH_PARAMS = {
    M.DEPTH_DEEP: DepthParams(1200, 2.5, 12, 20, 147, 0, 0.18),
    M.DEPTH_GENTLE: DepthParams(1200, 1.25, 6, 10, 147, 0, 0.18),
    M.DEPTH_FLAT: DepthParams(0, 0, 0, 0, 0, 1.08, 0.12),
}

# ---------------------------------------------------------------- small helpers


def _px(value_u, u):
    """u to whole px, half up (Python's round() would send 118.5 to 118)."""
    return int(math.floor(value_u * u + 0.5))


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _real(value, what):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError("%s is not a number: %r" % (what, value))
    f = float(value)
    if not math.isfinite(f):
        raise ValueError("%s is not a finite number: %r" % (what, value))
    return f


def _check_row(row):
    if isinstance(row, bool) or not isinstance(row, int) or row not in (ROW_PLAY, ROW_APPS):
        raise ValueError("bad row: %r" % (row,))
    return row


def _params(depth):
    try:
        return DEPTH_PARAMS[depth]
    except (KeyError, TypeError):
        raise ValueError("bad depth: %r" % (depth,))


def u_of(height):
    """One u in px: height / 1080."""
    return _real(height, "height") / M.U_BASE


def text_px(step, u, text=1.0):
    """A text size: the token step times u, whole px, never under 14; then times the owner's text factor."""
    return _px(max(M.MIN_TEXT_PX, _px(_real(step, "step"), _real(u, "u"))), _real(text, "text"))


def text_factor(size):
    """How much larger the menu's words are for the look's text size (fonts.size, in points): 1.0 at its default and
    under it (the menu's sizes are the smallest that read well from a sofa), at most MAX_TEXT."""
    if isinstance(size, bool) or not isinstance(size, numbers.Real) or not math.isfinite(float(size)):
        return 1.0
    return _clamp(float(size) / DEFAULT_TEXT_PT, 1.0, MAX_TEXT)


def lift_factor(depth):
    """How much larger the lifted tile draws: 1.14 for Deep and Gentle (from the perspective), 1.08 for Flat."""
    p = _params(depth)
    if p.lift_scale:
        return float(p.lift_scale)
    return p.camera_u / (p.camera_u - p.lift_z_u)


def _box_h(step_px, box_u, u):
    return max(_px(box_u, u), int(math.floor(step_px * LINE_HEIGHT + 0.5)))

# ---------------------------------------------------------------- solving positions on screen (D4)


def _chain(tile_w, u, camera, depth, lifted, n):
    """[(centre distance, drawn inner edge, drawn outer edge)] in px for places 1..n, from the axis outward."""
    p = _params(depth)
    hw = tile_w / 2.0
    gap = GAP_U * u
    first = hw + gap
    if lifted:
        lf = lift_factor(depth)
        first = max(first, hw * lf + MIN_LIFT_GAP_U * u)
    out = []
    prev_outer = 0.0
    for k in range(1, n + 1):
        th = math.radians(min(p.turn_step * k, p.max_turn))
        back = p.setback_u * u * k
        c = hw * math.cos(th)
        s = hw * math.sin(th)
        inner = first if k == 1 else prev_outer + gap
        if camera:
            # inner edge: set back by `back` and turned away by s; its drawn x is x * camera / (camera + back + s)
            centre = inner * (camera + back + s) / camera + c
            outer = (centre + c) * camera / (camera + back - s)
        else:
            centre = inner + c
            outer = centre + c
        out.append((centre, inner, outer))
        prev_outer = outer
    return out


def _camera_px(depth, u):
    p = _params(depth)
    return _px(p.camera_u, u) if p.camera_u else 0


def _reach(tile_w, u, depth, room):
    """(whole places each side, places drawn each side) for one depth; `room` = px from the axis to the edge."""
    chain = _chain(tile_w, u, _camera_px(depth, u), depth, True, MAX_HALF + 1)
    whole = 0
    half = 0
    for k, (_c, inner, outer) in enumerate(chain[:MAX_HALF], start=1):
        if outer <= room + 0.5:
            whole = k
        if inner < room:
            half = k
    return whole, max(half, whole)


def solve_offsets(metrics, row, depth, lifted):
    """Centre distance from the axis, in px, of places 1..half of a row, solved on screen (D4). With `lifted` the
    first gap is also at least 12u beside the lifted tile; `places` always uses that rule, so a row never shifts
    when focus moves to it or away."""
    _check_row(row)
    rm = metrics.rows[row]
    chain = _chain(rm.tile_w, metrics.u, _camera_px(depth, metrics.u), depth, bool(lifted), rm.half)
    return tuple(c for c, _i, _o in chain)

# ---------------------------------------------------------------- metrics


def metrics(width, height, scale=1.0, text=1.0):
    """Every number of 3.1 for one screen, in whole logical px; `text`: text_factor() of the look. Raises ValueError
    for a size under 320x240, over 16384 a side, or not a number, and for a scale that is not a number in (0, 8]."""
    w = int(math.floor(_real(width, "width") + 0.5))
    h = int(math.floor(_real(height, "height") + 0.5))
    if w < MIN_WIDTH or h < MIN_HEIGHT:
        raise ValueError("screen too small: %dx%d" % (w, h))
    if w > MAX_SIDE or h > MAX_SIDE:
        raise ValueError("screen too large: %dx%d" % (w, h))
    sc = _real(scale, "scale")
    if not 0 < sc <= MAX_SCALE:
        raise ValueError("bad scale: %r" % (scale,))
    text = _clamp(_real(text, "text"), 1.0, MAX_TEXT)
    u = h / float(M.U_BASE)
    axis_x = w // 2
    room = min(axis_x, w - axis_x)
    deep = DEPTH_PARAMS[M.DEPTH_DEEP]
    lf = lift_factor(M.DEPTH_DEEP)
    name_px = text_px(NAME_STEP, u, text)

    rows = []
    for spec in ROW_SPECS:
        tile_w = _px(spec.w, u)
        tile_h = _px(spec.h, u)
        rest_top = _px(spec.rest_top, u)
        lift_top_u = spec.rest_top + spec.h / 2.0 - spec.h * lf * (0.5 + deep.rise)
        reaches = [_reach(tile_w, u, d, room) for d in M.DEPTHS]
        rows.append(M.RowMetrics(
            shape=spec.shape, tile_w=tile_w, tile_h=tile_h, gap=_px(GAP_U, u),
            rest_top=rest_top, rest_bottom=rest_top + tile_h,
            lift_w=_px(spec.w * lf, u), lift_h=_px(spec.h * lf, u), lift_top=_px(lift_top_u, u),
            terrace_y=_px(spec.terrace, u), axis_y=rest_top + tile_h // 2,
            whole=2 * min(r[0] for r in reaches) + 1,     # a screenful that every depth shows whole
            half=max(r[1] for r in reaches),              # enough places for every depth
            name_px=name_px))

    margin = max(_px(MARGIN_U, u), MARGIN_MIN_PX)
    status_h = max(_px(STATUS_U, u), STATUS_MIN_PX)
    info_px = text_px(INFO_STEP, u, text)
    title_px = text_px(TITLE_STEP, u, text)
    info_h = _box_h(info_px, INFO_BOX_U, u)
    title_h = _box_h(title_px, TITLE_BOX_U, u)
    # The title and info line sit right above the lifted Play tile (3.1), built upward from its top.
    info_bottom = rows[ROW_PLAY].lift_top - _px(INFO_LIFT_GAP_U, u)
    info_top = info_bottom - info_h
    title_bottom = info_top - _px(TITLE_INFO_GAP_U, u)
    title_top = title_bottom - title_h
    if title_top < status_h:                  # a low screen with large text: the title, large already, stays as it is
        title_px = text_px(TITLE_STEP, u)
        title_h = _box_h(title_px, TITLE_BOX_U, u)
        title_top = title_bottom - title_h
    hint_h = max(_px(HINT_U, u), HINT_MIN_PX)
    hint_top = h - hint_h
    free_top = rows[ROW_APPS].terrace_y + _px(FREE_GAP_U, u)
    inner_w = w - 2 * margin
    return M.Metrics(
        width=w, height=h, scale=sc, u=u, axis_x=axis_x, margin=margin,
        camera=_px(deep.camera_u, u),
        status=M.Rect(0, 0, w, status_h),
        title=M.Rect(margin, title_top, inner_w, title_h), title_px=title_px,
        info=M.Rect(margin, info_top, inner_w, info_h), info_px=info_px,
        rows=tuple(rows),
        free_band=M.Rect(0, free_top, w, max(0, hint_top - free_top)),
        hint=M.Rect(0, hint_top, w, hint_h), hint_px=text_px(HINT_STEP, u, text),
        sheet_w=_px(SHEET_U, u),
        sheet_row_h=max(_px(SHEET_ROW_U, u), _box_h(text_px(ROW_NAME_STEP, u, text), 0, u) + _px(ROW_ROOM_U, u)),
        text=text)


def row_reach(metrics, row, depth):
    """(whole tiles on screen, places drawn each side) of one row for one depth."""
    _check_row(row)
    _params(depth)
    room = min(metrics.axis_x, metrics.width - metrics.axis_x)
    whole, half = _reach(metrics.rows[row].tile_w, metrics.u, depth, room)
    return 2 * whole + 1, half


def nudge_px(metrics):
    """The bump at the top and bottom row (4.2): 4u, at least 1 px."""
    return max(1, _px(M.NUDGE_U, metrics.u))

# ---------------------------------------------------------------- places


def place_at(metrics, row, depth, offset, lifted):
    """The Place of one tile `offset` places from the axis (negative = left). Raises ValueError for a bad row,
    depth or offset."""
    _check_row(row)
    p = _params(depth)
    if isinstance(offset, bool) or not isinstance(offset, int) or abs(offset) > MAX_OFFSET:
        raise ValueError("bad offset: %r" % (offset,))
    rm = metrics.rows[row]
    u = metrics.u
    camera = _camera_px(depth, u)
    k = abs(offset)
    if k:
        centre = _chain(rm.tile_w, u, camera, depth, True, k)[-1][0]
        turn = min(p.turn_step * k, p.max_turn)
        cx = metrics.axis_x + (centre if offset > 0 else -centre)
        return M.Place(row=row, offset=offset, x=int(math.floor(cx - rm.tile_w / 2.0 + 0.5)), y=rm.rest_top,
                       w=rm.tile_w, h=rm.tile_h, turn=float(-turn if offset > 0 else turn),
                       z=-p.setback_u * u * k, rise=0.0, scale=1.0, camera=camera, lifted=False)
    x = int(math.floor(metrics.axis_x - rm.tile_w / 2.0 + 0.5))
    if not lifted:
        return M.Place(row=row, offset=0, x=x, y=rm.rest_top, w=rm.tile_w, h=rm.tile_h, turn=0.0, z=0.0,
                       rise=0.0, scale=1.0, camera=camera, lifted=False)
    grow = float(p.lift_scale) if p.lift_scale else 1.0
    return M.Place(row=row, offset=0, x=x, y=rm.rest_top, w=rm.tile_w, h=rm.tile_h, turn=0.0,
                   z=(p.lift_z_u * u) if camera else 0.0, rise=p.rise * rm.tile_h * grow, scale=grow,
                   camera=camera, lifted=True)


def places(metrics, row, depth, focused):
    """Places for offsets -half..half in order. Offset 0 is lifted only when `focused` (only the row in use has a
    lifted tile)."""
    _check_row(row)
    _params(depth)
    half = metrics.rows[row].half
    return tuple(place_at(metrics, row, depth, off, bool(focused) and off == 0) for off in range(-half, half + 1))

# ---------------------------------------------------------------- what the stage draws, as numbers


def project(metrics, place, tilt=None):
    """The four drawn corners (top left, top right, bottom right, bottom left) of a Place in screen px, as floats.
    This is the reference for the transform the stage builds."""
    rx = math.radians(tilt.rx) if tilt is not None else 0.0
    yaw = math.radians(place.turn + (tilt.ry if tilt is not None else 0.0))
    grow = place.scale * (tilt.scale if tilt is not None else 1.0)
    hw = place.w * grow / 2.0
    hh = place.h * grow / 2.0
    ox = float(metrics.axis_x)
    oy = float(metrics.rows[place.row].axis_y)
    cx = place.x + place.w / 2.0 - ox
    cy = place.y + place.h / 2.0 - oy - place.rise
    d = float(place.camera)
    cos_p, sin_p, cos_y, sin_y = math.cos(rx), math.sin(rx), math.cos(yaw), math.sin(yaw)
    out = []
    for lx, ly in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
        y1 = ly * cos_p
        z1 = -ly * sin_p
        x2 = lx * cos_y + z1 * sin_y
        z2 = -lx * sin_y + z1 * cos_y
        x, y, z = cx + x2, cy + y1, place.z + z2
        f = d / max(d - z, 1.0) if d else 1.0
        out.append((ox + x * f, oy + y * f))
    return tuple(out)


def drawn_box(metrics, place, tilt=None):
    """(left, top, right, bottom) of the drawn tile in screen px, as floats."""
    pts = project(metrics, place, tilt)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _fit_tilt(m, place, depth, rx, ry, lift):
    """(turn, lift) held back so the drawn gap to both neighbours stays at 12u or more: first the lift (down to
    no lift), then the share of `ry`. A neighbour on the axis counts as lifted, the wider of its two states."""
    need = MIN_LIFT_GAP_U * m.u
    try:
        edges = []
        for off in (place.offset - 1, place.offset + 1):
            if abs(off) > MAX_OFFSET:
                edges.append(None)
            else:
                edges.append(drawn_box(m, place_at(m, place.row, depth, off, off == 0)))
    except (ValueError, IndexError, TypeError):
        return 0.0, 1.0
    left, right = edges

    def fits(r, s):
        b = drawn_box(m, place, M.Tilt(rx, r, s))
        return (left is None or b[0] - left[2] >= need) and (right is None or right[0] - b[2] >= need)

    def most(test):
        """The largest share in [0, 1] that passes `test`, in a fixed, small number of steps."""
        lo, hi = 0.0, 1.0
        for _ in range(16):
            mid = (lo + hi) / 2.0
            if test(mid):
                lo = mid
            else:
                hi = mid
        return lo

    if fits(ry, lift):
        return ry, lift
    if not fits(0.0, lift):
        if not fits(0.0, 1.0):
            return 0.0, 1.0
        lift = 1.0 + (lift - 1.0) * most(lambda k: fits(0.0, 1.0 + (lift - 1.0) * k))
    return ry * most(lambda k: fits(ry * k, lift)), lift


def pointer_tilt(place, x, y, depth, metrics=None):
    """The tilt toward the pointer at (x, y) (4.2): at most 6 degrees each way, and the turn plus the tilt never
    over 12 degrees. A resting tile lifts to 1.06; the lifted tile keeps its size. Flat: no turn, lift only.
    With `metrics` (the stage always passes it) the lift and then the turn are held back so the drawn gap to each
    neighbour stays at 12u or more, as beside the lifted tile (6.2); a tile beside the lifted one lifts less."""
    _params(depth)
    lift = 1.0 if place.lifted else M.POINTER_LIFT
    rx = ry = 0.0
    try:
        px = _real(x, "x")
        py = _real(y, "y")
    except ValueError:
        px = py = None
    if depth != M.DEPTH_FLAT and px is not None:
        hw = max(place.w * place.scale / 2.0, 1.0)
        hh = max(place.h * place.scale / 2.0, 1.0)
        cx = place.x + place.w / 2.0
        cy = place.y + place.h / 2.0 - place.rise
        if metrics is not None:
            # Measured from the tile as drawn (turned, set back, seen through the camera), not from its resting
            # box: off the axis the two centres are tens of pixels apart, and the tile must lean toward the cursor.
            try:
                left, top, right, bottom = drawn_box(metrics, place)
            except (ValueError, IndexError, TypeError, AttributeError, ZeroDivisionError):
                left = None
            if left is not None and right - left >= 2.0 and bottom - top >= 2.0:
                cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
                hw, hh = (right - left) / 2.0, (bottom - top) / 2.0
        ry = M.MAX_TILT_DEG * _clamp((px - cx) / hw, -1.0, 1.0)
        rx = M.MAX_TILT_DEG * _clamp((py - cy) / hh, -1.0, 1.0)
        ry = _clamp(ry, max(-M.MAX_TILT_DEG, -M.MAX_TURN_DEG - place.turn),
                    min(M.MAX_TILT_DEG, M.MAX_TURN_DEG - place.turn))
    if metrics is not None:
        ry, lift = _fit_tilt(metrics, place, depth, rx, ry, lift)
    return M.Tilt(float(rx), float(ry), lift)

# ---------------------------------------------------------------- when tiles are drawn flat (6.2)


def flat_needed(depth, quality, always_light, has_3d, slow):
    """True when tiles must be drawn Flat: Depth set to Flat, quality Light, "Always light", no 3D graphics (safe
    start, some VMs), or the menu found itself too slow since it was last shown. Raises ValueError for a bad
    depth."""
    _params(depth)
    return (depth == M.DEPTH_FLAT or quality == QUALITY_LIGHT or bool(always_light) or not has_3d
            or bool(slow))


def too_slow(avg_ms_a, avg_ms_b):
    """True when both of the last two moves averaged more than 12 ms a frame."""
    try:
        a = _real(avg_ms_a, "a")
        b = _real(avg_ms_b, "b")
    except ValueError:
        return False
    return a > M.FLAT_FRAME_MS and b > M.FLAT_FRAME_MS
