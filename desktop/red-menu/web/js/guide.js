/* Askaroo, the guide in the corner. He says one short thing about where you are and answers a few common
   questions. Every answer is written here: no model and no network. menu.js gives him the actions. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';
  var box, words, list, hooks = {}, quiet = false, last = '';

  var ASKS = [
    { q: 'How do I move around?', a: 'Point and click, or use the arrow keys or a pad. The shoulder buttons and Page Up and Down turn the page.' },
    { q: 'How do I add a game?', a: 'Pick an empty window with the plus on it, then choose what goes there.', go: ['link', 'Add one now'] },
    { q: 'My Wi-Fi', a: 'I can open the list of networks for you.', go: ['wifi', 'Open Wi-Fi'] },
    { q: 'Make games run faster', a: 'Quick settings has Game mode. It also comes on by itself when a game starts.', go: ['quick', 'Open settings'] },
    { q: 'Where is my desktop?', a: 'It is one step away, with your windows and dock.', go: ['desktop', 'Go to desktop'] }
  ];
  function button(text, run, cls) {
    var b = document.createElement('button'); b.type = 'button'; b.textContent = text; if (cls) b.className = cls;
    b.addEventListener('click', function (ev) { ev.stopPropagation(); run(); });
    return b;
  }
  function open() { box.classList.add('open', 'asking'); words.textContent = 'What can I help with?'; list.innerHTML = '';
    ASKS.forEach(function (ask) { list.appendChild(button(ask.q, function () { answer(ask); })); });
    list.appendChild(button('Hide the tips', function () { quiet = true; close(); }, 'soft')); }
  function answer(ask) { words.textContent = ask.a; list.innerHTML = '';
    if (ask.go) list.appendChild(button(ask.go[1], function () { close(); if (hooks[ask.go[0]]) hooks[ask.go[0]](); }));
    list.appendChild(button('Back', open, 'soft')); }
  function close() { box.classList.remove('asking'); list.innerHTML = ''; box.classList.toggle('open', !quiet); words.textContent = last; }

  YM.guide = {
    start: function (actions) {
      hooks = actions;
      box = document.getElementById('guide'); words = box.querySelector('p'); list = box.querySelector('.asks');
      box.querySelector('.who').addEventListener('click', function () { if (box.classList.contains('asking')) close(); else open(); });
      box.classList.add('open');
    },
    about: function (item) {
      if (!box) return;
      last = !item ? '' : item.kind === 'link' ? 'An empty window. Open it to put something here.'
        : item.kind === 'game' ? item.title + '. Open it and game mode comes on by itself.'
        : item.id === 'action:desktop' ? 'This takes you to your desktop.'
        : 'Open ' + item.title + ', or click me if you need a hand.';
      if (!box.classList.contains('asking')) words.textContent = last;
    },
    close: function () { if (box && box.classList.contains('asking')) { close(); return true; } return false; }
  };
})(window.YM);
