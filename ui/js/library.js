// Library model: scanning folders, song records, fields, query filtering,
// grouping and sorting.
import * as api from './api.js';
import { parse, RangeReader } from './tags.js';

export const AUDIO_EXT = /\.(mp3|flac|ogg|oga|opus|m4a|m4b|mp4|aac|alac|wav|aif|aiff|aifc|ape|wv|wma|mka|webm|amr|ac3|3gp|mkv|m4v|mov|avi|wmv|flv|ts|mpg|mpeg|ogv)$/i;
// videos: we play their sound (Settings → Library can leave them out)
export const VIDEO_EXT = /\.(mkv|m4v|mov|avi|wmv|flv|ts|mpg|mpeg|ogv|3gp)$/i;
const BOOK_EXT = /\.(m4b|aa|aax)$/i;
const LOSSLESS = new Set(['FLAC', 'ALAC', 'WAV', 'AIFF', 'APE', 'WavPack', 'WAV (float)']);

export function norm(s) {
  return String(s || '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}
const sortName = s => String(s || '').replace(/^(the|a|an)\s+/i, '');
export const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

export function basename(p) { return p.split(/[\\/]/).pop(); }
export function dirname(p) { const i = Math.max(p.lastIndexOf('/'), p.lastIndexOf('\\')); return i > 0 ? p.slice(0, i) : ''; }
export function titleFromFile(f) {
  return f.replace(/\.[^.]+$/, '').replace(/^\s*\d{1,3}\s*[-._)\]]?\s*(?=\S)/, '').replace(/_/g, ' ').trim() || f;
}

// Fields the metadata editor can change. Edits are stored by MuZiqMD (and
// synced) as overrides on top of the file's own tags; files are not modified.
export const EDITABLE = ['title', 'artist', 'album', 'albumArtist', 'genre', 'year', 'track', 'trackTotal', 'disc', 'discTotal', 'composer', 'bpm', 'mood', 'comment', 'compilation'];
export const NUMERIC_FIELDS = new Set(['year', 'track', 'trackTotal', 'disc', 'discTotal', 'bpm']);

export function hash16(s) {
  let h1 = 0x811c9dc5, h2 = 0x1b873593;
  for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); h1 = Math.imul(h1 ^ c, 16777619); h2 = Math.imul(h2 ^ c, 2654435761); }
  return (h1 >>> 0).toString(16).padStart(8, '0') + (h2 >>> 0).toString(16).padStart(8, '0');
}

const splitList = v => v ? String(v).split(/\s*[;/,]\s*/).filter(Boolean) : [];

// Fill display fields on a stored song record.
// Identity (s.key) always comes from the file's own tags, so edits never break
// play history or sync; display fields use the edited values.
export function hydrate(s, opts = {}, overrides = null, artIndex = null) {
  const t0 = s.t || {};
  const file = basename(s.p);
  const relDir = dirname(s.p.slice(s.r.length).replace(/^[\\/]/, ''));
  const parts = relDir ? relDir.split(/[\\/]/) : [];
  const guess = opts.guess !== false;
  const artistOf = t => t.artist || t.albumArtist || (guess && parts.length >= 2 ? parts[parts.length - 2] : '') || 'Unknown artist';
  const albumOf = t => t.album || (guess && parts.length >= 1 ? parts[parts.length - 1].replace(/\s*[([]\d{4}[)\]]\s*$/, '') : '') || 'Unknown album';
  const titleOf = t => t.title || titleFromFile(file);
  const a0 = artistOf(t0);
  s.key = norm(a0.split(/\s*;\s*/)[0] || a0) + '|' + norm(titleOf(t0)) + '|' + norm(albumOf(t0));
  const ov = overrides && overrides.get(s.key);
  const t = ov ? { ...t0, ...ov.values } : t0;
  s.edited = !!(ov && Object.keys(ov.values).some(f => !(ov.auto || []).includes(f)));
  s.file = file;
  s.cover = s.cv;
  s._search = null;
  s.dir = relDir;
  s.ext = (file.match(/\.([^.]+)$/) || [, ''])[1].toLowerCase();
  s.title = titleOf(t);
  s.artist = artistOf(t);
  s.album = albumOf(t);
  s.albumArtist = t.albumArtist || (t.compilation ? 'Various artists' : s.artist);
  s.genre = t.genre || '';
  s.genres = splitList(s.genre);
  s.mood = t.mood || '';
  s.moods = splitList(s.mood);
  s.artists = s.artist.split(/\s*;\s*/).filter(Boolean);
  s.year = +t.year || (relDir.match(/[([](\d{4})[)\]]/) || [])[1] * 1 || 0;
  s.track = +t.track || (+((file.match(/^\s*(\d{1,3})\b/) || [])[1]) || 0);
  s.disc = +t.disc || 0;
  s.bpm = +t.bpm || 0;
  s.composer = t.composer || '';
  s.comment = t.comment || '';
  s.compilation = !!t.compilation;
  s.dur = t0.duration || 0;
  s.codec = t0.codec || s.ext.toUpperCase();
  s.lossless = LOSSLESS.has(s.codec);
  s.albumKey = norm(s.albumArtist) + '|' + norm(s.album);
  s.artOverride = ov && ov.art || null;
  const ah = 'art/' + hash16(s.albumKey) + '.jpg';
  s.artCache = artIndex && artIndex.has(ah) ? ah : null;
  s.podcast = !!(opts.podcastRoots && opts.podcastRoots.some(r => s.p === r || s.p.startsWith(r + '/'))) || /^podcast/i.test(s.genre);
  s.book = !s.podcast && (!!(opts.audiobookRoots && opts.audiobookRoots.some(r => s.p === r || s.p.startsWith(r + '/'))) ||
    BOOK_EXT.test(s.p) || /^(audio ?books?|hörbuch|hörspiel|spoken ?word)/i.test(s.genre));
  s.video = VIDEO_EXT.test(s.p);
  s.musicKey = t.musicKey || '';
  return s;
}

export class Library {
  constructor(state) {
    this.state = state; // EventState, for plays / ratings / favourites
    this.songs = [];
    this.byPath = new Map();
    this.byKey = new Map();
    this.roots = [];
    this.listeners = new Set();
    this.version = 0;
    this.opts = { guess: true, podcastRoots: [], audiobookRoots: [], video: true };
    this.artIndex = new Set();
    this.raw = [];
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit() { this.version++; for (const fn of this.listeners) fn(); }

  async load() {
    const data = await api.load('library.json', null);
    this.setSongs(data && data.songs || []);
  }
  async loadArtIndex() {
    try { this.artIndex = new Set(await api.get('/api/cache/list', { dir: 'art' })); } catch (e) { this.artIndex = new Set(); }
  }
  // Re-apply edits / downloaded art without re-reading files.
  rehydrate() { clearTimeout(this._rh); this._rh = setTimeout(() => this.setSongs(this.raw), 60); }
  // A playlist's songs on this device: [{key, song}] in order (song null when it isn't here). By key
  // first; otherwise by the hint saved with the playlist — same title and artist, or the same file name.
  playlistSongs(pl) {
    if (!this._hintIdx || this._hintIdx.v !== this.version) {
      const byTA = new Map(), byFile = new Map();
      for (const s of this.allSongs || []) {
        const ta = norm(s.title) + '|' + norm((s.artist || '').split(/\s*[;,&/]\s*/)[0]);
        if (!byTA.has(ta)) byTA.set(ta, s);
        const f = (s.file || '').toLowerCase();
        if (f && !byFile.has(f)) byFile.set(f, s);
      }
      this._hintIdx = { v: this.version, byTA, byFile };
    }
    const { byTA, byFile } = this._hintIdx;
    const hints = pl.hints || {};
    return (pl.items || []).map(key => {
      let song = this.byKey.get(key) || null;
      const h = !song && hints[key];
      if (h) song = byTA.get(norm(h[0]) + '|' + norm((h[1] || '').split(/\s*[;,&/]\s*/)[0])) || (h[3] && byFile.get(h[3].toLowerCase())) || null;
      return { key, song };
    });
  }

  // One song's details changed by itself (the tempo or key worked out by the analyser): update just
  // that song where it is, without rebuilding the library or the page you're on.
  refreshKey(k) { for (const s of this.allSongs || []) if (s.key === k) hydrate(s, this.opts, this.state.overrides, this.artIndex); }
  setSongs(list) {
    this.raw = list;
    const all = list.map(s => hydrate(s, this.opts, this.state.overrides, this.artIndex));
    this.allSongs = all;
    this.songs = all.filter(s => !s.podcast && !s.book);
    this.podcasts = all.filter(s => s.podcast);
    this.books = all.filter(s => s.book);
    this.byPath = new Map(all.map(s => [s.p, s]));
    this.byKey = new Map();
    for (const s of all) if (!this.byKey.has(s.key)) this.byKey.set(s.key, s);
    this.emit();
  }
  async save() {
    const songs = this.raw.map(({ p, r, s, m, a, t, cv }) => ({ p, r, s, m, a, t, cv }));
    await api.save('library.json', { version: 1, songs });
  }

  // Scan all roots; parse new or changed files. onProgress({phase, done, total, root})
  async scan(roots, onProgress = () => {}, { full = false } = {}) {
    this.roots = roots;
    const seen = new Set();
    const prev = this.byPath;
    const next = [];
    const toParse = [];
    for (const root of roots) {
      onProgress({ phase: 'listing', done: 0, total: 0, root });
      let res;
      try { res = await api.get('/api/scan', { root }); }
      catch (e) { onProgress({ phase: 'error', error: 'Could not read ' + root + ': ' + e.message }); continue; }
      const covers = pickCovers(res.images || []);
      for (const f of res.files) {
        if (!AUDIO_EXT.test(f.p) || seen.has(f.p) || (this.opts.video === false && VIDEO_EXT.test(f.p))) continue;
        seen.add(f.p);
        const old = prev.get(f.p);
        const rec = { p: f.p, r: root, s: f.s, m: f.m, a: old ? old.a : Date.now(), t: old ? old.t : null, cv: covers.get(dirname(f.p)) || undefined };
        if (!old || old.s !== f.s || old.m !== f.m || !old.t || full) toParse.push(rec);
        next.push(rec);
      }
    }
    let done = 0;
    const total = toParse.length;
    onProgress({ phase: 'reading', done, total });
    const worker = async () => {
      while (toParse.length) {
        const rec = toParse.shift();
        try { rec.t = await readTags(rec.p, rec.s); }
        catch (e) { rec.t = { _err: String(e.message || e) }; }
        // videos and formats the tag reader doesn't know: ask Android for title, artist and length
        if (api.isAndroid && (!rec.t || rec.t._err || !rec.t.duration)) {
          try { const m = await api.get('/api/meta', { path: rec.p }); if (m && m.duration) rec.t = { ...(rec.t && !rec.t._err ? rec.t : {}), ...m }; } catch (e) { /* keep what we have */ }
        }
        done++;
        if (done % 10 === 0 || done === total) onProgress({ phase: 'reading', done, total });
      }
    };
    await Promise.all(Array.from({ length: 6 }, worker));
    // First scan of an existing library: songs keep their old "added" date.
    this.setSongs(next);
    await this.save();
    onProgress({ phase: 'done', done: total, total, count: next.length, removed: [...prev.keys()].filter(p => !seen.has(p)).length });
    return next.length;
  }

  // ---- derived per-song values from listening history ----
  stat(s) { return this.state.songStat(s.key); }
}

export async function readTags(path, size, opts) {
  const r = new RangeReader((off, len) => api.getBytes('/api/read', { path, off, len }), size);
  return parse(r, opts);
}

function pickCovers(images) {
  const rank = n => {
    n = n.toLowerCase();
    if (/^(cover|folder|front)\./.test(n)) return 0;
    if (/^(album|albumart|artwork)/.test(n)) return 1;
    if (/cover|front/.test(n)) return 2;
    return 3;
  };
  const best = new Map();
  for (const p of images) {
    const d = dirname(p), r = rank(basename(p));
    if (r > 2) continue;
    const cur = best.get(d);
    if (!cur || r < cur[0]) best.set(d, [r, p]);
  }
  return new Map([...best].map(([d, v]) => [d, v[1]]));
}

// ---------------- fields ----------------
const fmtDur = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0'); };
export const formatDuration = fmtDur;
const fmtDate = t => t ? new Date(t).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '';
const month = t => t ? new Date(t).toLocaleDateString(undefined, { year: 'numeric', month: 'long' }) : 'Never';

// type: text | num | date | dur | bool
export const FIELDS = {
  title: { label: 'Title', type: 'text', get: s => s.title, sortGet: s => s.title },
  artist: { label: 'Artist', type: 'text', get: s => s.artist, sortGet: s => sortName(s.artist), group: s => s.artists },
  album: { label: 'Album', type: 'text', get: s => s.album, group: s => [s.album] },
  albumArtist: { label: 'Album artist', type: 'text', get: s => s.albumArtist, sortGet: s => sortName(s.albumArtist) },
  genre: { label: 'Genre', type: 'text', get: s => s.genre, group: s => s.genres.length ? s.genres : ['No genre'] },
  year: { label: 'Year', type: 'num', get: s => s.year || '', num: s => s.year, group: s => [s.year ? String(s.year) : 'Unknown year'] },
  decade: { label: 'Decade', type: 'text', get: s => s.year ? Math.floor(s.year / 10) * 10 + 's' : '', group: s => [s.year ? Math.floor(s.year / 10) * 10 + 's' : 'Unknown decade'] },
  track: { label: '#', type: 'num', get: s => s.track || '', num: s => (s.disc || 0) * 1000 + (s.track || 0) },
  disc: { label: 'Disc', type: 'num', get: s => s.disc || '', num: s => s.disc },
  duration: { label: 'Length', type: 'dur', get: s => fmtDur(s.dur), num: s => s.dur },
  composer: { label: 'Composer', type: 'text', get: s => s.composer },
  mood: { label: 'Mood', type: 'text', get: s => s.mood, group: s => s.moods.length ? s.moods : ['No mood'] },
  comment: { label: 'Comment', type: 'text', get: s => s.comment },
  codec: { label: 'Format', type: 'text', get: s => s.codec, group: s => [s.codec] },
  bitrate: { label: 'Bitrate', type: 'num', get: s => s.t && s.t.bitrate ? s.t.bitrate + ' kbps' : '', num: s => (s.t && s.t.bitrate) || 0 },
  sampleRate: { label: 'Sample rate', type: 'num', get: s => s.t && s.t.sampleRate ? (s.t.sampleRate / 1000) + ' kHz' : '', num: s => (s.t && s.t.sampleRate) || 0 },
  bpm: { label: 'BPM', type: 'num', get: s => s.bpm || '', num: s => s.bpm },
  musicKey: { label: 'Key', type: 'text', get: s => s.musicKey || '' },
  folder: { label: 'Folder', type: 'text', get: s => s.dir, group: s => [s.dir || '(top level)'] },
  file: { label: 'File name', type: 'text', get: s => s.file },
  path: { label: 'Path', type: 'text', get: s => s.p },
  size: { label: 'Size', type: 'num', get: s => (s.s / 1048576).toFixed(1) + ' MB', num: s => s.s },
  plays: { label: 'Plays', type: 'num', stat: true, get: (s, L) => L.stat(s).plays || '', num: (s, L) => L.stat(s).plays },
  skips: { label: 'Skips', type: 'num', stat: true, get: (s, L) => L.stat(s).skips || '', num: (s, L) => L.stat(s).skips },
  listened: { label: 'Time listened', type: 'dur', stat: true, get: (s, L) => L.stat(s).secs ? fmtDur(L.stat(s).secs) : '', num: (s, L) => L.stat(s).secs },
  lastPlayed: { label: 'Last played', type: 'date', stat: true, get: (s, L) => fmtDate(L.stat(s).last), num: (s, L) => L.stat(s).last, group: (s, L) => [month(L.stat(s).last)] },
  firstPlayed: { label: 'First played', type: 'date', stat: true, get: (s, L) => fmtDate(L.stat(s).first), num: (s, L) => L.stat(s).first },
  added: { label: 'Date added', type: 'date', get: s => fmtDate(s.a), num: s => s.a, group: s => [month(s.a)] },
  modified: { label: 'Modified', type: 'date', get: s => fmtDate(s.m), num: s => s.m },
  rating: { label: 'Rating', type: 'num', stat: true, get: (s, L) => starsText(L.stat(s).rating), num: (s, L) => L.stat(s).rating, group: (s, L) => [L.stat(s).rating ? starsText(L.stat(s).rating) : 'Unrated'] },
  fav: { label: 'Favourite', type: 'bool', stat: true, get: (s, L) => L.stat(s).fav ? '♥' : '', num: (s, L) => L.stat(s).fav ? 1 : 0 },
};
// 3.5 → "★★★½"
export function starsText(r) { r = r || 0; return '★'.repeat(Math.floor(r)) + (r - Math.floor(r) >= 0.5 ? '½' : ''); }

export const GROUPABLE = ['artist', 'albumArtist', 'album', 'genre', 'mood', 'year', 'decade', 'folder', 'codec', 'composer', 'rating', 'added', 'lastPlayed'];
FIELDS.composer.group = s => [s.composer || 'No composer'];
FIELDS.albumArtist.group = s => [s.albumArtist];

const ALIAS = {
  t: 'title', title: 'title', a: 'artist', artist: 'artist', al: 'album', album: 'album', aa: 'albumArtist',
  albumartist: 'albumArtist', g: 'genre', genre: 'genre', y: 'year', year: 'year', decade: 'decade',
  track: 'track', disc: 'disc', dur: 'duration', duration: 'duration', length: 'duration', len: 'duration',
  c: 'composer', composer: 'composer', fmt: 'codec', format: 'codec', codec: 'codec', ext: 'ext', br: 'bitrate', bitrate: 'bitrate',
  bpm: 'bpm', f: 'folder', folder: 'folder', dir: 'folder', file: 'file', path: 'path', p: 'plays', plays: 'plays',
  skips: 'skips', listened: 'listened', lp: 'lastPlayed', lastplayed: 'lastPlayed', played: 'lastPlayed', fp: 'firstPlayed',
  firstplayed: 'firstPlayed', added: 'added', modified: 'modified', r: 'rating', rating: 'rating', stars: 'rating',
  is: 'is', has: 'has', samplerate: 'sampleRate', sr: 'sampleRate', mood: 'mood', mo: 'mood', comment: 'comment',
};

// ---------------- query language ----------------
// Examples: artist:radiohead year:1995-2000 -genre:live plays:>5 added:<30d is:fav has:lyrics "exact phrase"
export function parseQuery(q) {
  const terms = [];
  const re = /(-)?(?:([A-Za-z]+):)?("[^"]*"?|\S+)/g;
  let m;
  while ((m = re.exec(q || ''))) {
    const neg = !!m[1];
    let field = m[2] ? ALIAS[m[2].toLowerCase()] : null;
    let value = m[3];
    if (m[2] && !field) { value = m[2] + ':' + value; field = null; }
    if (value.startsWith('"')) value = value.replace(/^"|"$/g, '');
    if (!value) continue;
    terms.push({ neg, field, value });
  }
  return terms;
}

function parseRelDate(v) {
  const m = v.match(/^(\d+(?:\.\d+)?)\s*(h|d|w|m|mo|y)$/i);
  if (!m) return null;
  const n = +m[1], u = m[2].toLowerCase();
  const ms = { h: 3600e3, d: 864e5, w: 6048e5, m: 2592e6, mo: 2592e6, y: 31536e6 }[u];
  return n * ms;
}
function parseDurVal(v) { const p = v.split(':').map(Number); return p.length === 2 ? p[0] * 60 + p[1] : p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : +v; }
function dateRange(v) {
  const m = v.match(/^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$/);
  if (!m) return null;
  const y = +m[1], mo = m[2] ? +m[2] - 1 : null, d = m[3] ? +m[3] : null;
  const start = new Date(y, mo ?? 0, d ?? 1).getTime();
  const end = d != null ? new Date(y, mo, d + 1).getTime() : mo != null ? new Date(y, mo + 1, 1).getTime() : new Date(y + 1, 0, 1).getTime();
  return [start, end];
}

function makeTest(term, L) {
  const { field, value } = term;
  if (!field) {
    const n = norm(value);
    return s => (s._search || (s._search = norm([s.title, s.artist, s.album, s.albumArtist, s.genre, s.mood, s.dir, s.file, s.composer].join(' ')))).includes(n);
  }
  if (field === 'is' || field === 'has') {
    const v = value.toLowerCase();
    const checks = {
      fav: s => L.stat(s).fav, favourite: s => L.stat(s).fav, favorite: s => L.stat(s).fav, loved: s => L.stat(s).fav,
      played: s => L.stat(s).plays > 0, unplayed: s => !L.stat(s).plays, rated: s => L.stat(s).rating > 0,
      compilation: s => !!(s.t && s.t.compilation), lossless: s => s.lossless, lossy: s => !s.lossless,
      lyrics: s => !!(s.t && s.t.hasLyrics), art: s => !!((s.t && s.t.pic) || s.cv || s.artCache || s.artOverride), cover: s => !!((s.t && s.t.pic) || s.cv || s.artCache || s.artOverride),
      mood: s => s.moods.length > 0, edited: s => s.edited, podcast: s => s.podcast,
      tags: s => !!(s.t && s.t.title), skipped: s => L.stat(s).skips > 0,
    };
    return checks[v] || (() => false);
  }
  if (field === 'ext') { const vs = value.toLowerCase().split(/[|,]/); return s => vs.includes(s.ext); }
  const F = FIELDS[field];
  if (F.type === 'text') {
    const alts = value.split('|').map(v => v.trim()).filter(Boolean);
    const tests = alts.map(a => {
      if (a.startsWith('=')) { const n = norm(a.slice(1)); return x => norm(x) === n; }
      if (a.startsWith('^')) { const n = norm(a.slice(1)); return x => norm(x).startsWith(n); }
      const n = norm(a); return x => norm(x).includes(n);
    });
    return s => { const x = F.get(s, L); return tests.some(t => t(x)); };
  }
  // numeric, duration, date, bool
  const num = s => F.num(s, L) || 0;
  let m = value.match(/^(>=|<=|>|<|=)?(.+)$/);
  let op = m[1] || '=', v = m[2];
  if (F.type === 'date') {
    const rel = parseRelDate(v);
    if (rel != null) {
      // added:<30d -> within the last 30 days; added:>1y -> more than a year ago
      const cutoff = Date.now() - rel;
      if (op === '<' || op === '<=' || op === '=') return s => num(s) >= cutoff;
      return s => num(s) > 0 && num(s) < cutoff;
    }
    const r = dateRange(v);
    if (!r) return () => false;
    if (op === '>') return s => num(s) >= r[1];
    if (op === '>=') return s => num(s) >= r[0];
    if (op === '<') return s => num(s) > 0 && num(s) < r[0];
    if (op === '<=') return s => num(s) > 0 && num(s) < r[1];
    return s => num(s) >= r[0] && num(s) < r[1];
  }
  const conv = F.type === 'dur' ? parseDurVal : (x => parseFloat(x));
  const range = v.match(/^([\d.:]+)\s*(?:-|\.\.)\s*([\d.:]+)$/);
  if (range && op === '=') { const a = conv(range[1]), b = conv(range[2]); return s => num(s) >= a && num(s) <= b; }
  const x = conv(v);
  if (Number.isNaN(x)) return () => false;
  return { '>': s => num(s) > x, '<': s => num(s) < x, '>=': s => num(s) >= x, '<=': s => num(s) <= x, '=': s => num(s) === x }[op];
}

export function filterSongs(songs, query, L) {
  const terms = parseQuery(query);
  if (!terms.length) return songs;
  const tests = terms.map(t => { const f = makeTest(t, L); return t.neg ? s => !f(s) : f; });
  return songs.filter(s => tests.every(t => t(s)));
}

// The last sort of each list is kept until the library or the history changes, so going back to a
// page doesn't sort thousands of songs again.
const sorted = new WeakMap();
export function sortSongs(songs, specs, L) {
  // specs: [{field, dir: 1|-1}]
  const sig = JSON.stringify(specs) + '|' + (L ? L.version + '.' + ((L.state && L.state.ver) || 0) : '');
  const hit = sorted.get(songs);
  if (hit && hit.sig === sig) return hit.out;
  const out = sortUncached(songs, specs, L);
  sorted.set(songs, { sig, out });
  return out;
}
function sortUncached(songs, specs, L) {
  const keyed = songs.map(s => ({ s, k: specs.map(sp => {
    const F = FIELDS[sp.field] || FIELDS.title;
    if (F.num) return F.num(s, L) || 0;
    return (F.sortGet || F.get)(s, L) || '';
  }) }));
  keyed.sort((a, b) => {
    for (let i = 0; i < specs.length; i++) {
      const x = a.k[i], y = b.k[i];
      const c = typeof x === 'number' && typeof y === 'number' ? x - y : collator.compare(String(x), String(y));
      if (c) return c * (specs[i].dir || 1);
    }
    return 0;
  });
  return keyed.map(o => o.s);
}

export function groupSongs(songs, field, L) {
  const F = FIELDS[field];
  const groups = new Map();
  for (const s of songs) {
    const keys = F.group ? F.group(s, L) : [String(F.get(s, L) || '—')];
    for (const k of keys) {
      const id = field === 'album' ? s.albumKey : norm(k) || k;
      let g = groups.get(id);
      if (!g) groups.set(id, g = { id, label: k, songs: [], sub: field === 'album' ? s.albumArtist : '' });
      g.songs.push(s);
    }
  }
  return [...groups.values()];
}
