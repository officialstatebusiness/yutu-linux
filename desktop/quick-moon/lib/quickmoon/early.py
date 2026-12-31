"""The first seconds of `yutu-quick daemon`, before GTK has loaded.

Build #13's VM: 52 s from start to ready. READY went out only once GTK and libadwaita had loaded and
Adw.Application had started, and loading them from the live USB while the rest of the session starts (the
portals and the dock load the same libraries at the same moment) took most of that time. So the daemon now:

1. binds its socket and tells systemd READY before it imports anything from GTK (app.main), so
   `systemctl --user start` and every bar click return at once;
2. while GTK loads, this small thread answers the socket:
   - volume, brightness, microphone and Caps Lock keys are done here at once (no pill yet), so keys never wait;
   - a `panel` command is kept (only the last one counts), and the first one shows a short notification
     ("Quick settings is starting") so a click never looks dead;
3. once the app is up it calls stop(): the thread ends (it never runs again) and the kept panel command and
   any `quit` are handed to the app.

Cost: one thread that sleeps in select() for the few seconds GTK takes to load, then exits. Nothing while idle.
"""

import os
import select
import threading

from . import proto as P

STARTING_TITLE = "Quick settings is starting"
STARTING_BODY = "It opens in a moment."


class EarlyInbox:
    def __init__(self, sock, osd=None, notify=None):
        """sock: the bound, non-blocking server socket. osd(kind, how): do a key's action without the pill.
        notify(): tell the person the panel is on its way (called at most once)."""
        self.sock = sock
        self.osd = osd
        self.notify = notify
        self.panel = None           # the last panel command, or None
        self.quit = False
        self.notified = False
        self._wake_r, self._wake_w = os.pipe()
        self._thread = threading.Thread(target=self._loop, name="yutu-quick-early", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _loop(self):
        while True:
            try:
                ready, _, _ = select.select([self.sock, self._wake_r], [], [])
            except InterruptedError:
                continue
            except (OSError, ValueError):
                return
            if self._wake_r in ready:
                return
            self.drain()

    def drain(self):
        """Read every waiting command (also used by tests without the thread)."""
        while True:
            try:
                data = self.sock.recv(P.MAX_BYTES + 1)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            cmd = P.decode(data)
            if cmd:
                self.take(cmd)

    def take(self, cmd):
        if cmd[0] == "osd":
            if self.osd is not None:
                try:
                    self.osd(cmd[1], cmd[2] if len(cmd) > 2 else None)
                except Exception:       # noqa: BLE001 - a key must never stop the start
                    pass
        elif cmd[0] == "panel":
            self.panel = None if cmd[1] == "close" else cmd
            if self.panel is not None and not self.notified:
                self.notified = True
                if self.notify is not None:
                    try:
                        self.notify()
                    except Exception:   # noqa: BLE001
                        pass
        elif cmd[0] == "quit":
            self.quit = True
        # "reload": the app reads the look when it starts anyway

    def stop(self):
        """End the thread and return the commands the app still has to do, in order."""
        if self._wake_w is not None:
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass
            if self._thread.is_alive():
                self._thread.join(5)
            if not self._thread.is_alive():
                # Close the pipe only once the thread is gone: a thread still busy with a slow key would
                # otherwise select() on a closed (or reused) descriptor. If it is still busy, it sees the byte
                # already written and ends on its next select(); the two small descriptors stay open.
                for fd in (self._wake_r, self._wake_w):
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            self._wake_w = None
        if not self._thread.is_alive():
            self.drain()                # anything that came in between the last select and now
        out = []
        if self.panel is not None:
            out.append(self.panel)
        if self.quit:
            out.append(("quit",))
        return out


def notify_starting(run):
    """The one notification while GTK loads (mako; nothing if notify-send is missing)."""
    run(["notify-send", "-a", "Yutu", "-i", "dialog-information", "-t", "4000", STARTING_TITLE, STARTING_BODY],
        timeout=3)
