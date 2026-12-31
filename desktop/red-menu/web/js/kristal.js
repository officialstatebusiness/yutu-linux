/* Kristal for the menu: turns a sentence into one thing to do. The idea (fixed phrases first, app names matched
   by how they sound, nothing that cannot be undone without a second step) is Kristal Voice's, written again here
   for the menu. No model and no microphone in this file: senses.js hears, this only understands. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  /* what the recognizer may write for the name */
  var NAMES = ['crystal', 'kristal', 'crystals', 'christel', 'krystal'];
  var NUMBERS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, once: 1, twice: 2 };

  /* [phrases, intent]. Whole sentences only: a phrase never matches in the middle of other talk. */
  var FIXED = [
    ['left|go left|move left|previous', { act: 'left' }],
    ['right|go right|move right|next', { act: 'right' }],
    ['up|go up|move up', { act: 'up' }],
    ['down|go down|move down', { act: 'down' }],
    ['ok|okay|select|enter|open|open it|open this|start|start it|yes', { act: 'ok' }],
    ['back|go back|close|close it|cancel|never mind|no', { act: 'back' }],
    ['menu|open menu|open the menu|show menu|show the menu', { act: 'menu' }],
    ['zoom in|bigger|make it bigger', { act: 'zoomin' }],
    ['zoom out|smaller|make it smaller', { act: 'zoomout' }],
    ['options|show options', { act: 'options' }],
    ['settings|open settings|quick settings|open quick settings', { act: 'quick' }],
    ['search|open search', { act: 'search' }],
    ['next page', { act: 'pgr' }],
    ['previous page|last page|page back', { act: 'pgl' }],
    ['first|go to the start', { act: 'home' }],
    ['home|go home|main menu|back to the menu|go to the menu', { verb: 'home' }],
    ['last|go to the end', { act: 'end' }],
    ['appearance|change the look|open appearance', { verb: 'appearance' }],
    ['wifi|wi fi|open wifi|open wi fi|networks|show networks', { verb: 'wifi' }],
    ['desktop|go to desktop|go to the desktop|show desktop|show the desktop', { verb: 'desktop' }],
    ['office mode|office desktop|go to office', { verb: 'mode', value: 'office' }],
    ['game menu|games menu|go to the game menu', { verb: 'mode', value: 'game' }],
    ['volume up|louder|turn it up', { verb: 'volume', step: 10 }],
    ['volume down|quieter|turn it down', { verb: 'volume', step: -10 }],
    ['mute|mute sound', { verb: 'mute', value: true }],
    ['unmute|sound on', { verb: 'mute', value: false }],
    ['brighter|brightness up', { verb: 'brightness', step: 10 }],
    ['dimmer|brightness down', { verb: 'brightness', step: -10 }],
    ['game mode on|turn on game mode', { verb: 'gamemode', value: true }],
    ['game mode off|turn off game mode', { verb: 'gamemode', value: false }],
    ['sleep|go to sleep', { verb: 'power', value: 'sleep' }],
    ['restart|restart the computer', { verb: 'power', value: 'restart' }],
    ['shut down|shut down the computer|power off', { verb: 'power', value: 'shutdown' }],
    ['stop listening|voice off|turn off voice', { verb: 'voice-off' }],
    ['camera off|gestures off|turn off the camera|turn off gestures', { verb: 'gestures', value: false }],
    ['camera on|gestures on|turn on the camera|turn on gestures', { verb: 'gestures', value: true }],
    ['help|what can i say', { verb: 'help' }]
  ];
  var TABLE = {};
  FIXED.forEach(function (row) { row[0].split('|').forEach(function (p) { TABLE[p] = row[1]; }); });

  function plain(text) {
    return String(text || '').toLowerCase().replace(/\[unk\]/g, ' ').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  }

  /* Takes the name off the front. {named: was it there, rest: the words after it} */
  function unname(text) {
    var words = plain(text).split(' ').filter(Boolean), i = 0;
    if ((words[0] === 'hey' || words[0] === 'okay' || words[0] === 'ok') && NAMES.indexOf(words[1]) >= 0) i = 1;
    var named = NAMES.indexOf(words[i]) >= 0;
    return { named: named, rest: (named ? words.slice(i + 1) : words).join(' ') };
  }

  function distance(a, b) {
    var row = [], i, j;
    for (j = 0; j <= b.length; j++) row[j] = j;
    for (i = 1; i <= a.length; i++) {
      var diag = row[0]; row[0] = i;
      for (j = 1; j <= b.length; j++) {
        var keep = row[j];
        row[j] = Math.min(row[j] + 1, row[j - 1] + 1, diag + (a[i - 1] === b[j - 1] ? 0 : 1));
        diag = keep;
      }
    }
    return row[b.length];
  }
  function alike(a, b) { a = a.replace(/ /g, ''); b = b.replace(/ /g, ''); return !a || !b ? 0 : 1 - distance(a, b) / Math.max(a.length, b.length); }

  /* The ways a title may be said: as written, split at capitals, and short letter runs spelled out. */
  function sayings(title) {
    var split = plain(String(title).replace(/([a-z])([A-Z])/g, '$1 $2'));
    var spelled = plain(String(title).replace(/\b[A-Z]{2,4}\b/g, function (w) { return w.split('').join(' '); }));
    var out = [plain(title), split, spelled];
    return out.filter(function (s, i) { return s && out.indexOf(s) === i; });
  }

  /* The one item whose name is closest to what was said, or null when nothing is close or two tie. */
  function find(said, items) {
    var best = null, score = 0, second = 0;
    items.forEach(function (item) {
      var mine = 0;
      sayings(item.title).forEach(function (s) {
        var v = alike(said, s);
        if (s.split(' ')[0] === said || s.indexOf(said + ' ') === 0) v = Math.max(v, 0.85);
        mine = Math.max(mine, v);
      });
      if (mine > score) { second = score; score = mine; best = item; } else if (mine > second) second = mine;
    });
    return score >= 0.7 && score - second >= 0.05 ? best : null;
  }

  /* sentence (without the name) -> intent, or null */
  function understand(sentence, items) {
    var s = plain(sentence).replace(/^(please )|( please)$/g, '');
    if (!s) return null;
    if (TABLE[s]) return Object.assign({ n: 1 }, TABLE[s]);
    var m = s.match(/^(.*?) (one|two|three|four|five|six|seven|eight|nine|ten|once|twice|\d)( times| time)?$/);
    if (m && TABLE[m[1]] && /^(left|right|up|down|pgl|pgr)$/.test(TABLE[m[1]].act || ''))
      return Object.assign({}, TABLE[m[1]], { n: NUMBERS[m[2]] || Number(m[2]) || 1 });
    /* "open" starts it; "go to" and the like only bring it to the front, as a swipe would */
    m = s.match(/^(open|start|launch|play|go to|jump to|snap to|show|select) (the )?(.+)$/);
    if (m) { var item = find(m[3], items || []); return item ? { verb: /^(open|start|launch|play)$/.test(m[1]) ? 'open' : 'focus', id: item.id, title: item.title } : { verb: 'unknown-app', title: m[3] }; }
    m = s.match(/^(search for|find) (.+)$/);
    if (m) return { verb: 'find', text: m[2] };
    return null;
  }

  /* Every word the recognizer should be listening for. */
  function vocabulary(items) {
    var words = {};
    function add(text) { plain(text).split(' ').forEach(function (w) { if (w) words[w] = 1; }); }
    Object.keys(TABLE).forEach(add); Object.keys(NUMBERS).forEach(add); NAMES.forEach(add);
    add('hey times time please open start launch play go to the search for find');
    (items || []).forEach(function (item) { sayings(item.title).forEach(add); });
    return Object.keys(words);
  }

  /* What the recognizer is told to expect: whole sentences, each on its own. Given as one long list of words it
     takes them to come in that order, and then hears "book" for "Crystal". */
  function grammar(items) {
    var said = Object.keys(TABLE), named = {};
    said.forEach(function (p) { if (/^(left|right|up|down|next page|previous page)$/.test(p)) ['two', 'three', 'four', 'five'].forEach(function (n) { said.push(p + ' ' + n + ' times'); }); });
    (items || []).forEach(function (item) { sayings(item.title).forEach(function (t) { ['open', 'start', 'go to', 'snap to', 'show', 'select'].forEach(function (v) { said.push(v + ' ' + t); }); }); });
    ['crystal', 'hey crystal'].forEach(function (name) { named[name] = 1; });
    said.forEach(function (p) { named[p] = 1; named['crystal ' + p] = 1; });
    return Object.keys(named).concat('[unk]');
  }

  YM.kristal = { grammar: grammar, unname: unname, understand: understand, find: find, vocabulary: vocabulary,
    examples: ['left, right, up, down', 'go to (a game or app)', 'open (a game or app)', 'zoom in, zoom out', 'back', 'menu', 'search', 'volume up', 'quieter', 'go to desktop', 'next page', 'shut down (asks first)', 'stop listening'] };
})(window.YM);
