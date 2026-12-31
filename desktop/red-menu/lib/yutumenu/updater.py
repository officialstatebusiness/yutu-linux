"""The updater behind the downloads and updates screen (updates.py is the screen's side and the interface).

  yutu-update --manifest SOURCE [--then COMMAND ...]

SOURCE is a local file or an https address holding the list of what to fetch:

    {"version": 1, "items": [{"name": "System files", "url": "https://…/system.tar", "size": 4194304,
                              "sha256": "…64 hex…"}]}

For each item it downloads the file into its own folder (YUTU_UPDATE_CACHE, else /var/cache/yutu-update), with
plain byte figures in the status file the screen reads (updates.status_path: YUTU_MENU_UPDATE_STATUS, else
/run/yutu-update/status.json), written whole every second it has news and at least every 10 seconds. Every file
must match its size and sha256, or nothing is installed. Only then it runs the --then command given here, on this
computer, with the downloaded files added at the end; the list from SOURCE can never name a command.

Before it starts and every few seconds while it downloads it asks whether a game is running (updates.game_running,
the same answer as `updates.py game-running`). While one is, it closes the download, says "waiting" and asks again;
afterwards it carries on where it stopped.

Exit code: 0 done (or nothing to do), 1 failed. The screen only shows; this program never deletes a save or a game.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import updates

CACHE = "/var/cache/yutu-update"
MAX_ITEMS = 8
MAX_SIZE = 64 * 1024 ** 3
CHUNK = 256 * 1024
NEWS_EVERY = 1.0            # seconds between progress writes while bytes come in
BEAT = 10.0                 # the status file is never older than this while the updater works
ASK_EVERY = 5.0             # seconds between "is a game running?" while downloading
WAIT_STEP = 5.0             # seconds between asks while waiting for a game to close
SHA = re.compile(r"^[0-9a-f]{64}$")
NAME = re.compile(r"[^A-Za-z0-9._-]+")


class Stop(Exception):
    """The update cannot go on; the words are for the log."""


class Updater:
    def __init__(self, env=None, game=None, clock=time.monotonic, sleep=time.sleep, wall=time.time, opener=None, run=subprocess.run):
        env = os.environ if env is None else env
        self.status = updates.status_path(env)
        self.cache = env.get("YUTU_UPDATE_CACHE") or CACHE
        self.game = game or updates.game_running
        self.clock, self.sleep, self.wall, self.run = clock, sleep, wall, run
        self.open = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))
        self.items, self.state, self.last_write, self.last_ask = [], "idle", None, None

    # ---- the status file ----------------------------------------------------------------------------
    def write(self, state=None, force=True):
        if state:
            self.state = state
        now = self.clock()
        if not force and self.last_write is not None and now - self.last_write < NEWS_EVERY:
            return
        data = {"version": 1, "state": self.state, "updated": int(self.wall()),
                "items": [{k: v for k, v in i.items() if k in ("name", "done", "total")} for i in self.items]}
        folder = os.path.dirname(self.status) or "."
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".status-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            os.chmod(tmp, 0o644)                   # the menu runs as the player, the updater may not
            os.replace(tmp, self.status)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.last_write = now

    # ---- what to fetch ------------------------------------------------------------------------------
    def manifest(self, source):
        if re.match(r"^[a-z]+://", source or ""):
            if urllib.parse.urlsplit(source).scheme != "https":
                raise Stop("The list of updates must come from an https address or a file on this computer.")
            with self.open(urllib.request.Request(source), 30) as r:
                text = r.read(256 * 1024 + 1)
        else:
            with open(source, "rb") as fh:
                text = fh.read(256 * 1024 + 1)
        if len(text) > 256 * 1024:
            raise Stop("The list of updates is too large.")
        try:
            data = json.loads(text.decode("utf-8"))
        except ValueError:
            raise Stop("The list of updates could not be read.")
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("items"), list):
            raise Stop("The list of updates is not one this updater knows.")
        out = []
        for raw in data["items"][:MAX_ITEMS + 1]:
            if len(out) == MAX_ITEMS:
                raise Stop("The list of updates has more than %d items." % MAX_ITEMS)
            if not isinstance(raw, dict):
                raise Stop("An item in the list of updates is not understood.")
            url, size, sha = raw.get("url"), raw.get("size"), str(raw.get("sha256") or "").lower()
            if not isinstance(url, str) or urllib.parse.urlsplit(url).scheme not in ("https", "http"):
                raise Stop("An item has no usable address.")   # http is allowed: the sha256 from the list checks every byte
            if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_SIZE or not SHA.match(sha):
                raise Stop("An item has no size or sha256.")
            name = " ".join(str(raw.get("name") or "Update").split())[:60]
            out.append({"name": name, "url": url, "total": size, "sha256": sha, "done": 0,
                        "file": os.path.join(self.cache, "%d-%s" % (len(out), NAME.sub("-", os.path.basename(urllib.parse.urlsplit(url).path)) or "item"))})
        return out

    # ---- waiting for a game -------------------------------------------------------------------------
    def game_now(self, force=False):
        now = self.clock()
        if not force and self.last_ask is not None and now - self.last_ask < ASK_EVERY:
            return False
        self.last_ask = now
        try:
            return bool(self.game())
        except Exception:
            return False                          # cannot tell: as updates.game_running, carry on

    def wait_for_games(self, back_to):
        if not self.game_now(force=True):
            return
        self.write("waiting")
        while True:
            self.sleep(WAIT_STEP)
            if not self.game_now(force=True):
                self.write(back_to)
                return
            self.write("waiting")              # after every ask (which can take seconds): never older than BEAT

    # ---- one item -----------------------------------------------------------------------------------
    def fetch(self, item):
        part = item["file"] + ".part"
        while True:
            self.wait_for_games("downloading")
            have = os.path.getsize(part) if os.path.isfile(part) else 0
            if have > item["total"]:
                os.unlink(part)
                have = 0
            item["done"] = have
            if have == item["total"]:
                break
            req = urllib.request.Request(item["url"], headers={"Range": "bytes=%d-" % have} if have else {})
            paused = False
            try:
                with self.open(req, 30) as r:
                    status = getattr(r, "status", 200)
                    if have and status != 206:     # the server sent the whole file again: start the file again
                        have = item["done"] = 0
                    with open(part, "ab" if have else "wb") as out:
                        while True:
                            if self.game_now():
                                paused = True      # close the download; wait_for_games says "waiting"
                                break
                            block = r.read(min(CHUNK, item["total"] - item["done"] + 1))
                            if not block:
                                break
                            out.write(block)
                            item["done"] += len(block)
                            if item["done"] > item["total"]:
                                raise Stop("%s is larger than the list says." % item["name"])
                            self.write(force=False)
            except (urllib.error.URLError, OSError) as e:
                raise Stop("%s could not be downloaded (%s)." % (item["name"], getattr(e, "reason", None) or e))
            if paused:
                self.last_ask = None
                continue
            if item["done"] != item["total"]:
                raise Stop("%s stopped before the end." % item["name"])
            break
        digest = hashlib.sha256()
        with open(part, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != item["sha256"]:
            os.unlink(part)                        # never keep, and never install, a file that is not the one listed
            raise Stop("%s is not the file the list describes (sha256 differs)." % item["name"])
        os.replace(part, item["file"])

    # ---- the whole update ---------------------------------------------------------------------------
    def update(self, source, then=None):
        """Returns (ok, words)."""
        try:
            if not source:
                self.items = []
                self.write("idle")
                return True, "No update source is set up."
            self.items = self.manifest(source)
            if not self.items:
                self.write("idle")
                return True, "Nothing to update."
            os.makedirs(self.cache, mode=0o755, exist_ok=True)
            self.write("downloading")
            for item in self.items:
                if os.path.isfile(item["file"]):
                    os.unlink(item["file"])       # a finished file from an earlier run is checked again by fetching it anew
                self.fetch(item)
            if then:
                self.wait_for_games("installing")
                self.write("installing")
                r = self.run(list(then) + [i["file"] for i in self.items], check=False)
                if r.returncode != 0:
                    raise Stop("The install step ended with code %d." % r.returncode)
            self.write("done")
            return True, "Done."
        except (Stop, OSError) as e:
            try:
                self.write("failed")
            except OSError:
                pass
            return False, str(e)


def main(argv=None, env=None):
    import argparse
    p = argparse.ArgumentParser(prog="yutu-update", description="Fetch the listed updates, then run the given install step.")
    p.add_argument("--manifest", default=(env or os.environ).get("YUTU_UPDATE_MANIFEST", ""), help="a local file or an https address")
    p.add_argument("--then", nargs=argparse.REMAINDER, help="the install command; the downloaded files are added at the end")
    a = p.parse_args(argv)
    ok, words = Updater(env).update(a.manifest, a.then)
    print("yutu-update: " + words, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1
