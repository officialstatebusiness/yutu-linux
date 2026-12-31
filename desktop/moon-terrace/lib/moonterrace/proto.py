"""The `yutu-terrace` command and the control socket between it, Moon Mirror's home.py and the running menu.

  $XDG_RUNTIME_DIR/yutu-terrace.sock     (owner-only folder, mode 0600)

One request line in, one reply line out, then close (CONTRACT.md section 5). Plain Python: nothing here loads the
toolkit, so a key press answers in a few milliseconds while the menu runs. Only `yutu-terrace daemon` imports app.py.

  parse_request, ask       one line each way
  bind_server, sd_notify   the first two things the service does, before it reads any toolkit library
  EarlyInbox               the thread that answers while the toolkit loads
  Server                   the same socket on the main loop afterwards: no timers, at most MAX_CLIENTS clients
  run_spec, link_tile      `run` and `link` for something that has no tile yet
  main                     the command line
"""

import errno
import json
import os
import select
import socket
import subprocess
import sys
import threading
import time
import typing

from . import actions as A
from . import launch as LA
from . import links as L
from . import model as M
from . import redtrial

MAX_CLIENTS = 8
MAX_REPLY_BYTES = 64 * 1024
BACKLOG = 16
ANSWER_S = 3.0               # how long a command waits for its reply
SHOW_S = 10.0                # ... for one that shows the menu: it answers when it is up, and the first time is slow
STATS_S = 1.0
RELOAD_S = 1.0
NOTICE_S = 3.0
HANDOVER_S = 8.0             # the red menu trial answers once its own server listens (redtrial.py)
START_S = 15.0               # `systemctl start` returns once the socket listens (READY comes before the toolkit)

DONE, REFUSED, WRONG = 0, 1, 2

USAGE = """yutu-terrace show               show the game menu
yutu-terrace hide               hide it
yutu-terrace toggle             show or hide it (Super + H)
yutu-terrace search             show it with search open
yutu-terrace link               show it with the Link sheet open
yutu-terrace link KIND:REF      link a tile, for example app:org.yutu.MoonMirror
yutu-terrace run TILE_ID        open what a tile links to
yutu-terrace leave              settle and hide, for the switch to the desktop
yutu-terrace stats              what the running menu holds and draws, as one line
yutu-terrace daemon             the menu itself (yutu-terrace.service runs this)
"""


# ---------------------------------------------------------------- one request line

class Request(typing.NamedTuple):
    word: str
    args: typing.Tuple[str, ...] = ()


_PLAIN = frozenset((M.REQUEST_HIDE, M.REQUEST_TOGGLE, M.REQUEST_SEARCH, M.REQUEST_LINK, M.REQUEST_LEAVE,
                    M.REQUEST_RELOAD, M.REQUEST_STATS, M.REQUEST_PING))


def parse_request(line):
    """One request line (str or bytes, with or without its line break) -> Request, or None for a line that is too
    long, an unknown word or wrong arguments. The reason of `failed` stays one argument ("" when there is none)."""
    if isinstance(line, str):
        line = line.encode("utf-8", "surrogatepass")
    if not isinstance(line, (bytes, bytearray)):
        return None
    line = bytes(line)
    if line.endswith(b"\n"):
        line = line[:-1]
    if len(line) + 1 > M.MAX_REQUEST_BYTES or b"\n" in line:
        return None
    text = line.decode("utf-8", "replace").strip()
    word, _, rest = text.partition(" ")
    rest = rest.strip()
    if word in _PLAIN:
        return Request(word) if not rest else None
    if word == M.REQUEST_SHOW:
        if not rest:
            return Request(word)
        return Request(word, (M.WAIT_WORD,)) if rest == M.WAIT_WORD else None
    if word == M.REQUEST_FAILED:
        tile_id, _, reason = rest.partition(" ")
        if M.valid_run_target(tile_id):
            return Request(word, (tile_id, LA.clean_reason(reason)))
    return None


def rss_kb():
    """This process's memory in use, in KiB (0 where the kernel does not say)."""
    try:
        with open("/proc/self/status", "rb") as f:
            for line in f.read(8192).splitlines():
                if line.startswith(b"VmRSS:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def stats_line(values):
    """The one JSON line of `stats`: every key of model.STATS_KEYS, 0 for what is not known."""
    out = {}
    for key in M.STATS_KEYS:
        out[key] = values.get(key, 0)
    return json.dumps(out, sort_keys=False)


# ---------------------------------------------------------------- the service's side

def _connect(path, timeout_s):
    """A connected client socket. Raises OSError."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout_s)
        s.connect(path)
    except BaseException:
        s.close()
        raise
    return s


def running(environ=None):
    """True when something listens on the socket (it may still be loading, or be too busy to answer)."""
    path = M.socket_path(environ)
    if not path:
        return False
    try:
        _connect(path, 1.0).close()
        return True
    except socket.timeout:
        return True                          # its queue is full: it is there
    except OSError:
        return False


def bind_server(environ=None):
    """The listening socket (non-blocking, mode 0600), or None when another copy has it. A dead socket file is
    replaced. Raises OSError when there is no runtime folder or it cannot be written."""
    path = M.socket_path(environ)
    if not path:
        raise OSError(errno.ENOENT, "XDG_RUNTIME_DIR is not set")
    if running(environ):
        return None
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind(path)
        os.chmod(path, 0o600)
        s.listen(BACKLOG)
        s.setblocking(False)
    except BaseException:
        s.close()
        raise
    return s


def remove_socket(environ=None):
    path = M.socket_path(environ)
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def sd_notify(message, environ=None):
    """Tell systemd (Type=notify). False outside systemd."""
    addr = (os.environ if environ is None else environ).get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        s.connect(addr)
        s.sendall(message.encode("utf-8"))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _finish(conn, text):
    """Send the one reply line and close. The buffer of a fresh connection always has room for it."""
    try:
        conn.sendall((text + "\n").encode("utf-8"))
    except OSError:
        pass
    conn.close()


def _read_some(conn):
    """Bytes, b"" when the other side is gone, None when there is nothing yet."""
    try:
        return conn.recv(1024)
    except (BlockingIOError, InterruptedError):
        return None
    except OSError:
        return b""


class EarlyInbox(object):
    """Answers the socket while the toolkit loads, from one thread that sleeps in select() and ends with stop().

    ping: pong. stats: the JSON line, state "starting". show, toggle, search, link: ok, and the last one is kept
    (toggle is kept as show: nothing is on screen yet, so it can only mean that). hide and leave drop the kept one
    and give ok and done. reload and failed: ok (everything is read afterwards anyway). `show wait` stays open.
    `hidden`: hide or leave was the last word on showing it, so a return after a crash is not wanted any more."""

    def __init__(self, sock):
        self._sock = sock
        self._kept = None
        self.hidden = False
        self._waiting = []
        self._open = {}                      # connection -> what it sent so far
        self._wake_r, self._wake_w = os.pipe()
        self._thread = threading.Thread(target=self._loop, name="yutu-terrace-early", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _loop(self):
        while True:
            try:
                ready = select.select([self._sock, self._wake_r] + list(self._open) + self._waiting, [], [])[0]
            except (OSError, ValueError):
                return
            if self._wake_r in ready:
                return
            for conn in list(self._open):
                if conn in ready:
                    self._read(conn)
            for conn in list(self._waiting):
                if conn in ready and _read_some(conn) == b"":       # it gave up
                    self._waiting.remove(conn)
                    conn.close()
            if self._sock in ready:
                self._accept()

    def _accept(self):
        try:
            conn, _addr = self._sock.accept()
        except OSError:
            return
        conn.setblocking(False)
        if len(self._open) + len(self._waiting) >= MAX_CLIENTS:
            if not self._open:
                _finish(conn, M.REPLY_NO)
                return
            silent = next(iter(self._open))  # the oldest that connected and never asked anything
            del self._open[silent]
            silent.close()
        self._open[conn] = b""
        self._read(conn)

    def _read(self, conn):
        data = _read_some(conn)
        if data is None:
            return
        buf = self._open[conn] + data
        if data == b"":
            del self._open[conn]
            conn.close()
        elif b"\n" in buf or len(buf) >= M.MAX_REQUEST_BYTES:
            del self._open[conn]
            self._answer(conn, parse_request(buf.split(b"\n", 1)[0]))
        else:
            self._open[conn] = buf

    def _drop(self):
        self._kept = None
        self.hidden = True
        for conn in self._waiting:
            _finish(conn, M.REPLY_NO)
        self._waiting = []

    def _answer(self, conn, req):
        if req is not None and req.word in (M.REQUEST_SHOW, M.REQUEST_TOGGLE, M.REQUEST_SEARCH, M.REQUEST_LINK):
            self.hidden = False
        if req is None:
            _finish(conn, M.REPLY_NO)
        elif req.word == M.REQUEST_PING:
            _finish(conn, M.REPLY_PONG)
        elif req.word == M.REQUEST_STATS:
            _finish(conn, stats_line({"state": "starting", "rss_kb": rss_kb()}))
        elif req.word == M.REQUEST_SHOW and req.args:
            self._kept = self._kept or Request(M.REQUEST_SHOW)
            self._waiting.append(conn)
        elif req.word in (M.REQUEST_SHOW, M.REQUEST_TOGGLE):
            self._kept = Request(M.REQUEST_SHOW)
            _finish(conn, M.REPLY_OK)
        elif req.word in (M.REQUEST_SEARCH, M.REQUEST_LINK):
            self._kept = req
            _finish(conn, M.REPLY_OK)
        elif req.word == M.REQUEST_HIDE:
            self._drop()
            _finish(conn, M.REPLY_OK)
        elif req.word == M.REQUEST_LEAVE:
            self._drop()
            _finish(conn, M.REPLY_DONE)
        else:
            _finish(conn, M.REPLY_OK)

    def stop(self):
        """End the thread. Returns (requests, waiting): what was asked meanwhile (at most one Request) and the open
        `show wait` connections, both for the Server that takes over. Safe to call twice (then empty)."""
        if self._wake_w is None:
            return (), ()
        os.write(self._wake_w, b"x")
        if self._thread.is_alive():
            self._thread.join(5)
        if not self._thread.is_alive():      # else the two small descriptors stay open: it may still select on them
            os.close(self._wake_r)
            os.close(self._wake_w)
        self._wake_w = None
        for conn in list(self._open):        # connected a moment ago, its line still on the way
            if select.select([conn], [], [], 0.1)[0]:
                self._read(conn)
            if self._open.pop(conn, None) is not None:
                conn.close()
        requests = (self._kept,) if self._kept is not None else ()
        waiting = tuple(self._waiting)
        self._kept, self._waiting = None, []
        return requests, waiting


class _Client(object):
    __slots__ = ("conn", "buf", "asked", "watch")

    def __init__(self, conn, asked):
        self.conn, self.buf, self.asked, self.watch = conn, b"", asked, 0


class Server(object):
    """The socket on the main loop. `handle(request, reply)`: reply(text) may be called at once or later, once; it
    returns False when the client is gone. `waiting`: open `show wait` connections of the EarlyInbox; each comes
    to `handle` as a `show wait` of its own. No timers: a client that connects and says nothing is dropped only
    when its place is needed."""

    def __init__(self, GLib, sock, handle, waiting=()):
        self._glib = GLib
        self._sock = sock
        self._handle = handle
        self._clients = []
        cond = GLib.IOCondition
        self._cond = cond.IN | cond.HUP | cond.ERR
        self._watch = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, sock.fileno(), cond.IN, self._on_incoming)
        for conn in waiting:
            client = self._add(conn, True)
            handle(Request(M.REQUEST_SHOW, (M.WAIT_WORD,)), self._replier(client))

    @property
    def watches(self):
        return (1 if self._watch else 0) + len(self._clients)

    def _add(self, conn, asked):
        client = _Client(conn, asked)
        self._clients.append(client)
        client.watch = self._glib.unix_fd_add_full(self._glib.PRIORITY_DEFAULT, conn.fileno(), self._cond,
                                                   lambda *_: self._on_client(client))
        return client

    def _forget(self, client):
        """Take a client off the list; False when it was gone already. The connection itself stays open."""
        if client not in self._clients:
            return False
        self._clients.remove(client)
        self._glib.source_remove(client.watch)
        return True

    def _replier(self, client):
        def reply(text):
            if not self._forget(client):
                return False
            _finish(client.conn, text)
            return True
        return reply

    def _on_incoming(self, *_):
        try:
            conn, _addr = self._sock.accept()
        except OSError:
            return True
        conn.setblocking(False)
        if len(self._clients) >= MAX_CLIENTS:
            silent = next((c for c in self._clients if not c.asked), None)
            if silent is None:
                _finish(conn, M.REPLY_NO)
                return True
            self._forget(silent)
            silent.conn.close()
        self._add(conn, False)
        return True

    def _on_client(self, client):
        data = _read_some(client.conn)
        if data is None:
            return True
        if data == b"":                      # hung up: nobody waits for the reply any more
            if self._forget(client):
                client.conn.close()
            return False
        if client.asked:
            return True                      # one request per connection; the rest is not read as another
        client.buf += data
        if b"\n" not in client.buf and len(client.buf) < M.MAX_REQUEST_BYTES:
            return True
        client.asked = True
        reply = self._replier(client)
        request = parse_request(client.buf.split(b"\n", 1)[0])
        client.buf = b""
        if request is None:
            reply(M.REPLY_NO)
        else:
            self._handle(request, reply)
        return client in self._clients

    def stop(self):
        """Take every watch off and close every connection, the listening one too. Safe to call twice."""
        for client in list(self._clients):
            self._forget(client)
            client.conn.close()
        if self._watch:
            self._glib.source_remove(self._watch)
            self._watch = 0
            self._sock.close()


# ---------------------------------------------------------------- the asking side

def ask(line, timeout_s, environ=None):
    """One request, one reply line; None = no menu, or no answer within `timeout_s` in all (0 = no limit)."""
    path = M.socket_path(environ)
    data = line.encode("utf-8") + b"\n"
    if not path or len(data) > M.MAX_REQUEST_BYTES or b"\n" in data[:-1]:
        return None
    deadline = time.monotonic() + timeout_s if timeout_s else None
    buf = b""
    s = None
    try:
        s = _connect(path, timeout_s or None)
        try:
            s.sendall(data)
        except ConnectionError:              # a menu with too many callers says "no" and closes before it is asked
            pass
        while b"\n" not in buf and len(buf) <= MAX_REPLY_BYTES:
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                s.settimeout(left)
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
    except OSError:                          # a time-out is one too
        return None
    finally:
        if s is not None:
            s.close()
    if b"\n" not in buf:
        return None
    return buf.split(b"\n", 1)[0].decode("utf-8", "replace").strip()


def notice(text):
    """One plain desktop notice, for a press that has no terminal to read. False when it cannot be sent."""
    try:
        return subprocess.run(["notify-send", "-a", M.TEXT_GAME_MENU, "--", text], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=NOTICE_S,
                              check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------------------------------------------------------------- `run KIND:REF` and `link KIND:REF`

def spec_tile(text, environ=None):
    """The stand-in tile of a run spec (never stored). Raises ValueError for anything `run` cannot take."""
    tile_id = M.spec_tile_id(text)
    word = M.run_place(text)
    if word:                                 # a folder by its word; one that is nowhere is a broken link
        return M.Tile(tile_id, M.KIND_PLACE, ref=A.place_path(word, environ) or "")
    spec = M.parse_link_spec(text)
    return M.Tile(tile_id, spec.kind, spec.source, spec.runner, spec.ref)


def spec_request(text):
    """The compositor request that opens a search result without a tile: `yutu-terrace run KIND:REF`, in the form of
    launch.exec_request. Raises ValueError unless model.valid_run_spec(text)."""
    if not M.valid_run_spec(text):
        raise ValueError("not a run spec: %r" % (text,))
    return 'dispatch hl.dsp.exec_cmd("%s %s %s")' % (M.PROGRAM, M.COMMAND_RUN, text)  # brandlint: ok (API name)


def run_spec(text, environ=None, spawn=None, send=None):
    """`yutu-terrace run KIND:REF`. Returns like launch.run_tile: 0 started, 1 not, 2 bad words. Writes no tile."""
    if not M.valid_run_spec(text):
        sys.stderr.write("%s: cannot open %r\n" % (M.PROGRAM, text))
        return WRONG
    spawn = spawn or LA.spawn_default
    send = send or (lambda tile_id, reason: LA.send_failed(tile_id, reason, environ))
    tile = spec_tile(text, environ)

    def failed(reason):
        reason = LA.clean_reason(reason)
        if not send(tile.id, reason):
            sys.stderr.write("%s: %s could not start: %s\n" % (M.PROGRAM, text, reason))
        return REFUSED

    plan = LA.plan(tile, environ=environ, game_active=LA.read_game_active(environ))
    if not plan.argv:
        return failed(plan.problem or LA.REASON_BROKEN)
    try:
        proc = spawn(plan.argv, LA._cwd_for(tile, environ))
    except OSError as e:
        return failed(LA.reason_for_error(e, text))
    status = LA.wait_exit(proc, M.RUN_WAIT_S)
    if status is None or status == 0:
        return DONE
    return failed(LA.reason_for_status(status, text))


def scan_apps(environ=None):
    """{menu id: the dock's App} with the default browser folded into Yutu's own entry, as the dock has it. {} when
    the dock's package is missing."""
    try:
        from yutudock import apps as dock_apps
    except ImportError:
        return {}
    apps = dock_apps.scan(environ)
    dock_apps.fold_browser(apps, environ)
    return apps


def starter(environ=None, now=None):
    """The tile file of a computer that has none yet: the starter Apps row. Play is left to links.first_run, which
    the menu runs with its first scan (and then shows its first card)."""
    doc = L.starter_doc((), L.starter_app_ids(scan_apps(environ)), time.time() if now is None else now)
    return doc._replace(first_run_done=False)


def link_tile(text, environ=None, now=None):
    """`yutu-terrace link KIND:REF`: 0 added or already there, 1 cannot save or the row is full, 2 a bad spec."""
    spec = M.parse_link_spec(text)
    if spec is None or (spec.kind == M.KIND_ACTION and spec.ref in M.RETIRED_ACTIONS):
        return WRONG
    when = time.time() if now is None else now
    got = []

    def change(doc):
        new, tile_id = L.add(doc, spec, when)
        got.append(tile_id)
        return new

    try:
        L.edit(change, environ, starter=lambda: starter(environ, when))
    except ValueError:
        return WRONG
    except OSError:
        return REFUSED
    return DONE if got and got[0] is not None else REFUSED


# ---------------------------------------------------------------- the command line

class CommandIO(object):
    """What main() needs from outside; tests replace it."""

    def __init__(self, environ=None):
        self._environ = environ

    def running(self):
        return running(self._environ)

    def ask(self, line, timeout_s):
        return ask(line, timeout_s, self._environ)

    def start_menu(self):
        """Start the service. It is READY as soon as its socket listens, so this returns at once. Crashes that Moon
        Mirror's switch no longer counts do not refuse the start here either."""
        try:
            from moonmirror import home          # standard library only; not needed while the menu runs
            switch = home.SystemIO(environ=self._environ)
            switch.crashes(M.SERVICE)
            switch.clear_old_failure(M.SERVICE)
        except ImportError:
            pass
        try:
            return subprocess.run(["systemctl", "--user", "start", M.SERVICE], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=START_S,
                                  check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def hand_over(self, word):
        """The red menu trial (redtrial.py): run it in this menu's place. None when it does not apply."""
        argv = redtrial.handover(word, self._environ)
        if not argv:
            return None
        try:
            return subprocess.call(argv, stdin=subprocess.DEVNULL, timeout=HANDOVER_S)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def notice(self, text):
        return notice(text)

    def daemon(self):
        from . import app
        return app.main()

    def run_tile(self, target):
        return LA.run_tile(target, self._environ)

    def run_spec(self, text):
        return run_spec(text, self._environ)

    def link_tile(self, text):
        return link_tile(text, self._environ)

    def out(self, text):
        sys.stdout.write(text + "\n")

    def err(self, text):
        sys.stderr.write("%s: %s\n" % (M.PROGRAM, text))


def _ask_started(word, io):
    """One request to a menu that is started first when it is not running. A request that was taken is never sent
    twice (a second `toggle` would undo the first).

    A key or a button has no terminal: a menu that cannot start, cannot be shown or does not answer is also told in
    one desktop notice. Not after a plain "no" (the menu is there and says itself why), and not for `search`: the
    dock then opens its own app grid (and is not kept waiting)."""
    wait = ANSWER_S if word == M.REQUEST_SEARCH else SHOW_S
    if not io.running():
        if not io.start_menu():
            io.err("the game menu could not start (systemctl --user status %s)" % M.SERVICE)
            _tell(word, io)
            return REFUSED
        reply = io.ask(word, wait)
    else:
        reply = io.ask(word, wait)
        if reply is None and not io.running() and io.start_menu():     # it was just going (5 idle minutes)
            reply = io.ask(word, wait)
    if reply == M.REPLY_OK:
        return DONE
    if reply is None:
        io.err("the game menu does not answer")
    if reply is None or reply == M.REPLY_FAILED:
        _tell(word, io)
    return REFUSED


def _tell(word, io):
    if word != M.REQUEST_SEARCH:
        io.notice(M.TEXT_MENU_NOTICE)


def _ask_running(word, wanted, io):
    if not io.running():
        return DONE                          # nothing on screen: nothing to do
    reply = io.ask(word, ANSWER_S)
    if reply is None:
        if not io.running():
            return DONE
        io.err("the game menu does not answer")
    return DONE if reply == wanted else REFUSED


def main(argv=None, environ=None, io=None):
    """0 done, 1 refused or not possible, 2 wrong words."""
    argv = list(sys.argv[1:] if argv is None else argv)
    io = io or CommandIO(environ)
    if len(argv) == 1 and argv[0] in ("-h", "--help", "help"):
        io.out(USAGE.rstrip("\n"))
        return DONE
    word = argv[0] if argv else ""
    if len(argv) == 1:
        if word == M.COMMAND_DAEMON:
            return io.daemon()
        if word in (M.COMMAND_SHOW, M.COMMAND_TOGGLE, M.COMMAND_SEARCH):
            handed = io.hand_over(word)
            if handed == DONE:
                return DONE                          # the red menu trial took it; anything else: the built-in menu
        if word in (M.COMMAND_SHOW, M.COMMAND_TOGGLE, M.COMMAND_SEARCH, M.COMMAND_LINK):
            return _ask_started(word, io)
        if word == M.COMMAND_HIDE:
            return _ask_running(word, M.REPLY_OK, io)
        if word == M.COMMAND_LEAVE:
            return _ask_running(word, M.REPLY_DONE, io)
        if word == M.COMMAND_STATS:
            reply = io.ask(word, STATS_S)
            if not reply:
                io.err("the game menu is not running")
                return REFUSED
            io.out(reply)
            return DONE
    if len(argv) == 2 and word == M.COMMAND_RUN:
        if M.valid_run_spec(argv[1]):
            return io.run_spec(argv[1])
        return io.run_tile(argv[1])
    if len(argv) == 2 and word == M.COMMAND_LINK:
        code = io.link_tile(argv[1])
        if code == DONE:
            io.ask(M.REQUEST_RELOAD, RELOAD_S)       # no menu running is fine: it reads the file when it starts
        elif code == WRONG:
            io.err("not something a tile can link to: %r" % argv[1])
        else:
            io.err("could not be linked: the row is full, or the file cannot be saved")
        return code
    io.err("unknown command: %s" % (" ".join(argv) or "(none)"))
    sys.stderr.write(USAGE)
    return WRONG
