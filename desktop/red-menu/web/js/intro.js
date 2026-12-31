/* Start-up. Three choices (Look studio): the made video, a live 3D sequence made of their words and colour,
   or none. Any key, click or pinch skips it. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  function still() { return window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.body.classList.contains('no-motion'); }
  function clamp(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
  function ease(v) { v = clamp(v); return 1 - Math.pow(1 - v, 3); }

  YM.intro = function (asked) {
    var cfg = YM.studio.cfg, mode = asked || cfg.boot;
    if (mode === 'off' || (!asked && still()) || document.getElementById('intro')) return;
    var box = document.createElement('div'); box.id = 'intro';
    box.innerHTML = '<p>Press any key to skip</p>';
    document.body.appendChild(box);
    var done = false, raf = 0, began = Date.now();
    function end() {
      if (done) return; done = true; cancelAnimationFrame(raf);
      window.removeEventListener('keydown', skip, true);
      box.classList.add('gone');
      if (YM.arrive) YM.arrive();
      setTimeout(function () { box.remove(); }, 700);
    }
    function skip(e) { e.stopImmediatePropagation(); e.preventDefault(); if (Date.now() - began > 300) end(); }
    window.addEventListener('keydown', skip, true); box.addEventListener('pointerdown', skip); box.addEventListener('click', skip);
    if (mode === 'clip') clip(box, end); else live(box, end, function (id) { raf = id; }, function () { return done; });
  };

  function clip(box, end) {
    var v = document.createElement('video'); v.src = 'art/boot.mp4'; v.playsInline = true; v.preload = 'auto';
    box.insertBefore(v, box.firstChild);
    v.addEventListener('ended', end); v.addEventListener('error', end);
    function quiet() { v.muted = true; v.play().catch(end); }
    var sounds = !YM.state || !YM.state.settings || YM.state.settings.sounds;
    if (!sounds) quiet(); else v.play().catch(quiet);                      // browsers may hold sound back until a key press
    setTimeout(end, 20000);                                                // never stuck behind a video that stalls
  }

  /* data falls, the name arrives in thick letters, breaks into a rush of light, and the emblem lands */
  function live(box, end, keep, over) {
    var c = document.createElement('canvas'); box.insertBefore(c, box.firstChild);
    var W = c.width = Math.min(1920, innerWidth), H = c.height = Math.round(W * innerHeight / innerWidth), g = c.getContext('2d');
    var cfg = YM.studio.cfg, hue = cfg.bootColour === 'menu' ? cfg.hue : 225;
    function col(l, a, s) { return 'hsla(' + ((hue + 355) % 360) + ',' + (s == null ? 95 : s) + '%,' + l + '%,' + a + ')'; }
    var glyphs = '01玉兔核心系统{}<>/$#%&=+;ABCDEF', rain = [], rays = [], i;
    for (i = 0; i < 90; i++) rain.push({ x: Math.random(), y: Math.random(), v: 0.15 + Math.random() * 0.5, s: 0.5 + Math.random() });
    for (i = 0; i < 160; i++) rays.push({ a: Math.random() * Math.PI * 2, r: Math.random(), v: 0.5 + Math.random() });
    function word(text, size) {
      var w = document.createElement('canvas'), x = w.getContext('2d'), font = '900 ' + size + 'px ' + YM.studio.face();
      x.font = font; w.width = Math.ceil(x.measureText(text).width) + 40; w.height = Math.ceil(size * 1.35);
      function paint(fill, edge) { var k = document.createElement('canvas'); k.width = w.width; k.height = w.height; var y = k.getContext('2d');
        y.font = font; y.textAlign = 'center'; y.textBaseline = 'middle'; y.lineJoin = 'round';
        if (edge) { y.lineWidth = Math.max(2, size / 30); y.strokeStyle = col(90, 1); y.strokeText(text, k.width / 2, k.height / 2); }   // under the fill, so joins stay clean
        y.fillStyle = fill; y.fillText(text, k.width / 2, k.height / 2); return YM.studio.cut(k); }
      var grad = x.createLinearGradient(0, 0, 0, w.height); grad.addColorStop(0, col(78, 1)); grad.addColorStop(1, col(48, 1));
      return { front: paint(grad, true), side: paint(col(30, 1)), w: w.width, h: w.height };
    }
    var name = word((cfg.bootText || 'YUTU OS').slice(0, 24), Math.round(H * 0.24)), seal = word('玉兔', Math.round(H * 0.36));
    var fit = Math.min(1, W * 0.86 / name.w);
    function thick(art, cx, cy, scale, tilt, alpha) {          // the same letters stacked back into the distance
      for (var d = 16; d >= 0; d--) {
        var k = scale * (1 - d * 0.006), img = d ? art.side : art.front;
        g.globalAlpha = alpha; g.setTransform(k, 0, tilt * k * 0.2, k, cx + d * tilt * 3, cy + d * 1.8);
        g.drawImage(img, -art.w / 2, -art.h / 2);
      }
      g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1;
    }
    function ears(cx, cy, s, a) {                             // the rabbit's ears over the emblem, our own mark
      g.globalAlpha = a; g.fillStyle = col(72, 1); g.strokeStyle = col(92, 1); g.lineWidth = 3;
      [-1, 1].forEach(function (side) { g.beginPath(); g.ellipse(cx + side * s * 0.34, cy - s, s * 0.17, s * 0.5, side * 0.28, 0, Math.PI * 2); g.fill(); g.stroke(); });
      g.globalAlpha = 1;
    }
    var start = performance.now();
    function draw(now) {
      if (over()) return;
      var t = (now - start) / 1000; keep(requestAnimationFrame(draw));
      g.fillStyle = col(4, t < 5.6 ? 0.35 : 0.55, 80); g.fillRect(0, 0, W, H);
      if (t < 4.6) {
        var size = Math.round(H / 46); g.font = size + 'px ui-monospace, Menlo, monospace';
        rain.forEach(function (r, n) {
          var y = ((r.y + t * r.v) % 1.2) * H, x = r.x * W + Math.sin(y / H * 3) * (r.x - 0.5) * W * 0.12 * clamp(t - 1);
          for (var j = 0; j < 12; j++) { g.fillStyle = col(j ? 55 : 90, (1 - j / 12) * 0.55 * r.s); g.fillText(glyphs[(n + j + Math.floor(t * 6)) % glyphs.length], x, y - j * size); }
        });
      }
      if (t > 0.9 && t < 5.0) {
        var inn = ease((t - 0.9) / 1.3), out = clamp((t - 4.1) / 0.9), k = fit * (0.35 + 0.65 * inn + 0.04 * (t - 2) + out * out * 2.6);
        if (t > 2.2 && t < 3.2) for (i = 3; i > 0; i--) thick(name, W / 2 - i * 40 * (3.2 - t), H * 0.45, k * (1 + i * 0.07), 0.6, 0.10);
        thick(name, W / 2, H * (0.45 + (1 - inn) * 0.4), k, (1 - inn) * 1.6 + Math.sin(t * 1.3) * 0.25 + out * 2, 1 - out);
        if (t > 3.6) for (i = 0; i < 26; i++) { var gy = H * 0.3 + Math.random() * H * 0.3; g.drawImage(c, 0, gy, W, H / 90, (Math.random() - 0.5) * W * 0.08 * out, gy, W, H / 90); }
      }
      if (t > 4.3 && t < 6.0) {                                // the rush through light
        var p = clamp((t - 4.3) / 1.4);
        g.lineCap = 'round';
        rays.forEach(function (r) {
          var a = ((r.r + p * r.v * 1.6) % 1), len = 0.02 + a * 0.16, R = Math.hypot(W, H) / 2;
          g.strokeStyle = col(55 + a * 40, a); g.lineWidth = 1 + a * 5; g.beginPath();
          g.moveTo(W / 2 + Math.cos(r.a) * a * R, H / 2 + Math.sin(r.a) * a * R);
          g.lineTo(W / 2 + Math.cos(r.a) * (a + len) * R, H / 2 + Math.sin(r.a) * (a + len) * R); g.stroke();
        });
        var flash = Math.max(0, 1 - Math.abs(t - 5.6) / 0.35);
        g.fillStyle = col(92, flash); g.fillRect(0, 0, W, H);
      }
      if (t > 5.6) {
        var s = ease((t - 5.6) / 0.7), k2 = 1 + (1 - s) * 1.6;
        for (i = 3; i > 0; i--) thick(seal, W / 2, H * 0.54, k2 * (1 + i * 0.09 * (1 - s)), 0, 0.12 * (1 - s));
        ears(W / 2 + seal.w * 0.22 * k2, H * 0.54 - seal.h * 0.18 * k2, H * 0.11 * k2, s);
        thick(seal, W / 2, H * 0.54, k2, Math.sin(t * 2) * 0.15, 1);
      }
      if (t > 7.8) end();
    }
    keep(requestAnimationFrame(draw));
  }
})(window.YM);
