#!/usr/bin/env python3
"""yutu-install's graphics decisions on fake copies of the two computers Yutu is made for (a hybrid laptop
and an AM5 desktop; see tea/tests/hw_layouts.py). The installer's own code is run in bash over each tree
(YUTU_SYSFS): which GPUs it finds, whether it calls the machine a hybrid laptop, the packages it adds, the
NVIDIA driver question, and the card-order files it writes."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tea", "tests"))
import hw_layouts  # noqa: E402

INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
BASH = shutil.which("bash") or "/bin/bash"


def bash_major():
    p = subprocess.run([BASH, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True)
    return int(p.stdout.strip() or 0)


def text():
    with open(INSTALL) as f:
        return f.read()


def function(name):
    t = text()
    start = t.index("\n%s() {\n" % name)
    return t[start + 1:t.index("\n}\n", start) + 3]


def gpu_block():
    """From the graphics-card scan to the end of its decisions (the snapshot part starts after)."""
    t = text()
    start = t.index('SYSFS="${YUTU_SYSFS:-/sys}"')
    end = t.index("# Snapshot safety net")
    return t[start:end]


PRELUDE = """
set -euo pipefail
log()  { printf 'LOG %s\\n' "$*"; }
warn() { printf 'WARN %s\\n' "$*"; }
SHARE=/usr/local/share/yutu
PKGS=()
"""
REPORT = """
printf 'DGPUS=%s\\n' "${DGPUS[*]:-}"
printf 'IGPUS=%s\\n' "${IGPUS[*]:-}"
printf 'IGPU_KIND=%s\\n' "$IGPU_KIND"
printf 'HYBRID=%s\\n' "$HYBRID"
printf 'PKGS=%s\\n' "${PKGS[*]:-}"
"""


@unittest.skipIf(bash_major() < 4, "yutu-install runs on the live USB's bash 5 (mapfile); this bash is older")
class InstallOnRealLayouts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="yutu-hw-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "target")
        os.makedirs(os.path.join(self.target, "etc"))
        os.makedirs(os.path.join(self.target, "home", "moon"))
        with open(os.path.join(self.target, "etc", "passwd"), "w") as f:
            f.write("root:x:0:0::/root:/bin/bash\nmoon:x:1000:1000::/home/moon:/bin/bash\n")
        # chown to the new user needs root: a stand-in that only records the call
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "chown"), "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(os.path.join(self.bin, "chown"), 0o755)

    def scan(self, layout, extra=""):
        sysfs = os.path.join(self.tmp, "fs")
        hw_layouts.build(sysfs, layout)
        script = PRELUDE + function("has_nvidia") + gpu_block() + REPORT + extra
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30,
                           env={"PATH": self.bin + ":/usr/bin:/bin", "LC_ALL": "C", "YUTU_SYSFS": sysfs + "/sys",
                                "TARGET": self.target, "DRY_RUN": "0"})
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        out = dict(re.findall(r"^([A-Z_]+)=(.*)$", p.stdout, re.M))
        out["log"] = p.stdout
        return out

    def multi_gpu(self, layout):
        return self.scan(layout, function("setup_multi_gpu") + "setup_multi_gpu\n")

    def rules(self):
        with open(os.path.join(self.target, "etc", "udev", "rules.d", "61-yutu-gpus.rules")) as f:
            return f.read()

    def lua(self):
        with open(os.path.join(self.target, "home", "moon", ".config", "hypr", "yutu-gpus.lua")) as f:
            return f.read()

    def no_card_order(self):
        self.assertFalse(os.path.exists(os.path.join(self.target, "etc", "udev", "rules.d", "61-yutu-gpus.rules")))

    def nvidia(self, layout):
        sysfs = os.path.join(self.tmp, "nv")
        hw_layouts.build(sysfs, layout)
        script = function("has_nvidia") + 'has_nvidia && echo "yes $NVIDIA_NEW $NVIDIA_OLD" || echo no\n'
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "YUTU_SYSFS": sysfs + "/sys"})
        return p.stdout.strip()

    # ---- the hybrid laptop
    def test_laptop_intel_is_hybrid_and_desktop_runs_on_the_built_in_gpu(self):
        r = self.multi_gpu("laptop-intel")
        self.assertEqual(r["DGPUS"], "0000:01:00.0 nvidia")
        self.assertEqual(r["IGPUS"], "0000:00:02.0")
        self.assertEqual(r["IGPU_KIND"], "intel")
        self.assertEqual(r["HYBRID"], "1")
        for pkg in ("nvidia-prime", "vulkan-intel", "lib32-vulkan-intel", "intel-media-driver", "vulkan-mesa-layers"):
            self.assertIn(pkg, r["PKGS"].split())
        rules = self.rules()
        self.assertIn('KERNELS=="0000:00:02.0", SUBSYSTEMS=="pci", SYMLINK+="dri/yutu-igpu"', rules)
        self.assertIn('KERNELS=="0000:01:00.0", SUBSYSTEMS=="pci", SYMLINK+="dri/yutu-gpu0"', rules)
        self.assertIn('local wanted = "/dev/dri/yutu-igpu:/dev/dri/yutu-gpu0"', self.lua())
        self.assertEqual(self.nvidia("laptop-intel"), "yes 1 0")

    def test_laptop_amd_is_hybrid_with_the_ryzen_gpu_as_built_in(self):
        r = self.multi_gpu("laptop-amd")
        self.assertEqual(r["DGPUS"], "0000:01:00.0 nvidia")
        self.assertEqual(r["IGPUS"], "0000:c4:00.0")
        self.assertEqual(r["IGPU_KIND"], "amd")
        self.assertEqual(r["HYBRID"], "1")
        self.assertIn("nvidia-prime", r["PKGS"].split())
        self.assertNotIn("vulkan-intel", r["PKGS"].split())
        self.assertIn('local wanted = "/dev/dri/yutu-igpu:/dev/dri/yutu-gpu0"', self.lua())

    def test_laptop_set_to_graphics_card_only_is_a_plain_one_card_machine(self):
        r = self.multi_gpu("laptop-dgpu-only")
        self.assertEqual(r["DGPUS"], "0000:01:00.0 nvidia")
        self.assertEqual(r["IGPUS"], "")
        self.assertEqual(r["HYBRID"], "0")
        self.assertNotIn("nvidia-prime", r["PKGS"].split())
        self.no_card_order()
        self.assertEqual(self.nvidia("laptop-dgpu-only"), "yes 1 0")

    def test_laptop_on_the_live_usb_before_any_driver(self):
        # The card has no drm entry yet and card0 is the firmware frame buffer: found by the PCI scan.
        r = self.multi_gpu("laptop-no-driver")
        self.assertEqual(r["DGPUS"], "0000:01:00.0 nvidia")
        self.assertEqual(r["IGPUS"], "0000:00:02.0")
        self.assertEqual(r["HYBRID"], "1")
        self.assertIn('SYMLINK+="dri/yutu-gpu0"', self.rules())

    # ---- the desktop
    def test_desktop_nvidia_one_card_with_the_ryzen_gpu_on(self):
        r = self.multi_gpu("desktop-nvidia")
        self.assertEqual(r["DGPUS"], "0000:01:00.0 nvidia")
        self.assertEqual(r["IGPUS"], "0000:7c:00.0")
        self.assertEqual(r["IGPU_KIND"], "amd")
        self.assertEqual(r["HYBRID"], "0", "a game pad's battery must not make the desktop a laptop")
        self.assertIn("Integrated Graphics = Disabled", r["log"])     # the BIOS tip
        self.assertNotIn("nvidia-prime", r["PKGS"].split())
        self.no_card_order()
        self.assertEqual(self.nvidia("desktop-nvidia"), "yes 1 0")

    def test_desktop_radeon_behind_its_switch_is_a_card_not_built_in(self):
        r = self.multi_gpu("desktop-radeon")
        self.assertEqual(r["DGPUS"], "0000:03:00.0 amd")
        self.assertEqual(r["IGPUS"], "0000:7c:00.0")
        self.assertEqual(r["HYBRID"], "0")
        self.no_card_order()
        self.assertEqual(self.nvidia("desktop-radeon"), "no")

    def test_desktop_two_cards_renders_on_the_one_with_the_monitor(self):
        r = self.multi_gpu("desktop-two-cards")
        self.assertEqual(r["DGPUS"], "0000:07:00.0 amd 0000:01:00.0 nvidia")
        self.assertEqual(r["HYBRID"], "0")
        self.assertIn("nvidia-prime", r["PKGS"].split())
        self.assertIn("vulkan-mesa-layers", r["PKGS"].split())
        rules = self.rules()
        self.assertIn('KERNELS=="0000:07:00.0", SUBSYSTEMS=="pci", SYMLINK+="dri/yutu-gpu0"', rules)
        self.assertIn('KERNELS=="0000:01:00.0", SUBSYSTEMS=="pci", SYMLINK+="dri/yutu-gpu1"', rules)
        self.assertIn('KERNELS=="0000:7c:00.0", SUBSYSTEMS=="pci", SYMLINK+="dri/yutu-igpu"', rules)
        self.assertIn('local wanted = "/dev/dri/yutu-gpu0:/dev/dri/yutu-gpu1:/dev/dri/yutu-igpu"', self.lua())


if __name__ == "__main__":
    unittest.main()
