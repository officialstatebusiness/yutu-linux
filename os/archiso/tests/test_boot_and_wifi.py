#!/usr/bin/env python3
"""Tests for the live medium's start-up menus, splash guard and Wi-Fi setup.

Runs on any computer with Python 3 (no live-medium tools needed):
    python3 -m pytest os/archiso/tests      or      python3 os/archiso/tests/test_boot_and_wifi.py

Covers the HP Omen first-run fixes (docs/OMEN-FIRST-RUN.md items 1, 12):
  - every live boot entry waits up to 60 s for the start-up drive (rootdelay=60),
  - each boot menu has a "safe start" entry (nomodeset rootdelay=60, no quiet/splash),
  - the speech entry is still there and still splash-free,
  - the splash guard hook takes the splash down before the rescue prompt,
  - NetworkManager uses one Wi-Fi backend, iwd's service is masked,
  - a soft-blocked Wi-Fi radio is switched on when it appears,
  - the Wi-Fi firmware packages are listed.
"""

import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.normpath(os.path.join(HERE, ".."))
ETC = os.path.join(PROFILE, "airootfs", "etc")


def read(*parts):
    with open(os.path.join(PROFILE, *parts), encoding="utf-8") as f:
        return f.read()


def grub_entries(text):
    """(title, kernel line) for every menuentry that boots the Yutu kernel."""
    out = []
    for m in re.finditer(r'menuentry "([^"]+)"[^{]*\{(.*?)\n\}', text, re.S):
        title, body = m.group(1), m.group(2)
        linux = [l.strip() for l in body.splitlines() if l.strip().startswith("linux ")]
        if linux and "vmlinuz-linux" in linux[0]:
            out.append((title, linux[0]))
    return out


def syslinux_entries(text):
    """(label, menu label, APPEND line) for every LABEL with a Yutu kernel."""
    out = []
    for block in re.split(r"\n(?=LABEL )", text):
        if "vmlinuz-linux" not in block:
            continue
        label = re.search(r"^LABEL (\S+)", block, re.M).group(1)
        menu = re.search(r"^MENU LABEL (.+)$", block, re.M).group(1)
        append = re.search(r"^APPEND (.+)$", block, re.M).group(1)
        out.append((label, menu, append))
    return out


# What a person reads, the same in every menu. "safe start" is also the name the rescue
# message (yutu-splash-guard) tells people to look for.
START = "Start Yutu"
SAFE = "Yutu safe start (use this if the screen stays dark)"
SPEECH = "Start Yutu with screen reader"
EXPERT = re.compile(r"%ARCH%|\$\{|x86|UEFI|BIOS|medium|boot|splash|speech", re.I)


class BootMenus(unittest.TestCase):
    def check_titles(self, titles):
        self.assertEqual(titles, [START, SAFE, SPEECH])
        for title in titles:
            self.assertNotRegex(title, EXPERT)
            # 80 columns less the frame: the narrowest menu (older computers) is 78 wide, margin 4
            self.assertLessEqual(len(title), 66, title)

    def check_grub(self, name):
        entries = grub_entries(read("grub", name))
        titles = [t for t, _ in entries]
        self.assertEqual(len(entries), 3, titles)
        for title, line in entries:
            self.assertIn("rootdelay=60", line, title)
        self.check_titles(titles)
        default = [l for t, l in entries if t == START]
        safe = [l for t, l in entries if "safe start" in t]
        speech = [l for t, l in entries if "screen reader" in t]
        self.assertEqual(len(default), 1)
        self.assertIn("quiet splash", default[0])
        self.assertEqual(len(safe), 1, titles)
        self.assertIn("nomodeset rootdelay=60", safe[0])
        self.assertNotIn("quiet", safe[0])
        self.assertNotIn("splash", safe[0])
        self.assertEqual(len(speech), 1)
        self.assertIn("accessibility=on", speech[0])
        self.assertNotIn("splash", speech[0])
        # default entry is still the normal start; safe start has its own id
        text = read("grub", name)
        self.assertIn("default=yutu\n", text)
        self.assertIn("--id 'yutu-safe'", text)

    def test_grub_cfg(self):
        self.check_grub("grub.cfg")

    def test_grub_loopback_cfg(self):
        self.check_grub("loopback.cfg")
        self.assertEqual(read("grub", "loopback.cfg").count('img_loop="${iso_path}"'), 3)

    def test_systemd_boot_entries(self):
        d = os.path.join(PROFILE, "efiboot", "loader", "entries")
        linux = {}
        for name in sorted(n for n in os.listdir(d) if not n.startswith(".")):
            text = read("efiboot", "loader", "entries", name)
            if "vmlinuz-linux" in text:
                opts = re.search(r"^options\s+(.+)$", text, re.M).group(1)
                title = re.search(r"^title\s+(.+)$", text, re.M).group(1)
                key = re.search(r"^sort-key\s+(\S+)$", text, re.M).group(1)
                linux[name] = (title, opts, key)
        self.assertEqual(len(linux), 3, list(linux))
        for name, (_, opts, _) in linux.items():
            self.assertIn("rootdelay=60", opts, name)
        title, opts, key = linux["01-yutu-safe-start.conf"]
        self.assertIn("safe start", title)
        self.assertIn("nomodeset rootdelay=60", opts)
        self.assertNotIn("splash", opts)
        self.assertNotIn("quiet", opts)
        # menu order: normal start, safe start, speech
        keys = [linux[n][2] for n in ("01-archiso-linux.conf", "01-yutu-safe-start.conf",
                                       "02-archiso-speech-linux.conf")]
        self.assertEqual(keys, sorted(keys))
        self.check_titles([linux[n][0] for n in ("01-archiso-linux.conf", "01-yutu-safe-start.conf",
                                                 "02-archiso-speech-linux.conf")])
        self.assertIn("quiet splash", linux["01-archiso-linux.conf"][1])
        self.assertIn("default 01-archiso-linux.conf", read("efiboot", "loader", "loader.conf"))

    def test_syslinux_sys(self):
        entries = syslinux_entries(read("syslinux", "archiso_sys-linux.cfg"))
        self.assertEqual([e[0] for e in entries], ["yutu", "yutusafe", "yutuspeech"])
        self.check_titles([e[1].replace("^", "") for e in entries])
        helps = re.findall(r"^TEXT HELP\n(.*?)\nENDTEXT$", read("syslinux", "archiso_sys-linux.cfg"), re.M | re.S)
        self.assertEqual(len(helps), 3)
        for text in helps:
            self.assertNotRegex(text, EXPERT)
        for label, _, append in entries:
            self.assertIn("rootdelay=60", append, label)
        safe = entries[1]
        self.assertIn("safe start", safe[1])
        self.assertIn("nomodeset rootdelay=60", safe[2])
        self.assertNotIn("splash", safe[2])
        # no clashing ^hotkeys
        hot = [m.lower() for m in re.findall(r"\^(\w)", read("syslinux", "archiso_sys-linux.cfg"))]
        self.assertEqual(len(hot), len(set(hot)))
        self.assertIn("DEFAULT yutu\n", read("syslinux", "archiso_sys.cfg"))
        rows = int(re.search(r"^MENU ROWS (\d+)$", read("syslinux", "archiso_head.cfg"), re.M).group(1))
        labels = re.findall(r"^LABEL ", read("syslinux", "archiso_sys-linux.cfg")
                            + read("syslinux", "archiso_tail.cfg"), re.M)
        self.assertGreaterEqual(rows, len(labels), "BIOS menu would need scrolling")

    def test_syslinux_pxe(self):
        for label, _, append in syslinux_entries(read("syslinux", "archiso_pxe-linux.cfg")):
            self.assertIn("rootdelay=60", append, label)

    def test_no_irqpoll_by_default(self):
        for rel in (("grub", "grub.cfg"), ("grub", "loopback.cfg"),
                    ("syslinux", "archiso_sys-linux.cfg"),
                    ("efiboot", "loader", "entries", "01-archiso-linux.conf")):
            self.assertNotIn("irqpoll", read(*rel))


# The mkinitcpio 42 function, plus a stand-in used to run the wrapper here.
REAL_LAUNCH = """launch_interactive_shell() {
    export PS1='[rootfs \\W]\\$ '

    # explicitly redirect to /dev/console in case we're logging. note that
    # anything done in the rescue shell will NOT be logged.
    {
        [ "$1" = "--exec" ] && exec sh -i
        sh -i
    } 0</dev/console 1>/dev/console 2>/dev/console
}
"""
FAKE_LAUNCH = """launch_interactive_shell() {
    echo "RESCUE-PROMPT $*"
}
"""


class SplashGuard(unittest.TestCase):
    INSTALL = os.path.join(ETC, "initcpio", "install", "yutu-splash-guard")
    HOOK = os.path.join(ETC, "initcpio", "hooks", "yutu-splash-guard")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def build(self, init_functions):
        src = os.path.join(self.tmp, "init_functions")
        with open(src, "w") as f:
            f.write("poll_device() {\n    :\n}\n\n" + init_functions + "\nother() {\n    :\n}\n")
        root = os.path.join(self.tmp, "root")
        os.makedirs(root, exist_ok=True)
        script = (
            'warning() { printf "WARN %s\\n" "$*"; }\n'
            'add_runscript() { echo ADDED; }\n'
            '. "$1"\nbuild\n'
        )
        env = dict(os.environ, BUILDROOT=root, YUTU_INIT_FUNCTIONS=src)
        r = subprocess.run(["bash", "-c", script, "x", self.INSTALL], env=env,
                           capture_output=True, text=True, check=True)
        return r.stdout, os.path.join(root, "yutu-shell-prompt")

    def test_build_copies_real_function(self):
        out, gen = self.build(REAL_LAUNCH)
        self.assertIn("ADDED", out)
        with open(gen) as f:
            body = f.read()
        self.assertTrue(body.startswith("_yutu_shell_prompt() {\n"))
        self.assertIn("sh -i", body)
        self.assertTrue(body.rstrip().endswith("}"))
        self.assertNotIn("other()", body)
        self.assertNotIn("launch_interactive_shell", body)

    def test_build_skips_safely_when_function_missing(self):
        out, gen = self.build("something_else() {\n    :\n}\n")
        self.assertIn("WARN", out)
        self.assertNotIn("ADDED", out)
        self.assertFalse(os.path.exists(gen))

    def run_hook(self, plymouth_running):
        _, gen = self.build(FAKE_LAUNCH)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        log = os.path.join(self.tmp, "plymouth.log")
        fake = os.path.join(bindir, "plymouth")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\n' % log)
            f.write('[ "$1" = "--ping" ] && exit %d\nexit 0\n' % (0 if plymouth_running else 1))
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        with open(self.HOOK) as f:
            hook = f.read().replace("/yutu-shell-prompt", gen).replace("/dev/console", "/dev/stdout")
        hook_copy = os.path.join(self.tmp, "hook")
        with open(hook_copy, "w") as f:
            f.write(hook)
        sh = shutil.which("busybox") and "busybox ash" or "sh"
        script = '. "$1"\nrun_hook\nlaunch_interactive_shell --exec\n'
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        r = subprocess.run(sh.split() + ["-c", script, "x", hook_copy], env=env,
                           capture_output=True, text=True, check=True)
        calls = []
        if os.path.exists(log):
            with open(log) as f:
                calls = f.read().split("\n")
        return r.stdout, [c for c in calls if c]

    def test_splash_comes_down_before_prompt(self):
        out, calls = self.run_hook(plymouth_running=True)
        self.assertEqual(calls, ["--ping", "--wait quit"])
        self.assertIn("Yutu stopped before the desktop could start.", out)
        self.assertIn("safe start", out)
        self.assertTrue(out.rstrip().endswith("RESCUE-PROMPT --exec"), out)

    def test_no_splash_running(self):
        out, calls = self.run_hook(plymouth_running=False)
        self.assertEqual(calls, ["--ping"])
        self.assertIn("RESCUE-PROMPT --exec", out)

    def test_hook_order(self):
        text = read("airootfs", "etc", "mkinitcpio.conf.d", "archiso.conf")
        hooks = re.search(r"^HOOKS=\((.*)\)$", text, re.M).group(1).split()
        self.assertLess(hooks.index("plymouth"), hooks.index("yutu-splash-guard"))
        self.assertLess(hooks.index("yutu-splash-guard"), hooks.index("archiso"))

    def test_shell_syntax(self):
        subprocess.run(["bash", "-n", self.INSTALL], check=True)
        subprocess.run(["sh", "-n", self.HOOK], check=True)


class WiFi(unittest.TestCase):
    def test_one_backend(self):
        d = os.path.join(ETC, "NetworkManager", "conf.d")
        backends = []
        for name in sorted(n for n in os.listdir(d) if not n.startswith(".")):
            with open(os.path.join(d, name)) as f:
                backends += re.findall(r"^\s*wifi\.backend\s*=\s*(\S+)", f.read(), re.M)
        self.assertEqual(backends, ["wpa_supplicant"])
        with open(os.path.join(d, "10-yutu-wifi-backend.conf")) as f:
            self.assertIn("[device]", f.read())

    def test_iwd_service_masked(self):
        p = os.path.join(ETC, "systemd", "system", "iwd.service")
        self.assertTrue(os.path.islink(p))
        self.assertEqual(os.readlink(p), "/dev/null")
        wants = os.path.join(ETC, "systemd", "system", "multi-user.target.wants", "iwd.service")
        self.assertFalse(os.path.lexists(wants))

    def test_backend_packages_present(self):
        pkgs = read("packages.x86_64").split()
        self.assertIn("networkmanager", pkgs)
        self.assertIn("wpa_supplicant", pkgs)
        self.assertIn("wireless-regdb", pkgs)

    def test_firmware_packages(self):
        pkgs = read("packages.x86_64").split()
        for p in ("linux-firmware", "linux-firmware-intel", "linux-firmware-mediatek",
                  "linux-firmware-realtek"):
            self.assertIn(p, pkgs)
        self.assertEqual(pkgs, sorted(pkgs), "packages.x86_64 should stay sorted")
        self.assertEqual(len(pkgs), len(set(pkgs)))

    def test_radio_rule(self):
        with open(os.path.join(ETC, "udev", "rules.d", "70-yutu-wifi-on.rules")) as f:
            rules = [l for l in f.read().splitlines() if l and not l.startswith("#")]
        self.assertEqual(len(rules), 1)
        rule = rules[0]
        for part in ('ACTION=="add"', 'SUBSYSTEM=="rfkill"', 'ATTR{type}=="wlan"',
                     'ATTR{soft}=="1"', 'ATTR{soft}="0"'):
            self.assertIn(part, rule)
        self.assertNotIn("RUN", rule)  # no helper process, just one sysfs write

    def test_installer_writes_backend(self):
        text = read("airootfs", "usr", "local", "bin", "yutu-install")
        self.assertIn("setup_wifi_backend\n", text)
        self.assertIn("wifi.backend=wpa_supplicant", text)
        # a second helper left on is switched off, not just warned about
        self.assertIn("in_target systemctl disable iwd.service", text)

    def test_installed_system_gets_wpa_supplicant(self):
        text = read("airootfs", "usr", "local", "share", "yutu", "packages-installed.txt")
        pkgs = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
        self.assertIn("wpa_supplicant", pkgs)
        self.assertIn("networkmanager", pkgs)
        self.assertNotIn("iwd", pkgs)
        subprocess.run(["bash", "-n", os.path.join(PROFILE, "airootfs", "usr", "local", "bin",
                                                    "yutu-install")], check=True)


class SoundForEveryProgram(unittest.TestCase):
    """Programs that speak plain ALSA (emulators, some native games, speaker-test) go through the sound server.
    Without pipewire-alsa they open the sound card directly and fail while the server holds it."""

    def test_installed_and_live_systems_get_the_alsa_bridge(self):
        for parts in (("airootfs", "usr", "local", "share", "yutu", "packages-installed.txt"),
                      ("packages.x86_64",)):
            text = read(*parts)
            pkgs = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
            for pkg in ("pipewire", "pipewire-alsa", "pipewire-pulse", "wireplumber"):
                self.assertIn(pkg, pkgs, "/".join(parts))


class StartUpDoesNotWaitForClock(unittest.TestCase):
    """Build #13: systemd-time-wait-sync held start-up for 1 min 32 s with no network.
    The clock is still set by timesyncd once a network shows up; nothing waits for it."""
    SYS = os.path.join(ETC, "systemd", "system")

    def test_time_wait_sync_not_enabled(self):
        for root, dirs, files in os.walk(self.SYS):
            for name in dirs + files:
                self.assertNotEqual(name, "systemd-time-wait-sync.service",
                                    "time-wait-sync enabled at %s" % os.path.join(root, name))

    def test_timesyncd_still_enabled(self):
        p = os.path.join(self.SYS, "sysinit.target.wants", "systemd-timesyncd.service")
        self.assertTrue(os.path.islink(p))

    def test_nothing_requires_time_sync(self):
        for root, _dirs, files in os.walk(self.SYS):
            for name in files:
                p = os.path.join(root, name)
                if os.path.islink(p):
                    continue
                with open(p, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                self.assertNotRegex(text, r"(?m)^\s*(Requires|Wants|BindsTo)\s*=.*time-sync\.target", p)


if __name__ == "__main__":
    unittest.main()
