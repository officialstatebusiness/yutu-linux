"""A fake command runner for the tests: replays recorded output and remembers every command it was given."""

from quickmoon.commands import Result


class FakeRunner:
    def __init__(self, answers=None, installed=None):
        # answers: {tuple(argv) or tuple(argv prefix): Result or (rc, out) or callable(argv, stdin) -> Result}
        self.answers = dict(answers or {})
        self.installed = set(installed or [])
        self.calls = []
        self.spawned = []

    def __call__(self, argv, stdin=None, timeout=None):
        argv = tuple(argv)
        self.calls.append(argv)
        for n in range(len(argv), 0, -1):          # longest matching prefix wins
            ans = self.answers.get(argv[:n])
            if ans is None:
                continue
            if callable(ans):
                ans = ans(argv, stdin)
            if isinstance(ans, tuple) and not isinstance(ans, Result):
                ans = Result(ans[0], ans[1], ans[2] if len(ans) > 2 else "")
            return ans
        return Result(127, "", "not recorded: %s" % " ".join(argv))

    def which(self, name):
        return name in self.installed

    def spawn(self, argv):
        self.spawned.append(tuple(argv))
        return True

    def ran(self, *prefix):
        return [c for c in self.calls if c[:len(prefix)] == prefix]


class FakeBus:
    """Stands in for bluez.GioBus: records calls; the test answers them with .reply(...)."""

    def __init__(self, objects=None, exported=True):
        self.objects = objects or {}
        self.calls = []            # (path, iface, method, sig, args)
        self.waiting = []          # [(method, done)] calls not answered yet (Pair, Connect ...)
        self.subs = {}
        self.timers = {}
        self.next_id = 1
        self.exported = exported
        self.handler = None
        self.appeared = self.vanished = None
        self.auto = True           # answer GetManagedObjects / RegisterAgent / Set at once

    def call(self, path, iface, method, sig, args, done, timeout=25000):
        self.calls.append((path, iface, method, sig, args))
        if method == "GetManagedObjects" and self.auto:
            done and done((self.objects,), None)
        elif method in ("RegisterAgent", "RequestDefaultAgent", "Set", "StartDiscovery", "StopDiscovery") \
                and self.auto:
            done and done((), None)
        else:
            self.waiting.append((method, done))

    def set_property(self, path, iface, prop, sig, value, done):
        self.call(path, "org.freedesktop.DBus.Properties", "Set", "(ssv)", (iface, prop, (sig, value)), done)

    def answer(self, method, error=None, result=()):
        for i, (m, done) in enumerate(self.waiting):
            if m == method:
                del self.waiting[i]
                if done:
                    done(None if error else result, error)
                return True
        raise AssertionError("no waiting %s call" % method)

    def subscribe(self, sender, cb):
        h = self.next_id
        self.next_id += 1
        self.subs[h] = (sender, cb)
        return h

    def unsubscribe(self, h):
        del self.subs[h]

    def timeout(self, ms, fn):
        h = self.next_id
        self.next_id += 1
        self.timers[h] = (ms, fn)
        return h

    def cancel(self, h):
        self.timers.pop(h, None)

    def fire_timers(self):
        for h, (_ms, fn) in list(self.timers.items()):
            del self.timers[h]
            fn()

    def watch_name(self, name, appeared, vanished):
        self.appeared, self.vanished = appeared, vanished
        return 1

    def export(self, path, xml, handler):
        self.handler = handler
        return self.exported

    def methods(self, name):
        return [c for c in self.calls if c[2] == name]
