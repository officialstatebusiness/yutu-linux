/* A note for each game: where you got to and what to do next. Edited from the game's options, shown small under
   its name, in its short menu and on the "Starting" card. Kept in this browser ('yutu-menu-notes-1'). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-notes-1', LONGEST = 140, MOST = 200, ROOM = 18000;      /* ROOM: a backup takes 20000 */

  /* ---- rules with no page in them (tests/notes_test.js) ---- */
  function trim(text) { return String(text || '').replace(/\s+/g, ' ').trim().slice(0, LONGEST); }
  function clean(x) {
    var out = {};
    if (!x || typeof x !== 'object') return out;
    Object.keys(x).forEach(function (id) {
      var v = x[id]; if (!v || typeof v !== 'object') return;
      var note = { w: trim(v.w), n: trim(v.n), at: Number(v.at) || 0 };
      if (note.w || note.n) out[id] = note;
    });
    return out;
  }
  function put(all, id, where, next, now) {                    /* returns a new list; the oldest go when it is full */
    var out = clean(all);
    delete out[id];
    var note = { w: trim(where), n: trim(next), at: now };
    if (note.w || note.n) out[id] = note;
    var ids = Object.keys(out).sort(function (a, b) { return out[a].at - out[b].at; });
    while (ids.length > 1 && (ids.length > MOST || JSON.stringify(out).length > ROOM)) delete out[ids.shift()];
    return out;
  }
  function words(note) {
    if (!note) return '';
    return [note.w ? 'Got to: ' + note.w : '', note.n ? 'Next: ' + note.n : ''].filter(Boolean).join(' · ');
  }

  function load() { try { return clean(JSON.parse(localStorage.getItem(KEY))); } catch (e) { return {}; } }
  function save(all) { try { localStorage.setItem(KEY, JSON.stringify(all)); return true; } catch (e) { return false; } }

  var shown = null;      /* the item under the title now */
  var N = YM.notes = {
    key: KEY, clean: clean, put: put, words: words,
    get: function (id) { return load()[id] || null; },
    line: function (id) { return words(load()[id]); },
    set: function (id, where, next) { return save(put(load(), id, where, next, Date.now())); }
  };
  if (typeof document === 'undefined') return;

  N.show = function (item) {
    var block = document.getElementById('titleblock'); if (!block) return;
    var p = document.getElementById('gamenote');
    if (!p) { p = document.createElement('p'); p.id = 'gamenote'; block.appendChild(p); }
    shown = item;
    var line = item && item.kind === 'game' ? N.line(item.id) : '';
    p.textContent = line; p.hidden = !line;
  };
  /* the line for the game's options sheet */
  N.row = function (item) {
    var has = N.line(item.id);
    return { type: 'action', icon: YM.glyph('text'), label: 'My notes', sub: has || 'Where you got to, what to do next', run: function () { YM.menu.back(); N.edit(item); } };
  };
  N.edit = function (item) {
    var was = N.get(item.id) || {}, draft = { w: was.w || '', n: was.n || '' }, problem = '';
    YM.panel.open({ title: 'Notes: ' + item.title, cls: 'nt', build: function (p) {
      var boxes = {};
      function field(k, label, enter) {
        p.text(label);
        var i = p.input(p.group('yp-row'), label, LONGEST, enter);
        i.value = draft[k]; i.addEventListener('input', function () { draft[k] = i.value; });
        boxes[k] = i;
      }
      function keep(where, next) {
        if (!N.set(item.id, where, next)) { problem = 'There is no room to keep this note.'; p.render(); return; }
        YM.panel.close(p); N.show(shown);
      }
      field('w', 'Where you got to', function () { boxes.n.focus(); });
      field('n', 'What to do next', function () { keep(draft.w, draft.n); });
      if (problem) p.text(problem, 'yp-note');
      var row = p.group('yp-row');
      p.button(row, 'Save', function () { keep(draft.w, draft.n); });
      if (was.w || was.n) p.button(row, 'Clear', function () { keep('', ''); });
      p.button(row, 'Cancel', function () { YM.panel.close(p); });
    } });
  };
})(window.YM);
