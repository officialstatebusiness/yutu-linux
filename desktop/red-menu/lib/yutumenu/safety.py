#!/usr/bin/env python3
"""The safety net after updates: the way back to the previous version of the menu.

The installer keeps the version it replaces. The launcher calls gate() before it loads anything else of the
menu; gate() counts starts the page never confirmed and, after two in a row, asks the person what to do.
Nothing is moved or deleted: "going back" only records a choice in the person's own folder, so it can always
be undone.

This file stands alone on purpose (standard library only, no imports from the rest of the menu), and the
installer also puts it beside the menu as `yutu-menu-rescue`, so it still works when the menu itself does not:

  yutu-menu-rescue              the rescue screen (try again, undo an update, save files, shut down, report)
  yutu-menu-rescue --rescue     the same screen (also: yutu-menu rescue)
  yutu-menu-rescue --save       copy game saves and menu settings to the backup folder, after asking
  yutu-menu-rescue --save ID    the same to a memory stick (--drives lists the IDs)
  yutu-menu-rescue --drives     list the memory sticks
  yutu-menu-rescue --shutdown   shut the computer down, after asking
  yutu-menu-rescue --back       use the previous version from the next start
  yutu-menu-rescue --forward    use the newest version again
  yutu-menu-rescue --status     say which version is in use
  yutu-menu-rescue --report     save a report on this computer

Saving files uses backup.py (with games.py and prefs.py), which the installer puts in the rescue folder.
Nothing on the rescue screen deletes a save, a copy, a setting or a version.
"""

import hmac
import html
import http.server
import importlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import types
import urllib.request

LIMIT = 2                    # unconfirmed starts before the person is asked
GRACE = 15                   # seconds: a double press is one start, not two
WAIT = 600                   # seconds the rescue screen waits for an answer
LOG_MAX = 100 * 1024
PARTS = "yutu_menu_rescue_parts"       # the name the saving code is loaded under
SAVE = re.compile(r"^save:(local|[0-9a-f]{16})$")


# ---- the person's own folder --------------------------------------------------------------------
def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def state_dir(env=None):
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or os.path.join(_home(env), ".local", "state")
    return os.path.join(base, "yutu-menu")


def log(env, text):
    """One line in the menu's own log. Never raises."""
    path = os.path.join(state_dir(env), "menu.log")
    try:
        os.makedirs(state_dir(env), mode=0o700, exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".old")
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(str(text).split())[:600]))
    except OSError:
        pass


def load(env=None):
    out = {"unconfirmed": 0, "use": "current", "stamp": "", "last": 0, "confirmed_pid": 0}
    try:
        with open(os.path.join(state_dir(env), "safety.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        for key, value in out.items():
            if isinstance(data.get(key), type(value)) or (key == "last" and isinstance(data.get(key), float)):
                out[key] = data[key]
    except (OSError, ValueError, AttributeError):
        pass
    return out


def save(state, env=None):
    path = os.path.join(state_dir(env), "safety.json")
    try:
        os.makedirs(state_dir(env), mode=0o700, exist_ok=True)
        tmp = "%s.%d" % (path, os.getpid())
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def confirm(env=None, pid=None):
    """The page is up and working: forget the failed starts."""
    state = load(env)
    state.update(unconfirmed=0, last=0, confirmed_pid=os.getpid() if pid is None else pid)
    return save(state, env)


# ---- the two versions ---------------------------------------------------------------------------
def previous_dir(here, env=None):
    """The kept previous version, or None when there is no complete one."""
    env = os.environ if env is None else env
    for folder in (env.get("YUTU_MENU_PREVIOUS"), os.path.join(here, "..", "lib", "yutu-menu", "previous"),
                   "/usr/local/lib/yutu-menu/previous"):
        if folder and all(os.path.isfile(os.path.join(folder, *part)) for part in
                          (("bin", "yutu-menu"), ("lib", "yutumenu", "__init__.py"), ("web", "index.html"))):
            return os.path.abspath(folder)
    return None


def stamp_of(here, env=None):
    """Which installation this is. A new update changes it, and then the new version gets its chance."""
    previous = previous_dir(here, env)
    places = [os.path.join(previous, "..")] if previous else []
    for folder in places + [os.path.join(here, "..", "lib", "yutu-menu")]:
        try:
            with open(os.path.join(folder, "installed-stamp"), encoding="utf-8") as fh:
                return fh.read(100).strip()
        except OSError:
            continue
    return ""


def fresh_state(here, env=None):
    state = load(env)
    stamp = stamp_of(here, env)
    if stamp != state["stamp"]:
        state.update(stamp=stamp, unconfirmed=0, last=0, use="current", confirmed_pid=0)
    return state


def choose(which, here, env=None):
    """Record the person's choice: "current" or "previous". True when it is kept."""
    if which not in ("current", "previous") or (which == "previous" and not previous_dir(here, env)):
        return False
    state = fresh_state(here, env)
    state.update(use=which, unconfirmed=0, last=0, confirmed_pid=0)
    log(env, "the person chose the %s version" % ("previous" if which == "previous" else "newest"))
    return save(state, env)


# ---- a running menu -----------------------------------------------------------------------------
def _runtime(env):
    base = env.get("XDG_RUNTIME_DIR")
    if not base and sys.platform == "darwin":
        base = os.path.join(_home(env), "Library", "Caches", "yutu-menu-test")
    try:
        with open(os.path.join(base or "", "yutu-menu.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if base and isinstance(data.get("port"), int) and isinstance(data.get("key"), str) else None
    except (OSError, ValueError, AttributeError):
        return None


def tell_menu(word, env=None):
    """Send one word to the running menu. Its process number when it answered yes, else None."""
    data = _runtime(os.environ if env is None else env)
    if not data:
        return None
    req = urllib.request.Request("http://127.0.0.1:%d/control" % data["port"], data=json.dumps({"do": word}).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "X-Yutu-Key": data["key"]}, method="POST")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as resp:
            return data.get("pid") or -1 if json.loads(resp.read().decode("utf-8")).get("ok") else None
    except (OSError, ValueError):
        return None


# ---- saving files and shutting down, for the rescue screen -----------------------------------------
def load_backup(here):
    """backup.py from the rescue folder (or from beside this file), without the rest of the menu."""
    for folder in (os.path.join(here, "..", "lib", "yutu-menu", "rescue"), os.path.dirname(os.path.realpath(__file__))):
        if all(os.path.isfile(os.path.join(folder, name)) for name in ("backup.py", "games.py", "prefs.py")):
            for name in [n for n in sys.modules if n == PARTS or n.startswith(PARTS + ".")]:
                del sys.modules[name]
            package = types.ModuleType(PARTS)
            package.__path__ = [os.path.abspath(folder)]
            sys.modules[PARTS] = package
            return importlib.import_module(PARTS + ".backup")
    raise ImportError("The part that copies files is not installed.")


def saver(here, env):
    """(the backup module, its service). On the Mac test stand only made-up folders and drives are used."""
    backup = load_backup(here)
    return backup, backup.Backup(mode="mac" if sys.platform == "darwin" else "linux", environ=env)


def drive_list(here, env):
    """[(id, name)] of the memory sticks that can be written to. Never raises."""
    try:
        _backup, box = saver(here, env)
        return [(d["id"], d["name"]) for d in box.drives() if not d["readonly"]]
    except Exception as e:
        log(env, "rescue: drives could not be listed: %s" % type(e).__name__)
        return []


def _settings_copy(backup, box):
    """A dated copy of the menu's settings in the backup folder. An earlier copy is never written over."""
    data = backup.prefs.load(box.settings_env)
    if not data:
        return False, "There were no menu settings that could be read, so none were copied."
    folder = os.path.join(box.data_home, "yutu-menu", "settings-backups")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    stamp, number = time.strftime("%Y%m%d-%H%M%S"), 1
    path = os.path.join(folder, stamp + ".json")
    while os.path.lexists(path):
        number += 1
        path = os.path.join(folder, "%s-%d.json" % (stamp, number))
    backup._write_json(path, {"yutu_menu_copy": 1, "made": time.strftime("%Y-%m-%d %H:%M"), "prefs": data, "page": {}})
    return True, "Menu settings copied."


def save_files(here, env, target="local"):
    """Copy the listed game saves and the menu settings. target: "local" or a drive id. Returns words."""
    try:
        backup, box = saver(here, env)
    except Exception as e:
        log(env, "rescue: saving is not possible: %s" % type(e).__name__)
        return "Saving files is not possible: the part that copies them is missing or broken."
    words, copied, missed = [], 0, 0
    try:
        for folder in box.saves_list({})["folders"]:
            if folder["listed"] and folder["here"]:
                try:
                    box.saves_backup({"folder": folder["id"]})
                    copied += 1
                except (backup.Refused, OSError):
                    missed += 1
        words.append("Game save folders copied: %d." % copied)
        if missed:
            words.append("%d could not be copied (empty, too large or not readable)." % missed)
    except Exception as e:                  # broken save lists must not stop the settings being copied
        log(env, "rescue: saves failed: %s" % type(e).__name__)
        words.append("The game saves could not be copied.")
    try:
        if target == "local":
            kept, said = _settings_copy(backup, box)
            words.append(said)
            if copied or kept:
                words.append("The copies are in the backup folder on this computer.")
        else:
            drive = box._drive(target)
            top = backup.inside(drive["path"], (backup.COPY_FOLDER,))
            old = backup._read_json(os.path.join(top, backup.COPY_FILE)) if top else None
            # keep the looks and folders an earlier copy from the menu put on the stick: this screen cannot read them
            words.append(box.stick_export({"drive": target, "saves": True, "page": (old or {}).get("page")})["words"])
    except backup.Refused as e:
        words.append("Not finished: %s" % e)
    except Exception as e:
        log(env, "rescue: copy failed: %s" % type(e).__name__)
        words.append("Not finished: the copy could not be written.")
    log(env, "rescue: files saved (%s)" % ("this computer" if target == "local" else "memory stick"))
    return " ".join(words)


def shut_down(env, platform=None, run=subprocess.run):
    """Words for the person. A fixed program and no shell; the Mac test stand only pretends."""
    if (platform or sys.platform) == "darwin":
        return "Test computer: it only pretends to shut down."
    log(env, "rescue: shut down asked for")
    try:
        done = run(["systemctl", "poweroff"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=30, check=False)
        if done.returncode == 0:
            return "Shutting down."
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "The computer did not shut down. Use its power button."


# ---- the rescue screen: its own page, nothing from web/ ------------------------------------------
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Game menu rescue</title>
<style>
body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;background:#10070a;color:#fff;font:20px/1.5 sans-serif;text-align:center}
h1{font-size:34px;margin:0 0 8px}p{max-width:34em;margin:6px 20px}
div{display:flex;flex-direction:column;align-items:center}[hidden]{display:none}
button{font:inherit;color:#fff;background:#2a0d12;border:2px solid #6b2029;border-radius:10px;padding:10px 30px;margin:6px;min-width:18em;cursor:pointer}
button:focus{outline:4px solid #ffd27a;border-color:#ff2a3a}
</style></head><body>
<h1>Game menu rescue</h1><p>__WORDS__</p>
<div id="main">__BUTTONS__<button type="button" id="again">Look for a memory stick again</button></div>
<div id="confirm" hidden><p id="question"></p><button type="button" id="no">No, go back</button><button type="button" id="yes">Yes, do it</button></div>
<p id="said" role="status"></p>
<p>Arrows and Enter, a game pad, or the mouse.</p>
<script>
(function(){
var token='__TOKEN__',at=0,was={},picked=null,busy=false;
function el(id){return document.getElementById(id);}
function list(){return [].slice.call(document.querySelectorAll((el('confirm').hidden?'#main':'#confirm')+' button'));}
function go(d){var l=list();at=(at+d+l.length)%l.length;l[at].focus();}
function say(t){el('said').textContent=t;}
function show(asking){el('main').hidden=asking;el('confirm').hidden=!asking;at=0;var l=list();if(!asking&&picked)at=Math.max(0,l.indexOf(picked));l[at].focus();}
[].forEach.call(document.querySelectorAll('button'),function(b){b.addEventListener('focus',function(){at=Math.max(0,list().indexOf(b));});});
[].forEach.call(document.querySelectorAll('#main button[value]'),function(b){b.addEventListener('click',function(){
  if(busy)return;picked=b;say('');el('question').textContent=b.getAttribute('data-ask');show(true);});});
el('again').addEventListener('click',function(){if(!busy)location.reload();});
el('no').addEventListener('click',function(){show(false);});
el('yes').addEventListener('click',function(){
  var what=picked.value;show(false);busy=true;say('Working. Please wait.');
  fetch('/choose',{method:'POST',headers:{'Content-Type':'application/json','X-Yutu-Token':token},body:JSON.stringify({what:what,sure:true})})
  .then(function(r){return r.json();}).then(function(r){busy=false;say(r.words);}).catch(function(){busy=false;say('This screen has finished. You can close it.');});});
window.addEventListener('keydown',function(e){
  if(e.key==='ArrowDown'||e.key==='ArrowRight'){e.preventDefault();go(1);}
  else if(e.key==='ArrowUp'||e.key==='ArrowLeft'){e.preventDefault();go(-1);}
  else if(e.key==='Escape'&&!el('confirm').hidden){e.preventDefault();show(false);}
  else if(e.repeat&&(e.key==='Enter'||e.key===' ')){e.preventDefault();}});
function pads(){var now={},p=navigator.getGamepads?navigator.getGamepads():[];
  for(var i=0;i<p.length;i++){if(!p[i])continue;var b=p[i].buttons,y=p[i].axes[1]||0;
    if((b[12]&&b[12].pressed)||y<-0.55)now.up=1;if((b[13]&&b[13].pressed)||y>0.55)now.down=1;if(b[0]&&b[0].pressed)now.ok=1;if(b[1]&&b[1].pressed)now.back=1;}
  if(now.up&&!was.up)go(-1);if(now.down&&!was.down)go(1);if(now.ok&&!was.ok)list()[at].click();
  if(now.back&&!was.back&&!el('confirm').hidden)show(false);was=now;requestAnimationFrame(pads);}
list()[0].focus();requestAnimationFrame(pads);
})();
</script></body></html>"""


class Rescue:
    """A very small server for the rescue screen. This computer only; a token on every request."""

    def __init__(self, here, env=None, failed=True, in_use="current"):
        self.here, self.env, self.failed, self.in_use = here, os.environ if env is None else env, failed, in_use
        self.key, self.token = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.answer, self.done = None, threading.Event()
        self.busy, self.used = threading.Lock(), time.time()      # busy while something is being done
        rescue = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def send(self, code, body, ctype="text/plain; charset=utf-8"):
                data = body.encode("utf-8")
                self.send_response(code)
                for name, value in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                                    ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                                    ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'")):
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def host_ok(self):
                return self.headers.get("Host") in ("127.0.0.1:%d" % rescue.port, "localhost:%d" % rescue.port)

            def do_GET(self):
                if not self.host_ok() or not hmac.compare_digest(self.path.encode("utf-8", "replace"), ("/?k=" + rescue.key).encode()):
                    return self.send(403, "Not open.")
                return self.send(200, rescue.page(), "text/html; charset=utf-8")

            def do_POST(self):
                given = (self.headers.get("X-Yutu-Token") or "").encode("utf-8", "replace")
                origin = self.headers.get("Origin")
                if not self.host_ok() or not hmac.compare_digest(given, rescue.token.encode()) or self.path != "/choose" \
                        or (origin and origin != "http://" + self.headers.get("Host")):
                    return self.send(403, "Not open.")
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                    body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length < 1000 else {}
                    what, sure = body.get("what"), body.get("sure") is True
                except (ValueError, AttributeError):
                    what, sure = None, False
                if not sure or not isinstance(what, str):
                    return self.send(400, "Bad request.")
                if what in [w for w, _label in rescue.versions()]:
                    self.send(200, json.dumps({"words": "Done. The menu is starting. You can close this."}), "application/json")
                    rescue.answer = what
                    return rescue.done.set()
                if what not in ("report", "shutdown") and not SAVE.match(what):
                    return self.send(400, "Bad request.")
                if not rescue.busy.acquire(blocking=False):
                    return self.send(200, json.dumps({"words": "Still working on the last thing."}), "application/json")
                try:
                    words = rescue.do(what)
                finally:
                    rescue.used = time.time()
                    rescue.busy.release()
                return self.send(200, json.dumps({"words": words}), "application/json")

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]

    def url(self):
        return "http://127.0.0.1:%d/?k=%s" % (self.port, self.key)

    def versions(self):
        old = self.in_use == "previous"
        out = [(self.in_use, "Try the menu again")]
        if old:
            out.append(("current", "Use the newest version again"))
        elif previous_dir(self.here, self.env):
            out.append(("previous", "Undo: Go back to the previous version"))
        return out

    def choices(self):
        """Everything the screen offers, in order: [(word, label)]."""
        out = self.versions() + [("save:local", "Save my files on this computer")]
        out += [("save:" + key, "Save my files to %s" % name) for key, name in drive_list(self.here, self.env)]
        return out + [("shutdown", "Shut down"), ("report", "Save a report on this computer")]

    def do(self, what):
        """One of the things that does not end the screen. Returns words."""
        if what == "report":
            return report_words(self.here, self.env)
        if what == "shutdown":
            return shut_down(self.env)
        return save_files(self.here, self.env, what[len("save:"):])

    @staticmethod
    def question(word):
        if word.startswith("save:"):
            return "Copy your game saves and menu settings now? Nothing is removed."
        return {"previous": "Use the previous version of the menu? Nothing is deleted, and you can change back here.",
                "current": "Use the newest version of the menu? Nothing is deleted.",
                "shutdown": "Shut down the computer? Anything not saved will be lost.",
                "report": "Save a report on this computer? It is not sent anywhere."}[word]

    def page(self):
        words = "The menu did not start properly the last two times. " if self.failed else ""
        words += "You are using the previous version." if self.in_use == "previous" else "You are using the newest version."
        if len(self.versions()) > 1:
            words += " Changing version deletes nothing, and you can change back here."
        else:
            words += " No previous version is kept on this computer."
        buttons = "".join('<button type="button" value="%s" data-ask="%s">%s</button>'
                          % (w, html.escape("Start the menu again?" if w == self.in_use else self.question(w)), html.escape(label))
                          for w, label in self.choices())
        return PAGE.replace("__WORDS__", html.escape(words)).replace("__BUTTONS__", buttons).replace("__TOKEN__", self.token)


def open_window(url, env):
    """Show the screen in a browser. The child process to watch, True when opened without one, None when not."""
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", url], **quiet)
            return True
        for name in (env.get("YUTU_MENU_BROWSER"), "firefox", "firefox-esr", "librewolf", "chromium", "chromium-browser"):
            if name and shutil.which(name):
                profile = os.path.join(state_dir(env), "rescue-browser")
                os.makedirs(profile, mode=0o700, exist_ok=True)
                if "chrom" in os.path.basename(name):
                    argv = [name, "--kiosk", "--user-data-dir=" + profile, "--no-first-run", "--no-default-browser-check", "--password-store=basic", url]
                else:
                    with open(os.path.join(profile, "user.js"), "w", encoding="utf-8") as fh:
                        fh.write('user_pref("browser.aboutwelcome.enabled", false);\nuser_pref("browser.shell.checkDefaultBrowser", false);\n'
                                 'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n')
                    argv = [name, "--kiosk", "--new-instance", "--profile", profile, url]
                return subprocess.Popen(argv, start_new_session=True, **quiet)
    except OSError:
        pass
    return None


def ask_person(here, env, failed=True, in_use="current", opener=open_window, wait=WAIT):
    """The person's answer ("current" or "previous"), or None when nobody answered."""
    screen = Rescue(here, env, failed, in_use)
    thread = threading.Thread(target=screen.httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    try:
        window = opener(screen.url(), env)
        if window is None:
            return ask_in_terminal(screen)
        screen.used = time.time()
        while not screen.done.wait(0.3) and (screen.busy.locked() or time.time() < screen.used + wait):
            if window is not True and window.poll() is not None:
                break
        if window is not True and window.poll() is None:
            time.sleep(1.0)
            window.terminate()
        return screen.answer
    finally:
        with screen.busy:                           # never leave in the middle of a copy
            pass
        screen.httpd.shutdown()
        screen.httpd.server_close()


def sure(question, ask=input):
    """True only for a typed yes."""
    try:
        return ask(question + " Type y and press Enter: ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


def ask_in_terminal(screen):
    """The same screen as a numbered list, when no browser can be opened."""
    if not (sys.stdin and sys.stdin.isatty()):
        return None
    while True:
        choices = screen.choices()
        for number, (_what, label) in enumerate(choices, 1):
            print("  %d. %s" % (number, label))
        try:
            number = int(input("Type a number and press Enter (anything else leaves): "))
        except (ValueError, EOFError, KeyboardInterrupt):
            return None
        if not 0 < number <= len(choices):
            return None
        what = choices[number - 1][0]
        if not sure("%s?" % choices[number - 1][1]):
            continue
        if what in [w for w, _label in screen.versions()]:
            return what
        print(screen.do(what))


def report_words(here, env):
    """Save a report with report.py, which sits beside this file."""
    try:
        import importlib.util
        folder = os.path.dirname(os.path.realpath(__file__))
        for path in (os.path.join(folder, "report.py"), os.path.join(here, "..", "lib", "yutu-menu", "rescue", "report.py")):
            if os.path.isfile(path):
                spec = importlib.util.spec_from_file_location("yutu_menu_report", path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                made = module.save(env)
                if made["ok"]:
                    return "Saved on this computer, not sent anywhere: " + made["where"]
                break
    except Exception as e:            # a broken report must not break the way back
        log(env, "report failed: %s" % type(e).__name__)
    return "The report could not be saved."


# ---- the launcher's gate ------------------------------------------------------------------------
def command_of(args):
    skip = False
    for word in args:
        if skip:
            skip = False
        elif word in ("--port", "--browser"):
            skip = True
        elif not word.startswith("-"):
            return word
    return "run"


def _log_crashes(env):
    earlier = sys.excepthook

    def hook(kind, value, trace):
        log(env, "crash: " + " | ".join(traceback.format_exception(kind, value, trace)[-4:]))
        earlier(kind, value, trace)

    sys.excepthook = hook


def gate(argv, here, env=None, ask=ask_person, run=os.execve, now=None):
    """Called by the launcher first. Returns to carry on with this version, or replaces itself with the previous one."""
    env = os.environ if env is None else env
    if command_of(argv[1:]) == "rescue" or "--rescue" in argv[1:]:       # the rescue start choice
        sys.exit(main([], here))
    if os.path.basename(os.path.dirname(os.path.abspath(here))) == "previous":
        return                                      # this already is the kept version
    args = argv[1:]
    command = command_of(args)
    state = fresh_state(here, env)
    previous = previous_dir(here, env)
    if not previous:
        state["use"] = "current"
    now = time.time() if now is None else now
    counts = command in ("run", "show", "toggle") and not any(a in args for a in ("--hidden", "-h", "--help"))
    if counts and state["use"] == "previous" and not os.path.isfile(os.path.join(previous, "web", "js", "care.js")):
        counts = False                              # a version from before the safety net cannot confirm its starts
    if counts:
        running = tell_menu("ping", env)
        counts = command == "run" if running is None else running != state["confirmed_pid"]
    if counts:
        _log_crashes(env)
        if not 0 <= now - state["last"] < GRACE:
            if state["unconfirmed"] >= LIMIT:
                log(env, "%d starts in a row were not confirmed; asking the person" % state["unconfirmed"])
                answer = ask(here, env, True, state["use"])
                if answer in ("current", "previous") and (answer == "current" or previous):
                    if answer != state["use"]:
                        tell_menu("quit", env)
                        log(env, "the person chose the %s version" % ("previous" if answer == "previous" else "newest"))
                        state.update(use=answer, unconfirmed=0, confirmed_pid=0)
                        if command != "run":
                            args = ["run"]
            state["unconfirmed"] += 1
            state["last"] = now
            log(env, "start asked for (%s version, %d unconfirmed)" % (state["use"], state["unconfirmed"]))
    save(state, env)
    if state["use"] == "previous" and previous:
        child = dict(env)
        for name in ("YUTU_MENU_LIB", "YUTU_MENU_WEB"):      # the kept launcher finds its own files beside itself
            child.pop(name, None)
        try:
            run(sys.executable, [sys.executable, os.path.join(previous, "bin", "yutu-menu")] + args, child)
        except OSError as e:
            log(env, "the previous version could not be started: %s" % e)


def main(argv=None, here=None):
    args = sys.argv[1:] if argv is None else argv
    here = here or os.path.dirname(os.path.realpath(__file__))
    env = os.environ
    state = fresh_state(here, env)
    in_use = state["use"] if previous_dir(here, env) else "current"
    if args == ["--status"]:
        print("In use: the %s version. Previous version kept: %s. Unconfirmed starts: %d."
              % ("previous" if in_use == "previous" else "newest", "yes" if previous_dir(here, env) else "no", state["unconfirmed"]))
        return 0
    if args in (["--back"], ["--forward"]):
        if not choose("previous" if args == ["--back"] else "current", here, env):
            print("No previous version is kept on this computer.", file=sys.stderr)
            return 1
        tell_menu("quit", env)
        print("Done. Start the menu again.")
        return 0
    if args == ["--report"]:
        print(report_words(here, env))
        return 0
    if args == ["--drives"]:
        found = drive_list(here, env)
        print("\n".join("%s  %s" % pair for pair in found) or "No memory stick was found.")
        return 0
    if args[:1] == ["--save"] and len(args) <= 2:
        target = args[1] if len(args) == 2 else "local"
        if not SAVE.match("save:" + target):
            print("That is not a drive ID. --drives lists them.", file=sys.stderr)
            return 2
        if not sure(Rescue.question("save:" + target)):
            print("Nothing was done.")
            return 1
        print(save_files(here, env, target))
        return 0
    if args == ["--shutdown"]:
        if not sure(Rescue.question("shutdown")):
            print("Nothing was done.")
            return 1
        print(shut_down(env))
        return 0
    if args and args != ["--rescue"]:
        print(__doc__)
        return 2
    answer = ask_person(here, env, state["unconfirmed"] >= LIMIT, in_use)
    if answer is None or not choose(answer, here, env):
        return 1
    tell_menu("quit", env)
    previous = previous_dir(here, env)                  # started directly, so a broken launcher is no obstacle
    menu = os.path.join(previous, "bin", "yutu-menu") if answer == "previous" and previous else os.path.join(here, "yutu-menu")
    if os.path.isfile(menu):
        time.sleep(0.5)
        os.execv(sys.executable, [sys.executable, menu])
    return 0


if __name__ == "__main__":
    sys.exit(main())
