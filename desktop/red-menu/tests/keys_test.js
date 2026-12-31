// The keys the README promises reach their own handler, with the page's scripts loaded in the page's order:
// F9 takes the picture of the menu (resume.js), even with more.js's key handler in front of it.
const assert = require('assert'), fs = require('fs'), vm = require('vm'), path = require('path');
const WEB = path.join(__dirname, '../web');
const order = [...fs.readFileSync(path.join(WEB, 'index.html'), 'utf8').matchAll(/<script src="js\/([\w-]+)\.js"/g)].map((m) => m[1]);
const want = ['more', 'resume'];
assert.ok(want.every((f) => order.includes(f)), 'both scripts are on the page');

const listeners = [];   // window keydown listeners, capture first, in the order added (as the browser runs them)
const classes = new Set();
const body = { classList: { contains: (c) => classes.has(c), toggle: (c, y) => (y ? classes.add(c) : classes.delete(c)), add: (c) => classes.add(c), remove: (c) => classes.delete(c) } };
const win = {
  addEventListener: (n, f, capture) => { if (n === 'keydown') listeners.push({ f, capture: !!capture }); },
  setInterval() {}, setTimeout() {}, clearTimeout() {}, requestAnimationFrame() {}, MutationObserver: function () { this.observe = () => {}; },
  document: { readyState: 'loading', body, addEventListener() {}, getElementById: () => null },
};
win.window = win;
const box = vm.createContext(win);
for (const f of order.filter((f) => want.includes(f))) vm.runInContext(fs.readFileSync(path.join(WEB, 'js', f + '.js'), 'utf8'), box, { filename: f + '.js' });
const YM = win.YM, pictures = [];
YM.state = { ready: true, flying: false, layers: [] };
YM.shots = { take: (n) => pictures.push(n) };

const press = (key, extra) => {
  const e = Object.assign({ key, repeat: false, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, stopped: false, defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.stopped = true; } }, extra);
  for (const l of [...listeners.filter((l) => l.capture), ...listeners.filter((l) => !l.capture)]) { l.f(e); if (e.stopped) break; }
  return e;
};

press('F9');
assert.deepStrictEqual(pictures, [0], 'F9 takes the picture of the menu');
assert.ok(!classes.has('showcase'), 'and does not hide the menu behind the background');
press('F9', { repeat: true });
assert.deepStrictEqual(pictures, [0], 'holding F9 down takes one picture');
YM.state.flying = true; press('F9'); YM.state.flying = false;
assert.deepStrictEqual(pictures, [0], 'not while a game is opening');

// the background-only view (from the Look studio) still ends on any key, and that key does nothing else
YM.more.showcase(true); assert.ok(classes.has('showcase'));
press('F9');
assert.ok(!classes.has('showcase'), 'any key comes back from the background-only view');
assert.deepStrictEqual(pictures, [0], 'the key that comes back takes no picture');
press('F9'); assert.deepStrictEqual(pictures, [0, 0], 'the next F9 does');
console.log('keys ok');
