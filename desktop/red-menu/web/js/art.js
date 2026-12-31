/* Yutu game menu: the bright paintings, all drawn here in code. One morning landscape for the wall and one small
   scene for every channel. Nothing is loaded from anywhere and nothing is copied from anyone. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  /* For an app that has no picture yet: a small drawing of its window, the way it would look open. */
  var made = {};
  function rect(x, y, w, h, fill, r) { return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + (r || 0) + '" fill="' + fill + '"/>'; }
  var SHAPES = {
    folder: function () { var s = rect(0, 26, 92, 204, '#eef1f5'), i; for (i = 0; i < 5; i++) s += rect(12, 44 + i * 26, 62, 9, '#c3cbd6', 4);
      for (i = 0; i < 8; i++) { var x = 112 + (i % 4) * 62, y = 48 + Math.floor(i / 4) * 66; s += rect(x, y, 22, 10, '#4aa8f0', 3) + rect(x, y + 6, 42, 30, '#6fc0fb', 5) + rect(x + 6, y + 42, 30, 6, '#c3cbd6', 3); } return s; },
    globe: function () { return rect(0, 26, 360, 24, '#eef1f5') + rect(70, 31, 220, 14, '#fff', 7) + rect(24, 64, 312, 66, '#2f8cf0', 10) + rect(46, 84, 150, 12, '#fff', 6) + rect(46, 104, 96, 8, '#cfe6ff', 4) +
      rect(24, 142, 98, 50, '#dfe6ee', 8) + rect(131, 142, 98, 50, '#dfe6ee', 8) + rect(238, 142, 98, 50, '#dfe6ee', 8); },
    terminal: function () { var s = rect(0, 26, 360, 204, '#14181f'), w = [120, 210, 90, 250, 160, 60], i; for (i = 0; i < 6; i++) s += rect(20, 46 + i * 22, 8, 8, '#4fe39a', 4) + rect(36, 46 + i * 22, w[i], 8, i % 2 ? '#6d7a8c' : '#d5dde8', 4); return s; },
    store: function () { var s = '', c = ['#ff8a5c', '#7b6cf6', '#21b6a8', '#f0b429'], i; s += rect(20, 42, 320, 70, '#263a5e', 10) + rect(38, 62, 130, 12, '#fff', 6) + rect(38, 84, 70, 14, '#35c47c', 7); for (i = 0; i < 4; i++) s += rect(20 + i * 82, 124, 72, 68, c[i], 9); return s; },
    music: function () { var s = rect(0, 26, 360, 204, '#1d1726'), i; s += rect(24, 46, 96, 96, '#e84f8a', 10); for (i = 0; i < 26; i++) { var h = 10 + ((i * 37) % 60); s += rect(140 + i * 7.6, 120 - h / 2, 4, h, '#ff86b3', 2); } for (i = 0; i < 2; i++) s += rect(24, 158 + i * 18, 310, 7, '#4a3f5e', 3); return s; },
    image: function () { var s = '', c = ['#7fc4f7', '#ffb48a', '#9bd9a5', '#c7a6f5', '#ffd66b', '#8fd8d2'], i; for (i = 0; i < 6; i++) { var x = 14 + (i % 3) * 114, y = 40 + Math.floor(i / 3) * 80; s += rect(x, y, 104, 70, c[i], 7) + '<circle cx="' + (x + 24) + '" cy="' + (y + 22) + '" r="9" fill="#fff"/><path d="M' + x + ' ' + (y + 66) + 'l36-28 24 18 20-12 24 22z" fill="#fff" opacity=".7"/>'; } return s; },
    film: function () { return rect(0, 26, 360, 204, '#111419') + rect(30, 44, 300, 126, '#2c4a70', 8) + '<path d="M164 84v46l40-23z" fill="#fff"/>' + rect(30, 184, 300, 6, '#444c59', 3) + rect(30, 184, 110, 6, '#3fa9ff', 3); },
    gear: function () { var s = rect(0, 26, 100, 204, '#eef1f5'), i; for (i = 0; i < 5; i++) s += rect(14, 44 + i * 27, 16, 16, ['#3fa9ff', '#35c47c', '#ff9f43', '#a66cf0', '#ff6b6b'][i], 5) + rect(38, 48 + i * 27, 48, 8, '#c3cbd6', 4);
      for (i = 0; i < 5; i++) s += rect(118, 46 + i * 30, 224, 22, '#f1f4f8', 7) + rect(130, 54 + i * 30, 80, 7, '#aab4c2', 3) + rect(302, 50 + i * 30, 30, 14, i % 2 ? '#cfd6df' : '#35c47c', 7); return s; },
    other: function () { var s = '', i; s += rect(24, 46, 180, 14, '#8fa2b8', 7); for (i = 0; i < 6; i++) s += rect(24, 76 + i * 18, 300 - (i % 3) * 50, 7, '#d3dae4', 3); return s; }
  };
  YM.appArt = function (kind, title) {
    var key = kind + ':' + title;
    if (made[key]) return made[key];
    var draw = SHAPES[kind] || SHAPES.other;
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 203" preserveAspectRatio="xMidYMid slice">' + rect(0, 0, 360, 230, '#ffffff') + rect(0, 0, 360, 26, '#e4e8ee') +
      '<circle cx="14" cy="13" r="5" fill="#ff5f57"/><circle cx="31" cy="13" r="5" fill="#febc2e"/><circle cx="48" cy="13" r="5" fill="#28c840"/>' + draw() + '</svg>';
    return (made[key] = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg));
  };

  /* ---- the wallpaper: the ray-traced loop from art-src/backdrop.py, with its first frame behind it ---- */
  /* The large wallpaper only where the computer can play it on its video hardware; otherwise the smaller copy. */
  var SMALL = { 'wall-plasma': 'wall-plasma-small' };
  function pickVideo(v, name) {
    function use(file) { if (v.getAttribute('data-wall') !== name) return; v.src = 'art/' + file + '.mp4'; if (YM.restWall) YM.restWall(); }
    var small = SMALL[name], caps = navigator.mediaCapabilities;
    if (!small || !caps || !caps.decodingInfo) return use(name);
    caps.decodingInfo({ type: 'file', video: { contentType: 'video/mp4; codecs="avc1.640033"', width: 2304, height: 1536, bitrate: 14000000, framerate: 24 } })
      .then(function (r) { use(r.smooth && r.powerEfficient ? name : small); }, function () { use(small); });
  }
  YM.paintDay = function (canvas, name) {
    canvas.style.display = 'none';
    name = name || 'wall';
    var v = document.getElementById('wall');
    if (!v) {
      v = document.createElement('video');
      v.id = 'wall'; v.muted = true; v.loop = true; v.autoplay = true; v.playsInline = true;
      v.setAttribute('aria-hidden', 'true');
      document.body.insertBefore(v, document.body.firstChild);
      var rest = function () {                               // nothing moves while the menu is out of sight
        var c = document.body.classList;
        if (document.hidden || !document.hasFocus() || c.contains('no-motion') || c.contains('still') || c.contains('resting') || c.contains('busy')) v.pause(); else v.play().catch(function () {});
      };
      YM.restWall = rest;
      document.addEventListener('visibilitychange', rest);
      window.addEventListener('blur', rest); window.addEventListener('focus', rest);
    }
    if (v.getAttribute('data-wall') !== name) { v.setAttribute('data-wall', name); v.poster = 'art/' + name + '.jpg'; pickVideo(v, name); }
    YM.restWall();
  };
})(window.YM);
