"""Yutu login screen: the GTK 4 window.

Runs as user "greeter" inside cage (a one-window Wayland compositor) started by yutu-greeter-session.
Layout (docs/DESIGN.md): seal at the top left, clock and date, avatar circle, name, password field,
session and power buttons at the bottom. Colours come from a CSS colour file (Full Moon by default).

Cost: nothing runs in a loop. The clock wakes once a minute (and after resume from sleep, from a
logind signal); greetd talk happens on one worker thread that sleeps until there is a request.
Everything exits when the person logs in (about 60-80 MB for python + GTK while the screen is up).
"""

from __future__ import annotations

import concurrent.futures
import math
import os
import sys
import time

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import core  # noqa: E402

SHARE = os.environ.get("YUTU_GREETER_SHARE", "/usr/local/share/yutu-greeter")
LOGIN1 = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")


# ---------------------------------------------------------------- icons (drawn here, recoloured by CSS)

def _icon_power(cr, s):
    cr.arc(12 * s, 13 * s, 7 * s, math.radians(-50), math.radians(230))
    cr.stroke()
    cr.move_to(12 * s, 4 * s)
    cr.line_to(12 * s, 12 * s)
    cr.stroke()


def _icon_session(cr, s):
    # a screen on a small stand
    x, y, w, h, r = 4 * s, 5 * s, 16 * s, 11 * s, 2.5 * s
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()
    cr.stroke()
    cr.move_to(9 * s, 20 * s)
    cr.line_to(15 * s, 20 * s)
    cr.stroke()


def _icon_next(cr, s):
    cr.move_to(6 * s, 12 * s)
    cr.line_to(18 * s, 12 * s)
    cr.stroke()
    cr.move_to(13 * s, 7 * s)
    cr.line_to(18 * s, 12 * s)
    cr.line_to(13 * s, 17 * s)
    cr.stroke()


def _icon_chevron(cr, s):
    cr.move_to(8 * s, 10 * s)
    cr.line_to(12 * s, 14 * s)
    cr.line_to(16 * s, 10 * s)
    cr.stroke()


ICONS = {"power": _icon_power, "session": _icon_session, "next": _icon_next, "chevron": _icon_chevron}


def icon(name, size=20):
    """Line icon on the 24 px grid: 1.75 px stroke, round caps, drawn in the widget's text colour."""
    area = Gtk.DrawingArea()
    area.set_content_width(size)
    area.set_content_height(size)
    area.add_css_class("icon")

    def draw(widget, cr, width, height, _name=name):
        try:
            c = widget.get_color()                       # GTK 4.10+
        except AttributeError:
            c = widget.get_style_context().get_color()
        cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)
        s = min(width, height) / 24.0
        cr.set_line_width(1.75 * s)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        ICONS[_name](cr, s)

    area.set_draw_func(draw)
    return area


def labelled(widget, text):
    widget.set_tooltip_text(text)
    try:
        widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
    except (AttributeError, TypeError):
        pass
    return widget


# ---------------------------------------------------------------- the window

class Greeter:
    def __init__(self, app, client, demo=False):
        self.app, self.demo = app, demo
        self.cfg = core.load_config()
        self.state = core.load_state()
        self.users = core.list_users()
        self.sessions = core.list_sessions()
        self.user = core.pick(self.users, self.state.get("user"), "name")
        self.session, ended = core.choose_session(self.sessions, self.state, self.cfg["session"]["default"])
        if self.session is None:   # no session files at all: still let the person in
            self.session = core.Session("hyprland", "Full Moon", "", ["start-hyprland"], ["Hyprland"])
        self.twelve = core.uses_12h(self.cfg["clock"]["format"])
        self.login = core.Login(client)
        self.worker = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        self.answered = False
        self.asked = False
        self.busy = False
        self.change_btn = None       # "Change name", only while a typed user name is shown
        self._fatal = False
        self.system_bus = None
        self.clock_source = 0

        self.win = Gtk.ApplicationWindow(application=app, title="Log in")
        self.win.add_css_class("yutu-greeter")
        self.win.set_default_size(1280, 800)
        self.win.set_decorated(False)        # no title bar, also in --demo
        self._load_css()
        self.win.set_child(self._build())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.win.add_controller(keys)
        if not demo:
            self.win.fullscreen()
        self.win.present()

        self._tick()
        self._watch_resume()
        self._check_power()
        if self.user is not None:
            self._show_user()
            self._begin()
        else:
            self._ask_username()
        if ended is not None:
            self._forget_session(ended)
        if demo:   # screenshots of other states: YUTU_GREETER_DEMO_SHOW=error|session|power
            show = os.environ.get("YUTU_GREETER_DEMO_SHOW", "")
            if show == "error":
                GLib.timeout_add(600, lambda: self._say("Wrong password. Try again.", error=True) and False)
            elif show in ("session", "power"):
                btn = self.session_btn if show == "session" else self.power_btn
                GLib.timeout_add(600, lambda: btn.popup() and False)

    # ------------------------------------------------------------ setup

    def _load_css(self):
        parts = []
        for path in (os.path.join(SHARE, "full-moon-colors.css"), self.cfg["look"]["colors"],
                     os.path.join(SHARE, "greeter.css")):
            try:
                with open(path, encoding="utf-8") as fh:
                    parts.append(fh.read())
            except OSError:
                pass
        # One provider, colours first: a later @define-color replaces an earlier one, so the owner's
        # colour file (if any) wins over the shipped Full Moon colours.
        provider = Gtk.CssProvider()
        text = "\n".join(parts)
        try:
            provider.load_from_string(text)                 # GTK 4.12+
        except AttributeError:
            provider.load_from_data(text, -1)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        settings = Gtk.Settings.get_default()
        dark = core.is_dark_colors(text)
        scheme = getattr(Gtk, "InterfaceColorScheme", None)          # GTK 4.20+
        if scheme is not None and settings.find_property("gtk-interface-color-scheme"):
            settings.set_property("gtk-interface-color-scheme", scheme.DARK if dark else scheme.LIGHT)
        else:
            settings.set_property("gtk-application-prefer-dark-theme", dark)
        settings.set_property("gtk-font-name", "Inter 10.5")      # 14 px, the UI size (DESIGN.md 2.1)

    def _build(self):
        overlay = Gtk.Overlay()
        wall = self.cfg["look"]["wallpaper"]
        if wall and os.path.isfile(wall):
            pic = Gtk.Picture.new_for_filename(wall)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            overlay.set_child(pic)
            scrim = Gtk.Box()
            scrim.add_css_class("scrim")
            overlay.add_overlay(scrim)
            self.win.add_css_class("has-wallpaper")
        else:
            overlay.set_child(Gtk.Box())

        page = Gtk.CenterBox(orientation=Gtk.Orientation.VERTICAL)
        page.add_css_class("page")
        overlay.add_overlay(page)

        # top: the seal (the one Chinese accent on this screen)
        top = Gtk.Box()
        seal = Gtk.Label(label="玉兔")
        seal.add_css_class("seal")
        labelled(seal, "Yutu")
        top.append(seal)
        page.set_start_widget(top)

        # centre column
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        main.add_css_class("main")
        self.clock = Gtk.Label()
        self.clock.add_css_class("clock")
        self.date = Gtk.Label()
        self.date.add_css_class("date")
        main.append(self.clock)
        main.append(self.date)

        self.avatar = Gtk.Box(halign=Gtk.Align.CENTER)
        self.avatar.add_css_class("avatar")
        self.avatar.set_overflow(Gtk.Overflow.HIDDEN)
        main.append(self.avatar)

        self.name_slot = Gtk.Box(halign=Gtk.Align.CENTER)
        self.name_slot.add_css_class("name-slot")
        main.append(self.name_slot)

        self.prompt = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120,
                                halign=Gtk.Align.CENTER)
        self.prompt.add_css_class("prompt")
        # password
        row = Gtk.Box(spacing=8)
        self.secret = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.secret.add_css_class("field")
        self.secret.connect("activate", self._on_submit)
        row.append(self.secret)
        self.go = labelled(Gtk.Button(child=icon("next")), "Log in")
        self.go.add_css_class("go")
        self.go.connect("clicked", self._on_submit)
        row.append(self.go)
        self.prompt.add_named(row, "secret")
        # visible answer (user name, one-time code ...)
        row = Gtk.Box(spacing=8)
        self.visible = Gtk.Entry(hexpand=True)
        self.visible.add_css_class("field")
        self.visible.connect("activate", self._on_submit)
        row.append(self.visible)
        go2 = labelled(Gtk.Button(child=icon("next")), "Continue")
        go2.add_css_class("go")
        go2.connect("clicked", self._on_submit)
        row.append(go2)
        self.prompt.add_named(row, "visible")
        # no password needed (live ISO): one button
        self.login_btn = Gtk.Button(label="Log in")
        self.login_btn.add_css_class("login")
        self.login_btn.connect("clicked", lambda *_: self._start())
        self.prompt.add_named(self.login_btn, "ready")
        self.prompt.add_named(Gtk.Box(), "none")
        main.append(self.prompt)

        self.message = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=44)
        self.message.add_css_class("message")
        self.reveal = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE, transition_duration=120)
        self.reveal.set_child(self.message)
        main.append(self.reveal)
        page.set_center_widget(main)

        # bottom: session (left), power (right)
        bottom = Gtk.CenterBox()
        bottom.add_css_class("bottom")
        self.session_btn = Gtk.MenuButton()
        self.session_btn.add_css_class("chrome")
        box = Gtk.Box(spacing=8)
        box.append(icon("session"))
        self.session_label = Gtk.Label(label=self.session.name)
        box.append(self.session_label)
        self.session_btn.set_child(box)
        labelled(self.session_btn, "Session")
        self.session_btn.set_popover(self._session_menu())
        bottom.set_start_widget(self.session_btn if len(self.sessions) > 1 else Gtk.Box())

        self.power_btn = labelled(Gtk.MenuButton(child=icon("power")), "Power")
        self.power_btn.add_css_class("chrome")
        self.power_menu_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        pop = Gtk.Popover(child=self.power_menu_box, position=Gtk.PositionType.TOP)
        self.power_btn.set_popover(pop)
        self.power_items = {}
        for method, text in (("Suspend", "Sleep"), ("Reboot", "Restart"), ("PowerOff", "Shut down")):
            b = Gtk.Button(label=text)
            b.add_css_class("item")
            b.get_child().set_xalign(0)
            b.connect("clicked", self._on_power, method)
            self.power_menu_box.append(b)
            self.power_items[method] = b
        bottom.set_end_widget(self.power_btn)
        page.set_end_widget(bottom)
        return overlay

    def _session_menu(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.session_rows = {}
        for s in self.sessions:
            b = Gtk.Button()
            b.add_css_class("item")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            t = Gtk.Label(label=s.name, xalign=0)
            t.add_css_class("title")
            col.append(t)
            if s.comment:
                c = Gtk.Label(label=s.comment, xalign=0, wrap=True, max_width_chars=36)
                c.add_css_class("sub")
                col.append(c)
            b.set_child(col)
            b.connect("clicked", self._on_session, s)
            box.append(b)
            self.session_rows[s.id] = b
        self._mark_session()
        return Gtk.Popover(child=box, position=Gtk.PositionType.TOP)

    def _mark_session(self):
        for sid, b in getattr(self, "session_rows", {}).items():
            if sid == self.session.id:
                b.add_css_class("current")
            else:
                b.remove_css_class("current")

    def _forget_session(self, ended):
        """The session picked last time closed at once: say so, and do not remember it for next time."""
        core.log_detail("session %s ended right after its start" % ended.id)
        if not self.demo:
            core.save_state({"user": self.state.get("user", ""), "session": ""})
        self._say(core.ended_text(ended, self.session), error=True)

    # ------------------------------------------------------------ people

    def _show_user(self):
        child = self.avatar.get_first_child()
        if child is not None:
            self.avatar.remove(child)
        path = core.avatar_path(self.user)
        if path:
            pic = Gtk.Picture.new_for_filename(path)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            pic.set_hexpand(True)
            self.avatar.append(pic)
        else:
            lab = Gtk.Label(label=self.user.initial, hexpand=True)
            lab.add_css_class("initial")
            self.avatar.append(lab)

        self._clear_name()
        if self._name_was_typed():
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            lab = Gtk.Label(label=self.user.label)
            lab.add_css_class("name")
            col.append(lab)
            self.change_btn = Gtk.Button(label="Change name", halign=Gtk.Align.CENTER)
            self.change_btn.add_css_class("flat")
            self.change_btn.connect("clicked", self._change_name)
            self.change_btn.set_sensitive(not self.busy)
            col.append(self.change_btn)
            self.name_slot.append(col)
        elif len(self.users) > 1:
            btn = Gtk.MenuButton()
            btn.add_css_class("name")
            box = Gtk.Box(spacing=4)
            box.append(Gtk.Label(label=self.user.label))
            box.append(icon("chevron", 16))
            btn.set_child(box)
            labelled(btn, "Choose who logs in")
            menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for u in self.users:
                b = Gtk.Button(label=u.label)
                b.add_css_class("item")
                if u is self.user:
                    b.add_css_class("current")
                b.get_child().set_xalign(0)
                b.connect("clicked", self._on_user, u, btn)
                menu.append(b)
            btn.set_popover(Gtk.Popover(child=menu, position=Gtk.PositionType.BOTTOM))
            self.name_slot.append(btn)
        else:
            lab = Gtk.Label(label=self.user.label)
            lab.add_css_class("name")
            self.name_slot.append(lab)

    def _clear_name(self):
        self.change_btn = None
        child = self.name_slot.get_first_child()
        if child is not None:
            self.name_slot.remove(child)

    def _name_was_typed(self):
        return self.user is not None and self.user.uid == -1

    def _change_name(self, *_):
        """Back from the password to the user name (the button, or Escape)."""
        if self.busy or self._fatal or not self._name_was_typed():
            return
        self._say("")
        self.login.cancel()
        self._ask_username()

    def _ask_username(self):
        """No listed accounts (or none yet): type a user name first."""
        self.user = None
        self._clear_name()
        self.avatar.set_visible(False)
        self.visible.set_text("")
        self.visible.set_placeholder_text("User name")
        self.prompt.set_visible_child_name("visible")
        self.visible.grab_focus()

    def _on_user(self, _btn, user, menubutton):
        menubutton.popdown()
        if user is self.user:
            return
        self.user = user
        self._show_user()
        self._say("")
        self._begin()

    def _on_session(self, _btn, session):
        self.session = session
        self.session_label.set_label(session.name)
        self._mark_session()
        self.session_btn.popdown()

    # ------------------------------------------------------------ greetd flow (worker thread)

    def _run(self, fn, *args):
        self._set_busy(True)
        fut = self.worker.submit(fn, *args)

        def done(f):
            GLib.idle_add(self._after, f)
        fut.add_done_callback(done)

    def _after(self, fut):
        self._set_busy(False)
        try:
            step = fut.result()
        except Exception as e:     # noqa: BLE001 - any broken reply: say so, never leave a dead screen
            core.log_detail("login service: %s: %s" % (type(e).__name__, e))
            step = {"show": "failed", "auth": False, "text": core.SERVICE_GONE}
            self._fatal = True
        self._handle(step)
        return False

    def _begin(self):
        self.answered = False
        self.asked = False           # becomes True when the service has asked its question
        self._run(self.login.begin, self.user.name)

    def _begin_again(self, user):
        """A login that failed before any question is tried again after a pause, never in a tight circle."""
        if self.user is user and not self.busy and not self.login.active:
            self._begin()
        return False

    def _handle(self, step):
        kind = step["show"]
        if kind == "note":
            if step["text"]:
                self._say(step["text"], error=step["error"])
            self._handle(step["then"])
        elif kind in ("secret", "visible"):
            self.asked = True
            entry = self.secret if kind == "secret" else self.visible
            entry.set_text("")
            prompt = step["prompt"]
            if kind == "secret" and core.is_password_prompt(prompt):
                hint = "Password"
            else:
                hint = prompt.strip().rstrip(":").strip() or "Password"
            if kind == "secret":
                entry.set_property("placeholder-text", hint)
            else:
                entry.set_placeholder_text(hint)
            self.prompt.set_visible_child_name(kind)
            entry.grab_focus()
        elif kind == "ready":
            self.asked = True
            if self.answered:          # they just typed their password: go straight in
                self._start()
            else:                      # no password on this account: wait for a click / Enter
                self.prompt.set_visible_child_name("ready")
                self.login_btn.grab_focus()
        elif kind == "failed":
            text = step["text"]
            if step["auth"] and self._name_was_typed():
                text = core.friendly_error(True, typed_name=True)
            elif text == core.START_FAILED and len(self.sessions) < 2:
                text = core.START_FAILED_ONLY
            self._say(text, error=True)
            if self._fatal:
                self.prompt.set_visible_child_name("none")
                GLib.timeout_add_seconds(3, self._quit_failed)
            elif self.user is not None and not self.asked:
                GLib.timeout_add_seconds(3, self._begin_again, self.user)
            elif self.user is not None:
                self._begin()          # fresh session so the field is ready again
            else:
                self._ask_username()
        elif kind == "started":
            core.save_state({"user": self.user.name if self.user else "", "session": self.session.id,
                             "started": core.start_mark()})
            ok = os.environ.get("YUTU_GREETER_OK")
            if ok:
                try:
                    with open(ok, "w", encoding="utf-8") as fh:
                        fh.write("started\n")
                except OSError:
                    pass
            self.app.quit()

    def _on_submit(self, *_):
        if self.busy:
            return
        name = self.prompt.get_visible_child_name()
        if name == "visible" and self.user is None:
            typed = self.visible.get_text().strip()
            if not typed:
                return
            self.user = core.User(typed, "", "", -1)
            self.avatar.set_visible(True)
            self._show_user()
            self._begin()
            return
        entry = self.secret if name == "secret" else self.visible
        text = entry.get_text()
        self._say("")
        self.answered = True
        self._run(self.login.answer, text)

    def _start(self):
        if self.busy:
            return
        self._run(self.login.start, self.session.cmd, self.session.env())

    def _quit_failed(self):
        # greetd is gone: leave with an error so yutu-greeter-session shows the text login instead.
        self.app.exit_code = 1
        self.app.quit()
        return False

    def _set_busy(self, busy):
        self.busy = busy
        for w in (self.secret, self.visible, self.go, self.login_btn, self.change_btn):
            if w is not None:
                w.set_sensitive(not busy)
        if busy:
            self.prompt.add_css_class("busy")
        else:
            self.prompt.remove_css_class("busy")

    def _say(self, text, error=False):
        self.message.set_label(text)
        if error:
            self.message.add_css_class("error")
        else:
            self.message.remove_css_class("error")
        self.reveal.set_reveal_child(bool(text))

    def _on_key(self, _ctrl, keyval, _code, _state):
        if keyval == Gdk.KEY_Escape:
            self.secret.set_text("")
            self.visible.set_text("")
            self._say("")
            self._change_name()         # a typed name: Escape goes back to the name field
            return True
        return False

    # ------------------------------------------------------------ clock (one wake a minute)

    def _tick(self):
        tm = time.localtime()
        self.clock.set_label(core.clock_text(tm, self.twelve))
        self.date.set_label(core.date_text(tm))
        if self.clock_source:
            GLib.source_remove(self.clock_source)
        self.clock_source = GLib.timeout_add(core.ms_to_next_minute(), self._on_clock)

    def _on_clock(self):
        self.clock_source = 0
        self._tick()
        return False

    def _watch_resume(self):
        """The minute timer runs on the monotonic clock, which stops during sleep: refresh on wake."""
        try:
            self.system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.system_bus = None
            return

        def on_sleep(_conn, _sender, _path, _iface, _signal, params):
            if not params.unpack()[0]:          # False = just woke up
                self._tick()
        self.system_bus.signal_subscribe(LOGIN1[0], LOGIN1[2], "PrepareForSleep", LOGIN1[1], None,
                                         Gio.DBusSignalFlags.NONE, on_sleep)

    # ------------------------------------------------------------ power

    def _check_power(self):
        """Hide actions logind says are not possible here (e.g. Sleep in some VMs)."""
        if self.system_bus is None:
            return
        for method, can in (("Suspend", "CanSuspend"), ("Reboot", "CanReboot"), ("PowerOff", "CanPowerOff")):
            def done(bus, res, _m=method):
                try:
                    answer = bus.call_finish(res).unpack()[0]
                except GLib.Error:
                    answer = "na"
                self.power_items[_m].set_visible(answer in ("yes", "challenge"))
            self.system_bus.call(LOGIN1[0], LOGIN1[1], LOGIN1[2], can, None, GLib.VariantType("(s)"),
                                 Gio.DBusCallFlags.NONE, 2000, None, done)

    def _on_power(self, _btn, method):
        self.power_btn.popdown()
        if self.demo or self.system_bus is None:
            print("yutu-greeter: would call logind %s" % method, file=sys.stderr)
            return
        self.system_bus.call(LOGIN1[0], LOGIN1[1], LOGIN1[2], method, GLib.Variant("(b)", (False,)), None,
                             Gio.DBusCallFlags.NONE, 5000, None, None)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    demo = "--demo" in argv
    if demo:
        client = core.DemoGreetd()
    else:
        try:
            client = core.Greetd()
        except (core.GreetdError, OSError) as e:
            print("yutu-greeter: %s" % e, file=sys.stderr)
            return 1
    app = Gtk.Application(application_id="org.yutu.Greeter", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.exit_code = 0
    holder = {}
    app.connect("activate", lambda a: holder.setdefault("g", Greeter(a, client, demo)))
    status = app.run([sys.argv[0]])
    client.close()
    holder.get("g") and holder["g"].worker.shutdown(wait=False)
    return app.exit_code or status
