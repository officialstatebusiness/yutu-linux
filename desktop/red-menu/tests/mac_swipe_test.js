/* node tests/mac_swipe_test.js: how the Mac app takes a plugged-in swipe reader (../KristalVoice/Web/tracker.js) */
'use strict';
var fs = require('fs'), path = require('path');
var file = path.join(__dirname, '../../KristalVoice/Web/tracker.js');
if (!fs.existsSync(file)) { console.log('mac swipe: skipped (no Mac app here)'); process.exit(0); }
var nothing = { getContext: function () { return {}; } };
var page = new Function('window', 'document', 'OffscreenCanvas', fs.readFileSync(file, 'utf8') + '\nreturn { swiped: swiped, crystalWay: crystalWay };')(
  {}, { querySelector: function () { return nothing; } }, function () { return nothing; });
var swiped = page.swiped, way = page.crystalWay;
var passed = 0, failed = 0;
function is(what, got, want) { if (got.join() === want.join()) passed++; else { failed++; console.log('FAIL ' + what + ': ' + got.join()); } }

is('its swipe is sent', swiped([], 'left', false, true), ['swipeleft']);
is('it takes the place of the old flick', swiped(['right', 'ok'], 'left', false, true), ['ok', 'swipeleft']);
is('the old flick is dropped even when it sees nothing', swiped(['left'], null, false, true), []);
is('up and down stay with the old reader', swiped(['up'], 'down', false, true), ['up']);
is('pinched, a flick still scrolls', swiped(['left'], 'right', true, true), ['left']);
is('not raised, nothing', swiped([], 'right', false, false), []);
is('one finger aiming cannot swipe', [String(way('left', { gesture: 'Pointing_Up' }, true))], ['null']);
is('an open hand can, even while pointing', [String(way('left', { gesture: 'Open_Palm' }, true))], ['left']);
is('with nothing to aim, either can', [String(way('right', { gesture: 'Pointing_Up' }, false))], ['right']);
var window = {};
new Function('window', fs.readFileSync(path.join(path.dirname(file), 'swipes.js'), 'utf8'))(window);
var reader = window.YM.swipes.create({ aspect: 0.75 });
is('the plugged-in reader has the agreed shape', [typeof reader.feed, typeof reader.reset, String(reader.feed(null, 0))], ['function', 'function', 'null']);
console.log('mac swipe: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);
