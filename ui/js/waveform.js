// The whole song's waveform for the seek bar: worked out by the Android app (it decodes the file
// once and keeps the result), 1000 values between 0 and 1. Null where it isn't available.
// A song another device plays through this phone is a stream: that device sends its waveform a moment
// after the song starts, so it's asked for again each time (the player says when one has come in).
import * as api from './api.js';

const cache = new Map();

const fetchPeaks = path => api.get('/api/waveform', { path }).then(res => {
  const b64 = typeof res === 'string' ? JSON.parse(res).peaks : res && res.peaks;
  if (!b64) return null;
  const bin = atob(b64);
  const out = new Float32Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i) / 255;
  return out;
});

export function waveformOf(song) {
  if (!song) return Promise.resolve(null);
  if (song.remote) return api.isAndroid ? fetchPeaks(song.p).catch(() => null) : Promise.resolve(null);
  const key = song.p + '|' + (song.s || 0);
  if (!cache.has(key)) {
    cache.set(key, fetchPeaks(song.p).catch(() => { cache.delete(key); return null; }));
    if (cache.size > 200) cache.delete(cache.keys().next().value);
  }
  return cache.get(key);
}
