#!/usr/bin/env python3
"""yutu-stores when things go wrong: no network during an update, the window closed during a job.
Run: python3 -m unittest discover -s tea/tests
flatpak is never run."""

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_yutu_stores import FakeFlatpak, Result, S, make  # noqa: E402
from test_yutu_stores_pad import WindowCase  # noqa: E402

WHY = "error: Unable to load summary from remote flathub: [6] Couldn't resolve host name"


class Offline(FakeFlatpak):
    """What flatpak 1.14.6 did with no network: 'update' says 'Nothing to do.' and ends with 0 (only a
    warning on stderr), while asking the app source for its list fails."""

    def __init__(self, **kw):
        kw.setdefault("remotes", ["flathub"])
        super().__init__(**kw)

    def __call__(self, argv, **kw):
        if argv[1] == "remote-ls":
            self.calls.append(list(argv))
            r = Result(1)
            r.stderr = WHY + "\n"
            return r
        return super().__call__(argv, **kw)


class OfflineUpdate(unittest.TestCase):
    def test_offline_is_not_up_to_date(self):
        fake = Offline()
        st, out = make(fake)
        self.assertEqual(st.update(), 1)
        self.assertNotIn("Up to date.", out)
        self.assertEqual(out[-1], "Could not reach the app source, so the game stores may not be up to date. "
                                  "flatpak said: %s. Run 'yutu-stores update' again when you are online." % WHY)
        self.assertEqual(len(fake.changes()), 1, "the update itself was still tried")
        self.assertEqual(S.outcome_text("update", 1, lines=out),
                         "That did not finish. Check the internet connection and try again. Details below.")

    def test_online_is_up_to_date(self):
        st, out = make(FakeFlatpak(remotes=["flathub"]))
        self.assertEqual(st.update(), 0)
        self.assertEqual(out[-1], "Up to date.")

    def test_without_the_app_source_there_is_nothing_to_reach(self):
        fake = Offline(remotes=[])
        st, out = make(fake)
        self.assertEqual(st.update(), 0)
        self.assertNotIn("remote-ls", [c[1] for c in fake.calls])

    def test_dry_run_asks_nothing(self):
        fake = Offline()
        st, out = make(fake)
        st.dry_run = True
        self.assertEqual(st.update(), 0)
        self.assertEqual(fake.calls, [])

    def test_no_answer_about_the_app_source_is_not_up_to_date(self):
        st, out = make(FakeFlatpak(remotes=["flathub"], fail={"remotes"}))
        self.assertEqual(st.update(), 1)
        self.assertNotIn("Up to date.", out)


class ClosingDuringAJob(WindowCase):
    def close(self):
        """True when the window refuses to close."""
        return any(self.win.emit("close-request"))

    def test_closing_does_not_silently_stop_a_job(self):
        win = self.win
        win.busy, win.runner = True, mock.Mock(cancelled=False)
        self.assertTrue(self.close(), "the window stays")
        win.runner.cancel.assert_not_called()
        self.assertEqual(win.toasts.shown, ["Still working. Press Stop first to close this window."])

    def test_after_stop_it_closes(self):
        self.win.busy, self.win.runner = True, mock.Mock(cancelled=True)
        self.assertFalse(self.close())

    def test_idle_it_closes(self):
        self.assertFalse(self.close())
        self.assertEqual(self.win.toasts.shown, [])


if __name__ == "__main__":
    unittest.main()
