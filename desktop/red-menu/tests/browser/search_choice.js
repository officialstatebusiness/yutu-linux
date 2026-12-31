'use strict';
// node tests/browser/search_choice.js   The search row someone moved to stays chosen when file results come in.
require('./lib.js')('search: file results arriving', async ({ page, check }) => {
  const p = await page();
  const r = await p.evaluate(async () => {
    const w = (ms) => new Promise((res) => setTimeout(res, ms));
    YM.test.openSearch(''); await w(100);
    const s = YM.state.layers[YM.state.layers.length - 1];
    s.input.value = 'ra'; s.input.dispatchEvent(new Event('input'));
    for (let k = 0; k < 5; k++) s.key('down');   // down to a row below where the files go in
    const before = s.found[s.focus], n0 = s.found.length;
    await w(800);                                   // the file search answers
    const after = s.found[s.focus];
    return { n0, n1: s.found.length, files: s.found.filter((f) => f.kind === 'file').length, before: before && before.title, after: after && after.title, marked: s.results.children[s.focus] && s.results.children[s.focus].classList.contains('focus') };
  });
  check('file results came in (the stand-in has some for "ra")', r.files > 0 && r.n1 > r.n0, r);
  check('the chosen row is still the same entry', r.before === r.after, r);
  check('…and it is the one shown as chosen', r.marked, r);
  check('no page errors', !p.errors.length, p.errors);
});
