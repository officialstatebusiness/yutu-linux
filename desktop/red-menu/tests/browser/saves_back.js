'use strict';
// node tests/browser/saves_back.js   Back pressed while a save copy is being restored closes one sheet, not two.
require('./lib.js')('save copies: Back while the computer works', async ({ page, check }) => {
  const p = await page();
  const r = await p.evaluate(async () => {
    const w = (ms) => new Promise((res) => setTimeout(res, ms)), S = YM.state, T = YM.test;
    // a stand-in computer that answers the restore after a while
    YM.api.mode = () => 'linux';
    const folder = { id: 'aaaaaaaaaaaaaaaa', title: 'Game saves', listed: true, here: true, known: true, backups: [{ id: '20261201-120000', when: '01 Dec 2026, 12:00', why: 'Saved by you', files: 2 }] };
    YM.api.act = (op) => (op === 'saves-restore' ? w(800).then(() => ({ ok: true, words: 'Went back.' })) : Promise.resolve({ ok: true, folders: [folder] }));
    T.openMenu(); await w(50); YM.saves.open(); await w(100);
    const ids = () => S.layers.map((l) => (l.def ? l.def.id : 'menu'));
    const sheet = () => S.layers[S.layers.length - 1];
    const press = (label) => { const s = sheet(), i = s.items.findIndex((x) => x.label === label); s.setFocus(i); s.key('ok'); };
    press('Game saves'); await w(100); press('01 Dec 2026, 12:00'); await w(100);
    const before = ids();
    press('Go back to this copy'); await w(50);
    T.act('back'); await w(50);
    const during = ids();
    await w(1200);
    return { before, during, after: ids() };
  });
  check('the confirm sheet was open', r.before[r.before.length - 1] === 'saves-confirm', r);
  check('Back while working closes the confirm sheet', r.during[r.during.length - 1] === 'saves-folder', r);
  check('the answer then leaves the Copies sheet open', JSON.stringify(r.after) === JSON.stringify(r.during), r);
  check('no page errors', !p.errors.length, p.errors);
});
