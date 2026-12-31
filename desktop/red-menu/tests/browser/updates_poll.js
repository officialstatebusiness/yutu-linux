'use strict';
// node tests/browser/updates_poll.js   "Downloads and updates" asks the computer once every 2 seconds, however often it is reopened.
require('./lib.js')('downloads and updates: one question at a time', async ({ page, check }) => {
  const p = await page();
  // the answers to care-updates are slowed down so a reopen lands while one is out
  await p.route('**/api/act', async (route) => {
    const body = route.request().postData() || '';
    if (!body.includes('care-updates')) return route.continue();
    await new Promise((r) => setTimeout(r, 500));
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, headline: 'Nothing is downloading.', note: '', bars: [] }) });
  });
  let asked = 0;
  p.on('request', (q) => { if (q.url().endsWith('/api/act') && (q.postData() || '').includes('care-updates')) asked++; });
  await p.evaluate(async () => {
    const w = (ms) => new Promise((r) => setTimeout(r, ms));
    // the stand-in page has no token, and then the panel asks nothing at all: give it one (the answers are made up above)
    let m = document.querySelector('meta[name="yutu-token"]'); if (!m) { m = document.createElement('meta'); m.name = 'yutu-token'; document.head.appendChild(m); }
    if (!m.content || m.content.indexOf('__') === 0) m.content = 'check';
    for (let i = 0; i < 4; i++) { YM.care.updates(); await w(100); YM.care.close(); await w(50); }
    YM.care.updates();
  });
  await p.waitForTimeout(800); const a0 = asked;
  await p.waitForTimeout(6000); const per = (asked - a0) / 6;
  check('the panel asks the computer', a0 > 0, { total: asked });
  check('about one question every 2.5 seconds (2 s wait + the answer)', per < 0.75, { perSecond: per, total: asked });
  await p.evaluate(() => YM.care.close()); await p.waitForTimeout(800); const a1 = asked;
  await p.waitForTimeout(3000);
  check('none after closing', asked === a1, { after: asked - a1 });
  check('no page errors', !p.errors.length, p.errors);
});
