// MuZiqMD — app shell: start-up, routing, navigation, scanning, sync.
import * as api from './api.js';
import { h, icon, btn, toast, plural, clear, menu, dialog, closeDialog, closeTopOverlay } from './ui.js';
import { ctx, DEFAULT_SETTINGS } from './ctx.js';
import { Library } from './library.js';
import { EventState } from './events.js';
import { Player } from './player.js';
import { songList } from './songlist.js';
import { browseView, groupView, albumView, foldersView, playlistsView, playlistView, smartView, newPlaylist } from './views.js';
import { statsView } from './statsview.js';
import { settingsView, addFolder, sendDuck } from './settingsview.js';
import { applyTheme, logoEl } from './theme.js';
import { mountBar, nowView, togglePanel, mountLyricsSide, seekRel } from './nowplaying.js';
import { logErrors } from './crashes.js';
logErrors();   // errors in the page go to the app log from the start
import { mountLayout, layout, onLayout, sideClosesAfterNav, setLayoutOptions } from './layout.js';
import { booksView, bookView } from './books.js';
import { syncWithRetry } from './sync.js';
import { folderTree } from './foldertree.js';
import { djView } from './smartdj.js';
import { podcastsView, podcastView, remoteByUrl } from './podcasts.js';
import { runAutoFetch } from './autofetch.js';
import { editSongs } from './editor.js';
import { startPlugins, pluginNav, pluginPageView, sourceView, crumbFor } from './plugins.js';

const $ = id => document.getElementById(id);
let currentView = null;

// Every sidebar section, in the default order (you can rearrange and hide them: hold or right-click one).
export const SECTIONS = {
  songs: ['#/songs', 'note', 'Songs'], artists: ['#/browse/artist', 'person', 'Artists'], albums: ['#/browse/album', 'disc', 'Albums'],
  genres: ['#/browse/genre', 'tag', 'Genres'], moods: ['#/browse/mood', 'smart', 'Moods'], years: ['#/browse/year', 'calendar', 'Years'],
  dj: ['#/dj', 'dj', 'SmartDJ'], podcasts: ['#/podcasts', 'podcast', 'Podcasts'], books: ['#/books', 'book', 'Audiobooks'],
  favs: ['#/smart/favs', 'heart', 'Favourites'], playlists: ['#/playlists', 'playlist', 'Playlists'],
  folders: ['#/folders', 'folder', 'Folders'], stats: ['#/stats', 'chart', 'Listening'],
};
export const DEFAULT_ORDER = Object.keys(SECTIONS);
const BROWSE_KEYS = ['artists', 'albums', 'genres', 'moods', 'years'];
export function navOrder() {
  syncPluginNav();
  const order = (ctx.settings.navOrder || []).filter(k => SECTIONS[k]);
  DEFAULT_ORDER.forEach((k, i) => {      // sections added in a newer version slot in after their neighbour
    if (order.includes(k)) return;
    const prev = DEFAULT_ORDER.slice(0, i).reverse().find(x => order.includes(x));
    order.splice(prev ? order.indexOf(prev) + 1 : 0, 0, k);
  });
  for (const k of Object.keys(SECTIONS)) if (!order.includes(k)) order.push(k);   // plugins' pages: at the end
  return order;
}
// plugins' pages and sources (js/plugins.js), in the sidebar and the tabs while their plugin is on
function syncPluginNav() {
  const mine = pluginNav();
  for (const k of Object.keys(SECTIONS)) if (/^(plugin|source):/.test(k) && !mine[k]) delete SECTIONS[k];
  Object.assign(SECTIONS, mine);
  if (typeof TAB_ITEMS !== 'undefined') {
    for (const k of Object.keys(TAB_ITEMS)) if (/^(plugin|source):/.test(k) && !mine[k]) delete TAB_ITEMS[k];
    Object.assign(TAB_ITEMS, mine);
  }
}
const visibleOrder = () => navOrder().filter(k => !(ctx.settings.navHidden || []).includes(k));

function emptyLibrary() {
  return h('div.empty-big',
    h('h2', 'Add your music'),
    h('p.muted', 'Pick the folder your music lives in. MuZiqMD reads every song inside it, including subfolders, and keeps your folder layout under Folders.'),
    h('button.btn.big', { type: 'button', onclick: addFolder }, icon('folder'), h('span', 'Choose music folder')));
}

// ---------- going back: Now playing is home ----------
// A section (Songs, Browse, SmartDJ…) sits on top of Now playing; pages you open from it (an album,
// an artist…) stack on top of that. Back walks down that stack, then leaves the app from Now playing —
// it doesn't replay every page you've visited. Menus, dialogs and full-screen views close first.
let navStack = ['#/now'], fwdStack = [], navMove = null;
const sectionHrefs = () => new Set([...Object.values(SECTIONS).map(x => x[0]), '#/settings', '#/browse/artist', '#/browse/album',
  '#/browse/genre', '#/browse/mood', '#/browse/year']);
function trackNav(hash) {
  if (navMove) { navMove = null; return; }
  fwdStack = [];
  if (hash === '#/now') { navStack = ['#/now']; return; }
  if (sectionHrefs().has(hash)) { navStack = ['#/now', hash]; return; }
  if (navStack[navStack.length - 1] === hash) return;
  if (navStack.length >= 2 && navStack[navStack.length - 2] === hash) { navStack.pop(); return; }
  navStack.push(hash);
  if (navStack.length > 40) navStack.splice(1, 1);
}
export function goBack() {
  if (navStack.length < 2) return false;
  fwdStack.push(navStack.pop());
  navMove = 'back';
  location.hash = navStack[navStack.length - 1];
  return true;
}
export function goForward() {
  if (!fwdStack.length) return false;
  navStack.push(fwdStack.pop());
  navMove = 'fwd';
  location.hash = navStack[navStack.length - 1];
  return true;
}
// Android's back button asks this first: true = handled here, false = leave the app (the music keeps playing)
window.muzBack = () => closeTopOverlay() || goBack();
// the last section you were in (Now playing's "your library" button goes there)
ctx.lastSection = () => (navStack.length > 1 ? navStack[1] : lastSectionSeen) || '#/songs';
let lastSectionSeen = null;

// Pages you go back and forth between (the library tabs, Folders, Playlists, Podcasts…) are kept
// as they are when you leave them, and put straight back when you return if nothing they show has
// changed since — no rebuilding, the scroll position where you left it. A kept page stays in the
// page area, parked out of sight (content-visibility: hidden), so the browser keeps its styles and
// layout too and showing it again costs next to nothing. Anything that changes what a page shows
// (rerender) throws them away. Pages that show play counts or progress (Listening, SmartDJ,
// Podcasts) are only reused while the history hasn't moved either.
const KEEP = /^#\/(songs|browse\/[a-zA-Z]+|folders|playlists|podcasts|books|stats|dj)$/;
const STRICT = /^#\/(stats|dj|podcasts|books)$/;
const KEEP_MAX = 6;
const kept = new Map();   // hash -> { v, sig, top, cur, sv }
let currentHash = null;
const keepSig = hash => ctx.lib.version + '.' + (STRICT.test(hash) ? (ctx.state.ver || 0) : '') + '.' + innerWidth;
function throwAway(v) { v.remove(); if (v.destroy) v.destroy(); }
function dropKept() { for (const k of kept.values()) throwAway(k.v); kept.clear(); prebuildTabs(); }
function park(hash, v) {
  kept.delete(hash);
  kept.set(hash, { v, sig: keepSig(hash), top: v.scrollTop || 0, cur: ctx.player && ctx.player.current, sv: ctx.state.ver || 0 });
  v.parked = true;
  v.classList.add('parked');
  while (kept.size > KEEP_MAX) { const [k0, o] = kept.entries().next().value; kept.delete(k0); throwAway(o.v); }
}
function leave(fresh) {
  const v = currentView, hash = currentHash;
  currentView = null;
  if (!v) return;
  if (!fresh && KEEP.test(hash) && !v.noKeep) park(hash, v);
  else throwAway(v);
}

// When the phone has nothing else to do, build the pages behind the bottom tabs ahead of time, so
// even the first tap on each shows a finished page.
let prebuildGen = 0, prebuildTimer = 0;
function prebuildTabs() {
  if (!(innerWidth < 761) || !ctx.lib) return;
  const gen = ++prebuildGen;
  clearTimeout(prebuildTimer);
  const idle = window.requestIdleCallback || (fn => setTimeout(() => fn({ timeRemaining: () => 8 }), 200));
  const todo = tabOrder().map(k => TAB_ITEMS[k] && TAB_ITEMS[k][0]).filter(href => href && KEEP.test(href)).slice(0, 4);
  const next = () => {
    if (gen !== prebuildGen || !todo.length) return;
    idle(deadline => {
      if (gen !== prebuildGen) return;
      const href = todo.shift();
      if (deadline.timeRemaining() < 4 || document.hidden) { todo.unshift(href); prebuildTimer = setTimeout(next, 400); return; }
      if (href !== currentHash && !kept.has(href) && kept.size < KEEP_MAX - 1) {
        const v = buildPage(href);
        if (v && !v.noKeep) {
          $('main').append(v);
          park(href, v);
        } else if (v) throwAway(v);
      }
      prebuildTimer = setTimeout(next, 150);
    }, { timeout: 4000 });
  };
  prebuildTimer = setTimeout(next, 2500);
}

function buildPage(hash) {
  const parts = hash.slice(2).split('/');
  const arg = parts.slice(1).join('/');
  const dec = s => { try { return decodeURIComponent(s); } catch (e) { return s; } };
  switch (parts[0]) {
    case 'browse': return browseView(parts[1] || 'album');
    case 'g': return groupView(parts[1], dec(parts.slice(2).join('/')));
    case 'album': return albumView(dec(arg));
    case 'folders': return foldersView(arg ? dec(arg) : '');
    case 'playlists': return playlistsView();
    case 'pl': return playlistView(arg);
    case 'smart': return smartView(arg);
    case 'stats': return statsView();
    case 'settings': return settingsView(parts[1] || '');
    case 'now': return nowView();
    case 'dj': return djView();
    case 'podcasts': return podcastsView();
    case 'podcast': return podcastView(arg);
    case 'books': return booksView();
    case 'book': return bookView(dec(arg));
    case 'p': return pluginPageView(dec(arg));                // a plugin's page
    case 'ps': return sourceView(dec(arg), songList);         // songs from a plugin's source
    default:
      return songList({
        key: 'songs', title: 'Songs', label: 'your library', songs: () => ctx.lib.songs,
        defaultSort: ctx.settings.songSort, empty: emptyLibrary(),
        hero: h('div.page-head', h('h1.page-title', 'Songs')),
      });
  }
}

function route(fresh = false) {
  const hash = location.hash || '#/now';
  trackNav(hash);
  if (sectionHrefs().has(hash)) lastSectionSeen = hash;
  const parts = hash.slice(2).split('/');
  const arg = parts.slice(1).join('/');
  leave(fresh);
  let v, restoreTop = -1, stale = true;
  const k = kept.get(hash);
  if (k) {
    kept.delete(hash);
    if (!fresh && k.sig === keepSig(hash)) {
      v = k.v; restoreTop = k.top;
      // redraw its rows only if what they show may have moved (the song playing, play counts)
      stale = k.cur !== ctx.player.current || k.sv !== (ctx.state.ver || 0);
    } else throwAway(k.v);
  }
  if (!v) v = buildPage(hash);
  const moved = hash !== currentHash;
  currentView = v; currentHash = hash;
  const main = $('main');
  document.body.classList.toggle('on-now', parts[0] === 'now');
  const head = mainHead(parts[0], arg);
  const oldHead = main.firstElementChild && main.firstElementChild.classList.contains('mainhead') ? main.firstElementChild : null;
  if (oldHead) oldHead.replaceWith(head); else main.prepend(head);
  const wasParked = !!v.parked;
  if (wasParked) { v.parked = false; v.classList.remove('parked'); }
  else main.append(v);
  layout.showMain();
  layout.refresh();
  if (moved) sideClosesAfterNav();   // you went somewhere (not just this page being redrawn)
  // Phones: a settings gear in the page header (desktop has it in the sidebar).
  const ph = v.querySelector && v.querySelector('.page-head');
  if (ph && !ph.querySelector('.gear-btn') && parts[0] !== 'settings') ph.append(h('a.ibtn.gear-btn', { href: '#/settings', 'aria-label': 'Settings', title: 'Settings' }, icon('gear')));
  markNav(hash);
  if (restoreTop >= 0 && v.scrollTop !== restoreTop) v.scrollTop = restoreTop;
  if (wasParked) {
    if (stale && restoreTop >= 0 && v.refresh) v.refresh();
    else v.dispatchEvent(new Event('muz-shown'));   // lists put in any rows they skipped while away
  }
}

function markNav(hash) {
  for (const a of document.querySelectorAll('[data-nav]')) {
    const target = a.getAttribute('href');
    const on = hash === target || (target.startsWith('#/browse') && hash.startsWith('#/browse/') && hash === target) ||
      (a.dataset.nav === 'tab' && target === '#/browse/album' && (hash.startsWith('#/browse') || hash.startsWith('#/g/') || hash.startsWith('#/album'))) ||
      (a.dataset.nav === 'tab' && target === '#/folders' && hash.startsWith('#/folders')) ||
      (a.dataset.nav === 'tab' && target === '#/playlists' && (hash.startsWith('#/pl/') || hash.startsWith('#/smart/'))) ||
      (target === '#/podcasts' && hash.startsWith('#/podcast')) || (target === '#/settings' && hash.startsWith('#/settings'));
    a.classList.toggle('on', on);
    if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
}

// ---------- the bar above every page: back / forward, show or hide sections ----------
const crumbNames = { songs: 'Songs', browse: 'Browse', g: '', album: 'Album', folders: 'Folders', playlists: 'Playlists', pl: 'Playlist',
  smart: 'Smart playlist', stats: 'Listening', settings: 'Settings', now: 'Now playing', dj: 'SmartDJ', podcasts: 'Podcasts',
  podcast: 'Podcast', books: 'Audiobooks', book: 'Audiobook' };
function mainHead(kind, arg) {
  let crumb = crumbNames[kind] || '';
  if (kind === 'browse') crumb = 'Browse · ' + ({ artist: 'Artists', album: 'Albums', genre: 'Genres', mood: 'Moods', year: 'Years' }[arg] || arg);
  if (kind === 'g') { const [f, ...v] = arg.split('/'); try { crumb = f[0].toUpperCase() + f.slice(1) + ' · ' + decodeURIComponent(v.join('/')); } catch (e) { crumb = f; } }
  if (kind === 'album') { const s = ctx.lib.songs.find(x => x.albumKey === decodeURIComponent(arg)); crumb = 'Album · ' + (s ? s.album : ''); }
  if (kind === 'p' || kind === 'ps') { try { crumb = crumbFor(kind, decodeURIComponent(arg)); } catch (e) { crumb = 'Plugin'; } }
  const back = btn('arrowLeft', 'Back', () => goBack(), 'hb');
  back.disabled = navStack.length < 2;
  const fwd = btn('arrowRight', 'Forward', () => goForward(), 'hb');
  fwd.disabled = !fwdStack.length;
  return h('div.mainhead',
    btn('sidebar', layout.sideHidden ? 'Show the sidebar' : 'Hide the sidebar', () => layout.toggleSide(), 'hb'),
    back, fwd,
    h('span.crumb', crumb),
    btn('focus', 'Just this page (hide sidebar and player)', () => layout.focusPage(), 'hb.hb-focus'),
    btn('panelBottom', layout.barHidden ? 'Show the player' : 'Hide the player', () => layout.toggleBar(), 'hb'));
}

// ---------- sidebar ----------
function fold(key) { return !!(ctx.settings.sideFold || {})[key]; }
async function setFold(key, on) { await ctx.saveSettings({ sideFold: { ...(ctx.settings.sideFold || {}), [key]: on } }); renderSide(); }

function sectionMenu(key, anchor) {
  const vis = visibleOrder();
  const i = vis.indexOf(key);
  const hidden = navOrder().filter(k => (ctx.settings.navHidden || []).includes(k));
  menu([
    { heading: SECTIONS[key][2] },
    { label: 'Move up', icon: 'chevronUp', disabled: i <= 0, onClick: () => moveSection(key, -1) },
    { label: 'Move down', icon: 'chevronDown', disabled: i < 0 || i >= vis.length - 1, onClick: () => moveSection(key, 1) },
    { label: 'Hide from the sidebar', icon: 'close', onClick: () => hideSection(key) },
    '-',
    { label: 'Arrange sidebar…', icon: 'arrange', onClick: arrangeDialog },
    ...hidden.map(k => ({ label: 'Show ' + SECTIONS[k][2], icon: SECTIONS[k][1], onClick: () => unhideSection(k) })),
  ], anchor);
}
async function moveSection(key, d) {
  const order = navOrder(), vis = visibleOrder();
  const other = vis[vis.indexOf(key) + d];
  if (!other) return;
  const a = order.indexOf(key), b = order.indexOf(other);
  [order[a], order[b]] = [order[b], order[a]];
  await ctx.saveSettings({ navOrder: order });
  renderSide(); renderTabs();
}
async function hideSection(key) {
  await ctx.saveSettings({ navHidden: [...new Set([...(ctx.settings.navHidden || []), key])] });
  renderSide(); renderTabs();
  toast(SECTIONS[key][2] + ' hidden — hold the sidebar to show it again');
}
async function unhideSection(key) {
  await ctx.saveSettings({ navHidden: (ctx.settings.navHidden || []).filter(k => k !== key) });
  renderSide(); renderTabs();
}
export function arrangeDialog() {
  let order = navOrder();
  const hidden = new Set(ctx.settings.navHidden || []);
  const list = h('div.arrange');
  const draw = () => list.replaceChildren(...order.map((k, i) => h('div.arrange-row',
    h('label.arrange-check', h('input', { type: 'checkbox', checked: !hidden.has(k), onchange: e => { if (e.target.checked) hidden.delete(k); else hidden.add(k); } }),
      icon(SECTIONS[k][1]), h('span', SECTIONS[k][2])),
    btn('chevronUp', 'Move up', () => { if (i > 0) { [order[i - 1], order[i]] = [order[i], order[i - 1]]; draw(); } }),
    btn('chevronDown', 'Move down', () => { if (i < order.length - 1) { [order[i + 1], order[i]] = [order[i], order[i + 1]]; draw(); } }))));
  draw();
  dialog('Arrange sidebar', h('div', h('p.muted', 'Put the sections in the order you like; untick the ones you don’t want.'), list), [
    h('button.btn.ghost', { type: 'button', onclick: () => { order = [...DEFAULT_ORDER]; hidden.clear(); draw(); } }, 'Default order'),
    h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Cancel'),
    h('button.btn', { type: 'button', onclick: async () => { await ctx.saveSettings({ navOrder: order, navHidden: [...hidden] }); closeDialog(); renderSide(); renderTabs(); } }, 'Save'),
  ]);
}

function navLink(key) {
  const [href, ic, label] = SECTIONS[key];
  const a = h('a.nav', { href, title: label, dataset: { nav: 'side' } }, icon(ic), h('span', label));
  a.addEventListener('contextmenu', e => { e.preventDefault(); sectionMenu(key, e); });
  let lp;
  a.addEventListener('pointerdown', e => { lp = setTimeout(() => { a._long = true; sectionMenu(key, a); }, 550); });
  ['pointerup', 'pointerleave', 'pointercancel', 'pointermove'].forEach(ev => a.addEventListener(ev, () => clearTimeout(lp)));
  a.addEventListener('click', e => { if (a._long) { e.preventDefault(); a._long = false; } });
  return a;
}

function block(key, body, actions = []) {
  const [href, ic, label] = SECTIONS[key];
  const folded = fold(key);
  const head = h('div.side-sub',
    h('button.fold', { type: 'button', 'aria-expanded': String(!folded), onclick: () => setFold(key, !folded) }, icon(folded ? 'chevronRight' : 'chevronDown'), h('span', label)),
    h('span.grow1'), ...actions);
  head.addEventListener('contextmenu', e => { e.preventDefault(); sectionMenu(key, e); });
  const hgt = (ctx.settings.sideH || {})[key];
  const wrap = h('div.side-block', head);
  if (!folded) {
    const bodyEl = h('div.side-block-body', body);
    if (hgt) bodyEl.style.height = hgt + 'px';
    // drag the line under a section to make it taller or shorter; past 75% of the sidebar it takes it all
    const grip = h('div.side-grip', { title: 'Drag to resize · double-tap to size automatically' });
    grip.addEventListener('pointerdown', e => {
      e.preventDefault(); grip.setPointerCapture(e.pointerId);
      const y0 = e.clientY, h0 = bodyEl.getBoundingClientRect().height, room = $('side').clientHeight;
      const mv = ev => { const nh = Math.max(40, h0 + ev.clientY - y0); bodyEl.style.height = nh + 'px'; grip.classList.toggle('snap', nh > room * 0.75); };
      const up = async ev => {
        grip.removeEventListener('pointermove', mv); grip.removeEventListener('pointerup', up);
        const nh = bodyEl.getBoundingClientRect().height;
        if (nh > room * 0.75) {
          const f = {}; for (const k of ['playlists', 'folders']) f[k] = k !== key;
          await ctx.saveSettings({ sideFold: f, sideH: { ...(ctx.settings.sideH || {}), [key]: 0 } });
        } else await ctx.saveSettings({ sideH: { ...(ctx.settings.sideH || {}), [key]: Math.round(nh) } });
        renderSide();
      };
      grip.addEventListener('pointermove', mv); grip.addEventListener('pointerup', up);
    });
    grip.addEventListener('dblclick', async () => { await ctx.saveSettings({ sideH: { ...(ctx.settings.sideH || {}), [key]: 0 } }); renderSide(); });
    wrap.append(bodyEl, grip);
    wrap.classList.toggle('grows', !hgt && key === 'folders');
  }
  // in the icon rail the folding sections are a single icon
  return [wrap, h('a.nav.rail-only', { href, title: label, dataset: { nav: 'side' } }, icon(ic), h('span', label))];
}

function renderSide() {
  const side = $('side');
  const pls = ctx.state.listPlaylists();
  const items = [];
  for (const key of visibleOrder()) {
    if (key === 'playlists') {
      items.push(...block('playlists', h('nav.side-pls', pls.length ? pls.map(p => h('a.nav.pl', { href: '#/pl/' + p.id, dataset: { nav: 'side' } }, h('span', p.name)))
        : h('a.nav.pl.muted', { href: '#/playlists' }, h('span', 'Smart playlists and more'))), [btn('plus', 'New playlist', newPlaylist)]));
    } else if (key === 'folders') {
      items.push(...block('folders', h('nav.side-tree', folderTree({ compact: true, current: (location.hash.match(/^#\/folders\/(.+)/) || [])[1] ? decodeURIComponent(location.hash.slice(10)) : '' }))));
    } else items.push(navLink(key));
  }
  const scroll = h('div.side-scroll', ...items);
  scroll.addEventListener('contextmenu', e => { if (e.target === scroll) { e.preventDefault(); sectionMenu(visibleOrder()[0], e); } });
  side.replaceChildren(
    h('div.brand', logoEl(), h('span.brand-name', 'MuZiqMD')),
    scroll,
    h('div.side-foot',
      h('a.nav', { href: '#/settings', title: 'Settings', dataset: { nav: 'side' } }, icon('gear'), h('span', 'Settings')),
      h('div#status.status', { role: 'status', 'aria-live': 'polite' })));
  markNav(location.hash || '#/now');
}

// Phone tabs: their own order (hold a tab → Arrange tabs); four in the bar, the rest under More.
// Until you arrange them they follow the sidebar's order (Artists…Years share one Browse tab).
const TAB_ITEMS = {
  songs: SECTIONS.songs, browse: ['#/browse/album', 'browse', 'Browse'], dj: SECTIONS.dj, podcasts: SECTIONS.podcasts,
  books: SECTIONS.books, favs: SECTIONS.favs, playlists: SECTIONS.playlists, folders: SECTIONS.folders, stats: SECTIONS.stats,
};
function tabOrder() {
  syncPluginNav();
  const fromSide = [];
  for (const k of visibleOrder()) { const key = BROWSE_KEYS.includes(k) ? 'browse' : k; if (TAB_ITEMS[key] && !fromSide.includes(key)) fromSide.push(key); }
  const saved = (ctx.settings.tabOrder || []).filter(k => TAB_ITEMS[k]);
  if (!saved.length) return fromSide;
  return [...saved, ...Object.keys(TAB_ITEMS).filter(k => !saved.includes(k) && fromSide.includes(k))];
}
function arrangeTabs() {
  let order = tabOrder();
  const list = h('div.arrange');
  const draw = () => list.replaceChildren(...order.map((k, i) => h('div.arrange-row' + (i === 4 ? '.more-line' : ''),
    h('span.arrange-check', icon(TAB_ITEMS[k][1]), h('span', TAB_ITEMS[k][2]), i >= 4 ? h('span.muted.small', ' (under More)') : null),
    btn('chevronUp', 'Move up', () => { if (i > 0) { [order[i - 1], order[i]] = [order[i], order[i - 1]]; draw(); } }),
    btn('chevronDown', 'Move down', () => { if (i < order.length - 1) { [order[i + 1], order[i]] = [order[i], order[i + 1]]; draw(); } }))));
  draw();
  dialog('Arrange the tabs', h('div', h('p.muted', 'The first four are in the bar at the bottom; the rest are under More.'), list), [
    h('button.btn.ghost', { type: 'button', onclick: async () => { await ctx.saveSettings({ tabOrder: null }); closeDialog(); renderTabs(); } }, 'Follow the sidebar'),
    h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Cancel'),
    h('button.btn', { type: 'button', onclick: async () => { await ctx.saveSettings({ tabOrder: order }); closeDialog(); renderTabs(); } }, 'Save'),
  ]);
}
function renderTabs() {
  const list = tabOrder().map(k => TAB_ITEMS[k]);
  const shown = list.length > 5 ? list.slice(0, 4) : list;
  const rest = list.length > 5 ? list.slice(4) : [];
  const tabsEl = shown.map(([href, ic, label]) => {
    const a = h('a.tab-btn', { href, dataset: { nav: 'tab' } }, icon(ic), h('span', label));
    // hold (or right-click) a tab to arrange them
    let lp;
    a.addEventListener('pointerdown', () => { lp = setTimeout(() => { a._long = true; menu([{ label: 'Arrange the tabs…', icon: 'arrange', onClick: arrangeTabs }], a); }, 550); });
    ['pointerup', 'pointerleave', 'pointercancel', 'pointermove'].forEach(ev => a.addEventListener(ev, () => clearTimeout(lp)));
    a.addEventListener('click', e => { if (a._long) { e.preventDefault(); a._long = false; } });
    a.addEventListener('contextmenu', e => { e.preventDefault(); menu([{ label: 'Arrange the tabs…', icon: 'arrange', onClick: arrangeTabs }], e); });
    return a;
  });
  if (rest.length) {
    tabsEl.push(h('button.tab-btn', { type: 'button', onclick: e => menu([...rest.map(([href, ic, label]) => ({ label, icon: ic, onClick: () => ctx.go(href) })), '-',
      { label: 'Settings', icon: 'gear', onClick: () => ctx.go('#/settings') }, { label: 'Arrange the tabs…', icon: 'arrange', onClick: arrangeTabs },
      { label: 'Arrange the sidebar…', icon: 'arrange', onClick: arrangeDialog }], e.currentTarget) },
    icon('more'), h('span', 'More')));
  }
  $('tabs').replaceChildren(...tabsEl);
  markNav(location.hash || '#/now');
}
export { arrangeTabs };
ctx.renderNav = () => { renderSide(); renderTabs(); };

ctx.setStatus = (t, b) => setStatus(t, b);
function setStatus(text, busy = false) {
  const el = $('status');
  if (!el) return;
  el.replaceChildren(...(busy ? [h('span.spinner')] : []), h('span', text || ''));
  el.classList.toggle('busy', busy);
}

// ---------- scanning ----------
let scanning = null;
ctx.scan = async (opts = {}) => {
  if (scanning) return scanning;
  const roots = ctx.settings.roots;
  scanning = (async () => {
    const before = ctx.lib.songs.length;
    try {
      await ctx.lib.scan(roots, p => {
        if (p.phase === 'listing') setStatus('Looking through ' + p.root.split('/').pop() + '…', true);
        else if (p.phase === 'reading' && p.total) setStatus(`Reading tags ${p.done} / ${p.total}`, true);
        else if (p.phase === 'error') toast(p.error, { kind: 'warn' });
        else if (p.phase === 'done') setStatus(plural(p.count, 'song'));
      }, opts);
      const diff = ctx.lib.songs.length - before;
      if (diff > 0 && before > 0) toast(`Found ${plural(diff, 'new song')}`);
      else if (!before && ctx.lib.songs.length) toast(`Added ${plural(ctx.lib.songs.length, 'song')} to your library`);
    } catch (e) {
      toast('Scan failed: ' + e.message, { kind: 'warn' });
      setStatus('');
    } finally { scanning = null; }
    rerender();
  })();
  return scanning;
};

// ---------- sync ----------
let syncing = false;
ctx.syncNow = async (peer, quietName = false) => {
  if (syncing) return false;
  syncing = true;
  setStatus('Syncing with ' + (peer.name || peer.host) + '…', true);
  try {
    const r = await syncWithRetry(peer, ctx.state);
    peer.last = Date.now();
    if (r.peer && r.peer.name) { peer.name = r.peer.name; peer.id = r.peer.id; }
    if (ctx.settings.peers.includes(peer)) await ctx.saveSettings({});
    const msg = `Synced with ${peer.name || peer.host}: sent ${r.sent}, received ${r.received}`;
    if (!quietName || r.received || r.sent) toast(msg);
    setStatus(plural(ctx.lib.songs.length, 'song'));
    return true;
  } catch (e) {
    toast(e.message, { kind: 'warn' });
    setStatus(plural(ctx.lib.songs.length, 'song'));
    return false;
  } finally { syncing = false; }
};
async function autoSync() {
  if (!ctx.settings.autoSync) return;
  for (const p of ctx.settings.peers) await ctx.syncNow(p, true);
}

let rerenderTimer;
function rerender() {
  dropKept();
  clearTimeout(rerenderTimer);
  rerenderTimer = setTimeout(() => {
    if (location.hash.startsWith('#/now')) return;
    const top = currentView ? currentView.scrollTop : 0;
    route(true);
    if (currentView) currentView.scrollTop = top;
  }, 60);
}
ctx.render = rerender;

// ---------- keyboard + MPRIS commands ----------
let overBar = false;
document.addEventListener('pointerover', e => { overBar = !!(e.target.closest && e.target.closest('#bar')); });
function onKey(e) {
  if (e.target.closest('input, textarea, select, [contenteditable]')) return;
  const p = ctx.player;
  if (e.key === ' ' && !e.target.closest('button')) { e.preventDefault(); p.toggle(); }
  else if (e.ctrlKey && e.key === 'ArrowRight') { e.preventDefault(); p.next(); }
  else if (e.ctrlKey && e.key === 'ArrowLeft') { e.preventDefault(); p.prev(); }
  else if (e.key === 'ArrowRight' && e.shiftKey) p.seek(p.position + 10);
  else if (e.key === 'ArrowLeft' && e.shiftKey) p.seek(p.position - 10);
  else if (e.key === '/') { e.preventDefault(); const v = currentView; if (v && v.focusSearch) v.focusSearch(); else { const s = v && v.querySelector && v.querySelector('.search'); s && s.focus(); } }
  else if (e.key === 's' && !e.ctrlKey) p.setShuffle(!p.shuffle);
  else if (e.key === 'r' && !e.ctrlKey) p.cycleRepeat();
  else if (e.key === 'l') togglePanel('lyrics');
  else if (e.key === 'q') togglePanel('queue');
  else if (e.key === 'b' && e.ctrlKey) { e.preventDefault(); layout.toggleSide(); }
  else if (e.key === 'j' && e.ctrlKey) { e.preventDefault(); layout.toggleBar(); }
  else if (e.key === 'Backspace' || (e.altKey && e.key === 'ArrowLeft')) { e.preventDefault(); window.muzBack(); }
  else if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); goForward(); }
  else if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key) && !e.ctrlKey && overBar) {
    // with the pointer over the player, the arrows seek and change the volume; elsewhere they move around
    e.preventDefault();
    const step = (p.current && (p.current.podcast || p.current.book)) ? (e.key === 'ArrowLeft' ? 15 : 30) : (ctx.settings.seekStep || 10);
    if (e.key === 'ArrowLeft') seekRel(-step);
    else if (e.key === 'ArrowRight') seekRel(step);
    else { p.setVolume(Math.max(0, Math.min(1, p.volume + (e.key === 'ArrowUp' ? 0.05 : -0.05)))); toast('Volume ' + Math.round(p.volume * 100) + '%', { ms: 900 }); }
  }
  else if (e.key === 'f' && p.current) ctx.state.setFav(p.current.key, !ctx.lib.stat(p.current).fav);
  else if (e.key === 'e' && p.current && !p.current.remote) editSongs([p.current]);
}

function listenBackend() {
  if (api.isAndroid || !window.EventSource) return;
  const es = new EventSource(api.url('/api/stream'));
  es.onmessage = ev => {
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    const p = ctx.player;
    switch (m.cmd) {
      case 'play': p.play(); break;
      case 'pause': p.pause(); break;
      case 'playpause': p.toggle(); break;
      case 'next': p.next(); break;
      case 'prev': p.prev(); break;
      case 'seek': p.seek(m.arg); break;
      case 'seekby': p.seek(p.position + m.arg); break;
      case 'shuffle': p.setShuffle(!!m.arg); break;
      case 'repeat': p.setRepeat(m.arg); break;
      case 'volume': p.setVolume(m.arg); break;
    }
    if (m.event === 'synced') { ctx.state.refresh(); if (m.imported) toast(`${m.peer || 'A device'} synced: ${plural(m.imported, 'new entry', 'new entries')}`); }
  };
}

// ---------- start ----------
async function start() {
  const app = $('app');
  try {
    ctx.info = await api.get('/api/info');
  } catch (e) {
    app.replaceChildren(h('div.fatal', h('h1', 'MuZiqMD can’t reach its backend'), h('p', e.message)));
    return;
  }
  document.documentElement.dataset.platform = ctx.info.platform;
  const saved = await api.load('settings.json', null);
  ctx.settings = { ...DEFAULT_SETTINGS, ...(saved || {}) };
  if (!saved) await ctx.saveSettings({});
  applyTheme(ctx.settings);

  ctx.state = new EventState();
  ctx.lib = new Library(ctx.state);
  ctx.state.songHint = k => { const s = ctx.lib.byKey.get(k); return s ? [s.title, s.artist, s.album, s.file || '', Math.round(s.dur || 0)] : null; };
  ctx.lib.opts.guess = ctx.settings.guessFromFolders !== false;
  ctx.lib.opts.podcastRoots = ctx.settings.podcastRoots || [];
  ctx.lib.opts.audiobookRoots = ctx.settings.audiobookRoots || [];
  ctx.lib.opts.video = ctx.settings.videoFiles !== false;
  ctx.player = new Player(ctx.lib, ctx.state, ctx.settings);
  ctx.player.remoteByUrl = remoteByUrl;
  await ctx.state.load();
  await ctx.lib.loadArtIndex();
  await ctx.lib.load();
  import('./analysis.js').then(m => m.loadAnalysis()).catch(() => {});
  if (api.isAndroid && (ctx.settings.autoDuck || ctx.settings.duckVoice)) sendDuck();

  // plugins: their looks, pages, sources and menus (none of them can stop MuZiqMD from starting)
  try { await startPlugins(); } catch (e) { console.error('plugins', e); }
  renderSide(); renderTabs();
  const layoutOpts = () => setLayoutOptions({ fillAt: Math.max(0.6, Math.min(1, (+ctx.settings.fillAt || 85) / 100)), lyrics: ctx.settings.lyricsPanel !== false });
  layoutOpts();
  const syncHidden = () => import('./online.js').then(m => { m.hiddenMoods.clear(); for (const x of ctx.settings.hiddenMoods || []) m.hiddenMoods.add(x.toLowerCase()); });
  syncHidden();
  ctx.onSettings(patch => { if ('hiddenMoods' in patch) syncHidden(); if ('fillAt' in patch || 'lyricsPanel' in patch) layoutOpts(); if ('tabOrder' in patch || 'navOrder' in patch || 'navHidden' in patch) renderTabs(); });
  mountLayout();
  mountLyricsSide($('lyr'));
  onLayout(() => { const mh = document.querySelector('.mainhead'); if (mh) { const kind = (location.hash.slice(2).split('/')[0]) || 'songs'; mh.replaceWith(mainHead(kind, location.hash.slice(2).split('/').slice(1).join('/'))); } });
  mountBar($('bar'));
  await ctx.player.restore();
  setStatus(ctx.lib.songs.length ? plural(ctx.lib.songs.length, 'song') : '');

  window.addEventListener('hashchange', () => { route(); if (location.hash.startsWith('#/folders')) renderSide(); });
  // Now playing is the home screen; on Android the app always opens there
  if (!location.hash || api.isAndroid) history.replaceState(null, '', '#/now');
  route();
  prebuildTabs();
  document.addEventListener('keydown', onKey);
  matchMedia('(max-width: 760px)').addEventListener('change', () => rerender());

  // History changes from favourites, playlists or a sync: refresh what's on screen.
  ctx.state.on((kind, e) => {
    // the analyser's findings, one song at a time: update that song quietly (rebuilding the page for
    // each one closed the sidebar and menus and jumped the list while songs were being analysed)
    if (kind === 'meta' && e && e.src === 'auto') { ctx.lib.refreshKey(e.k); return; }
    if (kind === 'refresh' || kind === 'meta') ctx.lib.rehydrate(); // edits and moods (also from other devices)
    if (kind === 'pl' || kind === 'load' || kind === 'refresh') renderSide();
    if (kind === 'play' || kind === 'pos' || kind === 'done' || kind === 'ana') return; // update quietly; avoid jumping the list mid-scroll
    if (kind === 'meta') return;
    dropKept();
    const v = currentView;
    if (kind === 'fav' || kind === 'rate') { if (v && v.refresh) v.refresh(); else rerender(); return; }
    if (!location.hash.startsWith('#/stats') && !location.hash.startsWith('#/settings')) rerender();
  });
  ctx.player.on(w => { if (w === 'track') { const v = currentView; v && v.refresh && v.refresh(); } if (w && w.error) toast(w.error, { kind: 'warn' }); });
  // Library changes (scan, edits, downloaded covers) redraw the current page and the folder tree.
  ctx.lib.on(() => { renderSide(); dropKept(); if (!location.hash.startsWith('#/stats') && !location.hash.startsWith('#/settings') && !location.hash.startsWith('#/now')) rerender(); });
  listenBackend();
  import('./devices.js').then(m => m.watchLinks()).catch(() => {});
  setTimeout(() => import('./changelog.js').then(m => m.whatsNew()).catch(() => {}), 3000);
  // a newer MuZiqMD? (says nothing if not; Settings → About turns it off)
  setTimeout(() => import('./updates.js').then(m => m.checkAtStart()).catch(() => {}), 5000);
  setTimeout(() => import('./crashes.js').then(m => m.checkNewCrashes()).catch(() => {}), 2200);

  const startFetch = () => setTimeout(() => runAutoFetch(t => setStatus(t || plural(ctx.lib.songs.length, 'song'), !!t)), 4000);
  if (ctx.settings.roots.length && ctx.settings.scanOnStart) ctx.scan().then(startFetch);
  else startFetch();
  autoSync();
  setInterval(autoSync, Math.max(5, ctx.settings.syncEvery || 15) * 60000);
  // Android: the native player logs plays while the screen is off; pick them up when we're visible again.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) ctx.state.refresh(); });
  window.addEventListener('muz-native', async e => {
    if (e.detail === 'permissions' || e.detail === 'resume') {
      if (api.isAndroid && ctx.settings.duckVoice) sendDuck();     // the microphone may just have been allowed
      ctx.info = await api.get('/api/info').catch(() => ctx.info);
      if (location.hash.startsWith('#/settings')) rerender();
    }
  });
}

start();
