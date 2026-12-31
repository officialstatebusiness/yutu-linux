/* Folders the person makes (couch games, study, music). A folder is a panel in the home row; opening it lists its apps.
   An app put in a folder leaves the row and comes back when it is taken out. To put one in from the home screen:
   drag it onto the folder with the mouse, or with a hand (Pinch to drag on) pinch it, carry it there and let go.
   Moving: drag with the mouse; with a hand, hold a pinch to pick up and pinch again to set down; with keys or a pad,
   Space / the options button picks up, the arrows move, Enter sets down.
   Needs lock.js (the panel) and YM.menu.refresh from menu.js. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-folders-1', MAX = 12, FULL = 60;
  var NAMES = ['Couch games', 'Study', 'Music', 'Films', 'Family', 'Work'];

  /* ---------------- rules with no page in them (tests/people_test.js) ---------------- */
  function cleanName(n) { return String(n || '').replace(/\s+/g, ' ').trim().slice(0, 24); }
  function clean(list) {
    var seen = {}, names = {};
    return (Array.isArray(list) ? list : []).filter(function (f) {
      if (!f || typeof f.id !== 'string' || f.id.indexOf('folder:') !== 0 || names[f.id] || !cleanName(f.name)) return false;
      return (names[f.id] = true);
    }).slice(0, MAX).map(function (f) {
      var ids = (Array.isArray(f.ids) ? f.ids : []).filter(function (i) {
        if (typeof i !== 'string' || i.indexOf('folder:') === 0 || seen[i]) return false;     // no folder in a folder, one home per app
        return (seen[i] = true);
      }).slice(0, FULL);
      return { id: f.id, name: cleanName(f.name), ids: ids };
    });
  }
  function move(ids, id, to) {
    var out = ids.slice(), from = out.indexOf(id);
    if (from < 0) return out;
    out.splice(from, 1); out.splice(Math.max(0, Math.min(out.length, to)), 0, id);
    return out;
  }
  function put(list, fid, id) {               // into one folder, out of any other; false when it cannot go there
    var f = list.filter(function (x) { return x.id === fid; })[0];
    if (!f || id.indexOf('folder:') === 0 || (f.ids.indexOf(id) < 0 && f.ids.length >= FULL)) return false;
    list.forEach(function (x) { if (x !== f) x.ids = x.ids.filter(function (i) { return i !== id; }); });
    if (f.ids.indexOf(id) < 0) f.ids.push(id);
    return true;
  }

  var list = [];
  try { list = clean(JSON.parse(localStorage.getItem(KEY))); } catch (e) { list = []; }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(list)); } catch (e) { /* private window */ } }
  function get(fid) { return list.filter(function (f) { return f.id === fid; })[0]; }
  function item(f) {
    var n = f.ids.length;
    return { id: f.id, kind: 'folder', title: f.name, glyph: 'folder', info: 'Folder · ' + (n === 1 ? '1 app' : n + ' apps') };
  }
  function row() { return YM.state.rows[0]; }
  function known(id) { return YM.state.items[id]; }
  function refresh(focusId) {
    list.forEach(function (f) { var old = known(f.id); YM.state.items[f.id] = Object.assign(old || {}, item(f)); });
    if (YM.menu && YM.menu.refresh) YM.menu.refresh(focusId);
  }
  function say(words) { if (YM.menu && YM.menu.toast) YM.menu.toast(words); }

  var folders = YM.folders = {
    clean: clean, move: move, put: put,
    list: function () { return list; },
    /* menu.js calls this once, before it reads which panels stand in the row */
    seed: function (items) { list.forEach(function (f) { items[f.id] = item(f); }); },
    create: function (name) {
      name = cleanName(name);
      if (!name || list.length >= MAX) return null;
      var n = 1; while (get('folder:' + n)) n++;
      var f = { id: 'folder:' + n, name: name, ids: [] };
      list.push(f); save();
      YM.state.items[f.id] = item(f); row().ids.push(f.id); refresh(f.id);
      return f.id;
    },
    add: function (fid, id) {
      if (!put(list, fid, id)) return false;
      save();
      row().ids = row().ids.filter(function (i) { return i !== id; });
      refresh(fid); return true;
    },
    take: function (fid, id) {
      var f = get(fid); if (!f || f.ids.indexOf(id) < 0) return;
      f.ids = f.ids.filter(function (i) { return i !== id; }); save();
      var ids = row().ids;
      if (ids.indexOf(id) < 0 && known(id)) ids.splice(ids.indexOf(fid) < 0 ? ids.length : ids.indexOf(fid) + 1, 0, id);
      refresh(fid);
    },
    reorder: function (fid, id, to) { var f = get(fid); if (f) { f.ids = move(f.ids, id, to); save(); } },
    rename: function (fid, name) { var f = get(fid); name = cleanName(name); if (f && name) { f.name = name; save(); refresh(fid); } },
    remove: function (fid) {                      // its apps go back to the row, where the folder stood
      var f = get(fid); if (!f) return;
      var ids = row().ids, at = ids.indexOf(fid), back = f.ids.filter(function (i) { return known(i) && ids.indexOf(i) < 0; });
      if (at < 0) ids.push.apply(ids, back); else ids.splice.apply(ids, [at, 1].concat(back));
      list = list.filter(function (x) { return x !== f; }); save();
      delete YM.state.items[fid]; refresh();
    },
    open: open,
    manage: function () {
      YM.panel.open({ title: 'Folders', build: function (p) {
        p.text(list.length ? 'Open a folder to see and arrange it.' : 'Make a folder, then choose what goes in it.');
        var g = p.group('yp-grid');
        list.forEach(function (f) { p.button(g, f.name + ' (' + f.ids.length + ')', function () { YM.panel.close(p); open(f.id); }, 'yp-tile', f.id); });
        var line = p.group('yp-row');
        if (list.length < MAX) p.button(line, 'New folder', function () { naming(null, function (fid) { p.render(fid); }); });
        p.button(line, 'Close', function () { YM.panel.close(p); });
      } });
    },
    /* "Put in a folder", from a panel's options */
    pick: function (id) {
      YM.panel.open({ title: 'Put in a folder', build: function (p) {
        var g = p.group('yp-col');
        function into(fid) { YM.panel.close(p); if (folders.add(fid, id)) say('Moved into ' + get(fid).name + '.'); else say('That folder is full.'); }
        list.forEach(function (f) { p.button(g, f.name, function () { into(f.id); }, null, f.id); });
        if (list.length < MAX) p.button(g, 'New folder', function () { naming(null, into); });
        p.button(g, 'Cancel', function () { YM.panel.close(p); });
      } });
    }
  };

  function naming(fid, done) {
    YM.panel.open({ title: fid ? 'Rename folder' : 'New folder', build: function (p) {
      function take(name) {
        if (!cleanName(name)) return;
        YM.panel.close(p);
        if (fid) { folders.rename(fid, name); done(fid); } else done(folders.create(name));
      }
      p.text('Pick a name, or type one and press Enter.');
      var g = p.group('yp-row');
      NAMES.forEach(function (n) { p.button(g, n, function () { take(n); }); });
      var box = p.group('yp-row'), input = p.input(box, 'Name', 24, take);
      p.button(box, 'Use this name', function () { take(input.value); });
      p.button(p.group('yp-row'), 'Cancel', function () { YM.panel.close(p); });
    } });
  }

  function face(button, it) {
    var icon = document.createElement('span'); icon.className = 'yp-icon';
    if (it.icon) { var img = document.createElement('img'); img.alt = ''; img.draggable = false; img.src = it.icon; icon.appendChild(img); }
    else icon.innerHTML = YM.glyph(YM.glyphFor(it));
    button.insertBefore(icon, button.firstChild);
  }

  function choosing(fid, behind) {
    YM.panel.open({ title: 'Choose apps', build: function (p) {
      var f = get(fid);
      var all = Object.keys(YM.state.items).map(known).filter(function (it) { return it.kind === 'app' || it.kind === 'game'; });
      all.sort(function (a, b) { return a.title.localeCompare(b.title); });
      p.text('Press one to put it in ' + f.name + ' or take it out.');
      var g = p.group('yp-grid');
      all.forEach(function (it) {
        var inside = f.ids.indexOf(it.id) >= 0;
        face(p.button(g, it.title + (inside ? ' ✓' : ''), function () {
          if (inside) folders.take(fid, it.id); else if (!folders.add(fid, it.id)) say('That folder is full.');
          p.render();
        }, 'yp-tile' + (inside ? ' on' : ''), it.id), it);
      });
      p.button(p.group('yp-row'), 'Done', function () { YM.panel.close(p); });
    }, onClose: function () { behind.render(); } });
  }

  function open(fid) {
    if (!get(fid)) return;
    var carry = null, before = null, sure = false, skip = false;
    var p = YM.panel.open({ title: get(fid).name, cls: 'yp-folder', moves: true, build: function (p) {
      var f = get(fid), shown = f.ids.filter(known);
      p.head.textContent = f.name;
      p.text(carry ? 'Arrows move it, Enter sets it down. Or drop it where you want it.'
                   : shown.length ? 'Open one, or drag it to move it (keys: Space).' : 'This folder is empty. Choose what goes in it.', 'yp-note');
      var g = p.group('yp-grid');
      shown.forEach(function (id) {
        var it = known(id);
        var b = p.button(g, it.title, function () {
          if (skip) return;
          if (carry) { drop(id); return; }
          YM.panel.close(p); YM.menu.open(it);
        }, 'yp-tile' + (carry === id ? ' carried' : ''), id);
        face(b, it);
        b.setAttribute('data-drop', id);
        b.addEventListener('contextmenu', function (e) { e.preventDefault(); e.stopPropagation(); if (carry) drop(id); else lift(id); });
        b.addEventListener('yutu-hand', function (e) { if (e.detail.long && !carry) { e.preventDefault(); lift(id); } });
        b.addEventListener('pointerdown', function (e) { if (e.pointerType === 'mouse' && e.button === 0 && !carry) dragging(e, id); });
      });
      var line = p.group('yp-row');
      if (carry) p.button(line, 'Take out of the folder', function () { drop('out'); }, 'yp-btn yp-out').setAttribute('data-drop', 'out');
      p.button(line, 'Choose apps', function () { carry = null; choosing(fid, p); });
      p.button(line, 'Rename', function () { carry = null; naming(fid, function () { p.render(); }); });
      p.button(line, sure ? 'Press again to delete' : 'Delete folder', function () {
        if (!sure) { sure = true; p.render('delete'); return; }
        YM.panel.close(p); folders.remove(fid); say('The folder is gone. Its apps are back on the home screen.');
      }, null, 'delete');
      p.button(line, 'Close', function () { YM.panel.close(p); });
    }, act: function (a) {
      var f = get(fid);
      if (a === 'options') {
        if (carry) drop(carry); else if (p.at && f.ids.indexOf(p.at.getAttribute('data-k')) >= 0) lift(p.at.getAttribute('data-k'));
        return true;
      }
      if (!carry) return false;
      if (a === 'ok') drop(carry);
      else if (a === 'back' || a === 'menu') { f.ids = before; carry = null; save(); p.render(); }
      else if (a === 'left' || a === 'right' || a === 'up' || a === 'down') {
        var tiles = p.el.querySelectorAll('.yp-tile'), across = 0;
        while (across < tiles.length && tiles[across].offsetTop === tiles[0].offsetTop) across++;
        var by = { left: -1, right: 1, up: -across, down: across }[a];
        folders.reorder(fid, carry, f.ids.indexOf(carry) + by); p.render(carry);
      }
      return true;
    }, key: function (ev) {
      var id = p.at && p.at.getAttribute('data-k');
      if (ev.key === 'Delete' && get(fid).ids.indexOf(id) >= 0) { carry = null; folders.take(fid, id); p.render(); return true; }
      return false;
    }, onClose: function () { carry = null; } });

    function lift(id) { carry = id; before = get(fid).ids.slice(); sure = false; p.render(id); }
    function drop(where) {
      var id = carry; if (!id) return;
      carry = null;
      if (where === 'out') { folders.take(fid, id); p.render(); return; }
      var to = get(fid).ids.indexOf(where);
      if (where !== id && to >= 0) folders.reorder(fid, id, to);
      p.render(id);
    }
    function dragging(start, id) {
      var moved = false;
      function at(e) { var n = document.elementFromPoint(e.clientX, e.clientY); n = n && n.closest('[data-drop]'); return n ? n.getAttribute('data-drop') : null; }
      function mv(e) { if (!moved && Math.hypot(e.clientX - start.clientX, e.clientY - start.clientY) > 10) { moved = true; lift(id); } }
      function end(e) {
        removeEventListener('pointermove', mv); removeEventListener('pointerup', end); removeEventListener('pointercancel', end);
        if (!moved) return;
        skip = true; setTimeout(function () { skip = false; }, 0);       // the click that follows a drag is not a press
        drop(e.type === 'pointerup' && at(e) || id);
      }
      addEventListener('pointermove', mv); addEventListener('pointerup', end); addEventListener('pointercancel', end);
    }
  }

  if (typeof document === 'undefined') return;

  /* On the home screen: drag a game or an app with the mouse onto a folder. */
  var drag = null, swallow = false;
  function tileAt(node) {
    node = node && node.closest && node.closest('.tile');
    var S = YM.state;
    return node && S && S.ready ? S.rows[0].tiles.filter(function (t) { return t.el === node; })[0] : null;
  }
  addEventListener('pointerdown', function (e) {
    var t = e.pointerType === 'mouse' && e.button === 0 && !YM.panel.busy() && YM.state && !YM.state.layers.length && YM.menu && YM.menu.refresh && list.length ? tileAt(e.target) : null;
    drag = t && (t.item.kind === 'app' || t.item.kind === 'game') ? { item: t.item, x: e.clientX, y: e.clientY, ghost: null } : null;
  }, true);
  /* while carrying, the row must not slide after the pointer, so the panels hear nothing */
  addEventListener('pointerenter', function (e) { if (drag && drag.ghost) e.stopPropagation(); }, true);
  addEventListener('pointermove', function (e) {
    if (!drag) return;
    if (!(e.buttons & 1)) { finish(); return; }
    if (!drag.ghost) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 14) return;
      drag.ghost = document.createElement('div'); drag.ghost.className = 'yp-ghost'; drag.ghost.textContent = drag.item.title + ' → drop on a folder';
      document.body.appendChild(drag.ghost);
    }
    e.stopPropagation();
    drag.ghost.style.left = e.clientX + 'px'; drag.ghost.style.top = e.clientY + 'px';
  }, true);
  function finish() { if (drag && drag.ghost) drag.ghost.remove(); drag = null; }
  addEventListener('pointerup', function (e) {
    if (drag && drag.ghost) {
      var t = tileAt(document.elementFromPoint(e.clientX, e.clientY)), id = drag.item.id, name = drag.item.title;
      swallow = true; setTimeout(function () { swallow = false; }, 0);
      if (t && t.item.kind === 'folder' && folders.add(t.item.id, id)) say(name + ' moved into ' + t.item.title + '.');
    }
    finish();
  }, true);
  addEventListener('pointercancel', finish, true);
  addEventListener('click', function (e) { if (swallow) { swallow = false; e.stopPropagation(); e.preventDefault(); } }, true);

  /* With a hand (Pinch to drag, senses.js): a game or an app let go over a folder goes into it, as with the mouse.
     Heard on the way down, so the row's own "move it beside this panel" (menu.js) never sees it. A folder carried
     onto a folder, or anything onto a panel that is not a folder, still just moves along the row. */
  addEventListener('yutu-drop', function (e) {
    var t = tileAt(e.target), id = e.detail && e.detail.id, it = typeof id === 'string' && YM.state && YM.state.items[id];
    if (!t || t.item.kind !== 'folder' || !it || (it.kind !== 'app' && it.kind !== 'game')) return;
    e.stopPropagation();
    if (folders.add(t.item.id, id)) say(it.title + ' moved into ' + t.item.title + '.');
    else say(t.item.title + ' is full.');
  }, true);
})(window.YM);
