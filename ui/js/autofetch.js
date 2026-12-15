// Background downloads: missing album art, lyrics and moods. Polite pacing,
// remembers what wasn't found (retries after a month), stops when offline.
import * as api from './api.js';
import { ctx } from './ctx.js';
import { hash16 } from './library.js';
import { fetchAlbumArt, fetchMoods } from './online.js';
import { getLyrics } from './lyrics.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const RETRY = 30 * 864e5;
let running = false, stopFlag = false;
export const progress = { job: '', done: 0, total: 0 };

async function misses(name) { return (await api.load('cache/' + name + '.json', {}).catch(() => ({}))) || {}; }

export function stopAutoFetch() { stopFlag = true; }

export async function runAutoFetch(onStatus = () => {}) {
  if (running) return;
  const S = ctx.settings;
  if (!S.autoArt && !S.autoLyrics && !S.autoMoods) return;
  const info = await api.get('/api/info').catch(() => ({}));
  if (S.wifiOnly !== false && info.metered) { onStatus(''); return; }
  running = true; stopFlag = false;
  let offline = 0;
  const L = ctx.lib;
  const step = async (job, items, fn, pace, missName, idOf) => {
    if (!items.length || stopFlag) return;
    const miss = await misses(missName);
    const todo = items.filter(x => !(miss[idOf(x)] > Date.now() - RETRY));
    progress.job = job; progress.total = todo.length; progress.done = 0;
    let dirty = 0;
    for (const x of todo) {
      if (stopFlag || offline >= 3) break;
      onStatus(`${job} ${progress.done + 1}/${todo.length}`);
      try {
        const ok = await fn(x);
        offline = 0;
        if (!ok) miss[idOf(x)] = Date.now();
      } catch (e) {
        if (/no connection|ENOTFOUND|getaddrinfo|Network|timed out|UnknownHost/i.test(e.message)) offline++;
        miss[idOf(x)] = Date.now() - RETRY + 864e5; // try again tomorrow
      }
      progress.done++;
      if (++dirty >= 10) { dirty = 0; api.save('cache/' + missName + '.json', miss).catch(() => {}); }
      await sleep(pace);
    }
    api.save('cache/' + missName + '.json', miss).catch(() => {});
  };
  try {
    // 1. Album art for albums with no picture anywhere.
    if (S.autoArt) {
      const seen = new Set(), albums = [];
      for (const s of L.songs) {
        if (seen.has(s.albumKey)) continue;
        seen.add(s.albumKey);
        if (s.album === 'Unknown album') continue;
        const siblings = L.songs.filter(x => x.albumKey === s.albumKey);
        if (siblings.some(x => (x.t && x.t.pic) || x.cv || x.artCache || x.artOverride)) continue;
        albums.push(s);
      }
      let got = 0;
      await step('Finding covers', albums, async s => {
        const ok = await fetchAlbumArt(s);
        if (ok) { L.artIndex.add('art/' + hash16(s.albumKey) + '.jpg'); if (++got % 8 === 0) L.rehydrate(); }
        return ok;
      }, 500, 'artmiss', s => hash16(s.albumKey));
      if (got) L.rehydrate();
    }
    // 2. Lyrics (LRCLIB) for songs that don't carry their own.
    if (S.autoLyrics) {
      let have = new Set();
      try { have = new Set(await api.get('/api/cache/list', { dir: 'lyrics' })); } catch (e) { /* none yet */ }
      const songs = L.songs.filter(s => !(s.t && s.t.hasLyrics) && !have.has('lyrics/' + hash16(s.key) + '.json') && s.dur > 45);
      await step('Downloading lyrics', songs, async s => !!(await getLyrics(s, S, { force: true, only: 'lrclib' })), 1200, 'lyrmiss', s => hash16(s.key));
    }
    // 3. Moods for songs without one (MusicBrainz allows one request a second).
    if (S.autoMoods) {
      const songs = L.songs.filter(s => !s.moods.length && s.artist !== 'Unknown artist');
      let found = 0;
      await step('Finding moods', songs, async s => {
        const moods = await fetchMoods(s, S);
        if (!moods.length) return false;
        await ctx.state.editMeta(s.key, { mood: moods.join('; ') }, 'online');
        if (++found % 10 === 0) L.rehydrate();
        return true;
      }, 200, 'moodmiss', s => hash16(s.key));
      if (found) L.rehydrate();
    }
  } finally {
    running = false;
    progress.job = '';
    onStatus('');
  }
}
