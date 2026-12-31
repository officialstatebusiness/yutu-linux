#!/usr/bin/env python3
"""Tests for yutu-report. Runs anywhere (including macOS):
    python3 tea/tests/test_yutu_report.py
No real command runs: every outside command goes through a fake runner that records
it, and "USB partitions" are temporary folders."""

import configparser
import contextlib
import datetime
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(HERE, "..", "bin", "yutu-report")
DESKTOP = os.path.join(HERE, "..", "applications", "org.yutu.SaveReport.desktop")
DOCK_LIB = os.path.join(REPO, "desktop", "full-moon", "system", "usr", "local", "lib", "yutu-dock")


def load():
    loader = importlib.machinery.SourceFileLoader("yutu_report", SCRIPT)
    spec = importlib.util.spec_from_loader("yutu_report", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


R = load()
NOW = datetime.datetime(2026, 12, 18, 14, 30, 5)

KERNEL = "\n".join(["[    0.%06d] boot line %d" % (i, i) for i in range(40)] + [
    "[   12.000001] irq 16: nobody cared (try booting with the \"irqpoll\" option)",
    "[   12.000002] CPU: 3 PID: 0 Comm: swapper/3",
    "[   12.000003] handlers:",
    "[   12.000004] [<000000003b1c>] i801_isr [i2c_i801]",
    "[   12.000005] Disabling IRQ #16",
] + ["[   13.%06d] after line %d" % (i, i) for i in range(60)]) + "\n"

INTERRUPTS = ("           CPU0       CPU1\n"
              "  0:         10          0  IR-IO-APIC    2-edge      timer\n"
              " 16:     100000          0  IR-IO-APIC   16-fasteoi   i801_smbus, idma64.0\n"
              "NMI:          0          0   Non-maskable interrupts\n")


class Result:
    pass


class FakeRun:
    """Answers like the real tools on a laptop started from a Yutu stick (sdb)."""

    def __init__(self, kernel=KERNEL, journal_ok=True, dmesg_ok=False, pkexec_ok=True, lsblk=None,
                 mounts=None, mount_fails=(), bootmnt="/dev/sdb"):
        self.kernel, self.journal_ok, self.dmesg_ok, self.pkexec_ok = kernel, journal_ok, dmesg_ok, pkexec_ok
        self.lsblk = lsblk if lsblk is not None else []
        self.mounts = mounts or {}
        self.mount_fails = set(mount_fails)
        self.bootmnt = bootmnt
        self.calls = []

    def __call__(self, argv, timeout=None):
        self.calls.append(list(argv))
        a = argv
        if a[0] == "journalctl" and "-k" in a:
            return (0, self.kernel) if self.journal_ok else (0, "-- No entries --\n")
        if a[0] == "journalctl" and "--user" in a and "yutu-quick.service" in a:
            uj = getattr(self, "user_journal", "[ 5.0] yutu-quick[900]: ready\n")
            return (0, uj) if uj else (1, "No journal files were found.\n")
        if a[0] == "journalctl" and "_SYSTEMD_USER_UNIT=yutu-quick.service" in a:
            sj = getattr(self, "system_journal", None)
            return (0, sj) if sj else (0, "-- No entries --\n")
        if a[0] == "dmesg":
            return (0, self.kernel) if self.dmesg_ok else (1, "dmesg: read kernel buffer failed: Operation not permitted")
        if a[0] == "pkexec":
            return (0, self.kernel) if self.pkexec_ok else (126, "Not authorized")
        if a[:2] == ["cat", "/proc/interrupts"]:
            return 0, INTERRUPTS
        if a[:2] == ["cat", "/proc/cmdline"]:
            return 0, "archisobasedir=yutu archisolabel=YUTU_202612 quiet splash rootdelay=60\n"
        if a[0] == "lspci" and a[1:] == ["-k"]:
            return 0, ("00:02.0 VGA compatible controller: Intel Corporation Device a7a0\n"
                       "\tKernel driver in use: i915\n"
                       "01:00.0 3D controller: NVIDIA Corporation Device 28e0\n"
                       "\tKernel modules: nouveau\n"
                       "00:1f.4 SMBus: Intel Corporation Device 51a3\n"
                       "\tKernel driver in use: i801_smbus\n")
        if a[0] == "systemctl" and "--failed" in a and "--user" not in a:
            return 0, "bluetooth.service loaded failed failed Bluetooth service\n"
        if a[0] == "nmcli" and a[1:] == ["device"]:
            return 0, "DEVICE  TYPE  STATE\nwlan0  wifi  disconnected\n"
        if a[0] == "lsblk":
            return 0, json.dumps({"blockdevices": self.lsblk})
        if a[0] == "findmnt" and "/run/archiso/bootmnt" in a:
            return (0, self.bootmnt + "\n") if self.bootmnt else (1, "")
        if a[:2] == ["udisksctl", "mount"]:
            dev = a[a.index("-b") + 1]
            if dev in self.mount_fails or dev not in self.mounts:
                return 1, "Error mounting %s: Not authorized" % dev
            return 0, "Mounted %s at %s\n" % (dev, self.mounts[dev])
        if a[:2] == ["udisksctl", "unmount"]:
            return 0, "Unmounted\n"
        if a[0] == "notify-send":
            return 0, "7\n"
        return 0, "output of %s\n" % " ".join(a)


def which_from(names):
    return lambda n, path=None: ("/usr/bin/" + n) if n in names else None


ALL_TOOLS = {"lspci", "lsusb", "rfkill", "nmcli", "iw", "ip", "uname", "systemctl", "journalctl", "systemd-analyze",
             "pkexec", "notify-send", "udisksctl", "lsblk", "findmnt", "gongfu", "tail"}


def dev(name, typ="part", pk=None, fs=None, label=None, parttype=None, tran=None, rm=False, mp=None):
    return {"name": name, "path": "/dev/" + name, "pkname": pk, "type": typ, "fstype": fs, "label": label,
            "parttype": parttype, "mountpoint": mp, "tran": tran, "rm": rm, "hotplug": rm, "size": 1}


def laptop(extra=()):
    """Internal NVMe with Windows (NTFS) + the Yutu stick sdb (hybrid ISO) + extras."""
    return [
        dev("nvme0n1", "disk", tran="nvme"),
        dev("nvme0n1p3", pk="nvme0n1", fs="ntfs", label="Windows", parttype="ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"),
        dev("sdb", "disk", fs="iso9660", label="YUTU_202612", tran="usb", rm=True),
        dev("sdb1", pk="sdb", fs="iso9660", label="YUTU_202612", parttype="0x0"),
        dev("sdb2", pk="sdb", fs="vfat", label="EFIBOOT", parttype="0xef"),
    ] + list(extra)


class TestFacts(unittest.TestCase):
    def test_nobody_cared_with_context(self):
        irqs, text = R.nobody_cared(KERNEL)
        self.assertEqual(irqs, ["16"])
        self.assertIn("boot line 39", text)          # lines before
        self.assertIn("Disabling IRQ #16", text)     # lines after
        self.assertNotIn("boot line 5\n", text + "\n")
        self.assertEqual(R.nobody_cared("all fine\n"), ([], ""))

    def test_interrupt_rows(self):
        self.assertEqual(len(R.interrupt_rows(INTERRUPTS, ["16"])), 1)
        self.assertIn("i801_smbus", R.interrupt_rows(INTERRUPTS, ["16"])[0])

    def test_redact(self):
        self.assertEqual(R.redact("set psk=hunter2 ok"), "set psk=(hidden) ok")
        self.assertEqual(R.redact("Password: abc"), "Password: (hidden)")
        self.assertEqual(R.redact("irq 16: nobody cared"), "irq 16: nobody cared")

    def test_clip_keeps_start_and_end(self):
        t = "A" * 1000 + "B" * 1000
        c = R.clip(t, 200)
        self.assertTrue(c.startswith("A" * 100) and c.endswith("B" * 100))
        self.assertIn("left out", c)
        self.assertEqual(R.clip("short", 200), "short")

    def test_kernel_from_journal_without_root(self):
        run = FakeRun()
        how, text = R.kernel_messages(run, which=which_from(ALL_TOOLS))
        self.assertEqual(how, "journalctl -k -b")
        self.assertFalse(any(c[0] == "pkexec" for c in run.calls))

    def test_kernel_pkexec_only_when_needed(self):
        run = FakeRun(journal_ok=False, dmesg_ok=False)
        how, _ = R.kernel_messages(run, which=which_from(ALL_TOOLS))
        self.assertIn("pkexec", how)
        self.assertEqual([c for c in run.calls if c[0] == "pkexec"][0][:2], ["pkexec", "dmesg"])
        run = FakeRun(journal_ok=False, dmesg_ok=True)
        self.assertEqual(R.kernel_messages(run, which=which_from(ALL_TOOLS))[0], "dmesg")
        run = FakeRun(journal_ok=False)
        how, _ = R.kernel_messages(run, allow_root=False, which=which_from(ALL_TOOLS))
        self.assertEqual(how, "unavailable")
        self.assertFalse(any(c[0] == "pkexec" for c in run.calls))

    def test_summary_never_says_none_when_it_could_not_look(self):
        class NoBus(FakeRun):
            def __call__(self, argv, timeout=None):
                if argv[:2] == ["systemctl", "--failed"]:
                    self.calls.append(list(argv))
                    return 1, "Failed to connect to bus: No such file or directory\n"
                return FakeRun.__call__(self, argv, timeout)
        tmp = tempfile.mkdtemp()
        try:
            text = R.build_report(NoBus(journal_ok=False, pkexec_ok=False), NOW, which_from(ALL_TOOLS),
                                  sysfs=tmp, dmi=tmp)
        finally:
            shutil.rmtree(tmp)
        summary = text.split("Kernel messages around")[0]
        self.assertIn("Failed system units: could not be checked (Failed to connect to bus", summary)
        self.assertNotIn("Failed system units: none", summary)
        self.assertIn("Kernel messages could not be read, so interrupt problems were not checked.", summary)
        self.assertNotIn("No 'irq NN: nobody cared'", summary)

    def test_report_contents(self):
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "card0", "device"))
            os.symlink("/sys/bus/pci/drivers/i915", os.path.join(tmp, "card0", "device", "driver"))
            run = FakeRun()
            text = R.build_report(run, NOW, which_from(ALL_TOOLS), sysfs=tmp, dmi=tmp)
        finally:
            shutil.rmtree(tmp)
        self.assertIn("irq 16: nobody cared", text.split("Kernel messages around")[0])  # in the summary
        self.assertIn("i801_smbus, idma64.0", text)
        self.assertIn("Failed system units: bluetooth.service", text)
        self.assertIn("card0: driver i915", text)
        self.assertIn("Kernel driver in use: i915", text)
        self.assertNotIn("SMBus", text.split("Graphics driver")[1].split("=====")[1])
        self.assertIn("(glxinfo is not installed)", text)
        for needed in (["lspci", "-nnk"], ["lsusb"], ["rfkill", "list"], ["nmcli", "device"], ["nmcli", "radio"],
                       ["iw", "dev"], ["ip", "link"], ["systemd-analyze"], ["gongfu", "--dry-run", "--no-id"],
                       ["tail", "-n", "20", "/var/log/yutu-boottime.log"],
                       ["journalctl", "-t", "yutu-bar", "-b", "--no-pager", "-o", "short-monotonic"]):
            self.assertIn(needed, run.calls, needed)
        show = [c for c in run.calls if c[:4] == ["systemctl", "--user", "show", "yutu-quick"]][0]
        for prop in ("ActiveEnterTimestamp", "NRestarts", "ExecMainStartTimestamp"):
            self.assertIn(prop, show)
        self.assertTrue(any(c[:5] == ["journalctl", "--user", "-u", "yutu-quick.service", "-b"] for c in run.calls))

    def test_quick_panel_log_from_user_journal(self):
        run = FakeRun()
        run.user_journal = "[ 5.0] yutu-quick[900]: ready\n"
        how, text = R.quick_panel_log(run)
        self.assertEqual((how, text), ("user journal", run.user_journal))
        self.assertFalse(any("_SYSTEMD_USER_UNIT=yutu-quick.service" in c for c in run.calls))

    def test_quick_panel_log_falls_back_to_system_journal(self):
        """A live session has no user journal files; the lines are in the system journal."""
        run = FakeRun()
        run.user_journal = None
        run.system_journal = "[ 5.0] yutu-quick[900]: ready\n"
        how, text = R.quick_panel_log(run)
        self.assertEqual(how, "system journal")
        self.assertIn("ready", text)
        call = [c for c in run.calls if "_SYSTEMD_USER_UNIT=yutu-quick.service" in c][0]
        self.assertEqual(call[:2], ["journalctl", "-b"])
        self.assertIn("USER_UNIT=yutu-quick.service", call)
        self.assertNotIn("--user", call)
        report = R.build_report(run, NOW, which_from(ALL_TOOLS), sysfs="/x", dmi="/x")
        self.assertIn("Quick panel log (system journal)", report)
        self.assertNotIn("No journal files were found", report)

    def test_quick_panel_log_none_says_so(self):
        run = FakeRun()
        run.user_journal = None
        how, text = R.quick_panel_log(run)
        self.assertEqual(how, "none")
        self.assertIn("no quick panel lines", text)

    def test_never_reads_secrets_or_home(self):
        run = FakeRun()
        R.build_report(run, NOW, which_from(ALL_TOOLS), sysfs="/nonexistent", dmi="/nonexistent")
        flat = " ".join(" ".join(c) for c in run.calls)
        for bad in ("system-connections", "--show-secrets", "-s", "connection show", "/home", "shadow", "psk"):
            self.assertNotIn(" %s " % bad if bad == "-s" else bad, " " + flat + " ")
        self.assertNotIn("product_serial", R.DMI_FIELDS)

    def test_missing_tools_are_noted(self):
        run = FakeRun()
        text = R.build_report(run, NOW, which_from({"journalctl", "systemctl"}), sysfs="/x", dmi="/x")
        self.assertIn("(lsusb is not installed)", text)
        self.assertIn("(iw is not installed)", text)
        self.assertFalse(any(c[0] == "lsusb" for c in run.calls))


class TestWhere(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def mnt(self, name):
        p = os.path.join(self.tmp, name)
        os.makedirs(p, exist_ok=True)
        return p

    def test_boot_disk_from_bootmnt_whole_disk_or_partition(self):
        devs = laptop()
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt="/dev/sdb")), "sdb")
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt="/dev/sdb1")), "sdb")

    def test_boot_disk_from_label_when_copied_to_ram(self):
        devs = laptop()
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt=""), "archisolabel=YUTU_202612 quiet"), "sdb")
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt=""), "quiet"), "")

    def test_boot_disk_from_search_uuid_when_copied_to_ram(self):
        # Yutu's boot entries carry archisosearchuuid= (os/archiso/efiboot, syslinux), not archisolabel=
        devs = laptop()
        for d in devs:
            if d["fstype"] == "iso9660":
                d["uuid"] = "2026-12-18-02-30-00-00"
        line = "archisobasedir=yutu archisosearchuuid=2026-12-18-02-30-00-00 quiet"
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt=""), line), "sdb")
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt=""), "archisosearchuuid=1999-01-01-00-00-00-00"), "")
        run = FakeRun()
        R.block_devices(run)
        self.assertIn("UUID", [c for c in run.calls if c[0] == "lsblk"][0][-1].split(","))

    def test_boot_disk_copied_to_ram_with_the_same_iso_on_two_disks_is_unknown(self):
        # Same rule as report-on-boot-stick.sh: the ISO also in the disc drive (or on a loop device)
        # means no telling which disk Yutu started from. A mounted bootmnt still decides.
        line = "archisobasedir=yutu archisosearchuuid=2026-12-18-02-30-00-00 archisolabel=YUTU_202612"
        for extra in (dev("sr0", "rom", fs="iso9660", label="YUTU_202612"),
                      dev("loop0", "loop", fs="iso9660", label="YUTU_202612")):
            devs = laptop([extra])
            for d in devs:
                if d["fstype"] == "iso9660":
                    d["uuid"] = "2026-12-18-02-30-00-00"
            devs = [extra] + devs                   # lsblk order must not matter
            self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt=""), line), "", extra["name"])
            self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt="/dev/sdb1"), line), "sdb", extra["name"])

    def test_another_drives_efi_partition_is_not_used(self):
        devs = laptop([dev("sdc", "disk", tran="usb", rm=True),
                       dev("sdc1", pk="sdc", fs="vfat", label="EFI", parttype="0xef"),
                       dev("sdc2", pk="sdc", fs="vfat", label="ESP", parttype="C12A7328-F81F-11D2-BA4B-00A0C93EC93B"),
                       dev("sdc3", pk="sdc", fs="exfat", label="DATA", parttype="0x7")])
        self.assertEqual([d["name"] for _, d in R.candidates(devs, "sdb")], ["sdc3", "sdb2"])

    def test_order_visible_stick_partition_then_drive_then_efi(self):
        devs = laptop([dev("sdb3", pk="sdb", fs="vfat", label="REPORTS", parttype="0x0c"),
                       dev("sdc", "disk", tran="usb", rm=True),
                       dev("sdc1", pk="sdc", fs="exfat", label="PHOTOS", parttype="0x7")])
        kinds = [(k, d["name"]) for k, d in R.candidates(devs, "sdb")]
        self.assertEqual(kinds, [("stick", "sdb3"), ("drive", "sdc1"), ("stick-efi", "sdb2")])

    def test_internal_disk_is_never_used(self):
        names = [d["name"] for _, d in R.candidates(laptop(), "sdb")]
        self.assertNotIn("nvme0n1p3", names)
        self.assertEqual(names, ["sdb2"])
        # an old lsblk that says "0"/"1"
        devs = laptop([dev("sdd", "disk", tran="sata", rm="0"), dev("sdd1", pk="sdd", fs="ntfs")])
        self.assertNotIn("sdd1", [d["name"] for _, d in R.candidates(devs, "sdb")])
        devs = laptop([dev("mmcblk0", "disk", rm="1"), dev("mmcblk0p1", pk="mmcblk0", fs="vfat")])
        self.assertIn("mmcblk0p1", [d["name"] for _, d in R.candidates(devs, "sdb")])

    def test_saves_on_the_stick_efi_partition_and_unmounts(self):
        efi = self.mnt("efi")
        run = FakeRun(lsblk=laptop(), mounts={"/dev/sdb2": efi})
        kind, path, _ = R.save(b"report", "r.txt", laptop(), "sdb", run, self.home, free=lambda p: 6 << 20)
        self.assertEqual(kind, "stick-efi")
        self.assertEqual(path, os.path.join(efi, "Yutu reports", "r.txt"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"report")
        self.assertFalse(os.path.exists(path + ".part"))
        names = [c[:2] for c in run.calls]
        self.assertEqual(names, [["udisksctl", "mount"], ["sync"], ["udisksctl", "unmount"]])
        self.assertIn("plug the stick", R.message(kind, path, ""))

    def test_already_mounted_is_left_mounted(self):
        efi = self.mnt("efi")
        devs = laptop()
        devs[-1]["mountpoint"] = efi
        run = FakeRun()
        kind, path, _ = R.save(b"x", "r.txt", devs, "sdb", run, self.home, free=lambda p: 6 << 20)
        self.assertEqual(kind, "stick-efi")
        self.assertFalse(any(c[0] == "udisksctl" for c in run.calls))

    def test_full_partition_falls_through_to_home(self):
        efi = self.mnt("efi")
        run = FakeRun(mounts={"/dev/sdb2": efi})
        log = []
        kind, path, _ = R.save(b"x" * 1000, "r.txt", laptop(), "sdb", run, self.home, free=lambda p: 1000, log=log)
        self.assertEqual(kind, "home")
        self.assertEqual(path, os.path.join(self.home, "r.txt"))
        self.assertIn(["udisksctl", "unmount", "-b", "/dev/sdb2"], run.calls)
        self.assertIn("not enough free space", log[0])
        self.assertFalse(os.path.exists(os.path.join(efi, "Yutu reports", "r.txt")))
        self.assertIn("forgets this file", R.message(kind, path, "", live=True))

    def test_mount_refused_tries_next(self):
        usb = self.mnt("usb")
        devs = laptop([dev("sdc", "disk", tran="usb", rm=True), dev("sdc1", pk="sdc", fs="vfat", label="KEY")])
        run = FakeRun(mounts={"/dev/sdc1": usb, "/dev/sdb2": self.mnt("efi")}, mount_fails={"/dev/sdc1"})
        kind, path, _ = R.save(b"x", "r.txt", devs, "sdb", run, self.home, free=lambda p: 6 << 20)
        self.assertEqual(kind, "stick-efi")

    def test_other_drive_message_names_it(self):
        usb = self.mnt("usb")
        devs = laptop([dev("sdc", "disk", tran="usb", rm=True), dev("sdc1", pk="sdc", fs="vfat", label="KEY")])
        run = FakeRun(mounts={"/dev/sdc1": usb})
        kind, path, label = R.save(b"x", "r.txt", devs, "sdb", run, self.home, free=lambda p: 6 << 20)
        self.assertEqual((kind, label), ("drive", "KEY"))
        self.assertEqual(R.message(kind, path, label),
                         "Report saved on the USB drive \"KEY\", folder \"Yutu reports\". Shut down, then plug "
                         "that drive into your other computer.")

    def test_visible_stick_partition_message(self):
        self.assertEqual(R.message("stick", "/x", ""),
                         "Report saved on the USB stick, folder \"Yutu reports\". Shut down, then plug the stick "
                         "into your other computer.")
        self.assertTrue(R.message("stick-efi", "/x", "").startswith(R.message("stick", "/x", "")))
        self.assertIn("READING-REPORTS.md", R.message("stick-efi", "/x", ""))
        self.assertTrue(os.path.isfile(os.path.join(REPO, "docs", "READING-REPORTS.md")))

    def put(self, folder, names, size=10):
        os.makedirs(folder, exist_ok=True)
        for n in names:
            with open(os.path.join(folder, n), "wb") as f:
                f.write(b"x" * size)

    def test_keeps_only_the_newest_five_on_the_stick(self):
        efi = self.mnt("efi")
        folder = os.path.join(efi, "Yutu reports")
        old = ["yutu-report-2026-12-%02d-120000.txt" % d for d in range(10, 17)]  # 7 old reports
        self.put(folder, old + ["yutu-report-2026-12-09-120000.txt.part", "my notes.txt"])
        run = FakeRun(mounts={"/dev/sdb2": efi})
        log = []
        kind, path, _ = R.save(b"new", "yutu-report-2026-12-18-143005.txt", laptop(), "sdb", run, self.home,
                               free=lambda p: 6 << 20, log=log)
        self.assertEqual(kind, "stick-efi")
        left = sorted(os.listdir(folder))
        self.assertEqual([n for n in left if n.startswith("yutu-report-")],
                         old[-4:] + ["yutu-report-2026-12-18-143005.txt"])
        self.assertIn("my notes.txt", left)  # never anything that is not one of its own reports
        self.assertEqual(sum("removed the old report" in l for l in log), 3)

    def test_removes_more_old_reports_when_space_is_short(self):
        efi = self.mnt("efi")
        folder = os.path.join(efi, "Yutu reports")
        self.put(folder, ["yutu-report-2026-12-%02d-120000.txt" % d for d in (15, 16, 17)], size=100000)
        run = FakeRun(mounts={"/dev/sdb2": efi})

        def free(_p):  # 50 kB over the margin, plus 100 kB for every old report removed
            return R.SPACE_MARGIN + 50000 + 100000 * (3 - len(os.listdir(folder)))
        # 230 kB fits only after two old reports are removed
        kind, path, _ = R.save(b"n" * 230000, "yutu-report-2026-12-18-143005.txt", laptop(), "sdb", run, self.home,
                               free=free)
        self.assertEqual(kind, "stick-efi")
        self.assertEqual(sorted(os.listdir(folder)),
                         ["yutu-report-2026-12-17-120000.txt", "yutu-report-2026-12-18-143005.txt"])

    def test_old_reports_stay_when_the_new_one_cannot_fit_anyway(self):
        efi = self.mnt("efi")
        folder = os.path.join(efi, "Yutu reports")
        old = ["yutu-report-2026-12-%02d-120000.txt" % d for d in range(12, 17)]
        self.put(folder, old, size=1000)
        run = FakeRun(mounts={"/dev/sdb2": efi})
        log = []
        # 5 kB would come back from removing all five; the new report needs far more.
        kind, path, _ = R.save(b"n" * 300000, "yutu-report-2026-12-18-143005.txt", laptop(), "sdb", run,
                               self.home, free=lambda p: R.SPACE_MARGIN + 1000, log=log)
        self.assertEqual(kind, "home")
        self.assertEqual(sorted(os.listdir(folder)), old)            # not one old report lost
        self.assertIn("does not fit on the stick even without the old reports; they are kept", " ".join(log))
        self.assertFalse(any("removed the old report" in l for l in log))

    def test_count_trim_happens_only_after_the_new_report_is_written(self):
        efi = self.mnt("efi")
        folder = os.path.join(efi, "Yutu reports")
        old = ["yutu-report-2026-12-%02d-120000.txt" % d for d in range(10, 17)]
        self.put(folder, old)
        run = FakeRun(mounts={"/dev/sdb2": efi})
        log = []
        with mock.patch.object(R, "write_file", side_effect=OSError(5, "Input/output error")):
            kind, _, _ = R.save(b"new", "yutu-report-2026-12-18-143005.txt", laptop(), "sdb", run, self.home,
                                free=lambda p: 6 << 20, log=log)
        self.assertIsNone(kind)
        self.assertEqual(sorted(os.listdir(folder)), old)            # the write failed: nothing removed
        self.assertIn("could not write to /dev/sdb2: input/output error", log)

    def test_failed_write_leaves_no_part_file(self):
        d = os.path.join(self.home, "out")
        os.makedirs(d)
        with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                R.write_file(d, "yutu-report-2026-12-18-143005.txt", b"data")
        self.assertEqual(os.listdir(d), [])

    def test_unknown_free_space_still_tries_the_write(self):
        efi = self.mnt("efi")
        run = FakeRun(mounts={"/dev/sdb2": efi})
        kind, path, _ = R.save(b"x", "r.txt", laptop(), "sdb", run, self.home, free=lambda p: None)
        self.assertEqual(kind, "stick-efi")

    def test_other_drives_reports_are_not_removed(self):
        usb = self.mnt("usb")
        folder = os.path.join(usb, "Yutu reports")
        old = ["yutu-report-2026-12-%02d-120000.txt" % d for d in range(10, 17)]
        self.put(folder, old)
        devs = laptop([dev("sdc", "disk", tran="usb", rm=True), dev("sdc1", pk="sdc", fs="vfat", label="KEY")])
        kind, _, _ = R.save(b"x", "yutu-report-2026-12-18-143005.txt", devs, "sdb", FakeRun(mounts={"/dev/sdc1": usb}),
                            self.home, free=lambda p: 6 << 20)
        self.assertEqual(kind, "drive")
        self.assertEqual(len(os.listdir(folder)), 8)

    def test_unmount_failure_is_logged_not_fatal(self):
        efi = self.mnt("efi")

        class Busy(FakeRun):
            def __call__(self, argv, timeout=None):
                if argv[:2] == ["udisksctl", "unmount"]:
                    self.calls.append(list(argv))
                    return 1, "Error unmounting /dev/sdb2: target is busy"
                return FakeRun.__call__(self, argv, timeout)
        run = Busy(mounts={"/dev/sdb2": efi})
        log = []
        kind, path, _ = R.save(b"x", "r.txt", laptop(), "sdb", run, self.home, free=lambda p: 6 << 20, log=log)
        self.assertEqual(kind, "stick-efi")
        self.assertTrue(os.path.isfile(path))
        self.assertIn("could not unmount /dev/sdb2", log[-1])

    def test_boot_disk_on_a_loop_image(self):
        """The image-file proof (losetup -P): the disk is type 'loop', its partitions are loopNpM."""
        devs = [dev("loop1", "loop", fs="iso9660", label="YUTU_202612"),
                dev("loop1p1", pk="loop1", fs="iso9660", label="YUTU_202612", parttype="0x0"),
                dev("loop1p2", pk="loop1", fs="vfat", label="ARCHISO_EFI", parttype="0xef")]
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt="/dev/loop1p1")), "loop1")
        self.assertEqual(R.boot_disk(devs, FakeRun(bootmnt="/dev/loop1")), "loop1")
        self.assertEqual([(k, d["name"]) for k, d in R.candidates(devs, "loop1")], [("stick-efi", "loop1p2")])
        self.assertEqual(R.stick_disk(devs, "/dev/loop1"), "loop1")
        self.assertEqual(R.stick_disk(devs, "/dev/loop1p2"), "loop1")
        self.assertEqual(R.stick_disk(devs, "/dev/sdz"), "")

    def test_stick_option_saves_on_that_image(self):
        devs = [dev("loop1", "loop", fs="iso9660", label="YUTU_202612"),
                dev("loop1p1", pk="loop1", fs="iso9660", label="YUTU_202612", parttype="0x0"),
                dev("loop1p2", pk="loop1", fs="vfat", label="ARCHISO_EFI", parttype="0xef")]
        efi = self.mnt("efi")
        run = FakeRun(lsblk=devs, mounts={"/dev/loop1p2": efi}, bootmnt="/dev/sr0")
        orig = R.free_bytes
        R.free_bytes = lambda p: 6 << 20
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                rc = R.main(["--quiet", "--no-root", "--stick", "/dev/loop1"], run=run,
                            which=which_from(ALL_TOOLS), env={"HOME": self.home}, now=NOW)
        finally:
            R.free_bytes = orig
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isfile(os.path.join(efi, "Yutu reports", "yutu-report-2026-12-18-143005.txt")))
        self.assertIn("folder \"Yutu reports\"", out.getvalue())
        self.assertIn(["udisksctl", "unmount", "-b", "/dev/loop1p2"], run.calls)


class TestTrim(unittest.TestCase):
    def test_the_report_just_written_is_never_the_one_removed(self):
        """A computer whose clock is behind names its new report older than the five already on the stick."""
        with tempfile.TemporaryDirectory() as tmp:
            old = ["yutu-report-2026-12-%02d-120000.txt" % d for d in range(21, 26)]
            new = "yutu-report-2025-01-01-000000.txt"
            for n in old + [new]:
                open(os.path.join(tmp, n), "w").close()
            R.trim_old(tmp, just_written=new)
            self.assertEqual(sorted(os.listdir(tmp)), sorted([new] + old[1:]))


class TestMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.efi = os.path.join(self.tmp, "efi")
        os.makedirs(self.efi)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_click_to_saved_notification(self):
        run = FakeRun(lsblk=laptop(), mounts={"/dev/sdb2": self.efi})
        orig = R.free_bytes
        R.free_bytes = lambda p: 6 << 20
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                rc = R.main([], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        finally:
            R.free_bytes = orig
        self.assertEqual(rc, 0)
        saved = os.path.join(self.efi, "Yutu reports", "yutu-report-2026-12-18-143005.txt")
        self.assertTrue(os.path.isfile(saved), out.getvalue())
        notes = [c for c in run.calls if c[0] == "notify-send"]
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0][-2:], ["Saving a report", "This takes up to a minute."])
        self.assertIn("--replace-id=7", notes[1])
        self.assertIn("--expire-time=20000", notes[1])
        self.assertNotIn("--expire-time=0", notes[1])
        self.assertEqual(notes[1][-2], "Report saved")
        self.assertEqual(notes[1][-1], "Folder \"Yutu reports\" on the USB stick:\n"
                                       "yutu-report-2026-12-18-143005.txt\n"
                                       "On another computer, ask for help to open it.")
        self.assertFalse(any(c[0] == "pkexec" for c in run.calls))

    def test_notices_are_short(self):
        """The popup shows about 45 letters a line and a few lines: title one line, the file name on a line of
        its own, the place and what to do in at most two more."""
        path = "/m/Yutu reports/yutu-report-2026-12-18-143005.txt"
        for kind, label in (("stick", ""), ("stick-efi", ""), ("drive", "KEY"), ("home", ""), (None, "")):
            for live in (False, True):
                for can_open in (False, True):
                    title, body = R.notice(kind, path if kind else None, label, live, can_open)
                    self.assertLessEqual(len(title), 20, title)
                    self.assertLessEqual(len(body), 150, body)
        self.assertEqual(R.notice("home", "/h/yutu-report-2026-12-18-143005.txt", ""),
                         ("Report saved", "yutu-report-2026-12-18-143005.txt\n"
                                          "in your home folder. Click to read it now."))
        self.assertEqual(R.notice("drive", "/m/r.txt", "KEY"),
                         ("Report saved", "Folder \"Yutu reports\" on \"KEY\":\nr.txt\n"
                                          "Click to read it now, or plug the drive into your other computer."))
        long_name = R.notice("drive", path, "MY VERY LONG HOLIDAY PHOTOS DRIVE")[1]
        self.assertLessEqual(len(long_name), 150, long_name)
        self.assertEqual(R.notice("stick", path, ""),
                         ("Report saved", "Folder \"Yutu reports\" on the USB stick:\n"
                                          "yutu-report-2026-12-18-143005.txt\n"
                                          "Click to read it now, or plug the stick into your other computer."))

    def test_home_notice_threatens_loss_only_on_the_usb_system(self):
        """D19: an installed Yutu keeps its home folder, so nothing there may sound as if the report goes away."""
        path = "/h/yutu-report-2026-12-18-143005.txt"
        for can_open in (False, True):
            here = R.notice("home", path, "", live=False, can_open=can_open)[1]
            usb = R.notice("home", path, "", live=True, can_open=can_open)[1]
            for word in ("USB", "keep", "lost", "shutdown"):
                self.assertNotIn(word, here)
            self.assertIn("lost at shutdown", usb)
            self.assertIn("plug in a USB drive", usb)
        self.assertEqual(R.message("home", path, ""),
                         "Report saved in your home folder as yutu-report-2026-12-18-143005.txt.")
        self.assertIn("forgets this file at shutdown", R.message("home", path, "", live=True))

    def test_live_is_read_from_the_running_system(self):
        self.assertTrue(R.is_live(self.tmp))
        self.assertFalse(R.is_live(os.path.join(self.tmp, "not there")))
        self.assertEqual(R.LIVE_MARK, "/run/archiso")

    def test_no_words_only_the_makers_understand(self):
        """D21: the owner has no "assistant there"."""
        path = "/m/yutu-report-2026-12-18-143005.txt"
        for kind in ("stick", "stick-efi", "drive", "home", None):
            for live in (False, True):
                text = R.message(kind, path, "KEY", live) + "".join(R.notice(kind, path, "KEY", live))
                self.assertNotIn("assistant", text)
        self.assertIn("ask for help to open it", R.notice("stick-efi", path, "")[1])

    def test_every_saved_notice_names_the_file(self):
        """Build #14 picture 29: the notice said only "Saved in your home folder"; it must name the file, and
        on a USB drive the folder too."""
        name = "yutu-report-2026-12-18-143005.txt"
        for kind, label in (("stick", ""), ("stick-efi", ""), ("drive", "KEY"), ("home", "")):
            body = R.notice(kind, "/x/" + name, label)[1]
            self.assertIn(name, body.splitlines(), kind)
            if kind != "home":
                self.assertIn("\"Yutu reports\"", body, kind)

    def test_final_notice_fits_the_popup(self):
        """mako: width 380, height 240. About 45 letters a line; title + body must fit in 5 lines."""
        import textwrap
        path = "/m/Yutu reports/yutu-report-2026-12-18-143005.txt"
        for kind, label in (("stick", ""), ("stick-efi", ""), ("drive", "MY VERY LONG HOLIDAY PHOTOS DRIVE"),
                            ("home", ""), (None, "")):
            for live in (False, True):
                for can_open in (False, True):
                    title, body = R.notice(kind, path if kind else None, label, live, can_open)
                    lines = sum(max(1, len(textwrap.wrap(part, 42))) for part in body.split("\n"))
                    self.assertLessEqual(1 + lines, 5, body)
        self.assertEqual(R.notice(None, None, None)[0], "Report not saved")

    def test_saved_but_almost_empty_is_said(self):
        run = FakeRun(lsblk=[], bootmnt="")
        err = io.StringIO()
        with mock.patch.object(R.Scrubber, "scrub", side_effect=IndexError("x")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = R.main([], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        self.assertEqual(rc, 3)
        self.assertIn(R.SAVED_EMPTY, err.getvalue())
        last = [c for c in run.calls if c[0] == "notify-send"][-1]
        self.assertEqual(last[-2], "Report saved, but almost empty")
        self.assertTrue(last[-1].startswith("A step failed, so it holds almost nothing; ask for help."))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "yutu-report-2026-12-18-143005.txt")))

    def test_print_into_a_closed_pipe_is_quiet(self):
        """'yutu-report --print | head': the reader goes away; no traceback (a real report is bigger than a pipe)."""
        sink = tempfile.TemporaryFile()

        class Closed:
            def write(self, _text):
                raise BrokenPipeError(32, "Broken pipe")

            def flush(self):
                pass

            def fileno(self):
                return sink.fileno()
        try:
            with mock.patch("sys.stdout", Closed()):
                rc = R.main(["--print"], run=FakeRun(), which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        finally:
            sink.close()
        self.assertEqual(rc, 0)

    def test_home_fallback_notice(self):
        run = FakeRun(lsblk=[], bootmnt="")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc = R.main([], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        self.assertEqual(rc, 0)
        last = [c for c in run.calls if c[0] == "notify-send"][-1]
        self.assertEqual(last[-2:], ["Report saved", R.NOTE_HOME % "yutu-report-2026-12-18-143005.txt"])
        self.assertIn("--expire-time=20000", last)

    # ---- D20: the first notice stays, a click opens the report, one run at a time
    def session(self):
        d = os.path.join(self.tmp, "session")
        os.makedirs(d, exist_ok=True)
        return {"HOME": self.tmp, "XDG_RUNTIME_DIR": d}

    def click(self, run, env, live=False, which=None, build=None):
        opened = []
        orig, orig_build = R.free_bytes, R.build_report
        R.free_bytes = lambda p: 6 << 20
        if build:
            R.build_report = build
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                rc = R.main([], run=run, which=which or which_from(ALL_TOOLS | {"xdg-open"}), env=env, now=NOW,
                            live=live, popen=lambda argv, **kw: opened.append((argv, kw)))
        finally:
            R.free_bytes, R.build_report = orig, orig_build
        notes = [c for c in run.calls if c[0] == "notify-send"]
        return rc, notes, opened, out.getvalue() + err.getvalue()

    def test_first_notice_stays_until_the_result(self):
        _rc, notes, _opened, _text = self.click(FakeRun(lsblk=[], bootmnt=""), self.session())
        self.assertEqual(len(notes), 2)
        wait = [int(a.split("=")[1]) for a in notes[0] if a.startswith("--expire-time=")]
        self.assertEqual(len(wait), 1)                       # not the desktop's own 5 or 6 seconds
        self.assertGreaterEqual(wait[0], 5 * 60 * 1000)
        self.assertIn("--replace-id=7", notes[1])

    def test_click_on_the_result_opens_the_report(self):
        class Clicked(FakeRun):
            def __call__(self, argv, timeout=None):
                rc, out = FakeRun.__call__(self, argv, timeout)
                if "--wait" in argv:
                    self.waited = timeout
                    return rc, out + "default\n"
                return rc, out
        run = Clicked(lsblk=[], bootmnt="")
        _rc, notes, opened, _text = self.click(run, self.session())
        self.assertIn("--action=default=Open", notes[1])
        self.assertNotIn("--wait", notes[0])
        self.assertGreater(run.waited, R.NOTE_EXPIRE_MS / 1000.0)     # the notice closes before the time-out
        saved = os.path.join(self.tmp, "yutu-report-2026-12-18-143005.txt")
        self.assertEqual(opened[0][0], ["xdg-open", saved])
        self.assertTrue(opened[0][1]["start_new_session"])
        # saved on the stick, which is unmounted by now: a read-only copy with the same words opens
        run = Clicked(lsblk=laptop(), mounts={"/dev/sdb2": self.efi})
        env = self.session()
        for _ in range(2):                                   # a second report in the same second is fine too
            _rc, _notes, opened, _text = self.click(run, env)
        copy = opened[0][0][1]
        self.assertTrue(copy.startswith(env["XDG_RUNTIME_DIR"]))
        self.assertEqual(os.stat(copy).st_mode & 0o777, 0o400)
        with open(copy, "rb") as a, \
                open(os.path.join(self.efi, "Yutu reports", os.path.basename(copy)), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(len(os.listdir(os.path.dirname(copy))), 1)

    def test_no_click_opens_nothing(self):
        _rc, notes, opened, _text = self.click(FakeRun(lsblk=[], bootmnt=""), self.session())
        self.assertIn("Click to read it now.", notes[1][-1])
        self.assertEqual(opened, [])

    def test_click_is_offered_only_when_it_works(self):
        for env, which in ((self.session(), which_from(ALL_TOOLS)),
                           ({"HOME": self.tmp}, which_from(ALL_TOOLS | {"xdg-open"}))):
            run = FakeRun(lsblk=laptop(), mounts={"/dev/sdb2": self.efi})
            _rc, notes, _opened, _text = self.click(run, env, which=which)
            self.assertNotIn("Click", notes[1][-1])
            self.assertFalse([a for a in notes[1] if a.startswith("--action")])

    def test_second_click_does_not_start_a_second_run(self):
        env = self.session()
        first = R.take_turn(env)
        self.assertTrue(first)
        run = FakeRun(lsblk=[], bootmnt="")
        rc, notes, _opened, _text = self.click(run, env)
        self.assertEqual(rc, 0)                              # not a failed start: the dock would report one
        self.assertEqual([n[-2:] for n in notes], [list(R.NOTE_BUSY)])
        self.assertEqual(run.calls, notes)                   # nothing collected, nothing saved
        self.assertFalse([n for n in os.listdir(self.tmp) if n.startswith("yutu-report-")])
        R.end_turn(first)
        rc, notes, _opened, _text = self.click(FakeRun(lsblk=[], bootmnt=""), env)
        self.assertEqual((rc, notes[-1][-2]), (0, "Report saved"))

    def test_turn_is_free_again_while_the_result_is_on_screen(self):
        env = self.session()
        seen = []

        class Look(FakeRun):
            def __call__(self, argv, timeout=None):
                if "--wait" in argv:
                    turn = R.take_turn(env)
                    seen.append(bool(turn))
                    R.end_turn(turn)
                return FakeRun.__call__(self, argv, timeout)
        self.click(Look(lsblk=[], bootmnt=""), env)
        self.assertEqual(seen, [True])

    def test_no_session_folder_still_saves(self):
        self.assertEqual(R.take_turn({}), "")
        self.assertEqual(R.reading_copy(b"x", "r.txt", {}), "")

    def test_a_crash_does_not_leave_saving_on_screen(self):
        def broken(*_a, **_k):
            raise RuntimeError("made up")
        run = FakeRun(lsblk=[], bootmnt="")
        env = self.session()
        with self.assertRaises(RuntimeError):
            self.click(run, env, build=broken)
        last = [c for c in run.calls if c[0] == "notify-send"][-1]
        self.assertIn("--replace-id=7", last)
        self.assertEqual(last[-2:], list(R.NOTE_BROKEN))
        turn = R.take_turn(env)
        self.assertTrue(turn)
        R.end_turn(turn)

    def test_print_mode_saves_nothing(self):
        run = FakeRun(lsblk=laptop(), mounts={"/dev/sdb2": self.efi})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = R.main(["--print"], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        self.assertEqual(rc, 0)
        self.assertIn("nobody cared", out.getvalue())
        self.assertFalse(any(c[0] in ("udisksctl", "notify-send", "lsblk") for c in run.calls))

    def test_virtual_cd_loop_unit_is_left_out(self):
        class CD(FakeRun):
            def __call__(self, argv, timeout=None):
                if argv[0] == "systemctl" and "--failed" in argv and "--user" not in argv:
                    self.calls.append(list(argv))
                    return 0, ("systemd-loop@dev-block-sr0.service loaded failed failed Loop attach\n"
                               "bluetooth.service loaded failed failed Bluetooth service\n")
                return FakeRun.__call__(self, argv, timeout)
        text = R.build_report(CD(), NOW, which_from(ALL_TOOLS), allow_root=False)
        self.assertIn("Failed system units: bluetooth.service\n", text)
        self.assertIn("(Left out, harmless: systemd-loop@dev-block-sr0.service", text)
        section = text.split("Failed system units\n" + "=" * 78 + "\n", 1)[1].split("=" * 78, 1)[0]
        self.assertNotIn("systemd-loop@", section.replace("(left out, harmless", ""))
        self.assertIn("bluetooth.service", section)
        self.assertIn("(left out, harmless: the CD drive loop attach", section)
        self.assertEqual(R.drop_cd_loop("\u25cf systemd-loop@dev-block-sr1.service loaded failed failed x"),
                         "\n(left out, harmless: the CD drive loop attach, virtual CD only)")
        self.assertEqual(R.drop_cd_loop("* systemd-loop@dev-block-sr0.service loaded failed failed x"),
                         "\n(left out, harmless: the CD drive loop attach, virtual CD only)")


# ---------------------------------------------------------------- personal identifiers (realistic outputs)
# Everything planted here is made up. Network names: with spaces, quotes, a non-ASCII letter (printed by the
# wireless tool as hex escapes), a common word, and a neighbour's; addresses in every printed form.
WIFI_MAC = "a4:b1:c2:d3:e4:f5"          # the Wi-Fi card
WIFI_PERM = "a4:b1:c2:d3:e4:f6"         # its permanent address (the one above is the scan-time one)
ETH_MAC = "08:3a:88:12:ab:cd"           # the wired card
AP_MAC = "3c:84:6a:11:22:33"            # the home access point
AP2_MAC = "3C:84:6A:11:22:34"           # its 5 GHz radio, printed in upper case
NEIGH_MAC = "f0-9f-c2-77-66-55"         # a neighbour's access point, printed with dashes
BT_CTRL = "5c:e4:2a:01:02:03"           # the Bluetooth controller
BT_DEV = "11:22:33:44:55:66"            # paired headphones
BT_NEAR = "de:ad:be:ef:00:07"           # a nearby phone
HOME = "Café \"Bob's\" Net"             # the connected network
HOME_HEX = "Caf\\xc3\\xa9 \"Bob's\" Net"  # the same name as the wireless tool prints it
NEIGHBOUR = "Neighbour Family 5G"
SAVED = "Grandma's Wi-Fi"
HIDDEN = "Attic"                        # a saved network named with a common word
BT_NAME = "Jane Doe's Headphones"
BT_PHONE = "Ana's phone"
USB_SERIAL = "4C530001230409115574"
DISK_SERIAL = "S6PUNX0T123456A"
DISK_WWN = "0x5002538e40a1b2c3"
BOARD_SERIAL = "PKCWC012J3K4L5"
PRODUCT_SERIAL = "5CD2401XYZ"
PRODUCT_UUID = "4c4c4544-0042-3510-8051-b7c04f4d3232"
MACHINE_ID = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
WIFI_KEY = "correct horse battery"
PLANTED = (WIFI_MAC, WIFI_PERM, ETH_MAC, AP_MAC, AP2_MAC, NEIGH_MAC, BT_CTRL, BT_DEV, BT_NEAR, HOME, HOME_HEX,
           NEIGHBOUR, SAVED, HIDDEN, BT_NAME, BT_PHONE, USB_SERIAL, DISK_SERIAL, DISK_WWN, BOARD_SERIAL,
           PRODUCT_SERIAL, PRODUCT_UUID, MACHINE_ID, "Bob's", "Grandma", "Neighbour Family", "Jane Doe", "correct horse")


def forms(mac):
    """Every way an address is printed: colons, dashes, both cases, twelve hex digits in a row."""
    h = mac.replace(":", "").replace("-", "").lower()
    pairs = [h[i:i + 2] for i in range(0, 12, 2)]
    out = set()
    for sep in (":", "-", "_", ""):
        out.update((sep.join(pairs), sep.join(pairs).upper()))
    return out


IP_LINK = """1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN mode DEFAULT group default qlen 1000
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
2: enp3s0: <NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 qdisc fq_codel state DOWN mode DEFAULT group default qlen 1000
    link/ether 08:3A:88:12:AB:CD brd ff:ff:ff:ff:ff:ff
3: wlp0s20f3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP mode DORMANT group default qlen 1000
    link/ether a4:b1:c2:d3:e4:f5 brd ff:ff:ff:ff:ff:ff permaddr a4:b1:c2:d3:e4:f6
    altname wlxa4b1c2d3e4f6
"""
IP6_ADDR = """3: wlp0s20f3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 state UP qlen 1000
    inet6 2001:db8:1:2:a6b1:c2ff:fed3:e4f5/64 scope global dynamic mngtmpaddr noprefixroute
       valid_lft 86385sec preferred_lft 14385sec
    inet6 fe80::a6b1:c2ff:fed3:e4f5/64 scope link proto kernel_ll
       valid_lft forever preferred_lft forever
"""
IW_DEV = """phy#0
\tInterface wlp0s20f3
\t\tifindex 3
\t\twdev 0x1
\t\taddr a4:b1:c2:d3:e4:f5
\t\tssid %s
\t\ttype managed
\t\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz
\t\ttxpower 22.00 dBm
""" % HOME_HEX
IW_LINK = """Connected to 3c:84:6a:11:22:33 (on wlp0s20f3)
\tSSID: %s
\tfreq: 5180.0
\tsignal: -52 dBm
\ttx bitrate: 866.7 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 2
""" % HOME_HEX
IW_SCAN = """BSS 3c:84:6a:11:22:33(on wlp0s20f3) -- associated
\tTSF: 1234567890 usec (0d, 00:20:34)
\tfreq: 5180.0
\tsignal: -52.00 dBm
\tSSID: %s
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK
BSS f0:9f:c2:77:66:55(on wlp0s20f3)
\tfreq: 2437.0
\tsignal: -81.00 dBm
\tSSID: %s
\tDS Parameter set: channel 6
""" % (HOME_HEX, NEIGHBOUR)
NMCLI_DEVICE = """DEVICE          TYPE      STATE                   CONNECTION
wlp0s20f3       wifi      connected               %s
enp3s0          ethernet  unavailable             --
p2p-dev-wlp0s20f3  wifi-p2p  disconnected         --
lo              loopback  connected (externally)  lo
""" % HOME
NMCLI_CONNECTIONS = """NAME                UUID                                  TYPE      DEVICE
%s  6f3c2a4e-1b2c-4d5e-8f90-123456789abc  wifi      wlp0s20f3
%s     0c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5  wifi      --
%s               9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d  wifi      --
Wired connection 1  2b3c4d5e-6f70-4182-93a4-b5c6d7e8f901  ethernet  --
""" % (HOME, SAVED, HIDDEN)
NMCLI_TERSE = "%s:9a8b7c6d-5e4f-4a3b-9c2d-1e0f9a8b7c6d:802-11-wireless:\n" % HIDDEN
NMCLI_WIFI_LIST = """IN-USE  BSSID              SSID                 MODE   CHAN  RATE        SIGNAL  BARS  SECURITY
*       3C:84:6A:11:22:33  %s  Infra  36    540 Mbit/s  74      ▂▄▆_  WPA2
        3C:84:6A:11:22:34  %s  Infra  1     130 Mbit/s  60      ▂▄▆_  WPA2
        F0:9F:C2:77:66:55  %s  Infra  6     130 Mbit/s  20      ▂___  WPA1 WPA2
""" % (HOME, HOME, NEIGHBOUR)
RFKILL = """0: hci0: Bluetooth
\tSoft blocked: no
\tHard blocked: no
1: phy0: Wireless LAN
\tSoft blocked: no
\tHard blocked: yes
"""
LSUSB = "Bus 003 Device 004: ID 0781:5591 Mass Storage Stick\nBus 003 Device 005: ID 8087:0033 Bluetooth radio\n"
LSUSB_V = """Bus 003 Device 004: ID 0781:5591 Mass Storage Stick
Device Descriptor:
  idVendor           0x0781
  idProduct          0x5591
  bcdDevice            1.00
  iManufacturer           1 Stick Maker
  iProduct                2 Ultra Flair
  iSerial                 3 %s
""" % USB_SERIAL
LSBLK = """NAME        MODEL                    SERIAL               WWN                FSTYPE   UUID                                 LABEL
sda         Ultra Flair              %s                    iso9660  2026-12-18-02-30-00-00               YUTU_202612
nvme0n1     Solid Drive 1TB          %s      %s ext4     c12a7328-f81f-11d2-ba4b-00a0c93ec93b data
""" % (USB_SERIAL, DISK_SERIAL, DISK_WWN)
LSBLK_JSON = ('{"blockdevices": [{"name": "nvme0n1", "model": "Solid Drive 1TB", "serial": "%s", "wwn": "%s"}]}'
              % (DISK_SERIAL, DISK_WWN))
DMI = """sys_vendor: Laptop Maker
product_name: Gaming Laptop 16-xf0xxx
board_name: 8A42
bios_version: F.15
product_serial: %s
board_serial: %s
product_uuid: %s
""" % (PRODUCT_SERIAL, BOARD_SERIAL, PRODUCT_UUID)
BLUETOOTHCTL = """Controller 5C:E4:2A:01:02:03 yutu [default]
Device 11:22:33:44:55:66 %s
Device DE:AD:BE:EF:00:07 %s
[CHG] Device 11:22:33:44:55:66 RSSI: 0xffffffc4 (-60)
Device 11:22:33:44:55:66 (public)
\tName: %s
\tAlias: %s
\tPaired: yes
\tConnected: no
""" % (BT_NAME, BT_PHONE, BT_NAME, BT_NAME)
KERNEL_NET = """[    2.101000] usb 3-10: New USB device found, idVendor=0781, idProduct=5591, bcdDevice= 1.00
[    2.101001] usb 3-10: New USB device strings: Mfr=1, Product=2, SerialNumber=3
[    2.101002] usb 3-10: Product: Ultra Flair
[    2.101003] usb 3-10: SerialNumber: %(usb)s
[    3.200000] iwlwifi 0000:00:14.3: Detected Wi-Fi 6E card 160MHz, REV=0x370
[    3.200001] iwlwifi 0000:00:14.3: loaded firmware version 86.fb5c9aeb.0 so-a0-gf-a0-86.ucode op_mode iwlmvm
[    3.200002] iwlwifi 0000:00:14.3: base HW address: a4:b1:c2:d3:e4:f6
[    3.200003] iwlwifi 0000:00:14.3: Direct firmware load for iwlwifi-so-a0-gf-a0-89.ucode failed with error -2
[    3.300000] r8169 0000:03:00.0 eth0: chip 8168h, 08:3a:88:12:ab:cd, XID 541, IRQ 133
[    3.400000] Bluetooth: hci0: Found device firmware: ibt-0040-0041.sfi
[   20.500000] wlp0s20f3: authenticate with 3c:84:6a:11:22:33 (local address=a4:b1:c2:d3:e4:f5)
[   20.500001] wlp0s20f3: send auth to 3c:84:6a:11:22:33 (try 1/3)
[   20.600000] wlp0s20f3: deauthenticating from 3C:84:6A:11:22:33 by local choice (Reason: 3=DEAUTH_LEAVING)
[   41.000000] input: %(bt)s (AVRCP) as /devices/virtual/input/input25
[   42.000000] hid-generic 0005:046D:B342.0004: input,hidraw3: BLUETOOTH HID v0.29 Keyboard [%(phone)s] on 5c:e4:2a:01:02:03
""" % {"usb": USB_SERIAL, "bt": BT_NAME, "phone": BT_PHONE}
JOURNAL_NET = """Dec 18 14:30:01 yutu NetworkManager[700]: <info>  [1734532201.1234] device (wlp0s20f3): Activation: starting connection '%(home)s' (6f3c2a4e-1b2c-4d5e-8f90-123456789abc)
Dec 18 14:30:01 yutu NetworkManager[700]: <info>  [1734532201.2000] device (wlp0s20f3): set-hw-addr: set MAC address to A4:B1:C2:D3:E4:F5 (scanning)
Dec 18 14:30:02 yutu NetworkManager[700]: <info>  [1734532202.3000] device (wlp0s20f3): Activation: (wifi) access point '%(saved)s' has security, but secrets are required.
Dec 18 14:30:02 yutu NetworkManager[700]: <info>  [1734532202.4000] audit: op="connection-activate" uuid="0c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5" name="%(saved)s" pid=1201 uid=1000 result="fail" reason="No secrets"
Dec 18 14:30:03 yutu wpa_supplicant[812]: wlp0s20f3: SME: Trying to authenticate with 3c:84:6a:11:22:33 (SSID='%(home_hex)s' freq=5180 MHz)
Dec 18 14:30:04 yutu wpa_supplicant[812]: wlp0s20f3: CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="%(attic)s" auth_failures=1 duration=10 reason=WRONG_KEY
Dec 18 14:30:05 yutu wpa_supplicant[812]: wlp0s20f3: Trying to associate with SSID 'Sunny Lane Guest'
Dec 18 14:30:05 yutu wpa_supplicant[812]: wlp0s20f3: PMK - hexdump(len=32): 01 02 03 04 05 06 07 08
Dec 18 14:30:06 yutu wpa_supplicant[812]: wlp0s20f3: CTRL-EVENT-DISCONNECTED bssid=3c:84:6a:11:22:33 reason=15 locally_generated=1
Dec 18 14:30:07 yutu NetworkManager[700]: <warn>  [1734532207.0000] device (wlp0s20f3): Activation: failed for connection '%(saved)s'
Dec 18 14:30:07 yutu NetworkManager[700]: <info>  [1734532207.1000] dhcp4 (wlp0s20f3): state changed no lease
Dec 18 14:30:08 yutu NetworkManager[700]: <info>  [1734532208.0000] keyfile: load: "/etc/NetworkManager/system-connections/Sunny Lane Guest.nmconnection" (9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a)
Dec 18 14:30:09 yutu iwd[650]: Network: /var/lib/iwd/=%(saved_hex)s.psk
Dec 18 14:30:10 yutu bluetoothd[600]: src/device.c:device_bonding_complete() /org/bluez/hci0/dev_11_22_33_44_55_66: bonding failed: Authentication Failed (0x05)
Dec 18 14:30:11 yutu systemd[1]: dev-disk-by\\x2did-usb\\x2dStick_Maker_Ultra_Flair_%(usb)s\\x2d0:0.device: Job timed out.
Dec 18 14:30:12 yutu kernel: Command line: initrd=\\boot\\initramfs-linux.img BOOTIF=01-08-3a-88-12-ab-cd SYSUUID=%(uuid)s
Dec 18 14:30:13 yutu systemd-udevd[300]: wlp0s20f3: ID_NET_NAME_MAC=wlxa4b1c2d3e4f6 ID_SERIAL_SHORT=%(usb)s
Dec 18 14:30:14 yutu hostnamectl[900]: Machine ID: %(mid)s
psk=%(key)s
802-11-wireless-security.psk:           "%(key)s"
PreSharedKey=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
""" % {"home": HOME, "saved": SAVED, "home_hex": HOME_HEX.replace('"', '\\"'), "attic": HIDDEN, "usb": USB_SERIAL,
       "uuid": PRODUCT_UUID, "mid": MACHINE_ID, "key": WIFI_KEY, "saved_hex": SAVED.encode().hex()}
# Made up from the same pieces: neighbours and guest names are planted only in the log lines above.
PLANTED_LOG_ONLY = ("Sunny Lane Guest", "Sunny Lane", "0123456789abcdef0123456789abcdef")
SAMPLES = "\n".join((IP_LINK, IP6_ADDR, IW_DEV, IW_LINK, IW_SCAN, NMCLI_DEVICE, NMCLI_CONNECTIONS, NMCLI_TERSE,
                     NMCLI_WIFI_LIST, RFKILL, LSUSB, LSUSB_V, LSBLK, LSBLK_JSON, DMI, BLUETOOTHCTL, KERNEL_NET, JOURNAL_NET))
# What must survive next to them (the facts the report is for).
KEPT = ("iwlwifi", "loaded firmware version 86.fb5c9aeb.0 so-a0-gf-a0-86.ucode op_mode iwlmvm",
        "Direct firmware load for iwlwifi-so-a0-gf-a0-89.ucode failed with error -2", "0000:00:14.3", "0000:03:00.0",
        "chip 8168h", "XID 541, IRQ 133", "ibt-0040-0041.sfi", "idVendor=0781, idProduct=5591",
        "ID 0781:5591", "ID 8087:0033", "Mfr=1, Product=2, SerialNumber=3", "Hard blocked: yes", "Soft blocked: no",
        "channel 36 (5180 MHz), width: 80 MHz", "signal: -52 dBm", "signal: -81.00 dBm", "freq: 2437.0",
        "DS Parameter set: channel 6", "Authentication suites: PSK", "WPA1 WPA2", "540 Mbit/s", "Infra  36",
        "reason=WRONG_KEY", "auth_failures=1", "reason=15 locally_generated=1", "Reason: 3=DEAUTH_LEAVING",
        "secrets are required", "state changed no lease", "bonding failed: Authentication Failed (0x05)",
        "Job timed out.", "(0d, 00:20:34)", "brd ff:ff:ff:ff:ff:ff", "link/loopback 00:00:00:00:00:00",
        "2026-12-18-02-30-00-00", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "YUTU_202612", "Solid Drive 1TB",
        "Ultra Flair", "product_name: Gaming Laptop 16-xf0xxx", "bios_version: F.15", "Wired connection 1",
        "6f3c2a4e-1b2c-4d5e-8f90-123456789abc", "wifi      connected", "Paired: yes", "(AVRCP)", "fe80::",
        "2001:db8:1:2:", "/64 scope link", "Dec 18 14:30:01", "txpower 22.00 dBm", "VHT-MCS 9")


class TestPersonalIdentifiers(unittest.TestCase):
    """A saved or printed report holds no network names, hardware addresses, Bluetooth device names, serial
    numbers, hardware ids or keys, and still holds the facts needed to find out why Wi-Fi does not work."""

    def assert_clean(self, text, extra=()):
        low = text.lower()
        for v in PLANTED + PLANTED_LOG_ONLY + tuple(extra):
            self.assertNotIn(v, text, v)
        for mac in (WIFI_MAC, WIFI_PERM, ETH_MAC, AP_MAC, AP2_MAC, NEIGH_MAC, BT_CTRL, BT_DEV, BT_NEAR):
            for f in forms(mac):
                self.assertNotIn(f.lower(), low, (mac, f))
        for derived in ("a6b1:c2ff:fed3:e4f5", "a6b1:c2ff:fed3:e4f6"):   # IPv6 ids made from the Wi-Fi address
            self.assertNotIn(derived, low)
        for word in WIFI_KEY.split() + ["01 02 03 04 05 06 07 08", "0123456789abcdef"]:
            self.assertNotIn(word, text)

    def test_samples_scrubbed_and_facts_kept(self):
        text = R.Scrubber().scrub(R.redact(SAMPLES))
        self.assert_clean(text)
        for fact in KEPT:
            self.assertIn(fact, text, fact)

    def test_same_value_same_standin_and_lines_still_match(self):
        text = R.Scrubber().scrub(SAMPLES)
        # the access point in iw link, the scan, the kernel and the Wi-Fi helper's log: one stand-in
        ap = re.search(r"Connected to (\[address \d+\]) ", text).group(1)
        self.assertIn("authenticate with %s (local address=" % ap, text)
        self.assertIn("deauthenticating from %s by local choice" % ap, text)
        self.assertIn("bssid=%s reason=15" % ap, text)
        # the connected network: as nmcli prints it, as the wireless tool escapes it, and in the logs
        home = text.split("\t\tssid ", 1)[1].split("\n", 1)[0]
        self.assertRegex(home, r"^\[wifi name \d+\]$")
        self.assertIn("SSID: " + home, text)
        self.assertIn("connected               " + home, text)
        self.assertIn("starting connection '%s'" % home, text)
        self.assertIn("SSID='%s'" % home, text)
        # the saved network seen in the profile list, the log, and as an iwd file name (=<hex>.psk)
        saved = text.split("access point '", 1)[1].split("'", 1)[0]
        self.assertRegex(saved, r"^\[wifi name \d+\]$")
        self.assertIn("/var/lib/iwd/%s.psk" % saved, text)
        self.assertIn("name=\"%s\"" % saved, text)
        # the IPv6 address made from the Wi-Fi card's address gets that address's stand-in, the prefix stays
        wifi = re.findall(r"link/ether (\[address \d+\])", text)[1]
        self.assertIn("inet6 fe80::%s/64" % wifi, text)
        self.assertIn("inet6 2001:db8:1:2:%s/64" % wifi, text)
        self.assertIn("addr %s\n" % wifi, text)
        perm = text.split("permaddr ", 1)[1].split("\n", 1)[0]
        self.assertIn("altname wlx%s" % perm, text)
        self.assertIn("base HW address: %s" % perm, text)
        # the paired headphones: in the device list, its info block, the kernel input line and the service path
        bt = text.split("(AVRCP)", 1)[0].rsplit("input: ", 1)[1].strip()
        self.assertRegex(bt, r"^\[bluetooth device \d+\]$")
        self.assertIn("\tName: %s\n\tAlias: %s" % (bt, bt), text)
        dev = text.split("/org/bluez/hci0/dev_", 1)[1].split(":", 1)[0]
        self.assertIn("Device %s %s" % (dev, bt), text)
        # the USB stick's serial number: kernel line, lsusb -v, lsblk, the udev property and the disk unit name
        serial = text.split("SerialNumber: ", 1)[1].split("\n", 1)[0]
        self.assertRegex(serial, r"^\[serial \d+\]$")
        self.assertIn("iSerial                 3 " + serial, text)
        self.assertIn("ID_SERIAL_SHORT=" + serial, text)
        self.assertIn("Ultra_Flair_%s\\x2d0:0.device" % serial, text)

    def test_standins_are_per_report_and_not_made_from_the_value(self):
        a = R.Scrubber().scrub("ap 3c:84:6a:11:22:33\n")
        b = R.Scrubber().scrub("ap f0:9f:c2:77:66:55\n")
        self.assertEqual(a, b)                          # the same place in the report, whatever the address
        one = R.Scrubber()
        self.assertEqual(one.scrub("x 3c:84:6a:11:22:33 y f0:9f:c2:77:66:55"), "x [address 1] y [address 2]")
        other = R.Scrubber()                             # a second report starts again: nothing is shared
        self.assertEqual(other.scrub("y f0:9f:c2:77:66:55 x 3c:84:6a:11:22:33"), "y [address 1] x [address 2]")

    def test_lookalikes_are_kept(self):
        text = ("12:34:56 0000:00:14.3 [8086:51f1] 1-2:1.0 Linux 6.12.4-arch1-1 #1 SMP PREEMPT_DYNAMIC\n"
                "[   12.000004] [<000000003b1c>] i801_isr [i2c_i801]\n"
                "UUID c12a7328-f81f-11d2-ba4b-00a0c93ec93b, archisosearchuuid=2026-12-18-02-30-00-00 FAT 1A2B-3C4D\n"
                "Serial: 8250/16550 driver, 32 ports, IRQ sharing enabled\n"
                "ff02::1:ff00:1 fe80::1 2001:db8::42 00:00:00:00:00:00 ff:ff:ff:ff:ff:ff 12-34-56\n")
        self.assertEqual(R.Scrubber(known_macs=[ETH_MAC]).scrub(text), text)

    def test_known_addresses_and_machine_id_from_this_computer(self):
        tmp = tempfile.mkdtemp()
        try:
            for name, mac in (("wlp0s20f3", WIFI_MAC), ("enp3s0", ETH_MAC), ("lo", "00:00:00:00:00:00")):
                os.makedirs(os.path.join(tmp, "net", name))
                with open(os.path.join(tmp, "net", name, "address"), "w") as f:
                    f.write(mac + "\n")
            with open(os.path.join(tmp, "machine-id"), "w") as f:
                f.write(MACHINE_ID + "\n")
            macs, ids = R.known_identifiers(os.path.join(tmp, "net"), os.path.join(tmp, "machine-id"))
        finally:
            shutil.rmtree(tmp)
        self.assertIn(WIFI_MAC, macs)
        self.assertEqual(ids, [MACHINE_ID])
        # twelve hex digits in a row are taken out only when they are one of this computer's addresses
        text = R.Scrubber(macs, ids).scrub("hw a4b1c2d3e4f5 id %s other 0a1b2c3d4e5f\n" % MACHINE_ID.upper())
        self.assertEqual(text, "hw [address 1] id [hardware id 1] other 0a1b2c3d4e5f\n")

    def test_common_word_network_name_is_taken_out_everywhere(self):
        """Accepted cost (see Scrubber): a network named with a common word also hides that word elsewhere."""
        text = R.Scrubber().scrub("DEVICE  TYPE  STATE      CONNECTION\nwlan0   wifi  connected  Attic\n\n"
                                  "the Attic light; Attics stay\n")
        self.assertIn("the [wifi name 1] light; Attics stay", text)

    def test_keys_are_hidden(self):
        text = R.redact("psk=\"%s\"\nwpa_passphrase=hunter22\nPreSharedKey=00ff\nPMK - hexdump(len=32): 0a 0b\n"
                        % WIFI_KEY)
        for v in (WIFI_KEY, "hunter22", "00ff", "0a 0b"):
            self.assertNotIn(v, text)
        self.assertIn("PMK - hexdump(len=32): (hidden)", text)

    # ---- found in review (each test fails without the fix it names)
    def test_private_use_characters_in_device_text_do_not_stop_the_scrub(self):
        """A device may name itself with the characters stand-ins are built from: no crash, nothing leaks."""
        out = R.Scrubber().scrub("x \ue000\ue8ff\ue8ff\ue001 y 3c:84:6a:11:22:33\n")
        self.assertEqual(out, "x \ufffd\ufffd\ufffd\ufffd y [address 1]\n")
        out = R.Scrubber().scrub("\t\tssid \ue000\ue100\ue100\ue001\n\t\tchannel 6\n")
        self.assertEqual(out, "\t\tssid [wifi name 1]\n\t\tchannel 6\n")

    def test_a_failing_scrub_saves_a_short_report_and_never_the_raw_text(self):
        def boom(self, text):
            raise IndexError("list index out of range")
        orig = R.Scrubber.scrub
        R.Scrubber.scrub = boom
        try:
            text = R.build_report(RealisticRun(), NOW, which_from(ALL_TOOLS), netfs="/nonexistent",
                                  machine_id="/nonexistent")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = R.main(["--print"], run=RealisticRun(), which=which_from(ALL_TOOLS), env={}, now=NOW)
        finally:
            R.Scrubber.scrub = orig
        self.assertEqual(rc, 3)                         # printed, but almost empty: not "all well"
        self.assertEqual(out.getvalue(), text)
        self.assertIn("failed (IndexError)", text)
        self.assertIn("Made 2026-12-18 14:30:05 by yutu-report", text)
        for v in ("iwlwifi", BT_NAME, USB_SERIAL, "a4:b1:c2:d3:e4:f5", "nobody cared"):
            self.assertNotIn(v, text)

    def test_short_or_digit_network_name_is_replaced_only_where_collected(self):
        text = ("DEVICE  TYPE  STATE      CONNECTION\nwlan0   wifi  connected  42\n\n"
                "\t\tssid 42\n"
                "[ 20.5] wlan0: authenticate with 3c:84:6a:42:22:33 (try 1/3)\n"
                "[ 21.0] iwlwifi 0000:00:14.3: Microcode SW error detected, error -42 irq 42\n")
        out = R.Scrubber().scrub(text)
        self.assertIn("connected  [wifi name 1]\n", out)
        self.assertIn("\t\tssid [wifi name 1]\n", out)
        self.assertIn("authenticate with [address 1] (try 1/3)", out)       # the whole address, not 5 of its bytes
        self.assertIn("error -42 irq 42", out)
        self.assertNotIn("3c:84:6a", out)
        # a longer name that is a piece of an address: the address goes first, whole
        out = R.Scrubber().scrub("\t\tssid 6a:11:22\n[ 20.5] wlan0: authenticate with 3c:84:6a:11:22:33\n")
        self.assertEqual(out, "\t\tssid [wifi name 1]\n[ 20.5] wlan0: authenticate with [address 1]\n")
        out = R.Scrubber().scrub("\tSSID: 2\n[ 3.2] iwlwifi: Direct firmware load for x.ucode failed with error -2\n")
        self.assertEqual(out, "\tSSID: [wifi name 1]\n[ 3.2] iwlwifi: Direct firmware load for x.ucode failed with "
                              "error -2\n")

    def test_saved_profile_file_names_with_blanks_and_wired_profiles(self):
        nm = "NetworkManager[700]: <info>  [1734532208.0000] keyfile: load: "
        text = (nm + "\"/etc/NetworkManager/system-connections/Rossi Casa.nmconnection\" (9f8e7d6c)\n" +
                nm + "\"/etc/NetworkManager/system-connections/Wired connection 1.nmconnection\" (2b3c4d5e)\n"
                "[ 1.2] usb 1-1: new high-speed USB device number 1 using xhci_hcd\n"
                "[ 1.3] irq 1: handled by i8042\n")
        out = R.Scrubber().scrub(text)
        self.assertNotIn("Rossi", out)
        self.assertNotIn("Casa", out)
        self.assertIn("system-connections/[wifi name 1].nmconnection", out)
        self.assertIn("system-connections/Wired connection 1.nmconnection", out)
        self.assertIn("usb 1-1: new high-speed USB device number 1 using xhci_hcd", out)
        self.assertIn("irq 1: handled", out)

    def test_nvme_by_id_names_with_the_namespace_number(self):
        text = ("/dev/disk/by-id/nvme-WD_BLACK_SN850X_1000GB_23123K800123_1\n"
                "/dev/disk/by-id/nvme-Samsung_SSD_980_1TB_S64ANS0T123456X_1-part2\n"
                "dev-disk-by\\x2did-nvme\\x2dSamsung_SSD_980_1TB_S64ANS0T123456X_1\\x2dpart2.device: Job timed out.\n")
        out = R.Scrubber().scrub(text)
        for v in ("23123K800123", "S64ANS0T123456X"):
            self.assertNotIn(v, out)
        self.assertIn("nvme-WD_BLACK_SN850X_1000GB_[serial 1]_1\n", out)
        self.assertIn("nvme-Samsung_SSD_980_1TB_[serial 2]_1-part2\n", out)
        self.assertIn("Samsung_SSD_980_1TB_[serial 2]_1\\x2dpart2.device: Job timed out.", out)

    def test_long_lines_are_scrubbed_quickly(self):
        """A journal line may be 48 KB (the journal's default line limit); one such line must not take seconds."""
        lines = ("x" * 48000, "0123456789abcdef" * 3000, ":".join(["ab"] * 16000),
                 "wlan0: " + "ssid 'a'b " * 4800, "wlan0: ssid \"" + "\\\"" * 24000, "input: " * 7000,
                 "BLUETOOTH HID v1.0 Keyboard [" * 1700)
        for line in lines:
            start = time.monotonic()
            R.Scrubber().scrub(line + "\n")
            self.assertLess(time.monotonic() - start, 1.0, line[:30])

    def test_every_printed_form_of_a_collected_name_is_replaced(self):
        """Collected once from the device table; printed elsewhere only escaped and as a saved-file name, in lines
        that are not collected themselves."""
        text = ("DEVICE  TYPE  STATE      CONNECTION\nwlan0   wifi  connected  Caf\u00e9\n\n"
                "scan: seen Caf\\xc3\\xa9 on channel 6\n"
                "storage: =%s.psk is unreadable\n" % "Caf\u00e9".encode().hex())
        out = R.Scrubber().scrub(text)
        self.assertNotIn("Caf", out)
        self.assertIn("scan: seen [wifi name 1] on channel 6", out)
        self.assertIn("storage: [wifi name 1].psk is unreadable", out)

    def test_short_labelled_serials(self):
        out = R.Scrubber().scrub("usb 3-10: SerialNumber: 0123\nNAME=\"sda\" SERIAL=\"AB12\" TRAN=\"usb\"\n")
        self.assertEqual(out, "usb 3-10: SerialNumber: [serial 1]\nNAME=\"sda\" SERIAL=\"[serial 2]\" "
                              "TRAN=\"usb\"\n")

    def test_interface_name_made_from_an_address_printed_nowhere_else(self):
        out = R.Scrubber().scrub("[ 20.1] r8152 2-1:1.0 enx083a8812abcd: renamed from eth0\n"
                                 "wlxa4b1c2d3e4f6: link becomes ready\n")
        self.assertEqual(out, "[ 20.1] r8152 2-1:1.0 enx[address 1]: renamed from eth0\nwlx[address 2]: link "
                              "becomes ready\n")

    def test_an_interface_name_is_never_taken_for_a_network_name(self):
        out = R.Scrubber().scrub("wpa_supplicant[812]: nl80211: set name \"wlan0\" failed\nwlan0: link becomes ready\n")
        self.assertIn("wlan0: link becomes ready", out)

    def test_a_name_inside_a_longer_name_goes_with_it(self):
        text = ("NAME    UUID                                  TYPE  DEVICE\n"
                "Net     6f3c2a4e-1b2c-4d5e-8f90-123456789abc  wifi  --\n"
                "Net 5G  0c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5  wifi  wlan0\n\n"
                "wlan0: Activation: starting connection 'Net 5G'; Net failed\n")
        out = R.Scrubber().scrub(text)
        self.assertNotIn("5G", out)
        self.assertIn("starting connection '[wifi name 2]'; [wifi name 1] failed", out)

    def test_upper_case_address_made_ipv6_address(self):
        self.assertEqual(R.Scrubber().scrub("inet6 FE80::A6B1:C2FF:FED3:E4F5/64 scope link\n"),
                         "inet6 FE80::[address 1]/64 scope link\n")

    def test_clip_cuts_at_line_ends(self):
        lines = ["[ %4d.000] wlan0: authenticate with 3c:84:6a:11:22:%02x" % (i, i % 100) for i in range(400)]
        out = R.clip("\n".join(lines), 4001)
        kept = [l for l in out.splitlines() if l and not l.startswith("...")]
        self.assertTrue(kept)
        for l in kept:
            self.assertIn(l, lines)
        self.assertTrue(out.startswith(lines[0]) and out.endswith(lines[-1]))


class RealisticRun(FakeRun):
    """The laptop with its Wi-Fi connected, headphones paired and the stick's serial in the kernel log."""

    def __call__(self, argv, timeout=None):
        a = list(argv)
        answers = {("ip", "link"): IP_LINK, ("iw", "dev"): IW_DEV, ("nmcli", "device"): NMCLI_DEVICE,
                   ("rfkill", "list"): RFKILL, ("lsusb",): LSUSB}
        if tuple(a) in answers:
            self.calls.append(a)
            return 0, answers[tuple(a)]
        if a[0] == "journalctl" and "-k" in a:
            self.calls.append(a)
            return 0, KERNEL + KERNEL_NET
        if a[0] == "journalctl" and "--user" in a and "yutu-quick.service" in a:
            self.calls.append(a)
            return 0, ("[ 50.0] yutu-quick[900]: wifi connect failed: Error: Connection activation failed: "
                       "Secrets were required, but not provided (network '%s')\n" % SAVED +
                       "[ 51.0] yutu-quick[900]: bluetooth connect failed: org.bluez.Error.Failed "
                       "/org/bluez/hci0/dev_DE_AD_BE_EF_00_07 br-connection-profile-unavailable\n")
        return FakeRun.__call__(self, argv, timeout)


class TestSavedReportIsScrubbed(unittest.TestCase):
    """End to end: what main() writes on the stick and what --print prints."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.efi = os.path.join(self.tmp, "efi")
        os.makedirs(self.efi)
        self.net = os.path.join(self.tmp, "net")
        os.makedirs(os.path.join(self.net, "wlp0s20f3"))
        with open(os.path.join(self.net, "wlp0s20f3", "address"), "w") as f:
            f.write(WIFI_MAC + "\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def check(self, text):
        for v in (HOME, HOME_HEX, SAVED, BT_NAME, BT_PHONE, USB_SERIAL, "Bob's", "Jane Doe"):
            self.assertNotIn(v, text, v)
        low = text.lower()
        for mac in (WIFI_MAC, WIFI_PERM, ETH_MAC, AP_MAC, BT_CTRL, BT_DEV, BT_NEAR):
            for f in forms(mac):
                self.assertNotIn(f.lower(), low, (mac, f))
        for fact in ("Hard blocked: yes", "Direct firmware load for iwlwifi-so-a0-gf-a0-89.ucode failed with error -2",
                     "loaded firmware version 86.fb5c9aeb.0", "channel 36 (5180 MHz)", "wifi      connected",
                     "Secrets were required, but not provided", "br-connection-profile-unavailable",
                     "irq 16: nobody cared", "i801_smbus, idma64.0", "Mfr=1, Product=2, SerialNumber=3",
                     "Left out on purpose: known Wi-Fi network names"):
            self.assertIn(fact, text, fact)
        self.assertRegex(text, r"\[wifi name 1\]")
        self.assertRegex(text, r"\[address 1\]")

    def test_saved_file(self):
        run = RealisticRun(lsblk=laptop(), mounts={"/dev/sdb2": self.efi})
        orig, orig_build = R.free_bytes, R.build_report
        R.free_bytes = lambda p: 6 << 20
        R.build_report = lambda *a, **k: orig_build(*a, netfs=self.net, machine_id="/nonexistent", **k)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = R.main(["--quiet"], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        finally:
            R.free_bytes, R.build_report = orig, orig_build
        self.assertEqual(rc, 0)
        with open(os.path.join(self.efi, "Yutu reports", "yutu-report-2026-12-18-143005.txt"), encoding="utf-8") as f:
            self.check(f.read())

    def test_printed_report(self):
        run = RealisticRun()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = R.main(["--print"], run=run, which=which_from(ALL_TOOLS), env={"HOME": self.tmp}, now=NOW)
        self.assertEqual(rc, 0)
        self.check(out.getvalue())


class TestMenuEntry(unittest.TestCase):
    def test_desktop_file(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.optionxform = str
        cp.read(DESKTOP, encoding="utf-8")
        e = cp["Desktop Entry"]
        self.assertEqual(e["Name"], "Save a report")
        self.assertEqual(e["Exec"], "yutu-report")
        self.assertEqual(e["Icon"], "document-save")
        self.assertEqual(e["Terminal"], "false")
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_shown_in_the_app_grid(self):
        sys.path.insert(0, DOCK_LIB)
        try:
            from yutudock import apps as A
        except Exception as e:  # pragma: no cover - the dock library is another area's code
            self.skipTest("dock library not importable here: %s" % e)
        finally:
            sys.path.remove(DOCK_LIB)
        with open(DESKTOP, encoding="utf-8") as f:
            app = A.App("org.yutu.SaveReport", A.parse_desktop(f.read()), DESKTOP)
        self.assertTrue(A.shown(app, lambda n, path=None: "/usr/local/bin/" + n))


if __name__ == "__main__":
    unittest.main()
