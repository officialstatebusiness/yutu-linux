#!/usr/bin/env python3
"""yutu-install: every stop says why. A command that fails under set -e, anywhere in the script, ends it with
the failed step, its line and the command to go on; a stop that die() explained, a step the script handles
itself, and a normal end print nothing extra. Runs under /bin/bash with set -euo pipefail, as the installer
does, and uses nothing bash 3.2 (a Mac's /bin/bash) lacks."""
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
# Two checks depend on bash itself. A Mac's /bin/bash 3.2 gives the function's first line as LINENO in the ERR
# trap, and exits 0 after an unset name when an EXIT trap is set. The installer runs on Arch's bash 5 only.
BASH_MAJOR = int(subprocess.run(["/bin/bash", "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True,
                                text=True).stdout or 0)
NEEDS_NEW_BASH = unittest.skipIf(BASH_MAJOR < 4, "bash 3.2 reports this differently; Linux CI checks it")


def text():
    with open(INSTALL, encoding="utf-8") as f:
        return f.read()


def stop_block():
    """From the log() line to the EXIT trap: the helpers and the traps, as the installer sets them up."""
    t = text()
    start = t.index("\nlog()")
    end = t.index("trap 'exit 130' INT\n") + len("trap 'exit 130' INT\n")
    return t[start:end]


def run(body, target=""):
    script = "set -euo pipefail\nTARGET=%s\n%s\n%s\n" % (target, stop_block(), body)
    r = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=30)
    plain = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
    return r.returncode, plain


class Stops(unittest.TestCase):
    def test_a_failing_step_inside_a_function_is_named(self):
        rc, out = run('step() { log "copying"; cp /nonexistent/yutu-a /nonexistent/yutu-b; log "never"; }\n'
                      'step\nlog "not reached"\n', target="/mnt")
        self.assertEqual(rc, 1)
        self.assertIn("stopped early: this step failed (status 1) at line", out)
        self.assertIn("cp /nonexistent/yutu-a /nonexistent/yutu-b", out)
        self.assertIn("Nothing after that step was done.", out)
        self.assertIn("run again: sudo yutu-install --apply-only /mnt", out)
        self.assertNotIn("never", out)
        self.assertNotIn("not reached", out)

    def test_a_failing_assignment_at_the_top_is_named(self):
        rc, out = run('x="$(false)"\nlog "not reached"\n')
        self.assertEqual(rc, 1)
        self.assertIn("stopped early", out)
        self.assertIn("run again: sudo yutu-install\n", out + "\n")    # no target yet: the full install

    @NEEDS_NEW_BASH
    def test_the_line_is_the_failed_command_s_own(self):
        body = "f() {\n    true\n    false\n}\nf\n"
        rc, out = run(body)
        script_lines = ("set -euo pipefail\nTARGET=\n%s\n%s" % (stop_block(), body)).split("\n")
        line = int(re.search(r"at line (\d+)", out).group(1))
        self.assertEqual(script_lines[line - 1].strip(), "false")

    @NEEDS_NEW_BASH
    def test_a_stop_bash_makes_by_itself_points_at_its_own_line(self):
        rc, out = run('f() { echo "$no_such_name"; }\nf\n', target="/mnt")
        self.assertEqual(rc, 1)
        self.assertIn("no_such_name: unbound variable", out)              # bash's own line, just above
        self.assertIn("stopped early (status 1); the line above says where and why.", out)
        self.assertNotIn("line ?", out)
        self.assertIn("run again: sudo yutu-install --apply-only /mnt", out)

    def test_a_failure_the_script_handles_prints_nothing(self):
        rc, out = run('kb="$(false | cat)" || kb=""\n'
                      'if grep -q nothing /dev/null; then :; fi\n'
                      'v="$(set -e; false; echo x)" || v=""\n'
                      'log "done"\n')
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "[yutu] done")

    def test_die_is_not_explained_twice(self):
        rc, out = run('die "the package servers cannot be reached"\n', target="/mnt")
        self.assertEqual(rc, 1)
        self.assertIn("error: the package servers cannot be reached", out)
        self.assertNotIn("stopped early", out)

    def test_a_normal_end_and_exit_0_print_nothing_extra(self):
        self.assertEqual(run('log "all done"\n'), (0, "[yutu] all done\n"))
        self.assertEqual(run('exit 0\nlog "no"\n'), (0, ""))

    def test_ctrl_c_says_how_to_go_on(self):
        rc, out = run('kill -INT $$\nsleep 5\n', target="/mnt")
        self.assertEqual(rc, 130)
        self.assertIn("stopped (Ctrl+C). To go on later: sudo yutu-install --apply-only /mnt", out)
        self.assertNotIn("stopped early", out)

    def test_wiring(self):
        t = text()
        self.assertEqual(t.count("trap 'stopped_early $?' EXIT"), 1)
        # Set before anything can fail: ahead of the option parsing and the first step.
        self.assertLess(t.index("trap 'stopped_early $?' EXIT"), t.index("\nwhile (( $# )); do"))
        # Nothing else takes the EXIT or ERR trap over later.
        self.assertEqual(len(re.findall(r"^\s*trap .*\bEXIT\b", t, re.M)), 1)
        self.assertEqual(len(re.findall(r"^\s*trap .*\bERR\b", t, re.M)), 1)
        self.assertIn("\nset -E\n", t)
        self.assertEqual(re.findall(r"^\s*trap .*\bINT\b.*$", t, re.M), ["trap 'exit 130' INT"])


if __name__ == "__main__":
    unittest.main()
