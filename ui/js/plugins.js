// MuZiqMD plugins on Android: the JavaScript part of each plugin that's on, what they add (pages,
// sources, looks, styles, icons, menu actions), Settings → Plugins, and adding one (from a file or the
// catalogue) after showing what it says it does, with a warning that a plugin can do anything MuZiqMD can.
// The phone unpacks and checks plugin files (Plugins.java) and serves them at /plugins/<id>/…; a plugin's
// "android" entry is an ES module whose setup(app) gets the object made by makeApp below. The same
// names as on the computer (desktop/muziqmd/plugins/api.py), in camelCase. docs/plugins.md has it all.
import * as api from './api.js';
import { ctx } from './ctx.js';
import * as ui from './ui.js';
import { h, icon, btn, toast, dialog, closeDialog, confirmBox, plural, setIcon, resetIcon, hasIcon } from './ui.js';
import { THEMES, addTheme, removeThemes, applyTheme } from './theme.js';

export const API_VERSION = 1;
export const EVENTS = ['ready', 'track', 'playing', 'position', 'listened', 'library', 'like', 'rating', 'queue', 'quit'];
export const USES = {
  network: 'Goes on the internet', files: 'Reads or writes files on this device', microphone: 'Listens through the microphone',
  playback: 'Controls what plays', library: 'Reads or changes your library, likes, ratings and playlists',
  interface: 'Changes how MuZiqMD looks or adds to its screens', notifications: 'Shows notifications',
};
export const WARNING = 'Plugins can change anything in MuZiqMD and use your files, your music and the internet, like MuZiqMD itself. Install only plugins you trust.';
export const DEFAULT_CATALOGUE = 'https://raw.githubusercontent.com/cod-ME/MuZiqMD-plugins/main/index.json';
const MARK = 'muz-plugin-starting';     // set while a plugin starts: if the page dies then, it's turned off

// ---------------- what's installed and running ----------------
const reg = { page: new Map(), action: new Map(), source: new Map(), style: new Map(), icon: new Map() };
const loaded = new Map();         // id -> { manifest, app, mod }
const problems = new Map();       // id -> why it isn't running
const errors = new Map();         // id -> [{at, msg, stack}]
const listeners = Object.fromEntries(EVENTS.map(e => [e, []]));
const tracks = new Map();         // song key -> the track it was made from (to play it)
let installed = [];               // [{id, manifest | null, problem, stamp}]
let pluginsDir = '';
let isReady = false;
let notice = '';

const state = () => (ctx.settings.plugins && typeof ctx.settings.plugins === 'object') ? ctx.settings.plugins : {};
async function saveState(st) { await ctx.saveSettings({ plugins: { ...st } }); }
const isOn = id => (state()[id] || {}).on !== false;
const runsHere = m => !!(m && (m.android || (m.themes && m.themes.length)));
export const manifestOf = id => (loaded.get(id) || {}).manifest || ((installed.find(p => p.id === id) || {}).manifest) || null;

function fail(id, where, e) {
  const msg = where + ': ' + ((e && e.message) || String(e));
  const list = errors.get(id) || [];
  list.push({ at: Date.now(), msg, stack: (e && e.stack) || '' });
  errors.set(id, list.slice(-20));
  console.error('[plugin ' + id + '] ' + msg);
  changed('errors');
}
function call(id, fn, ...args) {
  try {
    const r = fn(...args);
    if (r && typeof r.then === 'function') r.catch(e => fail(id, fn.name || 'a handler', e));
    return r;
  } catch (e) { fail(id, fn.name || 'a handler', e); return undefined; }
}
export function emit(ev, ...args) {
  if (ev === 'ready') isReady = true;
  for (const [id, fn] of listeners[ev] || []) call(id, fn, ...args);
}

// What plugins add changes: the sidebar, the menus, Settings → Plugins, the look
let changedKinds = new Set(), changedTimer = 0;
const watchers = new Set();
function changed(kind) {
  changedKinds.add(kind);
  clearTimeout(changedTimer);
  changedTimer = setTimeout(() => {
    const k = changedKinds; changedKinds = new Set();
    if (k.has('page') || k.has('source')) ctx.renderNav && ctx.renderNav();
    if (k.has('theme')) applyTheme(ctx.settings);
    const hash = location.hash;
    if ((k.has('page') || k.has('source')) && /^#\/(p|ps)\//.test(hash)) ctx.render();
    for (const fn of watchers) { try { fn(k); } catch (e) { console.error(e); } }
  }, 40);
}

// ---------------- starting and stopping ----------------
export async function startPlugins() {
  ctx.plugins = { actions: pluginActions, nav: pluginNav, prepare: prepareQueue };
  wireEvents();
  ctx.player.prepare = prepareQueue;
  let crashed = null;
  try { crashed = localStorage.getItem(MARK); localStorage.removeItem(MARK); } catch (e) { /* ignore */ }
  await refreshInstalled();
  if (crashed) {
    const st = state();
    st[crashed] = { ...(st[crashed] || {}), on: false };
    await saveState(st);
    const m = manifestOf(crashed);
    notice = `MuZiqMD's page stopped while the plugin “${(m && m.name) || crashed}” was starting, so it's been turned off. Turn it on again in Settings → Plugins.`;
    toast(notice, { ms: 12000, action: 'Plugins', onAction: () => ctx.go('#/settings/plugins') });
  }
  for (const p of installed) {
    if (!p.manifest) { problems.set(p.id, p.problem); continue; }
    if (isOn(p.id) && runsHere(p.manifest)) await load(p.id);
  }
  applyTheme(ctx.settings);       // a plugin's look you picked: now that it's there
  setTimeout(() => emit('ready'), 0);
  setTimeout(() => checkPluginUpdates().catch(() => {}), 9000);
}

async function refreshInstalled() {
  try {
    const r = await api.get('/api/plugins');
    installed = r.plugins || [];
    pluginsDir = r.dir || '';
  } catch (e) { installed = []; }
}

export async function load(id) {
  if (loaded.has(id)) return true;
  const p = installed.find(x => x.id === id);
  if (!p || !p.manifest) { problems.set(id, (p && p.problem) || 'not installed'); return false; }
  const m = p.manifest;
  if (!runsHere(m)) return false;
  const app = makeApp(m, p);
  loaded.set(id, { manifest: m, app, mod: null });
  problems.delete(id);
  try { localStorage.setItem(MARK, id); } catch (e) { /* ignore */ }
  try {
    for (const t of m.themes || []) app.addTheme(t);
    await app.storage._load();
    if (m.android) {
      const mod = await import(`/plugins/${id}/${m.android}?v=${encodeURIComponent(m.version + '-' + (p.stamp || 0))}`);
      loaded.get(id).mod = mod;
      if (typeof mod.setup === 'function') await mod.setup(app);
    }
    return true;
  } catch (e) {
    problems.set(id, "Couldn't start: " + (e.message || e));
    fail(id, 'starting', e);
    unload(id);
    return false;
  } finally {
    try { localStorage.removeItem(MARK); } catch (e) { /* ignore */ }
  }
}

export function unload(id) {
  const lp = loaded.get(id);
  if (!lp) return;
  loaded.delete(id);
  if (lp.mod && typeof lp.mod.teardown === 'function') { try { lp.mod.teardown(lp.app); } catch (e) { fail(id, 'stopping', e); } }
  lp.app._dispose();
  for (const [kind, map] of Object.entries(reg)) {
    let any = false;
    for (const [k, r] of [...map]) if (r.owner === id) { map.delete(k); any = true; if (kind === 'icon') resetIcon(k); if (kind === 'style') r.el.remove(); }
    if (any) changed(kind);
  }
  for (const ev of EVENTS) listeners[ev] = listeners[ev].filter(([o]) => o !== id);
  removeThemes(id);
  changed('theme');
}

export async function setOn(id, on) {
  if (on) notice = '';
  const st = state();
  st[id] = { ...(st[id] || {}), on: !!on };
  await saveState(st);
  if (on) return load(id);
  unload(id);
  return true;
}

// ---------------- the API a plugin gets ----------------
function makeApp(m, p) {
  const id = m.id;
  const cleanup = [];
  let alive = true;
  let store = {}, storeTimer = 0;
  const base = '/plugins/' + id + '/';
  const watch = [];
  const app = {
    id, manifest: m, name: m.name, version: m.version, muziqmd: ctx.info.version || '', api: API_VERSION,
    platform: api.isAndroid ? 'android' : 'browser', dir: base,
    // MuZiqMD itself, for anything the API doesn't cover (full access)
    ctx, ui, backend: api,
    path: rel => base + String(rel || '').replace(/^\/+/, ''),
    file: rel => (pluginsDir ? pluginsDir + '/' + id + '/' : base) + String(rel || '').replace(/^\/+/, ''),
    log: (...a) => console.log('[plugin ' + id + ']', ...a),
    toast: (text, ms = 3800) => toast(String(text), { ms }),
    settings: {
      get(key, dflt) {
        const s = (state()[id] || {}).settings || {};
        if (key in s) return s[key];
        const d = (m.settings || []).find(x => x.key === key);
        return d ? d.default : dflt;
      },
      async set(key, value) { await setSetting(id, key, value); },
      all() { return Object.fromEntries((m.settings || []).map(s => [s.key, app.settings.get(s.key)])); },
      onChange(fn) { watch.push(fn); return () => { const i = watch.indexOf(fn); if (i >= 0) watch.splice(i, 1); }; },
      _watch: watch,
    },
    storage: {
      async _load() { try { const r = await api.get('/api/plugins/data', { id }); store = (r && typeof r === 'object') ? r : JSON.parse(r || '{}'); } catch (e) { store = {}; } },
      get(k, d) { return k in store ? store[k] : d; },
      set(k, v) { store[k] = v; save(); },
      delete(k) { delete store[k]; save(); },
      all() { return { ...store }; },
    },
    on(ev, fn) {
      if (!EVENTS.includes(ev)) throw new Error(`MuZiqMD has no event “${ev}” (there are: ${EVENTS.join(', ')})`);
      const entry = [id, fn];
      listeners[ev].push(entry);
      const off = () => { listeners[ev] = listeners[ev].filter(x => x !== entry); };
      cleanup.push(off);
      if (ev === 'ready' && isReady) setTimeout(() => loaded.has(id) && call(id, fn), 0);
      return off;
    },
    player: {
      current: () => ctx.player.current, playing: () => ctx.player.playing, position: () => ctx.player.position,
      duration: () => ctx.player.duration, queue: () => ctx.player.upNext(),
      play: () => ctx.player.engine.play ? ctx.player.engine.play() : ctx.player.toggle(),
      pause: () => ctx.player.engine.pause ? ctx.player.engine.pause() : ctx.player.toggle(),
      toggle: () => ctx.player.toggle(), next: () => ctx.player.next(), prev: () => ctx.player.prev(),
      seek: t => ctx.player.seek(+t), setVolume: v => ctx.player.setVolume(+v),
      playSongs: (songs, index = 0, { shuffle = false, label = '' } = {}) => ctx.player.playList(songs.map(asSong), index, { shuffle, label: label || m.name }),
      playNext: songs => ctx.player.playNext(songs.map(asSong)),
      addToQueue: songs => ctx.player.addToQueue(songs.map(asSong)),
    },
    library: {
      songs: () => ctx.lib.songs.slice(), everything: () => ctx.lib.allSongs.slice(),
      find: key => ctx.lib.byKey.get(key) || null,
      async search(text, limit = 200) { const { filterSongs } = await import('./library.js'); return filterSongs(ctx.lib.songs, text, ctx.lib).slice(0, limit); },
      stats: s => ({ ...ctx.state.songStat(typeof s === 'string' ? s : s.key) }),
      like: (s, on = true) => ctx.state.setFav(typeof s === 'string' ? s : s.key, !!on),
      rate: (s, stars) => ctx.state.setRating(typeof s === 'string' ? s : s.key, stars),
      playlists: () => ctx.state.listPlaylists(),
    },
    addPage(pageId, title, build, { icon: ic = 'plugin', sidebar = true } = {}) {
      reg.page.set(id + ':' + pageId, { owner: id, id: pageId, title: String(title), build, icon: ic, sidebar, app });
      changed('page');
    },
    openPage: pageId => ctx.go('#/p/' + encodeURIComponent(id + ':' + pageId)),
    addAction(actionId, title, run, { where = 'song', icon: ic = 'plugin', when = null } = {}) {
      if (!['song', 'tools'].includes(where)) throw new Error("an action goes where: 'song' or where: 'tools'");
      reg.action.set(id + ':' + actionId, { owner: id, id: actionId, title: String(title), run, where, icon: ic, when });
      changed('action');
    },
    addSource(src) {
      if (!src || !src.id || typeof src.search !== 'function') throw new Error('a source needs an id and a search(text) function');
      reg.source.set(id + ':' + src.id, { owner: id, id: String(src.id), name: String(src.name || src.id), icon: src.icon || 'cloud',
        search: src.search, browse: src.browse || null, resolve: src.resolve || null, app });
      changed('source');
      return src.id;
    },
    makeSong(track, source) { return makeSong(id, source || firstSource(id), track); },
    addTheme(t) {
      const key = 'plugin:' + id + ':' + (t.id || 'theme');
      let css = '';
      if (t.font && t.font.file) css += `@font-face { font-family: '${String(t.font.family).replace(/'/g, '')}'; src: url('${base}${t.font.file}'); }\n`;
      addTheme(key, { ...t, plugin: id, font: t.font && t.font.family ? t.font.family : '', css });
      if (t.css && /\.css$/i.test(t.css) && !t.css.includes('{')) {
        fetch(base + t.css).then(r => r.ok ? r.text() : '').then(text => { if (THEMES[key]) { THEMES[key].css += text; changed('theme'); } }).catch(() => {});
      } else if (t.css) THEMES[key].css += t.css;
      changed('theme');
    },
    addStyle(css) {
      const el = document.createElement('style');
      el.dataset.plugin = id;
      el.textContent = String(css);
      document.head.append(el);
      const key = id + ':' + Math.random().toString(36).slice(2);
      reg.style.set(key, { owner: id, el });
      return () => { el.remove(); reg.style.delete(key); };
    },
    async addIcon(name, svg) {
      if (/\.svg$/i.test(svg) && !svg.includes('<')) svg = await (await fetch(base + svg)).text();
      reg.icon.set(name, { owner: id, svg });
      setIcon(name, svg);
      changed('icon');
    },
    async fetch(url, { method = 'GET', headers = {}, body = undefined, json = undefined, timeout = 20 } = {}) {
      const hs = { ...headers };
      if (json !== undefined) { body = JSON.stringify(json); hs['Content-Type'] = hs['Content-Type'] || 'application/json'; }
      const r = await api.net({ url, method, headers: hs, body, timeout: timeout * 1000 });
      if (!r || !r.status) throw new Error((r && r.error) || 'no connection');
      const text = r.body || '';
      return { status: r.status, ok: r.status >= 200 && r.status < 300, text, url, json: () => JSON.parse(text) };
    },
    later(seconds, fn, repeat = false) {
      const t = repeat ? setInterval(() => alive && call(id, fn), seconds * 1000) : setTimeout(() => alive && call(id, fn), seconds * 1000);
      const stop = () => (repeat ? clearInterval(t) : clearTimeout(t));
      cleanup.push(stop);
      return stop;
    },
    onUnload(fn) { cleanup.push(fn); },
    _dispose() { alive = false; for (const fn of cleanup.reverse()) { try { fn(); } catch (e) { /* ignore */ } } cleanup.length = 0; },
  };
  function save() {
    clearTimeout(storeTimer);
    storeTimer = setTimeout(() => api.post('/api/plugins/data', store, { id }).catch(e => fail(id, 'storage', e)), 300);
  }
  function asSong(s) { return s && !s.key && s.id !== undefined ? app.makeSong(s) : s; }
  return app;
}

async function setSetting(id, key, value) {
  const st = state();
  const cur = st[id] || {};
  st[id] = { ...cur, settings: { ...(cur.settings || {}), [key]: value } };
  await saveState(st);
  const lp = loaded.get(id);
  if (lp) for (const fn of lp.app.settings._watch.slice()) call(id, fn, key, value);
}

const firstSource = id => { for (const r of reg.source.values()) if (r.owner === id) return r.id; return 'x'; };

// ---------------- songs from plugins ----------------
export function makeSong(pid, sid, track) {
  if (typeof track === 'string') track = { id: track };
  const tid = String(track.id ?? track.url ?? '');
  if (!tid) throw new Error('a track needs an id');
  const r = reg.source.get(pid + ':' + sid);
  const key = `plugin|${pid}|${sid}|${tid}`;
  const local = u => (u && !/^[a-z]+:/i.test(u) && !u.startsWith('/')) ? (pluginsDir ? pluginsDir + '/' + pid + '/' + u : '/plugins/' + pid + '/' + u) : u;
  const direct = track.url && !(r && r.resolve) ? local(track.url) : null;
  const img = track.image ? (/^[a-z]+:/i.test(track.image) ? track.image : '/plugins/' + pid + '/' + track.image) : '';
  const title = String(track.title || tid), artist = String(track.artist || ''), album = String(track.album || '');
  const s = {
    p: 'plugin:' + pid + '/' + sid + '/' + encodeURIComponent(tid), url: direct, remote: true, podcast: false, book: false, key,
    title, artist, artists: artist ? [artist] : [], album, albumArtist: String(track.album_artist || artist), albumKey: `plugin|${pid}|${sid}|${album || title}`,
    genre: String(track.genre || ''), genres: track.genre ? [String(track.genre)] : [], moods: [], mood: '', year: +track.year || 0,
    dur: +track.duration || 0, track: +track.track || 0, disc: 0, bpm: 0, file: title, dir: '', t: {}, image: img,
    artOverride: null, artCache: null, cv: null, codec: 'Plugin', composer: '', comment: '', host: r ? r.name : '',
    plugin: { id: pid, source: sid }, needsResolve: !direct,
  };
  if (direct && ctx.player && ctx.player.remoteByUrl) ctx.player.remoteByUrl.set(direct, s);
  tracks.delete(key); tracks.set(key, { ...track });
  while (tracks.size > 20000) tracks.delete(tracks.keys().next().value);
  return s;
}

async function resolve(s) {
  const r = reg.source.get(s.plugin.id + ':' + s.plugin.source);
  const m = manifestOf(s.plugin.id);
  const name = (m && m.name) || s.plugin.id;
  if (!r) throw new Error(`this song comes from the plugin “${name}”, which isn't on`);
  const t = tracks.get(s.key) || { id: s.key.split('|').slice(3).join('|') };
  let u = t.url;
  if (r.resolve) {
    try { u = await r.resolve(t); } catch (e) { fail(s.plugin.id, 'resolve', e); throw new Error(`“${name}” couldn't play this: ${e.message || e}`); }
  }
  if (u && typeof u === 'object') u = u.url;
  if (!u) throw new Error(`“${name}” didn't say where this song plays from`);
  u = String(u);
  if (u.startsWith('/plugins/')) u = pluginsDir ? pluginsDir + '/' + u.slice('/plugins/'.length) : u;
  else if (!/^[a-z]+:/i.test(u) && !u.startsWith('/')) u = (pluginsDir ? pluginsDir + '/' + s.plugin.id + '/' : '/plugins/' + s.plugin.id + '/') + u;
  else if (u.startsWith('file://')) u = decodeURIComponent(u.slice(7));
  return u;
}

// The phone plays its queue by itself (screen off too), so songs from plugins are resolved before they're
// handed to it: the one playing and the next few at once, the rest in the background.
let bgRun = 0;
function prepareQueue(order, pos) {
  const near = order.slice(Math.max(0, pos), Math.max(0, pos) + 4).filter(s => s && s.needsResolve && !s.url);
  const later = () => resolveRest(order);
  if (!near.length) { setTimeout(later, 0); return null; }
  return Promise.all(near.map(s => resolveOne(s))).then(() => setTimeout(later, 0));
}
async function resolveOne(s) {
  if (s.url || s._resolving) return s._resolving;
  s._resolving = resolve(s).then(u => { s.url = u; if (ctx.player.remoteByUrl) ctx.player.remoteByUrl.set(u, s); }).catch(e => { toast(e.message, { kind: 'warn' }); s.url = null; s.failed = true; })
    .finally(() => { s._resolving = null; });
  return s._resolving;
}
async function resolveRest(order) {
  const run = ++bgRun;
  const todo = order.filter(s => s && s.needsResolve && !s.url && !s.failed);
  let n = 0;
  while (todo.length && run === bgRun) {
    await Promise.all(todo.splice(0, 3).map(resolveOne));
    if (++n % 4 === 0 || !todo.length) ctx.player.queueChanged(false);   // what's resolved so far, to the player
  }
}

// ---------------- MuZiqMD's events, to plugins ----------------
function wireEvents() {
  const p = ctx.player;
  let wasPlaying = null, last = null, lastPos = 0;
  p.on(w => {
    if (w === 'track') {
      if (last && last !== p.current && lastPos >= 10) emit('listened', last, lastPos, !!(last.dur && lastPos >= last.dur - 3));
      last = p.current; lastPos = 0;
      emit('track', p.current);
    } else if (w === 'state') {
      if (p.playing !== wasPlaying) { wasPlaying = p.playing; emit('playing', !!p.playing); }
    } else if (w === 'queue') emit('queue');
  });
  setInterval(() => {
    if (!p.playing) return;
    lastPos = p.position;
    if (listeners.position.length) emit('position', p.position, p.duration);
  }, 1000);
  ctx.lib.on(() => emit('library'));
  ctx.state.on((kind, e) => {
    if (kind === 'fav' && e && e.k) emit('like', e.k, !!e.v);
    else if (kind === 'rate' && e && e.k) emit('rating', e.k, e.v);
  });
  window.addEventListener('pagehide', () => emit('quit'));
}

// ---------------- what the rest of the app shows ----------------
export function pluginActions(where, songs = []) {
  const out = [];
  for (const r of reg.action.values()) {
    if (r.where !== where) continue;
    if (where === 'song' && r.when && !call(r.owner, r.when, songs)) continue;
    out.push({ label: r.title, icon: hasIcon(r.icon) ? r.icon : 'plugin', onClick: () => where === 'song' ? call(r.owner, r.run, songs) : call(r.owner, r.run) });
  }
  return out.length && where === 'song' ? ['-', ...out] : out;
}

// Sidebar (and tab) entries: key -> [href, icon, label]
export function pluginNav() {
  const out = {};
  for (const [k, r] of reg.page) if (r.sidebar) out['plugin:' + k] = ['#/p/' + encodeURIComponent(k), hasIcon(r.icon) ? r.icon : 'plugin', r.title];
  for (const [k, r] of reg.source) out['source:' + k] = ['#/ps/' + encodeURIComponent(k), hasIcon(r.icon) ? r.icon : 'cloud', r.name];
  return out;
}
export const crumbFor = (kind, arg) => {
  const r = (kind === 'p' ? reg.page : reg.source).get(arg);
  return 'Plugin · ' + (r ? (r.title || r.name) : '');
};

// A plugin's own page: what its build(app, el) puts in el (or returns)
export function pluginPageView(arg) {
  const r = reg.page.get(arg);
  const page = h('div.scroller.plugin-page');
  if (!r) {
    page.append(h('div.page-head', h('h1.page-title', 'Plugin')), h('p.muted.pad', "This page belongs to a plugin that's off or no longer installed."));
    return page;
  }
  const body = h('div.plugin-body');
  const closers = [];
  page.append(h('div.page-head', h('h1.page-title', r.title)), body);
  const out = call(r.owner, r.build, r.app, body, { onClose: fn => closers.push(fn) });
  const show = el => { if (el instanceof Node && !body.contains(el)) body.append(el); };
  if (out && typeof out.then === 'function') out.then(show, e => body.append(h('p.error', `“${r.app.name}” couldn't show this page: ${e.message || e}`)));
  else show(out);
  if (!body.childNodes.length && !(out && out.then)) {
    const err = (errors.get(r.owner) || []).slice(-1)[0];
    body.append(h('p.error', `“${r.app.name}” couldn't show this page: ${err ? err.msg : "it didn't make anything to show."}`));
  }
  page.destroy = () => { for (const fn of closers) call(r.owner, fn); };
  return page;
}

// Songs from a plugin's source: a search box above the songs it finds (and what browse() gives first)
export function sourceView(arg, songList) {
  const r = reg.source.get(arg);
  let songs = [];
  let job = 0;
  const q = h('input.search.source-q', { type: 'search', placeholder: r ? 'Search ' + r.name + '…' : '', 'aria-label': 'Search', enterkeyhint: 'search' });
  const status = h('p.muted.small.source-status');
  const head = h('div.page-head', h('h1.page-title', r ? r.name : 'Plugin'),
    h('form.source-search', { onsubmit: e => { e.preventDefault(); run(() => r.search(q.value.trim()), 'Searching ' + r.name + '…', q.value.trim()); } },
      h('div.searchbox', icon('search'), q), h('button.btn', { type: 'submit' }, h('span', 'Search'))), status);
  const list = songList({ key: 'ps:' + arg, title: r ? r.name : 'Plugin', label: r ? r.name : '', songs: () => songs, hero: head, groupable: false,
    empty: h('p.muted.pad', r ? 'Search ' + r.name + ' for songs to play.' : "These songs come from a plugin that's off or no longer installed.") });
  list.noKeep = true;
  if (!r) { q.disabled = true; return list; }
  async function run(fn, busy, text) {
    if (text === '') return;
    const my = ++job;
    status.textContent = busy;
    try {
      const found = (await fn()) || [];
      if (my !== job) return;
      songs = [...found].slice(0, 2000).map(t => makeSong(r.owner, r.id, t));
      status.textContent = text ? (songs.length ? plural(songs.length, 'song') + ' found' : `Nothing found for “${text}”.`) : '';
    } catch (e) {
      if (my !== job) return;
      fail(r.owner, 'search', e);
      songs = [];
      status.textContent = `${r.name} couldn't search: ${e.message || e}`;
    }
    list.recompute();
  }
  if (r.browse) run(() => r.browse(), 'Loading…');
  return list;
}

// ---------------- Settings → Plugins ----------------
export function pluginsSection(redraw) {
  const rows = h('div.rows.plugin-rows');
  const fill = () => {
    rows.replaceChildren();
    if (!installed.length) rows.append(h('p.muted', 'No plugins yet. Add one from a .muzplugin file, or browse the plugins others have made.'));
    for (const p of installed) rows.append(pluginRow(p, fill));
  };
  fill();
  const w = kinds => { if (!rows.isConnected) { watchers.delete(w); return; } if (kinds.has('errors') || kinds.has('installed') || kinds.has('action')) fill(); };
  watchers.add(w);
  const addr = h('input.field', { value: ctx.settings.pluginCatalogue || '', placeholder: DEFAULT_CATALOGUE, 'aria-label': 'Plugin catalogue address',
    onchange: e => ctx.saveSettings({ pluginCatalogue: e.target.value.trim() }) });
  return [
    h('p.small.muted', 'Plugins add to MuZiqMD or change it: streaming services, looks, fonts and icons, pages, ways to sync playlists… ' + WARNING),
    notice ? h('p.error', notice) : null,
    h('div.inline.gap.wrap',
      h('button.btn', { type: 'button', onclick: () => addFromFile().then(() => { fill(); }) }, icon('plus'), h('span', 'Add from file')),
      h('button.btn.ghost', { type: 'button', onclick: () => browseDialog(fill) }, icon('browse'), h('span', 'Browse plugins'))),
    rows,
    h('h3.sub-title', 'Plugin catalogue'),
    h('p.small.muted', "Where Browse plugins looks: the address of a catalogue's index.json (a list of plugins kept on GitHub, say). Leave it empty for MuZiqMD's own."),
    h('label.lbl', 'Catalogue address', addr),
  ];
}

function pluginRow(p, refill) {
  const m = p.manifest;
  const running = loaded.has(p.id);
  const errs = errors.get(p.id) || [];
  const problem = p.problem || problems.get(p.id);
  const pic = m && m.icon ? h('img.plugin-icon', { src: '/plugins/' + p.id + '/' + m.icon + '?v=' + (p.stamp || 0), alt: '' }) : icon('plugin', 'plugin-icon');
  const sw = m && runsHere(m) ? h('input.switch', { type: 'checkbox', checked: isOn(p.id), 'aria-label': (m.name || p.id) + ' on',
    onchange: async e => {
      const ok = await setOn(p.id, e.target.checked);
      if (e.target.checked && !ok) toast(`“${m.name}” couldn't start: ${problems.get(p.id) || 'see What went wrong'}`, { kind: 'warn', ms: 7000 });
      else toast(`“${m.name}” is ${e.target.checked ? 'on' : 'off'}`);
      refill();
    } }) : null;
  const acts = [];
  if (m && m.settings && m.settings.length) acts.push(h('button.btn.ghost.small', { type: 'button', onclick: () => settingsDialog(m) }, icon('gear'), h('span', 'Settings')));
  if (running) {
    for (const r of reg.action.values()) if (r.owner === p.id && r.where === 'tools')
      acts.push(h('button.btn.ghost.small', { type: 'button', onclick: () => call(r.owner, r.run) }, icon(hasIcon(r.icon) ? r.icon : 'plugin'), h('span', r.title)));
    for (const [k, r] of reg.page) if (r.owner === p.id) acts.push(h('a.btn.ghost.small', { href: '#/p/' + encodeURIComponent(k) }, h('span', 'Open ' + r.title)));
  }
  if (errs.length) acts.push(h('button.btn.ghost.small', { type: 'button', onclick: () => errorsDialog(p.id) }, icon('warning'), h('span', 'What went wrong')));
  if (m && m.homepage) acts.push(h('a.btn.ghost.small', { href: m.homepage, target: '_blank', rel: 'noopener' }, h('span', 'Website')));
  acts.push(h('button.btn.ghost.small', { type: 'button', onclick: async () => {
    if (!await confirmBox('Remove plugin', `Remove “${(m && m.name) || p.id}”? Its settings and what it kept go too.`, 'Remove')) return;
    await removePlugin(p.id);
    toast(`Removed “${(m && m.name) || p.id}”`);
    refill();
  } }, icon('trash'), h('span', 'Remove')));
  return h('div.plugin-row' + (running ? '.on' : ''),
    h('div.plugin-top', pic,
      h('div.stext',
        h('div.stitle', m ? m.name + '  ' + m.version : p.id),
        m && (m.author || m.license) ? h('div.ssub', [m.author && 'by ' + m.author, m.license].filter(Boolean).join(' · ')) : null,
        m && m.description ? h('div.ssub', m.description) : null,
        m && !runsHere(m) ? h('div.ssub', "It has nothing for the phone: it's for MuZiqMD on a computer.") : null,
        problem ? h('div.error.small', m ? problem : 'Broken: ' + problem)
          : errs.length ? h('div.error.small', `Went wrong ${plural(errs.length, 'time')}, last: ${errs[errs.length - 1].msg}`) : null),
      sw),
    h('div.inline.gap.wrap.plugin-acts', acts));
}

async function removePlugin(id) {
  unload(id);
  await api.post('/api/plugins/remove', { id });
  const st = state();
  delete st[id];
  await saveState(st);
  problems.delete(id); errors.delete(id);
  await refreshInstalled();
  changed('installed');
}

function settingsDialog(m) {
  const get = {};
  const fields = (m.settings || []).map(s => {
    const cur = (loaded.get(m.id) ? loaded.get(m.id).app.settings.get(s.key) : (((state()[m.id] || {}).settings || {})[s.key] ?? s.default));
    let el;
    if (s.type === 'toggle') {
      el = h('input.switch', { type: 'checkbox', checked: !!cur });
      get[s.key] = () => el.checked;
      return h('label.switch-row', h('span', h('span', s.label), s.help ? h('span.small.muted.block', s.help) : null), el);
    }
    if (s.type === 'choice') {
      el = h('select.field', (s.options || []).map(([v, l]) => h('option', { value: v, selected: String(cur) === String(v) }, l)));
      get[s.key] = () => el.value;
    } else {
      el = h('input.field', { type: s.type === 'password' ? 'password' : s.type === 'number' ? 'number' : 'text', value: cur ?? '' });
      get[s.key] = () => s.type === 'number' ? +el.value : el.value;
    }
    return h('label.lbl', s.label, el, s.help ? h('span.small.muted.block', s.help) : null);
  });
  dialog(m.name + ' — settings', h('div.plugin-settings', fields), [
    h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Cancel'),
    h('button.btn', { type: 'button', onclick: async () => {
      for (const [k, fn] of Object.entries(get)) {
        const v = fn();
        const cur = ((state()[m.id] || {}).settings || {})[k];
        if (v !== cur) await setSetting(m.id, k, v);
      }
      closeDialog(); toast('Saved');
    } }, 'Save'),
  ]);
}

function errorsDialog(id) {
  const m = manifestOf(id) || {};
  const text = (errors.get(id) || []).slice().reverse().map(e => new Date(e.at).toLocaleTimeString() + '  ' + e.msg + '\n' + e.stack).join('\n\n');
  dialog((m.name || id) + ' — what went wrong', h('div', h('p.small.muted', "Send this to the plugin's author if it keeps happening."), h('pre.plugin-errors', text || 'Nothing went wrong since MuZiqMD started.')), [
    h('button.btn.ghost', { type: 'button', onclick: () => navigator.clipboard && navigator.clipboard.writeText(text).then(() => toast('Copied')) }, 'Copy'),
    h('button.btn', { type: 'button', onclick: closeDialog }, 'Close'),
  ]);
}

// ---------------- adding one ----------------
// Android's file picker (the phone copies the file in, then the page checks it); the browser preview
// of the page uses the backend's /api/plugins/pick the same way.
export async function addFromFile() {
  try { await api.post('/api/plugins/pick', {}); } catch (e) { toast("Plugins can't be added here: " + e.message, { kind: 'warn' }); return null; }
  const res = await new Promise(resolve => {
    let done = false;
    const finish = r => { if (!done) { done = true; window.removeEventListener('muz-native', onEv); clearInterval(t); resolve(r); } };
    const check = async () => { try { const r = await api.get('/api/plugins/picked'); if (r && !r.waiting) finish(r); } catch (e) { /* keep waiting */ } };
    const onEv = e => { if (e.detail === 'plugin-picked') check(); };
    window.addEventListener('muz-native', onEv);
    const t = setInterval(check, 800);
    setTimeout(() => finish({ cancelled: true }), 10 * 60000);
  });
  if (!res || res.cancelled) return null;
  if (res.error) { toast("This plugin can't be added: " + res.error, { kind: 'warn' }); return null; }
  return installFile(res.file);
}

export async function installFile(file, { entry = null, ask = true } = {}) {
  let m;
  try { m = await api.post('/api/plugins/preview', { file }); } catch (e) { toast("This plugin can't be added: " + e.message, { kind: 'warn', ms: 7000 }); return null; }
  const old = manifestOf(m.id);
  if (ask && !await confirmInstall(m, old)) return null;
  const was = loaded.has(m.id);
  if (was) unload(m.id);
  try { m = await api.post('/api/plugins/install', { file }); } catch (e) { toast(`“${m.name}” couldn't be installed: ${e.message}`, { kind: 'warn', ms: 7000 }); if (was) await load(m.id); return null; }
  const st = state();
  st[m.id] = { ...(st[m.id] || {}), on: true, version: m.version, ...(entry ? { catalogue: true } : {}) };
  await saveState(st);
  problems.delete(m.id); errors.delete(m.id);
  await refreshInstalled();
  const ok = runsHere(m) ? await load(m.id) : true;
  changed('installed');
  if (!runsHere(m)) toast(`“${m.name}” is installed. It's for MuZiqMD on a computer: nothing changes here.`, { ms: 6000 });
  else if (!ok) toast(`“${m.name}” is installed but couldn't start: ${problems.get(m.id)}`, { kind: 'warn', ms: 8000 });
  else toast(`“${m.name}” ${m.version} is ${old ? 'updated' : 'installed'} and on`);
  return m;
}

function confirmInstall(m, old) {
  return new Promise(resolve => {
    const where = [m.desktop || (m.themes || []).length ? 'computers' : null, m.android || (m.themes || []).length ? 'Android' : null].filter(Boolean);
    const uses = (m.uses || []).map(u => USES[u] || u);
    const newerThanOld = !old || versionNewer(m.version, old.version);
    const extra = [];
    if ((m.themes || []).length) extra.push(plural(m.themes.length, 'look') + ' (Settings → Look)');
    if ((m.settings || []).length) extra.push(plural(m.settings.length, 'setting'));
    const end = v => { closeDialog(); resolve(v); };
    const d = dialog(old ? 'Update a plugin' : 'Add a plugin', h('div.plugin-confirm',
      h('div.plugin-top', icon('plugin', 'plugin-icon'), h('div',
        h('div.stitle.big', m.name),
        h('div.small.muted', [old ? `${old.version} → ${m.version}` + (newerThanOld ? '' : ' (not newer than the one you have)') : 'Version ' + m.version,
          m.author && 'by ' + m.author, m.license].filter(Boolean).join(' · ')))),
      m.description ? h('p', m.description) : null,
      h('p.small.muted', 'Works on: ' + where.join(' and ')),
      m.homepage ? h('p', h('a', { href: m.homepage, target: '_blank', rel: 'noopener' }, m.homepage)) : null,
      h('h3.sub-title', 'It says it:'),
      h('ul.plugin-uses', uses.length ? uses.map(u => h('li', u)) : h('li.muted', "doesn't say what it uses")),
      extra.length ? h('p.small.muted', 'Comes with ' + extra.join(' and ') + '.') : null,
      h('div.plugin-warn', icon('warning'), h('p', WARNING + " What it says above is the author's word: MuZiqMD can't check it."))), [
      h('button.btn.ghost', { type: 'button', onclick: () => end(false) }, 'Cancel'),
      h('button.btn', { type: 'button', onclick: () => end(true) }, old ? 'Update' : 'Install'),
    ]);
    d.addEventListener('click', e => { if (e.target === d || e.target.closest('.dialog-head .ibtn')) resolve(false); });
  });
}

function versionNewer(a, b) {
  const p = v => String(v || '0').split(/[-+]/)[0].split('.').map(x => parseInt(x, 10) || 0).concat([0, 0, 0]).slice(0, 3);
  const x = p(a), y = p(b);
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i];
  return false;
}

// ---------------- the catalogue ----------------
const catalogueUrl = () => (ctx.settings.pluginCatalogue || '').trim() || DEFAULT_CATALOGUE;

async function fetchCatalogue() {
  const url = catalogueUrl();
  const r = await api.net({ url, headers: { Accept: 'application/json' }, timeout: 20000 });
  if (!r || !r.status) throw new Error("couldn't reach the plugin catalogue" + (r && r.error ? ': ' + r.error : ''));
  if (r.status !== 200) throw new Error('the plugin catalogue answered ' + r.status);
  let data;
  try { data = JSON.parse(r.body); } catch (e) { throw new Error("the plugin catalogue isn't readable"); }
  if (!data || !Array.isArray(data.plugins)) throw new Error("that address isn't a MuZiqMD plugin catalogue");
  const app = ctx.info.version || '0';
  const plugins = data.plugins.filter(e => e && /^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$/.test(e.id || '') && e.url).map(e => {
    const need = String(e.app || '').replace(/^[>=v ]+/, '');
    return { ...e, url: new URL(e.url, url).toString(), fits: !need || !versionNewer(need, app), platforms: e.platforms || ['desktop', 'android'] };
  }).sort((a, b) => String(a.name || a.id).localeCompare(String(b.name || b.id)));
  return { name: data.name || 'Plugins', plugins };
}

async function getFromCatalogue(e, ask = true) {
  const r = await api.post('/api/plugins/download', { url: e.url, sha256: e.sha256 || '' });
  return installFile(r.file, { entry: e, ask });
}

function browseDialog(refill) {
  const list = h('div.rows.plugin-cat');
  const status = h('p.small.muted', 'Looking at ' + catalogueUrl() + '…');
  const updAll = h('button.btn', { type: 'button', hidden: true }, icon('update'), h('span', 'Update all'));
  dialog('Browse plugins', h('div', h('p.small.muted', WARNING), status, list), [updAll, h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Close')]);
  let data = null;
  const have = () => Object.fromEntries(installed.filter(p => p.manifest).map(p => [p.id, p.manifest.version]));
  const show = () => {
    const mine = have();
    const here = data.plugins.filter(e => e.platforms.includes('android'));
    list.replaceChildren(...(here.length ? here.map(e => {
      const inst = e.id in mine, upd = inst && versionNewer(e.version, mine[e.id]);
      const b = h('button.btn.small' + (inst && !upd ? '.ghost' : ''), { type: 'button', disabled: (inst && !upd) || !e.fits,
        onclick: async () => {
          b.disabled = true;
          try { if (await getFromCatalogue(e)) { show(); refill && refill(); } } catch (err) { toast(`“${e.name}” couldn't be installed: ${err.message}`, { kind: 'warn', ms: 7000 }); }
          b.disabled = false;
        } }, inst && !upd ? 'Installed' : upd ? 'Update' : 'Install');
      return h('div.set-row', icon('plugin'), h('div.stext', h('div.stitle', (e.name || e.id) + '  ' + (e.version || '')),
        e.author ? h('div.ssub', 'by ' + e.author) : null, e.description ? h('div.ssub.desc', { title: e.description }, e.description) : null,
        e.fits ? null : h('div.error.small', 'Needs MuZiqMD ' + e.app + ' or newer')), b);
    }) : [h('p.muted', 'No plugins for the phone in this catalogue yet.')]));
    const ups = here.filter(e => e.fits && e.id in mine && versionNewer(e.version, mine[e.id]));
    updAll.hidden = !ups.length;
    updAll.lastChild.textContent = `Update all (${ups.length})`;
    updAll.onclick = async () => { for (const e of ups) { try { await getFromCatalogue(e, false); } catch (err) { toast(err.message, { kind: 'warn' }); } } show(); refill && refill(); };
    status.textContent = data.name + ' · ' + plural(here.length, 'plugin');
  };
  fetchCatalogue().then(d => { data = d; show(); }, e => { status.textContent = e.message + '. Check the catalogue address in Settings → Plugins, or your connection.'; });
}

// At start: plugins installed from the catalogue that have a newer version there. Automatic updates on:
// they're updated quietly. Otherwise, a word that there are.
async function checkPluginUpdates() {
  const st = state();
  const mine = Object.fromEntries(installed.filter(p => p.manifest && (st[p.id] || {}).catalogue).map(p => [p.id, p.manifest.version]));
  if (!Object.keys(mine).length || (ctx.settings.updateCheck === false && !ctx.settings.autoUpdate)) return;
  const data = await fetchCatalogue();
  const ups = data.plugins.filter(e => e.platforms.includes('android') && e.fits && e.id in mine && versionNewer(e.version, mine[e.id]));
  if (!ups.length) return;
  if (!ctx.settings.autoUpdate) {
    toast(`Newer versions of ${plural(ups.length, 'plugin')} are in the catalogue`, { ms: 8000, action: 'Browse', onAction: () => browseDialog() });
    return;
  }
  const names = [];
  for (const e of ups) { try { if (await getFromCatalogue(e, false)) names.push(e.name || e.id); } catch (err) { fail(e.id, 'updating', err); } }
  if (names.length) toast('Updated ' + names.map(n => '“' + n + '”').join(', '));
}
