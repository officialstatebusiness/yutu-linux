// The calendar rules in web/js/seasons.js, with the real lunar date from web/js/data.js. Run: node tests/seasons_test.js
global.window = {};
global.localStorage = { d: {}, getItem(k) { return this.d[k] || null; }, setItem(k, v) { this.d[k] = v; } };
require('../web/js/data.js');
require('../web/js/seasons.js');
const S = window.YM.seasons, lunar = window.YM.lunarDate, assert = require('assert');
const on = (y, m, d) => S.season(new Date(y, m - 1, d, 12), lunar);
// Lunar new year 2028 falls on 26 January.
assert.strictEqual(on(2028, 1, 24), 'winter');
assert.strictEqual(on(2028, 1, 25), 'newyear');     // the eve
assert.strictEqual(on(2028, 1, 26), 'newyear');
assert.strictEqual(on(2028, 2, 9), 'newyear');      // the fifteenth day
assert.strictEqual(on(2028, 2, 10), 'winter');
// 2027: the new moon is minutes before midnight in China and computers' calendar tables differ by a day, so only the days both agree on.
assert.strictEqual(on(2027, 2, 6), 'newyear');
assert.strictEqual(on(2027, 2, 7), 'newyear');
assert.strictEqual(on(2027, 2, 3), 'winter');
assert.strictEqual(on(2026, 12, 25), 'winter');
assert.strictEqual(on(2027, 4, 1), 'spring');
assert.strictEqual(on(2027, 7, 1), 'summer');
assert.strictEqual(on(2027, 10, 1), 'autumn');
assert.strictEqual(S.season(new Date(2027, 1, 6), () => ''), 'winter');   // no old calendar on this computer
assert.ok(S.on());
S.set(false); assert.ok(!S.on()); assert.strictEqual(localStorage.getItem('yutu-menu-season-1'), '{"on":false}');
console.log('season checks passed');
