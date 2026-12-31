#!/usr/bin/env python3
"""gongfu on fake copies of the two computers Yutu is made for (hw_layouts.py): a hybrid laptop (built-in GPU
plus an NVIDIA card, battery) and an AM5 desktop (Ryzen built-in GPU plus one or two cards, a game pad's
battery, Wi-Fi). Checks what gongfu decides from the hardware, on the real directory shapes (symlinks
included), not on hand-made flat trees."""
import os
import shutil
import tempfile
import unittest

import hw_layouts
from test_gongfu import GF, fake_machine, run, w


class GongfuOnRealLayouts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def machine(self, layout, nvidia_driver=True, cpu="AuthenticAMD"):
        fake_machine(self.root, vendor=cpu)
        for d in ("drm", "dmi", "power_supply", "net"):          # replaced by the layout's own
            shutil.rmtree(os.path.join(self.root, "sys", "class", d), True)
        hw_layouts.build(self.root, layout)
        w(self.root, "/usr/lib/systemd/system/NetworkManager.service", "[Unit]\n")
        if nvidia_driver:
            w(self.root, "/yutu-test/nvidia-installed", "")
        return GF.detect(GF.Tuner(self.root, False, False))

    def gpus(self, hw):
        return [(g["card"], g["vendor"], g["boot_vga"], bool(g.get("likely_apu"))) for g in hw["gpus"]]

    # ---- the hybrid laptop
    def test_laptop_intel(self):
        hw = self.machine("laptop-intel", cpu="GenuineIntel")
        self.assertEqual(self.gpus(hw), [("card0", "intel", True, False), ("card1", "nvidia", False, False)])
        self.assertEqual((hw["has_battery"], hw["on_ac_power"]), (True, False))
        _, out = run(self.root)
        self.assertIn("card1 (graphics card) is asleep", out)        # the card sleeps while idle
        self.assertNotIn(GF.WIFI_CONF, out)                           # battery: Wi-Fi naps stay on

    def test_laptop_card_that_never_sleeps_gets_the_rule(self):
        self.machine("laptop-intel", cpu="GenuineIntel")
        w(self.root, "/sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0/power/control", "on")
        _, out = run(self.root)
        self.assertIn("80-yutu-gongfu-nvidia-pm.rules", out)
        self.assertIn("not allowed to sleep", out)

    def test_laptop_amd_counts_the_ryzen_gpu_as_built_in(self):
        hw = self.machine("laptop-amd")
        self.assertEqual(self.gpus(hw), [("card0", "amd", True, True), ("card1", "nvidia", False, False)])
        _, out = run(self.root)
        self.assertIn("card1 (graphics card) is asleep", out)

    def test_laptop_graphics_card_only_has_no_sleep_check(self):
        hw = self.machine("laptop-dgpu-only", cpu="GenuineIntel")
        self.assertEqual(self.gpus(hw), [("card0", "nvidia", True, False)])
        _, out = run(self.root)
        self.assertNotIn("graphics card) is", out)
        self.assertNotIn("80-yutu-gongfu-nvidia-pm.rules", out)

    def test_laptop_before_the_driver(self):
        hw = self.machine("laptop-no-driver", nvidia_driver=False, cpu="GenuineIntel")
        # the firmware frame buffer is a card with no maker; the NVIDIA card has no drm entry yet
        self.assertEqual([g["vendor"] for g in hw["gpus"]], ["other", "intel"])
        _, out = run(self.root)
        self.assertNotIn("Traceback", out)

    # ---- the desktop
    def test_desktop_nvidia(self):
        hw = self.machine("desktop-nvidia")
        self.assertEqual(self.gpus(hw), [("card0", "nvidia", True, False), ("card1", "amd", False, True)])
        self.assertEqual((hw["has_battery"], hw["on_ac_power"]), (False, True),
                         "a game pad's battery must not make the desktop a laptop")
        self.assertEqual(hw["board_profile"], "proart-x870e-creator")
        _, out = run(self.root)
        self.assertNotIn("allowed to sleep", out)                     # desktops: the card may stay on
        self.assertNotIn("80-yutu-gongfu-nvidia-pm.rules", out)
        self.assertIn(GF.WIFI_CONF, out)                              # no battery: Wi-Fi naps off
        self.assertIn("2.5 GbE", out)                                 # the board's own note

    def test_desktop_radeon(self):
        hw = self.machine("desktop-radeon", nvidia_driver=False)
        self.assertEqual(self.gpus(hw), [("card0", "amd", True, False), ("card1", "amd", False, True)])
        _, out = run(self.root)
        self.assertNotIn("nvidia", out.lower().replace("nvidia_", ""))
        self.assertIn("shared GPU memory (GTT)", out)

    def test_desktop_two_cards(self):
        hw = self.machine("desktop-two-cards")
        self.assertEqual([g["vendor"] for g in hw["gpus"]], ["nvidia", "amd", "amd"])
        self.assertEqual([g["card"] for g in hw["gpus"] if g["boot_vga"]], ["card1"])
        _, out = run(self.root)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("80-yutu-gongfu-nvidia-pm.rules", out)


if __name__ == "__main__":
    unittest.main()
