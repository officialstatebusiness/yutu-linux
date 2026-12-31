/* node tests/lab_privacy_test.js: what calibration says it keeps, and that Forget deletes it */
'use strict';
var fs = require('fs'), path = require('path');
var src = fs.readFileSync(path.join(__dirname, '../web/js/lab.js'), 'utf8');
var passed = 0, failed = 0;
function ok(what, good) { if (good) passed++; else { failed++; console.log('FAIL ' + what); } }

var kept = (src.match(/var KEPT = '([^']*)'/) || [])[1] || '';
ok('the words mention video and hand points', /camera video/i.test(kept) && /hand points/i.test(kept));
ok('the words say where, how many, and how to delete', /this computer only/.test(kept) && /newest 8 files/.test(kept) && /Forget calibration deletes/.test(kept));
var says = src.split('\n').filter(function (l) { return /words\.textContent = quick \?/.test(l); })[0] || '';
ok('all three recorded kinds of calibration show them', (says.match(/\+ KEPT|: KEPT/g) || []).length === 3);
var forget = src.split('\n').filter(function (l) { return /\$\('#forget'\)\.addEventListener/.test(l); })[0] || '';
ok('Forget calls the delete', /forgetRecordings\(\)/.test(forget));
ok('the delete asks the server', src.indexOf("post('/api/forget-recordings')") > 0);
ok('the count is shown', /Recordings deleted: ' \+ d\.removed/.test(src));
var server = fs.readFileSync(path.join(__dirname, '../lib/yutumenu/server.py'), 'utf8');
ok('the number of files kept is the one said', /\nKEPT_RECORDINGS = 8\n/.test(server));

/* the recording part of lab.js on its own, with a made-up recorder and server */
var part = src.slice(src.indexOf('the recording */'), src.indexOf('teaching the hand learner */'));
part = part.slice(part.indexOf('var tape'), part.lastIndexOf('/*'));
function rig(failStart) {
  var r = { asked: [], recorders: [] };
  function Recorder() { this.state = 'inactive'; r.recorders.push(this); }
  Recorder.prototype.start = function () { if (failStart) throw new Error('no encoder'); this.state = 'recording'; };
  Recorder.prototype.stop = function () { this.state = 'inactive'; };            /* the stop event comes later, by hand */
  Recorder.prototype.finish = function () { this.ondataavailable({ data: { size: 5 } }); this.onstop(); };
  var fetch = function (url) { r.asked.push(url.replace('/api/', '')); return Promise.resolve({ ok: true, json: function () { return Promise.resolve({ removed: 2, left: 0 }); } }); };
  var doc = { querySelector: function () { return { content: 'token' }; } };
  var make = new Function('window', 'MediaRecorder', 'Blob', 'fetch', 'document', 'performance', 'innerWidth', 'innerHeight', 'send', 'event',
    part + '\nreturn { start: startTape, keep: keep, stop: stopTape, forget: forgetRecordings };');
  r.tape = make({ MediaRecorder: Recorder }, Recorder, function () {}, fetch, doc, { now: function () { return 0; } }, 100, 100, function () {}, function (t) { r.said = t; });
  return r;
}
function camera(state) { return { getVideoTracks: function () { return [{ readyState: state }]; } }; }
function frame(stream) { return { at: 1, video: { srcObject: stream }, hands: [], body: null, strays: 0 }; }
function settle() { return new Promise(function (done) { setTimeout(done, 20); }); }

(async function () {
  var r = rig();
  r.tape.start('hand', camera('ended'));                                        /* Forget has just restarted the camera */
  ok('nothing is recorded from a stopped camera', r.recorders.length === 0);
  r.tape.keep(frame(camera('live'))); r.tape.keep(frame(camera('live')));
  ok('the first live picture starts one recording', r.recorders.length === 1 && r.recorders[0].state === 'recording');

  r.tape.stop(); r.tape.forget(); await settle();
  ok('Forget waits for a video still being written', r.asked.join() === 'record?kind=points', r.asked);
  r.recorders[0].finish(); await settle();
  ok('and deletes after it has arrived', r.asked.join() === 'record?kind=points,record?kind=video,forget-recordings');
  ok('then says how many', r.said === 'Calibration forgotten. Recordings deleted: 2');

  var none = rig(true);
  none.tape.start('hand', camera('live')); none.tape.keep(frame(camera('live'))); none.tape.stop(); none.tape.forget(); await settle();
  ok('a recorder that cannot start is tried once and does not hold Forget up', none.recorders.length === 1 && none.asked.join() === 'record?kind=points,forget-recordings');

  console.log('lab privacy: ' + passed + ' passed, ' + failed + ' failed');
  process.exit(failed ? 1 : 0);
})();
