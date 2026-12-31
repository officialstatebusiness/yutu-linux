/* Play time, told honestly. The menu cannot see a game: it only knows when you started one from here and when you
   came back to the menu. That stretch is what is counted, and it is called that. It includes pauses, sleep and
   anything else you did meanwhile; games started elsewhere are not counted. The start time is kept in the browser's
   own storage, so it is still there after the menu's window was closed for the game. If the menu's service was
   restarted in between (quit, restart of the computer) or more than 12 hours passed, the length is "not known". */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-play-1';
  var CAP = 12 * 3600, GAP = 10 * 60, SETTLE = 8000, KEPT = 200;
  var EVERY = [30, 45, 60, 90];

  /* ---- rules with no page in them (tests/play_test.js) ---- */
  function clean(d) {
    d = d && typeof d === 'object' ? d : {};
    return { session: d.session || null, last: d.last || null, log: Array.isArray(d.log) ? d.log : [], remind: d.remind === true,
             every: EVERY.indexOf(d.every) >= 0 ? d.every : 60, reminded: d.reminded || 0 };
  }
  function close(d, now, run) {
    var s = d.session; if (!s) return null;
    var secs = Math.round((now - s.at) / 1000), known = run === s.run && secs >= 0 && secs <= CAP;
    var rec = { id: s.id, title: s.title, at: s.at, secs: known ? secs : null };
    d.session = null; d.log = d.log.concat(rec).slice(-KEPT);
    return rec;
  }
  function open(d, item, now, run) {
    if (d.session) close(d, now, null);                 /* the return was never seen: do not make one up */
    d.session = { id: item.id, title: item.title, at: now, run: run, left: false };
    d.last = { id: item.id, title: item.title, at: now };
  }
  function today(d, now) {
    var day = new Date(now).toDateString();
    return d.log.reduce(function (sum, r) { return sum + (r.secs && new Date(r.at).toDateString() === day ? r.secs : 0); }, 0);
  }
  /* games one after another with less than ten minutes between them count as one stretch */
  function stretch(d) {
    var secs = 0, end = 0, begin = 0;
    for (var i = d.log.length - 1; i >= 0; i--) {
      var r = d.log[i]; if (r.secs == null) break;
      if (begin && begin - (r.at + r.secs * 1000) >= GAP * 1000) break;
      if (!begin) end = r.at + r.secs * 1000;
      begin = r.at; secs += r.secs;
    }
    return { secs: secs, end: end };
  }
  /* seconds to mention in a break reminder, or 0. Said once for each stretch, and only if it has only just ended. */
  function due(d, now) {
    if (!d.remind) return 0;
    var s = stretch(d);
    if (s.secs < d.every * 60 || now - s.end >= GAP * 1000 || d.reminded === s.end) return 0;
    d.reminded = s.end;
    return s.secs;
  }
  function words(secs) {
    if (secs == null) return 'not known';
    var m = Math.floor(secs / 60);
    if (m < 1) return 'less than a minute';
    if (m < 60) return m + ' min';
    return Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : '');
  }
  function mark(text) {                                  /* tells one run of the service from another without keeping its token */
    var h = 5381; text = String(text || '');
    for (var i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
    return h.toString(36);
  }

  var T = YM.playtime = { every: EVERY, clean: clean, open: open, close: close, today: today, stretch: stretch, due: due, words: words, mark: mark };

  T.load = function () { try { return clean(JSON.parse(localStorage.getItem(KEY))); } catch (e) { return clean(null); } };
  T.save = function (d) { try { localStorage.setItem(KEY, JSON.stringify(d)); } catch (e) { /* private window */ } };
  /* the game to go back to: the last one started here, else the newest in the menu's "recently played" list */
  T.lastId = function () {
    var d = T.load(); if (d.last) return d.last.id;
    try {
      var seen = JSON.parse(localStorage.getItem('yutu-menu-recent')) || {}, items = (YM.state && YM.state.items) || {};
      return Object.keys(seen).filter(function (id) { return items[id] && items[id].kind === 'game'; })
        .sort(function (a, b) { return seen[b] - seen[a]; })[0] || null;
    } catch (e) { return null; }
  };

  if (typeof document === 'undefined') return;

  var meta = document.querySelector('meta[name="yutu-token"]'), RUN = mark(meta && meta.getAttribute('content')), settling = null;

  /* every start of a game goes through api.launch, so this is the one place to note it */
  var launch = YM.api.launch;
  YM.api.launch = function (id) {
    var item = YM.state && YM.state.items[id], self = this, args = arguments;   /* every argument passes on (follow, …) */
    if (!item || item.kind !== 'game') return launch.apply(self, args);
    var d = T.load(), before = JSON.stringify(d);
    open(d, item, Date.now(), RUN); T.save(d);           /* written first: the window may close before the answer */
    return launch.apply(self, args).then(function (res) {
      if (!res.ok) T.save(clean(JSON.parse(before)));
      else if (res.simulated) { var now = T.load(); now.session = null; T.save(now); }   /* nothing started: no time */
      return res;
    });
  };

  function remind() {
    var d = T.load(), secs = due(d, Date.now());
    if (!secs) return;
    T.save(d);
    if (YM.play) YM.play.note('About ' + words(secs) + ' since you started playing, counted from start to coming back here. A short break might be nice.', 12000);
  }
  function returned(at) { var d = T.load(); if (close(d, at, RUN)) { T.save(d); remind(); } }
  function left() {
    clearTimeout(settling); settling = null;
    var d = T.load(); if (d.session && !d.session.left) { d.session.left = true; T.save(d); }
  }
  function back() {                                      /* wait a little: a starting game can give the focus back for a moment */
    var d = T.load(); if (!d.session || !d.session.left || settling || document.hidden) return;
    var at = Date.now(); settling = setTimeout(function () { settling = null; returned(at); }, SETTLE);
  }
  window.addEventListener('blur', left);
  window.addEventListener('focus', back);
  document.addEventListener('visibilitychange', function () { if (document.hidden) left(); else back(); });
  /* a page that is loading afresh: the menu has been opened again */
  var atLoad = Date.now();
  setTimeout(function () { var d = T.load(); if (d.session && d.session.at < atLoad) returned(atLoad); }, 1500);
})(window.YM);
