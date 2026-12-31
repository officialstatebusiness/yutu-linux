/* Help and comfort for hands, voice, eyes and ears. Everything is off until switched on in Appearance:
     Hands and voice guide   pictures of every hand sign and voice word (opens once by itself the first time hand
                             gestures or voice are switched on)
     Cheat card              slides in while an open palm is held still; gone as soon as anything moves. It only shows:
                             it takes no input, so the open-hand zoom works as before
     One-handed, Seated      a smaller (and for seated, lower) box for the pointing finger to cover the whole screen
     Large text, High contrast, Sound captions
     Presentation pointer  a big red dot an audience can see
     Sign names  says on screen which gesture was just read
     Extra steady  heavier smoothing for a trembling hand (the pointer follows a little later)
     Raise to start, Pinch to drag, Fine pointing, Edge scroll, Easy pinch   see hand-extras.js
     Open mouth to click, Eyes shut to rest                              see face-extras.js
     Hold still to click   the hand pointer resting on something presses it
   senses.js, sound.js and menu.js call in here; all of them work without this file. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-access-1';
  var saved = {}; try { saved = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { /* none yet */ }
  var cfg = { cheat: false, oneHand: false, seated: false, bigText: false, contrast: false, captions: false, laser: false, signs: false, steady: false, raise: false, drag: false, fine: false, edges: false, easy: false, holdClick: false, mouth: false, shut: false, seen: false };
  Object.keys(cfg).forEach(function (k) { cfg[k] = saved[k] === true; });
  function keep() { try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch (e) { /* private window */ } }

  /* ---- rules with no page in them (tests/senses_test.js) ---- */
  /* Where in the camera picture the fingertip goes to cover the screen; null = the usual box (or the calibration). */
  function box(c) {
    c = c || cfg;
    if (c.seated && c.oneHand) return { left: 0.36, right: 0.64, top: 0.45, bottom: 0.71 };
    if (c.seated) return { left: 0.32, right: 0.68, top: 0.42, bottom: 0.72 };
    if (c.oneHand) return { left: 0.36, right: 0.64, top: 0.29, bottom: 0.55 };
    return null;
  }
  /* settings handed to the gesture reader; null = leave its own */
  function steady(c) { return (c || cfg).steady ? { aimCalm: 1.1, aimStill: 0.012 } : null; }
  /* switches handed to hand-extras.js; all false = the gesture reader as it is */
  function extras(c) { c = c || cfg; return { clutch: !!c.raise, drag: !!c.drag, precise: !!c.fine, edges: !!c.edges, easy: !!c.easy }; }
  var SIGNS = { click: 'Pinch', long: 'Long pinch', ok: 'Thumb up: open', back: 'Fist: back', menu: 'Two fingers: menu',
                left: 'Swipe left', right: 'Swipe right', up: 'Swipe up', down: 'Swipe down', zoomin: 'Zoom in', zoomout: 'Zoom out',
                mouth: 'Mouth open: click', pick: 'Pinch and move: picked up', drop: 'Dropped', edgeleft: 'Left edge', edgeright: 'Right edge', edgeup: 'Top edge', edgedown: 'Bottom edge' };
  /* true once one open palm has stayed where it is, at the same distance, for long enough */
  var STILL = { ms: 1600, move: 0.03, grow: 1.06 };
  function palm() {
    var from = null;
    function changed(a, b) { return !a || !b ? 1 : a > b ? a / b : b / a; }
    return function (s, now) {
      if (!s) { from = null; return false; }
      if (!from || Math.abs(s.x - from.x) > STILL.move || Math.abs(s.y - from.y) > STILL.move || changed(s.size, from.size) > STILL.grow ||
          (s.distance && from.distance && changed(s.distance, from.distance) > STILL.grow)) { from = { x: s.x, y: s.y, size: s.size, distance: s.distance, at: now }; return false; }
      return now - from.at >= STILL.ms;
    };
  }

  var A = YM.access = { cfg: cfg, box: function () { return box(cfg); }, boxFor: box, palm: palm,
    steady: function () { return steady(cfg); }, steadyFor: steady, extras: function () { return extras(cfg); }, extrasFor: extras, signName: function (act) { return SIGNS[act] || ''; } };
  if (typeof document === 'undefined') return;

  /* ---------------------------------------------------------------- drawings (made here, plain shapes) */
  function svg(inner) { return '<svg viewBox="0 0 100 100" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">' + inner + '</svg>'; }
  function line(d, w) { return '<path d="' + d + '" stroke-width="' + (w || 9) + '"/>'; }
  var PALM = '<rect x="32" y="54" width="37" height="34" rx="13" fill="currentColor" stroke="none"/>';
  /* up: index, middle, ring, little; thumb: 'out' | 'in' | 'up' */
  function hand(up, thumb) {
    var x = [37, 46.5, 56, 65], tall = [22, 17, 21, 31], out = PALM;
    x.forEach(function (at, i) { out += line('M' + at + ' 60V' + (up[i] ? tall[i] : 52)); });
    return out + line(thumb === 'out' ? 'M36 76L18 58' : thumb === 'up' ? 'M36 70L27 32' : 'M36 74L52 68');
  }
  /* first finger and thumb make a ring, the other fingers stand clear of it */
  var PINCH = PALM + line('M48 60V24') + line('M57 60V22') + line('M66 60V30') + line('M39 60C41 42 32 33 22 40', 7) + line('M36 78C20 76 13 56 22 40', 7);
  function arrow(x, y, dx, dy) {            /* a short arrow from (x, y) */
    var ex = x + dx, ey = y + dy, l = Math.hypot(dx, dy), ux = dx / l, uy = dy / l;
    return line('M' + x + ' ' + y + 'L' + ex + ' ' + ey + 'M' + (ex - 6 * ux + 5 * uy) + ' ' + (ey - 6 * uy - 5 * ux) + 'L' + ex + ' ' + ey + 'L' + (ex - 6 * ux - 5 * uy) + ' ' + (ey - 6 * uy + 5 * ux), 3.5);
  }
  var HANDS = {
    point: svg(hand([1, 0, 0, 0], 'in') + '<circle cx="37" cy="7" r="4" stroke-width="3"/>'),
    pinch: svg(PINCH + line('M10 30l-6-4M14 22l-3-7M26 24l2-8', 3.5)),
    long: svg(PINCH + '<path d="M80 14a14 14 0 1 1-10 4" stroke-width="3.5"/>' + line('M80 20v8h6', 3.5)),
    drag: svg(PINCH + arrow(14, 94, 72, 0)),
    flick: svg(hand([1, 1, 1, 1], 'out') + arrow(73, 40, 23, 0) + arrow(16, 30, -12, 0) + arrow(50, 12, 0, -10)),
    fist: svg(hand([0, 0, 0, 0], 'in')),
    two: svg(PALM + line('M37 60L30 20') + line('M46.5 60L55 19') + line('M56 60V52') + line('M65 60V52') + line('M36 74L52 68')),
    thumb: svg(hand([0, 0, 0, 0], 'up')),
    three: svg(hand([1, 1, 1, 0], 'in') + arrow(84, 56, 0, -30) + arrow(84, 64, 0, 28)),
    near: svg(hand([1, 1, 1, 1], 'out') + arrow(83, 46, 12, -14) + arrow(83, 70, 12, 14))
  };
  var MARKS = {
    name: svg('<rect x="38" y="12" width="24" height="46" rx="12" fill="currentColor" stroke="none"/>' + line('M26 46c0 32 48 32 48 0M50 70v16M36 88h28', 6)),
    move: svg(arrow(56, 50, 32, 0) + arrow(44, 50, -32, 0) + arrow(50, 44, 0, -30) + arrow(50, 56, 0, 30)),
    open: svg('<rect x="14" y="24" width="72" height="52" rx="8" stroke-width="6"/><path d="M42 36l22 14-22 14z" fill="currentColor" stroke="none"/>'),
    back: svg(line('M34 24L16 42l18 18M18 42h40c34 0 34 40 0 40h-8', 7)),
    sound: svg('<path d="M14 40h16l20-18v56L30 60H14z" fill="currentColor" stroke="none"/>' + line('M62 36q14 14 0 28M74 24q26 26 0 52', 6)),
    find: svg('<circle cx="42" cy="42" r="24" stroke-width="8"/>' + line('M60 60l24 24', 10)),
    home: svg(line('M14 48L50 18l36 30M26 44v40h48V44', 7)),
    stop: svg('<circle cx="50" cy="50" r="36" stroke-width="7"/>' + line('M25 75L75 25', 7))
  };
  var PAGES = [
    { title: 'Point and pick', items: [
      ['point', 'First finger', 'Moves the pointer'], ['pinch', 'Pinch', 'Clicks or opens'],
      ['long', 'Hold the pinch', 'More options'], ['drag', 'Pinch and drag', 'Steps along'] ] },
    { title: 'Move and go back', items: [
      ['flick', 'Flick an open hand', 'Left, right, up, down'], ['fist', 'Hold a fist', 'Back'],
      ['two', 'Hold two fingers', 'Menu'], ['thumb', 'Hold thumb up', 'Open'] ] },
    { title: 'Zoom', items: [
      ['three', 'Three fingers', 'Closer zooms in, away zooms out'], ['near', 'Open hand, held in place', 'Closer zooms in, away zooms out'] ] },
    { title: 'Voice words', voice: true, items: [
      ['name', '“Crystal”', 'Say it first'], ['move', '“Left” “Right” “Up” “Down”', 'Move'],
      ['open', '“Open …” or “Go to …”', 'A game or app'], ['back', '“Back” “Menu”', 'Close or open the menu'],
      ['sound', '“Volume up” “Quieter”', 'Sound'], ['find', '“Search for …”', 'Find something'],
      ['home', '“Home”', 'First tile'], ['stop', '“Stop listening”', 'Microphone off'] ] }
  ];
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function figure(mark, name, does) {
    var f = el('figure'); f.innerHTML = mark;
    var c = el('figcaption'); c.appendChild(el('b', '', name)); c.appendChild(el('span', '', does)); f.appendChild(c); return f;
  }

  /* ---------------------------------------------------------------- the guide */
  var tour = null, page = 0, focus = null;
  function setFocus(b) { if (focus) focus.classList.remove('focus'); focus = b; if (b) b.classList.add('focus'); }
  function button(words, run) {
    var b = el('button', '', words); b.type = 'button';
    b.addEventListener('click', function (e) { e.stopPropagation(); run(); });
    b.addEventListener('pointerenter', function () { setFocus(b); });
    return b;
  }
  function turn(to, want) {
    if (to < 0 || to >= PAGES.length) return;
    page = to;
    var p = PAGES[page], panel = tour.firstChild; panel.textContent = '';
    panel.appendChild(el('h2', '', p.title));
    var grid = el('div', 'gt-grid' + (p.voice ? ' voice' : ''));
    p.items.forEach(function (i) { grid.appendChild(figure((p.voice ? MARKS : HANDS)[i[0]], i[1], i[2])); });
    panel.appendChild(grid);
    var nav = el('div', 'gt-nav');
    var back = button('Back', function () { turn(page - 1, 'Back'); }), next = button(page === PAGES.length - 1 ? 'Done' : 'Next', function () { if (page === PAGES.length - 1) close(); else turn(page + 1); });
    var shut = button('Close', close);
    back.disabled = page === 0;
    nav.appendChild(back); nav.appendChild(el('span', '', (page + 1) + ' of ' + PAGES.length)); nav.appendChild(next); nav.appendChild(shut);
    panel.appendChild(nav);
    focus = null; setFocus(want === 'Back' && !back.disabled ? back : next);
  }
  function open() {
    if (tour) return;
    card(false); cfg.seen = true; keep();
    tour = el('div'); tour.id = 'guidetour'; var panel = el('div', 'gt-box'); panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', 'Hands and voice guide'); tour.appendChild(panel);
    document.body.appendChild(tour); turn(0);
  }
  function close() { if (tour) { tour.remove(); tour = focus = null; } }
  /* menu.js asks first: true = the guide took it (pad, hand flick or fist, voice) */
  function act(a) {
    if (!tour) return false;
    if (a === 'left') turn(page - 1, 'Back'); else if (a === 'right') turn(page + 1);
    else if (a === 'ok') { if (focus) focus.click(); }
    else if (a === 'back' || a === 'menu') close();
    return true;
  }
  window.addEventListener('keydown', function (e) {
    if (!tour || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (YM.extras && YM.extras.touch()) return;
    if (e.key === 'Tab') {
      var all = Array.prototype.filter.call(tour.querySelectorAll('button'), function (b) { return !b.disabled; });
      setFocus(all[(all.indexOf(focus) + (e.shiftKey ? all.length - 1 : 1)) % all.length]); return;
    }
    var a = { ArrowLeft: 'left', ArrowRight: 'right', Enter: 'ok', ' ': 'ok', Escape: 'back', Backspace: 'back' }[e.key];
    if (a && !e.repeat) act(a);
  }, true);

  /* ---------------------------------------------------------------- the cheat card */
  var cheat = null, still = palm();
  var CHEAT = [['point', 'Point'], ['pinch', 'Click'], ['flick', 'Move'], ['fist', 'Back'], ['two', 'Menu'], ['thumb', 'Open'], ['three', 'Zoom']];
  function card(on) {
    if (on && !cheat) {
      cheat = el('aside'); cheat.id = 'cheat'; cheat.setAttribute('aria-hidden', 'true');
      CHEAT.forEach(function (c) { var r = el('p'); r.innerHTML = HANDS[c[0]]; r.appendChild(el('b', '', c[1])); cheat.appendChild(r); });
      var say = el('p', 'say'); say.textContent = 'Say “Crystal”, then “open …”, “back”, “menu”, “home”'; cheat.appendChild(say);
      document.body.appendChild(cheat); void cheat.offsetWidth;
    }
    if (cheat) cheat.classList.toggle('in', !!on);
  }
  /* one look from the camera; s: the one open palm in view, or null when there is anything else */
  A.hands = function (s, now) {
    var show = still(cfg.cheat && !tour && !document.body.classList.contains('resting') ? s : null, now);
    if (show || cheat) card(show);
  };

  /* ---------------------------------------------------------------- captions for sounds */
  var SOUNDS = { move: 'Knock: moved', row: 'Low knock: another page', open: 'Two notes: opening', back: 'Falling note: back',
                 sheet: 'Rising note: panel opened', tick: 'Tick: changed', nudge: 'Thud: cannot do that', done: 'Chime: done' };
  var cap = null, capTimer = null;
  A.caption = function (kind, words) {
    words = words || SOUNDS[kind];
    if (!cfg.captions || !words || !document.body) return;
    if (!cap) { cap = el('div'); cap.id = 'soundcap'; cap.setAttribute('aria-hidden', 'true'); document.body.appendChild(cap); }
    cap.textContent = '♪ ' + words; cap.classList.add('on');
    clearTimeout(capTimer); capTimer = setTimeout(function () { cap.classList.remove('on'); }, 1600);
  };
  var sign = null, signTimer = null;
  A.signed = function (act) {
    var words = A.signName(act);
    if (!cfg.signs || !words || !document.body) return;
    if (!sign) { sign = el('div'); sign.id = 'signname'; sign.setAttribute('aria-hidden', 'true'); document.body.appendChild(sign); }
    sign.textContent = words; sign.classList.add('on');
    clearTimeout(signTimer); signTimer = setTimeout(function () { sign.classList.remove('on'); }, 1200);
  };
  /* the start-up film has its own sound */
  document.addEventListener('playing', function (e) { var v = e.target; if (v && !v.muted && v.closest && v.closest('#intro')) A.caption('', 'Start-up music'); }, true);

  /* ---------------------------------------------------------------- switches */
  function dress() {
    var b = document.body.classList;
    b.toggle('big-text', cfg.bigText); b.toggle('hi-contrast', cfg.contrast); b.toggle('laser', cfg.laser);
  }
  function set(k, on) {
    cfg[k] = !!on; keep(); dress();
    if (k === 'cheat') { still(null); card(false); }
    if (['oneHand', 'seated', 'steady', 'raise', 'drag', 'fine', 'edges', 'easy', 'mouth', 'shut'].indexOf(k) >= 0 && YM.senses) YM.senses.retune();
  }
  A.open = open; A.close = close; A.act = act; A.set = set;
  A.firstOn = function () { if (!cfg.seen) open(); };
  A.rows = function (sheet) {
    function sw(k, label, sub) { return { type: 'toggle', label: label, sub: sub, on: cfg[k], set: function (on) { set(k, on); sheet.render(); } }; }
    return [{ type: 'head', label: 'Help and comfort' },
      { type: 'action', label: 'Hands and voice guide', sub: 'Pictures of every sign and word', run: open },
      sw('cheat', 'Cheat card', 'Hold an open hand still to see the signs'),
      sw('oneHand', 'One-handed', 'One hand, small reach (instead of calibration)'),
      sw('seated', 'Seated', 'Point with your hand low (instead of calibration)'),
      sw('bigText', 'Large text', 'Bigger words everywhere'),
      sw('contrast', 'High contrast', 'White on black, yellow edges'),
      sw('captions', 'Sound captions', 'Words for every menu sound'),
      sw('laser', 'Presentation pointer', 'A big red dot an audience can see'),
      sw('signs', 'Sign names', 'Shows which gesture was just read'),
      sw('steady', 'Extra steady pointer', 'For shaky hands; follows a little later'),
      sw('raise', 'Raise to start', 'Nothing happens until you hold an open hand still'),
      sw('drag', 'Pinch to drag', 'Hold a pinch and move to carry a tile'),
      sw('fine', 'Fine pointing', 'A slow hand moves the pointer less'),
      sw('edges', 'Edge scroll', 'Rest the pointer at an edge to turn the page'),
      sw('easy', 'Easy pinch', 'Fingers need not meet so closely'),
      sw('holdClick', 'Hold still to click', 'Rest the pointer on something to press it'),
      sw('mouth', 'Open mouth to click', 'Open wide and hold a moment; talking does not count'),
      sw('shut', 'Eyes shut to rest', 'Head or eye pointing waits while your eyes are closed')];
  };
  if (document.body) dress(); else document.addEventListener('DOMContentLoaded', dress);
})(window.YM);
