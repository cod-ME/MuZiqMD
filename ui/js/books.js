// Audiobooks: books in your library (folders marked as audiobooks in Settings, .m4b files, or the
// genre "Audiobook"), with where you stopped. Continue picks up at that chapter and second;
// chapters always play in order.
import { h, icon, btn, fmtTime, plural } from './ui.js';
import { ctx } from './ctx.js';
import { songList, thumb } from './songlist.js';
import { cover, hero } from './views.js';
import { nearEnd } from './player.js';

export function books() {
  const m = new Map();
  for (const s of ctx.lib.books || []) {
    if (!m.has(s.albumKey)) m.set(s.albumKey, []);
    m.get(s.albumKey).push(s);
  }
  for (const ch of m.values()) ch.sort((a, b) => (a.disc - b.disc) || (a.track - b.track) || a.file.localeCompare(b.file));
  return m;
}

export function progress(chapters) {
  const st = ctx.state;
  const total = chapters.reduce((a, s) => a + (s.dur || 0), 0) || 1;
  let latest = -1, ts = -1;
  chapters.forEach((s, i) => { const p = st.positions.get(s.key); if (p && (p.ts || 0) > ts) { latest = i; ts = p.ts || 0; } });
  if (latest < 0) return { ch: chapters[0], t: 0, frac: 0, i: 0 };
  const s = chapters[latest];
  const t = (st.positions.get(s.key) || {}).t || 0;
  const done = (st.done.get(s.key) || {}).v;
  if (done || (s.dur && t > s.dur - nearEnd(s.dur))) {
    const heard = chapters.slice(0, latest + 1).reduce((a, c) => a + (c.dur || 0), 0);
    if (latest + 1 < chapters.length) return { ch: chapters[latest + 1], t: 0, frac: Math.min(1, heard / total), i: latest + 1 };
    return { ch: s, t: 0, frac: 1, i: latest };
  }
  const heard = chapters.slice(0, latest).reduce((a, c) => a + (c.dur || 0), 0) + t;
  return { ch: s, t, frac: Math.min(1, heard / total), i: latest };
}

export function playBook(chapters, fromStart = false) {
  const pr = progress(chapters);
  const i = fromStart ? 0 : pr.i;
  ctx.player.playList(chapters, i, { shuffle: false, label: 'Audiobook: ' + (chapters[0].album || '') });
}

export function booksView() {
  const page = h('div.scroller.pods', h('div.page-head', h('h1.page-title', 'Audiobooks')));
  const bk = books();
  if (!bk.size) {
    page.append(h('div.empty-big', h('h2', 'No audiobooks yet'),
      h('p.muted', 'Mark a folder as audiobooks in Settings → Library, or give files the genre “Audiobook”. .m4b files are picked up by themselves.'),
      h('a.btn.big', { href: '#/settings/library' }, icon('book'), h('span', 'Mark a folder as audiobooks'))));
    return page;
  }
  const rows = [...bk.entries()].map(([k, ch]) => ({ k, ch, pr: progress(ch) }));
  const going = rows.filter(r => r.pr.frac > 0 && r.pr.frac < 1)
    .sort((a, b) => Math.max(...b.ch.map(s => (ctx.state.positions.get(s.key) || {}).ts || 0)) - Math.max(...a.ch.map(s => (ctx.state.positions.get(s.key) || {}).ts || 0)));
  if (going.length) {
    page.append(h('h2.section-title', 'Continue listening'));
    for (const r of going) {
      page.append(h('div.book-row',
        h('a', { href: '#/book/' + encodeURIComponent(r.k) }, thumb(r.ch[0], 64)),
        h('div.book-text', h('div.book-title', r.ch[0].album), h('div.muted.small', `${r.ch[0].albumArtist || r.ch[0].artist} · chapter ${r.pr.i + 1} of ${r.ch.length} · ${fmtTime(r.pr.t)} in`),
          h('div.book-bar', h('i', { style: { width: (r.pr.frac * 100) + '%' } }))),
        h('button.btn', { type: 'button', onclick: () => playBook(r.ch) }, icon('play'), h('span', 'Continue'))));
    }
  }
  page.append(h('h2.section-title', 'All books'));
  const grid = h('div.grid');
  for (const r of rows.sort((a, b) => (a.ch[0].album || '').localeCompare(b.ch[0].album || ''))) {
    const art = cover(r.ch.slice(0, 1), 0);
    if (r.pr.frac >= 1) art.append(h('span.cover-tick', { role: 'img', 'aria-label': 'Finished', title: 'Finished' }, icon('check')));   // a finished book
    grid.append(h('a.card', { href: '#/book/' + encodeURIComponent(r.k) }, art,
      h('div.card-title', r.ch[0].album), h('div.card-sub', (r.ch[0].albumArtist || r.ch[0].artist) + ' · ' + (r.pr.frac >= 1 ? 'finished' : r.pr.frac ? Math.round(r.pr.frac * 100) + '%' : 'new'))));
  }
  page.append(grid);
  return page;
}

export function bookView(key) {
  const pick = () => books().get(key) || [];
  const ch = pick();
  if (!ch.length) return h('div.scroller', h('div.empty-inline', 'This book isn’t in your library.'));
  const pr = progress(ch);
  const secs = ch.reduce((a, s) => a + (s.dur || 0), 0);
  const top = hero({
    art: cover(ch.slice(0, 1), 0, 'hero-art'), kicker: 'Audiobook', title: ch[0].album, songs: ch, label: ch[0].album,
    actions: [h('button.btn', { type: 'button', onclick: () => playBook(pick()) }, icon('play'), h('span', pr.frac > 0 ? 'Continue' : 'Start listening')),
      h('button.btn.ghost', { type: 'button', onclick: () => playBook(pick(), true) }, h('span', 'Start over'))],
    lines: [ch[0].albumArtist || ch[0].artist, `${plural(ch.length, 'chapter')} · ${secs >= 3600 ? (secs / 3600).toFixed(1) + ' h' : fmtTime(secs)} · ${Math.round(pr.frac * 100)}% done`],
  });
  return songList({ heroPlay: true, key: 'book/' + key, title: ch[0].album, label: 'Audiobook', hero: top, songs: pick,
    defaultSort: [{ field: 'disc', dir: 1 }, { field: 'track', dir: 1 }, { field: 'file', dir: 1 }], groupable: false });
}
