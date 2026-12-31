"""Command layer: every system tool the quick panel and the on-screen displays (OSD) use.

Each function takes `run`, a callable `run(argv, stdin=None, timeout=None) -> Result`, plus `run.which(name)`
and `run.spawn(argv)`. The real one is Runner below; tests pass a fake that replays recorded output
(tests/test_commands.py). Nothing here imports GTK and nothing loops: each call runs one or two short
commands and returns. A tool that is missing or fails gives None ("not available"), never an exception.

Output is parsed with LC_ALL=C so the words do not change with the system language.
"""

import collections
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

Result = collections.namedtuple("Result", "rc out err")

SINK = "@DEFAULT_AUDIO_SINK@"
SOURCE = "@DEFAULT_AUDIO_SOURCE@"
STEP = 5                       # percent per key press, same as the old binds in hyprland.lua
MAX_VOLUME = "1.0"             # wpctl -l: never above 100 % (hyprland.lua used -l 1 too)
DND_MODE = "do-not-disturb"    # mako mode; mako/config hides normal notifications in it
GAME_QUIET_MODE = "yutu-game"  # mako mode game mode switches on; it hides everything that is not urgent
BAR_DND_SIGNAL = 10            # the bar looks at Do not disturb again on SIGRTMIN+10 (game mode uses 8)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class Runner:
    """Runs real programs. Short timeouts: a hung tool (bluetoothctl waiting for a missing bluetoothd)
    must not hold the panel's worker for long."""

    def __init__(self, timeout=4.0):
        self.timeout = timeout

    def __call__(self, argv, stdin=None, timeout=None):
        if not shutil.which(argv[0]):
            return Result(127, "", "%s: not found" % argv[0])
        env = dict(os.environ, LC_ALL="C")
        try:
            p = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env,
                               timeout=timeout or self.timeout, check=False)
        except subprocess.TimeoutExpired:
            return Result(124, "", "%s: timed out" % argv[0])
        except OSError as e:
            return Result(126, "", str(e))
        return Result(p.returncode, p.stdout, p.stderr)

    @staticmethod
    def which(name):
        return shutil.which(name) is not None

    def spawn(self, argv):
        """Start a program that outlives us (hyprlock, a settings app). `setsid -f` forks it off at once,
        so this process never collects zombies."""
        if not shutil.which(argv[0]) or not shutil.which("setsid"):
            return False
        try:   # no pipes: the child keeps running after setsid returns, so nothing may wait on its output
            return subprocess.run(["setsid", "-f"] + list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=5, check=False).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False


def _ok(r):
    return r.rc == 0


def _clamp(v, lo=0, hi=100):
    return max(lo, min(hi, int(round(v))))


# ---------------------------------------------------------------- sound (PipeWire through wpctl)

_VOL = re.compile(r"Volume:\s*([0-9]*\.?[0-9]+)(.*)")


def parse_volume(text):
    """'Volume: 0.45 [MUTED]' -> (45, True); None if it is not a volume line."""
    m = _VOL.search(text or "")
    if not m:
        return None
    return _clamp(float(m.group(1)) * 100, 0, 150), "MUTED" in m.group(2)


def get_volume(run, target=SINK):
    r = run(["wpctl", "get-volume", target])
    return parse_volume(r.out) if _ok(r) else None


def set_volume(run, percent):
    p = _clamp(percent)
    run(["wpctl", "set-volume", "-l", MAX_VOLUME, SINK, "%d%%" % p])
    if p > 0:
        run(["wpctl", "set-mute", SINK, "0"])


def set_mute(run, muted, target=SINK):
    run(["wpctl", "set-mute", target, "1" if muted else "0"])


def step_volume(run, how):
    """how: up / down / mute. Turning the volume up also unmutes (what people expect from the key)."""
    if how == "up":
        run(["wpctl", "set-mute", SINK, "0"])
        run(["wpctl", "set-volume", "-l", MAX_VOLUME, SINK, "%d%%+" % STEP])
    elif how == "down":
        run(["wpctl", "set-volume", SINK, "%d%%-" % STEP])
    elif how == "mute":
        run(["wpctl", "set-mute", SINK, "toggle"])
    else:
        raise ValueError(how)


_ITEM = re.compile(r"^(\*)?\s*(\d+)\.\s+(.*?)\s*(\[vol:\s*([0-9.]+)(\s+MUTED)?\])?\s*$")


def parse_wpctl_status(text):
    """The Audio part of `wpctl status` -> {"sinks": [...], "sources": [...]}; each item
    {"id", "name", "default", "volume"}. Video and Settings parts are skipped."""
    out = {"sinks": [], "sources": []}
    section = sub = None
    for raw in (text or "").splitlines():
        if raw and not raw[0].isspace():
            section = raw.strip().split(" ")[0]
            sub = None
            continue
        if section != "Audio":
            continue
        line = raw.replace("│", " ").strip()
        head = re.match(r"^[├└]─\s*([A-Za-z ]+):", line)
        if head:
            sub = head.group(1).strip().lower()
            continue
        if sub not in ("sinks", "sources") or not line:
            continue
        m = _ITEM.match(line)
        if m:
            out[sub].append({"id": int(m.group(2)), "name": m.group(3), "default": bool(m.group(1)),
                             "volume": _clamp(float(m.group(5)) * 100, 0, 150) if m.group(5) else None})
    return out


def outputs(run):
    """Sound outputs (sinks), default first-marked; None when wpctl is missing."""
    r = run(["wpctl", "status"])
    return parse_wpctl_status(r.out)["sinks"] if _ok(r) else None


def set_output(run, node_id):
    return _ok(run(["wpctl", "set-default", str(int(node_id))]))


def sound_devices(run):
    """{"sinks": [...], "sources": [...]} from one `wpctl status`; None when wpctl is missing."""
    r = run(["wpctl", "status"])
    return parse_wpctl_status(r.out) if _ok(r) else None


def inputs(run):
    """Sound inputs (microphones); None when wpctl is missing."""
    d = sound_devices(run)
    return None if d is None else d["sources"]


set_input = set_output          # wpctl set-default picks the default sink or source by the node's kind


def set_mic_volume(run, percent):
    p = _clamp(percent)
    run(["wpctl", "set-volume", "-l", MAX_VOLUME, SOURCE, "%d%%" % p])
    if p > 0:
        run(["wpctl", "set-mute", SOURCE, "0"])


# ---------------------------------------------------------------- brightness (brightnessctl)
# -e4 (perceived steps) and -n2 (never fully black) match the old binds in hyprland.lua. -c backlight keeps
# keyboard lights and LEDs out. Desktops and the VM have no backlight: None, and the slider is hidden.

BRIGHT = ["brightnessctl", "-e4", "-n2", "-c", "backlight"]


def parse_brightness(text):
    """brightnessctl -m: 'intel_backlight,backlight,19393,20%,96000' -> 20."""
    for line in (text or "").splitlines():
        parts = line.strip().split(",")
        if len(parts) >= 4 and parts[3].endswith("%"):
            try:
                return _clamp(float(parts[3][:-1]))
            except ValueError:
                return None
    return None


def get_brightness(run):
    r = run(["brightnessctl", "-m", "-e4", "-c", "backlight", "info"])
    return parse_brightness(r.out) if _ok(r) else None


def set_brightness(run, percent):
    run(BRIGHT + ["-q", "set", "%d%%" % _clamp(percent, 1)])


def step_brightness(run, how):
    if how not in ("up", "down"):
        raise ValueError(how)
    run(BRIGHT + ["-q", "set", "%d%%%s" % (STEP, "+" if how == "up" else "-")])


# ---------------------------------------------------------------- network (NetworkManager through nmcli)

def split_terse(line):
    """nmcli -t line -> fields (':' separates; '\\:' and '\\\\' are escapes)."""
    fields, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if ch == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    fields.append("".join(cur))
    return fields


def rfkill_state(kind="wlan", sys_root=""):
    """The kernel's radio switches for one kind (wlan / bluetooth): {"soft": bool, "hard": bool}, or None when
    there is no such radio. Hard = the airplane key or a hardware switch (only that key turns it back on);
    soft = switched off in software (`rfkill unblock` undoes it, allowed for the active session's user).
    Read from /sys/class/rfkill: no program needed and nothing to poll."""
    base = sys_root + "/sys/class/rfkill"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    found = None
    for n in names:
        d = os.path.join(base, n)
        try:
            with open(os.path.join(d, "type")) as f:
                if f.read().strip() != kind:
                    continue
            found = found or {"soft": False, "hard": False}
            for key in ("soft", "hard"):
                with open(os.path.join(d, key)) as f:
                    if f.read().strip() == "1":
                        found[key] = True
        except OSError:
            continue
    return found


def network_summary(run, sys_root=""):
    """{"wifi_device", "wifi_on", "wifi_ssid", "wired", "wifi_blocked", "wifi_answers", "internet"} or None when
    NetworkManager does not answer. wifi_blocked: "hard" (airplane key), "soft" or None. wifi_answers: False when
    the Wi-Fi switch could not be read, so wifi_on says nothing. internet: internet_state(), None when offline."""
    r = run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    if not _ok(r):
        return None
    info = {"wifi_device": False, "wifi_on": False, "wifi_ssid": None, "wired": False, "wifi_blocked": None,
            "wifi_answers": True, "internet": None}
    for line in r.out.splitlines():
        f = split_terse(line)
        if len(f) < 4:
            continue
        _dev, kind, state, conn = f[:4]
        connected = state.startswith("connected") and "connecting" not in state
        if kind == "wifi":
            info["wifi_device"] = True
            if connected and conn:
                info["wifi_ssid"] = conn
        elif kind == "ethernet" and connected:
            info["wired"] = True
    radio = run(["nmcli", "-t", "-f", "WIFI", "radio"])
    info["wifi_on"] = _ok(radio) and radio.out.strip() == "enabled"
    info["wifi_answers"] = _ok(radio) and radio.out.strip() in ("enabled", "disabled")
    if info["wifi_ssid"] or info["wired"]:
        info["internet"] = internet_state(run)
    return with_rfkill(info, rfkill_state("wlan", sys_root), rfkill_state("bluetooth", sys_root))


INTERNET_STATES = ("full", "limited", "none", "portal")


def internet_state(run):
    """What the network service itself last found out about the internet: "full", "limited" or "none" (linked, but
    nothing answers), "portal" (a sign-in page is in the way), or None when it does not know. The stored value:
    no check is asked for (that would be `connectivity check`), and a computer where the service never checks
    says "unknown", which is None here and changes nothing on screen."""
    r = run(["nmcli", "networking", "connectivity"])
    word = r.out.strip() if _ok(r) else ""
    return word if word in INTERNET_STATES else None


def open_sign_in(run):
    """Open the web browser at the address the network service checks: a network with a sign-in page answers that
    address with the page. False when the address is not known or nothing can open it."""
    r = run(["busctl", "--system", "get-property", "org.freedesktop.NetworkManager",
             "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager", "ConnectivityCheckUri"])
    m = re.match(r'^s "(https?://[^"\s]+)"', r.out) if _ok(r) else None
    return bool(m and run.which("xdg-open") and run.spawn(["xdg-open", m.group(1)]))


def with_rfkill(info, rf, bt=None):
    """network_summary() `info` with the kernel's radio switches put in (rf: rfkill_state("wlan"), bt:
    rfkill_state("bluetooth")): a copy with wifi_blocked "hard" (airplane key or switch), "soft" (airplane
    mode in software: Bluetooth is blocked too) or None. Any block means Wi-Fi is off.
    A soft block on Wi-Fi alone is plain "Wi-Fi off", not airplane mode: NetworkManager's own Wi-Fi switch
    (the page's switch, `nmcli radio wifi off`) writes exactly that block, and the switch lifts it."""
    if info is None:
        return None
    info = dict(info)
    if rf is None:
        return info
    airplane = bool(bt and (bt["soft"] or bt["hard"]))
    info["wifi_blocked"] = "hard" if rf["hard"] else ("soft" if rf["soft"] and airplane else None)
    if rf["hard"] or rf["soft"]:
        info["wifi_on"] = False
        info["wifi_ssid"] = None
        info["wifi_answers"] = True            # the kernel says it is off: that is an answer
        if not info.get("wired"):
            info["internet"] = None
    return info


def set_wifi(run, on, sys_root=""):
    """Wi-Fi on or off. Returns "ok", "hard-blocked" (the airplane key has it off) or "failed".
    A soft block (left by the airplane key on some laptops) is lifted first, like a phone does."""
    if on:
        rf = rfkill_state("wlan", sys_root)
        if rf and rf["hard"]:
            return "hard-blocked"
        if rf and rf["soft"]:
            run(["rfkill", "unblock", "wlan"])
    if not _ok(run(["nmcli", "radio", "wifi", "on" if on else "off"])):
        return "failed"
    if on:
        rf = rfkill_state("wlan", sys_root)
        if rf and rf["hard"]:
            return "hard-blocked"
    return "ok"


AIRPLANE_WORDS = ("Airplane mode is on. Press the airplane key (often F12, or Fn with the key showing a plane) "
                  "to turn Wi-Fi back on.")


def parse_wifi_list(text, known=()):
    """nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list -> one entry per name (strongest),
    connected first, then by signal. Hidden networks (no name) are left out. `known`: saved network names."""
    best = {}
    for line in (text or "").splitlines():
        f = split_terse(line)
        if len(f) < 4 or not f[1]:
            continue
        try:
            signal = int(f[2])
        except ValueError:
            signal = 0
        sec = f[3].strip()
        sec = "" if sec in ("--", "") else sec
        secure = bool(sec) and sec.upper() not in ("OWE", "OWE-TM")        # OWE: encrypted, but no password
        entry = {"ssid": f[1], "signal": signal, "active": f[0].strip() == "*", "security": sec,
                 "secure": secure, "known": f[1] in known}
        old = best.get(f[1])
        if old is None or entry["active"] or (signal > old["signal"] and not old["active"]):
            if old is not None and old["active"]:
                entry["active"] = True
            best[f[1]] = entry
    return sorted(best.values(), key=lambda e: (not e["active"], -e["signal"], e["ssid"].lower()))


def wifi_list(run, rescan=True):
    r = run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
             "--rescan", "auto" if rescan else "no"], timeout=15)
    return parse_wifi_list(r.out, known_wifi(run)) if _ok(r) else None


def known_wifi(run):
    r = run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    if not _ok(r):
        return set()
    return {f[0] for f in map(split_terse, r.out.splitlines()) if len(f) >= 2 and f[1] == "802-11-wireless"}


def key_mgmt(security):
    """nmcli SECURITY text -> how to join: "wpa-psk", "sae" (WPA3 only), "wpa-eap" (needs a user name and
    password: work and school networks), "wep" (old), or None (open)."""
    s = security.upper()
    if not s or s in ("OWE", "OWE-TM"):
        return None
    if "802.1X" in s or "EAP" in s:
        return "wpa-eap"
    if "WEP" in s and "WPA" not in s:
        return "wep"
    if "WPA3" in s and "WPA2" not in s and "WPA1" not in s:
        return "sae"
    return "wpa-psk"


def password_problem(security, password):
    """Plain words when a password cannot be right for this kind of network (checked before trying), else None."""
    km = key_mgmt(security)
    if km in ("wpa-psk", "sae"):
        n = len(password)
        if n == 64 and re.fullmatch(r"[0-9A-Fa-f]{64}", password):
            return None
        if km == "wpa-psk" and not 8 <= n <= 63:
            return "Wi-Fi passwords are 8 to 63 characters long."
        if km == "sae" and n < 1:
            return "Type the network's password."
    if km == "wep" and len(password) < 1:
        return "Type the network's key."
    return None


# What NetworkManager says when joining fails -> one of our reasons. nmcli's words are English with LC_ALL=C.
_NM_REASONS = (
    (r"took too long", "timeout"),            # a slow network, not a wrong password
    (r"secrets were required|no secrets|psk.*invalid|invalid.*psk|4-way handshake|password|wrong key",
     "wrong-password"),
    (r"no network with ssid|not found|could not be found|ssid not found", "not-found"),
    (r"radio.*(disabled|off)|wi-?fi.*(disabled|off)|rfkill|unavailable", "radio-off"),
    (r"timeout|timed out", "timeout"),
)


def join_reason(result):
    if result.rc == 124:
        return "timeout"
    text = (result.err + " " + result.out).lower()
    for pat, reason in _NM_REASONS:
        if re.search(pat, text):
            return reason
    return "failed"


JOIN_WORDS = {
    "wrong-password": "The password for %s was not accepted. Check it and try again.",
    "not-found": "%s is out of range or switched off.",
    "radio-off": "Wi-Fi is switched off. Turn it on, then try %s again.",
    "hard-blocked": AIRPLANE_WORDS,
    "timeout": "%s did not answer in time. Move closer and try again.",
    "failed": "Could not join %s. Try again in a moment.",
}


def join_words(reason, ssid):
    text = JOIN_WORDS.get(reason, JOIN_WORDS["failed"])
    return text % ssid if "%s" in text else text


def _wifi_uuids(run, ssid):
    """The ids of the saved Wi-Fi networks with this name (two can share a name while one replaces the other)."""
    r = run(["nmcli", "-t", "-f", "UUID,NAME,TYPE", "connection", "show"])
    if not _ok(r):
        return []
    return [f[0] for f in map(split_terse, r.out.splitlines())
            if len(f) >= 3 and f[1] == ssid and f[2] == "802-11-wireless"]


def _wep_key_type(key):
    """1 = a key (5/13 letters or 10/26 hex digits), 2 = a passphrase NetworkManager turns into a key."""
    if len(key) in (5, 13) or (len(key) in (10, 26) and re.fullmatch(r"[0-9A-Fa-f]+", key)):
        return "1"
    return "2"


def wifi_connect(run, network, password=None, runtime_dir=None, username=None, sys_root=""):
    """Join `network` (an entry from wifi_list). Returns "ok", "needs-password", "needs-login" (work or school
    network: user name and password), "bad-password" (cannot be right; see password_problem), "wrong-password",
    "not-found", "radio-off", "hard-blocked", "timeout" or "failed". Words for each: join_words().

    The password never goes on a command line (other users can read those in /proc): it is handed to
    nmcli in a 0600 file under $XDG_RUNTIME_DIR (passwd-file, nmcli(1)), deleted straight after.

    A network that was saved before is only taken away when its own password was refused, or once a new password
    has worked: a slow or missing network never costs the person a saved one."""
    rf = rfkill_state("wlan", sys_root)
    if rf and rf["hard"]:
        return "hard-blocked"
    ssid = network["ssid"]
    sec = network.get("security", "")
    km = key_mgmt(sec) if network.get("secure") else None
    if ssid in known_wifi(run) and not password:
        up = run(["nmcli", "--wait", "25", "connection", "up", "id", ssid], timeout=30)
        if _ok(up):
            return "ok"
        reason = join_reason(up)
        if reason == "wrong-password" and km is not None:
            # The saved password no longer works (it was changed on the router): forget it and ask again.
            run(["nmcli", "connection", "delete", "id", ssid])
            return "needs-login" if km == "wpa-eap" else "needs-password"
        return reason
    if km is None:
        up = run(["nmcli", "--wait", "25", "device", "wifi", "connect", ssid], timeout=30)
        return "ok" if _ok(up) else join_reason(up)
    if not password:
        return "needs-login" if km == "wpa-eap" else "needs-password"
    if km == "wpa-eap" and not username:
        return "needs-login"
    if password_problem(sec, password):
        return "bad-password"
    known = ssid in known_wifi(run)
    old = _wifi_uuids(run, ssid) if known else []
    if known and not old:
        return "failed"                        # the saved one cannot be told from the new one: change nothing
    add = ["nmcli", "connection", "add", "type", "wifi", "con-name", ssid, "ifname", "*", "ssid", ssid]
    if km == "wpa-eap":
        # The usual work/school setup (PEAP with MSCHAPv2). The user name is not secret; the password is.
        add += ["wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap", "802-1x.phase2-auth", "mschapv2",
                "802-1x.identity", username]
        secret = "802-1x.password"
    elif km == "wep":
        add += ["wifi-sec.key-mgmt", "none", "wifi-sec.wep-key-type", _wep_key_type(password)]
        secret = "802-11-wireless-security.wep-key0"
    else:
        add += ["wifi-sec.key-mgmt", km]
        secret = "802-11-wireless-security.psk"
    if not _ok(run(add)):
        return "failed"
    made = ["id", ssid]
    if old:                                    # two with one name now: go by the new one's own id
        new = [u for u in _wifi_uuids(run, ssid) if u not in old]
        if not new:
            return "failed"
        made = ["uuid", new[0]]
    base = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    fd, path = tempfile.mkstemp(prefix="yutu-quick-", dir=base)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("%s:%s\n" % (secret, password.replace("\n", "")))
        up = run(["nmcli", "--wait", "25", "connection", "up"] + made + ["passwd-file", path], timeout=30)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if _ok(up):
        for uuid in old:                       # the new password works: it replaces the one saved before
            run(["nmcli", "connection", "delete", "uuid", uuid])
        return "ok"
    run(["nmcli", "connection", "delete"] + made)          # only what this try made: no half-made network stays
    return join_reason(up)


def wifi_forget(run, ssid):
    """Remove the saved network (its password too). Disconnects it if it is the one in use."""
    return _ok(run(["nmcli", "connection", "delete", "id", ssid]))


def wifi_disconnect(run):
    """Leave the current Wi-Fi network without forgetting it (it is joined again on the next start)."""
    r = run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"])
    if not _ok(r):
        return False
    for f in map(split_terse, r.out.splitlines()):
        if len(f) >= 2 and f[1] == "wifi":
            return _ok(run(["nmcli", "device", "disconnect", f[0]]))
    return False


# ---------------------------------------------------------------- Bluetooth (bluetoothctl)

def parse_bt_show(text):
    if not text or "No default controller" in text:
        return None
    m = re.search(r"Powered:\s*(yes|no)", text)
    return None if m is None else m.group(1) == "yes"


def bluetooth_hardware(sys_root=""):
    """True when the kernel sees a Bluetooth radio (an hci device, or a bluetooth rfkill switch). Read from
    /sys only, once when the panel shows Bluetooth; False on a computer without Bluetooth (most desktops, the
    test VM), where the panel then says so instead of "not running"."""
    try:
        if any(n.startswith("hci") for n in os.listdir(sys_root + "/sys/class/bluetooth")):
            return True
    except OSError:
        pass
    return rfkill_state("bluetooth", sys_root) is not None


def bluetooth_state(run):
    """{"on": bool, "connected": [names]} or None (no adapter, or bluetoothd not running)."""
    r = run(["bluetoothctl", "show"], timeout=3)
    on = parse_bt_show(ANSI.sub("", r.out)) if _ok(r) else None
    if on is None:
        return None
    names = []
    if on:
        d = run(["bluetoothctl", "devices", "Connected"], timeout=3)
        if _ok(d):
            for line in ANSI.sub("", d.out).splitlines():
                parts = line.strip().split(" ", 2)
                if len(parts) == 3 and parts[0] == "Device":
                    names.append(parts[2])
    return {"on": on, "connected": names}


def set_bluetooth(run, on):
    r = run(["bluetoothctl", "power", "on" if on else "off"], timeout=5)
    if on and not _ok(r) and re.search(r"Blocked|rfkill", r.out + r.err, re.I):
        # Soft-blocked (airplane key): systemd gives the active session's user /dev/rfkill.
        run(["rfkill", "unblock", "bluetooth"])
        r = run(["bluetoothctl", "power", "on"], timeout=5)
    return _ok(r)


# ---------------------------------------------------------------- power mode (tea/bin/moonphase)

# (command word, shown name, what it is for). The bar shows the same three names; the moon icons stay.
PHASES = (("crescent", "Quiet", "Less noise and the longest battery"),
          ("half", "Balanced", "For everyday use"),
          ("gibbous", "Full speed", "For games and heavy work"))
# What the tool prints and what the profiles are called: read, never shown.
_PHASE_BY_NAME = {"Crescent": "crescent", "Half Moon": "half", "Gibbous": "gibbous"}
_PHASE_BY_PROFILE = {"power-saver": "crescent", "balanced": "half", "performance": "gibbous"}


def parse_moonphase_list(text):
    """`moonphase list` -> {"current": key or None, "available": [keys], "held": why or ""}. "held" is moonphase's
    plain reason when the current mode is held back (the laptop on a lap, too hot), else ""."""
    cur, avail, held = None, [], ""
    for line in ANSI.sub("", text or "").splitlines():
        m = re.match(r"\s*([●○])\s+(Crescent|Half Moon|Gibbous)\b", line)
        if m:
            key = _PHASE_BY_NAME[m.group(2)]
            avail.append(key)
            if m.group(1) == "●":
                cur = key
                why = re.search(r" - held back: (.+?)\s*$", line)
                held = why.group(1) if why else ""
    return {"current": cur, "available": avail, "held": held}


def power_state(run):
    r = run(["moonphase", "list"])
    if not _ok(r):
        return None
    st = parse_moonphase_list(r.out)
    return st if st["available"] else None


def set_power(run, key):
    if key not in _PHASE_BY_NAME.values():
        raise ValueError(key)
    return _ok(run(["moonphase", key]))


# ---------------------------------------------------------------- do not disturb (mako modes)

def _parse_mako(text):
    """`makoctl history` or `makoctl list` -> [{"id", "app", "summary", "body", "urgent"}], in mako's order (newest
    first). mako's own JSON (`-j`), the D-Bus JSON of older versions ({"type": "aa{sv}", "data": [[{"summary":
    {"data": ...}}]]}) and plain text blocks ("Notification 12: Summary", then indented "App name: x" lines, no
    message) are read. "id" is "" when it was not given."""
    text = (text or "").strip()
    out = []
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text, strict=False)
        except ValueError:
            data = None

        def plain(v):
            return plain(v["data"]) if isinstance(v, dict) and "data" in v and len(v) <= 2 else v
        items = plain(data) if data is not None else []
        while isinstance(items, list) and len(items) == 1 and isinstance(items[0], list):
            items = items[0]
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue

            def get(*names):
                for name in names:
                    v = plain(it.get(name))
                    if v not in (None, ""):
                        return str(v)
                return ""
            out.append({"id": get("id"), "app": get("app-name", "app_name"), "summary": get("summary"),
                        "body": get("body"), "urgent": get("urgency").lower() in URGENT_WORDS})
    else:
        cur = None
        for line in text.splitlines():
            m = re.match(r"^Notification\s+(\d+):\s*(.*)$", line)
            if m:
                cur = {"id": m.group(1), "app": "", "summary": m.group(2).strip(), "body": "", "urgent": False}
                out.append(cur)
                continue
            m = re.match(r"^\s+(App name|Body|Urgency):\s*(.*)$", line)
            if m is None or cur is None:
                continue
            value = m.group(2).strip()
            if m.group(1) == "Urgency":
                cur["urgent"] = value.lower() in URGENT_WORDS
            else:
                cur["app" if m.group(1) == "App name" else "body"] = value
    clean = []
    for n in out:
        if n["summary"] or n["body"]:
            for k in ("app", "summary", "body"):
                n[k] = re.sub(r"<[^>]*>", "", n[k])
            # Only the message is markup: its codes (&apos; &amp; &lt; ...) become letters, after the tags are gone.
            # Whole codes only, so a web address with "&copy=2" in it stays as it was sent.
            n["body"] = re.sub(r"&#?\w+;", lambda m: html.unescape(m.group()), n["body"])
            for k in ("app", "summary", "body"):
                n[k] = n[k].replace("\n", " ").strip()
            clean.append(n)
    return clean


URGENT_WORDS = ("2", "critical", "high")       # how an urgent notification is marked, as a number or as a word


def _note(n):
    return {k: n[k] for k in ("app", "summary", "body")}


def parse_mako_history(text, limit=None):
    """`makoctl history` -> [{"app", "summary", "body"}], newest first; all of them unless `limit` is given."""
    return [_note(n) for n in _parse_mako(text)[:limit]]


def _read_mako(run, what):
    """`makoctl history` / `makoctl list`, parsed: as JSON (only that has the message), else the plain text; None
    when mako is not running."""
    r = run(["makoctl", what, "-j"])
    if _ok(r):
        text = r.out.strip()
        try:
            if text:
                json.loads(text, strict=False)
            return _parse_mako(text)
        except ValueError:
            pass                               # not the form asked for: the text reading below
    r = run(["makoctl", what])
    return _parse_mako(r.out) if _ok(r) else None


def notification_history(run, limit=None):
    """Recent notifications mako has kept (it keeps the ones that were closed or hidden by Do not disturb): all of
    them unless `limit` is given; None when mako is not running."""
    notes = _read_mako(run, "history")
    return None if notes is None else [_note(n) for n in notes[:limit]]


def notification_lists(run):
    """For the Notifications page: {"notes": [{"app", "summary", "body"}], "on_screen": int}, or None when mako is
    not running. notes: every notification mako still has, those not closed yet first (one that Do not disturb
    hides waits there until its time is over), then the history. on_screen: how many pop-ups can be seen now."""
    current = _read_mako(run, "list")
    history = _read_mako(run, "history")
    if history is None:
        return None
    current = current or []
    ids = {n["id"] for n in current if n["id"]}            # closed between the two reads: only once
    seen = current
    if current:
        quiet = notice_state(run)
        if quiet and (quiet["dnd"] or quiet["game"]):
            seen = [n for n in current if n["urgent"]]     # the others are kept, but not shown
    return {"notes": [_note(n) for n in current + [n for n in history if n["id"] not in ids]],
            "on_screen": len(seen)}


def dismiss_notifications(run):
    return _ok(run(["makoctl", "dismiss", "--all"]))


def notice_state(run):
    """{"dnd": the person's own Do not disturb switch, "game": game mode holds back what is not urgent}, or None
    when mako is not running. Two separate modes: game mode never changes the person's switch."""
    r = run(["makoctl", "mode"])
    if not _ok(r):
        return None
    modes = r.out.split()
    return {"dnd": DND_MODE in modes, "game": GAME_QUIET_MODE in modes}


def dnd_state(run):
    st = notice_state(run)
    return None if st is None else st["dnd"]


def set_dnd(run, on):
    """The person's own switch. The bar is told once, by signal, so its bell follows without looking by itself."""
    if not _ok(run(["makoctl", "mode", "-a" if on else "-r", DND_MODE])):
        return False
    run(["pkill", "-RTMIN+%d" % BAR_DND_SIGNAL, "-x", "waybar"])       # no bar running: nothing to tell
    return True


# ---------------------------------------------------------------- dark style (Moon Mirror, else the apps' hint)

IFACE = "org.gnome.desktop.interface"
APPLY_S = 30                   # `moonmirror set` writes the whole look again before it returns


def appearance_mode(run):
    """The look's own "Light or dark" setting: "dark", "light", "auto" (it follows the look's background), or None
    without Moon Mirror."""
    r = run(["moonmirror", "show", "appearance.mode"])
    word = r.out.strip().strip('"') if _ok(r) else ""
    return word if word in ("dark", "light", "auto") else None


def dark_state(run):
    """Dark or light as the look is set; on "auto", or without Moon Mirror, the hint apps read. None: neither."""
    mode = appearance_mode(run)
    if mode in ("dark", "light"):
        return mode == "dark"
    r = run(["gsettings", "get", IFACE, "color-scheme"])
    return "dark" in r.out if _ok(r) else None


def set_dark(run, on):
    """Set the look's own light or dark, so the desktop, the bar and apps change together and stay so. While the
    look is on "auto", or without Moon Mirror, only the hint apps read (portal / libadwaita) is set."""
    if appearance_mode(run) in ("dark", "light"):
        return _ok(run(["moonmirror", "set", "appearance.mode", "dark" if on else "light"], timeout=APPLY_S))
    return _ok(run(["gsettings", "set", IFACE, "color-scheme", "prefer-dark" if on else "prefer-light"]))


# ---------------------------------------------------------------- game mode (Moon Mirror)

def game_state(run):
    r = run(["moonmirror", "game", "status"])
    if not _ok(r):
        return None
    return r.out.strip().lower().startswith("game mode on")


def set_game(run, on):
    return _ok(run(["moonmirror", "game", "on" if on else "off"]))


# ---------------------------------------------------------------- game menu (desktop/moon-terrace)

GAME_MENU = "yutu-terrace"     # the game menu's own command: without it the tile is not shown
_DESKTOP = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
LIBRARIES = {                  # Yutu packages quick settings share: the installed folder, else the source folder
    "moonmirror": ("/usr/local/lib/moonmirror", os.path.join(_DESKTOP, "moon-mirror", "lib")),
    "yutupad": ("/usr/local/lib/yutu-pad", os.path.join(_DESKTOP, "full-moon", "system", "usr", "local", "lib",
                                                        "yutu-pad")),
}


def add_library(package):
    """Make `package` importable. Its folder goes to the end of sys.path, so it hides nothing of ours."""
    for folder in LIBRARIES[package]:
        if os.path.isfile(os.path.join(folder, package, "__init__.py")):
            if folder not in sys.path:
                sys.path.append(folder)
            return


def home_module():
    """moonmirror.home, the one reader of the live home state (standard library only), or None."""
    add_library("moonmirror")
    try:
        from moonmirror import home
    except ImportError:
        return None
    return home


def live_state_path(environ=None):
    """The file with the live home state (home.live_path, repeated here so opening the panel loads nothing; a test
    compares them). None without a runtime folder."""
    base = (os.environ if environ is None else environ).get("XDG_RUNTIME_DIR") or ""
    return os.path.join(base, "yutu", "home.json") if os.path.isabs(base) else None


def game_menu_installed(run):
    """True when the "Game menu" tile can work: the menu itself, and the command that switches."""
    return bool(run.which(GAME_MENU) and run.which("moonmirror"))


def game_menu_state(run, environ=None):
    """True in game-menu mode, False on the desktop, None when there is no game menu."""
    if not game_menu_installed(run):
        return None
    home = home_module()
    return None if home is None else home.read_live(environ).mode == home.MODE_MENU


def set_game_menu(run, on):
    """Switch to the game menu or to the desktop. Detached: the switch waits for the menu to draw, longer than a
    tool may hold the panel's worker, and it says itself when the menu could not start."""
    return run.spawn(["moonmirror", "home", "menu" if on else "desktop"])


# ---------------------------------------------------------------- microphone

def mic_state(run):
    """True = microphone live, False = muted, None = no microphone."""
    v = get_volume(run, SOURCE)
    return None if v is None else not v[1]


def toggle_mic(run):
    run(["wpctl", "set-mute", SOURCE, "toggle"])


# ---------------------------------------------------------------- session

def lock(run):
    """Through yutu-idle (lock screen helper) when it is installed, so this, SUPER + L and the lid all lock the
    same way; otherwise logind's lock signal (hypridle answers it)."""
    if run.which("yutu-idle"):
        return _ok(run(["yutu-idle", "lock"]))
    return _ok(run(["loginctl", "lock-session"]))


POWER_ACTIONS = {"suspend": ["systemctl", "suspend"], "restart": ["systemctl", "reboot"],
                 "shutdown": ["systemctl", "poweroff"]}


def power_action(run, what):
    if what == "logout":
        return log_out(run)
    return _ok(run(POWER_ACTIONS[what]))


def log_out(run):
    """End the desktop session, the same way SHIFT + SUPER + E does (hyprland.lua): the compositor's own
    shutdown helper if it is installed (it asks open apps to close first), else the compositor's exit."""
    if run.which("hyprshutdown"):
        return run.spawn(["hyprshutdown"])
    return _ok(run(["hyprctl", "dispatch", "hl.dsp.exit()"]))


# ---------------------------------------------------------------- battery (/sys/class/power_supply)

def _read_num(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def battery(sys_root=""):
    """The laptop battery: {"percent", "state": charging/discharging/full/plugged, "minutes": left or to full
    (None while the rate is not known yet)}; None on a desktop. Read straight from the kernel: no program."""
    base = sys_root + "/sys/class/power_supply"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    for n in names:
        d = os.path.join(base, n)
        try:
            with open(os.path.join(d, "type")) as f:
                if f.read().strip() != "Battery":
                    continue
        except OSError:
            continue
        try:
            with open(os.path.join(d, "scope")) as f:
                if f.read().strip() == "Device":          # a mouse or headset battery, not the laptop's
                    continue
        except OSError:
            pass
        pct = _read_num(os.path.join(d, "capacity"))
        if pct is None:
            continue
        try:
            with open(os.path.join(d, "status")) as f:
                status = f.read().strip().lower()
        except OSError:
            status = "unknown"
        now = _read_num(os.path.join(d, "energy_now"))
        full = _read_num(os.path.join(d, "energy_full"))
        rate = _read_num(os.path.join(d, "power_now"))
        if now is None:                                      # some batteries report charge (uAh) and current (uA)
            now = _read_num(os.path.join(d, "charge_now"))
            full = _read_num(os.path.join(d, "charge_full"))
            rate = _read_num(os.path.join(d, "current_now"))
        rate = abs(rate) if rate else 0
        state = {"charging": "charging", "discharging": "discharging", "full": "full"}.get(status, "plugged")
        if state == "plugged" and pct >= 99:
            state = "full"
        minutes = None
        if rate > 0 and now is not None:
            if state == "discharging":
                minutes = int(round(now * 60.0 / rate))
            elif state == "charging" and full:
                minutes = int(round(max(0, full - now) * 60.0 / rate))
            if minutes is not None and not 0 < minutes < 48 * 60:     # nonsense right after plugging in
                minutes = None
        return {"percent": _clamp(pct), "state": state, "minutes": minutes}
    return None


def duration_words(minutes):
    h, m = divmod(int(minutes), 60)
    if h and m:
        return "%d h %d min" % (h, m)
    return "%d h" % h if h else "%d min" % m


def battery_words(b):
    """One line for the panel: '82%, about 3 h 10 min left' / 'Charging, full in 45 min' / 'Fully charged'."""
    if not b:
        return ""
    pct, state, mins = b["percent"], b["state"], b["minutes"]
    if state == "full":
        return "%d%%, fully charged" % pct
    if state == "charging":
        return "%d%%, charging, full in %s" % (pct, duration_words(mins)) if mins else "%d%%, charging" % pct
    if state == "plugged":
        return "%d%%, plugged in" % pct
    return "%d%%, about %s left" % (pct, duration_words(mins)) if mins else "%d%% battery" % pct


def battery_label(run):
    """'Battery 82%' etc. from yutu-idle (same words as the lock screen); '' without a battery."""
    if not run.which("yutu-idle"):
        return ""
    r = run(["yutu-idle", "battery-label"])
    return ANSI.sub("", r.out).strip().splitlines()[0] if _ok(r) and r.out.strip() else ""


def open_appearance(run):
    return run.spawn(["moonmirror"])


def open_display_settings(run):
    """Moon Mirror's page with the text size and the colours. There is no page for screens or night light yet, so
    the button does not promise one."""
    return run.spawn(["moonmirror", "open", "colors"])


# ---------------------------------------------------------------- Caps Lock

def caps_lock(run, sys_root=""):
    """Caps Lock state from Hyprland (the main keyboard), else from the keyboard LEDs in /sys."""
    r = run(["hyprctl", "-j", "devices"])
    if _ok(r):
        try:
            kbs = json.loads(r.out).get("keyboards", [])
        except ValueError:
            kbs = []
        main = [k for k in kbs if k.get("main")] or kbs
        if main:
            return any(bool(k.get("capsLock")) for k in main)
    base = sys_root + "/sys/class/leds"
    try:
        names = os.listdir(base)
    except OSError:
        return None
    seen = None
    for n in names:
        if n.endswith("::capslock"):
            try:
                with open(os.path.join(base, n, "brightness")) as f:
                    if f.read().strip() not in ("", "0"):
                        return True
                seen = False
            except OSError:
                continue
    return seen


# ---------------------------------------------------------------- OSD actions

def osd_action(run, kind, how=None, sys_root=""):
    """Do what the key asks, then return what the OSD should show (None: nothing to show).

    {"kind": "volume", "level": 0-100, "muted": bool} / {"kind": "brightness", "level"} /
    {"kind": "mic", "muted": bool} / {"kind": "caps", "on": bool}"""
    if kind == "volume":
        step_volume(run, how)
        v = get_volume(run)
        return None if v is None else {"kind": "volume", "level": min(v[0], 100), "muted": v[1]}
    if kind == "brightness":
        step_brightness(run, how)
        b = get_brightness(run)
        return None if b is None else {"kind": "brightness", "level": b}
    if kind == "mic":
        toggle_mic(run)
        live = mic_state(run)
        return None if live is None else {"kind": "mic", "muted": not live}
    if kind == "caps":
        on = caps_lock(run, sys_root)
        return None if on is None else {"kind": "caps", "on": on}
    raise ValueError(kind)


def snapshot(run):
    """Everything at once (for `yutu-quick status`; the panel asks piece by piece on two threads)."""
    vol = get_volume(run)
    return {"volume": None if vol is None else {"level": vol[0], "muted": vol[1]},
            "microphone_live": mic_state(run), "brightness": get_brightness(run),
            "outputs": outputs(run), "inputs": inputs(run), "network": network_summary(run),
            "bluetooth": bluetooth_state(run), "battery_now": battery(),
            "power": power_state(run), "do_not_disturb": dnd_state(run), "dark": dark_state(run),
            "game_mode": game_state(run), "battery": battery_label(run)}
