"""Privacy screen tests: the pure parts only (no GTK, no Hyprland, no camera).
Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import os
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import privacy as P  # noqa: E402


def conf(**kw):
    s = P.settings({})
    s["enabled"] = True
    s.update(kw)
    return s


def guard(**kw):
    return P.Guard(conf(**kw))


class Settings(unittest.TestCase):
    def test_off_by_default(self):
        s = P.settings({})
        self.assertFalse(s["enabled"])
        self.assertFalse(P.enabled(s))
        self.assertEqual((s["shoulder"], s["away_seconds"], s["lock_when_away"], s["lock_seconds"],
                          s["in_games"]), (True, 20, False, 60, False))
        self.assertEqual(P.hyprland_lua(s), "")

    def test_bad_values_fall_back(self):
        s = P.settings({"privacy": {"enabled": "yes", "away_seconds": 2, "lock_seconds": True,
                                    "shoulder": 1, "in_games": None}})
        self.assertEqual((s["enabled"], s["away_seconds"], s["lock_seconds"], s["shoulder"], s["in_games"]),
                         (False, 20, 60, True, False))
        self.assertEqual(P.settings({"privacy": "junk"})["away_seconds"], 20)
        self.assertEqual(P.settings(None)["enabled"], False)

    def test_good_values(self):
        s = P.settings({"privacy": {"enabled": True, "away_seconds": 0, "lock_when_away": True,
                                    "lock_seconds": 300}})
        self.assertEqual((s["away_seconds"], s["lock_seconds"]), (0, 300))
        self.assertTrue(P.enabled(s))

    def test_enabled_needs_something_to_do(self):
        self.assertFalse(P.enabled(conf(shoulder=False, away_seconds=0, lock_when_away=False)))

    def test_schema_shape_matches_look(self):
        for key, (default, check, label) in P.SCHEMA_ADDITIONS.items():
            self.assertTrue(key.startswith("privacy."))
            self.assertTrue(check(default), key)
            self.assertIsInstance(label, str)

    def test_lua_snippet(self):
        lua = P.hyprland_lua(conf())
        self.assertIn('namespace = "^moonmirror-privacy$"', lua)
        self.assertIn("blur = true", lua)
        self.assertIn('hl.bind("SUPER + Escape", hl.dsp.event("moonmirror-privacy dismiss"))', lua)


class Parsing(unittest.TestCase):
    def test_good(self):
        self.assertEqual(P.parse_presence(b"faces 2 main 1\n"), (2, True))
        self.assertEqual(P.parse_presence("faces 0 main 0"), (0, False))
        self.assertEqual(P.parse_presence(b"faces 32 main 1\n"), (32, True))

    def test_malformed(self):
        bad = [b"", b"\n", b"faces", b"faces -1 main 0\n", b"faces 2 main 2\n", b"faces 33 main 1\n",
               b"faces 0 main 1\n", b"faces 2 main 1\nfaces 3 main 1\n", b"FACES 2 MAIN 1\n",
               b" faces 2 main 1\n", b"faces 2  main 1\n", b"faces 2 main 1 extra\n", b"faces 999 main 1\n",
               b"\xff\xfe faces 2", "faces ٢ main 1".encode("utf-8"), b"faces 2 main 1" + b" " * 100,
               b"a" * 10000, None, 12, ["faces 2 main 1"]]
        for b in bad:
            self.assertIsNone(P.parse_presence(b), b)

    def test_round_trip(self):
        for n, m in ((0, False), (1, True), (3, False), (99, True)):
            self.assertIsNotNone(P.parse_presence(P.format_presence(n, m)))
        self.assertEqual(P.format_presence(0, True), "faces 0 main 0\n")    # main needs a face

    def test_events(self):
        self.assertEqual(P.parse_event("custom>>moonmirror-privacy dismiss\n"), "dismiss")
        self.assertEqual(P.parse_event("monitoradded>>DP-1"), "monitors")
        for line in ("custom>>moonmirror-pointer move", "custom>>moonmirror-privacy dismiss now",
                     "workspace>>2", "", "custom>>", "garbage"):
            self.assertIsNone(P.parse_event(line), line)

    def test_socket_path(self):
        self.assertEqual(P.presence_path({"XDG_RUNTIME_DIR": "/run/user/1000"}),
                         "/run/user/1000/yutu-presence.sock")
        self.assertIsNone(P.presence_path({}))
        self.assertIsNone(P.presence_path({"XDG_RUNTIME_DIR": "relative"}))


class Shoulder(unittest.TestCase):
    def test_needs_to_persist(self):
        g = guard()
        g.feed(1, True, 0.0)
        g.feed(2, True, 1.0)
        self.assertEqual(g.evaluate(1.3), (None, False))
        self.assertAlmostEqual(g.next_wake(1.3), 0.1)
        self.assertEqual(g.evaluate(1.41)[0], P.SHOULDER)

    def test_blip_does_not_trigger(self):
        g = guard()
        g.feed(2, True, 0.0)
        g.feed(1, True, 0.2)
        self.assertIsNone(g.evaluate(0.5)[0])
        self.assertIsNone(g.evaluate(3.0)[0])

    def test_hysteresis_on_clear(self):
        g = guard()
        g.feed(2, True, 0.0)
        self.assertEqual(g.evaluate(0.5)[0], P.SHOULDER)
        g.feed(1, True, 1.0)
        self.assertEqual(g.evaluate(2.0)[0], P.SHOULDER)   # gone only 1 s
        g.feed(2, True, 2.2)                                # back: the clear timer restarts
        g.feed(1, True, 2.4)
        self.assertEqual(g.evaluate(3.8)[0], P.SHOULDER)
        self.assertIsNone(g.evaluate(3.9)[0])

    def test_shoulder_setting_off(self):
        g = guard(shoulder=False)
        g.feed(3, True, 0.0)
        self.assertIsNone(g.evaluate(1.0)[0])

    def test_disabled(self):
        g = P.Guard(P.settings({}))
        g.feed(3, False, 0.0)
        self.assertEqual(g.evaluate(100.0), (None, False))
        self.assertIsNone(g.next_wake(1.0))


class Away(unittest.TestCase):
    def test_away_timer_and_instant_return(self):
        g = guard(away_seconds=20)
        g.feed(1, True, 0.0)
        g.feed(0, False, 1.0)
        for t in range(2, 21, 2):
            g.feed(0, False, float(t))          # heartbeats
        self.assertIsNone(g.evaluate(20.9)[0])
        self.assertEqual(g.evaluate(21.0)[0], P.AWAY)
        g.feed(1, True, 21.5)
        self.assertIsNone(g.evaluate(21.5)[0])

    def test_away_off(self):
        g = guard(away_seconds=0)
        g.feed(0, False, 0.0)
        g.feed(0, False, 2.0)
        self.assertIsNone(g.evaluate(4.0)[0])

    def test_shoulder_wins_over_away(self):
        g = guard(away_seconds=5)
        g.feed(2, False, 0.0)
        g.feed(2, False, 2.0)
        g.feed(2, False, 4.0)
        self.assertEqual(g.evaluate(6.0)[0], P.SHOULDER)

    def test_next_wake_points_at_away(self):
        g = guard(away_seconds=20)
        for t in range(0, 19, 2):
            g.feed(0, False, float(t))
        self.assertAlmostEqual(g.next_wake(18.0), 2.0)


class Lock(unittest.TestCase):
    def beats(self, g, start, end, faces=0, main=False):
        t = start
        while t <= end:
            g.feed(faces, main, t)
            t += 2.0

    def test_lock_once_per_absence(self):
        g = guard(lock_when_away=True, lock_seconds=30)
        self.beats(g, 0.0, 30.0)
        self.assertEqual(g.evaluate(29.0), (P.AWAY, False))
        self.assertEqual(g.evaluate(30.0), (P.AWAY, True))
        self.assertEqual(g.evaluate(31.0), (P.AWAY, False))      # not again
        g.feed(1, True, 32.0)                                     # back: re-armed
        self.beats(g, 33.0, 64.0)
        self.assertTrue(g.evaluate(63.0)[1])

    def test_no_lock_unless_opted_in(self):
        g = guard()
        self.beats(g, 0.0, 600.0)
        self.assertFalse(g.evaluate(600.0)[1])

    def test_no_lock_in_game(self):
        g = guard(lock_when_away=True, lock_seconds=10)
        g.set_game(True)
        self.beats(g, 0.0, 20.0)
        self.assertFalse(g.evaluate(20.0)[1])

    def test_lock_survives_tracker_restart_without_relocking(self):
        g = guard(lock_when_away=True, lock_seconds=10)
        self.beats(g, 0.0, 10.0)
        self.assertTrue(g.evaluate(10.0)[1])
        self.beats(g, 30.0, 50.0)                 # tracker came back after a gap, still away
        self.assertFalse(g.evaluate(50.0)[1])


class Dismiss(unittest.TestCase):
    def test_dismiss_window(self):
        g = guard(away_seconds=10)
        g.feed(2, True, 0.0)
        self.assertEqual(g.evaluate(0.5)[0], P.SHOULDER)
        g.dismiss(1.0)
        t = 2.0
        while t < 61.0:
            g.feed(2, True, t)
            self.assertIsNone(g.evaluate(t)[0], t)
            t += 2.0
        self.assertEqual(g.evaluate(61.0)[0], P.SHOULDER)

    def test_away_counts_again_after_dismiss(self):
        g = guard(away_seconds=10, lock_when_away=True, lock_seconds=30)
        Lock.beats(self, g, 0.0, 100.0)
        g.dismiss(12.0)                           # owner clicked: camera just did not see them
        self.assertEqual(g.evaluate(50.0), (None, False))
        self.assertIsNone(g.evaluate(81.0)[0])    # clocks restart at the end of the minute (72)
        self.assertEqual(g.evaluate(82.0)[0], P.AWAY)
        self.assertFalse(g.evaluate(90.0)[1])
        self.assertTrue(g.evaluate(102.0)[1])     # 72 + 30

    def test_next_wake_includes_snooze_end(self):
        g = guard(away_seconds=0)
        g.feed(2, True, 0.0)
        g.evaluate(0.5)
        g.dismiss(1.0)
        for t in range(2, 60, 2):
            g.feed(2, True, float(t))
        self.assertAlmostEqual(g.next_wake(59.0), 2.0)


class Heartbeat(unittest.TestCase):
    def test_loss_fails_open(self):
        g = guard(away_seconds=5)
        g.feed(2, False, 0.0)
        self.assertEqual(g.evaluate(1.0)[0], P.SHOULDER)
        self.assertAlmostEqual(g.next_wake(1.0), 4.0)
        self.assertIsNone(g.evaluate(5.0)[0])
        self.assertIsNone(g.next_wake(5.0))       # sleeps until the tracker speaks again

    def test_fresh_start_after_loss(self):
        g = guard(away_seconds=5)
        g.feed(0, False, 0.0)
        g.evaluate(10.0)                          # lost
        g.feed(0, False, 20.0)                    # back: away counts from now, not from 0
        self.assertIsNone(g.evaluate(24.0)[0])
        g.feed(0, False, 24.0)
        self.assertEqual(g.evaluate(25.0)[0], P.AWAY)

    def test_no_messages_no_frost(self):
        g = guard()
        self.assertEqual(g.evaluate(1000.0), (None, False))
        self.assertIsNone(g.next_wake(0.0))


class GameMode(unittest.TestCase):
    def test_default_nothing_in_games(self):
        g = guard(away_seconds=5)
        g.set_game(True)
        g.feed(3, False, 0.0)
        g.feed(3, False, 2.0)
        g.feed(3, False, 4.0)
        self.assertIsNone(g.evaluate(6.0)[0])

    def test_in_games_shoulder_only(self):
        g = guard(away_seconds=5, in_games=True)
        g.set_game(True)
        g.feed(0, False, 0.0)
        g.feed(0, False, 4.0)
        self.assertIsNone(g.evaluate(6.0)[0])     # never the away frost in a game
        g.feed(2, True, 6.0)
        self.assertEqual(g.evaluate(6.5)[0], P.SHOULDER)

    def test_game_ends_while_away(self):
        g = guard(away_seconds=5)
        g.set_game(True)
        g.feed(0, False, 0.0)
        g.feed(0, False, 4.0)
        g.feed(0, False, 8.0)
        self.assertIsNone(g.evaluate(8.0)[0])
        g.set_game(False)
        self.assertEqual(g.evaluate(8.0)[0], P.AWAY)


class Fades(unittest.TestCase):
    def test_fade_value(self):
        self.assertEqual(P.fade_value(0.0, 1.0, 0.0, 0.0, P.FADE_IN), 0.0)
        self.assertEqual(P.fade_value(0.0, 1.0, 0.0, P.FADE_IN, P.FADE_IN), 1.0)
        self.assertEqual(P.fade_value(0.0, 1.0, 0.0, 9.0, P.FADE_IN), 1.0)
        mid = P.fade_value(1.0, 0.0, 0.0, P.FADE_OUT / 2, P.FADE_OUT)
        self.assertTrue(0.0 < mid < 0.5)
        self.assertEqual(P.fade_value(0.3, 1.0, 0.0, 0.0, 0), 1.0)

    def test_tint_hides_more_without_blur(self):
        self.assertGreater(P.tint_alpha(False), 0.9)
        self.assertLess(P.tint_alpha(True), P.tint_alpha(False))
        # Build #9 VM: 0.55 over the look's blur left text readable; the tint must hide on its own.
        self.assertGreaterEqual(P.tint_alpha(True), 0.95)

    def test_css_only_takes_checked_colours(self):
        css = P.tint_css({"colors": {"background": "#000000; } * { color: red", "text": "#FFFFFF",
                                     "accent": "#12345678"}}, True)
        self.assertNotIn("red", css)
        self.assertIn("rgba(243, 248, 253, 0.95)", css)     # fallback background
        self.assertIn("rgba(18, 52, 86, 0.60)", css)
        self.assertIn("0.97", P.tint_css({}, False))

    def test_notices_plain(self):
        for title, hint in P.NOTICES.values():
            self.assertTrue(title and hint)


class Producer(unittest.TestCase):
    def test_debounce_change_and_heartbeat(self):
        s = P.PresenceSender(path="")
        self.assertEqual(s.update(1, True, 0.0), "faces 1 main 1\n")        # first value at once
        self.assertIsNone(s.update(1, True, 0.5))
        self.assertIsNone(s.update(2, True, 0.6))                            # not held yet
        self.assertIsNone(s.update(1, True, 0.65))                           # blip gone
        self.assertIsNone(s.update(2, True, 0.7))
        self.assertEqual(s.update(2, True, 0.86), "faces 2 main 1\n")
        self.assertIsNone(s.update(2, True, 2.0))
        self.assertEqual(s.update(2, True, 2.9), "faces 2 main 1\n")        # heartbeat
        self.assertIsNone(s.update(0, False, 4.0))
        self.assertEqual(s.update(0, False, 4.2), "faces 0 main 0\n")

    def test_heartbeat_while_change_pending(self):
        s = P.PresenceSender(path="", hold=5.0)
        s.update(1, True, 0.0)
        self.assertEqual(s.update(3, True, 2.5), "faces 1 main 1\n")        # old value repeated

    def test_sends_without_listener_and_to_listener(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, P.SOCKET_NAME)
            s = P.PresenceSender(path=path)
            s.update(1, True, 0.0)                                           # nobody: no exception
            rx = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            rx.bind(path)
            rx.settimeout(1.0)
            try:
                s.update(1, True, 2.5)
                self.assertEqual(P.parse_presence(rx.recv(128)), (1, True))
            finally:
                rx.close()
                s.close()


class LockCommand(unittest.TestCase):
    def test_choice(self):
        self.assertEqual(P.lock_command(lambda n: "/usr/local/bin/" + n), ["yutu-idle", "lock"])
        self.assertEqual(P.lock_command(lambda n: "/usr/bin/hyprlock" if n == "hyprlock" else None),
                         ["hyprlock"])
        self.assertEqual(P.lock_command(lambda n: None), ["loginctl", "lock-session"])


if __name__ == "__main__":
    unittest.main()
