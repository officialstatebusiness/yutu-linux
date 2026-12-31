#!/usr/bin/env python3
"""Tests for gongfu against a fake /sys + /proc + /etc + /boot tree.
Runs anywhere (including macOS) with:  python3 tea/tests/test_gongfu.py
Nothing outside a temporary folder is touched."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "gongfu")


def load():
    loader = importlib.machinery.SourceFileLoader("gongfu", SCRIPT)
    spec = importlib.util.spec_from_loader("gongfu", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


GF = load()
ENTRY = "/boot/loader/entries/2026-12-11_linux.conf"
ENTRY_TEXT = ("title   Yutu (linux)\nlinux   /vmlinuz-linux\ninitrd  /amd-ucode.img\n"
              "initrd  /initramfs-linux.img\noptions root=PARTUUID=abc rw quiet splash\n")


def w(root, path, text):
    full = root + path
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)


def rd(path):
    with open(path) as f:
        return f.read()


def fake_machine(root, vendor="AuthenticAMD", virt="none", gpu="0x1002", tb_root=False,
                 board="", live=False, zram_gen=True, battery=False, x3d=None):
    w(root, "/yutu-test/arch", "x86_64")
    w(root, "/yutu-test/virt", virt)
    w(root, "/proc/cpuinfo", "processor\t: 0\nvendor_id\t: %s\nmodel name\t: Test Ryzen 9\n"
      "processor\t: 1\nvendor_id\t: %s\nmodel name\t: Test Ryzen 9\n" % (vendor, vendor))
    w(root, "/proc/meminfo", "MemTotal:       65536000 kB\n")
    w(root, "/proc/swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 8388604 0 100\n")
    w(root, "/proc/sys/vm/swappiness", "60")
    w(root, "/proc/sys/vm/page-cluster", "3")
    w(root, "/proc/sys/vm/watermark_boost_factor", "15000")
    w(root, "/proc/sys/vm/max_map_count", "1048576")
    w(root, "/proc/sys/kernel/random/boot_id", "boot-1")
    w(root, "/proc/cmdline", "root=PARTUUID=abc rw quiet splash\n")
    w(root, "/sys/class/dmi/id/board_name", board)
    w(root, "/sys/devices/system/cpu/amd_pstate/status", "active")
    for c in ("cpu0", "cpu1"):
        b = "/sys/devices/system/cpu/%s/cpufreq/" % c
        w(root, b + "scaling_driver", "amd-pstate-epp")
        w(root, b + "scaling_governor", "powersave")
        w(root, b + "energy_performance_preference", "balance_performance")
        w(root, b + "energy_performance_available_preferences",
          "default performance balance_performance balance_power power")
    w(root, "/sys/kernel/mm/transparent_hugepage/enabled", "[always] madvise never")
    w(root, "/sys/kernel/mm/transparent_hugepage/defrag",
      "always defer defer+madvise [madvise] never")
    w(root, "/sys/block/nvme0n1/queue/rotational", "0")
    w(root, "/sys/block/nvme0n1/queue/scheduler", "[mq-deadline] kyber bfq none")
    w(root, "/sys/class/drm/card0/device/vendor", gpu)
    w(root, "/sys/class/drm/card0/device/mem_info_vram_total", str(16 * 1024 ** 3))
    if zram_gen:
        w(root, GF.ZRAM_GENERATOR, "")
    if battery:
        w(root, "/sys/class/power_supply/BAT0/type", "Battery")
        w(root, "/sys/class/power_supply/AC/type", "Mains")
        w(root, "/sys/class/power_supply/AC/online", "0")
    if x3d:
        w(root, GF.X3D_DRIVER_DIR + "/AMDI0101:00/amd_x3d_mode", x3d)
    w(root, ENTRY, ENTRY_TEXT)
    w(root, "/boot/EFI/systemd/systemd-bootx64.efi", "binary")
    # root filesystem device
    dev_dir = root + "/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/nvme/nvme0/nvme0n1/nvme0n1p3"
    os.makedirs(dev_dir, exist_ok=True)
    if tb_root:
        w(root, "/sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0/removable", "removable")
    os.makedirs(root + "/sys/class/block", exist_ok=True)
    os.symlink(dev_dir, root + "/sys/class/block/nvme0n1p3")
    if live:
        w(root, "/proc/self/mountinfo", "22 1 0:20 / / rw - overlay airootfs rw\n")
    else:
        w(root, "/proc/self/mountinfo", "29 1 259:3 / / rw - btrfs /dev/nvme0n1p3 rw\n")


def fake_ppd(root, current="balanced", with_performance=True):
    """A stand-in powerprofilesctl that keeps its profile in a file."""
    state = root + "/ppd-profile"
    with open(state, "w") as f:
        f.write(current)
    perf = "  performance:\n    Driver: amd_pstate\n\n" if with_performance else ""
    script = root + "/fake-powerprofilesctl"
    with open(script, "w") as f:
        f.write('#!/bin/sh\ncase "$1" in\n'
                '  get) cat "%s" ;;\n'
                '  set) printf %%s "$2" > "%s" ;;\n'
                '  list) printf "%%s" "%s  balanced:\\n    Driver: amd_pstate\\n\\n'
                '  power-saver:\\n    Driver: amd_pstate\\n" ;;\n'
                '  *) exit 2 ;;\nesac\n' % (state, state, perf))
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    return script, state


def run(root, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = GF.main(["--root", root] + list(args))
    return rc, out.getvalue()


class GongfuTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.environ.pop("GONGFU_TEST_PPD", None)

    def tearDown(self):
        os.environ.pop("GONGFU_TEST_PPD", None)
        self.tmp.cleanup()

    def snapshot(self):
        result = {}
        for d, _, files in os.walk(self.root):
            for f in files:
                p = os.path.join(d, f)
                if not os.path.islink(p):
                    with open(p) as fh:
                        result[p] = fh.read()
        return result

    def conf(self, text):
        w(self.root, GF.CONFIG_FILE, text)

    # ---- the safety rules carried over from forge-tune ----
    def test_dry_run_changes_nothing(self):
        fake_machine(self.root)
        before = self.snapshot()
        rc, out = run(self.root)
        self.assertEqual(rc, 0)
        self.assertIn("dry run", out)
        self.assertIn("energy_performance_preference", out)
        self.assertIn("Gibbous", out)
        self.assertEqual(before, self.snapshot())

    def test_apply_then_revert(self):
        fake_machine(self.root)
        before = self.snapshot()
        rc, _ = run(self.root, "--apply")
        self.assertEqual(rc, 0)
        cpu0 = self.root + "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"
        self.assertEqual(rd(cpu0), "performance")
        self.assertEqual(rd(self.root + "/sys/block/nvme0n1/queue/scheduler"), "none")
        self.assertEqual(rd(self.root + "/proc/sys/vm/swappiness"), "180")
        # Arch's default (1048576) is already enough: gongfu leaves it alone.
        self.assertEqual(rd(self.root + "/proc/sys/vm/max_map_count"), "1048576")
        zram = rd(self.root + "/etc/systemd/zram-generator.conf")
        self.assertIn("zram-size = 16384", zram)  # 62.5 GiB RAM -> capped at 16 GiB
        self.assertTrue(zram.startswith(GF.MANAGED_HEADER))
        prof = json.loads(rd(self.root + "/var/lib/yutu/hwprofile.json"))
        self.assertTrue(prof["applied"])
        self.assertIn("amd_gtt_recommendation", prof)
        self.assertTrue(os.path.exists(self.root + "/var/lib/yutu/gongfu-state.json"))
        # Second apply is a no-op on runtime values.
        _, out2 = run(self.root, "--apply")
        self.assertNotIn("set     /sys/devices/system/cpu/cpu0", out2)
        rc, _ = run(self.root, "--revert", "--apply")
        self.assertEqual(rc, 0)
        after = self.snapshot()
        for path, text in before.items():
            # Real sysfs choice files show "[x]"; the fake tree stores the raw word.
            self.assertEqual(GF.selected_option(after.get(path)), GF.selected_option(text), path)
        self.assertFalse(os.path.exists(self.root + "/etc/systemd/zram-generator.conf"))
        self.assertFalse(os.path.exists(self.root + "/etc/sysctl.d/90-yutu-gongfu.conf"))

    # ---- unwritten file data (writeback limits) ----
    def dirty(self, ratio="20", bg_ratio="10", nbytes="0", bg_bytes="0"):
        for k, v in (("dirty_ratio", ratio), ("dirty_background_ratio", bg_ratio),
                     ("dirty_bytes", nbytes), ("dirty_background_bytes", bg_bytes)):
            w(self.root, "/proc/sys/vm/" + k, v)

    def test_writeback_limits_applied_and_reverted(self):
        fake_machine(self.root)                                   # 62.5 GiB of memory
        self.dirty()
        rc, out = run(self.root)
        self.assertEqual(rc, 0)
        self.assertIn("vm.dirty_bytes = 268435456", out)
        self.assertIn("vm.dirty_background_bytes = 134217728", out)
        run(self.root, "--apply")
        self.assertIn("vm.dirty_bytes = 268435456", rd(self.root + "/etc/sysctl.d/90-yutu-gongfu.conf"))
        self.assertEqual(rd(self.root + "/proc/sys/vm/dirty_bytes"), "268435456")
        self.assertEqual(rd(self.root + "/proc/sys/vm/dirty_background_bytes"), "134217728")
        # the kernel zeroes the ratios when a byte limit is written: do that here, as it would
        w(self.root, "/proc/sys/vm/dirty_ratio", "0")
        w(self.root, "/proc/sys/vm/dirty_background_ratio", "0")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, out = run(self.root, "--revert", "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(err.getvalue(), "")
        # the ratios come back (which makes the kernel drop the byte limits); 0 is never written to *_bytes
        self.assertEqual(rd(self.root + "/proc/sys/vm/dirty_ratio"), "20")
        self.assertEqual(rd(self.root + "/proc/sys/vm/dirty_background_ratio"), "10")
        self.assertNotIn("dirty_bytes back to 0", out)
        self.assertNotIn("dirty_background_bytes back to 0", out)

    def test_writeback_left_alone_when_set_by_hand_off_or_small(self):
        fake_machine(self.root)
        self.dirty(nbytes="1073741824")                            # a limit someone chose
        _, out = run(self.root)
        self.assertNotIn("dirty_background_bytes", out)
        self.conf("writeback = off\n")
        self.dirty()
        _, out = run(self.root)
        self.assertNotIn("dirty_bytes", out)
        self.conf("writeback = on\n")
        w(self.root, "/proc/meminfo", "MemTotal:        4000000 kB\n")  # a 4 GB machine
        _, out = run(self.root)
        self.assertNotIn("dirty_bytes", out)

    def test_writeback_second_apply_changes_nothing(self):
        fake_machine(self.root)
        self.dirty()
        run(self.root, "--apply")
        _, out = run(self.root, "--apply")
        self.assertNotIn("set     /proc/sys/vm/dirty", out)

    # ---- Wi-Fi power saving ----
    def wifi(self, nm=True):
        os.makedirs(self.root + "/sys/class/net/wlan0/wireless", exist_ok=True)
        os.makedirs(self.root + "/sys/class/net/enp5s0", exist_ok=True)
        if nm:
            w(self.root, "/usr/lib/systemd/system/NetworkManager.service", "[Unit]\n")

    def test_desktop_wifi_power_saving_off_and_reverted(self):
        fake_machine(self.root)
        self.wifi()
        rc, out = run(self.root)                                  # dry run: planned, not written
        self.assertEqual(rc, 0)
        self.assertIn(GF.WIFI_CONF, out)
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))
        rc, _ = run(self.root, "--apply")
        self.assertEqual(rc, 0)
        text = rd(self.root + GF.WIFI_CONF)
        self.assertTrue(text.startswith(GF.MANAGED_HEADER))
        self.assertIn("[connection]", text)
        self.assertIn("wifi.powersave = 2", text)
        rc, _ = run(self.root, "--revert", "--apply")
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))

    def test_laptop_keeps_wifi_power_saving_unless_asked(self):
        fake_machine(self.root, battery=True)
        self.wifi()
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))
        self.conf("wifi_power_save = off\n")
        run(self.root, "--apply")
        self.assertIn("wifi.powersave = 2", rd(self.root + GF.WIFI_CONF))

    def test_wifi_power_saving_left_alone(self):
        fake_machine(self.root)                                    # no Wi-Fi card
        w(self.root, "/usr/lib/systemd/system/NetworkManager.service", "[Unit]\n")
        os.makedirs(self.root + "/sys/class/net/enp5s0", exist_ok=True)
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))
        self.wifi(nm=False)                                        # a card, but no NetworkManager
        os.remove(self.root + "/usr/lib/systemd/system/NetworkManager.service")
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))
        self.wifi()
        self.conf("wifi_power_save = system\n")                   # the user wants the default
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))
        self.conf("wifi_power_save = sometimes\n")
        rc, out = run(self.root, "--apply")
        self.assertEqual(rc, 0)
        self.assertIn("wifi_power_save = sometimes is not known", out)
        self.assertFalse(os.path.exists(self.root + GF.WIFI_CONF))

    def test_split_lock_is_opt_in(self):
        fake_machine(self.root)
        w(self.root, "/proc/sys/kernel/split_lock_mitigate", "1")
        rc, _ = run(self.root, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(rd(self.root + "/proc/sys/kernel/split_lock_mitigate"), "1")
        self.assertNotIn("split_lock", rd(self.root + "/etc/sysctl.d/90-yutu-gongfu.conf"))

    def test_split_lock_off_for_games_when_asked_and_reverted(self):
        fake_machine(self.root)
        w(self.root, "/proc/sys/kernel/split_lock_mitigate", "1")
        self.conf("split_lock = on\n")
        rc, _ = run(self.root, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(rd(self.root + "/proc/sys/kernel/split_lock_mitigate"), "0")
        self.assertIn("kernel.split_lock_mitigate = 0", rd(self.root + "/etc/sysctl.d/90-yutu-gongfu.conf"))
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(self.root + "/proc/sys/kernel/split_lock_mitigate"), "1")

    def test_old_max_map_count_topped_up_to_arch_default_only(self):
        fake_machine(self.root)
        w(self.root, "/proc/sys/vm/max_map_count", "65530")
        run(self.root, "--apply")
        self.assertEqual(rd(self.root + "/proc/sys/vm/max_map_count"), "1048576")
        self.assertIn("vm.max_map_count = 1048576", rd(self.root + "/etc/sysctl.d/90-yutu-gongfu.conf"))

    def test_thp_modes(self):
        for mode, want in (("on", "madvise"), ("madvise", "madvise"), ("always", "always")):
            with self.subTest(mode=mode):
                root = tempfile.mkdtemp(dir=self.root)
                fake_machine(root)
                w(root, "/sys/kernel/mm/transparent_hugepage/enabled", "always [madvise] never"
                  if want == "always" else "[always] madvise never")
                w(root, GF.CONFIG_FILE, "thp = %s\n" % mode)
                run(root, "--apply")
                self.assertEqual(rd(root + "/sys/kernel/mm/transparent_hugepage/enabled"), want)
        root = tempfile.mkdtemp(dir=self.root)
        fake_machine(root)
        w(root, GF.CONFIG_FILE, "thp = off\n")
        run(root, "--apply")
        self.assertEqual(rd(root + "/sys/kernel/mm/transparent_hugepage/enabled"), "[always] madvise never")
        w(root, GF.CONFIG_FILE, "thp = huge\n")
        _, out = run(root)
        self.assertIn("thp = huge is not known", out)

    def test_nvme_kyber_opt_in(self):
        fake_machine(self.root)
        self.conf("nvme_scheduler = kyber\n")
        run(self.root, "--apply")
        self.assertEqual(rd(self.root + "/sys/block/nvme0n1/queue/scheduler"), "kyber")
        rules = rd(self.root + "/etc/udev/rules.d/60-yutu-gongfu-iosched.rules")
        self.assertIn('KERNEL=="nvme[0-9]*n[0-9]*", ATTR{queue/scheduler}="kyber"', rules)

    def test_nvidia_shader_cache_and_revert(self):
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/yutu-test/nvidia-installed", "")
        path = self.root + "/etc/environment.d/60-yutu-gongfu-shadercache.conf"
        run(self.root, "--apply")
        text = rd(path)
        self.assertIn("__GL_SHADER_DISK_CACHE_SIZE=10737418240", text)
        self.assertIn("__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1", text)
        run(self.root, "--revert", "--apply")
        self.assertFalse(os.path.exists(path))

    def test_nvidia_shader_cache_off_and_not_without_nvidia(self):
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/yutu-test/nvidia-installed", "")
        self.conf("nvidia_shader_cache = off\n")
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + "/etc/environment.d/60-yutu-gongfu-shadercache.conf"))
        root = tempfile.mkdtemp(dir=self.root)
        fake_machine(root)            # AMD card
        run(root, "--apply")
        self.assertFalse(os.path.exists(root + "/etc/environment.d/60-yutu-gongfu-shadercache.conf"))

    def test_nvidia_suspend_report_only(self):
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/yutu-test/nvidia-installed", "")
        w(self.root, "/sys/module/nvidia/version", "595.1")
        w(self.root, "/proc/driver/nvidia/params", "PreserveVideoMemoryAllocations: 1\n"
          'TemporaryFilePath: "/var/tmp"\n')
        before = self.snapshot()
        _, out = run(self.root)
        self.assertIn("nvidia-suspend.service and nvidia-resume.service are not switched on", out)
        self.assertEqual(before, self.snapshot())
        w(self.root, "/etc/systemd/system/systemd-suspend.service.wants/nvidia-suspend.service", "")
        w(self.root, "/etc/systemd/system/systemd-suspend.service.wants/nvidia-resume.service", "")
        _, out = run(self.root)
        self.assertNotIn("not switched on", out)

    def test_no_id_hides_the_machine_key(self):
        fake_machine(self.root)
        _, out = run(self.root, "--detect")
        key = json.loads(out)["machine_key"]
        _, out = run(self.root, "--no-id")
        self.assertNotIn(key, out)
        self.assertIn("machine key left out", out)

    def test_health_microcode(self):
        fake_machine(self.root)
        _, out = run(self.root)
        self.assertIn("microcode update is not installed (/boot/amd-ucode.img missing)", out)
        w(self.root, "/boot/amd-ucode.img", "x")
        _, out = run(self.root)
        self.assertNotIn("microcode", out)

    def test_health_ntsync(self):
        fake_machine(self.root)
        w(self.root, "/proc/sys/kernel/osrelease", "6.18.2-arch1-1")
        _, out = run(self.root)
        self.assertIn("/dev/ntsync is missing on kernel 6.18", out)
        w(self.root, "/dev/ntsync", "")
        _, out = run(self.root)
        self.assertNotIn("ntsync", out)
        w(self.root, "/proc/sys/kernel/osrelease", "6.12.9-lts")
        os.remove(self.root + "/dev/ntsync")
        _, out = run(self.root)
        self.assertNotIn("ntsync", out)

    def test_health_swap_order(self):
        fake_machine(self.root)
        w(self.root, "/proc/swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 8388604 0 100\n"
          "/dev/nvme0n1p2 partition 16777212 0 100\n")
        before = self.snapshot()
        _, out = run(self.root)
        self.assertIn("Swap /dev/nvme0n1p2 (priority 100) is used before the fast compressed swap", out)
        self.assertEqual(before, self.snapshot())
        w(self.root, "/proc/swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 8388604 0 100\n"
          "/dev/nvme0n1p2 partition 16777212 0 -2\n")
        _, out = run(self.root)
        self.assertNotIn("is used before", out)

    def test_config_file_and_defaults_agree(self):
        """Every setting gongfu knows is written in the shipped settings file with a comment above it, with the
        same value as the built-in default, and the file has no setting gongfu does not know."""
        path = os.path.join(HERE, "..", "etc", "yutu", "gongfu.conf")
        lines = rd(path).splitlines()
        seen = {}
        for i, raw in enumerate(lines):
            line = raw.split("#", 1)[0].strip()
            if "=" not in line:
                continue
            k, _, v = (x.strip() for x in line.partition("="))
            self.assertIn(k, GF.DEFAULT_CONFIG, "unknown setting %s in gongfu.conf" % k)
            j = i - 1
            while j >= 0 and not lines[j].strip():
                j -= 1
            above = [x for x in lines[max(0, j - 8):i] if x.startswith("#")]
            self.assertTrue(above, "%s has no comment above it" % k)
            seen[k] = v
        self.assertEqual(seen, GF.DEFAULT_CONFIG)

    def test_revert_dry_run_changes_nothing(self):
        fake_machine(self.root)
        run(self.root, "--apply")
        before = self.snapshot()
        _, out = run(self.root, "--revert")
        self.assertIn("[dry-run]", out)
        self.assertEqual(before, self.snapshot())

    def test_existing_user_file_is_backed_up_and_restored(self):
        fake_machine(self.root)
        w(self.root, "/etc/systemd/zram-generator.conf", "[zram0]\nzram-size = 4096\n")
        run(self.root, "--apply")
        run(self.root, "--apply")  # must not overwrite the original backup
        self.assertTrue(os.path.exists(
            self.root + "/var/lib/yutu/gongfu-backup/etc/systemd/zram-generator.conf"))
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(self.root + "/etc/systemd/zram-generator.conf"),
                         "[zram0]\nzram-size = 4096\n")

    def test_unknown_hardware_stays_dry_run(self):
        fake_machine(self.root, virt="kvm")
        before = self.snapshot()
        _, out = run(self.root, "--apply")
        self.assertIn("not recognised", out)
        self.assertEqual(before, self.snapshot())

    def test_unknown_cpu_vendor_stays_dry_run(self):
        fake_machine(self.root, vendor="WeirdCPU")
        before = self.snapshot()
        _, out = run(self.root, "--apply")
        self.assertIn("not recognised", out)
        self.assertEqual(before, self.snapshot())

    def test_boot_mode_respects_config(self):
        fake_machine(self.root)
        before = self.snapshot()
        run(self.root, "--boot")  # default mode = dry-run
        self.assertEqual(before, self.snapshot())
        self.conf("mode = apply\n")
        run(self.root, "--boot")
        self.assertTrue(os.path.exists(self.root + "/var/lib/yutu/hwprofile.json"))

    def test_config_mistakes_are_reported_not_dropped(self):
        """A typo in a setting's name, a value gongfu does not know and a line that is not 'setting = value' are
        each named in a warning with their line, and the default stays in force."""
        fake_machine(self.root)
        self.conf("wirteback = off\nzram = yes\nmode = aply\n[tuning]\nfrobnicate = 1\nsensors = OFF\n")
        t = GF.Tuner(self.root, False, False)
        cfg = GF.load_config(t)
        self.assertEqual(cfg["writeback"], "on")
        self.assertEqual(cfg["zram"], "on")
        self.assertEqual(cfg["mode"], "dry-run")          # a misspelt mode never turns into apply
        self.assertEqual(cfg["sensors"], "off")           # capitals are fine
        text = "\n".join(t.warnings)
        self.assertIn("line 1: unknown setting 'wirteback' (did you mean writeback?)", text)
        self.assertIn("line 2: zram = yes is not known; use on or off. Keeping zram = on", text)
        self.assertIn("line 3: mode = aply is not known; use dry-run or apply. Keeping mode = dry-run", text)
        self.assertIn("line 4: '[tuning]' is not a setting", text)
        self.assertIn("line 5: unknown setting 'frobnicate'; ignored", text)
        self.assertEqual(len(t.warnings), 5)
        _, out = run(self.root)
        self.assertIn("warning: /etc/yutu/gongfu.conf line 1: unknown setting 'wirteback'", out)

    def test_other_words_for_off_stay_off(self):
        fake_machine(self.root)
        self.conf("zram = no\nsysctl = false\nwriteback = 0\nio_scheduler = Disabled\nnvidia_runtime_pm = no\n")
        t = GF.Tuner(self.root, False, False)
        cfg = GF.load_config(t)
        for k in ("zram", "sysctl", "writeback", "io_scheduler", "nvidia_runtime_pm"):
            self.assertEqual(cfg[k], "off", k)
        self.assertEqual(t.warnings, [])

    def test_config_read_twice_warns_once(self):
        self.conf("zram = maybe\n")
        t = GF.Tuner(self.root, False, False)
        GF.load_config(t)
        GF.load_config(t)
        self.assertEqual(len(t.warnings), 1)

    def test_bad_config_file_is_a_clear_error(self):
        missing = os.path.join(self.root, "nope.conf")
        binary = os.path.join(self.root, "bin.conf")
        with open(binary, "wb") as f:
            f.write(b"\xff\xfe\x00garbage")
        for path, why in ((missing, "no such file or directory"), (binary, "it is not a text file"),
                          (self.root, "is a directory")):
            with self.assertRaises(SystemExit) as cm:
                GF.load_config(GF.Tuner(self.root, False, False), path)
            self.assertEqual(str(cm.exception), "gongfu: cannot read config %s: %s" % (path, why))

    def test_shipped_config_gives_no_warnings(self):
        shipped = os.path.join(HERE, "..", "etc", "yutu", "gongfu.conf")
        t = GF.Tuner(self.root, False, False)
        GF.load_config(t, shipped)
        self.assertEqual(t.warnings, [])

    def test_shipped_config_is_dry_run(self):
        shipped = os.path.join(HERE, "..", "etc", "yutu", "gongfu.conf")
        t = GF.Tuner(self.root, False, False)
        cfg = GF.load_config(t, shipped)
        self.assertEqual(cfg["mode"], "dry-run")
        self.assertEqual(cfg["amd_gtt"], "recommend")
        self.assertEqual(cfg["x3d_mode"], "off")
        self.assertEqual(cfg["nvidia_rebar"], "off")
        self.assertEqual(set(cfg), set(GF.DEFAULT_CONFIG))

    def test_portable_detection(self):
        fake_machine(self.root, tb_root=True)
        self.assertTrue(GF.detect_portable(GF.Tuner(self.root, False, False)))

    def test_live_iso_counts_as_portable(self):
        fake_machine(self.root, live=True)
        self.assertTrue(GF.detect_portable(GF.Tuner(self.root, False, False)))

    def test_fixed_disk_detection(self):
        fake_machine(self.root)
        self.assertFalse(GF.detect_portable(GF.Tuner(self.root, False, False)))

    def test_udev_rule_skips_partitions(self):
        fake_machine(self.root)
        run(self.root, "--apply")
        rules = rd(self.root + "/etc/udev/rules.d/60-yutu-gongfu-iosched.rules")
        for line in rules.splitlines()[1:]:
            self.assertIn('ENV{DEVTYPE}=="disk"', line)

    def test_refuses_firmware_and_efi_paths(self):
        t = GF.Tuner(self.root, True, False)
        with self.assertRaises(PermissionError):
            t.set_runtime("/sys/firmware/efi/efivars/x", "1", "test")
        with self.assertRaises(PermissionError):
            t.set_runtime("/sys/bus/pci/devices/0000:01:00.0/resource0_resize", "1", "test")
        with self.assertRaises(PermissionError):
            t.set_runtime("/sys/devices/system/cpu/../../firmware/x", "1", "test")
        with self.assertRaises(PermissionError):
            t.write_file("/etc/fstab", "x", "test")
        with self.assertRaises(PermissionError):
            t.edit_bootcfg("/boot/EFI/systemd/systemd-bootx64.efi", ["a=1"], [], "test")
        with self.assertRaises(PermissionError):
            t.edit_bootcfg("/boot/loader/loader.conf", ["a=1"], [], "test")
        with self.assertRaises(PermissionError):
            t.edit_bootcfg("/boot/vmlinuz-linux", ["a=1"], [], "test")

    # ---- zram on Arch ----
    def test_zram_skipped_without_generator(self):
        fake_machine(self.root, zram_gen=False)
        w(self.root, "/proc/swaps", "Filename Type Size Used Priority\n")
        _, out = run(self.root, "--apply")
        self.assertIn("zram-generator package is not installed", out)
        self.assertFalse(os.path.exists(self.root + "/etc/systemd/zram-generator.conf"))
        # No zram, no swap: do not raise swappiness.
        self.assertEqual(rd(self.root + "/proc/sys/vm/swappiness"), "60")

    # ---- moon phases via power-profiles-daemon ----
    def test_ppd_sets_gibbous_and_reverts(self):
        fake_machine(self.root)
        script, state = fake_ppd(self.root, "balanced")
        os.environ["GONGFU_TEST_PPD"] = script
        cpu0 = self.root + "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"
        _, out = run(self.root, "--apply")
        self.assertIn("Half Moon (balanced) -> Gibbous (performance)", out)
        self.assertEqual(rd(state), "performance")
        self.assertEqual(rd(cpu0), "balance_performance")  # EPP left to the daemon
        _, out = run(self.root, "--revert", "--apply")
        self.assertIn("back to Half Moon", out)
        self.assertEqual(rd(state), "balanced")

    def test_boot_leaves_phase_to_the_phase_unit(self):
        # gongfu.service runs before power-profiles-daemon exists at boot; asking it would wait on it.
        fake_machine(self.root)
        self.conf("mode = apply\n")
        script, state = fake_ppd(self.root, "balanced")
        os.environ["GONGFU_TEST_PPD"] = script
        _, out = run(self.root, "--boot")
        self.assertIn("gongfu-phase.service", out)
        self.assertEqual(rd(state), "balanced")
        _, out = run(self.root, "--boot", "--phase-only")
        self.assertIn("Half Moon (balanced) -> Gibbous (performance)", out)
        self.assertEqual(rd(state), "performance")
        self.assertNotIn("swappiness", out)          # phase only: no other rule ran

    def test_units_have_no_startup_loop(self):
        units = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "systemd")
        with open(os.path.join(units, "gongfu.service")) as f:
            main = f.read()
        after = [l for l in main.splitlines() if l.startswith("After=")]
        self.assertNotIn("power-profiles-daemon", " ".join(after))
        self.assertIn("WantedBy=multi-user.target", main)
        with open(os.path.join(units, "gongfu-phase.service")) as f:
            phase = f.read()
        self.assertIn("After=multi-user.target power-profiles-daemon.service", phase)
        self.assertIn("ExecStart=/usr/local/bin/gongfu --boot --phase-only", phase)

    def test_ppd_on_battery_uses_half_moon(self):
        fake_machine(self.root, battery=True)
        script, state = fake_ppd(self.root, "power-saver")
        os.environ["GONGFU_TEST_PPD"] = script
        run(self.root, "--apply")
        self.assertEqual(rd(state), "balanced")

    def test_desktop_with_a_wireless_pad_is_on_mains(self):
        # A pad's battery (scope Device) once made a desktop look like a laptop on battery: Half Moon
        # instead of Gibbous, and a laptop-only graphics card sleep rule on a desktop.
        fake_machine(self.root)
        w(self.root, "/sys/class/power_supply/ps-controller-battery-aa/type", "Battery")
        w(self.root, "/sys/class/power_supply/ps-controller-battery-aa/scope", "Device")
        w(self.root, "/sys/class/power_supply/ps-controller-battery-aa/status", "Discharging")
        t = GF.Tuner(self.root, False, False)
        self.assertEqual(GF.detect_power(t), (False, True))
        script, state = fake_ppd(self.root, "balanced")
        os.environ["GONGFU_TEST_PPD"] = script
        run(self.root, "--apply")
        self.assertEqual(rd(state), "performance")

    def test_laptop_power_sources(self):
        t = GF.Tuner(self.root, False, False)
        ps = "/sys/class/power_supply/"
        w(self.root, ps + "BAT0/type", "Battery")
        w(self.root, ps + "BAT0/status", "Discharging")
        w(self.root, ps + "ACAD/type", "Mains")
        w(self.root, ps + "ACAD/online", "0")
        self.assertEqual(GF.detect_power(t), (True, False))
        # charging over USB-C only: the ACPI adapter entry may stay 0
        w(self.root, ps + "ucsi-source-psy-USBC000:001/type", "USB")
        w(self.root, ps + "ucsi-source-psy-USBC000:001/online", "1")
        self.assertEqual(GF.detect_power(t), (True, True))
        w(self.root, ps + "ucsi-source-psy-USBC000:001/online", "0")
        w(self.root, ps + "BAT0/status", "Charging")
        self.assertEqual(GF.detect_power(t), (True, True))
        # an empty battery bay is not a battery
        w(self.root, ps + "BAT0/present", "0")
        self.assertEqual(GF.detect_power(t), (False, True))

    def test_ppd_without_performance_profile(self):
        fake_machine(self.root)
        script, state = fake_ppd(self.root, "power-saver", with_performance=False)
        os.environ["GONGFU_TEST_PPD"] = script
        _, out = run(self.root, "--apply")
        self.assertIn("no Gibbous", out)
        self.assertEqual(rd(state), "balanced")

    def test_cpu_profile_off_and_half_moon(self):
        fake_machine(self.root)
        cpu0 = self.root + "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"
        self.conf("cpu_profile = off\n")
        _, out = run(self.root, "--apply")
        self.assertNotIn("energy_performance_preference", out)
        self.conf("cpu_profile = crescent\n")
        run(self.root, "--apply")
        self.assertEqual(rd(cpu0), "power")
        self.conf("cpu_profile = bogus\n")
        _, out = run(self.root)
        self.assertIn("cpu_profile = bogus is not known", out)

    # ---- X3D V-Cache optimizer ----
    def test_x3d_reports_by_default(self):
        fake_machine(self.root, x3d="frequency")
        path = self.root + GF.X3D_DRIVER_DIR + "/AMDI0101:00/amd_x3d_mode"
        _, out = run(self.root, "--apply")
        self.assertIn("Processor cache optimizer found (mode frequency)", out)
        self.assertEqual(rd(path), "frequency")

    def test_x3d_cache_mode_and_revert(self):
        fake_machine(self.root, x3d="frequency")
        path = self.root + GF.X3D_DRIVER_DIR + "/AMDI0101:00/amd_x3d_mode"
        self.conf("x3d_mode = cache\n")
        run(self.root, "--apply")
        self.assertEqual(rd(path), "cache")
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(path), "frequency")

    # ---- board and GPUs ----
    def test_proart_sensors_file(self):
        fake_machine(self.root, board="ProArt X870E-CREATOR WIFI")
        _, out = run(self.root, "--apply")
        self.assertIn("ProArt X870E-CREATOR WIFI", out)     # the board name the machine reports
        self.assertIn("nct6775", rd(self.root + "/etc/modules-load.d/yutu-gongfu-sensors.conf"))
        run(self.root, "--revert", "--apply")
        self.assertFalse(os.path.exists(self.root + "/etc/modules-load.d/yutu-gongfu-sensors.conf"))

    def test_generic_board_no_sensors_file(self):
        fake_machine(self.root, board="Some Other Board")
        run(self.root, "--apply")
        self.assertFalse(os.path.exists(self.root + "/etc/modules-load.d/yutu-gongfu-sensors.conf"))

    def test_proart_dual_gpu_link_note(self):
        fake_machine(self.root, board="ProArt X870E-CREATOR WIFI", gpu="0x10de")
        w(self.root, "/sys/class/drm/card0/device/current_link_width", "8")
        w(self.root, "/sys/class/drm/card1/device/vendor", "0x1002")
        w(self.root, "/sys/class/drm/card1/device/mem_info_vram_total", str(16 * 1024 ** 3))
        w(self.root, "/sys/class/drm/card1/device/current_link_width", "4")
        _, out = run(self.root)
        self.assertIn("card1 runs at PCIe x4", out)
        self.assertNotIn("card0 runs at", out)

    def hybrid_laptop(self, control, status, d3=None):
        fake_machine(self.root, vendor="GenuineIntel", gpu="0x8086", battery=True)
        w(self.root, "/sys/class/drm/card0/device/boot_vga", "1")
        w(self.root, "/sys/class/drm/card1/device/vendor", "0x10de")
        w(self.root, "/sys/class/drm/card1/device/boot_vga", "0")
        w(self.root, "/sys/class/drm/card1/device/power/control", control)
        w(self.root, "/sys/class/drm/card1/device/power/runtime_status", status)
        w(self.root, "/yutu-test/nvidia-installed", "")
        if d3:
            w(self.root, "/proc/driver/nvidia/gpus/0000:01:00.0/power",
              "Runtime D3 status:          %s\nVideo Memory:               Off\n" % d3)

    def test_hybrid_nvidia_asleep_is_reported_good(self):
        self.hybrid_laptop("auto", "suspended", d3="Enabled (fine-grained)")
        _, out = run(self.root)
        self.assertIn("card1 (graphics card) is asleep", out)
        self.assertNotIn("Runtime D3 status", out)
        self.assertNotIn("80-yutu-gongfu-nvidia-pm.rules", out)

    def test_hybrid_nvidia_awake_gets_hint(self):
        self.hybrid_laptop("auto", "active")
        _, out = run(self.root)
        self.assertIn("card1 (graphics card) is awake now", out)

    def test_hybrid_nvidia_never_sleeps_writes_rule_and_reverts(self):
        self.hybrid_laptop("on", "active")
        run(self.root, "--apply")
        rule = self.root + "/etc/udev/rules.d/80-yutu-gongfu-nvidia-pm.rules"
        self.assertIn('ATTR{power/control}="auto"', rd(rule))
        run(self.root, "--revert", "--apply")
        self.assertFalse(os.path.exists(rule))

    def test_hybrid_nvidia_rule_off_only_warns(self):
        self.hybrid_laptop("on", "active")
        w(self.root, "/etc/yutu/gongfu.conf", "nvidia_runtime_pm = off\n")
        _, out = run(self.root, "--apply")
        self.assertIn("not allowed to sleep", out)
        self.assertFalse(os.path.exists(self.root + "/etc/udev/rules.d/80-yutu-gongfu-nvidia-pm.rules"))

    def test_hybrid_d3_disabled_warns(self):
        self.hybrid_laptop("auto", "active", d3="Disabled by default")
        _, out = run(self.root)
        self.assertIn("Runtime D3 status: Disabled", out)

    def test_desktop_nvidia_no_sleep_check(self):
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/sys/class/drm/card0/device/power/control", "on")
        w(self.root, "/yutu-test/nvidia-installed", "")
        _, out = run(self.root, "--apply")
        self.assertNotIn("allowed to sleep", out)
        self.assertFalse(os.path.exists(self.root + "/etc/udev/rules.d/80-yutu-gongfu-nvidia-pm.rules"))

    def test_nvidia_no_driver_warns(self):
        fake_machine(self.root, gpu="0x10de")
        _, out = run(self.root)
        self.assertIn("pacman -S nvidia-open", out)

    def test_old_nvidia_card_is_not_sent_to_the_new_driver(self):
        # GTX 1080 (Pascal): the current driver packages cannot run it; suggest the free Vulkan driver.
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/sys/class/drm/card0/device/device", "0x1b80")
        _, out = run(self.root)
        self.assertNotIn("pacman -S nvidia-open", out)
        self.assertIn("vulkan-nouveau", out)
        w(self.root, "/sys/class/drm/card0/device/device", "0x2684")    # RTX 4090
        _, out = run(self.root)
        self.assertIn("pacman -S nvidia-open", out)

    def test_nvidia_all_old(self):
        self.assertFalse(GF.nvidia_all_old([]))
        self.assertTrue(GF.nvidia_all_old([{"vendor": "nvidia", "device_id": "0x1c82"}]))
        self.assertFalse(GF.nvidia_all_old([{"vendor": "nvidia", "device_id": "0x1e02"}]))
        self.assertFalse(GF.nvidia_all_old([{"vendor": "nvidia", "device_id": ""}]))
        self.assertFalse(GF.nvidia_all_old([{"vendor": "nvidia", "device_id": "0x1c82"},
                                            {"vendor": "nvidia", "device_id": "0x2204"}]))

    def test_nvidia_defaults_write_nothing_rebar_opt_in(self):
        fake_machine(self.root, gpu="0x10de")
        w(self.root, "/yutu-test/nvidia-installed", "")
        run(self.root, "--apply")
        nv = self.root + "/etc/modprobe.d/yutu-gongfu-nvidia.conf"
        self.assertFalse(os.path.exists(nv))
        self.conf("nvidia_rebar = on\n")
        run(self.root, "--apply")
        self.assertIn("NVreg_EnableResizableBar=1", rd(nv))

    # ---- AMD GTT and kernel parameters ----
    def test_gtt_math(self):
        fake_machine(self.root)
        _, out = run(self.root)
        # 65536000 kB RAM, keep max(8 GiB, 25%) = 15.625 GiB -> 46.875 GiB GTT
        self.assertIn("ttm.pages_limit=12288000", out)
        self.assertNotIn("page_pool_size", out)

    def test_gtt_recommend_never_touches_boot(self):
        fake_machine(self.root)
        run(self.root, "--apply")
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_edits_entry_and_reverts(self):
        fake_machine(self.root)
        self.conf("amd_gtt = apply\n")
        _, out = run(self.root)  # dry run first
        self.assertIn("edit    " + ENTRY, out)
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)
        run(self.root, "--apply")
        self.assertIn("options root=PARTUUID=abc rw quiet splash ttm.pages_limit=12288000\n",
                      rd(self.root + ENTRY))
        self.assertTrue(os.path.exists(self.root + "/var/lib/yutu/gongfu-backup" + ENTRY))
        # Running again does not stack a second value.
        run(self.root, "--apply")
        self.assertEqual(rd(self.root + ENTRY).count("ttm.pages_limit"), 1)
        # The EFI binary next to it is never touched.
        self.assertEqual(rd(self.root + "/boot/EFI/systemd/systemd-bootx64.efi"), "binary")
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_swaps_own_value_when_ram_changes(self):
        fake_machine(self.root)
        self.conf("amd_gtt = apply\n")
        run(self.root, "--apply")
        w(self.root, "/proc/meminfo", "MemTotal:       131072000 kB\n")
        run(self.root, "--apply")
        text = rd(self.root + ENTRY)
        self.assertEqual(text.count("ttm.pages_limit"), 1)
        self.assertIn("ttm.pages_limit=24576000", text)
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_skips_user_kargs(self):
        fake_machine(self.root)
        self.conf("amd_gtt = apply\n")
        w(self.root, "/proc/cmdline", "root=UUID=x ttm.pages_limit=999\n")
        _, out = run(self.root, "--apply")
        self.assertIn("set by someone else", out)
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_skips_user_value_in_entry(self):
        fake_machine(self.root)
        self.conf("amd_gtt = apply\n")
        user = ENTRY_TEXT.replace("splash", "splash ttm.pages_limit=5")
        w(self.root, ENTRY, user)
        _, out = run(self.root, "--apply")
        self.assertIn("set by someone else", out)
        self.assertEqual(rd(self.root + ENTRY), user)

    def test_gtt_apply_never_at_boot(self):
        fake_machine(self.root)
        self.conf("mode = apply\namd_gtt = apply\n")
        _, out = run(self.root, "--boot")
        self.assertIn("never at boot", out)
        self.assertEqual(rd(self.root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_refused_on_portable_and_live(self):
        for kw in ({"tb_root": True}, {"live": True}):
            with tempfile.TemporaryDirectory() as root:
                fake_machine(root, **kw)
                w(root, GF.CONFIG_FILE, "amd_gtt = apply\n")
                _, out = run(root, "--apply")
                self.assertIn("portable drive", out)
                self.assertEqual(rd(root + ENTRY), ENTRY_TEXT)

    def test_gtt_apply_kernel_cmdline_uki(self):
        fake_machine(self.root)
        os.remove(self.root + ENTRY)
        self.conf("amd_gtt = apply\n")
        w(self.root, "/etc/kernel/cmdline", "root=PARTUUID=abc rw quiet splash\n")
        _, out = run(self.root, "--apply")
        self.assertIn("mkinitcpio -P", out)
        self.assertEqual(rd(self.root + "/etc/kernel/cmdline"),
                         "root=PARTUUID=abc rw quiet splash ttm.pages_limit=12288000\n")
        run(self.root, "--revert", "--apply")
        self.assertEqual(rd(self.root + "/etc/kernel/cmdline"),
                         "root=PARTUUID=abc rw quiet splash\n")

    def test_gtt_apply_grub_only_is_manual(self):
        fake_machine(self.root)
        os.remove(self.root + ENTRY)
        self.conf("amd_gtt = apply\n")
        w(self.root, "/etc/default/grub", 'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\n')
        _, out = run(self.root, "--apply")
        self.assertIn("/etc/default/grub", out)
        self.assertIn("by hand", out)
        self.assertEqual(rd(self.root + "/etc/default/grub"),
                         'GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"\n')

    def test_edit_kernel_args_helper(self):
        text = "title x\noptions a=1 b\noptions c\n"
        self.assertEqual(GF.edit_kernel_args(text, ["d=2"], [], False),
                         "title x\noptions a=1 b\noptions c d=2\n")
        self.assertEqual(GF.edit_kernel_args(text, [], ["b", "c"], False),
                         "title x\noptions a=1\noptions\n")
        self.assertEqual(GF.edit_kernel_args("title only\n", ["d=2"], [], False),
                         "title only\n")

    def test_phase_names(self):
        self.assertEqual(GF.phase("performance"), "Gibbous (performance)")
        self.assertEqual(GF.phase("balanced"), "Half Moon (balanced)")
        self.assertEqual(GF.phase("power-saver"), "Crescent (power-saver)")


if __name__ == "__main__":
    unittest.main()
