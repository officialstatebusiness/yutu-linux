#!/usr/bin/env python3
"""Tests for yutu-shot. Runs anywhere with bash (macOS bash 3.2 included):
    python3 tea/tests/test_yutu_shot.py
grim, slurp, wl-copy, notify-send, hyprctl, xdg-user-dir, xdg-open and date are fake commands in a
temporary PATH folder; each one records how it was called. Nothing touches the real screen or clipboard."""

import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
YUTU = os.path.normpath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(YUTU, "tea", "bin", "yutu-shot")
BINDS = os.path.join(YUTU, "desktop", "full-moon", "skel", ".config", "hypr", "yutu-shot.lua")
BASH = shutil.which("bash") or "/bin/bash"
JQ = shutil.which("jq")

FAKES = {
    # grim: records its arguments, writes a small fake PNG to the last argument (or fails on request).
    "grim": r'''#!/bin/sh
printf '%s\n' "$*" >>"$LOG/grim"
[ -n "${FAIL_GRIM:-}" ] && { echo "compositor doesn't support the screen capture protocol" >&2; exit 1; }
for last; do :; done
printf '\211PNG fake' >"$last"
''',
    "slurp": r'''#!/bin/sh
printf '%s\n' "$*" >>"$LOG/slurp"
[ -n "${CANCEL_SLURP:-}" ] && exit 1
echo "10,20 300x200"
''',
    "wl-copy": r'''#!/bin/sh
printf '%s\n' "$*" >>"$LOG/wl-copy"
[ -n "${FAIL_COPY:-}" ] && { cat >/dev/null; echo "Failed to connect to a Wayland server" >&2; exit 1; }
cat >"$LOG/clipboard"
''',
    "notify-send": r'''#!/bin/sh
for a in "$@"; do printf '%s\n' "$a"; done >>"$LOG/notify-send"
[ -n "${CLICK:-}" ] && echo default
exit 0
''',
    "xdg-open": r'''#!/bin/sh
printf '%s\n' "$*" >>"$LOG/xdg-open"
''',
    "hyprctl": r'''#!/bin/sh
case "$*" in
    "-j activewindow") printf '%s' "${ACTIVE_JSON:-{\}}" ;;
    "-j monitors") printf '%s' '[{"name":"HDMI-A-1","focused":false},{"name":"eDP-1","focused":true}]' ;;
esac
''',
    "xdg-user-dir": r'''#!/bin/sh
printf '%s\n' "${PICTURES_DIR:-$HOME}"
''',
    "date": r'''#!/bin/sh
echo "2026-12-16 10-00-00"
''',
}


class YutuShot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-shot-test-")
        self.home = os.path.join(self.tmp, "home")
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "log")
        for d in (self.home, self.bin, self.log):
            os.makedirs(d)
        for name, body in FAKES.items():
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write(body)
            os.chmod(path, 0o755)
        if JQ:
            os.symlink(JQ, os.path.join(self.bin, "jq"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_shot(self, *args, **env_extra):
        env = {"PATH": self.bin + ":/usr/bin:/bin", "HOME": self.home, "LOG": self.log,
               "PICTURES_DIR": os.path.join(self.home, "Pictures")}
        env.update(env_extra)
        return subprocess.run([BASH, SCRIPT] + list(args), env=env, capture_output=True, text=True, timeout=20)

    def logged(self, name, wait=False):
        path = os.path.join(self.log, name)
        if wait:   # notify-send runs in the background after the script returns
            for _ in range(100):
                if os.path.exists(path):
                    break
                time.sleep(0.02)
            time.sleep(0.05)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return f.read()

    def shots(self):
        d = os.path.join(self.home, "Pictures", "Screenshots")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    # ------------------------------------------------------------ basics

    def test_syntax(self):
        self.assertEqual(subprocess.run([BASH, "-n", SCRIPT]).returncode, 0)

    def test_help_and_bad_arguments(self):
        r = self.run_shot("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("yutu-shot area", r.stdout)
        self.assertEqual(self.run_shot().returncode, 2)
        self.assertEqual(self.run_shot("everything").returncode, 2)
        self.assertNotEqual(self.run_shot("screen", "--delay", "x").returncode, 0)
        self.assertNotEqual(self.run_shot("screen", "area").returncode, 0)
        self.assertIsNone(self.logged("grim"))

    # ------------------------------------------------------------ modes

    @unittest.skipUnless(JQ, "jq not installed")
    def test_screen_takes_the_focused_monitor_copies_and_notifies(self):
        r = self.run_shot("screen", "--stdout")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-o eDP-1 -t png", self.logged("grim"))
        self.assertEqual(self.shots(), ["Screenshot 2026-12-16 10-00-00.png"])
        saved = os.path.join(self.home, "Pictures", "Screenshots", "Screenshot 2026-12-16 10-00-00.png")
        self.assertEqual(r.stdout.strip(), saved)
        self.assertEqual(self.logged("wl-copy").strip(), "--type image/png")
        with open(saved, "rb") as f, open(os.path.join(self.log, "clipboard"), "rb") as clip:
            self.assertEqual(clip.read(), f.read())   # the saved picture is what went to the clipboard
        note = self.logged("notify-send", wait=True)
        self.assertIn("--app-name=Screenshot", note)
        self.assertIn("--hint=string:image-path:file://" + saved, note)
        self.assertIn("--action=default=Open", note)
        self.assertIn("Screenshot taken", note)
        self.assertIsNone(self.logged("xdg-open"))   # not clicked

    def test_area_uses_the_look_colours(self):
        gtk = os.path.join(self.home, ".config", "gtk-4.0")
        os.makedirs(gtk)
        with open(os.path.join(gtk, "gtk.css"), "w") as f:
            f.write("/* Made by Moon Mirror */\n@define-color accent_color #AABBCC;\n"
                    "@define-color window_bg_color #112233;\n")
        r = self.run_shot("area", "--no-notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        slurp = self.logged("slurp")
        self.assertIn("-c #AABBCCff", slurp)
        self.assertIn("-b #11223366", slurp)
        self.assertIn("-s #AABBCC1f", slurp)
        self.assertIn("-g 10,20 300x200", self.logged("grim"))
        self.assertEqual(len(self.shots()), 1)

    def test_area_falls_back_to_full_moon_colours(self):
        r = self.run_shot("area", "--no-notify", "--no-copy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-c #3A8AC7ff", self.logged("slurp"))
        self.assertIn("-b #F3F8FD66", self.logged("slurp"))
        self.assertIsNone(self.logged("wl-copy"))

    def test_area_cancelled_with_escape_saves_nothing(self):
        r = self.run_shot("area", CANCEL_SLURP="1")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, "")
        self.assertIsNone(self.logged("grim"))
        self.assertEqual(self.shots(), [])
        self.assertIsNone(self.logged("notify-send", wait=True))

    @unittest.skipUnless(JQ, "jq not installed")
    def test_window_uses_the_active_window_geometry(self):
        r = self.run_shot("window", "--no-notify",
                          ACTIVE_JSON='{"at":[100,50],"size":[800,600],"class":"kitty"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-g 100,50 800x600", self.logged("grim"))

    @unittest.skipUnless(JQ, "jq not installed")
    def test_window_with_nothing_focused(self):
        r = self.run_shot("window", ACTIVE_JSON="{}")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no window is in focus", r.stderr)
        self.assertIsNone(self.logged("grim"))

    # ------------------------------------------------------------ files

    def test_same_second_gets_a_number_instead_of_overwriting(self):
        for _ in range(3):
            self.assertEqual(self.run_shot("area", "--no-notify", "--no-copy").returncode, 0)
        self.assertEqual(self.shots(), ["Screenshot 2026-12-16 10-00-00 (2).png",
                                        "Screenshot 2026-12-16 10-00-00 (3).png",
                                        "Screenshot 2026-12-16 10-00-00.png"])

    def test_pictures_folder_not_set_up_falls_back_to_home_pictures(self):
        r = self.run_shot("area", "--no-notify", "--no-copy", PICTURES_DIR=self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.shots()), 1)

    def test_capture_failure_leaves_no_files(self):
        r = self.run_shot("area", FAIL_GRIM="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("the screen could not be captured (compositor doesn't support the screen capture protocol)",
                      r.stderr)
        self.assertEqual(self.shots(), [])   # neither the picture nor the hidden temporary file
        self.assertIsNone(self.logged("wl-copy"))

    def test_failure_from_a_key_shows_a_notification(self):
        r = self.run_shot("area", FAIL_GRIM="1")
        self.assertEqual(r.returncode, 1)
        note = self.logged("notify-send")
        self.assertIn("No screenshot taken", note)
        self.assertIn("the screen could not be captured", note)
        r = self.run_shot("window", "--no-notify", FAIL_GRIM="1")   # --no-notify: stderr only
        self.assertEqual(note, self.logged("notify-send"))

    def test_bad_options_do_not_notify(self):
        self.assertEqual(self.run_shot("area", "--delay", "x").returncode, 1)
        self.assertIsNone(self.logged("notify-send"))

    def test_copy_failure_is_said_and_not_claimed(self):
        r = self.run_shot("area", FAIL_COPY="1")
        self.assertEqual(r.returncode, 0)                   # the picture itself is fine
        self.assertEqual(len(self.shots()), 1)
        self.assertIn("but it could not be copied to the clipboard", r.stderr)
        note = self.logged("notify-send", wait=True)
        self.assertIn("Saved to Pictures, Screenshots (not copied)", note)
        self.assertNotIn("Copied", note)

    def test_copy_tool_missing_is_said(self):
        os.remove(os.path.join(self.bin, "wl-copy"))
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        for tool in ("bash", "sed", "mkdir", "mv", "rm", "sleep", "cat", "dirname"):
            real = shutil.which(tool)
            if real:
                os.symlink(real, os.path.join(bare, tool))
        r = self.run_shot("area", PATH=self.bin + ":" + bare)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("but not copied (wl-copy is not installed)", r.stderr)
        self.assertIn("(not copied)", self.logged("notify-send", wait=True))

    def test_clicking_the_notification_opens_the_picture(self):
        r = self.run_shot("area", "--no-copy", CLICK="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        opened = None
        for _ in range(100):
            opened = self.logged("xdg-open")
            if opened:
                break
            time.sleep(0.02)
        self.assertTrue(opened and opened.strip().endswith("Screenshot 2026-12-16 10-00-00.png"))

    # ------------------------------------------------------------ Hyprland binds

    def test_binds_call_modes_the_script_knows(self):
        with open(BINDS) as f:
            lua = f.read()
        modes = re.findall(r'exec_cmd\("yutu-shot (\w+)"\)', lua)
        self.assertEqual(sorted(set(modes)), ["area", "screen", "window"])
        for key in ('"Print"', '"SUPER + SHIFT + S"', '"ALT + Print"'):
            self.assertIn("hl.bind(" + key, lua)
        self.assertEqual(lua.count("("), lua.count(")"))
        self.assertEqual(lua.count("{"), lua.count("}"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
