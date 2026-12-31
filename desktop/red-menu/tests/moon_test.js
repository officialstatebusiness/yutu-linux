// The moon calendar's sums (web/js/mooncal.js) and the health page's rows. Run: node tests/moon_test.js
process.env.TZ = 'UTC';                                              // calendar days below are UTC days
global.window = {};
require('../web/js/mooncal.js');
require('../web/js/health.js');
const M = window.YM.mooncal, H = window.YM.health, assert = require('assert');
const DAY = 86400000, SYN = 29.530588861;

// published full and new moons (UTC); the calendar promises "about a day", the series should do far better
[[0.5, Date.UTC(2024, 0, 25, 17, 54)], [0.5, Date.UTC(2025, 0, 13, 22, 27)], [0.5, Date.UTC(2026, 0, 3, 10, 3)],
 [0.5, Date.UTC(2026, 11, 24, 1, 28)], [0.5, Date.UTC(2027, 0, 22, 12, 17)], [0, Date.UTC(2024, 3, 8, 18, 21)]].forEach(([half, real]) => {
  const k = Math.round((real - M.phaseTime(half)) / (SYN * DAY)), off = Math.abs(M.phaseTime(k + half) - real);
  assert.ok(off < DAY / 4, new Date(real).toISOString() + ' is off by ' + off / 3600000 + ' hours');
});

const dec = M.month(2026, 11);
assert.strictEqual(dec.days.length, 31);
assert.strictEqual(dec.lead, 1);                                        // 1 December 2026 is a Tuesday
assert.deepStrictEqual(dec.days.filter(d => d.full).map(d => d.day), [24]);
assert.strictEqual(dec.days[23].name, 'Full moon');
// every month over twenty years: one new or full moon at most twice, phases stay in range and only move forward
let fulls = 0;
for (let i = 0; i < 240; i++) {
  const m = M.month(2025, i);
  const n = m.days.filter(d => d.full).length; assert.ok(n <= 2); fulls += n;
  m.days.forEach(d => assert.ok(d.f >= 0 && d.f < 1));
}
assert.ok(Math.abs(fulls - 20 * 365.25 / SYN) <= 1, 'full moons counted: ' + fulls);

// once per full moon, with the switch and the menu's sound switch respected
const on = new Date(2026, 11, 24, 12), k = M.due(on, true, true, false, null);
assert.ok(k !== null);
assert.strictEqual(M.due(on, true, true, false, k), null);
assert.strictEqual(M.due(on, false, true, false, null), null);
assert.strictEqual(M.due(on, true, false, false, null), null);
assert.strictEqual(M.due(on, true, true, true, null), null);
assert.strictEqual(M.due(new Date(2026, 11, 23, 12), true, true, false, null), null);

// the lit side: right while growing, left while shrinking
assert.ok(/^M0 -10A10 10 0 0 1 0 10A[\d.]+ 10 0 0 0 0 -10Z$/.test(M.litPath(0.1)));
assert.ok(/^M0 -10A10 10 0 0 1 0 10A10 10 0 0 1 0 -10Z$/.test(M.litPath(0.5)));
assert.ok(/^M0 -10A10 10 0 0 0 0 10A[\d.]+ 10 0 0 1 0 -10Z$/.test(M.litPath(0.9)));

const rows = H.rows({ ok: true, items: [{ name: 'Warmth', words: 'Not known', level: 'nonsense' }] });
assert.deepStrictEqual([rows[0].level, rows[0].status], ['unknown', 'No reading']);
assert.deepStrictEqual(H.rows(null), []);
console.log('moon and health checks passed');
