/* Controller tester and the "two players" guide. Both read the browser's gamepad list and draw on lock.js's panel.
   While either is up, pad presses do not reach the menu: the panel takes every action that did not come from the
   keyboard. Way out: hold the two small middle buttons, press Esc, or click Close.
   The drawing is our own plain diagram; it is not the shape or lettering of any real controller. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var HOLD = 1500, EXIT = [8, 9];

  /* ---------------- rules with no page in them (tests/pad_test.js) ---------------- */
  function down(b) { return !!b && (b.pressed || b.value > 0.5); }
  function read(pads) {
    var out = [];
    Array.prototype.forEach.call(pads || [], function (p, i) {
      if (!p || p.connected === false) return;
      var pressed = [];
      Array.prototype.forEach.call(p.buttons || [], function (b, n) { if (down(b)) pressed.push(n); });
      var a = p.axes || [];
      out.push({ slot: typeof p.index === 'number' ? p.index : i, standard: p.mapping === 'standard', pressed: pressed,
                 sticks: [[a[0] || 0, a[1] || 0], [a[2] || 0, a[3] || 0]] });
    });
    return out;
  }
  /* since: when both exit buttons went down (0 = not held). Returns the new since, and whether it was long enough. */
  function hold(since, list, now) {
    var both = list.some(function (p) { return EXIT.every(function (b) { return p.pressed.indexOf(b) >= 0; }); });
    if (!both) return { since: 0, done: false };
    since = since || now;
    return { since: since, done: now - since >= HOLD };
  }

  var T = YM.padtest = { read: read, hold: hold, HOLD: HOLD, EXIT: EXIT };
  if (typeof document === 'undefined') return;

  function pads() { return read(navigator.getGamepads ? navigator.getGamepads() : []); }
  var NS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs, into) {
    var e = document.createElementNS(NS, tag);
    Object.keys(attrs).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (into) into.appendChild(e);
    return e;
  }
  function word(into, x, y, text, cls) { svg('text', { x: x, y: y, 'class': cls || 'pt-word', 'text-anchor': 'middle' }, into).textContent = text; }

  /* button number -> where it sits in our diagram (the browser's standard numbering) */
  var PLACES = {
    6: [80, 8, 70, 22], 7: [370, 8, 70, 22], 4: [80, 36, 70, 18], 5: [370, 36, 70, 18],
    12: [104, 86, 22, 22], 13: [104, 134, 22, 22], 14: [80, 110, 22, 22], 15: [128, 110, 22, 22],
    3: [394, 86, 22, 22], 0: [394, 134, 22, 22], 2: [370, 110, 22, 22], 1: [418, 110, 22, 22],
    8: [214, 100, 30, 16], 16: [249, 100, 22, 16], 9: [276, 100, 30, 16],
    10: [180, 190, 18, 18], 11: [322, 190, 18, 18]
  };
  var STICKS = [[189, 199], [331, 199]];

  function drawing() {
    var s = svg('svg', { viewBox: '0 0 520 250', 'class': 'pt-svg', role: 'img', 'aria-label': 'Diagram of a controller; pressed parts light up' });
    svg('rect', { x: 40, y: 62, width: 440, height: 180, rx: 40, 'class': 'pt-body' }, s);
    var keys = {}, knobs = [];
    STICKS.forEach(function (c) { svg('circle', { cx: c[0], cy: c[1], r: 36, 'class': 'pt-well' }, s); });
    STICKS.forEach(function (c) { knobs.push(svg('circle', { cx: c[0], cy: c[1], r: 18, 'class': 'pt-knob' }, s)); });
    Object.keys(PLACES).forEach(function (n) {
      var r = PLACES[n];
      keys[n] = svg('rect', { x: r[0], y: r[1], width: r[2], height: r[3], rx: Math.min(r[2], r[3]) / 2, 'class': 'pt-key' + (n === '10' || n === '11' ? ' pt-click' : '') }, s);
    });
    word(s, 58, 24, 'lower'); word(s, 58, 49, 'upper'); word(s, 229, 134, 'left small'); word(s, 291, 90, 'right small');
    return { el: s, keys: keys, knobs: knobs };
  }

  /* the shared behaviour: the panel, the frame loop, the way out */
  function open(title, build, frame) {
    var id = 0, since = 0, leaving = false, viaKey = false, panel;
    panel = YM.panel.open({ title: title, cls: 'pt-wrap', build: function (p) { build(p); p.button(p.group('yp-row'), 'Close', function () { YM.panel.close(p); }); },
      key: function (ev) {
        if (ev.key === 'Escape') { YM.panel.close(panel); return true; }
        var arrow = /^Arrow/.test(ev.key);
        if (arrow || (!ev.repeat && (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Backspace'))) viaKey = true;
        return false;
      },
      act: function () { if (viaKey) { viaKey = false; return false; } return true; },      /* true: swallowed */
      onClose: function () { cancelAnimationFrame(id); id = 0; } });
    function tick(now) {
      var list = pads(), h = hold(since, list, now);
      since = h.since;
      if (h.done) leaving = true;
      /* close only once everything is let go, so no button carries over to the menu */
      if (leaving && !list.some(function (p) { return p.pressed.length; })) { YM.panel.close(panel); return; }
      frame(list, leaving);
      id = requestAnimationFrame(tick);
    }
    id = requestAnimationFrame(tick);
    return panel;
  }

  var WAY_OUT = 'To leave with a controller, hold its two small middle buttons for a moment and let go. Esc or Close also work.';

  T.tester = function () {
    var art, line;
    open('Controller tester', function (p) {
      p.text(WAY_OUT, 'yp-note');
      art = drawing(); p.body.appendChild(art.el);
      line = p.text('No controller seen yet. Press any button on it.');
    }, function (list, leaving) {
      var p = list[0], words;
      Object.keys(art.keys).forEach(function (n) { art.keys[n].classList.toggle('lit', !!p && p.pressed.indexOf(+n) >= 0); });
      art.knobs.forEach(function (k, i) {
        var v = p ? p.sticks[i] : [0, 0];
        k.setAttribute('cx', STICKS[i][0] + v[0] * 18); k.setAttribute('cy', STICKS[i][1] + v[1] * 18);
        k.classList.toggle('lit', Math.abs(v[0]) > 0.25 || Math.abs(v[1]) > 0.25);
      });
      if (leaving) words = 'Let go to close.';
      else if (!p) words = 'No controller seen yet. Press any button on it.';
      else {
        /* a second pad takes over the picture while it is being pressed */
        p = list.filter(function (x) { return x.pressed.length; })[0] || p;
        words = (p.pressed.length ? 'Pressed: button ' + p.pressed.map(function (n) { return n + 1; }).join(', ') : 'Nothing pressed.') +
          (p.standard ? '' : ' This controller has its own numbering, so the picture may light the wrong place.');
        Object.keys(art.keys).forEach(function (n) { art.keys[n].classList.toggle('lit', p.pressed.indexOf(+n) >= 0); });
      }
      if (line.textContent !== words) line.textContent = words;
    });
  };

  function step(into, number, words, draw) {
    var box = document.createElement('figure'); box.className = 'pt-step';
    var s = svg('svg', { viewBox: '0 0 120 80', 'aria-hidden': 'true' }, box); draw(s);
    var cap = document.createElement('figcaption'); cap.textContent = number + '. ' + words; box.appendChild(cap);
    into.appendChild(box);
  }
  function little(s, x, y) {
    svg('rect', { x: x, y: y, width: 56, height: 30, rx: 10, 'class': 'pt-body' }, s);
    svg('circle', { cx: x + 14, cy: y + 15, r: 5, 'class': 'pt-key' }, s); svg('circle', { cx: x + 42, cy: y + 15, r: 5, 'class': 'pt-key' }, s);
  }

  T.twoPlayers = function () {
    var list, shown = null;
    open('Two players', function (p) {
      var g = p.group('pt-steps');
      step(g, 1, 'Plug the second controller in with its cable, or switch it on and pair it in the computer’s Bluetooth settings.', function (s) {
        little(s, 10, 36); svg('path', { d: 'M38 36 C38 8 80 8 100 18', 'class': 'pt-line' }, s); svg('rect', { x: 98, y: 14, width: 14, height: 12, 'class': 'pt-key' }, s);
      });
      step(g, 2, 'Press any button on it. A controller stays unseen until you do.', function (s) {
        little(s, 32, 36); svg('path', { d: 'M74 32 V8 M68 24 L74 32 L80 24', 'class': 'pt-line' }, s);
      });
      step(g, 3, 'It appears in the list below. Then pick who is who inside the game.', function (s) { little(s, 2, 25); little(s, 62, 25); });
      list = p.group('pt-list'); shown = null;
      p.text('This shows what the menu’s browser can see. It does not choose player numbers: each game does that itself.', 'yp-note');
      p.text(WAY_OUT, 'yp-note');
    }, function (seen, leaving) {
      var key = leaving + ':' + seen.map(function (x) { return x.slot + (x.pressed.length ? '*' : ''); }).join();
      if (key === shown) return;
      shown = key; list.textContent = '';
      function line(words, lit) { var e = document.createElement('p'); e.textContent = words; if (lit) e.className = 'lit'; list.appendChild(e); }
      if (leaving) return line('Let go to close.');
      if (!seen.length) return line('No controllers seen yet.');
      seen.forEach(function (x, i) { line('Controller ' + (i + 1) + (x.pressed.length ? ' is being pressed' : ' is ready'), x.pressed.length); });
      if (seen.length === 1) line('Waiting for the second one…');
    });
  };
})(window.YM);
