#!/usr/bin/env python3
"""tieguanyin: after an update, every driver built on this computer (DKMS, e.g. the graphics card's
nvidia-open-dkms) must be built for every installed kernel, or that kernel starts without it. Fake dkms and
module folders; nothing real is touched."""
import os
import unittest

from test_tieguanyin_undo import Undo


class Dkms(Undo):
    def kernel(self, ver, pkgbase="linux"):
        d = os.path.join(self.tmp, "modules", ver)
        os.makedirs(d, exist_ok=True)
        for name, text in (("pkgbase", pkgbase), ("vmlinuz", "k")):
            with open(os.path.join(d, name), "w") as f:
                f.write(text + "\n")

    def dkms(self, status):
        self.fake("dkms", "cat <<'EOS'\n%sEOS" % status)

    def check(self):
        return self.call("dkms_ok && echo GOOD || echo BAD")

    def test_no_dkms_nothing_to_check(self):
        self.kernel("6.18.2-arch1-1")
        self.assertIn("GOOD", self.check().stdout)

    def test_built_for_every_kernel(self):
        self.kernel("6.18.2-arch1-1")
        self.kernel("6.12.60-1-lts", "linux-lts")
        self.dkms("nvidia/580.105.08, 6.12.60-1-lts, x86_64: installed\n"
                  "nvidia/580.105.08, 6.18.2-arch1-1, x86_64: installed\n")
        p = self.check()
        self.assertIn("GOOD", p.stdout, p.stderr)
        self.assertEqual(p.stderr, "")

    def test_new_kernel_without_the_driver_stops_the_restart(self):
        self.kernel("6.18.2-arch1-1")
        self.kernel("6.12.60-1-lts", "linux-lts")
        self.dkms("nvidia/580.105.08, 6.12.60-1-lts, x86_64: installed\n")   # no headers for the new linux
        p = self.check()
        self.assertIn("BAD", p.stdout)
        self.assertIn("nvidia driver was not built for the kernel 6.18.2-arch1-1 (linux)", p.stderr)
        self.assertNotIn("6.12.60-1-lts (linux-lts)", p.stderr)
        self.assertIn("Do NOT restart yet", p.stderr)
        self.assertIn("dkms autoinstall", p.stderr)

    def test_added_or_built_but_not_installed_counts_as_missing(self):
        self.kernel("6.18.2-arch1-1")
        self.dkms("nvidia/580.105.08: added\n")
        self.assertIn("BAD", self.check().stdout)
        self.dkms("nvidia/580.105.08, 6.18.2-arch1-1, x86_64: built\n")
        self.assertIn("BAD", self.check().stdout)

    def test_warning_text_after_installed_is_fine(self):
        self.kernel("6.18.2-arch1-1")
        self.dkms("nvidia/580.105.08, 6.18.2-arch1-1, x86_64: installed (WARNING! Diff between built and installed module!)\n")
        self.assertIn("GOOD", self.check().stdout)

    def test_two_drivers_each_checked(self):
        self.kernel("6.18.2-arch1-1")
        self.dkms("nvidia/580.105.08, 6.18.2-arch1-1, x86_64: installed\n"
                  "padwifi/1.2, 6.17.9-arch1-1, x86_64: installed\n")
        p = self.check()
        self.assertIn("BAD", p.stdout)
        self.assertIn("padwifi driver was not built for the kernel 6.18.2-arch1-1", p.stderr)
        self.assertNotIn("nvidia driver", p.stderr)

    def test_folders_of_removed_kernels_are_not_kernels(self):
        self.kernel("6.18.2-arch1-1")
        os.makedirs(os.path.join(self.tmp, "modules", "6.17.9-arch1-1", "extramodules"))  # kept old modules
        self.dkms("nvidia/580.105.08, 6.18.2-arch1-1, x86_64: installed\n")
        self.assertIn("GOOD", self.check().stdout)

    def test_kept_copy_of_the_running_kernel_is_not_a_kernel(self):
        # kernel-modules-hook puts the old kernel's folder back after an update: no package owns it
        self.kernel("6.18.2-arch1-1")
        self.kernel("6.17.9-arch1-1")
        self.fake("pacman", 'case "$*" in *6.17.9*) exit 1 ;; *) echo linux; exit 0 ;; esac')
        self.dkms("nvidia/580.105.08, 6.18.2-arch1-1, x86_64: installed\n")
        p = self.check()
        self.assertIn("GOOD", p.stdout, p.stderr)
        self.assertIn("pacman -Qqo -- %s" % os.path.join(self.tmp, "modules", "6.17.9-arch1-1", "vmlinuz"),
                      open(self.calls).read())

    def test_check_boot_includes_it(self):
        self.kernel("6.18.2-arch1-1")
        self.dkms("nvidia/580.105.08: added\n")
        p = self.call("main --check-boot || echo RC=$?")
        self.assertIn("RC=1", p.stdout)
        self.assertIn("nvidia driver was not built", p.stderr)


for _name in [n for n in vars(Undo) if n.startswith("test_")]:
    setattr(Dkms, _name, None)

if __name__ == "__main__":
    unittest.main()
