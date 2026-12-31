// The rules in web/js/playtime.js and saver.js that need no page. Run: node tests/play_test.js
global.window = {};
global.localStorage = { d: {}, getItem(k) { return this.d[k] || null; }, setItem(k, v) { this.d[k] = v; } };
require('../web/js/playtime.js');
require('../web/js/saver.js');
const T = window.YM.playtime, S = window.YM.saver, assert = require('assert');
const min = 60000, noon = new Date(2026, 11, 25, 12, 0).getTime(), game = { id: 'g1', title: 'Game One' };

// a session is measured only when the same run of the service saw both ends
let d = T.clean(null);
assert.strictEqual(d.remind, false, 'the reminder starts off');
T.open(d, game, noon, 'a');
assert.strictEqual(T.close(d, noon + 20 * min, 'a').secs, 1200);
assert.strictEqual(d.session, null);
assert.strictEqual(T.close(d, noon, 'a'), null);
T.open(d, game, noon, 'a');
assert.strictEqual(T.close(d, noon + 20 * min, 'b').secs, null, 'service restarted: not known');
T.open(d, game, noon, 'a');
assert.strictEqual(T.close(d, noon + 13 * 60 * min, 'a').secs, null, 'too long: not known');
T.open(d, game, noon, 'a');
assert.strictEqual(T.close(d, noon - min, 'a').secs, null, 'clock went backwards: not known');

// a second start with no return in between invents nothing
d = T.clean(null);
T.open(d, game, noon, 'a'); T.open(d, { id: 'g2', title: 'Two' }, noon + 30 * min, 'a');
assert.deepStrictEqual(d.log.map(r => r.secs), [null]);
assert.strictEqual(d.last.id, 'g2');

// today and the stretch
d = T.clean(null);
T.open(d, game, noon - 24 * 60 * min, 'a'); T.close(d, noon - 23 * 60 * min, 'a');
T.open(d, game, noon, 'a'); T.close(d, noon + 40 * min, 'a');
T.open(d, game, noon + 45 * min, 'a'); T.close(d, noon + 75 * min, 'a');
assert.strictEqual(T.today(d, noon + 80 * min), 70 * 60);
assert.strictEqual(T.stretch(d).secs, 70 * 60, 'a short gap keeps the stretch, yesterday does not join');
assert.strictEqual(T.due(d, noon + 76 * min), 0, 'off: no reminder');
d.remind = true;
assert.strictEqual(T.due(d, noon + 100 * min), 0, 'already rested');
assert.strictEqual(T.due(d, noon + 76 * min), 70 * 60);
assert.strictEqual(T.due(d, noon + 76 * min), 0, 'said once');

assert.strictEqual(T.words(null), 'not known');
assert.strictEqual(T.words(30), 'less than a minute');
assert.strictEqual(T.words(14 * 60 + 59), '14 min');
assert.strictEqual(T.words(3900), '1 h 5 min');
assert.strictEqual(T.words(7200), '2 h');
assert.notStrictEqual(T.mark('one'), T.mark('two'));
assert.strictEqual(T.clean({ every: 7, log: 'x' }).every, 60);

// the launch wrapper's storage survives a broken value
localStorage.setItem('yutu-menu-play-1', '{broken');
assert.strictEqual(T.load().session, null);

// screensaver: never more than 30 frames a second, on any screen
for (const hz of [30, 60, 75, 120, 144, 240]) {
  let due = 0, frames = 0;
  for (let i = 1; i <= hz * 10; i++) { const n = S.nextFrame(due, i * 1000 / hz); if (n !== null) { due = n; frames++; } }
  assert.ok(frames <= 302 && frames >= 200, hz + ' Hz drew ' + frames / 10);
}
const stars = S.makeStars(20, Math.random);
for (let i = 0; i < 2000; i++) stars.forEach(s => S.drift(s, 0.2));
assert.ok(stars.every(s => s.x >= 0 && s.x < 1 && s.y >= 0 && s.y < 1));
const h = S.hands(new Date(2026, 11, 25, 15, 30, 0));
assert.ok(Math.abs(h.minute - Math.PI) < 1e-9 && Math.abs(h.hour - 3.5 / 12 * 2 * Math.PI) < 1e-9);
console.log('play checks passed');
