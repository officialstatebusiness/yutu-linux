"""The hint line's drawings as pure data and geometry (design 3.7, 4.3). Pure.

For a pad: a diamond of four dots with the pressed place filled, then the action word. Start and View are not on
the diamond: they are two small rounded bars side by side, the pressed one filled (View left, Start right, as on a
pad). For a keyboard: the key names. Nothing here is in any pad maker's style: no letters, colours or shapes of
theirs. A renderer draws these records; sizes are in pixels and never under the 14 px floor.
"""

import typing

from yutupad import keys

MIN_SIZE = 14               # the hint line's smallest text size (3.1)
DOT_RATIO = 1.0 / 6.0       # dot radius per glyph size: four dots of this size never touch
BAR_W_RATIO = 0.42          # a small bar's width per glyph size: two of them leave a gap
BAR_H_RATIO = 0.25          # and its height: clearly wider than high, so it is no dot

# The words of the hint line: the same as moonterrace.model HINT_* and KEY_HINTS (a test compares them).
WORD_OPEN = "Open"
WORD_BACK = "Back"
WORD_OPTIONS = "Options"
WORD_SEARCH = "Search"
WORD_MENU = "Menu"
WORD_QUICK = "Quick settings"
WORD_DROP = "Drop"          # Move mode: South drops the tile (3.4); the design quotes no word for it
KEY_HINTS = (("Enter", "Open"), ("Esc", "Back"), ("Space", "Options"), ("", "Type to search"))

CONTEXT_HOME = "home"
CONTEXT_SHEET = "sheet"
CONTEXT_SEARCH = "search"
CONTEXT_MOVE = "move"
CONTEXTS = (CONTEXT_HOME, CONTEXT_SHEET, CONTEXT_SEARCH, CONTEXT_MOVE)

SIDE_LEFT = "left"          # View
SIDE_RIGHT = "right"        # Start


class Dot(typing.NamedTuple):
    cx: float
    cy: float
    r: float
    filled: bool


class Bar(typing.NamedTuple):
    x: float
    y: float
    w: float
    h: float
    radius: float
    other: object = None    # the Bar beside it, drawn as an outline: it is not the one to press


class Hint(typing.NamedTuple):
    glyph: object           # tuple of Dot (the diamond), a filled Bar (Start, View) or a key name (str; "" for none)
    word: str


def _size(size):
    try:
        size = float(size)
    except (TypeError, ValueError):
        return float(MIN_SIZE)
    if size != size or size < MIN_SIZE:
        return float(MIN_SIZE)
    return size


def diamond(filled, size=MIN_SIZE):
    """Four dots in a `size` square, in the order north, east, south, west; the dot at `filled` is filled.

    `filled` is one of keys.PLACES; anything else leaves every dot open.
    """
    s = _size(size)
    r = s * DOT_RATIO
    mid = s / 2.0
    centres = {
        keys.PLACE_NORTH: (mid, r),
        keys.PLACE_EAST: (s - r, mid),
        keys.PLACE_SOUTH: (mid, s - r),
        keys.PLACE_WEST: (r, mid),
    }
    return tuple(Dot(centres[p][0], centres[p][1], r, p == filled) for p in keys.PLACES)


def bar(side, size=MIN_SIZE):
    """The small rounded bar to press, SIDE_LEFT (View) or SIDE_RIGHT (Start), with the one beside it in `.other`.

    Both are in a `size` square, at its left and right edge, half way up, with fully rounded ends.
    """
    s = _size(size)
    w, h = s * BAR_W_RATIO, s * BAR_H_RATIO
    left, right = (Bar(x, (s - h) / 2.0, w, h, h / 2.0) for x in (0.0, s - w))
    if side == SIDE_LEFT:
        return left._replace(other=right)
    return right._replace(other=left)


def pad_hints(context, size=MIN_SIZE):
    """The pad hints for a screen. An unknown context gets the home screen's hints."""
    def d(place):
        return diamond(place, size)
    if context == CONTEXT_SHEET:
        return (Hint(d(keys.PLACE_SOUTH), WORD_OPEN), Hint(d(keys.PLACE_EAST), WORD_BACK))
    if context == CONTEXT_SEARCH:
        return (Hint(d(keys.PLACE_SOUTH), WORD_OPEN), Hint(d(keys.PLACE_EAST), WORD_BACK),
                Hint(d(keys.PLACE_WEST), WORD_OPTIONS))
    if context == CONTEXT_MOVE:
        return (Hint(d(keys.PLACE_SOUTH), WORD_DROP), Hint(d(keys.PLACE_EAST), WORD_BACK))
    return (Hint(d(keys.PLACE_SOUTH), WORD_OPEN), Hint(d(keys.PLACE_EAST), WORD_BACK),
            Hint(d(keys.PLACE_WEST), WORD_OPTIONS), Hint(d(keys.PLACE_NORTH), WORD_SEARCH),
            Hint(bar(SIDE_RIGHT, size), WORD_MENU), Hint(bar(SIDE_LEFT, size), WORD_QUICK))


def key_hints(context):
    """The keyboard hints for a screen, as Hint(key name, word). An unknown context gets the home screen's."""
    enter, esc, space, typing_ = (Hint(k, w) for k, w in KEY_HINTS)
    if context in (CONTEXT_SHEET, CONTEXT_SEARCH):      # in search, Space is typed into the search text
        return (enter, esc)
    if context == CONTEXT_MOVE:
        return (Hint(enter.glyph, WORD_DROP), esc)
    return (enter, esc, space, typing_)
