/* node tests/face_extras_test.js [folder with face-extras.js]: made-up face points, no camera */
'use strict';
var fs = require('fs'), path = require('path');
var window = {};
new Function('window', fs.readFileSync(path.join(process.argv[2] || path.join(__dirname, '../web/js'), 'face-extras.js'), 'utf8'))(window);
var F = window.YM.faceExtras, passed = 0, failed = 0;
function ok(what, good) { if (good) passed++; else { failed++; console.log('FAIL ' + what); } }

/* a face 0.2 wide in the picture: mouth gap and lid gap given as true-to-life ratios */
function face(mouth, lid) {
  var p = []; for (var i = 0; i < 478; i++) p.push({ x: 0.5, y: 0.5 });
  var wide = 0.2, shape = 0.75;
  p[33] = { x: 0.4, y: 0.4 }; p[263] = { x: 0.6, y: 0.4 }; p[133] = { x: 0.46, y: 0.4 }; p[362] = { x: 0.54, y: 0.4 };
  p[13] = { x: 0.5, y: 0.6 }; p[14] = { x: 0.5, y: 0.6 + mouth * wide / shape };
  p[159] = { x: 0.43, y: 0.4 }; p[145] = { x: 0.43, y: 0.4 + lid * 0.06 / shape };
  p[386] = { x: 0.57, y: 0.4 }; p[374] = { x: 0.57, y: 0.4 + lid * 0.06 / shape };
  return p;
}
ok('gape reads the gap', Math.abs(F.gape(face(0.4, 0.3)) - 0.4) < 1e-6);
ok('lids read the gap', Math.abs(F.lids(face(0, 0.3)) - 0.3) < 1e-6);
ok('no face, no numbers', F.gape(null) === null && F.lids([]) === null);

function run(feed, steps) {
  var out = [], t = 0;
  steps.forEach(function (s) { for (var i = 0; i < s[1]; i++) { out.push(feed(s[0], t)); t += 33; } });
  return out;
}
function clicks(steps) { return run(F.clicker(), steps).filter(Boolean).length; }
ok('a wide mouth held clicks once', clicks([[0.05, 5], [0.45, 40]]) === 1);
ok('closing and opening again clicks again', clicks([[0.05, 5], [0.45, 20], [0.05, 5], [0.45, 20]]) === 2);
ok('talking does not click', clicks([[0.05, 5], [0.15, 20], [0.25, 20], [0.1, 10], [0.2, 30]]) === 0);
ok('a quick yawn start under the hold does not', clicks([[0.05, 5], [0.45, 8], [0.05, 5]]) === 0);
ok('a mouth already open when the camera starts does not', clicks([[0.45, 40]]) === 0);
ok('losing the face starts over', clicks([[0.05, 5], [0.45, 8], [null, 3], [0.45, 40]]) === 0);

var r = run(F.rester(), [[0.3, 5], [0.05, 5], [0.3, 3], [0.05, 15], [0.14, 3], [0.3, 2]]);
ok('a blink rests nothing', r.slice(0, 13).every(function (v) { return !v; }));
ok('shut eyes rest after the hold', r[27] === true);
ok('half open stays resting', r[30] === true);
ok('open eyes wake', r[r.length - 1] === false);

console.log(passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
