// The tea cup: real figures pour it to the figure; with no figures it keeps its timed pour; the wait always ends.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const box = { window: {}, document: {}, setTimeout };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/js/teaload.js'), 'utf8'), box);
const T = box.window.YM.teaload;

function card() {
  const classes = new Set(['moonwait', 'teaload']), vars = {};
  const spot = { classList: { add: (c) => classes.add(c), toggle: (c, y) => (y ? classes.add(c) : classes.delete(c)), contains: (c) => classes.has(c) },
    style: { setProperty: (k, v) => { vars[k] = v; } } };
  return { isConnected: true, classes, vars, querySelector: (q) => (q === '.moonwait.teaload' ? spot : null) };
}
const flush = () => new Promise((r) => setImmediate(r));

(async () => {
  // fill: the first figure stops the timed pour (class "measured"), full hides the stream
  const c = card();
  assert.ok(!T.fill(c, NaN) && !c.classes.has('measured'), 'no figure, no change');
  assert.ok(T.fill(c, 0.4)); assert.ok(c.classes.has('measured')); assert.strictEqual(c.vars['--tea'], '0.4'); assert.ok(!c.classes.has('full'));
  T.fill(c, 1.7); assert.strictEqual(c.vars['--tea'], '1'); assert.ok(c.classes.has('full'));

  // follow: asks again while the server follows, pours each figure, ends once
  const answers = [{ ok: true, following: true, percent: null, end: null }, { ok: true, following: true, percent: 30, end: null },
    { ok: true, following: true, percent: 80, end: null }, { ok: true, following: true, percent: 100, end: 'ready' }];
  const d = card(), seen = [], ended = []; let asked = 0;
  const later = (f) => { seen.push(d.vars['--tea']); setImmediate(f); };
  T.follow(d, () => answers[asked++], (why) => ended.push(why), 500, later);
  for (let i = 0; i < 10; i++) await flush();
  assert.strictEqual(asked, 4);
  assert.deepStrictEqual(seen, [undefined, '0.3', '0.8'], 'the cup stands at each figure in turn');
  assert.strictEqual(d.vars['--tea'], '1'); assert.deepStrictEqual(ended, ['ready'], 'ends once, when the game is ready');

  // nothing reports: no figure ever, the timed pour is left alone, and the wait still ends
  const e = card(), endedE = [];
  const quiet = [{ ok: true, following: true, percent: null, end: null }, { ok: true, following: true, percent: null, end: 'gave-up' }]; let q = 0;
  T.follow(e, () => quiet[q++], (why) => endedE.push(why), 500, (f) => setImmediate(f));
  for (let i = 0; i < 10; i++) await flush();
  assert.ok(!e.classes.has('measured'), 'the timed pour stays'); assert.deepStrictEqual(endedE, ['gave-up']);

  // the stand-in, an old server or a failed ask: ends at once ("gone"); a closed card stops asking
  for (const answer of [() => ({ ok: false, error: 'Unknown request.' }), () => null, () => Promise.reject(new Error('x')), () => ({ ok: true, following: false })]) {
    const f = card(), why = [];
    T.follow(f, answer, (w) => why.push(w), 500, () => assert.fail('should not ask again'));
    for (let i = 0; i < 4; i++) await flush();
    assert.deepStrictEqual(why, ['gone']);
  }
  const g = card(), whyG = []; g.isConnected = false; let askedG = 0;
  T.follow(g, () => { askedG++; return {}; }, (w) => whyG.push(w));
  assert.deepStrictEqual([askedG, whyG], [0, ['closed']]);
  // the play-time note wraps api.launch: it must pass "follow" on, or the cup never gets a figure (found in the page)
  const got = [], ls = { d: {}, getItem(k) { return this.d[k] || null; }, setItem(k, v) { this.d[k] = v; } };
  const pb = { window: { YM: { api: { launch: (...a) => { got.push(a); return Promise.resolve({ ok: true }); } },
    state: { items: { g1: { id: 'g1', kind: 'game', title: 'G' }, a1: { id: 'a1', kind: 'app', title: 'A' } } } } }, localStorage: ls, setTimeout, setInterval() {}, Date };
  pb.window.window = pb.window; pb.window.addEventListener = () => {};
  pb.document = { querySelector: () => null, addEventListener() {}, hidden: false };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/js/playtime.js'), 'utf8'), pb);
  assert.notStrictEqual(pb.window.YM.api.launch.toString().indexOf('T.load'), -1, 'the play-time wrapper is in place');
  await pb.window.YM.api.launch('g1', true); await pb.window.YM.api.launch('a1', true); await pb.window.YM.api.launch('g1');
  assert.deepStrictEqual(got, [['g1', true], ['a1', true], ['g1']], 'every argument reaches the real launch');
  console.log('teaload ok');
})().catch((e) => { console.error(e); process.exit(1); });
