/* The frame around the screen, one for each way of laying out the panels. Drawn as lines in the menu's red (the
   colour slider turns them), never in the way of a click. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var box = null, now = '';
  function repeat(n, make) { var s = ''; for (var i = 0; i < n; i++) s += make(i); return s; }
  function p(d, w, o, cls) { return '<path d="' + d + '" stroke-width="' + (w || 3) + '" opacity="' + (o || 1) + '"' + (cls ? ' class="' + cls + '"' : '') + '/>'; }
  function ring(r, w, o, dash, cls) { return '<circle cx="800" cy="440" r="' + r + '" stroke-width="' + w + '" opacity="' + o + '"' + (dash ? ' stroke-dasharray="' + dash + '"' : '') + (cls ? ' class="' + cls + '"' : '') + '/>'; }
  /* each on a 1600 x 900 sheet; "fill" ones keep to the edges and stretch, the others keep their shape */
  var ART = {
    rings: { keep: true, art: function () {
      return ring(420, 2, 0.5) + ring(440, 10, 0.55, '3 22', 'turn') + ring(500, 2, 0.35, '160 70', 'back') + ring(560, 1, 0.25) +
        p('M800 -60V60M800 820V960M300 440H180M1300 440H1420', 4, 0.7) + '<g class="sweep">' + p('M800 440L800 -60', 2, 0.5) + '</g>'; } },
    reel: { art: function () {
      return [70, 1470].map(function (x) { return p('M' + x + ' 0V900M' + (x + 60) + ' 0V900', 3, 0.8) +
        '<g class="run">' + repeat(20, function (i) { return '<rect x="' + (x + 18) + '" y="' + (i * 50 - 50) + '" width="24" height="28" rx="5" stroke-width="2"/>'; }) + '</g>'; }).join('') +
        p('M150 450H250M1350 450H1450', 6, 1); } },
    gate: { art: function () {                                  // a gateway: two pillars under a tiled roof with turned-up eaves
      return p('M20 110Q90 112 150 70Q800 6 1450 70Q1510 112 1580 110', 7, 0.95) + p('M90 130Q800 70 1510 130', 3, 0.7) +
        repeat(27, function (i) { var x = 200 + i * 46; return p('M' + x + ' ' + (58 - Math.sin((i + 0.5) / 27 * Math.PI) * 24) + 'v26', 3, 0.6); }) +
        [80, 1480].map(function (x) { return p('M' + x + ' 130V900M' + (x + 40) + ' 130V900', 4, 0.9) + p('M' + (x - 25) + ' 870H' + (x + 65) + 'M' + (x - 15) + ' 150H' + (x + 55), 8, 0.9) +
          repeat(9, function (i) { return p('M' + x + ' ' + (200 + i * 70) + 'h40l-20 22z', 2, 0.5); }); }).join(''); } },
    hex: { keep: true, art: function () {
      function six(r, o, w, cls) { var d = ''; for (var i = 0; i <= 6; i++) { var a = i * Math.PI / 3; d += (i ? 'L' : 'M') + (800 + Math.cos(a) * r * 1.5).toFixed(0) + ' ' + (440 + Math.sin(a) * r).toFixed(0); } return p(d, w, o, cls); }
      return six(470, 0.7, 4) + six(540, 0.45, 2, 'breathe') + six(620, 0.25, 2) +
        repeat(6, function (i) { var a = i * Math.PI / 3, c = Math.cos(a), s = Math.sin(a); return p('M' + (800 + c * 705) + ' ' + (440 + s * 470) + 'L' + (800 + c * 1100) + ' ' + (440 + s * 730), 2, 0.4); }); } },
    scroll: { art: function () {                                // a hanging scroll laid on its side: rods, knobs and a key-pattern border
      var key = function (y) { return repeat(34, function (i) { var x = 120 + i * 40; return p('M' + x + ' ' + y + 'h30v18h-20v-10h10', 2.5, 0.7); }); };
      return p('M60 70H1540M60 100H1540M60 730H180M1420 730H1540', 3, 0.85) + key(108) +
        [45, 1555].map(function (x) { return p('M' + x + ' 40V860', 16, 0.9) + '<circle cx="' + x + '" cy="30" r="17" stroke-width="5"/><circle cx="' + x + '" cy="870" r="17" stroke-width="5"/>'; }).join(''); } },
    scope: { art: function () {
      return p('M40 160V50H260M1340 50H1560V160M40 740V850H260M1340 850H1560V740', 6, 1) + p('M62 190V72H300M1300 72H1538V190M62 710V828H300M1300 828H1538V710', 2, 0.5) +
        repeat(29, function (i) { return p('M' + (520 + i * 20) + ' 52v' + (i % 7 ? 10 : 22), 2, 0.7); }) + p('M800 836l-12 18h24z', 2, 1, 'breathe') +
        repeat(17, function (i) { var y = 290 + i * 20; return p('M40 ' + y + 'h' + (i % 4 ? 12 : 26) + 'M1560 ' + y + 'h-' + (i % 4 ? 12 : 26), 2, 0.7); }); } }
  };
  YM.trim = { names: Object.keys(ART), set: function (name) {
    if (name === now) return; now = name;
    if (box) { box.remove(); box = null; }
    var a = ART[name]; if (!a) return;
    box = document.createElement('div'); box.id = 'trim'; box.setAttribute('aria-hidden', 'true');
    box.innerHTML = '<svg viewBox="0 0 1600 900" preserveAspectRatio="' + (a.keep ? 'xMidYMid slice' : 'none') + '">' + a.art() + '</svg>';
    var over = document.getElementById('panels') || document.getElementById('frame');      // behind the panels and buttons
    over.parentNode.insertBefore(box, over);
  } };
})(window.YM);
