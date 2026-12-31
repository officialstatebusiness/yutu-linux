/* Background shuffle, the background-only view, the warp when a game opens, and a surprise look. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var LAYOUTS = ['row', 'wheel', 'wall', 'spiral', 'orbit', 'tunnel'];
  function still() { var c = document.body.classList; return c.contains('no-motion') || c.contains('still'); }
  function next(list, now) { return list[(list.indexOf(now) + 1) % list.length]; }
  function pick(list, not, roll) { var rest = list.filter(function (x) { return x !== not; }); return rest[Math.floor(roll * rest.length) % rest.length]; }
  var more = YM.more = { next: next, pick: pick, showing: false,
    showcase: function (yes) {
      if (yes === more.showing) return;
      more.showing = yes; document.body.classList.toggle('showcase', yes);
    },
    /* a new background and arrangement at once; the colour stays as the person has it */
    surprise: function () { var st = YM.studio; st.cfg.layout = pick(LAYOUTS, st.cfg.layout, Math.random()); st.background(pick(st.backgrounds(), st.cfg.bg, Math.random())); }
  };

  /* F9 is the picture of the menu (resume.js); the background-only view opens from the Look studio, and any key ends it */
  addEventListener('keydown', function (e) {
    if (more.showing) { e.preventDefault(); e.stopImmediatePropagation(); more.showcase(false); }
  }, true);
  addEventListener('pointerdown', function (e) { if (more.showing) { e.preventDefault(); e.stopImmediatePropagation(); more.showcase(false); } }, true);

  setInterval(function () {
    var st = YM.studio;
    if (!st || !st.cfg.shuffle || st.open || still() || document.hidden || !document.hasFocus() || document.body.classList.contains('at-desktop')) return;
    st.background(next(st.backgrounds(), st.cfg.bg));
  }, 60000);

  /* Streaks rushing out from the middle for under a second, then the canvas is gone. */
  function warp() {
    var cv = document.createElement('canvas'), g = cv.getContext('2d'), W = cv.width = Math.ceil(innerWidth / 2), H = cv.height = Math.ceil(innerHeight / 2);
    var bits = [], i, t0 = performance.now(), R = Math.hypot(W, H) / 2;
    cv.id = 'warp'; cv.setAttribute('aria-hidden', 'true'); document.body.appendChild(cv);
    for (i = 0; i < 170; i++) bits.push({ a: Math.random() * Math.PI * 2, d: Math.random() });
    (function step(now) {
      var k = Math.min(1, (now - t0) / 850);
      g.clearRect(0, 0, W, H); g.globalAlpha = Math.sin(Math.PI * Math.max(0.02, k));
      bits.forEach(function (b) {
        var from = ((b.d + k * k * 1.8) % 1), to = from + 0.04 + k * 0.22;
        g.strokeStyle = b.d < 0.25 ? '#ffd9dc' : '#ff2a38'; g.lineWidth = 0.6 + from * 2.6;
        g.beginPath(); g.moveTo(W / 2 + Math.cos(b.a) * from * R, H / 2 + Math.sin(b.a) * from * R);
        g.lineTo(W / 2 + Math.cos(b.a) * to * R, H / 2 + Math.sin(b.a) * to * R); g.stroke();
      });
      if (k < 1) requestAnimationFrame(step); else cv.remove();
    })(t0);
  }
  function watch() {
    var was = false;
    new MutationObserver(function () {
      var now = document.body.classList.contains('opening');
      if (now && !was && YM.studio && YM.studio.cfg.warp && !still() && !document.getElementById('warp')) warp();
      was = now;
    }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
  }
  if (document.body) watch(); else if (document.addEventListener) document.addEventListener('DOMContentLoaded', watch);
})(window.YM);
