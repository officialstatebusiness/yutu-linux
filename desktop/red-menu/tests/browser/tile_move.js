'use strict';
// node tests/browser/tile_move.js   Move left / Move right in a tile's options.
require('./lib.js')('moving a tile along its row', async ({ page, check }) => {
  const p = await page();
  const r = await p.evaluate(async () => {
    const S = YM.state, T = YM.test, w = (ms) => new Promise((res) => setTimeout(res, ms));
    const id = S.rows[0].ids[1];
    YM.menu.focus(1); await w(50); T.act('options'); await w(100);
    const sheet = S.layers[S.layers.length - 1], labels = () => sheet.items.map((i) => i.label);
    const press = (lab) => { const i = sheet.items.findIndex((x) => x.label === lab); if (i < 0) return false; sheet.list.children[i].click(); return true; };
    press('Move left'); await w(50);
    const first = S.rows[0].ids.indexOf(id), shown = labels(), chosen = sheet.items[sheet.focus] && sheet.items[sheet.focus].label;
    const again = press('Move left'); await w(50);
    const still = S.rows[0].ids.indexOf(id);
    press('Move right'); await w(50);
    return { first, shown, chosen, again, still, right: S.rows[0].ids.indexOf(id), chosen2: sheet.items[sheet.focus] && sheet.items[sheet.focus].label };
  });
  check('Move left takes the second tile to the start', r.first === 0, r);
  check('…then the sheet offers no more "Move left"', !r.shown.includes('Move left') && r.again === false, r.shown);
  check('…and the tile stays at the start', r.still === 0, r);
  check('Move right takes it back, and keeps "Move right" chosen', r.right === 1 && r.chosen2 === 'Move right', r);
  check('no page errors', !p.errors.length, p.errors);
});
