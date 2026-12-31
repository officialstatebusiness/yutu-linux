/* The hand learner: your own small model, trained on this computer from your own hand. It keeps examples of each
   shape as plain numbers (finger angles and spacings, never pictures) and names a new hand by its nearest
   examples. No downloaded weights, nothing sent anywhere. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-hand-1', K = 7;
  var SHAPES = [
    { id: 'point', ask: 'Point with your first finger. Tilt and move it a little.' },
    { id: 'open', ask: 'Open your hand flat. Move it a little.' },
    { id: 'relaxed', ask: 'Let your hand rest, loose, not doing anything.' },
    { id: 'pinch', ask: 'Pinch: thumb and first finger touching.' },
    { id: 'three', ask: 'Three fingers up: first, middle and ring.' },
    { id: 'fist', ask: 'Make a fist.' }
  ];
  function d(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, (a.z || 0) - (b.z || 0)); }
  /* numbers that do not change when the hand moves, turns or comes nearer */
  function features(p) {
    if (!p || p.length < 21) return null;
    var palm = d(p[0], p[9]) || 1e-6, f = [];
    [1, 5, 9, 13, 17].forEach(function (base) {
      [[0, base, base + 1], [base, base + 1, base + 2], [base + 1, base + 2, base + 3]].forEach(function (j) {
        var a = p[j[0]], b = p[j[1]], c = p[j[2]], ab = d(a, b) || 1e-6, bc = d(b, c) || 1e-6;
        f.push(((b.x - a.x) * (c.x - b.x) + (b.y - a.y) * (c.y - b.y) + ((b.z || 0) - (a.z || 0)) * ((c.z || 0) - (b.z || 0))) / (ab * bc));
      });
    });
    [4, 8, 12, 16, 20].forEach(function (t) { f.push(d(p[0], p[t]) / palm); });
    [8, 12, 16, 20].forEach(function (t) { f.push(d(p[4], p[t]) / palm); });
    f.push(d(p[8], p[12]) / palm, d(p[12], p[16]) / palm, d(p[16], p[20]) / palm);
    return f;
  }
  function gap(a, b) { var s = 0; for (var i = 0; i < a.length; i++) s += (a[i] - b[i]) * (a[i] - b[i]); return Math.sqrt(s); }
  function model(examples) {
    var list = [];
    Object.keys(examples || {}).forEach(function (id) { (examples[id] || []).forEach(function (f) { list.push({ id: id, f: f }); }); });
    if (Object.keys(examples || {}).length < 2 || list.length < 40) return null;
    return {
      /* -> {label, sure 0..1}; label '' when the hand is like none of the examples */
      name: function (points) {
        var f = features(points); if (!f) return { label: '', sure: 0 };
        var near = list.map(function (e) { return { id: e.id, g: gap(f, e.f) }; }).sort(function (a, b) { return a.g - b.g; }).slice(0, K);
        if (near[0].g > 1.6) return { label: '', sure: 0 };
        var votes = {}, all = 0;
        near.forEach(function (n) { var w = 1 / (0.05 + n.g); votes[n.id] = (votes[n.id] || 0) + w; all += w; });
        var best = Object.keys(votes).sort(function (a, b) { return votes[b] - votes[a]; })[0];
        return { label: best, sure: votes[best] / all };
      }
    };
  }
  function read() { try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (e) { return null; } }
  var cache;
  function saved() { if (cache === undefined) cache = model(read()); return cache; }
  function store(examples) {
    try { if (examples) localStorage.setItem(KEY, JSON.stringify(examples)); else localStorage.removeItem(KEY); } catch (e) { return false; }
    cache = undefined; return true;
  }
  YM.learn = { SHAPES: SHAPES, features: features, model: model, saved: saved, store: store };
})(window.YM);
