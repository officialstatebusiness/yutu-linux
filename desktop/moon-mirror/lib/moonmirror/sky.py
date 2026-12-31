"""Small read-only helpers for bar items and widgets: the real moon phase, a sleeping-GPU check, CPU and memory.
Nothing here starts a program or wakes a graphics card."""

import math
import os
import time

SYNODIC = 29.530588853                # days, mean new moon to new moon
NEW_MOON_EPOCH = 947182440.0          # 2000-01-06 18:14 UTC, a known new moon
PHASES = [("🌑", "New Moon"), ("🌒", "Crescent"), ("🌓", "First Quarter"), ("🌔", "Waxing Gibbous"),
          ("🌕", "Full Moon"), ("🌖", "Waning Gibbous"), ("🌗", "Last Quarter"), ("🌘", "Old Crescent")]


def moon_age(now=None):
    now = time.time() if now is None else now
    return ((now - NEW_MOON_EPOCH) / 86400.0) % SYNODIC


def moon_phase(now=None):
    """(glyph, name, lit fraction 0-1, age in days)."""
    age = moon_age(now)
    index = int((age / SYNODIC) * 8 + 0.5) % 8
    lit = (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2
    glyph, name = PHASES[index]
    return glyph, name, lit, age


def moon_bar(now=None):
    glyph, name, lit, age = moon_phase(now)
    return {"text": glyph, "tooltip": "%s, %d%% lit (day %.1f of %.1f)" % (name, round(lit * 100), age, SYNODIC),
            "class": name.lower().replace(" ", "-")}


def dgpu_status(sys_root=""):
    """[(pci address, vendor, runtime status)] for non-boot graphics cards. Reading runtime_status never
    wakes the card (running nvidia-smi would)."""
    out = []
    base = sys_root + "/sys/bus/pci/devices"
    try:
        devs = sorted(os.listdir(base))
    except OSError:
        return out
    for d in devs:
        p = os.path.join(base, d)
        try:
            with open(os.path.join(p, "class")) as f:
                cls = f.read().strip()
            if not cls.startswith("0x03"):
                continue
            with open(os.path.join(p, "vendor")) as f:
                vendor = f.read().strip()
            boot = ""
            if os.path.exists(os.path.join(p, "boot_vga")):
                with open(os.path.join(p, "boot_vga")) as f:
                    boot = f.read().strip()
            if boot == "1":
                continue
            with open(os.path.join(p, "power", "runtime_status")) as f:
                status = f.read().strip()
            out.append((d, vendor, status))
        except OSError:
            continue
    return out


def gpu_bar(sys_root=""):
    cards = dgpu_status(sys_root)
    if not cards:
        return {"text": "", "tooltip": "One graphics chip", "class": "none"}
    awake = [c for c in cards if c[2] == "active"]
    # No maker names in the tooltip; the PCI address tells the cards apart.
    tip = "\n".join("Graphics card %s: %s" % (d, s) for d, v, s in cards)
    if awake:
        return {"text": "GPU ●", "tooltip": tip + "\nThe big card is awake (a game or app is using it).",
                "class": "awake"}
    return {"text": "GPU ○", "tooltip": tip + "\nThe big card is asleep (saving battery).", "class": "asleep"}


def cpu_times(proc_root=""):
    with open(proc_root + "/proc/stat") as f:
        parts = f.readline().split()[1:]
    vals = [int(x) for x in parts]
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    return idle, sum(vals)


def cpu_percent(prev, cur):
    idle = cur[0] - prev[0]
    total = cur[1] - prev[1]
    return 0.0 if total <= 0 else 100.0 * (1 - idle / total)


def memory(proc_root=""):
    info = {}
    with open(proc_root + "/proc/meminfo") as f:
        for line in f:
            k, _, v = line.partition(":")
            info[k] = int(v.split()[0]) if v.split() else 0
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", 0)
    return (total - avail) * 1024, total * 1024
