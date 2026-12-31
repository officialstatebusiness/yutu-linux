#!/usr/bin/env python3
"""moonphase with a fake powerprofilesctl: phase names map to the right profile, missing profiles and a
stopped daemon give clear messages."""
import os
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "moonphase")

# The real tool's "list" layout: the current profile has "* ", the others two spaces.
LIST_ALL = """  performance:
    CpuDriver:\tamd_pstate
    PlatformDriver:\tplatform_profile
    Degraded:   no

* balanced:
    CpuDriver:\tamd_pstate
    PlatformDriver:\tplatform_profile

  power-saver:
    CpuDriver:\tamd_pstate
    PlatformDriver:\tplatform_profile
"""
LIST_NO_PERF = """* balanced:
    CpuDriver:\tintel_pstate

  power-saver:
    CpuDriver:\tintel_pstate
"""

FAKE = r'''#!/bin/sh
printf '%s\n' "$*" >> "$MP_LOG"
[ -f "$MP_DIR/down" ] && { echo "Failed to connect" >&2; exit 1; }
case "$1" in
  get) cat "$MP_DIR/current" ;;
  list) cat "$MP_DIR/list" ;;
  set) grep -q "^[* ] *$2:" "$MP_DIR/list" || { echo "no such profile" >&2; exit 1; }
       printf '%s\n' "$2" > "$MP_DIR/current" ;;
esac
'''


class MoonPhase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.bin = os.path.join(self.dir, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.dir, "log")
        path = os.path.join(self.bin, "powerprofilesctl")
        with open(path, "w") as f:
            f.write(FAKE)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.set_state("balanced", LIST_ALL)

    def tearDown(self):
        self.tmp.cleanup()

    def set_state(self, current, listing):
        with open(os.path.join(self.dir, "current"), "w") as f:
            f.write(current + "\n")
        with open(os.path.join(self.dir, "list"), "w") as f:
            f.write(listing)

    def current(self):
        with open(os.path.join(self.dir, "current")) as f:
            return f.read().strip()

    def run_mp(self, *args, path=None):
        env = dict(os.environ, PATH=path or (self.bin + ":/usr/bin:/bin"), MP_LOG=self.log, MP_DIR=self.dir,
                   NO_COLOR="1")
        return subprocess.run(["/bin/bash", SCRIPT] + list(args), capture_output=True, text=True, env=env,
                              stdin=subprocess.DEVNULL)

    def test_shows_the_current_phase(self):
        for args in ([], ["status"], ["get"]):
            r = self.run_mp(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "Moon phase: Half Moon (balanced)\n")

    def test_every_phase_word_maps_to_its_profile(self):
        cases = {("crescent",): "power-saver", ("Power-Saver",): "power-saver", ("half", "moon"): "balanced",
                 ("half-moon",): "balanced", ("BALANCED",): "balanced", ("gibbous",): "performance",
                 ("perf",): "performance"}
        for words, profile in cases.items():
            r = self.run_mp(*words)
            self.assertEqual(r.returncode, 0, (words, r.stderr))
            self.assertEqual(self.current(), profile, words)
        self.assertIn("Gibbous (performance)", self.run_mp("gibbous").stdout)

    def test_unknown_phase_names_the_phases_and_changes_nothing(self):
        r = self.run_mp("eclipse")
        self.assertEqual(r.returncode, 2)                     # a wrong word, like any other usage error
        self.assertIn("unknown phase: eclipse (use crescent, half or gibbous", r.stderr)
        self.assertEqual(self.current(), "balanced")

    def test_missing_performance_profile(self):
        self.set_state("balanced", LIST_NO_PERF)
        r = self.run_mp("list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("● Half Moon (balanced)", r.stdout)
        self.assertIn("○ Crescent (power saver)", r.stdout)
        self.assertIn("- performance (not available on this machine)", r.stdout)
        r = self.run_mp("gibbous")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Gibbous (performance) is not available on this machine", r.stderr)   # said before trying
        self.assertIn("moonphase list", r.stderr)
        self.assertNotIn("set performance", open(self.log).read())
        self.assertEqual(self.current(), "balanced")

    def test_list_with_all_profiles(self):
        self.set_state("performance", LIST_ALL)
        out = self.run_mp("list").stdout
        self.assertIn("● Gibbous (performance)", out)
        self.assertNotIn("not available", out)

    def test_daemon_not_running(self):
        open(os.path.join(self.dir, "down"), "w").close()
        for args in ([], ["list"]):
            r = self.run_mp(*args)
            self.assertEqual(r.returncode, 1)
            self.assertIn("power-profiles-daemon is not running", r.stderr)
            self.assertIn("dhp start silver-needle", r.stderr)

    def test_tool_missing(self):
        bare = os.path.join(self.dir, "bare")
        os.makedirs(bare)
        for tool in ("bash", "tr", "cat", "grep"):
            for d in ("/usr/bin", "/bin"):
                if os.path.exists(os.path.join(d, tool)) and not os.path.exists(os.path.join(bare, tool)):
                    os.symlink(os.path.join(d, tool), os.path.join(bare, tool))
        r = self.run_mp("half", path=bare)
        self.assertEqual(r.returncode, 1)
        self.assertIn("powerprofilesctl not found", r.stderr)
        r = self.run_mp("--help", path=bare)
        self.assertEqual(r.returncode, 0)
        self.assertIn("moonphase gibbous", r.stdout)


def listing(current, have=("performance", "balanced", "power-saver"), degraded="no"):
    """What `powerprofilesctl list` prints (performance first, the current one starred)."""
    out = []
    for p in ("performance", "balanced", "power-saver"):
        if p not in have:
            continue
        out.append("%s %s:" % ("*" if p == current else " ", p))
        out.append("    CpuDriver:\tamd_pstate")
        out.append("    PlatformDriver:\tplatform_profile")
        if p == "performance":
            out.append("    Degraded:   %s" % degraded)
        out.append("")
    return "\n".join(out)


# The fake reads the current profile from $PPD_STATE, the list from $PPD_LIST, and
# fails everything when $PPD_DOWN is set; `set` writes $PPD_STATE (or fails when $PPD_SET_FAIL is set).
FAKE_SETTABLE = r"""#!/bin/sh
printf '%s\n' "$*" >> "$PPD_LOG"
if [ -n "$PPD_DOWN" ]; then echo "Failed to connect to the daemon" >&2; exit 1; fi
case "$1" in
  get) cat "$PPD_STATE" ;;
  list) cat "$PPD_LIST" ;;
  set)
    if [ -n "$PPD_SET_FAIL" ]; then printf 'Traceback (most recent call last):\nGLib.Error: %s\n' "$PPD_SET_FAIL" >&2; exit 1; fi
    printf '%s\n' "$2" > "$PPD_STATE" ;;
esac
"""


class MoonPhaseHeldBack(unittest.TestCase):
    """Held back (on a lap, too hot), refused switches, and the daemon gone."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        fake = os.path.join(self.bin, "powerprofilesctl")
        with open(fake, "w") as f:
            f.write(FAKE_SETTABLE)
        os.chmod(fake, 0o755)
        self.state = os.path.join(self.tmp.name, "state")
        self.list = os.path.join(self.tmp.name, "list")
        self.log = os.path.join(self.tmp.name, "log")
        self.env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], PPD_STATE=self.state,
                        PPD_LIST=self.list, PPD_LOG=self.log, NO_COLOR="1")
        for k in ("PPD_DOWN", "PPD_SET_FAIL"):
            self.env.pop(k, None)
        self.machine("balanced")

    def machine(self, current, **kw):
        with open(self.state, "w") as f:
            f.write(current + "\n")
        with open(self.list, "w") as f:
            f.write(listing(current, **kw))

    def run_it(self, *args, **env):
        r = subprocess.run(["/bin/bash", SCRIPT] + list(args), env=dict(self.env, **env), capture_output=True,
                           text=True, timeout=30)
        return r.returncode, r.stdout, r.stderr

    def sets(self):
        try:
            with open(self.log) as f:
                return [line for line in f.read().splitlines() if line.startswith("set ")]
        except FileNotFoundError:
            return []

    def test_shows_the_current_phase(self):
        rc, out, err = self.run_it()
        self.assertEqual((rc, out, err), (0, "Moon phase: Half Moon (balanced)\n", ""))

    def test_every_way_of_naming_a_phase(self):
        for words, profile in ((["crescent"], "power-saver"), (["Half", "Moon"], "balanced"), (["half-moon"], "balanced"),
                               (["GIBBOUS"], "performance"), (["perf"], "performance")):
            rc, out, _ = self.run_it(*words)
            self.assertEqual(rc, 0, words)
            self.assertEqual(self.sets()[-1], "set " + profile, words)
            self.assertIn("Moon phase:", out)

    def test_an_unknown_phase_is_exit_2_and_changes_nothing(self):
        rc, out, err = self.run_it("full")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("unknown phase: full (use crescent, half or gibbous", err)
        self.assertEqual(self.sets(), [])

    def test_gibbous_on_a_machine_without_it_is_named_before_trying(self):
        self.machine("balanced", have=("balanced", "power-saver"))
        rc, _, err = self.run_it("gibbous")
        self.assertEqual(rc, 1)
        self.assertIn("Gibbous (performance) is not available on this machine", err)
        self.assertIn("It has: Crescent (power saver), Half Moon (balanced)", err)
        self.assertEqual(self.sets(), [])

    def test_a_failed_switch_gives_the_last_line_not_a_traceback(self):
        rc, _, err = self.run_it("crescent", PPD_SET_FAIL="not allowed")
        self.assertEqual(rc, 1)
        self.assertIn("could not switch to Crescent (power saver): GLib.Error: not allowed", err)
        self.assertNotIn("Traceback", err)

    def test_a_held_back_gibbous_says_why(self):
        for reason, words in (("lap-detected", "the laptop is on a lap"),
                              ("high-operating-temperature", "the computer is too hot"),
                              ("something-new", "something-new")):
            self.machine("performance", degraded="yes (%s)" % reason)
            rc, out, _ = self.run_it()
            self.assertEqual(rc, 0)
            self.assertIn("Moon phase: Gibbous (performance)", out)
            self.assertIn("Held back right now: %s" % words, out)
            rc, out, _ = self.run_it("list")
            self.assertIn("Gibbous (performance) - held back: %s" % words, out)

    def test_a_gibbous_at_full_speed_says_nothing_more(self):
        self.machine("performance")
        rc, out, _ = self.run_it("gibbous")
        self.assertEqual(rc, 0)
        self.assertNotIn("Held back", out)

    def test_list_marks_current_and_missing(self):
        self.machine("power-saver", have=("balanced", "power-saver"))
        rc, out, _ = self.run_it("list")
        self.assertEqual(rc, 0)
        self.assertIn("● Crescent (power saver)", out)
        self.assertIn("○ Half Moon (balanced)", out)
        self.assertIn("- performance (not available on this machine)", out)

    def test_a_daemon_that_is_down_is_named_everywhere(self):
        for args in ((), ("list",), ("gibbous",)):
            rc, out, err = self.run_it(*args, PPD_DOWN="1")
            self.assertEqual(rc, 1, args)
            self.assertIn("power-profiles-daemon is not running. Start it with: dhp start silver-needle", err)
            self.assertNotIn("Moon phase", out)

    def test_no_daemon_tool_at_all(self):
        bare = os.path.join(self.tmp.name, "bare")
        os.makedirs(bare)
        for tool in ("tr", "grep", "awk"):
            for d in ("/usr/bin", "/bin"):
                if os.path.exists(os.path.join(d, tool)):
                    os.symlink(os.path.join(d, tool), os.path.join(bare, tool))
                    break
        rc, _, err = self.run_it("half", PATH=bare)
        self.assertEqual(rc, 1)
        self.assertIn("powerprofilesctl not found", err)

    def test_help_needs_no_daemon(self):
        rc, out, _ = self.run_it("--help", PPD_DOWN="1")
        self.assertEqual(rc, 0)
        self.assertIn("choose a power profile by moon phase", out)


if __name__ == "__main__":
    unittest.main()
