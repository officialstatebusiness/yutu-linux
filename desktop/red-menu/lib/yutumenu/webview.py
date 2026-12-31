"""The red menu's own window (Yutu trial, 28 Dec 2026): the approved web menu shown in a window of its own made with
the system's web view (WebKitGTK 6), not in a web browser.

Run as its own process by shell.WebviewShell, so closing the menu ends this process and gives back ALL of the web
part's memory (the small local server stays). Rules it keeps, each with a test in tests/test_webview.py:

- Only the menu's own page: the local server on 127.0.0.1 at one port. Every other address is refused twice, by a
  content filter WebKit applies to every load (pictures, scripts, fetches) and by the navigation check. No other site,
  no outside links (they are dropped, not opened elsewhere), no new windows.
- A private, memory-only storage area (nothing written to disk by the web view).
- Camera, microphone, location, notifications: every permission request is refused, and media capture is switched
  off in the settings, so the page cannot even ask.
- It opens only when it works: the page must finish loading within READY_S seconds and then draw at least MIN_FPS
  frames a second (measured for FPS_WINDOW_MS); otherwise, or if the web process dies, the process ends with FAILED
  and shell.WebviewShell opens the built-in menu instead. A game that is running (Moon Mirror's game state) also gives
  FAILED at once, so the built-in menu is used during games.
- A start record (times, frame rate, why it gave up) is written for the speed report: start_record_path().

NOT YET RUN ON LINUX: written on the test stand, 28 Dec 2026. The test machine checks it.
"""

import json
import os
import sys
import time

DONE, FAILED = 0, 3
APP_ID = "org.yutu.RedMenu"          # the window's class for the window manager (full screen, no gaps)
READY_S = 8.0                        # the page must have finished loading by then
MIN_FPS = 20.0                       # below this the menu is too slow on this computer
FPS_WINDOW_MS = 1500                 # how long the frame rate is measured after loading

# Web view settings by their property names. Every one is set; a name this WebKit does not know is reported, never
# ignored silently (the test machine shows which).
SETTINGS = (
    ("enable-webgl", True),                                # the 3D panels
    ("enable-media-stream", False),                        # no camera, no microphone
    ("enable-webrtc", False),
    ("enable-mediasource", True),                          # the moving background video
    ("media-playback-requires-user-gesture", False),
    ("javascript-can-open-windows-automatically", False),
    ("allow-file-access-from-file-urls", False),
    ("allow-universal-access-from-file-urls", False),
    ("enable-developer-extras", False),
    ("enable-back-forward-navigation-gestures", False),
    ("enable-page-cache", False),
    ("enable-dns-prefetching", False),
    ("enable-hyperlink-auditing", False),
)

FPS_SCRIPT = (
    "return await new Promise(function (done) {"
    " var n = 0, t0 = performance.now();"
    " function f() { n++; var t = performance.now() - t0; if (t < %d) requestAnimationFrame(f); else done(n * 1000 / t); }"
    " requestAnimationFrame(f); });" % FPS_WINDOW_MS)


def base_of(url):
    """http://127.0.0.1:PORT/ for the menu's own page; None for anything else (the window then refuses to open)."""
    if not isinstance(url, str) or not url.startswith("http://127.0.0.1:"):
        return None
    rest = url[len("http://127.0.0.1:"):]
    port = rest.split("/", 1)[0]
    if not port.isdigit() or not 0 < int(port) < 65536 or not rest.startswith(port + "/"):
        return None
    return "http://127.0.0.1:%s/" % port


def allowed(uri, base):
    """May the window load this address? Only the menu's own server, and the empty page."""
    return bool(base) and isinstance(uri, str) and (uri.startswith(base) or uri == "about:blank")


def filter_rules(base):
    """WebKit content-filter rules: block every load, then let the menu's own server through."""
    own = "^" + base.replace(".", "\\.").replace("/", "\\/")
    return [{"trigger": {"url-filter": ".*"}, "action": {"type": "block"}},
            {"trigger": {"url-filter": own}, "action": {"type": "ignore-previous-rules"}}]


def game_state_path(environ=None):
    """Moon Mirror's game state (moonmirror/game.py state_path), read here without importing Moon Mirror."""
    env = os.environ if environ is None else environ
    base = env.get("XDG_RUNTIME_DIR") or "/tmp/moonmirror-%d" % os.getuid()
    return os.path.join(base, "moonmirror", "game.json")


def game_active(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and bool(data.get("active")) and bool(data.get("holders"))


def start_record_path(environ=None):
    env = os.environ if environ is None else environ
    base = env.get("XDG_RUNTIME_DIR") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "yutu-red-menu", "start.json")


def verdict(ready_ms, fps, min_fps=MIN_FPS):
    """None when the menu may stay; else the plain reason it gives way to the built-in menu."""
    if ready_ms is None:
        return "the page did not finish loading in time"
    if fps is not None and fps < min_fps:
        return "too slow on this computer (%.0f frames a second)" % fps
    return None


def numbers_from_env(environ=None):
    """(ready seconds, lowest frame rate, fall back on failure) from YUTU_RED_MENU_*; bad values give the defaults.
    YUTU_RED_MENU_KEEP=1 keeps a slow menu open: for measuring only, never set on the image."""
    env = os.environ if environ is None else environ

    def num(name, default, low, high):
        try:
            value = float(env.get(name, default))
        except ValueError:
            return default
        return value if low <= value <= high else default

    return num("YUTU_RED_MENU_READY_S", READY_S, 1.0, 60.0), num("YUTU_RED_MENU_MIN_FPS", MIN_FPS, 0.0, 240.0), \
        env.get("YUTU_RED_MENU_KEEP") != "1"


def write_record(record, environ=None):
    path = start_record_path(environ)
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
    except OSError:
        pass


# ---------------------------------------------------------------------------------------------- the window

def main(argv=None, environ=None):
    t0 = time.monotonic()
    argv = list(sys.argv[1:] if argv is None else argv)
    env = os.environ if environ is None else environ
    record = {"pid": os.getpid(), "started": time.time(), "ready_ms": None, "fps": None, "gave_up": None, "unknown_settings": []}
    url = argv[0] if argv else ""
    base = base_of(url)
    if not base:
        record["gave_up"] = "not the menu's own address"
        write_record(record, env)
        return FAILED
    if game_active(game_state_path(env)):
        record["gave_up"] = "a game is running"
        write_record(record, env)
        return FAILED
    ready_s, min_fps, may_fail = numbers_from_env(env)
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Gio, GLib, Gtk, WebKit
    except (ImportError, ValueError) as e:
        record["gave_up"] = "no web view on this computer (%s)" % type(e).__name__
        write_record(record, env)
        return FAILED

    GLib.set_prgname(APP_ID)
    Gtk.init()
    state = {"code": DONE, "ready": False}
    loop = GLib.MainLoop()

    def finish(code, why=None):
        if why and not record["gave_up"]:
            record["gave_up"] = why
        if code == FAILED and not may_fail and record["ready_ms"] is not None:
            return                                          # measuring: keep it open
        state["code"] = code
        write_record(record, env)
        loop.quit()

    session = WebKit.NetworkSession.new_ephemeral()
    view = WebKit.WebView(network_session=session)
    settings = view.get_settings()
    for name, value in SETTINGS:
        try:
            settings.set_property(name, value)
        except TypeError:
            record["unknown_settings"].append(name)

    def on_permission(_view, request):
        request.deny()
        return True

    def on_policy(_view, decision, kind):
        if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if not allowed(uri, base):
                decision.ignore()
                return True
        return False

    def on_fps(_view, result):
        try:
            record["fps"] = round(view.call_async_javascript_function_finish(result).to_double(), 1)
        except GLib.Error:
            record["fps"] = None
        why = verdict(record["ready_ms"], record["fps"], min_fps)
        write_record(record, env)
        if why:
            finish(FAILED, why)

    def on_load(_view, event):
        if event == WebKit.LoadEvent.FINISHED and not state["ready"]:
            state["ready"] = True
            record["ready_ms"] = round((time.monotonic() - t0) * 1000)
            view.call_async_javascript_function(FPS_SCRIPT, -1, None, None, None, None, on_fps)

    view.connect("permission-request", on_permission)
    view.connect("decide-policy", on_policy)
    view.connect("load-changed", on_load)
    view.connect("load-failed", lambda *_a: finish(FAILED, "the page did not load") or False)
    view.connect("web-process-terminated", lambda *_a: finish(FAILED, "the web part stopped"))

    def too_late():
        if not state["ready"]:
            finish(FAILED, verdict(None, None))
        return False

    GLib.timeout_add(int(ready_s * 1000), too_late)

    # a game started while the menu is open (from anywhere): close, so the web part is fully gone during the game
    folder = Gio.File.new_for_path(os.path.dirname(game_state_path(env)))
    try:
        monitor = folder.monitor_directory(Gio.FileMonitorFlags.NONE, None)
        monitor.connect("changed", lambda *_a: game_active(game_state_path(env)) and finish(DONE, "a game started"))
    except GLib.Error:
        monitor = None

    window = Gtk.Window(title="Game menu")
    window.set_child(view)
    window.connect("close-request", lambda *_a: finish(DONE) or False)
    window.fullscreen()

    store_dir = os.path.join(os.path.dirname(start_record_path(env)), "filter")
    os.makedirs(store_dir, mode=0o700, exist_ok=True)
    store = WebKit.UserContentFilterStore.new(store_dir)

    def on_filter(_store, result):
        try:
            rules = store.save_finish(result)
        except GLib.Error:
            finish(FAILED, "the address filter could not be set up")
            return
        view.get_user_content_manager().add_filter(rules)
        window.present()
        view.load_uri(url)

    store.save("own-server-only", GLib.Bytes.new(json.dumps(filter_rules(base)).encode("utf-8")), None, on_filter)
    loop.run()
    window.destroy()
    del monitor
    return state["code"]


if __name__ == "__main__":
    sys.exit(main())
