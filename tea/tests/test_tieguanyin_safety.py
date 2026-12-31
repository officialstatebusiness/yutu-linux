#!/usr/bin/env python3
"""tieguanyin's update safety checks, run for real in bash over fake trees:
- boot_mounted_ok: /boot (or /efi) listed in fstab but not mounted stops the update before any change;
- boot_files_ok / --check-boot: each kernel reached /boot with a start-up image built after it;
- restart_notice, pacnew_notice, keyring_outdated;
- the whole update (fake pacman) when the tests run as root; skipped otherwise.

Run: python3 -m unittest discover -s tea/tests
"""

import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "tieguanyin")
BASH = shutil.which("bash") or "/bin/bash"


def library():
    """The script without its last line (main "$@"), so its functions can be called one by one."""
    with open(SCRIPT, encoding="utf-8") as f:
        text = f.read()
    assert text.rstrip().endswith('main "$@"')
    return text.rstrip()[:-len('main "$@"')]


class Safety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tieguanyin-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.boot = self.mk("boot")
        self.mods = self.mk("modules")
        self.etc = self.mk("etc")
        self.bin = self.mk("bin")
        self.log = os.path.join(self.tmp, "calls")
        open(self.log, "w").close()

    def mk(self, *parts):
        d = os.path.join(self.tmp, *parts)
        os.makedirs(d, exist_ok=True)
        return d

    def write(self, path, text, mtime=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def kernel(self, rel, name, image, copied=True, initramfs=True, old_image=False):
        now = time.time()
        self.write(os.path.join(self.mods, rel, "pkgbase"), name + "\n")
        self.write(os.path.join(self.mods, rel, "vmlinuz"), image)
        if copied:
            self.write(os.path.join(self.boot, "vmlinuz-" + name), image, now - 10)
        if initramfs:
            self.write(os.path.join(self.boot, "initramfs-%s.img" % name), "image",
                       now - 100 if old_image else now)

    def env(self, **extra):
        e = {"PATH": self.bin + ":/usr/bin:/bin", "LC_ALL": "C", "NO_COLOR": "1",
             "TIEGUANYIN_BOOT": self.boot, "TIEGUANYIN_MODULES": self.mods, "TIEGUANYIN_ETC": self.etc,
             "TIEGUANYIN_FSTAB": os.path.join(self.tmp, "fstab"),
             "TIEGUANYIN_MOUNTS": os.path.join(self.tmp, "mounts"),
             "TIEGUANYIN_UNAME": "6.18.1-arch1-1", "YUTU_TEST_LOG": self.log, "TMPDIR": self.tmp,
             "TIEGUANYIN_MIN_FREE_MB": "0", "TIEGUANYIN_SYSFS": os.path.join(self.tmp, "sys"),
             "TIEGUANYIN_INHIBIT": "yutu-test-no-inhibit"}
        e.update(extra)
        return e

    def call(self, code, **extra):
        return subprocess.run([BASH, "-c", library() + "\n" + code], env=self.env(**extra),
                              capture_output=True, text=True, timeout=30)

    # ---- /boot must be mounted
    def test_unmounted_boot_partition_stops_the_update(self):
        self.write(os.path.join(self.tmp, "fstab"),
                   "# comment\nUUID=a / btrfs rw 0 0\nUUID=b /boot vfat rw,umask=0077 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "/dev/nvme0n1p2 / btrfs rw 0 0\n")
        p = self.call("boot_mounted_ok && echo OK")
        self.assertNotIn("OK", p.stdout)
        self.assertIn("/boot is not mounted", p.stderr)
        self.write(os.path.join(self.tmp, "mounts"),
                   "/dev/nvme0n1p2 / btrfs rw 0 0\n/dev/nvme0n1p1 /boot vfat rw 0 0\n")
        self.assertIn("OK", self.call("boot_mounted_ok && echo OK").stdout)

    def test_automount_and_noauto_and_no_fstab_are_fine(self):
        self.write(os.path.join(self.tmp, "fstab"), "UUID=b /efi vfat noauto 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "/dev/x / ext4 rw 0 0\n")
        self.assertIn("OK", self.call("boot_mounted_ok && echo OK").stdout)
        self.write(os.path.join(self.tmp, "fstab"), "UUID=b /boot vfat x-systemd.automount 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "systemd-1 /boot autofs rw 0 0\n")
        self.assertIn("OK", self.call("boot_mounted_ok && echo OK").stdout)
        os.unlink(os.path.join(self.tmp, "fstab"))
        self.assertIn("OK", self.call("boot_mounted_ok && echo OK").stdout)

    # ---- boot files after the update
    def test_good_boot_files(self):
        self.kernel("6.18.2-arch1-1", "linux", "new kernel")
        self.kernel("6.12.60-1-lts", "linux-lts", "lts kernel")
        p = self.call("boot_files_ok && echo OK")
        self.assertIn("OK", p.stdout, p.stderr)

    def test_kernel_that_did_not_reach_boot(self):
        self.kernel("6.18.2-arch1-1", "linux", "new kernel", copied=False)
        self.write(os.path.join(self.boot, "vmlinuz-linux"), "old kernel")
        p = self.call("boot_files_ok && echo OK")
        self.assertNotIn("OK", p.stdout)
        self.assertIn("did not reach", p.stderr)
        self.assertIn("Do NOT restart yet", p.stderr)

    def test_missing_or_stale_start_up_image(self):
        self.kernel("6.18.2-arch1-1", "linux", "k", initramfs=False)
        self.assertIn("missing or empty", self.call("boot_files_ok").stderr)
        self.write(os.path.join(self.boot, "initramfs-linux.img"), "")
        self.assertIn("missing or empty", self.call("boot_files_ok").stderr)
        self.kernel("6.18.2-arch1-1", "linux", "k", old_image=True)
        self.assertIn("older than its kernel", self.call("boot_files_ok").stderr)

    def test_kept_old_modules_do_not_raise_an_alarm(self):
        # kernel-modules-hook keeps the running kernel's folder (same pkgbase, older vmlinuz)
        self.kernel("6.18.1-arch1-1", "linux", "old kernel", copied=False, initramfs=False)
        self.kernel("6.18.2-arch1-1", "linux", "new kernel")
        p = self.call("boot_files_ok && echo OK")
        self.assertIn("OK", p.stdout, p.stderr)

    def test_other_boot_layouts_are_left_alone(self):
        self.write(os.path.join(self.mods, "6.18.2-arch1-1", "pkgbase"), "linux\n")
        self.write(os.path.join(self.mods, "6.18.2-arch1-1", "vmlinuz"), "k")
        self.assertIn("OK", self.call("boot_files_ok && echo OK").stdout)   # no /boot/vmlinuz-linux: a one-file image

    def test_check_boot_option(self):
        self.kernel("6.18.2-arch1-1", "linux", "k", initramfs=False)
        p = subprocess.run([BASH, SCRIPT, "--check-boot"], env=self.env(), capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.kernel("6.18.2-arch1-1", "linux", "k")
        p = subprocess.run([BASH, SCRIPT, "--check-boot"], env=self.env(), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("boot files look right", p.stdout)

    # ---- notices
    def test_restart_notice(self):
        self.kernel("6.18.2-arch1-1", "linux", "new kernel")
        p = self.call("restart_notice", TIEGUANYIN_UNAME="6.18.1-arch1-1")
        self.assertIn("running kernel's parts were replaced", p.stdout)
        self.kernel("6.18.1-arch1-1", "linux", "old kernel", copied=False, initramfs=False)   # kept by the hook
        p = self.call("restart_notice", TIEGUANYIN_UNAME="6.18.1-arch1-1")
        self.assertIn("A new kernel was installed", p.stdout)
        p = self.call("restart_notice", TIEGUANYIN_UNAME="6.18.2-arch1-1")
        self.assertEqual(p.stdout.strip(), "")

    def test_pacnew_notice_lists_only_new_files(self):
        self.write(os.path.join(self.etc, "old.conf.pacnew"), "x", time.time() - 1000)
        since = os.path.join(self.tmp, "since")
        self.write(since, "", time.time() - 10)
        self.write(os.path.join(self.etc, "pacman.d", "mirrorlist.pacnew"), "x")
        p = self.call('pacnew_notice "%s"' % since)
        self.assertIn("mirrorlist.pacnew", p.stderr)
        self.assertNotIn("old.conf.pacnew", p.stderr)
        self.assertIn("pacdiff", p.stderr)

    def test_keyring_outdated(self):
        p = self.call('keyring_outdated "linux 6.18.1 -> 6.18.2\narchlinux-keyring 20261101-1 -> 20261201-1" '
                      '&& echo YES')
        self.assertIn("YES", p.stdout)
        p = self.call('keyring_outdated "linux 6.18.1 -> 6.18.2" || echo NO')
        self.assertIn("NO", p.stdout)

    # ---- the whole update with a fake pacman (needs root, like the real thing)
    def fake(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "%s $*" >> "$YUTU_TEST_LOG"\n%s\n' % (name, body))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    # ---- room on the main disk
    def fake_df(self, rows):
        """A df that answers `df -Pk DIR` from {dir: (device, free_kb)}."""
        cases = "".join('    "%s") echo "%s 100000000 1 %d 1%% %s" ;;\n' % (d, dev, free, d)
                        for d, (dev, free) in rows.items())
        self.fake("df", 'for a; do last=$a; done\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\n'
                        'case "$last" in\n%s    *) exit 1 ;;\nesac' % cases)

    def space(self, rows, **extra):
        self.fake_df(rows)
        root, cache = self.mk("root"), self.mk("cache")
        env = dict(TIEGUANYIN_ROOT=root, TIEGUANYIN_CACHE=cache, TIEGUANYIN_MIN_FREE_MB="3072")
        env.update(extra)
        return self.call("root_space_ok && echo OK", **env), root, cache

    def test_enough_room_goes_on(self):
        root, cache = os.path.join(self.tmp, "root"), os.path.join(self.tmp, "cache")
        p, _, _ = self.space({root: ("/dev/a", 10 * 1024 * 1024), cache: ("/dev/a", 10 * 1024 * 1024)})
        self.assertIn("OK", p.stdout, p.stderr)
        self.assertEqual(p.stderr, "")

    def test_full_main_disk_stops_with_a_way_out(self):
        root, cache = os.path.join(self.tmp, "root"), os.path.join(self.tmp, "cache")
        p, _, _ = self.space({root: ("/dev/a", 500 * 1024), cache: ("/dev/a", 500 * 1024)})
        self.assertNotIn("OK", p.stdout)
        self.assertEqual(p.stderr.count("MB free"), 1, p.stderr)      # one disk, said once
        self.assertIn("500 MB free", p.stderr)
        self.assertIn("paccache -rk1", p.stderr)
        self.assertIn("snapper delete", p.stderr)

    def test_full_cache_disk_on_its_own_stops_too(self):
        root, cache = os.path.join(self.tmp, "root"), os.path.join(self.tmp, "cache")
        p, _, _ = self.space({root: ("/dev/a", 10 * 1024 * 1024), cache: ("/dev/b", 100 * 1024)})
        self.assertNotIn("OK", p.stdout)
        self.assertIn(cache + " has 100 MB free", p.stderr)

    def test_unreadable_df_does_not_block(self):
        p, _, _ = self.space({})                                           # df fails for every folder
        self.assertIn("OK", p.stdout, p.stderr)

    # ---- battery
    def supply(self, name, **attrs):
        for k, v in attrs.items():
            self.write(os.path.join(self.tmp, "sys", "class", "power_supply", name, k), str(v) + "\n")

    def battery(self):
        return self.call("battery_ok && echo OK")

    def test_low_battery_without_charger_stops(self):
        self.supply("BAT0", type="Battery", capacity=20, status="Discharging", present=1)
        self.supply("AC", type="Mains", online=0)
        p = self.battery()
        self.assertNotIn("OK", p.stdout)
        self.assertIn("battery is at 20%", p.stderr)
        self.assertIn("Plug in the charger", p.stderr)

    def test_low_battery_with_any_charger_goes_on(self):
        self.supply("BAT0", type="Battery", capacity=20, status="Discharging")
        self.supply("ucsi-source-psy-USBC000:001", type="USB", online=1)      # USB-C charger
        self.assertIn("OK", self.battery().stdout)

    def test_battery_states_that_mean_plugged_in(self):
        for status in ("Charging", "Full", "Not charging"):
            self.supply("BAT0", type="Battery", capacity=10, status=status)
            self.assertIn("OK", self.battery().stdout, status)

    def test_enough_battery_and_desktops_go_on(self):
        self.assertIn("OK", self.battery().stdout)                              # no power_supply folder
        self.supply("hid-00:11:22:33:44:55-battery", type="Battery", scope="Device", capacity=5,
                    status="Discharging")                                       # a game pad on a desktop
        self.assertIn("OK", self.battery().stdout)
        self.supply("BAT0", type="Battery", capacity=55, status="Discharging")
        self.assertIn("OK", self.battery().stdout)
        self.supply("BAT0", type="Battery", capacity=55, status="Discharging", present=0)
        self.assertIn("OK", self.battery().stdout)

    def test_battery_limit_can_be_changed(self):
        self.supply("BAT0", type="Battery", capacity=40, status="Discharging")
        self.assertIn("OK", self.battery().stdout)
        p = self.call("battery_ok && echo OK", TIEGUANYIN_MIN_BATTERY="50")
        self.assertNotIn("OK", p.stdout)

    # ---- kept awake while pacman runs
    def fake_inhibit(self, list_rc=0):
        self.fake("inhibit", 'if [ "$1" = --list ]; then exit %d; fi\n'
                             'while [ $# -gt 0 ]; do case "$1" in --*) shift ;; *) break ;; esac; done\n'
                             'exec "$@"' % list_rc)

    def test_pacman_runs_inside_the_keep_awake_lock(self):
        self.fake_inhibit()
        self.fake("pacman", "exit 7")
        p = self.call("run_pacman -Syu || echo RC=$?", TIEGUANYIN_INHIBIT="inhibit")
        self.assertIn("RC=7", p.stdout)                                          # pacman's own code comes back
        calls = open(self.log).read().splitlines()
        lock = [c for c in calls if c.startswith("inhibit --what")][0]
        for what in ("sleep", "shutdown", "idle", "handle-lid-switch", "handle-power-key"):
            self.assertIn(what, lock)
        self.assertIn("--mode=block pacman -Syu", lock)
        self.assertIn("pacman -Syu", calls)

    def test_plain_pacman_when_the_lock_cannot_be_had(self):
        self.fake_inhibit(list_rc=1)                                             # no login manager (chroot)
        self.fake("pacman", "exit 0")
        p = self.call("run_pacman -Syu && echo RC=0", TIEGUANYIN_INHIBIT="inhibit")
        self.assertIn("RC=0", p.stdout)
        calls = open(self.log).read().splitlines()
        self.assertFalse([c for c in calls if c.startswith("inhibit --what")], calls)
        self.assertIn("pacman -Syu", calls)
        p = self.call("run_pacman -Syu && echo RC=0")                            # no such tool at all
        self.assertIn("RC=0", p.stdout)

    # ---- when pacman stops
    def test_failure_advice(self):
        p = self.call("update_failed 1 42")
        self.assertIn("pacman stopped with code 1", p.stderr)
        self.assertIn("snapshot #42", p.stderr)
        self.assertNotIn("Ctrl+C", p.stderr)
        self.assertNotIn("yutu-mirrors", p.stderr)
        self.fake("yutu-mirrors", "exit 0")
        p = self.call("update_failed 130 ''")
        self.assertIn("Ctrl+C", p.stderr)
        self.assertIn("sudo yutu-mirrors", p.stderr)
        self.assertNotIn("snapshot #", p.stderr)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_failed_update_still_checks_the_boot_files(self):
        self.write(os.path.join(self.tmp, "fstab"), "UUID=b /boot vfat rw 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "/dev/x /boot vfat rw 0 0\n")
        # pacman replaced the kernel, then stopped before the start-up image was rebuilt
        self.fake("pacman", 'case "$1" in -Q) exit 1 ;; -Syu) mkdir -p "%s/6.18.2-arch1-1"; '
                            'echo linux > "%s/6.18.2-arch1-1/pkgbase"; echo k > "%s/6.18.2-arch1-1/vmlinuz"; '
                            'echo k > "%s/vmlinuz-linux"; exit 1 ;; esac; exit 0'
                  % (self.mods, self.mods, self.mods, self.boot))
        self.fake("curl", "exit 7")
        self.fake("systemctl", "exit 0")
        p = self.call("update_system 0 || echo RC=$?")
        self.assertIn("RC=1", p.stdout, p.stderr)
        self.assertIn("pacman stopped with code 1", p.stderr)
        self.assertIn("Do NOT restart yet", p.stderr)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_low_battery_stops_before_pacman(self):
        self.supply("BAT0", type="Battery", capacity=8, status="Discharging")
        self.fake("pacman", "exit 0")
        p = self.call("update_system 0 && echo RC=0")
        self.assertNotIn("RC=0", p.stdout)
        self.assertIn("nothing was changed", p.stderr)
        calls = open(self.log).read().splitlines()
        self.assertFalse([c for c in calls if c.startswith("pacman -S")], calls)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_update_order_keyring_first_and_boot_check(self):
        self.write(os.path.join(self.tmp, "fstab"), "UUID=b /boot vfat rw 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "/dev/x /boot vfat rw 0 0\n")
        self.fake("checkupdates", 'echo "archlinux-keyring 1-1 -> 2-1"; echo "linux 6.18.1 -> 6.18.2"')
        # pacman -Syu "installs" the new kernel but leaves no start-up image
        self.fake("pacman", 'case "$1" in -Q) exit 1 ;; -Syu) mkdir -p "%s/6.18.2-arch1-1"; '
                            'echo linux > "%s/6.18.2-arch1-1/pkgbase"; echo k > "%s/6.18.2-arch1-1/vmlinuz"; '
                            'echo k > "%s/vmlinuz-linux" ;; esac; exit 0'
                  % (self.mods, self.mods, self.mods, self.boot))
        self.fake("curl", "exit 7")
        self.fake("systemctl", "exit 0")
        p = self.call("update_system 0 || echo RC=$?", TIEGUANYIN_BOOT=self.boot)
        calls = [c for c in open(self.log).read().splitlines() if c.startswith("pacman")]
        self.assertEqual(calls[:2], ["pacman -Sy --needed archlinux-keyring", "pacman -Syu"], calls)
        self.assertIn("RC=3", p.stdout, p.stderr)
        self.assertIn("Do NOT restart yet", p.stderr)

    @unittest.skipUnless(os.geteuid() == 0, "the update itself needs root")
    def test_update_stops_when_boot_is_not_mounted(self):
        self.write(os.path.join(self.tmp, "fstab"), "UUID=b /boot vfat rw 0 2\n")
        self.write(os.path.join(self.tmp, "mounts"), "/dev/x / ext4 rw 0 0\n")
        self.fake("pacman", "exit 0")
        p = self.call("update_system 0 && echo RC=0")
        self.assertNotIn("RC=0", p.stdout)
        self.assertIn("nothing was changed", p.stderr)
        calls = open(self.log).read().splitlines()
        self.assertFalse([c for c in calls if c.startswith("pacman -S")], calls)


if __name__ == "__main__":
    unittest.main()
