"""The dock's and the grid's CSS, made from the look's colour roles (apps.look_colors). Pure Python.

Design tokens as in docs/DESIGN.md 2.x: 4 px grid, base radius 14 (dock shelf r + 8, app tiles r + 2), body 14 px,
meta 12 px, calm 240 ms transitions with the "moonrise" curve. Jade (accent2) marks an open app, the look's
warm metal (accent3: copper/gold in Full Moon) marks the app in use; lantern red is never used here.
"""

from . import apps as A

FONT = '"Inter", "Noto Sans", "Noto Sans CJK SC", sans-serif'
BRUSH = '"Ma Shan Zheng", "Noto Serif CJK SC", serif'
MOONRISE = "cubic-bezier(0.22, 1, 0.36, 1)"


def rgba(hex_color, alpha):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "rgba(%d, %d, %d, %.2f)" % (r, g, b, alpha)


def luminance(hex_color):
    h = hex_color.lstrip("#")

    def ch(v):
        v = int(v, 16) / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(h[i:i + 2]) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_text(colors):
    """The look's text colour, or night ink / porcelain white when the look's own pair reads badly (< 4.5:1)."""
    bg, fg = colors["background"], colors["text"]
    if contrast(bg, fg) >= 4.5:
        return fg
    return "#0E1420" if luminance(bg) > 0.4 else "#F4F1EA"


def css(colors=None, icon_size=A.DEFAULT_ICON_SIZE):
    c = dict(A.DEFAULT_COLORS)
    c.update(colors or {})
    text = readable_text(c)
    tile = icon_size + A.DOCK_SLOT
    return "\n".join([
        "window.yutu-dock, window.yutu-grid, window.yutu-dock popover { font-family: %s; font-size: 14px; }" % FONT,
        "window.yutu-dock { background: transparent; }",
        # The shelf: solid ink with a thin warm-metal rim, like a lacquer tray. Every surface here is fully solid
        # (design 7.2; see-through panels are hard to read).
        ".dock-shelf { background: %s; border: 1px solid %s; border-radius: 22px; padding: 6px 10px;"
        " margin: 0 8px 8px 8px; box-shadow: 0 4px 16px %s; }" % (
            rgba(c["background"], 1.0), rgba(c["accent3"], 0.45), rgba("#000000", 0.35)),
        ".dock-app { background: transparent; border: none; box-shadow: none; padding: 4px 4px 2px 4px;"
        " border-radius: 16px; min-width: %dpx; transition: background-color 240ms %s; }" % (tile - 8, MOONRISE),
        ".dock-app:hover { background: %s; }" % rgba(text, 0.10),
        ".dock-app:active { background: %s; }" % rgba(text, 0.18),
        ".dock-app image { -gtk-icon-shadow: 0 2px 4px %s; }" % rgba("#000000", 0.35),
        ".dock-dot { min-width: 6px; min-height: 6px; border-radius: 3px; background: transparent; margin-top: 2px;"
        " transition: all 240ms %s; }" % MOONRISE,
        ".dock-dot.open { background: %s; }" % c["accent2"],
        ".dock-dot.focused { min-width: 16px; background: %s; }" % c["accent3"],
        ".dock-sep { min-width: 1px; background: %s; margin: 10px 6px; }" % rgba(c["muted"], 0.30),
        ".dock-grid-icon { color: %s; }" % c["accent3"],
        ".dock-letter { color: %s; background: %s; border-radius: 14px; font-size: %dpx; font-weight: 600; }" % (
            text, rgba(c["surface"], 1.0), max(14, icon_size // 2)),
        # The app's name above the dock while the pointer is on its icon. No shadow and no margin: both are part of
        # the popover's surface, which would then reach down over the icon and take the pointer from it.
        "popover.dock-name > contents { background: %s; color: %s; border: 1px solid %s; border-radius: 10px;"
        " padding: 6px 12px; margin: 0; box-shadow: none; }" % (
            rgba(c["background"], 1.0), text, rgba(c["accent3"], 0.40)),
        # Right-click menu.
        "popover.dock-menu > contents { background: %s; color: %s; border: 1px solid %s; border-radius: 14px;"
        " padding: 6px; }" % (rgba(c["background"], 1.0), text, rgba(c["accent3"], 0.40)),
        "popover.dock-menu label.menu-title { color: %s; font-size: 12px; padding: 4px 10px 6px 10px; }" % rgba(
            text, 0.70),
        "popover.dock-menu button { background: transparent; color: %s; border: none; box-shadow: none;"
        " border-radius: 10px; padding: 8px 14px; }" % text,
        "popover.dock-menu button:hover { background: %s; }" % rgba(c["accent"], 0.22),
        "popover.dock-menu button.close-app { color: %s; font-weight: 600; }" % text,
        "popover.dock-menu button.close-app:hover { background: %s; }" % rgba(c["urgent"], 0.30),
        # Full-screen app grid.
        "window.yutu-grid { background: %s; color: %s; }" % (rgba(c["background"], 1.0), text),
        ".grid-seal { font-family: %s; font-size: 22px; color: %s; background: %s; border-radius: 10px;"
        " padding: 2px 12px; }" % (BRUSH, "#F4F1EA", c["surface"]),
        ".grid-title { font-size: 18px; font-weight: 600; }",
        "entry.grid-search, searchbar entry, .grid-search { min-height: 44px; font-size: 16px; border-radius: 22px;"
        " background: %s; color: %s; border: 1px solid %s; padding: 0 16px; }" % (
            rgba(c["text"], 0.08) if text == c["text"] else rgba(text, 0.08), text, rgba(c["accent3"], 0.40)),
        ".grid-search:focus-within { border-color: %s; }" % c["accent2"],
        ".grid-app { background: transparent; border: none; box-shadow: none; border-radius: 18px; padding: 12px 6px; "
        "transition: background-color 240ms %s; }" % MOONRISE,
        ".grid-app:hover, .grid-app:focus-visible { background: %s; }" % rgba(c["accent"], 0.18),
        ".grid-app:focus-visible { outline: 2px solid %s; outline-offset: -2px; }" % c["accent2"],
        ".grid-app:active { background: %s; }" % rgba(c["accent"], 0.26),
        # The grid's close button (top right): a round ink button with a thin warm-metal rim, like the shelf.
        "button.grid-close { min-width: 40px; min-height: 40px; padding: 0; border-radius: 20px; color: %s;"
        " background: %s; border: 1px solid %s; box-shadow: none; transition: background-color 240ms %s; }" % (
            text, rgba(text, 0.08), rgba(c["accent3"], 0.45), MOONRISE),
        "button.grid-close:hover { background: %s; }" % rgba(text, 0.16),
        "button.grid-close:active { background: %s; }" % rgba(text, 0.24),
        "button.grid-close:focus-visible { outline: 2px solid %s; outline-offset: 2px; }" % c["accent2"],
        ".grid-name { font-size: 13px; }",
        ".grid-hint, .grid-empty { color: %s; font-size: 12px; }" % rgba(text, 0.65),
        ".grid-empty { font-size: 14px; }",
        "",
    ])
