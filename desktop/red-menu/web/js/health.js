/* "Computer health": free space, warmth and battery health, each in words and a colour (lib/yutumenu/health.py).
   Keys, game pad (through menu.js, YM.health.act) and mouse all reach every button. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var WORDS = { good: 'Fine', watch: 'Keep an eye on it', bad: 'Needs attention', unknown: 'No reading' };
  var SIGNS = { good: '✓', watch: '!', bad: '✕', unknown: '?' };

  /* ---- rules with no page in them (tests/moon_test.js) ---- */
  function rows(answer) {
    if (!answer || !answer.ok || !answer.items) return [];
    return answer.items.map(function (i) {
      var level = WORDS.hasOwnProperty(i.level) ? i.level : 'unknown';
      return { level: level, name: String(i.name), words: String(i.words), detail: String(i.detail || ''), status: WORDS[level], sign: SIGNS[level] };
    });
  }
  var H = YM.health = { rows: rows, act: function () { return false; }, open: function () {} };
  if (typeof document === 'undefined') return;

  var box, panel, buttons = [], at = 0, shown = false, asked = 0;
  function token() {
    var m = document.querySelector('meta[name="yutu-token"]'), t = m ? m.getAttribute('content') || '' : '';
    return /^https?:$/.test(location.protocol) && t.indexOf('__') !== 0 ? t : '';
  }
  function ask() {
    var t = token(); if (!t) return Promise.resolve(null);
    return fetch('/api/act', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Yutu-Token': t }, body: JSON.stringify({ op: 'care-health', args: {} }) })
      .then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function focus(i) { if (!buttons.length) return; at = (i + buttons.length) % buttons.length; buttons[at].focus(); }

  function draw(lines, list) {
    panel.textContent = ''; buttons = [];
    panel.appendChild(el('h2', '', 'Computer health'));
    lines.forEach(function (l) { panel.appendChild(el('p', '', l)); });
    list.forEach(function (r) {
      var row = el('div', 'hm-row hm-' + r.level), sign = el('i', 'hm-sign', r.sign), text = el('div');
      sign.setAttribute('aria-hidden', 'true');
      text.appendChild(el('strong', '', r.name + ': ' + r.words));
      text.appendChild(el('small', '', r.status + (r.detail ? '. ' + r.detail : '')));
      row.appendChild(sign); row.appendChild(text); panel.appendChild(row);
    });
    [['Look again', look], ['Close', close]].forEach(function (a, i) {
      var b = el('button', '', a[0]); b.type = 'button';
      b.addEventListener('click', a[1]); b.addEventListener('focus', function () { at = i; });
      panel.appendChild(b); buttons.push(b);
    });
    focus(at);
  }
  function look() {
    var mine = ++asked;
    draw(['Looking…'], []);
    ask().then(function (r) {
      if (!shown || mine !== asked) return;
      var list = rows(r);
      if (!list.length) draw([token() ? (r && r.error) || 'The menu’s service did not answer.' : 'There is no computer behind this page, so there is nothing to read.'], []);
      else draw(r.example ? ['EXAMPLE ONLY. These are made-up figures for the test, not readings from this computer.'] : [], list);
    });
  }
  function close() { shown = false; if (box) box.hidden = true; if (document.activeElement) document.activeElement.blur(); }

  H.open = function () {
    if (!box) {
      box = el('div', 'hm-box'); panel = el('div', 'hm-panel'); panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true');
      panel.setAttribute('aria-label', 'Computer health'); box.appendChild(panel); document.body.appendChild(box);
    }
    shown = true; box.hidden = false; at = 0; look();
  };
  /* from menu.js: the game pad, hand and voice. True when the action was used here. */
  H.act = function (a) {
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
    if (a && !(e.repeat && a === 'ok')) H.act(a);
  }, true);
})(window.YM);
