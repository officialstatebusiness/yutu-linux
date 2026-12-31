/* Yutu game menu: the menu itself. Rows of tiles on a soft curve, the four-way arrow, the status corner, the
   sheets (quick settings, Wi-Fi, menu, appearance, link), search, the "Starting" card and the desktop stand-in.
   Keyboard, game pad and mouse all reach every action. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  var L = YM.layout, api = YM.api, sound = YM.sound;
  function $(sel, root) { return (root || document).querySelector(sel); }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function mod(a, n) { return ((a % n) + n) % n; }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function rgb(hex) { hex = hex.replace('#', ''); return [parseInt(hex.substr(0, 2), 16), parseInt(hex.substr(2, 2), 16), parseInt(hex.substr(4, 2), 16)]; }
  function mix(a, b, t) { var x = rgb(a), y = rgb(b); return '#' + x.map(function (v, i) { return ('0' + Math.round(v + (y[i] - v) * t).toString(16)).slice(-2); }).join(''); }
  function alpha(hex, a) { var c = rgb(hex); return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + a + ')'; }
  function lum(hex) { var c = rgb(hex); return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255; }
  function zh(text, own) { var z = own || YM.ZH[text]; return z ? '<span class="zh" lang="zh-Hans">' + esc(z) + '</span>' : ''; }

  var S = {
    u: 1, w: 0, h: 0, geo: {}, row: 0, items: {}, status: null, features: {}, mode: 'demo', ready: false,
    rows: [{ id: 'home', title: 'Home', ids: [], tiles: [], pos: 0 }],
    settings: { look: 'yuehua', material: 'auto', depth: 'flat', captions: true, sounds: true, drift: false, pad: false, theme: 'core', moving: true, mode: 'game', gestures: false, voice: false, voiceName: true, look2: 'off', kristalTrack: false },
    layers: [], desktop: false, input: 'keys', hover: null, painted: ''
  };
  var D = {};          // page parts, filled in boot()
  YM.state = S;        // for the checks in the browser
  /* What the office desktop may ask of the menu. */
  YM.menu = {
    open: function (item) { openTile(item, true); }, search: function () { openSearch(''); }, appearance: function () { openAppearance(); },
    quick: function () { openQuick(); }, refresh: function (id) { rebuildRow(0, id); },
    choose: function (where) { ({ menu: openMenu, appearance: openAppearance, quick: openQuick })[where](); return top(); },
    toast: function (words) { toast(words, 4000); },
    sheet: function (def) { sound.play('sheet'); return pushLayer(new Sheet(def)); }, back: function () { popLayer(); }, focus: function (j) { sound.play('move'); focusTile(0, j); }, setMode: function (mode) { S.settings.mode = mode; applyMode(); savePrefsSoon(); }
  };
  /* the Look studio brings the matching colours along when a light or a dark background is picked there */
  YM.menu.setLook = function (name) {
    if (!YM.LOOKS[name] || S.settings.look === name) return;
    S.settings.look = name; applySettings(); if (S.ready) placeAll(); savePrefsSoon();
  };
  function applyMode() {
    if (!S.ready || !YM.office) return;
    YM.office.show(S.settings.mode === 'office');
    sound.play('row');
  }

  /* ================================================================ look and size */
  function applySettings() {
    var st = S.settings, look = YM.LOOKS[st.look] || YM.LOOKS['white-frame'], c = look.colors;
    var mat = st.material === 'auto' || !YM.MATERIAL_WORDS[st.material] ? look.material : st.material;
    var light = lum(c.background) > 0.6, v = {}, b = document.body;
    ['background', 'surface', 'text', 'muted', 'accent', 'accent2', 'accent3', 'urgent'].forEach(function (k) { v['--' + (k === 'background' ? 'bg' : k)] = c[k]; });
    v['--sheet'] = light ? mix(c.background, '#ffffff', 0.4) : mix(c.background, c.surface, 0.2);
    v['--line'] = alpha(c.text, light ? 0.24 : 0.18);
    v['--focus'] = alpha(c.accent, light ? 0.14 : 0.2);
    v['--track'] = alpha(c.text, 0.16);
    var p;
    if (mat === 'lacquer') {
      p = { plate: mix(c.urgent, '#ffffff', 0.04), plate2: mix(c.urgent, '#000000', 0.45), edge: mix(c.urgent, '#000000', 0.68),
            text: '#FBF1E2', ink: light ? '#F2C14E' : c.accent3, rim: light ? '#B8862B' : c.accent3 };
    } else if (mat === 'paper') {
      var paper = light ? mix(c.background, '#ffffff', 0.3) : '#EAE2CF';
      p = { plate: paper, plate2: paper, edge: light ? '#2B2B2B' : mix(paper, '#000000', 0.6), text: '#1B1B1B', ink: '#3A3A3A', rim: light ? c.urgent : c.accent };
    } else if (mat === 'neon') {
      var dark = light ? '#16141f' : mix(c.background, c.surface, 0.55);
      p = { plate: dark, plate2: dark, edge: mix(dark, c.accent, 0.45), text: light ? '#F7F2FF' : c.text, ink: c.accent, rim: c.accent };
    } else {
      mat = 'porcelain';
      var white = light ? '#ffffff' : c.text;
      p = { plate: mix(white, '#ffffff', 0.4), plate2: mix(white, light ? c.muted : c.accent, light ? 0.14 : 0.16),
            edge: light ? mix('#ffffff', c.text, 0.38) : mix(white, c.background, 0.45), text: light ? c.text : c.background,
            ink: light ? c.accent : c.surface, rim: light ? c.accent2 : c.accent };
    }
    v['--moon'] = look.scene.moon; v['--moonglow'] = look.scene.glow + (light ? '0.22)' : '0.30)'); v['--moonseas'] = look.scene.dark && !look.scene.grid ? '1' : '0';
    v['--plate'] = p.plate; v['--plate2'] = p.plate2; v['--plate-edge'] = p.edge; v['--plate-text'] = p.text; v['--plate-ink'] = p.ink; v['--rim'] = p.rim;
    Object.keys(v).forEach(function (k) { document.documentElement.style.setProperty(k, v[k]); });
    b.className = b.className.replace(/\bmat-\w+/g, '').trim();
    b.classList.add('mat-' + mat);
    b.classList.toggle('light', light);
    b.classList.toggle('day', !!look.day);
    b.classList.toggle('mech', !!look.mech);
    b.classList.toggle('core', !!look.core);
    b.classList.toggle('frost', !!look.frost);
    if (S.ready && home().strip !== strip()) { D.stage.innerHTML = ''; fillRow(); placeAll(); }
    b.classList.toggle('no-zh', !st.captions);
    b.classList.toggle('drift', !!st.drift);
    b.classList.toggle('no-pad', !st.pad);
    b.classList.toggle('still', !st.moving);
    sound.set(st.sounds);
    paint();
    if (YM.restWall) YM.restWall();
  }

  function paint() {
    var key = S.settings.look + ':' + S.w + 'x' + S.h;
    if (key === S.painted || !S.w) return;
    S.painted = key;
    var look = YM.LOOKS[S.settings.look] || YM.LOOKS['white-frame'];
    if (look.day) YM.paintDay(D.backdrop, look.wall); else YM.paintBackdrop(D.backdrop, look, S.w, S.h);
  }

  function measure() {
    S.w = window.innerWidth; S.h = window.innerHeight;
    S.u = Math.max(0.3, Math.min(S.h / 1080, S.w / 1650)) * (S.zoom || 1);
    document.documentElement.style.setProperty('--u', S.u + 'px');
  }

  /* ================================================================ channels: a page is 4 across, 3 down */
  var COLS = 4, ROWS = 3, PER = COLS * ROWS;
  function home() { return S.rows[0]; }
  /* The Red core look shows one long sliding row in place of pages. */
  function strip() { var l = YM.LOOKS[S.settings.look]; return !!(l && (l.core || l.frost)); }
  function linkItem(n) { return { id: 'link:' + n, kind: 'link', title: 'Empty window', info: 'Open it to link a game, an app or a folder' }; }

  function infoLine(item) {
    if (item.info) return item.info;
    var lately = YM.extras && YM.extras.line(item);
    if (lately) return lately;
    return { game: 'Game', app: 'App', place: 'Folder', action: 'Tool', link: '' }[item.kind] || '';
  }

  function iconHtml(item) {
    if (item.icon) return '<img alt="" draggable="false" src="' + esc(item.icon) + '">';
    return YM.glyph(YM.glyphFor(item));
  }

  function makeTile(item, j, first) {
    var node = el('div', 'tile k-' + item.kind);
    node.setAttribute('role', 'button'); node.setAttribute('aria-label', item.title);
    var float = el('div', 'float'), slab = el('div', 'slab'), face = el('div', 'face');
    ['l', 'r', 't', 'b', 'back'].forEach(function (side) { slab.appendChild(el('i', 'side ' + side)); });
    slab.appendChild(face); float.appendChild(slab); node.appendChild(float);
    node.style.setProperty('--col', j % COLS); node.style.setProperty('--i', j % PER);
    if (item.kind === 'link') {
      if (first) face.appendChild(el('div', 'add', YM.glyph('plus')));
    } else {
      var picture = item.cover || YM.PICTURES[item.title];
      var img = el('img', 'art'); img.alt = ''; img.draggable = false;
      img.src = picture || YM.appArt(YM.glyphFor(item), item.title);
      if (picture) img.onerror = function () { img.onerror = null; img.src = YM.appArt(YM.glyphFor(item), item.title); };
      face.appendChild(img);
      var bar = el('div', 'label');
      var ic = el('span', 'icon', iconHtml(item)), pic = ic.querySelector('img');
      if (pic) pic.onerror = function () { ic.innerHTML = YM.glyph(YM.glyphFor(item)); };
      bar.appendChild(ic); bar.appendChild(el('span', 'name', esc(item.title)));
      face.appendChild(bar);
      if (item.running) face.appendChild(el('span', 'dot running'));
      else if (item.isNew) face.appendChild(el('span', 'dot new'));
    }
    var t = { item: item, el: node };
    if (item.kind !== 'link') node.dataset.id = item.id;
    node.addEventListener('yutu-drop', function (ev) { moveTile(ev.detail.id, item); });
    function hoverPicks() { return !home().strip || YM.studio.cfg.layout === 'row'; }
    node.addEventListener('pointerenter', function (ev) { if (hoverPicks() && ev.pointerType === 'mouse' && S.input === 'mouse' && !S.layers.length) focusTile(0, j, true); });
    node.addEventListener('pointermove', function (ev) {
      if (ev.pointerType !== 'mouse' || S.layers.length) return;
      if (home().pos !== j) { if (!hoverPicks()) return; focusTile(0, j, true); }
      var r = node.getBoundingClientRect();                   // the panel leans toward the pointer
      node.style.setProperty('--ry', (((ev.clientX - r.left) / r.width - 0.5) * 22).toFixed(1) + 'deg');
      node.style.setProperty('--rx', ((0.5 - (ev.clientY - r.top) / r.height) * 18).toFixed(1) + 'deg');
    });
    node.addEventListener('pointerleave', function () { node.style.removeProperty('--rx'); node.style.removeProperty('--ry'); });
    node.addEventListener('click', function () { focusTile(0, j); openTile(t.item); });
    node.addEventListener('contextmenu', function (ev) { ev.preventDefault(); focusTile(0, j); openTileMenu(t.item); });
    /* a hand: a quick pinch brings the panel to the front, a second one there starts it; holding opens its short menu */
    node.addEventListener('yutu-hand', function (ev) {
      var front = home().pos === j;
      ev.preventDefault(); setInput('pad'); focusTile(0, j, true);
      if (!ev.detail.long) { if (front) openTile(t.item, true); return; }
      if (t.item.kind === 'link') openLink(S.row); else if (home().strip) openPick(t.item); else openTileMenu(t.item);
    });
    return t;
  }

  function buildRows() {
    D.stage.innerHTML = '';
    var acc = 0, last = 0;
    D.stage.addEventListener('wheel', function (ev) {
      if (S.layers.length || S.desktop) return;
      ev.preventDefault();
      acc += Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY;
      var now = Date.now();
      if (Math.abs(acc) > 40 && now - last > 320) { last = now; turnPage(acc > 0 ? 1 : -1); acc = 0; }
    }, { passive: false });
    ['l', 'r'].forEach(function (side) {
      var b = document.getElementById('page-' + side);
      b.innerHTML = YM.glyph(side === 'l' ? 'chevL' : 'chevR');
      b.addEventListener('click', function () { turnPage(side === 'l' ? -1 : 1); });
    });
  }

  /* a tile carried by a hand (Appearance: Pinch to drag) and put down on another takes that one's place */
  function moveTile(id, onto) {
    var row = home(), from = row.ids.indexOf(id), to = onto.kind === 'link' ? row.ids.length - 1 : row.ids.indexOf(onto.id);
    if (from < 0 || to < 0 || from === to) return;
    row.ids.splice(from, 1); row.ids.splice(to, 0, id);
    rebuildRow(0, id); sound.play('done'); toast('Moved ' + S.items[id].title + '.');
  }

  /* Every window of every page. There is always at least one empty window to link into. */
  function fillRow() {
    var row = home();
    var items = row.ids.map(function (id) { return S.items[id]; }).filter(Boolean), used = items.length;
    var total = strip() ? used + 1 : Math.ceil((used + 1) / PER) * PER;
    row.strip = strip();
    while (items.length < total) items.push(linkItem(items.length));
    row.tiles = items.map(function (item, j) { return makeTile(item, j, j === used); });
    row.pos = clamp(row.pos, 0, row.tiles.length - 1);
    row.shown = null;
  }

  function place(dir) {
    var row = home(), page = Math.floor(row.pos / PER), pages = Math.ceil(row.tiles.length / PER);
    if (row.strip) return placeStrip(row);
    if (row.shown !== page) {
      var sheet = el('div', 'page' + (dir ? (dir > 0 ? ' from-r' : ' from-l') : ''));
      row.tiles.slice(page * PER, (page + 1) * PER).forEach(function (t) { sheet.appendChild(t.el); });
      var old = D.stage.querySelector('.page:not(.leaving)');
      if (old && dir && !document.body.classList.contains('no-motion')) {
        old.className = 'page leaving ' + (dir > 0 ? 'to-l' : 'to-r');
        setTimeout(function () { if (old.parentNode) old.parentNode.removeChild(old); }, 800);
      } else D.stage.innerHTML = '';
      D.stage.appendChild(sheet);
      row.shown = page;
    }
    row.tiles.forEach(function (t, j) { t.el.classList.toggle('lifted', j === row.pos && !S.desktop); });
    document.getElementById('page-l').hidden = page === 0;
    document.getElementById('page-r').hidden = page === pages - 1;
    var dots = '';
    for (var i = 0; i < pages && pages > 1; i++) dots += '<i' + (i === page ? ' class="on"' : '') + '></i>';
    document.getElementById('dots').innerHTML = dots;
  }
  function placeStrip(row) {
    var sheet = D.stage.querySelector('.page.row');
    if (!sheet || row.shown !== 'row') {
      sheet = el('div', 'page row'); D.stage.innerHTML = '';
      row.tiles.forEach(function (t) { sheet.appendChild(t.el); });
      D.stage.appendChild(sheet); row.shown = 'row';
    }
    row.tiles.forEach(function (t, j) { t.el.style.setProperty('--at', j - row.pos); t.el.classList.toggle('lifted', j === row.pos && !S.desktop); });
    document.getElementById('page-l').hidden = row.pos === 0;
    document.getElementById('page-r').hidden = row.pos === row.tiles.length - 1;
    var dots = '';
    for (var i = 0; i < row.tiles.length; i++) dots += '<i' + (i === row.pos ? ' class="on"' : '') + '></i>';
    document.getElementById('dots').innerHTML = dots;
  }
  function placeAll() { place(0); }

  function currentTile() { var row = home(); return row.tiles[row.pos]; }

  function updateTitle(animate) {
    var t = currentTile(); if (!t) return;
    var item = t.item;
    D.title.innerHTML = esc(item.title) + (item.kind === 'link' ? '' : zh(item.title, item.zh));
    D.info.textContent = infoLine(item);
    YM.guide.about(item);
    if (YM.notes) YM.notes.show(item);
    if (animate) { D.titleblock.classList.remove('swap'); void D.titleblock.offsetWidth; D.titleblock.classList.add('swap'); }
  }

  function nudge(dx, dy) {
    sound.play('nudge');
    if (D.stage.animate) D.stage.animate([{ transform: 'none' }, { transform: 'translate(' + dx * 6 * S.u + 'px,' + dy * 6 * S.u + 'px)' }, { transform: 'none' }], { duration: 200, easing: 'ease-out' });
  }

  function focusTile(r, j, fromPointer) {
    var row = home();
    if (j < 0 || j >= row.tiles.length) return;
    var was = Math.floor(row.pos / PER), now = Math.floor(j / PER), changed = row.pos !== j;
    if (changed && row.tiles[j]) row.tiles[j].el.style.setProperty('--dir', (j % COLS) - (row.pos % COLS) < 0 || j < row.pos && j % COLS === row.pos % COLS ? -1 : 1);
    row.pos = j;
    place(now - was);
    updateTitle(false);
    if (changed && fromPointer) sound.play('tick');
    savePrefsSoon();
  }
  function turnPage(dlt) {
    var row = home(), j = row.pos + dlt * PER;
    if (row.strip) { j = clamp(row.pos + dlt, 0, row.tiles.length - 1); if (j === row.pos) { nudge(dlt, 0); return; } sound.play('move'); focusTile(0, j); return; }
    if (j < 0 || j >= row.tiles.length) { nudge(dlt, 0); return; }
    sound.play('row'); focusTile(0, j);
  }
  function step(dx, dy) {
    var row = home(), at = row.pos % PER, col = at % COLS, line = Math.floor(at / COLS), j = row.pos;
    if (row.strip) {
      var lay = YM.studio.cfg.layout, by = dx || dy;                       // the wall goes in columns of three; lists go up and down too
      if (lay === 'wall') by = dx ? dx * 3 : (j % 3 + dy < 0 || j % 3 + dy > 2 ? 0 : dy);
      else if (lay !== 'blades' && lay !== 'spiral' && lay !== 'drum') by = dx;
      if (!by || j + by < 0 || j + by >= row.tiles.length) { nudge(dx, dy); return; }
      sound.play('move'); focusTile(0, j + by); return;
    }
    if (dy) {
      if (line + dy < 0 || line + dy >= ROWS) { nudge(0, dy); return; }
      j += dy * COLS;
    } else if (col + dx < 0 || col + dx >= COLS) {
      j += dx * PER - dx * (COLS - 1);              // over the edge: the same line on the next page
    } else j += dx;
    if (j < 0 || j >= row.tiles.length) { nudge(dx, dy); return; }
    sound.play('move'); focusTile(0, j);
  }

  /* ================================================================ status corner and hints */
  function signalLevel(p) { return p == null ? 3 : p >= 67 ? 3 : p >= 34 ? 2 : p > 0 ? 1 : 0; }
  function stPart(glyph, word, cls) { return '<span class="st ' + (cls || '') + '">' + glyph + (word ? '<span class="word">' + esc(word) + '</span>' : '') + '</span>'; }

  function clockHtml() {
    var now = new Date();
    var time = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    var day = now.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
    var lunar = YM.lunarDate(now);
    return '<span class="st clock"><b>' + esc(time) + '</b><small>' + esc(day) + (lunar ? '<span class="zh" lang="zh-Hans">' + esc(lunar) + '</span>' : '') + '</small></span>';
  }

  function statusHtml() {
    var s = S.status, html = '';
    if (s) {
      var w = s.wifi;
      if (w) {
        if (w.wired && !w.ssid) html += stPart(YM.glyph('wired'), 'Wired');
        else if (!w.device) html += '';
        else if (!w.on) html += stPart(YM.wifiGlyph(-1), 'Wi-Fi off', 'off');
        else if (w.ssid) html += stPart(YM.wifiGlyph(signalLevel(w.signal)), w.ssid);
        else html += stPart(YM.wifiGlyph(0), 'Not connected', 'off');
      }
      if (s.bluetooth) html += stPart(YM.glyph('headset'), s.bluetooth.on && s.bluetooth.connected.length ? String(s.bluetooth.connected.length) : '', s.bluetooth.on ? '' : 'off');
      if (s.volume) html += stPart(YM.volumeGlyph(s.volume.level, s.volume.muted), s.volume.muted ? 'Muted' : s.volume.level + '%');
      if (s.battery) html += stPart(YM.batteryGlyph(s.battery.percent, s.battery.state === 'charging'), s.battery.percent + '%');
      if (s.profile) html += stPart(YM.phaseGlyph(s.profile), '');
    }
    return html + clockHtml();
  }
  function renderStatus() {
    D.statusright.innerHTML = statusHtml();
    if (S.desktop) renderDesktopBar();
  }

  function diamond(place) {
    var pts = { n: [8, 3], e: [13, 8], s: [8, 13], w: [3, 8] }, out = '<svg class="diamond" viewBox="0 0 16 16" aria-hidden="true">';
    Object.keys(pts).forEach(function (k) {
      out += '<circle cx="' + pts[k][0] + '" cy="' + pts[k][1] + '" r="2.3" ' + (k === place ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="1" opacity=".55"') + '/>';
    });
    return out + '</svg>';
  }
  function hint(mark, word) { return '<span class="hint">' + mark + '<span>' + esc(word) + '</span></span>'; }
  function key(word) { return '<span class="key">' + esc(word) + '</span>'; }
  function renderHints() {
    var html;
    if (S.input === 'pad') html = hint(diamond('s'), 'Open') + hint(diamond('w'), 'Options') + hint(diamond('n'), 'Search') + hint(key('View'), 'Quick settings') + hint(key('Start'), 'Menu');
    else if (S.input === 'mouse') html = hint('', 'Click a tile to open it') + hint('', 'Right-click for options') + hint('', 'Scroll to turn a row') + hint('', 'Click the corner for quick settings');
    else html = hint(key('Enter'), 'Open') + hint(key('Space'), 'Options') + hint(key('Tab'), 'Quick settings') + hint(key('Esc'), 'Menu') + hint('', 'Type to search');
    D.hints.innerHTML = html;
  }
  function sheetHints() {
    if (S.input === 'pad') return hint(diamond('s'), 'Choose') + hint(diamond('e'), 'Back');
    if (S.input === 'mouse') return hint('', 'Click beside the sheet to close it');
    return hint(key('Enter'), 'Choose') + hint(key('← →'), 'Change') + hint(key('Esc'), 'Back');
  }

  var toastTimer = null;
  function toast(text, ms) {
    D.toast.textContent = text; D.toast.classList.add('open');
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { D.toast.classList.remove('open'); }, ms || 2600);
  }

  var statusTimer = null;
  function refreshStatus(delay) {
    clearTimeout(statusTimer);
    statusTimer = setTimeout(function () {
      api.status().then(function (s) {
        var typing = document.activeElement && document.activeElement.tagName === 'INPUT';
        if (s) { S.status = s; renderStatus(); if (!typing) S.layers.forEach(function (l) { if (l.render && !l.busy) l.render(); }); }
        clearTimeout(statusTimer);
        statusTimer = setTimeout(function () { if (!document.hidden) refreshStatus(0); }, 60000);
      });
    }, delay || 0);
  }

  /* A busy computer (Yutu: /api/load) gets a still background, so the menu stays smooth on a slow laptop. */
  var loadTimer = null;
  function watchLoad() {
    clearTimeout(loadTimer);
    if (document.hidden) return;
    api.load().then(function (r) {
      var busy = !!(r && r.busy);
      if (document.body.classList.contains('busy') !== busy) {
        document.body.classList.toggle('busy', busy);
        if (YM.restWall) YM.restWall();
      }
      loadTimer = setTimeout(watchLoad, 5000);
    });
  }
  document.addEventListener('visibilitychange', watchLoad);

  var prefsTimer = null;
  function savePrefsSoon() {
    if (!S.ready) return;   /* nothing to keep before the rows are in */
    clearTimeout(prefsTimer);
    prefsTimer = setTimeout(function () {
      api.savePrefs({ settings: S.settings, rows: { play: home().ids, apps: [] }, pos: [home().pos, 0], row: 0 });
    }, 500);
  }

  /* ================================================================ layers: sheets, search, cards */
  function top() { return S.layers[S.layers.length - 1]; }
  function pushLayer(layer) {
    S.layers.push(layer); D.layers.appendChild(layer.el);
    D.scrim.classList.add('open'); D.scrim.hidden = false;
    S.hover = null;
    if (layer.setFocus && layer.focus >= 0) layer.setFocus(layer.focus, true);     // now that it is on the page, a text box can take the keys
    // Search's box takes the keys at once too (it waited 30 ms, and letters typed fast in that moment were dropped:
    // "notes" came out as "n")
    if (layer.typing && layer.input) { var n = layer.input.value.length; layer.input.focus(); try { layer.input.setSelectionRange(n, n); } catch (e) { /* fine */ } }
    requestAnimationFrame(function () { requestAnimationFrame(function () { layer.el.classList.add('open'); }); });
    return layer;
  }
  function popLayer(quiet) {
    var layer = S.layers.pop(); if (!layer) return;
    layer.el.classList.remove('open'); layer.el.classList.add('closing');
    // a closing sheet stays on the page for its slide out; a box in it must not keep the keys meanwhile (letters typed
    // straight after Back went into the box on its way out, and Search did not open)
    if (layer.el.contains(document.activeElement)) document.activeElement.blur();
    setTimeout(function () { if (layer.el.parentNode) layer.el.parentNode.removeChild(layer.el); }, 280);
    if (layer.onClose) layer.onClose();
    if (!S.layers.length) { D.scrim.classList.remove('open'); setTimeout(function () { if (!S.layers.length) D.scrim.hidden = true; }, 260); }
    else if (top().render) top().render();
    if (!quiet) sound.play('back');
  }
  function closeLayers() { while (S.layers.length) popLayer(true); }

  /* ---- a sheet: a list of rows that slides in from the right ---- */
  function Sheet(def) {
    this.def = def; this.focus = -1; this.items = []; this.busy = false;
    this.el = el('div', 'sheet');
    this.el.innerHTML = '<header><h2>' + esc(def.title) + '</h2>' + zh(def.title, def.zh) + '</header><div class="list"></div><footer></footer>';
    this.list = $('.list', this.el);
    this.render();
    var first = this.focusables()[def.start || 0];
    this.setFocus(first == null ? -1 : first);
  }
  Sheet.prototype.focusables = function () {
    var out = [];
    this.items.forEach(function (it, i) { if (it.type !== 'head' && it.type !== 'note') out.push(i); });
    return out;
  };
  Sheet.prototype.render = function () {
    var self = this, keep = this.focus, typing = document.activeElement && document.activeElement.tagName === 'INPUT' && this.list.contains(document.activeElement);
    var typed = typing ? document.activeElement.value : null;
    this.items = this.def.items(this);
    this.list.innerHTML = '';
    this.items.forEach(function (it, i) { self.list.appendChild(self.row(it, i)); });
    $('footer', this.el).innerHTML = sheetHints();
    this.focus = -1;
    var f = this.focusables();
    if (f.length) this.setFocus(f.indexOf(keep) >= 0 ? keep : (keep > f[f.length - 1] ? f[f.length - 1] : f[0]), true);
    if (typed != null) { var input = $('input', this.list); if (input) { input.value = typed; } }
  };
  Sheet.prototype.row = function (it, i) {
    var self = this, node = el('div', 'item ' + it.type + (it.danger ? ' danger' : '') + (it.warn ? ' warn' : '')), html = '';
    if (it.type === 'head') { node.innerHTML = '<span class="label">' + esc(it.label) + '</span>' + (it.busy ? '<span class="ripple"></span>' : ''); return node; }
    if (it.type === 'note') { node.textContent = it.text; return node; }
    if (it.icon) html += '<span class="ico">' + it.icon + '</span>';
    if (it.type === 'net') {
      var n = it.net;
      node.classList.toggle('active', !!n.active);
      html += (n.joining ? '<span class="ripple"></span>' : '<span class="bars">' + YM.barsGlyph(n.signal) + '</span>') +
        '<span class="label"><b>' + esc(n.ssid) + '</b><small>' + esc(n.joining ? 'Joining…' : n.active ? 'Connected' : n.known ? 'Saved' : n.secure ? 'Needs a password' : 'Open network') + '</small></span>' +
        '<span class="value">' + (n.band ? '<span class="tag">' + esc(n.band) + '</span>' : '') + (n.secure ? '<span class="mini">' + YM.glyph('lock') + '</span>' : '') +
        (n.active ? '<span class="mini" style="color:var(--accent2)">' + YM.glyph('check') + '</span>' : '') + '</span>';
    } else if (it.type === 'field') {
      html += '<input type="' + (it.password ? 'password' : 'text') + '" autocomplete="off" autocapitalize="off" spellcheck="false" aria-label="' + esc(it.label) + '" placeholder="' + esc(it.label) + '" value="' + esc(it.value || '') + '">';
    } else {
      html += '<span class="label">' + esc(it.label) + zh(it.label, it.zh) + (it.sub ? '<small>' + esc(it.sub) + '</small>' : '') + '</span>';
      if (it.type === 'toggle') html += '<span class="switch' + (it.on ? ' on' : '') + '"></span>';
      else if (it.type === 'slider') html += '<span class="slider"><span class="track"><span class="fill" style="width:' + it.value + '%"></span><span class="knob" style="left:' + it.value + '%"></span></span><span class="num">' + it.value + '</span></span>';
      else if (it.type === 'choice') {
        var cur = it.options.filter(function (o) { return o.key === it.value; })[0] || it.options[0];
        html += '<span class="choice"><span class="arr">' + YM.glyph('chevL') + '</span><span>' + esc(cur.label) + '</span><span class="arr">' + YM.glyph('chevR') + '</span></span>';
      } else if (it.type === 'phases') {
        html = '<span class="phases">' + it.options.map(function (o) {
          return '<button type="button" data-key="' + o.key + '" class="' + (o.key === it.value ? 'on' : '') + '"' + (o.off ? ' disabled' : '') + '>' + YM.phaseGlyph(o.key) + '<span>' + esc(o.label) + '</span></button>';
        }).join('') + '</span>';
      } else if (it.value || it.chevron) html += '<span class="value">' + esc(it.value || '') + (it.chevron ? '<span class="mini">' + YM.glyph('chevR') + '</span>' : '') + '</span>';
    }
    node.innerHTML = html;
    node.addEventListener('pointermove', function (ev) { if (ev.pointerType === 'mouse' && S.input === 'mouse' && self.focus !== i) self.setFocus(i, true); });
    if (it.type === 'slider') {
      var track = $('.track', node), drag = function (ev) {
        var r = track.getBoundingClientRect(), val = clamp(Math.round((ev.clientX - r.left) / r.width * 100 / 5) * 5, 0, 100);
        if (val !== it.value) { it.value = val; self.paintSlider(node, val); it.set(val); }
      };
      track.addEventListener('pointerdown', function (ev) { self.setFocus(i, true); track.setPointerCapture(ev.pointerId); drag(ev); track.onpointermove = drag; });
      track.addEventListener('pointerup', function () { track.onpointermove = null; });
      node.addEventListener('click', function (ev) { if (!track.contains(ev.target)) { self.setFocus(i, true); if (it.ok) it.ok(); } });
    } else if (it.type === 'phases') {
      node.addEventListener('click', function (ev) {
        var b = ev.target.closest('button'); self.setFocus(i, true);
        if (b && !b.disabled) { sound.play('tick'); it.set(b.getAttribute('data-key')); }
      });
    } else if (it.type === 'field') {
      var input = $('input', node);
      input.addEventListener('input', function () { it.value = input.value; if (it.onInput) it.onInput(input.value); });
      node.addEventListener('click', function () { self.setFocus(i); });
    } else node.addEventListener('click', function () { self.setFocus(i, true); self.key('ok'); });
    return node;
  };
  Sheet.prototype.paintSlider = function (node, val) {
    $('.fill', node).style.width = val + '%'; $('.knob', node).style.left = val + '%'; $('.num', node).textContent = val;
  };
  Sheet.prototype.setFocus = function (i, quiet) {
    var rows = this.list.children;
    if (this.focus >= 0 && rows[this.focus]) rows[this.focus].classList.remove('focus');
    this.focus = i;
    if (i < 0 || !rows[i]) return;
    rows[i].classList.add('focus');
    if (!quiet && rows[i].scrollIntoView) rows[i].scrollIntoView({ block: 'nearest' });
    var input = $('input', rows[i]);
    if (input) { if (document.activeElement !== input) input.focus(); }
    else if (document.activeElement && document.activeElement.tagName === 'INPUT') document.activeElement.blur();
  };
  Sheet.prototype.step = function (dlt) {
    var f = this.focusables(), at = f.indexOf(this.focus), next = at + dlt;
    if (next < 0 || next >= f.length) { sound.play('nudge'); return; }
    this.setFocus(f[next]); sound.play('tick');
  };
  Sheet.prototype.key = function (a) {
    var it = this.items[this.focus], node = this.list.children[this.focus];
    if (a === 'up') return this.step(-1);
    if (a === 'down') return this.step(1);
    if (a === 'home' || a === 'end' || a === 'pgl' || a === 'pgr') {          // first and last line of the sheet
      var f = this.focusables(), to = f[a === 'home' || a === 'pgl' ? 0 : f.length - 1];
      if (to != null && to !== this.focus) { this.setFocus(to); sound.play('tick'); }
      return;
    }
    if (a === 'back' || a === 'menu') return popLayer();
    if (!it) return;
    if (a === 'left' || a === 'right') {
      var dir = a === 'left' ? -1 : 1;
      if (it.type === 'slider') {
        var val = clamp(it.value + dir * 5, 0, 100);
        if (val !== it.value) { it.value = val; this.paintSlider(node, val); it.set(val); sound.play('tick'); } else sound.play('nudge');
      } else if (it.type === 'choice' || it.type === 'phases') {
        var opts = it.options.filter(function (o) { return !o.off; }), at = 0;
        opts.forEach(function (o, k) { if (o.key === it.value) at = k; });
        var next = it.type === 'choice' ? mod(at + dir, opts.length) : clamp(at + dir, 0, opts.length - 1);
        if (opts[next].key !== it.value) { sound.play('tick'); it.set(opts[next].key); } else sound.play('nudge');
      } else if (it.type === 'toggle') { if (it.on !== (dir > 0)) { sound.play('tick'); it.set(dir > 0); } }
      return;
    }
    if (a === 'ok') {
      if (it.type === 'toggle') { sound.play('tick'); it.set(!it.on); }
      else if (it.type === 'choice') this.key('right');
      else if (it.type === 'slider') { if (it.ok) it.ok(); }
      else if (it.type === 'field') { if (it.enter) it.enter(); }
      else if (it.run) { sound.play('tick'); it.run(this); }
    }
  };
  Sheet.prototype.char = function (ch) {              // a letter jumps to the first row that starts with it
    if (this.items[this.focus] && this.items[this.focus].type === 'field') return false;
    var c = ch.toLowerCase(), f = this.focusables(), self = this, hit = -1;
    f.forEach(function (i) { var it = self.items[i], name = (it.net ? it.net.ssid : it.label || '').toLowerCase(); if (hit < 0 && i !== self.focus && name.charAt(0) === c) hit = i; });
    if (hit >= 0) { this.setFocus(hit); sound.play('tick'); }
    return true;
  };

  /* ---- a card in the middle: "Starting …" and yes/no questions ---- */
  function Card(def) {
    this.def = def; this.focus = 0;
    this.el = el('div', 'cardwrap');
    this.el.innerHTML = '<div class="card" role="dialog">' + (def.wait ? '<div class="moonwait"></div>' : '') + '<div class="text"><h3></h3><p></p><div class="btns"></div></div></div>';
    this.set(def.title, def.text, def.buttons || []);
    var self = this;
    this.el.addEventListener('click', function (ev) { if (ev.target === self.el && !def.locked) popLayer(); });
  }
  Card.prototype.set = function (title, text, buttons, state) {
    var self = this;
    $('h3', this.el).textContent = title; $('p', this.el).textContent = text || '';
    var moon = $('.moonwait', this.el); if (moon) { moon.classList.toggle('done', state === 'done'); moon.classList.toggle('fail', state === 'fail'); }
    this.buttons = buttons; this.focus = 0;
    var box = $('.btns', this.el); box.innerHTML = '';
    buttons.forEach(function (b, i) {
      var node = el('button', 'btn' + (b.danger ? ' danger' : '') + (i === self.focus ? ' focus' : ''), esc(b.label)); node.type = 'button';
      node.addEventListener('click', function (ev) { ev.stopPropagation(); b.run(); });
      node.addEventListener('pointermove', function () { if (S.input === 'mouse') self.setFocus(i); });
      box.appendChild(node);
    });
    box.hidden = !buttons.length;
  };
  Card.prototype.setFocus = function (i) {
    var nodes = this.el.querySelectorAll('.btn');
    this.focus = clamp(i, 0, Math.max(0, nodes.length - 1));
    for (var k = 0; k < nodes.length; k++) nodes[k].classList.toggle('focus', k === this.focus);
  };
  Card.prototype.key = function (a) {
    if (a === 'left' || a === 'up') { this.setFocus(this.focus - 1); sound.play('tick'); }
    else if (a === 'right' || a === 'down') { this.setFocus(this.focus + 1); sound.play('tick'); }
    else if (a === 'ok') { if (this.buttons[this.focus]) this.buttons[this.focus].run(); }
    else if (a === 'back' || a === 'menu') { if (this.def.locked && !this.buttons.length) return; popLayer(); }
  };

  /* ---- search: type, pick, open ---- */
  function Search(first) {
    var self = this;
    this.focus = 0; this.found = [];
    this.el = el('div', 'search');
    this.el.innerHTML = '<div class="box">' + YM.glyph('search') + '<input type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Search games and apps" aria-label="Search"></div><div class="results"></div>';
    this.input = $('input', this.el); this.results = $('.results', this.el);
    this.input.value = first || '';
    this.input.addEventListener('input', function () { self.focus = 0; self.render(); });
    setTimeout(function () { self.input.focus(); var n = self.input.value.length; try { self.input.setSelectionRange(n, n); } catch (e) { /* fine */ } }, 30);
    this.render();
    if (YM.finder) YM.finder.attach(this);
  }
  function score(item, q) {
    var name = item.title.toLowerCase(), words = name.split(/[\s\-_.]+/);
    if (name === q) return 100;
    if (name.indexOf(q) === 0) return 80;
    for (var i = 0; i < words.length; i++) if (words[i].indexOf(q) === 0) return 60;
    if (name.indexOf(q) >= 0) return 40;
    if (item.zh && item.zh.indexOf(q) >= 0 || YM.ZH[item.title] && YM.ZH[item.title].indexOf(q) >= 0) return 50;
    var k = 0; for (var c = 0; c < name.length && k < q.length; c++) if (name.charAt(c) === q.charAt(k)) k++;
    return k === q.length && q.length > 1 ? 10 : 0;
  }
  Search.prototype.render = function () {
    var self = this, q = this.input.value.trim().toLowerCase(), all = Object.keys(S.items).map(function (id) { return S.items[id]; });
    var hits = all.map(function (it) { return { it: it, s: q ? score(it, q) : (it.kind === 'game' ? 2 : 1) }; }).filter(function (h) { return h.s > 0; });
    hits.sort(function (x, y) { return y.s - x.s || x.it.title.localeCompare(y.it.title); });
    this.found = hits.slice(0, 40).map(function (h) { return h.it; });
    if (YM.finder) this.found = YM.finder.merge(this, q, this.found);
    this.results.innerHTML = '';
    if (!this.found.length) { this.results.appendChild(el('div', 'empty', 'Nothing found for "' + esc(this.input.value.trim()) + '".')); return; }
    this.focus = clamp(this.focus, 0, this.found.length - 1);
    this.found.forEach(function (it, i) {
      var node = el('div', 'item' + (i === self.focus ? ' focus' : ''),
        '<span class="ico">' + (it.kind === 'game' && !it.icon ? YM.glyph('gamepad') : iconHtml(it)) + '</span><span class="label">' + esc(it.title) + zh(it.title, it.zh) + '</span><span class="value">' + esc(it.tag || { game: 'Game', app: 'App', place: 'Folder', action: 'Tool' }[it.kind] || '') + '</span>');
      node.addEventListener('click', function () { self.focus = i; self.key('ok'); });
      node.addEventListener('pointermove', function () { if (S.input === 'mouse' && self.focus !== i) { self.focus = i; self.mark(); } });
      self.results.appendChild(node);
    });
  };
  Search.prototype.mark = function () {
    var nodes = this.results.children;
    for (var i = 0; i < nodes.length; i++) nodes[i].classList.toggle('focus', i === this.focus);
    if (nodes[this.focus] && nodes[this.focus].scrollIntoView) nodes[this.focus].scrollIntoView({ block: 'nearest' });
  };
  Search.prototype.key = function (a) {
    if (a === 'up' || a === 'down') {
      var next = this.focus + (a === 'up' ? -1 : 1);
      if (next < 0 || next >= this.found.length) { sound.play('nudge'); return; }
      this.focus = next; this.mark(); sound.play('tick');
    } else if (a === 'ok') { var it = this.found[this.focus]; if (it && it.keep) it.find(); else if (it) { popLayer(true); if (it.find) it.find(); else openTile(it); } }
    else if (a === 'back' || a === 'menu') popLayer();
  };
  Search.prototype.typing = true;

  /* ================================================================ what the sheets hold */
  function setStatus(path, value) {                 // show a change at once; the real value follows from the computer
    var o = S.status; if (!o) return;
    for (var i = 0; i < path.length - 1; i++) { o = o[path[i]]; if (!o) return; }
    o[path[path.length - 1]] = value;
    renderStatus();
  }
  function after(promise, sheet, okWords) {
    return promise.then(function (res) {
      if (res && res.ok === false && (res.error || res.words)) toast(res.error || res.words, 3600);
      else if (okWords) toast(okWords);
      refreshStatus(350);
      if (sheet && sheet.render && S.layers.indexOf(sheet) >= 0) sheet.render();
      return res;
    });
  }

  var PHASE_WORDS = { crescent: 'Quiet', half: 'Balanced', gibbous: 'Fast' };

  function openQuick() {
    if (top() && top().def && top().def.id === 'quick') return;
    if (YM.lock && YM.lock.stop(openQuick)) return;
    sound.play('sheet');
    pushLayer(new Sheet({ id: 'quick', title: 'Quick settings', items: function (sheet) {
      var s = S.status || {}, out = [], w = s.wifi;
      if (w && w.device) {
        out.push({ type: 'action', icon: YM.wifiGlyph(w.on ? (w.ssid ? signalLevel(w.signal) : 0) : -1), label: 'Wi-Fi',
                   value: !w.on ? 'Off' : w.ssid || 'Not connected', chevron: true, run: openWifi });
      } else if (w && w.wired) out.push({ type: 'note', text: 'Connected by cable.' });
      if (s.bluetooth) {
        out.push({ type: 'toggle', icon: YM.glyph('headset'), label: 'Bluetooth', on: s.bluetooth.on,
                   sub: s.bluetooth.on && s.bluetooth.connected.length ? s.bluetooth.connected.join(', ') : '',
                   set: function (on) { setStatus(['bluetooth', 'on'], on); sheet.render(); after(api.setBluetooth(on), sheet); } });
      }
      if (s.volume || s.brightness != null) out.push({ type: 'head', label: 'Sound and screen' });
      if (s.volume) {
        out.push({ type: 'slider', icon: YM.volumeGlyph(s.volume.level, s.volume.muted), label: 'Sound', sub: s.volume.muted ? 'Muted' : '', value: s.volume.muted ? 0 : s.volume.level,
                   set: function (val) { S.status.volume.level = val; S.status.volume.muted = false; renderStatus(); api.setVolume(val); refreshStatus(900); },
                   ok: function () { var m = !S.status.volume.muted; setStatus(['volume', 'muted'], m); sheet.render(); after(api.setMute(m), sheet); } });
      }
      if (s.brightness != null) {
        out.push({ type: 'slider', icon: YM.glyph('sun'), label: 'Brightness', value: s.brightness,
                   set: function (val) { val = Math.max(5, val); S.status.brightness = val; api.setBrightness(val); refreshStatus(900); } });
      }
      if (s.profile) {
        var have = s.profiles || ['crescent', 'half', 'gibbous'];
        out.push({ type: 'head', label: 'Power mode' });
        out.push({ type: 'phases', label: 'Power mode', value: s.profile,
                   options: ['crescent', 'half', 'gibbous'].map(function (k) { return { key: k, label: PHASE_WORDS[k], off: have.indexOf(k) < 0 }; }),
                   set: function (k) { setStatus(['profile'], k); sheet.render(); after(api.setProfile(k), sheet); } });
      }
      if (s.gameMode != null) {
        out.push({ type: 'toggle', icon: YM.glyph('gamepad'), label: 'Game mode', sub: 'Drops effects and runs at full speed', on: !!s.gameMode,
                   set: function (on) { setStatus(['gameMode'], on); sheet.render(); after(api.setGameMode(on), sheet); } });
      }
      if (s.battery) out.push({ type: 'note', text: 'Battery ' + (s.battery.words || s.battery.percent + '%') });
      if (S.mode !== 'linux') out.push({ type: 'note', text: S.mode === 'demo' ? 'Test menu: these switches change a stand-in computer, not this one.' : 'Test computer: sound and battery are real. Wi-Fi, Bluetooth, power mode and game mode are stand-ins.' });
      return out;
    } }));
  }

  var wifi = { list: [], on: true, scanning: false, error: false };
  function loadWifi(sheet, rescan) {
    wifi.scanning = true; if (sheet) sheet.render();
    return api.wifiList(rescan).then(function (res) {
      wifi.scanning = false; wifi.on = !!res.on; wifi.list = res.networks || []; wifi.error = !!res.error; wifi.blocked = res.blocked || null;
      if (sheet && S.layers.indexOf(sheet) >= 0) sheet.render();
    });
  }
  function joinWifi(net, password, sheet) {
    net.joining = true; sheet.busy = true; sheet.render();
    return api.wifiJoin(net, password).then(function (res) {
      net.joining = false; sheet.busy = false;
      if (res.result === 'ok' || res.ok && !res.result) { sound.play('done'); toast(res.words || 'Joined ' + net.ssid + '.'); }
      else if (res.result === 'needs-password') { if (S.layers.indexOf(sheet) >= 0) sheet.render(); openPassword(net, sheet, ''); return; }
      else if (res.result === 'wrong-password' || res.result === 'bad-password') { if (S.layers.indexOf(sheet) >= 0) sheet.render(); openPassword(net, sheet, res.words || 'That password did not work.'); return; }
      else { sound.play('nudge'); toast(res.words || res.error || 'Could not join ' + net.ssid + '.', 4200); }
      refreshStatus(200);
      return loadWifi(sheet, false);
    });
  }
  function openWifi() {
    if (YM.lock && YM.lock.stop(openWifi)) return;
    sound.play('sheet');
    var sheet = pushLayer(new Sheet({ id: 'wifi', title: 'Wi-Fi', items: function (self) {
      var out = [{ type: 'toggle', icon: YM.wifiGlyph(wifi.on ? 3 : -1), label: 'Wi-Fi', on: wifi.on, set: function (on) {
        wifi.on = on; if (!on) wifi.list = []; setStatus(['wifi', 'on'], on); self.render();
        after(api.wifiPower(on), null).then(function () { return loadWifi(self, on); });
      } }];
      if (wifi.blocked === 'hard') out.push({ type: 'note', warn: true, text: 'Airplane mode is on. Press the airplane key on the keyboard to turn radios back on.' });
      if (wifi.error) out.push({ type: 'note', warn: true, text: 'The network service did not answer.' });
      if (wifi.on) {
        out.push({ type: 'head', label: wifi.scanning ? 'Looking for networks' : 'Networks', busy: wifi.scanning });
        wifi.list.forEach(function (net) {
          out.push({ type: 'net', net: net, run: function () {
            if (net.active) { toast('Already on ' + net.ssid + '.'); return; }
            if (net.secure && !net.known) openPassword(net, self, ''); else joinWifi(net, '', self);
          } });
        });
        if (!wifi.list.length && !wifi.scanning) out.push({ type: 'note', text: 'No networks in reach.' });
        out.push({ type: 'action', icon: YM.glyph('restart'), label: 'Look again', run: function () { loadWifi(self, true); } });
        if (wifi.list.some(function (n) { return n.active; })) {
          out.push({ type: 'action', icon: YM.glyph('unlink'), label: 'Leave this network', run: function () { after(api.wifiLeave(), null).then(function () { return loadWifi(self, false); }); } });
        }
      }
      if (S.mode !== 'linux') out.push({ type: 'note', text: 'Test: these networks are stand-ins. On Yutu this list is what the computer finds.' });
      return out;
    } }));
    loadWifi(sheet, false).then(function () { return loadWifi(sheet, true); });
  }
  function openPassword(net, wifiSheet, problem) {
    var state = { value: '', show: false };
    sound.play('sheet');
    var submit = function () {
      if (!state.value) { sound.play('nudge'); return; }
      popLayer(true); joinWifi(net, state.value, wifiSheet);
    };
    pushLayer(new Sheet({ id: 'password', title: 'Password', start: 0, items: function (self) {
      var out = [];
      if (problem) out.push({ type: 'note', warn: true, text: problem });
      out.push({ type: 'note', text: 'Type the password for "' + net.ssid + '", then press Enter.' });
      out.push({ type: 'field', icon: YM.glyph('lock'), label: 'Password', password: !state.show, value: state.value, onInput: function (val) { state.value = val; }, enter: submit });
      out.push({ type: 'toggle', label: 'Show the password', on: state.show, set: function (on) { state.show = on; self.render(); } });
      out.push({ type: 'action', icon: YM.glyph('check'), label: 'Join', run: submit });
      return out;
    } }));
  }

  function openAppearance() {
    if (YM.lock && YM.lock.stop(openAppearance)) return;
    sound.play('sheet');
    var change = function (sheet, keyName, val) {
      S.settings[keyName] = val;
      if (keyName === 'depth') measure();
      applySettings(); placeAll(); sheet.render(); savePrefsSoon();
    };
    pushLayer(new Sheet({ id: 'appearance', title: 'Appearance', items: function (sheet) {
      var st = S.settings;
      return [
        { type: 'action', icon: YM.glyph('palette'), label: 'Look studio', sub: '3D or 2D, colours, words, 3D things, start-up (F4)', run: function () { popLayer(true); YM.studio.show(true); } },
        { type: 'choice', icon: YM.glyph('gear'), label: 'Menu style', sub: 'F3 changes it too', value: st.mode, options: [{ key: 'game', label: 'Game menu' }, { key: 'office', label: 'Office desktop' }], set: function (k) { change(sheet, 'mode', k); applyMode(); } },
        { type: 'choice', icon: YM.glyph('palette'), label: 'Look', value: st.look, options: YM.LOOK_ORDER.map(function (k) { return { key: k, label: YM.LOOKS[k].name }; }), set: function (k) { change(sheet, 'look', k); if (YM.studio) YM.studio.pair(); } },
        { type: 'choice', icon: YM.glyph('app'), label: 'Tile finish', value: st.material, options: YM.MATERIALS.map(function (k) { return { key: k, label: YM.MATERIAL_WORDS[k] }; }), set: function (k) { change(sheet, 'material', k); } },
        { type: 'head', label: 'Extras' },
        { type: 'toggle', label: 'Chinese captions', sub: 'Chinese names and the lunar date', on: st.captions, set: function (on) { change(sheet, 'captions', on); updateTitle(false); renderStatus(); } },
        { type: 'toggle', label: 'Animated background', sub: 'Off shows a still picture and saves power', on: st.moving, set: function (on) { change(sheet, 'moving', on); } },
        { type: 'toggle', label: 'Sounds', sub: 'A soft knock when you move', on: st.sounds, set: function (on) { change(sheet, 'sounds', on); } },
        { type: 'toggle', label: 'Hand gestures', sub: 'Camera, only while the menu shows', on: st.gestures, set: function (on) { change(sheet, 'gestures', on); YM.senses.set(S.settings); } },
        { type: 'toggle', label: 'Kristal tracking', sub: 'Our own model steadies the pointer (new: try it)', on: st.kristalTrack, set: function (on) { change(sheet, 'kristalTrack', on); YM.senses.set(S.settings); } },
        { type: 'choice', icon: YM.glyph('gear'), label: 'Look to point', sub: 'Rest on a thing to press it', value: st.look2, options: [{ key: 'off', label: 'Off' }, { key: 'head', label: 'Head' }, { key: 'eyes', label: 'Eyes' }], set: function (k) { change(sheet, 'look2', k); YM.senses.set(S.settings); } },
        { type: 'action', icon: YM.glyph('search'), label: 'Camera tracking screen', sub: 'See what the camera sees, and calibrate', run: function () { location.href = 'lab.html'; } },
        { type: 'toggle', label: 'Kristal voice', sub: 'Microphone, only while the menu shows', on: st.voice, set: function (on) { change(sheet, 'voice', on); YM.senses.set(S.settings); } },
        { type: 'toggle', label: 'Say “Crystal” first', sub: 'So room noise is ignored', on: st.voiceName, set: function (on) { change(sheet, 'voiceName', on); YM.senses.set(S.settings); } },
        { type: 'toggle', label: 'Seasonal looks', sub: 'Small things that follow the calendar', on: YM.seasons.on(), set: function (on) { YM.seasons.set(on); sheet.render(); } },
        { type: 'toggle', label: 'On-screen arrows', sub: 'A four-way arrow for touch screens', on: st.pad, set: function (on) { change(sheet, 'pad', on); } }
      ].concat(YM.access ? YM.access.rows(sheet) : []);
    } }));
  }

  function openMenu() {
    sound.play('sheet');
    pushLayer(new Sheet({ id: 'menu', title: 'Menu', items: function () {
      var out = [
        { type: 'action', icon: YM.glyph('search'), label: 'Search', run: function () { popLayer(true); openSearch(''); } },
        { type: 'action', icon: YM.glyph('plus'), label: 'Link a tile', run: function () { popLayer(true); openLink(0); } },
        { type: 'action', icon: YM.glyph('desktop'), label: 'Go to desktop', run: goDesktop },
        { type: 'action', icon: YM.glyph('folder'), label: 'Folders', run: function () { popLayer(true); YM.folders.manage(); } },
        { type: 'action', icon: YM.glyph('app'), label: 'Players', run: function () { popLayer(true); YM.people.show(); } },
        { type: 'action', icon: YM.glyph('gamepad'), label: 'Surprise me', run: function () { popLayer(true); YM.shelf.show(); } },
        { type: 'action', icon: YM.glyph('gamepad'), label: 'Two players', run: function () { popLayer(true); YM.padtest.twoPlayers(); } },
        { type: 'action', icon: YM.glyph('gamepad'), label: 'Controller tester', run: function () { popLayer(true); YM.padtest.tester(); } },
        { type: 'action', icon: YM.glyph('sleep'), label: 'Sleep timer', run: function () { popLayer(true); YM.sleeptimer.open(); } },
        { type: 'action', icon: YM.glyph('lock'), label: 'Grown-up lock', run: function () { popLayer(true); YM.lock.settings(); } },
        { type: 'action', icon: YM.glyph('restart'), label: 'Save copies', chevron: true, run: function open() { if (YM.people.guest()) { toast('Save copies are not available in guest mode.', 3000); return; } if (YM.lock && YM.lock.stop(open)) return; YM.saves.open(); } },
        { type: 'action', icon: YM.glyph('plus'), label: 'Memory stick', chevron: true, run: function open() { if (YM.people.guest()) { toast('The memory stick is not available in guest mode.', 3000); return; } if (YM.lock && YM.lock.stop(open)) return; YM.stick.open(); } },
        { type: 'action', icon: YM.glyph('palette'), label: 'Appearance', chevron: true, run: openAppearance },
        { type: 'action', icon: YM.glyph('gear'), label: 'Quick settings', chevron: true, run: openQuick },
        { type: 'action', icon: YM.glyph('restart'), label: 'Downloads and updates', run: function () { popLayer(true); YM.care.updates(); } },
        { type: 'action', icon: YM.glyph('gear'), label: 'Something is wrong', run: function () { popLayer(true); YM.care.wrong(); } },
        { type: 'action', icon: YM.glyph('app'), label: 'Computer health', run: function () { popLayer(true); YM.health.open(); } },
        { type: 'action', icon: YM.glyph('sleep'), label: 'Moon calendar', run: function () { popLayer(true); YM.mooncal.open(); } },
        { type: 'head', label: 'Power' },
        { type: 'action', icon: YM.glyph('sleep'), label: 'Sleep', run: function () { askPower('sleep'); } },
        { type: 'action', icon: YM.glyph('restart'), label: 'Restart', run: function () { askPower('restart'); } },
        { type: 'action', icon: YM.glyph('power'), label: 'Shut down', danger: true, run: function () { askPower('shutdown'); } }
      ];
      if (S.mode !== 'linux') out.push({ type: 'note', text: 'Test menu: Sleep, Restart and Shut down only pretend here.' });
      return out;
    } }));
  }

  var POWER = {
    sleep: { title: 'Put the computer to sleep?', text: 'Everything stays open and comes back when you wake it.', yes: 'Sleep' },
    restart: { title: 'Restart the computer?', text: 'Anything not saved will be lost.', yes: 'Restart' },
    shutdown: { title: 'Shut down the computer?', text: 'Anything not saved will be lost.', yes: 'Shut down' }
  };
  function askPower(what) {
    if (YM.lock && YM.lock.stop(function () { askPower(what); })) return;
    var p = POWER[what];
    pushLayer(new Card({ title: p.title, text: p.text, buttons: [
      { label: 'Cancel', run: function () { popLayer(); } },
      { label: p.yes, danger: what !== 'sleep', run: function () {
        popLayer(true);
        api.power(what).then(function (res) {
          if (res.simulated) { closeLayers(); toast('Test menu: on Yutu the computer would ' + (what === 'sleep' ? 'go to sleep' : what === 'restart' ? 'restart' : 'shut down') + ' now.', 4200); }
          else if (!res.ok) toast(res.error || 'That did not work.', 4200);
          else closeLayers();
        });
      } }
    ] }));
  }

  function rebuildRow(r, focusId) {
    var row = S.rows[r];
    fillRow();
    if (focusId) { var at = row.ids.indexOf(focusId); if (at >= 0) row.pos = at; }
    placeAll(); updateTitle(false); savePrefsSoon();
  }
  function openLink(r) {
    var row = S.rows[r];
    sound.play('sheet');
    pushLayer(new Sheet({ id: 'link', title: 'Link a tile', zh: YM.ZH['Link a tile'], items: function () {
      var taken = {}; S.rows.forEach(function (rw) { rw.ids.forEach(function (id) { taken[id] = 1; }); });
      if (YM.folders) YM.folders.list().forEach(function (f) { f.ids.forEach(function (id) { taken[id] = 1; }); });
      var free = Object.keys(S.items).map(function (id) { return S.items[id]; }).filter(function (it) { return !taken[it.id]; });
      free.sort(function (x, y) { return x.title.localeCompare(y.title); });
      if (!free.length) return [{ type: 'note', text: 'Everything is already linked. Install a game and it shows up here.' }];
      var out = [{ type: 'note', text: 'Pick what the new window opens. Press a letter to jump to it.' }];
      free.forEach(function (it) {
        out.push({ type: 'action', icon: it.kind === 'game' && !it.icon ? YM.glyph('gamepad') : iconHtml(it), label: it.title, zh: it.zh, value: { game: 'Game', app: 'App', place: 'Folder', action: 'Tool' }[it.kind],
                   run: function () { row.ids.push(it.id); closeLayers(); S.row = r; rebuildRow(r, it.id); sound.play('done'); toast('Linked ' + it.title + '.'); } });
      });
      return out;
    } }));
  }

  function openTileMenu(item) {
    if (item.kind === 'link') { openLink(S.row); return; }
    var r = S.row, row = S.rows[r], at = row.ids.indexOf(item.id);
    sound.play('sheet');
    pushLayer(new Sheet({ id: 'tile', title: item.title, zh: item.zh || YM.ZH[item.title] || ' ', items: function () {
      var out = [{ type: 'action', icon: YM.glyph('check'), label: 'Open', run: function () { closeLayers(); openTile(item); } }];
      // after a move the sheet is drawn again, so "Move left" goes away at the start of the row (pressing it there again
      // used to splice at -1 and send the tile to the far end), and the same row stays chosen while there is one
      var moved = function (sheet, label) { rebuildRow(r, item.id); sheet.render(); var j = sheet.items.map(function (x) { return x.label; }).indexOf(label); sheet.setFocus(j >= 0 ? j : 0, true); };
      if (at > 0) out.push({ type: 'action', icon: YM.glyph('chevL'), label: 'Move left', run: function (sheet) { if (at <= 0) return; row.ids.splice(at, 1); row.ids.splice(at - 1, 0, item.id); at--; moved(sheet, 'Move left'); } });
      if (at >= 0 && at < row.ids.length - 1) out.push({ type: 'action', icon: YM.glyph('chevR'), label: 'Move right', run: function (sheet) { if (at < 0 || at >= row.ids.length - 1) return; row.ids.splice(at, 1); row.ids.splice(at + 1, 0, item.id); at++; moved(sheet, 'Move right'); } });
      if (YM.folders && (item.kind === 'app' || item.kind === 'game')) out.push({ type: 'action', icon: YM.glyph('folder'), label: 'Put in a folder', run: function () { closeLayers(); YM.folders.pick(item.id); } });
      if (YM.notes && item.kind === 'game') out.push(YM.notes.row(item));
      if (at >= 0) out.push({ type: 'action', icon: YM.glyph('unlink'), label: 'Remove from the home screen', danger: true, run: function () { row.ids.splice(at, 1); closeLayers(); rebuildRow(r); toast(item.title + ' was taken off the home screen. It is still on the computer.'); } });
      return out;
    } }));
  }

  function openSearch(first) {
    if (top() && top().typing) return;
    sound.play('sheet');
    pushLayer(new Search(first));
  }

  /* Picking a panel in the sliding row: it steps aside and its own short menu comes out beside it. */
  function openPick(item) {
    var about = false;
    sound.play('sheet');
    var sheet = new Sheet({ id: 'pick', title: item.title, zh: item.zh || YM.ZH[item.title] || ' ', items: function (me) {
      var out = [
        { type: 'action', label: 'Start', zh: '开始', run: function () { closeLayers(); openTile(item, true); } },
        { type: 'action', label: 'Options', zh: '设置', run: function () { closeLayers(); openTileMenu(item); } },
        { type: 'action', label: 'About', zh: '关于', run: function () { about = !about; me.render(); } },
        { type: 'action', label: 'Back', zh: '返回', run: function () { popLayer(); } }];
      if (about) out.push({ type: 'note', text: infoLine(item) || item.title });
      if (YM.notes && item.kind === 'game' && YM.notes.line(item.id)) out.push({ type: 'note', text: YM.notes.line(item.id) });
      return out;
    } });
    sheet.el.classList.add('pick');
    sheet.onClose = function () { S.picked = false; document.body.classList.remove('picking'); };
    S.picked = true; document.body.classList.add('picking');
    pushLayer(sheet);
  }

  /* ================================================================ opening things */
  function openTile(item, chosen) {
    if (!item) return;
    if (item.kind === 'link') return openLink(S.row);
    if (home().strip && !chosen && !S.layers.length && !S.flying && !S.desktop) return openPick(item);
    if (item.kind === 'folder') { closeLayers(); if (YM.folders) YM.folders.open(item.id); return; }
    if (item.kind === 'action') {
      if (item.action === 'desktop') return goDesktop();
      if (item.action === 'appearance') return openAppearance();
      if (item.action === 'search') return openSearch('');
      if (item.action === 'quick') return openQuick();
      return;
    }
    if (S.flying) return;
    sound.play('open');
    var flew = flyOpen(item);
    S.flying = !!flew;
    setTimeout(function () { S.flying = false; start(item, flew); }, flew ? 1000 : 0);
  }
  /* Sends the item's panel to the middle of the screen and the rest away. Returns how to bring them back. */
  function flyOpen(item) {
    if (document.body.classList.contains('no-motion') || document.body.classList.contains('office') || S.desktop || S.layers.length) return null;
    var t = home().tiles.filter(function (x) { return x.item.id === item.id; })[0], page = t && t.el.parentNode;
    if (!page || !page.parentNode) return null;
    var a = t.el.getBoundingClientRect(), b = D.stage.getBoundingClientRect();
    t.el.style.setProperty('--fx', (b.left + b.width / 2 - a.left - a.width / 2).toFixed(0) + 'px');
    t.el.style.setProperty('--fy', (b.top + b.height / 2 - a.top - a.height / 2).toFixed(0) + 'px');
    page.classList.add('launching'); t.el.classList.add('flying'); document.body.classList.add('opening');
    return function () {
      document.body.classList.remove('opening'); t.el.classList.remove('flying'); page.classList.remove('launching');
      page.classList.remove('from-r', 'from-l'); page.classList.add('landing');
      setTimeout(function () { page.classList.remove('landing'); }, 1100);
    };
  }
  function start(item, land) {
    var card = pushLayer(new Card({ wait: true, locked: true, title: 'Starting ' + item.title, text: (item.kind === 'game' && YM.notes && YM.notes.line(item.id)) || (item.kind === 'game' ? 'Game mode comes on by itself.' : '') }));
    if (land) card.onClose = land;
    if (YM.teaload && item.kind === 'game') YM.teaload.dress(card.el);
    var close = function () { if (S.layers.indexOf(card) >= 0) { while (top() !== card) popLayer(true); popLayer(true); } };
    var tea = !!(YM.teaload && item.kind === 'game');
    api.launch(item.id, tea).then(function (res) {
      if (res.ok && YM.extras) YM.extras.played(item.id);
      if (S.layers.indexOf(card) < 0) { if (res.follow) api.act('care-loaded'); return; }
      if (res.ok && res.follow && tea) {
        /* the launcher reports how far the game has got: the cup follows it, then the menu steps aside */
        YM.teaload.follow(card.el, function () { return api.act('care-launch-progress'); }, function () {
          sound.play('done'); api.act('care-loaded'); setTimeout(close, 300);
        });
        return;
      }
      if (res.ok) {
        sound.play('done');
        card.set(res.simulated ? item.title + ' would open now' : item.title + ' is open', res.simulated ? 'This is the test menu with a stand-in computer, so nothing was started. On Yutu the menu steps aside and the program comes to the front.' : (res.words || ''), [], 'done');
        setTimeout(close, res.simulated ? 2600 : 1100);
      } else {
        sound.play('nudge');
        card.set(item.title + ' did not start', res.error || 'The computer gave no reason.', [
          { label: 'Try again', run: function () { close(); openTile(item, true); } }, { label: 'Close', run: close }], 'fail');
      }
    });
  }

  /* ================================================================ the desktop */
  function renderDesktopBar() {
    var bar = $('#desktop .bar .r'); if (bar) bar.innerHTML = statusHtml();
  }
  function goDesktop() {
    if (YM.lock && YM.lock.stop(goDesktop)) return;
    closeLayers();
    if (S.features.realDesktop) { api.desktop().then(function (res) { if (!res.ok) toast(res.error || 'Could not switch to the desktop.', 4000); }); return; }
    sound.play('row');
    var d = D.desktop, apps = home().ids.map(function (id) { return S.items[id]; }).filter(function (it) { return it && it.kind !== 'action'; }).slice(0, 7);
    d.innerHTML = '<div class="bar"><div class="l"><span class="chip"><span>玉</span><span>兔</span></span><span>Desktop</span></div><div class="r"></div></div>' +
      '<div class="mid"><div class="window"><div class="titlebar">Desktop (stand-in for the test)</div><div class="body"><h3>This is where your desktop is</h3>' +
      '<p>On Yutu the game menu steps aside here and you are on your normal desktop: the bar, the dock, your windows. One key brings the game menu back. The dock below works in this test too.</p>' +
      '<button type="button" class="back">Back to the game menu</button></div></div></div><div class="dock"></div>';
    var dock = $('.dock', d);
    apps.forEach(function (it) {
      var b = el('button', '', iconHtml(it)); b.type = 'button'; b.title = it.title; b.setAttribute('aria-label', it.title);
      b.addEventListener('click', function () { leaveDesktop(); openTile(it); });
      dock.appendChild(b);
    });
    dock.appendChild(el('span', 'sep'));
    var m = el('button', 'menu', YM.glyph('gamepad')); m.type = 'button'; m.title = 'Game menu'; m.setAttribute('aria-label', 'Game menu');
    m.addEventListener('click', leaveDesktop); dock.appendChild(m);
    $('.back', d).addEventListener('click', leaveDesktop);
    S.desktop = true; d.hidden = false; renderDesktopBar();
    document.body.classList.add('at-desktop'); placeAll();
    requestAnimationFrame(function () { requestAnimationFrame(function () { d.classList.add('open'); }); });
  }
  function leaveDesktop() {
    if (!S.desktop) return;
    S.desktop = false; D.desktop.classList.remove('open');
    document.body.classList.remove('at-desktop');
    setTimeout(function () { if (!S.desktop) D.desktop.hidden = true; }, 320);
    placeAll(); updateTitle(true); sound.play('row');
  }

  /* ================================================================ input */
  function setInput(kind) {
    if (S.input === kind) return;
    S.input = kind;
    document.body.classList.remove('input-keys', 'input-pad', 'input-mouse');
    document.body.classList.add('input-' + kind);
    if (kind !== 'mouse' && S.hover) { untilt(S.hover); S.hover = null; updateTitle(false); }
    renderHints();
    S.layers.forEach(function (l) { var f = l.el && $('footer', l.el); if (f) f.innerHTML = sheetHints(); });
  }

  function flashPad(a) {
    var b = $('#pad button[data-act="' + a + '"]'); if (!b) return;
    b.classList.add('on'); clearTimeout(b._t); b._t = setTimeout(function () { b.classList.remove('on'); }, 150);
  }

  /* the whole menu larger or smaller, a tenth at a time (the hand gesture); not saved, so a restart is back to normal */
  function zoom(dir) {
    var next = Math.round(clamp((S.zoom || 1) + dir * 0.15, 0.7, 1.45) * 100) / 100;
    if (next === (S.zoom || 1)) return;
    S.zoom = next; measure(); sound.play('tick'); toast('Zoom ' + Math.round(next * 100) + '%', 900);
  }
  function act(a) {
    if (YM.extras && YM.extras.touch()) return;          // the first press only wakes a resting screen
    if (YM.panel && YM.panel.act(a)) return;
    if (YM.care && YM.care.act(a)) return;
    if (YM.health && YM.health.act(a)) return;
    if (YM.mooncal && YM.mooncal.act(a)) return;
    if (YM.play && YM.play.act(a)) return;               // resume, and the Play log panel while it is up
    if (YM.access && YM.access.act(a)) return;           // the hands and voice guide is up
    if (S.flying) return;
    if (a === 'zoomin' || a === 'zoomout') { zoom(a === 'zoomin' ? 1 : -1); return; }
    if (S.settings.mode === 'office' && !S.layers.length && !S.desktop && YM.office && YM.office.act(a)) return;
    flashPad(a);
    if (S.desktop) { if (a === 'ok' || a === 'back' || a === 'menu') leaveDesktop(); return; }
    var layer = top();
    if (layer) { layer.key(a); return; }
    if (!S.ready) return;
    switch (a) {
      case 'left': step(-1, 0); break;
      case 'right': step(1, 0); break;
      case 'up': step(0, -1); break;
      case 'down': step(0, 1); break;
      case 'ok': openTile(currentTile().item); break;
      case 'back': if (!YM.guide.close()) openMenu(); break;
      case 'menu': openMenu(); break;
      case 'options': openTileMenu(currentTile().item); break;
      case 'quick': openQuick(); break;
      case 'search': openSearch(''); break;
      case 'pgl': turnPage(-1); break;
      case 'pgr': turnPage(1); break;
      case 'home': focusTile(0, 0); sound.play('move'); break;
      case 'end': focusTile(0, home().ids.length); sound.play('move'); break;
    }
  }

  /* A held direction repeats after 380 ms, then every 110 ms, speeding up to every 50 ms. */
  var held = {}, REPEATS = { left: 1, right: 1, up: 1, down: 1 };
  function press(a) {
    act(a);
    if (!REPEATS[a]) return;
    release(a);
    var n = 0, again = function () { act(a); n++; held[a] = setTimeout(again, Math.max(50, 110 - n * 6)); };
    held[a] = setTimeout(again, 380);
  }
  function release(a) { if (held[a]) { clearTimeout(held[a]); delete held[a]; } }
  function releaseAll() { Object.keys(held).forEach(release); }

  var KEYS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', Enter: 'ok', Escape: 'back', Tab: 'quick',
               PageUp: 'pgl', PageDown: 'pgr', Home: 'home', End: 'end', F1: 'menu', ContextMenu: 'options' };
  function onKeyDown(ev) {
    if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
    setInput('keys');
    var layer = top(), inInput = ev.target && ev.target.tagName === 'INPUT';
    var a = KEYS[ev.key];
    if (inInput) {                                   // typing goes to the box; only these leave it
      if (ev.key === 'Enter' || ev.key === 'Escape' || ev.key === 'ArrowUp' || ev.key === 'ArrowDown' || ev.key === 'Tab') {
        ev.preventDefault();
        if (ev.repeat && !REPEATS[a]) return;
        if (ev.key === 'Tab') a = ev.shiftKey ? 'up' : 'down';
        if (ev.repeat) return;
        press(a);
      }
      return;
    }
    if (ev.key === ' ' || ev.key === 'Spacebar') a = layer ? 'ok' : 'options';
    if (a === 'quick' && layer) a = ev.shiftKey ? 'up' : 'down';
    if (a) {
      ev.preventDefault();
      if (ev.repeat) return;                         // our own repeat timing, not the keyboard's
      press(a);
      return;
    }
    if (ev.key.length === 1 && !S.desktop) {         // a letter or a digit
      if (layer) { if (layer.char && layer.char(ev.key)) ev.preventDefault(); return; }
      if (/[\p{L}\p{N}]/u.test(ev.key)) { ev.preventDefault(); openSearch(ev.key); }
    }
  }
  function onKeyUp(ev) { var a = KEYS[ev.key]; if (a) release(a); }

  /* Game pads: looked at only while one is plugged in. */
  var padLoop = null, padWas = {}, PAD_BUTTONS = { 0: 'ok', 1: 'back', 2: 'options', 3: 'search', 4: 'pgl', 5: 'pgr', 8: 'quick', 9: 'menu', 10: 'resume', 11: 'playpanel', 12: 'up', 13: 'down', 14: 'left', 15: 'right' };
  function pollPads() {
    var pads = navigator.getGamepads ? navigator.getGamepads() : [], now = {}, any = false;
    for (var i = 0; i < pads.length; i++) {
      var p = pads[i]; if (!p || !p.connected) continue;
      any = true;
      Object.keys(PAD_BUTTONS).forEach(function (b) { if (p.buttons[b] && p.buttons[b].pressed) now[PAD_BUTTONS[b]] = true; });
      if (p.axes.length >= 2) {
        if (p.axes[0] < -0.55) now.left = true; else if (p.axes[0] > 0.55) now.right = true;
        if (p.axes[1] < -0.55) now.up = true; else if (p.axes[1] > 0.55) now.down = true;
      }
    }
    Object.keys(now).forEach(function (a) { if (!padWas[a]) { setInput('pad'); press(a); } });
    Object.keys(padWas).forEach(function (a) { if (!now[a]) release(a); });
    padWas = now;
    padLoop = any ? requestAnimationFrame(pollPads) : null;
  }
  function startPads() { if (!padLoop) padLoop = requestAnimationFrame(pollPads); }

  function bind() {
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', releaseAll);
    window.addEventListener('gamepadconnected', function () { startPads(); toast('Game pad connected.'); });
    var lastX = 0, lastY = 0;
    window.addEventListener('pointermove', function (ev) {
      if (ev.pointerType !== 'mouse') return;
      if (Math.abs(ev.clientX - lastX) + Math.abs(ev.clientY - lastY) < 4) return;
      lastX = ev.clientX; lastY = ev.clientY; setInput('mouse');
    }, true);   /* on the way down, so the tile under the pointer already sees mouse mode on the first move */
    window.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
    var resizeTimer = null;
    window.addEventListener('resize', function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () { measure(); paint(); placeAll(); }, 120);
    });
    document.addEventListener('visibilitychange', function () { if (!document.hidden) { refreshStatus(0); renderStatus(); } });

    D.seal.addEventListener('click', function () { if (top()) closeLayers(); else openMenu(); });
    document.getElementById('b-menu').addEventListener('click', openMenu);
    document.getElementById('b-mode').addEventListener('click', function () { YM.menu.setMode('office'); });
    window.addEventListener('keydown', function (ev) {
      if (ev.key === 'F3') { ev.preventDefault(); closeLayers(); YM.menu.setMode(S.settings.mode === 'office' ? 'game' : 'office'); }
    });
    document.getElementById('b-search').addEventListener('click', function () { openSearch(''); });
    D.statusright.addEventListener('click', function () { if (top()) closeLayers(); else openQuick(); });
    D.scrim.addEventListener('click', function () { var l = top(); if (l && l.def && l.def.locked) return; popLayer(); });

    var buttons = D.pad.querySelectorAll('button');
    for (var i = 0; i < buttons.length; i++) (function (b) {
      var a = b.getAttribute('data-act');
      b.innerHTML = a === 'ok' ? '' : YM.glyph({ up: 'chevU', down: 'chevD', left: 'chevL', right: 'chevR' }[a]);
      b.addEventListener('pointerdown', function (ev) { ev.preventDefault(); press(a); });
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (name) { b.addEventListener(name, function () { release(a); }); });
    })(buttons[i]);
  }

  /* ================================================================ start */
  function tick() {
    renderStatus();
    var now = new Date();
    setTimeout(tick, (60 - now.getSeconds()) * 1000 - now.getMilliseconds() + 40);
  }

  function boot() {
    ['backdrop', 'stage', 'title', 'info', 'titleblock', 'statusright', 'seal', 'hints', 'pad', 'desktop', 'layers', 'testnote'].forEach(function (id) { D[id] = document.getElementById(id); });
    D.scrim = el('div', 'scrim'); D.scrim.hidden = true; D.layers.appendChild(D.scrim);
    D.toast = el('div'); D.toast.id = 'toast'; D.toast.setAttribute('role', 'status'); document.body.appendChild(D.toast);
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) document.body.classList.add('no-motion');
    measure(); applySettings(); buildRows(); bind(); renderHints(); tick();
    YM.guide.start({ link: function () { openLink(0); }, wifi: openWifi, quick: openQuick, desktop: goDesktop });

    api.init().then(function (state) {
      S.mode = state.mode; S.features = state.features || {}; S.status = state.status || null;
      YM.plainNames(state.items || []).forEach(function (it) { S.items[it.id] = it; });
      Object.keys(YM.ACTIONS).forEach(function (k) { var a = YM.ACTIONS[k]; S.items[a.id] = a; });
      if (YM.folders) YM.folders.seed(S.items);
      var prefs = state.prefs || {};
      if (prefs.settings) {
        Object.keys(S.settings).forEach(function (k) { if (prefs.settings[k] != null) S.settings[k] = prefs.settings[k]; });
        if (prefs.settings.theme !== 'core') { S.settings.look = 'yuehua'; S.settings.pad = false; S.settings.theme = 'core'; }   // saved before the menu had these looks
        if (!YM.LOOKS[S.settings.look]) S.settings.look = 'yuehua';
      }
      var rows = prefs.rows || state.starter || {};
      var seen = {};
      home().ids = (rows.play || []).concat(rows.apps || []).filter(function (id) { if (!S.items[id] || seen[id]) return false; seen[id] = 1; return true; });
      if (YM.extras) home().ids = YM.extras.home(home().ids, S.items);
      measure(); applySettings(); fillRow();
      if (prefs.pos) home().pos = clamp(prefs.pos[0] | 0, 0, home().tiles.length - 1);
      placeAll(); S.ready = true; if (YM.studio && YM.studio.settle) YM.studio.settle(); updateTitle(true); renderStatus();
      if (S.settings.mode === 'office' && YM.office) YM.office.show(true);
      startSenses();
      if (state.note) { D.testnote.textContent = state.note; D.testnote.hidden = false; }
      refreshStatus(60000);
      watchLoad();
      if (navigator.getGamepads) { var pads = navigator.getGamepads(); for (var i = 0; i < pads.length; i++) if (pads[i]) startPads(); }
    });
  }

  /* ================================================================ hand and voice */
  function setSense(key, on) { S.settings[key] = on; savePrefsSoon(); YM.senses.set(S.settings); S.layers.forEach(function (l) { if (l.render && !l.busy) l.render(); }); }
  function level(path, step, send, floor) {
    if (!S.status) return;
    var now = path === 'volume' ? S.status.volume && S.status.volume.level : S.status.brightness;
    if (now == null) { toast('This computer does not let the menu change that.'); return; }
    var val = clamp(now + step, floor, 100);
    if (path === 'volume') { S.status.volume.level = val; S.status.volume.muted = false; } else S.status.brightness = val;
    renderStatus(); send(val); refreshStatus(900); toast((path === 'volume' ? 'Sound ' : 'Brightness ') + val + '%');
  }
  function say(it) {                                /* one thing Kristal understood */
    if (S.flying) return;
    if (it.act) {
      setInput('keys');
      for (var i = 0; i < Math.min(it.n || 1, 10); i++) act(it.act);
      return;
    }
    if (YM.panel && YM.panel.busy()) return;
    switch (it.verb) {
      case 'open': leaveDesktop(); closeLayers(); openTile(S.items[it.id], true); break;
      case 'focus': {
        leaveDesktop(); closeLayers();
        var at = home().ids.indexOf(it.id);
        if (at >= 0) { sound.play('move'); focusTile(0, at); } else toast('“' + it.title + '” is not in the row. Say “open ' + it.title + '”.');
        break;
      }
      case 'unknown-app': toast('I could not find “' + it.title + '” on this computer.'); break;
      case 'find': closeLayers(); openSearch(it.text); break;
      case 'appearance': closeLayers(); openAppearance(); break;
      case 'wifi': closeLayers(); openWifi(); break;
      case 'desktop': goDesktop(); break;
      case 'mode': closeLayers(); leaveDesktop(); YM.menu.setMode(it.value); break;
      case 'volume': level('volume', it.step, function (v) { api.setVolume(v); }, 0); break;
      case 'mute': if (S.status && S.status.volume) { setStatus(['volume', 'muted'], it.value); api.setMute(it.value); toast(it.value ? 'Muted.' : 'Sound on.'); } break;
      case 'brightness': level('brightness', it.step, function (v) { api.setBrightness(v); }, 5); break;
      case 'gamemode': setStatus(['gameMode'], it.value); after(api.setGameMode(it.value), null); toast('Game mode ' + (it.value ? 'on.' : 'off.')); break;
      case 'power': closeLayers(); leaveDesktop(); askPower(it.value); break;    /* always asks; Cancel is chosen */
      case 'voice-off': setSense('voice', false); toast('Kristal is off. Appearance turns her back on.'); break;
      case 'gestures': setSense('gestures', it.value); break;
      case 'help': toast('Say “Crystal”, then: ' + YM.kristal.examples.join(' · '), 9000); break;
    }
  }
  function startSenses() {
    if (!YM.senses) return;
    YM.senses.start({
      act: function (a) { if (document.getElementById('boot')) return; setInput('pad'); act(a); },
      run: say,
      items: function () { return Object.keys(S.items).map(function (id) { return S.items[id]; }); },
      busy: function () { return !!S.flying; },
      failed: function (key, words) { S.settings[key] = false; if (key === 'gestures') S.settings.look2 = 'off'; savePrefsSoon(); toast(words, 5000); },
      log: function (kind, data) { api.act('senses-log', { line: 'menu ' + kind + ' ' + JSON.stringify(data) }); }
    });
    YM.senses.set(S.settings);
  }

  /* for the checks in the browser */
  YM.test = { say: say, act: act, press: press, release: release, openQuick: openQuick, openWifi: openWifi, openMenu: openMenu, openSearch: openSearch, closeLayers: closeLayers, goDesktop: goDesktop, leaveDesktop: leaveDesktop };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})(window.YM);
