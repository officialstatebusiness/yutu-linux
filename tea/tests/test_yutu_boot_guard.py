#!/usr/bin/env python3
"""yutu-boot-guard and its pacman hook: a kernel update is stopped before it starts when the boot partition
listed in /etc/fstab is not mounted or /boot is too full, whoever runs pacman. Runs anywhere with bash (macOS bash 3.2 included)."""
import configparser
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TEA = os.path.join(HERE, "..")
SCRIPT = os.path.join(TEA, "bin", "yutu-boot-guard")
HOOK = os.path.join(TEA, "share", "pacman-hooks", "90-yutu-boot-guard.hook")
INSTALL = os.path.join(TEA, "..", "os", "archiso", "airootfs", "usr", "local", "bin", "yutu-install")
BASH = shutil.which("bash") or "/bin/bash"

ESP_FSTAB = "# <file system> <dir> <type> <options> <dump> <pass>\nUUID=r / btrfs rw,subvol=/@ 0 0\nUUID=B /boot vfat rw,relatime 0 2\n"


class BootGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-bootguard-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # A boot folder and a "df" of our own: the tests never look at the real /boot or the host's disks.
        self.boot = os.path.join(self.tmp, "boot")
        self.fakebin = os.path.join(self.tmp, "fakebin")
        os.mkdir(self.boot)
        os.mkdir(self.fakebin)
        self.free_mb(4096)

    def df(self, body):
        path = os.path.join(self.fakebin, "df")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)

    def free_mb(self, mb):
        self.df("echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
                "echo '/dev/fake 524288 1 %d 50%% /boot'" % (mb * 1024))

    def image(self, name, mb):
        path = os.path.join(self.boot, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.truncate(mb * 1024 * 1024)

    def guard(self, fstab=ESP_FSTAB, mounts="/dev/x /boot vfat rw 0 0\n", **extra):
        for name, text in (("fstab", fstab), ("mounts", mounts)):
            if text is not None:
                with open(os.path.join(self.tmp, name), "w") as f:
                    f.write(text)
        env = {"PATH": self.fakebin + ":/usr/bin:/bin", "YUTU_FSTAB": os.path.join(self.tmp, "fstab"),
               "YUTU_MOUNTS": os.path.join(self.tmp, "mounts"), "YUTU_BOOT_DIR": self.boot}
        env.update(extra)
        return subprocess.run([BASH, SCRIPT], capture_output=True, text=True, timeout=30, env=env)

    def test_mounted_boot_goes_on(self):
        p = self.guard(ESP_FSTAB, "/dev/nvme0n1p2 / btrfs rw 0 0\n/dev/nvme0n1p1 /boot vfat rw 0 0\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")

    def test_unmounted_boot_stops_the_update(self):
        p = self.guard(ESP_FSTAB, "/dev/nvme0n1p2 / btrfs rw 0 0\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("/boot is not mounted", p.stderr)
        self.assertIn("Nothing was changed", p.stderr)
        self.assertIn("sudo mount /boot", p.stderr)

    def test_efi_and_boot_efi_layouts(self):
        for where in ("/efi", "/boot/efi"):
            p = self.guard("UUID=B %s vfat rw 0 2\n" % where, "/dev/x / ext4 rw 0 0\n")
            self.assertEqual(p.returncode, 1, where)
            self.assertIn("sudo mount " + where, p.stderr)

    def test_automount_counts_as_mounted(self):
        # x-systemd.automount: the autofs entry is there until first use, and pacman's access mounts it
        p = self.guard("UUID=B /boot vfat rw,noatime,x-systemd.automount 0 2\n",
                       "/dev/x / ext4 rw 0 0\nsystemd-1 /boot autofs rw 0 0\n")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_noauto_and_other_layouts_are_left_alone(self):
        self.assertEqual(self.guard("UUID=B /boot vfat noauto,rw 0 2\n", "").returncode, 0)
        self.assertEqual(self.guard("UUID=r / ext4 rw 0 1\n", "/dev/x / ext4 rw 0 0\n").returncode, 0)  # /boot on /
        self.assertEqual(self.guard("#UUID=B /boot vfat rw 0 2\n\n", "").returncode, 0)

    def test_unreadable_files_never_block(self):
        self.assertEqual(self.guard(None, None).returncode, 0)
        self.assertEqual(self.guard(ESP_FSTAB, None).returncode, 0)

    # ---- free space where the kernel and start-up images are written
    def test_full_boot_stops_the_update_and_says_why(self):
        self.image("vmlinuz-linux", 15)
        self.image("initramfs-linux.img", 30)
        self.image("initramfs-linux-fallback.img", 150)
        self.image("EFI/other/loader.efi", 40)
        self.free_mb(20)
        p = self.guard()
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("20 MB free", p.stderr)
        self.assertIn("needs 98 MB", p.stderr)  # half of the 195 MB of images
        self.assertIn("Nothing was changed", p.stderr)
        self.assertIn("fallback", p.stderr)
        self.assertIn("sudo pacman -R", p.stderr)
        listed = [line.split()[-1] for line in p.stderr.splitlines() if " MB  " in line]
        self.assertEqual(listed, [os.path.join(self.boot, n) for n in (
            "initramfs-linux-fallback.img", "EFI/other/loader.efi", "initramfs-linux.img", "vmlinuz-linux")])

    def test_enough_room_goes_on_quietly(self):
        self.image("vmlinuz-linux", 15)
        self.image("initramfs-linux.img", 200)
        self.free_mb(108)  # free + 215 >= 215 * 1.5
        p = self.guard()
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.free_mb(107)
        self.assertEqual(self.guard().returncode, 1)

    def test_floor_of_64_mb(self):
        self.image("vmlinuz-linux", 15)
        self.free_mb(64)
        self.assertEqual(self.guard().returncode, 0)
        self.free_mb(63)
        p = self.guard()
        self.assertEqual(p.returncode, 1)
        self.assertIn("needs 64 MB", p.stderr)

    def test_boot_on_the_main_disk_is_checked_too(self):
        self.free_mb(3)
        p = self.guard("UUID=r / ext4 rw 0 1\n", "/dev/x / ext4 rw 0 0\n")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("3 MB free", p.stderr)

    def test_unreadable_fstab_still_checks_the_space(self):
        self.free_mb(3)
        self.assertEqual(self.guard(None, None).returncode, 1)

    def test_not_mounted_is_reported_before_space(self):
        self.free_mb(3)
        p = self.guard(mounts="/dev/x / ext4 rw 0 0\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("/boot is not mounted", p.stderr)
        self.assertNotIn("MB free", p.stderr)

    def test_the_needed_room_can_be_set(self):
        self.image("initramfs-linux.img", 400)
        self.free_mb(10)
        self.assertEqual(self.guard(YUTU_BOOT_MIN_FREE_MB="0").returncode, 0)
        self.assertEqual(self.guard(YUTU_BOOT_MIN_FREE_MB="010").returncode, 0)  # ten, not eight
        p = self.guard(YUTU_BOOT_MIN_FREE_MB="11")
        self.assertEqual(p.returncode, 1)
        self.assertIn("needs 11 MB", p.stderr)
        p = self.guard(YUTU_BOOT_MIN_FREE_MB="lots")
        self.assertEqual(p.returncode, 1)
        self.assertIn("not a whole number", p.stderr)
        self.assertIn("needs 200 MB", p.stderr)

    def test_space_that_cannot_be_measured_never_blocks(self):
        for body in ("exit 1", "echo nonsense", "echo h; echo '/dev/fake - - - - /boot'"):
            self.df(body)
            p = self.guard()
            self.assertEqual(p.returncode, 0, body)
            self.assertIn("could not measure", p.stderr, body)

    # ---- the hook
    def test_hook_runs_before_a_kernel_change_and_can_cancel_it(self):
        cp = configparser.ConfigParser(allow_no_value=True, strict=False)
        cp.optionxform = str
        with open(HOOK) as f:
            text = "".join(line for line in f if not line.startswith("#"))
        cp.read_string(text)
        self.assertEqual(cp["Trigger"]["Type"], "Path")
        self.assertEqual(cp["Trigger"]["Target"], "usr/lib/modules/*/vmlinuz")
        self.assertEqual(cp["Action"]["When"], "PreTransaction")
        self.assertIn("AbortOnFail", cp["Action"])
        self.assertEqual(cp["Action"]["Exec"], "/usr/local/bin/yutu-boot-guard")
        self.assertIn("Install", text)
        self.assertIn("Upgrade", text)

    def test_hook_reaches_only_the_installed_system(self):
        # Not in the live image's /etc/pacman.d/hooks: pacman would run it inside the empty new disk while
        # the installer fills it, where the guard does not exist yet, and cancel the install.
        self.assertFalse(os.path.exists(os.path.join(TEA, "etc", "pacman.d")))
        with open(INSTALL) as f:
            text = f.read()
        self.assertIn('"$SHARE/pacman-hooks/90-yutu-boot-guard.hook" "$TARGET/etc/pacman.d/hooks/"', text)
        self.assertLess(text.index('in_target pacman -Syu --needed --noconfirm "${PKGS[@]}"'),
                        text.index("90-yutu-boot-guard.hook"))


if __name__ == "__main__":
    unittest.main()
