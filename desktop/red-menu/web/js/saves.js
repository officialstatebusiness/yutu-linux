/* Save-game copies: a list with dates, and going back to an earlier one. The work is done by
   lib/yutumenu/backup.py; this only shows sheets, so keys, game pad and mouse work as in every other sheet.
   Needs YM.menu.sheet(def) and YM.menu.back(). */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  function ask(op, args) {
    if (YM.api.mode() === 'demo') return Promise.resolve({ ok: false, error: 'The stand-in computer has no save folders. Run the menu’s own server to try this.' });
    return YM.api.act(op, args);
  }
  function note(words, warn) { return { type: 'note', text: words, warn: !!warn }; }
  function act(label, sub, run, danger) { return { type: 'action', label: label, sub: sub || '', run: run, danger: !!danger }; }
  /* Back out of this sheet when an answer comes, if it is still the one in front: Back may have been pressed while the
     computer was working, and a plain back() then closed the sheet under it as well. */
  function backFrom(sheet) { var L = YM.state && YM.state.layers; if (L && L[L.length - 1] === sheet) YM.menu.back(); }

  /* A sheet whose lines come from one question to the computer. */
  function loaded(id, title, op, draw) {
    var data = null, sheet;
    function load() {
      return ask(op, {}).then(function (res) { data = res; if (sheet) sheet.render(); });
    }
    sheet = YM.menu.sheet({ id: id, title: title, items: function (me) {
      if (!data) return [note('Looking…'), act('Back', '', function () { YM.menu.back(); })];
      if (!data.ok) return [note(data.error || 'That did not work.', true), act('Back', '', function () { YM.menu.back(); })];
      return draw(data, me, load);
    } });
    load();
    return load;
  }

  function open() {
    loaded('saves', 'Save copies', 'saves-list', function (data, me, reload) {
      var out = [];
      if (data.standin) out.push(note('Test stand: a made-up save folder. No real saves are touched.'));
      if (!data.folders.length) out.push(note('No save folders yet. Add one to keep dated copies of it.'));
      data.folders.forEach(function (f) {
        var n = f.backups.length;
        out.push(act(f.title, (f.listed ? '' : f.here ? 'Not on the list · ' : 'Folder not on this computer · ') +
          (n ? n + (n === 1 ? ' copy, ' : ' copies, newest ') + f.backups[0].when : 'No copies yet'), function () { openFolder(f.id, reload); }));
      });
      out.push(act('Add a save folder', 'Choose from the folders the menu found', function () { openAdd(reload); }));
      out.push(act('Back', '', function () { YM.menu.back(); }));
      return out;
    });
  }

  function openFolder(id, reloadParent) {
    var reload = loaded('saves-folder', 'Copies', 'saves-list', function (data, me) {
      var f = data.folders.filter(function (x) { return x.id === id; })[0];
      if (!f) return [note('That folder is not listed any more.'), act('Back', '', function () { YM.menu.back(); })];
      var out = [{ type: 'head', label: f.title }];
      if (f.listed) out.push(act('Copy now', 'Keeps the save as it is this minute', function () {
        ask('saves-backup', { folder: id }).then(function (res) { YM.menu.toast(res.words || res.error || 'Done.'); reload(); reloadParent(); });
      }));
      else if (f.here) out.push(act('Add to the list', 'Needed before going back to a copy', function () {
        ask('saves-add', { id: id }).then(function (res) { if (!res.ok) YM.menu.toast(res.error); reload(); reloadParent(); });
      }));
      else out.push(note('The folder is not here. Start the game once, then add its folder.'));
      f.backups.forEach(function (b) {
        var sub = b.why + (b.files ? ' · ' + b.files + (b.files === 1 ? ' file' : ' files') : '');
        out.push(f.listed ? act(b.when, sub, function () { confirmBack(f, b, function () { reload(); reloadParent(); }); }) : note(b.when + ' · ' + sub));
      });
      if (f.listed && !f.known) out.push(act('Take off the list', 'The folder and its copies stay', function () {
        ask('saves-forget', { id: id }).then(function () { backFrom(me); reloadParent(); });
      }));
      out.push(act('Back', '', function () { YM.menu.back(); }));
      return out;
    });
  }

  function confirmBack(folder, copy, done) {
    var busy = false;
    YM.menu.sheet({ id: 'saves-confirm', title: 'Go back?', items: function (me) {
      return [
        note(folder.title + ': go back to the save of ' + copy.when + '.'),
        note('Close the game first. Your save as it is now is copied before anything changes.'),
        act('Cancel', '', function () { if (!busy) YM.menu.back(); }),
        act(busy ? 'Working…' : 'Go back to this copy', '', function () {
          if (busy) return;
          busy = true; me.render();
          ask('saves-restore', { folder: folder.id, backup: copy.id, sure: true }).then(function (res) {
            YM.menu.toast(res.words || res.error || 'Done.'); backFrom(me); done();
          });
        }, true)
      ];
    } });
  }

  function openAdd(reloadParent) {
    loaded('saves-add', 'Add a save folder', 'saves-candidates', function (data, me) {
      var out = [];
      if (!data.folders.length) out.push(note('No other folders were found. A game may need to be started once first.'));
      data.folders.forEach(function (f) {
        out.push(act(f.title, '', function () {
          ask('saves-add', { id: f.id }).then(function (res) { YM.menu.toast(res.ok ? 'Added.' : res.error); backFrom(me); reloadParent(); });
        }));
      });
      out.push(act('Back', '', function () { YM.menu.back(); }));
      return out;
    });
  }

  YM.saves = { open: open };
})(window.YM);
