#!/usr/bin/env python3
"""Check, on a machine with the real PyGObject + GTK 4 + libadwaita + gtk4-layer-shell (the VM or Yutu itself),
that every GTK class, method and constructor property app.py uses exists. Needs no display.

  python3 tests/test_app_smoke.py --api 2>/dev/null | python3 tests/vm_api_check.py
"""

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
mods = {}
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

mods.update(Gtk=Gtk, Gdk=Gdk, Gio=Gio, Adw=Adw)
try:
    from gi.repository import Pango  # noqa: E402
    mods["Pango"] = Pango
except ImportError:
    pass
try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell  # noqa: E402
    mods["Gtk4LayerShell"] = Gtk4LayerShell
except (ValueError, ImportError) as e:
    print("MISSING gtk4-layer-shell typelib:", e)
try:                                    # App.warm_draw (optional in the app: it skips the draw without them)
    gi.require_version("Gsk", "4.0")
    gi.require_version("Graphene", "1.0")
    from gi.repository import Graphene, Gsk  # noqa: E402
    mods.update(Gsk=Gsk, Graphene=Graphene)
except (ValueError, ImportError) as e:
    print("MISSING Gsk/Graphene typelib (warm-up draw skipped):", e)

# used on code paths the smoke test cannot reach (map handler, focus change), checked by hand here
EXTRA = [("Gtk.Window", "get_surface"), ("Gtk.Window", "is_active"), ("Gdk.Surface", "set_input_region"),
         ("Gtk.Widget", "get_color"), ("Gtk.CssProvider", "load_from_string"), ("Gtk.ListBoxRow", "get_index"),
         ("Gtk.Stack", "set_transition_type"), ("Adw.StyleManager", "set_color_scheme"),
         ("Gio.FileMonitor", "cancel"), ("Gtk4LayerShell", "set_monitor"), ("Gtk4LayerShell", "is_supported"),
         # warm-up and first-frame line (App.warm_measure, warm_draw, watch_first_frame)
         ("Gtk.IconTheme", "has_icon"), ("Gsk.Renderer", "render_texture"), ("Gdk.FrameClock", "connect"),
         ("Gdk.FrameClock", "disconnect"), ("Pango.Layout", "set_markup"), ("Gtk.Box", "measure"),
         # the pad (App.on_pad)
         ("Gtk.Window", "get_focus"), ("Gtk.Window", "child_focus"), ("Gtk.Window", "set_focus_visible"),
         ("Gtk.Widget", "get_mapped"), ("Gtk.Widget", "activate"), ("Gtk.DirectionType", "TAB_FORWARD")]
SKIP = {"Gtk.W", "Gtk.Stack append", "Gtk.Grid append", "Gtk.Box get_index", "Gtk.Box get_next_sibling"}

bad = 0
pairs = [tuple(line.split(" ", 1)) for line in sys.stdin.read().splitlines() if " " in line] + EXTRA
for owner, attr in sorted(set(pairs)):
    if owner in SKIP or "%s %s" % (owner, attr) in SKIP:
        continue
    parts = owner.split(".")
    mod = mods.get(parts[0])
    if mod is None:
        print("SKIP (module not loaded)", owner, attr)
        continue
    obj = mod
    for p in parts[1:]:
        obj = getattr(obj, p, None)
    if obj is None:
        print("MISSING class", owner)
        bad += 1
        continue
    if attr.startswith("prop:"):
        names = {p.name for p in obj.list_properties()}
        if attr[5:].replace("_", "-") not in names:
            print("MISSING property", owner, attr[5:])
            bad += 1
    elif not hasattr(obj, attr):
        print("MISSING", owner, attr)
        bad += 1
print("checked %d, missing %d; GTK %d.%d.%d, libadwaita %d.%d" % (
    len(set(pairs)), bad, Gtk.get_major_version(), Gtk.get_minor_version(), Gtk.get_micro_version(),
    Adw.get_major_version(), Adw.get_minor_version()))
sys.exit(1 if bad else 0)
