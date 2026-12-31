/* Yutu game menu: the night-river backdrop and the drawn covers. Painted once into a canvas; nothing here
   runs again until the look or the window size changes. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  function rng(seed) {                      // small repeatable random numbers, so the picture never changes by itself
    var a = seed >>> 0;
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      var t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  function hash(text) {
    var hsh = 2166136261;
    for (var i = 0; i < text.length; i++) { hsh ^= text.charCodeAt(i); hsh = Math.imul(hsh, 16777619); }
    return hsh >>> 0;
  }

  /* One row of karst towers: steep sides, round tops. */
  function peaks(ctx, w, yBase, hMax, count, rnd, top, bottom, widths) {
    var list = [], i;
    for (i = 0; i < count; i++) {
      list.push({ cx: (i + 0.15 + rnd() * 0.7) / count * w * 1.1 - w * 0.05,
                  hw: (widths[0] + rnd() * (widths[1] - widths[0])) * hMax,
                  ht: hMax * (0.42 + 0.58 * rnd()), p: 2.1 + rnd() * 1.6, sh: 0.5 + rnd() * 0.25 });
    }
    var grad = ctx.createLinearGradient(0, yBase - hMax, 0, yBase);
    grad.addColorStop(0, top); grad.addColorStop(1, bottom);
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.moveTo(0, yBase + 2);
    for (var x = 0; x <= w; x += 2) {
      var y = hMax * 0.05 * (1 + Math.sin(x * 0.013 + count));
      for (i = 0; i < count; i++) {
        var p = list[i], t = Math.abs((x - p.cx) / p.hw);
        if (t < 1) y = Math.max(y, p.ht * Math.pow(1 - Math.pow(t, p.p), p.sh));
      }
      ctx.lineTo(x, yBase - y);
    }
    ctx.lineTo(w, yBase + 2); ctx.closePath(); ctx.fill();
  }

  function mistBand(ctx, w, y, hh, rgba, alpha) {
    var g = ctx.createLinearGradient(0, y - hh, 0, y + hh);
    g.addColorStop(0, rgba + '0)'); g.addColorStop(0.5, rgba + alpha + ')'); g.addColorStop(1, rgba + '0)');
    ctx.fillStyle = g; ctx.fillRect(0, y - hh, w, hh * 2);
  }

  /* The whole scene: sky, stars, moon, four rows of peaks with mist between them, the river and a small boat. */
  YM.paintBackdrop = function (canvas, look, w, h) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2), S = look.scene, rnd = rng(20261222);
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    var ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var horizon = h * 0.815;

    var sky = ctx.createLinearGradient(0, 0, 0, horizon);
    sky.addColorStop(0, S.sky[0]); sky.addColorStop(0.55, S.sky[1]); sky.addColorStop(1, S.sky[2]);
    ctx.fillStyle = sky; ctx.fillRect(0, 0, w, horizon + 1);

    if (S.stars) {
      for (var i = 0; i < 150; i++) {
        var sx = rnd() * w, sy = rnd() * horizon * 0.72, r = 0.4 + rnd() * 1.1;
        ctx.fillStyle = 'rgba(255,255,255,' + (0.12 + rnd() * 0.55).toFixed(2) + ')';
        ctx.beginPath(); ctx.arc(sx, sy, r, 0, 6.3); ctx.fill();
      }
    }

    /* The moon's disc is its own piece of the page (#moon in menu.css) so the wash over the scene does not grey it;
       only its glow and its path on the water are painted here. Keep these three numbers the same as in the CSS. */
    var mx = w * 0.77, my = h * 0.155, mr = h * 0.058;
    var glow = ctx.createRadialGradient(mx, my, mr * 0.6, mx, my, mr * 6.5);
    glow.addColorStop(0, S.glow + '0.46)'); glow.addColorStop(0.35, S.glow + '0.13)'); glow.addColorStop(1, S.glow + '0)');
    ctx.fillStyle = glow; ctx.fillRect(0, 0, w, horizon);

    if (S.grid) {                                  // the neon look: a faint floor of lines under the sky
      ctx.strokeStyle = 'rgba(0,229,255,0.10)'; ctx.lineWidth = 1;
      for (var gx = -8; gx <= 8; gx++) { ctx.beginPath(); ctx.moveTo(w / 2 + gx * w * 0.02, horizon * 0.62); ctx.lineTo(w / 2 + gx * w * 0.16, horizon); ctx.stroke(); }
    }

    var P = S.peaks;
    peaks(ctx, w, horizon, h * 0.36, 9, rnd, P[0], P[1], [0.10, 0.20]);
    mistBand(ctx, w, horizon - h * 0.045, h * 0.07, S.mist, 0.30);
    peaks(ctx, w, horizon, h * 0.27, 7, rnd, P[1], P[2], [0.14, 0.26]);
    mistBand(ctx, w, horizon - h * 0.02, h * 0.05, S.mist, 0.26);
    peaks(ctx, w, horizon, h * 0.17, 6, rnd, P[2], P[3], [0.20, 0.38]);

    var river = ctx.createLinearGradient(0, horizon, 0, h);
    river.addColorStop(0, S.river[0]); river.addColorStop(1, S.river[1]);
    ctx.fillStyle = river; ctx.fillRect(0, horizon, w, h - horizon);

    for (var k = 0; k < 26; k++) {                 // the moon's path on the water: short strokes that widen toward us
      var t = k / 25, yy = horizon + 4 + t * (h - horizon - 8), ww = mr * (0.5 + t * 2.4) * (0.6 + rnd() * 0.7);
      ctx.fillStyle = S.glow + (0.30 * (1 - t * 0.75)).toFixed(2) + ')';
      ctx.fillRect(mx - ww / 2 + (rnd() - 0.5) * mr * 0.5, yy, ww, Math.max(1, h * 0.0022));
    }
    mistBand(ctx, w, horizon + h * 0.006, h * 0.03, S.mist, 0.34);

    // a river boat with one figure and a pole, small, left of the centre line
    var bx = w * 0.27, by = horizon + (h - horizon) * 0.36, bl = h * 0.055;
    ctx.fillStyle = P[3]; ctx.strokeStyle = P[3]; ctx.lineWidth = Math.max(1, h * 0.0016);
    ctx.beginPath(); ctx.moveTo(bx - bl, by - bl * 0.10); ctx.quadraticCurveTo(bx, by + bl * 0.16, bx + bl, by - bl * 0.16);
    ctx.quadraticCurveTo(bx, by + bl * 0.02, bx - bl, by - bl * 0.10); ctx.fill();
    ctx.beginPath(); ctx.arc(bx - bl * 0.2, by - bl * 0.50, bl * 0.07, 0, 6.3); ctx.fill();
    ctx.fillRect(bx - bl * 0.25, by - bl * 0.43, bl * 0.10, bl * 0.42);
    ctx.beginPath(); ctx.moveTo(bx - bl * 0.38, by - bl * 0.36); ctx.lineTo(bx - bl * 0.02, by - bl * 0.36);        // hat brim
    ctx.moveTo(bx - bl * 0.12, by - bl * 0.62); ctx.lineTo(bx + bl * 0.62, by + bl * 0.20); ctx.stroke();           // pole
  };

  /* A drawn cover for a game that brought no picture of its own: peaks and a disc in one of six palettes,
     chosen by the title, with the title set at the foot. Returned as a picture address; made once per title. */
  var PALETTES = [
    ['#0f2a2a', '#1f5a52', '#8fd0b8', '#f2efdf'], ['#2a0f10', '#7a2420', '#e2a86a', '#f8ead4'],
    ['#101a33', '#27407a', '#9bb8e8', '#f1eee2'], ['#2a1b08', '#7a5318', '#f0c66a', '#fbf2dc'],
    ['#22102a', '#5a2a72', '#d6a0e8', '#f6eaf8'], ['#12241c', '#3f6f5c', '#c9dfc0', '#f4f3e4']
  ];
  var coverCache = {};
  YM.drawCover = function (title) {
    if (coverCache[title]) return coverCache[title];
    var w = 448, h = 672, c = document.createElement('canvas'), seed = hash(title), rnd = rng(seed);
    c.width = w; c.height = h;
    var ctx = c.getContext('2d'), pal = PALETTES[seed % PALETTES.length];
    var g = ctx.createLinearGradient(0, 0, 0, h);
    g.addColorStop(0, pal[0]); g.addColorStop(0.72, pal[1]); g.addColorStop(1, pal[0]);
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);
    var dx = w * (0.28 + rnd() * 0.44), dy = h * (0.20 + rnd() * 0.12), dr = w * (0.13 + rnd() * 0.07);
    var glow = ctx.createRadialGradient(dx, dy, dr * 0.5, dx, dy, dr * 4);
    glow.addColorStop(0, 'rgba(255,255,255,0.30)'); glow.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = glow; ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = pal[3]; ctx.beginPath(); ctx.arc(dx, dy, dr, 0, 6.3); ctx.fill();
    peaks(ctx, w, h * 0.80, h * 0.44, 4, rnd, pal[2], pal[1], [0.16, 0.30]);
    mistBand(ctx, w, h * 0.74, h * 0.07, 'rgba(255,255,255,', 0.22);
    peaks(ctx, w, h * 0.80, h * 0.26, 3, rnd, pal[1], pal[0], [0.30, 0.52]);
    ctx.fillStyle = pal[0]; ctx.fillRect(0, h * 0.80 - 1, w, h * 0.20 + 1);
    ctx.fillStyle = pal[3]; ctx.textBaseline = 'alphabetic';
    var words = title.toUpperCase().split(/\s+/), lines = [], line = '', size = 44;
    ctx.font = '600 ' + size + 'px "Inter", "Noto Sans", system-ui, sans-serif';
    words.forEach(function (word) {
      var tryLine = line ? line + ' ' + word : word;
      if (ctx.measureText(tryLine).width > w - 72 && line) { lines.push(line); line = word; } else line = tryLine;
    });
    if (line) lines.push(line);
    lines = lines.slice(0, 3);
    var y0 = h - 40 - (lines.length - 1) * (size + 6);
    lines.forEach(function (ln, i) { ctx.fillText(ln, 36, y0 + i * (size + 6), w - 72); });
    ctx.fillStyle = pal[2]; ctx.fillRect(36, y0 - size - 14, 56, 4);
    coverCache[title] = c.toDataURL('image/jpeg', 0.86);
    return coverCache[title];
  };
})(window.YM);
