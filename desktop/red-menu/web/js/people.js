/* Players: each person has their own favourites (the row, recently played, folders), colours (look, Look studio) and
   pointer settings (hand, head and eye choices and what was learned about them).
   The one playing now uses the menu's ordinary saved places; the others are put away in one list. Changing player
   swaps them over and reloads the page, so every part of the menu reads the new ones.
   Guest mode puts a copy of everything the menu keeps aside, hides folders and recent play, and puts the copy back
   when the guest leaves, or at the next start if the window was closed on a guest.
   Needs lock.js (the panel). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-people-1', MAX = 6;
  /* browser-storage keys that belong to a person; 'yutu-menu-timing' stays, it describes the computer */
  var OWN = ['yutu-menu-extras-1', 'yutu-menu-recent', 'yutu-menu-studio-1', 'yutu-menu-look-1', 'yutu-menu-hand-1',
             'yutu-menu-big-reach', 'yutu-menu-camera-rest', 'yutu-menu-camera-60', 'yutu-menu-use-timed', 'yutu-menu-folders-1', 'yutu-menu-play-1', 'yutu-menu-notes-1'];
  var NAMES = ['Player 2', 'Mum', 'Dad', 'Big kid', 'Little one'];
  var GUEST = 'yutu-menu-guest-1', SESSION = 'yutu-menu-guest-on', LOCK = 'yutu-menu-lock-1';
  /* not part of the guest's copy: the marker itself, the computer's timing, and the test stand-in's prefs (saved through api) */
  var NOT_KEPT = [GUEST, 'yutu-menu-timing', 'yutu-menu-prefs-3', 'yutu-sleep'];
  var HIDDEN = ['yutu-menu-folders-1', 'yutu-menu-recent', 'yutu-menu-play-1', 'yutu-menu-notes-1'];

  /* ---------------- rules with no page in them (tests/people_test.js) ---------------- */
  function capture(store) {
    var out = {};
    OWN.forEach(function (k) { var v = store.getItem(k); if (v != null) out[k] = v; });
    return out;
  }
  function restore(store, kept) {             // what the new player never had is removed, not inherited
    OWN.forEach(function (k) { if (kept && typeof kept[k] === 'string') store.setItem(k, kept[k]); else store.removeItem(k); });
  }
  function cleanName(n) { return String(n || '').replace(/\s+/g, ' ').trim().slice(0, 20); }
  function clean(x) {
    var list = (x && Array.isArray(x.list) ? x.list : []).filter(function (p) { return p && typeof p.id === 'string' && cleanName(p.name); }).slice(0, MAX)
      .map(function (p) { return { id: p.id, name: cleanName(p.name), keys: p.keys || {}, prefs: p.prefs || null }; });
    if (!list.length) list = [{ id: 'p1', name: 'Player 1', keys: {}, prefs: null }];
    var current = list.some(function (p) { return p.id === x.current; }) ? x.current : list[0].id;
    return { current: current, list: list };
  }
  function freshId(list) { var n = 1; while (list.some(function (p) { return p.id === 'p' + n; })) n++; return 'p' + n; }

  function menuKeys(store) {
    var out = [];
    for (var i = 0; i < store.length; i++) { var k = store.key(i); if (k.indexOf('yutu-menu-') === 0 && NOT_KEPT.indexOf(k) < 0) out.push(k); }
    return out;
  }
  function takeAll(store) { var out = {}; menuKeys(store).forEach(function (k) { out[k] = store.getItem(k); }); return out; }
  function putAll(store, kept) {              // exactly as before: what the guest added goes too
    menuKeys(store).forEach(function (k) { if (typeof kept[k] !== 'string') store.removeItem(k); });
    Object.keys(kept).forEach(function (k) { store.setItem(k, kept[k]); });
  }
  function guestPrefs(prefs) {                // the owner's home row without the folders
    var out = JSON.parse(JSON.stringify(prefs));
    out.rows.play = out.rows.play.filter(function (id) { return id.indexOf('folder:') !== 0; });
    out.pos = [0, 0];
    return out;
  }
  function marker() {
    try { var m = JSON.parse(localStorage.getItem(GUEST)); return m && m.keys && m.prefs ? m : null; } catch (e) { return null; }
  }
  function inSession() { try { return sessionStorage.getItem(SESSION) === '1'; } catch (e) { return false; } }
  function session(on) { try { if (on) sessionStorage.setItem(SESSION, '1'); else sessionStorage.removeItem(SESSION); } catch (e) { /* checked by inSession */ } }

  function load() { var x; try { x = JSON.parse(localStorage.getItem(KEY)); } catch (e) { x = null; } return clean(x || {}); }
  function save(data) { try { localStorage.setItem(KEY, JSON.stringify(data)); return true; } catch (e) { return false; } }
  function find(data, id) { return data.list.filter(function (p) { return p.id === id; })[0]; }
  function snapshot(S) {
    var row = S.rows[0];
    return { settings: Object.assign({}, S.settings), rows: { play: row.ids.slice(), apps: [] }, pos: [row.pos, 0], row: 0 };
  }

  var people = YM.people = {
    own: OWN, capture: capture, restore: restore, clean: clean,
    current: function () { var d = load(); return find(d, d.current); },
    switching: false,
    takeAll: takeAll, putAll: putAll, guestPrefs: guestPrefs,
    guest: function () { return !!marker(); },
    enterGuest: function (failed) {
      var S = YM.state;
      if (people.switching || !S || !S.ready || marker()) return;
      var prefs = snapshot(S);
      session(true);
      try { if (!inSession()) throw new Error('no session'); localStorage.setItem(GUEST, JSON.stringify({ keys: takeAll(localStorage), prefs: prefs })); }
      catch (e) { session(false); failed('Your settings could not be put aside, so guest mode was not started.'); return; }
      people.switching = true; S.ready = false;
      setTimeout(function () {
        YM.api.savePrefs(guestPrefs(prefs)).then(function (res) {
          if (!res || res.ok === false) throw new Error('not saved');
          HIDDEN.forEach(function (k) { localStorage.removeItem(k); });
          if (YM.lock) YM.lock.lockNow();
          location.reload();
        }).catch(function () {
          localStorage.removeItem(GUEST); session(false); S.ready = true; people.switching = false;
          failed('Guest mode did not start. Nothing was changed.');
        });
      }, 700);
    },
    /* asks for the code every time if the lock was on when the guest came in */
    leaveGuest: function (failed) {
      var m = marker(); if (!m || people.switching) return;
      function go() {
        var S = YM.state;
        if (people.switching || !S || !S.ready) return;
        people.switching = true; S.ready = false;
        setTimeout(function () {
          YM.api.savePrefs(m.prefs).then(function (res) {
            if (!res || res.ok === false) throw new Error('not saved');
            putAll(localStorage, m.keys); localStorage.removeItem(GUEST); session(false);
            location.reload();
          }).catch(function () {
            S.ready = true; people.switching = false;
            failed('Your settings could not be put back yet. Try again.');
          });
        }, 700);
      }
      if (YM.lock && m.keys[LOCK]) {
        if (!YM.lock.isSet()) localStorage.setItem(LOCK, m.keys[LOCK]);
        YM.lock.lockNow();
        if (YM.lock.stop(go)) return;
      }
      go();
    },
    switchTo: function (id, failed) {
      var S = YM.state, data = load(), from = find(data, data.current), to = find(data, id);
      if (people.switching || marker() || !S || !S.ready || !to || to === from) return;
      from.prefs = snapshot(S); from.keys = capture(localStorage);
      if (!save(data)) { failed('There is no room to save this player, so nothing was changed.'); return; }
      people.switching = true; S.ready = false;                          // the menu stops saving
      setTimeout(function () {                                           // let a save that was already waiting go first
        YM.api.savePrefs(to.prefs || from.prefs).then(function (res) {
          if (!res || res.ok === false) throw new Error('not saved');
          restore(localStorage, to.keys);
          data.current = to.id; save(data);
          location.reload();
        }).catch(function () {
          restore(localStorage, from.keys); S.ready = true; people.switching = false;
          failed('The change of player did not work. Nothing was changed.');
        });
      }, 700);
    },
    /* a new player starts as a copy of how things are now, and then makes it their own */
    add: function (name) {
      var S = YM.state, data = load(); name = cleanName(name);
      if (!name || data.list.length >= MAX || !S || !S.ready) return null;
      var p = { id: freshId(data.list), name: name, keys: capture(localStorage), prefs: snapshot(S) };
      data.list.push(p); return save(data) ? p.id : null;
    },
    rename: function (id, name) { var d = load(), p = find(d, id); name = cleanName(name); if (p && name) { p.name = name; save(d); } },
    remove: function (id) {
      var d = load(); if (id === d.current || !find(d, id)) return;
      d.list = d.list.filter(function (p) { return p.id !== id; }); save(d);
    },
    show: function () {
      var message = '';
      function fail(p) { return function (words) { message = words; p.render(); }; }
      var main = YM.panel.open({ title: 'Players', build: function (p) {
        if (marker()) {
          p.text('Guest mode. Folders are hidden, and what you change in the menu is not kept after you leave.');
          p.text('Games may still write their own saves. Wi-Fi, sound, brightness and other computer settings stay as you leave them.', 'yp-note');
          if (message) p.text(message, 'yp-note');
          var r = p.group('yp-row');
          p.button(r, 'Leave guest mode', function () { people.leaveGuest(fail(p)); });
          if (YM.padtest) p.button(r, 'Two players', function () { YM.padtest.twoPlayers(); });
          p.button(r, 'Close', function () { YM.panel.close(p); });
          return;
        }
        var data = load();
        p.text('Each player keeps their own favourites, folders, colours and pointer settings.');
        if (message) p.text(message, 'yp-note');
        var g = p.group('yp-grid');
        data.list.forEach(function (person) {
          var on = person.id === data.current;
          p.button(g, person.name + (on ? ' ✓' : ''), function () {
            if (on || people.switching) return;
            message = 'Changing to ' + person.name + '…'; p.render();
            people.switchTo(person.id, function (words) { message = words; p.render(); });
          }, 'yp-tile' + (on ? ' on' : ''), person.id);
        });
        var row = p.group('yp-row');
        if (data.list.length < MAX) p.button(row, 'New player', function () { guarded(function () { edit(main, null); }); });
        p.button(row, 'Change or remove', function () { guarded(function () { manage(main); }); });
        if (YM.padtest) p.button(row, 'Two players', function () { YM.padtest.twoPlayers(); });
        p.button(row, 'Guest mode', function () { people.enterGuest(fail(p)); });
        p.button(row, 'Close', function () { YM.panel.close(p); });
        p.text('Guest mode hides folders and keeps nothing the guest changes in the menu. Games may still write their own saves.', 'yp-note');
      }, act: function () { return people.switching; } });
    }
  };

  /* The menu was started again while a guest was in: give the owner everything back. A window that only closed for a
     game comes back still in guest mode. */
  if (typeof document !== 'undefined') {
    var left = marker(), meta = document.querySelector('meta[name="yutu-first"]');
    if (left && meta && meta.getAttribute('content') === '1') {
      session(false);
      putAll(localStorage, left.keys);
      var init = YM.api.init;
      YM.api.init = function () {          // the menu waits here until the owner's prefs are saved, then loads afresh
        return init.call(YM.api).then(function () { return YM.api.savePrefs(left.prefs); }).then(function (res) {
          if (!res || res.ok === false || YM.api.mode() === 'demo') return init.call(YM.api);   // the marker stays: tried again next start
          putAll(localStorage, left.keys); localStorage.removeItem(GUEST);
          location.reload();
          return new Promise(function () {});
        });
      };
    } else if (left) {
      var badge = function () {
        var b = document.createElement('button'); b.type = 'button'; b.id = 'guestbadge'; b.textContent = 'Guest mode · leave';
        b.addEventListener('click', function () { if (!YM.panel.busy()) people.show(); });
        document.body.appendChild(b);
      };
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', badge); else badge();
    }
  }

  function guarded(run) { if (!(YM.lock && YM.lock.stop(run))) run(); }

  function edit(behind, id) {
    YM.panel.open({ title: id ? 'Rename player' : 'New player', build: function (p) {
      var data = load(), used = data.list.map(function (x) { return x.name; });
      function take(name) {
        if (!cleanName(name)) return;
        if (id) people.rename(id, name); else people.add(name);
        YM.panel.close(p); behind.render();
      }
      p.text('Pick a name, or type one and press Enter.');
      var g = p.group('yp-row');
      NAMES.filter(function (n) { return used.indexOf(n) < 0; }).forEach(function (n) { p.button(g, n, function () { take(n); }); });
      var box = p.group('yp-row'), input = p.input(box, 'Name', 20, take);
      p.button(box, 'Use this name', function () { take(input.value); });
      p.button(p.group('yp-row'), 'Cancel', function () { YM.panel.close(p); });
    } });
  }

  function manage(behind) {
    var sure = '';
    YM.panel.open({ title: 'Change or remove', build: function (p) {
      var data = load();
      data.list.forEach(function (person) {
        var g = p.group('yp-line'), name = document.createElement('span'); name.textContent = person.name; g.appendChild(name);
        p.button(g, 'Rename', function () { edit(p, person.id); }, null, 'n' + person.id);
        if (person.id === data.current) return;
        p.button(g, sure === person.id ? 'Press again to remove' : 'Remove', function () {
          if (sure !== person.id) { sure = person.id; p.render(); return; }
          sure = ''; people.remove(person.id); p.render();
        }, null, 'x' + person.id);
      });
      p.button(p.group('yp-row'), 'Done', function () { YM.panel.close(p); });
    }, onClose: function () { behind.render(); } });
  }
})(window.YM);
