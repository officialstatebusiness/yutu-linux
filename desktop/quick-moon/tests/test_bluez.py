"""Bluetooth (BlueZ over D-Bus) logic with a fake bus: list, power, scan, pair with codes, connect, forget."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)

from quickmoon import bluez as B  # noqa: E402
from fakes import FakeBus  # noqa: E402

AD = "/org/bluez/hci0"
BUDS = AD + "/dev_AA_BB_CC_DD_EE_01"
MOUSE = AD + "/dev_AA_BB_CC_DD_EE_02"
PHONE = AD + "/dev_AA_BB_CC_DD_EE_03"
NONAME = AD + "/dev_AA_BB_CC_DD_EE_04"


def objects(powered=True, discovering=False):
    return {
        AD: {B.ADAPTER: {"Powered": powered, "Discovering": discovering, "Alias": "omen"}},
        BUDS: {B.DEVICE: {"Address": "AA:BB:CC:DD:EE:01", "Alias": "Ink Buds", "Paired": True, "Connected": True,
                          "Trusted": True, "Icon": "audio-headset"}, "org.bluez.Battery1": {"Percentage": 80}},
        MOUSE: {B.DEVICE: {"Address": "AA:BB:CC:DD:EE:02", "Alias": "Jade Mouse", "Paired": True,
                           "Connected": False, "Icon": "input-mouse"}},
        PHONE: {B.DEVICE: {"Address": "AA:BB:CC:DD:EE:03", "Alias": "Moon Phone", "Paired": False,
                           "Icon": "phone", "RSSI": -50}},
        NONAME: {B.DEVICE: {"Address": "AA:BB:CC:DD:EE:04", "Alias": "AA-BB-CC-DD-EE-04", "RSSI": -40}},
    }


class Setup:
    def make(self, objs=None, exported=True):
        self.bus = FakeBus(objs if objs is not None else objects(), exported)
        self.views, self.prompts, self.unblocked = [], [], []
        self.bt = B.BlueZ(self.bus, self.views.append, self.prompts.append,
                          lambda retry: (self.unblocked.append(True), retry()))
        self.bus.appeared()
        return self.bt


class Parse(unittest.TestCase):
    def test_order_and_hidden_unnamed(self):
        v = B.parse_objects(objects())
        self.assertEqual(v["adapter"]["path"], AD)
        self.assertEqual([d["name"] for d in v["devices"]], ["Ink Buds", "Jade Mouse", "Moon Phone"])
        self.assertEqual(v["devices"][0]["battery"], 80)
        self.assertEqual([d["kind"] for d in v["devices"]], ["headphones", "mouse", "phone"])

    def test_no_adapter(self):
        self.assertEqual(B.parse_objects({}), {"adapter": None, "devices": []})

    def test_error_words(self):
        self.assertIn("Check the code", B.error_words("org.bluez.Error.AuthenticationFailed: x", "Ink Buds"))
        self.assertIn("airplane", B.error_words("org.bluez.Error.Failed: Blocked through rfkill", "x"))
        self.assertIn("switched on", B.error_words("org.bluez.Error.Failed: Page Timeout", "Ink Buds"))
        self.assertEqual(B.error_words("org.bluez.Error.AlreadyExists", "Ink Buds"), "")
        self.assertEqual(B.error_words("org.bluez.Error.Odd", "Ink Buds", "connect to"),
                         "Could not connect to Ink Buds. Try again.")


class Agent(Setup, unittest.TestCase):
    def test_registers_as_default_agent_when_bluetoothd_appears(self):
        self.make()
        self.assertEqual(self.bus.methods("RegisterAgent")[0][4], (B.AGENT_PATH, "KeyboardDisplay"))
        self.assertTrue(self.bus.methods("RequestDefaultAgent"))

    def test_no_agent_if_export_failed(self):
        self.make(exported=False)
        self.assertFalse(self.bus.methods("RegisterAgent"))

    def test_confirm_code_yes_and_no(self):
        bt = self.make()
        bt.start()
        got = []
        bt.agent_call("RequestConfirmation", (PHONE, 42), lambda sig=None, value=None, error=None:
                      got.append((sig, value, error)))
        self.assertEqual(self.prompts[-1], {"kind": "confirm", "device": "Moon Phone", "code": "000042"})
        self.assertEqual(got, [])                  # waits for the user
        self.assertTrue(bt.answer(True))
        self.assertEqual(got, [(None, None, None)])
        self.assertIsNone(self.prompts[-1])
        bt.agent_call("RequestConfirmation", (PHONE, 7), lambda sig=None, value=None, error=None:
                      got.append((sig, value, error)))
        bt.answer(False)
        self.assertEqual(got[-1][2], B.REJECTED)

    def test_typed_codes_and_shown_codes(self):
        bt = self.make()
        bt.start()
        got = []
        rep = lambda sig=None, value=None, error=None: got.append((sig, value, error))   # noqa: E731
        bt.agent_call("RequestPinCode", (MOUSE,), rep)
        bt.answer(True, " 0000 ")
        bt.agent_call("RequestPasskey", (MOUSE,), rep)
        bt.answer(True, "123456")
        bt.agent_call("RequestPasskey", (MOUSE,), rep)
        bt.answer(True, "abc")
        self.assertEqual(got, [("s", "0000", None), ("u", 123456, None), (None, None, B.REJECTED)])
        bt.agent_call("DisplayPasskey", (MOUSE, 4821, 0), rep)
        self.assertEqual(self.prompts[-1]["code"], "004821")
        self.assertEqual(got[-1], (None, None, None))           # answered at once
        bt.agent_call("Cancel", (), rep)
        self.assertIsNone(self.prompts[-1])

    def test_services_only_for_paired(self):
        bt = self.make()
        bt.start()
        got = []
        rep = lambda sig=None, value=None, error=None: got.append(error)   # noqa: E731
        bt.agent_call("AuthorizeService", (BUDS, "0000110b"), rep)
        self.bus.answer("GetAll", result=({"Paired": True, "Trusted": False},))
        bt.agent_call("AuthorizeService", (PHONE, "0000110b"), rep)
        self.bus.answer("GetAll", result=({"Paired": False},))
        bt.agent_call("AuthorizeService", (PHONE, "0000110b"), rep)
        self.bus.answer("GetAll", error="org.freedesktop.DBus.Error.UnknownObject: gone")
        self.assertEqual(got, [None, B.REJECTED, B.REJECTED])

    def test_services_for_a_phone_paired_while_the_list_was_old(self):
        bt = self.make()                           # panel closed: our list is empty
        got = []
        bt.agent_call("AuthorizeService", (PHONE, "0000110a"),
                      lambda sig=None, value=None, error=None: got.append(error))
        self.assertEqual(self.bus.methods("GetAll")[-1][0], PHONE)
        self.bus.answer("GetAll", result=({"Paired": True},))
        self.assertEqual(got, [None])

    def test_unknown_device_name_is_looked_up(self):
        bt = self.make()                           # panel closed: our list is empty
        bt.agent_call("RequestConfirmation", (PHONE, 42), lambda sig=None, value=None, error=None: None)
        self.assertEqual(self.prompts[-1]["device"], "the device")
        self.bus.answer("Get", result=("Moon Phone",))
        self.assertEqual(self.prompts[-1]["device"], "Moon Phone")
        self.assertEqual(self.prompts[-1]["code"], "000042")

    def test_newer_question_cancels_older(self):
        bt = self.make()
        got = []
        bt.agent_call("RequestAuthorization", (PHONE,), lambda sig=None, value=None, error=None: got.append(error))
        bt.agent_call("RequestAuthorization", (PHONE,), lambda sig=None, value=None, error=None: got.append(error))
        self.assertEqual(got, [B.CANCELED])


class Actions(Setup, unittest.TestCase):
    def test_signals_only_while_open(self):
        bt = self.make()
        self.assertEqual(self.bus.subs, {})
        bt.start()
        self.assertEqual(len(self.bus.subs), 1)
        n = len(self.bus.methods("GetManagedObjects"))
        for _ in range(5):                         # a burst of signals -> one read
            list(self.bus.subs.values())[0][1]()
        self.assertEqual(len(self.bus.timers), 1)
        self.bus.fire_timers()
        self.assertEqual(len(self.bus.methods("GetManagedObjects")), n + 1)
        bt.stop()
        self.assertEqual(self.bus.subs, {})
        self.assertEqual(self.bus.timers, {})

    def test_steady_signals_still_read(self):
        # During a scan signal strengths change all the time: reads must still happen (throttle, not debounce).
        bt = self.make()
        bt.start()
        cb = list(self.bus.subs.values())[0][1]
        n = len(self.bus.methods("GetManagedObjects"))
        for _ in range(3):
            cb()
            cb()
            self.assertEqual(len(self.bus.timers), 1)
            self.bus.fire_timers()
        self.assertEqual(len(self.bus.methods("GetManagedObjects")), n + 3)

    def test_closing_stops_our_scan_even_before_the_list_shows_it(self):
        bt = self.make()
        bt.start()
        self.bus.auto = False
        bt.scan(True)                              # StartDiscovery sent; no read yet says "discovering"
        self.assertFalse(bt.view["adapter"]["discovering"])
        bt.stop()
        self.assertTrue(self.bus.methods("StopDiscovery"))
        self.assertEqual(self.bus.timers, {})

    def test_power_and_rfkill(self):
        bt = self.make()
        bt.start()
        self.bus.auto = False
        bt.set_powered(False)
        self.bus.answer("Set")
        call = self.bus.methods("Set")[-1]
        self.assertEqual(call[4], (B.ADAPTER, "Powered", ("b", False)))
        bt.set_powered(True)
        self.bus.answer("Set", error="org.bluez.Error.Failed: Blocked through rfkill")
        self.assertEqual(self.unblocked, [True])
        self.bus.answer("Set", error="org.bluez.Error.Failed: Blocked through rfkill")   # still blocked: hard
        self.assertEqual(self.unblocked, [True])
        self.assertIn("airplane", bt.message)

    def test_a_failed_switch_is_named_by_what_was_asked(self):
        bt = self.make()
        bt.start()
        self.bus.auto = False
        for on, words in ((False, "Could not switch off Bluetooth. Try again."),
                          (True, "Could not switch on Bluetooth. Try again.")):
            bt.set_powered(on)
            self.bus.answer("Set", error="org.bluez.Error.Odd: no")
            self.assertEqual(bt.message, words)

    def test_notifications_are_on_the_session_bus(self):
        asked = []

        class Gio:
            class BusType:
                SYSTEM, SESSION = "system", "session"

            @staticmethod
            def bus_get_sync(kind, _cancel):
                asked.append(kind)
                if len(asked) > 2:
                    raise RuntimeError("no bus")
                return object()
        self.assertIsNotNone(B.connect_session(Gio, None))
        self.assertIsNotNone(B.connect_system(Gio, None))
        self.assertEqual(asked, ["session", "system"])
        self.assertIsNone(B.connect_session(Gio, None))       # none there: the panel works without it

    def test_scan_stops_by_itself(self):
        bt = self.make()
        bt.start()
        self.assertTrue(bt.scan(True))
        self.assertTrue(self.bus.methods("StartDiscovery"))
        self.assertIn(B.SCAN_MS, [ms for ms, _fn in self.bus.timers.values()])
        self.bus.fire_timers()
        self.assertTrue(self.bus.methods("StopDiscovery"))

    def test_pair_then_trust_then_connect(self):
        bt = self.make()
        bt.start()
        self.assertEqual(bt.activate(PHONE), "pair")
        self.assertEqual(self.views[-1]["busy"], {PHONE: "pair"})
        self.assertIsNone(bt.activate(PHONE))                 # a second click while busy does nothing
        self.bus.answer("Pair")
        self.assertEqual(self.bus.methods("Set")[-1][4], (B.DEVICE, "Trusted", ("b", True)))
        self.bus.answer("Connect")
        self.assertEqual(self.views[-1]["busy"], {})
        self.assertEqual(self.views[-1]["message"], "")

    def test_pair_fails_in_plain_words(self):
        bt = self.make()
        bt.start()
        bt.activate(PHONE)
        self.bus.answer("Pair", error="org.bluez.Error.AuthenticationFailed: Authentication Failed")
        self.assertIn("Moon Phone", self.views[-1]["message"])
        self.assertIn("Check the code", self.views[-1]["message"])
        self.assertFalse(self.bus.methods("Connect"))

    def test_connect_disconnect_forget(self):
        bt = self.make()
        bt.start()
        self.assertEqual(bt.activate(MOUSE), "connect")
        self.bus.answer("Connect", error="org.bluez.Error.Failed: br-connection-page-timeout")
        self.assertIn("Jade Mouse did not answer", self.views[-1]["message"])
        self.assertIsNone(bt.activate(BUDS))                  # connected: a click on the row changes nothing
        self.assertFalse(self.bus.methods("Disconnect"))
        bt.disconnect(BUDS)
        self.assertEqual(self.views[-1]["busy"], {BUDS: "disconnect"})
        bt.disconnect(BUDS)                                   # a second click while busy does nothing
        self.assertEqual(len(self.bus.methods("Disconnect")), 1)
        self.bus.answer("Disconnect")
        self.assertTrue(bt.forget(MOUSE))
        self.assertEqual(self.bus.methods("RemoveDevice")[-1][4], (MOUSE,))

    def test_bluetoothd_goes_away(self):
        bt = self.make()
        bt.start()
        self.bus.vanished()
        self.assertIsNone(self.views[-1]["adapter"])
        self.assertFalse(self.views[-1]["present"])
        self.assertFalse(bt.set_powered(True))


if __name__ == "__main__":
    unittest.main()
