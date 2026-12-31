"""Bluetooth for the quick panel: BlueZ over the system D-Bus (no bluetoothctl, no terminal).

Two parts:
  BlueZ      what the panel shows and does: the adapter (on/off, looking for devices) and the devices (pair,
             connect, disconnect, forget). One GetManagedObjects call gives everything; while the panel is
             open, BlueZ's own signals (InterfacesAdded/Removed, PropertiesChanged) say when to read again.
             Nothing is subscribed while the panel is closed.
  the agent  org.bluez.Agent1, so pairing codes show in the panel: "Does Ink Buds show 123456?" with
             Yes / No, or "Type 4821 on the keyboard". It is registered once (and again whenever bluetoothd
             restarts, from a name watch: no polling) as the default agent, so a phone that starts pairing
             also reaches the panel.

Everything that touches D-Bus goes through a small `bus` object (GioBus below, FakeBus in the tests), so the
logic here runs without GLib. All calls are asynchronous: nothing here blocks the GTK thread.
"""

SERVICE = "org.bluez"
ADAPTER = "org.bluez.Adapter1"
DEVICE = "org.bluez.Device1"
AGENT_MANAGER = "org.bluez.AgentManager1"
AGENT_PATH = "/org/yutu/quickmoon/agent"
CAPABILITY = "KeyboardDisplay"         # we can show a code and the user can type one: every pairing kind works
SCAN_MS = 20000                        # looking for devices stops by itself (it costs radio time and battery)
SETTLE_MS = 500                        # at most one read per half second while signals keep coming
PAIR_MS = 60000

AGENT_XML = """<node><interface name="org.bluez.Agent1">
<method name="Release"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="Cancel"/>
</interface></node>"""

REJECTED = "org.bluez.Error.Rejected"
CANCELED = "org.bluez.Error.Canceled"

KINDS = (("audio-head", "headphones"), ("audio-card", "speaker"), ("input-keyboard", "keyboard"),
         ("input-mouse", "mouse"), ("input-tablet", "mouse"), ("input-gaming", "game"), ("phone", "phone"),
         ("computer", "computer"))


def device_kind(icon):
    """BlueZ's Icon property ("audio-headset", "input-mouse") -> one of our icon names."""
    icon = icon or ""
    for prefix, kind in KINDS:
        if icon.startswith(prefix):
            return kind
    return "bluetooth"


def _looks_like_address(name, address):
    return not name or name.replace("-", ":").upper() == (address or "").upper()


def parse_objects(objects):
    """GetManagedObjects (already unpacked to Python) -> {"adapter": {...} or None, "devices": [...]}.

    Devices: paired ones always; others only with a real name (a bare address means nothing to people).
    Order: connected, then paired, then the nearest (strongest signal), then by name."""
    adapter, devices = None, []
    for path, ifaces in sorted((objects or {}).items()):
        if ADAPTER in ifaces and adapter is None:
            a = ifaces[ADAPTER]
            adapter = {"path": path, "powered": bool(a.get("Powered")), "discovering": bool(a.get("Discovering")),
                       "name": a.get("Alias") or a.get("Name") or ""}
        if DEVICE in ifaces:
            d = ifaces[DEVICE]
            address = d.get("Address", "")
            name = d.get("Alias") or d.get("Name") or ""
            paired = bool(d.get("Paired")) or bool(d.get("Bonded"))
            if _looks_like_address(name, address) and not paired:
                continue
            devices.append({"path": path, "address": address, "name": name or address, "paired": paired,
                            "connected": bool(d.get("Connected")), "trusted": bool(d.get("Trusted")),
                            "kind": device_kind(d.get("Icon")), "rssi": d.get("RSSI"),
                            "battery": (ifaces.get("org.bluez.Battery1") or {}).get("Percentage")})
    devices.sort(key=lambda d: (not d["connected"], not d["paired"],
                                -(d["rssi"] if isinstance(d["rssi"], int) else -999), d["name"].lower()))
    return {"adapter": adapter, "devices": devices}


ERROR_WORDS = {
    "AuthenticationFailed": "Pairing with %s did not work. Check the code and try again.",
    "AuthenticationRejected": "%s said no to pairing.",
    "AuthenticationCanceled": "Pairing with %s was cancelled.",
    "AuthenticationTimeout": "%s took too long to answer. Try again.",
    "ConnectionAttemptFailed": "%s did not answer. Make sure it is switched on and close by.",
    "Blocked": "Bluetooth is switched off by the airplane key. Press that key to turn it back on.",
    "NotReady": "Bluetooth is still starting. Try again in a moment.",
    "InProgress": "Already working on %s. One moment.",
    "AlreadyConnected": "",
    "AlreadyExists": "",
}


def error_words(error_name, device_name, doing="connect to"):
    """A BlueZ error ("org.bluez.Error.AuthenticationFailed", with an optional message) -> plain words.
    '' means it was not really a problem (already paired / connected)."""
    name = (error_name or "").split(":")[0].strip()
    short = name.rsplit(".", 1)[-1]
    msg = error_name or ""
    if "rfkill" in msg.lower() or short == "Blocked":
        return ERROR_WORDS["Blocked"]
    low = msg.lower()
    if "page timeout" in low or "page-timeout" in low or "host is down" in low:
        short = "ConnectionAttemptFailed"
    if "NoReply" in name or "Timeout" in name:
        short = "AuthenticationTimeout"
    if short in ERROR_WORDS:
        text = ERROR_WORDS[short]
        return text % device_name if "%s" in text else text
    return "Could not %s %s. Try again." % (doing, device_name)


class BlueZ:
    """The panel's view of Bluetooth. `on_change(view)` gets {"adapter", "devices", "busy", "message"};
    `on_prompt(prompt or None)` gets pairing requests (see Agent); `unblock(retry)` lifts an rfkill soft block
    (a program, so the app runs it on a worker) and then calls retry()."""

    def __init__(self, bus, on_change, on_prompt, unblock=None):
        self.bus = bus
        self.on_change = on_change
        self.on_prompt = on_prompt
        self.unblock = unblock
        self.view = {"adapter": None, "devices": []}
        self.busy = {}                # device path -> what we are doing ("pair", "connect", ...)
        self.message = ""
        self.present = False          # bluetoothd is running
        self.watching = None
        self.settle = None
        self.scan_timer = None
        self.scanning = False         # we asked for StartDiscovery and have not stopped it yet
        self.pending = None           # the agent's reply function while a prompt is shown
        self.prompt = None
        self.exported = bus.export(AGENT_PATH, AGENT_XML, self.agent_call)
        self.name_watch = bus.watch_name(SERVICE, self.on_appeared, self.on_vanished)

    # ------------------------------------------------------------ bluetoothd comes and goes
    def on_appeared(self):
        self.present = True
        if self.exported:
            self.bus.call("/org/bluez", AGENT_MANAGER, "RegisterAgent", "(os)", (AGENT_PATH, CAPABILITY),
                          self._registered)
        if self.watching:
            self.refresh()

    def _registered(self, _result, error):
        if error is None or "AlreadyExists" in error:
            self.bus.call("/org/bluez", AGENT_MANAGER, "RequestDefaultAgent", "(o)", (AGENT_PATH,), None)

    def on_vanished(self):
        self.present = False
        self.view = {"adapter": None, "devices": []}
        self._changed()

    # ------------------------------------------------------------ open / close (signals only while open)
    def start(self):
        if self.watching is None:
            self.watching = self.bus.subscribe(SERVICE, self.on_signal)
        self.refresh()

    def stop(self):
        if self.watching is not None:
            self.bus.unsubscribe(self.watching)
            self.watching = None
        for t in ("settle", "scan_timer"):
            if getattr(self, t):
                self.bus.cancel(getattr(self, t))
                setattr(self, t, None)
        # A scan this program started keeps running until this program stops it (it is resident, so it never
        # "goes away" for bluetoothd): stop it even if the last read did not show it yet.
        a = self.view.get("adapter")
        if a and (a["discovering"] or self.scanning):
            self.bus.call(a["path"], ADAPTER, "StopDiscovery", None, None, None)
        self.scanning = False
        self.message = ""

    def on_signal(self, *_):
        # Throttle, not debounce: during a scan bluetoothd sends signal-strength changes many times a second,
        # and a timer that restarts on every signal would never fire (new devices would not show up).
        if not self.settle:
            self.settle = self.bus.timeout(SETTLE_MS, self._settled)

    def _settled(self):
        self.settle = None
        self.refresh()
        return False

    def refresh(self):
        if not self.present:
            self._changed()
            return
        self.bus.call("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None, None, self._got)

    def _got(self, result, error):
        if error is None and result:
            self.view = parse_objects(result[0] if isinstance(result, (tuple, list)) else result)
        elif error is not None:
            self.view = {"adapter": None, "devices": []}
        self._changed()

    def _changed(self):
        v = dict(self.view, busy=dict(self.busy), message=self.message, present=self.present)
        self.on_change(v)

    def _say(self, text):
        self.message = text
        self._changed()

    def device(self, path):
        for d in self.view["devices"]:
            if d["path"] == path:
                return d
        return None

    def _name(self, path):
        d = self.device(path)
        return d["name"] if d else "the device"

    # ------------------------------------------------------------ adapter
    def set_powered(self, on, retried=False):
        a = self.view.get("adapter")
        if not a:
            return False
        self.message = ""

        def done(_r, error):
            if error and not retried and on and ("rfkill" in error.lower() or "Blocked" in error) and self.unblock:
                self.unblock(lambda: self.set_powered(True, retried=True))
                return
            if error:
                self._say(error_words(error, "Bluetooth", "switch on" if on else "switch off"))
            self.refresh()
        self.bus.set_property(a["path"], ADAPTER, "Powered", "b", bool(on), done)
        return True

    def scan(self, on=True):
        a = self.view.get("adapter")
        if not a or not a["powered"]:
            return False
        if self.scan_timer:
            self.bus.cancel(self.scan_timer)
            self.scan_timer = None
        if on:
            self.scanning = True
            self.bus.call(a["path"], ADAPTER, "StartDiscovery", None, None, lambda _r, _e: self.refresh())
            self.scan_timer = self.bus.timeout(SCAN_MS, self._scan_over)
        else:
            self.scanning = False
            self.bus.call(a["path"], ADAPTER, "StopDiscovery", None, None, lambda _r, _e: self.refresh())
        return True

    def _scan_over(self):
        self.scan_timer = None
        self.scan(False)
        return False

    # ------------------------------------------------------------ devices
    def activate(self, path):
        """A click on a device: pair (then connect) if new, connect if paired. A connected one stays connected:
        it has a button of its own for that (disconnect), so a click cannot cut off a mouse or a headset."""
        d = self.device(path)
        if d is None or path in self.busy:
            return None
        if d["connected"]:
            return None
        if d["paired"]:
            self.connect(path)
            return "connect"
        self.pair(path)
        return "pair"

    def _work(self, path, what):
        self.busy[path] = what
        self.message = ""
        self._changed()

    def _done(self, path, doing):
        def done(_r, error):
            self.busy.pop(path, None)
            if error:
                words = error_words(error, self._name(path), doing)
                if words:
                    self.message = words
            self.refresh()
        return done

    def pair(self, path):
        self._work(path, "pair")
        a = self.view.get("adapter")
        if a and (a["discovering"] or self.scanning):            # pairing is quicker and surer without a scan going on
            self.scan(False)

        def paired(_r, error):
            if error and error_words(error, "it", "pair with") != "":
                self.busy.pop(path, None)
                self.close_prompt()
                self._say(error_words(error, self._name(path), "pair with"))
                self.refresh()
                return
            self.close_prompt()
            self.bus.set_property(path, DEVICE, "Trusted", "b", True, None)    # reconnects without asking
            self.bus.call(path, DEVICE, "Connect", None, None, self._done(path, "connect to"), timeout=PAIR_MS)
        self.bus.call(path, DEVICE, "Pair", None, None, paired, timeout=PAIR_MS)

    def connect(self, path):
        self._work(path, "connect")
        self.bus.call(path, DEVICE, "Connect", None, None, self._done(path, "connect to"), timeout=PAIR_MS)

    def disconnect(self, path):
        if path in self.busy:
            return
        self._work(path, "disconnect")
        self.bus.call(path, DEVICE, "Disconnect", None, None, self._done(path, "disconnect"))

    def forget(self, path):
        a = self.view.get("adapter")
        if not a:
            return False
        self._work(path, "forget")
        self.bus.call(a["path"], ADAPTER, "RemoveDevice", "(o)", (path,), self._done(path, "forget"))
        return True

    # ------------------------------------------------------------ the pairing agent
    def agent_call(self, method, args, reply):
        """org.bluez.Agent1 methods. reply(sig=None, value=None, error=None) answers bluetoothd."""
        dev = args[0] if args else None
        name = self._name(dev) if dev else ""
        if method == "Release":
            self.close_prompt()
            reply()
        elif method == "Cancel":
            self.pending = None
            self.close_prompt()
            reply()
        elif method == "DisplayPasskey":
            self._show({"kind": "show", "device": name, "code": "%06d" % int(args[1])}, dev)
            reply()
        elif method == "DisplayPinCode":
            self._show({"kind": "show", "device": name, "code": str(args[1])}, dev)
            reply()
        elif method == "RequestConfirmation":
            self._ask({"kind": "confirm", "device": name, "code": "%06d" % int(args[1])}, reply, dev)
        elif method == "RequestAuthorization":
            self._ask({"kind": "authorize", "device": name, "code": ""}, reply, dev)
        elif method == "RequestPinCode":
            self._ask({"kind": "enter-pin", "device": name, "code": ""}, reply, dev)
        elif method == "RequestPasskey":
            self._ask({"kind": "enter-passkey", "device": name, "code": ""}, reply, dev)
        elif method == "AuthorizeService":
            # Asked from bluetoothd for a paired but not yet trusted device (a phone that just paired from its
            # side, often while the panel was closed and our list was old): ask bluetoothd itself, not the list.
            def got(result, error):
                props = result[0] if result and isinstance(result[0], dict) else {}
                if error is None and (props.get("Paired") or props.get("Bonded") or props.get("Trusted")):
                    reply()
                else:
                    reply(error=REJECTED)
            self.bus.call(dev, "org.freedesktop.DBus.Properties", "GetAll", "(s)", (DEVICE,), got)
        else:
            reply(error=REJECTED)

    def _show(self, prompt, dev=None):
        self.prompt = prompt
        self.on_prompt(prompt)
        if dev and self.device(dev) is None:
            # A device not in our list (a phone pairing while the panel was closed): ask for its name.
            def got(result, error):
                name = result[0] if error is None and result and isinstance(result[0], str) else ""
                if name and self.prompt is prompt:
                    prompt["device"] = name
                    self.on_prompt(prompt)
            self.bus.call(dev, "org.freedesktop.DBus.Properties", "Get", "(ss)", (DEVICE, "Alias"), got)

    def _ask(self, prompt, reply, dev=None):
        if self.pending is not None:            # a newer request replaces an unanswered one
            self.pending(error=CANCELED)
        self.pending = reply
        self._show(prompt, dev)

    def answer(self, ok, text=None):
        """The user's answer to the shown prompt: Yes / No, or the typed code."""
        reply, prompt = self.pending, self.prompt
        self.pending = None
        self.close_prompt()
        if reply is None or prompt is None:
            return False
        if not ok:
            reply(error=REJECTED)
        elif prompt["kind"] == "enter-pin":
            reply("s", (text or "").strip())
        elif prompt["kind"] == "enter-passkey":
            try:
                reply("u", int((text or "").strip()))
            except ValueError:
                reply(error=REJECTED)
        else:
            reply()
        return True

    def close_prompt(self):
        if self.prompt is not None:
            self.prompt = None
            self.on_prompt(None)


# ---------------------------------------------------------------- the real bus (GLib's Gio)

class GioBus:
    """`bus` for BlueZ on the system D-Bus through Gio. Calls are asynchronous; replies come back in the GTK
    main loop. done(result, error): result = the unpacked reply tuple, error = "org.bluez.Error.X: message"."""

    def __init__(self, Gio, GLib, conn):
        self.Gio, self.GLib, self.conn = Gio, GLib, conn

    def _error(self, e):
        try:
            remote = self.Gio.DBusError.get_remote_error(e)
        except Exception:                  # noqa: BLE001 (not a D-Bus error)
            remote = None
        msg = getattr(e, "message", str(e))
        if remote:
            msg = msg.split(remote + ":", 1)[-1].strip()
            return "%s: %s" % (remote, msg)
        return msg

    def call(self, path, iface, method, sig, args, done, timeout=25000):
        params = self.GLib.Variant(sig, args) if sig else None

        def finish(conn, res, _data=None):
            try:
                v = conn.call_finish(res)
                result, error = (v.unpack() if v is not None else ()), None
            except Exception as e:         # noqa: BLE001 (GLib.Error)
                result, error = None, self._error(e)
            if done is not None:
                done(result, error)
        self.conn.call(SERVICE, path, iface, method, params, None, self.Gio.DBusCallFlags.NONE, timeout, None,
                       finish, None)

    def set_property(self, path, iface, prop, sig, value, done):
        args = (iface, prop, self.GLib.Variant(sig, value))
        self.call(path, "org.freedesktop.DBus.Properties", "Set", "(ssv)", args, done)

    def subscribe(self, sender, cb):
        return self.conn.signal_subscribe(sender, None, None, None, None, self.Gio.DBusSignalFlags.NONE,
                                          lambda *a: cb(*a), None)

    def unsubscribe(self, handle):
        self.conn.signal_unsubscribe(handle)

    def timeout(self, ms, fn):
        return self.GLib.timeout_add(ms, fn)

    def cancel(self, handle):
        self.GLib.source_remove(handle)

    def watch_name(self, name, appeared, vanished):
        return self.Gio.bus_watch_name_on_connection(self.conn, name, self.Gio.BusNameWatcherFlags.NONE,
                                                     lambda *a: appeared(), lambda *a: vanished())

    def export(self, path, xml, handler):
        """Serve one interface at `path`; handler(method, args, reply)."""
        Gio, GLib = self.Gio, self.GLib
        info = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
        outs = {m.name: "".join(a.signature for a in (m.out_args or [])) for m in info.methods}

        def on_call(_conn, _sender, _path, _iface, method, params, invocation):
            answered = []

            def reply(sig=None, value=None, error=None):
                if answered:
                    return
                answered.append(True)
                if error:
                    invocation.return_dbus_error(error, "Declined in quick settings")
                elif sig:
                    invocation.return_value(GLib.Variant("(%s)" % sig, (value,)))
                else:
                    invocation.return_value(None)
            if outs.get(method) is None:
                reply(error=REJECTED)
                return
            handler(method, params.unpack() if params is not None else (), reply)
        try:
            self.conn.register_object(path, info, on_call, None, None)
            return True
        except Exception as e:             # noqa: BLE001
            import sys
            sys.stderr.write("yutu-quick: pairing helper not registered: %s\n" % e)
            return False


def connect_system(Gio, GLib):
    """GioBus on the system bus, or None (no system bus: not Linux, or inside a sandbox)."""
    return _connect(Gio, GLib, Gio.BusType.SYSTEM)


def connect_session(Gio, GLib):
    """GioBus on the session bus (the notification service's signals), or None. GTK holds this bus already."""
    return _connect(Gio, GLib, Gio.BusType.SESSION)


def _connect(Gio, GLib, kind):
    try:
        conn = Gio.bus_get_sync(kind, None)
    except Exception:                      # noqa: BLE001
        return None
    return GioBus(Gio, GLib, conn) if conn is not None else None
