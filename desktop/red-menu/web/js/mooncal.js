/* The moon calendar: a month of moon shapes on the resting clock screen, a bigger one to page through, and a soft
   chime on the day of a full moon (once for each full moon; its own switch; silent while menu sounds are off).
   The phase is worked out here, with no network. It is meant to be right to within about a day; the shapes are
   drawn as seen from north of the equator. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-moon-1', SYNODIC = 29.530588861, DAY = 86400000, RAD = Math.PI / 180;
  var ACCURACY = 'Worked out on this computer; right to within about a day.';

  /* ---- rules with no page in them (tests/moon_test.js) ---- */
  /* When new moon (whole k) or full moon (k + 0.5) falls, in milliseconds. k = 0 is the new moon of 6 January 2000.
     The usual astronomer's series, cut down to its largest terms. */
  function phaseTime(k) {
    var T = k / 1236.85, E = 1 - 0.002516 * T, full = Math.abs(k % 1) === 0.5;
    var M = (2.5534 + 29.1053567 * k) * RAD, P = (201.5643 + 385.81693528 * k) * RAD, F = (160.7108 + 390.67050284 * k) * RAD;
    var c = full ? [-0.40614, 0.17302, 0.01614, 0.01043, 0.00734, -0.00515, 0.00209] : [-0.4072, 0.17241, 0.01608, 0.01039, 0.00739, -0.00514, 0.00208];
    var jd = 2451550.09766 + SYNODIC * k + 0.00015437 * T * T + c[0] * Math.sin(P) + c[1] * E * Math.sin(M) + c[2] * Math.sin(2 * P) +
      c[3] * Math.sin(2 * F) + c[4] * E * Math.sin(P - M) + c[5] * E * Math.sin(P + M) + c[6] * E * E * Math.sin(2 * M);
    return (jd - 2440587.5) * DAY;
  }
  function lunation(ms) { return Math.floor((ms - phaseTime(0)) / (SYNODIC * DAY)); }
  /* The number of the new or full moon (half = 0 or 0.5) whose moment falls on this calendar day, else null. */
  function eventOn(year, month, day, half) {
    var from = new Date(year, month, day).getTime(), to = new Date(year, month, day + 1).getTime(), near = lunation(from);
    for (var k = near - 2; k <= near + 2; k++) { var t = phaseTime(k + half); if (t >= from && t < to) return k; }
    return null;
  }
  /* 0 new, 0.25 first quarter, 0.5 full, 0.75 last quarter */
  function phase(ms) {
    var k = lunation(ms);
    while (phaseTime(k) > ms) k--;
    while (phaseTime(k + 1) <= ms) k++;
    var full = phaseTime(k + 0.5);
    return ms < full ? 0.5 * (ms - phaseTime(k)) / (full - phaseTime(k)) : 0.5 + 0.5 * (ms - full) / (phaseTime(k + 1) - full);
  }
  function name(f, isNew, isFull) {
    if (isFull) return 'Full moon';
    if (isNew) return 'New moon';
    if (f < 0.22) return 'Young crescent';
    if (f < 0.28) return 'First quarter';
    if (f < 0.5) return 'Growing, more than half';
    if (f < 0.72) return 'Shrinking, more than half';
    if (f < 0.78) return 'Last quarter';
    return 'Old crescent';
  }
  function month(year, mon) {
    var days = new Date(year, mon + 1, 0).getDate(), list = [];
    for (var d = 1; d <= days; d++) {
      var isFull = eventOn(year, mon, d, 0.5) !== null, isNew = eventOn(year, mon, d, 0) !== null;
      var f = isFull ? 0.5 : isNew ? 0 : phase(new Date(year, mon, d, 12).getTime());
      list.push({ day: d, f: f, full: isFull, fresh: isNew, name: name(f, isNew, isFull) });
    }
    return { year: new Date(year, mon, 1).getFullYear(), month: new Date(year, mon, 1).getMonth(), lead: (new Date(year, mon, 1).getDay() + 6) % 7, days: list };
  }
  /* the lit part of a moon of radius 10 around 0,0 */
  function litPath(f) {
    var waxing = f <= 0.5, rx = Math.round(Math.abs(Math.cos(2 * Math.PI * f)) * 1000) / 100;
    var outer = waxing ? 1 : 0, inner = waxing ? (f < 0.25 ? 0 : 1) : (f < 0.75 ? 0 : 1);
    return 'M0 -10A10 10 0 0 ' + outer + ' 0 10A' + rx + ' 10 0 0 ' + inner + ' 0 -10Z';
  }
  /* The full moon to chime for now, or null. */
  function due(now, on, soundsOn, hidden, last) {
    if (!on || !soundsOn || hidden) return null;
    var k = eventOn(now.getFullYear(), now.getMonth(), now.getDate(), 0.5);
    return k === null || k === last ? null : k;
  }

  var M = YM.mooncal = { phaseTime: phaseTime, eventOn: eventOn, phase: phase, month: month, litPath: litPath, due: due, ACCURACY: ACCURACY,
                         act: function () { return false; }, open: function () {} };
  if (typeof document === 'undefined') return;

  var saved = {}; try { saved = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { /* none yet */ }
  var cfg = { on: saved.on !== false, last: typeof saved.last === 'number' ? saved.last : null };
  function keep() { try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch (e) { /* private window */ } }

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function moon(f) {
    var ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), dark = document.createElementNS(ns, 'circle'), lit = document.createElementNS(ns, 'path');
    s.setAttribute('viewBox', '-11 -11 22 22'); s.setAttribute('aria-hidden', 'true'); s.setAttribute('class', 'hm-moon');
    dark.setAttribute('r', '10'); dark.setAttribute('class', 'hm-dark'); s.appendChild(dark);
    if (f > 0) { lit.setAttribute('d', litPath(f)); lit.setAttribute('class', 'hm-lit'); s.appendChild(lit); }
    return s;
  }
  /* only div, i and small in here: the resting screen styles b, span and p for the clock */
  function grid(m, now) {
    var wrap = el('div', 'hm-month');
    wrap.appendChild(el('div', 'hm-title', new Date(m.year, m.month, 1).toLocaleDateString('en', { month: 'long', year: 'numeric' })));
    var g = el('div', 'hm-grid');
    ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].forEach(function (d) { g.appendChild(el('small', '', d)); });
    for (var i = 0; i < m.lead; i++) g.appendChild(el('i'));
    m.days.forEach(function (d) {
      var today = now.getFullYear() === m.year && now.getMonth() === m.month && now.getDate() === d.day;
      var cell = el('i', 'hm-day' + (today ? ' hm-today' : '') + (d.full ? ' hm-full' : ''));
      cell.setAttribute('role', 'img'); cell.setAttribute('aria-label', d.day + ': ' + d.name + (today ? ', today' : ''));
      cell.appendChild(moon(d.f)); cell.appendChild(el('small', '', String(d.day))); g.appendChild(cell);
    });
    wrap.appendChild(g);
    var fulls = m.days.filter(function (d) { return d.full; }).map(function (d) { return d.day; });
    wrap.appendChild(el('div', 'hm-note', fulls.length ? 'Full moon (ringed): day ' + fulls.join(' and ') : 'No full moon this month'));
    wrap.appendChild(el('div', 'hm-note hm-fine', ACCURACY));
    return wrap;
  }

  /* ---- the panel ---- */
  var box, panel, buttons = [], at = 0, shown = false, offset = 0;
  function focus(i) { if (!buttons.length) return; at = (i + buttons.length) % buttons.length; buttons[at].focus(); }
  function draw() {
    var now = new Date(), first = new Date(now.getFullYear(), now.getMonth() + offset, 1);
    panel.textContent = ''; buttons = [];
    panel.appendChild(el('h2', '', 'Moon calendar'));
    panel.appendChild(grid(month(first.getFullYear(), first.getMonth()), now));
    [['Earlier month', function () { offset--; draw(); }], ['Later month', function () { offset++; draw(); }],
     ['Full moon chime: ' + (cfg.on ? 'on' : 'off'), function () { cfg.on = !cfg.on; keep(); draw(); }], ['Close', close]].forEach(function (a, i) {
      var b = el('button', '', a[0]); b.type = 'button';
      b.addEventListener('click', a[1]); b.addEventListener('focus', function () { at = i; });
      panel.appendChild(b); buttons.push(b);
    });
    focus(at);
  }
  function close() { shown = false; if (box) box.hidden = true; if (document.activeElement) document.activeElement.blur(); }
  M.open = function () {
    if (!box) {
      box = el('div', 'hm-box'); panel = el('div', 'hm-panel'); panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true');
      panel.setAttribute('aria-label', 'Moon calendar'); box.appendChild(panel); document.body.appendChild(box);
    }
    shown = true; box.hidden = false; offset = 0; at = 0; draw();
  };
  M.act = function (a) {
    if (!shown) return false;
    if (a === 'up' || a === 'left') focus(at - 1);
    else if (a === 'down' || a === 'right') focus(at + 1);
    else if (a === 'ok' && buttons[at]) buttons[at].click();
    else if (a === 'back' || a === 'menu') close();
    return true;
  };
  window.addEventListener('keydown', function (e) {
    if (!shown || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (YM.extras && YM.extras.touch()) return;
    var a = { ArrowUp: 'up', ArrowLeft: 'left', ArrowDown: 'down', ArrowRight: 'right', Enter: 'ok', ' ': 'ok', Escape: 'back' }[e.key];
    if (e.key === 'Tab') a = e.shiftKey ? 'up' : 'down';
    if (a && !(e.repeat && a === 'ok')) M.act(a);
  }, true);

  /* ---- the chime: two soft bell notes, made here; the sound device is closed again afterwards ---- */
  var ringing = false;
  function ring(k) {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC || ringing) return;
    var ctx; try { ctx = new AC(); } catch (e) { return; }
    ringing = true;
    function give() { ringing = false; try { ctx.close(); } catch (e) { /* already closed */ } }
    function play() {
      [[523.25, 0], [783.99, 0.55]].forEach(function (n) {
        var o = ctx.createOscillator(), g = ctx.createGain(), t = ctx.currentTime + n[1];
        o.frequency.value = n[0];
        g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.045, t + 0.04); g.gain.exponentialRampToValueAtTime(0.0001, t + 2.4);
        o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + 2.5);
      });
      cfg.last = k; keep();
      if (YM.access) YM.access.caption('', 'Soft chime: full moon');
      setTimeout(give, 3500);
    }
    /* a browser may hold sound back until a first key press; then it is tried again in a minute */
    var waited = setTimeout(give, 2000);
    Promise.resolve(ctx.state === 'running' || ctx.resume()).then(function () {
      if (!ringing || ctx.state !== 'running') return;
      clearTimeout(waited); play();
    }).catch(function () {});
  }

  var restBox, drawnFor = '';
  function tick() {
    var now = new Date(), S = YM.state;
    var rest = document.getElementById('rest');
    if (rest && !rest.hidden) {                              /* drawn once a day, and only while resting */
      if (!restBox) { restBox = el('div', 'hm-rest'); rest.appendChild(restBox); }
      if (drawnFor !== now.toDateString()) {
        drawnFor = now.toDateString(); restBox.textContent = '';
        restBox.appendChild(grid(month(now.getFullYear(), now.getMonth()), now));
      }
    }
    if (!S || !S.ready) return;
    var k = due(now, cfg.on, !S.settings || S.settings.sounds !== false, document.hidden, cfg.last);
    if (k !== null) ring(k);
  }
  var seconds = 0;
  function start() {
    var rest = document.getElementById('rest');
    if (rest) new MutationObserver(tick).observe(rest, { attributes: true, attributeFilter: ['hidden'] });
    setInterval(function () { seconds += 10; var r = document.getElementById('rest'); if (seconds % 60 === 0 || (r && !r.hidden)) tick(); }, 10000);
    setTimeout(tick, 4000);
  }
  /* after extras.js has built the resting screen */
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
