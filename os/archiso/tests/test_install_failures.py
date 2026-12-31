#!/usr/bin/env python3
"""yutu-install when things go wrong: the wrong system picked, a disk too full, no network, pacman stopping.
Each check is cut out of yutu-install and run in bash with fake findmnt, df and curl on a fake new system."""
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
    """The function's source, from 'name() {' to its closing '}' at the start of a line."""
    m = re.search(r"^%s\(\) \{[^\n]*\n.*?^\}\n" % re.escape(name), text(), re.M | re.S)
    assert m, name
    return m.group(0)


def line(prefix):
    m = re.search(r"^%s.*$" % re.escape(prefix), text(), re.M)
    assert m, prefix
    return m.group(0)


FAKES = {
    # findmnt -no SOURCE|OPTIONS (-M DIR | DIR): answers from $FAKE_SRC, $FAKE_LIVE and $FAKE_OPTS
    "findmnt": r'''#!/bin/sh
what=$2; for a; do last=$a; done
case "$what" in
  SOURCE) if [ "$last" = /run/archiso/bootmnt ]; then echo "$FAKE_LIVE"; else echo "$FAKE_SRC"; fi ;;
  OPTIONS) echo "$FAKE_OPTS" ;;
esac
''',
    # df -Pk DIR: $FAKE_AVAIL_KB free, or fails when it is empty
    "df": r'''#!/bin/sh
[ -n "$FAKE_AVAIL_KB" ] || exit 1
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/vda2 100000000 1 $FAKE_AVAIL_KB 1% /mnt"
''',
    # curl -fsI ... URL: logs the URL; answers only for URLs that contain $FAKE_UP
    "curl": r'''#!/bin/sh
for a; do last=$a; done
echo "$last" >> "$CURL_LOG"
[ -n "$FAKE_UP" ] && case "$last" in *"$FAKE_UP"*) exit 0 ;; esac
exit 7
''',
}


class InstallFailures(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = os.path.join(self.tmp.name, "mnt")
        os.makedirs(os.path.join(self.target, "etc", "pacman.d"))
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        for name, body in FAKES.items():
            p = os.path.join(self.bin, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.curl_log = os.path.join(self.tmp.name, "curl.log")
        self.mirrors(["https://m1.example/$repo/os/$arch", "https://m2.example/$repo/os/$arch/",
                      "https://m3.example/$repo/os/$arch", "https://m4.example/$repo/os/$arch"])

    def mirrors(self, servers):
        with open(os.path.join(self.target, "etc", "pacman.d", "mirrorlist"), "w") as f:
            f.write("## a comment\n#Server = https://off.example/$repo/os/$arch\n")
            f.writelines("Server = %s\n" % s for s in servers)

    def run_bash(self, body, apply_only=0, stdin="", path=None, **env):
        script = "\n".join([
            "set -euo pipefail",   # as yutu-install runs
            'TARGET="$1" APPLY_ONLY=%d' % apply_only,
            'log() { echo "log: $*"; }', 'warn() { echo "warn: $*"; }', 'die() { echo "die: $*"; exit 1; }',
            # the answers here are lower case already; bash 3.2 (a Mac's /bin/bash) has no ${x,,}
            function("ask_yes_no").replace("${ans,,}", "$ans"), body])
        e = dict(os.environ, PATH=path or (self.bin + os.pathsep + os.environ["PATH"]), CURL_LOG=self.curl_log,
                 FAKE_SRC="/dev/vda2", FAKE_LIVE="/dev/sdb1", FAKE_OPTS="rw,relatime", FAKE_AVAIL_KB=str(40 << 20),
                 FAKE_UP="m1.example")
        e.update(env)
        r = subprocess.run(["/bin/bash", "-c", script, "test", self.target], input=stdin, env=e, capture_output=True,
                           text=True, timeout=30)
        return r.returncode, r.stdout + r.stderr

    def curls(self):
        try:
            with open(self.curl_log) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    # ------------------------------------------------------------ the wrong system
    def check_target(self, **kw):
        return self.run_bash(function("check_target_system") + "check_target_system\necho passed\n", **kw)

    def test_a_normal_new_system_passes(self):
        rc, out = self.check_target()
        self.assertEqual((rc, out.strip()), (0, "passed"))

    def test_the_live_usb_is_refused_by_path_and_by_device(self):
        os.makedirs(os.path.join(self.tmp.name, "run", "archiso"))
        rc, out = self.check_target(FAKE_SRC="/dev/sdb1")          # the stick's own partition, mounted again
        self.assertEqual(rc, 1)
        self.assertIn("is the live USB, not the new system", out)
        self.assertIn("yutu-install --apply-only /mnt", out)
        rc, out = self.run_bash('TARGET=/run/archiso/airootfs\n' + function("check_target_system")
                                + "check_target_system\necho passed\n")
        self.assertEqual(rc, 1)
        self.assertIn("/run/archiso/airootfs is the live USB", out)

    def test_a_btrfs_subvolume_source_still_matches_by_device(self):
        rc, out = self.check_target(FAKE_SRC="/dev/sdb1[/@]")
        self.assertEqual(rc, 1)
        self.assertIn("is the live USB", out)

    def test_read_only_is_refused_with_the_fix(self):
        rc, out = self.check_target(FAKE_OPTS="ro,relatime")
        self.assertEqual(rc, 1)
        self.assertIn("is mounted read-only", out)
        self.assertIn("mount -o remount,rw", out)
        rc, _ = self.check_target(FAKE_OPTS="rw,errors=remount-ro")     # "ro" inside another option is not read-only
        self.assertEqual(rc, 0)

    def test_apply_only_on_an_unknown_system_asks_and_no_stops(self):
        for answer in ("", "n\n"):
            rc, out = self.check_target(apply_only=1, stdin=answer)
            self.assertEqual(rc, 1, answer)
            self.assertIn("was not set up by archinstall, and it is not Yutu yet", out)
            self.assertIn("stopped; nothing was changed", out)
        rc, out = self.check_target(apply_only=1, stdin="y\n")
        self.assertEqual(rc, 0)
        self.assertIn("passed", out)

    def test_apply_only_on_a_fresh_or_yutu_system_asks_nothing(self):
        os.makedirs(os.path.join(self.target, "var", "log", "archinstall"))
        rc, out = self.check_target(apply_only=1)
        self.assertEqual((rc, "warn:" in out), (0, False))
        os.rmdir(os.path.join(self.target, "var", "log", "archinstall"))
        with open(os.path.join(self.target, "etc", "os-release"), "w") as f:
            f.write('NAME="Yutu"\nID=yutu\n')
        rc, out = self.check_target(apply_only=1)
        self.assertEqual((rc, "warn:" in out), (0, False))

    # ------------------------------------------------------------ room
    def check_room(self, **kw):
        return self.run_bash(line("MIN_FREE_GB=") + "\n" + function("free_gb") + function("check_room")
                             + "check_room\necho passed\n", **kw)

    def test_a_full_disk_stops_before_the_downloads(self):
        rc, out = self.check_room(FAKE_AVAIL_KB=str(2 << 20))
        self.assertEqual(rc, 1)
        self.assertIn("only 2 GB is free on the new system; Yutu's programs need about 5 GB", out)
        self.assertIn("yutu-install --apply-only " + self.target, out)

    def test_enough_room_or_unreadable_room_goes_on(self):
        self.assertEqual(self.check_room(FAKE_AVAIL_KB=str(5 << 20))[0], 0)
        self.assertEqual(self.check_room(FAKE_AVAIL_KB="")[0], 0)        # df failed: pacman checks space itself

    def test_the_floor_can_be_changed(self):
        self.assertEqual(self.check_room(FAKE_AVAIL_KB=str(5 << 20), YUTU_MIN_FREE_GB="8")[0], 1)

    # ------------------------------------------------------------ network
    def check_net(self, **kw):
        return self.run_bash(function("servers_answer") + function("check_network")
                             + "check_network\necho passed\n", **kw)

    def test_one_answering_server_is_enough(self):
        rc, _ = self.check_net(FAKE_UP="m2.example")
        self.assertEqual(rc, 0)
        self.assertEqual(self.curls(), ["https://m1.example/core/os/x86_64/core.db",
                                        "https://m2.example/core/os/x86_64/core.db"])

    def test_no_network_stops_with_what_to_do_after_three_servers(self):
        rc, out = self.check_net(FAKE_UP="")
        self.assertEqual(rc, 1)
        self.assertIn("the package servers cannot be reached", out)
        self.assertIn("Wi-Fi: nmtui", out)
        self.assertIn("yutu-install --apply-only " + self.target, out)
        self.assertEqual(len(self.curls()), 3)                            # no long wait through the whole list

    def test_no_server_list_or_no_curl_leaves_it_to_pacman(self):
        os.remove(os.path.join(self.target, "etc", "pacman.d", "mirrorlist"))
        self.assertEqual(self.check_net(FAKE_UP="")[0], 0)
        bare = os.path.join(self.tmp.name, "bare")
        os.makedirs(bare)
        for tool in ("sed",):
            os.symlink("/usr/bin/" + tool if os.path.exists("/usr/bin/" + tool) else "/bin/" + tool,
                       os.path.join(bare, tool))
        self.mirrors(["https://m1.example/$repo/os/$arch"])
        self.assertEqual(self.check_net(FAKE_UP="", path=bare)[0], 0)

    # ------------------------------------------------------------ pacman stops anyway
    def test_a_failed_package_step_says_why_and_how_to_go_on(self):
        rc, out = self.run_bash(line("MIN_FREE_GB=") + "\n" + function("free_gb") + function("servers_answer")
                                + function("explain_package_failure") + "false || explain_package_failure\n",
                                FAKE_AVAIL_KB=str(3 << 20), FAKE_UP="")
        self.assertEqual(rc, 1)
        self.assertIn("the programs could not be installed (pacman said why above)", out)
        self.assertIn("free space on the new system: 3 GB", out)
        self.assertIn("the package servers do not answer", out)
        self.assertIn("run again: yutu-install --apply-only " + self.target, out)

    # ------------------------------------------------------------ wiring
    def test_the_checks_run_before_the_package_step_and_guard_it(self):
        t = text()
        pkg = t.index('in_target pacman -Syu --needed --noconfirm "${PKGS[@]}" || explain_package_failure')
        self.assertLess(t.index("\n    check_room\n    check_network\n"), pkg)
        self.assertLess(t.index("\n(( DRY_RUN )) || check_target_system\n"), t.index("\nenable_multilib\n"))
        # nothing else installs packages into the new system before that line
        self.assertEqual(t[:pkg].count("in_target pacman"), 0)


if __name__ == "__main__":
    unittest.main()
