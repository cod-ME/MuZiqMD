// Lyrics: embedded tags -> .lrc file next to the song -> LRCLIB -> Musixmatch
// (official API, needs your key) -> AZLyrics (page scrape, best effort).
// Results are cached in the config folder (lyrics/<hash>.json).
import * as api from './api.js';
import { readTags, dirname } from './library.js';

export const PROVIDERS = {
  embedded: 'Embedded in the file',
  lrc: '.lrc file next to the song',
  lrclib: 'LRCLIB (free, time-synced)',
  musixmatch: 'Musixmatch (needs an API key)',
  azlyrics: 'AZLyrics',
};
export const DEFAULT_ORDER = ['embedded', 'lrc', 'lrclib', 'musixmatch', 'azlyrics'];

function hash(s) {
  let h1 = 0x811c9dc5, h2 = 0x1b873593;
  for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); h1 = Math.imul(h1 ^ c, 16777619); h2 = Math.imul(h2 ^ c, 2654435761); }
  return (h1 >>> 0).toString(16).padStart(8, '0') + (h2 >>> 0).toString(16).padStart(8, '0');
}
const cacheName = song => 'lyrics/' + hash(song.key) + '.json';

export function parseLRC(text) {
  if (!text) return null;
  let offset = 0;
  const lines = [];
  for (const raw of text.split(/\r?\n/)) {
    const off = raw.match(/^\[offset:\s*([+-]?\d+)\]/i);
    if (off) { offset = +off[1] / 1000; continue; }
    const stamps = [...raw.matchAll(/\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]/g)];
    if (!stamps.length) continue;
    const content = raw.replace(/\[[^\]]*\]/g, '').trim();
    for (const m of stamps) lines.push({ t: (+m[1]) * 60 + parseFloat(m[2].replace(':', '.')) - offset, text: content });
  }
  lines.sort((a, b) => a.t - b.t);
  return lines.length ? lines : null;
}

const plainFromLRC = lines => lines.map(l => l.text).join('\n');

async function fromEmbedded(song) {
  const t = await readTags(song.p, song.s, { lyrics: true });
  if (t.synced) return { synced: t.synced, plain: t.lyrics || plainFromLRC(parseLRC(t.synced) || []) };
  if (t.lyrics) {
    if (/^\s*\[\d+:\d+/.test(t.lyrics)) return { synced: t.lyrics, plain: plainFromLRC(parseLRC(t.lyrics) || []) };
    return { plain: t.lyrics };
  }
  return null;
}

async function fromLrcFile(song) {
  const base = song.p.replace(/\.[^.\\/]+$/, '');
  for (const p of [base + '.lrc', base + '.LRC', base + '.txt']) {
    try {
      const buf = await api.getBytes('/api/read', { path: p, off: 0, len: 0, opt: 1 });
      const text = new TextDecoder('utf-8').decode(buf);
      if (p.toLowerCase().endsWith('.lrc')) return { synced: text, plain: plainFromLRC(parseLRC(text) || []) };
      return { plain: text };
    } catch (e) { /* not there */ }
  }
  return null;
}

async function fetchText(url, headers) {
  const r = await api.net({ url, method: 'GET', headers: headers || {} });
  if (r.status === 0) throw new Error(r.error || 'no connection');
  if (r.status === 404) return null;
  if (r.status >= 400) throw new Error('HTTP ' + r.status);
  return r.body;
}

async function fromLrclib(song) {
  const q = new URLSearchParams({ artist_name: song.artist, track_name: song.title, album_name: song.album });
  if (song.dur) q.set('duration', Math.round(song.dur));
  let body = await fetchText('https://lrclib.net/api/get?' + q, { 'User-Agent': 'MuZiqMD music player (https://github.com/)' });
  let hit = body ? JSON.parse(body) : null;
  if (!hit || (!hit.plainLyrics && !hit.syncedLyrics)) {
    const s = await fetchText('https://lrclib.net/api/search?' + new URLSearchParams({ track_name: song.title, artist_name: song.artist }));
    const list = s ? JSON.parse(s) : [];
    list.sort((a, b) => Math.abs((a.duration || 0) - song.dur) - Math.abs((b.duration || 0) - song.dur));
    hit = list.find(x => x.syncedLyrics || x.plainLyrics);
  }
  if (!hit) return null;
  if (hit.instrumental) return { plain: '(Instrumental)' };
  return { synced: hit.syncedLyrics || undefined, plain: hit.plainLyrics || (hit.syncedLyrics ? plainFromLRC(parseLRC(hit.syncedLyrics)) : '') };
}

async function fromMusixmatch(song, settings) {
  const key = settings.musixmatchKey;
  if (!key) return null;
  const q = new URLSearchParams({ q_track: song.title, q_artist: song.artist, apikey: key, format: 'json' });
  const body = await fetchText('https://api.musixmatch.com/ws/1.1/matcher.lyrics.get?' + q);
  if (!body) return null;
  const j = JSON.parse(body);
  const text = j && j.message && j.message.body && j.message.body.lyrics && j.message.body.lyrics.lyrics_body;
  if (!text) return null;
  return { plain: text.replace(/\*{3,}[\s\S]*$/, '').replace(/\(\d+\)\s*$/, '').trim(), partial: /NOT for Commercial use/i.test(text) };
}

const azSlug = s => String(s).toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]/g, '');
function decodeEntities(s) {
  const map = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
  return s.replace(/&(#x?[0-9a-f]+|\w+);/gi, (m, e) => e[0] === '#' ? String.fromCodePoint(e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : +e.slice(1)) : (map[e.toLowerCase()] ?? m));
}
async function fromAzlyrics(song) {
  const artist = azSlug(song.artist.split(/\s*;\s*/)[0].replace(/^the\s+/i, ''));
  const title = azSlug(song.title.replace(/\s*[([][^)\]]*(remaster|live|version|edit|mix)[^)\]]*[)\]]/ig, ''));
  if (!artist || !title) return null;
  const html = await fetchText(`https://www.azlyrics.com/lyrics/${artist}/${title}.html`, { 'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64)' });
  if (!html) return null;
  const marker = html.indexOf('<!-- Usage of azlyrics.com content');
  if (marker < 0) return null;
  const start = html.indexOf('-->', marker) + 3;
  const end = html.indexOf('</div>', start);
  const text = decodeEntities(html.slice(start, end).replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '')).trim();
  return text ? { plain: text } : null;
}

const FETCH = { embedded: fromEmbedded, lrc: fromLrcFile, lrclib: fromLrclib, musixmatch: fromMusixmatch, azlyrics: fromAzlyrics };

// The source you chose for a song ("Lyrics from" in its menu): tried first for that song from then on.
export function pickedSource(settings, song) {
  const p = song && (settings.lyricsPick || {})[song.key];
  return p && PROVIDERS[p] ? p : null;
}
export async function setPickedSource(ctx, song, src) {
  const picks = Object.assign({}, ctx.settings.lyricsPick || {});
  delete picks[song.key];
  if (src) picks[song.key] = src;
  const keys = Object.keys(picks);
  for (const k of keys.slice(0, Math.max(0, keys.length - 5000))) delete picks[k];   // keep the most recent choices
  await ctx.saveSettings({ lyricsPick: picks });
  await clearCache(song);
  window.dispatchEvent(new CustomEvent('muz-lyrics-source', { detail: song.key }));
}

// Returns {source, plain, synced (parsed lines or null), partial}
export async function getLyrics(song, settings, { force = false, only = null } = {}) {
  let order = only ? [only] : (settings.lyricsOrder || DEFAULT_ORDER).filter(p => !(settings.lyricsOff || []).includes(p));
  const pick = only ? null : pickedSource(settings, song);
  if (pick) order = [pick, ...order.filter(p => p !== pick)];   // your choice for this song first
  if (!force) {
    const cached = await api.load(cacheName(song), null).catch(() => null);
    if (cached && (cached.plain || cached.synced)) return finish(cached);
    if (cached && cached.none && Date.now() - cached.none < 3 * 864e5 && !only) {
      // Recently found nothing online; still check local sources.
      for (const p of order.filter(x => x === 'embedded' || x === 'lrc')) {
        const r = await FETCH[p](song, settings).catch(() => null);
        if (r && (r.plain || r.synced)) return finish({ source: p, ...r });
      }
      return null;
    }
  }
  const errors = [];
  for (const p of order) {
    try {
      const r = await FETCH[p](song, settings);
      if (r && (r.plain || r.synced)) {
        const res = { source: p, ...r };
        if (p !== 'embedded' && p !== 'lrc') api.save(cacheName(song), res).catch(() => {});
        return finish(res);
      }
    } catch (e) { errors.push(PROVIDERS[p] + ': ' + e.message); }
  }
  if (!only) api.save(cacheName(song), { none: Date.now() }).catch(() => {});
  if (errors.length) { const e = new Error(errors.join('; ')); e.partial = true; throw e; }
  return null;
}

function finish(r) {
  return { source: r.source, plain: r.plain || '', synced: typeof r.synced === 'string' ? parseLRC(r.synced) : (r.synced || null), partial: !!r.partial, raw: r };
}

export async function saveManual(song, text) {
  const synced = parseLRC(text) ? text : undefined;
  await api.save(cacheName(song), { source: 'manual', plain: synced ? plainFromLRC(parseLRC(text)) : text, synced });
}
export async function clearCache(song) { await api.save(cacheName(song), { none: 0 }); }
export { dirname };

// Lyrics text from the cache (downloaded or typed in) — for the SmartDJ lyrics index.
export async function readCachedLyrics(song) {
  const c = await api.load(cacheName(song), null).catch(() => null);
  if (!c) return null;
  return c.plain || (c.synced ? plainFromLRC(parseLRC(c.synced) || []) : null);
}
