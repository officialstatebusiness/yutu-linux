"""The dock and the app grid: two GTK 4 layer-shell surfaces in one resident process.

  dock  (namespace yutu-dock, top layer, bottom edge)  large app icons; reserves its strip so windows never hide it.
        Click: open the app, or bring its window forward (click again: its next window). Middle-click: new window.
        Right-click: a small menu with New window, Close, Keep in dock / Remove from dock, Add to game menu.
        A jade dot under an icon = the app is open; a wider warm dot = the app in use. The app's name shows above
        the dock while the pointer is on its icon. When the row would be wider than the screen the icons are drawn
        smaller (apps.fit_icon_size); the saved size stays.
  grid  (namespace yutu-grid, overlay layer, whole screen, made on first use)  every app as a big icon, everyday
        apps first, with a search field that has the keyboard at once. A search also finds the pages of the quick
        settings panel (apps.panel_pages). The rows are centred (a short last row too). Enter
        opens the best match; Escape, the close button (top right, reachable with Tab) or a click on the empty
        background closes it.
  An app that cannot start (its program ends with an error within launch.START_WAIT_S seconds and no window of
  it appeared) gets a plain notification, e.g. "Terminal could not start." (launch.py sends it here).
  While the pointer is on the dock (or its menu is open) the dock keeps its width when apps close, so the icons
  stay under the pointer; it shrinks once the pointer leaves.

  The game menu (desktop/moon-terrace): while it covers the desktop the dock is hidden, unless the owner keeps it
  (apps.menu_hides). In game-menu mode the app grid's key and button open the menu's search instead of the grid; if
  the menu does not answer, the grid opens after all. "Add to game menu" runs `yutu-terrace link app:ID`.

Idle cost: no timers and no polling. The main loop sleeps on Hyprland's event socket (open/close/focus lines), the
control socket, the menu-entry monitor (Gio.AppInfoMonitor) and three file monitors (dock.json, look.json and the
live home state), and the toolkit says when a screen is added, removed or resized. A burst of Hyprland events
causes one 60 ms debounce timer and one "j/clients" request; nothing runs between bursts. At a login into the game
menu one 4 s one-shot waits for it, once (apps.menu_wait).
"""

import os
import socket
import sys
import time

from . import apps as A
from . import hypr as H
from . import proto as P
from . import style as S

DOCK_NS, GRID_NS = "yutu-dock", "yutu-grid"
REFRESH_MS = 60
RECONNECT_MS = (1000, 2000, 5000, 10000, 30000)
HINT_DELAY_S = 8
PENDING_S = 15          # how long a launch waits for its window or its failure report (launch.START_WAIT_S + margin)
GRID_ICON = 72
NAME_GAP = 12           # from an icon's button up to its name: the shelf's padding and rim (7 px) and a little air
GRID_HINT = ("To close an app: right-click it in the dock and choose Close, or press Super + Q.   "
             "Esc or \u2715 goes back.")


def sd_notify(state):
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        s.connect(addr)
        s.sendall(state.encode())
    except OSError:
        pass
    finally:
        s.close()


def main():
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    from gi.repository import Gdk, Gio, GLib, Gtk, Pango

    if P.send(("reload",)):
        sys.stderr.write("yutu-dock: already running\n")
        return 0
    if LS is not None and not LS.is_supported():
        LS = None
    if LS is None:
        sys.stderr.write("yutu-dock: gtk4-layer-shell is not available; the dock opens as a normal window\n")

    Gtk.init()
    display = Gdk.Display.get_default()
    if display is None:
        sys.stderr.write("yutu-dock: no display (WAYLAND_DISPLAY not set?)\n")
        return 1
    icon_theme = Gtk.IconTheme.get_for_display(display)

    def screen_width(win):
        """The width of the screen `win` is on (the first screen while it is on none yet), 0 when not known."""
        surface = win.get_surface()
        mon = display.get_monitor_at_surface(surface) if surface is not None else None
        if mon is None:
            mons = display.get_monitors()
            mon = mons.get_item(0) if mons is not None and mons.get_n_items() else None
        return mon.get_geometry().width if mon is not None else 0

    def name_widget(widget, name):
        """An icon-only control's name for the screen reader."""
        try:
            widget.update_property([Gtk.AccessibleProperty.LABEL], [name])
        except (TypeError, AttributeError):
            pass                                   # older bindings

    class Dock:
        def __init__(self):
            self.cfg = A.load_config()
            self.look = A.read_look()
            self.apps = A.scan()
            self.grid_list = A.grid_apps(self.apps)
            self.pages = A.panel_pages()
            self.size = self.cfg["icon_size"]      # the size drawn: smaller when the row would not fit the screen
            self.grow_later = False    # there is room for bigger icons, but the pointer is on the dock
            self.screens = []
            self.clients = []
            self.active = None
            self.signature = None
            self.refresh_id = 0
            self.apps_id = 0
            self.reconnect_step = 0
            self.events = None
            self.menu = None
            self.refresh_pending = False
            self.menus_attached = 0
            self.grid = None
            self.monitors = []
            self.pending = {}          # app id -> (launch time, that app's window addresses at launch)
            self.keep = False          # keep the dock's width (pointer on it, or its menu used): see hold_width
            self.after_menu = False    # a menu closed and the pointer has not come back to the dock yet
            self.held = 0
            self.live = A.read_live()  # the live home state (None: not known, the dock shows)
            self.waited = False        # the one wait for a menu that is starting is over (apps.menu_wait)
            self.wait_id = 0
            self.children = set()      # yutu-terrace commands still running
            self.searching = False     # one of them is the menu's search

            self.provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(display, self.provider,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
            self.load_css()

            self.win = Gtk.Window(title="Dock")
            self.win.add_css_class("yutu-dock")
            self.win.set_decorated(False)
            self.win.set_resizable(False)
            if LS is not None:
                LS.init_for_window(self.win)
                LS.set_namespace(self.win, DOCK_NS)
                LS.set_layer(self.win, LS.Layer.TOP)
                LS.set_anchor(self.win, LS.Edge.BOTTOM, True)
                LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
                LS.auto_exclusive_zone_enable(self.win)
            self.shelf = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=A.DOCK_GAP)
            self.shelf.add_css_class("dock-shelf")
            self.win.set_child(self.shelf)
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", self.on_pointer_enter)
            motion.connect("leave", self.on_pointer_leave)
            self.win.add_controller(motion)
            self.name_label = Gtk.Label()
            self.name_label.set_justify(Gtk.Justification.CENTER)
            self.name_label.set_wrap(True)
            self.name_label.set_max_width_chars(48)
            self.name_pop = Gtk.Popover()
            self.name_pop.add_css_class("dock-name")
            self.name_pop.set_has_arrow(False)
            self.name_pop.set_autohide(False)          # it takes no click, no key and no focus
            self.name_pop.set_can_target(False)
            self.name_pop.set_position(Gtk.PositionType.TOP)
            self.name_pop.set_offset(0, -NAME_GAP)
            self.name_pop.set_child(self.name_label)
            self.watch_screens()
            self.win.connect("realize", self.on_realize)

            self.watch_files()
            Gio.AppInfoMonitor.get().connect("changed", lambda *_: self.schedule_apps())
            self.listen()
            self.connect_events()
            self.refresh()
            self.check_wait()
            self.apply_enabled()
            sd_notify("READY=1")
            if A.hint_due():
                GLib.timeout_add_seconds(HINT_DELAY_S, self.show_hint)

        # ------------------------------------------------------------ settings and colours

        def load_css(self):
            text = S.css(A.look_colors(self.look), self.size)
            if hasattr(self.provider, "load_from_string"):      # GTK 4.12 and newer
                self.provider.load_from_string(text)
            else:
                self.provider.load_from_data(text, -1)

        def watch_files(self):
            for path in (A.dock_config_path(), A.look_path()):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                mon = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
                mon.connect("changed", self.on_file_changed)
                self.monitors.append(mon)
            path = A.live_path()
            if path is None:
                return
            try:        # its folder first: GLib watches a missing folder by looking again every few seconds
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                mon = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except (OSError, GLib.Error) as e:
                sys.stderr.write("yutu-dock: the home state is not watched: %s\n" % e)
                self.live = None                       # never hide on a state that would not be seen to change
                return
            mon.connect("changed", self.on_live_changed)
            self.monitors.append(mon)
            self.live = A.read_live()                  # again: it may have changed before the watch was there

        @staticmethod
        def is_settled(event):
            return event in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                             Gio.FileMonitorEvent.DELETED, Gio.FileMonitorEvent.RENAMED,
                             Gio.FileMonitorEvent.MOVED_IN)

        def on_file_changed(self, _mon, _f, _other, event):
            if self.is_settled(event):
                self.reload()

        # ------------------------------------------------------------ the game menu

        def on_live_changed(self, _mon, _f, _other, event):
            if not self.is_settled(event):
                return
            old, self.live = self.live, A.read_live()
            if self.live == old:
                return
            self.check_wait()
            self.apply_enabled()
            if self.live is not None and self.live.covering and not (old is not None and old.covering):
                self.toggle_grid(False)                # the menu has just covered the desktop: no grid over it

        def check_wait(self):
            """Start or stop the one-shot that ends the wait for a starting menu (apps.menu_wait)."""
            self.waited, waiting = A.menu_wait(self.live, self.waited, self.wait_id != 0)
            if waiting and not self.wait_id:
                self.wait_id = GLib.timeout_add(A.grace_ms(), self.on_waited)
            elif not waiting and self.wait_id:
                GLib.source_remove(self.wait_id)
                self.wait_id = 0

        def on_waited(self):
            self.wait_id = 0
            self.waited = True
            self.apply_enabled()
            return GLib.SOURCE_REMOVE

        def run_child(self, argv, done):
            """Run a short command without waiting for it; done(True) when it ended with 0. False: not started."""
            try:
                child = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_SILENCE
                                           | Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error as e:
                sys.stderr.write("yutu-dock: could not run %s: %s\n" % (argv[0], e.message))
                return False
            self.children.add(child)

            def ended(proc, res):
                self.children.discard(proc)
                try:
                    proc.wait_finish(res)
                    good = proc.get_if_exited() and proc.get_exit_status() == 0
                except GLib.Error:
                    good = False
                done(good)
            child.wait_async(None, ended)
            return True

        def grid_command(self, want=None):
            """The app grid's key, button and command: the menu's search in game-menu mode, else the grid."""
            visible = self.grid is not None and self.grid.win.get_visible()
            if A.grid_is_search(A.read_live(), visible, want):
                if self.searching:
                    return                             # asked a moment ago, the menu is still answering
                if self.run_child(A.search_argv(), self.on_search_asked):
                    self.searching = True
                    return
                want = True
            self.toggle_grid(want)

        def on_search_asked(self, good):
            self.searching = False
            if not good:                               # the menu is not there: never leave the owner with nothing
                self.toggle_grid(True)

        def add_to_menu(self, app_id, name):
            def done(good):
                if good:
                    self.notify(A.TEXT_ADDED % name, "", ms=5000)
                else:
                    self.notify(A.TEXT_NOT_ADDED % name, "", "dialog-warning-symbolic", 10000)
            if not self.run_child(A.add_to_menu_argv(app_id), done):
                done(False)

        def stop(self):
            """The end of the dock: nothing it started is left waiting."""
            if self.wait_id:
                GLib.source_remove(self.wait_id)
                self.wait_id = 0
            for mon in self.monitors:
                mon.cancel()
            self.monitors = []
            self.hide_name()

        def reload(self):
            old, self.cfg = self.cfg, A.load_config()
            if self.cfg["icon_size"] != old["icon_size"]:
                self.size = self.cfg["icon_size"]
            self.look = A.read_look()
            self.load_css()
            self.signature = None
            self.refresh()
            self.apply_enabled()
            if self.grid is not None:
                self.grid.rebuild()

        def apply_enabled(self):
            show = (self.cfg["enabled"] and not A.other_dock_on(self.look)
                    and not A.menu_hides(self.look, self.live, self.waited))
            if show and not self.win.get_visible():
                self.win.present()
            elif not show and self.win.get_visible():
                if self.menu is not None:
                    self.menu.popdown()
                self.hide_name()
                self.win.set_visible(False)

        def schedule_apps(self):
            if not self.apps_id:
                self.apps_id = GLib.timeout_add(500, self.rescan_apps)

        def rescan_apps(self):
            self.apps_id = 0
            self.apps = A.scan()
            self.grid_list = A.grid_apps(self.apps)
            self.pages = A.panel_pages()
            self.signature = None
            self.refresh()
            if self.grid is not None:
                self.grid.rebuild()
            return GLib.SOURCE_REMOVE

        # ------------------------------------------------------------ Hyprland events (no polling)

        def connect_events(self):
            d = H.socket_dir()
            if d is None:
                sys.stderr.write("yutu-dock: HYPRLAND_INSTANCE_SIGNATURE is not set; open windows are not shown\n")
                return
            client = Gio.SocketClient()
            client.connect_async(Gio.UnixSocketAddress.new(os.path.join(d, ".socket2.sock")), None,
                                 self.on_events_connected)

        def on_events_connected(self, client, res):
            try:
                conn = client.connect_finish(res)
            except GLib.Error:
                self.retry_events()
                return
            self.reconnect_step = 0
            self.events = (conn, Gio.DataInputStream.new(conn.get_input_stream()))
            self.read_event()
            self.schedule_refresh()

        def read_event(self):
            _conn, stream = self.events
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_event)

        def on_event(self, stream, res):
            try:
                line, _len = stream.read_line_finish_utf8(res)
            except GLib.Error:
                line = None
            if line is None:                       # Hyprland went away or restarted
                self.events = None
                self.retry_events()
                return
            act = H.active_from_event(line)
            if act is not None:
                self.active = act or None
            if H.needs_refresh(line):
                self.schedule_refresh()
            self.read_event()

        def retry_events(self):
            delay = RECONNECT_MS[min(self.reconnect_step, len(RECONNECT_MS) - 1)]
            self.reconnect_step += 1
            GLib.timeout_add(delay, lambda: (self.connect_events(), GLib.SOURCE_REMOVE)[1])

        def schedule_refresh(self):
            if not self.refresh_id:
                self.refresh_id = GLib.timeout_add(REFRESH_MS, self.on_refresh_timer)

        def on_refresh_timer(self):
            self.refresh_id = 0
            self.clients = H.clients()
            if self.active is None:
                self.active = H.active_address()
            self.refresh()
            return GLib.SOURCE_REMOVE

        # ------------------------------------------------------------ the screen's width

        def watch_screens(self):
            """The toolkit tells when a screen comes, goes or changes its size: the row is measured again then."""
            self.screens = []
            mons = display.get_monitors()
            if mons is None:
                return
            mons.connect("items-changed", self.on_screens_changed)
            self.watch_sizes(mons)

        def watch_sizes(self, mons):
            now = [mons.get_item(i) for i in range(mons.get_n_items())]
            for mon in now:
                if mon not in self.screens:
                    mon.connect("notify::geometry", self.on_screen_changed)
            self.screens = now

        def on_screens_changed(self, mons, *_a):
            self.watch_sizes(mons)
            self.on_screen_changed()

        def on_realize(self, win):
            surface = win.get_surface()
            if surface is not None:
                surface.connect("enter-monitor", self.on_screen_changed)

        def on_screen_changed(self, *_a):
            if self.held:
                self.release_width()                   # a width held for the old screen may not fit the new one
            self.schedule_refresh()

        def pick_size(self, count):
            """The icon size for a row of `count` apps on this screen. While the pointer is on the dock the icons may
            get smaller but not bigger, so they stay under the pointer; on_pointer_leave catches up."""
            size = A.fit_icon_size(self.cfg["icon_size"], count, screen_width(self.win))
            self.grow_later = self.keep and size > self.size
            if self.grow_later or size == self.size:
                return
            self.size = size
            self.load_css()

        # ------------------------------------------------------------ the row of icons

        def refresh(self):
            if self.menus_attached:
                # A right-click menu is still attached to one of the buttons (open, or closing). Rebuilding the row
                # now would take its anchor away under it (opening the menu moves the keyboard to the dock, and
                # Hyprland then reports "no window in use", which changes the row; Keep in dock / Remove from dock
                # change it too). The row is redrawn as soon as the menu has let go of its button.
                self.refresh_pending = True
                return
            self.refresh_pending = False
            items = A.dock_items(self.cfg["pinned"], self.apps, self.clients, self.active)
            self.prune_pending(items)
            self.pick_size(len(items))
            sig = (self.size, tuple((i["key"], i["icon"], i["pinned"], tuple(i["windows"]), i["focused"])
                                    for i in items))
            if sig == self.signature:
                return
            self.signature = sig
            self.items = items
            self.hold_width()
            self.hide_name()                           # it hangs on a button that goes now
            child = self.shelf.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.shelf.remove(child)
                child = nxt
            self.shelf.append(self.grid_button())
            sep = Gtk.Box()
            sep.add_css_class("dock-sep")
            self.shelf.append(sep)
            for it in items:
                self.shelf.append(self.item_button(it))

        def icon_widget(self, icon, name, size, more=()):
            """The app's picture: its own icon (a file or a theme name), then `more` names, then the theme's
            generic app icon; a letter tile only when the theme has none of them."""
            if icon and os.path.isabs(icon) and os.path.isfile(icon):
                img = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(icon)))
            else:
                found = next((n for n in [icon, *more, *A.GENERIC_ICONS] if n and icon_theme.has_icon(n)), None)
                if found is None:
                    lb = Gtk.Label(label=(name or "?")[:1].upper())
                    lb.add_css_class("dock-letter")
                    lb.set_size_request(size, size)
                    return lb
                img = Gtk.Image.new_from_icon_name(found)
            img.set_pixel_size(size)
            return img

        def show_name(self, button, text):
            """The name above the dock. Not a tooltip: the toolkit lays a tooltip over the icons."""
            self.hide_name()
            if self.menus_attached:
                return
            self.name_label.set_text(text)
            self.name_pop.set_parent(button)
            self.name_pop.popup()

        def hide_name(self, button=None):
            """Take the name away; with a button, only when it is that button's."""
            parent = self.name_pop.get_parent()
            if parent is None or button not in (None, parent):
                return
            self.name_pop.popdown()
            self.name_pop.unparent()

        def name_on_hover(self, button, name, text):
            name_widget(button, name)
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", lambda *_: self.show_name(button, text))
            motion.connect("leave", lambda *_: self.hide_name(button))
            button.add_controller(motion)

        def grid_button(self):
            size = self.size
            b = Gtk.Button()
            b.add_css_class("dock-app")
            self.name_on_hover(b, "All apps", "All apps (Super + D)")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            area = Gtk.DrawingArea()
            area.add_css_class("dock-grid-icon")
            area.set_content_width(size)
            area.set_content_height(size)
            area.set_draw_func(draw_grid_icon)
            box.append(area)
            dot = Gtk.Box()
            dot.add_css_class("dock-dot")
            dot.set_halign(Gtk.Align.CENTER)
            box.append(dot)
            b.set_child(box)
            b.connect("clicked", lambda *_: self.grid_command())
            return b

        def item_button(self, it):
            size = self.size
            b = Gtk.Button()
            b.add_css_class("dock-app")
            self.name_on_hover(b, it["name"], A.dock_tip(it))
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            more = () if it["app_id"] else A.window_icons(it["icon"])
            box.append(self.icon_widget(it["icon"], it["name"], size, more))
            dot = Gtk.Box()
            dot.add_css_class("dock-dot")
            if it["windows"]:
                dot.add_css_class("open")
            if it["focused"]:
                dot.add_css_class("focused")
            dot.set_halign(Gtk.Align.CENTER)
            box.append(dot)
            b.set_child(box)
            b.connect("clicked", lambda *_: self.activate(it))
            for button, handler in ((2, self.new_window), (3, self.open_menu)):
                g = Gtk.GestureClick()
                g.set_button(button)
                g.connect("pressed", lambda _g, _n, _x, _y, h=handler, btn=b: h(it, btn))
                b.add_controller(g)
            return b

        # ------------------------------------------------------------ actions

        def activate(self, it):
            if it["windows"]:
                addr = A.next_window(it, self.active)
                if addr and H.ok(H.request(H.focus_cmd(addr))):
                    return
            if it["app_id"]:
                self.launch(it["app_id"])

        def new_window(self, it, _btn=None):
            if it["app_id"]:
                self.launch(it["app_id"])

        def launch(self, app_id):
            if H.ok(H.request(H.launch_cmd(app_id))):
                # `yutu-dock open` reports back ("failed ID reason") if the program ends with an error before any
                # window of it appears. Remember which windows it had, so a new one cancels the notice.
                before = next((tuple(i["windows"]) for i in getattr(self, "items", []) if i["app_id"] == app_id), ())
                self.pending[app_id] = (time.monotonic(), before)
                return True
            info = Gio.DesktopAppInfo.new(app_id + ".desktop")
            if info is None:
                return False
            try:
                return info.launch([], display.get_app_launch_context())
            except GLib.Error as e:
                sys.stderr.write("yutu-dock: could not open %s: %s\n" % (app_id, e.message))
                return False

        def open_page(self, page):
            """A page of the quick settings panel, from the grid's search."""
            def done(good):
                if not good:
                    self.notify("Quick settings did not open", "Please try again in a moment.",
                                "dialog-warning-symbolic", 10000)
            if not self.run_child(A.panel_argv(page), done):
                done(False)

        def close(self, it):
            for addr in list(it["windows"]):
                H.request(H.close_cmd(addr))

        def set_pinned(self, app_id, on):
            if on:
                A.pin(self.cfg, app_id)
            else:
                A.unpin(self.cfg, app_id, self.apps)    # also a saved pin that shows as it (apps.fold_browser)
            try:
                A.save_config(self.cfg)        # the file monitor then reloads; refresh now anyway
            except OSError as e:
                sys.stderr.write("yutu-dock: could not save the dock: %s\n" % e)
            self.signature = None
            self.refresh()

        def open_menu(self, it, anchor):
            self.hide_name()
            if self.menu is not None:
                self.menu.popdown()
            pop = Gtk.Popover()
            pop.add_css_class("dock-menu")
            pop.set_has_arrow(False)
            pop.set_position(Gtk.PositionType.TOP)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title = Gtk.Label(label=it["name"], xalign=0.0)
            title.add_css_class("menu-title")
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(28)
            box.append(title)

            def entry(text, fn, css=None):
                b = Gtk.Button(label=text)
                b.get_child().set_xalign(0.0)
                if css:
                    b.add_css_class(css)
                b.connect("clicked", lambda *_: (pop.popdown(), fn()))
                box.append(b)

            n = len(it["windows"])
            if it["app_id"]:
                entry("New window" if n else "Open", lambda: self.launch(it["app_id"]))
            if n:
                entry("Show", lambda: self.activate(it))
                entry("Close" if n == 1 else "Close all %d windows" % n, lambda: self.close(it), "close-app")
            if it["app_id"]:
                if it["pinned"]:
                    entry("Remove from dock", lambda: self.set_pinned(it["app_id"], False))
                else:
                    entry("Keep in dock", lambda: self.set_pinned(it["app_id"], True))
            if A.can_add_to_menu(it["app_id"]):
                entry(A.TEXT_ADD_TO_MENU, lambda: self.add_to_menu(it["app_id"], it["name"]))
            pop.set_child(box)
            pop.set_parent(anchor)
            self.menus_attached += 1
            self.keep = True
            self.hold_width()
            self.menu = pop
            if LS is not None:
                LS.set_keyboard_mode(self.win, LS.KeyboardMode.ON_DEMAND)
            pop.connect("closed", self.on_menu_closed)
            pop.popup()

        def on_menu_closed(self, pop):
            if LS is not None:
                LS.set_keyboard_mode(self.win, LS.KeyboardMode.NONE)
            if self.menu is pop:
                self.menu = None

            def after():
                if pop.get_parent() is None:           # already let go (closed twice)
                    return GLib.SOURCE_REMOVE
                pop.unparent()
                self.menus_attached = max(0, self.menus_attached - 1)
                if not self.menus_attached and self.refresh_pending:
                    self.refresh()
                if not self.menus_attached:
                    self.after_menu = True
                return GLib.SOURCE_REMOVE
            GLib.idle_add(after)

        # ------------------------------------------------------------ steady icons under the pointer

        def on_pointer_enter(self, *_a):
            self.keep = True
            self.after_menu = False

        def on_pointer_leave(self, *_a):
            # A menu's own surface coming and going sends leave events too: the width stays held from opening a
            # menu until the pointer has come back to the dock and left it again (Close in the menu shrinks the
            # dock only after that, so the next click still lands on the icon that was there).
            if self.menus_attached or self.after_menu:
                return
            self.keep = False
            if self.held:
                self.release_width()
            if self.grow_later:
                self.refresh()

        def hold_width(self):
            """Called just before the row is rebuilt and when a menu opens: while `keep` is on, the dock keeps at
            least its present width, so the pinned icons stay where they are when apps close (the free space sits
            at the right end of the shelf). Event driven only: no timer."""
            if not (self.keep or self.menus_attached) or not self.win.get_visible():
                return
            w = self.win.get_width()
            if w > self.held:
                self.held = w
                self.win.set_size_request(w, -1)

        def release_width(self):
            self.held = 0
            self.win.set_size_request(-1, -1)
            self.win.queue_resize()

        # ------------------------------------------------------------ apps that cannot start

        def prune_pending(self, items):
            """A launch is settled once a new window of that app shows (or PENDING_S passed): no notice then.
            Runs with the Hyprland events that refresh the dock anyway, so it needs no timer."""
            if not self.pending:
                return
            now = time.monotonic()
            wins = {i["app_id"]: set(i["windows"]) for i in items if i["app_id"]}
            for app_id, (t, before) in list(self.pending.items()):
                if now - t > PENDING_S or wins.get(app_id, set()) - set(before):
                    del self.pending[app_id]

        def on_launch_failed(self, app_id, reason):
            pend = self.pending.pop(app_id, None)
            if pend is None or time.monotonic() - pend[0] > PENDING_S:
                return                         # not opened from here just now, or a window already showed
            items = A.dock_items(self.cfg["pinned"], self.apps, self.clients, self.active)
            now = next((set(i["windows"]) for i in items if i["app_id"] == app_id), set())
            if now - set(pend[1]):
                return                         # a new window of it is on screen after all
            app = self.apps.get(app_id)
            name = app.name if app is not None else A.window_name(app_id)
            self.notify("%s could not start." % name, reason, "dialog-warning-symbolic", 10000)

        def notify(self, title, body, icon="dialog-information-symbolic", ms=15000):
            """One desktop notification (the session's notification service); False when there is none."""
            try:
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                         "org.freedesktop.Notifications", "Notify",
                         GLib.Variant("(susssasa{sv}i)", ("Yutu", 0, icon, title, body or "", [], {}, ms)),
                         None, Gio.DBusCallFlags.NONE, 2000, None, None, None)
                return True
            except (GLib.Error, OSError):
                return False

        def toggle_grid(self, want=None):
            if self.grid is None:
                if want is False:
                    return
                self.grid = Grid(self)
            self.grid.toggle(want)

        # ------------------------------------------------------------ control socket

        def listen(self):
            path = P.sock_path()
            try:
                os.unlink(path)
            except OSError:
                pass
            self.service = Gio.SocketService()
            self.service.add_address(Gio.UnixSocketAddress.new(path), Gio.SocketType.STREAM,
                                     Gio.SocketProtocol.DEFAULT, None)
            os.chmod(path, 0o600)
            self.service.connect("incoming", self.on_incoming)
            self.service.start()

        def on_incoming(self, _service, conn, _source):
            stream = Gio.DataInputStream.new(conn.get_input_stream())
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.on_command, conn)
            return True

        def on_command(self, stream, res, conn):
            try:
                line, _len = stream.read_line_finish_utf8(res)
            except GLib.Error:
                line = None
            cmd = P.decode(line)
            failed = None if cmd else P.decode_failure(line)
            reply = b"ok\n" if cmd or failed else b"no\n"
            try:
                conn.get_output_stream().write_all(reply, None)
                conn.close(None)
            except GLib.Error:
                pass
            if failed is not None:
                self.on_launch_failed(*failed)
            elif cmd == ("reload",):
                self.reload()
            elif cmd == ("quit",):
                loop.quit()
            elif cmd and cmd[0] == "grid":
                self.grid_command({"toggle": None, "open": True, "close": False}[cmd[1]])

        # ------------------------------------------------------------ first-run hint

        def show_hint(self):
            if not self.win.get_visible():
                return GLib.SOURCE_REMOVE              # it speaks about the dock: at another login, then
            if self.notify(A.HINT_TITLE, A.HINT_BODY, "window-close-symbolic", 15000):
                try:
                    A.mark_hint_shown()
                except OSError:
                    pass
            return GLib.SOURCE_REMOVE

    class Grid:
        """The full-screen app grid. The tiles sit in centred rows of A.grid_columns() (worked out from the screen
        width each time the grid opens), so the grid is balanced and a short last row is centred too."""

        def __init__(self, dock):
            self.dock = dock
            self.query = ""
            self.columns = A.GRID_MAX_COLS
            self.tiles = {}
            self.shown = []
            win = Gtk.Window(title="Apps")
            win.add_css_class("yutu-grid")
            win.set_decorated(False)
            if LS is not None:
                LS.init_for_window(win)
                LS.set_namespace(win, GRID_NS)
                LS.set_layer(win, LS.Layer.OVERLAY)
                for e in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                    LS.set_anchor(win, e, True)
                LS.set_exclusive_zone(win, -1)
                LS.set_keyboard_mode(win, LS.KeyboardMode.EXCLUSIVE)
            else:
                win.set_default_size(1000, 700)
            self.win = win

            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
            outer.set_margin_top(48)
            outer.set_margin_bottom(28)
            outer.set_margin_start(A.GRID_MARGIN)
            outer.set_margin_end(A.GRID_MARGIN)
            self.outer = outer
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            head.set_halign(Gtk.Align.CENTER)
            seal = Gtk.Label(label="玉兔")
            seal.add_css_class("grid-seal")
            title = Gtk.Label(label="Apps")
            title.add_css_class("grid-title")
            head.append(seal)
            head.append(title)
            outer.append(head)

            self.entry = Gtk.SearchEntry()
            self.entry.add_css_class("grid-search")
            self.entry.set_placeholder_text("Search apps and settings" if dock.pages else "Search apps")
            self.entry.set_halign(Gtk.Align.CENTER)
            self.entry.set_size_request(480, -1)
            self.entry.connect("search-changed", self.on_search)
            self.entry.connect("activate", self.on_enter)
            self.entry.connect("stop-search", lambda *_: self.toggle(False))
            outer.append(self.entry)

            # Rows of tiles, each row centred; the whole block is as wide as its widest row and centred too.
            self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=A.GRID_GAP)
            self.rows.add_css_class("grid-rows")
            self.rows.set_halign(Gtk.Align.CENTER)
            self.rows.set_valign(Gtk.Align.START)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_vexpand(True)
            scroll.set_child(self.rows)
            self.scroll = scroll
            outer.append(scroll)

            self.empty = Gtk.Label(label="")
            self.empty.add_css_class("grid-empty")
            self.empty.set_wrap(True)                  # a long word that matches nothing stays on the screen
            self.empty.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            self.empty.set_justify(Gtk.Justification.CENTER)
            self.empty.set_visible(False)
            outer.append(self.empty)
            hint = Gtk.Label(label=GRID_HINT)
            hint.add_css_class("grid-hint")
            hint.set_wrap(True)
            outer.append(hint)

            # A clear way out: the grid covers the bar and the dock, so it has its own close button (top right,
            # in the Tab order after the tiles; Esc and a click on the empty background close it too).
            close = Gtk.Button()
            close.add_css_class("grid-close")
            close.set_child(Gtk.Image.new_from_icon_name("window-close-symbolic"))
            close.set_tooltip_text("Close (Esc)")
            name_widget(close, "Close the app grid")
            close.set_halign(Gtk.Align.END)
            close.set_valign(Gtk.Align.START)
            close.set_margin_top(20)
            close.set_margin_end(20)
            close.connect("clicked", lambda *_: self.toggle(False))
            self.close_button = close
            over = Gtk.Overlay()
            over.set_child(outer)
            over.add_overlay(close)
            win.set_child(over)

            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self.on_key)
            win.add_controller(keys)
            bg = Gtk.GestureClick()
            bg.set_button(1)
            bg.connect("released", self.on_background_click)
            win.add_controller(bg)
            win.connect("close-request", lambda *_: (self.toggle(False), True)[1])
            self.rebuild()

        def rebuild(self):
            """New tiles for every app (after the menu entries or the look changed)."""
            for t in self.tiles.values():
                if t.get_parent() is not None:
                    t.get_parent().remove(t)
            self.tiles = {}
            for app in self.dock.grid_list + self.dock.pages:
                self.tiles[app.id] = self.tile(app)
            self.shown = []
            self.on_search(self.entry)

        def tile(self, app):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(self.dock.icon_widget(app.icon, app.name, GRID_ICON,
                                                  app.more_icons if isinstance(app, A.PanelPage) else ()))
            name = Gtk.Label(label=app.name)
            name.add_css_class("grid-name")
            name.set_ellipsize(Pango.EllipsizeMode.END)
            name.set_max_width_chars(14)
            name.set_justify(Gtk.Justification.CENTER)
            box.append(name)
            b = Gtk.Button()
            b.add_css_class("grid-app")
            b.set_child(box)
            b.set_size_request(A.GRID_TILE, -1)
            b.set_tooltip_text(A.tile_tip(app))
            b.app = app
            b.connect("clicked", lambda *_: self.open(app))
            if isinstance(app, A.PanelPage):
                return b                               # nothing to keep in the dock: no right-click menu
            g = Gtk.GestureClick()
            g.set_button(3)
            g.connect("pressed", lambda _g, _n, _x, _y, a=app, w=b: self.pin_menu(a, w))
            b.add_controller(g)
            return b

        def lay_out(self, apps):
            """Put the tiles of `apps` (in this order) into centred rows."""
            ids = [a.id for a in apps if a.id in self.tiles]
            if ids == self.shown and self.rows.get_first_child() is not None:
                return
            for t in self.tiles.values():
                if t.get_parent() is not None:
                    t.get_parent().remove(t)
            child = self.rows.get_first_child()
            while child is not None:
                nxt = child.get_next_sibling()
                self.rows.remove(child)
                child = nxt
            for row_ids in A.grid_rows(ids, self.columns):
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=A.GRID_GAP)
                row.set_halign(Gtk.Align.CENTER)
                for i in row_ids:
                    row.append(self.tiles[i])
                self.rows.append(row)
            self.shown = ids

        def matches(self):
            """What the search finds: apps, and the quick settings panel's pages after apps that match as well."""
            return A.search(self.dock.grid_list + self.dock.pages, self.query)

        def on_search(self, entry):
            self.query = entry.get_text().strip()
            found = self.matches() if self.query else list(self.dock.grid_list)
            self.lay_out(found)
            none = bool(self.query) and not found
            self.empty.set_label(A.empty_text(self.query, self.dock.pages) if none else "")
            self.empty.set_visible(none)
            self.scroll.get_vadjustment().set_value(0)

        def first(self):
            if self.query:
                found = self.matches()
                return found[0] if found else None
            return None

        def on_enter(self, _entry):
            app = self.first()
            if app is not None:
                self.open(app)

        def open(self, app):
            self.toggle(False)
            if isinstance(app, A.PanelPage):
                self.dock.open_page(app)
            else:
                self.dock.launch(app.id)

        def on_key(self, _ctl, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                self.toggle(False)
                return True
            in_search = self.entry.has_focus() or self.entry.get_focus_child() is not None
            if keyval == Gdk.KEY_Down and in_search:
                self.rows.child_focus(Gtk.DirectionType.TAB_FORWARD)      # from the search field into the grid
                return True
            return False

        def on_background_click(self, gesture, _n, x, y):
            """A click that lands on no tile, button or the search field closes the grid."""
            w = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
            while w is not None and w is not self.win:
                if isinstance(w, (Gtk.Button, Gtk.SearchEntry, Gtk.Scrollbar, Gtk.Popover)):
                    return
                w = w.get_parent()
            self.toggle(False)

        def pin_menu(self, app, anchor):
            pop = Gtk.Popover()
            pop.add_css_class("dock-menu")
            pop.set_has_arrow(False)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            pinned = app.id in self.dock.cfg["pinned"]
            entries = [("Open", lambda: self.open(app)),
                       ("Remove from dock" if pinned else "Keep in dock",
                        lambda: self.dock.set_pinned(app.id, not pinned))]
            if A.can_add_to_menu(app.id):
                entries.append((A.TEXT_ADD_TO_MENU, lambda: self.dock.add_to_menu(app.id, app.name)))
            for text, fn in entries:
                b = Gtk.Button(label=text)
                b.get_child().set_xalign(0.0)
                b.connect("clicked", lambda *_, f=fn: (pop.popdown(), f()))
                box.append(b)
            pop.set_child(box)
            pop.set_parent(anchor)
            pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), GLib.SOURCE_REMOVE)[1]))
            pop.popup()

        def toggle(self, want=None):
            show = (not self.win.get_visible()) if want is None else want
            if show:
                cols = A.grid_columns(screen_width(self.win))
                if cols != self.columns:
                    self.columns = cols
                    self.shown = []                # lay the rows out again for this screen
                self.entry.set_text("")
                self.on_search(self.entry)
                self.win.present()
                self.entry.grab_focus()
            else:
                self.win.set_visible(False)

    def draw_grid_icon(area, cr, w, h):
        """Nine small moons in a 3 x 3 square, the middle one full: the grid button's own picture."""
        c = area.get_color() if hasattr(area, "get_color") else area.get_style_context().get_color()
        size = min(w, h) * 0.62
        x0, y0 = (w - size) / 2.0, (h - size) / 2.0
        step = size / 3.0
        r = step * 0.30
        import math
        for row in range(3):
            for col in range(3):
                cx, cy = x0 + step * (col + 0.5), y0 + step * (row + 0.5)
                cr.set_source_rgba(c.red, c.green, c.blue, c.alpha if (row, col) == (1, 1) else c.alpha * 0.75)
                cr.arc(cx, cy, r, 0, 2 * math.pi)
                cr.fill()

    loop = GLib.MainLoop()
    dock = Dock()
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    dock.stop()
    try:
        os.unlink(P.sock_path())
    except OSError:
        pass
    return 0
