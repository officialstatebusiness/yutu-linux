"""Pad events to actions, for Yutu's own windows (design 4.1-4.4, 6.5; contract 10.5).

A Reader is in one of three states:

- started: the pad library is open inside the window's own event loop, and every press becomes one of the words of
  `keys.ACTIONS`, the same words the keyboard gives;
- guarding: the library is closed. One masked file per pad stays open (guide.open_masked: only the Home button
  reaches it), plus one watch on the folder of event files for pads that come and go;
- neither: nothing is open and nothing is waiting.

The library and the masked files are never open together. Nothing polls: the only timers are one-shots, for a held
direction, a held Home button and a burst of folder events, and each is cancelled with what it belongs to.

Importing this file loads no toolkit. `tk` needs only `GLib` and `Gio`. The pad library is loaded at the first
`start()` (or the first look at `available`), because it may be missing; then nothing is raised, `available` is
False, and the masked files still give the Home button. Everything here runs on the main thread.
"""

import functools
import os
import re
import struct
import traceback

from yutupad import guide, keys

LIBRARY_NAME = "Manette"
LIBRARY_VERSION = "0.2"

# A direction of the stick starts past half way (keys.stick_action). It ends only below this, and another direction
# takes over only when it is ahead by the margin, so a stick resting on a border never stutters between two moves.
STICK_RELEASE = 0.4
STICK_MARGIN = 0.1

RESCAN_MS = 300             # one look at the pads per burst of folder events (one pad makes several files)
READ_BYTES = keys.EVENT_SIZE * 64
MAX_DEVICES = 64            # the library's list is walked at most this far

_STARTED = "started"
_GUARDING = "guarding"
_IDLE = ""

_GUID = re.compile(r"\A[0-9a-fA-F]{32}\Z")


# ---------------------------------------------------------------- decisions, tested without the toolkit

def load_library():
    """The pad library, or None when it or its description is missing."""
    try:
        import gi
        gi.require_version(LIBRARY_NAME, LIBRARY_VERSION)
        from gi.repository import Manette
    except (ImportError, ValueError):
        return None
    return Manette


def guid_ids(guid):
    """(vendor, product) from a pad's 32 hex digit id, or None. Both are little-endian, at bytes 4 and 8."""
    if not isinstance(guid, str) or not _GUID.match(guid):
        return None
    data = bytes.fromhex(guid)
    return struct.unpack_from("<H", data, 4)[0], struct.unpack_from("<H", data, 8)[0]


def copy_names(sys_root="/sys"):
    """The names of the connected virtual pads (keys.ignored), for a library that does not tell a pad's ids.

    A name that a real pad carries too is left out: a press that counts twice is better than a dead pad.
    """
    folder = os.path.join(sys_root, "class", "input")
    try:
        names = os.listdir(folder)
    except OSError:
        return frozenset()
    copies, real = set(), set()
    for name in names[:guide.MAX_SCAN]:
        if not guide._EVENT_NAME.match(name):
            continue
        device = os.path.join(folder, name, "device")
        if not guide.has_key_capability(guide._read_attr(os.path.join(device, "capabilities", "key")),
                                        keys.BTN_SOUTH):
            continue
        label = (guide._read_attr(os.path.join(device, "name")) or "").strip()
        vendor = guide._read_attr(os.path.join(device, "id", "vendor"))
        product = guide._read_attr(os.path.join(device, "id", "product"))
        (copies if keys.ignored(vendor, product) else real).add(label)
    return frozenset(copies - real - {""})


def is_copy(device, sys_root="/sys"):
    """True for the store client's virtual pad: its presses are copies of a real pad's."""
    get_guid = getattr(device, "get_guid", None)
    ids = guid_ids(get_guid()) if get_guid is not None else None
    if ids is not None:
        return keys.ignored(*ids)
    name = device.get_name()
    return isinstance(name, str) and name.strip() in copy_names(sys_root)


def axis_value(value):
    """An axis position as a number from -1 to 1; anything else counts as the centre."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    if value != value:              # NaN
        return 0.0
    return max(-1.0, min(1.0, value))


def stick_step(current, x, y):
    """The stick's direction now, given the one it held (`current`, or None). `x` and `y` run from -1 to 1."""
    new = keys.stick_action(x, y, -1.0, 1.0)
    if current is None or new == current:
        return new
    along = {keys.ACT_LEFT: -x, keys.ACT_RIGHT: x, keys.ACT_UP: -y, keys.ACT_DOWN: y}[current]
    if along <= STICK_RELEASE:
        return new
    across = abs(y) if current in (keys.ACT_LEFT, keys.ACT_RIGHT) else abs(x)
    return current if across <= along + STICK_MARGIN else new


def _inside(method):
    """For the pad library's signals: notes that one of its calls is on the stack (see Reader._settle)."""
    @functools.wraps(method)
    def call(self, *args):
        self._depth += 1
        try:
            method(self, *args)
        finally:
            self._depth -= 1
    return call


class _Pad:
    """What one pad of the library is doing right now."""

    def __init__(self):
        self.handlers = ()
        self.pressed = set()        # buttons that are down: an analogue trigger reports its press many times
        self.x = 0.0
        self.y = 0.0
        self.stick = None


class _File:
    """One masked file."""

    def __init__(self, fd):
        self.fd = fd
        self.source = 0


# ---------------------------------------------------------------- the reader

class Reader:
    """`on_action(word)`: a press, or a repeat of a held direction. `on_home()`: the Home button's job is due; it is
    never sent through `on_action`. `on_pads(count)`: the number of pads changed (it starts at 0). `in_game()` and
    `home_setting()` are asked at each press of Home. Any of the callbacks may call `start`, `stop`, `guard`,
    `unguard` and `close`; each of those is safe to call twice."""

    def __init__(self, tk, on_action, on_home, on_pads, in_game, home_setting, *, sys_root="/sys", dev_root="/dev",
                 open_file=guide.open_masked, library=load_library):
        self._glib = tk.GLib
        self._gio = tk.Gio
        self._on_action = on_action
        self._on_home = on_home
        self._on_pads = on_pads
        self._in_game = in_game
        self._home_setting = home_setting
        self._sys_root = sys_root
        self._dev_root = dev_root
        self._open_file = open_file
        self._load = library

        self._want = _IDLE
        self._told = 0
        # The library.
        self._library = None        # None: not looked for yet; False: missing
        self._monitor = None
        self._monitor_handlers = ()
        self._live = False          # the library is open and its signals are connected
        self._devices = {}
        self._depth = 0
        self._settle_id = 0
        # A held direction.
        self._held = {}             # (pad, input) -> action, oldest first
        self._repeat_key = None
        self._repeat_n = 0
        self._repeat_id = 0
        # A held Home button.
        self._home_source = None
        self._home_id = 0
        # The masked files.
        self._guarding = False
        self._files = {}
        self._nodes = 0
        self._watch = None
        self._watch_handler = 0
        self._rescan_id = 0

    # ------------------------------------------------------------ what a caller may ask

    @property
    def available(self):
        """False when there is no pad library."""
        if self._library is None:
            self._library = self._load() or False
        return self._library is not False

    @property
    def pads(self):
        """How many pads are connected, whatever state the reader is in."""
        if self._live:
            return len(self._devices)
        if self._guarding:
            return self._nodes
        return len(self._pad_nodes())

    @property
    def files(self):
        """How many masked files are open."""
        return len(self._files)

    def stats(self):
        """What is alive right now, with the names of the menu's `stats` command."""
        timers = sum(1 for i in (self._repeat_id, self._home_id, self._rescan_id, self._settle_id) if i)
        watches = len(self._files) + (self._watch is not None) + (self._monitor is not None)
        return {"timers": timers, "watches": watches, "pad_files": len(self._files)}

    # ------------------------------------------------------------ the states

    def start(self):
        """Open the pad library. Without one this does nothing: masked files that are open stay open."""
        if not self.available:
            return
        was_guarding = self._want == _GUARDING
        self.unguard()
        self._want = _STARTED
        self._settle()
        if was_guarding and not self.available:     # the library is there but would not open
            self.guard()

    def stop(self):
        """Close the pad library. Nothing is sent any more once this returns."""
        if self._want == _STARTED:
            self._want = _IDLE
        self._mute()
        self._settle()

    def guard(self):
        """Close the library if it is open, then listen for the Home button only."""
        self._want = _GUARDING
        self._mute()
        self._settle()

    def unguard(self):
        """Close the masked files and the folder watch."""
        if self._want == _GUARDING:
            self._want = _IDLE
        self._close_files()

    def close(self):
        """Close everything."""
        self.stop()
        self.unguard()

    def _settle(self):
        """Bring what is open in line with what is wanted.

        A pad must not be let go while the library is still inside a call about it, and a press can close the
        menu. So the library's own calls only silence it, and one idle call right after them lets it go; masked
        files that were asked for meanwhile open there too.
        """
        if self._monitor is not None and not self._live:
            if self._depth:
                if not self._settle_id:
                    self._settle_id = self._glib.idle_add(self._on_settle)
                return
            self._let_library_go()
        self._settle_id = self._cancel(self._settle_id)
        if self._want == _STARTED and self._monitor is None:
            self._open_library()
        elif self._want == _GUARDING and not self._guarding:
            self._open_files()

    def _on_settle(self):
        self._settle_id = 0
        self._settle()
        return self._glib.SOURCE_REMOVE

    def _cancel(self, source):
        if source:
            self._glib.source_remove(source)
        return 0

    def _report(self, count):
        if count != self._told:
            self._told = count
            self._on_pads(count)

    # ------------------------------------------------------------ the library

    def _open_library(self):
        try:
            self._monitor = self._library.Monitor.new()
            self._live = True
            self._monitor_handlers = (self._monitor.connect("device-connected", self._on_connected),
                                      self._monitor.connect("device-disconnected", self._on_disconnected))
            pads = self._monitor.iterate()
            for _ in range(MAX_DEVICES):
                more, device = pads.next()
                if not more or device is None:
                    break
                self._add(device)
        except Exception:                   # not the library this was written for: the same as a missing one
            traceback.print_exc()
            self._mute()
            self._let_library_go()
            self._library = False
            self._want = _IDLE
            return
        self._report(len(self._devices))

    def _mute(self):
        """Disconnect every signal and forget what is held. The library's objects are still kept."""
        if not self._live:
            return
        self._live = False
        for handler in self._monitor_handlers:
            self._monitor.disconnect(handler)
        self._monitor_handlers = ()
        for device, pad in self._devices.items():
            for handler in pad.handlers:
                device.disconnect(handler)
            pad.handlers = ()
        self._held.clear()
        self._end_repeat()
        self._end_home()

    def _let_library_go(self):
        self._devices = {}
        self._monitor = None

    def _add(self, device):
        if device in self._devices or is_copy(device, self._sys_root):
            return
        pad = self._devices[device] = _Pad()
        pad.handlers = tuple(device.connect(signal, handler) for signal, handler in (
            ("button-press-event", self._on_press),
            ("button-release-event", self._on_release),
            ("hat-axis-event", self._on_hat),
            ("absolute-axis-event", self._on_axis)))

    @_inside
    def _on_connected(self, _monitor, device):
        self._add(device)
        self._report(len(self._devices))

    @_inside
    def _on_disconnected(self, _monitor, device):
        pad = self._devices.pop(device, None)
        if pad is None:
            return
        for handler in pad.handlers:
            device.disconnect(handler)
        for key in [k for k in self._held if k[0] is device]:
            self._let_go(key)
        if self._home_source is device:
            self._end_home()
        self._report(len(self._devices))

    @_inside
    def _on_press(self, device, event):
        self._button(device, event, True)

    @_inside
    def _on_release(self, device, event):
        self._button(device, event, False)

    def _button(self, device, event, down):
        pad = self._devices.get(device)
        good, button = event.get_button()
        if pad is None or not good or down == (button in pad.pressed):
            return
        (pad.pressed.add if down else pad.pressed.discard)(button)
        action = keys.action_for_button(button)
        if action is None:
            return
        if action == keys.ACT_HOME:
            self._home(device, down)
        elif action in keys.REPEATING:
            if down:
                self._hold((device, button), action)
            else:
                self._let_go((device, button))
        elif down:
            self._on_action(action)

    @_inside
    def _on_hat(self, device, event):
        good, axis, value = event.get_hat()
        if good and device in self._devices and axis in (keys.ABS_HAT0X, keys.ABS_HAT0Y):
            self._direct((device, "hat", axis), keys.action_for_hat(axis, value))

    @_inside
    def _on_axis(self, device, event):
        pad = self._devices.get(device)
        good, axis, value = event.get_absolute()
        if pad is None or not good:
            return
        if axis == keys.ABS_X:
            pad.x = axis_value(value)
        elif axis == keys.ABS_Y:
            pad.y = axis_value(value)
        else:
            return
        pad.stick = stick_step(pad.stick, pad.x, pad.y)
        self._direct((device, "stick"), pad.stick)

    # ------------------------------------------------------------ held directions

    def _direct(self, key, action):
        """An input that gives one direction at a time (a hat axis, the stick) gives `action` now, or None."""
        if action == self._held.get(key):
            return
        if action is None:
            self._let_go(key)
        else:
            self._hold(key, action)

    def _hold(self, key, action):
        """The newest direction moves at once and is the one that repeats."""
        self._held.pop(key, None)
        self._held[key] = action
        self._begin_repeat(key)
        self._on_action(action)

    def _let_go(self, key):
        """When the repeating direction is let go, the newest one still held goes on after a fresh wait."""
        self._held.pop(key, None)
        if key != self._repeat_key:
            return
        self._end_repeat()
        if self._held:
            self._begin_repeat(next(reversed(self._held)))

    def _begin_repeat(self, key):
        self._end_repeat()
        self._repeat_key = key
        self._repeat_id = self._glib.timeout_add(keys.repeat_delay_ms(0), self._on_repeat)

    def _end_repeat(self):
        self._repeat_id = self._cancel(self._repeat_id)
        self._repeat_key = None
        self._repeat_n = 0

    def _on_repeat(self):
        self._repeat_n += 1
        self._repeat_id = self._glib.timeout_add(keys.repeat_delay_ms(self._repeat_n), self._on_repeat)
        self._on_action(self._held[self._repeat_key])
        return self._glib.SOURCE_REMOVE

    # ------------------------------------------------------------ the Home button

    def _home(self, source, down):
        """`source` is the pad (library) or its path (masked file) that the press came from."""
        if not down:
            if source == self._home_source:
                self._end_home()
            return
        if self._home_id:
            return
        what = keys.home_decision(self._in_game(), self._home_setting(), 0)
        if what == keys.HOME_SHOW:
            self._on_home()
        elif what == keys.HOME_WAIT:
            self._home_source = source
            self._home_id = self._glib.timeout_add(keys.HOME_HOLD_MS, self._on_home_held)

    def _end_home(self):
        self._home_id = self._cancel(self._home_id)
        self._home_source = None

    def _on_home_held(self):
        self._home_id = 0
        self._home_source = None
        if keys.home_decision(self._in_game(), self._home_setting(), keys.HOME_HOLD_MS) == keys.HOME_SHOW:
            self._on_home()
        return self._glib.SOURCE_REMOVE

    # ------------------------------------------------------------ the masked files

    def _pad_nodes(self):
        return guide.pad_nodes(self._sys_root, self._dev_root)

    def _open_files(self):
        self._guarding = True
        folder = os.path.join(self._dev_root, "input")
        if os.path.isdir(folder):           # GLib watches a missing folder by looking again every few seconds
            self._watch = self._gio.File.new_for_path(folder).monitor_directory(self._gio.FileMonitorFlags.NONE,
                                                                               None)
            self._watch_handler = self._watch.connect("changed", self._on_folder)
        self._scan()                        # after the watch, so no pad falls between the two

    def _close_files(self):
        if not self._guarding:
            return
        self._guarding = False
        self._rescan_id = self._cancel(self._rescan_id)
        if self._watch is not None:
            self._watch.disconnect(self._watch_handler)
            self._watch.cancel()
            self._watch = None
            self._watch_handler = 0
        for path in list(self._files):
            self._close_file(path)
        self._nodes = 0

    def _close_file(self, path):
        entry = self._files.pop(path)
        self._glib.source_remove(entry.source)
        os.close(entry.fd)
        if self._home_source == path:
            self._end_home()

    def _scan(self):
        paths = [path for path, _vendor, _product in self._pad_nodes()]
        for path in [p for p in self._files if p not in paths]:
            self._close_file(path)
        cond = self._glib.IOCondition
        for path in paths:
            if path in self._files:
                continue
            try:
                entry = _File(self._open_file(path, dev_root=self._dev_root))
            except OSError:                 # not ours to read yet: the change of its rights brings us back here
                continue
            self._files[path] = entry
            entry.source = self._glib.unix_fd_add_full(self._glib.PRIORITY_DEFAULT, entry.fd,
                                                       cond.IN | cond.HUP | cond.ERR,
                                                       functools.partial(self._on_file, path))
        self._nodes = len(paths)
        self._report(self._nodes)

    def _on_folder(self, _watch, file, _other, event):
        kinds = self._gio.FileMonitorEvent
        if event not in (kinds.CREATED, kinds.DELETED, kinds.ATTRIBUTE_CHANGED):
            return
        if guide._EVENT_NAME.match(file.get_basename() or ""):
            self._rescan_soon()

    def _rescan_soon(self):
        if self._guarding and not self._rescan_id:
            self._rescan_id = self._glib.timeout_add(RESCAN_MS, self._on_rescan)

    def _on_rescan(self):
        self._rescan_id = 0
        self._scan()
        return self._glib.SOURCE_REMOVE

    def _on_file(self, path, _fd, cond):
        """A masked file has something to read. False takes its watch off."""
        entry = self._files.get(path)
        if entry is None:
            return False
        flags = self._glib.IOCondition
        try:
            data = os.read(entry.fd, READ_BYTES)
        except (BlockingIOError, InterruptedError):
            data = None
        except OSError:
            data = b""
        if data == b"" or (data is None and cond & (flags.HUP | flags.ERR)):     # the pad is gone
            self._close_file(path)
            self._rescan_soon()
            return False
        try:
            for down in guide.home_changes(guide.parse_events(data or b"")):
                self._home(path, down)
                if self._files.get(path) is not entry:      # the press opened the menu, which closed this file
                    return False
        except Exception:                   # an error in the window's code must not cost the Home button
            traceback.print_exc()
        return self._files.get(path) is entry
