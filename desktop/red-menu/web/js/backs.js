/* Drawn backgrounds for the Look studio. All painted in the menu's red, so the colour slider turns them with the rest.
   Drawn at half size and 30 times a second, and not at all while the menu is behind another window. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var cv, g, timer, name = null, bits = [], w = 0, h = 0, t = 0, glyphs = '01玉兔核心系统数据内存{}<>/$#%&=+;ABCDEF', TAU = Math.PI * 2;
  function r(a, b) { return a + Math.random() * (b - a); }
  function fade(a) { g.fillStyle = 'rgba(8,0,2,' + a + ')'; g.fillRect(0, 0, w, h); }
  function many(n, make) { bits = []; for (var i = 0; i < n; i++) bits.push(make(i)); }

  /* a point in space, turned and seen from the front */
  function see(x, y, z, ay, ax) {
    var c = Math.cos(ay), s = Math.sin(ay), x1 = x * c + z * s, z1 = z * c - x * s;
    c = Math.cos(ax); s = Math.sin(ax); var y1 = y * c - z1 * s, z2 = z1 * c + y * s, k = 2.6 / (2.6 + z2);
    return [w / 2 + x1 * k * h * 0.42, h * 0.48 + y1 * k * h * 0.42, k];
  }
  function path3(n, at, ay, ax) { g.beginPath(); for (var i = 0; i <= n; i++) { var p = at(i / n), q = see(p[0], p[1], p[2], ay, ax); if (i) g.lineTo(q[0], q[1]); else g.moveTo(q[0], q[1]); } g.stroke(); }
  var SCENES = {
    reactor: { init: function () { many(90, function () { return { a: r(0, TAU), b: r(-1.3, 1.3), d: r(1.1, 1.9), v: r(0.004, 0.016) }; }); },
      draw: function () { fade(0.45); var ay = t / 90, ax = 0.35, i;
        var glow = g.createRadialGradient(w / 2, h * 0.48, 0, w / 2, h * 0.48, h * 0.34); glow.addColorStop(0, 'rgba(255,190,190,' + (0.55 + 0.2 * Math.sin(t / 9)) + ')'); glow.addColorStop(0.25, 'rgba(230,20,40,.5)'); glow.addColorStop(1, 'rgba(120,0,10,0)');
        g.fillStyle = glow; g.fillRect(0, 0, w, h); g.lineWidth = 1;
        g.strokeStyle = 'rgba(255,60,72,.55)';
        for (i = 0; i < 9; i++) path3(36, function (u) { var a = u * TAU, m = i * Math.PI / 9; return [Math.cos(a) * Math.cos(m) * 0.75, Math.sin(a) * 0.75, Math.cos(a) * Math.sin(m) * 0.75]; }, ay, ax);
        g.lineWidth = 2.2;
        [[1.15, 0.5, t / 37], [1.4, -0.9, -t / 53], [1.65, 1.35, t / 71]].forEach(function (ring) { g.strokeStyle = 'rgba(255,42,56,.85)';
          path3(60, function (u) { var a = u * TAU; return [Math.cos(a) * ring[0], Math.sin(a) * ring[0] * Math.sin(ring[1]), Math.sin(a) * ring[0] * Math.cos(ring[1])]; }, ring[2], ax); });
        bits.forEach(function (b) { b.a += b.v; var q = see(Math.cos(b.a) * b.d, b.b * 0.5, Math.sin(b.a) * b.d, ay * 0.4, ax); g.fillStyle = 'rgba(255,200,205,' + Math.min(1, q[2] - 0.35) + ')'; g.fillRect(q[0], q[1], q[2] * 2, q[2] * 2); }); } },
    tunnel: { init: function () { many(80, function () { return { a: r(0, TAU), z: r(0, 1) }; }); },
      draw: function () { fade(0.5); var R = Math.hypot(w, h) * 0.56, sides = 8, i, k, spin = t / 160;
        function corner(z, i) { var s = 0.08 / (0.08 + z), a = i * TAU / sides + spin + z * 1.6;
          return [w / 2 + Math.sin(t / 75) * w * 0.06 * z + Math.cos(a) * R * s, h / 2 + Math.cos(t / 95) * h * 0.07 * z + Math.sin(a) * R * s]; }
        for (k = 0; k < 16; k++) { var z = ((k / 16 - t / 260) % 1 + 1) % 1;
          g.strokeStyle = 'rgba(255,42,56,' + (1 - z) * 0.9 + ')'; g.lineWidth = 0.6 + (1 - z) * 2.6; g.beginPath();
          for (i = 0; i <= sides; i++) { var p = corner(z, i); if (i) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]); } g.stroke(); }
        g.lineWidth = 1; g.strokeStyle = 'rgba(255,60,75,.3)';
        for (i = 0; i < sides; i++) { g.beginPath(); for (k = 0; k <= 14; k++) { var q = corner(k / 14, i); if (k) g.lineTo(q[0], q[1]); else g.moveTo(q[0], q[1]); } g.stroke(); }
        bits.forEach(function (b) { b.z -= 0.012; if (b.z < 0) { b.z = 1; b.a = r(0, TAU); }
          var s = 0.08 / (0.08 + b.z), s2 = 0.08 / (0.11 + b.z); g.strokeStyle = 'rgba(255,215,220,' + (1 - b.z) + ')'; g.beginPath();
          g.moveTo(w / 2 + Math.cos(b.a) * R * s * 0.8, h / 2 + Math.sin(b.a) * R * s * 0.8); g.lineTo(w / 2 + Math.cos(b.a) * R * s2 * 0.8, h / 2 + Math.sin(b.a) * R * s2 * 0.8); g.stroke(); }); } },
    rain: { init: function () { many(Math.ceil(w / 11), function () { return { y: r(0, h), wait: 0 }; }); },
      draw: function () { fade(0.12); g.font = '11px ui-monospace, monospace'; bits.forEach(function (b, i) {
        if ((t + i) % 2) return;
        g.fillStyle = Math.random() < 0.08 ? '#ffd9dc' : '#ff2a38'; g.fillText(glyphs[Math.random() * glyphs.length | 0], i * 11, b.y);
        b.y = b.y > h && Math.random() < 0.05 ? 0 : b.y + 9; }); } },
    warp: { init: function () { many(260, function () { return { a: r(0, TAU), d: r(0, 1), v: r(0.004, 0.012) }; }); },
      draw: function () { fade(0.35); var R = Math.hypot(w, h) / 2; g.lineCap = 'round'; bits.forEach(function (b) {
        var from = b.d; b.d += b.v * (0.3 + b.d * 2); if (b.d > 1) { b.d = r(0.02, 0.2); b.a = r(0, TAU); return; }
        g.strokeStyle = 'rgba(255,' + (90 + b.d * 140 | 0) + ',' + (100 + b.d * 130 | 0) + ',' + b.d + ')'; g.lineWidth = 0.5 + b.d * 2.4;
        g.beginPath(); g.moveTo(w / 2 + Math.cos(b.a) * from * R, h / 2 + Math.sin(b.a) * from * R);
        g.lineTo(w / 2 + Math.cos(b.a) * b.d * R, h / 2 + Math.sin(b.a) * b.d * R); g.stroke(); }); } },
    grid: { init: function () { many(90, function () { return { x: r(0, 1), y: r(0, 0.52), s: r(0.5, 1.8) }; }); },
      draw: function () { fade(1); var hz = h * 0.56, i, y;
        bits.forEach(function (b) { g.fillStyle = 'rgba(255,200,205,' + (0.3 + 0.3 * Math.sin(t / 14 + b.x * 40)) + ')'; g.fillRect(b.x * w, b.y * h, b.s, b.s); });
        var sun = g.createLinearGradient(0, hz - h * 0.3, 0, hz); sun.addColorStop(0, '#ffb0a0'); sun.addColorStop(1, '#d5101e');
        g.fillStyle = sun; g.beginPath(); g.arc(w / 2, hz, h * 0.24, Math.PI, 0); g.fill();
        g.fillStyle = '#080002'; for (i = 0; i < 6; i++) g.fillRect(0, hz - i * i * h * 0.006 - 4, w, 1 + (5 - i) * 0.6);
        g.strokeStyle = '#ff2a38'; g.lineWidth = 1; g.beginPath(); g.moveTo(0, hz); g.lineTo(w, hz);
        for (i = -14; i <= 14; i++) { g.moveTo(w / 2 + i * w * 0.02, hz); g.lineTo(w / 2 + i * w * 0.14, h); }
        for (i = 0; i < 12; i++) { var z = (i + (t / 30) % 1) / 12; y = hz + z * z * (h - hz); g.moveTo(0, y); g.lineTo(w, y); }
        g.stroke(); } },
    blossom: { init: function () { many(70, function () { return { x: r(0, 1), y: r(0, 1), s: r(3, 11), v: r(0.001, 0.004), a: r(0, TAU), turn: r(-0.05, 0.05) }; }); },
      draw: function () { fade(1); var glow = g.createRadialGradient(w * 0.5, h * 0.3, 0, w * 0.5, h * 0.3, h); glow.addColorStop(0, 'rgba(150,14,34,.55)'); glow.addColorStop(1, 'rgba(8,0,2,0)');
        g.fillStyle = glow; g.fillRect(0, 0, w, h);
        bits.forEach(function (b) { b.y += b.v; b.a += b.turn; if (b.y > 1.05) { b.y = -0.05; b.x = r(0, 1); }
          g.save(); g.translate((b.x + Math.sin(t / 40 + b.s) * 0.02) * w, b.y * h); g.rotate(b.a); g.scale(1, 0.35 + 0.65 * Math.abs(Math.cos(b.a)));
          g.fillStyle = b.s > 7 ? 'rgba(255,120,140,.9)' : 'rgba(255,70,90,.65)'; g.beginPath(); g.moveTo(0, -b.s);
          g.bezierCurveTo(b.s, -b.s, b.s * 0.8, b.s * 0.5, 0, b.s * 0.7); g.bezierCurveTo(-b.s * 0.8, b.s * 0.5, -b.s, -b.s, 0, -b.s); g.fill(); g.restore(); }); } },
    circuit: { init: function () { many(46, function () {
        var x = Math.round(r(0, w) / 16) * 16, y = Math.round(r(0, h) / 16) * 16, pts = [[x, y]];
        for (var i = 0; i < 4; i++) { var len = 16 * Math.round(r(2, 8)), dir = Math.random() < 0.5 ? -1 : 1;
          if (i % 2) y += len * dir; else x += len * dir; pts.push([x, y]); }
        return { pts: pts, at: r(0, 1), v: r(0.004, 0.012) }; }); },
      draw: function () { fade(1); bits.forEach(function (b) {
        g.strokeStyle = 'rgba(255,42,56,.28)'; g.lineWidth = 1.5; g.beginPath(); b.pts.forEach(function (p, i) { if (i) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]); }); g.stroke();
        var end = b.pts[b.pts.length - 1]; g.strokeRect(end[0] - 3, end[1] - 3, 6, 6);
        b.at = (b.at + b.v) % 1; var k = b.at * (b.pts.length - 1), i = k | 0, f = k - i, p = b.pts[i], q = b.pts[i + 1];
        var x = p[0] + (q[0] - p[0]) * f, y = p[1] + (q[1] - p[1]) * f;
        g.fillStyle = 'rgba(255,60,75,.35)'; g.beginPath(); g.arc(x, y, 6, 0, TAU); g.fill(); g.fillStyle = '#ffd9dc'; g.fillRect(x - 1.5, y - 1.5, 3, 3); }); } },
    nebula: { init: function () { many(9, function (i) { return { x: r(0, 1), y: r(0, 1), s: r(0.3, 0.7), p: i * 1.7 }; });
        for (var i = 0; i < 130; i++) bits.push({ star: true, x: r(0, 1), y: r(0, 1), p: r(0, TAU) }); },
      draw: function () { fade(1); g.globalCompositeOperation = 'lighter'; bits.forEach(function (b) {
        if (b.star) { g.fillStyle = 'rgba(255,220,225,' + (0.35 + 0.35 * Math.sin(t / 12 + b.p)) + ')'; g.fillRect(b.x * w, b.y * h, 1.4, 1.4); return; }
        var x = (b.x + Math.sin(t / 260 + b.p) * 0.12) * w, y = (b.y + Math.cos(t / 320 + b.p) * 0.1) * h, R = b.s * h;
        var c = g.createRadialGradient(x, y, 0, x, y, R); c.addColorStop(0, 'rgba(190,20,50,.3)'); c.addColorStop(1, 'rgba(190,20,50,0)');
        g.fillStyle = c; g.fillRect(x - R, y - R, R * 2, R * 2); }); g.globalCompositeOperation = 'source-over'; } }
  };

  function size() {
    var W = Math.ceil(innerWidth / 2), H = Math.ceil(innerHeight / 2);
    if (W === w && H === h) return false;
    w = cv.width = W; h = cv.height = H; return true;
  }
  function step() {
    if (document.hidden || !document.hasFocus()) return;
    if (size()) SCENES[name].init();
    if (!document.body.classList.contains('no-motion')) t++;
    SCENES[name].draw();
  }
  YM.backs = { names: Object.keys(SCENES), set: function (which) {
    if (!SCENES[which]) which = null;
    if (which && !cv) { cv = document.createElement('canvas'); cv.id = 'coderain'; g = cv.getContext('2d');
      var at = document.getElementById('backdrop'); at.parentNode.insertBefore(cv, document.getElementById('mist') || at.nextSibling); }
    if (cv) cv.style.display = which ? '' : 'none';
    if (which === name) return;
    name = which; clearInterval(timer);
    if (!which) return;
    w = h = 0; size(); g.fillStyle = '#080002'; g.fillRect(0, 0, w, h); SCENES[name].init(); SCENES[name].draw();
    timer = setInterval(step, 33);
  } };
})(window.YM);
