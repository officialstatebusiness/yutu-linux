/* The memory stick: copy the menu's settings and save copies to a removable drive, and bring them back.
   The computer lists the drives; the page only ever sends a drive's id. Needs YM.menu.sheet(def) and YM.menu.back(). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  /* What the page itself keeps (the server accepts only these names). */
  var KEYS = ['yutu-menu-studio-1', 'yutu-menu-extras-1', 'yutu-menu-recent', 'yutu-menu-season-1', 'yutu-menu-folders-1', 'yutu-menu-notes-1'];

  function pageValues() {
    var out = {};
    KEYS.forEach(function (k) { try { var v = localStorage.getItem(k); if (v) out[k] = v; } catch (e) { /* private window */ } });
    return out;
  }
  function ask(op, args) {
    if (YM.api.mode() === 'demo') return Promise.resolve({ ok: false, error: 'The stand-in computer has no drives. Run the menu’s own server to try this.' });
    return YM.api.act(op, args);
  }
  function note(words, warn) { return { type: 'note', text: words, warn: !!warn }; }
  function act(label, sub, run, danger) { return { type: 'action', label: label, sub: sub || '', run: run, danger: !!danger }; }
  function back() { return act('Back', '', function () { YM.menu.back(); }); }
  function size(n) { return n ? (n / 1e9 >= 1 ? Math.round(n / 1e9) + ' GB' : Math.round(n / 1e6) + ' MB') : ''; }

  function open() {
    var data = null, sheet;
    function load() {
      data = null; if (sheet) sheet.render();
      ask('stick-drives', {}).then(function (res) { data = res; sheet.render(); });
    }
    sheet = YM.menu.sheet({ id: 'stick', title: 'Memory stick', items: function () {
      if (!data) return [note('Looking for drives…'), back()];
      if (!data.ok) return [note(data.error || 'That did not work.', true), back()];
      var out = [];
      if (data.standin) out.push(note('Test stand: a folder stands in for the stick. No real drive is touched.'));
      if (!data.drives.length) out.push(note('No memory stick found. Plug one in and open it once on the desktop.'));
      data.drives.forEach(function (d) {
        out.push(act(d.name, [size(d.size), d.readonly ? 'Cannot be written to' : ''].filter(Boolean).join(' · '), function () { openDrive(d); }));
      });
      out.push(act('Look again', '', load));
      out.push(back());
      return out;
    } });
    load();
  }

  function openDrive(drive) {
    var busy = '';
    YM.menu.sheet({ id: 'stick-drive', title: 'Copy or bring back', items: function (me) {
      function copy(saves) {
        return function () {
          if (busy) return;
          busy = 'Copying. Leave the drive in…'; me.render();
          ask('stick-export', { drive: drive.id, saves: saves, page: pageValues() }).then(function (res) {
            busy = ''; me.render(); YM.menu.toast(res.words || res.error || 'Done.');
          });
        };
      }
      var out = [{ type: 'head', label: drive.name }];
      if (busy) out.push(note(busy));
      if (!drive.readonly) {
        out.push(act('Copy settings to the stick', '', copy(false)));
        out.push(act('Copy settings and save copies', 'Your saves as they are now, and every dated copy', copy(true)));
      }
      out.push(act('Bring back from the stick', 'Shows what will change first', function () { if (!busy) openLook(drive); }));
      out.push(back());
      return out;
    } });
  }

  function openLook(drive) {
    var found = null, busy = false, sheet;
    sheet = YM.menu.sheet({ id: 'stick-look', title: 'What will change', items: function (me) {
      if (!found) return [note('Reading the drive…'), back()];
      if (!found.ok) return [note(found.error || 'That did not work.', true), back()];
      var out = [note('Copy made ' + found.made + '.')];
      if (!found.changes.length) return out.concat(note('Nothing is different. There is nothing to bring back.'), back());
      found.changes.forEach(function (c) { out.push(note(c)); });
      out.push(note('What these replace is kept on this computer. The menu then reloads.'));
      out.push(act('Cancel', '', function () { if (!busy) YM.menu.back(); }));
      out.push(act(busy ? 'Working…' : 'Bring these back', '', function () {
        if (busy) return;
        busy = true; me.render();
        ask('stick-import', { drive: drive.id, mark: found.mark, sure: true, page: pageValues() }).then(function (res) {
          YM.menu.toast(res.words || res.error || 'Done.');
          if (!res.ok) { YM.menu.back(); return; }
          Object.keys(res.page || {}).forEach(function (k) {
            if (KEYS.indexOf(k) >= 0) try { localStorage.setItem(k, res.page[k]); } catch (e) { /* private window */ }
          });
          location.reload();          /* at once, before anything saves the old settings over the new */
        });
      }));
      return out;
    } });
    ask('stick-look', { drive: drive.id, page: pageValues() }).then(function (res) { found = res; sheet.render(); });
  }

  YM.stick = { open: open };
})(window.YM);
