/* node tests/mac_eyes_test.js: the Mac app's eye pointing (../KristalVoice/Web), with made-up eyes */
'use strict';
var fs = require('fs'), path = require('path');
var dir = path.join(__dirname, '../../KristalVoice/Web');
if (!fs.existsSync(path.join(dir, 'eyes.js'))) { console.log('mac eyes: skipped (no Mac app here)'); process.exit(0); }
var window = {}, localStorage = { getItem: function () { return null; }, setItem: function () {} };
['face.js', 'eyes.js'].forEach(function (f) { new Function('window', 'localStorage', fs.readFileSync(path.join(dir, f), 'utf8'))(window, localStorage); });
var YM = window.YM, passed = 0, failed = 0;
function ok(what, good) { if (good) passed++; else { failed++; console.log('FAIL ' + what); } }

/* a face whose irises sit where the eyes look: x, y are screen shares */
function face(x, y, shut) {
  var p = []; for (var i = 0; i < 478; i++) p.push({ x: 0.5, y: 0.5 });
  p[33] = { x: 0.40, y: 0.4 }; p[133] = { x: 0.46, y: 0.4 }; p[362] = { x: 0.54, y: 0.4 }; p[263] = { x: 0.60, y: 0.4 }; p[1] = { x: 0.5, y: 0.5 };
  var gap = shut ? 0.002 : 0.018;
  p[159] = { x: 0.43, y: 0.4 - gap / 2 }; p[145] = { x: 0.43, y: 0.4 + gap / 2 }; p[386] = { x: 0.57, y: 0.4 - gap / 2 }; p[374] = { x: 0.57, y: 0.4 + gap / 2 };
  var dx = (x - 0.5) * 0.02, dy = (y - 0.5) * 0.012;
  p[468] = { x: 0.43 - dx, y: 0.4 + dy }; p[473] = { x: 0.57 - dx, y: 0.4 + dy };
  return p;
}
var cal = YM.eyes.calibration(), t = 0, dots = [];
[0.1, 0.9, 0.5].forEach(function (y) { [0.5, 0.06, 0.94].forEach(function (x) { if (x !== 0.5 || y !== 0.5) dots.push([x, y]); }); });
dots.forEach(function (d) {
  cal.look(d[0], d[1], t);
  ok('the first moment is for finding the dot', !cal.feed(face(d[0], d[1]), t + 100));
  var done = 0;
  for (var i = 0; i < 30; i++) { if (cal.feed(face(d[0], d[1], i === 3), t + 1000 + i * 33)) done++; }
  ok('one dot finishes once', done === 1);
  t += 3000;
});
var learnt = cal.learn();
ok('eight dots make a usable model', learnt.good === true);
var read = YM.eyes.reader(learnt.model), at;
for (var i = 0; i < 60; i++) at = read(face(0.8, 0.2));
ok('it lands where the eyes look', Math.hypot(at.x - 0.8, at.y - 0.2) < 0.08);
ok('a blink gives nothing', read(face(0.8, 0.2, true)) === null);
ok('too little is not a model', YM.eyes.calibration().learn().good === false);

/* looking away: the head turned far from how it sat for the lesson (nose off to the side, or up or down) */
function turned(dx, dy) { var p = face(0.8, 0.2); p[1] = { x: 0.5 + dx * 0.2, y: 0.5 + (dy || 0) * 0.2 }; return p; }
ok('the lesson notes how the head sat', Array.isArray(learnt.model.seen) && learnt.model.seen.length === 2);
var still = YM.eyes.reader(learnt.model);
ok('unless asked, a turned head still points', still(turned(0.3)) !== null);
var rests = YM.eyes.reader(learnt.model, true);
ok('facing the screen points', rests(face(0.8, 0.2)) !== null);
ok('a small turn still points', rests(turned(0.08)) !== null);
ok('turned right away rests', rests(turned(0.2)) === null);
ok('the other way too', rests(turned(-0.2)) === null);
ok('looking down at the desk rests', rests(turned(0, 0.2)) === null);
rests(turned(0.2));
ok('coming only just inside is still away', rests(turned(0.1)) === null);
ok('facing again points', rests(face(0.8, 0.2)) !== null);
var older = JSON.parse(JSON.stringify(learnt.model)); delete older.seen;
ok('eyes taught before this never rest', YM.eyes.reader(older, true)(turned(0.3)) !== null);
console.log('mac eyes: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
