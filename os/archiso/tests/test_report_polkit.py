#!/usr/bin/env python3
"""Tests for the live ISO's polkit rule that lets "Save a report" mount the start-up stick's FAT
partitions without a password (airootfs/etc/polkit-1/rules.d/49-yutu-report.rules) and for the
script it asks whether a partition is on the start-up stick
(airootfs/usr/local/share/yutu/report-on-boot-stick.sh).

Runs on any computer with Python 3:
    python3 -m unittest discover -s os/archiso/tests
The rule itself is run with node when it is installed (polkit's rules are JavaScript), else those
tests are skipped; the script runs with /bin/sh on a fake /proc, /sys and /run/udev.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AIROOT = os.path.normpath(os.path.join(HERE, "..", "airootfs"))
RULE = os.path.join(AIROOT, "etc", "polkit-1", "rules.d", "49-yutu-report.rules")
SCRIPT = os.path.join(AIROOT, "usr", "local", "share", "yutu", "report-on-boot-stick.sh")
NODE = shutil.which("node")
MOUNT = "org.freedesktop.udisks2.filesystem-mount"

# Runs the rule file with a stand-in for polkit's API. polkit.spawn "succeeds" only for the devices
# listed as on the start-up stick, like the real script.
HARNESS = r"""
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const rules = [], spawned = [];
const polkit = {
  Result: {YES: "yes", NO: "no", AUTH_ADMIN: "auth_admin", NOT_HANDLED: null},
  addRule: (f) => rules.push(f),
  spawn: (argv) => { spawned.push(argv);
                     if (input.on_stick.indexOf(argv[argv.length - 1]) < 0) throw new Error("exit 1");
                     return ""; },
  log: () => {},
};
eval(fs.readFileSync(input.rule, "utf8"));
const out = input.cases.map((c) => {
  spawned.length = 0;
  const action = {id: c.id, lookup: (k) => c.details[k]};
  let r = null;
  for (const f of rules) { r = f(action, {user: c.user}); if (r !== null && r !== undefined) break; }
  return {result: r === undefined ? null : r, spawned: spawned.slice()};
});
process.stdout.write(JSON.stringify(out));
"""


def details(label, ptype, device="/dev/sdb3", fs="vfat"):
    return {"id.type": fs, "id.label": label, "partition.type": ptype, "device": device}


@unittest.skipUnless(NODE, "node is not installed")
class RuleDecisions(unittest.TestCase):
    def decide(self, cases, on_stick=("/dev/sdb3", "/dev/sdb2")):
        with tempfile.TemporaryDirectory() as tmp:
            js = os.path.join(tmp, "harness.js")
            with open(js, "w", encoding="utf-8") as f:
                f.write(HARNESS)
            data = {"rule": RULE, "on_stick": list(on_stick),
                    "cases": [{"id": a, "user": u, "details": d} for a, u, d in cases]}
            p = subprocess.run([NODE, js], input=json.dumps(data), capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def one(self, action, user, d, **kw):
        return self.decide([(action, user, d)], **kw)[0]

    def test_reports_partition_on_boot_stick_mounts_without_password(self):
        for action in ("org.freedesktop.udisks2.filesystem-mount",
                       "org.freedesktop.udisks2.filesystem-mount-system",
                       "org.freedesktop.udisks2.filesystem-mount-other-seat"):
            r = self.one(action, "yutu", details("YUTUREPORTS", "0x0c"))
            self.assertEqual(r["result"], "yes", action)
            self.assertEqual(r["spawned"], [["/bin/sh", "/usr/local/share/yutu/report-on-boot-stick.sh", "/dev/sdb3"]])

    def test_reports_partition_on_another_drive_is_left_to_udisks(self):
        r = self.one(MOUNT, "yutu", details("YUTUREPORTS", "0x0c", device="/dev/sdc3"))
        self.assertIsNone(r["result"])

    def test_reports_partition_needs_exact_label_type_and_fs(self):
        for d in (details("YUTUREPORTS", "0x0b"), details("YUTUREPORTS", "0xef"), details("YUTUREPORTS", "0x83"),
                  details("yutureports", "0x0c"), details("YUTUREPORT", "0x0c"),
                  details("YUTUREPORTS", "0x0c", fs="exfat"), details("YUTUREPORTS", "0x0c", fs="ntfs")):
            r = self.one(MOUNT, "yutu", d)
            self.assertIsNone(r["result"], d)
            self.assertEqual(r["spawned"], [], d)      # the script is not even started

    def test_only_the_live_user(self):
        for user in ("root", "guest", "yutu2", ""):
            self.assertIsNone(self.one(MOUNT, user, details("YUTUREPORTS", "0x0c"))["result"], user)
            self.assertIsNone(self.one(MOUNT, user, details("ARCHISO_EFI", "0xef", "/dev/sdb2"))["result"], user)

    def test_only_mounting(self):
        for action in ("org.freedesktop.udisks2.modify-device", "org.freedesktop.udisks2.filesystem-unmount-others",
                       "org.freedesktop.udisks2.modify-partition", "org.freedesktop.udisks2.format",
                       "org.freedesktop.udisks2.open-device", "org.freedesktop.login1.reboot"):
            self.assertIsNone(self.one(action, "yutu", details("YUTUREPORTS", "0x0c"))["result"], action)

    def test_odd_device_names_are_not_passed_to_the_script(self):
        for dev in ("", "/dev/disk/by-label/YUTUREPORTS", "/dev/sdb3;reboot", "/dev/../etc/passwd", "sdb3", None):
            d = details("YUTUREPORTS", "0x0c", device=dev)
            r = self.one(MOUNT, "yutu", d)
            self.assertIsNone(r["result"], dev)
            self.assertEqual(r["spawned"], [], dev)

    def test_efi_fallback_only_on_the_boot_stick(self):
        r = self.one(MOUNT, "yutu", details("ARCHISO_EFI", "0xef", "/dev/sdb2"))
        self.assertEqual(r["result"], "yes")
        self.assertEqual(r["spawned"], [["/bin/sh", "/usr/local/share/yutu/report-on-boot-stick.sh", "/dev/sdb2"]])
        # another archiso-based stick, or an internal disk, with the same label and type
        for dev in ("/dev/sdc2", "/dev/nvme0n1p1"):
            self.assertIsNone(self.one(MOUNT, "yutu", details("ARCHISO_EFI", "0xef", dev))["result"], dev)
        for dev in ("/dev/sdb2;true", "/dev/disk/by-label/ARCHISO_EFI", None):
            r = self.one(MOUNT, "yutu", details("ARCHISO_EFI", "0xef", dev))
            self.assertIsNone(r["result"], dev)
            self.assertEqual(r["spawned"], [], dev)
        self.assertIsNone(self.one(MOUNT, "yutu", details("ARCHISO_EFI", "0x0c", "/dev/sdb2"))["result"])
        self.assertIsNone(self.one(MOUNT, "yutu", details("OTHER", "0xef", "/dev/sdb2"))["result"])


class RuleText(unittest.TestCase):
    """Checks that hold without node."""

    def setUp(self):
        with open(RULE, encoding="utf-8") as f:
            self.text = f.read()

    def test_names_the_script_that_exists(self):
        self.assertIn('"/usr/local/share/yutu/report-on-boot-stick.sh"', self.text)
        self.assertTrue(os.path.isfile(SCRIPT))
        self.assertIn('polkit.spawn(["/bin/sh", ', self.text)   # no execute bit needed in the image

    def test_never_auth_or_no(self):
        # The rule only says YES or leaves the decision to udisks' own rules.
        self.assertNotRegex(self.text, r"Result\.NO\b")
        self.assertNotIn("AUTH_", self.text)


class BootStickScript(unittest.TestCase):
    """report-on-boot-stick.sh on a fake root: sdb is the Yutu stick (sdb1 ISO, sdb2 EFI, sdb3 reports),
    sdc another USB drive with a YUTUREPORTS partition, nvme0n1 the internal disk."""

    UUID = "2026-12-18-14-22-52-00"

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.mm = {}
        n = 0
        for disk, parts in (("sdb", 3), ("sdc", 3), ("nvme0n1", 2), ("sr0", 0)):
            n += 1
            ddir = self.mk("sys/devices/pci0/host%d/block/%s" % (n, disk))
            self.link("sys/class/block/" + disk, ddir)
            self.dev(disk, ddir, 8, n * 16)
            for i in range(1, parts + 1):
                pname = disk + ("p%d" % i if disk[-1].isdigit() else str(i))
                pdir = self.mk(os.path.join(ddir, pname))
                with open(os.path.join(pdir, "partition"), "w") as f:
                    f.write("%d\n" % i)
                self.link("sys/class/block/" + pname, pdir)
                self.dev(pname, pdir, 8, n * 16 + i)
        self.mk("proc/self")
        self.mk("run/udev/data")
        self.cmdline("BOOT_IMAGE=/yutu/boot/x86_64/vmlinuz-linux archisobasedir=yutu archisosearchuuid=%s rw"
                     % self.UUID)
        self.mountinfo(None)
        self.udev("sdb1", "iso9660", self.UUID)
        self.udev("sdc1", "iso9660", "2025-01-01-00-00-00-00")    # an older Yutu stick also plugged in

    # fake tree helpers
    def mk(self, rel):
        p = rel if os.path.isabs(rel) else os.path.join(self.root, rel)
        os.makedirs(p, exist_ok=True)
        return p

    def link(self, rel, target):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        os.symlink(target, p)

    def dev(self, name, path, major, minor):
        self.mm[name] = "%d:%d" % (major, minor)
        self.link("sys/dev/block/%d:%d" % (major, minor), path)

    def udev(self, name, fs, uuid):
        with open(os.path.join(self.root, "run/udev/data/b" + self.mm[name]), "w") as f:
            f.write("S:disk/by-uuid/%s\nE:ID_FS_TYPE=%s\nE:ID_FS_UUID=%s\nE:ID_FS_UUID_ENC=%s\n" % (uuid, fs, uuid, uuid))

    def cmdline(self, text):
        with open(os.path.join(self.root, "proc/cmdline"), "w") as f:
            f.write(text + "\n")

    def mountinfo(self, source):
        lines = ["22 1 0:21 / /proc rw,nosuid shared:5 - proc proc rw",
                 "30 1 0:26 / / rw,relatime shared:1 - overlay airootfs rw,lowerdir=/run/archiso/sfs/airootfs"]
        if source:
            lines.insert(1, "25 1 8:17 / /run/archiso/bootmnt ro,relatime shared:12 - iso9660 %s ro,nojoliet" % source)
        with open(os.path.join(self.root, "proc/self/mountinfo"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def on_stick(self, device):
        env = dict(os.environ, YUTU_TEST_ROOT=self.root)
        p = subprocess.run(["/bin/sh", SCRIPT, device], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.stdout, "")
        return p.returncode == 0

    # cases
    def test_iso_mounted_as_partition_1(self):
        self.mountinfo("/dev/sdb1")
        self.assertTrue(self.on_stick("/dev/sdb3"))
        self.assertTrue(self.on_stick("/dev/sdb2"))
        self.assertFalse(self.on_stick("/dev/sdc3"))
        self.assertFalse(self.on_stick("/dev/nvme0n1p2"))

    def test_iso_mounted_as_whole_disk(self):
        self.mountinfo("/dev/sdb")
        self.assertTrue(self.on_stick("/dev/sdb3"))
        self.assertFalse(self.on_stick("/dev/sdc3"))

    def test_iso_mounted_by_uuid_link(self):
        self.mountinfo("/dev/disk/by-uuid/" + self.UUID)
        self.assertTrue(self.on_stick("/dev/sdb3"))
        self.assertFalse(self.on_stick("/dev/sdc3"))

    def test_copytoram_uses_the_command_line_uuid(self):
        self.mountinfo(None)
        self.assertTrue(self.on_stick("/dev/sdb3"))
        self.assertFalse(self.on_stick("/dev/sdc3"))

    def test_copytoram_iso_on_disk_and_partition_1_counts_once(self):
        self.mountinfo(None)
        self.udev("sdb", "iso9660", self.UUID)        # a dd-written stick shows the ISO on sdb and sdb1
        self.assertTrue(self.on_stick("/dev/sdb3"))
        self.assertTrue(self.on_stick("/dev/sdb2"))

    def test_copytoram_same_iso_on_two_disks_says_no(self):
        # The same ISO also on a loop device (major 7, sorts before sd*) or a disc: no telling which
        # one Yutu started from, so no partition of either gets the rule.
        ldir = self.mk("sys/devices/virtual/block/loop0")
        self.link("sys/class/block/loop0", ldir)
        pdir = self.mk(os.path.join(ldir, "loop0p1"))
        with open(os.path.join(pdir, "partition"), "w") as f:
            f.write("1\n")
        self.link("sys/class/block/loop0p1", pdir)
        self.dev("loop0", ldir, 7, 0)
        self.dev("loop0p1", pdir, 7, 1)
        self.mountinfo(None)
        self.udev("loop0", "iso9660", self.UUID)
        self.assertFalse(self.on_stick("/dev/sdb3"))
        self.assertFalse(self.on_stick("/dev/loop0p1"))
        os.remove(os.path.join(self.root, "run/udev/data/b7:0"))
        self.udev("sr0", "iso9660", self.UUID)
        self.assertFalse(self.on_stick("/dev/sdb3"))
        os.remove(os.path.join(self.root, "run/udev/data/b" + self.mm["sr0"]))
        self.assertTrue(self.on_stick("/dev/sdb3"))

    def test_unknown_start_disk_says_no(self):
        self.mountinfo(None)
        self.cmdline("BOOT_IMAGE=/vmlinuz root=/dev/nvme0n1p2 rw")   # the installed system
        self.assertFalse(self.on_stick("/dev/sdb3"))
        self.cmdline("archisosearchuuid=1999-01-01-00-00-00-00")
        self.assertFalse(self.on_stick("/dev/sdb3"))

    def test_started_from_a_disc_says_no_for_usb_partitions(self):
        self.mountinfo("/dev/sr0")
        self.assertFalse(self.on_stick("/dev/sdb3"))

    def test_whole_disks_and_bad_names_say_no(self):
        self.mountinfo("/dev/sdb1")
        for dev in ("/dev/sdb", "", "/dev/", "/dev/sdb9", "/dev/sd b3", "/dev/sdb3;true", "../sdb3/.."):
            self.assertFalse(self.on_stick(dev), dev)


if __name__ == "__main__":
    unittest.main()
