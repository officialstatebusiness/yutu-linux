"""A plain health page: free space, warmth and battery health, in words.

On Linux warmth and battery come from /sys, and free space from the system's own figure for the home folder
(/proc and /sys do not hold it). Whatever cannot be read says "not known"; nothing is guessed. On the Mac test
stand nothing is read at all: the page gets an example that says it is one. Nothing here changes anything.
"""

import os
import shutil

GB = 1000 ** 3
NOT_KNOWN = "Not known"
MAX_ENTRIES = 64


def _item(key, name, words=NOT_KNOWN, level="unknown", detail=""):
    """level: good, watch, bad or unknown. The page gives each a colour and a word of its own."""
    return {"key": key, "name": name, "words": words, "level": level, "detail": detail}


def _text(*path):
    try:
        with open(os.path.join(*path), encoding="ascii", errors="replace") as fh:
            return fh.read(64).strip()
    except (OSError, ValueError):
        return ""


def _number(*path):
    try:
        return int(_text(*path))
    except ValueError:
        return None


def _names(path):
    try:
        return sorted(os.listdir(path))[:MAX_ENTRIES]
    except OSError:
        return []


def space_item(free, total):
    name = "Free space"
    if free is None or not total or total <= 0 or free < 0 or free > total:
        return _item("space", name, detail="The free space could not be read.")
    detail = "%d GB free of %d GB, where your own files are." % (free // GB, total // GB)
    if free < 5 * GB or free * 100 < total * 5:
        return _item("space", name, "Almost full", "bad", detail)
    if free < 20 * GB or free * 100 < total * 10:
        return _item("space", name, "Getting full", "watch", detail)
    return _item("space", name, "Plenty", "good", detail)


def warmth(sys_root="/sys"):
    """The warmest believable sensor, in degrees C, or None."""
    readings = []
    zones = os.path.join(sys_root, "class", "thermal")
    for zone in _names(zones):
        if zone.startswith("thermal_zone"):
            readings.append(_number(zones, zone, "temp"))
    monitors = os.path.join(sys_root, "class", "hwmon")
    for monitor in _names(monitors):
        for name in _names(os.path.join(monitors, monitor)):
            if name.startswith("temp") and name.endswith("_input"):
                readings.append(_number(monitors, monitor, name))
    # thousandths of a degree; a sensor that says 0, a negative or a boiling figure is not believed
    believed = [r / 1000.0 for r in readings if r is not None and 5000 < r < 125000]
    return max(believed) if believed else None


def warmth_item(degrees):
    if degrees is None:
        return _item("warmth", "Warmth", detail="No temperature sensor could be read.")
    detail = "%d °C at the warmest sensor." % round(degrees)
    if degrees >= 85:
        return _item("warmth", "Warmth", "Hot", "bad", detail + " Let it rest and check that air can get through.")
    if degrees >= 70:
        return _item("warmth", "Warmth", "Warm", "watch", detail + " Usual while a game is running.")
    return _item("warmth", "Warmth", "Comfortable", "good", detail)


def battery_share(sys_root="/sys"):
    """How much the computer's own battery still holds, compared with new, in percent. None when not known."""
    supplies = os.path.join(sys_root, "class", "power_supply")
    shares = []
    for name in _names(supplies):
        folder = os.path.join(supplies, name)
        # "Device" is the battery of a mouse or a game pad, not of the computer
        if _text(folder, "type") != "Battery" or _text(folder, "scope") == "Device":
            continue
        for kind in ("energy", "charge"):
            full, new = _number(folder, kind + "_full"), _number(folder, kind + "_full_design")
            if full and new and full > 0 and new > 0:
                shares.append(min(100, int(round(full * 100.0 / new))))
                break
    return min(shares) if shares else None


def battery_item(share):
    name = "Battery health"
    if share is None:
        return _item("battery", name, detail="No battery health reading. A computer without a battery shows this too.")
    detail = "It holds about %d%% of what it held when new." % share
    if share >= 80:
        return _item("battery", name, "Good", "good", detail)
    if share >= 60:
        return _item("battery", name, "Worn", "watch", detail)
    return _item("battery", name, "Weak", "bad", detail + " A new battery would last much longer.")


def view(mode="linux", env=None, sys_root="/sys", usage=shutil.disk_usage):
    env = os.environ if env is None else env
    if mode != "linux":
        return {"ok": True, "example": True, "items": [space_item(212 * GB, 494 * GB), warmth_item(48.0), battery_item(91)]}
    try:
        disk = usage(env.get("HOME") or os.path.expanduser("~"))
        free, total = disk.free, disk.total
    except OSError:
        free, total = None, None
    return {"ok": True, "example": False,
            "items": [space_item(free, total), warmth_item(warmth(sys_root)), battery_item(battery_share(sys_root))]}
