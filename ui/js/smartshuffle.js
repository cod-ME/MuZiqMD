// Advanced shuffle ("personal mix"): you decide how often artists, albums,
// genres, moods and decades come back, whether they're spread apart or kept
// together, which songs are favoured, and which are left out.
import { randInt, trueShuffle } from './shuffle.js';
import { norm, collator } from './library.js';

export const ATTRS = [
  ['artist', 'Artist'], ['album', 'Album'], ['genre', 'Genre'], ['mood', 'Mood'], ['decade', 'Decade'],
];
export const WEIGHTS = [
  ['fav', 'Favourites', 'Avoid', 'Prefer'],
  ['rating', 'Rating', 'Low rated', 'High rated'],
  ['plays', 'Play count', 'Rarely played', 'Most played'],
  ['lastPlayed', 'Last played', 'Heard recently', 'Not heard for a while'],
  ['added', 'Date added', 'Older additions', 'New additions'],
  ['skips', 'Songs you skip', 'Don’t mind', 'Avoid'],
];

export const DEFAULT_CFG = {
  spread: { artist: 0, album: 0, genre: 0, mood: 0, decade: 0 },
  artistGap: 0, albumGap: 0,
  weights: { fav: 0, rating: 0, plays: 0, lastPlayed: 0, added: 0, skips: 0 },
  exclude: { playedWithinHours: 0, minRating: 0, maxSkips: 0 },
  tempoFlow: 0, albumMode: false, start: 'any', limit: 0,
};
const cfgOf = over => ({
  ...DEFAULT_CFG, ...over,
  spread: { ...DEFAULT_CFG.spread, ...(over.spread || {}) },
  weights: { ...DEFAULT_CFG.weights, ...(over.weights || {}) },
  exclude: { ...DEFAULT_CFG.exclude, ...(over.exclude || {}) },
});

export const BUILTIN_PROFILES = [
  { id: 'true', name: 'True shuffle', builtin: true, note: 'Pure, unweighted. Every song once, in a random order.', cfg: null },
  { id: 'balanced', name: 'Balanced mix', builtin: true, note: 'Artists and albums spread out; never the same artist within 3 songs.', cfg: cfgOf({ spread: { artist: 70, album: 50, genre: 10 }, artistGap: 3 }) },
  { id: 'discover', name: 'Rediscover', builtin: true, note: 'Favours songs you rarely play or haven’t heard in a while, skips the ones you skip.', cfg: cfgOf({ spread: { artist: 50 }, artistGap: 2, weights: { plays: -60, lastPlayed: 60, skips: 50 } }) },
  { id: 'favs', name: 'Favourites first', builtin: true, note: 'Leans on favourites and highly rated songs.', cfg: cfgOf({ spread: { artist: 50 }, artistGap: 2, weights: { fav: 70, rating: 60, skips: 40 } }) },
  { id: 'flow', name: 'Flow', builtin: true, note: 'Keeps genres and moods together and tempo changes gentle.', cfg: cfgOf({ spread: { artist: 40, genre: -60, mood: -70 }, artistGap: 1, tempoFlow: 60 }) },
  { id: 'albums', name: 'Album shuffle', builtin: true, note: 'Shuffles whole albums; songs inside an album stay in order.', cfg: cfgOf({ albumMode: true }) },
];

export function normalizeCfg(c) { return cfgOf(c || {}); }

function rand01() { return randInt(1 << 30) / (1 << 30); }
const f2 = x => Math.pow(2, x);

function attrVals(s, a) {
  switch (a) {
    case 'artist': return [norm(s.artists[0] || s.artist)];
    case 'album': return [s.albumKey];
    case 'genre': return s.genres.length ? s.genres.map(norm) : [];
    case 'mood': return s.moods.length ? s.moods.map(norm) : [];
    case 'decade': return s.year ? [String(Math.floor(s.year / 10))] : [];
  }
  return [];
}
const shares = (a, b) => a.some(x => b.includes(x));

// songs: the list being played. L: library (for stats). first: song that must come first.
export function profileShuffle(songs, cfgIn, L, { first = null, avoidFirst = null, now = Date.now() } = {}) {
  const cfg = normalizeCfg(cfgIn);
  const stat = s => L.stat(s);
  // 1. leave out songs the rules exclude (never the one you picked to start with)
  let pool = songs.filter(s => {
    if (s === first) return true;
    const st = stat(s);
    if (cfg.exclude.playedWithinHours && st.last && now - st.last < cfg.exclude.playedWithinHours * 3600e3) return false;
    if (cfg.exclude.minRating && st.rating && st.rating < cfg.exclude.minRating) return false;
    if (cfg.exclude.maxSkips && st.skips > cfg.exclude.maxSkips) return false;
    return true;
  });
  if (!pool.length) pool = songs.slice();

  // 2. preference weight per song
  const W = cfg.weights;
  const maxPlays = Math.max(1, ...pool.map(s => stat(s).plays));
  const added = pool.map(s => s.a || 0), minA = Math.min(...added), spanA = Math.max(1, Math.max(...added) - minA);
  const weight = new Map();
  for (const s of pool) {
    const st = stat(s);
    let w = 1;
    if (W.fav) w *= st.fav ? f2(W.fav / 33) : 1;
    if (W.rating) w *= f2(((st.rating || 2.5) - 2.5) / 2.5 * W.rating / 40);
    if (W.plays) w *= f2((Math.log1p(st.plays) / Math.log1p(maxPlays) - 0.5) * W.plays / 25);
    if (W.added) w *= f2((((s.a || minA) - minA) / spanA - 0.5) * W.added / 25);
    if (W.lastPlayed) {
      const stale = st.last ? Math.min(1, (now - st.last) / (180 * 864e5)) : 1;
      w *= f2((stale - 0.5) * W.lastPlayed / 25);
    }
    if (W.skips > 0 && st.skips) w *= f2(-Math.min(1, st.skips / Math.max(1, st.plays + st.skips)) * W.skips / 20);
    weight.set(s, Math.max(1e-6, w));
  }
  const pick = items => {
    let total = 0;
    for (const [, w] of items) total += w;
    let r = rand01() * total;
    for (const it of items) { r -= it[1]; if (r <= 0) return it[0]; }
    return items[items.length - 1][0];
  };

  // 3a. album shuffle: weighted order of albums, tracks kept in order
  if (cfg.albumMode) {
    const albums = new Map();
    for (const s of pool) (albums.get(s.albumKey) || albums.set(s.albumKey, []).get(s.albumKey)).push(s);
    const left = [...albums.values()].map(list => [list.sort((a, b) => (a.disc - b.disc) || (a.track - b.track) || collator.compare(a.file, b.file)),
      list.reduce((x, s) => x + weight.get(s), 0) / list.length]);
    const out = [];
    if (first) { const i = left.findIndex(([l]) => l.includes(first)); if (i >= 0) { const [l] = left.splice(i, 1)[0]; out.push(...l.slice(l.indexOf(first)), ...l.slice(0, l.indexOf(first))); } }
    while (left.length) { const l = pick(left); out.push(...l); left.splice(left.findIndex(x => x[0] === l), 1); }
    return cfg.limit ? out.slice(0, cfg.limit) : out;
  }

  // 3b. song by song: weighted pick among a sample of candidates, shaped by
  // spacing rules (spread apart / keep together) relative to what just played.
  const vals = new Map(pool.map(s => [s, Object.fromEntries(ATTRS.map(([a]) => [a, attrVals(s, a)]))]));
  const buckets = {};
  for (const [a] of ATTRS) {
    buckets[a] = new Map();
    for (const s of pool) for (const v of vals.get(s)[a]) (buckets[a].get(v) || buckets[a].set(v, new Set()).get(v)).add(s);
  }
  const remaining = new Set(pool);
  const out = [];
  const take = s => { remaining.delete(s); for (const [a] of ATTRS) for (const v of vals.get(s)[a]) buckets[a].get(v).delete(s); out.push(s); };
  if (first && remaining.has(first)) take(first);
  else if (cfg.start !== 'any') {
    const cands = [...remaining].filter(s => cfg.start === 'fav' ? stat(s).fav : !stat(s).plays);
    if (cands.length) take(cands[randInt(cands.length)]);
  }
  const groupAttrs = ATTRS.map(([a]) => a).filter(a => cfg.spread[a] < 0);
  const hardGap = { artist: cfg.artistGap | 0, album: cfg.albumGap | 0 };
  const arr = () => [...remaining];
  let cacheArr = null, cacheSize = -1;
  const sampleN = 160;

  while (remaining.size) {
    if (cacheSize !== remaining.size) { cacheArr = arr(); cacheSize = remaining.size; }
    const cand = new Set();
    if (cacheArr.length <= sampleN) cacheArr.forEach(s => cand.add(s));
    else for (let i = 0; i < sampleN; i++) cand.add(cacheArr[randInt(cacheArr.length)]);
    const prev = out[out.length - 1];
    // Feasibility rule for "at least N songs apart": when there's little slack left
    // (the classic k-distance arrangement bound), the artists/albums with the most
    // songs remaining go first, otherwise they'd be forced together at the end.
    let forced = null;
    for (const a of ['artist', 'album']) {
      const g = hardGap[a];
      if (!g || forced) continue;
      const recent = new Set(out.slice(-g).flatMap(r => vals.get(r)[a]));
      let max = 0, numMax = 0;
      for (const set of buckets[a].values()) { if (set.size > max) { max = set.size; numMax = 1; } else if (set.size === max && max) numMax++; }
      if (max < 2 || (max - 1) * (g + 1) + numMax < remaining.size - g) continue;
      const pickSets = [...buckets[a]].filter(([v, set]) => set.size === max && !recent.has(v)).map(x => x[1]);
      if (pickSets.length) { forced = new Set(); pickSets.forEach(set => set.forEach(x => forced.add(x))); }
    }
    if (forced) { cand.clear(); forced.forEach(s => cand.add(s)); }
    // When keeping things together, make sure same-group songs are in the running.
    if (prev && !forced) for (const a of groupAttrs) for (const v of vals.get(prev)[a]) {
      const b = buckets[a].get(v); if (!b) continue;
      let n = 0; for (const s of b) { cand.add(s); if (++n >= 40) break; }
    }
    const scored = [];
    const allowGap = (s, strict) => {
      for (const a of ['artist', 'album']) {
        const g = hardGap[a];
        if (!g || !strict) continue;
        const recent = out.slice(-g);
        if (recent.some(r => shares(vals.get(r)[a], vals.get(s)[a]))) return false;
      }
      return true;
    };
    for (const strict of [true, false]) {
      for (const s of cand) {
        if (!allowGap(s, strict)) continue;
        let w = weight.get(s);
        // Artists/albums that must stay apart: play the ones with the most songs left
        // first, so they can be interleaved instead of bunching up at the end.
        for (const a of ['artist', 'album']) {
          if (!hardGap[a] && cfg.spread[a] < 50) continue;
          const v = vals.get(s)[a][0];
          const left = v && buckets[a].get(v) ? buckets[a].get(v).size : 1;
          w *= Math.pow(left, hardGap[a] ? 1.6 : 0.8);
        }
        for (const [a] of ATTRS) {
          const sp = cfg.spread[a];
          if (!sp || !prev) continue;
          const mine = vals.get(s)[a];
          if (!mine.length) continue;
          if (sp > 0) {
            // spread apart: penalise matches with the last few songs, closer ones more
            const win = 1 + Math.round(sp / 12);
            for (let k = 1; k <= win && k <= out.length; k++) {
              if (shares(vals.get(out[out.length - k])[a], mine)) { w *= Math.pow(1 - sp / 101, 2 / k); break; }
            }
          } else if (shares(vals.get(prev)[a], mine)) {
            w *= 1 + (-sp / 100) * 25; // keep together
          }
        }
        if (cfg.tempoFlow && prev && prev.bpm && s.bpm) {
          const d = Math.abs(prev.bpm - s.bpm);
          w *= Math.exp(-Math.pow(d / 18, 2) * cfg.tempoFlow / 40);
        }
        scored.push([s, w]);
      }
      if (scored.length) break; // hard gaps relaxed only when nothing satisfies them
    }
    const chosen = pick(scored);
    if (out.length === 0 && avoidFirst && chosen === avoidFirst && remaining.size > 1) continue;
    take(chosen);
    if (cfg.limit && out.length >= cfg.limit) break;
  }
  return out;
}

export function allProfiles(state) {
  return [...BUILTIN_PROFILES, ...state.listShuffleProfiles().map(p => ({ ...p, cfg: normalizeCfg(p.cfg) }))];
}
export function findProfile(state, id) {
  return allProfiles(state).find(p => p.id === id) || BUILTIN_PROFILES[0];
}

// Order a list with the given profile (true shuffle when cfg is empty).
export function shuffleWith(profile, songs, L, opts = {}) {
  if (!profile || !profile.cfg) {
    const rest = songs.filter(s => s !== opts.first);
    let out = trueShuffle(rest);
    if (opts.avoidFirst && out.length > 1 && out[0] === opts.avoidFirst) { const j = 1 + randInt(out.length - 1); [out[0], out[j]] = [out[j], out[0]]; }
    return opts.first ? [opts.first, ...out] : out;
  }
  return profileShuffle(songs, profile.cfg, L, opts);
}
