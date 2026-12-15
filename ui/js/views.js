// Browse / detail / folder / playlist views.
import { h, icon, btn, menu, toast, prompt, confirmBox, fmtTime, plural, VList, fillLater } from './ui.js';
import { ctx } from './ctx.js';
import { FIELDS, groupSongs, collator, norm, sortSongs, filterSongs } from './library.js';
import { songList, thumb } from './songlist.js';
import * as api from './api.js';
import { folderTree, findNode, folderSummary } from './foldertree.js';
import { editSongs } from './editor.js';

const mobile = () => matchMedia('(max-width: 760px)').matches;

export const BROWSE = [
  ['artist', 'Artists'], ['album', 'Albums'], ['albumArtist', 'Album artists'], ['genre', 'Genres'], ['mood', 'Moods'],
  ['year', 'Years'], ['decade', 'Decades'], ['composer', 'Composers'], ['codec', 'Formats'],
  ['rating', 'Ratings'], ['added', 'Added'], ['lastPlayed', 'Last played'],
];

export function cover(songs, size, cls = '') {
  // Up to four different album covers as a mosaic, or one large cover. (Sized for where they're
  // shown: a grid card is at most about 200 px across, a hero cover about 300.)
  const seen = new Set(), arts = [];
  const px = size ? (songs.length > 1 ? size / 2 : size) : (cls.includes('hero') ? 320 : 200);
  for (const s of songs) {
    const u = api.thumbUrl(s, px);
    if (u && !seen.has(s.albumKey)) { seen.add(s.albumKey); arts.push(u); }
    if (arts.length === 4) break;
  }
  const el = h('div.cover' + (cls ? '.' + cls : ''), { style: size ? { width: size + 'px', height: size + 'px' } : null });
  if (!arts.length) { el.classList.add('blank'); el.append(icon('note')); return el; }
  const use = arts.length >= 4 ? arts : arts.slice(0, 1);
  if (use.length === 4) el.classList.add('mosaic');
  for (const u of use) {
    const img = h('img', { src: u, alt: '', loading: 'lazy', decoding: 'async', draggable: 'false' });
    img.onerror = () => img.remove();
    el.append(img);
  }
  return el;
}

export function hero({ art, kicker, title, lines = [], songs, label, actions = [] }) {
  const total = songs.reduce((a, s) => a + (s.dur || 0), 0);
  const plays = songs.reduce((a, s) => a + ctx.lib.stat(s).plays, 0);
  return h('header.hero',
    art,
    h('div.hero-text',
      kicker ? h('div.kicker', kicker) : null,
      h('h1.hero-title', title),
      ...lines.map(l => h('div.hero-line', l)),
      h('div.hero-line.muted', plural(songs.length, 'song') + ', ' + fmtTime(total) + (plays ? ', ' + plural(plays, 'play') : '')),
      h('div.hero-actions',
        h('button.btn', { type: 'button', onclick: () => ctx.player.playList(songs, 0, { shuffle: false, label }) }, icon('play'), h('span', 'Play')),
        h('button.btn.ghost', { type: 'button', onclick: () => ctx.player.shuffleAll(songs, label) }, icon('shuffle'), h('span', 'Shuffle')),
        ...actions)));
}

// ---------- browse ----------
const browseState = { query: '', sort: 'name' };
export function browseView(field) {
  if (!FIELDS[field]) field = 'album';
  const L = ctx.lib;
  const page = h('div.scroller.browse');
  const chips = h('div.chips', BROWSE.map(([f, l]) => h('a.chip' + (f === field ? '.on' : ''), { href: '#/browse/' + f }, l)),
    h('a.chip', { href: '#/podcasts' }, 'Podcasts'), h('a.chip', { href: '#/folders' }, 'Folders'));
  const search = h('input.search', { type: 'search', placeholder: 'Filter songs first, e.g. year:1990-1999', value: browseState.query, 'aria-label': 'Filter' });
  const sortSel = h('select.field.compact', { 'aria-label': 'Sort groups', onchange: () => { browseState.sort = sortSel.value; draw(); } },
    [['name', 'Name'], ['count', 'Most songs'], ['plays', 'Most played'], ['recent', 'Recently added'], ['year', 'Year']].map(([v, l]) => h('option', { value: v, selected: browseState.sort === v }, l)));
  const count = h('span.count');
  page.append(h('div.page-head', h('h1.page-title', BROWSE.find(b => b[0] === field)[1])), chips,
    h('div.toolbar', h('div.searchbox', icon('search'), search), h('div.tool-actions', sortSel), count));
  const body = h('div.browse-body');
  page.append(body);
  let list = null, qt, cancelFill = null;
  search.addEventListener('input', () => { browseState.query = search.value; clearTimeout(qt); qt = setTimeout(draw, 150); });

  function draw() {
    if (cancelFill) { cancelFill(); cancelFill = null; }
    const songs = filterSongs(L.songs, browseState.query, L);
    let groups = groupSongs(songs, field, L);
    for (const g of groups) {
      g.plays = g.songs.reduce((a, s) => a + L.stat(s).plays, 0);
      g.added = Math.max(...g.songs.map(s => s.a || 0));
      g.year = Math.max(...g.songs.map(s => s.year || 0));
    }
    const by = {
      name: (a, b) => collator.compare(a.label.replace(/^the\s+/i, ''), b.label.replace(/^the\s+/i, '')),
      count: (a, b) => b.songs.length - a.songs.length, plays: (a, b) => b.plays - a.plays || b.songs.length - a.songs.length,
      recent: (a, b) => b.added - a.added, year: (a, b) => b.year - a.year,
    }[browseState.sort];
    groups.sort(by);
    if (browseState.sort === 'name' && ['year', 'decade', 'rating'].includes(field)) groups.reverse();
    count.textContent = plural(groups.length, field === 'album' ? 'album' : 'group');
    body.replaceChildren();
    if (list) { list.destroy(); list = null; }
    if (!groups.length) { body.append(h('div.empty-inline', L.songs.length ? 'Nothing matches.' : 'Add a music folder in Settings to start.')); return; }
    if (field === 'album') {
      const grid = h('div.grid');
      const card = g => {
        const first = g.songs[0];
        return h('a.card', { href: '#/album/' + encodeURIComponent(g.id), title: g.label },
          cover(g.songs.slice(0, 1), 0),
          h('div.card-title', g.label), h('div.card-sub', [first.albumArtist, first.year || ''].filter(Boolean).join(', ')));
      };
      // the first screenful now, the rest a little at a time after the page is up
      cancelFill = fillLater(grid, groups, card, 24);
      body.append(grid);
    } else {
      list = new VList(page, {
        rowHeight: mobile() ? 64 : 58, render: g => h('a.grow', { href: '#/g/' + field + '/' + encodeURIComponent(g.label) },
          cover(g.songs, 44, 'small'),
          h('div.stext', h('div.stitle', g.label), h('div.ssub', plural(g.songs.length, 'song') + (g.plays ? ', ' + plural(g.plays, 'play') : ''))),
          icon('chevron')),
      });
      list.setItems(groups);
    }
  }
  draw();
  page.destroy = () => { if (list) list.destroy(); if (cancelFill) cancelFill(); };
  return page;
}

// ---------- group detail (artist, genre, year, …) ----------
export function groupView(field, value) {
  const L = ctx.lib;
  const F = FIELDS[field];
  const n = norm(value);
  const pick = () => L.songs.filter(s => (F.group ? F.group(s, L) : [F.get(s, L)]).some(v => norm(v) === n || v === value));
  const songs = pick();
  const labels = { artist: 'Artist', albumArtist: 'Album artist', genre: 'Genre', mood: 'Mood', year: 'Year', decade: 'Decade', composer: 'Composer', codec: 'Format', rating: 'Rating', added: 'Added', lastPlayed: 'Last played', folder: 'Folder', album: 'Album' };
  const top = h('div');
  top.append(hero({ art: cover(songs, 0, 'hero-art'), kicker: labels[field] || F.label, title: value, songs, label: value }));
  if (field === 'artist' || field === 'albumArtist') {
    const albums = groupSongs(songs, 'album', L).sort((a, b) => (b.songs[0].year || 0) - (a.songs[0].year || 0));
    if (albums.length > 1 || (albums.length === 1 && songs.length > 3)) {
      top.append(h('h2.section-title', 'Albums'), h('div.strip', albums.map(g => h('a.card', { href: '#/album/' + encodeURIComponent(g.id) },
        cover(g.songs.slice(0, 1), 0), h('div.card-title', g.label), h('div.card-sub', [g.songs[0].year || '', plural(g.songs.length, 'song')].filter(Boolean).join(', '))))));
    }
    top.append(h('h2.section-title', 'Songs'));
  }
  const sortDefault = field === 'artist' || field === 'albumArtist'
    ? [{ field: 'year', dir: -1 }, { field: 'album', dir: 1 }, { field: 'track', dir: 1 }]
    : [{ field: 'artist', dir: 1 }, { field: 'album', dir: 1 }, { field: 'track', dir: 1 }];
  return songList({ heroPlay: true, key: 'g/' + field + '/' + value, title: value, label: value, hero: top, songs: pick, defaultSort: sortDefault });
}

export function albumView(albumKey) {
  const L = ctx.lib;
  const pick = () => L.songs.filter(s => s.albumKey === albumKey);
  const songs = pick();
  if (!songs.length) return h('div.scroller', h('div.empty-inline', 'This album isn’t in your library.'));
  const s0 = songs[0];
  const years = [...new Set(songs.map(s => s.year).filter(Boolean))];
  const genres = [...new Set(songs.flatMap(s => s.genres))];
  const art = cover(songs.slice(0, 1), 0, 'hero-art');
  const top = hero({
    art, kicker: s0.compilation ? 'Compilation' : 'Album', title: s0.album, songs, label: s0.album,
    actions: [btn('edit', 'Edit album info', () => editSongs(pick()))],
    lines: [h('a.link.strong', { href: '#/g/albumArtist/' + encodeURIComponent(s0.albumArtist) }, s0.albumArtist),
      [years.join('–'), genres.slice(0, 3).join(', '), s0.codec].filter(Boolean).join(', ')],
  });
  return songList({ heroPlay: true, key: 'album/' + albumKey, title: s0.album, label: s0.album, hero: top, songs: pick, defaultSort: [{ field: 'track', dir: 1 }, { field: 'file', dir: 1 }], groupable: false });
}

// ---------- folders ----------
export function foldersView(path) {
  const L = ctx.lib;
  const roots = ctx.settings.roots;
  const isMobile = mobile();
  if (!path) {
    const page = h('div.scroller', h('div.page-head', h('h1.page-title', 'Folders')),
      h('p.muted.pad', 'Your library, laid out exactly as it is on disk. Open a folder to play it, or use the arrows to look inside.'));
    if (!roots.length) page.append(h('div.empty-inline', 'No music folders yet. Add one in Settings.'));
    else page.append(folderTree({}));
    return page;
  }
  const root = roots.find(r => path === r || path.startsWith(r + '/')) || '';
  const prefix = path + '/';
  const inside = L.allSongs.filter(s => s.p.startsWith(prefix));
  const node = findNode(path);
  const here = () => L.allSongs.filter(s => s.p.startsWith(prefix) && !s.p.slice(prefix.length).includes('/'));
  const crumbs = h('nav.crumbs', { 'aria-label': 'Folder path' }, h('a', { href: '#/folders' }, 'Folders'));
  if (root) {
    const rel = path.slice(root.length).split('/').filter(Boolean);
    crumbs.append(h('span', '/'), h('a', { href: '#/folders/' + encodeURIComponent(root) }, root.split('/').filter(Boolean).pop()));
    let acc = root;
    for (const part of rel) { acc += '/' + part; crumbs.append(h('span', '/'), h('a', { href: '#/folders/' + encodeURIComponent(acc) }, part)); }
  }
  const name = path.split('/').filter(Boolean).pop();
  const top = h('div', crumbs,
    hero({ art: cover(inside, 0, 'hero-art'), kicker: 'Folder', title: name, songs: sortSongs(inside, [{ field: 'path', dir: 1 }], L), label: name }));
  if (node && node.kids.size) {
    const box = h('div.folders');
    for (const k of [...node.kids.values()].sort((a, b) => collator.compare(a.name, b.name))) {
      const list = inside.filter(s => s.p.startsWith(k.path + '/'));
      box.append(h('a.grow.folder-row', { href: '#/folders/' + encodeURIComponent(k.path) }, h('span.fico', icon('folder')),
        h('div.stext', h('div.stitle', k.name), h('div.ssub', folderSummary(k) + ', ' + fmtTime(list.reduce((a, s) => a + s.dur, 0)))),
        btn('shuffle', 'Shuffle this folder', e => { e.preventDefault(); ctx.player.shuffleAll(list, k.name); }), icon('chevron')));
    }
    top.append(box);
  }
  let content;
  if (!here().length) content = h('div.scroller', top);
  else {
    top.append(h('h2.section-title', 'Songs in this folder'));
    content = songList({ heroPlay: true, key: 'folders/' + path, title: name, label: name, hero: top, songs: here, defaultSort: [{ field: 'track', dir: 1 }, { field: 'file', dir: 1 }] });
  }
  if (isMobile) return content;
  const split = h('div.split', h('div.scroller.tree-pane', h('div.tree-head', 'Folders'), folderTree({ current: path })), content);
  split.destroy = () => content.destroy && content.destroy();
  split.refresh = () => content.refresh && content.refresh();
  split.focusSearch = () => content.focusSearch && content.focusSearch();
  return split;
}

// ---------- playlists ----------
export const BUILTIN = [
  { id: 'favs', name: 'Favourites', q: 'is:fav', icon: 'heart' },
  { id: 'recent', name: 'Recently added', q: 'added:<30d', sort: [{ field: 'added', dir: -1 }], icon: 'clock' },
  { id: 'top', name: 'Most played', q: 'plays:>0', sort: [{ field: 'plays', dir: -1 }], icon: 'chart' },
  { id: 'never', name: 'Never played', q: 'is:unplayed', icon: 'note' },
  { id: 'forgotten', name: 'Not heard in a while', q: 'plays:>=3 lastplayed:>6mo', sort: [{ field: 'lastPlayed', dir: 1 }], icon: 'refresh' },
];

export function playlistsView() {
  const st = ctx.state;
  const page = h('div.scroller', h('div.page-head', h('h1.page-title', 'Playlists'),
    h('button.btn', { type: 'button', onclick: newPlaylist }, icon('plus'), h('span', 'New playlist'))));
  const row = (href, ico, title, sub) => h('a.grow', { href }, h('span.fico', icon(ico)), h('div.stext', h('div.stitle', title), h('div.ssub', sub)), icon('chevron'));
  const pls = st.listPlaylists();
  page.append(h('h2.section-title', 'Your playlists'));
  if (!pls.length) page.append(h('p.muted.pad', 'Make one with “New playlist”, or from any song’s menu.'));
  for (const p of pls) page.append(row('#/pl/' + p.id, 'playlist', p.name, plural(p.items.length, 'song')));
  const smart = st.listSmart();
  page.append(h('h2.section-title', 'Smart playlists'), h('p.muted.pad', 'Saved filters. They update by themselves as your library and listening change.'));
  for (const p of BUILTIN) page.append(row('#/smart/' + p.id, p.icon, p.name, p.q));
  for (const p of smart) page.append(row('#/smart/' + p.id, 'smart', p.name, p.q));
  return page;
}

export async function newPlaylist() {
  const name = await prompt('New playlist', 'Name', '', 'Create');
  if (!name) return;
  const e = await ctx.state.savePlaylist({ name, items: [] });
  ctx.go('#/pl/' + e.id);
}

export function playlistView(id) {
  const st = ctx.state, L = ctx.lib;
  const pl = () => st.playlists.get(id);
  if (!pl() || pl().del) return h('div.scroller', h('div.empty-inline', 'This playlist was deleted.'));
  const pairs = () => L.playlistSongs(pl());
  const songs = () => pairs().filter(x => x.song).map(x => x.song);
  const keyOf = s => { const x = pairs().find(p => p.song === s); return x ? x.key : s.key; };   // the playlist's own key for a song
  const missing = pl().items.length - songs().length;
  let view;
  const save = items => st.savePlaylist({ ...pl(), items }).then(() => view.recompute());
  const top = hero({
    art: cover(songs(), 0, 'hero-art'), kicker: 'Playlist', title: pl().name, songs: songs(), label: pl().name,
    lines: missing ? [h('span.muted', plural(missing, 'song') + ' in this playlist ' + (missing === 1 ? 'isn’t' : 'aren’t') + ' on this device.')] : [],
    actions: [btn('edit', 'Rename', async () => { const n = await prompt('Rename playlist', 'Name', pl().name); if (n) { await st.savePlaylist({ ...pl(), name: n }); ctx.render(); } }),
      btn('trash', 'Delete playlist', async () => { if (await confirmBox('Delete playlist?', `“${pl().name}” will be removed from every synced device. Songs stay in your library.`)) { await st.savePlaylist({ ...pl(), del: true }); ctx.go('#/playlists'); } })],
  });
  view = songList({
    heroPlay: true, key: 'pl/' + id, title: pl().name, label: pl().name, hero: top, songs, groupable: false, playlist: true,
    empty: h('div.empty-inline', 'Empty playlist. Add songs from any song’s menu.'),
    removeFromPlaylist: (s) => { const items = pl().items.slice(); const i = items.indexOf(keyOf(s)); if (i >= 0) items.splice(i, 1); save(items); },
    reorder: (from, to) => {
      const list = pairs().filter(x => x.song);
      if (to < 0 || to >= list.length || from === to) return;
      const keys = list.map(x => x.key);
      const [k] = keys.splice(from, 1); keys.splice(to, 0, k);
      const rest = pl().items.filter(x => !keys.includes(x));
      save(keys.concat(rest));
    },
  });
  return view;
}

export function smartView(id) {
  const st = ctx.state;
  const sm = BUILTIN.find(b => b.id === id) || st.smart.get(id);
  if (!sm || sm.del) return h('div.scroller', h('div.empty-inline', 'This smart playlist was deleted.'));
  const builtin = !!BUILTIN.find(b => b.id === id);
  const songs = filterSongs(ctx.lib.songs, sm.q, ctx.lib);
  const top = hero({
    art: cover(songs, 0, 'hero-art'), kicker: 'Smart playlist', title: sm.name, songs, label: sm.name,
    lines: [h('code.query', sm.q)],
    actions: builtin ? [] : [
      btn('edit', 'Rename', async () => { const n = await prompt('Rename smart playlist', 'Name', sm.name); if (n) { await st.saveSmart({ ...sm, name: n }); ctx.render(); } }),
      btn('trash', 'Delete', async () => { if (await confirmBox('Delete smart playlist?', `“${sm.name}” will be removed from every synced device.`)) { await st.saveSmart({ ...sm, del: true }); ctx.go('#/playlists'); } }),
    ],
  });
  return songList({
    heroPlay: true, key: 'smart/' + id, title: sm.name, label: sm.name, hero: top, query: '', defaultSort: sm.sort || null,
    songs: () => filterSongs(ctx.lib.songs, sm.q, ctx.lib),
  });
}
