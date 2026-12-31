"""The box for apps from other systems (tea/bin/yutu-box): what it can reach, the switches, removal."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "bin", "yutu-box")
loader = importlib.machinery.SourceFileLoader("yutu_box", TOOL)
spec = importlib.util.spec_from_loader("yutu_box", loader)
B = importlib.util.module_from_spec(spec)
loader.exec_module(B)

DEVS = ["/dev/dri", "/dev/video0"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.env = {"HOME": os.path.join(t, "home", "yutu"), "XDG_DATA_HOME": os.path.join(t, "home", "yutu", ".local", "share"),
                    "XDG_RUNTIME_DIR": "/run/user/1000", "WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0",
                    "SSH_AUTH_SOCK": "/run/user/1000/ssh", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
                    "GNOME_KEYRING_CONTROL": "/run/user/1000/keyring"}

    def tearDown(self):
        self.tmp.cleanup()

    def argv(self, nested=True, **kw):
        env = dict(self.env, **({B.NESTED: "1", "WAYLAND_DISPLAY": "wayland-2", "DISPLAY": ":3"} if nested else {}))
        return B.run_argv(env, ["app"], devices=DEVS, **kw)

    def mounts(self, argv):
        return [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]


class Reach(Base):
    def test_only_the_shared_folder_of_the_persons_files(self):
        home = self.env["HOME"]
        for m in self.mounts(self.argv()):
            src = m.split(":")[0]
            if src.startswith(home):
                self.assertTrue(src == B.shared_dir(self.env) or src.startswith(B.box_dir(self.env)), m)
        self.assertNotIn("%s:%s" % (home, home), " ".join(self.argv()))
        self.assertTrue(any(m.startswith(B.shared_dir(self.env) + ":") for m in self.mounts(self.argv())))

    def test_no_admin_rights(self):
        a = self.argv()
        self.assertEqual(a[a.index("--cap-drop") + 1], "ALL")
        self.assertIn("no-new-privileges", a)
        self.assertNotIn("--privileged", a)
        guard = a[a.index("-c") + 1]
        self.assertIn("setpriv --reuid=1000", guard)
        self.assertIn("--bounding-set=-all", guard, "the program itself keeps no rights at all")
        self.assertTrue(guard.rstrip().endswith('-- "$@"'))

    def test_no_passwords_keys_or_session_bus(self):
        text = " ".join(self.argv(windows=True))
        for secret in ("ssh", "bus", "keyring", "gnupg", ".config", "SSH_AUTH_SOCK", "DBUS"):
            self.assertNotIn(secret, text, secret)
        self.assertIn("--env-host=false", text)

    def test_screen_only_through_the_nested_display(self):
        mounts = self.mounts(self.argv())
        self.assertIn("/run/user/1000/wayland-2:/run/box/wayland-2", mounts)
        self.assertIn("/tmp/.X11-unix/X3:/tmp/.X11-unix/X3:ro", mounts)
        joined = " ".join(mounts)
        self.assertNotIn("wayland-1", joined, "never the desktop's own connection")
        self.assertNotIn("/tmp/.X11-unix:/", joined, "never the whole X11 folder")
        self.assertNotIn("/run/user/1000:/run/user/1000", mounts)

    def test_no_display_at_all_outside_the_nested_window(self):
        a = self.argv(nested=False)
        self.assertFalse(any("wayland" in m or "X11" in m for m in self.mounts(a)))
        self.assertNotIn("DISPLAY=:0", a)

    def test_programs_open_in_the_nested_window(self):
        argv = B.nested_argv("/usr/local/bin/yutu-box", "/usr/bin/python3", True, ["setup.exe"])
        self.assertEqual(argv[:2], ["cage", "--"])
        self.assertEqual(argv[-3:], ["_inner", "windows", "setup.exe"])

    def test_switches_start_asking_and_off(self):
        self.assertEqual(B.switches(self.env),
                         {"internet": None, "home-network": False, "microphone": False, "camera": False})
        a = self.argv()
        self.assertEqual(a[a.index("--network") + 1], "none", "not asked yet: no internet")
        self.assertNotIn("/dev/video0", a)
        self.assertFalse(any("pulse" in m for m in self.mounts(a)))
        self.assertIn("/dev/dri", a)

    def test_internet_asked_once_in_plain_words(self):
        asked = []
        sw = B.settle_internet(self.env, ask=lambda text: asked.append(text) or True)
        self.assertTrue(sw["internet"])
        self.assertIn("home network", asked[0])
        B.settle_internet(self.env, ask=lambda text: self.fail("asked twice"))
        a = self.argv()
        self.assertEqual(a[a.index("--network") + 1], "pasta:--no-map-gw", "not this computer's own services")
        guard = a[a.index("-c") + 1]
        for net in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12", "169.254.0.0/16", "fc00::/7"):
            self.assertIn("prohibit " + net, guard)
        self.assertIn("169.254.1.1/32", guard, "name lookups still work")

    def test_no_answer_means_no_internet_and_asks_again(self):
        sw = B.settle_internet(self.env, ask=lambda text: None)
        self.assertFalse(sw["internet"])
        self.assertIsNone(B.switches(self.env)["internet"])

    def test_home_network_switch(self):
        B.set_switch(self.env, "internet", True)
        B.set_switch(self.env, "home-network", True)
        a = self.argv()
        self.assertEqual(a[a.index("--network") + 1], "pasta")
        self.assertNotIn("prohibit", a[a.index("-c") + 1])

    def test_each_switch(self):
        B.set_switch(self.env, "internet", False)
        B.set_switch(self.env, "microphone", True)
        B.set_switch(self.env, "camera", True)
        a = self.argv()
        self.assertEqual(a[a.index("--network") + 1], "none")
        self.assertIn("/dev/video0", a)
        self.assertTrue(any("pulse" in m for m in self.mounts(a)))
        with self.assertRaises(KeyError):
            B.set_switch(self.env, "home", True)

    def test_windows_programs_run_inside_the_box(self):
        a = self.argv(windows=True)
        self.assertEqual(a[0:2], ["podman", "run"])
        self.assertEqual(a[a.index(B.IMAGE) + 5], "wine")
        steps = " ".join(B.windows_prefix_steps())
        self.assertIn("dosdevices/z:", steps, "drive Z: (the whole disk of the box) is taken away")

    def test_a_wayland_name_with_a_path_is_not_trusted(self):
        self.env["WAYLAND_DISPLAY"] = "../../etc/wayland"
        self.assertFalse(any("etc" in m for m in self.mounts(self.argv())))


class WriteAndMicrophone(Base):
    def test_nothing_writable_but_the_shared_folder_its_own_home_and_scratch(self):
        a = self.argv()
        self.assertIn("--read-only", a)
        for m in self.mounts(a):
            if m.endswith(":rw"):
                self.assertIn(m.split(":")[1], (B.INSIDE_HOME, B.INSIDE_HOME + "/Shared"), m)

    def test_microphone_off_means_no_sound_at_all(self):
        a = self.argv()
        text = " ".join(a)
        self.assertNotIn("pulse", text)
        self.assertNotIn("/dev/snd", text)
        self.assertNotIn("pipewire", text)


class PinnedSystem(unittest.TestCase):
    def test_pinned_by_digest_not_a_moving_tag(self):
        self.assertTrue(B.BASE_IMAGE.endswith("@" + B.BASE_DIGEST))
        self.assertRegex(B.BASE_DIGEST, r"^sha256:[0-9a-f]{64}$")
        self.assertNotIn(":base", B.BASE_IMAGE)

    def test_checked_after_the_pull(self):
        class R:
            def __init__(self, out):
                self.returncode, self.stdout = 0, out
        self.assertTrue(B.base_matches(lambda *a, **k: R(B.BASE_DIGEST + "\n")))
        self.assertFalse(B.base_matches(lambda *a, **k: R("sha256:" + "0" * 64)))


class SpaceAndRemoval(Base):
    def test_space_says_before_downloading(self):
        St = namedtuple("St", "f_bavail f_frsize")
        self.assertFalse(B.space(self.env, lambda p: St(1000, 4096))["enough"])
        self.assertTrue(B.space(self.env, lambda p: St(10 ** 7, 4096))["enough"])

    def test_remove_keeps_the_shared_folder_unless_asked(self):
        _steps, folders = B.remove_plan(self.env)
        self.assertEqual(folders, [B.box_dir(self.env)])
        _steps, folders = B.remove_plan(self.env, shared_too=True)
        self.assertIn(B.shared_dir(self.env), folders)
        steps, _f = B.remove_plan(self.env)
        self.assertTrue(all(s[:2] == ["podman", "rmi"] for s in steps), "only the box's own images")

    def test_nothing_runs_before_it_is_set_up(self):
        self.assertEqual(B.main(["run", "ls"], self.env), 1)
        self.assertEqual(B.main(["windows", "x.exe"], self.env), 1)

    def test_the_build_sees_nothing_of_the_person(self):
        text = open(TOOL, encoding="utf-8").read()
        self.assertIn('empty = os.path.join(box_dir(env), "build")', text)


if __name__ == "__main__":
    unittest.main()
