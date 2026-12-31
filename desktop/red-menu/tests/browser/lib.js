'use strict';
// Yutu menu: checks that need a real browser page (focus, keys, timing). Each file in tests/browser is one group:
//   node tests/browser/<file>.js
// Starts the test stand (`bin/yutu-menu serve --dev --demo`) on a free port with a throw-away home folder, so nothing of
// the owner's is read or changed, opens a fresh page in Chromium (require('playwright'); CHROME=/path picks another
// binary), runs the group, prints one line per check and ends with a non-zero code when one fails.
const { spawn } = require('child_process'), fs = require('fs'), os = require('os'), path = require('path'), net = require('net'), http = require('http');
const ROOT = path.join(__dirname, '..', '..');
const freePort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
const up = (port) => new Promise((res) => http.get({ host: '127.0.0.1', port, path: '/' }, (r) => { r.resume(); res(r.statusCode < 500); }).on('error', () => res(false)));
module.exports = async (title, fn) => {
  const { chromium } = require('playwright');
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'yutu-check-')), port = await freePort();
  const server = spawn('python3', [path.join(ROOT, 'bin', 'yutu-menu'), 'serve', '--dev', '--demo', '--port', String(port)], { env: Object.assign({}, process.env, { HOME: home }), stdio: 'ignore' });
  for (let i = 0; i < 100 && !(await up(port)); i++) await new Promise((r) => setTimeout(r, 100));
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  let good = 0, bad = 0;
  const check = (name, cond, detail) => { if (cond) { good++; console.log('ok   ' + name); } else { bad++; console.log('FAIL ' + name + (detail !== undefined ? '  ' + JSON.stringify(detail) : '')); } };
  // a fresh page with the menu ready and nothing open on top of it
  const page = async () => {
    const p = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    p.errors = [];
    p.on('pageerror', (e) => p.errors.push(e.message));
    await p.goto(`http://127.0.0.1:${port}/`);
    await p.waitForFunction(() => window.YM && YM.state && YM.state.ready && !document.getElementById('boot'), null, { timeout: 20000 });
    await p.waitForTimeout(400);
    await p.evaluate(() => YM.test && YM.test.closeLayers && YM.test.closeLayers());
    return p;
  };
  console.log('== ' + title);
  try { await fn({ page, check }); } catch (e) { bad++; console.log('FAIL threw: ' + (e && e.stack ? e.stack.split('\n').slice(0, 4).join(' | ') : e)); }
  await browser.close(); server.kill(); fs.rmSync(home, { recursive: true, force: true });
  console.log(`\n${good} passed, ${bad} failed`);
  process.exit(bad ? 1 : 0);
};
