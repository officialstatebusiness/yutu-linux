"""The control socket and the command line of the game menu (CONTRACT.md 5, 9.2, 11.1), over real sockets in a
temporary folder. No toolkit, no service manager, no compositor; the main loop is a small stand-in.
Run: python3 -m unittest discover -s desktop/moon-terrace/tests -p "test_proto.py"
"""

import json
import os
import select
import shutil
import socket
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DESKTOP = os.path.join(HERE, "..", "..")
for folder in (os.path.join(HERE, "..", "lib"), os.path.join(DESKTOP, "moon-mirror", "lib"),
               os.path.join(DESKTOP, "quick-moon", "lib"),
               os.path.join(DESKTOP, "full-moon", "system", "usr", "local", "lib", "yutu-dock"),
               os.path.join(DESKTOP, "full-moon", "system", "usr", "local", "lib", "yutu-pad")):
    if folder not in sys.path:
        sys.path.append(folder)

from moonterrace import launch as LA  # noqa: E402
from moonterrace import links as L  # noqa: E402
from moonterrace import model as M  # noqa: E402
from moonterrace import proto as P  # noqa: E402

TILE = "t0123abcd"


class FakeGLib(object):
    """The parts of the main loop the menu uses. Time stands still until a test calls `advance`."""
    SOURCE_REMOVE, SOURCE_CONTINUE = False, True
    PRIORITY_DEFAULT, PRIORITY_HIGH = 0, -100
    IOCondition = types.SimpleNamespace(IN=1, HUP=16, ERR=8)

    class Error(Exception):
        pass

    @staticmethod
    def Variant(kind, value):
        return kind, value

    def __init__(self):
        self.now = 0.0
        self.last = 0
        self.timers = {}                     # id -> (due in ms, function)
        self.idles = []
        self.fds = {}                        # id -> (descriptor, function)

    def _id(self):
        self.last += 1
        return self.last

    def timeout_add(self, ms, fn, *args):
        source = self._id()
        self.timers[source] = (self.now + ms, fn, args)
        return source

    def timeout_add_seconds(self, s, fn, *args):
        return self.timeout_add(s * 1000, fn, *args)

    def idle_add(self, fn, *args):
        self.idles.append((fn, args))
        return self._id()

    def unix_fd_add_full(self, _priority, fd, _cond, fn, *args):
        source = self._id()
        self.fds[source] = (fd, fn)
        return source

    def source_remove(self, source):
        if self.timers.pop(source, None) is None and self.fds.pop(source, None) is None:
            raise AssertionError("no such source: %r" % source)
        return True

    def run_idles(self):
        while self.idles:
            fn, args = self.idles.pop(0)
            fn(*args)

    def advance(self, ms):
        """Let `ms` pass and fire what is due, in order."""
        end = self.now + ms
        while True:
            self.run_idles()
            due = sorted((when, source) for source, (when, _fn, _args) in self.timers.items() if when <= end)
            if not due:
                break
            when, source = due[0]
            self.now = max(self.now, when)
            _when, fn, args = self.timers[source]
            again = fn(*args)
            if source in self.timers:
                del self.timers[source]
                if again:
                    raise AssertionError("a repeating timeout")
        self.now = end

    def pump(self, wait=0.2):
        """Run the watches until nothing is readable any more."""
        while self.fds:
            fds = [fd for fd, _fn in self.fds.values()]
            ready = select.select(fds, [], [], wait)[0]
            if not ready:
                return
            for source, (fd, fn) in list(self.fds.items()):
                if fd in ready and source in self.fds and fn(fd, 1) is False:
                    self.fds.pop(source, None)
            wait = 0.02


class Runtime(unittest.TestCase):
    """A runtime folder and a home folder of its own. The path is short: a socket name may not be long."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="yt")
        self.addCleanup(shutil.rmtree, self.root)
        self.env = {"XDG_RUNTIME_DIR": self.root, "HOME": os.path.join(self.root, "h"),
                    "XDG_DATA_HOME": os.path.join(self.root, "h", "data"),
                    "XDG_DATA_DIRS": os.path.join(self.root, "h", "sys"),
                    "XDG_CONFIG_HOME": os.path.join(self.root, "h", "config"),
                    "XDG_STATE_HOME": os.path.join(self.root, "h", "state"),
                    "XDG_CACHE_HOME": os.path.join(self.root, "h", "cache"), "PATH": "/nowhere"}
        os.mkdir(self.env["HOME"])

    def bind(self):
        s = P.bind_server(self.env)
        self.addCleanup(s.close)
        return s

    def client(self, text=None):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(s.close)
        s.settimeout(3)
        s.connect(M.socket_path(self.env))
        if text is not None:
            s.sendall(text.encode())
        return s

    def answer(self, s):
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
        return data.decode()


class TestParse(unittest.TestCase):
    def test_every_word(self):
        for word in ("show", "hide", "toggle", "search", "link", "leave", "reload", "stats", "ping"):
            self.assertEqual(P.parse_request(word + "\n"), P.Request(word, ()))
            self.assertEqual(P.parse_request(word.encode()), P.Request(word, ()))
        self.assertEqual(P.parse_request("show wait"), P.Request("show", ("wait",)))

    def test_wrong_words_and_arguments(self):
        for line in ("", " ", "open", "SHOW", "show now", "hide wait", "ping 1", "show wait wait", "link app:x",
                     "run " + TILE, "failed", "failed no/pe It broke", "daemon", None, 5, "show\nhide"):
            self.assertIsNone(P.parse_request(line), line)

    def test_failed_keeps_its_reason_as_one_argument(self):
        self.assertEqual(P.parse_request("failed %s It closed with an error." % TILE),
                         P.Request("failed", (TILE, "It closed with an error.")))
        self.assertEqual(P.parse_request("failed " + TILE), P.Request("failed", (TILE, "")))

    def test_what_run_sends_is_understood(self):
        line = LA.failed_request(TILE, "x" * 900)
        self.assertEqual(P.parse_request(line + "\n").args[0], TILE)
        spec = M.spec_tile_id("app:org.example.Editor")
        self.assertEqual(P.parse_request(LA.failed_request(spec, "No")).args, (spec, LA.clean_reason("No")))

    def test_length_limit_counts_the_line_break(self):
        head = "failed %s " % TILE
        fits = head + "x" * (M.MAX_REQUEST_BYTES - 1 - len(head))
        self.assertIsNotNone(P.parse_request(fits))
        self.assertIsNone(P.parse_request(fits + "x"))

    def test_bytes_that_are_not_text(self):
        self.assertIsNone(P.parse_request(b"\xff\xfe"))
        self.assertEqual(P.parse_request(b"failed " + TILE.encode() + b" \xff").word, "failed")


class TestStatsLine(unittest.TestCase):
    def test_every_key_is_there(self):
        data = json.loads(P.stats_line({"state": "starting", "rss_kb": 5, "other": 1}))
        self.assertEqual(set(data), set(M.STATS_KEYS))
        self.assertEqual((data["state"], data["rss_kb"], data["timers"]), ("starting", 5, 0))

    def test_memory_is_a_number(self):
        self.assertIsInstance(P.rss_kb(), int)


class TestBind(Runtime):
    def test_mode_and_second_copy(self):
        self.bind()
        self.assertEqual(stat.S_IMODE(os.stat(M.socket_path(self.env)).st_mode), 0o600)
        self.assertTrue(P.running(self.env))
        self.assertIsNone(P.bind_server(self.env))

    def test_a_dead_socket_is_replaced(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(M.socket_path(self.env))
        s.close()
        self.assertFalse(P.running(self.env))
        self.bind()
        self.assertTrue(P.running(self.env))

    def test_without_a_runtime_folder(self):
        with self.assertRaises(OSError):
            P.bind_server({})
        self.assertFalse(P.running({}))
        self.assertIsNone(P.ask("ping", 0.1, {}))

    def test_remove(self):
        self.bind()
        P.remove_socket(self.env)
        P.remove_socket(self.env)
        self.assertFalse(P.running(self.env))

    def test_notify(self):
        self.assertFalse(P.sd_notify("READY=1", {}))
        path = os.path.join(self.root, "n")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(s.close)
        s.bind(path)
        s.settimeout(3)
        self.assertTrue(P.sd_notify("READY=1", {"NOTIFY_SOCKET": path}))
        self.assertEqual(s.recv(100), b"READY=1")
        self.assertFalse(P.sd_notify("READY=1", {"NOTIFY_SOCKET": path + "x"}))


class TestAsk(Runtime):
    def test_no_menu(self):
        self.assertIsNone(P.ask("ping", 1, self.env))

    def test_silent_menu_costs_no_more_than_the_limit(self):
        self.bind()
        began = time.monotonic()
        self.assertIsNone(P.ask("ping", 0.2, self.env))
        self.assertLess(time.monotonic() - began, 2)

    def test_a_no_that_comes_before_the_question_is_read(self):
        ours, theirs = socket.socketpair()
        theirs.sendall(b"no\n")
        theirs.close()
        with mock.patch.object(P, "_connect", return_value=ours):
            self.assertEqual(P.ask("ping", 3, self.env), "no")

    def test_lines_that_are_never_sent(self):
        self.bind()
        self.assertIsNone(P.ask("x" * 600, 1, self.env))
        self.assertIsNone(P.ask("ping\nhide", 1, self.env))


class TestEarlyInbox(Runtime):
    def setUp(self):
        super(TestEarlyInbox, self).setUp()
        self.sock = self.bind()
        self.inbox = P.EarlyInbox(self.sock).start()
        self.addCleanup(self.inbox.stop)

    def ask(self, line):
        return P.ask(line, 3, self.env)

    def test_answers(self):
        self.assertEqual(self.ask("ping"), "pong")
        self.assertEqual(json.loads(self.ask("stats"))["state"], "starting")
        for word in ("show", "toggle", "search", "link", "hide", "reload", "failed %s No" % TILE):
            self.assertEqual(self.ask(word), "ok", word)
        self.assertEqual(self.ask("leave"), "done")
        self.assertEqual(self.ask("nonsense"), "no")

    def test_the_last_request_is_kept(self):
        self.ask("show")
        self.ask("search")
        self.assertEqual(self.inbox.stop(), ((P.Request("search"),), ()))
        self.assertEqual(self.inbox.stop(), ((), ()))

    def test_toggle_while_loading_means_show(self):
        self.ask("toggle")
        self.ask("toggle")
        self.assertEqual(self.inbox.stop()[0], (P.Request("show"),))

    def test_hide_and_leave_drop_what_was_kept(self):
        for word in ("hide", "leave"):
            self.ask("show")
            self.ask(word)
        self.assertEqual(self.inbox.stop(), ((), ()))

    def test_the_last_word_on_showing_it_is_remembered(self):
        self.assertFalse(self.inbox.hidden)
        for word in ("hide", "leave"):
            for after in ("show", "toggle", "search", "link"):
                self.ask(word)
                self.ask("ping")
                self.ask("reload")
                self.assertTrue(self.inbox.hidden, word)
                self.ask(after)
                self.assertFalse(self.inbox.hidden, after)
        self.ask("hide")
        self.client("show wait\n")
        self.ask("ping")
        self.assertFalse(self.inbox.hidden)

    def test_show_wait_stays_open_and_is_handed_over(self):
        waiting = self.client("show wait\n")
        self.ask("ping")
        requests, conns = self.inbox.stop()
        self.assertEqual((requests, len(conns)), ((P.Request("show"),), 1))
        conns[0].sendall(b"drawn\n")
        conns[0].close()
        self.assertEqual(self.answer(waiting), "drawn\n")

    def test_leave_answers_a_waiting_show_with_no(self):
        waiting = self.client("show wait\n")
        self.ask("ping")
        self.assertEqual(self.ask("leave"), "done")
        self.assertEqual(self.answer(waiting), "no\n")
        self.assertEqual(self.inbox.stop(), ((), ()))

    def test_a_line_in_two_parts(self):
        s = self.client("pi")
        self.ask("ping")
        s.sendall(b"ng\n")
        self.assertEqual(self.answer(s), "pong\n")

    def test_silent_clients_do_not_lock_others_out(self):
        for _ in range(P.MAX_CLIENTS + 3):
            self.client()
        self.assertEqual(self.ask("ping"), "pong")

    def test_too_many_waiting(self):
        for _ in range(P.MAX_CLIENTS):
            self.client("show wait\n")
            time.sleep(0.01)
        self.assertEqual(self.ask("ping"), "no")
        for conn in self.inbox.stop()[1]:
            conn.close()

    def test_the_thread_ends(self):
        before = threading.active_count()
        self.inbox.stop()
        self.assertEqual(threading.active_count(), before - 1)


class TestServer(Runtime):
    def setUp(self):
        super(TestServer, self).setUp()
        self.glib = FakeGLib()
        self.got = []
        self.sock = self.bind()
        self.server = P.Server(self.glib, self.sock, lambda request, reply: self.got.append((request, reply)))
        self.addCleanup(self.server.stop)

    def test_reply_later_and_once(self):
        s = self.client("show wait\n")
        self.glib.pump()
        request, reply = self.got[0]
        self.assertEqual(request, P.Request("show", ("wait",)))
        self.assertTrue(reply("drawn"))
        self.assertFalse(reply("no"))
        self.assertEqual(self.answer(s), "drawn\n")
        self.assertEqual(self.server.watches, 1)

    def test_a_bad_line_never_reaches_the_menu(self):
        s = self.client("format everything\n")
        self.glib.pump()
        self.assertEqual((self.answer(s), self.got), ("no\n", []))

    def test_a_hang_up_is_forgotten(self):
        s = self.client("show wait\n")
        self.glib.pump()
        s.close()
        self.glib.pump()
        self.assertEqual(self.server.watches, 1)
        self.assertFalse(self.got[0][1]("drawn"))

    def test_the_ninth_waiting_client_gets_no(self):
        for _ in range(P.MAX_CLIENTS):
            self.client("show wait\n")
            self.glib.pump(0.05)
        self.assertEqual(len(self.got), P.MAX_CLIENTS)
        s = self.client("ping\n")
        self.glib.pump()
        self.assertEqual(self.answer(s), "no\n")

    def test_a_silent_client_gives_up_its_place(self):
        for _ in range(P.MAX_CLIENTS):
            self.client()
        self.glib.pump(0.05)
        self.client("ping\n")
        self.glib.pump()
        self.assertEqual(self.got[0][0].word, "ping")
        self.assertEqual(self.server.watches, 1 + P.MAX_CLIENTS)

    def test_one_request_per_connection(self):
        s = self.client("show wait\nhide\n")
        self.glib.pump()
        s.sendall(b"hide\n")
        self.glib.pump()
        self.assertEqual([r.word for r, _reply in self.got], ["show"])

    def test_no_timers_and_stop_lets_everything_go(self):
        self.client("show wait\n")
        self.client()
        self.glib.pump(0.05)
        self.assertEqual(self.glib.timers, {})
        self.server.stop()
        self.server.stop()
        self.assertEqual((self.glib.fds, self.server.watches), ({}, 0))
        self.assertFalse(P.running(self.env))

    def test_waiting_connections_are_taken_over(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        other = P.Server(self.glib, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM),
                         lambda request, reply: self.got.append((request, reply)), (theirs,))
        self.assertEqual(self.got[0][0], P.Request("show", ("wait",)))
        self.got[0][1]("drawn")
        self.assertEqual(ours.recv(20), b"drawn\n")
        other.stop()


class FakeProc(object):
    def __init__(self, status):
        self.status = status


class TestRunSpec(Runtime):
    TEXT = "app:org.example.Editor"

    def run_it(self, argv=("editor",), status=0, text=None, spawn=None, problem=""):
        sent, started = [], []

        def default(argv, cwd=None):
            started.append(tuple(argv))
            return FakeProc(status)
        plan = M.LaunchPlan(tile_id=M.spec_tile_id(self.TEXT), title="Editor", argv=tuple(argv), problem=problem)
        with mock.patch.object(LA, "plan", return_value=plan), \
                mock.patch.object(LA, "wait_exit", side_effect=lambda proc, _t: proc.status):
            code = P.run_spec(text or self.TEXT, self.env, spawn=spawn or default,
                              send=lambda tile_id, reason: sent.append((tile_id, reason)) or True)
        return code, started, sent

    def test_started(self):
        self.assertEqual(self.run_it(), (0, [("editor",)], []))
        self.assertEqual(self.run_it(status=None)[0], 0)      # still running after the wait

    def test_failures_reach_the_menu(self):
        code, _started, sent = self.run_it(status=3)
        self.assertEqual((code, sent), (1, [(M.spec_tile_id(self.TEXT), LA.reason_for_status(3))]))
        code, started, sent = self.run_it(argv=(), problem=LA.REASON_GONE)
        self.assertEqual((code, started, sent[0][1]), (1, [], LA.REASON_GONE))

        def missing(_argv, _cwd=None):
            raise FileNotFoundError(2, "x")
        code, _started, sent = self.run_it(spawn=missing)
        self.assertEqual((code, len(sent)), (1, 1))

    def test_bad_words(self):
        with mock.patch.object(sys, "stderr"):
            for text in ("command:rm", "place:/", "app:", "@desktop", "", "app:a b"):
                self.assertEqual(P.run_spec(text, self.env), 2, text)

    def test_no_tile_file_is_written(self):
        self.run_it()
        self.assertFalse(os.path.exists(M.tile_file_path(self.env)))

    def test_request(self):
        want = 'dispatch hl.dsp.exec_cmd("yutu-terrace run %s")'  # brandlint: ok (the compositor's function name)
        self.assertEqual(P.spec_request(self.TEXT), want % self.TEXT)
        for text in ('app:a"b', "app:a b", "command:x", "", None, "app:x\n"):
            with self.assertRaises(ValueError):
                P.spec_request(text)


class TestLinkTile(Runtime):
    TEXT = "app:org.example.Editor"

    def test_added_then_already_there(self):
        self.assertEqual(P.link_tile(self.TEXT, self.env, now=100), 0)
        doc = L.load(self.env)[0]
        self.assertIsNotNone(L.find(doc, M.parse_link_spec(self.TEXT)))
        self.assertFalse(doc.first_run_done)     # the menu still links the games at its first show
        self.assertEqual(P.link_tile(self.TEXT, self.env, now=101), 0)
        self.assertEqual(L.load(self.env)[0], doc)

    def test_the_starter_row_comes_with_it(self):
        P.link_tile(self.TEXT, self.env, now=100)
        doc = L.load(self.env)[0]
        for name in M.STARTER_ACTIONS:
            self.assertIsNotNone(L.find(doc, M.LinkSpec(M.KIND_ACTION, ref=name)))

    def test_bad_spec(self):
        for text in ("", "org.example.Editor", "nothing:x", "app:"):
            self.assertEqual(P.link_tile(text, self.env), 2, text)
        self.assertFalse(os.path.exists(M.tile_file_path(self.env)))

    def test_cannot_save(self):
        with mock.patch.object(L, "edit", side_effect=OSError(28, "full")):
            self.assertEqual(P.link_tile(self.TEXT, self.env), 1)

    def test_full_row(self):
        with mock.patch.object(L, "add", side_effect=lambda doc, *_a, **_k: (doc, None)):
            self.assertEqual(P.link_tile(self.TEXT, self.env), 1)


if __name__ == "__main__":
    unittest.main()
