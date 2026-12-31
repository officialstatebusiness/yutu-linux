"""What the downloads and updates screen shows. The menu itself downloads nothing; the updater that keeps this
interface is updater.py (bin/yutu-update), and any other updater may keep it too.

THE INTERFACE, for whoever writes the updater
  It writes one JSON file (path in YUTU_MENU_UPDATE_STATUS, else /run/yutu-update/status.json), replacing it
  whole (write beside it, then rename), at least every 10 seconds while it works:

    {"version": 1, "state": "downloading", "updated": 1766600000,
     "items": [{"name": "System files", "done": 1048576, "total": 4194304}]}

  state: idle, waiting, downloading, installing, done or failed. updated: seconds since 1970. done and total:
  real bytes (leave total out when it is not known: no percentage is then shown). At most 8 items.

  Before it downloads, and every few seconds while it does, it asks whether a game is running:

    python3 updates.py game-running        (exit code 0: a game is running, so wait; 1: none seen)

The menu only reports. It never draws a bar that does not come from those numbers.
"""

import json
import os
import subprocess
import sys
import time

DEFAULT = "/run/yutu-update/status.json"
STALE = 30
STATES = ("idle", "waiting", "downloading", "installing", "done", "failed")


def status_path(env):
    return env.get("YUTU_MENU_UPDATE_STATUS") or DEFAULT


def game_running(proc="/proc", run=subprocess.run):
    """Game mode is on, or a process started by the games store client is alive. False when it cannot tell."""
    try:
        r = run(["moonmirror", "game", "status"], capture_output=True, text=True, timeout=4, check=False)
        if r.returncode == 0 and r.stdout.strip().lower().startswith("game mode on"):
            return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        numbers = [n for n in os.listdir(proc) if n.isdigit()]
    except OSError:
        return False
    for number in numbers:
        try:
            with open(os.path.join(proc, number, "environ"), "rb") as fh:
                for entry in fh.read(256 * 1024).split(b"\0"):
                    if entry.startswith(b"SteamAppId=") and entry[11:].isdigit() and int(entry[11:]) > 0:
                        return True
        except OSError:
            continue
    return False


def _size(n):
    for unit, step in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= step:
            return "%.1f %s" % (n / step, unit)
    return "%d bytes" % n


def _number(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e15 else None


def _bar(item):
    done, total = _number(item.get("done")), _number(item.get("total"))
    name = " ".join(str(item.get("name") or "Update").split())[:60]
    if done is None:
        return {"name": name, "percent": None, "text": "No figures yet"}
    if not total:
        return {"name": name, "percent": None, "text": "%s so far" % _size(done)}
    done = min(done, total)
    return {"name": name, "percent": done * 100 // total, "text": "%s of %s" % (_size(done), _size(total))}


def _read(path):
    """The file's data, None when there is no file, False when it cannot be understood."""
    try:
        with open(path, "rb") as fh:
            data = json.loads(fh.read(64 * 1024).decode("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        return False
    ok = isinstance(data, dict) and data.get("version") == 1 and data.get("state") in STATES and isinstance(data.get("items", []), list)
    return data if ok else False


def view(env, mode, game=None, now=None):
    """What the screen says: {"headline", "note", "bars", "stand_in"}."""
    game = game_running() if game is None else game
    now = time.time() if now is None else now
    data = _read(status_path(env))
    out = {"ok": True, "stand_in": False, "headline": "", "note": "", "bars": []}
    if data is None:
        if mode == "mac":
            out.update(stand_in=True, headline="STAND-IN EXAMPLE. Nothing is being downloaded.",
                       note="This shows how the screen will look. No updater is connected.",
                       bars=[_bar({"name": "Example: system files", "done": 650 * 1024 ** 2, "total": 1000 * 1024 ** 2}),
                             _bar({"name": "Example: a game", "done": 2 * 1024 ** 3, "total": 8 * 1024 ** 3})])
        else:
            out.update(headline="No update is running.", note="No updater is connected to the menu.")
        return out
    if data is False:
        out.update(headline="The updater's news could not be read.", note="Nothing is shown rather than a guess.")
        return out
    state = data["state"]
    updated = data.get("updated")
    age = now - updated if isinstance(updated, (int, float)) and not isinstance(updated, bool) else None
    out["bars"] = [_bar(i) for i in data.get("items", [])[:8] if isinstance(i, dict)]
    stale = state in ("downloading", "installing") and (age is None or age > STALE)
    if state == "idle":
        out.update(headline="No update is running.", bars=[])
    elif state == "done":
        out["headline"] = "The last update finished."
    elif state == "failed":
        out.update(headline="The last update did not finish.", note="The updater reported a problem.")
    elif game and (state == "waiting" or stale):
        out.update(headline="Waiting: a game is running.", note="The updater can carry on when you close the game.")
    elif stale:
        out.update(headline="No news from the updater.", note="These are the last figures it gave. It may have stopped.")
    elif state == "waiting":
        out["headline"] = "Waiting to carry on."
    else:
        out["headline"] = "Installing." if state == "installing" else "Downloading."
        if game:
            out["note"] = "A game is running, but the updater has not stopped yet."
    return out


if __name__ == "__main__":
    if sys.argv[1:] != ["game-running"]:
        print(__doc__)
        sys.exit(2)
    sys.exit(0 if game_running() else 1)
