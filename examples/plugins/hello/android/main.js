// Hello, the MuZiqMD test plugin (the Android part). The same things as the computer part
// (desktop/main.py): a page, a song menu action, a tools button, settings, a look (in plugin.json),
// a source with three test tones, events, a timer and its own storage.

const TONES = [
  { id: 'a', title: 'Sine in A', file: 'assets/tone-a.ogg' },
  { id: 'c', title: 'Sine in C', file: 'assets/tone-c.ogg' },
  { id: 'e', title: 'Sine in E', file: 'assets/tone-e.ogg' },
];

export function setup(app) {
  let started = 0;
  const { h } = app.ui;

  const say = text => {
    const style = app.settings.get('style', 'plain');
    app.toast(style === 'loud' ? text.toUpperCase() : style === 'quiet' ? text.toLowerCase() + '…' : text);
    app.storage.set('said', app.storage.get('said', 0) + 1);
  };
  const hello = song => {
    song = song || app.player.current();
    say(`${app.settings.get('greeting') || 'Hello'}, ${song ? song.title : 'silence'}!`);
  };

  // ---- a source: three test tones that come with the plugin ----
  const track = t => ({ id: t.id, title: t.title, artist: 'Hello plugin', album: 'Test tones', duration: 8, file: t.file });
  app.addSource({
    id: 'tones', name: 'Hello tones', icon: 'note',
    browse: () => TONES.map(track),
    search: text => TONES.filter(t => t.title.toLowerCase().includes(text.toLowerCase())).map(track),
    // asked before a tone plays: where it is (a file inside the plugin, here)
    resolve: t => t.file,
  });

  // ---- a page of its own ----
  // build(app, el, page): put the page in el; page.onClose(fn) runs fn when you leave it
  app.addPage('main', 'Hello', (app, el, page) => {
    const now = h('p.stitle');
    const info = h('p.muted');
    const refresh = () => {
      const s = app.player.current();
      now.textContent = 'Now: ' + (s ? `${s.title} — ${s.artist}` : 'nothing');
      info.textContent = `This is the Hello plugin's page. Songs started since it started: ${started}. Hellos said, ever: ${app.storage.get('said', 0)}.`;
    };
    refresh();
    page.onClose(app.on('track', refresh));
    el.append(now, info, h('div.inline.gap.wrap',
      h('button.btn', { type: 'button', onclick: () => { hello(); refresh(); } }, 'Say hello'),
      h('button.btn.ghost', { type: 'button', onclick: () => app.player.playSongs(TONES.map(t => app.makeSong(track(t), 'tones'))) }, 'Play the test tones')));
  }, { icon: 'plugin' });

  // ---- actions: in the songs' menu, and a button in Settings → Plugins ----
  app.addAction('hello', 'Say hello', songs => songs.slice(0, 3).forEach(s => hello(s)), { where: 'song', icon: 'info' });
  app.addAction('hello-tools', 'Say hello', () => hello(), { where: 'tools' });

  // ---- events ----
  app.on('track', song => {
    if (!song) return;
    started++;
    if (app.settings.get('announce')) hello(song);
  });
  app.on('ready', () => app.log(`ready: MuZiqMD ${app.muziqmd}, ${app.platform}`));
  app.settings.onChange((k, v) => app.log(`setting ${k} is now`, v));
  app.log('started (' + app.platform + ')');
}

export function teardown(app) {
  app.log('stopped');
}
