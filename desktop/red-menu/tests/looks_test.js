// Brand names never reach the screen.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
// brand names never reach the screen; games and the menu's own apps keep their names
const data = { window: {} }; vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/js/data.js'), 'utf8'), data);
const named = data.window.YM.plainNames([{ kind: 'app', title: 'Google Chrome', icon: 'x.png' }, { kind: 'app', title: 'Firefox' },
  { kind: 'game', title: 'Epic Games Launcher' }, { kind: 'app', title: 'EPIC PDF' }, { kind: 'app', title: 'Files' }, { kind: 'game', title: 'Aether Circuit' }]);
assert.deepStrictEqual(Array.from(named, i => i.title), ['Web browser', 'Web browser 2', 'Game store', 'EPIC PDF', 'Files', 'Aether Circuit']);
assert.strictEqual(named[0].icon, undefined);
console.log('names ok');
