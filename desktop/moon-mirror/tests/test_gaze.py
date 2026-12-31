"""Gaze tracker tests: synthetic data only (generated face boxes, fake captures, fake clocks). No camera,
no GStreamer, no Hyprland. Run: python3 -m unittest discover -s desktop/moon-mirror/tests"""

import json
import math
import os
import random
import re
import shutil
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from moonmirror import gaze as Z  # noqa: E402

W, H = 320, 240
SCREEN_MM = 215.4


def box_for(x_cm, y_cm, z_cm, fov=70, mirror=False, frame_w=W, frame_h=H):
    """Generate the face box a pinhole camera would see for eyes at (x, y, z) cm in the camera's frame
    (x = viewer's right as seen from the screen, y up, z out of the screen). The inverse of eye_position."""
    f = Z.focal_px(frame_w, fov)
    w = f * Z.FACE_WIDTH_CM / z_cm
    side = x_cm if mirror else -x_cm
    cx = frame_w / 2.0 + side / z_cm * f
    cy = frame_h / 2.0 - y_cm / z_cm * f
    return (cx - w / 2.0, cy - Z.EYE_LINE * w, w, w)


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


# ---------------------------------------------------------------- settings

class Settings(unittest.TestCase):
    def test_off_by_default(self):
        s = Z.settings({})
        self.assertEqual(s, {"enabled": False, "fov": 70, "device": "auto", "mirror": False})
        self.assertFalse(Z.wanted({}))

    def test_schema_shape_and_defaults_pass_their_checks(self):
        for key, (default, check, label) in Z.SCHEMA_ADDITIONS.items():
            self.assertTrue(key.startswith("gaze."))
            self.assertTrue(check(default), key)
            self.assertTrue(label)

    def test_bad_values_fall_back(self):
        s = Z.settings({"gaze": {"enabled": "yes", "fov": 500, "device": "/etc/passwd", "mirror": 1}})
        self.assertEqual(s, {"enabled": False, "fov": 70, "device": "auto", "mirror": False})
        s = Z.settings({"gaze": {"enabled": True, "fov": 90, "device": "/dev/video2", "mirror": True}})
        self.assertEqual(s, {"enabled": True, "fov": 90, "device": "/dev/video2", "mirror": True})

    def test_always_light_switches_it_off(self):
        look = {"gaze": {"enabled": True}, "performance": {"lite_desktop": True}}
        self.assertFalse(Z.settings(look)["enabled"])

    def test_tracking_shader_detection(self):
        self.assertTrue(Z.shader_tracks("void main(){ vec3 e = u_view; o = vec4(e, 1.0); }"))
        self.assertTrue(Z.shader_tracks("float k = u_track;"))
        self.assertFalse(Z.shader_tracks("// uses u_view one day\n/* u_track */ void main(){}"))
        self.assertFalse(Z.shader_tracks("float my_u_viewer = 1.0;"))
        self.assertFalse(Z.shader_tracks(""))

    def test_wanted_needs_switch_and_tracking_wallpaper(self):
        src = lambda look: "o = vec4(u_view, 1.0);"            # noqa: E731
        still = lambda look: "o = vec4(1.0);"                   # noqa: E731
        look = {"gaze": {"enabled": True}, "wallpaper": {"kind": "shader"}}
        self.assertTrue(Z.wanted(look, src))
        self.assertFalse(Z.wanted(look, still))
        self.assertFalse(Z.wanted({"gaze": {"enabled": False}, "wallpaper": {"kind": "shader"}}, src))
        self.assertFalse(Z.wanted({"gaze": {"enabled": True}, "wallpaper": {"kind": "image"}}, src))

        def broken(look):
            raise OSError("gone")
        self.assertFalse(Z.wanted(look, broken))


# ---------------------------------------------------------------- geometry

class Geometry(unittest.TestCase):
    def test_focal_length(self):
        self.assertAlmostEqual(Z.focal_px(320, 90), 160.0)
        self.assertAlmostEqual(Z.focal_px(320, 70), 160.0 / math.tan(math.radians(35)))

    def test_centred_viewer(self):
        # Eyes straight in front of the camera at 60 cm: x 0, y half a screen above the centre.
        x, y, z = Z.eye_position(box_for(0, 0, 60), W, H, 70, SCREEN_MM)
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 0.5, places=6)
        self.assertAlmostEqual(z, 60 / 21.54, places=4)

    def test_round_trip_over_a_grid_of_generated_viewers(self):
        for xc in (-30, -10, 0, 12, 25):
            for yc in (-25, -10, 0, 8):
                for zc in (35, 50, 70, 100):
                    for mirror in (False, True):
                        got = Z.eye_position(box_for(xc, yc, zc, mirror=mirror), W, H, 70, SCREEN_MM,
                                             mirror=mirror)
                        want = (xc / 21.54, yc / 21.54 + 0.5, zc / 21.54)
                        for g, w_ in zip(got, want):
                            self.assertAlmostEqual(g, w_, places=4, msg=(xc, yc, zc, mirror))

    def test_directions(self):
        # Viewer moves to their right: the face moves to picture-left, x grows.
        base = Z.eye_position((140, 80, 40, 40), W, H, 70, SCREEN_MM)
        right = Z.eye_position((100, 80, 40, 40), W, H, 70, SCREEN_MM)
        self.assertGreater(right[0], base[0])
        up = Z.eye_position((140, 40, 40, 40), W, H, 70, SCREEN_MM)
        self.assertGreater(up[1], base[1])
        near = Z.eye_position((130, 70, 60, 60), W, H, 70, SCREEN_MM)
        self.assertLess(near[2], base[2])
        mirrored = Z.eye_position((100, 80, 40, 40), W, H, 70, SCREEN_MM, mirror=True)
        self.assertAlmostEqual(mirrored[0], -right[0])

    def test_clamped(self):
        x, y, z = Z.eye_position((0, 0, 1, 1), W, H, 120, 80)
        self.assertLessEqual(abs(x), 3.0)
        self.assertLessEqual(abs(y), 3.0)
        self.assertLessEqual(z, 8.0)
        self.assertGreaterEqual(Z.eye_position((0, 0, 320, 320), W, H, 40, 1000)[2], 0.3)

    def test_largest_face_is_the_nearest(self):
        self.assertEqual(Z.largest_face([(0, 0, 20, 20), (50, 50, 60, 60), (9, 9, 30, 30)]), (50, 50, 60, 60))
        self.assertIsNone(Z.largest_face([]))
        self.assertIsNone(Z.largest_face([(1, 1, 0, 5)]))

    def test_panel_size(self):
        mons = [{"name": "HDMI-A-1", "physicalWidth": 600, "physicalHeight": 340, "focused": True},
                {"name": "eDP-1", "physicalWidth": 345, "physicalHeight": 215}]
        self.assertEqual(Z.panel_mm(mons), (345.0, 215.0))              # the built-in panel wins
        self.assertEqual(Z.panel_mm(mons[:1]), (600.0, 340.0))
        turned = [{"name": "eDP-1", "physicalWidth": 345, "physicalHeight": 215, "transform": 1}]
        self.assertEqual(Z.panel_mm(turned), (215.0, 345.0))
        for bad in ([], None, [{"name": "eDP-1", "physicalWidth": 0, "physicalHeight": 0}],
                    [{"name": "eDP-1", "physicalWidth": 34, "physicalHeight": 19}],       # cm, not mm
                    [{"name": "eDP-1", "physicalWidth": "x"}],
                    [{"name": "eDP-1", "physicalWidth": 345, "physicalHeight": 215, "disabled": True}]):
            self.assertEqual(Z.panel_mm(bad), Z.DEFAULT_PANEL_MM, bad)
        w, h = Z.DEFAULT_PANEL_MM
        self.assertAlmostEqual(math.hypot(w, h) / 25.4, 16.0, places=1)
        self.assertAlmostEqual(w / h, 1.6, places=2)


# ---------------------------------------------------------------- filter

class Filter(unittest.TestCase):
    def test_constant_stays_constant(self):
        f = Z.OneEuro(0.8, 2.0)
        for i in range(30):
            self.assertAlmostEqual(f(1.25, i / 15.0), 1.25)

    def test_steady_when_still(self):
        rng = random.Random(4)
        f = Z.OneEuro(*Z.FILTER_PARAMS[0])
        raw, out = [], []
        for i in range(300):
            v = 0.3 + rng.gauss(0, 0.012)          # ~1 px of detector jitter at 60 cm
            raw.append(v)
            out.append(f(v, i / 15.0))

        def sd(xs):
            m = sum(xs) / len(xs)
            return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))
        self.assertLess(sd(out[30:]), sd(raw[30:]) * 0.5)

    def test_quick_when_moving(self):
        # A step of half a screen height: 90% of the way there within 0.4 s at 15 frames a second.
        f = Z.OneEuro(*Z.FILTER_PARAMS[0])
        for i in range(15):
            f(0.0, i / 15.0)
        t, v = 1.0, 0.0
        steps = 0
        while v < 0.45 and steps < 100:
            t += 1 / 15.0
            v = f(0.5, t)
            steps += 1
        self.assertLessEqual(steps / 15.0, 0.4)

    def test_less_lag_than_a_plain_low_pass_when_fast(self):
        f = Z.OneEuro(*Z.FILTER_PARAMS[0])
        plain = Z.LowPass()
        a = Z._alpha(Z.FILTER_PARAMS[0][0], 1 / 15.0)
        t = 0.0
        for i in range(20):
            t = i / 15.0
            target = 1.5 * t                        # 1.5 screen heights a second
            fe, lp = f(target, t), plain(target, a)
        self.assertLess(abs(target - fe), abs(target - lp))

    def test_bad_time_step_is_safe(self):
        f = Z.OneEuro(1.0, 1.0)
        f(0.0, 5.0)
        self.assertTrue(math.isfinite(f(1.0, 5.0)))
        self.assertTrue(math.isfinite(f(1.0, 4.0)))


# ---------------------------------------------------------------- messages

class Messages(unittest.TestCase):
    def test_default_and_stop_text(self):
        self.assertEqual(Z.format_message(Z.DEFAULT_VIEW, False), "0 0 2.2 0\n")
        self.assertEqual(Z.STOP_MESSAGE, "0 0 2.2 0\n")
        self.assertEqual(Z.format_message((-0.00001, 0.5, 2.0), True), "0 0.5 2 1\n")
        self.assertEqual(Z.format_message((0.123456, -1.5, 3.33333), True), "0.1235 -1.5 3.3333 1\n")

    def test_round_trip(self):
        for v in ((0.1, -0.2, 2.5), (-2.9, 2.9, 0.4), (0.0, 0.0, 2.2)):
            for track in (True, False):
                x, y, z, t = Z.parse_message(Z.format_message(v, track).encode())
                self.assertEqual((round(x, 4), round(y, 4), round(z, 4)), tuple(round(a, 4) for a in v))
                self.assertEqual(t, 1.0 if track else 0.0)

    def test_parse_is_strict(self):
        for bad in (b"", b"1 2 3", b"1 2 3 1 5", b"1 2 3 2", b"nan 0 2 1", b"0 inf 2 1", b"a b c 1",
                    b"0 0 2.2 0" + b" " * 80, "0 0 2.2 0".encode("utf-16"), b"\xff\xfe 1 2 1", None, 5):
            self.assertIsNone(Z.parse_message(bad), bad)
        self.assertEqual(Z.parse_message("99 -99 0.01 1"), (3.0, -3.0, 0.3, 1.0))      # clamped


# ---------------------------------------------------------------- tracker

def feed(tracker, faces, t):
    return tracker.frame(faces, W, H, t)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tr = Z.Tracker(70, SCREEN_MM, now=0.0)
        self.face = box_for(5, -3, 55)

    def test_first_face_sends_live_position(self):
        msg = feed(self.tr, [self.face], 0.1)
        self.assertIsNotNone(msg)
        self.assertTrue(msg.endswith(" 1\n"))

    def test_still_viewer_stops_sending(self):
        sent = [feed(self.tr, [self.face], i / 15.0) for i in range(150)]
        n = sum(1 for m in sent if m)
        self.assertGreater(n, 0)
        self.assertTrue(all(m is None for m in sent[-100:]), "a still face must not keep the desk redrawing")

    def test_jitter_is_mostly_swallowed(self):
        rng = random.Random(7)
        sent = 0
        for i in range(300):
            x, y, w, h = self.face
            j = (x + rng.uniform(-1, 1), y + rng.uniform(-1, 1), w + rng.uniform(-1, 1), h)
            if feed(self.tr, [j], i / 15.0):
                sent += 1
        self.assertLess(sent, 60)            # of 300 frames

    def test_rate_cap(self):
        self.assertIsNotNone(feed(self.tr, [self.face], 1.0))
        moved = box_for(25, -3, 55)
        self.assertIsNone(feed(self.tr, [moved], 1.0 + 0.01))       # sooner than 1/30 s
        self.assertIsNotNone(feed(self.tr, [moved], 1.0 + 0.04))

    def test_moving_viewer_is_followed_in_the_right_direction(self):
        # Generated walk from the viewer's left to their right at 50 cm.
        for i in range(15):                          # first the tracker finds them standing still
            feed(self.tr, [box_for(-25, 0, 50)], i / 15.0 - 1.0)
        xs = []
        for i in range(60):
            x_cm = -25 + 50 * i / 59.0
            msg = feed(self.tr, [box_for(x_cm, 0, 50)], i / 15.0)
            if msg:
                xs.append(float(msg.split()[0]))
        self.assertGreater(len(xs), 20)
        self.assertLess(xs[0], -0.5)
        self.assertGreater(xs[-1], 0.8)
        self.assertEqual(xs, sorted(xs))

    def test_lost_face_holds_then_eases_back_then_stops(self):
        t = 0.0
        for i in range(30):
            t = i / 15.0
            feed(self.tr, [self.face], t)
        last_face = t
        msgs = []
        while t < last_face + Z.LOST_AFTER + Z.EASE_TIME + 1.0:
            t += 1 / 15.0
            m = feed(self.tr, [], t)
            if m:
                msgs.append((t, m))
        self.assertTrue(msgs)
        self.assertGreaterEqual(msgs[0][0], last_face + Z.LOST_AFTER - 1e-9, "held for LOST_AFTER first")
        self.assertEqual(msgs[-1][1], Z.STOP_MESSAGE)
        self.assertEqual(sum(1 for _, m in msgs if m == Z.STOP_MESSAGE), 1)
        self.assertTrue(all(m.endswith(" 1\n") for _, m in msgs[:-1]))
        gaps = [abs(float(m.split()[2]) - 2.2) for _, m in msgs[:-1]]
        self.assertEqual(gaps, sorted(gaps, reverse=True), "eases monotonically toward z = 2.2")
        self.assertIsNone(feed(self.tr, [], t + 1.0))

    def test_detector_rate_drops_when_nobody_is_there(self):
        self.assertEqual(self.tr.fps(1.0), Z.FPS_FACE)
        self.assertEqual(self.tr.fps(Z.SEARCH_AFTER + 0.1), Z.FPS_SEARCH)
        feed(self.tr, [self.face], 20.0)
        self.assertEqual(self.tr.fps(20.1), Z.FPS_FACE)
        t = 20.0
        while t < 20.0 + Z.LOST_AFTER + Z.EASE_TIME + 0.2:
            t += 1 / 15.0
            feed(self.tr, [], t)
        self.assertEqual(self.tr.fps(t), Z.FPS_FACE)             # still within 10 s of the last face
        self.assertEqual(self.tr.fps(20.0 + Z.SEARCH_AFTER + 0.1), Z.FPS_SEARCH)

    def test_reacquire_is_smooth(self):
        feed(self.tr, [box_for(0, 0, 50)], 0.0)
        for i in range(40):
            feed(self.tr, [box_for(0, 0, 50)], i / 15.0)
        t = 40 / 15.0
        while self.tr.mode != "idle":
            t += 1 / 15.0
            feed(self.tr, [], t)
        msg = feed(self.tr, [box_for(30, 0, 50)], t + 0.1)
        first_x = float(msg.split()[0])
        target = 30 / 21.54
        self.assertGreater(first_x, 0.0)
        self.assertLess(first_x, target * 0.95, "turns toward the viewer, not a jump")

    def test_stop(self):
        feed(self.tr, [self.face], 0.0)
        self.assertEqual(self.tr.stop(), Z.STOP_MESSAGE)
        self.assertEqual(self.tr.mode, "idle")
        self.assertIsNone(feed(self.tr, [], 5.0))
        self.assertTrue(feed(self.tr, [self.face], 5.1).endswith(" 1\n"))


class RateGateTests(unittest.TestCase):
    def test_halves_a_30_fps_camera(self):
        g = Z.RateGate(15)
        passed = sum(g.allow(i / 30.0) for i in range(300))
        self.assertTrue(148 <= passed <= 152, passed)
        g.set_fps(4)
        passed = sum(g.allow(10 + i / 30.0) for i in range(300))
        self.assertTrue(36 <= passed <= 42, passed)

    def test_15_fps_camera_passes_every_frame(self):
        g = Z.RateGate(15)
        self.assertEqual(sum(g.allow(i / 15.0) for i in range(150)), 150)


# ---------------------------------------------------------------- conditions, system readings

class ConditionsTests(unittest.TestCase):
    def test_order_and_changes(self):
        c = Z.Conditions()
        self.assertIsNone(c.blocked())
        self.assertTrue(c.update(covered=True))
        self.assertFalse(c.update(covered=True))
        self.assertEqual(c.blocked(), "covered")
        c.update(game=True)
        self.assertEqual(c.blocked(), "game")
        self.assertFalse(c.needs_polling())
        c.update(locked=True)
        self.assertTrue(c.needs_polling())
        with self.assertRaises(KeyError):
            c.update(sleepy=True)

    def test_screen_off_and_locked(self):
        self.assertTrue(Z.screen_off([{"name": "eDP-1", "dpmsStatus": False}]))
        self.assertFalse(Z.screen_off([{"name": "eDP-1", "dpmsStatus": False}, {"name": "DP-1", "dpmsStatus": True}]))
        self.assertFalse(Z.screen_off([]))
        self.assertFalse(Z.screen_off(None))
        self.assertTrue(Z.parse_locked('{"locked": true}'))
        self.assertFalse(Z.parse_locked('{"locked": false}'))
        self.assertFalse(Z.parse_locked(None))
        self.assertFalse(Z.parse_locked("garbage"))
        self.assertFalse(Z.parse_locked("[1]"))


class DeviceAndErrors(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def node(self, n, name, index="0"):
        d = os.path.join(self.root, "sys/class/video4linux", "video%d" % n)
        os.makedirs(d)
        for f, v in (("name", name), ("index", index)):
            with open(os.path.join(d, f), "w") as fh:
                fh.write(v + "\n")

    def test_picks_main_colour_camera(self):
        self.node(0, "Integrated IR Camera")
        self.node(1, "Integrated IR Camera", "1")
        self.node(2, "Wide Vision HD Camera")
        self.node(3, "Wide Vision HD Camera", "1")
        self.assertEqual(Z.pick_device("auto", self.root), "/dev/video2")
        self.assertEqual(Z.pick_device("/dev/video7", self.root), "/dev/video7")

    def test_no_camera(self):
        self.assertIsNone(Z.pick_device("auto", self.root))
        self.node(1, "metadata only", "1")
        self.assertIsNone(Z.pick_device("auto", self.root))

    def test_classify(self):
        q = "gst-resource-error-quark"
        self.assertEqual(Z.classify_error(q, 3, "Cannot identify device '/dev/video0'."), "missing")
        self.assertEqual(Z.classify_error(q, 4, "Device '/dev/video0' is busy"), "busy")
        self.assertEqual(Z.classify_error(q, 7, "Could not open", "Permission denied"), "denied")
        self.assertEqual(Z.classify_error("gst-stream-error-quark", 1, "Internal data stream error.",
                                          "streaming stopped, reason not-negotiated (-4)"), "format")
        self.assertEqual(Z.classify_error("gst-core-error-quark", 1, "weird"), "failed")
        for kind in ("missing", "busy", "denied", "format", "failed", "plugin", "cascade"):
            self.assertIn(kind, Z.ERROR_TEXT)
            self.assertNotIn("\n", Z.ERROR_TEXT[kind])

    def test_face_message_text(self):
        # Text form of a real facedetect message (gst-plugin-opencv 1.28.10, builder VM, offline image).
        text = ('facedetect, timestamp=(guint64)0, stream-time=(guint64)0, running-time=(guint64)0, '
                'duration=(guint64)18446744073709551615, faces=(structure){ "face\\,\\ x\\=\\(uint\\)144\\,'
                '\\ y\\=\\(uint\\)149\\,\\ width\\=\\(uint\\)87\\,\\ height\\=\\(uint\\)87\\;" };')
        self.assertEqual(Z.parse_faces_text(text), [(144, 149, 87, 87)])
        self.assertEqual(Z.parse_faces_text("facedetect, faces=(int){  };"), [])
        self.assertEqual(Z.parse_faces_text(None), [])

    def test_pipeline_keeps_frames_inside(self):
        descs = Z.pipeline_descriptions("/dev/video0", "/usr/share/opencv5/lbpcascades/x.xml")
        self.assertEqual(len(descs), len(Z.SOURCES))
        for d in descs:
            self.assertIn("device=/dev/video0", d)
            self.assertIn("display=false", d)
            self.assertTrue(d.rstrip().endswith("fakesink sync=false async=false"))
            segments = [seg.strip() for seg in d.split("!")]
            for element in (seg.split()[0] for seg in segments if "/" not in seg.split()[0]):
                self.assertIn(element, {"v4l2src", "identity", "videoconvert", "videoscale", "facedetect",
                                        "fakesink", "jpegdec"}, element)
            for word in ("filesink", "tee", "udp", "tcp", "appsink", "shm", "rtsp", "http"):
                self.assertNotIn(word, d)
        with self.assertRaises(ValueError):
            Z.pipeline_descriptions("/dev/video0 ! filesink location=/tmp/x", "/a/b.xml")
        with self.assertRaises(ValueError):
            Z.pipeline_descriptions("/dev/video0", '/a/b c".xml')



# ---------------------------------------------------------------- socket, state, bar

class SocketTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gz", dir="/tmp")     # AF_UNIX paths must stay short
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, Z.SOCKET_NAME)

    def test_send_and_read_latest(self):
        lis = Z.Listener(self.path)
        self.addCleanup(lis.close)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        snd = Z.Sender(self.path)
        self.addCleanup(snd.close)
        self.assertIsNone(lis.read_latest())
        self.assertTrue(snd.send("0.1 0.2 2 1\n"))
        snd.sock.sendto(b"rubbish", self.path)
        self.assertTrue(snd.send("0.3 0.4 2.5 1\n"))
        self.assertEqual(lis.read_latest(), (0.3, 0.4, 2.5, 1.0))
        self.assertIsNone(lis.read_latest())
        snd.send(Z.STOP_MESSAGE)
        self.assertEqual(lis.read_latest(), (0.0, 0.0, 2.2, 0.0))

    def test_rebound_notices_a_new_desk_socket(self):
        snd = Z.Sender(self.path)
        self.addCleanup(snd.close)
        self.assertFalse(snd.rebound())                      # nobody there
        lis = Z.Listener(self.path)
        self.assertTrue(snd.rebound())                       # a desk that has not heard from us
        snd.send("0.1 0.2 2 1\n")
        self.assertFalse(snd.rebound())
        lis.close()
        self.assertFalse(snd.rebound())
        lis = Z.Listener(self.path)
        self.addCleanup(lis.close)
        self.assertTrue(snd.rebound())

    def test_nobody_listening_is_fine(self):
        snd = Z.Sender(self.path)
        self.assertFalse(snd.send("0 0 2.2 0\n"))
        snd.close()
        self.assertFalse(snd.send("0 0 2.2 0\n"))
        snd.close()                                  # twice is fine

    def test_listener_replaces_stale_socket_and_cleans_up(self):
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        stale.bind(self.path)
        stale.close()
        lis = Z.Listener(self.path)
        lis.close()
        self.assertFalse(os.path.exists(self.path))
        lis.close()


class StateAndBar(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, Z.STATE_NAME)

    def test_on_and_off(self):
        self.assertEqual(Z.bar_status(self.path)["text"], "")          # no file yet
        Z.write_state(self.path, True)
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        bar = Z.bar_status(self.path)
        self.assertEqual((bar["text"], bar["class"]), (Z.EYE, "on"))
        self.assertIn("Click to switch off", bar["tooltip"])
        Z.write_state(self.path, False, "covered")
        self.assertEqual(Z.read_state(self.path)["reason"], "covered")
        self.assertEqual(Z.bar_status(self.path), {"text": "", "class": "off", "alt": "off", "tooltip": ""})

    def test_dead_owner_means_off(self):
        with open(self.path, "w") as f:
            json.dump({"camera": "on", "reason": "", "pid": 2 ** 22 + 12345}, f)
        self.assertEqual(Z.read_state(self.path)["camera"], "off")
        with open(self.path, "w") as f:
            f.write("{broken")
        self.assertEqual(Z.read_state(self.path)["camera"], "off")

    def test_notify_bar_only_signals_waybar(self):
        proc = os.path.join(self.dir, "proc")
        for pid, comm in ((101, "waybar"), (102, "kitty"), (103, "waybar")):
            os.makedirs(os.path.join(proc, str(pid)))
            with open(os.path.join(proc, str(pid), "comm"), "w") as f:
                f.write(comm + "\n")
        os.makedirs(os.path.join(proc, "self"))
        told = []
        n = Z.notify_bar(proc, sig=50, kill=lambda pid, sig: told.append((pid, sig)))
        self.assertEqual(n, 2)
        self.assertEqual(sorted(told), [(101, 50), (103, 50)])
        self.assertEqual(Z.notify_bar(os.path.join(self.dir, "nope"), sig=50, kill=lambda *a: None), 0)

    def test_eye_is_not_an_emoji(self):
        self.assertEqual(len(Z.EYE), 1)
        self.assertLess(ord(Z.EYE), 0x2600)


# ---------------------------------------------------------------- service with fake captures

class FakeSender:
    def __init__(self):
        self.sent = []
        self.closed = False
        self.listening = True
        self.rebind = False

    def send(self, msg):
        self.sent.append(msg)
        self.rebind = False
        return self.listening

    def rebound(self):
        return self.rebind

    def close(self):
        self.closed = True


class FakeCapture:
    """Stands in for the GStreamer pipeline. `fail` makes open() raise like a missing/busy camera."""
    made = []

    def __init__(self, on_frame, on_error, fail=None):
        self.on_frame, self.on_error, self.fail = on_frame, on_error, fail
        self.opened = self.closed = False
        self.fps = []
        FakeCapture.made.append(self)

    def open(self):
        if self.fail:
            raise Z.CameraError(self.fail)
        self.opened = True

    def set_fps(self, fps):
        self.fps.append(fps)

    def close(self):
        self.closed = True


class ServiceTests(unittest.TestCase):
    def setUp(self):
        FakeCapture.made = []
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.state = os.path.join(self.dir, Z.STATE_NAME)
        self.clock = Clock()
        self.sender = FakeSender()
        self.bar_pokes = 0
        self.logs = []
        self.exits = 0

    def make(self, fail=None):
        def bar():
            self.bar_pokes += 1

        def on_exit():
            self.exits += 1
        svc = Z.Service({"fov": 70, "mirror": False, "screen_h_mm": SCREEN_MM},
                        lambda on_frame, on_error: FakeCapture(on_frame, on_error, fail),
                        self.sender, self.state, clock=self.clock, bar=bar, log=self.logs.append)
        svc.on_exit = on_exit
        return svc

    def camera(self):
        return Z.read_state(self.state)["camera"]

    def test_opens_only_when_nothing_blocks(self):
        svc = self.make()
        svc.cond.update(game=True)
        svc.sync()
        self.assertEqual(FakeCapture.made, [])
        self.assertEqual(Z.read_state(self.state)["reason"], "game")
        svc.update(game=False)
        self.assertEqual(len(FakeCapture.made), 1)
        self.assertTrue(FakeCapture.made[0].opened)
        self.assertEqual(self.camera(), "on")
        self.assertEqual(FakeCapture.made[0].fps, [Z.FPS_FACE])

    def test_each_condition_closes_the_camera_and_sends_stop(self):
        svc = self.make()
        for cond in ("covered", "locked", "screen_off", "game"):
            svc.update(**{cond: False})
            cap = svc.capture
            self.assertIsNotNone(cap, cond)
            cap.on_frame([box_for(0, 0, 60)], W, H, self.clock.t)
            self.assertTrue(self.sender.sent[-1].endswith(" 1\n"))
            svc.update(**{cond: True})
            self.assertTrue(cap.closed, cond)
            self.assertIsNone(svc.capture)
            self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)
            st = Z.read_state(self.state)
            self.assertEqual((st["camera"], st["reason"]), ("off", cond))
            svc.update(**{cond: False})
            self.clock.t += 1
        self.assertEqual(len(FakeCapture.made), 5)
        self.assertTrue(all(c.closed for c in FakeCapture.made[:4]))

    def test_bar_is_poked_only_when_the_camera_changes(self):
        svc = self.make()
        start = self.bar_pokes
        svc.update(covered=False)
        self.assertEqual(self.bar_pokes, start + 1)          # on
        svc.update(game=False)
        self.assertEqual(self.bar_pokes, start + 1)
        svc.update(covered=True)
        svc.update(game=True)                                # still off, reason changes
        self.assertEqual(self.bar_pokes, start + 2)
        self.assertEqual(Z.read_state(self.state)["reason"], "game")

    def test_missing_or_busy_camera_ends_once_without_retrying(self):
        for kind in ("missing", "busy"):
            FakeCapture.made = []
            self.logs, self.exits = [], 0
            svc = self.make(fail=kind)
            svc.update(game=False)
            self.assertEqual(svc.exit_code, Z.EXIT_NO_CAMERA)
            self.assertEqual(len(self.logs), 1)
            self.assertEqual(self.logs[0], Z.ERROR_TEXT[kind])
            self.assertEqual(self.exits, 1)
            self.assertEqual(Z.read_state(self.state)["reason"], kind)
            for _ in range(5):                               # no tight loop: never opens again
                svc.update(covered=True)
                svc.update(covered=False)
            self.assertEqual(len(FakeCapture.made), 1)
            self.assertTrue(FakeCapture.made[0].closed)

    def test_camera_error_while_running(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        cap.on_error("busy")
        self.assertTrue(cap.closed)
        self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)
        self.assertEqual(svc.exit_code, Z.EXIT_NO_CAMERA)
        self.assertEqual(self.camera(), "off")

    def test_generated_frames_drive_messages_and_detector_rate(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        t = self.clock.t
        for i in range(45):                                  # viewer walks left to right for 3 s
            t += 1 / 15.0
            cap.on_frame([box_for(-20 + 40 * i / 44.0, 0, 55)], W, H, t)
        live = [m for m in self.sender.sent if m.endswith(" 1\n")]
        self.assertGreater(len(live), 20)
        self.assertGreater(float(live[-1].split()[0]), float(live[0].split()[0]))
        for _ in range(int((Z.SEARCH_AFTER + 1) * 15)):      # then nobody for 11 s
            t += 1 / 15.0
            cap.on_frame([], W, H, t)
        self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)
        self.assertEqual(cap.fps[-1], Z.FPS_SEARCH)
        t += 0.25
        cap.on_frame([box_for(0, 0, 55)], W, H, t)
        self.assertEqual(cap.fps[-1], Z.FPS_FACE)
        self.assertTrue(self.sender.sent[-1].endswith(" 1\n"))

    def test_restarted_desk_gets_the_current_position_once(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        t = self.clock.t
        for i in range(60):                                  # still viewer: messages stop
            t += 1 / 15.0
            cap.on_frame([box_for(10, 0, 55)], W, H, t)
        n = len(self.sender.sent)
        last = self.sender.sent[-1]
        cap.on_frame([box_for(10, 0, 55)], W, H, t + 0.07)
        self.assertEqual(len(self.sender.sent), n)
        self.sender.rebind = True                            # the desk re-made its socket
        cap.on_frame([box_for(10, 0, 55)], W, H, t + 0.14)
        self.assertEqual(self.sender.sent[n:], [last])
        cap.on_frame([box_for(10, 0, 55)], W, H, t + 0.21)
        self.assertEqual(len(self.sender.sent), n + 1)

    def test_undelivered_message_is_retried(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        self.sender.listening = False                        # desk not there yet
        cap.on_frame([box_for(0, 0, 55)], W, H, self.clock.t + 0.1)
        first = self.sender.sent[-1]
        self.sender.listening = True
        cap.on_frame([box_for(0, 0, 55)], W, H, self.clock.t + 0.2)
        self.assertTrue(self.sender.sent[-1].endswith(" 1\n"))
        n = len(self.sender.sent)
        cap.on_frame([box_for(0, 0, 55)], W, H, self.clock.t + 0.3)
        self.assertLessEqual(len(self.sender.sent), n + 1)
        self.assertTrue(first.endswith(" 1\n"))

    def test_frames_after_close_are_ignored(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        svc.update(game=True)
        n = len(self.sender.sent)
        cap.on_frame([box_for(0, 0, 55)], W, H, self.clock.t + 1)
        self.assertEqual(len(self.sender.sent), n)

    def test_stop_releases_everything(self):
        svc = self.make()
        svc.update(game=False)
        cap = svc.capture
        svc.stop()
        self.assertTrue(cap.closed)
        self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)
        self.assertTrue(self.sender.closed)
        self.assertEqual(self.camera(), "off")
        svc2 = self.make()                                   # stop without a camera still says "0 0 2.2 0"
        svc2.stop()
        self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)


# ---------------------------------------------------------------- command line, unit file

class CommandLine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gz", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.old = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.dir

    def tearDown(self):
        if self.old is None:
            os.environ.pop("XDG_RUNTIME_DIR", None)
        else:
            os.environ["XDG_RUNTIME_DIR"] = self.old

    def test_bar_and_cleanup(self):
        import io
        from contextlib import redirect_stdout
        lis = Z.Listener(os.path.join(self.dir, Z.SOCKET_NAME))
        self.addCleanup(lis.close)
        Z.write_state(Z.state_path(), True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(Z.main(["--bar"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["class"], "on")
        self.assertEqual(Z.cleanup(), 0)
        self.assertEqual(Z.read_state(Z.state_path())["camera"], "off")
        self.assertEqual(lis.read_latest(), (0.0, 0.0, 2.2, 0.0))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(Z.main(["status"]), 0)
        from contextlib import redirect_stderr
        with redirect_stderr(io.StringIO()):
            self.assertEqual(Z.main(["dance"]), 2)


class StillViewerDeadBand(unittest.TestCase):
    """Review fix (16 Dec 2026): a still face with ordinary detector noise used to send ~7 messages a second
    forever (each one a desk redraw, and the sharp frame never came). Gaussian box noise is generated here."""

    def jittered(self, seed, sxy, sw, seconds=60):
        tr = Z.Tracker(70, SCREEN_MM, now=0.0)
        x, y, w, h = box_for(5, -3, 55)
        rng = random.Random(seed)
        times = []
        for i in range(int(15 * seconds)):
            j = (x + rng.gauss(0, sxy), y + rng.gauss(0, sxy), w + rng.gauss(0, sw), h)
            if feed(tr, [j], i / 15.0):
                times.append(i / 15.0)
        return times

    def test_jittery_still_viewer_goes_quiet(self):
        for seed in (1, 2, 3):
            for sxy, sw in ((1.0, 1.0), (1.0, 2.0)):
                after = [t for t in self.jittered(seed, sxy, sw) if t > 2.0]
                self.assertLessEqual(len(after), 12, (seed, sxy, sw, len(after)))   # per minute

    def test_slow_move_is_still_followed_smoothly(self):
        tr = Z.Tracker(70, SCREEN_MM, now=0.0)
        times = []
        for i in range(15 * 8):
            t = i / 15.0
            x_cm = 5 + 2.0 * min(max(t - 1.0, 0.0), 5.0)          # 2 cm/s sideways from t = 1 s to 6 s
            if feed(tr, [box_for(x_cm, -3, 55)], t):
                times.append(t)
        during = [t for t in times if 1.0 < t <= 6.0]
        self.assertLess(during[0], 1.6)                            # starts following within 0.6 s
        self.assertGreater(len(during), 40)                        # then smooth (of 75 detector runs)
        self.assertLess(len([t for t in times if t > 7.0]), 2)     # and quiet once they stop


class DeskPresence(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gz", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, Z.SOCKET_NAME)

    def test_desk_listening_probe_sends_nothing(self):
        snd = Z.Sender(self.path)
        self.addCleanup(snd.close)
        self.assertFalse(snd.desk_listening())                    # no socket file
        lis = Z.Listener(self.path)
        self.assertTrue(snd.desk_listening())
        self.assertIsNone(lis.read_latest())                      # the probe did not wake the desk
        lis.sock.close()                                          # a crashed desk: stale file, nobody bound
        lis.sock = None
        self.assertTrue(os.path.exists(self.path))
        self.assertFalse(snd.desk_listening())


class ServiceReviewFixes(unittest.TestCase):
    setUp = ServiceTests.setUp
    make = ServiceTests.make
    def test_no_desk_keeps_the_camera_closed(self):
        svc = self.make()
        svc.desk_check(False)
        svc.update(game=False)
        self.assertEqual(FakeCapture.made, [])
        self.assertEqual(Z.read_state(self.state)["reason"], "no_desk")
        self.assertTrue(svc.cond.needs_polling())
        svc.desk_check(True)
        self.assertIsNotNone(svc.capture)
        self.assertFalse(svc.cond.needs_polling())

    def test_desk_gone_while_running_closes_after_two_checks(self):
        svc = self.make()
        svc.desk_check(True)
        cap = svc.capture
        self.assertIsNotNone(cap)
        svc.desk_check(False)                     # a quick rebind on a look change: keep going
        self.assertFalse(cap.closed)
        svc.desk_check(True)
        svc.desk_check(False)
        self.assertFalse(cap.closed)
        svc.desk_check(False)                     # gone for a whole check: crashed or failed
        self.assertTrue(cap.closed)
        self.assertEqual(self.sender.sent[-1], Z.STOP_MESSAGE)
        self.assertEqual(Z.read_state(self.state)["camera"], "off")

    def test_eye_shows_while_the_camera_is_being_opened(self):
        seen = []
        state = self.state

        class SlowCapture(FakeCapture):
            def open(self):
                seen.append(Z.read_state(state)["camera"])
                FakeCapture.open(self)
        svc = Z.Service({"fov": 70, "mirror": False, "screen_h_mm": SCREEN_MM},
                        lambda a, b: SlowCapture(a, b), self.sender, self.state, clock=self.clock,
                        bar=lambda: None, log=self.logs.append)
        svc.update(game=False)
        self.assertEqual(seen, ["on"])

    def test_failed_open_ends_with_the_eye_off(self):
        svc = self.make(fail="busy")
        svc.update(game=False)
        st = Z.read_state(self.state)
        self.assertEqual((st["camera"], st["reason"]), ("off", "busy"))

    def test_restart_takes_new_settings_without_ending(self):
        svc = self.make()
        svc.update(game=False)
        first = svc.capture
        svc.cfg["fov"] = 90
        svc.restart()
        self.assertTrue(first.closed)
        self.assertIsNone(svc.exit_code)
        svc.sync()
        self.assertIsNot(svc.capture, first)
        self.assertEqual(svc.tracker.fov, 90)


class UnitFile(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(HERE, "..", "systemd", "moonmirror-gaze.service"), encoding="utf-8") as f:
            self.text = f.read()
        self.keys = {}
        for line in self.text.splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                self.keys.setdefault(k.strip(), []).append(v.strip())

    def test_runs_the_tracker_and_cleans_up(self):
        self.assertEqual(self.keys["ExecStart"], ["/usr/local/bin/moonmirror gaze run"])
        self.assertEqual(self.keys["ExecStopPost"], ["/usr/local/bin/moonmirror gaze cleanup"])
        self.assertEqual(self.keys["RestartPreventExitStatus"], [str(Z.EXIT_NO_CAMERA)])
        self.assertIn("PartOf", self.keys)

    def test_no_network_and_capped(self):
        fams = self.keys["RestrictAddressFamilies"][0].split()
        self.assertIn("AF_UNIX", fams)
        self.assertNotIn("AF_INET", fams)
        self.assertNotIn("AF_INET6", fams)
        self.assertIn("MemoryMax", self.keys)
        self.assertIn("Nice", self.keys)


if __name__ == "__main__":
    unittest.main()
