/* The screensaver: your office in space. Stars drift past the window and the tea clock on the desk steams. It is drawn
   inside the resting screen of extras.js, which still decides when to rest and what wakes it. Thirty frames a second
   at most, and nothing at all while the page is out of sight or nobody is resting. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var STEP = 1000 / 30;

  /* ---- rules with no page in them (tests/play_test.js) ---- */
  function nextFrame(due, now) {                        /* the next due time if a frame is to be drawn now, else null */
    if (now < due - 4) return null;
    return Math.max(due + STEP, now + STEP - 4);
  }
  function makeStars(n, random) {
    var out = [];
    for (var i = 0; i < n; i++) { var near = random(); out.push({ x: random(), y: random(), r: 0.4 + near * near * 1.6, v: 0.002 + near * 0.008, p: random() * 6.28 }); }
    return out;
  }
  function drift(star, dt) { star.x = (star.x + star.v * dt) % 1; }     /* x is a share of the width, dt in seconds */
  function hands(date) {                                 /* angles clockwise from twelve */
    var m = date.getMinutes() + date.getSeconds() / 60;
    return { hour: ((date.getHours() % 12) + m / 60) / 12 * 2 * Math.PI, minute: m / 60 * 2 * Math.PI };
  }
  YM.saver = { nextFrame: nextFrame, makeStars: makeStars, drift: drift, hands: hands, STEP: STEP };
  if (typeof document === 'undefined') return;

  var rest, canvas, g, front, stars, w = 0, h = 0, loop = 0, timer = 0, due = 0, last = 0;
  function resting() { return document.body.classList.contains('resting'); }
  function still() { var c = document.body.classList; return c.contains('no-motion') || c.contains('still'); }

  function box(c, x, y, wide, tall, r) {
    c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + wide, y, x + wide, y + tall, r); c.arcTo(x + wide, y + tall, x, y + tall, r);
    c.arcTo(x, y + tall, x, y, r); c.arcTo(x, y, x + wide, y, r); c.closePath();
  }
  function shade(c, x0, y0, x1, y1, stops) {
    var s = c.createLinearGradient(x0, y0, x1, y1);
    stops.forEach(function (col, i) { s.addColorStop(i / (stops.length - 1), col); });
    return s;
  }
  function cupAt() { var r = Math.min(h * 0.12, w * 0.09); return { x: w / 2, y: h * 0.66, r: r }; }

  /* everything that does not move, drawn once for this size; the window panes are left clear */
  function paintFront() {
    front = document.createElement('canvas'); front.width = w; front.height = h;
    var c = front.getContext('2d'), wx = w * 0.07, wy = h * 0.025, ww = w * 0.86, wh = h * 0.735, floor = h * 0.79;
    c.fillStyle = shade(c, 0, 0, 0, h, ['#1a0309', '#2a0710', '#0c0104']); c.fillRect(0, 0, w, h);
    c.save(); box(c, wx, wy, ww, wh, h * 0.05); c.clip(); c.clearRect(0, 0, w, h);
    /* a world below the window, with a glossy rim */
    var px = w * 0.82, py = h * 1.02, pr = h * 0.52, world = c.createRadialGradient(px - pr * 0.4, py - pr * 0.7, pr * 0.1, px, py, pr);
    world.addColorStop(0, '#ff7a6a'); world.addColorStop(0.45, '#8c1522'); world.addColorStop(1, '#1a0207');
    c.fillStyle = world; c.beginPath(); c.arc(px, py, pr, 0, 7); c.fill();
    c.strokeStyle = 'rgba(255,170,160,.5)'; c.lineWidth = 2; c.stroke();
    c.restore();
    c.strokeStyle = shade(c, 0, wy, 0, wy + wh, ['#ff9aa0', '#8c1522', '#3a060d']); c.lineWidth = Math.max(4, h * 0.012);
    box(c, wx, wy, ww, wh, h * 0.05); c.stroke();
    c.lineWidth = Math.max(2, h * 0.006);
    [0.27, 0.73].forEach(function (f) { c.beginPath(); c.moveTo(w * f, wy); c.lineTo(w * f, wy + wh); c.stroke(); });
    /* the desk */
    c.fillStyle = shade(c, 0, floor, 0, h, ['#5a101a', '#22050a', '#0a0103']); c.fillRect(0, floor, w, h - floor);
    c.fillStyle = 'rgba(255,200,200,.35)'; c.fillRect(0, floor, w, Math.max(2, h * 0.004));
    /* a monitor and a stack of papers */
    c.fillStyle = '#12020a'; box(c, w * 0.12, floor - h * 0.17, w * 0.17, h * 0.13, h * 0.012); c.fill();
    c.fillStyle = shade(c, w * 0.12, floor - h * 0.17, w * 0.29, floor - h * 0.04, ['#56101c', '#1c0410']); box(c, w * 0.128, floor - h * 0.16, w * 0.154, h * 0.11, h * 0.008); c.fill();
    c.fillStyle = '#12020a'; c.fillRect(w * 0.197, floor - h * 0.04, w * 0.016, h * 0.04);
    c.fillStyle = '#d8c9bd'; for (var i = 0; i < 4; i++) c.fillRect(w * 0.73 + (i % 2) * 4, floor - (i + 1) * h * 0.012, w * 0.1, h * 0.008);
    /* the tea clock: saucer, cup, handle, dial */
    var k = cupAt(), r = k.r;
    c.fillStyle = shade(c, 0, floor - r * 0.2, 0, floor + r * 0.25, ['#f4e8e0', '#9a7f7a']);
    c.beginPath(); c.ellipse(k.x, floor + r * 0.02, r * 1.75, r * 0.22, 0, 0, 7); c.fill();
    c.strokeStyle = '#e9d9d1'; c.lineWidth = r * 0.16; c.beginPath(); c.arc(k.x + r * 1.12, k.y, r * 0.42, -1.5, 1.7); c.stroke();
    c.fillStyle = shade(c, k.x - r * 1.2, 0, k.x + r * 1.2, 0, ['#c9b3ac', '#fffaf5', '#ab8d88']);
    c.beginPath(); c.moveTo(k.x - r * 1.2, k.y - r); c.lineTo(k.x + r * 1.2, k.y - r);
    c.bezierCurveTo(k.x + r * 1.2, k.y + r * 0.6, k.x + r * 0.8, floor, k.x, floor); c.bezierCurveTo(k.x - r * 0.8, floor, k.x - r * 1.2, k.y + r * 0.6, k.x - r * 1.2, k.y - r); c.fill();
    c.fillStyle = '#6b2a12'; c.beginPath(); c.ellipse(k.x, k.y - r, r * 1.14, r * 0.14, 0, 0, 7); c.fill();
    c.strokeStyle = '#c4121f'; c.lineWidth = r * 0.06; c.beginPath(); c.ellipse(k.x, k.y - r, r * 1.2, r * 0.17, 0, 0, 7); c.stroke();
    c.fillStyle = '#fffdf8'; c.beginPath(); c.arc(k.x, k.y, r * 0.66, 0, 7); c.fill(); c.stroke();
    c.fillStyle = '#5a101a';
    for (var t = 0; t < 12; t++) { var a = t / 12 * 2 * Math.PI, big = t % 3 === 0; c.beginPath(); c.arc(k.x + Math.sin(a) * r * 0.54, k.y - Math.cos(a) * r * 0.54, r * (big ? 0.035 : 0.018), 0, 7); c.fill(); }
  }

  function size() {
    w = Math.max(1, Math.round(window.innerWidth)); h = Math.max(1, Math.round(window.innerHeight));
    canvas.width = w; canvas.height = h; paintFront();
  }
  function draw(dt, now) {
    if (w !== Math.round(window.innerWidth) || h !== Math.round(window.innerHeight)) size();
    g.fillStyle = '#05000a'; g.fillRect(0, 0, w, h);
    g.fillStyle = '#fff';
    for (var i = 0; i < stars.length; i++) {
      var s = stars[i]; drift(s, dt);
      g.globalAlpha = 0.55 + 0.4 * Math.sin(s.p + now / 1400);
      g.fillRect(s.x * w, s.y * h * 0.77, s.r, s.r);
    }
    g.globalAlpha = 1; g.drawImage(front, 0, 0);
    var k = cupAt(), r = k.r, t = still() ? 0 : now / 1000;
    g.lineCap = 'round'; g.strokeStyle = '#fff';
    for (var j = -1; j <= 1; j++) {                      /* three threads of vapor, each thinner and fainter as it rises */
      var x = k.x + j * r * 0.45, y = k.y - r * 1.08;
      for (var n = 0; n < 8; n++) {
        var nx = k.x + j * r * 0.45 + Math.sin(t * 1.3 + j * 2 + n * 0.8) * r * 0.035 * (n + 1), ny = y - r * 0.17;
        g.globalAlpha = 0.3 * (1 - n / 8); g.lineWidth = r * (0.09 - n * 0.008);
        g.beginPath(); g.moveTo(x, y); g.lineTo(nx, ny); g.stroke(); x = nx; y = ny;
      }
    }
    g.globalAlpha = 1;
    var a = hands(new Date());
    [[a.hour, 0.32, 0.07], [a.minute, 0.48, 0.045]].forEach(function (p) {
      g.strokeStyle = '#3a060d'; g.lineWidth = r * p[2];
      g.beginPath(); g.moveTo(k.x, k.y); g.lineTo(k.x + Math.sin(p[0]) * r * p[1], k.y - Math.cos(p[0]) * r * p[1]); g.stroke();
    });
    g.fillStyle = '#c4121f'; g.beginPath(); g.arc(k.x, k.y, r * 0.05, 0, 7); g.fill();
  }

  function frame(now) {
    loop = requestAnimationFrame(frame);
    var next = nextFrame(due, now); if (next === null) return;
    due = next;
    var dt = last ? Math.min(0.2, (now - last) / 1000) : 0; last = now;
    draw(dt, now);
  }
  function halt() { cancelAnimationFrame(loop); clearTimeout(timer); loop = timer = 0; }
  function run() {
    halt(); last = 0; due = 0;
    if (!resting() || document.hidden) return;
    if (!still()) { loop = requestAnimationFrame(frame); return; }
    (function quiet() { draw(0, 0); timer = setTimeout(quiet, 15000); })();       /* animation off: only the clock moves */
  }

  YM.saver.start = function () {
    if (!rest) return;
    setTimeout(function () {                             /* after the press that asked for it has finished */
      document.body.classList.add('resting'); rest.hidden = false;
      if (YM.restWall) YM.restWall();
    }, 700);
  };
  function setUp() {
    rest = document.getElementById('rest'); if (!rest) return;
    canvas = document.createElement('canvas'); canvas.id = 'saver'; canvas.setAttribute('aria-hidden', 'true');
    rest.appendChild(canvas);                            /* last: extras.js writes the clock into the first child */
    rest.classList.add('space'); rest.setAttribute('role', 'button'); rest.setAttribute('aria-label', 'Wake the menu');
    rest.addEventListener('click', function () { if (YM.extras) YM.extras.touch(); });     /* a pinch arrives as a click */
    g = canvas.getContext('2d'); stars = makeStars(140, Math.random);
    var was = false;
    new MutationObserver(function () { if (resting() !== was) { was = resting(); run(); } }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
    document.addEventListener('visibilitychange', run);
  }
  /* extras.js builds the resting screen when the page is ready; it is listed before this file, so it goes first */
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setUp); else setUp();
})(window.YM);
