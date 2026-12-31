"""Moon Mirror desk: animated wallpapers (video, GIF, shader) and desktop widgets, as GTK 4 layer-shell
surfaces. Started by moonmirror-desk.service only when the look needs it.

Cost rules (Yutu rule: crazy looks must not cost frames or battery):
  * frames are driven by a timer at wallpaper.fps, never by the display's refresh rate;
  * everything stops (no timer, video paused) while game mode is on, and while the active workspace has a
    fullscreen window or (with pause_when_covered) any tiled window;
  * state changes arrive by inotify (look.json, game.json) and Hyprland's event socket: no polling;
  * widgets update on their own slow clocks (clock once a minute on the minute, stats every 5 s) and stop
    in game mode.

Wallpapers that look at you (gaze.py, share/shaders/README.md): while viewer tracking is switched on and the
wallpaper's shader reads u_view/u_track, the desk binds the datagram socket $XDG_RUNTIME_DIR/yutu-gaze.sock
and watches it with a GLib IO watch (no polling, no thread). A new viewer position queues ONE redraw:
bursts are coalesced and redraws are capped at TRACK_FPS, so a still viewer costs nothing. Costly 3D
shaders (those with a QUALITY switch) draw moving frames smaller (wallpaper.live_scale) at QUALITY 0 into
an offscreen buffer that is stretched to the screen, then one sharp full-size frame SETTLE_MS after the last
move; the offscreen buffer is freed again with that sharp frame. In game mode or while covered, positions
are read (so the socket never fills) but nothing is drawn; the newest one is drawn when the desktop shows.

One frame for the game menu: when a moving wallpaper stops or changes, its last picture is written once to
~/.cache/yutu/desk-frame/<id>.png (frame_path), which the menu shows as its still backdrop while this process
is not running. At most KEEP_FRAMES files are kept, and no failure there ever holds up a stop.
"""

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time

from . import game as G
from . import gaze as GZ
from . import look as L
from . import render as R
from . import sky

STILL_TIME = 8.0   # seconds into the scene shown when the wallpaper does not move
NO_VIEW = GZ.DEFAULT_VIEW + (0.0,)   # (x, y, z, track): straight on, not tracking
# Viewer-driven redraws: at most TRACK_FPS a second (the tracker may send 30; the dragon costs ~10-20 ms a
# live frame on the laptop's integrated GPU, estimated from development-computer timings), and one sharp
# frame SETTLE_MS after the last new position. Costly shaders that animate are capped at TRACK_FPS too.
TRACK_FPS = 20
SETTLE_MS = 300

SHADER_HEADER_GL = """#version 330 core
uniform float u_time;
uniform vec2 u_res;
uniform vec3 u_bg, u_c1, u_c2, u_c3;
uniform vec3 u_view;
uniform float u_track;
out vec4 o;
#line 1
"""
SHADER_HEADER_GLES = """#version 300 es
precision highp float;
uniform float u_time;
uniform vec2 u_res;
uniform vec3 u_bg, u_c1, u_c2, u_c3;
uniform vec3 u_view;
uniform float u_track;
out vec4 o;
#line 1
"""
UNIFORMS = ("u_time", "u_res", "u_bg", "u_c1", "u_c2", "u_c3", "u_view", "u_track")
VERTEX_GL = """#version 330 core
const vec2 P[3] = vec2[3](vec2(-1.0, -1.0), vec2(3.0, -1.0), vec2(-1.0, 3.0));
void main() { gl_Position = vec4(P[gl_VertexID], 0.0, 1.0); }
"""
VERTEX_GLES = VERTEX_GL.replace("#version 330 core", "#version 300 es")


def stands_still(look):
    """Does a moving wallpaper stand still now: its own switch is off, or Always light or Quality Light stops it?"""
    return not look["wallpaper"]["animate"] or bool(R.effective(look)["wallpaper"].get("paused"))


def widgets_shown(look):
    """The desktop widgets that are drawn now: none while Always light or Quality Light leaves them out."""
    return R.effective(look)["widgets"]["show"]


def share_dir():
    return os.environ.get("MOONMIRROR_SHARE") or "/usr/local/share/moonmirror"


def shader_source(look):
    wp = look["wallpaper"]
    if wp["shader_file"] and os.path.isfile(wp["shader_file"]):
        path = wp["shader_file"]
    else:
        path = os.path.join(share_dir(), "shaders", wp["shader"] + ".frag")
        if not os.path.isfile(path):
            path = os.path.join(share_dir(), "shaders", "moon-tide.frag")
    with open(path, encoding="utf-8") as f:
        return f.read(64 * 1024)


_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def _guarded(src, name):
    """True if the shader has an `#ifndef NAME` switch the desk may set (only then is it safe to define)."""
    return bool(re.search(r"^[ \t]*#[ \t]*ifndef[ \t]+%s\b" % name, _COMMENTS.sub(" ", src or ""), re.M))


def costly(src):
    """A shader with a QUALITY switch is a costly 3D scene: its moving frames are drawn smaller and cheaper."""
    return _guarded(src, "QUALITY")


def shader_defines(look, src, live=False):
    """#define lines the desk puts in front of a shader: the glow field's motion style, and QUALITY 0 for
    the moving frames of a costly shader."""
    out = []
    if _guarded(src, "GLOW_STYLE"):
        style = look["wallpaper"].get("glow_style", "still")
        out.append("#define GLOW_STYLE %d" % (L.GLOW_STYLES.index(style) if style in L.GLOW_STYLES else 0))
    if live and costly(src):
        out.append("#define QUALITY 0")
    return "".join(line + "\n" for line in out)


def compose_shader(look, src, es=False, live=False):
    """The full fragment shader text: version header + uniforms, the defines, then the file's own code
    (counted from line 1 so compiler errors point at the file's lines)."""
    header = SHADER_HEADER_GLES if es else SHADER_HEADER_GL
    head, mark, _ = header.rpartition("#line 1\n")
    return head + shader_defines(look, src, live) + mark + src


def live_size(w, h, scale):
    """Size of the offscreen buffer for a moving frame of a costly shader (None = draw full size)."""
    if scale >= 0.999:
        return None
    return max(1, int(w * scale + 0.5)), max(1, int(h * scale + 0.5))


class ViewPacer:
    """When a viewer-driven redraw may happen: at most `fps` a second. Pure (the clock is passed in), so it
    is tested without GTK. delay() says how long to wait before the next redraw; drawn() records one."""

    def __init__(self, fps=TRACK_FPS):
        self.gap = 1.0 / float(fps)
        self.last = None

    def delay(self, now):
        if self.last is None:
            return 0.0
        return max(0.0, self.last + self.gap - now)

    def drawn(self, now):
        self.last = now


def gl_int(value):
    """PyOpenGL returns a plain int, a 0-d or a 1-element array depending on version: always an int."""
    flat = getattr(value, "flat", None)
    return int(next(iter(flat))) if flat is not None else int(value)


def clock_text(look, when=None):
    """The clock widget's two lines, in the bar's 12- or 24-hour form (bar.clock_24h)."""
    hours = "%H:%M" if look["bar"]["clock_24h"] else "%I:%M %p"
    return time.strftime(hours + "\n%a %d %b", time.localtime(when))


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def covered_now(clients, workspace, pause_when_covered):
    """True if the wallpaper on `workspace` (an id) cannot be seen, so drawing it is wasted."""
    for c in clients:
        if c.get("workspace", {}).get("id") != workspace or not c.get("mapped", True) or c.get("hidden"):
            continue
        if c.get("fullscreen") not in (0, False, None):
            return True
        if pause_when_covered and not c.get("floating"):
            return True
    return False


# ---------------------------------------------------------------- the still frame for the game menu (pure)

FRAME_KINDS = ("video", "gif", "shader")
KEEP_FRAMES = 8
FRAME_MAX_PX = 1600            # longest side: plenty for a dimmed backdrop, and quick to pack
FRAME_BUDGET_S = 0.5           # the whole job; a slow start leaves out the packing, the slowest part
FRAME_PACK_S = 0.3             # so packing begins only while this much of the budget is left
FRAME_MAX_BYTES = 16 * 1024 * 1024
_FRAME_NAME = re.compile(r"^[0-9a-f]{16}\.png$")
_FRAME_TMP = re.compile(r"^\.[0-9a-f]{16}\.[0-9]+\.tmp$")


def frame_source(wallpaper):
    """(kind, source) of a moving wallpaper; None for a still one or one without a source. The own shader file
    comes before the built-in art, as in shader_source()."""
    if not isinstance(wallpaper, dict) or wallpaper.get("kind") not in FRAME_KINDS:
        return None
    kind = wallpaper["kind"]
    source = (wallpaper.get("shader_file") or wallpaper.get("shader")) if kind == "shader" else wallpaper.get("file")
    return (kind, source) if isinstance(source, str) and source else None


def frame_id(kind, source):
    return hashlib.sha256((kind + "\n" + source).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def frames_dir(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_CACHE_HOME") or ""
    if not os.path.isabs(base):          # a relative value is ignored, as the base-directory rules say
        base = os.path.join(env.get("HOME") or "/", ".cache")
    return os.path.join(base, "yutu", "desk-frame")


def frame_path(wallpaper, environ=None):
    """Where the frame of this wallpaper goes, or None. The game menu computes the same path
    (moonterrace/model.py desk_frame_path); tests/test_desk_frame.py compares the two."""
    found = frame_source(wallpaper)
    return os.path.join(frames_dir(environ), frame_id(*found) + ".png") if found else None


def frame_due(old_look, new_look):
    """Leave a frame of `old_look` behind? new_look None = the desk stops: yes for a moving wallpaper; else only
    when the wallpaper really changes (a new accent colour restarts the drawing, but keeps the picture)."""
    old = frame_source(old_look.get("wallpaper"))
    return old is not None and (new_look is None or old != frame_source(new_look.get("wallpaper")))


def frame_size(w, h):
    """(width, height, scale) of the saved picture: the surface's shape, the longest side at most FRAME_MAX_PX;
    None for a surface with no size."""
    if w < 1 or h < 1:
        return None
    k = min(1.0, FRAME_MAX_PX / float(max(w, h)))
    return max(1, int(w * k + 0.5)), max(1, int(h * k + 0.5)), k


def save_frame(path, data):
    """Write the PNG in one move, so the menu never reads half a file, then tidy the folder. False = not written."""
    if not data or len(data) > FRAME_MAX_BYTES:
        return False
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, ".%s.%d.tmp" % (name[:16], os.getpid()))
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
    prune_frames(folder)
    return True


def prune_frames(folder, keep=KEEP_FRAMES):
    """Only the `keep` newest frames stay; pieces left by a stop that was cut short go. Other files are not
    touched. Returns the removed names."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    aged = []
    for name in names:
        if _FRAME_NAME.match(name):
            try:
                aged.append((os.lstat(os.path.join(folder, name)).st_mtime_ns, name))
            except OSError:
                pass
    old = [n for _t, n in sorted(aged, reverse=True)[keep:]] + [n for n in names if _FRAME_TMP.match(n)]
    gone = []
    for name in old:
        try:
            os.remove(os.path.join(folder, name))
            gone.append(name)
        except OSError:
            pass
    return gone


def main():
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell as LS
    except (ValueError, ImportError):
        LS = None
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    class Desk(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.yutu.MoonMirror.Desk", flags=Gio.ApplicationFlags.NON_UNIQUE)
            self.look = L.load()
            self.game = G.read_state()["active"]
            self.covered = False
            self.walls = []          # (window, kind, widget/media)
            self.unseen = {}         # video -> signal handler, until its first picture has been drawn
            self.widget_win = None
            self.widget_css = None
            self.labels = {}
            self.timers = []
            self.monitors = []
            self.cpu_prev = None
            self.hypr_conn = None
            self.cover_check = 0
            # Viewer tracking (only while a tracking wallpaper shows and gaze.enabled is on).
            self.view = NO_VIEW
            self.gaze = None          # gaze.Listener (bound datagram socket)
            self.gaze_src = 0         # GLib IO watch on it
            self.live_src = 0         # one waiting viewer-driven redraw (coalesces bursts)
            self.settle_src = 0       # the sharp frame after the viewer stops
            self.pacer = ViewPacer(TRACK_FPS)
            self.animating = False

        # ---------------- lifecycle
        def do_activate(self):
            self.hold()      # stay alive with no windows (look with widgets only, etc.)
            self.watch_files()
            self.watch_hyprland()
            self.build()
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP, self.on_reload)
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.on_quit)

        def on_quit(self, *_):
            self.keep_frame(None)
            self.teardown()
            self.quit()
            return GLib.SOURCE_REMOVE

        def on_reload(self, *_):
            new = L.load()
            self.keep_frame(new)
            self.look = new
            self.teardown()
            self.build()
            return GLib.SOURCE_CONTINUE

        # ---------------- the still frame for the game menu
        def keep_frame(self, new_look):
            """Save one picture of the wallpaper on screen when it is about to stop or change (new_look None =
            the desk stops). Once, right here: no timer, no thread; whatever fails, the stop goes on."""
            try:
                if not frame_due(self.look, new_look):
                    return
                start = time.monotonic()
                for win, kind, obj in self.walls:
                    if kind == "shader" and (obj[1]["failed"] or obj[1]["prog"] is None):
                        continue          # it shows a plain colour: no picture to keep
                    texture = self.wall_texture(win)
                    if texture is None:
                        continue
                    if time.monotonic() - start <= FRAME_BUDGET_S - FRAME_PACK_S:
                        save_frame(frame_path(self.look["wallpaper"]), texture.save_to_png_bytes().get_data())
                    return
            except Exception as e:                      # noqa: BLE001
                sys.stderr.write("moonmirror desk: no still frame: %s\n" % e)

        def wall_texture(self, win):
            """What this wallpaper window shows now, as a texture of frame_size; None when it shows nothing yet."""
            from gi.repository import Graphene     # only needed here: without it the wallpaper still runs
            child, renderer = win.get_child(), win.get_renderer()
            if child is None or renderer is None or not child.get_mapped():
                return None
            w, h = child.get_width(), child.get_height()
            size = frame_size(w, h)
            if size is None:
                return None
            snapshot = Gtk.Snapshot()
            snapshot.scale(size[2], size[2])
            Gtk.WidgetPaintable.new(child).snapshot(snapshot, w, h)
            node = snapshot.to_node()
            if node is None:
                return None
            area = Graphene.Rect()
            area.init(0, 0, size[0], size[1])
            return renderer.render_texture(node, area)

        def watch_files(self):
            self.monitors = []
            for path, cb in ((L.look_path(), self.on_look_changed), (G.state_path(), self.on_game_changed)):
                m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.set_rate_limit(300)
                m.connect("changed", cb)
                self.monitors.append(m)

        def on_look_changed(self, _m, _f, _o, event):
            if event in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                         Gio.FileMonitorEvent.MOVED_IN, Gio.FileMonitorEvent.RENAMED):
                new = L.load()
                if new != self.look:
                    self.keep_frame(new)
                    self.look = new
                    self.teardown()
                    self.build()

        def on_game_changed(self, *_):
            active = G.read_state()["active"]
            if active != self.game:
                self.game = active
                self.update_running()

        # ---------------- Hyprland events (for "covered")
        def watch_hyprland(self):
            path = G.hypr_socket()
            if not path or not os.path.exists(path):
                return
            client = Gio.SocketClient.new()
            try:
                self.hypr_conn = client.connect(Gio.UnixSocketAddress.new(path), None)
            except GLib.Error:
                return
            stream = Gio.DataInputStream.new(self.hypr_conn.get_input_stream())
            self.read_event(stream)
            self.schedule_cover_check()

        def read_event(self, stream):
            stream.read_line_async(GLib.PRIORITY_LOW, None, self.on_event, stream)

        def on_event(self, stream, result, _data):
            try:
                line, _ = stream.read_line_finish_utf8(result)
            except GLib.Error:
                return
            if line is None:
                return
            name = line.split(">>", 1)[0]
            if name in ("workspace", "workspacev2", "focusedmon", "openwindow", "closewindow", "movewindow",
                        "movewindowv2", "fullscreen", "changefloatingmode"):
                self.schedule_cover_check()
            self.read_event(stream)

        def schedule_cover_check(self):
            if self.cover_check:
                return
            self.cover_check = GLib.timeout_add(150, self.check_cover)

        def check_cover(self):
            self.cover_check = 0
            try:
                ws = json.loads(subprocess.run(["hyprctl", "activeworkspace", "-j"], capture_output=True,
                                               text=True, timeout=2).stdout or "{}")
                clients = json.loads(subprocess.run(["hyprctl", "clients", "-j"], capture_output=True,
                                                    text=True, timeout=2).stdout or "[]")
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return GLib.SOURCE_REMOVE
            covered = covered_now(clients, ws.get("id"), self.look["wallpaper"]["pause_when_covered"])
            if covered != self.covered:
                self.covered = covered
                self.update_running()
            return GLib.SOURCE_REMOVE

        # ---------------- building surfaces
        def layer(self, win, layer, anchors, namespace, exclusive=False, avoid_bars=False):
            # exclusive zone -1 ignores the bar's space (the wallpaper fills the screen); 0 lets the
            # compositor move the surface out of the bar's space (the widgets sit below the bar).
            if LS is None or not LS.is_supported():
                return
            LS.init_for_window(win)
            LS.set_namespace(win, namespace)
            LS.set_layer(win, layer)
            for edge in anchors:
                LS.set_anchor(win, edge, True)
            LS.set_keyboard_mode(win, LS.KeyboardMode.NONE)
            if avoid_bars:
                LS.set_exclusive_zone(win, 0)
            elif not exclusive:
                LS.set_exclusive_zone(win, -1)

        def build(self):
            wp = self.look["wallpaper"]
            if wp["kind"] in ("video", "gif", "shader"):
                display = Gdk.Display.get_default()
                mons = display.get_monitors()
                for i in range(mons.get_n_items()):
                    self.build_wallpaper(mons.get_item(i))
                if wp["kind"] == "shader" and GZ.wanted(self.look):
                    self.listen_gaze()
            if widgets_shown(self.look):
                self.build_widgets()
            self.update_running()

        def build_wallpaper(self, monitor):
            wp = self.look["wallpaper"]
            win = Gtk.Window(application=self)
            win.set_decorated(False)
            if LS is not None and LS.is_supported():
                self.layer(win, LS.Layer.BACKGROUND, (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT),
                           "moonmirror-wallpaper")
                LS.set_monitor(win, monitor)
            fit = {"cover": Gtk.ContentFit.COVER, "contain": Gtk.ContentFit.CONTAIN,
                   "tile": Gtk.ContentFit.FILL}[wp["fit"]]
            if wp["kind"] == "video":
                media = Gtk.MediaFile.new_for_filename(wp["file"])
                media.set_loop(True)
                media.set_muted(True)
                pic = Gtk.Picture.new_for_paintable(media)
                pic.set_content_fit(fit)
                win.set_child(pic)
                self.unseen[media] = media.connect("invalidate-contents", self.on_first_picture)
                self.walls.append((win, "video", media))
            elif wp["kind"] == "gif":
                pic = Gtk.Picture()
                pic.set_content_fit(fit)
                try:
                    anim = GdkPixbuf.PixbufAnimation.new_from_file(wp["file"])
                except GLib.Error:
                    anim = None
                win.set_child(pic)
                self.walls.append((win, "gif", [pic, anim, anim.get_iter(None) if anim else None]))
            else:
                area = Gtk.GLArea()
                area.set_auto_render(False)
                try:
                    area.set_allowed_apis(Gdk.GLAPI.GL | Gdk.GLAPI.GLES)
                except AttributeError:
                    pass
                # A still wallpaper shows the scene a few seconds in (petals, rain and fish already spread out).
                src = shader_source(self.look)
                # progs/unis: key False = the still (full quality) program, True = the moving-frame program
                # of a costly shader. fbo/rb/size: the offscreen buffer for small moving frames.
                state = {"prog": None, "vao": None, "t": STILL_TIME, "uni": {}, "failed": False, "src": src,
                         "costly": costly(src), "live": False, "progs": {}, "unis": {},
                         "fbo": None, "rb": None, "size": None, "scale_ok": True}
                area.connect("realize", self.gl_realize, state)
                area.connect("render", self.gl_render, state)
                area.connect("unrealize", self.gl_unrealize, state)
                win.set_child(area)
                self.walls.append((win, "shader", (area, state)))
            win.present()

        def gl_realize(self, area, state):
            area.make_current()
            if area.get_error() is not None:
                state["failed"] = True
                return
            from OpenGL import GL
            es = area.get_api() == Gdk.GLAPI.GLES if hasattr(area, "get_api") else False
            # The still program always; a costly shader also gets its cheaper moving-frame program (QUALITY 0).
            # Both are compiled here once (not on the first move) so moving the head never waits on a compile.
            for live in ((False, True) if state["costly"] else (False,)):
                try:
                    prog = self.link(GL, VERTEX_GLES if es else VERTEX_GL,
                                     compose_shader(self.look, state["src"], es, live))
                except RuntimeError as e:
                    sys.stderr.write("moonmirror desk: shader failed%s: %s\n" % (" (moving frames)" if live else "", e))
                    if not live:
                        state["failed"] = True
                        return
                    continue          # moving frames then use the still program
                state["progs"][live] = prog
                state["unis"][live] = {name: GL.glGetUniformLocation(prog, name) for name in UNIFORMS}
            state["prog"] = state["progs"][False]
            state["uni"] = state["unis"][False]
            state["vao"] = GL.glGenVertexArrays(1)

        def link(self, GL, vertex_src, fragment_src):
            vs = self.compile(GL, GL.GL_VERTEX_SHADER, vertex_src)
            try:
                fs = self.compile(GL, GL.GL_FRAGMENT_SHADER, fragment_src)
            except RuntimeError:
                GL.glDeleteShader(vs)
                raise
            prog = GL.glCreateProgram()
            GL.glAttachShader(prog, vs)
            GL.glAttachShader(prog, fs)
            GL.glLinkProgram(prog)
            GL.glDeleteShader(vs)
            GL.glDeleteShader(fs)
            if not GL.glGetProgramiv(prog, GL.GL_LINK_STATUS):
                log = GL.glGetProgramInfoLog(prog)
                GL.glDeleteProgram(prog)
                raise RuntimeError(log.decode() if isinstance(log, bytes) else str(log))
            return prog

        @staticmethod
        def compile(GL, kind, src):
            sh = GL.glCreateShader(kind)
            GL.glShaderSource(sh, src)
            GL.glCompileShader(sh)
            if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
                log = GL.glGetShaderInfoLog(sh)
                GL.glDeleteShader(sh)
                raise RuntimeError(log.decode() if isinstance(log, bytes) else str(log))
            return sh

        def gl_render(self, area, _ctx, state):
            from OpenGL import GL
            c = self.look["colors"]
            if state["failed"] or state["prog"] is None:
                r, g, b = rgb(c["background"])
                GL.glClearColor(r, g, b, 1.0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
                return True
            scale = area.get_scale_factor()
            w, h = area.get_width() * scale, area.get_height() * scale
            live = bool(state["live"] and state["costly"])
            small = live_size(w, h, self.look["wallpaper"]["live_scale"]) if live and state["scale_ok"] else None
            if small is None and state["fbo"] is not None:
                self.free_fbo(GL, state)          # a sharp frame: the small buffer is not needed any more
            target = None
            if small is not None:
                target = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))   # GtkGLArea's own buffer
                if not self.ensure_fbo(GL, state, small):
                    small, target = None, None
            rw, rh = small if small is not None else (w, h)
            GL.glViewport(0, 0, rw, rh)
            key = live if live in state["progs"] else False
            GL.glUseProgram(state["progs"][key])
            u = state["unis"][key]
            GL.glUniform1f(u["u_time"], state["t"])
            GL.glUniform2f(u["u_res"], float(rw), float(rh))
            for name, ckey in (("u_bg", "background"), ("u_c1", "accent"), ("u_c2", "accent2"), ("u_c3", "accent3")):
                GL.glUniform3f(u[name], *rgb(c[ckey]))
            # A location of -1 (a shader that does not use these) is ignored by GL.
            GL.glUniform3f(u["u_view"], *self.view[:3])
            GL.glUniform1f(u["u_track"], self.view[3])
            GL.glBindVertexArray(state["vao"])
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            if small is not None:
                # Stretch the small frame over the whole surface (linear filter), then hand GTK its buffer back.
                GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, state["fbo"])
                GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, target)
                GL.glBlitFramebuffer(0, 0, rw, rh, 0, 0, w, h, GL.GL_COLOR_BUFFER_BIT, GL.GL_LINEAR)
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
                GL.glViewport(0, 0, w, h)
            return True

        def ensure_fbo(self, GL, state, size):
            """An offscreen colour buffer of `size` (RGBA8 renderbuffer: 4 MB at 1280x800). Remade only when
            the size changes; freed by free_fbo() with the next sharp frame and on unrealize."""
            if state["fbo"] is not None and state["size"] == size:
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, state["fbo"])
                return True
            self.free_fbo(GL, state)
            rb = GL.glGenRenderbuffers(1)
            GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
            GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_RGBA8, size[0], size[1])
            fbo = GL.glGenFramebuffers(1)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
            GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_RENDERBUFFER, rb)
            state["fbo"], state["rb"], state["size"] = fbo, rb, size
            if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
                sys.stderr.write("moonmirror desk: no offscreen buffer; moving frames are drawn full size\n")
                self.free_fbo(GL, state)
                state["scale_ok"] = False
                return False
            return True

        @staticmethod
        def free_fbo(GL, state):
            if state.get("fbo") is not None:
                GL.glDeleteFramebuffers(1, [state["fbo"]])
                GL.glDeleteRenderbuffers(1, [state["rb"]])
            state["fbo"], state["rb"], state["size"] = None, None, None

        def gl_unrealize(self, area, state):
            area.make_current()
            if state.get("prog"):
                from OpenGL import GL
                for prog in state["progs"].values():
                    GL.glDeleteProgram(prog)
                GL.glDeleteVertexArrays(1, [state["vao"]])
                self.free_fbo(GL, state)
                state["prog"] = None
                state["progs"], state["unis"] = {}, {}

        def build_widgets(self):
            w = self.look["widgets"]
            win = Gtk.Window(application=self)
            win.set_decorated(False)
            if LS is not None and LS.is_supported():
                v, h = w["corner"].split("-")
                edges = (LS.Edge.TOP if v == "top" else LS.Edge.BOTTOM, LS.Edge.LEFT if h == "left" else LS.Edge.RIGHT)
                self.layer(win, LS.Layer.BOTTOM, edges, "moonmirror-widgets", avoid_bars=True)
                for e in edges:
                    LS.set_margin(win, e, 24)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.add_css_class("mm-widgets")
            self.labels = {}
            for name in widgets_shown(self.look):
                lab = Gtk.Label(xalign=1.0 if w["corner"].endswith("right") else 0.0)
                lab.add_css_class("mm-" + name)
                box.append(lab)
                self.labels[name] = lab
            if "note" in self.labels:
                self.labels["note"].set_text(w["note"])
                self.labels["note"].set_wrap(True)
                self.labels["note"].set_max_width_chars(28)
            win.set_child(box)
            css = Gtk.CssProvider()
            c, f, s = self.look["colors"], self.look["fonts"], w["scale"]
            css.load_from_string(
                "window { background: transparent; }"
                ".mm-widgets { background: alpha(%s, 0.55); border-radius: %dpx; padding: %dpx; color: %s; }"
                ".mm-clock { font-family: \"%s\"; font-size: %dpt; }"
                ".mm-moon { font-size: %dpt; } .mm-system, .mm-note { font-size: %dpt; color: %s; }" % (
                    c["background"][:7], int(14 * s), int(14 * s), c["text"][:7], f["title"].replace('"', ""),
                    int(34 * s), int(14 * s), int(10 * s), c["muted"][:7]))
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.widget_css = css
            self.widget_win = win
            win.present()

        # ---------------- running / paused
        def update_running(self):
            for t in self.timers:
                GLib.source_remove(t)
            self.timers = []
            self.cancel_view_redraws()
            paused = self.game or self.covered or stands_still(self.look)
            self.animating = not paused
            fps = self.look["wallpaper"]["fps"]
            for win, kind, obj in self.walls:
                if kind == "video":
                    # Paused before it ever drew: it plays up to its first picture (on_first_picture stops it).
                    if paused and obj not in self.unseen:
                        obj.pause()
                    else:
                        obj.play()
                elif kind == "gif" and obj[1] is not None:
                    if not paused:
                        self.timers.append(GLib.timeout_add(self.gif_step(obj, fps), self.gif_tick, obj, fps))
                    if not paused or obj[0].get_paintable() is None:       # paused: one still picture, never blank
                        self.gif_tick(obj, fps, first=True)
                elif kind == "shader":
                    area, state = obj
                    # Paused: one sharp frame (never blank). Moving: costly shaders draw small, cheap frames
                    # and at most TRACK_FPS of them.
                    state["live"] = not paused
                    area.queue_render()
                    if not paused:
                        rate = min(fps, TRACK_FPS) if state["costly"] else fps
                        self.timers.append(GLib.timeout_add(max(1, int(1000 / rate)), self.shader_tick, obj, rate))
            if self.widget_win is not None:
                self.widget_win.set_visible(not self.game)
                if not self.game:
                    self.tick_widgets()
                    self.timers.append(GLib.timeout_add_seconds(5, self.tick_stats))
                    self.schedule_clock()

        def on_first_picture(self, media):
            handler = self.unseen.pop(media, None)
            if handler is not None:
                media.disconnect(handler)
                if not self.animating:
                    media.pause()

        def shader_tick(self, obj, fps):
            area, state = obj
            state["t"] += self.look["wallpaper"]["speed"] / fps
            area.queue_render()
            return GLib.SOURCE_CONTINUE

        @staticmethod
        def gif_step(obj, fps):
            it = obj[2]
            delay = it.get_delay_time() if it else 100
            return max(int(1000 / fps), delay if delay > 0 else 100)

        def gif_tick(self, obj, fps, first=False):
            pic, anim, it = obj
            if it is None:
                return GLib.SOURCE_REMOVE
            if not first:
                it.advance(None)
            pic.set_paintable(Gdk.Texture.new_for_pixbuf(it.get_pixbuf()))
            return GLib.SOURCE_CONTINUE

        def schedule_clock(self):
            import time
            wait = 60 - int(time.time()) % 60
            self.timers.append(GLib.timeout_add_seconds(wait, self.clock_tick))

        def clock_tick(self):
            self.tick_widgets()
            self.schedule_clock()
            return GLib.SOURCE_REMOVE

        def tick_widgets(self):
            if "clock" in self.labels:
                self.labels["clock"].set_text(clock_text(self.look))
            if "moon" in self.labels:
                glyph, name, lit, _ = sky.moon_phase()
                self.labels["moon"].set_text("%s  %s, %d%%" % (glyph, name, round(lit * 100)))
            self.tick_stats()

        def tick_stats(self):
            if "system" not in self.labels:
                return GLib.SOURCE_CONTINUE
            try:
                cur = sky.cpu_times()
                cpu = sky.cpu_percent(self.cpu_prev, cur) if self.cpu_prev else 0.0
                self.cpu_prev = cur
                used, total = sky.memory()
                self.labels["system"].set_text("CPU %d%%   RAM %.1f / %.0f GB" % (cpu, used / 2**30, total / 2**30))
            except OSError:
                pass
            return GLib.SOURCE_CONTINUE

        # ---------------- viewer tracking (gaze.py sends "x y z track" datagrams)
        def listen_gaze(self):
            try:
                self.gaze = GZ.Listener(GZ.socket_path())
            except OSError as e:
                sys.stderr.write("moonmirror desk: cannot listen for the viewer position: %s\n" % e)
                self.gaze = None
                return
            self.gaze_src = GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.gaze.fileno(),
                                                  GLib.IOCondition.IN, self.on_gaze)

        def on_gaze(self, _fd, _cond):
            # Always drain (an unread socket would keep waking us); draw only if the desktop can be seen.
            msg = self.gaze.read_latest() if self.gaze is not None else None
            if msg is None or msg == self.view:
                return GLib.SOURCE_CONTINUE
            self.view = msg
            if self.game or self.covered or self.animating:
                # Frozen (drawn when it shows again), or the animation timer draws the new view anyway.
                return GLib.SOURCE_CONTINUE
            if not self.live_src:          # a redraw already waiting will use this newest position
                wait = self.pacer.delay(time.monotonic())
                if wait <= 0:
                    self.draw_view()
                else:
                    self.live_src = GLib.timeout_add(max(1, int(wait * 1000 + 0.5)), self.on_view_timer)
            return GLib.SOURCE_CONTINUE

        def on_view_timer(self):
            self.live_src = 0
            if not (self.game or self.covered or self.animating):
                self.draw_view()
            return GLib.SOURCE_REMOVE

        def draw_view(self):
            self.pacer.drawn(time.monotonic())
            for _w, kind, obj in self.walls:
                if kind == "shader":
                    obj[1]["live"] = True
                    obj[0].queue_render()
            if self.settle_src:
                GLib.source_remove(self.settle_src)
            self.settle_src = GLib.timeout_add(SETTLE_MS, self.on_settle)

        def on_settle(self):
            # The viewer stopped: one sharp full-size frame, then nothing until they move again.
            self.settle_src = 0
            if not self.animating:
                for _w, kind, obj in self.walls:
                    if kind == "shader":
                        obj[1]["live"] = False
                        obj[0].queue_render()
            return GLib.SOURCE_REMOVE

        def cancel_view_redraws(self):
            for name in ("live_src", "settle_src"):
                if getattr(self, name):
                    GLib.source_remove(getattr(self, name))
                    setattr(self, name, 0)

        def stop_gaze(self):
            self.cancel_view_redraws()
            if self.gaze_src:
                GLib.source_remove(self.gaze_src)
                self.gaze_src = 0
            if self.gaze is not None:
                self.gaze.close()          # also deletes the socket file
                self.gaze = None
            self.view = NO_VIEW

        def teardown(self):
            for t in self.timers:
                GLib.source_remove(t)
            self.timers = []
            self.stop_gaze()
            for win, kind, obj in self.walls:
                if kind == "video":
                    handler = self.unseen.pop(obj, None)
                    if handler is not None:
                        obj.disconnect(handler)
                    obj.pause()
                    obj.clear()
                win.destroy()
            self.walls = []
            if self.widget_win is not None:
                Gtk.StyleContext.remove_provider_for_display(Gdk.Display.get_default(), self.widget_css)
                self.widget_win.destroy()
                self.widget_win = None
            self.labels = {}

    return Desk().run([sys.argv[0]])
