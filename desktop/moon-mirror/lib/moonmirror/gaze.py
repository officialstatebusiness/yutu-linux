"""Moon Mirror gaze: a small camera service that tells tracking wallpapers where the viewer's eyes are, so the
picture can turn to look at them and show depth as they move.

What leaves this process: three numbers and a flag, "x y z track\\n", over a Unix datagram socket at
$XDG_RUNTIME_DIR/yutu-gaze.sock (the desk binds it; we only send). Camera frames stay inside GStreamer
buffers in this process: no tee, no file sink, nothing drawn, nothing logged, the frame is dropped by
fakesink right after the face detector has looked at it. The systemd unit also forbids network sockets.

Contract (shared with desk.py and the tracking shaders):
  * x right, y up, z out of the screen toward the viewer, in units of the screen HEIGHT, measured from the
    screen centre. Default when unknown: 0 0 2.2. track 1 = live, 0 = no live tracking (shader shows its
    still, straight-on pose).
  * At most MAX_SEND_HZ messages a second, and only when the smoothed position moved more than MOVE_EPS.
  * When the tracker stops (switched off, game mode, covered, locked, SIGTERM) it sends "0 0 2.2 0".

Two features use this tracker; the camera runs while at least one of them may (Conditions below; apply.py
also starts/stops the unit with the same rules):
  * The wallpaper (gaze.enabled on, the wallpaper is a shader that uses u_view/u_track): only while the desk
    has the socket bound (so that wallpaper really shows), the screen is on and not locked, no tiled or
    fullscreen window is on the active workspace (always, whatever wallpaper.pause_when_covered says), and
    game mode is off. The desk gets positions only while all of this holds.
  * The privacy screen (privacy.py; privacy.enabled on): whenever the screen is on and not locked, also while
    windows cover the desktop (that is what it guards). In game mode only with privacy.in_games (and its
    over-the-shoulder switch on). It gets two numbers per frame, "faces N main M", on its own socket.
Anything else: the camera is closed (its light goes off) and this process sleeps on events. Lock, screen
power and the desk socket have no event, so they are re-checked every CHECK_EVERY s: after a lock the camera
may run up to that long. The bar's eye shows whenever the camera is open, for either feature, and its
tooltip names which.

Stack: GStreamer v4l2src -> facedetect (gst-plugin-opencv: OpenCV's cascade detector in C++, running the
LBP/Haar cascade files that ship inside Arch's opencv package; no downloaded model) -> fakesink.
python-opencv was rejected: it pulls vtk/hdf5/openmpi (about 596 MiB installed on top of Yutu's list);
gst-plugin-opencv + opencv add about 144 MiB (pacman -Sp closure checked on the builder VM, 16 Dec 2026).

Cost. Measured in the builder VM (x86-64 emulated on the development computer, offline still frames, no
camera; 16 Dec 2026), then scaled by that VM's measured ~32x slowdown on a plain Python benchmark:
  * Off / disabled: the unit is not started: zero.
  * Running, camera closed (game, covered, locked, ...): measured 0.0% CPU over 5 s, 5 threads, ~71 MB RSS
    (Python + GStreamer + OpenCV libraries), unchanged after 4 open/close cycles. While locked or the
    screen is off, two tiny requests on Hyprland's socket every CHECK_EVERY s to notice the change back.
  * Face in view: measured 82 ms of CPU per detector run in the VM (LBP cascade, 320x320 frame, whole
    process pinned to one CPU) -> estimated ~2.5-4 ms on the laptop, so 15 runs a second is ~4-6% of one
    core, plus the webcam's own power while it streams. The Haar cascade cost 2.5x more, so LBP is used.
  * Nobody in view for SEARCH_AFTER s: 4 detector runs a second: estimated ~1-1.5% of one core.
  * Messages: a still face sent nothing after the first few (VM, identical still frames: 0 in 4 s). Real
    detector boxes jitter; with generated 1-2 px box noise the START_EPS dead band keeps it under 12
    messages (desk redraws) a minute (tests/test_gaze.py). Real-camera noise is not measured yet.
"""

import json
import math
import os
import re
import signal
import socket
import sys
import time

from . import privacy as PV

# ---------------------------------------------------------------- constants

DEFAULT_VIEW = (0.0, 0.0, 2.2)
STOP_MESSAGE = "0 0 2.2 0\n"
SOCKET_NAME = "yutu-gaze.sock"
STATE_NAME = "yutu-gaze.state"
UNIT = "moonmirror-gaze.service"

FRAME_W = 320                 # detector frame width (height follows the camera's aspect)
FPS_FACE = 15.0               # detector runs per second while someone is (or was just) in view
FPS_SEARCH = 4.0              # ... after SEARCH_AFTER seconds with nobody in view
SEARCH_AFTER = 10.0
# Privacy screen alone (no tracking wallpaper on screen): its 0.4 s over-the-shoulder trigger needs about 5
# detector runs a second (privacy.py). 7.5 is every second frame of a 15 fps camera (RateGate), so the gate
# really gives 7.5 and not 5. FPS_SEARCH still applies after SEARCH_AFTER s with nobody in view.
FPS_PRIVACY = 7.5
MAIN_BAND = 0.6               # the main user's face: the largest one, centred in the middle 60% across
LOST_AFTER = 2.0              # no face this long: ease back to the straight-on view
EASE_TIME = 0.8               # seconds to ease back
MAX_SEND_HZ = 30.0
MOVE_EPS = 0.005              # screen heights; z counts a quarter (it is noisier and matters less)
# Dead band for a viewer who sits still. Detector boxes jitter by a pixel or two even when nobody moves; with
# MOVE_EPS alone, synthetic boxes with 1 px of noise gave ~7 messages a second forever (so the desk never
# settled and kept drawing). So the send rule also keeps a slower average (SLOW_TAU). Once that average has
# stayed within START_EPS for STILL_AFTER s the viewer counts as still, and only a change of START_EPS in
# the average (~7 mm of head movement at a 16-inch screen: the picture turns under a degree) sends again.
# While they move, MOVE_EPS on the normal filter keeps the motion smooth. Measured with synthetic boxes
# (tests/test_gaze.py, 60 s still viewer at 15 detector runs a second): 1-2 px noise -> only the first few
# messages; 2-3 px noise -> a few a minute.
START_EPS = 0.03
STILL_AFTER = 0.5
SLOW_TAU = 0.35
CHECK_EVERY = 2.0             # lock / screen-off re-check while the camera runs or while locked
OPEN_TIMEOUT = 3.0            # seconds to wait for the first frame of each capture candidate

FACE_WIDTH_CM = 14.5          # average adult face width (cheek to cheek), what the detector box spans
EYE_LINE = 0.40               # eyes sit about 40% down the detector's face box
DEFAULT_FOV = 70              # webcam horizontal field of view, degrees
DEFAULT_PANEL_MM = (344.6, 215.4)   # 16-inch 16:10 panel: 406.4 mm diagonal
EXIT_NO_CAMERA = 3            # the unit does not restart on this code (RestartPreventExitStatus=3)
BAR_SIGNAL = 9                # waybar custom/gaze refresh: SIGRTMIN+9 (game mode uses 8)

CASCADES = (
    "/usr/share/opencv5/lbpcascades/lbpcascade_frontalface_improved.xml",
    "/usr/share/opencv5/haarcascades/haarcascade_frontalface_default.xml",
    "/usr/share/opencv4/lbpcascades/lbpcascade_frontalface_improved.xml",
    "/usr/share/opencv4/haarcascades/haarcascade_frontalface_default.xml",
)

# Capture candidates, tried in order until one delivers frames. {dev} is a checked /dev/videoN path.
SOURCES = (
    # Most webcams: raw 320x240 at 15 fps, no decoding at all.
    "v4l2src device={dev} ! video/x-raw,width=320,height=240,framerate=15/1",
    # Raw at any small size and rate (16:9-only cameras); scaled below.
    "v4l2src device={dev} ! video/x-raw,width=[160,640],height=[120,480]",
    # Cameras that only send JPEG frames.
    "v4l2src device={dev} ! image/jpeg,width=[160,640],height=[120,480] ! jpegdec",
)
TAIL = (" ! identity name=gate silent=true ! videoconvert ! videoscale"
        " ! video/x-raw,format=RGB,width={w},pixel-aspect-ratio=1/1"
        ' ! facedetect name=fd display=false updates=every_frame profile="{profile}"'
        " min-size-width=24 min-size-height=24 min-neighbors=4 scale-factor=1.2 min-stddev=4"
        " ! fakesink sync=false async=false")

_DEVICE = re.compile(r"^/dev/video[0-9]{1,3}$")


# ---------------------------------------------------------------- settings (look keys)

def _bool(v):
    return isinstance(v, bool)


def _num(lo, hi, integer=False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if integer and int(v) != v:
            return False
        return lo <= v <= hi
    check.range = (lo, hi, integer)
    return check


def _device(v):
    return isinstance(v, str) and (v == "auto" or bool(_DEVICE.match(v)))


# Same shape as look.SCHEMA entries: dotted key -> (default, check, label). The integrator adds
# SCHEMA.update(gaze.SCHEMA_ADDITIONS) and "gaze" to look.GROUPS. Off by default.
SCHEMA_ADDITIONS = {
    "gaze.enabled": (False, _bool, "Wallpaper looks at you (uses the camera)"),
    "gaze.fov": (DEFAULT_FOV, _num(40, 120, integer=True), "Camera field of view (degrees across)"),
    "gaze.device": ("auto", _device, "Camera (auto or /dev/videoN)"),
    "gaze.mirror": (False, _bool, "Camera picture is mirrored"),
}


def settings(look):
    """The gaze settings of a look, each one checked; missing or bad values fall back to defaults.
    'Always light' (performance.lite_desktop) switches it off."""
    node = look.get("gaze") if isinstance(look, dict) else None
    node = node if isinstance(node, dict) else {}
    out = {}
    for key, (default, check, _label) in SCHEMA_ADDITIONS.items():
        name = key.split(".", 1)[1]
        value = node.get(name, default)
        out[name] = value if check(value) else default
    perf = look.get("performance") if isinstance(look, dict) else None
    if isinstance(perf, dict) and perf.get("lite_desktop") is True:
        out["enabled"] = False
    return out


_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_USES_VIEW = re.compile(r"\bu_(view|track)\b")


def shader_tracks(source):
    """True if a wallpaper shader reads u_view or u_track in its code (comments do not count)."""
    return bool(_USES_VIEW.search(_COMMENTS.sub(" ", source or "")))


def tracking_wallpaper(look, read_source=None):
    """True if the look shows a shader wallpaper that follows the viewer."""
    try:
        if look["wallpaper"]["kind"] != "shader":
            return False
        if read_source is None:
            from . import desk
            read_source = desk.shader_source
        return shader_tracks(read_source(look))
    except (KeyError, TypeError, OSError, UnicodeDecodeError):
        return False


def wanted(look, read_source=None):
    """Does the WALLPAPER want the tracker for this look? (gaze.enabled and a tracking wallpaper.)"""
    return settings(look)["enabled"] and tracking_wallpaper(look, read_source)


# The two features that use the camera, as named in the state file and the bar's tooltip.
WALLPAPER = "wallpaper"
PRIVACY = "privacy"


def privacy_wanted(look):
    """Does the privacy screen want the tracker? (privacy.enabled with something to do; privacy.py)"""
    return PV.enabled(PV.settings(look))


def privacy_in_games(look):
    """The privacy screen keeps the camera in game mode only with privacy.in_games and its over-the-shoulder
    switch on (in games it never frosts for "away" or locks: privacy.Guard)."""
    s = PV.settings(look)
    return bool(s["in_games"] and s["shoulder"])


def camera_switched_on(look):
    """True if either camera feature is switched on (where the bar's eye must be placed; render.py)."""
    return bool(settings(look)["enabled"] or PV.settings(look)["enabled"])


def users_wanted(look, game=False, read_source=None):
    """The features that want moonmirror-gaze.service to run for this look and game state, in order:
    (WALLPAPER, PRIVACY), either or both or neither. apply.py starts the unit when this is not empty (and the
    eye has a place). The service itself then opens the camera only while Conditions allow."""
    users = []
    if not game and wanted(look, read_source):
        users.append(WALLPAPER)
    if privacy_wanted(look) and (not game or privacy_in_games(look)):
        users.append(PRIVACY)
    return tuple(users)


def indicator_place(look):
    """Where the camera eye goes: "bar", "dock" or None (no camera feature on, or nowhere to show it). The
    eye shows for either feature; render.gaze_indicator should return this."""
    if not camera_switched_on(look):
        return None
    try:
        if look["bar"]["enabled"]:
            return "bar"
        if look["dock"]["enabled"]:
            return "dock"
    except (KeyError, TypeError):
        pass
    return None


# ---------------------------------------------------------------- geometry (pure)

def focal_px(frame_w, fov_deg):
    """Pinhole focal length in pixels from the horizontal field of view."""
    return (frame_w / 2.0) / math.tan(math.radians(fov_deg) / 2.0)


def panel_mm(monitors):
    """(width, height) in mm of the screen the camera sits on: the built-in panel (eDP*) if there is one,
    else the focused monitor, else the first. Hyprland's j/monitors gives physicalWidth/physicalHeight in mm
    (src/ipc/s1/Commands.cpp, v0.57.2), in the panel's own orientation: swapped for 90/270 degree
    transforms. Missing or silly sizes (some screens report cm, or 0) give a 16-inch 16:10 panel."""
    mons = [m for m in (monitors if isinstance(monitors, list) else []) if isinstance(m, dict)
            and not m.get("disabled")]
    pick = ([m for m in mons if str(m.get("name", "")).startswith("eDP")]
            or [m for m in mons if m.get("focused")] or mons)
    if pick:
        m = pick[0]
        try:
            w, h = float(m.get("physicalWidth") or 0), float(m.get("physicalHeight") or 0)
            if int(m.get("transform", 0) or 0) % 2 == 1:
                w, h = h, w
            if 60.0 <= h <= 1200.0 and 60.0 <= w <= 2500.0 and 0.2 <= h / w <= 5.0:
                return (w, h)
        except (TypeError, ValueError):
            pass
    return DEFAULT_PANEL_MM


def _good_faces(faces):
    return [f for f in faces or () if len(f) == 4 and f[2] > 0 and f[3] > 0]


def largest_face(faces):
    """The nearest face = the biggest box. faces: [(x, y, w, h)] in frame pixels."""
    good = _good_faces(faces)
    return max(good, key=lambda f: f[2] * f[3]) if good else None


def presence_of(faces, frame_w):
    """(faces seen, main user present) for the privacy screen. The main user is the largest face when its
    centre is in the middle MAIN_BAND of the frame across (someone at the edge of the picture is not the
    person at the keyboard). Height is not checked: tall and short people sit at different heights."""
    good = _good_faces(faces)
    big = largest_face(good)
    if big is None or frame_w <= 0:
        return len(good), False
    cx = (big[0] + big[2] / 2.0) / float(frame_w)
    return len(good), abs(cx - 0.5) <= MAIN_BAND / 2.0


def clamp_view(v):
    x, y, z = v
    return (max(-3.0, min(3.0, x)), max(-3.0, min(3.0, y)), max(0.3, min(8.0, z)))


def eye_position(face, frame_w, frame_h, fov_deg, screen_h_mm, face_width_cm=FACE_WIDTH_CM, mirror=False):
    """Viewer's eye point from one face box, in screen heights from the screen centre (x right, y up,
    z toward the viewer). The camera sits at the top centre of the screen looking straight out of it.

      depth   z = f * face_width / box_width          (pinhole: size falls as 1/distance)
      sideways x = -(cx - W/2) / f * z               (the camera faces the viewer, so its picture is the
                                                      viewer's mirror image: their right is picture-left)
      height  y = -(cy - H/2) / f * z + H_screen / 2  (picture y runs down; camera is half a screen above
                                                      the centre)
    mirror=True for cameras whose driver already flips the picture."""
    x, y, w, _h = face
    f = focal_px(frame_w, fov_deg)
    z_cm = f * face_width_cm / float(w)
    cx = x + w / 2.0
    cy = y + EYE_LINE * _h
    side = (cx - frame_w / 2.0) / f * z_cm
    x_cm = side if mirror else -side
    y_cm = -(cy - frame_h / 2.0) / f * z_cm
    sh_cm = screen_h_mm / 10.0
    return clamp_view((x_cm / sh_cm, y_cm / sh_cm + 0.5, z_cm / sh_cm))


# ---------------------------------------------------------------- one-euro filter (pure)

class LowPass:
    def __init__(self):
        self.y = None

    def __call__(self, x, alpha):
        self.y = x if self.y is None else self.y + alpha * (x - self.y)
        return self.y


def _alpha(cutoff, dt):
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class OneEuro:
    """Speed-adaptive low-pass: a low cutoff when the value is still (no jitter), rising with speed
    (little lag). cutoff = min_cutoff + beta * |smoothed speed|. Timestamps in seconds."""

    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.x = LowPass()
        self.dx = LowPass()
        self.t = None

    def __call__(self, value, t):
        if self.t is None:
            self.t = t
            self.dx(0.0, 1.0)
            return self.x(value, 1.0)
        dt = t - self.t
        if dt <= 0:
            dt = 1e-3
        self.t = t
        speed = (value - self.x.y) / dt
        edx = self.dx(speed, _alpha(self.d_cutoff, dt))
        return self.x(value, _alpha(self.min_cutoff + self.beta * abs(edx), dt))


# Per axis (x, y, z). x/y: steady to ~1 mm when still, follows a head turn within ~2 frames.
# z (from the face box width) jitters more, so a lower base cutoff.
FILTER_PARAMS = ((0.8, 2.0, 1.0), (0.8, 2.0, 1.0), (0.5, 0.8, 1.0))


# ---------------------------------------------------------------- messages (pure)

def _num_text(v):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def format_message(view, track):
    """ "x y z track\\n" with at most 4 decimals; the stop message is exactly STOP_MESSAGE."""
    x, y, z = view
    return "%s %s %s %d\n" % (_num_text(x), _num_text(y), _num_text(z), 1 if track else 0)


def parse_message(data):
    """Desk side: bytes or str -> (x, y, z, track) or None. Strict: 4 fields, finite numbers, track 0/1,
    at most 64 bytes; values clamped to the ranges the tracker can send."""
    if isinstance(data, bytes):
        if len(data) > 64:
            return None
        try:
            data = data.decode("ascii")
        except UnicodeDecodeError:
            return None
    if not isinstance(data, str) or len(data) > 64:
        return None
    parts = data.split()
    if len(parts) != 4 or parts[3] not in ("0", "1"):
        return None
    try:
        x, y, z = (float(p) for p in parts[:3])
    except ValueError:
        return None
    if not all(math.isfinite(v) for v in (x, y, z)):
        return None
    x, y, z = clamp_view((x, y, z))
    return (x, y, z, 1.0 if parts[3] == "1" else 0.0)


def _dist(a, b):
    """How far apart two views are for the send rules: the largest axis change, z counted a quarter."""
    dx, dy, dz = (abs(p - q) for p, q in zip(a, b))
    return max(dx, dy, dz * 0.25)


def _smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------- tracker (pure)

class Tracker:
    """Faces in, messages out. Call frame() once per detector run (with an empty list when no face was
    found). Holds the last position for LOST_AFTER s, then eases back to DEFAULT_VIEW over EASE_TIME s
    and sends track 0. Sends at most MAX_SEND_HZ times a second and only on a real change."""

    def __init__(self, fov=DEFAULT_FOV, screen_h_mm=DEFAULT_PANEL_MM[1], mirror=False,
                 face_width_cm=FACE_WIDTH_CM, now=0.0):
        self.fov, self.screen_h_mm, self.mirror, self.face_width_cm = fov, screen_h_mm, mirror, face_width_cm
        self.filters = [OneEuro(*p) for p in FILTER_PARAMS]
        self.mode = "idle"           # idle | live | easing
        self.view = DEFAULT_VIEW
        self.last_face = None        # time of the last face
        self.started = now
        self.ease_from = DEFAULT_VIEW
        self.ease_t0 = 0.0
        self.sent = None             # last message text sent
        self.sent_view = None
        self.sent_t = None
        self.anchor = None           # still/moving test (see START_EPS)
        self.anchor_t = now
        self.slow = None             # slower average of the view for that test
        self.slow_t = now

    def fps(self, now):
        if self.mode != "idle":
            return FPS_FACE
        since = now - (self.last_face if self.last_face is not None else self.started)
        return FPS_SEARCH if since >= SEARCH_AFTER else FPS_FACE

    def frame(self, faces, frame_w, frame_h, now):
        """Returns the message to send now, or None."""
        face = largest_face(faces)
        if face is not None:
            raw = eye_position(face, frame_w, frame_h, self.fov, self.screen_h_mm, self.face_width_cm,
                               self.mirror)
            if self.mode != "live":
                # (Re)acquired: start the filters from what is on screen now, so the picture turns
                # smoothly toward the viewer instead of jumping.
                for i, flt in enumerate(self.filters):
                    flt.reset()
                    flt(self.view[i], now - 1.0 / FPS_FACE)
                self.mode = "live"
            self.view = tuple(flt(raw[i], now) for i, flt in enumerate(self.filters))
            self.last_face = now
            return self._maybe_send(self.view, True, now)
        if self.mode == "live" and now - self.last_face >= LOST_AFTER:
            self.mode, self.ease_from, self.ease_t0 = "easing", self.view, now
        if self.mode == "easing":
            k = _smoothstep((now - self.ease_t0) / EASE_TIME)
            self.view = tuple(a + (b - a) * k for a, b in zip(self.ease_from, DEFAULT_VIEW))
            if k >= 1.0:
                self.mode, self.view = "idle", DEFAULT_VIEW
                return self._maybe_send(DEFAULT_VIEW, False, now)
            return self._maybe_send(self.view, True, now)
        return None

    def _maybe_send(self, view, track, now):
        msg = format_message(view, track)
        if not track:
            # The "no tracking" message is never rate-limited (it is sent once and must arrive).
            if self.sent == STOP_MESSAGE or (self.sent is None and msg == STOP_MESSAGE):
                return None
            return self._sent(msg, view, now)
        # Still or moving (see START_EPS): a slower average of the view must leave a START_EPS ball.
        if self.slow is None:
            self.slow = view
        else:
            a = max(1e-3, now - self.slow_t)
            a = a / (SLOW_TAU + a)
            self.slow = tuple(p + a * (q - p) for p, q in zip(self.slow, view))
        self.slow_t = now
        if self.anchor is None or _dist(self.slow, self.anchor) >= START_EPS:
            self.anchor, self.anchor_t = self.slow, now
        still = now - self.anchor_t >= STILL_AFTER
        if self.sent_t is not None and now - self.sent_t < 1.0 / MAX_SEND_HZ - 1e-9:
            return None
        if self.sent_view is not None and self.sent != STOP_MESSAGE:
            if (_dist(self.slow, self.sent_view) < START_EPS) if still else (_dist(view, self.sent_view) < MOVE_EPS):
                return None
        return self._sent(msg, view, now)

    def _sent(self, msg, view, now):
        self.sent, self.sent_view, self.sent_t = msg, view, now
        return msg

    def current(self):
        """The message for what is on screen now (for repeating it to a desk that restarted)."""
        return self.sent if self.sent is not None else STOP_MESSAGE

    def stop(self):
        """Message for stopping (always STOP_MESSAGE); resets to the idle, straight-on state."""
        self.mode, self.view = "idle", DEFAULT_VIEW
        for flt in self.filters:
            flt.reset()
        self.sent, self.sent_view, self.sent_t = STOP_MESSAGE, DEFAULT_VIEW, None
        self.anchor = self.slow = None
        return STOP_MESSAGE


class RateGate:
    """Which camera frames go to the detector: one every 1/fps seconds, the rest are dropped before any
    conversion. Runs in GStreamer's streaming thread (only floats are shared)."""

    def __init__(self, fps=FPS_FACE):
        self.interval = 1.0 / fps
        self.last = None

    def set_fps(self, fps):
        self.interval = 1.0 / fps

    def allow(self, now):
        if self.last is not None and now - self.last < self.interval - 0.004:
            return False
        self.last = now
        return True


# ---------------------------------------------------------------- run conditions (pure)

class Conditions:
    """What is going on (game, lock, screen power, covered, desk) and what the camera is wanted for, and from
    that: may the camera run, and for which feature.

      wallpaper: blocked by any of NAMES (it shows only on a visible desktop with the desk listening).
      privacy:   blocked by locked and screen_off, and by game unless privacy_in_games. Never by covered or
                 no_desk: it guards whatever is on the screen, windows included.

    The camera runs while users() is not empty. blocked() names the reason when it is empty, in NAMES order
    (what the bar tooltip names first); "off" when no feature is wanted at all."""

    NAMES = ("game", "locked", "screen_off", "covered", "no_desk")
    PRIVACY_BLOCKERS = ("game", "locked", "screen_off")

    def __init__(self, wallpaper=True, privacy=False, privacy_in_games=False):
        for n in self.NAMES:
            setattr(self, n, False)
        self.wallpaper_wanted = bool(wallpaper)
        self.privacy_wanted = bool(privacy)
        self.privacy_in_games = bool(privacy_in_games)

    def configure(self, wallpaper=None, privacy=None, privacy_in_games=None):
        """Which features want the camera (from the look). Returns True if anything changed."""
        changed = False
        for name, value in (("wallpaper_wanted", wallpaper), ("privacy_wanted", privacy),
                            ("privacy_in_games", privacy_in_games)):
            if value is not None and getattr(self, name) != bool(value):
                setattr(self, name, bool(value))
                changed = True
        return changed

    def update(self, **kw):
        changed = False
        for k, v in kw.items():
            if k not in self.NAMES:
                raise KeyError(k)
            if getattr(self, k) != bool(v):
                setattr(self, k, bool(v))
                changed = True
        return changed

    def _first(self, names):
        for n in self.NAMES:
            if n in names and getattr(self, n):
                return n
        return None

    def wallpaper_blocked(self):
        """None if the wallpaper may use the camera now, else why not ("off" = not wanted)."""
        if not self.wallpaper_wanted:
            return "off"
        return self._first(self.NAMES)

    def privacy_blocked(self):
        """None if the privacy screen may use the camera now, else why not ("off" = not wanted)."""
        if not self.privacy_wanted:
            return "off"
        names = self.PRIVACY_BLOCKERS if not self.privacy_in_games else ("locked", "screen_off")
        return self._first(names)

    def users(self):
        """The features that may use the camera right now: a tuple out of (WALLPAPER, PRIVACY)."""
        out = []
        if self.wallpaper_blocked() is None:
            out.append(WALLPAPER)
        if self.privacy_blocked() is None:
            out.append(PRIVACY)
        return tuple(out)

    def blocked(self):
        """None if the camera may run, else the reason it may not (first in NAMES order; "off" if nothing
        wants it)."""
        if self.users():
            return None
        reasons = [r for r in (self.wallpaper_blocked(), self.privacy_blocked()) if r != "off"]
        if not reasons:
            return "off"
        return min(reasons, key=self.NAMES.index)

    def needs_polling(self):
        """Lock, screen power and the desk's socket have no event: re-check them on a slow timer while they
        block. (The desk only matters to the wallpaper.)"""
        return self.locked or self.screen_off or (self.no_desk and self.wallpaper_wanted)


def screen_off(monitors):
    """True if every enabled monitor has its power off (dpmsStatus false)."""
    mons = [m for m in (monitors if isinstance(monitors, list) else []) if isinstance(m, dict)
            and not m.get("disabled")]
    return bool(mons) and all(m.get("dpmsStatus") is False for m in mons)


def parse_locked(text):
    try:
        return json.loads(text or "{}").get("locked") is True
    except (ValueError, AttributeError):
        return False


# ---------------------------------------------------------------- camera device, errors, face messages

def pick_device(setting="auto", sys_root=""):
    """The capture node to open: the setting if it is a /dev/videoN path, else the lowest-numbered main
    capture node (index 0) that is not an infrared camera, from /sys/class/video4linux."""
    if setting != "auto" and _DEVICE.match(setting or ""):
        return setting
    base = sys_root + "/sys/class/video4linux"
    found = []
    try:
        names = os.listdir(base)
    except OSError:
        return None
    for n in names:
        m = re.match(r"^video([0-9]{1,3})$", n)
        if not m:
            continue

        def read(f, n=n):
            try:
                with open(os.path.join(base, n, f), encoding="utf-8", errors="replace") as fh:
                    return fh.read(256).strip()
            except OSError:
                return ""
        if read("index") not in ("", "0"):
            continue                    # metadata node of the same camera
        infrared = bool(re.search(r"\b(ir|infrared)\b", read("name").lower()))
        found.append((infrared, int(m.group(1))))
    if not found:
        return None
    return "/dev/video%d" % sorted(found)[0][1]


def classify_error(domain, code, message="", debug=""):
    """GStreamer error -> 'missing' | 'busy' | 'denied' | 'format' | 'failed'.
    Resource error codes from GstResourceError: NOT_FOUND 3, BUSY 4, OPEN_READ 5, OPEN_READ_WRITE 7,
    NOT_AUTHORIZED 15."""
    text = "%s %s" % (message or "", debug or "")
    if "not-negotiated" in text or "not negotiated" in text.lower():
        return "format"
    if domain == "gst-resource-error-quark":
        if code == 3:
            return "missing"
        if code == 4:
            return "busy"
        if code == 15 or "Permission denied" in text:
            return "denied"
        if code in (5, 7) and ("No such" in text or "Cannot identify" in text):
            return "missing"
    if "busy" in text.lower():
        return "busy"
    return "failed"


ERROR_TEXT = {
    "missing": "no camera found",
    "busy": "the camera is in use by another program",
    "denied": "no permission to use the camera",
    "format": "the camera offers no picture format the detector can use",
    "failed": "the camera stopped working",
    "plugin": "the face detector is missing (install gst-plugin-opencv)",
    "cascade": "no face detector file found (install opencv)",
}

_FACE_TEXT = re.compile(r"x=\(uint\)(\d+), *y=\(uint\)(\d+), *width=\(uint\)(\d+), *height=\(uint\)(\d+)")


def parse_faces_text(text):
    """Faces from a facedetect message printed with gst_structure_to_string (fallback when PyGObject
    cannot hand over the GstValueList): [(x, y, w, h)]."""
    flat = (text or "").replace("\\", "")
    return [tuple(int(v) for v in m) for m in _FACE_TEXT.findall(flat)]


# ---------------------------------------------------------------- outputs: socket, state file, bar

def runtime_dir(environ=None):
    env = os.environ if environ is None else environ
    return env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()


def socket_path(environ=None):
    return os.path.join(runtime_dir(environ), SOCKET_NAME)


def state_path(environ=None):
    return os.path.join(runtime_dir(environ), STATE_NAME)


class Sender:
    """Sends viewer messages to the desk's socket. Never blocks, never raises: if nobody listens the
    message is simply dropped (the desk starts at track 0 anyway)."""

    def __init__(self, path):
        self.path = path
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | getattr(socket, "SOCK_CLOEXEC", 0))
        self.sock.setblocking(False)
        self.reached = None          # identity of the desk socket that got our last message

    def _inode(self):
        try:
            st = os.stat(self.path)
            return (st.st_dev, st.st_ino, st.st_ctime_ns)     # a re-made socket file differs here
        except OSError:
            return None

    def send(self, msg):
        if self.sock is None or not msg:
            return False
        try:
            self.sock.sendto(msg.encode("ascii"), self.path)
        except OSError:
            return False
        self.reached = self._inode()
        return True

    def rebound(self):
        """True if a (new) desk socket exists that has not had our latest message: the desk rebinds on
        every look change, and a still viewer sends nothing new. One stat() per detector run (~2 us)."""
        ino = self._inode()
        return ino is not None and ino != self.reached

    def desk_listening(self):
        """True if a desk has the socket bound right now (a tracking wallpaper is showing). Connects a
        throw-away datagram socket: nothing is sent, so the desk does not even wake up. ~10 us."""
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | getattr(socket, "SOCK_CLOEXEC", 0))
        try:
            probe.connect(self.path)
            return True
        except OSError:
            return False
        finally:
            probe.close()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None


class Listener:
    """Desk side: binds the gaze socket (only the owner can write to it: XDG_RUNTIME_DIR is 0700 and the
    socket is 0600). Add fileno() to the GLib main loop; read_latest() drains what is waiting and returns
    the newest valid (x, y, z, track), or None. close() unbinds and removes the socket file."""

    MAX_DRAIN = 64

    def __init__(self, path):
        self.path = path
        try:
            os.unlink(path)              # a stale socket from a crashed desk
        except FileNotFoundError:
            pass
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | getattr(socket, "SOCK_CLOEXEC", 0))
        self.sock.setblocking(False)
        old = os.umask(0o177)
        try:
            self.sock.bind(path)
        finally:
            os.umask(old)

    def fileno(self):
        return self.sock.fileno()

    def read_latest(self):
        latest = None
        for _ in range(self.MAX_DRAIN):
            try:
                data = self.sock.recv(128)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            msg = parse_message(data)
            if msg is not None:
                latest = msg
        return latest

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
            try:
                os.unlink(self.path)
            except OSError:
                pass


def write_state(path, camera_on, reason="", uses=()):
    """$XDG_RUNTIME_DIR/yutu-gaze.state (memory only): {"camera": "on"|"off", "reason": ..., "pid": N,
    "uses": [WALLPAPER and/or PRIVACY while on]}. Written only when it changes; read by `moonmirror gaze --bar`."""
    data = {"camera": "on" if camera_on else "off", "reason": reason, "pid": os.getpid() if camera_on else 0,
            "uses": [u for u in uses if u in (WALLPAPER, PRIVACY)] if camera_on else []}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def read_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("camera") in ("on", "off"):
            if data["camera"] == "on" and not (isinstance(data.get("pid"), int) and data["pid"] > 0
                                               and _pid_alive(data["pid"])):
                return {"camera": "off", "reason": "stopped", "pid": 0}
            return data
    except (OSError, ValueError):
        pass
    return {"camera": "off", "reason": "", "pid": 0}


EYE = "◉"       # fisheye: an eye-like dot, in Noto/Sarasa, not an emoji


USE_TEXT = {
    (WALLPAPER,): "Camera on: the wallpaper follows where you sit.",
    (PRIVACY,): "Camera on: the privacy screen counts faces.",
    (WALLPAPER, PRIVACY): "Camera on: the wallpaper follows where you sit and the privacy screen counts faces.",
}


def bar_status(path):
    """Waybar custom/gaze: an eye while the camera is in use (for either feature, named in the tooltip),
    nothing (module hidden) otherwise. The click turns both camera features off (switch_off)."""
    st = read_state(path)
    if st["camera"] == "on":
        uses = st.get("uses")
        uses = tuple(u for u in (WALLPAPER, PRIVACY) if isinstance(uses, list) and u in uses)
        return {"text": EYE, "class": "on", "alt": "on",
                "tooltip": USE_TEXT.get(uses, "Camera on.") + "\n"
                           "Nothing is recorded or sent anywhere. Click to switch off."}
    return {"text": "", "class": "off", "alt": "off", "tooltip": ""}


def notify_bar(proc_root="/proc", sig=None, kill=os.kill):
    """Tell waybar to re-read custom/gaze (SIGRTMIN+BAR_SIGNAL to our own waybar processes); no
    subprocess, no polling on waybar's side. Returns how many processes were told."""
    if sig is None:
        if not hasattr(signal, "SIGRTMIN"):
            return 0                # no real-time signals on this platform
        sig = signal.SIGRTMIN + BAR_SIGNAL
    sent = 0
    uid = os.getuid()
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return 0
    for e in entries:
        if not e.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, e, "comm"), encoding="utf-8") as f:
                if f.read().strip() != "waybar":
                    continue
            if os.stat(os.path.join(proc_root, e)).st_uid != uid:
                continue
            kill(int(e), sig)
            sent += 1
        except (OSError, ValueError):
            continue
    return sent


# ---------------------------------------------------------------- service (glue, testable with fakes)

class CameraError(Exception):
    def __init__(self, kind, detail=""):
        super().__init__(kind)
        self.kind, self.detail = kind, detail


class Service:
    """Opens the camera only while some feature may use it (Conditions), feeds the wallpaper's Tracker only
    while the wallpaper may use it, publishes face counts to the privacy screen only while that may use it,
    keeps the state file and the bar in step, and always sends STOP_MESSAGE to the desk when the wallpaper
    stops getting positions.

    capture_factory(on_frame, on_error) -> object with open() (raises CameraError), set_fps(fps), close().
    on_frame(faces, frame_w, frame_h, now) and on_error(kind) are called from the main loop.
    presence: a privacy.PresenceSender (or a fake), or None when the privacy screen is never used."""

    def __init__(self, cfg, capture_factory, sender, state_file, clock=time.monotonic, bar=notify_bar,
                 log=None, presence=None):
        self.cfg = cfg               # {"fov", "mirror", "screen_h_mm"}
        self.capture_factory = capture_factory
        self.sender = sender
        self.presence = presence
        self.state_file = state_file
        self.clock = clock
        self.bar = bar
        self.log = log or (lambda text: sys.stderr.write("moonmirror gaze: %s\n" % text))
        self.cond = Conditions()
        self.capture = None
        self.tracker = None          # only while the wallpaper gets positions
        self.users = ()              # features using the open camera
        self.fps = None
        self.opened_at = None
        self.last_face = None
        self.exit_code = None        # set when the service must end (camera missing/busy/broken)
        self.on_exit = None          # called once when exit_code is set (the main loop quits)
        self.unsent = False          # the last message could not be delivered: repeat it
        self.camera_on = None
        self.reason = None
        self.uses = ()
        self.desk_misses = 0
        self._set_state(False, "starting")

    # ---- state shown on the bar
    def _set_state(self, on, reason, uses=()):
        uses = tuple(uses) if on else ()
        changed = on != self.camera_on
        if changed or reason != self.reason or uses != self.uses:
            write_state(self.state_file, on, reason, uses)
            self.reason = reason
        # The eye appears/disappears only when the camera really changes; its tooltip is refreshed when the
        # features using the open camera change.
        poke = changed or (on and uses != self.uses)
        self.camera_on, self.uses = on, uses
        if poke:
            self.bar()

    # ---- conditions
    def configure(self, wallpaper=None, privacy=None, privacy_in_games=None):
        """Which features want the camera (from the look). Applies at once."""
        self.cond.configure(wallpaper, privacy, privacy_in_games)
        self.sync()

    def update(self, **kw):
        self.cond.update(**kw)
        self.sync()

    def desk_check(self, listening):
        """The wallpaper gets positions only while the desk listens (so a tracking wallpaper is really
        showing: not after the desk crashed or failed). While it gets them, two misses in a row (one
        CHECK_EVERY apart) are needed, so the desk's quick rebind on a look change does not blink it."""
        self.desk_misses = 0 if listening else self.desk_misses + 1
        self.update(no_desk=not listening and (self.tracker is None or self.desk_misses >= 2))

    def restart(self, reason="settings"):
        """New camera settings: close the camera now; the next sync() opens it again with them."""
        if self.capture is not None:
            self._close(reason)

    def sync(self):
        if self.exit_code is not None:
            return
        users = self.cond.users()
        if not users:
            why = self.cond.blocked()
            if self.capture is not None:
                self._close(why)
            else:
                self._set_state(False, why)
            return
        if self.capture is None:
            self._open(users)
            if self.capture is None:
                return
        self._use(users)

    def _open(self, users):
        cap = self.capture_factory(self.on_frame, self.on_error)
        # The eye shows before the camera opens: open() may take seconds trying formats, with the light on.
        self._set_state(True, "opening", users)
        try:
            cap.open()
        except CameraError as e:
            try:
                cap.close()
            except Exception:       # noqa: BLE001 - a half-open pipeline must never stop the exit path
                pass
            self.fail(e.kind, e.detail)
            return
        self.capture = cap
        self.fps = None
        self.opened_at = self.clock()
        self.last_face = None

    def _use(self, users):
        """The camera is open: give it to `users` (start/stop the wallpaper's positions and the privacy
        screen's face counts), then set the detector rate."""
        now = self.clock()
        if WALLPAPER in users and self.tracker is None:
            self.tracker = Tracker(self.cfg["fov"], self.cfg["screen_h_mm"], self.cfg["mirror"], now=now)
        elif WALLPAPER not in users and self.tracker is not None:
            self.sender.send(self.tracker.stop())       # the wallpaper eases back to its still pose
            self.tracker = None
            self.unsent = False
        if PRIVACY not in users and self.presence is not None:
            self.presence.close()                       # silence: the privacy screen clears by itself
        self.users = users
        self._set_state(True, "", users)
        self._retune(now)

    def _want_fps(self, now):
        if self.tracker is not None:
            return self.tracker.fps(now)
        since = now - (self.last_face if self.last_face is not None else (self.opened_at or now))
        return FPS_SEARCH if since >= SEARCH_AFTER else FPS_PRIVACY

    def _retune(self, now):
        fps = self._want_fps(now)
        if fps != self.fps and self.capture is not None:
            self.fps = fps
            self.capture.set_fps(fps)

    def _close(self, reason):
        cap, self.capture = self.capture, None
        if cap is not None:
            cap.close()
        if self.tracker is not None:
            self.sender.send(self.tracker.stop())
        else:
            self.sender.send(STOP_MESSAGE)
        self.tracker = None
        if self.presence is not None:
            self.presence.close()
        self.users = ()
        self._set_state(False, reason)

    # ---- camera callbacks
    def on_frame(self, faces, frame_w, frame_h, now=None):
        if self.capture is None or not self.users:
            return
        now = self.clock() if now is None else now
        if largest_face(faces) is not None:
            self.last_face = now
        if self.tracker is not None:
            msg = self.tracker.frame(faces, frame_w, frame_h, now)
            if msg:
                self.unsent = not self.sender.send(msg)
            elif self.unsent or self.sender.rebound():
                # Nobody got the newest position (desk restarting): repeat it, without new desk redraws
                # for anyone who already has it.
                self.unsent = not self.sender.send(self.tracker.current())
        if PRIVACY in self.users and self.presence is not None:
            count, main = presence_of(faces, frame_w)
            self.presence.update(count, main, now)
        self._retune(now)

    def on_error(self, kind, detail=""):
        self.fail(kind, detail)

    def fail(self, kind, detail=""):
        self._close(kind)
        first = self.exit_code is None
        self.exit_code = EXIT_NO_CAMERA
        if first:
            # One line, then the service ends; the unit does not restart on this exit code.
            self.log(ERROR_TEXT.get(kind, kind) + ("" if not detail else " (%s)" % detail))
            if self.on_exit is not None:
                self.on_exit()

    def stop(self, reason="stopped"):
        """Always ends with the camera closed, STOP_MESSAGE sent, the face counts silent, the state file
        'off' and the bar told."""
        if self.capture is not None:
            self._close(reason)
        else:
            self.sender.send(STOP_MESSAGE)
            if self.presence is not None:
                self.presence.close()
            self._set_state(False, reason)
        self.sender.close()


# ---------------------------------------------------------------- GStreamer capture

def find_cascade(paths=CASCADES):
    for p in paths:
        if os.path.isfile(p):
            return p
    return None


def pipeline_descriptions(device, cascade, frame_w=FRAME_W, sources=SOURCES):
    if not _DEVICE.match(device or "") and "{dev}" in "".join(sources):
        raise ValueError("bad device")
    if not re.match(r"^/[A-Za-z0-9_./-]+\.xml$", cascade or ""):
        raise ValueError("bad cascade path")
    return [s.format(dev=device) + TAIL.format(w=int(frame_w), profile=cascade) for s in sources]


def make_gst_capture(device, cascade, sources=SOURCES):
    """Factory for Service: capture_factory(on_frame, on_error) -> GstCapture. GStreamer is imported here
    so the pure parts above load without it."""
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import GLib, Gst

    if not Gst.is_initialized():
        Gst.init(None)

    class GstCapture:
        def __init__(self, on_frame, on_error):
            self.on_frame, self.on_error = on_frame, on_error
            self.pipe = None
            self.bus = None
            self.bus_handler = 0
            self.probe_pad = None
            self.probe_id = 0
            self.rate = RateGate()
            self.size = None

        # ---- open: try each source until one delivers a frame
        def open(self):
            last = "failed"
            for desc in pipeline_descriptions(device, cascade, sources=sources):
                kind = self._try(desc)
                if kind is None:
                    return
                self._teardown()
                if kind != "format":
                    raise CameraError(kind)
                last = kind
            raise CameraError(last)

        def _try(self, desc):
            try:
                self.pipe = Gst.parse_launch(desc)
            except GLib.Error as e:
                return "plugin" if "facedetect" in str(e) else "failed"
            gate = self.pipe.get_by_name("gate")
            self.probe_pad = gate.get_static_pad("sink")
            self.probe_id = self.probe_pad.add_probe(Gst.PadProbeType.BUFFER, self._probe)
            self.bus = self.pipe.get_bus()
            if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                return self._pop_error() or "failed"
            deadline = time.monotonic() + OPEN_TIMEOUT
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    return "failed"
                msg = self.bus.timed_pop_filtered(int(left * Gst.SECOND),
                                                  Gst.MessageType.ERROR | Gst.MessageType.ELEMENT)
                if msg is None:
                    return "failed"
                if msg.type == Gst.MessageType.ERROR:
                    return self._error_kind(msg)
                s = msg.get_structure()
                if s is not None and s.get_name() == "facedetect":
                    break
            self.bus.add_signal_watch()
            self.bus_handler = self.bus.connect("message", self._on_message)
            return None

        def _pop_error(self):
            msg = self.bus.timed_pop_filtered(int(0.5 * Gst.SECOND), Gst.MessageType.ERROR)
            return self._error_kind(msg) if msg is not None else None

        @staticmethod
        def _error_kind(msg):
            err, debug = msg.parse_error()
            return classify_error(GLib.quark_to_string(err.domain) if isinstance(err.domain, int)
                                  else str(err.domain), err.code, err.message, debug or "")

        def _probe(self, _pad, _info):
            # Streaming thread: drop frames between detector runs before any conversion is done.
            return Gst.PadProbeReturn.OK if self.rate.allow(time.monotonic()) else Gst.PadProbeReturn.DROP

        def set_fps(self, fps):
            self.rate.set_fps(fps)

        def _frame_size(self):
            if self.size is None:
                caps = self.pipe.get_by_name("fd").get_static_pad("sink").get_current_caps()
                if caps is not None and caps.get_size() > 0:
                    st = caps.get_structure(0)
                    ok_w, w = st.get_int("width")
                    ok_h, h = st.get_int("height")
                    if ok_w and ok_h and w > 0 and h > 0:
                        self.size = (w, h)
            return self.size

        def _on_message(self, _bus, msg):
            if self.pipe is None:
                return
            if msg.type == Gst.MessageType.ERROR:
                kind = self._error_kind(msg)
                self.on_error(kind)
                return
            if msg.type != Gst.MessageType.ELEMENT:
                return
            s = msg.get_structure()
            if s is None or s.get_name() != "facedetect":
                return
            size = self._frame_size()
            if size is None:
                return
            self.on_frame(faces_from_structure(s), size[0], size[1], time.monotonic())

        def _teardown(self):
            if self.pipe is not None:
                self.pipe.set_state(Gst.State.NULL)          # releases /dev/videoN: the camera light goes off
            if self.probe_pad is not None and self.probe_id:
                self.probe_pad.remove_probe(self.probe_id)
            if self.bus is not None:
                if self.bus_handler:
                    self.bus.disconnect(self.bus_handler)
                    self.bus.remove_signal_watch()
            self.pipe = self.bus = self.probe_pad = None
            self.bus_handler = self.probe_id = 0
            self.size = None

        def close(self):
            self._teardown()

    return GstCapture


def faces_from_structure(s):
    """facedetect message structure -> [(x, y, w, h)]. Uses the value list when PyGObject can convert it,
    else parses the structure's text form."""
    try:
        val = s.get_value("faces")
        items = getattr(val, "array", val)
        out = []
        for it in items or ():
            out.append(tuple(int(it.get_value(k)) for k in ("x", "y", "width", "height")))
        return out
    except Exception:       # noqa: BLE001 - PyGObject versions differ here; the text form always works
        return parse_faces_text(s.to_string())


# ---------------------------------------------------------------- the service main loop

def hypr_json(command):
    from . import pointerfx as PFX
    try:
        return json.loads(PFX.hypr_request(PFX.hypr_request_path(), command, timeout=1.0) or "null")
    except ValueError:
        return None


def pin_one_cpu():
    """Keep the whole process (and the OpenCV threads it will start) on one CPU: the highest-numbered one
    it may use, which on hybrid laptop chips is normally an efficiency core. Measured in the builder VM
    (emulated, 16 Dec 2026): Arch's OpenCV ignores OPENCV_FOR_THREADS_NUM and starts one busy-waiting
    worker per core; pinned, the same detector work cost 82 instead of 140-146 ms of CPU per frame and
    only one thread ran. Returns the CPU or None."""
    try:
        cpus = sorted(os.sched_getaffinity(0))
        if cpus:
            os.sched_setaffinity(0, {cpus[-1]})
            return cpus[-1]
    except (AttributeError, OSError):
        pass
    return None


def run(environ=None):
    """moonmirror gaze: the tracker service (moonmirror-gaze.service). Linux + Hyprland only."""
    env = os.environ if environ is None else environ
    # Before GStreamer/OpenCV load: one CPU, one OpenCV thread (the env var is honoured by some OpenCV
    # builds only, hence the pinning), no OpenCV log lines about the optional nose/mouth/eye cascade
    # files the plugin tries by default (two lines per camera start otherwise), no pipeline dumps.
    pin_one_cpu()
    os.environ.setdefault("OPENCV_FOR_THREADS_NUM", "1")
    os.environ.setdefault("OPENCV_LOG_LEVEL", "FATAL")
    for k in ("GST_DEBUG_DUMP_DOT_DIR", "GST_TRACERS", "GST_DEBUG_FILE"):
        os.environ.pop(k, None)

    from . import desk as D
    from . import game as G
    from . import look as L
    from . import pointerfx as PFX

    if not PFX.hypr_request_path(env) or not os.path.exists(PFX.hypr_request_path(env)):
        sys.stderr.write("moonmirror gaze: not inside the Full Moon desktop session\n")
        return 1
    look = L.load(environ=environ)
    s = settings(look)
    if not wanted(look) and not privacy_wanted(look):
        print("moonmirror gaze: nothing uses the camera (no tracking wallpaper switched on, privacy screen "
              "off); not starting it")
        return 0

    state_file = state_path(env)
    device = pick_device(s["device"])
    cascade = find_cascade()
    problem = None if device else "missing"
    problem = problem or (None if cascade else "cascade")

    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gio, GLib, Gst
    Gst.init(None)
    if problem is None and Gst.ElementFactory.find("facedetect") is None:
        problem = "plugin"
    if problem is not None:
        write_state(state_file, False, problem)
        notify_bar()
        sys.stderr.write("moonmirror gaze: %s\n" % ERROR_TEXT[problem])
        return EXIT_NO_CAMERA

    cfg = {"fov": s["fov"], "mirror": s["mirror"], "device": device,
           "screen_h_mm": panel_mm(hypr_json("j/monitors"))[1]}
    service = Service(cfg, make_gst_capture(device, cascade), Sender(socket_path(env)), state_file,
                      presence=PV.PresenceSender(PV.presence_path(env)))
    service.cond.configure(wallpaper=wanted(look), privacy=privacy_wanted(look),
                           privacy_in_games=privacy_in_games(look))
    loop = GLib.MainLoop()
    sources = []                     # GLib source ids, all removed on the way out
    watches = []                     # Gio file monitors
    hypr = {"conn": None, "cancel": Gio.Cancellable(), "cover": 0, "poll": 0, "done": False}

    def finish(code=None):
        if code is not None and service.exit_code is None:
            service.exit_code = code
        hypr["done"] = True
        loop.quit()

    service.on_exit = finish

    def want_poll():
        # Slow re-check only while the camera runs (to notice a lock) or while a lock/screen-off blocks it.
        return service.capture is not None or service.cond.needs_polling()

    def after_update():
        if service.exit_code is not None:
            finish()
        elif want_poll() and not hypr["poll"]:
            hypr["poll"] = GLib.timeout_add_seconds(int(CHECK_EVERY), poll_tick)
        elif not want_poll() and hypr["poll"]:
            GLib.source_remove(hypr["poll"])
            hypr["poll"] = 0

    def check_cover():
        hypr["cover"] = 0
        ws = hypr_json("j/activeworkspace") or {}
        clients = hypr_json("j/clients") or []
        # Tiled windows always count as covering for the wallpaper's use of the camera (privacy), whatever
        # pause_when_covered says. The privacy screen ignores this (Conditions).
        service.update(covered=D.covered_now(clients, ws.get("id"), True))
        after_update()
        return GLib.SOURCE_REMOVE

    def read_power_and_lock():
        service.update(locked=parse_locked(PFX.hypr_request(PFX.hypr_request_path(env), "j/locked", 1.0)),
                       screen_off=screen_off(hypr_json("j/monitors")))

    def poll_tick():
        read_power_and_lock()
        service.desk_check(service.sender.desk_listening())
        if service.exit_code is not None or not want_poll():
            hypr["poll"] = 0
            if service.exit_code is not None:
                finish()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def schedule_cover():
        if not hypr["cover"]:
            hypr["cover"] = GLib.timeout_add(150, check_cover)

    def on_game(*_):
        service.update(game=G.read_state(environ)["active"])
        after_update()

    def on_look(_m, _f, _o, event):
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                         Gio.FileMonitorEvent.MOVED_IN, Gio.FileMonitorEvent.RENAMED):
            return
        new = L.load(environ=environ)
        ns = settings(new)
        if not wanted(new) and not privacy_wanted(new):
            finish(0)                # nothing uses the camera any more: release everything and end
            return
        look.clear()
        look.update(new)
        # The privacy screen alone keeps running with any wallpaper; the wallpaper part follows the look.
        service.cond.configure(wallpaper=wanted(new), privacy=privacy_wanted(new),
                               privacy_in_games=privacy_in_games(new))
        # New camera settings are taken in place: exiting here raced with apply.py's "systemctl start" (sent
        # while this process was still running), which left tracking dead until the next apply.
        new_dev = pick_device(ns["device"])
        if (ns["fov"], ns["mirror"], new_dev) != (cfg["fov"], cfg["mirror"], cfg["device"]):
            if new_dev is None:
                service.fail("missing")          # ends the loop through on_exit
                return
            if new_dev != cfg["device"]:
                service.capture_factory = make_gst_capture(new_dev, cascade)
            cfg.update(fov=ns["fov"], mirror=ns["mirror"], device=new_dev)
            service.restart()
        service.sync()
        after_update()
        schedule_cover()

    def on_line(stream, result, _data):
        try:
            line, _ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        if line is None:
            finish(0)                # Hyprland went away (logout)
            return
        name = line.split(">>", 1)[0]
        if name in ("workspace", "workspacev2", "focusedmon", "focusedmonv2", "openwindow", "closewindow",
                    "movewindow", "movewindowv2", "fullscreen", "changefloatingmode", "minimized"):
            schedule_cover()
        elif name in ("monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2"):
            read_power_and_lock()
            after_update()
        stream.read_line_async(GLib.PRIORITY_LOW, hypr["cancel"], on_line, stream)

    def on_signal(*_):
        finish(0)
        return GLib.SOURCE_CONTINUE      # removed with the others on the way out

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        sources.append(GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, on_signal))
    for path, cb in ((L.look_path(environ), on_look), (G.state_path(environ), on_game)):
        m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        m.set_rate_limit(300)
        m.connect("changed", cb)
        watches.append(m)
    try:
        hypr["conn"] = Gio.SocketClient.new().connect(Gio.UnixSocketAddress.new(G.hypr_socket(env)), None)
        stream = Gio.DataInputStream.new(hypr["conn"].get_input_stream())
        stream.read_line_async(GLib.PRIORITY_LOW, hypr["cancel"], on_line, stream)
    except (GLib.Error, TypeError):
        sys.stderr.write("moonmirror gaze: cannot read the window manager's events\n")
        service.stop("no window manager events")
        return 1

    # First look at the world, then (maybe) open the camera.
    service.cond.update(game=G.read_state(environ)["active"])
    service.cond.update(locked=parse_locked(PFX.hypr_request(PFX.hypr_request_path(env), "j/locked", 1.0)),
                        screen_off=screen_off(hypr_json("j/monitors")),
                        no_desk=not service.sender.desk_listening())   # the desk may still be starting
    check_cover()
    if not hypr["done"] and service.exit_code is None:
        loop.run()

    # Way out: every source, watch, socket and the camera released; "0 0 2.2 0" sent; bar told.
    service.stop()
    for sid in sources + [hypr["cover"], hypr["poll"]]:
        if sid:
            GLib.source_remove(sid)
    for m in watches:
        m.cancel()
    hypr["cancel"].cancel()
    if hypr["conn"] is not None:
        hypr["conn"].close(None)
    return service.exit_code or 0


# ---------------------------------------------------------------- command line

def cleanup(environ=None):
    """ExecStopPost: even after a crash or SIGKILL, mark the camera off, tell the desk and the bar."""
    env = os.environ if environ is None else environ
    write_state(state_path(env), False, "stopped")
    snd = Sender(socket_path(env))
    snd.send(STOP_MESSAGE)
    snd.close()
    notify_bar()
    return 0


def switch_off(environ=None, runner=None):
    """The bar's one-click off: stop the service first (camera closed at once), then save every camera
    switch off (the tracking wallpaper's and the privacy screen's: the eye promises "camera off") and
    re-apply the look so it stays off."""
    from . import apply as A
    from . import game as G
    from . import look as L
    runner = runner or A.Runner()
    runner.run(["systemctl", "--user", "stop", UNIT])
    look = L.load(environ=environ)
    for key in L.CAMERA_SWITCHES:
        if key in L.SCHEMA:
            L.set_key(look, key, False)
    L.save(look, environ=environ)
    A.apply(look, game=G.read_state(environ)["active"], runner=runner, environ=environ)
    cleanup(environ)
    return 0


def main(argv=None):
    """moonmirror gaze [run] | --bar | status | off | cleanup"""
    argv = list(argv or [])
    cmd = argv[0] if argv else "run"
    if cmd == "run":
        return run()
    if cmd in ("--bar", "bar"):
        print(json.dumps(bar_status(state_path()), ensure_ascii=False))
        return 0
    if cmd == "status":
        st = read_state(state_path())
        print("camera %s%s" % (st["camera"], (" (%s)" % st["reason"]) if st.get("reason") else ""))
        return 0
    if cmd == "off":
        return switch_off()
    if cmd == "cleanup":
        return cleanup()
    sys.stderr.write("usage: moonmirror gaze [run] | --bar | status | off\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
