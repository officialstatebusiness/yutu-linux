// The rules in web/js/padtest.js and sleeptimer.js that need no page. Run: node tests/pad_test.js
global.window = {};
require('../web/js/padtest.js'); require('../web/js/sleeptimer.js');
const YM = window.YM, assert = require('assert');

const P = YM.padtest;
const btn = (down) => ({ pressed: !!down, value: down ? 1 : 0 });
const pad = (held, extra) => Object.assign({ index: 0, connected: true, mapping: 'standard', axes: [0.5, -1], buttons: Array.from({ length: 17 }, (_, i) => btn(held.includes(i))) }, extra);
const seen = P.read([null, pad([0, 9]), pad([], { index: 2, mapping: '' }), pad([], { connected: false })]);
assert.deepStrictEqual(seen.map(p => [p.slot, p.standard, p.pressed]), [[0, true, [0, 9]], [2, false, []]]);
assert.deepStrictEqual(seen[0].sticks, [[0.5, -1], [0, 0]]);
assert.deepStrictEqual(P.read(undefined), []);
let h = P.hold(0, P.read([pad([8])]), 1000); assert.deepStrictEqual(h, { since: 0, done: false });
h = P.hold(0, P.read([pad([8, 9])]), 1000); assert.ok(!h.done);
h = P.hold(h.since, P.read([pad([8, 9])]), 1000 + P.HOLD); assert.ok(h.done);
assert.strictEqual(P.hold(h.since, P.read([pad([9])]), 9999).since, 0);

const S = YM.sleeptimer, MIN = 60000;
assert.deepStrictEqual(S.choices, [0, 15, 30, 60, 90]);
assert.strictEqual(S.start(0, 0), null); assert.strictEqual(S.start(7, 0), null);
assert.strictEqual(S.step(null, 0, true).do, 'off');
// ticks every second from the start, menu in front(t) or not
function run(front, until) {
  let s = S.start(15, 0), log = [];
  for (let t = 1000; t <= until; t += 1000) {
    const r = S.step(s, t, front(t)); s = r.state;
    if (!log.length || log[log.length - 1][0] !== r.do) log.push([r.do, t]);
    if (!s) break;
  }
  return log;
}
assert.deepStrictEqual(run(() => true, 20 * MIN), [['wait', 1000], ['warn', 14 * MIN], ['shutdown', 15 * MIN]]);
// a game in front: nothing happens; a whole minute of warning starts on coming back
assert.deepStrictEqual(run(t => t < 10 * MIN || t >= 40 * MIN, 50 * MIN), [['wait', 1000], ['held', 14 * MIN], ['warn', 40 * MIN], ['shutdown', 41 * MIN]]);
// the computer was asleep: the timer is dropped, not obeyed
assert.strictEqual(S.step(S.start(15, 0), 60 * MIN, true).do, 'off');
assert.strictEqual(S.fade(60000, 0), 0); assert.strictEqual(S.fade(60000, 30000), 0.5); assert.strictEqual(S.fade(60000, 70000), 1);
console.log('controller and sleep timer checks passed');
