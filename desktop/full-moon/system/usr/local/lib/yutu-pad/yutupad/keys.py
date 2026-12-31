"""Pad buttons to actions, repeat timing and the Home rule (design 4.1, 4.2, 4.4). Pure.

Standard library only, no file access, no clock, no timer, no queue: callers pass plain button and axis values
and the time a button has been held. How the events arrive (the pad library inside a window's event loop, or the
masked kernel file while the menu is hidden) is the reader's business, so this module works for both.

Buttons are named by position (South, East, West, North; Start and View; Home; shoulders and triggers).
"""

import struct

# ---------------------------------------------------------------- kernel input codes (linux/input-event-codes.h)

EV_SYN = 0
EV_KEY = 1
EV_ABS = 3

BTN_SOUTH = 0x130
BTN_EAST = 0x131
BTN_NORTH = 0x133
BTN_WEST = 0x134
BTN_TL = 0x136
BTN_TR = 0x137
BTN_TL2 = 0x138
BTN_TR2 = 0x139
BTN_SELECT = 0x13a          # View
BTN_START = 0x13b
BTN_MODE = 0x13c            # Home
BTN_DPAD_UP = 0x220
BTN_DPAD_DOWN = 0x221
BTN_DPAD_LEFT = 0x222
BTN_DPAD_RIGHT = 0x223

ABS_X = 0
ABS_Y = 1
ABS_HAT0X = 0x10
ABS_HAT0Y = 0x11

KEY_MAX = 0x2ff

# ---------------------------------------------------------------- actions (the same ones the keyboard gives)

ACT_UP = "up"
ACT_DOWN = "down"
ACT_LEFT = "left"
ACT_RIGHT = "right"
ACT_OPEN = "open"
ACT_BACK = "back"
ACT_OPTIONS = "options"
ACT_SEARCH = "search"
ACT_MENU = "menu"
ACT_QUICK = "quick"
ACT_PAGE_BACK = "page-back"
ACT_PAGE_ON = "page-on"
ACT_LETTER_BACK = "letter-back"
ACT_LETTER_ON = "letter-on"
ACT_HOME = "home"
ACTIONS = (ACT_UP, ACT_DOWN, ACT_LEFT, ACT_RIGHT, ACT_OPEN, ACT_BACK, ACT_OPTIONS, ACT_SEARCH, ACT_MENU, ACT_QUICK,
           ACT_PAGE_BACK, ACT_PAGE_ON, ACT_LETTER_BACK, ACT_LETTER_ON, ACT_HOME)

# 4.1: South open, East back, West tile menu, North search, Start menu, View quick settings, shoulders a
# screenful, triggers the next or last first letter (in search), Home shows or hides the menu.
BUTTON_ACTIONS = {
    BTN_SOUTH: ACT_OPEN,
    BTN_EAST: ACT_BACK,
    BTN_WEST: ACT_OPTIONS,
    BTN_NORTH: ACT_SEARCH,
    BTN_START: ACT_MENU,
    BTN_SELECT: ACT_QUICK,
    BTN_TL: ACT_PAGE_BACK,
    BTN_TR: ACT_PAGE_ON,
    BTN_TL2: ACT_LETTER_BACK,
    BTN_TR2: ACT_LETTER_ON,
    BTN_MODE: ACT_HOME,
    BTN_DPAD_UP: ACT_UP,
    BTN_DPAD_DOWN: ACT_DOWN,
    BTN_DPAD_LEFT: ACT_LEFT,
    BTN_DPAD_RIGHT: ACT_RIGHT,
}

# The four face buttons by place, for the diamond hints (4.3). The order is north, east, south, west.
PLACE_NORTH = "north"
PLACE_EAST = "east"
PLACE_SOUTH = "south"
PLACE_WEST = "west"
PLACES = (PLACE_NORTH, PLACE_EAST, PLACE_SOUTH, PLACE_WEST)
BUTTON_PLACE = {BTN_NORTH: PLACE_NORTH, BTN_EAST: PLACE_EAST, BTN_SOUTH: PLACE_SOUTH, BTN_WEST: PLACE_WEST}

# Only a held direction repeats (4.2).
REPEATING = frozenset((ACT_UP, ACT_DOWN, ACT_LEFT, ACT_RIGHT))


def action_for_button(code):
    """The action of a pressed button, or None for a button that has none."""
    if isinstance(code, bool) or not isinstance(code, int):
        return None
    return BUTTON_ACTIONS.get(code)


def action_for_hat(code, value):
    """The action of a hat (D-pad as an axis) value: -1 is left or up, 1 is right or down, 0 is let go (None)."""
    if isinstance(value, bool) or not isinstance(value, int) or value == 0:
        return None
    if code == ABS_HAT0X:
        return ACT_LEFT if value < 0 else ACT_RIGHT
    if code == ABS_HAT0Y:
        return ACT_UP if value < 0 else ACT_DOWN
    return None


def stick_action(x, y, lo, hi):
    """The direction of the left stick, or None inside the dead zone.

    `lo` and `hi` are the axis range. The dead zone is half of each half range around the centre, so the stick
    must be pushed more than halfway. The axis pushed further wins; up is the low end of y, as the kernel reports.
    """
    try:
        x = float(x)
        y = float(y)
        lo = float(lo)
        hi = float(hi)
    except (TypeError, ValueError):
        return None
    if not hi > lo:
        return None
    centre = (lo + hi) / 2.0
    half = (hi - lo) / 2.0
    dx = (x - centre) / half
    dy = (y - centre) / half
    if abs(dx) <= 0.5 and abs(dy) <= 0.5:
        return None
    if abs(dx) >= abs(dy):
        return ACT_LEFT if dx < 0 else ACT_RIGHT
    return ACT_UP if dy < 0 else ACT_DOWN


# ---------------------------------------------------------------- the virtual pad (4.4)

# The store client's virtual pad (USB id 28de:11ff): its presses are copies of a real pad's, so it is ignored.
IGNORED_PADS = frozenset({(0x28DE, 0x11FF)})


def ignored(vendor, product):
    """True for a pad whose presses would count twice. Takes numbers, or the hex text of /sys `id/vendor`."""
    try:
        v = vendor if isinstance(vendor, int) else int(str(vendor).strip(), 16)
        p = product if isinstance(product, int) else int(str(product).strip(), 16)
    except (TypeError, ValueError):
        return False
    return (v, p) in IGNORED_PADS


# ---------------------------------------------------------------- the Home rule (4.1, 4.4, 8.4)

# The same values as the look key `home.pad_home` (moonterrace.model.PAD_HOME_*; a test compares them).
PAD_HOME_HOLD = "hold"      # "Hold to show the game menu"
PAD_HOME_GAME = "game"      # "Leave it to the game"
HOME_HOLD_MS = 1000

HOME_SHOW = "show"
HOME_WAIT = "wait"
HOME_IGNORE = "ignore"


def home_decision(in_game, setting, held_ms):
    """What the Home button does now.

    Not in a game: show at once. In a game: with "Leave it to the game" the button is ignored; otherwise it must be
    held for HOME_HOLD_MS (the store client uses the short press), so before that the answer is "wait".
    An unknown setting counts as the default, `hold`.
    """
    if not in_game:
        return HOME_SHOW
    if setting == PAD_HOME_GAME:
        return HOME_IGNORE
    try:
        held = float(held_ms)
    except (TypeError, ValueError):
        held = 0.0
    if held != held:            # NaN
        held = 0.0
    return HOME_SHOW if held >= HOME_HOLD_MS else HOME_WAIT


# ---------------------------------------------------------------- repeat timing (4.2), as numbers only

# The same numbers as moonterrace.model and nav (a test compares them). Two copies, because quick settings use
# the pad without the game menu.
REPEAT_DELAY_MS = 380
REPEAT_START_MS = 110
REPEAT_MIN_MS = 50
REPEAT_STEP_MS = 15


def repeat_delay_ms(n):
    """The wait before repeat `n` (0-based) of a held direction: 380, then 110, 95, 80, 65, 50, 50 ..."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return REPEAT_DELAY_MS
    return max(REPEAT_MIN_MS, REPEAT_START_MS - (n - 1) * REPEAT_STEP_MS)


# ---------------------------------------------------------------- recorded kernel input events

# struct input_event on a 64-bit kernel: struct timeval (two 64-bit numbers), __u16 type, __u16 code, __s32 value.
EVENT_FORMAT = "=qqHHi"
EVENT_SIZE = struct.calcsize(EVENT_FORMAT)      # 24
MAX_EVENTS = 4096                               # one read never yields more than this


def decode_events(data):
    """Whole input_event records in `data` as (type, code, value); a cut-off record at the end is left out."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        return []
    data = bytes(data)
    count = min(len(data) // EVENT_SIZE, MAX_EVENTS)
    out = []
    for i in range(count):
        _sec, _usec, ev_type, code, value = struct.unpack_from(EVENT_FORMAT, data, i * EVENT_SIZE)
        out.append((ev_type, code, value))
    return out


def action_for_event(ev_type, code, value):
    """The action a recorded event starts: a button pressed (value 1) or a hat pushed. Releases, the kernel's own
    key repeat (value 2: repeat timing is ours), sync events and stick axes (they need the range: stick_action)
    give None."""
    if ev_type == EV_KEY:
        return action_for_button(code) if value == 1 else None
    if ev_type == EV_ABS:
        return action_for_hat(code, value)
    return None
