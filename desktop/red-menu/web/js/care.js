/* Care screens: downloads and updates, and "something is wrong" (a report kept on this computer). Also tells the
   service that the page came up, which is what the safety net after updates counts. F8 opens "something is wrong".
   Keys, game pad (through menu.js, YM.care.act) and mouse all reach every button. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  if (typeof document === 'undefined') return;
  var box, panel, buttons = [], at = 0, view = '', timer = null, shown = '';

  function token() {
    var m = document.querySelector('meta[name="yutu-token"]'), t = m ? m.getAttribute('content') || '' : '';
    return /^https?:$/.test(location.protocol) && t.indexOf('__') !== 0 ? t : '';
  }
  function ask(op, args) {
    var t = token(); if (!t) return Promise.resolve(null);
    return fetch('/api/act', { method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Yutu-Token': t }, body: JSON.stringify({ op: op, args: args || {} }) })
      .then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }

  function focus(i) { if (!buttons.length) return; at = (i + buttons.length) % buttons.length; buttons[at].focus(); }
  function draw(title, lines, bars, actions) {
    var keep = at;
    panel.textContent = ''; buttons = [];
    panel.appendChild(el('h2', '', title));
    lines.forEach(function (l) { if (l) panel.appendChild(el('p', '', l)); });
    (bars || []).forEach(function (b) {
      var row = el('div', 'care-bar'); row.appendChild(el('span', '', b.name));
      row.appendChild(el('small', '', (b.percent == null ? '' : b.percent + '% · ') + b.text));
      if (b.percent != null) {
        var p = el('progress'); p.max = 100; p.value = b.percent; p.setAttribute('aria-label', b.name); row.appendChild(p);
      }
      panel.appendChild(row);
    });
    actions.concat([['Close', close]]).forEach(function (a, i) {
      var b = el('button', '', a[0]); b.type = 'button';
      b.addEventListener('click', a[1]); b.addEventListener('focus', function () { at = i; });
      panel.appendChild(b); buttons.push(b);
    });
    focus(Math.min(keep, buttons.length - 1));
  }
  function open(name) {
    if (!box) {
      box = el('div'); box.id = 'care'; panel = el('div', 'care-panel'); panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true');
      box.appendChild(panel); document.body.appendChild(box);
    }
    clearTimeout(timer); view = name; box.hidden = false; at = 0; shown = ''; opened++;
  }
  var opened = 0;   // which opening a reply belongs to (see paintUpdates)
  function close() { view = ''; clearTimeout(timer); if (box) box.hidden = true; if (document.activeElement) document.activeElement.blur(); }

  function paintUpdates() {
    // a reply to an earlier opening is dropped: closing and opening the panel while a question was out used to start a
    // second 2-second loop beside the first, and every such reopen added one more
    var mine = opened;
    ask('care-updates').then(function (r) {
      if (view !== 'updates' || mine !== opened) return;
      var now = JSON.stringify(r);
      if (now !== shown) {
        shown = now;
        if (!r || !r.ok) draw('Downloads and updates', [token() ? 'The menu’s service did not answer.' : 'STAND-IN. There is no computer behind this page, and nothing is being downloaded.'], [], []);
        else draw('Downloads and updates', [r.headline, r.note], r.bars, []);
      }
      timer = setTimeout(paintUpdates, 2000);
    });
  }
  function report() {
    draw('Something is wrong', ['Saving…'], [], []);
    ask('care-report').then(function (r) {
      if (view !== 'wrong') return;
      if (r && r.ok) draw('Report saved', ['It is on this computer, here:', r.where, 'The menu did not send it anywhere.'], [], []);
      else draw('Something is wrong', [token() ? (r && r.error) || 'The report could not be saved.' : 'This is the stand-in page: there is nowhere to save a report.'], [], [['Try again', report]]);
    });
  }

  var care = YM.care = {
    updates: function () { open('updates'); draw('Downloads and updates', ['Looking…'], [], []); paintUpdates(); },
    wrong: function () {
      open('wrong');
      draw('Something is wrong', ['Save a report on this computer: versions, the menu’s settings and its recent log. No passwords. It is never sent anywhere.'], [],
           [['Save a report', report]]);
    },
    close: close,
    open: function () { return !!view; },
    /* from menu.js: the game pad, hand and voice. True when the action was used here. */
    act: function (a) {
      if (!view) return false;
      if (a === 'up' || a === 'left') focus(at - 1);
      else if (a === 'down' || a === 'right') focus(at + 1);
      else if (a === 'ok' && buttons[at]) buttons[at].click();
      else if (a === 'back' || a === 'menu') close();
      return true;
    }
  };

  window.addEventListener('keydown', function (e) {
    if (!view) { if (e.key === 'F8') { e.preventDefault(); e.stopImmediatePropagation(); care.wrong(); } return; }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (YM.extras && YM.extras.touch()) return;
    var a = { ArrowUp: 'up', ArrowLeft: 'left', ArrowDown: 'down', ArrowRight: 'right', Enter: 'ok', ' ': 'ok', Escape: 'back' }[e.key];
    if (e.key === 'Tab') a = e.shiftKey ? 'up' : 'down';
    if (a && !(e.repeat && a === 'ok')) care.act(a);
  }, true);

  var errors = 0;
  window.addEventListener('error', function (e) {
    if (errors++ < 10) ask('care-log', { line: String(e.message) + ' at ' + String(e.filename || '').split('/').pop() + ':' + e.lineno });
  });
  /* The start is confirmed only once the menu has its tiles in place. */
  (function confirmStart() {
    if (!token()) return;
    if (!(YM.state && YM.state.ready)) { setTimeout(confirmStart, 500); return; }
    ask('care-start-ok').then(function (r) { if (!r || !r.ok) setTimeout(confirmStart, 3000); });
  })();
})(window.YM);
