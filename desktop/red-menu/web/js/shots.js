/* Pictures of the screen. The page cannot see the screen: it asks the menu's service to take one (lib/yutumenu/
   shots.py) and shows what is in the person's pictures folder. The page only ever names a picture the service listed. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  if (typeof document === 'undefined') return;

  var COLS = 4, list = [], at = 0;
  function demo() { return YM.api.mode() === 'demo'; }
  function token() { var m = document.querySelector('meta[name="yutu-token"]'); return (m && m.getAttribute('content')) || ''; }
  function fetchList() {
    return fetch('/api/shots', { headers: { 'X-Yutu-Token': token() }, credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  }
  function src(shot) { return '/api/shot?id=' + encodeURIComponent(shot.id); }
  function words(shot) { return shot.at + (shot.standin ? ' (stand-in, not the screen)' : ''); }

  function take(delay) {
    if (demo()) return YM.play.note('Pictures need the menu’s own service. This is the stand-in computer.');
    /* "now" waits a moment so the panel that asked is gone from the picture */
    setTimeout(function () {
      YM.api.act('shot-take', { delay: delay }).then(function (res) {
        if (!res.ok) return YM.play.note(res.error || 'The picture was not saved.', 6000);
        if (!res.pending) return YM.play.note(res.standin ? 'Stand-in picture saved. The test stand does not capture this screen.' : 'Picture saved in ' + res.folder + '.', 5000);
        YM.play.note('Picture in ' + delay + ' seconds' + (res.standin ? ' (a stand-in: the test stand does not capture this screen).' : '. Show what you want in it.'), delay * 1000);
        if (YM.state.features.realDesktop) setTimeout(function () { YM.api.desktop(); }, 800);
        else setTimeout(function () {
          fetchList().then(function (d) { YM.play.note(d.error || 'Picture saved in ' + d.folder + '.', 5000); }).catch(function () {});
        }, delay * 1000 + 1500);
      });
    }, delay ? 0 : 450);
  }
  YM.shots = { take: take };

  function setUp() {
    var P = YM.play;
    P.views.gallery = function (box) {
      box.appendChild(P.el('h2', '', 'Saved pictures'));
      var where = P.el('p', 'fine', demo() ? 'Pictures need the menu’s own service.' : 'Looking…'), grid = P.el('div', 'pgrid');
      box.appendChild(where); box.appendChild(grid);
      box.appendChild(P.button('pline', 'Back', function () { P.show('main'); }));
      if (demo()) return;
      fetchList().then(function (d) {
        if (P.view() !== 'gallery' || !grid.isConnected) return;
        list = d.shots || [];
        where.textContent = list.length ? 'In ' + d.folder : 'No pictures yet. They will be kept in ' + d.folder + '.';
        if (d.error) where.textContent += ' Last try: ' + d.error;
        list.forEach(function (shot, i) {
          var b = P.button('pthumb', null, function () { at = i; P.show('picture', 1); }), img = document.createElement('img');
          img.loading = 'lazy'; img.alt = 'Picture from ' + words(shot); img.src = src(shot);
          b.appendChild(img); b.appendChild(P.el('span', '', words(shot))); grid.appendChild(b);
        });
        P.cols = COLS;
        P.focusOn(0);                                    /* the newest picture, or Back when there are none */
      }).catch(function () { where.textContent = 'The pictures could not be listed.'; });
    };
    P.views.picture = function (box) {
      var shot = list[at]; if (!shot) return;
      var img = document.createElement('img'); img.className = 'pfull'; img.alt = 'Picture from ' + words(shot); img.src = src(shot);
      box.appendChild(img);
      box.appendChild(P.el('p', '', (at + 1) + ' of ' + list.length + ' · ' + words(shot)));
      var bar = P.el('div', 'pbar');
      bar.appendChild(P.button('pline', 'Newer', function () { at = Math.max(0, at - 1); P.show('picture', 0); }));
      bar.appendChild(P.button('pline', 'Back', function () { P.show('gallery'); }));
      bar.appendChild(P.button('pline', 'Older', function () { at = Math.min(list.length - 1, at + 1); P.show('picture', 2); }));
      box.appendChild(bar);
    };
  }
  if (YM.play) setUp();
})(window.YM);
