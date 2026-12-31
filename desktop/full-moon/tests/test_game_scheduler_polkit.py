#!/usr/bin/env python3
"""The polkit rule that lets game mode switch the processor scheduler without a password
(system/etc/polkit-1/rules.d/60-yutu-game-scheduler.rules), run with node and a stand-in polkit."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RULE = os.path.join(HERE, "..", "system", "etc", "polkit-1", "rules.d", "60-yutu-game-scheduler.rules")
NODE = shutil.which("node")
HARNESS = r"""
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const rules = [];
const polkit = {Result: {YES: "yes", NO: "no", NOT_HANDLED: null}, addRule: (f) => rules.push(f)};
eval(fs.readFileSync(input.rule, "utf8"));
process.stdout.write(JSON.stringify(input.cases.map((c) => {
  const subject = {local: c.local, active: c.active, isInGroup: (g) => c.groups.indexOf(g) >= 0};
  let r = null;
  for (const f of rules) { r = f({id: c.id}, subject); if (r !== null && r !== undefined) break; }
  return r === undefined ? null : r;
})));
"""
SCX = "org.scx.loader.manage-schedulers"


@unittest.skipUnless(NODE, "node is not installed")
class Rule(unittest.TestCase):
    def decide(self, *cases):
        with tempfile.TemporaryDirectory() as tmp:
            js = os.path.join(tmp, "h.js")
            with open(js, "w") as f:
                f.write(HARNESS)
            data = {"rule": RULE, "cases": [dict(zip(("id", "local", "active", "groups"), c)) for c in cases]}
            p = subprocess.run([NODE, js], input=json.dumps(data), capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_only_the_scheduler_action_for_a_local_active_admin(self):
        self.assertEqual(self.decide(
            (SCX, True, True, ["wheel"]),
            (SCX, False, True, ["wheel"]),        # remote (ssh)
            (SCX, True, False, ["wheel"]),        # a session in the background
            (SCX, True, True, ["users"]),         # not an administrator
            ("org.freedesktop.systemd1.manage-units", True, True, ["wheel"]),
        ), ["yes", None, None, None, None])


if __name__ == "__main__":
    unittest.main()
