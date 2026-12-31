/* The "Surprise me" shelf: a few games that have not been opened for a long time, by the menu's own recently played
   list and nothing else. A game that is not on the list is called just that; no date is made up. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var RECENT = 'yutu-menu-recent', DAY = 86400000, LONG = 14, COUNT = 4;

  /* ---- rules with no page in them (tests/notes_test.js) ---- */
  function lastOpened(recent, id, now) {
    var at = recent && Number(recent[id]);
    return at > 0 && at <= now + DAY ? at : 0;
  }
  function reason(at, now) {
    return at ? 'Last opened from this menu ' + Math.floor((now - at) / DAY) + ' days ago' : 'Not opened from this menu yet';
  }
  function pick(items, recent, now, random, skip) {
    random = random || Math.random;
    var waiting = items.filter(function (it) {
      if (it.kind !== 'game') return false;
      var at = lastOpened(recent, it.id, now);
      return !at || now - at >= LONG * DAY;
    });
    for (var i = waiting.length - 1; i > 0; i--) {                       /* shuffled */
      var j = Math.floor(random() * (i + 1)), t = waiting[i]; waiting[i] = waiting[j]; waiting[j] = t;
    }
    if (skip) waiting.sort(function (a, b) { return (skip.indexOf(a.id) >= 0) - (skip.indexOf(b.id) >= 0); });
    return waiting.slice(0, COUNT).map(function (it) { return { item: it, why: reason(lastOpened(recent, it.id, now), now) }; });
  }

  var shelf = YM.shelf = { pick: pick, reason: reason, days: LONG };
  if (typeof document === 'undefined') return;

  shelf.show = function () {
    var chosen = null;
    function choose(skip) {
      var all = (YM.state && YM.state.items) || {}, recent;
      try { recent = JSON.parse(localStorage.getItem(RECENT)) || {}; } catch (e) { recent = {}; }
      chosen = pick(Object.keys(all).map(function (id) { return all[id]; }), recent, Date.now(), Math.random, skip);
    }
    choose();
    YM.panel.open({ title: 'Surprise me', cls: 'sf', build: function (p) {
      if (!chosen.length) p.text('Every game here was opened from this menu in the last ' + LONG + ' days, or there are no games yet.');
      else p.text('Games you have not opened in a while.');
      var g = p.group('yp-grid');
      chosen.forEach(function (c) {
        var b = p.button(g, c.item.title, function () { YM.panel.close(p); YM.menu.open(c.item); }, 'yp-tile', c.item.id);
        [c.why, YM.notes ? YM.notes.line(c.item.id) : ''].forEach(function (words) {
          if (!words) return;
          var s = document.createElement('small'); s.textContent = words; b.appendChild(s);
        });
      });
      var row = p.group('yp-row');
      if (chosen.length) p.button(row, 'Show others', function () { choose(chosen.map(function (c) { return c.item.id; })); p.render('Show others'); });
      p.button(row, 'Close', function () { YM.panel.close(p); });
    } });
  };
})(window.YM);
