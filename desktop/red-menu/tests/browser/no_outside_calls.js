'use strict';
// Camera privacy: the hand-tracking bundle sends nothing out.  node tests/browser/no_outside_calls.js
//
// The bundle (web/vendor/mediapipe/vision_bundle.mjs) has usage logging built in: about once a minute it posts counts
// to an address outside this computer. The menu stops that with the page rules its server sends (server.py:
// PAGE_POLICY for the menu, VISION_POLICY for the camera worker). On the real test stand this starts the menu's own
// camera worker (web/js/vision-worker.js) in two pages side by side and gives it one blank picture:
//   1. with the server's rules taken off the replies: the post is tried (shows the check can see it);
//   2. with the server's rules as they are (only a report address added, so the browser says what it refused):
//      hand tracking still starts and reads the picture, the post is refused, and nothing leaves the computer.
// Every request to another computer is answered here with an empty reply and listed, so nothing is ever sent out.
//
// Needs the engine and the hand model in web/vendor (python3 tools/get-senses.py); without them it says SKIP.
// Takes about 70 seconds: the bundle waits a minute before its first post.
const fs = require('fs'), path = require('path');
const VENDOR = path.join(__dirname, '..', '..', 'web', 'vendor');
const NEEDED = ['mediapipe/vision_bundle.mjs', 'mediapipe/wasm/vision_wasm_internal.js', 'mediapipe/wasm/vision_wasm_internal.wasm', 'models/gesture_recognizer.task'];
const missing = NEEDED.filter((f) => !fs.existsSync(path.join(VENDOR, f)));
if (missing.length) { console.log('== Camera privacy\nSKIP: not in web/vendor: ' + missing.join(', ') + ' (python3 tools/get-senses.py)'); process.exit(0); }
const part = (rule, name) => ((rule || '').split(';').map((s) => s.trim()).find((s) => s.split(/\s+/)[0] === name) || '').split(/\s+/).slice(1);

require('./lib')('Camera privacy: the hand-tracking bundle sends nothing out', async ({ page, check }) => {
  // one page: its requests to this computer go to the stand (rules kept, or taken off); all others are answered here
  async function run(keepRules) {
    const p = await page(), outside = [], refused = [], rules = {};
    await p.context().route('**/*', async (route) => {
      const req = route.request(), u = new URL(req.url());
      if (u.hostname !== '127.0.0.1') { outside.push(req.method() + ' ' + u.pathname + ' (on another computer; answered here, not sent)'); return route.fulfill({ status: 204 }); }
      if (u.pathname === '/__report') {
        try { const j = JSON.parse(req.postData() || '{}'); refused.push(j['csp-report'] || j); } catch (e) { refused.push({ raw: String(req.postData()).slice(0, 200) }); }
        return route.fulfill({ status: 204 });
      }
      const reply = await route.fetch(), headers = Object.assign({}, reply.headers()), rule = headers['content-security-policy'];
      rules[u.pathname] = rule;
      if (!keepRules) delete headers['content-security-policy'];
      else if (rule) headers['content-security-policy'] = rule + '; report-uri /__report';
      return route.fulfill({ response: reply, headers });
    });
    const seen = await p.evaluate(() => new Promise((done) => {
      const w = new Worker('js/vision-worker.js'), log = [];
      const stop = setTimeout(() => done(log.concat('no answer in 60 s')), 60000);
      w.onmessage = (e) => {
        log.push(e.data.type + (e.data.message ? ': ' + e.data.message : ''));
        if (e.data.type === 'ready') {
          const c = new OffscreenCanvas(640, 480); c.getContext('2d').fillRect(0, 0, 640, 480);
          const pic = c.transferToImageBitmap(); w.postMessage({ type: 'picture', bitmap: pic, at: 1000 }, [pic]);
        }
        if (['result', 'failed', 'bad'].includes(e.data.type)) { clearTimeout(stop); done(log); }
      };
      w.postMessage({ type: 'load', delegate: 'CPU', face: false });
    }));
    return { outside, refused, rules, seen };
  }
  const [open, app] = await Promise.all([run(false), run(true)]);
  const workerRule = app.rules['/js/vision-worker.js'];
  console.log('camera worker rule: ' + workerRule);
  check('the server sends the camera worker a rule that allows nothing by default', part(workerRule, 'default-src').join(' ') === "'none'", workerRule);
  check('that rule lets the worker talk only to the menu itself', part(workerRule, 'connect-src').join(' ') === "'self'", part(workerRule, 'connect-src'));
  check('with no rules, hand tracking starts and reads a picture', open.seen.includes('ready') && open.seen.includes('result'), open.seen);
  check("with the menu's rules, hand tracking starts and reads a picture", app.seen.includes('ready') && app.seen.includes('result'), app.seen);
  const out = () => app.refused.filter((x) => /^https?:/.test(x['blocked-uri'] || '') && !(x['blocked-uri'] || '').includes('127.0.0.1'));
  for (let t = 0; t < 75000 && (open.outside.length === 0 || out().length === 0); t += 500) await new Promise((r) => setTimeout(r, 500));
  console.log('with no rules, tried: ' + JSON.stringify(open.outside));
  console.log("with the menu's rules, refused: " + JSON.stringify(out().map((x) => ({ to: new URL(x['blocked-uri']).pathname + ' (another computer)', rule: x['effective-directive'] || x['violated-directive'], from: (x['source-file'] || '').replace(/^https?:\/\/127\.0\.0\.1:\d+\//, '') }))));
  check('with no rules, the bundle tries to post to another computer within a minute', open.outside.some((s) => s.startsWith('POST ')), open.outside);
  check("with the menu's rules, the browser refuses that post (connect-src)", out().some((x) => /connect-src/.test(x['effective-directive'] || x['violated-directive'] || '')), app.refused);
  check("with the menu's rules, nothing at all goes to another computer", app.outside.length === 0, app.outside);
});
