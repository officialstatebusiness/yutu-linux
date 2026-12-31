"""The masked Home-button file (design 4.4, 6.5). Pure apart from `open_masked`.

While the game menu is hidden its pad library is closed. One file per pad stays open, masked in the kernel (the
EVIOCSMASK call) so that only the Home button reaches it: stick and button traffic during a game never wakes the
menu. This module finds the pads in a /sys tree, builds the exact bytes of the mask and opens a pad's event file
with that mask. It never grabs a device, never writes to one and never reads outside the two roots it is given.
"""

import errno
import fcntl
import os
import re
import stat
import struct
import sys

from yutupad import keys

# _IOW('E', 0x93, struct input_mask): struct input_mask is { __u32 type; __u32 codes_size; __u64 codes_ptr; }.
EVIOCSMASK = 0x40104593
MASK_FORMAT = "=IIQ"

EV_CNT = 0x20                       # event types; the type-0 mask holds one bit per type
KEY_CNT = keys.KEY_MAX + 1          # 0x300 key codes: 96 bytes
WORD_BYTES = 8                      # the kernel reads masks as whole 64-bit words

MAX_PADS = 16
MAX_SCAN = 1024                     # entries of /sys/class/input looked at, at most
MAX_ATTR_BYTES = 4096               # one /sys attribute is read up to this size
MAX_CAP_WORDS = 64

_EVENT_NAME = re.compile(r"\Aevent[0-9]{1,6}\Z")
_HEX_WORD = re.compile(r"\A[0-9a-fA-F]{1,16}\Z")
_HEX_ID = re.compile(r"\A[0-9a-fA-F]{1,4}\Z")


# ---------------------------------------------------------------- the bytes of the mask

def _bitmap(codes, count):
    """One bit per code below `count`, laid out as the kernel's array of 64-bit words in this machine's order."""
    words = [0] * ((count + 63) // 64)
    for code in codes:
        if isinstance(code, bool) or not isinstance(code, int) or not 0 <= code < count:
            continue
        words[code // 64] |= 1 << (code % 64)
    return b"".join(w.to_bytes(WORD_BYTES, sys.byteorder) for w in words)


def key_bitmap(codes):
    """96 bytes, one bit per key code; codes outside 0..KEY_MAX are left out."""
    return _bitmap(codes, KEY_CNT)


def type_bitmap(types):
    """8 bytes, one bit per event type: the type-0 mask, which lets whole event types through or masks them off."""
    return _bitmap(types, EV_CNT)


def mask_struct(ev_type, size, address):
    """struct input_mask for EVIOCSMASK: the event type, the size of the bitmap in bytes and its address."""
    return struct.pack(MASK_FORMAT, ev_type, size, address)


def mask_requests():
    """The masks `open_masked` sets, in order, as (type, bitmap): key events Home only, then event types key only.

    The kernel never filters sync events, but it drops a sync report that follows no passed event, so stick and
    button traffic leaves a reader asleep.
    """
    return ((keys.EV_KEY, key_bitmap((keys.BTN_MODE,))),
            (keys.EV_SYN, type_bitmap((keys.EV_KEY,))))


# ---------------------------------------------------------------- finding the pads in /sys

def _read_attr(path):
    """A small /sys attribute as text, or None when missing, not a plain file or unreadable."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, MAX_ATTR_BYTES)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data.decode("utf-8", "replace")


def has_key_capability(text, code, word_bits=64):
    """True when the capability text of /sys `capabilities/key` (hex words, highest first) has `code` set."""
    if not isinstance(text, str):
        return False
    words = text.split()
    if not words or len(words) > MAX_CAP_WORDS:
        return False
    if not all(_HEX_WORD.match(w) for w in words):
        return False
    words.reverse()
    index, bit = divmod(code, word_bits)
    if index >= len(words):
        return False
    return bool((int(words[index], 16) >> bit) & 1)


def _hex_id(text):
    if text is None:
        return None
    text = text.strip()
    if not _HEX_ID.match(text):
        return None
    return int(text, 16)


def _event_number(name):
    return int(name[len("event"):])


def pad_nodes(sys_root="/sys", dev_root="/dev", word_bits=64):
    """The pads' event files as (path, vendor, product), lowest event number first, at most MAX_PADS.

    A pad is an event device whose key capabilities hold BTN_SOUTH. The virtual pad (keys.ignored) is left out,
    and so is a device whose ids cannot be read, or whose event file is missing or a link.
    """
    folder = os.path.join(sys_root, "class", "input")
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    names = [n for n in names[:MAX_SCAN] if _EVENT_NAME.match(n)]
    names.sort(key=_event_number)
    found = []
    for name in names:
        device = os.path.join(folder, name, "device")
        if not has_key_capability(_read_attr(os.path.join(device, "capabilities", "key")), keys.BTN_SOUTH,
                                  word_bits):
            continue
        vendor = _hex_id(_read_attr(os.path.join(device, "id", "vendor")))
        product = _hex_id(_read_attr(os.path.join(device, "id", "product")))
        if vendor is None or product is None or keys.ignored(vendor, product):
            continue
        node = os.path.join(dev_root, "input", name)
        if os.path.islink(node) or not os.path.exists(node):
            continue
        found.append((node, vendor, product))
        if len(found) >= MAX_PADS:
            break
    return found


def node_ok(path, dev_root="/dev"):
    """True when `path` is spelled exactly as `dev_root`/input/eventN."""
    if not isinstance(path, str) or not isinstance(dev_root, str):
        return False
    if os.path.dirname(path) != os.path.join(dev_root, "input"):
        return False
    return bool(_EVENT_NAME.match(os.path.basename(path)))


# ---------------------------------------------------------------- opening one pad, masked

def open_masked(path, opener=os.open, ioctl=fcntl.ioctl, dev_root="/dev", need_char=True):
    """Open one pad's event file read only, non-blocking and close-on-exec, and mask it to the Home button.

    Returns the file descriptor; the caller closes it. Raises OSError for a path outside `dev_root`/input, a link,
    a file that is not a character device (unless `need_char` is False, for tests) or a failed mask; the file is
    closed before the error leaves. Never grabs the device.
    """
    if not node_ok(path, dev_root):
        raise OSError(errno.EINVAL, "not a pad event file", str(path))
    flags = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NOFOLLOW", 0))
    fd = opener(path, flags)
    try:
        if need_char and not stat.S_ISCHR(os.fstat(fd).st_mode):
            raise OSError(errno.ENODEV, "not a device", path)
        import ctypes
        for ev_type, bitmap in mask_requests():
            buf = ctypes.create_string_buffer(bitmap, len(bitmap))
            ioctl(fd, EVIOCSMASK, mask_struct(ev_type, len(bitmap), ctypes.addressof(buf)))
    except BaseException:
        os.close(fd)
        raise
    return fd


# ---------------------------------------------------------------- what the masked file says

def parse_events(data):
    """Whole input_event records in `data` as (type, code, value) (keys.decode_events)."""
    return keys.decode_events(data)


def home_changes(events):
    """The Home button's presses (True) and releases (False) among (type, code, value) events, in order."""
    out = []
    for event in events:
        try:
            ev_type, code, value = event
        except (TypeError, ValueError):
            continue
        if ev_type == keys.EV_KEY and code == keys.BTN_MODE and value in (0, 1):
            out.append(value == 1)
    return out
