/* Checks for the gesture and voice logic with made-up hands and sentences. Run: node tests/senses_test.js */
'use strict';
const fs = require('fs'), path = require('path'), assert = require('assert');
global.window = {};
for (const f of ['gestures.js', 'kristal.js', 'face.js']) eval(fs.readFileSync(path.join(__dirname, '..', 'web', 'js', f), 'utf8'));
const G = window.YM.gestures, K = window.YM.kristal;

/* A hand centred at (x, y) of the screen (already flipped back into camera terms). */
function hand(x, y, gesture, shape) {
  const cx = 1 - x, p = [];
  const put = (i, dx, dy) => { p[i] = { x: cx + dx, y: y + dy }; };
  for (let i = 0; i < 21; i++) put(i, 0, 0);
  put(0, 0, .10); put(5, -.04, -.02); put(9, 0, -.02); put(13, .03, -.02); put(17, .06, -.01);
  if (shape === 'pinch') { put(4, -.05, -.09); put(8, -.045, -.092); }
  else if (shape === 'fist') { put(4, -.02, .01); put(8, -.015, .015); }
  else { put(4, -.12, -.02); put(8, -.05, -.15); }
  if (shape === 'point' || shape === 'point-pinch') { put(6, -.045, -.07); put(10, 0, -.07); put(14, .03, -.07); put(18, .06, -.06); put(12, 0, -.02); put(16, .03, -.01); put(20, .06, 0); }
  if (shape === 'point' || shape === 'point-pinch') put(7, -.048, -.11);
  if (shape === 'point-pinch') { put(8, -.05, -.092); put(4, -.052, -.09); put(7, -.049, -.085); }
  if (shape === 'point') put(8, -.05, -.15);
  if (shape === 'fist') { put(6, -.04, -.05); put(7, -.02, -.02); }
  return { points: p, gesture: gesture || 'None', score: .9 };
}
/* plays [ms, hand] steps at 66 ms a frame and returns every action */
function play(steps) {
  const m = G.create(), acts = []; let now = 1000;
  for (const [ms, at] of steps) for (let t = 0; t < ms; t += 66, now += 66)
    acts.push(...m.feed(typeof at === 'function' ? at(t / ms) : at, now).acts);
  return acts;
}
const open = (x, y) => hand(x, y, 'Open_Palm'), pinch = (x, y) => hand(x, y, 'None', 'pinch');
let n = 0; const test = (name, fn) => { fn(); n++; };

test('a resting open hand does nothing', () => assert.deepStrictEqual(play([[2000, open(.5, .5)]]), []));
test('flick right', () => assert.deepStrictEqual(play([[500, open(.3, .5)], [200, t => open(.3 + .35 * t, .5)], [800, open(.65, .5)]]), ['right']));
test('flick left', () => assert.deepStrictEqual(play([[500, open(.7, .5)], [200, t => open(.7 - .35 * t, .5)], [800, open(.35, .5)]]), ['left']));
test('flick up', () => assert.deepStrictEqual(play([[500, open(.5, .7)], [200, t => open(.5, .7 - .3 * t)], [800, open(.5, .4)]]), ['up']));
test('the hand coming back is ignored', () => assert.deepStrictEqual(play([[500, open(.3, .5)], [200, t => open(.3 + .35 * t, .5)], [200, t => open(.65 - .35 * t, .5)], [800, open(.3, .5)]]), ['right']));
test('a hand moving slowly does nothing', () => assert.deepStrictEqual(play([[500, open(.2, .5)], [3000, t => open(.2 + .5 * t, .5)]]), []));
test('pinch and let go opens', () => assert.deepStrictEqual(play([[500, open(.5, .5)], [260, pinch(.5, .5)], [500, hand(.5, .5)]]), ['ok']));
test('pinch and drag steps along and does not open', () => {
  const acts = play([[500, open(.3, .5)], [1200, t => pinch(.3 + .21 * t, .5)], [400, hand(.51, .5)]]);
  assert.deepStrictEqual(acts, ['right', 'right', 'right']);
});
test('a fist held is back, once', () => assert.deepStrictEqual(play([[2500, hand(.5, .5, 'Closed_Fist', 'fist')]]), ['back']));
test('two fingers held is the menu', () => assert.deepStrictEqual(play([[2000, hand(.5, .5, 'Victory')]]), ['menu']));
test('a short sign does nothing', () => assert.deepStrictEqual(play([[600, hand(.5, .5, 'Victory')], [500, null]]), []));
test('no hand, nothing', () => assert.deepStrictEqual(play([[1000, null]]), []));

const finger = (x, y) => hand(x, y, 'Pointing_Up', 'point');
function watch(steps) {
  const m = G.create(); let now = 1000; const all = [];
  for (const [ms, at] of steps) for (let t = 0; t < ms; t += 66, now += 66) all.push(m.feed(typeof at === 'function' ? at(t / ms) : at, now));
  return all;
}
test('pointing gives a pointer and no moves', () => {
  const seen = watch([[500, finger(.3, .5)], [600, t => finger(.3 + .4 * t, .5)], [500, finger(.7, .5)]]);
  assert.deepStrictEqual(seen.flatMap(s => s.acts), []);
  assert.ok(seen.at(-1).aim.x > seen[6].aim.x, 'moves right with the hand');
});
test('pinch while pointing clicks where it pointed', () => {
  const seen = watch([[800, finger(.5, .5)], [260, hand(.5, .5, 'None', 'point-pinch')], [500, finger(.5, .5)]]);
  assert.deepStrictEqual(seen.flatMap(s => s.acts), ['click']);
  assert.ok(seen.find(s => s.acts.length).aim);
});
test('an open hand has no pointer', () => assert.ok(watch([[1000, open(.5, .5)]]).every(s => !s.aim)));

test('the corners can be reached without leaving the picture', () => {
  const low = watch([[1500, finger(.19, .35)]]).at(-1).aim, high = watch([[1500, finger(.81, .80)]]).at(-1).aim;
  assert.ok(low.x < .03 && low.y < .03 && high.x > .97 && high.y > .97, JSON.stringify([low, high]));
});
test('a trembling hand gives a steady pointer', () => {
  const seen = watch([[3000, t => finger(.5 + (Math.floor(t * 45) % 2 ? .006 : -.006), .55)]]).slice(20).map(s => s.aim.x);
  assert.ok(Math.max(...seen) - Math.min(...seen) < .012, String(Math.max(...seen) - Math.min(...seen)));
});

test('after pointing, a pinch never counts as "open"', () => {
  const acts = play([[800, finger(.5, .55)], [900, open(.5, .5)], [260, pinch(.5, .5)], [500, hand(.5, .5)]]);
  assert.ok(!acts.includes('ok'), acts.join());
});
test('the pointer keeps up with a moving hand', () => {
  const seen = watch([[600, finger(.4, .55)], [600, t => finger(.4 + .2 * t, .55)]]);
  const want = (0.6 - 0.3 + 0.02) / 0.4;                  /* where the last knuckles really are, on the screen */
  assert.ok(want - seen.at(-1).aim.x < .1, String(want - seen.at(-1).aim.x));
});

const tight = (x, y, sign) => hand(x, y, sign || 'None', 'point-pinch');
test('a pinch held a long time is one long press, not a click', () => assert.deepStrictEqual(play([[800, finger(.5, .55)], [2000, tight(.5, .55)], [500, finger(.5, .55)]]), ['long']));
test('a short pinch clicks when let go', () => assert.deepStrictEqual(play([[800, finger(.5, .55)], [300, tight(.5, .55)], [400, finger(.5, .55)]]), ['click']));
test('a pinch the model calls a fist still clicks', () => assert.deepStrictEqual(play([[800, finger(.5, .55)], [400, tight(.5, .55, 'Closed_Fist')], [400, finger(.5, .55)]]), ['click']));
test('a real fist after pointing is back, not a click', () => assert.deepStrictEqual(play([[800, finger(.5, .55)], [1500, hand(.5, .55, 'Closed_Fist', 'fist')]]), ['back']));
test('a nearly closed pinch is enough', () => {
  const nearly = tight(.5, .55); nearly.points[4] = { x: nearly.points[4].x + .05, y: nearly.points[4].y };
  assert.deepStrictEqual(play([[800, finger(.5, .55)], [400, nearly], [400, finger(.5, .55)]]), ['click']);
});
test('two pinches are two clicks', () => assert.deepStrictEqual(play([[800, finger(.5, .55)], [300, tight(.5, .55)], [600, finger(.5, .55)], [300, tight(.5, .55)], [400, finger(.5, .55)]]), ['click', 'click']));

test('pointing calibration replaces the default reach', () => {
  const m = G.create({ aimModel: f => ({ x: 1 - f[0], y: .25 }) }); let last;
  for (let now = 1000; now < 2500; now += 66) last = m.feed(finger(.3, .55), now);
  assert.ok(Math.abs(last.aim.x - .7) < .08 && Math.abs(last.aim.y - .25) < .01 && last.feat.length === 4, JSON.stringify(last.aim));
});

test('a hand on the arm counts, a stray one does not', () => {
  const body = []; for (let i = 0; i < 33; i++) body[i] = { x: .5, y: .9, visibility: .9 };
  Object.assign(body[11], { x: .62, y: .5 }); Object.assign(body[12], { x: .38, y: .5 });
  Object.assign(body[13], { x: .75, y: .7 }); Object.assign(body[15], { x: .72, y: .5 });
  Object.assign(body[14], { x: .25, y: .7 }); Object.assign(body[16], { x: .28, y: .5 });
  const at = (x, y) => [{ x, y }];
  assert.strictEqual(G.arm(at(.72, .51), body), 'Left');
  assert.strictEqual(G.arm(at(.29, .49), body), 'Right');
  assert.strictEqual(G.arm(at(.5, .1), body), null);
  body[15].visibility = .1; assert.strictEqual(G.arm(at(.73, .52), body), 'Left', 'wrist hidden, forearm still known');
  assert.strictEqual(G.arm(at(.5, .1), null), '', 'no body seen: nothing is ignored');
});

test('a quick pinch with the fingers only half opened after is a click, not a long press', () => {
  const half = tight(.5, .55), p = half.points, size = Math.hypot(p[0].x - p[9].x, p[0].y - p[9].y);
  p[4] = { x: p[8].x + size * .4, y: p[8].y };
  assert.deepStrictEqual(play([[800, finger(.5, .55)], [250, tight(.5, .55)], [1500, half]]), ['click']);
});

test('three fingers pushed closer zoom in, pulled away zoom out, and do nothing else', () => {
  const three = scale => {
    const h = open(.5, .5), p = h.points, w = p[0], at = (i, dx, dy) => { p[i] = { x: p[0].x + dx, y: p[0].y + dy }; };
    [[6, -.045, -.17], [8, -.05, -.25], [10, 0, -.17], [12, 0, -.25], [14, .03, -.17], [16, .035, -.25], [18, .06, -.16], [20, .06, -.10]].forEach(a => at(a[0], a[1], a[2]));
    h.points = p.map(q => ({ x: w.x + (q.x - w.x) * scale, y: w.y + (q.y - w.y) * scale })); h.world = undefined; h.gesture = 'None';
    return h;
  };
  const acts = play([[700, three(1)], [1400, three(1.25)], [300, three(.95)], [300, finger(.5, .55)]]);
  assert.deepStrictEqual(acts, ['zoomin', 'zoomout']);
  assert.deepStrictEqual(play([[700, three(1)], [300, three(1.25)], [300, three(1)], [300, three(1.25)]]), ['zoomin'], 'a hand bouncing does not pump the zoom');
});

const items = ['Aether Circuit', 'What Remains', 'EPIC PDF', 'Grammar Tree', 'Askaroo', 'Files', 'Web Browser'].map((title, i) => ({ id: 'i' + i, title }));
const get = s => K.understand(K.unname(s).rest, items);
test('name is taken off', () => assert.deepStrictEqual(K.unname('hey crystal open files'), { named: true, rest: 'open files' }));
test('talk without the name is marked so', () => assert.strictEqual(K.unname('go left').named, false));
test('moves and counts', () => { assert.strictEqual(get('crystal go left').act, 'left'); assert.strictEqual(get('right three times').n, 3); });
test('opening by name', () => { assert.strictEqual(get('open aether circuit').id, 'i0'); assert.strictEqual(get('open aether').id, 'i0'); assert.strictEqual(get('play what remains').id, 'i1');
  assert.strictEqual(get('open epic p d f').id, 'i2'); assert.strictEqual(get('start the grammar tree').id, 'i3'); });
test('an unknown name opens nothing', () => assert.strictEqual(get('open the refrigerator').verb, 'unknown-app'));
test('ordinary talk is not an order', () => { assert.strictEqual(get('i think we should go left at the store'), null); assert.strictEqual(get('[unk]'), null); });
test('power is only ever a question', () => assert.deepStrictEqual({ verb: get('shut down').verb, value: get('shut down').value }, { verb: 'power', value: 'shutdown' }));
test('the word list has the names', () => { const w = K.vocabulary(items); for (const x of ['crystal', 'aether', 'open', 'volume']) assert.ok(w.includes(x), x); });
test('calibration learns where the eyes look', () => {
  const samples = [];
  for (const x of [.06, .5, .94]) for (const y of [.1, .5, .9]) for (let i = 0; i < 5; i++) {
    const noise = (i - 2) * .002;
    samples.push({ f: [(x - .5) * .2 + noise, (y - .5) * .08 - noise, noise, -noise, .3 + noise], x, y });
  }
  const model = window.YM.face.fit(samples), p = window.YM.face.apply(model, [(.8 - .5) * .2, (.3 - .5) * .08, 0, 0, .3]);
  assert.ok(Math.abs(p.x - .8) < .1 && Math.abs(p.y - .3) < .12, JSON.stringify(p));
});
test('resting on a thing presses it once', () => {
  const d = window.YM.face.dweller(1000), hits = []; for (let t = 0; t <= 3000; t += 100) d('A', t, x => hits.push(x));
  assert.deepStrictEqual(hits, ['A']);
});
/* the steadied skeleton, the hand learner, and the easier swipe and zoom */
require(process.cwd() + '/web/js/skeleton.js'); require(process.cwd() + '/web/js/learn.js');
const YMs = window.YM, deep = h => Object.assign({}, h, { world: h.points.map(q => ({ x: (q.x - .5) * .5, y: (q.y - .5) * .375, z: 0 })) });
test('the skeleton trembles less than the raw hand', () => {
  const k = YMs.skeleton.create(); let seen = [], raw = [];
  for (let i = 0; i < 60; i++) { const h = deep(finger(.5 + (i % 2 ? .004 : -.004), .5)), o = k.feed(h, 1000 + i * 33); if (i > 20) { seen.push(o.points[8].x); raw.push(h.points[8].x); } }
  const span = a => Math.max(...a) - Math.min(...a);
  assert.ok(span(seen) < span(raw) * .6, span(seen) + ' ' + span(raw));
});
test('the skeleton keeps up with a moving hand and gives a distance', () => {
  const k = YMs.skeleton.create(); let o, h;
  for (let i = 0; i < 20; i++) { h = deep(finger(.2 + i * .025, .5)); o = k.feed(h, 1000 + i * 33); }
  assert.ok(Math.abs(o.points[8].x - h.points[8].x) < .02);
  assert.ok(o.distance > .2 && o.distance < 1.5, String(o.distance));
});
test('the learner names the shapes it was taught', () => {
  /* a hand with every joint in its own place; up: how far each finger is stretched, thumb first */
  const whole = up => { const p = [{ x: 0, y: 0, z: 0 }];
    up.forEach((u, f) => { let x = (f - 2) * .025, y = -.06, turn = 0; p.push({ x, y, z: 0 });
      for (let j = 0; j < 3; j++) { turn += (1 - u) * 1.4; x += Math.sin(turn) * .01; y -= Math.cos(turn) * .035; p.push({ x, y, z: 0 }); } });
    return p; };
  const shapes = { open: [1, 1, 1, 1, 1], point: [0, 1, 0, 0, 0], three: [0, 1, 1, 1, 0], fist: [0, 0, 0, 0, 0] }, ex = {};
  const shaken = u => whole(u).map(q => ({ x: q.x + Math.random() * .002, y: q.y + Math.random() * .002, z: 0 }));
  Object.keys(shapes).forEach(id => { ex[id] = []; for (let i = 0; i < 20; i++) ex[id].push(YMs.learn.features(shaken(shapes[id]))); });
  const m = YMs.learn.model(ex);
  Object.keys(shapes).forEach(id => { const got = m.name(shaken(shapes[id])); assert.strictEqual(got.label, id); assert.ok(got.sure > .8); });
});
test('a hand the learner calls relaxed cannot click', () => {
  const m = G.create({ learned: () => ({ label: 'relaxed', sure: 1 }) }), acts = []; let now = 1000;
  for (const [ms, h] of [[800, finger(.5, .55)], [400, pinch(.5, .55)], [400, finger(.5, .55)]]) for (let t = 0; t < ms; t += 66, now += 66) acts.push(...m.feed(h, now).acts);
  assert.ok(!acts.includes('click') && !acts.includes('ok'), acts.join());
});
test('a flick still counts when one picture in the middle is misread', () => {
  const acts = play([[500, open(.3, .5)], [130, t => open(.3 + .15 * t, .5)], [66, hand(.48, .5)], [130, t => open(.52 + .13 * t, .5)], [800, open(.65, .5)]]);
  assert.deepStrictEqual(acts, ['right']);
});
const scaled = (h, k) => { const w = h.points[0]; return Object.assign({}, h, { points: h.points.map(q => ({ x: w.x + (q.x - w.x) * k, y: w.y + (q.y - w.y) * k })) }); };
test('an open hand moved nearer then farther zooms in then out', () => {
  const at = k => scaled(open(.5, .5), k);
  assert.deepStrictEqual(play([[700, at(1)], [1500, at(1.35)], [400, at(1)]]), ['zoomin', 'zoomout']);
});
test('a flick still counts when the hand is left unnamed', () => {
  const blur = x => { const h = hand(x, .5, 'None'), w = h.points[0];      /* all four fingers stretched out */
    [[6, -.045, -.17], [8, -.05, -.25], [10, 0, -.17], [12, 0, -.25], [14, .03, -.17], [16, .035, -.25], [18, .06, -.16], [20, .065, -.22]].forEach(a => { h.points[a[0]] = { x: w.x + a[1], y: w.y + a[2] }; });
    return h; };
  assert.deepStrictEqual(play([[500, open(.3, .5)], [200, t => blur(.3 + .35 * t)], [800, open(.65, .5)]]), ['right']);
});
require(process.cwd() + '/web/js/kristal.js');
test('zoom can be asked for by voice', () => {
  assert.strictEqual(window.YM.kristal.understand('zoom in', []).act, 'zoomin');
  assert.strictEqual(window.YM.kristal.understand('zoom out', []).act, 'zoomout');
});
test('"go to" brings a thing to the front, "open" starts it, and sentences are listed whole', () => {
  const K = window.YM.kristal, items = [{ id: 'a', title: 'Photos' }];
  assert.strictEqual(K.understand('go to photos', items).verb, 'focus');
  assert.strictEqual(K.understand('open photos', items).verb, 'open');
  const g = K.grammar(items);
  assert.ok(g.includes('crystal zoom in') && g.includes('crystal open photos') && g.includes('[unk]'));
});
require(process.cwd() + '/web/js/track-model.js'); require(process.cwd() + '/web/js/track.js');
test("Kristal tracking follows a moving fingertip and holds a trembling one", () => {
  const k = window.YM.track.make(); let now = 1000, out, x = .3;
  for (let i = 0; i < 20; i++, now += 33) out = k({ x: x += .012, y: .5 }, now);
  assert.ok(Math.abs(out.x - x) < .012, out.x + ' ' + x);
  const seen = [];
  for (let i = 0; i < 40; i++, now += 33) seen.push(k({ x: x + (i % 2 ? .0012 : -.0012), y: .5 }, now).x);
  assert.ok(Math.max(...seen.slice(12)) - Math.min(...seen.slice(12)) < .0024);
});
require(process.cwd() + '/web/js/senses.js'); require(process.cwd() + '/web/js/bench.js');
test('looks slow down only after ten seconds with no hand, never while pointing or following a face', () => {
  const gap = window.YM.senses.gapFor;
  assert.deepStrictEqual([gap(false, 0, false), gap(false, 9999, false), gap(false, 10000, false), gap(true, 60000, false), gap(false, 60000, true)], [66, 66, 125, 25, 66]);
});
test('the camera rests only when asked to and after three minutes', () => {
  const due = window.YM.senses.restDue;
  assert.deepStrictEqual([due(200000, 0, false), due(100000, 0, true), due(180000, 0, true)], [false, false, true]);
});
test('"home" returns to the menu', () => {
  for (const s of ['home', 'go home', 'main menu']) assert.strictEqual(window.YM.kristal.understand(s, []).verb, 'home', s);
  assert.strictEqual(window.YM.kristal.understand('first', []).act, 'home');
});
test('the quick calibration has enough dots to be judged, and a bad one is still refused', () => {
  const F = window.YM.face, spots = F.spots(true);
  assert.strictEqual(spots.length, 8); assert.strictEqual(F.spots().length, 9);
  const samples = f => spots.flatMap((s, i) => Array.from({ length: 8 }, (_, k) => ({ f: f(s, i, k), x: s.x, y: s.y })));
  assert.ok(F.good(F.fit(samples((s, i, k) => [.3 + s.x * .4 + k * .001, .24 + s.y * .36, .3 + s.x * .4, .4 + s.y * .36]))));
  assert.ok(!F.good(F.fit(samples((s, i, k) => [.5 + k * .001, .5, .5, .6]))), 'a finger that did not move');
});
test('timing picks the quicker way only if it still finds the hand', () => {
  const pick = window.YM.bench.pick;
  assert.strictEqual(pick({ GPU: { ms: 20, hands: 58 }, CPU: { ms: 15, hands: 57 } }), 'CPU');
  assert.strictEqual(pick({ GPU: { ms: 9, hands: 0 }, CPU: { ms: 15, hands: 57 } }), 'CPU');
  assert.strictEqual(pick({ GPU: { ms: 9, hands: 50 }, CPU: { failed: 'x' } }), 'GPU');
  assert.strictEqual(pick({ GPU: { ms: 9, hands: 0 }, CPU: { ms: 15, hands: 0 } }), '');
});
require(process.cwd() + '/web/js/access.js');
const Ac = window.YM.access;
test('help and comfort switches all start off, and the usual pointing box is kept', () => {
  assert.ok(Object.values(Ac.cfg).every(v => v === false)); assert.strictEqual(Ac.box(), null);
});
test('one-handed and seated modes reach the whole screen with a smaller, lower movement', () => {
  const usual = G.timing.aimBox;
  for (const c of [{ oneHand: true }, { seated: true }, { oneHand: true, seated: true }]) {
    const b = Ac.boxFor(c);
    assert.ok((b.right - b.left) * (b.bottom - b.top) < (usual.right - usual.left) * (usual.bottom - usual.top), JSON.stringify(b));
    if (c.seated) assert.ok(b.top > usual.top && b.bottom > usual.bottom);
  }
});
/* the card is fed as senses.js feeds it */
function cheatRun(steps) {
  const m = G.create(), card = Ac.palm(), acts = [], shown = []; let now = 1000;
  for (const [ms, at] of steps) for (let t = 0; t < ms; t += 66, now += 66) {
    const h = typeof at === 'function' ? at(t / ms) : at, s = m.feed(h, now), p = h && h.points;
    acts.push(...s.acts);
    shown.push(card(s.pose === 'Open_Palm' && !s.aim && !s.pinched && !s.acts.length ? { x: s.point.x, y: s.point.y, size: Math.hypot(p[0].x - p[9].x, p[0].y - p[9].y) } : null, now));
  }
  return { acts, shown };
}
test('the cheat card comes for a still open hand and goes as soon as it moves', () => {
  const r = cheatRun([[2600, open(.5, .5)], [200, t => open(.5 + .3 * t, .5)]]);
  assert.strictEqual(r.shown[10], false); assert.strictEqual(r.shown[38], true); assert.strictEqual(r.shown.at(-1), false);
});
test('the cheat card does not get in the way of the open-hand zoom', () => {
  const at = k => scaled(open(.5, .5), k), r = cheatRun([[2400, at(1)], [1500, at(1.35)], [400, at(1)]]);
  assert.deepStrictEqual(r.acts, ['zoomin', 'zoomout']);
  assert.strictEqual(r.shown[Math.ceil(2400 / 66)], false, 'gone the moment the distance changes');
});
test('extra steady only changes the reader when switched on', () => {
  assert.strictEqual(Ac.steady(), null);
  const o = Ac.steadyFor({ steady: true });
  assert.ok(o.aimCalm < G.timing.aimCalm && o.aimStill > G.timing.aimStill);
});
test('every gesture action has a name to show', () => {
  for (const a of ['click', 'long', 'ok', 'back', 'menu', 'left', 'right', 'up', 'down', 'zoomin', 'zoomout']) assert.ok(Ac.signName(a), a);
  assert.strictEqual(Ac.signName('nothing'), '');
});
test('the hand extras start off and only change what is switched on', () => {
  assert.deepStrictEqual(Ac.extras(), { clutch: false, drag: false, precise: false, edges: false, easy: false });
  assert.deepStrictEqual(Ac.extrasFor({ raise: true, fine: true }), { clutch: true, drag: false, precise: true, edges: false, easy: false });
  assert.strictEqual(Ac.cfg.holdClick, false);
  assert.strictEqual(Ac.cfg.mouth, false);
  assert.strictEqual(Ac.cfg.shut, false);
  for (const a of ['pick', 'drop', 'edgeleft', 'edgeright', 'edgeup', 'edgedown']) assert.ok(Ac.signName(a), a);
});
console.log(n + ' gesture and voice checks passed');
