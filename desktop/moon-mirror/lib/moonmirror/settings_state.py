"""What the settings window remembers while it is open: the look as it was when the window opened (for
"Undo changes" and the small per-row undo arrows), what of it this window changed and has not saved yet, and the
three settings that do not live in the look file (Elsewhere: the dock's two and whether Askaroo is on the screen).

Pure Python, no GTK. Rules it keeps:
  * The camera switches (look.CAMERA_SWITCHES: gaze.enabled, privacy.enabled) belong to the owner. Undo,
    a preset or a stale copy never turns the camera on, and never turns the privacy screen off.
  * The bar's one-click "camera off" writes look.json behind the window's back. If the window did not touch
    a camera switch since its last save, the value on disk wins (take_over; camera_switches_for_save).
  * That holds for every setting: the window writes only what it changed itself (unsaved) and shows what others
    changed meanwhile (take_over), so a click here never undoes the panic key or the quick panel.
"""

import copy
import json

from . import look as L
from . import settings_spec as S

# Changes worth a message with an Undo button: they move or restyle things the owner looks at all the time.
# No slider keys here: a drag would send one message per step.
RISKY = ("bar.enabled", "bar.position", "dock.enabled", "fonts.ui", "colors.background", "colors.text",
         "appearance.mode", "performance.lite_desktop")
# What an undo leaves as it is: the camera switches, and the setting that lets the camera run during games.
CAMERA_KEPT = L.CAMERA_SWITCHES + L.CAMERA_SCOPE


def is_risky(key):
    return key in RISKY


def camera_switches_for_save(look, on_disk, last_saved):
    """Before the window saves. last_saved = {switch: bool} as this window last saved them. For each camera
    switch: if the window still holds the value it last saved but the disk now says otherwise (the bar's off
    click, or `moonmirror` from a terminal), take the disk's value. Returns the {switch: bool} being saved,
    and updates `look` in place."""
    out = {}
    for key in L.CAMERA_SWITCHES:
        mine = L.get_key(look, key) is True
        disk = L.get_key(on_disk, key) is True
        last = last_saved.get(key, mine) is True
        if mine == last and disk != last:
            L.set_key(look, key, disk)
            mine = disk
        out[key] = mine
    return out


def camera_switches(look):
    return {key: L.get_key(look, key) is True for key in L.CAMERA_SWITCHES}


# ---------------------------------------------------------------- the look file, shared with other programs

def readable(path):
    """False when the look file is there but cannot be read as one (somebody is writing it, or broke it): the window
    then keeps what it has. A missing file is fine, it means the standard look."""
    try:
        with open(path, encoding="utf-8") as f:
            return isinstance(json.load(f), dict)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False


def unsaved(look, base):
    """{key: value} of what this window changed since `base`, the file as it last read or wrote it."""
    return {k: copy.deepcopy(L.get_key(look, k)) for k in L.SCHEMA if L.get_key(look, k) != L.get_key(base, k)}


def take_over(look, base, fresh, start=None):
    """The file changed from `base` to `fresh` behind the window's back. Every key that changed there and that this
    window has not touched since takes the new value, in `look` and (when this window never changed it) in `start`, so
    that "Undo changes" does not undo what somebody else did. Returns the keys `look` took over."""
    moved = []
    for key in L.SCHEMA:
        old, new = L.get_key(base, key), L.get_key(fresh, key)
        if old == new:
            continue
        if start is not None and L.get_key(start, key) == old and L.get_key(look, key) == old:
            L.set_key(start, key, copy.deepcopy(new))
        if L.get_key(look, key) == old:
            L.set_key(look, key, copy.deepcopy(new))
            moved.append(key)
    return moved


class Elsewhere(object):
    """The settings with a row in the window that are not in the look file: the dock on the screen has its own file,
    and whether Askaroo is on is for him to say. Both are asked when a page opens and after a change, never on a timer.
    Askaroo can take seconds to answer, so the window asks him beside its drawing (app.Window.work) and tells the
    answer here (heard). `system` is the apply module (tests give a stand-in)."""

    DOCK = {"dock.enabled": "enabled", "dock.icon_size": "icon_size"}
    ASKAROO = "askaroo.enabled"
    KEYS = tuple(DOCK) + (ASKAROO,)

    def __init__(self, system):
        self.system = system
        self.values = {}            # key -> what the system said last; None: it cannot say; no key: not heard yet
        self.first = {}             # key -> the value before this window changed it
        self.waiting = {}           # key -> value still to be handed over

    def read_dock(self):
        now = self.system.dock_settings()
        for key, name in self.DOCK.items():
            if key not in self.waiting:
                self.values[key] = now.get(name)

    def heard(self, shown):
        """Askaroo's answer (True, False or None), unless the person has switched him again meanwhile."""
        if self.ASKAROO not in self.waiting:
            self.values[self.ASKAROO] = shown

    def set(self, key, value):
        self.first.setdefault(key, self.values.get(key))
        self.values[key] = self.waiting[key] = value

    def write_dock(self):
        """Hand the dock what waits for it. Returns {key: value} of what could not be written; the values are then
        the real ones again."""
        mine = {k: self.waiting.pop(k) for k in list(self.waiting) if k in self.DOCK}
        failed = {}
        if mine:
            try:
                self.system.set_dock(**{self.DOCK[k]: v for k, v in mine.items()})
            except (OSError, ValueError):
                failed = mine
            self.read_dock()
        return failed

    def take_askaroo(self):
        """The state asked for Askaroo and not handed over yet (True or False), or None. Asking takes it."""
        return self.waiting.pop(self.ASKAROO, None)

    def changed(self):
        """{key: value before} of what this window changed and an undo puts back."""
        return {k: v for k, v in self.first.items() if v is not None and self.values.get(k) not in (v, None)}

    def over(self, look):
        """`look` with what is really on the screen: for the small picture and for rows that depend on it. Askaroo is
        not on while he is not installed or does not answer (None), as his switch says."""
        out = dict(look)
        for key, value in self.values.items():
            if value is None and key == self.ASKAROO:
                value = False
            if value is not None:
                section, name = key.split(".")
                out[section] = dict(out.get(section) or {}, **{name: value})
        return out


class Session(object):
    """The look at the moment the window opened, and what changed since."""

    def __init__(self, look):
        self.start = copy.deepcopy(L.clean(look))

    def changed(self, look):
        """Keys whose value differs from when the window opened and that an undo puts back: not CAMERA_KEPT,
        which stays as it is (see camera_moved)."""
        return [k for k in L.SCHEMA if k not in CAMERA_KEPT and L.get_key(look, k) != L.get_key(self.start, k)]

    def camera_moved(self, look):
        """Was one of CAMERA_KEPT changed since the window opened? "Undo changes" says that it stays."""
        return any(L.get_key(look, k) != L.get_key(self.start, k) for k in CAMERA_KEPT)

    def has_changes(self, look):
        return bool(self.changed(look))

    def can_revert(self, key, look):
        """A per-row undo arrow shows only for a changed key that is not a camera switch (those are switched by
        the owner's own click, never by an undo)."""
        return key not in L.CAMERA_SWITCHES and S.shown_value(look, key) != S.shown_value(self.start, key)

    def start_value(self, key):
        return copy.deepcopy(L.get_key(self.start, key))

    def revert_key(self, look, key):
        """Put one key back to how it was when the window opened. Returns the value, or raises KeyError for a
        camera switch."""
        if key in L.CAMERA_SWITCHES:
            raise KeyError("%s is only changed by its own switch" % key)
        value = self.start_value(key)
        L.set_key(look, key, value)
        return value

    def undo_all(self, look):
        """A new look: everything as when the window opened, except CAMERA_KEPT, which stays as it is now
        (undo never turns the camera on, and never turns the privacy screen off)."""
        return L.keep_camera_switch(copy.deepcopy(self.start), look)

    def rebase(self, look):
        """Start counting changes from `look`."""
        self.start = copy.deepcopy(L.clean(look))
