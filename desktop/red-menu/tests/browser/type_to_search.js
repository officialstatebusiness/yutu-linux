'use strict';
// node tests/browser/type_to_search.js   Typing on the home screen opens Search with every letter typed.
require('./lib.js')('typing to search', async ({ page, check }) => {
  const p = await page();
  for (const [word, delay] of [['notes', 0], ['notes', 15], ['red rain', 30], ['notes', 80]]) {
    await p.keyboard.type(word, { delay });
    await p.waitForTimeout(300);
    const got = await p.evaluate(() => { const l = YM.state.layers[YM.state.layers.length - 1]; return l && l.input ? l.input.value : null; });
    check(`"${word}" typed ${delay} ms apart reaches the box whole`, got === word, got);
    await p.keyboard.press('Escape'); await p.waitForTimeout(50);   // straight on to the next word, as people do
  }
  await p.waitForTimeout(300);
  check('no page errors', !p.errors.length, p.errors);
});
