// The rules in web/js/lock.js, people.js and folders.js that need no page. Run: node tests/people_test.js
global.window = {};
const store = () => ({ d: {}, getItem(k) { return k in this.d ? this.d[k] : null; }, setItem(k, v) { this.d[k] = String(v); }, removeItem(k) { delete this.d[k]; } });
global.localStorage = store();
require('../web/js/lock.js'); require('../web/js/people.js'); require('../web/js/folders.js');
const YM = window.YM, assert = require('assert');

(async () => {
  // players
  const P = YM.people, s = store();
  s.setItem('yutu-menu-recent', 'a'); s.setItem('yutu-menu-lock-1', 'L');
  const kept = P.capture(s);
  assert.deepStrictEqual(kept, { 'yutu-menu-recent': 'a' });
  s.setItem('yutu-menu-recent', 'b'); s.setItem('yutu-menu-studio-1', 'x');
  P.restore(s, kept);
  assert.deepStrictEqual(s.d, { 'yutu-menu-recent': 'a', 'yutu-menu-lock-1': 'L' });
  assert.ok(!P.own.includes('yutu-menu-lock-1') && !P.own.includes('yutu-menu-people-1'));
  assert.strictEqual(P.clean({}).list.length, 1);
  assert.strictEqual(P.clean({ current: 'zz', list: [{ id: 'p2', name: '  Ann   B ' }, { id: 3 }] }).current, 'p2');
  assert.strictEqual(P.clean({ list: [{ id: 'p2', name: '  Ann   B ' }] }).list[0].name, 'Ann B');

  // guest: everything the menu keeps is put back exactly, what the guest added is gone
  const g = store();
  Object.defineProperty(g, 'length', { get() { return Object.keys(this.d).length; } });
  g.key = function (i) { return Object.keys(this.d)[i]; };
  Object.entries({ 'yutu-menu-folders-1': 'F', 'yutu-menu-people-1': 'P', 'yutu-menu-lock-1': 'L', 'yutu-menu-timing': 'T', other: 'o' }).forEach(([k, v]) => g.setItem(k, v));
  const aside = P.takeAll(g);
  assert.deepStrictEqual(Object.keys(aside).sort(), ['yutu-menu-folders-1', 'yutu-menu-lock-1', 'yutu-menu-people-1']);
  g.removeItem('yutu-menu-folders-1'); g.setItem('yutu-menu-recent', 'guest'); g.setItem('yutu-menu-people-1', 'changed');
  g.setItem('yutu-menu-guest-1', 'marker'); g.setItem('yutu-menu-timing', 'T2');
  P.putAll(g, aside);
  assert.deepStrictEqual(g.d, { 'yutu-menu-people-1': 'P', 'yutu-menu-lock-1': 'L', 'yutu-menu-timing': 'T2', other: 'o', 'yutu-menu-guest-1': 'marker', 'yutu-menu-folders-1': 'F' });
  const own = { settings: { look: 'x' }, rows: { play: ['a', 'folder:1', 'b'], apps: [] }, pos: [2, 0], row: 0 };
  assert.deepStrictEqual(P.guestPrefs(own).rows.play, ['a', 'b']);
  assert.deepStrictEqual(own.rows.play, ['a', 'folder:1', 'b']);
  assert.strictEqual(P.guest(), false);

  // folders
  const F = YM.folders;
  const list = F.clean([{ id: 'folder:1', name: 'Study', ids: ['a', 'b', 'a', 'folder:2', 5] }, { id: 'folder:2', name: 'Music', ids: ['b', 'c'] },
                        { id: 'folder:1', name: 'Twice' }, { id: 'x', name: 'Bad' }]);
  assert.deepStrictEqual(list.map(f => f.ids), [['a', 'b'], ['c']]);
  assert.ok(F.put(list, 'folder:2', 'a'));
  assert.deepStrictEqual(list.map(f => f.ids), [['b'], ['c', 'a']]);
  assert.ok(!F.put(list, 'folder:2', 'folder:1') && !F.put(list, 'folder:9', 'a'));
  assert.deepStrictEqual(F.move(['a', 'b', 'c'], 'a', 2), ['b', 'c', 'a']);
  assert.deepStrictEqual(F.move(['a', 'b', 'c'], 'c', -4), ['c', 'a', 'b']);
  assert.deepStrictEqual(F.move(['a'], 'z', 0), ['a']);

  // folders against a stand-in row
  YM.state = { items: { a: { id: 'a', kind: 'app' }, b: { id: 'b', kind: 'game' } }, rows: [{ ids: ['a', 'b'], pos: 0 }] };
  const fid = F.create('Couch games'), row = () => YM.state.rows[0].ids;
  assert.deepStrictEqual(row(), ['a', 'b', fid]);
  F.add(fid, 'a'); F.add(fid, 'b');
  assert.deepStrictEqual(row(), [fid]);
  assert.strictEqual(YM.state.items[fid].info, 'Folder · 2 apps');
  F.take(fid, 'a'); assert.deepStrictEqual(row(), [fid, 'a']);
  F.remove(fid); assert.deepStrictEqual(row(), ['b', 'a']);
  assert.ok(!(fid in YM.state.items));

  // lock
  const L = YM.lock;
  assert.ok(L.goodCode('1234') && L.goodCode('12345678') && !L.goodCode('123') && !L.goodCode('12a4'));
  assert.ok(!L.isSet() && !L.locked() && !L.stop(() => {}));
  assert.strictEqual(await L.set('12'), false);
  assert.strictEqual(await L.set('2580'), true);
  const saved = localStorage.getItem('yutu-menu-lock-1');
  assert.ok(!saved.includes('2580') && JSON.parse(saved).salt.length === 32 && L.locked());
  await L.set('2580');
  assert.notStrictEqual(JSON.parse(localStorage.getItem('yutu-menu-lock-1')).hash, JSON.parse(saved).hash);   // new salt each time
  assert.strictEqual((await L.check('0000')).ok, false);
  assert.strictEqual((await L.check('2580')).ok, true);
  assert.ok(!L.locked()); L.lockNow(); assert.ok(L.locked());
  for (let i = 0; i < 4; i++) assert.strictEqual((await L.check('1111')).wait, 0);
  assert.strictEqual((await L.check('1111')).wait, 30);
  assert.strictEqual((await L.check('2580')).ok, false);                  // even the right code waits
  L.remove(); assert.ok(!L.isSet());

  // moving about the panel: a 3 by 2 block with one wide button under it
  const box = (l, t, w = 10) => ({ left: l, top: t, width: w, height: 10 });
  const r = [box(0, 0), box(20, 0), box(40, 0), box(0, 20), box(20, 20), box(40, 20), box(0, 40, 50)];
  const n = YM.panel.nearest;
  assert.strictEqual(n(r, 0, 'right'), 1); assert.strictEqual(n(r, 1, 'down'), 4); assert.strictEqual(n(r, 4, 'down'), 6);
  assert.strictEqual(n(r, 6, 'up'), 4); assert.strictEqual(n(r, 0, 'left'), 0); assert.strictEqual(n(r, -1, 'down'), 0);
  assert.strictEqual(YM.panel.act('ok'), false);                          // no panel: the menu keeps the action
  console.log('players, folders and lock checks passed');
})().catch(e => { console.error(e); process.exit(1); });
