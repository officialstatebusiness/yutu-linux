/* Yutu game menu: the line to the computer.
   With the menu's own small server behind the page (bin/yutu-menu) every call below is real. Opened as a plain
   file, the same calls answer from a stand-in computer kept in this file, so every screen can still be tried. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  var token = '', mode = 'demo';
  var ready = null;   /* settles once the page knows whether a real computer is behind it */
  function whenReady(fn) { return (ready || Promise.resolve()).then(fn); }
  var PREFS_KEY = 'yutu-menu-prefs-3';

  function wait(ms, value) { return new Promise(function (ok) { setTimeout(function () { ok(value); }, ms); }); }

  function get(path) {
    return fetch(path, { headers: { 'X-Yutu-Token': token }, cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  }
  function act(op, args) {
    return fetch('/api/act', {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Yutu-Token': token },
      body: JSON.stringify({ op: op, args: args || {} })
    }).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .catch(function (e) { return { ok: false, error: 'The menu lost its line to the computer. (' + e.message + ')' }; });
  }

  /* ---------------------------------------------------------------- the stand-in computer */
  var sim = {
    wifiOn: true, nets: null, bluetooth: { on: true, connected: ['Game pad'] },
    volume: { level: 55, muted: false }, brightness: 70, battery: { percent: 82, state: 'discharging' },
    profile: 'half', gameMode: false
  };
  function simNets() {
    if (!sim.nets) sim.nets = YM.DEMO.wifi.map(function (n) { return Object.assign({}, n); });
    return sim.nets;
  }
  function simStatus() {
    var active = simNets().filter(function (n) { return n.active; })[0];
    return {
      wifi: { device: true, on: sim.wifiOn, ssid: sim.wifiOn && active ? active.ssid : null,
              signal: sim.wifiOn && active ? active.signal : 0, wired: false, blocked: null },
      bluetooth: { on: sim.bluetooth.on, connected: sim.bluetooth.on ? sim.bluetooth.connected : [] },
      volume: { level: sim.volume.level, muted: sim.volume.muted },
      brightness: sim.brightness,
      battery: { percent: sim.battery.percent, state: sim.battery.state,
                 words: sim.battery.percent + '% · about 5 hours left' },
      profile: sim.profile, profiles: ['crescent', 'half', 'gibbous'], gameMode: sim.gameMode
    };
  }
  function simAct(op, a) {
    switch (op) {
      case 'wifi-power': sim.wifiOn = !!a.on; return wait(350, { ok: true });
      case 'wifi-join': {
        var net = simNets().filter(function (n) { return n.ssid === a.ssid; })[0];
        if (!net) return wait(600, { ok: false, result: 'not-found', words: 'That network is out of reach now.' });
        if (net.secure && !net.known) {
          if (!a.password) return wait(200, { ok: false, result: 'needs-password', words: '' });
          if (a.password.length < 8) return wait(300, { ok: false, result: 'bad-password', words: 'A Wi-Fi password has at least 8 characters.' });
        }
        return wait(1700).then(function () {
          simNets().forEach(function (n) { n.active = false; });
          net.active = true; net.known = true;
          return { ok: true, result: 'ok', words: 'Joined ' + net.ssid + '.' };
        });
      }
      case 'wifi-leave': simNets().forEach(function (n) { n.active = false; }); return wait(300, { ok: true });
      case 'bluetooth': sim.bluetooth.on = !!a.on; return wait(300, { ok: true });
      case 'volume': sim.volume.level = a.level; if (a.level > 0) sim.volume.muted = false; return wait(20, { ok: true });
      case 'mute': sim.volume.muted = !!a.muted; return wait(20, { ok: true });
      case 'brightness': sim.brightness = a.level; return wait(20, { ok: true });
      case 'profile': sim.profile = a.key; return wait(200, { ok: true });
      case 'game-mode': sim.gameMode = !!a.on; if (a.on) sim.profile = 'gibbous'; return wait(250, { ok: true });
      case 'senses-log': return wait(1, { ok: true });
      case 'power': return wait(400, { ok: true, simulated: true });
      case 'launch': return wait(1100, { ok: true, simulated: true });
      case 'desktop': return wait(10, { ok: true, simulated: true });
      case 'prefs':
        try { localStorage.setItem(PREFS_KEY, JSON.stringify(a.prefs)); } catch (e) { /* private window: fine */ }
        return wait(1, { ok: true });
    }
    return wait(1, { ok: false, error: 'Unknown request.' });
  }
  function simState() {
    var items = [], prefs = {};
    YM.DEMO.games.forEach(function (g) { items.push(Object.assign({ kind: 'game' }, g)); });
    YM.DEMO.apps.forEach(function (a) { items.push(Object.assign({ kind: 'app' }, a)); });
    try { prefs = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}') || {}; } catch (e) { prefs = {}; }
    return {
      mode: 'demo', note: 'Test: stand-in computer', items: items,
      starter: { play: YM.DEMO.games.map(function (g) { return g.id; }), apps: YM.DEMO.starterApps.slice() },
      prefs: prefs, status: simStatus(),
      features: { wifi: true, bluetooth: true, brightness: true, gameMode: true, realPower: false, realDesktop: false }
    };
  }

  /* ---------------------------------------------------------------- what the menu calls */
  YM.api = {
    mode: function () { return mode; },

    init: function () {
      var meta = document.querySelector('meta[name="yutu-token"]');
      token = meta ? meta.getAttribute('content') || '' : '';
      var live = /^https?:$/.test(location.protocol) && token && token.indexOf('__') !== 0;
      if (!live) { mode = 'demo'; ready = Promise.resolve(); return Promise.resolve(simState()); }
      var first = get('/api/state').then(function (state) { mode = state.mode || 'linux'; return state; })
        .catch(function () { mode = 'demo'; return simState(); });
      ready = first.then(function () {});
      return first;
    },

    /* Every call waits for init: asked too early, the stand-in used to answer for a real computer. */
    load: function () {   /* is the computer busy? (the moving background then stands still) */
      return whenReady(function () { return mode === 'demo' ? wait(20, { busy: false }) : get('/api/load').catch(function () { return null; }); });
    },
    status: function () {
      return whenReady(function () { return mode === 'demo' ? wait(60, simStatus()) : get('/api/status').catch(function () { return null; }); });
    },

    wifiList: function (rescan) {
      return whenReady(function () {
        if (mode === 'demo') {
          return wait(rescan ? 900 : 80).then(function () {
            var list = simNets().slice().sort(function (x, y) { return (y.active ? 1 : 0) - (x.active ? 1 : 0) || y.signal - x.signal; });
            return { on: sim.wifiOn, networks: sim.wifiOn ? list : [], simulated: true };
          });
        }
        return get('/api/wifi' + (rescan ? '?rescan=1' : '')).catch(function () { return { on: false, networks: [], error: true }; });
      });
    },
    wifiPower: function (on) { return this.act('wifi-power', { on: on }); },
    wifiJoin: function (net, password) { return this.act('wifi-join', { ssid: net.ssid, password: password || '' }); },
    wifiLeave: function () { return this.act('wifi-leave'); },
    setBluetooth: function (on) { return this.act('bluetooth', { on: on }); },
    setVolume: function (level) { return this.act('volume', { level: level }); },
    setMute: function (muted) { return this.act('mute', { muted: muted }); },
    setBrightness: function (level) { return this.act('brightness', { level: level }); },
    setProfile: function (key) { return this.act('profile', { key: key }); },
    setGameMode: function (on) { return this.act('game-mode', { on: on }); },
    power: function (what) { return this.act('power', { what: what }); },
    launch: function (id, follow) { return this.act('launch', follow ? { id: id, follow: true } : { id: id }); },
    desktop: function () { return this.act('desktop'); },
    savePrefs: function (prefs) { return this.act('prefs', { prefs: prefs }); },

    act: function (op, args) { return whenReady(function () { return mode === 'demo' ? simAct(op, args || {}) : act(op, args); }); }
  };
})(window.YM);
