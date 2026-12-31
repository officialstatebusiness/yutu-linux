#!/usr/bin/env python3
"""yutu-install: cards too old for the current maker's driver (before GTX 16xx / RTX 20xx) are told apart
from current ones, and the installer does not offer that driver as the default for them. has_nvidia is run
for real in bash over a fake PCI tree (YUTU_SYSFS)."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = os.path.join(HERE, "..", "airootfs", "usr", "local", "bin", "yutu-install")
PKGS = os.path.join(HERE, "..", "airootfs", "usr", "local", "share", "yutu", "packages-installed.txt")


def text():
    with open(INSTALL) as f:
        return f.read()


def function(name):
    t = text()
    start = t.index("\n%s() {\n" % name)
    return t[start + 1:t.index("\n}\n", start) + 3]


class OldNvidia(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def card(self, addr, vendor, device, cls="0x030000"):
        d = os.path.join(self.tmp.name, "bus", "pci", "devices", addr)
        os.makedirs(d)
        for k, v in (("vendor", vendor), ("device", device), ("class", cls)):
            with open(os.path.join(d, k), "w") as f:
                f.write(v + "\n")

    def detect(self):
        script = function("has_nvidia") + 'if has_nvidia; then echo "yes $NVIDIA_NEW $NVIDIA_OLD"; ' \
                                          'else echo "no $NVIDIA_NEW $NVIDIA_OLD"; fi\n'
        p = subprocess.run(["bash", "-c", script], env={"YUTU_SYSFS": self.tmp.name, "PATH": "/usr/bin:/bin"},
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def test_no_card(self):
        self.card("0000:00:02.0", "0x8086", "0x9a49")
        self.assertEqual(self.detect(), "no 0 0")

    def test_laptop_rtx(self):
        self.card("0000:00:02.0", "0x8086", "0xa7a0")
        self.card("0000:01:00.0", "0x10de", "0x2860", "0x030200")   # 3D controller function, RTX 40 laptop
        self.assertEqual(self.detect(), "yes 1 0")

    def test_turing_is_the_first_current_card(self):
        self.card("0000:01:00.0", "0x10de", "0x1e04")   # RTX 2080 Ti
        self.assertEqual(self.detect(), "yes 1 0")

    def test_gtx_10_is_too_old(self):
        self.card("0000:01:00.0", "0x10de", "0x1b80")   # GTX 1080
        self.card("0000:01:00.1", "0x10de", "0x10f0", "0x040300")   # its sound function is not a card
        self.assertEqual(self.detect(), "yes 0 1")

    def test_unknown_number_counts_as_current(self):
        self.card("0000:01:00.0", "0x10de", "garbage")
        self.assertEqual(self.detect(), "yes 1 0")

    def test_old_cards_default_to_skip_and_get_free_vulkan(self):
        t = text()
        block = t[t.index("NVIDIA_CHOSEN=0\nif has_nvidia; then"):t.index("# ---------------------------------"
                                                                         "--------------------------- graphics cards")]
        old = block[block.index("if (( NVIDIA_NEW == 0 )); then"):]
        self.assertIn("default_choice=3", old[:old.index("fi\n")])
        self.assertIn("PKGS+=(vulkan-nouveau lib32-vulkan-nouveau)", old)
        self.assertLess(block.index("default_choice=3"), block.index('read -r -p "Choose 1, 2 or 3'))

    def test_laptop_sound_firmware_is_installed(self):
        with open(PKGS) as f:
            pkgs = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        self.assertIn("sof-firmware", pkgs)


if __name__ == "__main__":
    unittest.main()
