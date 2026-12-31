"""A report for "something is wrong": versions, settings and the menu's recent log, saved as one text file on
this computer. Nothing is sent anywhere; this file opens no connection at all.

Only chosen things go in (a list of what to take, not of what to leave out), and every line is then cleaned
of the person's name, home folder and anything that looks like a password or a key.

Stands alone on purpose (no imports from the rest of the menu), so the rescue screen can use it too.
"""

import json
import os
import platform
import re
import sys
import time

KEPT = 10
LOG_LINES = 200
SECRET_NAME = re.compile(r"pass|secret|token|key$|psk|cookie|auth|ssid|voicewords", re.I)
ENV_NAMES = ("XDG_SESSION_TYPE", "YUTU_MENU_HWVIDEO")
# From the camera and voice log only these kinds: never what was heard or done.
SENSE_LINE = re.compile(r"^\d\d:\d\d:\d\d (menu (error|camera|camera-off|speed|screen) |lab failed )")


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def scrub(text, env):
    home = _home(env)
    if len(home) > 1:
        text = text.replace(home, "~")
    user = env.get("USER") or os.path.basename(home)
    if len(user) > 2:
        text = re.sub(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(user), "(user)", text)
    text = re.sub(r"(?i)\b([\w-]*(?:password|passwd|secret|token|psk|cookie|api[_-]?key|authorization|key|ssid))([\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\r\n,;&}]+)",
                  r"\1\2(hidden)", text)
    text = re.sub(r"(?i)([?&]k=)[^\s&\"']+", r"\1(hidden)", text)
    text = re.sub(r"(?i)\b(firefox(-esr)?|librewolf|chromium(-browser)?)\b", "browser", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "(address)", text)
    return re.sub(r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Z])[A-Za-z0-9_-]{24,}", "(hidden)", text)


def _tail(path, lines=LOG_LINES):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 64 * 1024))
            return fh.read().decode("utf-8", "replace").splitlines()[-lines:]
    except OSError:
        return []


def _settings(path):
    try:
        with open(path, "rb") as fh:
            data = json.loads(fh.read(256 * 1024).decode("utf-8", "replace"))
        return ["%s: %s" % (k[:40], v) for k, v in sorted(data["settings"].items())
                if isinstance(v, (bool, int, str)) and len(str(v)) <= 40 and not SECRET_NAME.search(k)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def _menu_version():
    here = os.path.dirname(os.path.realpath(__file__))
    for path in (os.path.join(here, "__init__.py"), os.path.join(here, "..", "yutumenu", "__init__.py")):
        try:
            with open(path, encoding="utf-8") as fh:
                found = re.search(r'VERSION = "([^"]{1,30})"', fh.read())
            if found:
                return found.group(1)
        except OSError:
            continue
    return "unknown"


def build(env, mode=""):
    config = os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(_home(env), ".config"), "yutu-menu")
    state = os.path.join(env.get("XDG_STATE_HOME") or os.path.join(_home(env), ".local", "state"), "yutu-menu")
    try:
        with open(os.path.join(state, "safety.json"), encoding="utf-8") as fh:
            safety = json.load(fh)
        versions = ["version in use: %s" % ("previous" if safety.get("use") == "previous" else "newest"),
                    "starts not confirmed: %d" % int(safety.get("unconfirmed") or 0)]
    except (OSError, ValueError, TypeError, AttributeError):
        versions = []
    out = ["Game menu report, made %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
           "Saved on this computer only. The menu did not send it anywhere. Read it before you pass it on.",
           "", "[versions]", "menu: %s" % _menu_version(), "service language: %s" % platform.python_version(),
           "system: %s, kernel %s, %s" % ("test stand" if (mode == "mac" or sys.platform == "darwin") else "desktop", platform.release(), platform.machine())]
    out += versions
    out += ["%s=%s" % (name, str(env[name])[:40]) for name in ENV_NAMES if env.get(name)]
    out += ["", "[settings]"] + (_settings(os.path.join(config, "prefs.json")) or ["none saved"])
    out += ["", "[menu log]"] + (_tail(os.path.join(state, "menu.log")) or ["empty"])
    senses = [line for line in _tail(os.path.join(config, "senses-log.txt"), 1000) if SENSE_LINE.match(line)]
    out += ["", "[camera and microphone faults]"] + (senses[-40:] or ["none"])
    return scrub("\n".join(out) + "\n", env)


def folder(env):
    documents = os.path.join(_home(env), "Documents")
    return os.path.join(documents if os.path.isdir(documents) else _home(env), "Game menu reports")


def save(env=None, mode=""):
    """{"ok": True, "where": "~/..."} or {"ok": False, "error": words}."""
    env = dict(os.environ if env is None else env)
    where = folder(env)
    try:
        os.makedirs(where, mode=0o700, exist_ok=True)
        stem, number = "report-%s" % time.strftime("%Y%m%d-%H%M%S"), 1
        while True:
            path = os.path.join(where, "%s%s.txt" % (stem, "-%d" % number if number > 1 else ""))
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                number += 1
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(build(env, mode))
        old = sorted((n for n in os.listdir(where) if re.match(r"report-\d{8}-\d{6}(-\d+)?\.txt$", n)),
                     key=lambda n: os.path.getmtime(os.path.join(where, n)))
        for name in old[:-KEPT]:
            os.unlink(os.path.join(where, name))
    except OSError:
        return {"ok": False, "error": "The report could not be saved."}
    home = _home(env)
    return {"ok": True, "where": "~" + path[len(home):] if path.startswith(home + os.sep) else path}
