"""The menu's window on Linux: a web browser already on the computer, opened full screen with no bars, with
its own separate settings folder so it never mixes with the person's normal browsing.

"Hide" closes that window (the service stays, it is tiny); "show" opens it again. The browser's program name is
a technical name the computer needs; nothing here is shown to the person.

NOT YET RUN ON LINUX (written on the Mac, 22 Dec 2026). The first run in the Yutu test machine checks it.
"""

import os
import shutil
import subprocess
import sys
import threading

FIREFOX_LIKE = ("firefox", "firefox-esr", "librewolf")
CHROMIUM_LIKE = ("chromium", "chromium-browser")

# A fresh settings folder would otherwise greet the person with welcome pages, ask to be the default browser,
# offer to save the Wi-Fi password typed into the menu, and talk to its maker's servers. None of that belongs
# in a game menu that only ever loads a page from this computer.
FIREFOX_PREFS = (
    ("browser.shell.checkDefaultBrowser", False), ("browser.aboutwelcome.enabled", False),
    ("browser.startup.homepage_override.mstone", "ignore"), ("startup.homepage_welcome_url", ""),
    ("startup.homepage_welcome_url.additional", ""), ("browser.startup.page", 0), ("browser.newtabpage.enabled", False),
    ("browser.sessionstore.resume_from_crash", False), ("browser.sessionstore.max_resumed_crashes", 0),
    ("browser.tabs.warnOnClose", False), ("browser.translations.automaticallyPopup", False),
    ("signon.rememberSignons", False), ("browser.formfill.enable", False),
    ("media.autoplay.default", 0), ("media.autoplay.blocking_policy", 0),
    ("datareporting.policy.dataSubmissionEnabled", False), ("datareporting.healthreport.uploadEnabled", False),
    ("toolkit.telemetry.enabled", False), ("toolkit.telemetry.unified", False), ("toolkit.telemetry.reportingpolicy.firstRun", False),
    ("app.shield.optoutstudies.enabled", False), ("app.normandy.enabled", False), ("browser.discovery.enabled", False),
    ("browser.safebrowsing.malware.enabled", False), ("browser.safebrowsing.phishing.enabled", False),
    ("browser.safebrowsing.downloads.enabled", False), ("extensions.update.enabled", False),
    ("network.captive-portal-service.enabled", False), ("network.connectivity-service.enabled", False),
    ("network.prefetch-next", False), ("network.dns.disablePrefetch", True), ("browser.region.update.enabled", False),
    ("browser.search.update", False), ("full-screen-api.warning.timeout", 0),
)


def prefs_text(prefs=FIREFOX_PREFS):
    lines = []
    for name, value in prefs:
        shown = "true" if value is True else "false" if value is False else str(value) if isinstance(value, int) else '"%s"' % value
        lines.append('user_pref("%s", %s);' % (name, shown))
    return "\n".join(lines) + "\n"


def find_browser(environ=None, which=shutil.which):
    env = os.environ if environ is None else environ
    wanted = env.get("YUTU_MENU_BROWSER")
    if wanted and which(wanted):
        return wanted
    for name in FIREFOX_LIKE + CHROMIUM_LIKE:
        if which(name):
            return name
    return None


# Video played by the graphics hardware. Off unless YUTU_MENU_HWVIDEO=1: on some Linux graphics drivers it shows a
# black picture or crashes the browser, so it has to be tried on each computer first.
HWVIDEO_PREFS = (("media.ffmpeg.vaapi.enabled", True), ("media.hardware-video-decoding.force-enabled", True))


def browser_argv(browser, url, profile, hwvideo=False):
    name = os.path.basename(browser)
    if name in CHROMIUM_LIKE or "chrom" in name:
        extra = ["--enable-features=AcceleratedVideoDecodeLinuxGL"] if hwvideo else []
        return [browser, "--kiosk", *extra, "--user-data-dir=" + profile, "--class=yutu-menu", "--no-first-run",
                "--no-default-browser-check", "--disable-features=Translate", "--password-store=basic", url]
    return [browser, "--kiosk", "--new-instance", "--profile", profile, "--name", "yutu-menu", "--class", "yutu-menu", url]


class Shell:
    def __init__(self, url, environ=None, browser=None, which=shutil.which):
        self.url = url
        self.env = dict(os.environ if environ is None else environ)
        home = self.env.get("HOME") or os.path.expanduser("~")
        data = self.env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
        self.profile = os.path.join(data, "yutu-menu", "browser")
        self.browser = browser or find_browser(self.env, which)
        self.child = None
        self.lock = threading.Lock()
        self.timer = None

    def visible(self):
        return self.child is not None and self.child.poll() is None

    def show(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.visible():
                return True
            if not self.browser:
                return False
            try:
                os.makedirs(self.profile, mode=0o700, exist_ok=True)
                if os.path.basename(self.browser) not in CHROMIUM_LIKE:
                    with open(os.path.join(self.profile, "user.js"), "w", encoding="utf-8") as fh:
                        fh.write(prefs_text(FIREFOX_PREFS + (HWVIDEO_PREFS if self.env.get("YUTU_MENU_HWVIDEO") == "1" else ())))
                self.child = subprocess.Popen(browser_argv(self.browser, self.url, self.profile, self.env.get("YUTU_MENU_HWVIDEO") == "1"), stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                self.child = None
                return False
            return True

    def hide(self):
        with self.lock:
            child, self.child = self.child, None
        if child is None or child.poll() is not None:
            return True
        try:
            child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
        except OSError:
            pass
        return True

    def hide_later(self, delay):
        """Step aside a moment from now (after the answer to the page is on its way)."""
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(max(0.0, float(delay)), self.hide)
            self.timer.daemon = True
            self.timer.start()

    def toggle(self):
        return self.hide() if self.visible() else self.show()


# ------------------------------------------------------------------------- the red menu trial's own window

FALLBACK_ARGV = ("yutu-terrace", "show")            # the built-in menu
FALLBACK_ENV = "YUTU_TERRACE_BUILTIN"                # tells yutu-terrace not to hand over to this menu again


class WebviewShell:
    """Like Shell, but the window is webview.py in its own process (Yutu's web view, no browser). When that process
    ends with webview.FAILED (no web view, page not loaded in time, too slow, a game running, the web part died) and
    the menu did not close it itself, the built-in menu opens instead: the person never sees an error page."""

    def __init__(self, url, environ=None, spawn=subprocess.Popen, which=shutil.which, python=None):
        self.url = url
        self.env = dict(os.environ if environ is None else environ)
        self.spawn, self.which = spawn, which
        self.python = python or sys.executable
        self.browser = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webview.py")
        self.child = None
        self.closing = None
        self.fallbacks = 0
        self.lock = threading.Lock()
        self.timer = None

    def argv(self):
        return [self.python, "-I", self.browser, self.url]

    def visible(self):
        return self.child is not None and self.child.poll() is None

    def show(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.visible():
                return True
            try:
                child = self.spawn(self.argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True, env=self.env)
            except OSError:
                self.child = None
                return self.fall_back()
            self.child = child
        watcher = threading.Thread(target=self._watch, args=(child,), name="red-menu-window", daemon=True)
        watcher.start()
        return True

    def _watch(self, child):
        code = child.wait()
        with self.lock:
            closed_by_us = self.closing is child
            if self.child is child:
                self.child = None
        if code == FAILED_CODE and not closed_by_us:
            self.fall_back()

    def fall_back(self):
        """Open the built-in menu. True when it could be started."""
        program = self.which(FALLBACK_ARGV[0])
        if not program:
            return False
        env = dict(self.env)
        env[FALLBACK_ENV] = "1"
        try:
            self.spawn([program] + list(FALLBACK_ARGV[1:]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        except OSError:
            return False
        self.fallbacks += 1
        return True

    def hide(self):
        with self.lock:
            child, self.child = self.child, None
            self.closing = child
        if child is None or child.poll() is not None:
            return True
        try:
            child.terminate()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
        except OSError:
            pass
        return True

    def hide_later(self, delay):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(max(0.0, float(delay)), self.hide)
            self.timer.daemon = True
            self.timer.start()

    def toggle(self):
        return self.hide() if self.visible() else self.show()


FAILED_CODE = 3                                      # webview.FAILED (kept here so the server never loads webview.py)
