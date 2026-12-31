/* Office desktop: the menu's second mode. A thick-bevelled, red, old-computer desktop for work, with the same
   holograms and ion core behind it. It uses the menu's own list of programs and the menu's own way of opening them.
   F3, the button on either screen, or Appearance changes between this and the game menu. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var root, icons, startMenu, tasks, clock, win, at = 0, list = [];
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function btn(cls, text, run) { var b = el('button', cls, text); b.type = 'button'; if (run) b.addEventListener('click', run); return b; }
  function items() { return YM.state.rows[0].tiles.map(function (t) { return t.item; }).filter(function (i) { return i.kind !== 'link'; }); }
  function on() { return document.body.classList.contains('office'); }

  function icon(item, cls, run) {
    var b = btn(cls, null, run), pic = el('span', 'pic');
    if (item.icon) { var img = el('img'); img.alt = ''; img.src = item.icon; pic.appendChild(img); }
    else pic.innerHTML = YM.glyph(YM.glyphFor(item));
    b.appendChild(pic); b.appendChild(el('span', 'name', item.title));
    return b;
  }

  function open(item) { shut(); YM.menu.open(item); }
  function shut() { if (startMenu) startMenu.hidden = true; }

  function build() {
    root = el('div'); root.id = 'office';
    icons = el('div', 'icons'); root.appendChild(icons);

    win = el('section', 'win'); win.setAttribute('aria-label', 'Programs');
    var head = el('header'); head.appendChild(el('b', null, 'Programs  程序'));
    head.appendChild(btn('box', '_', function () { win.hidden = true; }));
    head.appendChild(btn('box', '✕', function () { win.hidden = true; }));
    win.appendChild(head);
    var bar = el('div', 'menubar');
    bar.appendChild(btn(null, 'Search', function () { YM.menu.search(); }));
    bar.appendChild(btn(null, 'Settings', function () { YM.menu.appearance(); }));
    bar.appendChild(btn(null, 'Sound and Wi-Fi', function () { YM.menu.quick(); }));
    win.appendChild(bar);
    win.appendChild(el('div', 'files'));
    win.appendChild(el('footer'));
    root.appendChild(win);
    var drag = null;
    head.addEventListener('pointerdown', function (e) {
      if (e.target.closest('button')) return;
      drag = [e.clientX - win.offsetLeft, e.clientY - win.offsetTop]; head.setPointerCapture(e.pointerId);
    });
    head.addEventListener('pointermove', function (e) {
      if (!drag) return;
      win.style.left = Math.max(0, Math.min(innerWidth - 120, e.clientX - drag[0])) + 'px';
      win.style.top = Math.max(0, Math.min(innerHeight - 120, e.clientY - drag[1])) + 'px';
    });
    head.addEventListener('pointerup', function () { drag = null; });

    startMenu = el('nav', 'startmenu'); startMenu.hidden = true; root.appendChild(startMenu);
    var taskbar = el('div', 'taskbar');
    taskbar.appendChild(btn('start', '玉兔 Start', function () { startMenu.hidden = !startMenu.hidden; }));
    tasks = btn('task', 'Programs', function () { win.hidden = !win.hidden; });
    taskbar.appendChild(tasks);
    taskbar.appendChild(el('span', 'gap'));
    taskbar.appendChild(btn('mode', '▶ Game menu  游戏', function () { YM.menu.setMode('game'); }));
    clock = el('span', 'tray'); taskbar.appendChild(clock);
    root.appendChild(taskbar);
    root.addEventListener('pointerdown', function (e) { if (!e.target.closest('.startmenu, .start')) shut(); });
    document.body.insertBefore(root, document.getElementById('scrim') || document.getElementById('layers'));
  }

  function fill() {
    list = items();
    icons.textContent = ''; startMenu.textContent = ''; var files = win.querySelector('.files'); files.textContent = '';
    var side = el('b', 'side', 'YUTU OFFICE'); startMenu.appendChild(side);
    list.forEach(function (item, i) {
      if (i < 6) icons.appendChild(icon(item, 'desk', function () { open(item); }));
      files.appendChild(icon(item, 'file', function () { at = i; open(item); }));
      startMenu.appendChild(icon(item, 'entry', function () { open(item); }));
    });
    startMenu.appendChild(btn('entry sep', 'Settings', function () { shut(); YM.menu.appearance(); }));
    startMenu.appendChild(btn('entry', '▶ Switch to Game menu', function () { shut(); YM.menu.setMode('game'); }));
    win.querySelector('footer').textContent = list.length + ' programs · Enter opens · F3 goes to the game menu';
    mark();
  }
  function mark() {
    var f = win.querySelectorAll('.file');
    for (var i = 0; i < f.length; i++) f[i].classList.toggle('on', i === at);
    if (f[at]) f[at].scrollIntoView({ block: 'nearest' });
  }
  function tick() {
    if (!on()) return;
    var s = YM.state.status || {}, d = new Date();
    var text = (s.battery ? s.battery.percent + '%  ' : '') + d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    if (clock.textContent !== text) clock.textContent = text;
  }

  YM.office = {
    show: function (yes) {
      if (!root) { if (!yes) return; build(); setInterval(tick, 1000); }
      document.body.classList.toggle('office', !!yes);
      shut();
      if (yes) { win.hidden = false; fill(); tick(); }
    },
    /* keys, pad and remote while the desktop is up; false lets the menu handle it */
    act: function (a) {
      var across = Math.max(1, Math.round(win.querySelector('.files').clientWidth / (win.querySelector('.file') || win).offsetWidth));
      var move = { left: -1, right: 1, up: -across, down: across }[a];
      if (move) { win.hidden = false; at = Math.max(0, Math.min(list.length - 1, at + move)); mark(); return true; }
      if (a === 'ok') { if (list[at]) open(list[at]); return true; }
      if (a === 'menu' || a === 'back') { if (!startMenu.hidden) shut(); else if (a === 'menu') startMenu.hidden = false; return true; }
      return a === 'pgl' || a === 'pgr' || a === 'home' || a === 'end' || a === 'options';
    }
  };
})(window.YM);
