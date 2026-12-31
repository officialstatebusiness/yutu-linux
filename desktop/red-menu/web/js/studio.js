/* Look studio: the person changes the whole look of the menu. 3D is the standard; 2D keeps the effects.
   Holds the choices (kept in this browser), the editor panel, and the code-rain background. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-studio-1', SHAPES = { rabbit: 'Jade rabbit', crystal: 'Crystal', ring: 'Ion rings', knot: 'Energy knot', star: 'Star', cube: 'Data cube', pagoda: 'Pagoda', coin: 'Lucky coin', lotus: 'Lotus', cloud: 'Lucky cloud', planet: 'Ringed planet', helix: 'Twin helix', drone: 'Mech drone', heart: 'Heart', text: '3D words' };
  /* Only fonts a computer already has; the last two are cut from the plain one by the menu itself. */
  var FONTS = { clean: ['Clean', 'system-ui, "Noto Sans CJK SC", "PingFang SC", sans-serif'], round: ['Rounded', 'ui-rounded, "Nunito", "Comfortaa", system-ui, sans-serif'],
    serif: ['Classic', 'ui-serif, "Noto Serif CJK SC", "Songti SC", serif'], brush: ['Brush', '"Kaiti SC", "AR PL UKai CN", cursive'],
    code: ['Code', 'ui-monospace, "DejaVu Sans Mono", monospace'], fun: ['Fantasy', 'fantasy'], pixel: ['Pixel', 'system-ui, sans-serif'], stencil: ['Stencil', 'system-ui, sans-serif'] };
  /* CORE is the black and red electric set-up; BASE, the standard one, is the same menu with a still, soft light behind it. */
  var CORE = { trim: 'auto', font: 'clean', layout: 'row', depth: 70, shape: 'cut', frame: true, dim: '3d', hue: 0, bg: 'plasma', rev: 2, bright: 75, fx: { swirl: true, floor: true, beams: true, sparks: true, arcs: true, burst: true },
               words: '', ownOnly: false, boot: 'clip', bootText: 'YUTU OS', bootColour: 'blue', objects: [], shuffle: false, warp: true };
  var BASE = Object.assign({}, CORE, { bg: 'glow', boot: 'off', fx: { swirl: false, floor: true, beams: false, sparks: false, arcs: false, burst: false } });
  var STYLES = [
    ['Yuehua', null], ['Red core', {}], ['Blue stream', { hue: 215, bg: 'rain', bright: 80 }], ['Jade', { hue: 140 }], ['Violet', { hue: 275, bg: 'rain' }],
    ['Gold', { hue: 42, bg: 'stars' }], ['Flat neon (2D)', { dim: '2d', hue: 190, bg: 'rain', fx: { beams: false } }],
    ['Warp drive', { hue: 215, bg: 'warp', bright: 85, font: 'code' }], ['Sunset grid', { hue: 300, bg: 'grid', bright: 75, font: 'stencil', fx: { floor: false } }],
    ['Blossom', { hue: 335, bg: 'blossom', bright: 90, font: 'brush', fx: { arcs: false, floor: false } }], ['Circuit jade', { hue: 150, bg: 'circuit', bright: 85, font: 'code' }],
    ['Gold dynasty', { hue: 42, bg: 'nebula', bright: 80, font: 'serif' }], ['Arcade (2D)', { dim: '2d', hue: 265, bg: 'grid', bright: 70, font: 'pixel' }]];
  var BGS = { glow: 'Soft light', plasma: 'My energy core', reactor: '3D reactor', tunnel: '3D tunnel', core: 'Ion core', rain: 'Code rain', stars: 'Star waves', white: 'White waves', warp: 'Warp stars', grid: 'Sunset grid',
              blossom: 'Blossom', circuit: 'Circuit', nebula: 'Nebula', plain: 'Dark' };
  var WALL = { plasma: 'wall-plasma', core: 'wall-core', stars: 'wall', white: 'wall-white' };
  /* A skin changes the shape of things, not their colour. */
  var SKINS = [['Mech cockpit', { shape: 'cut', frame: true }], ['Glass', { shape: 'round', frame: false }], ['Crest', { shape: 'crest', frame: true }], ['Open mech', { shape: 'cut', frame: false }]];
  var LAYOUTS = { row: 'Row', wheel: 'Carousel', wall: 'Curved wall', deck: 'Card stack', blades: 'Side list', spiral: 'Spiral', orbit: 'Orbit', drum: 'Drum', arch: 'Gate arch', tunnel: 'Tunnel' };
  /* Every layout has a frame of its own; the person may pick any frame for any layout, or none. */
  var TRIMS = { auto: 'Match the layout', cockpit: 'Cockpit', rings: 'Radar rings', reel: 'Film reel', gate: 'Gateway', hex: 'Hex tunnel', scroll: 'Scroll', scope: 'Aim ring', none: 'None' };
  var OWN = { row: 'cockpit', wheel: 'rings', wall: 'scroll', deck: 'scope', blades: 'scope', spiral: 'reel', orbit: 'rings', drum: 'reel', arch: 'gate', tunnel: 'hex' };
  function trimNow(c) { return c.trim !== 'auto' ? c.trim : c.frame ? OWN[c.layout] : 'none'; }
  var FX = { swirl: 'Swirling code', floor: 'Hologram floor', beams: 'Stage beams', sparks: 'Sparks', arcs: 'Electric arcs', burst: 'Burst on each pick' };

  function copy(o) { return JSON.parse(JSON.stringify(o)); }
  function num(v, lo, hi, d) { v = Number(v); return isFinite(v) ? Math.max(lo, Math.min(hi, v)) : d; }
  function clean(x) {                       // whatever was saved, only sensible values come out
    x = x && typeof x === 'object' ? x : {};
    var c = copy(Object.keys(x).length ? CORE : BASE);        // anything saved before the soft look keeps its red one
    if (x.rev === 3) x = x.bg === 'moontea' ? { rev: 2, words: x.words, ownOnly: x.ownOnly, boot: x.boot, bootText: x.bootText, bootColour: x.bootColour, objects: x.objects }
      : Object.assign({}, x, { rev: 2 });
    if (x.dim === '2d') c.dim = '2d';
    c.hue = num(x.hue, 0, 359, 0); c.bright = num(x.bright, 10, 100, 75);
    if (BGS[x.bg] && x.rev === 2) c.bg = x.bg; if (x.rev !== 2) c.bright = 75;
    if (FONTS[x.font]) c.font = x.font;
    c.depth = num(x.depth, 0, 100, 70); if (LAYOUTS[x.layout]) c.layout = x.layout; if (TRIMS[x.trim]) c.trim = x.trim; if (x.shape === 'round' || x.shape === 'crest') c.shape = x.shape; c.frame = x.frame !== false;
    for (var k in c.fx) if (x.fx && typeof x.fx[k] === 'boolean') c.fx[k] = x.fx[k];
    if (typeof x.words === 'string') c.words = x.words.slice(0, 600);
    c.ownOnly = x.ownOnly === true;
    c.shuffle = x.shuffle === true; c.warp = x.warp !== false;
    if (x.boot === 'clip' || x.boot === 'live' || x.boot === 'off') c.boot = x.boot;
    if (typeof x.bootText === 'string') c.bootText = x.bootText.slice(0, 24);
    if (x.bootColour === 'menu') c.bootColour = 'menu';
    c.objects = (Array.isArray(x.objects) ? x.objects : []).filter(function (o) { return o && SHAPES[o.type]; }).slice(0, 8).map(function (o) {
      return { type: o.type, x: num(o.x, 0, 1, 0.5), y: num(o.y, 0, 1, 0.5), size: num(o.size, 20, 260, 90), spin: num(o.spin, 0, 3, 1), hue: num(o.hue, 0, 359, 0), text: String(o.text || '').slice(0, 24) };
    });
    return c;
  }
  var saved = {}; try { saved = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { saved = {}; }
  var studio = YM.studio = { cfg: clean(saved.now), mine: (Array.isArray(saved.mine) ? saved.mine : []).filter(Boolean).slice(0, 12), version: 1, open: false };
  function keep() { try { localStorage.setItem(KEY, JSON.stringify({ now: studio.cfg, mine: studio.mine })); } catch (e) { /* private window */ } }

  /* the colour turn, the same one the page's hue-rotate filter uses, ready for the graphics chip (column by column) */
  studio.matrix = function (deg) {
    var a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
    return [0.213 + c * 0.787 - s * 0.213, 0.213 - c * 0.213 + s * 0.143, 0.213 - c * 0.213 - s * 0.787,
            0.715 - c * 0.715 - s * 0.715, 0.715 + c * 0.285 + s * 0.140, 0.715 - c * 0.715 + s * 0.715,
            0.072 - c * 0.072 + s * 0.928, 0.072 - c * 0.072 - s * 0.283, 0.072 + c * 0.928 + s * 0.072];
  };

  /* Under the white look the menu's red is turned to light blue first, then by the Colour slider. White stays white. */
  var FROST = [0.42, 0.72, 0.96, 0.33, 0.18, 0.02, 0.25, 0.10, 0.02];
  studio.frost = function () { return document.body.classList.contains('frost'); };
  studio.tint = function () {
    var m = studio.matrix(studio.cfg.hue), out = [], c, r;
    if (!studio.frost()) return m;
    for (c = 0; c < 3; c++) for (r = 0; r < 3; r++) out.push(m[r] * FROST[c * 3] + m[3 + r] * FROST[c * 3 + 1] + m[6 + r] * FROST[c * 3 + 2]);
    return out;
  };

  /* Named looks: saving under a name already used replaces it; twelve at most, oldest dropped. */
  function saveLook(list, name, cfg) {
    name = String(name || '').trim().slice(0, 24) || 'Look ' + (list.length + 1);
    return list.filter(function (m) { return m && m.name !== name; }).concat({ name: name, cfg: copy(cfg) }).slice(-12);
  }
  var realPaint = null;
  function apply() {
    var c = studio.cfg, b = document.body, root = document.documentElement.style;
    studio.version++;
    b.classList.toggle('flat2d', c.dim === '2d');
    b.classList.toggle('noframe', trimNow(c) !== 'cockpit');
    if (YM.trim) YM.trim.set(trimNow(c));
    root.setProperty('--deep', c.dim === '2d' ? 0 : c.depth / 100);
    b.classList.toggle('tinted', c.hue !== 0);
    b.classList.toggle('no-wall', !WALL[c.bg]);
    b.style.fontFamily = c.font === 'clean' ? '' : FONTS[c.font][1];
    root.setProperty('--hue', c.hue + 'deg'); root.setProperty('--wallbright', c.bright / 100);
    var wall = document.getElementById('backdrop');
    if (realPaint && wall && WALL[c.bg]) realPaint(wall, WALL[c.bg]);
    if (YM.backs) YM.backs.set(c.bg);
    if (studio.changed) studio.changed();
    keep();
  }

  studio.face = function () { return FONTS[studio.cfg.font][1]; };
  /* Pixel and stencil are made from any drawing of words: shrunk and blown up again, or cut through with gaps. */
  studio.cut = function (canvas) {
    var g = canvas.getContext('2d'), f = studio.cfg.font;
    if (f === 'pixel') {
      var k = Math.max(3, Math.round(canvas.height / 26)), small = document.createElement('canvas');
      small.width = Math.ceil(canvas.width / k); small.height = Math.ceil(canvas.height / k);
      small.getContext('2d').drawImage(canvas, 0, 0, small.width, small.height);
      g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, canvas.width, canvas.height); g.imageSmoothingEnabled = false;
      g.drawImage(small, 0, 0, small.width * k, small.height * k); g.restore();
    } else if (f === 'stencil') {
      g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'destination-out';
      [0.36, 0.64].forEach(function (y) { g.fillRect(0, canvas.height * y, canvas.width, Math.max(2, canvas.height * 0.035)); });
      g.restore();
    }
    return canvas;
  };

  /* ---------------- the editor ---------------- */
  var panel = null, chosen = -1, more = false;
  var MAIN = ['row', 'wheel', 'wall'];     // the standard layout and two others; the rest wait behind "More layouts"
  function h(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function section(name) { panel.body.appendChild(h('h3', '', name)); var d = h('div', 'group'); panel.body.appendChild(d); return d; }
  function button(into, text, on, run) { var b = h('button', on ? 'on' : '', text); b.type = 'button'; b.setAttribute('aria-pressed', on ? 'true' : 'false'); b.addEventListener('click', function () { run(); }); into.appendChild(b); return b; }
  function range(into, name, lo, hi, step, value, run) {
    var l = h('label', 'range'), i = h('input'); l.appendChild(h('span', '', name));
    i.type = 'range'; i.min = lo; i.max = hi; i.step = step; i.value = value;
    i.addEventListener('input', function () { run(Number(i.value)); apply(); });
    l.appendChild(i); into.appendChild(l); return i;
  }
  function field(into, el, name, value, run) {
    var l = h('label', 'field'); l.appendChild(h('span', '', name)); el.value = value;
    el.addEventListener('change', function () { run(el.value); apply(); });
    l.appendChild(el); into.appendChild(l);
  }
  function set(patch) { for (var k in patch) studio.cfg[k] = patch[k]; apply(); if (patch.bg) match(); render(); }

  function render() {
    if (!panel) return;
    var c = studio.cfg, at = panel.body.scrollTop, g;
    panel.body.textContent = '';
    g = section('Screen layout');
    Object.keys(LAYOUTS).forEach(function (k) { if (MAIN.indexOf(k) < 0 && !more && c.layout !== k) return; button(g, LAYOUTS[k], c.layout === k, function () { set({ layout: k }); }); });
    button(g, more ? 'Fewer' : 'More layouts…', false, function () { more = !more; render(); });
    g = section('Frame around it');
    Object.keys(TRIMS).forEach(function (k) { button(g, TRIMS[k], c.trim === k, function () { set({ trim: k }); }); });
    g = section('Style');
    STYLES.forEach(function (s, i) { button(g, s[0], false, function () { studio.wear(i); render(); }); });
    g = section('Skin');
    SKINS.forEach(function (s) { button(g, s[0], c.shape === s[1].shape && c.frame === s[1].frame, function () { set({ shape: s[1].shape, frame: s[1].frame, trim: 'auto' }); }); });
    g = section('Shape');
    button(g, '3D (standard)', c.dim === '3d', function () { set({ dim: '3d' }); });
    button(g, '2D with effects', c.dim === '2d', function () { set({ dim: '2d' }); });
    if (c.dim === '3d') range(g, '3D depth', 0, 100, 5, c.depth, function (v) { c.depth = v; });
    g = section('Colour and background');
    range(g, 'Colour', 0, 359, 1, c.hue, function (v) { c.hue = v; });
    Object.keys(BGS).forEach(function (k) { button(g, BGS[k], c.bg === k, function () { set({ bg: k }); }); });
    range(g, 'Background light', 10, 100, 1, c.bright, function (v) { c.bright = v; });
    button(g, 'New background every minute', c.shuffle, function () { set({ shuffle: !c.shuffle }); });
    button(g, 'Warp when a game opens', c.warp, function () { set({ warp: !c.warp }); });
    if (YM.more) button(g, '▶ Show the background only', false, function () { studio.show(false); YM.more.showcase(true); });
    if (YM.more) button(g, 'Surprise look', false, function () { YM.more.surprise(); render(); });
    g = section('Effects');
    Object.keys(FX).forEach(function (k) { button(g, FX[k], c.fx[k], function () { c.fx[k] = !c.fx[k]; apply(); render(); }); });
    g = section('Lettering');
    Object.keys(FONTS).forEach(function (k) { button(g, FONTS[k][0], c.font === k, function () { set({ font: k }); }).style.fontFamily = FONTS[k][1]; });
    g = section('Your words');
    var t = h('textarea'); t.rows = 3; t.maxLength = 600; t.placeholder = 'One line each, for the swirl';
    field(g, t, 'Swirling text', c.words, function (v) { c.words = v; });
    button(g, 'Only my words', c.ownOnly, function () { set({ ownOnly: !c.ownOnly }); });
    g = section('3D things (drag them on screen)');
    Object.keys(SHAPES).forEach(function (k) { button(g, '+ ' + SHAPES[k], false, function () {
      if (c.objects.length >= 8) return;
      var n = c.objects.length;
      c.objects.push({ type: k, x: 0.12 + (n % 4) * 0.09, y: 0.24 + (n % 3) * 0.06, size: k === 'text' ? 70 : 80, spin: 1, hue: 0, text: k === 'text' ? 'YUTU' : '' });
      chosen = n; apply(); render();
    }); });
    c.objects.forEach(function (o, i) {
      var row = h('div', 'thing' + (i === chosen ? ' on' : ''));
      button(row, (i + 1) + '. ' + SHAPES[o.type], i === chosen, function () { chosen = chosen === i ? -1 : i; render(); });
      button(row, 'Remove', false, function () { c.objects.splice(i, 1); chosen = -1; apply(); render(); });
      if (i === chosen) {
        if (o.type === 'text') { var f = h('input'); f.maxLength = 24; field(row, f, 'Words', o.text, function (v) { o.text = v; }); }
        range(row, 'Size', 20, 260, 1, o.size, function (v) { o.size = v; });
        range(row, 'Spin', 0, 3, 0.1, o.spin, function (v) { o.spin = v; });
        range(row, 'Colour shift', 0, 359, 1, o.hue, function (v) { o.hue = v; });
        range(row, 'Across', 0, 1, 0.01, o.x, function (v) { o.x = v; });
        range(row, 'Down', 0, 1, 0.01, o.y, function (v) { o.y = v; });
      }
      g.appendChild(row);
    });
    g = section('Start-up');
    [['clip', 'My video'], ['live', 'Live 3D'], ['off', 'None']].forEach(function (m) { button(g, m[1], c.boot === m[0], function () { set({ boot: m[0] }); }); });
    if (c.boot === 'live') {
      var n = h('input'); n.maxLength = 24; field(g, n, 'Name in 3D', c.bootText, function (v) { c.bootText = v; });
      button(g, 'Electric blue', c.bootColour === 'blue', function () { set({ bootColour: 'blue' }); });
      button(g, 'Menu colour', c.bootColour === 'menu', function () { set({ bootColour: 'menu' }); });
    }
    if (c.boot !== 'off') button(g, '▶ Play it now', false, function () { YM.intro(c.boot); });
    g = section('My looks');
    var name = h('input'); name.maxLength = 24; name.placeholder = 'Name this look'; name.setAttribute('aria-label', 'Name this look'); g.appendChild(name);
    button(g, 'Save look', false, function () { studio.mine = saveLook(studio.mine, name.value, studio.cfg); keep(); render(); });
    studio.mine.forEach(function (m, i) {
      if (!m) return;
      button(g, m.name || 'Look ' + (i + 1), false, function () { studio.cfg = clean(m.cfg || m); chosen = -1; apply(); render(); });
      button(g, '✕ ' + (m.name || 'Look ' + (i + 1)), false, function () { studio.mine.splice(i, 1); keep(); render(); });
    });
    if (YM.extras) {
      var bg = section('Behaviour');
      Object.keys(YM.extras.names).forEach(function (k) { button(bg, YM.extras.names[k], YM.extras.cfg[k], function () { YM.extras.set(k, !YM.extras.cfg[k]); render(); }); });
      g = bg;
    }
    button(g, 'Back to standard', false, function () { studio.cfg = copy(BASE); chosen = -1; apply(); match(); render(); });
    panel.body.scrollTop = at;
  }

  studio.show = function (yes) {
    if (yes === studio.open) return;
    studio.open = yes;
    document.body.classList.toggle('studio-open', yes);
    if (!yes) { panel.box.remove(); panel = null; chosen = -1; if (studio.changed) studio.changed(); return; }
    var box = h('div'); box.id = 'studio'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Look studio');
    var head = h('header'); head.appendChild(h('h2', '', 'Look studio 外观'));
    var done = h('button', '', 'Done'); done.type = 'button'; done.addEventListener('click', function () { studio.show(false); }); head.appendChild(done);
    var body = h('div', 'scroll'); box.appendChild(head); box.appendChild(body); document.body.appendChild(box);
    panel = { box: box, body: body }; render(); done.focus();
    if (studio.changed) studio.changed();
  };
  studio.background = function (name) { if (BGS[name]) { studio.cfg.bg = name; apply(); match(); } };
  /* The white look needs a light background and the others a dark one, so changing either brings the other along. */
  function pale(bg) { return bg === 'glow' || bg === 'white'; }
  function look(name) { if (YM.menu && YM.menu.setLook) YM.menu.setLook(name); }
  function match() {
    if (studio.frost() && !pale(studio.cfg.bg)) look('red-core');
    else if (studio.cfg.bg === 'glow' && !studio.frost()) look('yuehua');
  }
  /* On opening: a background the person chose themselves keeps the red look it was made for. */
  studio.settle = function () {
    if (studio.frost() && !pale(studio.cfg.bg) && JSON.stringify(studio.cfg) !== JSON.stringify(CORE)) look('red-core'); else studio.pair();
  };
  function swap(from) { ['bg', 'boot', 'bright'].forEach(function (k) { studio.cfg[k] = from[k]; }); studio.cfg.fx = copy(from.fx); apply(); if (studio.open) render(); }
  studio.pair = function () {
    if (studio.frost() && !pale(studio.cfg.bg)) swap(BASE);
    else if (!studio.frost() && studio.cfg.bg === 'glow') swap(CORE);
  };
  studio.backgrounds = function () { return Object.keys(BGS).filter(function (k) { return k !== 'plain' && k !== 'white' && k !== 'glow'; }); };
  /* a ready style, keeping the person's layout, words, 3D things, start-up and switches */
  studio.wear = function (i) {
    var s = STYLES[i]; if (!s) return;
    var soft = !s[1], next = copy(soft ? BASE : CORE), mine = studio.cfg, was = pale(mine.bg);
    ['trim', 'layout', 'shape', 'frame', 'depth', 'words', 'ownOnly', 'boot', 'bootText', 'bootColour', 'objects', 'shuffle', 'warp'].forEach(function (k) { if (k !== 'boot' || was === soft) next[k] = mine[k]; });
    for (var k in s[1]) { if (k === 'fx') for (var f in s[1].fx) next.fx[f] = s[1].fx[f]; else next[k] = s[1][k]; }
    studio.cfg = next; apply(); match();
  };
  studio.moved = function (i, x, y) { var o = studio.cfg.objects[i]; if (!o) return; o.x = x; o.y = y; chosen = i; keep(); };
  studio.dropped = function () { render(); };

  /* While the editor is up, keys belong to it: the menu behind must not move. (Loaded before menu.js, so first.) */
  window.addEventListener('keydown', function (e) {
    if (e.key === 'F4') { e.preventDefault(); e.stopImmediatePropagation(); studio.show(!studio.open); return; }
    if (!studio.open) return;
    if (e.key === 'Escape') { e.preventDefault(); studio.show(false); }
    e.stopImmediatePropagation();
  }, true);

  /* the office windows lean a little toward the pointer */
  addEventListener('pointermove', function (e) {
    if (e.pointerType !== 'mouse' || e.buttons) return;
    var s = document.documentElement.style;
    s.setProperty('--leanx', (e.clientX / innerWidth * 2 - 1).toFixed(2)); s.setProperty('--leany', (e.clientY / innerHeight * 2 - 1).toFixed(2));
  });
  function start() {
    realPaint = YM.paintDay;
    if (realPaint) YM.paintDay = function (canvas, name) { return realPaint(canvas, WALL[studio.cfg.bg] || name); };
    var b = document.getElementById('b-style'); if (b) b.addEventListener('click', function (e) { e.stopPropagation(); studio.show(true); });
    apply();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
