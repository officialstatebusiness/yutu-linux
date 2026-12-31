/* Looking to point: turns the face points into a few numbers, and learns from a short calibration where on the
   screen those numbers mean. No camera and no model in here. Calibration is kept in this browser only. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-look-1';
  /* point numbers in the 478-point face: eye corners, lids, iris centres, nose tip */
  var EYES = [{ a: 33, b: 133, top: 159, low: 145, iris: 468 }, { a: 362, b: 263, top: 386, low: 374, iris: 473 }];

  /* head: [turn, nod]. eyes: [irisAcross, irisDown, turn, nod, lidGap]. null when the face is not all there. */
  function features(points, mode) {
    if (!points || points.length < 478) return null;
    var l = points[33], r = points[263], nose = points[1];
    var w = Math.hypot(r.x - l.x, r.y - l.y) || 0.001;
    var ux = (r.x - l.x) / w, uy = (r.y - l.y) / w;                 /* along the eyes, so a tilted head cancels */
    function along(p, o) { return (p.x - o.x) * ux + (p.y - o.y) * uy; }
    function down(p, o) { return -(p.x - o.x) * uy + (p.y - o.y) * ux; }
    var mid = { x: (l.x + r.x) / 2, y: (l.y + r.y) / 2 };
    var turn = -along(nose, mid) / w, nod = down(nose, mid) / w;    /* turn is flipped like a mirror */
    if (mode === 'head') return [turn, nod];
    var across = 0, updown = 0, open = 0;
    EYES.forEach(function (e) {
      var a = points[e.a], b = points[e.b], c = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, width = Math.hypot(b.x - a.x, b.y - a.y) || 0.001;
      across += -along(points[e.iris], c) / width / 2;
      updown += down(points[e.iris], c) / width / 2;
      open += Math.hypot(points[e.top].x - points[e.low].x, points[e.top].y - points[e.low].y) / width / 2;
    });
    return [across, updown, turn, nod, open];
  }

  /* least squares with a small penalty, so that numbers that barely moved do not get huge weights */
  function solve(rows, targets, ridge) {
    var n = rows[0].length, A = [], b = [], i, j, k;
    for (i = 0; i < n; i++) { A[i] = []; b[i] = 0; for (j = 0; j < n; j++) A[i][j] = i === j && i > 0 ? ridge : 0; }
    for (k = 0; k < rows.length; k++) for (i = 0; i < n; i++) { b[i] += rows[k][i] * targets[k]; for (j = 0; j < n; j++) A[i][j] += rows[k][i] * rows[k][j]; }
    for (i = 0; i < n; i++) {
      var best = i; for (k = i + 1; k < n; k++) if (Math.abs(A[k][i]) > Math.abs(A[best][i])) best = k;
      var tr = A[i]; A[i] = A[best]; A[best] = tr; var tb = b[i]; b[i] = b[best]; b[best] = tb;
      if (Math.abs(A[i][i]) < 1e-12) return null;
      for (k = i + 1; k < n; k++) { var f = A[k][i] / A[i][i]; for (j = i; j < n; j++) A[k][j] -= f * A[i][j]; b[k] -= f * b[i]; }
    }
    var out = [];
    for (i = n - 1; i >= 0; i--) { var v = b[i]; for (j = i + 1; j < n; j++) v -= A[i][j] * out[j]; out[i] = v / A[i][i]; }
    return out;
  }

  /* samples: [{f: features, x, y}] in screen shares. Returns {mean, spread, x, y, error} or null. */
  function fit(samples) {
    if (!samples || samples.length < 12) return null;
    var n = samples[0].f.length, mean = [], spread = [], i;
    for (i = 0; i < n; i++) {
      mean[i] = samples.reduce(function (s, q) { return s + q.f[i]; }, 0) / samples.length;
      spread[i] = Math.sqrt(samples.reduce(function (s, q) { return s + Math.pow(q.f[i] - mean[i], 2); }, 0) / samples.length) || 1;
    }
    var rows = samples.map(function (q) { return [1].concat(q.f.map(function (v, k) { return (v - mean[k]) / spread[k]; })); });
    var x = solve(rows, samples.map(function (q) { return q.x; }), 0.6), y = solve(rows, samples.map(function (q) { return q.y; }), 0.6);
    if (!x || !y) return null;
    var model = { mean: mean, spread: spread, x: x, y: y, spots: Object.keys(samples.reduce(function (seen, q) { seen[q.x + ' ' + q.y] = 1; return seen; }, {})).length };
    model.error = samples.reduce(function (s, q) { var p = apply(model, q.f); return s + Math.hypot(p.x - q.x, p.y - q.y); }, 0) / samples.length;
    return model;
  }
  function apply(model, f) {
    var row = [1].concat(f.map(function (v, k) { return (v - model.mean[k]) / model.spread[k]; }));
    function dot(w) { return Math.max(0, Math.min(1, w.reduce(function (s, c, i) { return s + c * row[i]; }, 0))); }
    return { x: dot(model.x), y: dot(model.y) };
  }

  /* a hand calibration is only worth using if it saw most of the dots and then lands near them; one made while
     the hand was not following the dots sends the pointer anywhere */
  function good(model) { return !!model && model.spots >= 6 && model.error <= 0.12; }

  /* where the calibration dots go. quick: eight dots and a few looks at each, about ten seconds */
  function spots(quick) {
    var out = [];
    (quick ? [0.1, 0.9, 0.5] : [0.5, 0.1, 0.9]).forEach(function (y) { [0.5, 0.06, 0.94].forEach(function (x) { if (!quick || x !== 0.5 || y !== 0.5) out.push({ x: x, y: y }); }); });
    return out;
  }

  function saved() { try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; } }
  function store(mode, model) { var all = saved(); if (model) all[mode] = model; else delete all[mode]; try { localStorage.setItem(KEY, JSON.stringify(all)); } catch (e) { /* private window */ } }

  /* A pointer that follows: holds still for small jitter, moves quickly for real movement. When not calibrated,
     head pointing still works from the middle of the first view of the face. */
  function pointer(mode) {
    var model = saved()[mode] || null, home = null, at = null;
    return {
      calibrated: !!model,
      feed: function (points) {
        var f = features(points, mode);
        if (!f) { at = null; return null; }
        var to;
        if (model) to = apply(model, f);
        else if (mode === 'head') { home = home || f; to = { x: Math.max(0, Math.min(1, 0.5 + (f[0] - home[0]) * 3.2)), y: Math.max(0, Math.min(1, 0.5 + (f[1] - home[1]) * 4.5)) }; }
        else return null;                                           /* eyes mean nothing before calibration */
        if (!at) at = to;
        var far = Math.hypot(to.x - at.x, to.y - at.y), ease = Math.max(mode === 'eyes' ? 0.08 : 0.15, Math.min(0.7, far * (mode === 'eyes' ? 1.8 : 4)));
        at = { x: at.x + (to.x - at.x) * ease, y: at.y + (to.y - at.y) * ease };
        return at;
      }
    };
  }

  /* Resting the pointer on one thing for a while presses it. Returns 0..1 and calls press once. */
  function dweller(ms) {
    var on = null, since = 0, done = false;
    return function (target, now, press) {
      if (target !== on) { on = target; since = now; done = false; }
      if (!on || done) return 0;
      var share = (now - since) / ms;
      if (share >= 1) { done = true; press(on); return 0; }
      return share;
    };
  }

  YM.face = { spots: spots, features: features, fit: fit, good: good, apply: apply, pointer: pointer, dweller: dweller, store: store, saved: saved };
})(window.YM);
