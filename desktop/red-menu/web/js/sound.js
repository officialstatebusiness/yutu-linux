/* Yutu game menu: small sounds, made in code (no sound files). A wood-block knock for moves and two notes a
   fifth apart for "open". Nothing plays before the first key or button press, and nothing when sounds are off. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var ctx = null, enabled = true, level = 1;

  function ready() {
    if (!enabled) return null;
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try {
      if (!ctx) ctx = new AC();
      if (ctx.state === 'suspended') ctx.resume();
    } catch (e) { return null; }
    return ctx;
  }

  function tone(freq, to, ms, gain, type, when) {
    var c = ready(); if (!c) return;
    var t = c.currentTime + (when || 0), o = c.createOscillator(), g = c.createGain();
    o.type = type || 'sine';
    o.frequency.setValueAtTime(freq, t);
    if (to && to !== freq) o.frequency.exponentialRampToValueAtTime(to, t + ms / 1000);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(Math.max(0.0001, gain * level), t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, t + ms / 1000);
    o.connect(g); g.connect(c.destination);
    o.start(t); o.stop(t + ms / 1000 + 0.02);
  }

  var KINDS = {
    move: function () { tone(920, 640, 70, 0.05, 'triangle'); },
    row: function () { tone(620, 440, 90, 0.05, 'triangle'); },
    open: function () { tone(587.3, 0, 260, 0.06, 'sine'); tone(880, 0, 420, 0.05, 'sine', 0.07); },
    back: function () { tone(520, 350, 110, 0.045, 'sine'); },
    sheet: function () { tone(440, 660, 120, 0.035, 'sine'); },
    tick: function () { tone(1100, 900, 40, 0.03, 'triangle'); },
    nudge: function () { tone(190, 150, 90, 0.06, 'sine'); },
    done: function () { tone(659.3, 0, 200, 0.05, 'sine'); tone(987.8, 0, 380, 0.045, 'sine', 0.09); }
  };

  YM.sound = {
    set: function (on) { enabled = !!on; },
    fade: function (v) { level = Math.max(0, Math.min(1, v)); },
    play: function (kind) { if (YM.access) YM.access.caption(kind); if (enabled && KINDS[kind]) { try { KINDS[kind](); } catch (e) { /* no sound is fine */ } } }
  };
})(window.YM);
