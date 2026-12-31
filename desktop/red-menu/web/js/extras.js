/* Home-screen comforts: a big clock with the Chinese date, a calmer background while nothing happens, a resting clock
   screen, recently played games first, a preview card, dim at night, battery saver, lighter effects when the computer
   cannot keep up, "surprise me" (F6) and a list of the controls (?). Each has a switch in the Look studio. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-menu-extras-1', RECENT = 'yutu-menu-recent', OWN = 'app:org.yutu.GameMenu';
  var NAMES = { clock: 'Big clock', calm: 'Calm background when still', rest: 'Resting screen after 3 minutes', recent: 'Recently played first',
                preview: 'Preview card', night: 'Dim at night', saver: 'Battery saver', auto: 'Lighter effects if slow' };
  function read(key) { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch (e) { return {}; } }
  function write(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch (e) { /* private window */ } }
  var saved = read(KEY), cfg = {};
  Object.keys(NAMES).forEach(function (k) { cfg[k] = saved[k] !== false; });
  var played = read(RECENT);

  /* ---- rules with no page in them (tests/extras_test.js) ---- */
  function arrange(ids, items, when) {            // games played lately come to the front, newest first; the rest keep their places
    var front = ids.filter(function (id) { return when[id] && items[id] && items[id].kind === 'game'; })
      .sort(function (a, b) { return when[b] - when[a]; });
    return front.concat(ids.filter(function (id) { return front.indexOf(id) < 0; }));
  }
  function playedWords(at, now) {
    if (!at) return '';
    var days = Math.round((new Date(new Date(now).toDateString()) - new Date(new Date(at).toDateString())) / 86400000);
    return days <= 0 ? 'Played today' : days === 1 ? 'Played yesterday' : days < 7 ? 'Played ' + days + ' days ago' : '';
  }
  function night(hour) { return hour >= 22 || hour < 7; }
  function low(battery) { return !!battery && battery.percent <= 20 && battery.state !== 'charging' && battery.state !== 'full'; }

  var X = YM.extras = {
    cfg: cfg, names: NAMES, arrange: arrange, playedWords: playedWords, night: night, low: low,
    set: function (k, on) { cfg[k] = !!on; write(KEY, cfg); if (X.refresh) X.refresh(); },
    home: function (ids, items) { ids = ids.filter(function (id) { return id !== OWN; }); return cfg.recent ? arrange(ids, items, played) : ids; },
    played: function (id) { played[id] = Date.now(); write(RECENT, played); },
    line: function (item) { return cfg.recent && item && item.kind === 'game' ? playedWords(played[item.id], Date.now()) : ''; },
    touch: function () {}, light: false
  };
  if (typeof document === 'undefined') return;

  var last = Date.now(), clock, rest, veil, card, help, frames = 0, slow = 0, shownFor = '';
  function el(tag, id, cls) { var e = document.createElement(tag); if (id) e.id = id; if (cls) e.className = cls; return e; }
  function body() { return document.body.classList; }
  function words(now) {
    var time = now.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    var zh = (now.getMonth() + 1) + '月' + now.getDate() + '日 星期' + '日一二三四五六'.charAt(now.getDay());
    return { time: time, en: now.toLocaleDateString('en', { weekday: 'long', month: 'long', day: 'numeric' }), zh: zh, lunar: (YM.lunarDate && YM.lunarDate(now)) || '' };
  }
  function paintClock(box, now) {
    var w = words(now), captions = !YM.state || !YM.state.settings || YM.state.settings.captions !== false;
    box.textContent = '';
    [['b', w.time], ['span', w.en], ['span', captions ? w.zh + (w.lunar ? ' · ' + w.lunar : '') : '']].forEach(function (p) {
      if (!p[1]) return; var e = document.createElement(p[0]); e.textContent = p[1]; box.appendChild(e);
    });
  }
  function resting() { return body().contains('resting'); }
  function wake() {
    last = Date.now();
    if (body().contains('calm')) { body().remove('calm'); speed(1); }
    if (resting()) { body().remove('resting'); rest.hidden = true; if (YM.restWall) YM.restWall(); return true; }
    return false;
  }
  X.touch = wake;
  function speed(rate) { var v = document.getElementById('wall'); if (v) v.playbackRate = rate; }
  function sleep() {
    body().add('resting'); rest.hidden = false; paintClock(rest.firstChild, new Date());
    var v = document.getElementById('wall'); if (v) v.pause();
  }
  function preview() {
    var S = YM.state, t = S && S.ready && S.rows[0].tiles[S.rows[0].pos], item = t && t.item;
    var picture = item && (item.cover || (YM.PICTURES && YM.PICTURES[item.title]));
    var show = cfg.preview && picture && !S.layers.length && !S.desktop && !body().contains('office') && Date.now() - last > 900;
    var id = show ? item.id : '';
    if (id === shownFor) return;
    shownFor = id; card.hidden = !id; card.textContent = '';
    if (!id) return;
    var img = document.createElement('img'); img.alt = ''; img.src = picture; card.appendChild(img);
    var v = document.createElement('video'); v.muted = true; v.loop = true; v.playsInline = true;       // a clip, if one was put in web/art/clips
    v.addEventListener('canplay', function () { if (shownFor === id) { img.replaceWith(v); v.play().catch(function () {}); } });
    v.src = 'art/clips/' + item.title.toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.mp4';
    var name = document.createElement('p'); name.textContent = item.title; card.appendChild(name);
  }
  function step() {
    var S = YM.state, now = new Date(), idle = Date.now() - last;
    if (!S || !S.ready) return;
    var pads = navigator.getGamepads ? navigator.getGamepads() : [];
    for (var i = 0; i < pads.length; i++) if (pads[i] && (pads[i].buttons.some(function (b) { return b.pressed; }) || pads[i].axes.some(function (a) { return Math.abs(a) > 0.5; }))) wake();
    body().toggle('night', cfg.night && night(now.getHours()));
    body().toggle('saving', cfg.saver && low(S.status && S.status.battery));
    body().toggle('no-clock', !cfg.clock);
    var calm = cfg.calm && idle > 8000 && !resting();
    body().toggle('calm', calm); speed(calm || body().contains('saving') ? 0.5 : 1);
    /* senses.js calls touch() for a hand or a word, so those count as input too */
    if (cfg.rest && idle > 180000 && !resting() && !document.hidden && !document.getElementById('intro')) sleep();
    paintClock(clock, now); if (resting()) paintClock(rest.firstChild, now);
    preview();
    /* too slow for ten seconds in a row: drop the costliest effects until the menu is next started */
    var f = (YM.frames || 0) - frames; frames = YM.frames || 0;
    slow = cfg.auto && document.hasFocus() && !document.hidden && !resting() && f > 0 && f < 24 ? slow + 1 : 0;
    if (slow === 10 && !X.light) { X.light = true; if (YM.menu && YM.menu.toast) YM.menu.toast('Some effects are off so the menu stays smooth.'); }
  }
  X.surprise = function () {
    var S = YM.state; if (!S || !S.ready || S.layers.length) return;
    var tiles = S.rows[0].tiles, pick = [];
    tiles.forEach(function (t, j) { if (t.item.kind === 'game') pick.push(j); });
    if (!pick.length) tiles.forEach(function (t, j) { if (t.item.kind === 'app') pick.push(j); });
    pick = pick.filter(function (j) { return j !== S.rows[0].pos; });
    if (pick.length && YM.menu) YM.menu.focus(pick[Math.floor(Math.random() * pick.length)]);
  };
  function controls(yes) {
    help.hidden = !yes;
  }
  function start() {
    clock = el('div', 'bigclock'); document.body.appendChild(clock);
    veil = el('div', 'veil'); var wall = document.getElementById('wall');
    document.body.insertBefore(veil, wall ? wall.nextSibling : document.body.firstChild);
    card = el('div', 'preview'); card.hidden = true; document.body.appendChild(card);
    rest = el('div', 'rest'); rest.hidden = true; rest.appendChild(el('div', '', 'face')); var hint = document.createElement('p'); hint.textContent = 'Press any key'; rest.appendChild(hint); document.body.appendChild(rest);
    help = el('div', 'keys'); help.hidden = true; help.setAttribute('role', 'dialog');
    [['Arrows', 'move'], ['Enter', 'open'], ['Esc', 'back or menu'], ['Space', 'options for a panel'], ['Tab', 'sound, Wi-Fi, battery'], ['Type', 'search'],
     ['F3', 'game menu or office desktop'], ['F4', 'Look studio'], ['F6', 'surprise me'], ['F7', 'resume the last game'], ['F2', 'play log and pictures'], ['F8', 'something is wrong'], ['F9', 'picture of the menu'], ['?', 'this list']].forEach(function (r) {
      var p = document.createElement('p'), k = document.createElement('b'); k.textContent = r[0]; p.appendChild(k); p.appendChild(document.createTextNode(r[1])); help.appendChild(p);
    });
    document.body.appendChild(help);
    window.addEventListener('keydown', function (e) {
      if (wake()) { e.preventDefault(); e.stopImmediatePropagation(); return; }      // the key that wakes does nothing else
      var typing = /^(INPUT|TEXTAREA)$/.test(e.target.tagName) || (YM.state && YM.state.layers.length);
      if (!help.hidden) { e.preventDefault(); e.stopImmediatePropagation(); controls(false); return; }
      if (e.key === '?' && !typing) { e.preventDefault(); e.stopImmediatePropagation(); controls(true); }
      else if (e.key === 'F6') { e.preventDefault(); X.surprise(); }
    }, true);
    ['pointerdown', 'wheel'].forEach(function (n) { window.addEventListener(n, function () { wake(); controls(false); }, { capture: true, passive: true }); });
    window.addEventListener('pointermove', function (e) { if (e.movementX || e.movementY) wake(); }, { capture: true, passive: true });
    X.refresh = step;
    setInterval(step, 1000); step();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})(window.YM);
