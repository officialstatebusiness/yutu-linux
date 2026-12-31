"""Keeps the screen on while somebody plays through the menu with a pad only.

The compositor counts keys and the mouse as use, not a pad, so without this the screen would dim and lock under the
person's hands, and a pad cannot unlock it. The first pad press asks the session's idle service for one inhibitor
(org.freedesktop.ScreenSaver, which hypridle answers and counts). It is let go HOLD_S after the last press, and at
once when the menu hides or ends: a menu that is left alone dims and locks as ever, and nothing is held while hidden.

Without that service nothing happens and nothing is reported: then the screen dims as it did.
"""

from . import model as M

HOLD_S = 180                                 # after the last press; the screen's own timers start afresh then
SERVICE = "org.freedesktop.ScreenSaver"
PATH = "/org/freedesktop/ScreenSaver"
REASON = "The game menu is in use"
CALL_MS = 2000
TIMER = "awake"


class Awake(object):
    """`timers`: app.Timers, so its one timeout is counted and ends with the others."""

    def __init__(self, tk, timers):
        self.tk, self.timers = tk, timers
        self.bus = None
        self.held = False                    # asked for, with or without the answer
        self.cookie = None
        self.turn = 0                        # an answer for a hold that is over is given back at once

    def pressed(self):
        """The pad was used in the menu."""
        self.timers.set(TIMER, HOLD_S * 1000, self.release)
        if self.held:
            return
        self.held = True
        self.turn += 1
        turn = self.turn
        self._call("Inhibit", self.tk.GLib.Variant("(ss)", (M.TEXT_GAME_MENU, REASON)),
                   lambda answer: self._got(turn, answer))

    def release(self):
        self.timers.cancel(TIMER)
        cookie, self.cookie, self.held = self.cookie, None, False
        if cookie is not None:
            self._give_back(cookie)

    def _got(self, turn, answer):
        cookie = answer.unpack()[0]
        if self.held and turn == self.turn:
            self.cookie = cookie
        else:
            self._give_back(cookie)

    def _give_back(self, cookie):
        self._call("UnInhibit", self.tk.GLib.Variant("(u)", (cookie,)), None)

    def _call(self, method, args, done):
        Gio, GLib = self.tk.Gio, self.tk.GLib

        def answered(bus, result):
            try:
                answer = bus.call_finish(result)
            except GLib.Error:
                return                       # no such service, or it refused
            if done is not None:
                done(answer)
        try:
            if self.bus is None:
                self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self.bus.call(SERVICE, PATH, SERVICE, method, args, None, Gio.DBusCallFlags.NO_AUTO_START, CALL_MS, None,
                          answered)
        except GLib.Error:
            self.bus = None

    def flush(self):
        """At the end of the process: the last request must leave before the connection closes."""
        if self.bus is not None:
            try:
                self.bus.flush_sync(None)
            except self.tk.GLib.Error:
                pass
