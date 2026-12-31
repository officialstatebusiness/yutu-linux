/* The optional hand extras, with made-up hands. Run: node tests/hand_extras_test.js
   With a folder as argument it checks that folder's copy instead (the Mac app keeps one in KristalVoice/Web). */
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
const dir = process.argv[2] || path.join(__dirname, '..', 'web', 'js');
global.window = {};
for (const f of ['gestures.js', 'hand-extras.js']) eval(fs.readFileSync(path.join(dir, f), 'utf8'));
const G = window.YM.gestures, X = window.YM.handExtras;

function hand(x, y, gesture, shape) {
  const cx = 1 - x, p = [];
  const put = (i, dx, dy) => { p[i] = { x: cx + dx, y: y + dy }; };
  for (let i = 0; i < 21; i++) put(i, 0, 0);
  put(0, 0, .10); put(5, -.04, -.02); put(9, 0, -.02); put(13, .03, -.02); put(17, .06, -.01);
  if (shape === 'fist') { put(4, -.02, .01); put(8, -.015, .015); }
  else { put(4, -.12, -.02); put(8, -.05, -.15); }
  if (shape === 'point' || shape === 'point-pinch' || shape === 'near-pinch') { put(6, -.045, -.07); put(7, -.048, -.11); put(10, 0, -.07); put(14, .03, -.07); put(18, .06, -.06); put(12, 0, -.02); put(16, .03, -.01); put(20, .06, 0); }
  if (shape === 'point-pinch') { put(8, -.05, -.092); put(4, -.052, -.09); put(7, -.049, -.085); }
  if (shape === 'near-pinch') { put(8, -.05, -.092); put(4, -.126, -.089); put(7, -.049, -.085); }   /* not quite touching */
  if (shape === 'fist') { put(6, -.04, -.05); put(7, -.02, -.02); }
  return { points: p, gesture: gesture || 'None', score: .9 };
}
const open = (x, y) => hand(x, y, 'Open_Palm'), finger = (x, y) => hand(x, y, 'Pointing_Up', 'point');
const pinch = (x, y) => hand(x, y, 'None', 'point-pinch');
/* plays [ms, hand] steps at 33 ms a frame; returns every look */
function watch(options, steps, machine) {
  const m = machine || X.wrap(G.create, options), all = []; let now = 1000;
  for (const [ms, at] of steps) for (let t = 0; t < ms; t += 33, now += 33) all.push(m.feed(typeof at === 'function' ? at(t / ms) : at, now));
  return all;
}
const acts = seen => seen.flatMap(s => s.acts);
let n = 0; const test = (name, fn) => { try { fn(); n++; } catch (e) { console.error('FAILED: ' + name); throw e; } };

const script = [[600, finger(.5, .5)], [500, pinch(.5, .5)], [500, finger(.5, .5)], [500, open(.3, .5)], [200, t => open(.3 + .35 * t, .5)], [600, open(.65, .5)]];
test('with nothing asked for, the reader is the reader itself', () => {
  assert.deepStrictEqual(watch({}, script), watch({}, script, G.create()));
  assert.deepStrictEqual(watch({ clutch: false, drag: false, precise: false, edges: false, easy: false }, script), watch({}, script, G.create()));
});

test('raise to start: nothing happens before an open hand is held still', () => {
  assert.deepStrictEqual(acts(watch({ clutch: true }, [[600, finger(.5, .5)], [500, pinch(.5, .5)], [500, finger(.5, .5)]])), []);
  assert.ok(watch({ clutch: true }, [[900, finger(.5, .5)]]).every(s => !s.aim));
  assert.ok(watch({ clutch: true }, [[1500, t => open(.2 + .5 * t, .5)]]).every(s => !s.armed), 'a moving hand does not start it');
});
test('raise to start: started, it all works, and it stops after the hand has gone', () => {
  const seen = watch({ clutch: true }, [[1000, open(.5, .5)], [900, finger(.5, .5)], [400, pinch(.5, .5)], [500, finger(.5, .5)]]);
  assert.ok(seen.some(s => s.started));
  assert.deepStrictEqual(acts(seen), ['click']);
  const after = watch({ clutch: true }, [[1000, open(.5, .5)], [6000, null], [900, finger(.5, .5)]]);
  assert.ok(!after.at(-1).aim && !after.at(-1).armed);
  const soon = watch({ clutch: true }, [[1000, open(.5, .5)], [2000, null], [900, finger(.5, .5)]]);
  assert.ok(soon.at(-1).aim, 'a short absence does not stop it');
});

test('pinch to drag: hold, move, let go', () => {
  const seen = watch({ drag: true }, [[900, finger(.4, .55)], [900, pinch(.4, .55)], [700, t => pinch(.4 + .2 * t, .55)], [300, pinch(.6, .55)], [600, finger(.6, .55)]]);
  assert.deepStrictEqual(acts(seen), ['pick', 'drop']);
  const from = seen.find(s => s.acts[0] === 'pick').aim, to = seen.find(s => s.acts[0] === 'drop').aim;
  assert.ok(to.x - from.x > .3, JSON.stringify([from, to]));
});
test('pinch to drag: a long pinch that stays put is still a long press, given on letting go', () => {
  const seen = watch({ drag: true }, [[900, finger(.5, .55)], [1500, pinch(.5, .55)], [600, finger(.5, .55)]]);
  assert.deepStrictEqual(acts(seen), ['long']);
  assert.ok(seen.find(s => s.acts.length).aim);
});
test('pinch to drag: a short pinch still clicks', () =>
  assert.deepStrictEqual(acts(watch({ drag: true }, [[900, finger(.5, .55)], [300, pinch(.5, .55)], [500, finger(.5, .55)]])), ['click']));
test('pinch to drag: losing the hand drops, and a blink of it does not', () => {
  const carry = [[900, finger(.4, .55)], [900, pinch(.4, .55)], [500, t => pinch(.4 + .15 * t, .55)]];
  assert.deepStrictEqual(acts(watch({ drag: true }, carry.concat([[1000, null]]))), ['pick', 'drop']);
  const blink = acts(watch({ drag: true }, carry.concat([[99, null], [300, pinch(.55, .55)]])));
  assert.deepStrictEqual(blink, ['pick']);
});

test('fine pointing: a slow hand moves the pointer less', () => {
  const steps = [[900, finger(.45, .55)], [2000, t => finger(.45 + .05 * t, .55)], [300, finger(.5, .55)]];
  const move = o => { const s = watch(o, steps); return s.at(-1).aim.x - s[20].aim.x; };
  assert.ok(move({ precise: true }) < move({}) * .75 && move({ precise: true }) > 0, move({ precise: true }) + ' ' + move({}));
});
test('fine pointing: a quick hand still reaches both sides', () => {
  const seen = watch({ precise: true }, [[900, finger(.5, .55)], [300, t => finger(.5 + .35 * t, .55)], [600, finger(.85, .55)], [400, t => finger(.85 - .7 * t, .55)], [800, finger(.15, .55)]]);
  assert.ok(seen.some(s => s.aim && s.aim.x > .9), 'right side');
  assert.ok(seen.at(-1).aim.x < .1, String(seen.at(-1).aim.x));
});
test('fine pointing: a pinch still clicks', () => {
  const seen = watch({ precise: true }, [[900, finger(.5, .55)], [300, pinch(.5, .55)], [500, finger(.5, .55)]]);
  assert.deepStrictEqual(acts(seen), ['click']);
});

test('edge scroll: resting at the right edge repeats, the middle does nothing', () => {
  const at = acts(watch({ edges: true }, [[2200, finger(.85, .55)]]));
  assert.ok(at.length >= 3 && at.every(a => a === 'edgeright'), at.join());
  assert.deepStrictEqual(acts(watch({ edges: true }, [[2200, finger(.5, .55)]])), []);
  assert.deepStrictEqual(acts(watch({}, [[2200, finger(.85, .55)]])), []);
});

test('easy pinch: fingers that do not quite touch still click', () => {
  const steps = [[900, finger(.5, .55)], [300, hand(.5, .55, 'None', 'near-pinch')], [500, finger(.5, .55)]];
  assert.deepStrictEqual(acts(watch({}, steps)), []);
  assert.deepStrictEqual(acts(watch({ easy: true }, steps)), ['click']);
});

test('a reset forgets everything', () => {
  const m = X.wrap(G.create, { clutch: true });
  watch({}, [[1000, open(.5, .5)]], m); m.reset();
  assert.strictEqual(m.feed(finger(.5, .5), 5000).armed, false);
});
console.log('hand extras: ' + n + ' checks passed (' + dir + ')');
