/* More for the one search box: settings (lines of the Menu, Appearance and Quick settings sheets), files in the
   person's own folders (the computer's server does that, lib/yutumenu/find.py) and speaking the words.
   menu.js hands its Search to attach() and its results to merge().

   Speaking uses the same speech library and model as Kristal, on this computer only (web/vendor/). Without a word
   list the small model writes down ordinary English; unusual game names may come out wrong, so what was heard is
   also matched against the names by sound-alike spelling. The microphone is held for one sentence, then released. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  /* [sheet, label exactly as the sheet writes it, other words people use] */
  var SETTINGS = [
    ['menu', 'Link a tile', 'add tile window'], ['menu', 'Go to desktop', 'leave'], ['menu', 'Folders', ''],
    ['menu', 'Players', 'users people profile'], ['menu', 'Grown-up lock', 'parent child code pin'],
    ['menu', 'Save copies', 'backup saves'], ['menu', 'Memory stick', 'usb copy'], ['menu', 'Surprise me', 'random shelf'],
    ['menu', 'Downloads and updates', 'upgrade'], ['menu', 'Something is wrong', 'help fix problem report'],
    ['menu', 'Sleep', 'suspend'], ['menu', 'Restart', 'reboot'], ['menu', 'Shut down', 'power off'],
    ['appearance', 'Look studio', 'colours colors theme style 3d 2d background'], ['appearance', 'Menu style', 'office desktop'],
    ['appearance', 'Look', 'theme'], ['appearance', 'Tile finish', 'material'], ['appearance', 'Chinese captions', 'language lunar'],
    ['appearance', 'Animated background', 'video wallpaper motion'], ['appearance', 'Sounds', 'mute clicks'],
    ['appearance', 'Hand gestures', 'camera'], ['appearance', 'Look to point', 'head eyes gaze'],
    ['appearance', 'Camera tracking screen', 'calibrate'], ['appearance', 'Kristal voice', 'microphone speech crystal'],
    ['appearance', 'Seasonal looks', 'holiday'], ['appearance', 'On-screen arrows', 'touch pad'],
    ['appearance', 'Hands and voice guide', 'help gestures words'], ['appearance', 'Large text', 'big font accessibility'],
    ['appearance', 'High contrast', 'accessibility'], ['appearance', 'One-handed', 'accessibility'], ['appearance', 'Seated', 'accessibility'],
    ['appearance', 'Sound captions', 'subtitles accessibility'],
    ['quick', 'Wi-Fi', 'wifi network internet wireless'], ['quick', 'Bluetooth', 'headset controller'], ['quick', 'Sound', 'volume mute audio'],
    ['quick', 'Brightness', 'screen dim'], ['quick', 'Power mode', 'battery performance quiet fast'], ['quick', 'Game mode', 'performance']
  ];
  var SHEET_WORDS = { menu: 'Menu', appearance: 'Appearance', quick: 'Quick settings' };
  var LISTEN_MS = 10000, LOAD_MS = 30000, ASK_MS = 250;

  /* ---- rules with no page in them (tests/notes_test.js) ---- */
  function matchSettings(q) {
    var words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length || words.join('').length < 2) return [];
    return SETTINGS.map(function (s) {
      var name = s[1].toLowerCase(), all = (name + ' ' + s[2]).split(/[\s-]+/);
      var inName = words.every(function (w) { return name.indexOf(w) >= 0; });
      var hit = inName || words.every(function (w) { return all.some(function (a) { return a.indexOf(w) === 0; }); });
      return hit ? { where: s[0], label: s[1], score: name.indexOf(words[0]) === 0 ? 3 : inName ? 2 : 1 } : null;
    }).filter(Boolean).sort(function (a, b) { return b.score - a.score; }).slice(0, 6);
  }
  /* "Crystal, search for tea notes" -> "tea notes" */
  function cleanHeard(text) {
    var t = String(text || '').toLowerCase().replace(/\[unk\]/g, ' ').replace(/\s+/g, ' ').trim();
    t = t.replace(/^(hey |ok |okay )?(crystal|kristal|krystal) /, '');
    return t.replace(/^(please )?(search for|search|find me|find|look for|open) /, '').trim().slice(0, 80);
  }

  var ear = null;       /* the one dictation that is running */
  var F = YM.finder = { settings: SETTINGS, matchSettings: matchSettings, cleanHeard: cleanHeard, listening: function () { return !!ear; } };
  if (typeof document === 'undefined') return;

  function items() { var all = (YM.state && YM.state.items) || {}; return Object.keys(all).map(function (id) { return all[id]; }); }
  function toast(words) { if (YM.menu && YM.menu.toast) YM.menu.toast(words); }
  /* With voice commands on, dictated words would also be obeyed as commands unless senses.js stands aside (yields). */
  function canSpeak() {
    if (YM.state.settings.voice && !(YM.senses && YM.senses.yields)) return false;
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.AudioContext);
  }
  function open(search) { return search.el.isConnected && !search.el.classList.contains('closing'); }

  /* ---------------- settings ---------------- */
  function openSetting(where, label) {
    var sheet = YM.menu.choose(where);
    if (!sheet || !sheet.def || sheet.def.id !== where) return;            /* the grown-up lock came up instead */
    for (var i = 0; i < sheet.items.length; i++) {
      var it = sheet.items[i];
      if (it.label !== label || it.type === 'head' || it.type === 'note') continue;
      sheet.setFocus(i);
      if (where === 'menu') sheet.key('ok');                              /* the Menu's lines only open things; Power still asks */
      return;
    }
    toast('“' + label + '” is not on this computer.');
  }
  function settingEntry(s) {
    return { kind: 'setting', title: s.label, tag: SHEET_WORDS[s.where], glyph: 'gear', find: function () { openSetting(s.where, s.label); } };
  }

  /* ---------------- files ---------------- */
  var DEMO_FILES = [['Tea notes.txt', 'Documents', 'Document'], ['Moon over the river.png', 'Pictures', 'Picture'], ['Rain on bamboo.ogg', 'Music', 'Music']];
  var GLYPH_OF = { Document: 'text', Picture: 'image', Music: 'music', Video: 'film' };
  function ask(q) {
    if (YM.people && YM.people.guest()) return Promise.resolve({ files: [] });    // a guest never sees the owner's files
    if (YM.api.mode() === 'demo') {
      var words = q.split(/\s+/);
      return Promise.resolve({ files: DEMO_FILES.filter(function (f) { return words.every(function (w) { return f[0].toLowerCase().indexOf(w) >= 0; }); })
        .map(function (f) { return { id: 'file:demo', name: f[0], where: f[1], kind: f[2] }; }) });
    }
    var meta = document.querySelector('meta[name="yutu-token"]');
    return fetch('/api/find?q=' + encodeURIComponent(q), { headers: { 'X-Yutu-Token': meta ? meta.getAttribute('content') : '' }, cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  }
  function fileEntry(f) {
    return { kind: 'file', title: f.name, tag: f.where, glyph: GLYPH_OF[f.kind] || 'text', find: function () {
      if (YM.api.mode() === 'demo') { toast('Test menu: ' + f.name + ' would open now.'); return; }
      YM.api.act('file-open', { id: f.id }).then(function (res) {
        if (!res.ok) toast(res.error || 'That file could not be opened.');
        else toast(res.simulated ? 'Test menu: ' + f.name + ' would open now.' : 'Opening ' + f.name);
      });
    } };
  }

  /* ---------------- what menu.js calls ---------------- */
  F.merge = function (search, q, found) {
    var speak = canSpeak() ? { kind: 'speak', title: 'Speak what to find', tag: 'Voice', glyph: 'headset', keep: true, find: function () { F.speak(search); } } : null;
    if (!q) { search.files = null; search.asked = ''; clearTimeout(search.asking); return (speak ? [speak] : []).concat(found); }
    if (q !== search.asked) {
      search.asked = q; search.files = null; clearTimeout(search.asking);
      if (q.length >= 2) search.asking = setTimeout(function () {
        ask(q).then(function (res) { if (search.asked === q && open(search)) { search.files = res.files || []; if (search.files.length) again(search); } })
          .catch(function () { if (search.asked === q && open(search)) say(search, 'Files could not be searched just now.'); });
      }, ASK_MS);
    }
    var names = {}; found.forEach(function (it) { names[it.title] = 1; });
    /* names that really hold the words come first; the menu's loose letter-by-letter matches go after settings and files */
    var near = found.filter(function (it) { return (it.title + ' ' + (it.zh || (YM.ZH && YM.ZH[it.title]) || '')).toLowerCase().indexOf(q) >= 0; });
    var loose = found.filter(function (it) { return near.indexOf(it) < 0; });
    var out = near.slice(0, 30).concat(matchSettings(q).filter(function (s) { return !names[s.label]; }).map(settingEntry),
                                        (search.files || []).slice(0, 12).map(fileEntry), loose.slice(0, 10));
    return speak ? out.concat([speak]) : out;
  };
  /* Files come in a moment after the rest and are put in the middle of the list; the row someone had already moved to
     stays chosen (it used to stay at the same place in the list, so Enter could open a file instead of the game). */
  function again(search) {
    var was = search.found && search.found[search.focus];
    search.render();
    if (!was) return;
    var same = function (it) { return it === was || (it.kind === was.kind && it.title === was.title && (it.tag || '') === (was.tag || '')); };
    for (var i = 0; i < search.found.length; i++) if (same(search.found[i])) { search.focus = i; search.mark(); return; }
  }
  F.attach = function (search) {
    search.input.placeholder = 'Search games, settings and files';
    search.input.setAttribute('aria-label', 'Search games, settings and files');
    var line = document.createElement('p'); line.className = 'fd-say'; line.setAttribute('role', 'status');
    search.el.insertBefore(line, search.results);
    search.onClose = function () { clearTimeout(search.asking); search.asked = null; stop(); };
    /* Enter on an empty box still opens the first game, not the microphone */
    if (!search.input.value && search.found[0] && search.found[0].kind === 'speak' && search.found.length > 1) { search.focus = 1; search.mark(); }
  };
  function say(search, words) { var line = search.el.querySelector('.fd-say'); if (line) line.textContent = words || ''; }

  /* ---------------- speaking ---------------- */
  function stop() {
    var me = ear; if (!me) return;
    ear = null; clearTimeout(me.timer);
    if (me.stream) me.stream.getTracks().forEach(function (t) { t.stop(); });
    if (me.node) { me.node.onaudioprocess = null; me.node.disconnect(); }
    if (me.context) me.context.close();
    if (me.model) me.model.terminate();
  }
  F.stop = stop;
  function library() {
    if (window.Vosk) return Promise.resolve();
    return new Promise(function (ok, no) {
      var s = document.createElement('script'); s.src = 'vendor/vosk/vosk.js'; s.onload = ok;
      s.onerror = function () { s.remove(); no(new Error('missing')); };
      document.head.appendChild(s);
    });
  }
  function heard(search, text) {
    stop(); say(search, '');
    var words = cleanHeard(text);
    if (!words) { say(search, 'Nothing was heard. Choose Speak to try again.'); return; }
    var lower = words.toLowerCase(), list = items();
    if (!list.some(function (it) { return it.title.toLowerCase().indexOf(lower) >= 0; }) && !matchSettings(lower).length && YM.kristal) {
      var close = YM.kristal.find(words, list); if (close) words = close.title;
    }
    search.input.value = words; search.focus = 0; search.render();
    say(search, 'Heard: ' + text);
  }
  F.speak = function (search) {
    if (ear) { stop(); say(search, ''); return; }
    var me = ear = { partial: '' };
    function fail(error) {
      if (ear !== me) return;
      stop();
      var n = error && error.name;
      say(search, n === 'NotAllowedError' || n === 'SecurityError' ? 'The microphone was not allowed.'
        : n === 'NotFoundError' ? 'No microphone was found.'
        : n === 'NotReadableError' ? 'The microphone is in use by another program.'
        : 'Speaking is not available. Its files may be missing (tools/get-senses.py).');
    }
    say(search, 'Getting ready to listen…');
    me.timer = setTimeout(function () { fail(new Error('slow')); }, LOAD_MS);
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 }, video: false }).then(function (stream) {
      if (ear !== me) { stream.getTracks().forEach(function (t) { t.stop(); }); return null; }
      me.stream = stream;
      return library().then(function () { return ear === me ? window.Vosk.createModel(new URL('vendor/models/speech-en.tar.gz', document.baseURI).href) : null; });
    }).then(function (model) {
      if (!model) return;
      if (ear !== me || !open(search)) { model.terminate(); if (ear === me) stop(); return; }
      me.model = model; me.context = new AudioContext();
      var recognizer = new model.KaldiRecognizer(me.context.sampleRate);          /* no word list: dictation */
      recognizer.on('result', function (m) { var t = m.result && m.result.text; if (t && ear === me) heard(search, t); });
      recognizer.on('partialresult', function (m) { var t = m.result && m.result.partial; if (t && ear === me) { me.partial = t; say(search, 'Listening: ' + t); } });
      var source = me.context.createMediaStreamSource(me.stream);
      me.node = me.context.createScriptProcessor(4096, 1, 1);
      me.node.onaudioprocess = function (ev) { if (ear === me) { try { recognizer.acceptWaveform(ev.inputBuffer); } catch (e) { /* closing */ } } };
      source.connect(me.node); me.node.connect(me.context.destination);
      say(search, 'Listening. Say a name, then pause.');
      clearTimeout(me.timer);
      me.timer = setTimeout(function () { if (ear === me) heard(search, me.partial); }, LISTEN_MS);
    }).catch(fail);
  };
  document.addEventListener('visibilitychange', function () { if (document.hidden) stop(); });
  window.addEventListener('pagehide', stop);
})(window.YM);
