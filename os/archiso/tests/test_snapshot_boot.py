#!/usr/bin/env python3
"""yutu-install sets up booting into a snapshot only where it can work (read from the script, nothing is run)."""
import os
import re
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")


def text():
    with open(INSTALL) as f:
        return f.read()


def function(name):
    t = text()
    start = t.index("\n%s() {\n" % name)
    return t[start:t.index("\n%s\n" % name, start + 1)]


class SnapshotBoot(unittest.TestCase):
    def test_packages_need_snapper_and_grub(self):
        t = text()
        block = t[t.index("SNAP_PAC=0; SNAP_BOOT=0"):t.index('log "installing ${#PKGS[@]}')]
        self.assertIn('-f "$TARGET/etc/snapper/configs/root"', block)
        self.assertIn('-f "$TARGET/etc/default/grub"', block)
        self.assertIn("PKGS+=(snap-pac)", block)
        self.assertIn("PKGS+=(grub-btrfs inotify-tools)", block)
        # packages are chosen before they are installed
        self.assertLess(t.index("SNAP_PAC=0"), t.index('in_target pacman -Syu --needed'))

    def test_runs_before_the_last_boot_menu_update(self):
        t = text()
        self.assertLess(t.index("\nsetup_snapshot_boot\n"), t.index("\nsetup_plymouth\n"))

    def test_hook_matches_the_start_up_image(self):
        f = function("setup_snapshot_boot")
        self.assertIn("(( SNAP_BOOT )) || return 0", f)
        # systemd start-up image: systemd's own overlay, never grub-btrfs's udev-only hook
        self.assertRegex(f, r"bsystemd.*\n\s+hook=yutu-volatile; params=\"systemd.volatile=overlay\"")
        self.assertIn("hook=grub-btrfs-overlayfs", f)
        self.assertIn("add_systemd_unit systemd-volatile-root.service", f)

    def test_own_drop_in_and_marked_block(self):
        f = function("setup_snapshot_boot")
        self.assertIn("/etc/mkinitcpio.conf.d/60-yutu-snapshot-boot.conf", f)
        self.assertIn("HOOKS+=(%s)", f)
        self.assertNotRegex(f, r"sed[^\n]*mkinitcpio\.conf")
        self.assertIn('set_snapshot_params "$gbconf" "$params"', f)   # one marked block, see SnapshotParamsBlock
        self.assertIn("enable_unit grub-btrfsd.service", f)

    def test_generated_hook_is_valid_bash(self):
        f = function("setup_snapshot_boot")
        hook = f[f.index("<<'HOOK'\n") + 8:f.index("\nHOOK\n")]
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as h:
            h.write(hook + "\nadd_systemd_unit() { echo \"unit $1\"; }\nadd_module() { echo \"module $1\"; }\nbuild\n")
        try:
            out = subprocess.run(["bash", h.name], capture_output=True, text=True)
        finally:
            os.unlink(h.name)
        self.assertEqual(out.returncode, 0, out.stderr)
        # overlay: autodetect would leave it out of an installed system's start-up image (run 7 hang)
        self.assertEqual(out.stdout.split("\n")[:2], ["module overlay", "unit systemd-volatile-root.service"])

    def test_installer_recommends_grub(self):
        self.assertIn('Bootloader: pick "Grub"', text())


FSTAB = """# /dev/sda2 LABEL=yutu
UUID=d9d6b0ef-a1f2-45bf-b078-ff542f671b45	/         	btrfs     	rw,relatime,compress=zstd:3,discard=async,space_cache=v2,subvolid=256,subvol=/@	0 0

# /dev/sda2 LABEL=yutu
UUID=d9d6b0ef-a1f2-45bf-b078-ff542f671b45	/home     	btrfs     	rw,relatime,compress=zstd:3,discard=async,space_cache=v2,subvolid=257,subvol=/@home	0 0

# /dev/sda1
UUID=AD9D-E810	/boot     	vfat      	rw,relatime,fmask=0022,dmask=0022	0 2
"""


def run_drop(fstab_text, dry=False):
    t = text()
    start = t.index("\ndrop_root_subvolid() {\n")
    f = t[start:t.index("\n}\n", start)]          # the body; the script below closes it
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "fstab")
        with open(path, "w") as h:
            h.write(fstab_text)
        script = "log() { echo \"LOG $*\"; }\nDRY_RUN=%d\n%s\n}\ndrop_root_subvolid %s\n" % (int(dry), f, path)
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        with open(path) as h:
            return out, h.read()


class RootSubvolid(unittest.TestCase):
    """The generated fstab: subvolid= leaves the / line only; everything else stays."""

    def test_root_line_loses_subvolid_only(self):
        out, new = run_drop(FSTAB)
        self.assertEqual(out.returncode, 0, out.stderr)
        root = [l for l in new.splitlines() if not l.startswith("#") and l.split()[1:2] == ["/"]]
        self.assertEqual(len(root), 1)
        fields = root[0].split()
        self.assertEqual(fields[0], "UUID=d9d6b0ef-a1f2-45bf-b078-ff542f671b45")
        self.assertEqual(fields[3], "rw,relatime,compress=zstd:3,discard=async,space_cache=v2,subvol=/@")
        self.assertEqual(fields[4:], ["0", "0"])
        self.assertIn("subvolid=257,subvol=/@home", new)          # other lines untouched
        self.assertIn("UUID=AD9D-E810\t/boot", new)
        self.assertEqual([l for l in new.splitlines() if l.startswith("#")],
                         [l for l in FSTAB.splitlines() if l.startswith("#")])

    def test_second_run_changes_nothing(self):
        _, once = run_drop(FSTAB)
        out, twice = run_drop(once)
        self.assertEqual(once, twice)
        self.assertNotIn("LOG", out.stdout)

    def test_dry_run_writes_nothing(self):
        out, new = run_drop(FSTAB, dry=True)
        self.assertEqual(new, FSTAB)
        self.assertIn("LOG fstab: dropping subvolid=", out.stdout)

    def test_called_from_the_snapshot_step(self):
        self.assertIn('drop_root_subvolid "$TARGET/etc/fstab"', function("setup_snapshot_boot"))


class SnapshotEntryOptions(unittest.TestCase):
    """Options grub-btrfs puts on snapshot entries only (install test VM, 26 Dec: remount-fs always failed
    on the overlay root, ldconfig cost 15.8 s per snapshot start)."""

    def params_for(self, hooks_line):
        f = function("setup_snapshot_boot")
        start = f.index('    if [[ -f "$conf" ]]')
        end = f.index('    log "boot into a snapshot')
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, "mkinitcpio.conf")
            with open(conf, "w") as h:
                h.write(hooks_line + "\n")
            script = 'conf=%s\n%s\necho "$hook|$params"\n' % (conf, f[start:end])
            out = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.strip().split("|")

    def test_systemd_image(self):
        hook, params = self.params_for("HOOKS=(base systemd autodetect microcode modconf kms keyboard sd-vconsole block filesystems fsck)")
        self.assertEqual(hook, "yutu-volatile")
        self.assertEqual(params.split(), ["systemd.volatile=overlay", "systemd.mask=systemd-remount-fs.service",
                                          "systemd.mask=ldconfig.service"])

    def test_udev_image(self):
        hook, params = self.params_for("HOOKS=(base udev autodetect modconf block filesystems fsck)")
        self.assertEqual(hook, "grub-btrfs-overlayfs")
        self.assertEqual(params.split(), ["systemd.mask=systemd-remount-fs.service", "systemd.mask=ldconfig.service"])

    def test_only_snapshot_entries(self):
        # written to grub-btrfs's snapshot setting, never to GRUB_CMDLINE_LINUX*
        f = function("setup_snapshot_boot")
        self.assertIn("GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS", f)
        self.assertNotIn("GRUB_CMDLINE_LINUX", f)


GBCONF = """#!/usr/bin/env bash
# GRUB_BTRFS_SUBMENUNAME="Arch Linux snapshots"
#GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS=""
"""


class SnapshotParamsBlock(unittest.TestCase):
    """grub-btrfs config: one marked block; written once, brought up to date on a later run."""

    def apply(self, text, params):
        t = open(INSTALL).read()
        start = t.index("\nset_snapshot_params() {\n")
        body = t[start:t.index("\n}\n", start) + 3]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config")
            with open(path, "w") as h:
                h.write(text)
            out = subprocess.run(["bash", "-c", '%s\nset_snapshot_params %s "%s"\n' % (body, path, params)],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            with open(path) as h:
                return h.read()

    def test_first_run_appends_the_block(self):
        new = self.apply(GBCONF, "a=1 b=2")
        self.assertTrue(new.startswith(GBCONF))
        self.assertTrue(new.endswith('# yutu-snapshot-boot (remove these two lines to undo)\n'
                                     'GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS="a=1 b=2"\n'))

    def test_later_run_updates_the_line_once(self):
        old = self.apply(GBCONF, "systemd.volatile=overlay")
        new = self.apply(old, "systemd.volatile=overlay systemd.mask=x.service")
        self.assertEqual(new.count("# yutu-snapshot-boot"), 1)
        self.assertEqual(sum(l.startswith('GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS=') for l in new.splitlines()), 1)
        self.assertIn('GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS="systemd.volatile=overlay systemd.mask=x.service"', new)
        self.assertIn('#GRUB_BTRFS_SNAPSHOT_KERNEL_PARAMETERS=""', new)   # the package's commented line stays
        self.assertEqual(self.apply(new, "systemd.volatile=overlay systemd.mask=x.service"), new)


if __name__ == "__main__":
    unittest.main()
