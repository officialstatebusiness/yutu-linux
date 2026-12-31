/* Optional face switches, shared by the game menu and the desktop app. Only reads face points; no camera, no model.

     mouth   a mouth opened wide and held a moment is one click; it must close before the next
     lids    eyes kept shut rest the eye or head pointer, so nothing is chosen while not looking
*/
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var T = {
    open: 0.33, closed: 0.18, hold: 400,         /* mouth gap over the eye-to-eye width; talking stays well under */
    lidShut: 0.12, lidOpen: 0.16, lidHold: 300   /* lid gap over eye width; a blink is shorter than the hold */
  };
  /* points are shares of the picture's width and height, so height is scaled by the picture's shape */
  function far(a, b, shape) { return Math.hypot(a.x - b.x, (a.y - b.y) * shape); }

  function gape(p, shape) {
    if (!p || p.length < 388) return null;
    return far(p[13], p[14], shape || 0.75) / (far(p[33], p[263], shape || 0.75) || 0.001);
  }
  function lids(p, shape) {
    if (!p || p.length < 388) return null;
    var s = shape || 0.75;
    return (far(p[159], p[145], s) / (far(p[33], p[133], s) || 0.001) + far(p[386], p[374], s) / (far(p[362], p[263], s) || 0.001)) / 2;
  }

  /* feed(ratio, now) is true once for each opening that lasts */
  function clicker() {
    var ready = false, since = null;
    return function (ratio, now) {
      if (ratio === null) { ready = false; since = null; return false; }
      if (ratio < T.closed) { ready = true; since = null; return false; }
      if (ratio < T.open || !ready) { since = null; return false; }
      if (since === null) since = now;
      if (now - since < T.hold) return false;
      ready = false; since = null; return true;
    };
  }

  /* feed(ratio, now) is true while the eyes are being kept shut */
  function rester() {
    var shut = false, since = null;
    return function (ratio, now) {
      if (ratio === null) { since = null; return (shut = false); }
      if (shut) { if (ratio > T.lidOpen) { shut = false; since = null; } }
      else if (ratio < T.lidShut) { if (since === null) since = now; if (now - since >= T.lidHold) shut = true; }
      else since = null;
      return shut;
    };
  }

  YM.faceExtras = { T: T, gape: gape, lids: lids, clicker: clicker, rester: rester };
})(window.YM);
