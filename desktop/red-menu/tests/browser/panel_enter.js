'use strict';
// node tests/browser/panel_enter.js   Enter in a panel's text box answers for that box.
require('./lib.js')('Enter in panel text boxes', async ({ page, check }) => {
  const p = await page();
  // Folders › New folder: click the name box, type, Enter
  await p.evaluate(() => YM.folders.manage()); await p.waitForTimeout(200);
  await p.click('button:has-text("New folder")'); await p.waitForTimeout(200);
  await p.click('input.yp-input'); await p.keyboard.type('Racing', { delay: 20 }); await p.keyboard.press('Enter'); await p.waitForTimeout(300);
  const folders = await p.evaluate(() => YM.folders.list().map((f) => f.name));
  check('a clicked-in folder name is the one made', folders.includes('Racing') && !folders.includes('Couch games'), folders);
  await p.evaluate(() => YM.test.closeLayers());
  // Notes: first box, Enter, second box, Enter → saved
  await p.evaluate(() => { const it = Object.values(YM.state.items).find((i) => i.kind === 'game'); window.__g = it; YM.notes.edit(it); }); await p.waitForTimeout(200);
  await p.keyboard.type('Level 3', { delay: 20 }); await p.keyboard.press('Enter');
  await p.keyboard.type('Find the key', { delay: 20 }); await p.keyboard.press('Enter'); await p.waitForTimeout(300);
  const note = await p.evaluate(() => YM.notes.get(__g.id));
  check('a note typed in both boxes is saved by the second Enter', !!note && JSON.stringify(note).includes('Level 3') && JSON.stringify(note).includes('Find the key'), note);
  check('no page errors', !p.errors.length, p.errors);
});
