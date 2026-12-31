"""Background workers for the panel: run the system tools off the GTK thread.

A Worker is one thread that sleeps in Condition.wait() while its queue is empty (0 % CPU, no timer, no
polling). Jobs given the same `key` replace one still waiting, so dragging the volume slider sends only the
newest value instead of a backlog. Results go back through `post` (GLib.idle_add in the app, a plain list in
tests/test_worker.py), so GTK is only touched on its own thread.
"""

import collections
import sys
import threading


class Worker:
    def __init__(self, name, post):
        self._post = post
        self._jobs = collections.deque()
        self._cv = threading.Condition()
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()

    def submit(self, fn, done=None, key=None):
        with self._cv:
            if key is not None:
                for i, job in enumerate(self._jobs):
                    if job[2] == key:
                        self._jobs[i] = (fn, done, key)
                        self._cv.notify()
                        return
            self._jobs.append((fn, done, key))
            self._cv.notify()

    def stop(self, wait=1.0):
        with self._cv:
            self._stop = True
            self._cv.notify()
        self._thread.join(wait)

    def _loop(self):
        while True:
            with self._cv:
                while not self._jobs and not self._stop:
                    self._cv.wait()
                if self._stop:
                    return
                fn, done, _key = self._jobs.popleft()
            try:
                result = fn()
            except Exception as e:      # a broken tool must not kill the thread
                sys.stderr.write("yutu-quick: %s failed: %s\n" % (getattr(fn, "__name__", "job"), e))
                result = None
            if done is not None:
                self._post(done, result)
