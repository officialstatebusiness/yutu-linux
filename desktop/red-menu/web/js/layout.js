/* Yutu game menu: where tiles stand. Pure sums, no page access.
   The numbers are the ones in Yutu/docs/HOME-AND-DESKTOP-DESIGN.md, sections 3.1 and 6.2. All lengths are in
   units (u): 1 u = 1 px on a 1080-high screen. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  var CAMERA = 1200;
  var DEPTHS = {
    deep: { turn: 2.5, turnMax: 12, back: 20, liftZ: 147, rise: 0.18, flat: false },
    gentle: { turn: 1.25, turnMax: 6, back: 10, liftZ: 147, rise: 0.18, flat: false },
    flat: { turn: 0, turnMax: 0, back: 0, liftZ: 0, rise: 0.12, flat: true, grow: 1.08 }
  };
  var SHAPES = {
    tall: { w: 224, h: 336, top: 284, line: 644 },     // the Play row: 2:3 covers
    wide: { w: 256, h: 160, top: 708, line: 884 }      // the Apps row: 16:10 plates
  };
  var GAP = 32;

  function rad(deg) { return deg * Math.PI / 180; }

  /* Places to the right of the centre line: [{x, z, a}], place 0 is the centre. Each tile turns `a` degrees
     toward the centre line and stands `z` back; x is solved so the DRAWN gap to its inner neighbour is GAP.
     `reach` is how far from the centre line the screen goes; one place past it is included so tiles slide in. */
  function places(shape, depthName, reach) {
    var d = DEPTHS[depthName] || DEPTHS.deep, w = SHAPES[shape].w, half = w / 2;
    var out = [{ x: 0, z: 0, a: 0 }], outerDrawn = half, i = 1;
    while (i < 40) {
      var a = Math.min(d.turn * i, d.turnMax), z = -d.back * i;
      var sin = Math.sin(rad(a)), cos = Math.cos(rad(a));
      var zIn = z - half * sin, zOut = z + half * sin;            // a tile on the right shows its outer edge nearer
      var x = (outerDrawn + GAP) * (CAMERA - zIn) / CAMERA + half * cos;
      out.push({ x: x, z: z, a: a });
      var innerDrawn = outerDrawn + GAP;
      outerDrawn = (x + half * cos) * CAMERA / (CAMERA - zOut);
      if (innerDrawn > reach) break;
      i++;
    }
    return out;
  }

  YM.layout = { CAMERA: CAMERA, DEPTHS: DEPTHS, SHAPES: SHAPES, GAP: GAP, places: places };
})(window.YM);
