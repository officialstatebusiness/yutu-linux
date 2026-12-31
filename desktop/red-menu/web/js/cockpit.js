/* White frame look only: a cockpit around the wall of panels, readouts, and a start-up sequence.
   Every number shown is one the menu really has: nothing is made up for decoration. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var born = Date.now(), frames = 0, counted = performance.now(), fps = 0, out = {}, boot;
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; }
  function still() { return window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.body.classList.contains('no-motion'); }

  function gauge(key, name) {
    var row = el('div', 'gauge', '<b></b><span class="bar"><i></i></span><em></em>');
    row.querySelector('b').textContent = name;
    out[key] = { row: row, fill: row.querySelector('i'), val: row.querySelector('em') };
    return row;
  }
  function set(key, part, text) {
    var g = out[key];
    g.row.hidden = text == null;
    if (text == null || g.val.textContent === text) return;
    g.val.textContent = text; g.fill.style.transform = 'scaleX(' + Math.max(0, Math.min(1, part)) + ')';
  }

  function build() {
    var frame = el('div'); frame.id = 'cockpit'; frame.setAttribute('aria-hidden', 'true');
    ['strut l', 'strut r', 'brace tl', 'brace tr', 'sill'].forEach(function (c) { frame.appendChild(el('div', c)); });
    var read = el('div', 'readouts');
    read.appendChild(el('h4', '', 'SYSTEM <span>系统</span>'));
    [['power', 'POWER'], ['sound', 'SOUND'], ['link', 'LINK'], ['frames', 'FRAMES']].forEach(function (g) { read.appendChild(gauge(g[0], g[1])); });
    var bay = el('div', 'bay');
    out.bay = el('b'); out.up = el('span');
    bay.appendChild(out.bay); bay.appendChild(out.up);
    frame.appendChild(read); frame.appendChild(bay);
    var stage = document.getElementById('frame'); stage.parentNode.insertBefore(frame, stage);
  }

  function update() {
    var S = YM.state; if (!S || !S.ready) return;
    var s = S.status || {}, w = s.wifi;
    set('power', s.battery ? s.battery.percent / 100 : 0, s.battery ? s.battery.percent + '%' : null);
    set('sound', s.volume && !s.volume.muted ? s.volume.level / 100 : 0, s.volume ? (s.volume.muted ? 'MUTE' : s.volume.level + '%') : null);
    set('link', w ? (w.wired ? 1 : (w.signal || 0) / 100) : 0, !w ? null : w.wired && !w.ssid ? 'WIRED' : w.on && w.ssid ? w.signal + '%' : 'OFF');
    set('frames', fps / 60, fps ? fps + ' /s' : null);
    var row = S.rows[0], page = Math.floor(row.pos / 12) + 1, pages = Math.max(1, Math.ceil(row.tiles.length / 12));
    var bay = row.strip ? 'BAY ' + (row.pos + 1) + ' / ' + row.tiles.length : 'BAY ' + page + ' / ' + pages;
    if (out.bay.textContent !== bay) out.bay.textContent = bay;
    var t = Math.floor((Date.now() - born) / 1000), up = 'UP ' + Math.floor(t / 60) + ':' + ('0' + t % 60).slice(-2);
    if (out.up.textContent !== up) out.up.textContent = up;
  }
  function count() {                                         // frames really drawn since the last look
    var now = performance.now(), n = YM.frames || 0;
    if (now - counted >= 1000) { fps = n ? Math.round((n - frames) * 1000 / (now - counted)) : 0; frames = n; counted = now; }
  }

  /* ---------------- start-up: armour doors with a checklist, then they part and the panels fly in ---------------- */
  function startUp() {
    if (still()) return;
    boot = el('div'); boot.id = 'boot';
    boot.innerHTML = '<div class="door top"></div><div class="door bottom"></div><div class="core"><div class="seal">玉<br>兔</div>' +
      '<h2>YUTU</h2><ul></ul><div class="load"><i></i></div><p>Press any key to skip</p></div>';
    document.body.appendChild(boot);
    var list = boot.querySelector('ul'), began = Date.now(), done = false, shown = 0;
    function line(name, value) { var li = el('li'); li.appendChild(el('span')).textContent = name; li.appendChild(el('b')).textContent = value; list.appendChild(li); }
    function open() {
      if (done) return; done = true;
      clearInterval(timer);
      window.removeEventListener('keydown', skip, true); boot.removeEventListener('pointerdown', skip);
      boot.classList.add('open');
      if (YM.arrive) YM.arrive();
      setTimeout(function () { boot.remove(); }, 900);
    }
    function skip(e) { e.stopPropagation(); e.preventDefault(); if (YM.state && YM.state.ready) open(); }
    window.addEventListener('keydown', skip, true); boot.addEventListener('pointerdown', skip);
    var timer = setInterval(function () {
      var S = YM.state; if (!S || !S.ready) return;
      var s = S.status || {}, checks = [
        ['Display', innerWidth + ' × ' + innerHeight],
        ['Panel drawing', document.body.classList.contains('gl') ? 'GRAPHICS CHIP' : 'SIMPLE'],
        ['Panels loaded', String(S.rows[0].tiles.filter(function (t) { return t.item.kind !== 'link'; }).length)],
        ['Network', s.wifi && s.wifi.ssid ? s.wifi.ssid : s.wifi && s.wifi.wired ? 'WIRED' : 'OFF'],
        ['Power', s.battery ? s.battery.percent + '%' : 'MAINS']];
      if (shown < checks.length) { line(checks[shown][0], checks[shown][1]); shown++; boot.querySelector('.load i').style.transform = 'scaleX(' + shown / checks.length + ')'; }
      else if (Date.now() - began > 2100) open();
    }, 260);
  }

  function start() {
    var first = document.querySelector('meta[name="yutu-first"]');
    build(); if (first && first.content === '0') { /* back from a game: straight to the menu */ } else if (YM.intro) YM.intro(); else startUp();
    setInterval(function () { count(); if (!document.hidden) update(); }, 500);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
