"""The quick panel's own line icons (DESIGN 2.6: one monochrome line set, 24 px grid, rounded caps), drawn
here in code so they need no icon theme and always take the colour of the text around them.

Each icon is a list of drawing steps in 24 x 24 units:
  ("M", x, y) move   ("L", x, y) line   ("C", x1, y1, x2, y2, x3, y3) curve   ("Z",) close
  ("A", cx, cy, r, deg0, deg1) arc clockwise   ("O", cx, cy, r) whole circle (new outline)
  ("S",) stroke   ("F",) fill   ("alpha", a) opacity for the next strokes/fills (1 = full)
paint() replays them on a cairo context; tests/test_icons.py checks every icon stays inside the grid.
"""

import math

STROKE = 1.75


def _arc_pt(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def _speaker():
    return [("M", 3.5, 9.5), ("L", 7, 9.5), ("L", 11.5, 5.5), ("L", 11.5, 18.5), ("L", 7, 14.5),
            ("L", 3.5, 14.5), ("Z",), ("S",)]


def volume(level, muted=False):
    """level 0-100."""
    out = _speaker()
    if muted:
        return out + [("M", 15.5, 9.5), ("L", 20.5, 14.5), ("M", 20.5, 9.5), ("L", 15.5, 14.5), ("S",)]
    waves = 0 if level <= 0 else 1 if level < 34 else 2 if level < 67 else 3
    for i, r in enumerate((3.5, 6.5, 9.5)):
        out += [("alpha", 1.0 if i < waves else 0.3), ("A", 11.5, 12, r, -45, 45), ("S",)]
    return out + [("alpha", 1.0)]


def mic(muted=False):
    out = [("M", 9.5, 6.5), ("A", 12, 6.5, 2.5, 180, 360), ("L", 14.5, 11.5), ("A", 12, 11.5, 2.5, 0, 180),
           ("Z",), ("S",),                                          # the capsule
           ("M", 17.5, 11), ("A", 12, 11, 5.5, 0, 180), ("S",),      # the stand (lower half circle)
           ("M", 12, 16.5), ("L", 12, 20), ("M", 9, 20), ("L", 15, 20), ("S",)]
    if muted:
        out += [("M", 4, 4), ("L", 20, 20), ("S",)]
    return out


def brightness():
    out = [("O", 12, 12, 4), ("S",)]
    for k in range(8):
        x0, y0 = _arc_pt(12, 12, 7, k * 45)
        x1, y1 = _arc_pt(12, 12, 9.5, k * 45)
        out += [("M", x0, y0), ("L", x1, y1)]
    return out + [("S",)]


def wifi(level=100, off=False):
    """level = signal 0-100, or None when the strength is not known: every arc the same, half strong."""
    if level is None:
        return [("alpha", 0.6), ("O", 12, 18.5, 1.25), ("F",)] + \
            [x for r in (4.5, 9, 13.5) for x in (("A", 12, 18.5, r, -135, -45), ("S",))] + [("alpha", 1.0)]
    bars = 0 if off else 1 if level < 34 else 2 if level < 67 else 3
    out = [("alpha", 1.0 if not off else 0.45), ("O", 12, 18.5, 1.25), ("F",)]
    for i, r in enumerate((4.5, 9, 13.5)):
        out += [("alpha", 1.0 if i < bars else 0.3), ("A", 12, 18.5, r, -135, -45), ("S",)]
    out.append(("alpha", 1.0))
    if off:
        out += [("M", 4, 4), ("L", 20, 20), ("S",)]
    return out


def wired():
    return [("M", 8, 3.5), ("L", 16, 3.5), ("L", 16, 9), ("L", 8, 9), ("Z",), ("S",),
            ("M", 12, 9), ("L", 12, 15), ("M", 5, 15), ("L", 19, 15), ("M", 5, 15), ("L", 5, 20.5),
            ("M", 19, 15), ("L", 19, 20.5), ("M", 12, 15), ("L", 12, 20.5), ("S",)]


def bluetooth():
    return [("M", 7, 7.5), ("L", 16.5, 16), ("L", 12, 20.5), ("L", 12, 3.5), ("L", 16.5, 8), ("L", 7, 16.5),
            ("S",)]


def dnd():
    """A bell with a slash: notifications held back."""
    return [("M", 6.5, 16), ("L", 6.5, 11), ("C", 6.5, 7.8, 9, 5.5, 12, 5.5), ("C", 15, 5.5, 17.5, 7.8, 17.5, 11),
            ("L", 17.5, 16), ("L", 19, 17.5), ("L", 5, 17.5), ("Z",), ("S",),
            ("M", 14.25, 17.5), ("A", 12, 17.5, 2.25, 0, 180), ("S",), ("M", 4, 4), ("L", 20, 20), ("S",)]


def contrast():
    """Dark style: a circle half filled."""
    return [("O", 12, 12, 8), ("S",), ("M", 12, 4), ("A", 12, 12, 8, -90, 90), ("Z",), ("F",)]


def game():
    return [("M", 7.5, 8), ("L", 16.5, 8), ("C", 19.5, 8, 21, 10.5, 21.4, 13.5), ("L", 21.6, 15.8),
            ("C", 21.8, 17.8, 19.8, 19, 18.4, 17.6), ("L", 16.3, 15.5), ("L", 7.7, 15.5), ("L", 5.6, 17.6),
            ("C", 4.2, 19, 2.2, 17.8, 2.4, 15.8), ("L", 2.6, 13.5), ("C", 3, 10.5, 4.5, 8, 7.5, 8), ("Z",), ("S",),
            ("M", 7.5, 10.2), ("L", 7.5, 13.4), ("M", 5.9, 11.8), ("L", 9.1, 11.8), ("S",),
            ("O", 15.8, 10.9, 0.9), ("F",), ("O", 17.9, 12.9, 0.9), ("F",)]


def lock():
    return [("M", 8, 10.5), ("L", 8, 8), ("A", 12, 8, 4, 180, 360), ("L", 16, 10.5), ("S",),
            ("M", 7, 10.5), ("L", 17, 10.5), ("A", 17, 12.5, 2, -90, 0), ("L", 19, 18.5), ("A", 17, 18.5, 2, 0, 90),
            ("L", 7, 20.5), ("A", 7, 18.5, 2, 90, 180), ("L", 5, 12.5), ("A", 7, 12.5, 2, 180, 270), ("Z",), ("S",),
            ("O", 12, 15.5, 1.3), ("F",)]


def power():
    return [("A", 12, 13, 7, -55, 235), ("S",), ("M", 12, 3.5), ("L", 12, 11.5), ("S",)]


def restart():
    tip = _arc_pt(12, 12, 7.5, 220)
    a = math.radians(220)
    d = (-math.sin(a), math.cos(a))                 # direction of travel at the end of a clockwise arc
    n = (-d[1], d[0])
    back = (tip[0] - 3.2 * d[0], tip[1] - 3.2 * d[1])
    return [("A", 12, 12, 7.5, -40, 220), ("S",),
            ("M", back[0] + 2.6 * n[0], back[1] + 2.6 * n[1]), ("L", tip[0], tip[1]),
            ("L", back[0] - 2.6 * n[0], back[1] - 2.6 * n[1]), ("S",)]


def settings():
    """Three sliders (the Appearance app)."""
    return [("M", 4, 7), ("L", 7, 7), ("M", 11, 7), ("L", 20, 7), ("O", 9, 7, 2), ("S",),
            ("M", 4, 12), ("L", 13, 12), ("M", 17, 12), ("L", 20, 12), ("O", 15, 12, 2), ("S",),
            ("M", 4, 17), ("L", 5, 17), ("M", 9, 17), ("L", 20, 17), ("O", 7, 17, 2), ("S",)]


def chevron(direction="right"):
    if direction == "left":
        return [("M", 14, 6), ("L", 8, 12), ("L", 14, 18), ("S",)]
    return [("M", 10, 6), ("L", 16, 12), ("L", 10, 18), ("S",)]


def check():
    return [("M", 5, 12.5), ("L", 10, 17), ("L", 19, 7), ("S",)]


def caps(on=True):
    return [("alpha", 1.0 if on else 0.55), ("M", 12, 4), ("L", 20, 12), ("L", 16, 12), ("L", 16, 16),
            ("L", 8, 16), ("L", 8, 12), ("L", 4, 12), ("Z",)] + ([("F",)] if on else [("S",)]) + \
           [("M", 8, 20), ("L", 16, 20), ("S",), ("alpha", 1.0)]


def moon(phase):
    """crescent / half / gibbous: outline plus the lit part filled (waxing, lit on the right)."""
    out = [("O", 12, 12, 8), ("S",), ("M", 12, 4), ("A", 12, 12, 8, -90, 90)]
    k = 1.3333 * 4.5                                    # cubic half-ellipse of half-width 4.5
    if phase == "crescent":                             # terminator bulges right: thin lit sliver
        out += [("C", 12 + k, 20, 12 + k, 4, 12, 4)]
    elif phase == "gibbous":                            # terminator bulges left: most of the disc lit
        out += [("C", 12 - k, 20, 12 - k, 4, 12, 4)]
    else:                                               # half: straight terminator
        out += [("L", 12, 4)]
    return out + [("Z",), ("F",)]


def headphones():
    return [("A", 12, 13.5, 8, 180, 360), ("S",),
            ("M", 4, 13.5), ("L", 4, 19), ("L", 7.5, 19), ("L", 7.5, 13.5), ("Z",), ("S",),
            ("M", 20, 13.5), ("L", 20, 19), ("L", 16.5, 19), ("L", 16.5, 13.5), ("Z",), ("S",)]


def keyboard():
    out = [("M", 3, 7), ("L", 21, 7), ("L", 21, 17), ("L", 3, 17), ("Z",), ("S",)]
    for x in (7, 10.333, 13.667, 17):
        out += [("O", x, 10.5, 0.9), ("F",)]
    return out + [("M", 8, 14), ("L", 16, 14), ("S",)]


def mouse():
    return [("M", 7, 9), ("A", 12, 9, 5, 180, 360), ("L", 17, 15), ("A", 12, 15, 5, 0, 180), ("Z",), ("S",),
            ("M", 12, 4), ("L", 12, 9), ("S",)]


def phone():
    return [("M", 7, 3), ("L", 17, 3), ("L", 17, 21), ("L", 7, 21), ("Z",), ("S",), ("O", 12, 18, 0.9), ("F",)]


def display():
    return [("M", 3, 5), ("L", 21, 5), ("L", 21, 16), ("L", 3, 16), ("Z",), ("S",),
            ("M", 12, 16), ("L", 12, 19.5), ("M", 8, 20), ("L", 16, 20), ("S",)]


def logout():
    """A door frame with an arrow leaving it."""
    return [("M", 10, 4), ("L", 5, 4), ("L", 5, 20), ("L", 10, 20), ("S",),
            ("M", 10, 12), ("L", 20, 12), ("M", 16.5, 8.5), ("L", 20, 12), ("L", 16.5, 15.5), ("S",)]


def bell():
    """Notifications (the Do not disturb bell without its slash)."""
    return dnd()[:-3]


def close():
    return [("M", 6.5, 6.5), ("L", 17.5, 17.5), ("M", 17.5, 6.5), ("L", 6.5, 17.5), ("S",)]


def refresh():
    return restart()


def password():
    """A small padlock for secured networks (same drawing as lock)."""
    return lock()


ICONS = {
    "volume": volume, "mic": mic, "brightness": brightness, "wifi": wifi, "wired": wired,
    "bluetooth": bluetooth, "dnd": dnd, "contrast": contrast, "game": game, "lock": lock, "power": power,
    "restart": restart, "settings": settings, "chevron": chevron, "check": check, "caps": caps, "moon": moon,
    "password": password, "headphones": headphones, "keyboard": keyboard, "mouse": mouse, "phone": phone,
    "display": display, "logout": logout, "bell": bell, "close": close, "refresh": refresh,
}


def ops(name, *args):
    return ICONS[name](*args)


def bounds(steps):
    """(min x, min y, max x, max y) of every point the steps touch (arcs and circles by their extent)."""
    xs, ys = [], []
    for s in steps:
        k = s[0]
        if k in ("M", "L"):
            xs.append(s[1]); ys.append(s[2])
        elif k == "C":
            xs += [s[1], s[3], s[5]]; ys += [s[2], s[4], s[6]]
        elif k in ("A", "O"):
            cx, cy, r = s[1], s[2], s[3]
            if k == "O":
                xs += [cx - r, cx + r]; ys += [cy - r, cy + r]
            else:
                a0, a1 = s[4], s[5]
                while a1 < a0:
                    a1 += 360
                degs = [a0, a1] + [d for d in range(-360, 721, 90) if a0 < d < a1]
                for d in degs:
                    x, y = _arc_pt(cx, cy, r, d)
                    xs.append(x); ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)


def paint(cr, steps, size, rgba):
    """Replay `steps` on cairo context `cr` in a size x size box; rgba = (r, g, b, a) 0..1."""
    s = size / 24.0
    cr.save()
    cr.scale(s, s)
    cr.set_line_width(STROKE)
    cr.set_line_cap(1)      # cairo.LINE_CAP_ROUND
    cr.set_line_join(1)     # cairo.LINE_JOIN_ROUND
    alpha = 1.0
    r, g, b, a = rgba
    cr.set_source_rgba(r, g, b, a)
    cr.new_path()
    for st in steps:
        k = st[0]
        if k == "alpha":
            alpha = st[1]
            cr.set_source_rgba(r, g, b, a * alpha)
        elif k == "M":
            cr.move_to(st[1], st[2])
        elif k == "L":
            cr.line_to(st[1], st[2])
        elif k == "C":
            cr.curve_to(*st[1:7])
        elif k == "Z":
            cr.close_path()
        elif k == "A":
            cr.arc(st[1], st[2], st[3], math.radians(st[4]), math.radians(st[5]))
        elif k == "O":
            cr.new_sub_path()
            cr.arc(st[1], st[2], st[3], 0, 2 * math.pi)
        elif k == "S":
            cr.stroke()
        elif k == "F":
            cr.fill()
    cr.new_path()
    cr.restore()
