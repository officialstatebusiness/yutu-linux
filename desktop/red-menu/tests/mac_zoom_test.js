/* node tests/mac_zoom_test.js: the Mac app's hand zoom (../KristalVoice/Web), with a made-up hand */
'use strict';
var fs = require('fs'), path = require('path');
var dir = path.join(__dirname, '../../KristalVoice/Web');
if (!fs.existsSync(path.join(dir, 'hand-extras.js'))) { console.log('mac zoom: skipped (no Mac app here)'); process.exit(0); }
var window = {};
['gestures.js', 'hand-extras.js'].forEach(function (f) { new Function('window', fs.readFileSync(path.join(dir, f), 'utf8'))(window); });
var YM = window.YM, passed = 0, failed = 0;
function ok(what, good) { if (good) passed++; else { failed++; console.log('FAIL ' + what); } }

/* up: which of index, middle, ring, little are straight; size: how big the hand looks */
function hand(up, size, pinch) {
  var p = [], i;
  for (i = 0; i < 21; i++) p.push({ x: 0.5, y: 0.6, z: 0 });
  [5, 9, 13, 17].forEach(function (k, n) {
    var x = 0.5 + (n - 1) * 0.3 * size;
    p[k] = { x: x, y: 0.6 - size, z: 0 };
    [1, 2, 3].forEach(function (j) {
      p[k + j] = up[n] ? { x: x, y: 0.6 - size - j * 0.3 * size, z: 0 } : { x: x + (j === 1 ? 0.2 * size : 0), y: 0.6 - size + (j - 1) * 0.3 * size, z: 0 };
    });
  });
  [1, 2, 3, 4].forEach(function (j) { p[j] = { x: 0.5 - j * 0.2 * size, y: 0.6 - j * 0.2 * size, z: 0 }; });
  if (pinch) p[4] = { x: p[8].x, y: p[8].y, z: 0 };
  return { points: p, world: p, gesture: 'None', score: 0 };
}
var THREE = [1, 1, 1, 0], OPEN = [1, 1, 1, 1];
function run(options, up, sizes) {
  var machine = YM.handExtras.wrap(YM.gestures.create, options), acts = [], t = 0;
  sizes.forEach(function (size) { for (var i = 0; i < 12; i++, t += 33) acts = acts.concat(machine.feed(hand(up, size), t).acts); });
  return acts.filter(function (a) { return a.indexOf('zoom') === 0; });
}
ok('nearer is zoom in', run({ zoom: true }, THREE, [0.15, 0.19]).join() === 'zoomin');
ok('farther is zoom out', run({ zoom: true }, THREE, [0.19, 0.15]).join() === 'zoomout');
ok('a small drift is nothing', run({ zoom: true }, THREE, [0.15, 0.158]).length === 0);
ok('an open hand does not zoom', run({ zoom: true }, OPEN, [0.15, 0.19]).length === 0);
ok('off unless asked for', run({}, THREE, [0.15, 0.19]).length === 0);
var bare = YM.gestures.create({});
ok('with nothing asked for the reader is untouched', Object.keys(YM.handExtras.wrap(function () { return bare; }, {})).join() === Object.keys(bare).join() && YM.handExtras.wrap(function () { return bare; }, {}) === bare);
var m = YM.handExtras.wrap(YM.gestures.create, { zoom: true }), all = [];
for (var i = 0; i < 40; i++) all = all.concat(m.feed(hand(THREE, 0.15), i * 33).acts);
ok('held still, nothing at all happens', all.length === 0);
console.log('mac zoom: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
