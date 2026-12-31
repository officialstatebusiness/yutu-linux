// Pinch to drag onto a folder (idea 59): senses.js sends 'yutu-drop' on what is under the hand when the fingers open.
// folders.js hears it first and puts a game or an app into the folder; anything else still moves along the row
// (menu.js's own listener on the panel). A tiny event system keeps the real order: window first, then the panel.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const same = (a, b, m) => assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b, m);   // values from the page's own realm

function page() {
  const caps = {}, storage = { d: {}, getItem(k) { return this.d[k] || null; }, setItem(k, v) { this.d[k] = v; } };
  const toasts = [], moved = [];
  const box = { localStorage: storage, setTimeout, document: { createElement: () => ({}), body: {} },
    addEventListener(type, f, capture) { if (capture) (caps[type] = caps[type] || []).push(f); } };
  box.window = box;
  const items = { 'app:game1': { id: 'app:game1', kind: 'game', title: 'Night River' }, 'app:web': { id: 'app:web', kind: 'app', title: 'Web' },
    'link:0': { id: 'link:0', kind: 'link', title: '' } };
  box.YM = { state: { ready: true, items, rows: [{ ids: ['app:game1', 'app:web'], tiles: [] }] },
    menu: { toast: (w) => toasts.push(w), refresh() { tiles(); } } };
  function el(item) {   // a panel and a child inside it (the hand's point usually lands on a child)
    const panel = { cls: 'tile', item, listeners: [], closest(sel) { return sel === '.tile' ? this : null; } };
    panel.child = { parent: panel, closest(sel) { return panel.closest(sel); } };
    panel.listeners.push((ev) => moved.push([ev.detail.id, item.id]));   // menu.js: moveTile(id, onto)
    return panel;
  }
  function tiles() { const S = box.YM.state; S.rows[0].tiles = S.rows[0].ids.map((id) => ({ item: S.items[id], el: el(S.items[id]) })); }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/js/folders.js'), 'utf8'), box);
  tiles();
  function drop(onId, carried, { child = true } = {}) {   // dispatchEvent: capture on window, then the target's own
    const t = box.YM.state.rows[0].tiles.filter((x) => x.item.id === onId)[0], target = child ? t.el.child : t.el;
    let stopped = false;
    const ev = { type: 'yutu-drop', target, detail: { id: carried }, stopPropagation() { stopped = true; } };
    (caps['yutu-drop'] || []).forEach((f) => !stopped && f(ev));
    if (!stopped) t.el.listeners.forEach((f) => f(ev));
  }
  return { YM: box.YM, drop, toasts, moved, row: () => box.YM.state.rows[0].ids };
}

// a game let go over a folder goes into it and leaves the row; the row's "move beside" never runs
let P = page(); const F = P.YM.folders, fid = F.create('Couch games');
P.drop(fid, 'app:game1');
same(F.list()[0].ids, ['app:game1']);
same(P.row(), ['app:web', fid]);
same(P.moved, [], 'not also moved along the row');
same(P.toasts, ['Night River moved into Couch games.']);
// an app too, and when the point lands on the panel itself
P.drop(fid, 'app:web', { child: false });
same(F.list()[0].ids, ['app:game1', 'app:web']);
same(P.row(), [fid]);

// a folder carried onto a folder, or a game onto a game, still just moves along the row
P = page(); const G = P.YM.folders, a = G.create('Study'), b = G.create('Music');
P.drop(a, b); P.drop('app:game1', 'app:web'); P.drop(a, 'link:0'); P.drop(a, 'nothing:here');
same(P.moved, [[b, a], ['app:web', 'app:game1'], ['link:0', a], ['nothing:here', a]]);
same(G.list().map((f) => f.ids), [[], []]);

// a full folder keeps its 60 and says so; the game stays in the row
P = page(); const H = P.YM.folders, full = H.create('Films');
for (let i = 0; i < 60; i++) { P.YM.state.items['app:x' + i] = { id: 'app:x' + i, kind: 'app', title: 'X' + i }; H.add(full, 'app:x' + i); }
P.drop(full, 'app:game1');
assert.strictEqual(H.list()[0].ids.length, 60);
assert.ok(P.row().indexOf('app:game1') >= 0);
assert.strictEqual(P.toasts.pop(), 'Films is full.');
console.log('folder drop checks passed');
