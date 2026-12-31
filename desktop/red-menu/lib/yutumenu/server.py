"""The menu's own web server. It listens on this computer only (127.0.0.1) and serves two things: the menu page
(web/) and a small set of answers and actions for it.

Who may ask:
- Only requests whose Host is this server's own address are answered (a web site cannot reach it by a made-up name).
- The page gets a random token when it is served. Every question must carry it (as a cookie; actions must also
  carry it in a header, which another web site cannot set), so a page in the person's normal browser cannot press
  the menu's buttons.
- Outside the test mode (`dev`), the page itself is handed out only to whoever shows the start key, which the
  window keeper passes once when it opens the menu.
"""

import hmac
import http.server
import json
import os
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit

from . import backup, find, prefs, shots

MAX_BODY = 64 * 1024
MAX_RECORDING = 60 * 1024 * 1024
KEPT_RECORDINGS = 8
RECORDING_KINDS = {"video": ".webm", "points": ".json"}
MAX_PICTURE = 8 * 1024 * 1024
PICTURE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp"}
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".woff2": "font/woff2", ".mp4": "video/mp4",
                ".mjs": "text/javascript; charset=utf-8", ".wasm": "application/wasm", ".task": "application/octet-stream",
                ".gz": "application/gzip"}
PAGE_POLICY = ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; media-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
               "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'")
# The speech worker alone may build functions from text (its library needs it). The page may not.
SPEECH_WORKER = "vendor/vosk/worker.js"
WORKER_POLICY = "default-src 'none'; script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'; connect-src 'self' data: blob:"
# The camera worker reads pictures; it may fetch only from this server.
VISION_WORKER = "js/vision-worker.js"
VISION_POLICY = "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'"
TOKEN_MARK = "__YUTU_TOKEN__"
FIRST_MARK = "__YUTU_FIRST__"


def same(a, b):
    return bool(a) and bool(b) and hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


class MenuServer:
    def __init__(self, system, web_dir, port=0, dev=False, demo=False, on_control=None, verbose=False):
        self.system, self.web_dir = system, os.path.realpath(web_dir)
        self.dev, self.demo, self.verbose = dev, demo, verbose
        self.on_control = on_control
        backup.attach(system)
        self.token = secrets.token_urlsafe(24)
        self.key = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.started = False
        server = self

        class Handler(_Handler):
            menu = server

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]

    def url(self, with_key=True):
        base = "http://127.0.0.1:%d/" % self.port
        return base + ("?k=" + self.key if with_key and not self.dev else "")

    def hosts(self):
        return ("127.0.0.1:%d" % self.port, "localhost:%d" % self.port)

    def serve(self):
        self.httpd.serve_forever(poll_interval=0.5)

    def stop(self):
        threading.Thread(target=self.httpd.shutdown, daemon=True).start()


class _Handler(http.server.BaseHTTPRequestHandler):
    menu = None
    server_version = "YutuMenu"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    # Headers and body go out as two writes on a kept-alive connection; with Nagle's rule on, the body waited for
    # the page's delayed acknowledgement (40 ms here, more on some systems) on every reply after the first, so the
    # ~70 files of a start-up took over a second. Small writes go out at once instead.
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args):
        if self.menu.verbose:
            http.server.BaseHTTPRequestHandler.log_message(self, fmt, *args)

    # ---- small helpers ----------------------------------------------------------------------------
    def _send(self, code, body, ctype="text/plain; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _host_ok(self):
        return (self.headers.get("Host") or "") in self.menu.hosts()

    def _cookie_token(self):
        # The browser sends every cookie of 127.0.0.1, whatever port set it. SimpleCookie gives up on the whole header
        # (silently, in newer Pythons) when any of them has a space, a quote, JSON or a non-ASCII letter in it, and the
        # menu then answered 403. Only our own cookie is looked at, so the others can be anything.
        for part in (self.headers.get("Cookie") or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "yutu":
                return value.strip().strip('"')
        return ""

    def _asked_by_page(self, need_header=False):
        token = self.menu.token
        header_ok = same(self.headers.get("X-Yutu-Token"), token)
        if need_header:
            return header_ok
        return header_ok or same(self._cookie_token(), token)

    def _file(self, path, types, cache=None, cap=None, policy=None):
        ext = os.path.splitext(path)[1].lower()
        if ext not in types:
            return self._send(404, "Not found")
        try:
            if cap is not None and os.path.getsize(path) > cap:
                return self._send(404, "Not found")
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._send(404, "Not found")
        self.send_response(200)
        self.send_header("Content-Type", types[ext])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", cache or "no-store")
        if policy:
            self.send_header("Content-Security-Policy", policy)
        if ext == ".svg":
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    # ---- GET ----------------------------------------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        menu = self.menu
        if not self._host_ok():
            return self._send(403, "This address is not open to other computers or other sites.")
        parts = urlsplit(self.path)
        path, query = parts.path, parse_qs(parts.query)
        if path in ("/", "/index.html"):
            return self._index(query)
        if path == "/lab.html":                       # the camera tracking screen: same rules as the menu
            return self._index(query, "lab.html")
        if path == "/favicon.ico":
            return self._send(204, b"")
        if path.startswith("/api/"):
            if not self._asked_by_page():
                return self._send(403, "Open the menu with the yutu-menu command.")
            if path == "/api/state":
                with menu.lock:
                    state = menu.system.state()
                return self._json(state)
            if path == "/api/status":
                return self._json(menu.system.status())
            if path == "/api/load":
                return self._json({"busy": menu.system.busy()})
            if path == "/api/wifi":
                return self._json(menu.system.wifi(rescan=query.get("rescan", ["0"])[0] == "1"))
            if path == "/api/find":
                return self._json(find.search(menu.system, query.get("q", [""])[0]))
            if path == "/api/shots":
                return self._json(shots.listing(menu.system))
            if path == "/api/shot":
                found = shots.file_for(menu.system, query.get("id", [""])[0])
                if not found:
                    return self._send(404, "Not found")
                return self._file(found, {".png": "image/png"}, cache="private, max-age=3600", cap=shots.MAX_BYTES)
            if path in ("/api/icon", "/api/cover"):
                item_id = query.get("id", [""])[0]
                found = menu.system.icon_file(item_id) if path == "/api/icon" else menu.system.cover_file(item_id)
                if not found:
                    return self._send(404, "Not found")
                return self._file(found, PICTURE_TYPES, cache="private, max-age=3600", cap=MAX_PICTURE)
            return self._send(404, "Not found")
        # the page's own files: nothing outside web/, and only the kinds the page uses
        rel = os.path.normpath(path.lstrip("/"))
        full = os.path.realpath(os.path.join(menu.web_dir, rel))
        if rel.startswith("..") or not (full == menu.web_dir or full.startswith(menu.web_dir + os.sep)) or not os.path.isfile(full):
            return self._send(404, "Not found")
        return self._file(full, STATIC_TYPES, policy={SPEECH_WORKER: WORKER_POLICY, VISION_WORKER: VISION_POLICY}.get(rel.replace(os.sep, "/")))

    def _index(self, query, name="index.html"):
        menu = self.menu
        allowed = menu.dev or same(self._cookie_token(), menu.token)
        if not allowed and same(query.get("k", [""])[0], menu.key):
            # the start key is right: hand over the cookie and reload without the key in the address
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", "yutu=%s; HttpOnly; SameSite=Strict; Path=/" % menu.token)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return None
        if not allowed:
            return self._send(403, "Open the menu with the yutu-menu command.")
        try:
            with open(os.path.join(menu.web_dir, name), encoding="utf-8") as fh:
                page = fh.read()
        except OSError:
            return self._send(500, "The menu's page is missing.")
        if not menu.demo:
            page = page.replace(TOKEN_MARK, menu.token)
        # The start-up plays once: not again each time the window comes back after a game.
        page = page.replace(FIRST_MARK, "0" if menu.started else "1")
        menu.started = True
        return self._send(200, page, "text/html; charset=utf-8", {
            "Set-Cookie": "yutu=%s; HttpOnly; SameSite=Strict; Path=/" % menu.token,
            "Content-Security-Policy": PAGE_POLICY, "X-Frame-Options": "SAMEORIGIN"})

    # ---- POST ---------------------------------------------------------------------------------------
    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None
        if length < 0 or length > MAX_BODY:
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _recordings_folder(self):
        return os.path.join(os.path.dirname(prefs.path(self.menu.system.env)), "recordings")

    def _forget_recordings(self):
        """Removes every calibration recording (camera video and hand points); says how many went and how many could not."""
        self.close_connection = True              # no body is expected, and none is read
        if not self._asked_by_page(need_header=True):
            return self._send(403, "Open the menu with the yutu-menu command.")
        folder = self._recordings_folder()
        removed = left = 0
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            names = []
        except OSError:
            return self._send(500, "Could not open the recordings folder.")
        for name in names:
            if not name.startswith("calibration-"):
                continue
            try:
                os.unlink(os.path.join(folder, name))
                removed += 1
            except FileNotFoundError:
                pass
            except OSError:
                left += 1
        return self._json({"ok": not left, "removed": removed, "left": left})

    def _record(self):
        """Keeps a calibration recording (camera or hand points) in the person's own settings folder."""
        menu = self.menu
        self.close_connection = True              # a refused body is left unread, so the line cannot be reused
        if not self._asked_by_page(need_header=True):
            return self._send(403, "Open the menu with the yutu-menu command.")
        ext = RECORDING_KINDS.get(parse_qs(urlsplit(self.path).query).get("kind", [""])[0])
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if not ext or not 0 < length <= MAX_RECORDING:
            return self._send(400, "Bad request.")
        data = self.rfile.read(length)
        folder = self._recordings_folder()
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            name = os.path.join(folder, "calibration-%s%s" % (time.strftime("%Y%m%d-%H%M%S"), ext))
            with os.fdopen(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
                fh.write(data)
            for old in sorted(n for n in os.listdir(folder) if n.startswith("calibration-"))[:-KEPT_RECORDINGS]:
                os.unlink(os.path.join(folder, old))
        except OSError:
            return self._send(500, "Could not save.")
        return self._json({"ok": True})

    def do_POST(self):
        menu = self.menu
        if not self._host_ok():
            return self._send(403, "This address is not open to other computers or other sites.")
        origin = self.headers.get("Origin")
        if origin and origin not in tuple("http://" + h for h in menu.hosts()):
            return self._send(403, "Not from the menu's own page.")
        path = urlsplit(self.path).path
        if path == "/api/record":
            return self._record()
        if path == "/api/forget-recordings":
            return self._forget_recordings()
        if path == "/api/act":
            if not self._asked_by_page(need_header=True):
                return self._send(403, "Open the menu with the yutu-menu command.")
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._send(415, "Send JSON.")
            body = self._body()
            if body is None or not isinstance(body.get("op"), str) or len(body["op"]) > 40:
                return self._send(400, "Bad request.")
            try:
                if body["op"].startswith("care-"):
                    from . import care
                    result = care.act(menu.system, body["op"], body.get("args"))
                elif body["op"] == "file-open":
                    result = find.open_file(menu.system, body.get("args"))
                elif body["op"] == "shot-take":
                    result = shots.take(menu.system, body.get("args"))
                else:
                    result = menu.system.act(body["op"], body.get("args") or {})
            except Exception as e:            # an action must never take the service down
                result = {"ok": False, "error": "Something went wrong inside the menu (%s)." % type(e).__name__}
            return self._json(result)
        if path == "/control":
            if not same(self.headers.get("X-Yutu-Key"), menu.key):
                return self._send(403, "Wrong key.")
            body = self._body() or {}
            word = body.get("do")
            if word == "ping":                        # "is a menu already running?" - always yes from a running one
                return self._json({"ok": True})
            if word not in ("show", "hide", "toggle", "quit") or not menu.on_control:
                return self._json({"ok": False})
            return self._json({"ok": bool(menu.on_control(word))})
        return self._send(404, "Not found")

