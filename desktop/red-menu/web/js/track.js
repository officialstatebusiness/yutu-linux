/* Kristal tracking: our own small model, which says where the fingertip really is from its last few readings. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var HOLD = 0.002, GAP = 250;
  function make() {
    var m = YM.trackModel, past = [], shown = null, then = 0;
    if (!m) return null;
    return function (tip, now) {                      /* tip: {x, y} in picture shares -> {x, y} */
      if (now - then > GAP) { past = []; shown = null; }
      then = now;
      past.unshift([tip.x, tip.y]); if (past.length > m.past) past.pop();
      var a = [], k, q;
      for (k = 0; k < m.past; k++) { q = past[k] || past[past.length - 1]; a.push((q[0] - tip.x) / m.scale, (q[1] - tip.y) / m.scale); }
      m.layers.forEach(function (L, l) {
        var z = [], o, i, s;
        for (o = 0; o < L.out; o++) { s = L.b[o]; for (i = 0; i < L.inn; i++) s += L.w[o * L.inn + i] * a[i]; z.push(l < m.layers.length - 1 ? Math.tanh(s) : s); }
        a = z;
      });
      var to = { x: tip.x + a[0] * m.scale, y: tip.y + a[1] * m.scale };
      if (!shown || Math.hypot(to.x - shown.x, to.y - shown.y) > HOLD) shown = to;
      return shown;
    };
  }
  YM.track = { make: make };
})(window.YM);
