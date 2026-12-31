// The shuffle and the surprise never repeat what is on screen; the Look studio's button goes in and any key comes out.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const on = {}, classes = new Set();
const box = { window: {}, setInterval() {}, addEventListener: (n, f) => { on[n] = f; }, document: { body: null, addEventListener() {} } };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/js/more.js'), 'utf8'), box);
const m = box.window.YM.more;
assert.strictEqual(m.next(['a', 'b', 'c'], 'c'), 'a');
assert.strictEqual(m.next(['a', 'b'], 'gone'), 'a');
for (let r = 0; r < 1; r += 0.07) assert.notStrictEqual(m.pick([0, 6, 7], 6, r), 6);
box.document.body = { classList: { toggle: (c, y) => y ? classes.add(c) : classes.delete(c) } };
const key = k => on.keydown({ key: k, preventDefault() {}, stopImmediatePropagation() {} });
key('F9'); assert.ok(!classes.has('showcase'), 'F9 is the menu picture (resume.js), not the background-only view');
m.showcase(true); assert.ok(classes.has('showcase'));
key('Enter'); assert.ok(!classes.has('showcase'));
console.log('more ok');
