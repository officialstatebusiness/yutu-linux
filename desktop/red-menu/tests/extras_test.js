// The rules in web/js/extras.js that need no page. Run: node tests/extras_test.js
global.window = {};
global.localStorage = { d: {}, getItem(k) { return this.d[k] || null; }, setItem(k, v) { this.d[k] = v; } };
require('../web/js/extras.js');
const X = window.YM.extras, assert = require('assert');
const items = { a: { kind: 'app' }, g1: { kind: 'game' }, g2: { kind: 'game' }, 'app:org.yutu.GameMenu': { kind: 'app' } };
assert.deepStrictEqual(X.arrange(['a', 'g1', 'g2'], items, { g2: 5, g1: 3, a: 9 }), ['g2', 'g1', 'a']);
assert.deepStrictEqual(X.home(['app:org.yutu.GameMenu', 'a', 'g1'], items), ['a', 'g1']);
const now = new Date(2026, 11, 25, 1, 0).getTime();
assert.strictEqual(X.playedWords(new Date(2026, 11, 24, 23, 0).getTime(), now), 'Played yesterday');
assert.strictEqual(X.playedWords(now, now), 'Played today');
assert.strictEqual(X.playedWords(undefined, now), '');
assert.ok(X.night(23) && X.night(6) && !X.night(7) && !X.night(21));
assert.ok(X.low({ percent: 10, state: 'discharging' }) && !X.low({ percent: 10, state: 'charging' }) && !X.low(null) && !X.low({ percent: 80 }));
console.log('extras checks passed');
