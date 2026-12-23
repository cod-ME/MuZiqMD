// The song table used by every list of songs (library, artist, album,
// playlist, folder, saved filters): filter box, sort, group-by, columns,
// virtual scrolling, row menus.
import { h, icon, btn, VList, menu, dialog, closeDialog, toast, prompt, fmtTime, plural } from './ui.js';
import { ctx } from './ctx.js';
import { FIELDS, GROUPABLE, filterSongs, sortSongs, groupSongs, collator } from './library.js';
import * as api from './api.js';
import { editSongs } from './editor.js';
import { startStation } from './smartdj.js';

const mobile = () => matchMedia('(max-width: 760px)').matches;
const viewStates = new Map();
const COL_W = {
  track: '44px', title: 'minmax(140px,2.2fr)', artist: 'minmax(100px,1.4fr)', album: 'minmax(100px,1.4fr)',
  albumArtist: 'minmax(90px,1.2fr)', genre: 'minmax(70px,1fr)', year: '58px', decade: '70px', duration: '64px',
  plays: '56px', skips: '56px', rating: '104px', lastPlayed: '110px', firstPlayed: '110px', added: '110px',
  modified: '110px', mood: 'minmax(80px,1fr)', comment: 'minmax(100px,1.2fr)', codec: '76px', bitrate: '82px', sampleRate: '86px', composer: 'minmax(90px,1fr)', folder: 'minmax(120px,1.6fr)',
  file: 'minmax(120px,1.6fr)', path: 'minmax(160px,2fr)', size: '78px', listened: '86px', disc: '44px', bpm: '52px', fav: '40px',
};
const NUMERIC = new Set(['track', 'year', 'duration', 'plays', 'skips', 'bitrate', 'sampleRate', 'size', 'listened', 'disc', 'bpm']);

export function songMeta(s) {
  return [s.artist, s.album].filter(Boolean).join(', ');
}

// A podcast episode or audiobook chapter you've heard to the end gets a tick.
export function finished(s) {
  if (!s || !(s.podcast || s.book)) return false;
  const d = ctx.state.done.get(s.key);
  if (d) return !!d.v;
  const p = ctx.state.positions.get(s.key);
  return !!(p && s.dur && p.t >= s.dur - 30);
}
export function doneTick(s, played = finished(s)) {
  if (!played) return null;
  const what = s && s.book ? 'Finished' : 'Played';
  return h('span.done-tick', { title: what, role: 'img', 'aria-label': what }, icon('check'));
}

export function thumb(song, size = 40) {
  const url = size > 360 ? api.artUrl(song) : api.thumbUrl(song, size);
  const el = h('span.thumb', { style: { width: size + 'px', height: size + 'px' } });
  if (url) {
    const img = h('img', { src: url, alt: '', loading: 'lazy', decoding: 'async', draggable: 'false' });
    img.onerror = () => { img.remove(); el.append(icon('note')); };
    el.append(img);
  } else el.append(icon('note'));
  return el;
}

// ---------- shared song actions ----------
export function playlistPicker(songs) {
  const pls = ctx.state.listPlaylists();
  const items = pls.map(pl => ({
    label: pl.name, icon: 'playlist',
    onClick: async () => {
      const here = new Set(ctx.lib.playlistSongs(pl).filter(x => x.song).map(x => x.song));
      const keys = songs.filter(s => !here.has(s)).map(s => s.key).filter(k => !pl.items.includes(k));
      await ctx.state.savePlaylist({ ...pl, items: pl.items.concat(keys) });
      toast(`Added ${plural(keys.length, 'song')} to ${pl.name}`);
    },
  }));
  items.push('-', {
    label: 'New playlist…', icon: 'plus',
    onClick: async () => {
      const name = await prompt('New playlist', 'Name', '', 'Create');
      if (!name) return;
      await ctx.state.savePlaylist({ name, items: songs.map(s => s.key) });
      toast(`Created ${name} with ${plural(songs.length, 'song')}`);
    },
  });
  return items;
}

export function songMenu(song, anchor, extra = []) {
  const st = ctx.lib.stat(song);
  const p = ctx.player;
  menu([
    { label: 'Play next', icon: 'queue', onClick: () => { p.playNext([song]); toast('Playing next: ' + song.title); } },
    { label: 'Add to queue', icon: 'plus', onClick: () => { p.addToQueue([song]); toast('Added to queue'); } },
    { heading: 'Add to playlist' }, ...playlistPicker([song]),
    '-',
    { label: st.fav ? 'Remove from favourites' : 'Add to favourites', icon: st.fav ? 'heartFill' : 'heart', onClick: () => ctx.state.setFav(song.key, !st.fav) },
    { label: 'Rate…', icon: 'star', onClick: () => rateDialog(song) },
    '-',
    { label: 'Go to artist', icon: 'person', onClick: () => ctx.go('#/g/artist/' + encodeURIComponent(song.artists[0] || song.artist)) },
    { label: 'Go to album', icon: 'disc', onClick: () => ctx.go('#/album/' + encodeURIComponent(song.albumKey)) },
    song.plugin ? null : { label: 'Show in folder', icon: 'folder', onClick: () => ctx.go('#/folders/' + encodeURIComponent(song.p.slice(0, song.p.length - song.file.length - 1))) },
    { label: 'Song details', icon: 'info', onClick: () => detailsDialog(song) },
    song.remote ? null : { label: 'Edit info…', icon: 'edit', onClick: () => editSongs([song]) },
    song.remote || song.podcast ? null : { label: 'Lyrics from…', icon: 'lyrics', onClick: () => lyricsSourceMenu(song, anchor) },
    song.podcast ? null : { label: 'Start SmartDJ from here', icon: 'dj', onClick: () => startStation('like ' + song.title, [song], { startWithSeed: true }) },
    ...(ctx.plugins ? ctx.plugins.actions('song', [song]) : []),     // what plugins add
    ...extra,
  ], anchor);
}

// Where this song's lyrics come from, remembered for the song.
async function lyricsSourceMenu(song, anchor) {
  const { PROVIDERS, pickedSource, setPickedSource } = await import('./lyrics.js');
  const pick = pickedSource(ctx.settings, song);
  const choose = async src => {
    await setPickedSource(ctx, song, src);
    toast(src ? `Lyrics for “${song.title}” now come from ${PROVIDERS[src].split(' (')[0]} first` : `Lyrics for “${song.title}” follow the usual order again`);
  };
  menu([
    { heading: 'Lyrics for “' + song.title + '” from' },
    { label: 'Usual order (Settings)', checked: !pick, onClick: () => choose(null) },
    ...Object.entries(PROVIDERS).map(([k, l]) => ({ label: l, checked: pick === k, onClick: () => choose(k) })),
  ], anchor instanceof Event || (anchor && anchor.isConnected) ? anchor : document.body);
}

// Five stars you can tap: gold up to the rating, half stars too (the left half of a star gives half).
// Tapping the rating it already has clears it.
export function starsEl(value, onRate, { size = '' } = {}) {
  const el = h('span.stars' + (size ? '.' + size : ''), { role: 'radiogroup', 'aria-label': 'Rating' });
  const paint = v => {
    el.replaceChildren(...[1, 2, 3, 4, 5].map(i => {
      const kind = v >= i ? 'starFill' : v >= i - 0.5 ? 'starHalf' : 'star';
      return h('span.star' + (kind !== 'star' ? '.on' : ''), { dataset: { i } }, icon(kind));
    }));
  };
  const at = e => {
    const star = e.target.closest('.star');
    if (!star) return null;
    const r = star.getBoundingClientRect();
    return +star.dataset.i - (e.clientX - r.left < r.width / 2 ? 0.5 : 0);
  };
  if (onRate) {
    el.addEventListener('pointermove', e => { if (e.pointerType === 'mouse') { const v = at(e); if (v != null) { paint(v); el.classList.add('hover'); } } });
    el.addEventListener('pointerleave', () => { paint(value); el.classList.remove('hover'); });
    el.addEventListener('click', e => {
      e.stopPropagation();
      const v = at(e);
      if (v == null) return;
      value = Math.abs(v - value) < 0.01 ? 0 : v;
      paint(value);
      onRate(value);
    });
    el.addEventListener('dblclick', e => e.stopPropagation());
  }
  el.title = value ? value + ' of 5 stars' : 'Not rated — tap a star (its left half for half a star)';
  paint(value);
  return el;
}

export function rateDialog(song) {
  const cur = ctx.lib.stat(song).rating;
  const row = h('div.rate-row', starsEl(cur, v => { ctx.state.setRating(song.key, v); setTimeout(closeDialog, 180); }, { size: 'big' }));
  dialog('Rate “' + song.title + '”', h('div', row, h('p.muted.small', 'Tap the left half of a star for half a star.')),
    [h('button.btn.ghost', { onclick: () => { ctx.state.setRating(song.key, 0); closeDialog(); } }, 'Clear rating')]);
}

export function detailsDialog(song) {
  const st = ctx.lib.stat(song);
  const t = song.t || {};
  const rows = [
    ['Title', song.title], ['Artist', song.artist], ['Album', song.album], ['Album artist', song.albumArtist],
    ['Genre', song.genre], ['Mood', song.mood], ['Year', song.year || ''], ['Track', song.track ? song.track + (t.trackTotal ? ' of ' + t.trackTotal : '') : ''],
    ['Disc', song.disc ? song.disc + (t.discTotal ? ' of ' + t.discTotal : '') : ''], ['Composer', t.composer],
    ['Length', fmtTime(song.dur)], ['Format', [song.codec, t.bitrate && t.bitrate + ' kbps', t.sampleRate && t.sampleRate / 1000 + ' kHz', t.bits && t.bits + '-bit', t.channels === 1 ? 'mono' : t.channels === 2 ? 'stereo' : t.channels && t.channels + ' ch'].filter(Boolean).join(', ')],
    ['File', song.p], ['Size', (song.s / 1048576).toFixed(2) + ' MB'],
    ['Plays', st.plays + (st.skips ? ` (${st.skips} skipped)` : '')], ['Time listened', st.secs ? fmtTime(st.secs) : '—'],
    ['First played', st.first ? new Date(st.first).toLocaleString() : 'Never'], ['Last played', st.last ? new Date(st.last).toLocaleString() : 'Never'],
    ['Added', new Date(song.a).toLocaleString()], ['Lyrics in file', t.hasLyrics ? 'Yes' : 'No'],
  ].filter(r => r[1] !== undefined && r[1] !== '');
  dialog(song.title, h('dl.details', rows.map(([k, v]) => [h('dt', k), h('dd', String(v))])));
}

// ---------- query help + filter builder ----------
export function queryHelp() {
  const ex = [
    ['radiohead', 'any field contains “radiohead”'],
    ['artist:bowie', 'artist contains “bowie” (also a: al: g: y: f: …)'],
    ['genre:=rock', 'genre is exactly “rock”'],
    ['genre:jazz|soul', 'either value'],
    ['year:1990-1999', 'a range (also year:>2010, year:<=1979)'],
    ['plays:>10   rating:>=4', 'numbers from your listening history'],
    ['added:<30d', 'added in the last 30 days (h, d, w, mo, y)'],
    ['lastplayed:>6mo', 'not played for six months'],
    ['added:2024-05', 'added in May 2024'],
    ['duration:>6:00', 'longer than six minutes'],
    ['is:fav  is:unplayed  is:lossless', 'flags: fav, played, unplayed, rated, skipped, compilation, lossless, lossy'],
    ['has:lyrics  has:art', 'what the file contains'],
    ['format:flac  ext:opus', 'by format or file extension'],
    ['folder:"Live Sets"', 'quotes keep spaces together'],
    ['-genre:christmas', 'a minus sign excludes matches'],
  ];
  dialog('Filter syntax', h('div',
    h('p.muted', 'Type words to search, or combine field filters. Everything you type must match.'),
    h('table.help', ex.map(([q, d]) => h('tr', h('td', h('code', q)), h('td', d))))));
}

export function filterBuilder(onApply) {
  const L = ctx.lib;
  const genres = [...new Set(L.songs.flatMap(s => s.genres))].sort(collator.compare);
  const codecs = [...new Set(L.songs.map(s => s.codec))].sort();
  const sel = (opts, label) => h('select.field', { 'aria-label': label }, h('option', { value: '' }, 'Any'), opts.map(o => h('option', { value: o }, o)));
  const f = {
    genre: sel(genres, 'Genre'), codec: sel(codecs, 'Format'),
    y1: h('input.field', { type: 'number', placeholder: 'From', min: 1900, max: 2100, 'aria-label': 'Year from' }),
    y2: h('input.field', { type: 'number', placeholder: 'To', min: 1900, max: 2100, 'aria-label': 'Year to' }),
    rating: h('select.field', { 'aria-label': 'Minimum rating' }, ['Any', '1+', '2+', '3+', '4+', '5'].map((l, i) => h('option', { value: i }, l))),
    pmin: h('input.field', { type: 'number', min: 0, placeholder: 'Min', 'aria-label': 'Minimum plays' }),
    pmax: h('input.field', { type: 'number', min: 0, placeholder: 'Max', 'aria-label': 'Maximum plays' }),
    added: h('select.field', { 'aria-label': 'Added' }, [['', 'Any time'], ['7d', 'Last week'], ['30d', 'Last month'], ['90d', 'Last 3 months'], ['1y', 'Last year']].map(([v, l]) => h('option', { value: v }, l))),
    stale: h('select.field', { 'aria-label': 'Not played for' }, [['', 'Any'], ['30d', '30 days'], ['90d', '3 months'], ['1y', 'A year'], ['never', 'Never played']].map(([v, l]) => h('option', { value: v }, l))),
    fav: h('input', { type: 'checkbox' }), lyrics: h('input', { type: 'checkbox' }), lossless: h('input', { type: 'checkbox' }),
  };
  const q = v => /\s/.test(v) ? '"' + v + '"' : v;
  const apply = () => {
    const t = [];
    if (f.genre.value) t.push('genre:' + q('=' + f.genre.value));
    if (f.codec.value) t.push('format:' + q('=' + f.codec.value));
    if (f.y1.value && f.y2.value) t.push(`year:${f.y1.value}-${f.y2.value}`);
    else if (f.y1.value) t.push('year:>=' + f.y1.value);
    else if (f.y2.value) t.push('year:<=' + f.y2.value);
    if (+f.rating.value) t.push('rating:>=' + f.rating.value);
    if (f.pmin.value) t.push('plays:>=' + f.pmin.value);
    if (f.pmax.value) t.push('plays:<=' + f.pmax.value);
    if (f.added.value) t.push('added:<' + f.added.value);
    if (f.stale.value === 'never') t.push('is:unplayed'); else if (f.stale.value) t.push('lastplayed:>' + f.stale.value);
    if (f.fav.checked) t.push('is:fav');
    if (f.lyrics.checked) t.push('has:lyrics');
    if (f.lossless.checked) t.push('is:lossless');
    closeDialog();
    onApply(t.join(' '));
  };
  const row = (label, ...c) => h('label.lbl', h('span', label), h('div.inline', c));
  dialog('Build a filter', h('div.form-grid',
    row('Genre', f.genre), row('Format', f.codec), row('Year', f.y1, f.y2), row('Rating', f.rating),
    row('Plays', f.pmin, f.pmax), row('Added', f.added), row('Not played for', f.stale),
    h('div.checks', h('label', f.fav, ' Favourites only'), h('label', f.lyrics, ' Has lyrics'), h('label', f.lossless, ' Lossless only'))),
  [h('button.btn.ghost', { onclick: closeDialog }, 'Cancel'), h('button.btn', { onclick: apply }, 'Add to filter')]);
}

// Open a list with a filter already typed in (e.g. SmartDJ's "find in your library").
export function setListQuery(key, query) {
  const vs = viewStates.get(key) || { query: '', sort: null, group: '' };
  vs.query = query;
  viewStates.set(key, vs);
}

// ---------- the list ----------
// opts: { key, title, songs: () => Song[], hero: Node, defaultSort, sortable, groupable, playlist, label, empty: Node, reorder }
export function songList(opts) {
  const key = opts.key || location.hash;
  const vs = viewStates.get(key) || { query: opts.query || '', sort: opts.defaultSort || null, group: opts.group || '' };
  viewStates.set(key, vs);
  const L = ctx.lib;
  const isMobile = mobile();
  const rowH = isMobile ? 62 : 36;

  const scroller = h('div.scroller');
  if (opts.hero) scroller.append(opts.hero);

  const search = h('input.search', {
    type: 'search', placeholder: 'Filter, e.g. year:1990-1999 genre:rock plays:>3', value: vs.query,
    'aria-label': 'Filter songs', spellcheck: 'false', autocomplete: 'off',
  });
  const countEl = h('span.count');
  const tools = h('div.toolbar',
    h('div.searchbox', icon('search'), search, btn('filter', 'Build a filter', () => filterBuilder(t => { search.value = (search.value + ' ' + t).trim(); onQuery(); })),
      btn('info', 'Filter syntax', queryHelp, 'subtle')),
    h('div.tool-actions',
      opts.heroPlay ? null : h('button.btn.play-all', { type: 'button', onclick: () => playAt(0, false) }, icon('play'), h('span', 'Play')),
      opts.heroPlay ? null : h('button.btn.ghost.shuffle-all', { type: 'button', onclick: () => { if (flat.length) ctx.player.shuffleAll(flat, opts.label || opts.title); } }, icon('shuffle'), h('span', 'Shuffle')),
      opts.groupable !== false ? btn('group', 'Group by', e => groupMenu(e.currentTarget)) : null,
      btn('sort', 'Sort', e => sortMenu(e.currentTarget)),
      !isMobile ? btn('columns', 'Columns', e => columnsMenu(e.currentTarget)) : null,
      btn('more', 'More actions', e => moreMenu(e.currentTarget))),
    countEl);
  const stick = h('div.sticky', tools);
  scroller.append(stick);

  let cols = ctx.settings.columns.filter(c => FIELDS[c]);
  const head = h('div.thead');
  const gridCols = () => cols.map(c => COL_W[c] || '1fr').join(' ') + ' 34px 34px';
  if (!isMobile) stick.append(head);

  let flat = [], items = [], idxMap = new Map();
  const list = new VList(scroller, { rowHeight: rowH, render: (it, i) => renderRow(it, i) });

  function renderHead() {
    head.replaceChildren();
    head.style.gridTemplateColumns = gridCols();
    const primary = vs.sort && vs.sort[0];
    for (const c of cols) {
      const active = primary && primary.field === c;
      head.append(h('button.th' + (NUMERIC.has(c) ? '.num' : '') + (active ? '.on' : ''), {
        type: 'button', onclick: () => {
          if (opts.sortable === false) return;
          vs.sort = [{ field: c, dir: active ? -primary.dir : (NUMERIC.has(c) || FIELDS[c].type === 'date' ? -1 : 1) }];
          if (c === 'track') vs.sort[0].dir = active ? -primary.dir : 1;
          compute(); renderHead();
        },
      }, FIELDS[c].label, active ? h('span.arrow', primary.dir > 0 ? '↑' : '↓') : null));
    }
    head.append(h('span'), h('span'));
  }

  function compute() {
    let songs = opts.songs();
    songs = filterSongs(songs, vs.query, L);
    if (vs.sort) songs = sortSongs(songs, vs.sort, L);
    if (vs.group) {
      const groups = groupSongs(songs, vs.group, L).sort((a, b) => collator.compare(a.label, b.label));
      if (['year', 'decade', 'added', 'lastPlayed', 'rating'].includes(vs.group)) groups.reverse();
      items = []; flat = [];
      for (const g of groups) {
        items.push({ hdr: g.label, n: g.songs.length, dur: g.songs.reduce((a, s) => a + s.dur, 0), songs: g.songs });
        for (const s of g.songs) { items.push(s); flat.push(s); }
      }
    } else { items = songs; flat = songs; }
    idxMap = new Map(flat.map((s, i) => [s, i]));
    const total = flat.reduce((a, s) => a + (s.dur || 0), 0);
    countEl.textContent = plural(flat.length, 'song') + ', ' + fmtTime(total);
    list.setItems(items);
    if (opts.empty && !flat.length && !vs.query) { list.sizer.replaceChildren(opts.empty); list.sizer.style.height = 'auto'; }
    else if (!flat.length) { list.sizer.replaceChildren(h('div.empty-inline', vs.query ? 'Nothing matches this filter.' : 'No songs here yet.')); list.sizer.style.height = 'auto'; }
  }

  function playAt(i, fromRow = true) {
    if (!flat.length) return;
    // the song that's already playing: pause / play instead of starting it again
    if (fromRow && flat[i] === ctx.player.current) { ctx.player.toggle(); list.refresh(); return; }
    const spoken = flat[i] && (flat[i].podcast || flat[i].book);   // episodes and chapters play in order
    ctx.player.playList(flat, i, { shuffle: fromRow && !spoken ? ctx.player.shuffle : false, label: opts.label || opts.title });
  }

  const cur = () => ctx.player.current;
  function renderRow(it, i) {
    if (it.hdr !== undefined) {
      return h('div.grow-hdr', h('span.ghdr-label', it.hdr), h('span.ghdr-meta', plural(it.n, 'song') + ', ' + fmtTime(it.dur)),
        btn('play', 'Play group', () => ctx.player.playList(it.songs, 0, { shuffle: false, label: it.hdr })),
        btn('shuffle', 'Shuffle group', () => ctx.player.shuffleAll(it.songs, it.hdr)));
    }
    const s = it;
    const idx = idxMap.get(s);
    const playing = cur() === s;
    const st = L.stat(s);
    let row;
    if (isMobile) {
      row = h('div.srow.m' + (playing ? '.playing' : ''), { onclick: e => { if (!e.target.closest('.ibtn')) playAt(idx); } },
        thumb(s, 44),
        h('div.stext', h('div.stitle', doneTick(s), s.title), h('div.ssub', songMeta(s))),
        h('span.sdur', fmtTime(s.dur)),
        btn('more', 'Song options', e => { e.stopPropagation(); songMenu(s, e.currentTarget, rowExtras(s, idx)); }));
    } else {
      row = h('div.srow' + (playing ? '.playing' : ''), {
        style: { gridTemplateColumns: gridCols() }, tabindex: '-1',
        ondblclick: () => playAt(idx),
        oncontextmenu: e => { e.preventDefault(); songMenu(s, e, rowExtras(s, idx)); },
        onkeydown: e => { if (e.key === 'Enter') playAt(idx); },
        draggable: opts.reorder ? 'true' : null,
      });
      for (const c of cols) {
        let v = FIELDS[c].get(s, L);
        if (c === 'track') v = playing ? '' : (s.track || '');
        const cell = h('span.td' + (NUMERIC.has(c) ? '.num' : '') + '.c-' + c, { title: typeof v === 'string' && v.length > 24 ? v : null });
        if (c === 'title' && ctx.settings.thumbs !== false) { cell.classList.add('with-thumb'); cell.append(thumb(s, 26), doneTick(s) || '', h('span.tt', v)); row.append(cell); continue; }
        if (c === 'title' && finished(s)) { cell.append(doneTick(s, true), h('span.tt', v)); row.append(cell); continue; }
        if (c === 'rating') { cell.append(starsEl(st.rating || 0, v => ctx.state.setRating(s.key, v))); row.append(cell); continue; }
        if (c === 'track' && playing) cell.append(h('span.eq', h('i'), h('i'), h('i')));
        else if (c === 'artist' || c === 'album') cell.append(h('a.link', { href: c === 'artist' ? '#/g/artist/' + encodeURIComponent(s.artists[0] || s.artist) : '#/album/' + encodeURIComponent(s.albumKey), onclick: e => e.stopPropagation() }, v));
        else cell.textContent = v;
        row.append(cell);
      }
      row.append(h('button.ibtn.fav' + (st.fav ? '.on' : ''), { type: 'button', title: st.fav ? 'Remove from favourites' : 'Add to favourites', onclick: e => { e.stopPropagation(); ctx.state.setFav(s.key, !st.fav); } }, icon(st.fav ? 'heartFill' : 'heart')));
      row.append(btn('more', 'Song options', e => { e.stopPropagation(); songMenu(s, e.currentTarget, rowExtras(s, idx)); }));
      if (opts.reorder) {
        row.addEventListener('dragstart', e => { e.dataTransfer.setData('text/muz-index', String(idx)); row.classList.add('dragging'); });
        row.addEventListener('dragend', () => row.classList.remove('dragging'));
        row.addEventListener('dragover', e => { e.preventDefault(); row.classList.add('dropover'); });
        row.addEventListener('dragleave', () => row.classList.remove('dropover'));
        row.addEventListener('drop', e => { e.preventDefault(); row.classList.remove('dropover'); const from = +e.dataTransfer.getData('text/muz-index'); opts.reorder(from, idx); });
      }
    }
    return row;
  }
  function rowExtras(s, idx) {
    const ex = [];
    if (opts.playlist) {
      ex.push('-', { label: 'Remove from this playlist', icon: 'trash', danger: true, onClick: () => opts.removeFromPlaylist(s, idx) });
      if (isMobile && opts.reorder) {
        ex.push({ label: 'Move up', icon: 'back', onClick: () => opts.reorder(idx, idx - 1) });
        ex.push({ label: 'Move down', icon: 'down', onClick: () => opts.reorder(idx, idx + 1) });
      }
    }
    return ex;
  }

  let qt;
  function onQuery() { vs.query = search.value; clearTimeout(qt); qt = setTimeout(compute, 120); }
  search.addEventListener('input', onQuery);

  function groupMenu(anchor) {
    menu([{ label: 'No grouping', checked: !vs.group, onClick: () => { vs.group = ''; compute(); } }, '-',
      ...GROUPABLE.map(f => ({ label: FIELDS[f].label, checked: vs.group === f, onClick: () => { vs.group = f; compute(); } }))], anchor);
  }
  function sortMenu(anchor) {
    const fields = ['title', 'artist', 'album', 'albumArtist', 'year', 'genre', 'mood', 'bpm', 'duration', 'track', 'plays', 'skips', 'listened', 'lastPlayed', 'added', 'rating', 'bitrate', 'codec', 'folder', 'file', 'composer'];
    const p = vs.sort && vs.sort[0];
    menu([
      { label: 'Default order', checked: !vs.sort, onClick: () => { vs.sort = opts.defaultSort || null; compute(); renderHead(); } },
      ...(p ? [{ label: p.dir > 0 ? 'Reverse (descending)' : 'Reverse (ascending)', icon: 'sort', onClick: () => { vs.sort = vs.sort.map(x => ({ ...x, dir: -x.dir })); compute(); renderHead(); } }] : []),
      '-',
      ...fields.map(f => ({
        label: FIELDS[f].label, checked: p && p.field === f,
        onClick: () => { vs.sort = [{ field: f, dir: NUMERIC.has(f) || FIELDS[f].type === 'date' || FIELDS[f].stat ? -1 : 1 }, { field: 'artist', dir: 1 }, { field: 'album', dir: 1 }, { field: 'track', dir: 1 }]; compute(); renderHead(); },
      })),
    ], anchor);
  }
  function columnsMenu(anchor) {
    const all = ['track', 'title', 'artist', 'album', 'albumArtist', 'year', 'genre', 'mood', 'duration', 'plays', 'skips', 'listened', 'rating', 'lastPlayed', 'added', 'codec', 'bitrate', 'sampleRate', 'composer', 'bpm', 'folder', 'file', 'size'];
    menu(all.map(c => ({
      label: FIELDS[c].label, checked: cols.includes(c),
      onClick: () => {
        cols = cols.includes(c) ? cols.filter(x => x !== c) : all.filter(x => cols.includes(x) || x === c);
        if (!cols.includes('title')) cols.unshift('title');
        ctx.saveSettings({ columns: cols });
        renderHead(); list.refresh();
      },
    })), anchor);
  }
  function moreMenu(anchor) {
    menu([
      { label: 'Add all to queue', icon: 'queue', onClick: () => { ctx.player.addToQueue(flat); toast(`Queued ${plural(flat.length, 'song')}`); } },
      { heading: 'Add all to playlist' }, ...playlistPicker(flat),
      '-',
      { label: `Edit info of these ${flat.length} songs…`, icon: 'edit', disabled: !flat.length, onClick: () => editSongs(flat) },
      { label: 'Save this filter as a smart playlist…', icon: 'smart', disabled: !vs.query, onClick: async () => {
        const name = await prompt('Save smart playlist', 'Name', '', 'Save');
        if (name) { await ctx.state.saveSmart({ name, q: vs.query, sort: vs.sort }); toast('Saved ' + name); }
      } },
      ...(opts.moreItems || []),
    ], anchor);
  }

  renderHead();
  compute();
  // the list follows the song that's playing — unless you've scrolled away from the one before it
  let lastCur = ctx.player.current;
  const follow = () => {
    const c = ctx.player.current, prev = lastCur;
    lastCur = c;
    if (!c || ctx.settings.followPlaying === false || !scroller.isConnected || scroller.parked) return;
    const i = items.indexOf(c);
    if (i < 0) return;
    const pi = prev ? items.indexOf(prev) : -1;
    if (pi >= 0) {
      const y = list.offset() + pi * rowH - scroller.scrollTop;
      if (y < -rowH || y > scroller.clientHeight) return;
    }
    const y = list.offset() + i * rowH - scroller.scrollTop;
    if (y < 0 || y > scroller.clientHeight - rowH) list.scrollToIndex(i);
  };
  const offFollow = ctx.player.on(w => { if (w === 'track') follow(); });
  scroller.refresh = () => { list.refresh(); };
  scroller.recompute = () => compute();
  scroller.destroy = () => { list.destroy(); offFollow && offFollow(); };
  scroller.focusSearch = () => search.focus();
  return scroller;
}
