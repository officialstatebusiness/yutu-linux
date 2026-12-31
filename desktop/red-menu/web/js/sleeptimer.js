/* Sleep timer: off, or 15/30/60/90 minutes. In the last minute the screen and the menu's sounds fade, a warning
   shows, and any press cancels. Then it shuts down through the menu's ordinary power action.
   It lives in the menu's page: if the menu is closed, the timer is gone. While a game (or anything else) is in front,
   it does not shut down; the one-minute warning starts when the menu is in front again, so nothing unsaved is lost.
   Needs lock.js (the panel) and api.js. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var KEY = 'yutu-sleep', CHOICES = [0, 15, 30, 60, 90], LAST = 60000, ASLEEP = 300000;

  /* ---------------- rules with no page in them (tests/pad_test.js) ---------------- */
  function start(minutes, now) {
    return CHOICES.indexOf(minutes) > 0 ? { minutes: minutes, due: now + minutes * 60000, warnEnd: 0, seen: now } : null;
  }
  /* state -> { state, do: 'off' | 'wait' | 'held' | 'warn' | 'shutdown' }. front: the menu is what the person sees. */
  function step(s, now, front) {
    if (!s) return { state: null, do: 'off' };
    /* a long gap means the computer itself was asleep: do not shut down someone who has just come back */
    if (now - s.seen > ASLEEP) return { state: null, do: 'off' };
    var n = { minutes: s.minutes, due: s.due, warnEnd: s.warnEnd, seen: now };
    if (now < n.due - LAST) return { state: n, do: 'wait' };
    if (!front) { n.warnEnd = 0; return { state: n, do: 'held' }; }
    if (!n.warnEnd) n.warnEnd = now + LAST;                      /* always a whole minute of warning */
    else if (now >= n.warnEnd + 10000) n.warnEnd = now + LAST;   /* the warning was not being shown: give it again */
    if (now >= n.warnEnd) return { state: null, do: 'shutdown' };
    return { state: n, do: 'warn' };
  }
  function fade(warnEnd, now) { return Math.max(0, Math.min(1, 1 - (warnEnd - now) / LAST)); }

  var T = YM.sleeptimer = { choices: CHOICES, start: start, step: step, fade: fade };
  if (typeof document === 'undefined') return;

  var state = null, panel = null, veil = null, count = null, padTimer = null, held = {}, cancelled = 0;
  /* a timer belongs to one run of the menu service; it outlives the window, which closes for a game */
  try { var first = document.querySelector('meta[name="yutu-first"]'); if (first && first.getAttribute('content') === '1') localStorage.removeItem(KEY); } catch (e) { /* private window */ }
  try { state = JSON.parse(localStorage.getItem(KEY)) || null; if (state) { state.warnEnd = 0; state.seen = Date.now(); } } catch (e) { state = null; }
  function keep() { try { if (state) localStorage.setItem(KEY, JSON.stringify(state)); else localStorage.removeItem(KEY); } catch (e) { /* private window */ } }
  function say(words) { if (YM.menu && YM.menu.toast) YM.menu.toast(words); }
  function quiet(level) { if (YM.sound && YM.sound.fade) YM.sound.fade(level); }

  function padDown() {
    var out = {}, list = navigator.getGamepads ? navigator.getGamepads() : [];
    Array.prototype.forEach.call(list, function (p, i) {
      if (!p) return;
      p.buttons.forEach(function (b, n) { if (b.pressed) out[i + 'b' + n] = true; });
      p.axes.forEach(function (a, n) { if (Math.abs(a) > 0.6) out[i + 'a' + n] = true; });
    });
    return out;
  }
  function watchPads() {
    var now = padDown();
    if (cancelled) { if (Date.now() - cancelled > 150 && !Object.keys(now).length) clearWarning(); return; }
    if (Object.keys(now).some(function (k) { return !held[k]; })) cancel();
    held = now;
  }
  function warn() {
    if (panel) return;
    if (YM.extras) YM.extras.touch();                            /* off the resting screen, so the warning is seen */
    veil = document.createElement('div'); veil.id = 'sleepfade'; document.body.appendChild(veil);
    panel = YM.panel.open({ title: 'Shutting down soon', cls: 'st-warn', build: function (p) {
      p.text('The sleep timer is about to shut the computer down.');
      count = p.text('', 'st-count');
      p.text('Press anything to keep it on.', 'yp-note');
      p.button(p.group('yp-row'), 'Keep the computer on', cancel);
    }, act: function () { cancel(); return true; }, key: function () { cancel(); return true; } });
    cancelled = 0; held = padDown(); padTimer = setInterval(watchPads, 50);
  }
  function clearWarning() {
    clearInterval(padTimer); padTimer = null; cancelled = 0;
    if (panel) { var p = panel; panel = null; YM.panel.close(p); }
    if (veil) { veil.remove(); veil = null; }
    quiet(1);
  }
  /* the panel stays up until the press is let go, so that press does nothing else */
  function cancel() {
    if (cancelled || !panel) return;
    cancelled = Date.now(); state = null; keep(); quiet(1);
    if (veil) veil.style.opacity = 0;
    say('Sleep timer cancelled. The computer stays on.');
  }
  function shutDown() {
    clearWarning();
    YM.api.power('shutdown').then(function (res) {
      if (res && res.simulated) say('Test menu: on Yutu the computer would shut down now.');
      else if (!res || !res.ok) say((res && res.error) || 'The computer could not be shut down.');
    });
  }
  function tick() {
    if (cancelled) return;
    var now = Date.now(), r = step(state, now, !document.hidden && document.hasFocus());
    state = r.state; keep();
    if (r.do === 'warn') {
      warn();
      if (YM.extras) YM.extras.touch();
      var level = fade(state.warnEnd, now);
      veil.style.opacity = (level * 0.9).toFixed(2); quiet(1 - level);
      count.textContent = Math.max(1, Math.ceil((state.warnEnd - now) / 1000)) + ' seconds';
    } else if (r.do === 'shutdown') shutDown();
    else if (panel) clearWarning();
  }
  ['pointerdown', 'wheel'].forEach(function (n) { window.addEventListener(n, function () { if (panel) cancel(); }, { capture: true, passive: true }); });
  setInterval(tick, 1000);

  T.set = function (minutes) { clearWarning(); state = start(minutes, Date.now()); keep(); };
  T.open = function () {
    if (YM.lock && YM.lock.stop(T.open)) return;                 /* it shuts the computer down, so it is guarded like power */
    YM.panel.open({ title: 'Sleep timer', build: function (p) {
      var left = state ? Math.max(1, Math.ceil((state.due - Date.now()) / 60000)) : 0;
      p.text(state ? 'On: shuts the computer down in about ' + left + (left === 1 ? ' minute.' : ' minutes.') : 'Off.');
      var g = p.group('yp-row');
      CHOICES.forEach(function (m) {
        var on = (state ? state.minutes : 0) === m;
        p.button(g, (m ? m + ' minutes' : 'Off') + (on ? ' ✓' : ''), function () { T.set(m); p.render('m' + m); }, 'yp-btn', 'm' + m);
      });
      p.text('In the last minute the screen and menu sounds fade, and any press cancels. The computer is shut down, so save your work first.', 'yp-note');
      p.text('It only works while this menu is running. While a game is in front it does not shut down: the last-minute warning starts when you come back to the menu.', 'yp-note');
      p.button(p.group('yp-row'), 'Close', function () { YM.panel.close(p); });
    } });
  };
})(window.YM);
