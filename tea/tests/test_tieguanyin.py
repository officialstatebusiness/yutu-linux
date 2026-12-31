#!/usr/bin/env python3
"""tieguanyin waits for the live USB's package signing keys before pacman.

Runs anywhere with Python 3 and bash (including macOS); systemctl is faked:
    python3 tea/tests/test_tieguanyin.py

On the live USB the keyring setup (pacman-init.service) runs after the desktop, at low
priority. "sudo tieguanyin" there must run "systemctl start pacman-init.service" (which
returns only when the keys are ready) before its first pacman call. On an installed
system there is no such unit and the wait does nothing.
"""

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "tieguanyin")
FUNC = "wait_for_live_keys"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def function_body(text, name):
    m = re.search(r"^%s\(\) \{\n(.*?)^\}\n" % re.escape(name), text, re.S | re.M)
    assert m, "no %s() in tieguanyin" % name
    return m.group(1)


def function_with(text, marker):
    """The body of the one shell function whose body contains MARKER."""
    found = [m.group(2) for m in re.finditer(r"^(\w+)\(\) \{\n(.*?)^\}\n", text, re.S | re.M)
             if marker in m.group(2)]
    assert len(found) == 1, "expected one function containing %r, got %d" % (marker, len(found))
    return found[0]


def unquoted(line):
    return re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', '""', line)


class GuardOrder(unittest.TestCase):
    def setUp(self):
        self.text = read(SCRIPT)

    def test_update_waits_before_its_first_pacman_call(self):
        # The update function is the one that announces "pacman -Syu" (upgrade_with_retry runs it).
        body = [l.strip() for l in function_with(self.text, 'info "Steeping Tieguanyin').splitlines()]
        body = [l for l in body if l and not l.startswith("#")]
        guard = body.index(FUNC)
        root = next(i for i, l in enumerate(body) if "EUID" in l)
        self.assertLess(root, guard)          # systemctl start needs root
        first_pacman = next(i for i, l in enumerate(body)
                            if re.search(r"(^|[\s;(&|])pacman\s", unquoted(l))
                            and not l.startswith("command -v"))
        self.assertLess(guard, first_pacman)

    def test_check_does_not_wait(self):
        # The check function is the one that runs checkupdates.
        # --check runs without root (it cannot start units) and needs no keys.
        self.assertNotIn(FUNC, function_with(self.text, "checkupdates 2>&1"))


class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        self.calls = os.path.join(self.tmp, "calls")
        self.mark = os.path.join(self.tmp, "run-archiso")
        self.unit = os.path.join(self.tmp, "pacman-init.service")
        text = read(SCRIPT)
        settings = "\n".join(l for l in text.splitlines() if re.match(r"^LIVE_\w+=", l))
        self.guard = settings + "\n%s() {\n%s}\n" % (FUNC, function_body(text, FUNC))

    def fake_systemctl(self, active, start_rc=0):
        path = os.path.join(self.bin, "systemctl")
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\n' % self.calls)
            f.write('case "$1" in is-active) exit %d ;; start) exit %d ;; esac\nexit 0\n'
                    % (0 if active else 3, start_rc))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def run_guard(self, live_mark=False, live_unit=False):
        if live_mark:
            os.makedirs(self.mark)
        if live_unit:
            open(self.unit, "w").close()
        src = ("set -euo pipefail\n"
               "info() { echo \"SAY: $*\"; }\n"
               "die() { echo \"DIE: $*\"; exit 1; }\n"
               "%s\nLIVE_MARK=%s\nLIVE_KEYS_UNIT=%s\n%s\necho DONE\n"
               % (self.guard, self.mark, self.unit, FUNC))
        env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin", "LC_ALL": "C"}
        p = subprocess.run(["/bin/bash", "-c", src], capture_output=True, text=True, env=env)
        calls = read(self.calls).splitlines() if os.path.exists(self.calls) else []
        return p, calls

    def test_real_live_paths(self):
        self.assertIn("LIVE_MARK=/run/archiso", self.guard)
        self.assertIn("LIVE_KEYS_UNIT=/etc/systemd/system/pacman-init.service", self.guard)

    def test_installed_system_is_a_no_op(self):
        self.fake_systemctl(active=False)
        p, calls = self.run_guard()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(calls, [])
        self.assertNotIn("SAY:", p.stdout)
        self.assertIn("DONE", p.stdout)

    def test_live_keys_ready_is_quiet(self):
        self.fake_systemctl(active=True)
        p, calls = self.run_guard(live_mark=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(calls, ["is-active --quiet pacman-init.service"])
        self.assertNotIn("SAY:", p.stdout)

    def test_live_waits_and_says_so(self):
        self.fake_systemctl(active=False)
        p, calls = self.run_guard(live_unit=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("start pacman-init.service", calls)
        self.assertIn("SAY: Getting the software keys ready", p.stdout)
        self.assertIn("DONE", p.stdout)

    def test_live_start_failure_stops_before_pacman(self):
        self.fake_systemctl(active=False, start_rc=1)
        p, _ = self.run_guard(live_mark=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DIE: the software keys could not be set up", p.stdout)
        self.assertNotIn("DONE", p.stdout)


class DriverNotes(unittest.TestCase):
    """driver_notes warns about graphics driver versions listed in tea/share/driver-notes.conf."""

    def run_notes(self, updates):
        body = function_body(read(SCRIPT), "driver_notes")
        notes = os.path.join(HERE, "..", "share", "driver-notes.conf")
        script = 'warn() { echo "WARN: $*"; }\ndriver_notes() {\n%s}\ndriver_notes "$1"\n' % body
        env = dict(os.environ, TIEGUANYIN_DRIVER_NOTES=notes)
        return subprocess.run(["bash", "-c", script, "x", updates], capture_output=True, text=True, env=env)

    def test_known_bad_version_warns(self):
        p = self.run_notes("mesa 25.1-1 -> 25.2-1\nnvidia-utils 590.48-1 -> 610.10-1\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("WARN: graphics driver nvidia-utils 590.48-1 -> 610.10-1: One report says", p.stdout)
        self.assertEqual(p.stdout.count("WARN"), 1)

    def test_old_driver_and_epoch(self):
        p = self.run_notes("nvidia-utils 580.1-1 -> 1:590.2-1\n")
        self.assertIn("want driver 595 or newer", p.stdout)

    def test_good_version_and_other_packages_quiet(self):
        p = self.run_notes("nvidia-utils 595.1-1 -> 600.3-1\nlinux 6.18-1 -> 6.19-1\n")
        self.assertEqual(p.stdout, "")

    def test_no_notes_file_is_quiet(self):
        body = function_body(read(SCRIPT), "driver_notes")
        script = 'warn() { echo "WARN: $*"; }\ndriver_notes() {\n%s}\ndriver_notes "nvidia-utils 1 -> 610.1"\n' % body
        env = dict(os.environ, TIEGUANYIN_DRIVER_NOTES="/nonexistent")
        p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


class NewsNotes(unittest.TestCase):
    """news_notes prints base-system news newer than the last full update; offline it warns and goes on."""

    FEED = """<?xml version="1.0"?><rss><channel>
<item><title>Hand step needed for package A</title><pubDate>Tue, 22 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Old news</title><pubDate>Mon, 01 Dec 2026 10:00:00 +0000</pubDate></item>
</channel></rss>"""

    def run_news(self, log_text, feed=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        feed_path = os.path.join(d, "feed.xml")
        with open(feed_path, "w") as f:
            f.write(self.FEED)
        log = os.path.join(d, "pacman.log")
        if log_text is not None:
            with open(log, "w") as f:
                f.write(log_text)
        body = function_body(read(SCRIPT), "news_notes")
        script = 'warn() { echo "WARN: $*"; }\nnews_notes() {\n%s}\nnews_notes\n' % body
        env = dict(os.environ, TIEGUANYIN_NEWS_FEED=feed or "file://" + feed_path, TIEGUANYIN_PACMAN_LOG=log)
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)

    def test_only_news_since_last_update(self):
        p = self.run_news("[2026-12-10T09:00:00+0000] [PACMAN] starting full system upgrade\n")
        out = p.stdout + p.stderr
        self.assertIn("2026-12-22  Hand step needed for package A", out)
        self.assertNotIn("Old news", out)

    def test_nothing_new_is_quiet(self):
        p = self.run_news("[2026-12-23T09:00:00+0000] [PACMAN] starting full system upgrade\n")
        self.assertEqual((p.returncode, p.stdout + p.stderr), (0, ""))

    def test_no_log_shows_newest(self):
        p = self.run_news(None)
        self.assertIn("Old news", p.stdout + p.stderr)

    def test_offline_warns_and_goes_on(self):
        p = self.run_news("", feed="file:///nonexistent/feed.xml")
        self.assertEqual(p.returncode, 0)
        self.assertIn("could not read the update news", p.stdout)


class BootSpace(unittest.TestCase):
    """boot_space_ok stops the update when /boot has less free than twice its biggest image."""

    def run_check(self, free_kb, image_kb=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        boot = os.path.join(d, "boot")
        os.mkdir(boot)
        if image_kb:
            with open(os.path.join(boot, "initramfs-linux.img"), "wb") as f:
                f.truncate(image_kb * 1024)
        bindir = os.path.join(d, "bin")
        os.mkdir(bindir)
        with open(os.path.join(bindir, "df"), "w") as f:
            f.write("#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted'\n"
                    "echo 'fake 1000000 1 %d 1%% /boot'\n" % free_kb)
        os.chmod(os.path.join(bindir, "df"), 0o755)
        body = function_body(read(SCRIPT), "boot_space_ok")
        script = 'warn() { echo "WARN: $*"; }\nboot_space_ok() {\n%s}\nboot_space_ok\n' % body
        env = dict(os.environ, TIEGUANYIN_BOOT=boot, PATH=bindir + os.pathsep + os.environ["PATH"])
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)

    def test_enough_space_goes_on(self):
        p = self.run_check(free_kb=200 * 1024, image_kb=40 * 1024)
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_too_little_space_stops(self):
        p = self.run_check(free_kb=50 * 1024, image_kb=40 * 1024)
        self.assertEqual(p.returncode, 1)
        self.assertIn("50 MB free", p.stdout)
        self.assertIn("about 80 MB", p.stdout)

    def test_no_images_goes_on(self):
        self.assertEqual(self.run_check(free_kb=1).returncode, 0)

    def test_checked_before_pacman(self):
        body = function_body(read(SCRIPT), "update_system")
        self.assertLess(body.index("boot_space_ok"), body.index("snapper"))
        self.assertLess(body.index("boot_space_ok"), body.index("pacman -Syu"))


if __name__ == "__main__":
    unittest.main()
