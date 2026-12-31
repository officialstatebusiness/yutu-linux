/* The tea-house loading screen: while a game starts, a pot pours one cup. When the launcher reports how far the game
   has got (lib/yutumenu/loading.py), the cup fills from those figures: follow() asks, fill() pours to the figure.
   Otherwise the menu cannot know, so there is no number and no bar: the cup fills once on its own and then waits,
   steaming. The card's own words say "Starting". Card.set still marks .moonwait "done" or "fail"; season.css reacts. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var SCENE =
    '<svg viewBox="0 0 240 200" aria-hidden="true">' +
      '<g class="window"><rect x="28" y="8" width="184" height="150" rx="6"/>' +
        '<path d="M74 8V158M120 8V158M166 8V158M28 46H212M28 83H212M28 120H212"/><circle class="moon" cx="120" cy="64" r="34"/></g>' +
      '<path class="table" d="M8 172H232V180H8Z M30 180L22 200H34L42 180Z M198 180L206 200H218L210 180Z"/>' +
      '<g class="pot"><path d="M120 44c22 0 36 12 36 28s-14 24-36 24-36-8-36-24 14-28 36-28Z M104 44c2-8 30-8 32 0Z M116 37a4 4 0 1 1 8 0Z"/>' +
        '<path class="line" d="M154 58c24-2 24 30-2 28"/><path d="M87 66C74 66 72 50 60 46l-3 7c9 6 10 28 30 30Z"/></g>' +
      '<path class="stream" d="M55 61Q71 76 71 162" pathLength="100"/>' +
      '<clipPath id="teacup-clip"><path d="M48 130H94C93 154 85 168 71 168S49 154 48 130Z"/></clipPath>' +
      '<g clip-path="url(#teacup-clip)"><rect class="tea" x="46" y="134" width="50" height="36"/></g>' +
      '<path class="cup" d="M48 130H94C93 154 85 168 71 168S49 154 48 130Z M60 170H82"/>' +
      '<g class="vapor"><path d="M60 122c-7-9 7-13 0-23"/><path d="M73 122c-7-11 7-15 0-27"/><path d="M85 122c-7-9 7-13 0-23"/></g>' +
    '</svg>';

  function dress(cardEl) {
    var spot = cardEl && cardEl.querySelector('.moonwait');
    if (!spot) return;
    spot.classList.add('teaload');
    spot.innerHTML = SCENE;
    cardEl.classList.add('tea-screen');
  }

  /* pour to a real figure (0..1); the first figure stops the timed pour */
  function fill(cardEl, part) {
    var spot = cardEl && cardEl.querySelector('.moonwait.teaload');
    if (!spot || typeof part !== 'number' || !(part >= 0)) return false;
    spot.classList.add('measured');
    spot.style.setProperty('--tea', String(Math.min(1, part)));
    spot.classList.toggle('full', part >= 1);
    return true;
  }

  /* ask(): a promise of {following, percent, end} (care-launch-progress). Asks every `every` ms while the card is
     up and the server is following the game; calls ended(end) once: "ready", "gave-up", or "gone" (not following). */
  function follow(cardEl, ask, ended, every, later) {
    later = later || setTimeout; every = every || 500;
    var over = false;
    function stop(why) { if (!over) { over = true; ended(why); } }
    (function tick() {
      if (over) return;
      if (!cardEl.isConnected) return stop('closed');
      Promise.resolve(ask()).then(function (v) {
        if (over) return;
        if (!v || !v.ok || !v.following) return stop('gone');
        if (v.percent != null) fill(cardEl, v.percent / 100);
        if (v.end) { if (v.end === 'ready') fill(cardEl, 1); return stop(v.end); }
        later(tick, every);
      }, function () { stop('gone'); });
    })();
  }

  YM.teaload = { dress: dress, fill: fill, follow: follow };
})(window.YM);
