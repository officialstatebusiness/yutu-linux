"""The switch between the game menu and the desktop (design 9, tests "Home" of 12.1): plan() for every mode,
starting state and failure ends with a bar or a menu on screen; writes are atomic; no reload step exists; the
dock shows when the live file is missing; home.py imports with no GTK.
Everything runs against a fake system and temporary folders: no program is started.
Run: python3 -m unittest discover -s desktop/moon-mirror/tests -p test_home.py"""

import ast
import importlib
import io as _io
import json
import os
import socket
import stat
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import home as H  # noqa: E402

HOME_PY = os.path.join(HERE, "..", "lib", "moonmirror", "home.py")
FOREVER = 10 ** 6


class World:
    """A fake session: the bar, the menu's service and surface, the desk, notices and a clock. Each io call can
    be made to fail once (fail_at = its index); a failing call has no effect."""

    def __init__(self, bar=False, menu_running=False, menu_shown=False, desk=False, menu_hung=False,
                 bar_ok=True, menu_ok=True, start_delay=0.0, draw_delay=0.0, fail_at=None, crashes=0,
                 silent=False, stop_delay=0.0):
        self.bar, self.menu_running, self.menu_shown, self.desk = bar, menu_running, menu_shown, desk
        self.menu_hung, self.bar_ok, self.menu_ok = menu_hung, bar_ok, menu_ok
        self.silent = silent            # still starting: READY sent, the ping not answered yet
        self.stop_delay = stop_delay    # a frozen menu that catches the stop signal and never exits by itself
        self.start_delay, self.draw_delay = start_delay, draw_delay
        self.fail_at, self.crash_count = fail_at, crashes
        self.clock = 0.0
        self.dark = 0.0
        self.calls = []
        self.notices = []
        self.blocked_forever = False
        self.injected = None
        self.start_ready = None
        self.draw_ready = None
        self.bar_started_at = None
        self.n = 0

    def time(self):
        return self.clock

    def on_screen(self):
        return self.bar or (self.menu_running and self.menu_shown)

    def tick(self, seconds):
        if not self.on_screen():
            self.dark += seconds
        self.clock += seconds

    def _call(self, name, *args):
        self.calls.append((name,) + args)
        index = self.n
        self.n += 1
        if index == self.fail_at:
            self.injected = name
            self.tick(0.01)
            return True
        return False

    # -- the io of home.run
    def service(self, verb, unit, timeout_s=0.0):
        if self._call("service", verb, unit, timeout_s):
            return False
        if unit == H.DESK_UNIT:
            self.desk = verb == "start"
            self.tick(0.01)
            return True
        if unit != H.MENU_UNIT:
            return False
        if verb == "is-active":
            return self.menu_running
        if verb == "stop":
            # a stop with a limit that the menu outlasts ends with SystemIO killing the unit
            self.tick(min(self.stop_delay, timeout_s) if timeout_s else self.stop_delay)
            self.menu_running = self.menu_shown = self.menu_hung = self.silent = False
            self.start_ready = self.draw_ready = None
            self.tick(0.05)
            return True
        if verb != "start":
            return False
        if self.menu_running:
            return True
        if not self.menu_ok:
            self.tick(0.01)
            return False
        if self.start_ready is None:
            self.start_ready = self.clock + self.start_delay
        wait = max(0.0, self.start_ready - self.clock)
        if timeout_s and wait > timeout_s:
            self.tick(timeout_s)
            return False
        self.tick(wait)
        self.menu_running = True
        return True

    def ask_menu(self, line, timeout_s):
        if self._call("ask_menu", line, timeout_s):
            return None
        if not self.menu_running or not self.menu_ok:
            self.tick(0.01)
            return None
        if self.menu_hung:
            if not timeout_s:
                self.blocked_forever = True
                self.tick(FOREVER)
                return None
            self.tick(timeout_s)
            return None
        if line == H.REQUEST_PING:
            if self.silent:
                self.tick(timeout_s)
                return None
            return H.REPLY_PONG
        if line == H.REQUEST_LEAVE:
            self.menu_shown = False
            self.tick(0.3)
            return H.REPLY_DONE
        if line == H.REQUEST_SHOW_WAIT:
            if self.menu_shown:
                return H.REPLY_DRAWN
            if self.draw_ready is None:
                self.draw_ready = self.clock + self.draw_delay
            wait = max(0.0, self.draw_ready - self.clock)
            if timeout_s and wait > timeout_s:
                self.tick(timeout_s)
                return None
            self.tick(wait)
            self.menu_shown = True
            return H.REPLY_DRAWN
        return None

    def start_bar(self, timeout_s):
        if self._call("start_bar", timeout_s):
            return False
        if not self.bar_ok:
            self.tick(timeout_s or 0.01)
            return False
        if not self.bar:
            self.bar_started_at = self.clock
        self.tick(0.05)
        self.bar = True
        return True

    def stop_bar(self):
        if self._call("stop_bar"):
            return False
        self.bar = False
        return True

    def desk_call(self, on):
        if self._call("desk", on):
            return False
        self.desk = on
        return True

    def notice(self, text):
        if self._call("notice", text):
            return False
        self.notices.append(text)
        return True

    # -- what gather() asks besides
    def bar_up(self):
        return self.bar

    def crashes(self, unit):
        return self.crash_count


class WorldIO:
    """Adapts World to the io shape (desk(on) is a method name clash with the attribute)."""

    def __init__(self, world):
        self.w = world

    def service(self, verb, unit, timeout_s=0.0):
        return self.w.service(verb, unit, timeout_s)

    def ask_menu(self, line, timeout_s):
        return self.w.ask_menu(line, timeout_s)

    def start_bar(self, timeout_s):
        return self.w.start_bar(timeout_s)

    def stop_bar(self):
        return self.w.stop_bar()

    def desk(self, on):
        return self.w.desk_call(on)

    def notice(self, text):
        return self.w.notice(text)

    def bar_up(self):
        return self.w.bar_up()

    def crashes(self, unit):
        return self.w.crashes(unit)


# Starting states: (name, world arguments, live state, at_login)
STARTS = (
    ("desktop", dict(bar=True), (H.MODE_DESKTOP, H.MENU_OFF, False), False),
    ("desktop, menu shown over it", dict(bar=True, menu_running=True, menu_shown=True),
     (H.MODE_DESKTOP, H.MENU_SHOWN, False), False),
    ("desktop, menu hidden", dict(bar=True, menu_running=True), (H.MODE_DESKTOP, H.MENU_HIDDEN, False), False),
    ("menu covering", dict(menu_running=True, menu_shown=True), (H.MODE_MENU, H.MENU_SHOWN, True), False),
    ("menu hidden behind a game", dict(menu_running=True), (H.MODE_MENU, H.MENU_HIDDEN, False), False),
    ("menu starting", dict(bar=True, menu_running=True, draw_delay=2.0), (H.MODE_MENU, H.MENU_STARTING, False),
     False),
    ("login", dict(), None, True),
    ("login, menu already up for a pad", dict(menu_running=True), (None, H.MENU_HIDDEN, False), True),
    ("after a crash", dict(crashes=H.CRASH_LIMIT), (H.MODE_MENU, H.MENU_SHOWN, True), False),
    ("menu starting for a pad, not answering yet", dict(bar=True, menu_running=True, silent=True, draw_delay=2.0),
     (H.MODE_DESKTOP, H.MENU_STARTING, False), False),
    ("hung menu covering", dict(menu_running=True, menu_shown=True, menu_hung=True),
     (H.MODE_MENU, H.MENU_SHOWN, True), False),
)

BEHAVIOURS = (
    ("normal", dict()),
    ("slow draw", dict(draw_delay=10.0)),
    ("slow start", dict(start_delay=10.0)),
    ("menu broken", dict(menu_ok=False)),
    ("bar broken", dict(bar_ok=False)),
)


class TempHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.env = {"HOME": os.path.join(self.root, "home"), "XDG_RUNTIME_DIR": os.path.join(self.root, "run")}
        os.makedirs(self.env["HOME"])
        os.makedirs(self.env["XDG_RUNTIME_DIR"], mode=0o700)

    def tearDown(self):
        self._tmp.cleanup()

    def all_files(self):
        out = []
        for base, _, names in os.walk(self.root):
            out.extend(os.path.join(base, n) for n in names)
        return out


class PlanWalk(TempHome):
    """Every mode, every starting state, every failure."""

    def facts(self, world, at_login, live_only=False, keep_bar=False, desk_wanted=False, bar_wanted=True):
        return H.Facts(menu_running=world.menu_running, menu_drawn=world.menu_running and world.menu_shown,
                       menu_answers=world.menu_running and not (world.menu_hung or world.silent),
                       crashes=world.crash_count,
                       at_login=at_login, live_only=live_only, keep_bar=keep_bar, keep_dock=False,
                       desk_wanted=desk_wanted, bar_wanted=bar_wanted)

    def go(self, start, want, behaviour=None, fail_at=None, **fact_args):
        name, world_args, live, at_login = start
        args = dict(world_args)
        args.update(behaviour or {})
        world = World(fail_at=fail_at, **args)
        self.hung_start = bool(args.get("menu_hung"))
        for path in (H.saved_path(self.env), H.live_path(self.env)):
            if os.path.exists(path):
                os.remove(path)
        H.write_saved(H.MODE_MENU if at_login or (live and live[0] == H.MODE_MENU) else H.MODE_DESKTOP, self.env)
        saved_before = H.read_saved(self.env)
        if live:
            H.update_live(self.env, mode=live[0], menu=live[1], covering=live[2])
        now = H.Now(mode=live[0] if live and live[0] else saved_before, menu=live[1] if live else H.MENU_OFF,
                    covering=live[2] if live else False, bar_up=world.bar)
        facts = self.facts(world, at_login, **fact_args)
        steps = H.plan(now, want, facts)
        ok = H.run(steps, WorldIO(world), self.env, clock=world.time)
        return world, steps, ok, saved_before, facts

    def check(self, label, world, steps, ok, saved_before, facts, want, dark_limit=True, must_show=True):
        for step in H.flatten(steps):
            self.assertIn(step.action, H.STEPS, label)
            self.assertNotIn("reload", (step.action + " " + step.arg).lower(), label)
        self.assertFalse(world.blocked_forever, label + ": waited with no limit on a hung menu")
        if not must_show:
            pass
        elif facts.bar_wanted:
            self.assertTrue(world.on_screen(), label + ": neither a bar nor a menu on screen")
        else:
            # The owner turned the bar off: the desktop shows its dock (not covered) or the menu covers.
            live = H.read_live(self.env)
            self.assertTrue(world.on_screen() or not live.covering, label)
        if dark_limit:
            self.assertLessEqual(world.dark, H.GRACE_S + 0.1, label + ": dark for %.2f s" % world.dark)
        live = H.read_live(self.env)
        saved = H.read_saved(self.env)
        reached = ok and live.mode == want
        if ok and want == H.MODE_DESKTOP and not reached:
            # the bar could not start: the menu is kept (or brought back) and no mode changes
            self.assertIn(("start_bar", H.GRACE_S), world.calls, label)
            self.assertFalse(world.bar, label)
            self.assertTrue(world.menu_running and world.menu_shown, label)
            self.assertEqual(saved, saved_before, label)
        elif ok and not reached:
            # the only plan that succeeds without reaching the menu is the fallback of 9.5: the desktop in the
            # live state, the notice, and a saved mode that is never "desktop" because of it
            self.assertEqual(want, H.MODE_MENU, label)
            self.assertEqual(world.notices[-1:], [H.NOTICE], label)
            self.assertEqual(live.mode, H.MODE_DESKTOP, label)
            self.assertEqual(saved, saved_before if facts.live_only else H.MODE_MENU, label)
            if facts.crashes >= H.CRASH_LIMIT or self.hung_start:
                # a crashed menu, or one that hangs while it covers the screen: the saved mode is never touched
                self.assertEqual(saved, saved_before, label)
        if reached:
            self.assertEqual(saved, saved_before if facts.live_only else want, label)
            if want == H.MODE_MENU:
                self.assertTrue(world.menu_running and world.menu_shown, label)
                self.assertTrue(live.covering, label)
                self.assertEqual(world.bar, facts.keep_bar, label)
                self.assertFalse(world.desk, label)
            else:
                self.assertTrue(world.bar or not facts.bar_wanted, label)
                self.assertFalse(world.menu_shown, label)
                self.assertFalse(live.covering, label)
                self.assertEqual(world.desk, facts.desk_wanted, label)
        if live.covering:
            # covering is only ever marked over a drawn menu in game-menu mode
            self.assertTrue(world.menu_running and world.menu_shown, label)
            self.assertEqual(live.mode, H.MODE_MENU, label)

    def test_every_start_mode_and_behaviour(self):
        for start in STARTS:
            for want in H.MODES:
                for bname, behaviour in BEHAVIOURS:
                    for live_only in (False, True):
                        for desk_wanted in (False, True):
                            label = "%s -> %s, %s, live_only=%s, desk=%s" % (start[0], want, bname, live_only,
                                                                             desk_wanted)
                            world, steps, ok, saved_before, facts = self.go(
                                start, want, behaviour, live_only=live_only, desk_wanted=desk_wanted)
                            # With the bar broken, the wait for a menu has no other cover: only the end is
                            # checked. A crashed or hung menu with a broken bar leaves nothing to show.
                            menu_lost = facts.crashes >= H.CRASH_LIMIT or start[1].get("menu_hung", False)
                            self.check(label, world, steps, ok, saved_before, facts, want,
                                       dark_limit=bname != "bar broken",
                                       must_show=not (bname == "bar broken" and want == H.MODE_MENU and menu_lost))

    def test_every_single_failure(self):
        for start in STARTS:
            for want in H.MODES:
                for bname, behaviour in BEHAVIOURS[:3]:
                    k = 0
                    while True:
                        label = "%s -> %s, %s, call %d fails" % (start[0], want, bname, k)
                        world, steps, ok, saved_before, facts = self.go(start, want, behaviour, fail_at=k,
                                                                        desk_wanted=True)
                        if world.injected is None:
                            break            # every call of this path has been made to fail once
                        if ok and H.read_live(self.env).mode != want:
                            # a recovered failure that did not reach the wanted mode: the fallback of 9.5, or
                            # the menu kept because the bar could not start
                            if want == H.MODE_MENU:
                                self.assertEqual(H.read_live(self.env).mode, H.MODE_DESKTOP, label)
                            else:
                                self.assertEqual(world.injected, "start_bar", label)
                        # A failed bar start leaves only the menu to wait for, however long it takes.
                        self.check(label, world, steps, ok, saved_before, facts, want,
                                   dark_limit=world.injected != "start_bar" or behaviour == {})
                        k += 1
                    self.assertGreater(k, 0)

    def test_owner_without_a_bar(self):
        for start in STARTS:
            for want in H.MODES:
                world, steps, ok, saved_before, facts = self.go(start, want, bar_wanted=False)
                self.check("%s -> %s, no bar" % (start[0], want), world, steps, ok, saved_before, facts, want,
                           dark_limit=False)
                self.assertNotIn(H.STEP_START_BAR, [s.action for s in H.flatten(steps)])

    def test_kept_bar_stays_up_in_the_menu(self):
        world, steps, ok, saved_before, facts = self.go(STARTS[0], H.MODE_MENU, keep_bar=True)
        self.assertTrue(ok)
        self.assertTrue(world.bar)
        self.assertNotIn(H.STEP_STOP_BAR, [s.action for s in steps])

    def test_order_to_the_menu(self):
        world, steps, ok, _, _ = self.go(STARTS[0], H.MODE_MENU)
        self.assertTrue(ok)
        actions = [s.action for s in steps]
        self.assertEqual(actions, [H.STEP_SAVE_MODE, H.STEP_LIVE_MODE, H.STEP_START_MENU, H.STEP_SHOW_MENU,
                                   H.STEP_COVER, H.STEP_STOP_BAR, H.STEP_STOP_DESK])
        show = steps[3]
        self.assertEqual((show.arg, show.timeout_s), ("show wait", 0.0))      # no limit away from login
        # covering only after the first drawn frame, the bar stopped only after that
        names = [c[0] for c in world.calls]
        self.assertLess(names.index("ask_menu"), names.index("stop_bar"))

    def test_order_to_the_desktop(self):
        world, steps, ok, _, _ = self.go(STARTS[3], H.MODE_DESKTOP, desk_wanted=True)
        self.assertTrue(ok)
        self.assertEqual([s.action for s in steps],
                         [H.STEP_START_BAR, H.STEP_SAVE_MODE, H.STEP_LIVE_MODE, H.STEP_UNCOVER, H.STEP_LEAVE_MENU,
                          H.STEP_START_DESK])
        self.assertEqual(steps[0].timeout_s, H.GRACE_S)
        leave = steps[4]
        self.assertEqual((leave.arg, leave.timeout_s), ("leave", H.ANSWER_S))
        self.assertEqual(leave.on_fail[0].action, H.STEP_STOP_MENU)
        self.assertLess(world.calls.index(("start_bar", H.GRACE_S)),
                        [c[0] for c in world.calls].index("ask_menu"))

    def test_menu_that_stops_answering_on_leave_is_stopped(self):
        start = ("menu covering", dict(menu_running=True, menu_shown=True), (H.MODE_MENU, H.MENU_SHOWN, True), False)
        name, args, live, at_login = start
        world = World(**args)
        H.update_live(self.env, mode=H.MODE_MENU, menu=H.MENU_SHOWN, covering=True)
        facts = self.facts(world, False)
        steps = H.plan(H.Now(H.MODE_MENU, H.MENU_SHOWN, True, False), H.MODE_DESKTOP, facts)
        world.menu_hung = True          # it hangs after answering the ping
        ok = H.run(steps, WorldIO(world), self.env, clock=world.time)
        self.assertTrue(ok)                             # recovered by its on_fail: the desktop was reached
        self.assertEqual(H.read_live(self.env), H.Live(H.MODE_DESKTOP, H.MENU_OFF, False))
        self.assertTrue(world.bar)
        self.assertFalse(world.menu_running)
        self.assertIn(("ask_menu", "leave", H.ANSWER_S), world.calls)
        self.assertIn(("service", "stop", H.MENU_UNIT, H.STOP_S), world.calls)
        self.assertLessEqual(world.clock, 5.0)          # 12.2: the desktop is up within 5 s

    def test_hung_menu_gives_the_desktop_without_waiting_on_it(self):
        world, steps, ok, saved_before, _ = self.go(STARTS[-1], H.MODE_DESKTOP)
        self.assertTrue(ok)
        self.assertTrue(world.bar)
        self.assertFalse(world.menu_running)
        self.assertNotIn("ask_menu", [c[0] for c in world.calls])
        self.assertEqual(world.dark, 0.0)
        # asking for the menu while it hangs: the desktop, the notice, and the saved mode kept
        world, steps, ok, saved_before, _ = self.go(STARTS[-1], H.MODE_MENU)
        self.assertTrue(world.bar)
        self.assertEqual(world.notices, [H.NOTICE])
        self.assertEqual(H.read_saved(self.env), saved_before)
        self.assertEqual(H.read_live(self.env).mode, H.MODE_DESKTOP)

    def test_crash_fallback_keeps_the_saved_mode(self):
        # 9.5: OnFailure runs `moonmirror home desktop --live`
        world, steps, ok, saved_before, _ = self.go(STARTS[8], H.MODE_DESKTOP, live_only=True)
        self.assertTrue(ok)
        self.assertEqual(saved_before, H.MODE_MENU)
        self.assertEqual(H.read_saved(self.env), H.MODE_MENU)
        self.assertEqual(H.read_live(self.env), H.Live(H.MODE_DESKTOP, H.MENU_OFF, False))
        self.assertTrue(world.bar)
        self.assertEqual(world.notices, ["The game menu could not start. You are on the desktop."])
        self.assertNotIn(H.STEP_SAVE_MODE, [s.action for s in H.flatten(steps)])
        # and asking for the menu again while it has just crashed gives the same, never a fourth start
        world, steps, ok, _, _ = self.go(STARTS[8], H.MODE_MENU)
        self.assertNotIn(("service", "start", H.MENU_UNIT, 0.0), world.calls)
        self.assertEqual(world.notices, [H.NOTICE])
        self.assertEqual(H.read_saved(self.env), H.MODE_MENU)

    def test_login_menu_draws_in_time_bar_never_appears(self):
        world, steps, ok, _, _ = self.go(STARTS[6], H.MODE_MENU, dict(start_delay=1.5, draw_delay=2.0))
        self.assertTrue(ok)
        self.assertIsNone(world.bar_started_at)
        self.assertNotIn("start_bar", [c[0] for c in world.calls])
        self.assertTrue(H.read_live(self.env).covering)

    def test_slow_login_bar_at_4_s_then_menu_takes_over(self):
        # 12.2: the bar appears after 4 s, the menu takes over later, the mode is still "menu"
        world, steps, ok, _, _ = self.go(STARTS[6], H.MODE_MENU, dict(start_delay=3.0, draw_delay=6.0))
        self.assertTrue(ok)
        self.assertAlmostEqual(world.bar_started_at, H.GRACE_S, places=3)   # one clock from the menu's start
        self.assertLessEqual(world.dark, H.GRACE_S + 0.1)
        self.assertEqual(H.read_live(self.env), H.Live(H.MODE_MENU, H.MENU_SHOWN, True))
        self.assertFalse(world.bar)
        self.assertEqual(world.notices, [])
        self.assertEqual(H.read_saved(self.env), H.MODE_MENU)
        # a slow start is not a failure: the later waits have no limit
        later = [c for c in world.calls if c[0] in ("service", "ask_menu") and c[1] in ("start", "show wait")]
        self.assertEqual(later[-1][-1], 0.0)

    def test_grace_counts_from_the_start_not_per_step(self):
        steps = (H.Step(H.STEP_START_MENU, timeout_s=4.0), H.Step(H.STEP_SHOW_MENU, "show wait", 4.0))
        world = World(start_delay=3.0, draw_delay=0.5)
        self.assertTrue(H.run(steps, WorldIO(world), self.env, clock=world.time))
        self.assertAlmostEqual(world.calls[-1][-1], 1.0, places=3)
        # a grace already spent fails the step at once
        world = World(start_delay=3.9, draw_delay=0.5)
        clock = iter([0.0, 4.5])
        self.assertFalse(H.run(steps, WorldIO(world), self.env, clock=lambda: next(clock)))
        self.assertEqual([c[0] for c in world.calls], ["service"])

    def test_on_fail_replaces_the_rest_and_empty_on_fail_goes_on(self):
        world = World(bar=True)
        steps = (H.Step(H.STEP_SHOW_MENU, "show wait", 0.0, on_fail=(H.Step(H.STEP_NOTICE, "x"),)),
                 H.Step(H.STEP_STOP_BAR))
        self.assertTrue(H.run(steps, WorldIO(world), self.env, clock=world.time))    # recovered by on_fail
        self.assertEqual(world.notices, ["x"])
        self.assertTrue(world.bar)                     # the rest of the plan did not run
        world = World(bar=True, fail_at=1)             # the on_fail branch fails too
        self.assertFalse(H.run(steps, WorldIO(world), self.env, clock=world.time))
        self.assertTrue(world.bar)
        world = World(bar=True, fail_at=0)
        steps = (H.Step(H.STEP_STOP_DESK), H.Step(H.STEP_NOTICE, "y"))
        self.assertFalse(H.run(steps, WorldIO(world), self.env, clock=world.time))
        self.assertEqual(world.notices, ["y"])

    def test_unknown_step_and_raising_io_fail_softly(self):
        class Boom(WorldIO):
            def stop_bar(self):
                raise RuntimeError("broken")
        world = World(bar=True)
        steps = (H.Step("reload-everything"), H.Step(H.STEP_STOP_BAR), H.Step(H.STEP_NOTICE, "z"))
        self.assertFalse(H.run(steps, Boom(world), self.env, clock=world.time))
        self.assertEqual(world.notices, ["z"])

    def test_starting_menu_that_does_not_answer_yet_is_not_hung(self):
        # 9.5: a slow first start is not a failure. Desktop mode, the menu started for a pad and still loading
        start = STARTS[9]
        self.assertTrue(start[1].get("silent"))
        world, steps, ok, saved_before, facts = self.go(start, H.MODE_MENU)
        self.assertFalse(facts.menu_answers)
        self.assertTrue(ok)
        self.assertNotIn(H.STEP_STOP_MENU, [s.action for s in H.flatten(steps)])
        self.assertNotIn(("service", "stop", H.MENU_UNIT, H.STOP_S), world.calls)
        self.assertEqual(world.notices, [])
        self.assertEqual(H.read_live(self.env), H.Live(H.MODE_MENU, H.MENU_SHOWN, True))
        self.assertEqual(H.read_saved(self.env), H.MODE_MENU)
        self.assertIn(("ask_menu", H.REQUEST_SHOW_WAIT, 0.0), world.calls)      # waited with no short clock
        # and to the desktop it is asked to leave, never stopped
        world, steps, ok, saved_before, facts = self.go(start, H.MODE_DESKTOP)
        self.assertTrue(ok)
        self.assertNotIn(H.STEP_STOP_MENU, [s.action for s in H.flatten(steps)])
        self.assertTrue(world.menu_running)
        # the same silence while the menu covers the screen is a hang (STARTS[-1])
        covering = H.Now(H.MODE_MENU, H.MENU_SHOWN, True, False)
        for want in H.MODES:
            self.assertIn(H.STEP_STOP_MENU, [s.action for s in H.plan(covering, want, facts)], want)

    def test_frozen_menu_gives_the_desktop_within_5_s(self):
        # 12.2: a frozen covering menu that catches the stop signal; SUPER + SHIFT + H. The 3 s ping, the bar,
        # then a stop that may not wait for the unit's own stop timeout (90 s by default)
        world = World(menu_running=True, menu_shown=True, menu_hung=True, stop_delay=90.0)
        H.write_saved(H.MODE_MENU, self.env)
        H.update_live(self.env, mode=H.MODE_MENU, menu=H.MENU_SHOWN, covering=True)
        code = H.main(["toggle"], io=WorldIO(world), environ=self.env, eff=LOOK)
        self.assertEqual(code, 0)
        self.assertTrue(world.bar)
        self.assertFalse(world.menu_running)
        self.assertIn(("service", "stop", H.MENU_UNIT, H.STOP_S), world.calls)
        self.assertLessEqual(world.clock, 5.0)
        self.assertEqual(H.read_live(self.env), H.Live(H.MODE_DESKTOP, H.MENU_OFF, False))

    def test_bad_mode(self):
        facts = self.facts(World(), False)
        with self.assertRaises(ValueError):
            H.plan(H.Now(None, H.MENU_OFF, False, True), "toggle", facts)


class Numbers(unittest.TestCase):
    """The design's numbers themselves, so they cannot drift while every other check compares with them."""

    def test_design_numbers(self):
        self.assertEqual(H.GRACE_S, 4.0)            # D11, 9.4, 12.2: the bar appears after 4 s
        self.assertEqual(H.ANSWER_S, 3.0)           # 9.5: no answer within 3 s
        self.assertEqual(H.CRASH_LIMIT, 3)          # 9.5: 3 crashes in 60 s
        self.assertEqual(H.CRASH_WINDOW_S, 60)
        self.assertEqual(H.NOTICE, "The game menu could not start. You are on the desktop.")
        self.assertEqual(H.MENU_UNIT, "yutu-terrace.service")
        # 12.2: a frozen menu is gone within 5 s: the ping, the stop's limit and room for the bar's start
        self.assertGreater(H.STOP_S, 0.0)
        self.assertLessEqual(H.ANSWER_S + H.STOP_S, 4.0)


class NoReload(unittest.TestCase):
    def test_no_step_reloads(self):
        self.assertEqual(len(H.STEPS), 13)
        for action in H.STEPS:
            self.assertNotIn("reload", action)

    def test_real_io_runs_argument_lists_only_and_never_reloads(self):
        calls = []
        spawned = []

        def fake_run(argv, timeout_s=0.0):
            calls.append(argv)
            if argv[0] == "pgrep":
                return 1, ""
            return 0, ""

        io = H.SystemIO(run=fake_run, spawn=lambda argv: spawned.append(argv) or True,
                        environ={"HOME": "/nonexistent"}, clock=lambda: 100.0)
        io.service("start", H.MENU_UNIT, 4.0)
        io.service("stop", H.MENU_UNIT)
        io.service("is-active", H.MENU_UNIT)
        io.crashes(H.MENU_UNIT)
        io.start_bar(H.GRACE_S)
        io.stop_bar()
        io.desk(True)
        io.desk(False)
        io.notice(H.NOTICE)
        io.bar_up()
        self.assertIsNone(io.ask_menu("ping", 1.0))          # no runtime folder: no socket
        for argv in calls + spawned:
            self.assertIsInstance(argv, list)
            self.assertTrue(all(isinstance(a, str) for a in argv))
            self.assertNotIn("hyprctl", argv)
            self.assertFalse([a for a in argv if "reload" in a])
        self.assertIn(["systemctl", "--user", "start", "yutu-terrace.service"], calls)
        self.assertIn(["systemctl", "--user", "start", "moonmirror-desk.service"], calls)
        self.assertIn(["notify-send", "-a", "Game menu", "--", H.NOTICE], calls)
        self.assertEqual(spawned, [["waybar"]])

    def test_source_has_no_shell(self):
        with open(HOME_PY, encoding="utf-8") as f:
            text = f.read()
        for word in ("shell=True", "os.system", "eval(", "exec(", "hyprctl", "os.popen"):
            self.assertNotIn(word, text)

    def test_service_refuses_odd_verbs_and_units(self):
        calls = []
        io = H.SystemIO(run=lambda argv, t=0.0: calls.append(argv) or (0, ""), environ={})
        self.assertFalse(io.service("daemon-reload", H.MENU_UNIT))
        self.assertFalse(io.service("reload", H.MENU_UNIT))
        self.assertFalse(io.service("start", "-H.service"))
        self.assertFalse(io.service("start", "../x.service"))
        self.assertFalse(io.service("start", "yutu-terrace.service; true"))
        self.assertEqual(calls, [])

    def test_stop_bar_waits_for_it_to_go(self):
        calls = []
        io = H.SystemIO(run=lambda argv, t=0.0: calls.append(argv) or (0, ""), environ={})
        self.assertTrue(io.stop_bar())
        self.assertEqual(calls, [["pkill", "-x", "waybar"], ["pidwait", "-x", "waybar"]])
        calls[:] = []
        io = H.SystemIO(run=lambda argv, t=0.0: calls.append(argv) or (1, ""), environ={})
        self.assertTrue(io.stop_bar())                      # there was none
        self.assertEqual(calls, [["pkill", "-x", "waybar"]])

    def test_stop_that_outlasts_its_limit_kills_the_unit(self):
        calls = []

        def fake_run(argv, timeout_s=0.0):
            calls.append((argv, timeout_s))
            return (124, "") if argv[2] in ("stop", "start") else (0, "")
        io = H.SystemIO(run=fake_run, environ={})
        self.assertTrue(io.service("stop", H.MENU_UNIT, H.STOP_S))
        self.assertEqual(calls, [(["systemctl", "--user", "stop", H.MENU_UNIT], H.STOP_S),
                                 (["systemctl", "--user", "kill", "--signal=SIGKILL", H.MENU_UNIT], H.ANSWER_S)])
        calls[:] = []
        self.assertFalse(io.service("start", H.MENU_UNIT, 4.0))       # a slow start is never killed
        self.assertEqual(len(calls), 1)

    def test_bar_outlives_a_one_shot_unit(self):
        # 9.5, 10.1: the fallback unit is a one-shot; a plain child would die with its control group
        for invocation, which_code, want_run, want_spawn in (
                ("0123abcd", 0, True, False), ("", 0, False, True), ("0123abcd", 127, True, True)):
            calls, spawned = [], []

            def fake_run(argv, timeout_s=0.0, which_code=which_code):
                calls.append(argv)
                if argv[0] == "pgrep":
                    return 1, ""
                if argv[0] == "systemd-run":
                    return which_code, ""
                return 0, ""
            env = {"INVOCATION_ID": invocation} if invocation else {}
            io = H.SystemIO(run=fake_run, spawn=lambda a: spawned.append(a) or True, environ=env)
            self.assertTrue(io.start_bar(H.GRACE_S), invocation)
            ran = [a for a in calls if a[0] == "systemd-run"]
            self.assertEqual(ran, [list(H.BAR_UNIT_ARGV)] if want_run else [], invocation)
            self.assertEqual(spawned, [["waybar"]] if want_spawn else [], invocation)
        self.assertEqual(H.BAR_UNIT_ARGV[:2], ("systemd-run", "--user"))
        self.assertEqual(H.BAR_UNIT_ARGV[-2:], ("--", "waybar"))
        # a failing transient start is a failed bar start, not a bar that dies with the unit
        io = H.SystemIO(run=lambda argv, t=0.0: (1, ""), spawn=lambda a: self.fail("spawned"),
                        environ={"INVOCATION_ID": "x"})
        self.assertFalse(io.start_bar(H.GRACE_S))

    def test_start_bar_never_starts_a_second_one(self):
        spawned = []
        io = H.SystemIO(run=lambda argv, t=0.0: (0, ""), spawn=lambda a: spawned.append(a) or True, environ={})
        self.assertTrue(io.start_bar(H.GRACE_S))
        self.assertEqual(spawned, [])

    def test_crash_count(self):
        def io_for(text, code=0):
            return H.SystemIO(run=lambda argv, t=0.0: (code, text), environ={}, clock=lambda: 1000.0)
        now_us = 1000 * 1000000
        failed = "ActiveState=failed\nStateChangeTimestampMonotonic=%d\n"
        self.assertEqual(io_for(failed % (now_us - 10 * 1000000)).crashes(H.MENU_UNIT), H.CRASH_LIMIT)
        self.assertEqual(io_for(failed % (now_us - 61 * 1000000)).crashes(H.MENU_UNIT), 0)
        self.assertEqual(io_for("ActiveState=active\nStateChangeTimestampMonotonic=5\n").crashes(H.MENU_UNIT), 0)
        self.assertEqual(io_for("ActiveState=failed\nStateChangeTimestampMonotonic=x\n").crashes(H.MENU_UNIT), 0)
        self.assertEqual(io_for(failed % now_us, code=1).crashes(H.MENU_UNIT), 0)
        self.assertEqual(io_for("\x00" * 5000).crashes(H.MENU_UNIT), 0)

    def test_only_an_old_failure_is_cleared(self):
        shown = "ActiveState=%s\nStateChangeTimestampMonotonic=%d\n"
        for state, age, code, want in (("failed", 61, 0, True), ("failed", 59, 0, False), ("active", 61, 0, False),
                                       ("activating", 61, 0, False), ("inactive", 61, 0, False),
                                       ("failed", -5, 0, False), ("failed", 61, 1, False)):
            calls = []

            def fake_run(argv, timeout_s=0.0, text=shown % (state, (1000 - age) * 1000000), code=code):
                calls.append(argv)
                return code, text
            io = H.SystemIO(run=fake_run, environ={}, clock=lambda: 1000.0)
            io.crashes(H.MENU_UNIT)
            io.clear_old_failure(H.MENU_UNIT)
            self.assertEqual(["systemctl", "--user", "reset-failed", H.MENU_UNIT] in calls, want, (state, age, code))
            self.assertEqual(len(calls), 2 if want else 1)     # nothing more is run for an ordinary start


class SocketReading(unittest.TestCase):
    def pair(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        return a, b

    def test_wait_for_open_layer(self):
        a, b = self.pair()
        b.sendall(b"openlayer>>other\nactivelayout>>x\nopenlayer>>yutu-bar\n")
        self.assertTrue(H.wait_for_line(a, ["openlayer>>waybar", "openlayer>>yutu-bar"], 1.0))

    def test_wait_times_out_and_stops_on_close(self):
        a, b = self.pair()
        b.sendall(b"openlayer>>other\n")
        self.assertFalse(H.wait_for_line(a, ["openlayer>>yutu-bar"], 0.02))
        b.close()
        self.assertFalse(H.wait_for_line(a, ["openlayer>>yutu-bar"], 1.0))

    def start_bar_with(self, event, **kw):
        """SystemIO.start_bar() with a real event socket pair on which only `event` arrives: (result, seconds).
        The bar's process never counts as running, so only the event can end the wait well."""
        a, b = self.pair()
        b.sendall(b"openlayer>>notifications\n" + event + b"\n")
        io = H.SystemIO(run=lambda argv, t=0.0: (1, ""), spawn=lambda argv: True, environ={}, **kw)
        with mock.patch.object(io, "_events", return_value=a):
            began = time.monotonic()
            return io.start_bar(0.3), time.monotonic() - began

    def test_start_bar_ends_its_wait_at_the_bars_own_layer(self):
        for event in (b"openlayer>>yutu-bar", b"openlayer>>waybar"):         # the second: a bar without a name
            up, took = self.start_bar_with(event)
            self.assertTrue(up, event)
            self.assertLess(took, 0.25, event)                             # not the whole time limit
        self.assertFalse(self.start_bar_with(b"openlayer>>yutu-dock")[0])  # a dock is no bar

    def test_start_bar_with_the_bar_off_waits_for_the_looks_dock(self):
        eff = {"bar": {"enabled": False}, "dock": {"enabled": True}}
        self.assertTrue(self.start_bar_with(b"openlayer>>yutu-dock", layers=H.bar_layers(eff))[0])
        for both in ({}, {"bar": {"enabled": True}, "dock": {"enabled": True}}):
            self.assertEqual(H.bar_layers(both), H.BAR_NAMESPACES)

    def test_a_switch_waits_for_the_layer_its_look_opens(self):
        eff = {"bar": {"enabled": False}, "dock": {"enabled": True}}
        env = {"HOME": "/nonexistent"}
        for call in (lambda: H.main(["desktop"], environ=env, eff=eff), lambda: H.login_start(eff, environ=env)):
            with mock.patch.object(H, "SystemIO") as made, mock.patch.object(H, "gather", return_value=(None, None)), \
                    mock.patch.object(H, "_switch", return_value=True):
                call()
            self.assertEqual(made.call_args[1]["layers"], ("yutu-dock",))

    def test_the_layer_names_are_the_ones_the_look_writes(self):
        from moonmirror import look as L
        from moonmirror import render as R
        for bar, dock in ((True, False), (True, True), (False, True)):
            look = L.defaults()
            look["bar"]["enabled"], look["dock"]["enabled"] = bar, dock
            text = R.render(look).files["waybar/config.jsonc"]
            names = [b["name"] for b in json.loads(text.split("\n", 1)[1])]
            self.assertTrue(set(names) & set(H.bar_layers(look)), (bar, dock, names))
            if bar:
                self.assertEqual(names[0], H.BAR_NAMESPACES[0])

    def test_reply_line_is_capped(self):
        a, b = self.pair()
        b.sendall(b"drawn\nextra")
        self.assertEqual(H._read_line(a, 1.0, 64), "drawn")
        a, b = self.pair()
        b.sendall(b"x" * 200)
        self.assertIsNone(H._read_line(a, 0.05, 64))


class StateFiles(TempHome):
    def test_saved_round_trip_and_place(self):
        path = H.write_saved(H.MODE_MENU, self.env)
        self.assertEqual(path, os.path.join(self.env["HOME"], ".local", "state", "yutu", "home.json"))
        self.assertEqual(H.read_saved(self.env), "menu")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"mode": "menu"})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        H.write_saved(H.MODE_DESKTOP, self.env)
        self.assertEqual(H.read_saved(self.env), "desktop")
        self.assertEqual(sorted(os.listdir(os.path.dirname(path))), ["home.json"])   # no temp file left

    def test_bad_mode_is_refused_and_writes_nothing(self):
        for mode in ("toggle", "", None, "MENU", 1):
            with self.assertRaises(ValueError):
                H.write_saved(mode, self.env)
        self.assertEqual(self.all_files(), [])

    def test_saved_write_is_atomic(self):
        path = H.write_saved(H.MODE_MENU, self.env)
        with mock.patch.object(H.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                H.write_saved(H.MODE_DESKTOP, self.env)
        self.assertEqual(H.read_saved(self.env), H.MODE_MENU)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["home.json"])

    def test_live_write_is_atomic_and_locked(self):
        H.update_live(self.env, mode=H.MODE_MENU, menu=H.MENU_SHOWN, covering=True)
        folder = os.path.dirname(H.live_path(self.env))
        with mock.patch.object(H.os, "fsync", side_effect=OSError("io error")):
            with self.assertRaises(OSError):
                H.update_live(self.env, covering=False)
        self.assertEqual(H.read_live(self.env), H.Live("menu", "shown", True))
        self.assertEqual(sorted(os.listdir(folder)), ["home.json", "home.lock"])
        self.assertEqual(stat.S_IMODE(os.stat(H.lock_path(self.env)).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(H.live_path(self.env)).st_mode), 0o600)

    def test_live_update_keeps_other_fields(self):
        self.assertEqual(H.update_live(self.env, mode=H.MODE_MENU), H.Live("menu", "off", False))
        self.assertEqual(H.update_live(self.env, menu=H.MENU_STARTING), H.Live("menu", "starting", False))
        self.assertEqual(H.update_live(self.env, covering=True), H.Live("menu", "starting", True))
        with open(H.live_path(self.env), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"mode": "menu", "menu": "starting", "covering": True})
        for bad in (dict(mode="x"), dict(menu="drawn"), dict(covering="yes")):
            with self.assertRaises(ValueError):
                H.update_live(self.env, **bad)

    def test_no_runtime_folder_means_no_live_state(self):
        env = {"HOME": self.env["HOME"]}
        self.assertIsNone(H.live_path(env))
        self.assertEqual(H.update_live(env, mode=H.MODE_MENU, covering=True), H.DEFAULT_LIVE)
        self.assertEqual(H.read_live(env), H.DEFAULT_LIVE)
        env["XDG_RUNTIME_DIR"] = "relative/run"
        self.assertIsNone(H.live_path(env))
        self.assertEqual(self.all_files(), [])

    def test_hostile_files_read_as_missing(self):
        path = H.live_path(self.env)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        good = json.dumps({"mode": "menu", "menu": "shown", "covering": True}).encode()
        cases = [b"", b"{", b"[1, 2]", b"\xff\xfe\x00garbage", b'{"mode": "menu", "covering": true' + b" " * 5000 + b"}",
                 b'{"mode": "MENU", "menu": "drawn", "covering": "yes"}', b'"menu"', b"null"]
        for raw in cases:
            with open(path, "wb") as f:
                f.write(raw)
            live = H.read_live(self.env)
            self.assertFalse(live.covering, raw[:20])
            self.assertIn(live.menu, H.MENU_STATES)
            self.assertIn(live.mode, (None,) + H.MODES)
        # a link is never followed, even to a good file
        os.remove(path)
        target = os.path.join(self.root, "elsewhere.json")
        with open(target, "wb") as f:
            f.write(good)
        os.symlink(target, path)
        self.assertEqual(H.read_live(self.env), H.DEFAULT_LIVE)
        os.remove(path)
        os.mkdir(path)                                  # a folder where the file should be
        self.assertEqual(H.read_live(self.env), H.DEFAULT_LIVE)
        saved = H.saved_path(self.env)
        os.makedirs(os.path.dirname(saved))
        with open(saved, "wb") as f:
            f.write(b'{"mode": "../menu"}')
        self.assertIsNone(H.read_saved(self.env))

    def test_no_home_folder(self):
        self.assertIsNone(H.saved_path({}))
        self.assertIsNone(H.read_saved({"HOME": "relative"}))
        with self.assertRaises(OSError):
            H.write_saved(H.MODE_MENU, {})


LOOK = {"bar": {"enabled": True}, "dock": {"enabled": False}, "wallpaper": {"kind": "image"},
        "widgets": {"show": []}, "home": {"menu_hides_bar": True, "menu_hides_dock": True}}


def look(**changes):
    out = json.loads(json.dumps(LOOK))
    for key, value in changes.items():
        group, name = key.split("__")
        out[group][name] = value
    return out


class PiecesTests(TempHome):
    def test_dock_shows_when_the_live_file_is_missing(self):
        self.assertFalse(os.path.exists(H.live_path(self.env)))
        live = H.read_live(self.env)
        for saved in (None, H.MODE_MENU, H.MODE_DESKTOP):
            self.assertTrue(H.pieces(LOOK, live, saved).dock, saved)
        path = H.live_path(self.env)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"\x00not json")
        self.assertTrue(H.pieces(LOOK, H.read_live(self.env), H.MODE_MENU).dock)
        self.assertTrue(H.pieces(LOOK, H.read_live({"HOME": "/nonexistent"}), H.MODE_MENU).dock)

    def test_desktop_mode(self):
        live = H.Live(H.MODE_DESKTOP, H.MENU_OFF, False)
        self.assertEqual(H.pieces(LOOK, live), H.Pieces(bar=True, dock=True, desk=False))
        self.assertEqual(H.pieces(look(wallpaper__kind="video"), live).desk, True)
        self.assertEqual(H.pieces(look(widgets__show=["clock"]), live).desk, True)
        # today's want_bar rule: bar or dock enabled
        self.assertFalse(H.pieces(look(bar__enabled=False), live).bar)
        self.assertTrue(H.pieces(look(bar__enabled=False, dock__enabled=True), live).bar)

    def test_menu_mode(self):
        covering = H.Live(H.MODE_MENU, H.MENU_SHOWN, True)
        hidden = H.Live(H.MODE_MENU, H.MENU_HIDDEN, False)
        video = look(wallpaper__kind="video")
        self.assertEqual(H.pieces(video, covering), H.Pieces(bar=False, dock=False, desk=False))
        self.assertEqual(H.pieces(video, hidden), H.Pieces(bar=False, dock=True, desk=False))
        self.assertTrue(H.pieces(look(home__menu_hides_bar=False), covering).bar)
        self.assertFalse(H.pieces(look(home__menu_hides_bar=False, bar__enabled=False), covering).bar)
        self.assertTrue(H.pieces(look(home__menu_hides_dock=False), covering).dock)
        flat = {"home.menu_hides_dock": False, "bar": {"enabled": True}}
        self.assertTrue(H.pieces(flat, covering).dock)

    def test_saved_mode_decides_when_live_mode_is_unknown(self):
        unknown = H.Live(None, H.MENU_OFF, False)
        self.assertFalse(H.pieces(LOOK, unknown, H.MODE_MENU).bar)
        self.assertTrue(H.pieces(LOOK, unknown, H.MODE_DESKTOP).bar)
        self.assertTrue(H.pieces(LOOK, unknown, None).bar)
        self.assertTrue(H.pieces({}, unknown).bar)       # a look that says nothing never leaves the screen bare

    def test_start_mode(self):
        self.assertEqual(H.start_mode("menu", None), "menu")
        self.assertEqual(H.start_mode("desktop", "menu"), "desktop")
        self.assertEqual(H.start_mode("last", "menu"), "menu")
        self.assertEqual(H.start_mode("last", "desktop"), "desktop")
        self.assertEqual(H.start_mode("last", None), "desktop")
        self.assertEqual(H.start_mode("bogus", "menu"), "desktop")
        self.assertEqual(H.start_in({"home": {"start_in": "last"}}), "last")
        self.assertEqual(H.start_in({"home": {"start_in": 7}}), "desktop")


class Command(TempHome):
    def call(self, argv, world, eff=None):
        out, err = _io.StringIO(), _io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = H.main(argv, io=WorldIO(world), environ=self.env, eff=LOOK if eff is None else eff)
        return code, out.getvalue(), err.getvalue()

    def test_toggle_both_ways(self):
        world = World(bar=True)
        code, _, _ = self.call(["toggle"], world)
        self.assertEqual(code, 0)
        self.assertEqual(H.read_saved(self.env), "menu")
        self.assertEqual(H.read_live(self.env), H.Live("menu", "shown", True))
        self.assertFalse(world.bar)
        code, _, _ = self.call(["toggle"], world)
        self.assertEqual(code, 0)
        self.assertEqual(H.read_saved(self.env), "desktop")
        self.assertEqual(H.read_live(self.env), H.Live("desktop", "hidden", False))
        self.assertTrue(world.bar)

    def test_a_menu_that_starts_again_while_the_bar_comes_up_does_not_stay_over_the_desktop(self):
        """The switch asked for in the pause after a crash: no menu runs when the facts are read. systemd starts it again
        during the start of the bar, while the mode still says "menu", so it shows itself."""
        class StartsAgain(WorldIO):
            def start_bar(self, timeout_s):
                self.w.menu_running = self.w.menu_shown = True
                H.update_live(environ, mode=None, menu=H.MENU_SHOWN, covering=True)
                return WorldIO.start_bar(self, timeout_s)
        environ = self.env
        for menu in (H.MENU_SHOWN, H.MENU_STARTING, H.MENU_OFF, H.MENU_HIDDEN):
            H.write_saved(H.MODE_MENU, self.env)
            H.update_live(self.env, mode=H.MODE_MENU, menu=menu, covering=menu == H.MENU_SHOWN)
            world = World()
            with redirect_stdout(_io.StringIO()), redirect_stderr(_io.StringIO()):
                code = H.main(["toggle"], io=StartsAgain(world), environ=self.env, eff=LOOK)
            self.assertEqual((code, world.bar, world.menu_shown), (0, True, False), menu)
            self.assertEqual(H.read_live(self.env), H.Live("desktop", "hidden", False), menu)

    def test_after_the_60_s_the_menu_starts_although_systemd_still_counts(self):
        """systemd refuses starts for 90 s, the switch for 60: in between, a person who asks gets the menu."""
        for age, code, reset in ((61, 0, True), (80, 0, True), (30, 1, False)):
            calls, notices = [], []

            def fake_run(argv, timeout_s=0.0, age=age):
                calls.append(argv[2] if argv[0] == "systemctl" and argv[-1] == H.MENU_UNIT else argv[0])
                if calls[-1] == "show":
                    return 0, "ActiveState=failed\nStateChangeTimestampMonotonic=%d\n" % ((1000 - age) * 1000000)
                if calls[-1] == "start":                      # the limit: refused until the count is cleared
                    return (0 if "reset-failed" in calls else 1), ""
                if calls[-1] == "notify-send":
                    notices.append(argv[-1])
                return (3 if calls[-1] == "is-active" else 0), ""
            H.write_saved(H.MODE_DESKTOP, self.env)
            H.update_live(self.env, mode=H.MODE_DESKTOP, menu=H.MENU_OFF, covering=False)
            io = H.SystemIO(run=fake_run, environ=self.env, clock=lambda: 1000.0)
            with mock.patch.object(io, "ask_menu", return_value=H.REPLY_DRAWN):
                self.assertEqual(H.main(["menu"], io=io, environ=self.env, eff=LOOK), code, age)
            self.assertEqual(("reset-failed" in calls, notices), (reset, [] if reset else [H.NOTICE]), age)
            self.assertEqual(H.read_live(self.env).mode, H.MODE_MENU if reset else H.MODE_DESKTOP, age)

    def test_a_bar_that_another_press_stops_meanwhile_is_started_again(self):
        """Two quick presses on the desktop: the second reads the facts while the bar is still up, then the first one,
        on its way to the menu, stops the bar."""
        class BarGoes(WorldIO):
            def ask_menu(self, line, timeout_s):
                if line == H.REQUEST_LEAVE:
                    self.w.bar = False
                return WorldIO.ask_menu(self, line, timeout_s)
        for running in (True, False):
            H.write_saved(H.MODE_MENU, self.env)
            H.update_live(self.env, mode=H.MODE_MENU, menu=H.MENU_HIDDEN if running else H.MENU_OFF, covering=False)
            world = World(bar=True, menu_running=running)
            self.assertEqual(H.main(["toggle"], io=BarGoes(world), environ=self.env, eff=LOOK), 0)
            self.assertEqual((world.bar, H.read_live(self.env).mode), (True, H.MODE_DESKTOP), running)
        world = World(bar=False, menu_running=True)          # a look without a bar gets none
        H.main(["desktop"], io=WorldIO(world), environ=self.env, eff=look(bar__enabled=False))
        self.assertFalse(world.bar)

    def test_the_desktop_with_no_menu_there_is_no_failure(self):
        H.update_live(self.env, mode=H.MODE_MENU, menu=H.MENU_SHOWN, covering=True)
        world = World()
        code, _, _ = self.call(["desktop"], world, eff=LOOK)
        self.assertEqual((code, world.bar, H.read_live(self.env).mode), (0, True, "desktop"))
        self.assertNotIn(("service", "stop", H.MENU_UNIT, H.STOP_S), world.calls)
        self.assertLess(world.clock, 1.0)               # refused at once: nothing is waited for

    def test_live_leaves_the_saved_mode(self):
        H.write_saved(H.MODE_MENU, self.env)
        world = World(crashes=H.CRASH_LIMIT)
        code, _, _ = self.call(["desktop", "--live"], world)
        self.assertEqual(code, 0)
        self.assertEqual(H.read_saved(self.env), "menu")
        self.assertEqual(H.read_live(self.env).mode, "desktop")
        self.assertEqual(world.notices, [H.NOTICE])

    def test_status_and_usage(self):
        H.write_saved(H.MODE_MENU, self.env)
        code, out, _ = self.call(["status"], World())
        self.assertEqual(code, 0)
        self.assertIn("saved mode: menu", out)
        for bad in ([], ["sideways"], ["menu", "desktop"], ["--live"]):
            code, _, err = self.call(bad, World())
            self.assertEqual(code, 2, bad)
            self.assertIn("usage", err)

    def test_login_start_follows_start_in(self):
        world = World()
        eff = look(home__start_in="menu")
        self.assertTrue(H.login_start(eff, io=WorldIO(world), environ=self.env))
        self.assertEqual(H.read_live(self.env).mode, "menu")
        last = [c for c in world.calls if c[0] == "ask_menu"][-1]
        self.assertEqual(last[1], "show wait")
        self.assertAlmostEqual(last[2], H.GRACE_S, places=1)        # the grace, counted from the menu's start
        world = World()
        self.assertTrue(H.login_start(LOOK, io=WorldIO(world), environ=self.env))   # default: desktop
        self.assertEqual(H.read_live(self.env).mode, "desktop")
        self.assertTrue(world.bar)


class Imports(unittest.TestCase):
    def test_imports_with_no_gtk(self):
        blocked = {"gi": None, "gi.repository": None, "cairo": None}
        with mock.patch.dict(sys.modules, blocked):
            for name in [m for m in sys.modules if m == "moonmirror.home"]:
                del sys.modules[name]
            before = set(sys.modules)
            module = importlib.import_module("moonmirror.home")
            new = set(sys.modules) - before
        self.assertTrue(hasattr(module, "plan"))
        self.assertEqual(sorted(m for m in new if m.startswith("moonmirror.")), ["moonmirror.home"])
        self.assertFalse([m for m in new if m.split(".")[0] in ("gi", "cairo")])

    def test_top_level_imports_are_standard_library(self):
        with open(HOME_PY, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        allowed = {"contextlib", "errno", "fcntl", "json", "os", "re", "shutil", "socket", "stat", "subprocess",
                   "sys", "tempfile", "time", "typing"}
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name, allowed)
            elif isinstance(node, ast.ImportFrom):
                self.fail("top-level from-import: %s" % node.module)


if __name__ == "__main__":
    unittest.main()
