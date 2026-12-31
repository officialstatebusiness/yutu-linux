/* Resume the last game in one press, and the "Play log" panel: play time, break reminder, pictures, screensaver.
   F7 resumes, F2 opens the panel, F9 saves a picture of the menu. menu.js passes pad, voice and hand actions to
   YM.play.act, so everything here works without a mouse. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  if (typeof document === 'undefined') return;

  var root, box, note, noteTimer, resumeBtn, logBtn, dock, views = {}, view = '', focus = 0, cols = 1;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function button(cls, text, run) { var b = el('button', cls, text); b.type = 'button'; b.addEventListener('click', function (ev) { ev.stopPropagation(); run(); }); return b; }
  function buttons() { return box ? box.querySelectorAll('button') : []; }

  function setFocus(i) {
    var all = buttons(); if (!all.length) return;
    focus = Math.max(0, Math.min(all.length - 1, i));
    for (var k = 0; k < all.length; k++) all[k].classList.toggle('on', k === focus);
    all[focus].focus({ preventScroll: true }); all[focus].scrollIntoView({ block: 'nearest' });
  }
  function say(words, ms) {
    if (!note) return;
    note.textContent = words; note.classList.add('open');
    clearTimeout(noteTimer); noteTimer = setTimeout(function () { note.classList.remove('open'); }, ms || 4000);
  }

  /* draw one view of the panel; a view is function (box, P) and may set P.cols for a grid */
  function show(name, start) {
    if (!views[name]) return;
    view = name; cols = 1; root.hidden = false; box.textContent = '';
    views[name](box, P);
    setFocus(start || 0);
  }
  function shut() { view = ''; root.hidden = true; box.textContent = ''; }
  /* not while the menu is opening something, or while a sheet or another panel has the input */
  function busy() {
    var S = YM.state;
    return !S || !S.ready || S.flying || S.layers.length || (YM.panel && YM.panel.busy()) || (YM.care && YM.care.open());
  }

  function target() {
    var S = YM.state, id = S && S.ready && YM.playtime.lastId(), item = id && S.items[id];
    return item && item.kind === 'game' ? item : null;
  }
  function resume() {
    if (busy() || view) return;
    var item = target();
    if (!item) return say('No game to go back to yet. Start one from here first.');
    YM.menu.open(item);
  }

  views.main = function (into) {
    var T = YM.playtime, d = T.load(), now = Date.now();
    into.appendChild(el('h2', '', 'Play log'));
    if (d.session) into.appendChild(el('p', 'lead', d.session.title + ': started ' + clock(d.session.at) + ', ' + T.words(Math.round((now - d.session.at) / 1000)) + ' ago'));
    var last = d.log[d.log.length - 1];
    if (last) into.appendChild(el('p', d.session ? '' : 'lead', 'Last: ' + last.title + ', started ' + clock(last.at) + ', back in the menu after: ' + T.words(last.secs)));
    into.appendChild(el('p', 'lead', 'Today: ' + T.words(T.today(d, now))));
    into.appendChild(el('p', 'fine', 'This counts from starting a game here until you come back to this menu, pauses and sleep included. It is not a measure of time spent playing, and games started elsewhere are not counted.'));
    into.appendChild(button('pline', 'Break reminder: ' + (d.remind ? 'on' : 'off'), function () { var n = T.load(); n.remind = !n.remind; T.save(n); show('main', 0); }));
    into.appendChild(button('pline', 'Remind after: ' + d.every + ' minutes', function () { var n = T.load(); n.every = T.every[(T.every.indexOf(n.every) + 1) % T.every.length]; T.save(n); show('main', 1); }));
    into.appendChild(el('p', 'fine', 'The reminder shows when you come back to the menu. It cannot interrupt a game.'));
    if (YM.shots) {
      into.appendChild(button('pline', 'Picture of the game in 5 seconds', function () { shut(); YM.shots.take(5); }));
      into.appendChild(button('pline', 'Picture of this menu now', function () { shut(); YM.shots.take(0); }));
      into.appendChild(button('pline', 'Look at saved pictures', function () { show('gallery'); }));
    }
    if (YM.saver) into.appendChild(button('pline', 'Screensaver now', function () { shut(); YM.saver.start(); }));
    into.appendChild(button('pline', 'Close', shut));
  };
  function clock(at) {
    var d = new Date(at), time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    return d.toDateString() === new Date().toDateString() ? time : d.toLocaleDateString('en', { month: 'short', day: 'numeric' }) + ' ' + time;
  }

  var MOVES = { left: -1, right: 1 };
  function act(a) {
    if (!view) {
      if (a === 'resume') { resume(); return true; }
      if (a === 'playpanel') { if (!busy()) show('main'); return true; }
      return false;
    }
    if (MOVES[a]) setFocus(focus + MOVES[a]);
    else if (a === 'up') setFocus(focus - cols);
    else if (a === 'down') setFocus(focus + cols);
    else if (a === 'ok') { var b = buttons()[focus]; if (b) b.click(); }
    else if (a === 'back' || a === 'menu' || a === 'playpanel') { if (view === 'main') shut(); else show(view === 'picture' ? 'gallery' : 'main'); }
    return true;                                         /* while the panel is up, nothing reaches the menu behind it */
  }

  var P = YM.play = {
    act: act, show: show, shut: shut, focusOn: setFocus, note: say, views: views, button: button, el: el, resume: resume,
    set cols(n) { cols = n; }, view: function () { return view; }
  };

  var KEYS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', Enter: 'ok', ' ': 'ok', Escape: 'back', Backspace: 'back', F2: 'playpanel' };
  window.addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey || document.body.classList.contains('resting')) return;
    var mine = true;
    if (!view) {
      if (e.key === 'F7') { if (!e.repeat) resume(); }
      else if (e.key === 'F2') { if (!e.repeat) act('playpanel'); }
      else if (e.key === 'F9') { if (!e.repeat && YM.shots && !busy()) YM.shots.take(0); }
      else mine = false;
      if (mine) { e.preventDefault(); e.stopImmediatePropagation(); }
      return;
    }
    e.stopImmediatePropagation();
    if (YM.extras) YM.extras.touch();                    /* these keys must still count as somebody being here */
    var a = e.key === 'Tab' ? (e.shiftKey ? 'left' : 'right') : KEYS[e.key];
    if (a || e.key.length === 1) e.preventDefault();
    if (a && !(e.repeat && (a === 'ok' || a === 'back' || a === 'playpanel'))) act(a);
  }, true);

  function refresh() {
    var item = target(), office = document.body.classList.contains('office'), bar = document.getElementById('bar');
    var home = office || !bar ? dock : bar;
    if (resumeBtn.parentNode !== home) { home.appendChild(resumeBtn); home.appendChild(logBtn); }
    resumeBtn.hidden = !item;
    var label = item ? 'Resume ' + item.title : 'Resume';
    if (resumeBtn.title !== label) { resumeBtn.title = label; resumeBtn.setAttribute('aria-label', label); resumeBtn.lastChild.textContent = item ? item.title : ''; }
  }

  function start() {
    root = el('div'); root.id = 'playpanel'; root.hidden = true; root.setAttribute('role', 'dialog'); root.setAttribute('aria-label', 'Play log');
    box = el('div', 'pbox'); root.appendChild(box); document.body.appendChild(root);
    root.addEventListener('click', function (e) { if (e.target === root) shut(); });
    note = el('div'); note.id = 'playnote'; note.setAttribute('role', 'status'); document.body.appendChild(note);
    dock = el('div'); dock.id = 'playdock'; document.body.appendChild(dock);
    resumeBtn = button('round resume', 'Resume', resume); resumeBtn.appendChild(el('small', '', ''));
    /* a pinch resumes at once, whether quick or held */
    resumeBtn.addEventListener('yutu-hand', function (ev) { ev.preventDefault(); resume(); });
    logBtn = button('round', 'Play log', function () { if (!busy()) show('main'); });
    logBtn.appendChild(el('small', '', 'F2'));
    resumeBtn.hidden = true;
    refresh(); setInterval(refresh, 1000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
