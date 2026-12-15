// Listening statistics, computed from play events (from every synced device).
import { norm } from './library.js';
import { insights } from './insights.js';

export const RANGES = [
  ['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['90d', 'Last 3 months'],
  ['365d', 'Last 12 months'], ['year', 'This year'], ['all', 'All time'], ['custom', 'Custom…'],
];
export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

// Monthly prices for a single-person plan, checked December 2026. Editable in Settings.
export const SERVICES = {
  GBP: { spotify: ['Spotify Premium', 12.99], apple: ['Apple Music', 11.99], youtube: ['YouTube Music Premium', 10.99], amazon: ['Amazon Music Unlimited', 12.99], tidal: ['Tidal', 10.99] },
  USD: { spotify: ['Spotify Premium', 12.99], apple: ['Apple Music', 11.99], youtube: ['YouTube Music Premium', 11.99], amazon: ['Amazon Music Unlimited', 12.99], tidal: ['Tidal', 12.99] },
};

// (start, end) of a time frame in ms; a custom one runs from the start of `from` to the end of `to`
// (dates as YYYY-MM-DD, local time)
const dayMs = (iso, end) => { const [y, m, d] = iso.split('-').map(Number); return new Date(y, m - 1, d + (end ? 1 : 0)).getTime(); };
export function rangeBounds(range, from, to) {
  if (range === 'custom' && /^\d{4}-\d{2}-\d{2}$/.test(from || '') && /^\d{4}-\d{2}-\d{2}$/.test(to || '')) {
    const [a, b] = from <= to ? [from, to] : [to, from];
    return [dayMs(a), dayMs(b, true)];
  }
  return [rangeStart(range), Infinity];
}
export function customLabel(from, to) {
  if (!from || !to) return 'Custom…';
  const [a, b] = from <= to ? [from, to] : [to, from];
  const A = new Date(dayMs(a)), B = new Date(dayMs(b));
  const same = A.getFullYear() === B.getFullYear();
  if (a === b) return B.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  return A.toLocaleDateString(undefined, same ? { day: 'numeric', month: 'short' } : { day: 'numeric', month: 'short', year: 'numeric' }) + ' – ' +
    B.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

function rangeStart(range, now = Date.now()) {
  if (range === 'all' || range === 'custom') return 0;
  if (range === 'year') return new Date(new Date(now).getFullYear(), 0, 1).getTime();
  const d = parseInt(range, 10);
  return now - d * 864e5;
}

const dayKey = t => { const d = new Date(t); return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate(); };
const monthKey = t => { const d = new Date(t); return d.getFullYear() * 100 + d.getMonth() + 1; };

// What you listen to, kept apart: each has its own totals and its own "top" lists.
export const KINDS = [['music', 'Music'], ['podcasts', 'Podcasts'], ['books', 'Audiobooks']];
export const TOPS = {
  music: [['songs', 'Songs'], ['artists', 'Artists'], ['albums', 'Albums'], ['genres', 'Genres'], ['moods', 'Moods'], ['decades', 'Decades']],
  podcasts: [['shows', 'Shows'], ['hosts', 'Hosts'], ['episodes', 'Episodes']],
  books: [['books', 'Books'], ['authors', 'Authors'], ['genres', 'Genres'], ['chapters', 'Chapters']],
};
const GENERIC_GENRES = /^(podcasts?|audio ?books?|spoken( word)?|speech)$/i;
export function kindOf(e, library) {
  const s = library && library.byKey.get(e.k);
  if (s) return s.podcast ? 'podcasts' : s.book ? 'books' : 'music';
  const m = e.m || {};
  return m.pod ? 'podcasts' : m.book ? 'books' : 'music';
}

export function computeStats(state, library, { range = 'all', device = 'all', metric = 'plays', kind = 'music', from = null, to = null } = {}) {
  const [start, end] = rangeBounds(range, from, to);
  const mine = state.plays.filter(e => (device === 'all' || e.dev === device) && kindOf(e, library) === kind);
  const evs = mine.filter(e => e.ts >= start && e.ts < end);
  const full = evs.filter(e => e.full);
  const weight = e => metric === 'time' ? (e.d || 0) / 60 : (e.full ? 1 : 0);

  const metaFor = e => {
    const s = library.byKey.get(e.k);
    const m = e.m || {};
    if (s) return { title: s.title, artist: s.artist, album: s.album, albumArtist: s.albumArtist, genres: s.genres, moods: s.moods, year: s.year, song: s, host: s.host || m.ho || s.artist };
    return { title: m.ti || '?', artist: m.ar || 'Unknown artist', album: m.al || 'Unknown album', albumArtist: m.aa || m.ar || '', genres: m.ge ? m.ge.split(/\s*[;/,]\s*/) : [], moods: m.mo ? m.mo.split(/\s*[;/,]\s*/) : [], year: m.yr || 0, song: null, host: m.ho || m.ar || '' };
  };

  const bump = (map, id, label, sub, e, extra) => {
    let o = map.get(id);
    if (!o) map.set(id, o = { id, label, sub, plays: 0, secs: 0, ...extra });
    if (e.full) o.plays++;
    o.secs += e.d || 0;
  };
  const songs = new Map(), artists = new Map(), albums = new Map(), genres = new Map(), moods = new Map(), decades = new Map(), devices = new Map();
  // podcasts: episodes / shows / hosts; audiobooks: chapters / books / authors (the totals count those)
  const extra = {};
  if (kind === 'podcasts') { extra.episodes = songs; extra.shows = albums; extra.hosts = artists; }
  if (kind === 'books') { extra.chapters = songs; extra.books = albums; extra.authors = artists; }
  const hours = new Array(24).fill(0), weekdays = new Array(7).fill(0);
  const heat = Array.from({ length: 7 }, () => new Array(24).fill(0));
  const months = new Map(), days = new Set(), playDays = new Set();
  let secs = 0, skips = 0;

  for (const e of evs) {
    const m = metaFor(e);
    const d = new Date(e.ts);
    const wd = (d.getDay() + 6) % 7, h = d.getHours();
    const w = weight(e);
    hours[h] += w; weekdays[wd] += w; heat[wd][h] += w;
    secs += e.d || 0;
    if (!e.full) skips++;
    days.add(dayKey(e.ts));
    if (e.full) playDays.add(dayKey(e.ts));
    const mk = monthKey(e.ts);
    const mo = months.get(mk) || { key: mk, plays: 0, secs: 0 };
    if (e.full) mo.plays++; mo.secs += e.d || 0; months.set(mk, mo);
    if (kind === 'music') {
      bump(songs, e.k, m.title, m.artist, e, { song: m.song, album: m.album });
      for (const a of m.artist.split(/\s*;\s*/)) bump(artists, norm(a), a, '', e);
      bump(albums, norm(m.albumArtist) + '|' + norm(m.album), m.album, m.albumArtist, e, { song: m.song });
      for (const g of (m.genres.length ? m.genres : ['No genre'])) bump(genres, norm(g), g, '', e);
      for (const g of m.moods) bump(moods, norm(g), g, '', e);
      if (m.year) bump(decades, String(Math.floor(m.year / 10) * 10), Math.floor(m.year / 10) * 10 + 's', '', e);
    } else if (kind === 'podcasts') {
      // a show is its feed (the "album"); its host the feed's author, or the file's artist
      bump(songs, e.k, m.title, m.album, e, { song: m.song });
      bump(albums, norm(m.album), m.album, '', e, { song: m.song });
      const host = m.host || m.artist;
      if (norm(host) !== norm(m.album)) for (const a of host.split(/\s*[;&]\s*|\s+and\s+/)) if (a) bump(artists, norm(a), a, '', e);
    } else {
      // a book is its album; its author the artist (or the album artist)
      const author = m.albumArtist || m.artist;
      bump(songs, e.k, m.title, m.album, e, { song: m.song });
      bump(albums, norm(author) + '|' + norm(m.album), m.album, author, e, { song: m.song });
      for (const a of author.split(/\s*;\s*/)) if (a) bump(artists, norm(a), a, '', e);
      for (const g of m.genres) if (!GENERIC_GENRES.test(g)) bump(genres, norm(g), g, '', e);
    }
    bump(devices, e.dev, state.devices[e.dev] || e.dev.slice(0, 6), '', e);
  }
  const top = (map, n = 50) => [...map.values()]
    .sort((a, b) => metric === 'time' ? b.secs - a.secs : (b.plays - a.plays || b.secs - a.secs)).slice(0, n);

  const peak = arr => arr.reduce((best, v, i) => (v > arr[best] ? i : best), 0);
  const sum = arr => arr.reduce((a, b) => a + b, 0);

  // Streaks (days in a row with at least one full play), over all time.
  const allDays = new Set(mine.filter(e => e.full).map(e => dayKey(e.ts)));
  const sortedDays = [...allDays].map(k => new Date(Math.floor(k / 10000), Math.floor(k / 100) % 100 - 1, k % 100).getTime()).sort((a, b) => a - b);
  let longest = 0, run = 0, prev = null;
  for (const t of sortedDays) {
    run = prev !== null && Math.round((t - prev) / 864e5) === 1 ? run + 1 : 1;
    longest = Math.max(longest, run); prev = t;
  }
  let current = 0;
  {
    const today = new Date(); today.setHours(0, 0, 0, 0);
    let t = today.getTime();
    if (!allDays.has(dayKey(t))) t -= 864e5; // a streak is alive until today ends
    while (allDays.has(dayKey(t))) { current++; t -= 864e5; }
  }

  const spanDays = full.length ? Math.max(1, Math.ceil((Math.min(Date.now(), end) - (range === 'all' ? Math.min(...full.map(e => e.ts)) : start)) / 864e5)) : 0;
  return {
    metric, minutes: secs / 60,
    insights: insights(library, evs, mine, start, end, kind),
    totals: {
      plays: full.length, secs, skips, songs: songs.size, artists: artists.size, albums: albums.size,
      activeDays: playDays.size, perDay: spanDays ? full.length / spanDays : 0,
      first: evs.length ? Math.min(...evs.map(e => e.ts)) : 0,
    },
    kind, tops: TOPS[kind],
    top: Object.fromEntries(TOPS[kind].map(([k]) => [k, top(({ songs, artists, albums, genres, moods, decades, ...extra })[k])])),
    hours, weekdays, heat, peakHour: sum(hours) ? peak(hours) : -1, peakDay: sum(weekdays) ? peak(weekdays) : -1,
    months: [...months.values()].sort((a, b) => a.key - b.key),
    devices: top(devices), streak: { longest, current },
  };
}

// Money saved by listening to your own files instead of paying for streaming.
// Counts each calendar month in which you listened at least once.
export function moneySaved(state, { price = 12.99, device = 'all', library = null } = {}) {
  const evs = state.plays.filter(e => e.full && (device === 'all' || e.dev === device) && kindOf(e, library) === 'music');
  if (!evs.length) return { months: 0, saved: 0, perPlay: 0, since: 0, sinceSaved: 0 };
  const months = new Set(evs.map(e => monthKey(e.ts)));
  const first = Math.min(...evs.map(e => e.ts));
  const f = new Date(first), n = new Date();
  const monthsSince = (n.getFullYear() * 12 + n.getMonth()) - (f.getFullYear() * 12 + f.getMonth()) + 1;
  return {
    months: months.size, saved: months.size * price, perPlay: (months.size * price) / evs.length,
    since: first, sinceMonths: monthsSince, sinceSaved: monthsSince * price,
  };
}

export function monthLabel(key) {
  return new Date(Math.floor(key / 100), (key % 100) - 1, 1).toLocaleDateString(undefined, { month: 'short', year: '2-digit' });
}
