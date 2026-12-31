/* Yutu game menu: words, pictures drawn in code, looks and the stand-in content for the test.
   No company, store or product names in this file. */
window.YM = window.YM || {};
(function (YM) {
  'use strict';

  YM.EASE = 'cubic-bezier(0.22, 1, 0.36, 1)';   // "moonrise", the same curve Moon Mirror uses
  YM.MOVE_MS = 240;

  /* ---------------------------------------------------------------- looks
     Colours are the values of Yutu's own presets (desktop/moon-mirror/share/presets). `scene` paints the
     backdrop for that look. */
  YM.LOOKS = {
    'full-moon': {
      name: 'Full Moon', material: 'porcelain',
      colors: { background: '#0E1420', surface: '#1F4E8C', text: '#F4F1EA', muted: '#C9CED6',
                accent: '#6E9BD1', accent2: '#5FA37E', accent3: '#B87333', urgent: '#B23A33' },
      scene: { sky: ['#060a13', '#101d33', '#274863'], moon: '#f6efdc', glow: 'rgba(214,226,255,',
               peaks: ['#3b5f7d', '#28465f', '#182c40', '#0c1826'], mist: 'rgba(190,214,236,',
               river: ['#1d3a52', '#0a1420'], stars: true, dark: true }
    },
    'ember-tea': {
      name: 'Ember Tea', material: 'lacquer',
      colors: { background: '#140C07', surface: '#5A3418', text: '#FBEFE2', muted: '#C9B29B',
                accent: '#D9A15A', accent2: '#B87333', accent3: '#F2C14E', urgent: '#B23A33' },
      scene: { sky: ['#0d0705', '#2a120b', '#7a3a1c'], moon: '#ffd9a0', glow: 'rgba(255,190,120,',
               peaks: ['#7a4426', '#55301c', '#371d12', '#1c0e09'], mist: 'rgba(255,208,160,',
               river: ['#5a2c17', '#140a06'], stars: true, dark: true }
    },
    'ink-wash': {
      name: 'Ink Wash', material: 'paper',
      colors: { background: '#F2EEE3', surface: '#2B2B2B', text: '#1B1B1B', muted: '#6E6A61',
                accent: '#3A3A3A', accent2: '#5F7D6A', accent3: '#8C6A3F', urgent: '#B23A33' },
      scene: { sky: ['#f4f0e6', '#ece7da', '#ddd7c8'], moon: '#c8473c', glow: 'rgba(200,71,60,',
               peaks: ['#bdb9ad', '#96938a', '#66645e', '#33322f'], mist: 'rgba(244,240,230,',
               river: ['#d9d3c4', '#c4bead'], stars: false, dark: false }
    },
    'neon-karst': {
      name: 'Neon Karst', material: 'neon',
      colors: { background: '#07040F', surface: '#2A0E4A', text: '#F7F2FF', muted: '#A89BC4',
                accent: '#00E5FF', accent2: '#B6FF3B', accent3: '#FF4FD8', urgent: '#FF3B3B' },
      scene: { sky: ['#05030b', '#180a33', '#4a1470'], moon: '#ff8fe6', glow: 'rgba(255,79,216,',
               peaks: ['#3a1a6a', '#27104c', '#170a30', '#0a0418'], mist: 'rgba(0,229,255,',
               river: ['#1a0c3a', '#05030b'], stars: true, dark: true, grid: true }
    }
  };
  YM.LOOKS['jade-morning'] = { name: 'Jade morning', material: 'porcelain', day: true,
    colors: { background: '#E9FAFF', surface: '#FFFFFF', text: '#123B52', muted: '#4C7488', accent: '#0AA5D6', accent2: '#13A876', accent3: '#FF8A1F', urgent: '#D8392B' },
    scene: { moon: '#ffd23f', glow: 'rgba(255,210,63,', dark: false, grid: false } };
  YM.LOOKS['white-frame'] = { name: 'White frame', material: 'porcelain', day: true, mech: true, wall: 'wall-white',
    colors: { background: '#F7F7F9', surface: '#FFFFFF', text: '#16181D', muted: '#62656E', accent: '#D5101E', accent2: '#D5101E', accent3: '#FF5A3C', urgent: '#B30613' },
    scene: { moon: '#ff4038', glow: 'rgba(255,64,56,', dark: false, grid: false } };
  YM.LOOKS['red-core'] = { name: 'Red core', material: 'neon', day: true, mech: true, core: true, wall: 'wall-core',
    colors: { background: '#0A0103', surface: '#1C0508', text: '#FFE9EA', muted: '#D09094', accent: '#FF2430', accent2: '#FF2430', accent3: '#FF6A4A', urgent: '#FF3B3B' },
    scene: { moon: '#ff2430', glow: 'rgba(255,36,48,', dark: true, grid: false } };
  /* The standard look: white plates and a soft light-blue glow. `frost` = laid out like the red core, painted white. */
  YM.LOOKS['yuehua'] = { name: 'Yuehua (white and light blue)', material: 'porcelain', day: true, mech: true, frost: true,
    colors: { background: '#F3F8FD', surface: '#FFFFFF', text: '#16283C', muted: '#4C6178', accent: '#3A8AC7', accent2: '#2B6FAB', accent3: '#39739F', urgent: '#B23A33' },
    scene: { moon: '#8cc8f5', glow: 'rgba(95,174,232,', dark: false, grid: false } };
  YM.LOOK_ORDER = ['yuehua', 'red-core', 'white-frame', 'jade-morning', 'ember-tea', 'ink-wash', 'neon-karst'];
  YM.MATERIALS = ['auto', 'porcelain', 'lacquer', 'paper', 'neon'];
  YM.MATERIAL_WORDS = { auto: 'Automatic', porcelain: 'Porcelain', lacquer: 'Lacquer', paper: 'Paper', neon: 'Neon' };
  YM.DEPTH_ORDER = ['deep', 'gentle', 'flat'];
  YM.DEPTH_WORDS = { deep: 'Deep', gentle: 'Gentle', flat: 'Flat' };

  /* ---------------------------------------------------------------- Chinese captions
     Shown small beside the English when "Chinese captions" is on. Plain everyday words. */
  YM.ZH = {
    'Files': '文件', 'Browser': '浏览器', 'Terminal': '终端', 'Game stores': '游戏商店', 'Appearance': '外观',
    'AI workspace': '智能工作台', 'Desktop': '桌面', 'Link': '添加', 'Search': '搜索', 'Menu': '菜单',
    'Quick settings': '快捷设置', 'Wi-Fi': '无线网络', 'Bluetooth': '蓝牙', 'Sound': '声音', 'Brightness': '亮度',
    'Power mode': '电源模式', 'Game mode': '游戏模式', 'Sleep': '睡眠', 'Restart': '重启', 'Shut down': '关机',
    'Play': '游戏', 'Apps': '应用', 'Music': '音乐', 'Photos': '照片', 'Notes': '备忘录', 'Calculator': '计算器',
    'Settings': '设置', 'System Settings': '系统设置', 'Mail': '邮件', 'Calendar': '日历', 'Videos': '视频',
    'Text editor': '文本编辑器', 'Documents': '文档', 'Images': '图片', 'Quiet': '安静', 'Balanced': '均衡',
    'Fast': '高速', 'Link a tile': '添加磁贴', 'Go to desktop': '前往桌面', 'Game menu': '游戏菜单',
    'Options': '选项', 'Password': '密码', 'Clock': '时钟', 'Maps': '地图', 'Weather': '天气', 'Books': '图书',
    'Contacts': '通讯录', 'Reminders': '提醒事项', 'Messages': '信息', 'Camera': '相机', 'Downloads': '下载'
  };

  /* ---------------------------------------------------------------- pictures drawn in code
     Simple line pictures on a 24 x 24 grid, all drawn for this menu. */
  var G = {
    folder: '<path d="M3 7.5a2 2 0 0 1 2-2h4l2 2.2h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3.2 3.2 3.2 14.8 0 18M12 3c-3.2 3.2-3.2 14.8 0 18"/>',
    terminal: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 10l3 2.5L7 15M12.5 15H17"/>',
    spark: '<path d="M11 3l1.9 5.6L18.5 10.5l-5.6 1.9L11 18l-1.9-5.6L3.5 10.5l5.6-1.9z"/><path d="M18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
    store: '<path d="M5 8h14l-1 11.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 19.5z"/><path d="M9 8V7a3 3 0 0 1 6 0v1"/>',
    palette: '<path d="M12 3a9 9 0 1 0 0 18c1.3 0 1.9-1 1.5-2-.5-1.3.4-2.6 1.9-2.6H18a3 3 0 0 0 3-3.2C20.6 7.5 16.7 3 12 3z"/><path d="M7.5 11.5h.01M10.5 7.6h.01M15 7.9h.01" stroke-width="2.4"/>',
    desktop: '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M9 20h6M12 16v4"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.3-4.3"/>',
    gamepad: '<path d="M7 8h10a4.5 4.5 0 0 1 4.4 5.4l-.7 3.4a2.2 2.2 0 0 1-3.9.9L15 15.5H9l-1.8 2.2a2.2 2.2 0 0 1-3.9-.9l-.7-3.4A4.5 4.5 0 0 1 7 8z"/><path d="M8 10.4v3M6.5 11.9h3"/><path d="M15.2 10.8h.01M17.4 12.9h.01" stroke-width="2.2"/>',
    friend: '<circle cx="12" cy="12" r="9"/><path d="M8.5 13.5a4 4 0 0 0 7 0"/><path d="M9 9.5h.01M15 9.5h.01" stroke-width="2.2"/>',
    music: '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
    image: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.5"/><path d="M21 16l-5-5-8 8"/>',
    film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9.5v5l4.5-2.5z"/>',
    text: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 16h7"/>',
    mail: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3.5 7.5l8.5 6 8.5-6"/>',
    calc: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8"/><path d="M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01" stroke-width="2.2"/>',
    gear: '<path d="M12 2.8l1.6 2.3 2.7-.6.6 2.7 2.3 1.6-1.4 2.4 1.4 2.4-2.3 1.6-.6 2.7-2.7-.6L12 20.6l-1.6-2.3-2.7.6-.6-2.7-2.3-1.6 1.4-2.4-1.4-2.4 2.3-1.6.6-2.7 2.7.6z"/><circle cx="12" cy="11.7" r="3"/>',
    calendar: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8.5 3v4M15.5 3v4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    book: '<path d="M5 4.5h9a4 4 0 0 1 4 4V20H9a4 4 0 0 1-4-4z"/><path d="M5 16a4 4 0 0 1 4-4h9"/>',
    chat: '<path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.5 4v-4A2.5 2.5 0 0 1 4 13.5z"/>',
    app: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M9 9h.01M15 9h.01M9 15h.01M15 15h.01" stroke-width="2.4"/>',
    power: '<path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/>',
    sleep: '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z"/>',
    restart: '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4 3.8v4.4h4.4"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    chevR: '<path d="M9 5l7 7-7 7"/>',
    chevL: '<path d="M15 5l-7 7 7 7"/>',
    chevU: '<path d="M5 15l7-7 7 7"/>',
    chevD: '<path d="M5 9l7 7 7-7"/>',
    headset: '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><path d="M4 14h3v6H5.5A1.5 1.5 0 0 1 4 18.5zM20 14h-3v6h1.5a1.5 1.5 0 0 0 1.5-1.5z"/>',
    wired: '<path d="M8 4h8v6H8zM12 10v5M5 20v-3a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v3"/>',
    sun: '<circle cx="12" cy="12" r="3.6"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/>',
    unlink: '<path d="M6 6l12 12M18 6L6 18"/>',
    home: '<path d="M4 11l8-7 8 7v8a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19z"/><path d="M10 20.5V14h4v6.5"/>'
  };
  YM.GLYPHS = G;

  YM.glyph = function (name, extra) {
    return '<svg class="glyph ' + (extra || '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
      'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (G[name] || G.app) + '</svg>';
  };

  /* Wi-Fi fan: a dot and three arcs; arcs past the level are faint. level 0..3, or -1 for "off". */
  YM.wifiGlyph = function (level, extra) {
    var arcs = ['M8.6 15.2a4.8 4.8 0 0 1 6.8 0', 'M5.6 12.1a9 9 0 0 1 12.8 0', 'M2.6 9a13.3 13.3 0 0 1 18.8 0'];
    var s = '<svg class="glyph ' + (extra || '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" aria-hidden="true"><path d="M12 18.6h.01" stroke-width="2.6"' + (level < 0 ? ' opacity=".3"' : '') + '/>';
    for (var i = 0; i < 3; i++) s += '<path d="' + arcs[i] + '" opacity="' + (level >= i + 1 ? 1 : 0.25) + '"/>';
    if (level < 0) s += '<path d="M4 4l16 16" />';
    return s + '</svg>';
  };

  /* Four signal bars for the network list. percent 0..100 */
  YM.barsGlyph = function (percent) {
    var n = percent >= 75 ? 4 : percent >= 50 ? 3 : percent >= 25 ? 2 : 1, s = '<svg class="glyph bars" viewBox="0 0 24 24" aria-hidden="true">';
    for (var i = 0; i < 4; i++) {
      var hh = 5 + i * 4.3;
      s += '<rect x="' + (3 + i * 5) + '" y="' + (20 - hh) + '" width="3.4" height="' + hh + '" rx="1.2" fill="currentColor" opacity="' + (i < n ? 1 : 0.22) + '"/>';
    }
    return s + '</svg>';
  };

  YM.volumeGlyph = function (level, muted) {
    var s = '<svg class="glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<path d="M4 9.5h3l4.5-3.5v12L7 14.5H4z"/>';
    if (muted || level <= 0) s += '<path d="M16 9.5l5 5M21 9.5l-5 5"/>';
    else {
      s += '<path d="M15 9.5a3.5 3.5 0 0 1 0 5"/>';
      if (level > 45) s += '<path d="M17.6 7a7 7 0 0 1 0 10"/>';
    }
    return s + '</svg>';
  };

  YM.batteryGlyph = function (percent, charging) {
    var w = Math.max(1.5, 13 * Math.max(0, Math.min(100, percent)) / 100);
    var s = '<svg class="glyph battery' + (percent <= 15 && !charging ? ' low' : '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<rect x="2.5" y="7.5" width="17" height="9" rx="2.4"/><path d="M21.6 10.6v2.8"/>' +
      '<rect class="fill" x="4.5" y="9.5" width="' + w.toFixed(1) + '" height="5" rx="1" fill="currentColor" stroke="none"/>';
    if (charging) s += '<path d="M12.2 5.2L9 12.4h3.2l-1 6.4 3.8-7.6h-3.2z" fill="var(--bg)" stroke="currentColor" stroke-width="1.1"/>';
    return s + '</svg>';
  };

  /* The three power modes are moon phases. */
  YM.phaseGlyph = function (key) {
    var lit = key === 'crescent' ? 'M12 3a9 9 0 0 1 0 18a5.4 9 0 0 0 0-18z'
      : key === 'gibbous' ? 'M12 3a9 9 0 0 1 0 18a5 9 0 0 1 0-18z' : 'M12 3a9 9 0 0 1 0 18z';
    return '<svg class="glyph phase" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.5" opacity=".55"/>' +
      '<path d="' + lit + '" fill="currentColor"/></svg>';
  };

  /* Which picture fits an app: by the role or category words it carries. */
  /* No brand names on screen: a program known by a company or product name is shown as what it is.
     Games keep their own names (they are the person's library). Programs not in this list keep theirs. */
  var PLAIN = [
    ['Web browser', 'globe', /^(google chrome|chrome|chromium|chromium web browser|(mozilla )?firefox( esr| web browser)?|librewolf|safari|microsoft edge|brave( browser| web browser)?|opera|vivaldi|arc|tor browser)$/i],
    ['Game store', 'store', /^(steam|epic games launcher|heroic( games launcher)?|lutris|gog galaxy|battle\.net|ubisoft connect|ea app|itch)$/i],
    ['Chat', 'chat', /^(discord|slack|telegram( desktop)?|whatsapp|signal|microsoft teams|messenger)$/i],
    ['Video calls', 'chat', /^(zoom( workplace)?|skype|facetime|webex)$/i],
    ['Mail', 'mail', /^((mozilla )?thunderbird( mail)?|microsoft outlook|spark( desktop)?)$/i],
    ['Music player', 'music', /^(spotify|apple music|itunes|tidal)$/i],
    ['Video player', 'film', /^(vlc( media player)?|iina|quicktime player|netflix|plex)$/i],
    ['Documents', 'text', /^(microsoft word|libreoffice writer|pages)$/i],
    ['Spreadsheets', 'text', /^(microsoft excel|libreoffice calc|numbers)$/i],
    ['Slide maker', 'text', /^(microsoft powerpoint|libreoffice impress|keynote)$/i],
    ['Office programs', 'text', /^(libreoffice|onlyoffice( desktop editors)?)$/i],
    ['Code editor', 'text', /^(visual studio code|code - oss|vscodium|xcode|cursor|android studio)$/i],
    ['Image editor', 'image', /^(gimp|gnu image manipulation program|krita|adobe photoshop.*|corel.*|inkscape|canva|figma|affinity.*)$/i],
    ['3D studio', 'app', /^(blender|unreal editor.*|unity( hub)?)$/i],
    ['Screen recorder', 'film', /^(obs|obs studio)$/i],
    ['AI assistant', 'chat', /^(claude|chatgpt|gemini|copilot|atomic chat|ollama|lm studio)$/i]
  ];
  YM.plainNames = function (items) {
    var used = {};
    (items || []).forEach(function (it) {
      if (!it || (it.kind !== 'app' && it.kind !== 'game')) return;
      for (var i = 0; i < PLAIN.length; i++) {
        if (it.kind === 'game' && PLAIN[i][0] !== 'Game store') continue;     // computers often file a store's launcher under games
        if (!PLAIN[i][2].test(String(it.title).trim())) continue;
        var n = used[PLAIN[i][0]] = (used[PLAIN[i][0]] || 0) + 1;
        it.title = PLAIN[i][0] + (n > 1 ? ' ' + n : ''); it.glyph = PLAIN[i][1];
        delete it.icon; delete it.cover;                       // a brand's picture goes with its name
        return;
      }
    });
    return items;
  };
  YM.glyphFor = function (item) {
    if (item.glyph && G[item.glyph]) return item.glyph;
    var hay = ((item.role || '') + ' ' + (item.categories || []).join(' ') + ' ' + (item.title || '')).toLowerCase();
    var table = [['filemanager|files|folder', 'folder'], ['webbrowser|browser', 'globe'], ['terminal|console', 'terminal'],
      ['game', 'gamepad'], ['music|audio|sound', 'music'], ['photo|image|graphics|picture|viewer', 'image'],
      ['video|player|film|movie', 'film'], ['mail|email', 'mail'], ['calculator', 'calc'], ['calendar', 'calendar'],
      ['clock|timer', 'clock'], ['settings|preferences|appearance', 'gear'], ['texteditor|editor|notes|office|word', 'text'],
      ['book|reader|dictionary|documentviewer', 'book'], ['chat|message|instantmessaging', 'chat'], ['store|shop', 'store']];
    for (var i = 0; i < table.length; i++) if (new RegExp(table[i][0]).test(hay)) return table[i][1];
    return 'app';
  };

  /* ---------------------------------------------------------------- built-in actions */
  YM.ACTIONS = {
    desktop: { id: 'action:desktop', kind: 'action', action: 'desktop', title: 'Desktop', info: 'Leave the game menu', glyph: 'desktop' },
    appearance: { id: 'action:appearance', kind: 'action', action: 'appearance', title: 'Appearance', info: 'Looks, tile finish and depth', glyph: 'palette' },
    search: { id: 'action:search', kind: 'action', action: 'search', title: 'Search', info: 'Find a game or an app', glyph: 'search' },
    quick: { id: 'action:quick', kind: 'action', action: 'quick', title: 'Quick settings', info: 'Wi-Fi, sound, power', glyph: 'gear' }
  };

  /* ---------------------------------------------------------------- stand-in content (test only)
     Used when the page runs with no computer behind it. The two real titles are CarbonViber's own games;
     the rest are made up for the test. */
  YM.PICTURES = { 'Aether Circuit': 'art/aether.jpg', 'What Remains': 'art/whatremains.jpg', 'Askaroo': 'art/askaroo.jpg',
    'EPIC PDF': 'art/epicpdf.jpg', 'Grammar Tree': 'art/grammartree.jpg' };
  YM.DEMO = {
    games: [
      { id: 'demo:g1', title: 'Aether Circuit', info: 'Last played yesterday' },
      { id: 'demo:g2', title: 'What Remains', info: 'Last played 3 days ago' }
    ],
    apps: [
      { id: 'demo:askaroo', title: 'Askaroo', glyph: 'friend', info: 'Your desktop friend' },
      { id: 'demo:epic', title: 'EPIC PDF', glyph: 'text', info: 'Documents, slides and designs' },
      { id: 'demo:grammar', title: 'Grammar Tree', glyph: 'text', info: 'Sentence trees' },
      { id: 'demo:files', title: 'Files', role: 'files', glyph: 'folder', info: 'App' },
      { id: 'demo:browser', title: 'Web browser', role: 'browser', glyph: 'globe', info: 'App' },
      { id: 'demo:terminal', title: 'Terminal', role: 'terminal', glyph: 'terminal', info: 'App' },
      { id: 'demo:stores', title: 'Game stores', glyph: 'store', info: 'Add your game stores' },
      { id: 'demo:music', title: 'Music', glyph: 'music', info: 'App' },
      { id: 'demo:photos', title: 'Photos', glyph: 'image', info: 'App' },
      { id: 'demo:videos', title: 'Videos', glyph: 'film', info: 'App' },
      { id: 'demo:settings', title: 'Settings', glyph: 'gear', info: 'App' }
    ],
    starterApps: ['demo:askaroo', 'demo:epic', 'demo:grammar', 'demo:files', 'demo:browser', 'demo:terminal', 'demo:stores', 'demo:music', 'demo:photos', 'demo:videos', 'demo:settings', 'action:appearance', 'action:desktop'],
    wifi: [
      { ssid: 'Moon Gate', signal: 88, secure: true, band: '5 GHz', known: true, active: true },
      { ssid: 'Tea House', signal: 74, secure: true, band: '5 GHz', known: false },
      { ssid: 'Jade Rabbit Guest', signal: 61, secure: false, band: '2.4 GHz', known: false },
      { ssid: 'Karst Valley', signal: 47, secure: true, band: '6 GHz', known: false },
      { ssid: 'Courtyard', signal: 33, secure: true, band: '2.4 GHz', known: true },
      { ssid: 'Night River', signal: 18, secure: true, band: '2.4 GHz', known: false }
    ]
  };

  /* ---------------------------------------------------------------- the old calendar
     Day names of the traditional calendar, for the line under the clock. */
  var DAY_TENS = ['初', '十', '廿', '三'], DIGITS = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九'];
  var MONTHS = ['正', '二', '三', '四', '五', '六', '七', '八', '九', '十', '冬', '腊'];
  YM.lunarDay = function (n) {
    if (n === 10) return '初十';
    if (n === 20) return '二十';
    if (n === 30) return '三十';
    return DAY_TENS[Math.floor(n / 10)] + DIGITS[n % 10];
  };
  YM.lunarDate = function (date) {
    try {
      var parts = new Intl.DateTimeFormat('zh-CN-u-ca-chinese', { month: 'long', day: 'numeric' }).formatToParts(date);
      var month = '', day = '';
      parts.forEach(function (p) { if (p.type === 'month') month = p.value; if (p.type === 'day') day = p.value; });
      var mn = parseInt(month, 10);
      if (!isNaN(mn) && mn >= 1 && mn <= 12) month = (/闰/.test(month) ? '闰' : '') + MONTHS[mn - 1] + '月';
      var dn = parseInt(day, 10);
      if (!isNaN(dn) && dn >= 1 && dn <= 30) day = YM.lunarDay(dn);
      if (!month || !day) return '';
      return '农历' + month + day;
    } catch (e) { return ''; }
  };
})(window.YM);
