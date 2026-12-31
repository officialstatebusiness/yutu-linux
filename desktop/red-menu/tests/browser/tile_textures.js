'use strict';
// node tests/browser/tile_textures.js   Dragging the Colour slider does not pile up tile textures.
require('./lib.js')('tile faces while the colour changes', async ({ page, check }) => {
  const p = await page();
  const drag = (mech) => p.evaluate(async (mech) => {
    const w = (ms) => new Promise((r) => setTimeout(r, ms));
    if (!document.body.classList.contains('gl')) return { gl: false };
    if (!window.__tex) {
      window.__tex = { made: 0, freed: 0 };
      const P = WebGL2RenderingContext.prototype, c = P.createTexture, d = P.deleteTexture;
      P.createTexture = function () { window.__tex.made++; return c.apply(this, arguments); };
      P.deleteTexture = function () { window.__tex.freed++; return d.apply(this, arguments); };
    }
    document.body.classList.toggle('mech', mech); await w(1500);
    const t0 = Object.assign({}, window.__tex);
    for (let h = 0; h < 40; h++) { YM.studio.cfg.hue = h * 4; await w(40); }   // a slow drag of the Colour slider
    await w(2000);
    return { gl: true, tiles: YM.state.rows[0].tiles.length, live: (window.__tex.made - t0.made) - (window.__tex.freed - t0.freed), made: window.__tex.made - t0.made };
  }, mech);
  const plain = await drag(false);
  if (!plain.gl) { check('(no WebGL in this browser: nothing to check)', true); return; }
  check('in the usual look the faces are not painted again for each colour', plain.made === 0, plain);
  const mech = await drag(true);
  check('in the mech look (its red tab takes the colour) the faces are painted again, and the old ones let go', mech.made > 0 && mech.live <= mech.tiles + 2, mech);
  check('no page errors', !p.errors.length, p.errors);
});
