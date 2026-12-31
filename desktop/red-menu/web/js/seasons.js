/* Seasonal looks: a few small things drifting over the menu, chosen by the calendar. Lunar new year (the eve to the
   fifteenth day) comes first; otherwise the four seasons, as they fall north of the equator. Drawn by CSS alone (no
   drawing loop), and switched off with YM.seasons.set(false). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-season-1', COUNT = 14;

  /* ---- rules with no page in them (tests/seasons_test.js) ---- */
  function newYear(date, lunar) {
    var today = lunar(date);
    if (/^农历正月(初[一二三四五六七八九十]|十[一二三四五])$/.test(today)) return true;
    var next = new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1, 12);
    return /^农历腊月/.test(today) && lunar(next) === '农历正月初一';
  }
  function season(date, lunar) {
    if (lunar && newYear(date, lunar)) return 'newyear';
    var m = date.getMonth();
    return m >= 2 && m <= 4 ? 'spring' : m >= 5 && m <= 7 ? 'summer' : m >= 8 && m <= 10 ? 'autumn' : 'winter';
  }

  var on = true, box = null, shown = '';
  try { on = (JSON.parse(localStorage.getItem(KEY)) || {}).on !== false; } catch (e) { on = true; }

  var S = YM.seasons = {
    season: season,
    on: function () { return on; },
    set: function (yes) {
      on = !!yes;
      try { localStorage.setItem(KEY, JSON.stringify({ on: on })); } catch (e) { /* private window */ }
      paint();
    }
  };

  function paint() {
    if (!box) return;
    var now = new Date(), name = on ? season(new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12), YM.lunarDate) : '';
    if (name === shown) return;
    shown = name; box.textContent = ''; box.className = name ? 'season-' + name : '';
    if (!name) return;
    for (var i = 0; i < COUNT; i++) {
      var bit = document.createElement('i');
      /* spread evenly, with fixed uneven steps so no two move together */
      bit.style.left = ((i * 37) % 100) + '%';
      bit.style.animationDuration = (16 + (i * 7) % 13) + 's';
      bit.style.animationDelay = '-' + ((i * 11) % 29) + 's';
      bit.style.setProperty('--size', 0.7 + ((i * 3) % 7) / 10);
      box.appendChild(bit);
    }
  }

  if (typeof document === 'undefined') return;
  function start() {
    box = document.createElement('div'); box.id = 'season'; box.setAttribute('aria-hidden', 'true');
    document.body.appendChild(box);
    paint();
    setInterval(paint, 10 * 60 * 1000);          // the day may turn while the menu stays open
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
