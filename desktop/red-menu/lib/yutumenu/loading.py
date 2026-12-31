"""How far a game has got while it loads, for the tea-house cup (web/js/teaload.js). Only when the launcher can say.

THE INTERFACE, for a launcher (or a small wrapper around one) that knows how far a game has got
  The menu sets nothing up by itself. When YUTU_MENU_LOAD_STATUS names a file in the menu's own environment, every
  program the menu starts inherits that name, and may write the file, whole (write beside it, then rename):

    {"version": 1, "done": 412, "total": 1000, "updated": 1766600000}

  done and total: any count that grows to total (files, bytes, steps). updated: seconds since 1970. A report that
  says done == total, or "state": "ready", ends the wait; "state": "failed" ends it too.

  While the variable is set, the menu stays up after starting a game and fills the cup from these figures, then
  steps aside when the game is ready. Without a report within NO_NEWS seconds, with a report older than that, or
  after LONGEST seconds in all, it steps aside as it always did. Without the variable nothing changes: the cup pours
  for a few seconds on its own and the menu steps aside at once.
"""

import json
import os
import time

NO_NEWS = 10
LONGEST = 90
_started = [None]      # the start whose reports are being read
_up = [None]           # the start the menu is still up for: it has not been told to step aside yet


def path(env):
    """The report file, or None when no launcher is set up to report."""
    p = (env or {}).get("YUTU_MENU_LOAD_STATUS") or ""
    return p if os.path.isabs(p) else None


def start(env, now=None):
    """A game is starting: only reports written from now on count. Returns a mark for still()."""
    _started[0] = _up[0] = time.time() if now is None else now
    return _started[0]


def end():
    """The page is done waiting (the cup is full, or it stopped following)."""
    _started[0] = _up[0] = None


def still(mark):
    """True while the menu is still up for the start() that returned `mark`."""
    return mark is not None and _up[0] == mark


def waiting():
    """True while the menu is up, waiting to step aside."""
    return _up[0] is not None


def _read(p):
    try:
        with open(p, "rb") as fh:
            data = json.loads(fh.read(4096).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and data.get("version") == 1 else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e15 else None


def view(env, now=None):
    """{"ok", "following", "percent" (or None), "end": None | "ready" | "gave-up"} for the page to draw."""
    now = time.time() if now is None else now
    p, began = path(env), _started[0]
    if not p or began is None:
        return {"ok": True, "following": False, "percent": None, "end": None}
    data = _read(p)
    updated = _num(data.get("updated")) if data else None
    fresh = data is not None and updated is not None and updated >= began - 1 and now - updated <= NO_NEWS
    out = {"ok": True, "following": True, "percent": None, "end": None}
    if now - began > LONGEST:
        out["end"] = "gave-up"
    elif not fresh:
        if now - max(began, updated or 0) > NO_NEWS:
            out["end"] = "gave-up"                   # no report, or the reports stopped: step aside as before
        return out
    if data and fresh:
        done, total = _num(data.get("done")), _num(data.get("total"))
        if done is not None and total:
            out["percent"] = int(min(done, total) * 100 // total)
        if data.get("state") in ("ready", "failed") or (out["percent"] == 100):
            out["end"] = "ready"
    if out["end"]:
        _started[0] = None                           # nothing more to read; the menu still has to step aside
    return out
