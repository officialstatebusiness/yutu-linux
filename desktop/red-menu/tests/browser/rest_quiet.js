'use strict';
// node tests/browser/rest_quiet.js   While the menu rests, its panel canvas is cleared once and then left alone.
require('./lib.js')('Resting: the panels stop drawing', async ({ page, check }) => {
  const p = await page();
  await p.evaluate(() => {
    window.__clears = 0;
    const c = WebGL2RenderingContext.prototype.clear;
    WebGL2RenderingContext.prototype.clear = function (m) { if (this.canvas && this.canvas.id === 'panels') window.__clears++; return c.call(this, m); };
  });
  const clears = async (ms = 2000) => { await p.evaluate(() => { window.__clears = 0; }); await p.waitForTimeout(ms); return p.evaluate(() => window.__clears); };
  // Awake it keeps drawing; resting it clears once. A test machine with no graphics chip draws in software at a few
  // frames a second (CI: 6 to 9 in 2 s), so awake is "at least 4 in 3 s", still far from resting's "at most 1".
  // The menu also draws a tenth as often while its window is not in front (gl.js), so the page is put in front first.
  await p.bringToFront(); await p.evaluate(() => window.focus());
  const focused = await p.evaluate(() => document.hasFocus()), awake = await clears(3000);
  check('awake, the panels draw', awake >= 4, { clears: awake, focused });
  await p.evaluate(() => YM.saver.start()); await p.waitForTimeout(1500);
  check('the menu is resting', await p.evaluate(() => document.body.classList.contains('resting')));
  const resting = await clears();
  check('resting, the panel canvas is not cleared over and over', resting <= 1, resting);
  await p.keyboard.press('ArrowRight'); await p.waitForTimeout(800);
  check('a key wakes it', !(await p.evaluate(() => document.body.classList.contains('resting'))));
  const again = await clears(3000);
  check('awake again, the panels draw again', again >= 4, { clears: again, focused: await p.evaluate(() => document.hasFocus()) });
  check('no page errors', !p.errors.length, p.errors.slice(0, 3));
});
