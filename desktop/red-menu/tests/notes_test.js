// The rules in web/js/notes.js, shelf.js and finder.js that need no page. Run: node tests/notes_test.js
global.window = {};
require('../web/js/notes.js'); require('../web/js/shelf.js'); require('../web/js/finder.js');
const YM = window.YM, assert = require('assert');

// notes
const N = YM.notes;
assert.strictEqual(N.key, 'yutu-menu-notes-1');
let all = N.put({}, 'g1', '  chapter\n 3 ', 'find the key', 100);
assert.deepStrictEqual(all, { g1: { w: 'chapter 3', n: 'find the key', at: 100 } });
assert.strictEqual(N.words(all.g1), 'Got to: chapter 3 · Next: find the key');
assert.strictEqual(N.words({ w: '', n: 'rest' }), 'Next: rest');
assert.deepStrictEqual(N.put(all, 'g1', ' ', '', 200), {});
assert.deepStrictEqual(N.clean({ a: 5, b: { w: '' }, c: null }), {});
assert.strictEqual(N.put({}, 'g', 'x'.repeat(999), '', 1).g.w.length, 140);
let many = {};
for (let i = 0; i < 300; i++) many = N.put(many, 'game' + i, 'w'.repeat(140), 'n'.repeat(140), i + 1);
assert.ok(JSON.stringify(many).length <= 18000 && many.game299 && !many.game0);

// shelf
const S = YM.shelf, day = 86400000, now = 1000 * day;
const games = ['a', 'b', 'c'].map((id) => ({ id, kind: 'game' })).concat({ id: 'x', kind: 'app' });
const got = S.pick(games, { a: now - day, b: now - 40 * day }, now, () => 0.5);
assert.deepStrictEqual(got.map((g) => g.item.id).sort(), ['b', 'c']);
assert.strictEqual(got.find((g) => g.item.id === 'b').why, 'Last opened from this menu 40 days ago');
assert.strictEqual(got.find((g) => g.item.id === 'c').why, 'Not opened from this menu yet');
assert.strictEqual(S.pick(games, { a: now, b: now, c: now }, now).length, 0);
assert.strictEqual(S.pick(games, { a: 'junk', b: -4 }, now).length, 3);
const six = 'abcdef'.split('').map((id) => ({ id, kind: 'game' }));
const others = S.pick(six, {}, now, Math.random, ['a', 'b', 'c', 'd']).map((g) => g.item.id);
assert.ok(others.includes('e') && others.includes('f') && others.length === 4);

// finder
const F = YM.finder;
assert.strictEqual(F.matchSettings('wifi')[0].label, 'Wi-Fi');
assert.strictEqual(F.matchSettings('volume')[0].label, 'Sound');
assert.ok(F.matchSettings('bright').some((s) => s.label === 'Brightness' && s.where === 'quick'));
assert.deepStrictEqual(F.matchSettings('a'), []);
assert.deepStrictEqual(F.matchSettings('zzzz'), []);
assert.ok(F.matchSettings('s').length === 0 && F.matchSettings('se').length <= 6);
assert.strictEqual(F.cleanHeard('crystal search for tea notes'), 'tea notes');
assert.strictEqual(F.cleanHeard('find [unk] moon'), 'moon');
assert.strictEqual(F.listening(), false);

console.log('notes, shelf and finder rules: ok');
