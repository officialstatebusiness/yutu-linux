/* Grown-up lock, and the small full-screen panel that it, the players screen and folders are drawn on.

   THE LOCK KEEPS CHILDREN OUT. IT IS NOT STRONG SECURITY. The code is short and the check happens in this page, so
   anyone who can open the browser's tools or the settings folder can get round it. Only a salted, slowed-down hash of
   the code is kept, never the code itself.

   Load after extras.js and before menu.js. While a panel is up, keys, pad and hand belong to it. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-lock-1', ROUNDS = 60000, GRACE = 120000, TRIES = 5, WAIT = 30000;

  /* ---------------- rules with no page in them (tests/people_test.js) ---------------- */
  function hex(buf) { return Array.prototype.map.call(new Uint8Array(buf), function (b) { return ('0' + b.toString(16)).slice(-2); }).join(''); }
  function salt() { return hex(crypto.getRandomValues(new Uint8Array(16))); }
  function hash(code, s, rounds) {
    var text = new TextEncoder();
    return crypto.subtle.importKey('raw', text.encode(code), 'PBKDF2', false, ['deriveBits']).then(function (k) {
      return crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: text.encode(s), iterations: rounds }, k, 256);
    }).then(hex);
  }
  function goodCode(code) { return /^\d{4,8}$/.test(code); }
  function after(fails, now) {                 // the count of wrong tries, and until when to wait
    fails = (fails || 0) + 1;
    return fails >= TRIES ? { fails: 0, until: now + WAIT } : { fails: fails, until: 0 };
  }

  /* which button is next in a direction: the closest one that way, favouring those in line */
  function nearest(rects, from, dir) {
    var a = rects[from], best = -1, score = Infinity;
    if (!a) return rects.length ? 0 : -1;
    function mid(r) { return [r.left + r.width / 2, r.top + r.height / 2]; }
    var p = mid(a), v = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] }[dir];
    if (!v) return from;
    rects.forEach(function (r, i) {
      if (i === from) return;
      var q = mid(r), along = (q[0] - p[0]) * v[0] + (q[1] - p[1]) * v[1], side = Math.abs((q[0] - p[0]) * v[1]) + Math.abs((q[1] - p[1]) * v[0]);
      var inLine = v[0] ? r.top < a.top + a.height && r.top + r.height > a.top : r.left < a.left + a.width && r.left + r.width > a.left;
      if (along <= 1) return;
      var s = along + side * 2 + (inLine ? 0 : 10000);
      if (s < score) { score = s; best = i; }
    });
    return best < 0 ? from : best;
  }

  /* ---------------- the panel ---------------- */
  var stack = [];
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function top() { return stack[stack.length - 1]; }
  function targets(p) { return Array.prototype.filter.call(p.el.querySelectorAll('button, input'), function (n) { return !n.disabled; }); }
  function sound(name) { if (YM.sound) YM.sound.play(name); }

  function focus(p, node) {
    if (p.at && p.at !== node) p.at.classList.remove('focus');
    p.at = node; if (!node) return;
    node.classList.add('focus');
    if (node.tagName === 'INPUT') node.focus();
    else if (document.activeElement && document.activeElement.tagName === 'INPUT') document.activeElement.blur();
    if (node.scrollIntoView) node.scrollIntoView({ block: 'nearest' });
  }

  function Panel(def) {
    var self = this;
    this.def = def; this.at = null; this.n = 0;
    this.el = el('div', 'yp-wrap ' + (def.cls || ''));
    var box = el('div', 'yp'); box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', def.title);
    this.head = el('h2', '', def.title); this.body = el('div', 'yp-body');
    box.appendChild(this.head); box.appendChild(this.body); this.el.appendChild(box);
    this.el.addEventListener('contextmenu', function (e) { e.preventDefault(); e.stopPropagation(); });
    this.el.addEventListener('pointerdown', function (e) { if (e.target === self.el) e.preventDefault(); });
  }
  Panel.prototype.button = function (into, label, run, cls, key) {
    var self = this, b = el('button', cls || 'yp-btn', label); b.type = 'button';
    b.setAttribute('data-k', key || label);
    b.addEventListener('click', function (e) { e.stopPropagation(); if (top() !== self) return; sound('tick'); focus(self, b); run(b); });
    b.addEventListener('pointermove', function (e) { if (e.pointerType === 'mouse' && self.at !== b && (!self.at || self.at.tagName !== 'INPUT')) focus(self, b); });
    into.appendChild(b); return b;
  };
  Panel.prototype.text = function (words, cls) { var p = el('p', cls || '', words); this.body.appendChild(p); return p; };
  Panel.prototype.group = function (cls) { var g = el('div', cls || 'yp-row'); this.body.appendChild(g); return g; };
  Panel.prototype.input = function (into, words, max, enter) {
    var i = el('input', 'yp-input'); i.type = 'text'; i.maxLength = max; i.placeholder = words; i.autocomplete = 'off'; i.spellcheck = false;
    i.setAttribute('aria-label', words); i.setAttribute('data-k', words); i.enter = enter;
    // a box that gets the caret by a click or by .focus() (a panel's own "next box") is the panel's current one too:
    // Enter answers for the box being typed in, not for whatever button was current before
    var self = this; i.addEventListener('focus', function () { if (self.at !== i) focus(self, i); });
    into.appendChild(i); return i;
  };
  Panel.prototype.render = function (want) {
    var key = want || (this.at && this.at.getAttribute('data-k')), index = this.at ? targets(this).indexOf(this.at) : -1;
    this.body.textContent = ''; this.at = null;
    this.def.build(this);
    var list = targets(this);
    var hit = list.filter(function (n) { return n.getAttribute('data-k') === key; })[0] || list[Math.max(0, Math.min(index, list.length - 1))];
    focus(this, hit);
  };

  var panel = YM.panel = {
    nearest: nearest,
    busy: function () { return stack.length > 0; },
    open: function (def) {
      if (YM.studio && YM.studio.open) YM.studio.show(false);
      var p = new Panel(def); stack.push(p); document.body.appendChild(p.el); p.render(def.first); sound('sheet'); return p;
    },
    close: function (p) {
      p = p || top(); var i = stack.indexOf(p); if (i < 0) return;
      stack.splice(i, 1); p.el.remove(); sound('back');
      if (p.def.onClose) p.def.onClose();
    },
    closeAll: function () { while (stack.length) panel.close(); },
    /* true when a panel took the action; menu.js asks this first */
    act: function (a) {
      var p = top(); if (!p) return false;
      if (p.def.act && p.def.act(a, p)) return true;
      var list = targets(p), i = list.indexOf(p.at);
      if (a === 'left' || a === 'right' || a === 'up' || a === 'down') {
        var j = nearest(list.map(function (n) { return n.getBoundingClientRect(); }), i, a);
        if (j >= 0 && j !== i) { focus(p, list[j]); sound('tick'); }
      } else if (a === 'ok') {
        if (!p.at) return true;
        if (p.at.tagName === 'INPUT') { if (p.at.enter) p.at.enter(p.at.value); } else p.at.click();
      } else if (a === 'back' || a === 'menu') panel.close(p);
      return true;
    }
  };

  /* ---------------- the lock ---------------- */
  function read() { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } }
  function write(v) { try { localStorage.setItem(KEY, JSON.stringify(v)); return true; } catch (e) { return false; } }
  var openUntil = 0;

  var lock = YM.lock = {
    goodCode: goodCode, after: after, hash: hash,
    isSet: function () { var v = read(); return !!(v.hash && v.salt); },
    locked: function () { return lock.isSet() && Date.now() >= openUntil; },
    lockNow: function () { openUntil = 0; },
    set: function (code) {
      if (!goodCode(code)) return Promise.resolve(false);
      var s = salt();
      return hash(code, s, ROUNDS).then(function (h) { openUntil = 0; return write({ salt: s, hash: h, rounds: ROUNDS }); });
    },
    check: function (code) {
      var v = read(), now = Date.now();
      if (!v.hash) return Promise.resolve({ ok: true });
      if (now < v.until) return Promise.resolve({ ok: false, wait: Math.ceil((v.until - now) / 1000) });
      return hash(code, v.salt, v.rounds || ROUNDS).then(function (h) {
        if (h === v.hash) { v.fails = 0; v.until = 0; write(v); openUntil = Date.now() + GRACE; return { ok: true }; }
        var next = after(v.fails, Date.now()); v.fails = next.fails; v.until = next.until; write(v);
        return { ok: false, wait: next.until ? Math.ceil(WAIT / 1000) : 0 };
      });
    },
    remove: function () { try { localStorage.removeItem(KEY); } catch (e) { /* private window */ } openUntil = 0; },
    /* Put at the top of a protected function: `if (YM.lock && YM.lock.stop(again)) return;`
       Returns true when the person must give the code first; `again` then runs once they have. */
    stop: function (again) {
      if (!lock.locked()) return false;
      pad('Grown-ups only', 'Enter the code.', function (code, p, say) {
        lock.check(code).then(function (r) {
          if (r.ok) { panel.close(p); again(); }
          else say(r.wait ? 'Too many tries. Wait ' + r.wait + ' seconds.' : 'That is not the code.');
        }, function () { say('This browser cannot check the code.'); });
      });
      return true;
    },
    settings: function () {
      if (lock.stop(lock.settings)) return;
      panel.open({ title: 'Grown-up lock', build: function (p) {
        p.text('A short code in front of settings, power and add-ons. It keeps children out. It is not strong security.');
        p.text(lock.isSet() ? 'The lock is on. Forgotten codes can only be cleared by deleting the menu’s browser data.' : 'The lock is off.', 'yp-note');
        var g = p.group('yp-col');
        p.button(g, lock.isSet() ? 'Change the code' : 'Choose a code', function () { choose(p); }, null, 'choose');
        if (lock.isSet()) {
          p.button(g, 'Lock now', function () { lock.lockNow(); panel.close(p); });
          p.button(g, 'Turn the lock off', function () { lock.remove(); p.render('choose'); });
        }
        p.button(g, 'Close', function () { panel.close(p); });
      } });
    }
  };

  function choose(behind) {
    pad('New code', '4 to 8 numbers.', function (first, p, say) {
      if (!goodCode(first)) { say('Use 4 to 8 numbers.'); return; }
      panel.close(p);
      pad('Same code again', 'So it is not mistyped.', function (second, q, again) {
        if (second !== first) { again('Those two were different.'); return; }
        lock.set(second).then(function (ok) {
          if (!ok) { again('The code could not be saved.'); return; }
          panel.close(q); behind.render('choose');
        }, function () { again('This browser cannot keep a code.'); });
      });
    });
  }

  /* a number pad: works with the mouse, arrows and Enter, a game pad, a pinch, or typing the numbers */
  function pad(title, words, done) {
    var code = '', note = words, dots, line, waiting = false, typed = false;    // typed: Enter submits only straight after typing
    function show() { dots.textContent = code ? new Array(code.length + 1).join('●') : '– – – –'; line.textContent = note; }
    function say(words2) { note = words2; code = ''; waiting = false; show(); sound('nudge'); }
    function type(d, byKey) { typed = !!byKey; if (code.length < 8) { code += d; show(); } }
    function rub() { code = code.slice(0, -1); show(); }
    var p = panel.open({ title: title, cls: 'yp-pad', first: '1', build: function (p) {
      dots = p.text('', 'yp-dots'); line = p.text('', 'yp-note');
      var g = p.group('yp-keys');
      '123456789'.split('').forEach(function (d) { p.button(g, d, function () { type(d); }); });
      p.button(g, '⌫', rub, null, 'rub');
      p.button(g, '0', function () { type('0'); });
      p.button(g, 'OK', function () { if (!waiting && code) { waiting = true; done(code, p, say); } }, null, 'ok');
      p.button(p.group('yp-row'), 'Cancel', function () { panel.close(p); });
      show();
    }, key: function (ev) {
      if (/^\d$/.test(ev.key)) { type(ev.key, true); return true; }
      if (ev.key === 'Backspace') { rub(); return true; }
      if (/^(Arrow|Tab)/.test(ev.key)) typed = false;
      if (ev.key === 'Enter' && code && typed) { if (!waiting) { waiting = true; done(code, p, say); } return true; }
      return false;
    } });
  }

  if (typeof document === 'undefined') return;

  var MAP = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', Enter: 'ok', Escape: 'back', ' ': 'options', ContextMenu: 'options', Backspace: 'back' };
  window.addEventListener('keydown', function (ev) {
    var p = top(); if (!p) return;
    ev.stopImmediatePropagation();                     // nothing behind the panel hears a key
    if (YM.extras && YM.extras.touch()) { ev.preventDefault(); return; }
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (p.def.key && p.def.key(ev, p)) { ev.preventDefault(); return; }
    var typing = ev.target && ev.target.tagName === 'INPUT';
    if (ev.key === 'Tab') {
      ev.preventDefault(); var list = targets(p);
      if (list.length) focus(p, list[(list.indexOf(p.at) + (ev.shiftKey ? list.length - 1 : 1)) % list.length]);
      return;
    }
    if (typing && ['Enter', 'Escape', 'ArrowUp', 'ArrowDown'].indexOf(ev.key) < 0) return;    // the box keeps its own keys
    var a = MAP[ev.key];
    if (a === 'options' && !p.def.moves) a = 'ok';          // Space presses, except where it picks a thing up
    if (a) { ev.preventDefault(); if (!ev.repeat || /left|right|up|down/.test(a)) panel.act(a); }
    else if (!typing) ev.preventDefault();
  }, true);

  /* The Look studio is a setting, and has its own button and key, so it is guarded here. */
  if (YM.studio && YM.studio.show) {
    var show = YM.studio.show;
    YM.studio.show = function (yes) {
      if (yes && (panel.busy() || lock.stop(function () { show(true); }))) return;
      show(yes);
    };
  }
})(window.YM);
