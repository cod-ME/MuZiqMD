// SmartDJ: endless stations of similar music from your own library.
// Similarity = genre (and genre family) + mood + related artists (online, Deezer)
// + songs you tend to play together + era + tempo, with artists kept apart.
import { h, icon, toast, plural, menu } from './ui.js';
import { loadAnalysis, analysisOf, bpmOf, lyricsIndex, buildLyricsIndex, camelotDistance, analysisCounts, analysisRunning, analyseLibrary, stopAnalysis } from './analysis.js';
import { ctx } from './ctx.js';
import { norm } from './library.js';
import { randInt } from './shuffle.js';
import { relatedArtists, cachedRelated, relatedCache } from './online.js';
import * as api from './api.js';

const FAMILIES = {
  rock: ['rock', 'grunge', 'punk', 'alternative', 'indie', 'garage', 'shoegaze', 'emo', 'post rock', 'britpop'],
  metal: ['metal', 'core', 'thrash', 'doom', 'sludge', 'djent'],
  pop: ['pop', 'synthpop', 'k pop', 'j pop', 'dance pop', 'electropop', 'teen'],
  electronic: ['electronic', 'electro', 'techno', 'house', 'trance', 'edm', 'dubstep', 'drum and bass', 'drum bass', 'idm', 'ambient', 'synthwave', 'downtempo', 'trip hop', 'garage', 'breakbeat', 'chillwave', 'lo fi'],
  hiphop: ['hip hop', 'hip-hop', 'rap', 'trap', 'grime', 'drill', 'boom bap'],
  rnb: ['r b', 'rnb', 'soul', 'funk', 'motown', 'neo soul', 'disco'],
  jazz: ['jazz', 'bebop', 'swing', 'big band', 'fusion', 'bossa'],
  classical: ['classical', 'baroque', 'romantic', 'opera', 'symphony', 'chamber', 'orchestral', 'soundtrack', 'score', 'piano'],
  folk: ['folk', 'acoustic', 'singer songwriter', 'americana', 'country', 'bluegrass', 'celtic'],
  latin: ['latin', 'reggaeton', 'salsa', 'bachata', 'cumbia', 'samba', 'tango', 'merengue'],
  reggae: ['reggae', 'dub', 'ska', 'dancehall', 'afrobeat', 'afrobeats', 'amapiano'],
  blues: ['blues'],
};
function families(genres) {
  const out = new Set();
  for (const g of genres) {
    const n = ' ' + norm(g) + ' ';
    for (const [f, words] of Object.entries(FAMILIES)) if (words.some(w => n.includes(' ' + w + ' ') || n.includes(w))) out.add(f);
  }
  return out;
}

// ---------- listening graph: songs/artists you play close together ----------
let graph = null, graphVersion = -1;
function coGraph() {
  const st = ctx.state;
  const v = st.plays.length;
  if (graph && graphVersion === v) return graph;
  const songs = new Map(), artists = new Map();
  const add = (m, a, b) => { if (a === b) return; let x = m.get(a); if (!x) m.set(a, x = new Map()); x.set(b, (x.get(b) || 0) + 1); };
  const byDev = new Map();
  for (const e of st.plays) if (e.full && !(e.m && e.m.pod)) (byDev.get(e.dev) || byDev.set(e.dev, []).get(e.dev)).push(e);
  for (const list of byDev.values()) {
    list.sort((a, b) => a.ts - b.ts);
    for (let i = 1; i < list.length; i++) {
      for (let j = Math.max(0, i - 3); j < i; j++) {
        if (list[i].ts - list[j].ts > 45 * 60000) continue; // same listening session
        add(songs, list[i].k, list[j].k); add(songs, list[j].k, list[i].k);
        const ai = norm(list[i].m && list[i].m.ar || ''), aj = norm(list[j].m && list[j].m.ar || '');
        if (ai && aj) { add(artists, ai, aj); add(artists, aj, ai); }
      }
    }
  }
  graph = { songs, artists };
  graphVersion = v;
  return graph;
}

// ---------- seed profile ----------
function profileOf(seeds) {
  const p = { genres: new Map(), fams: new Map(), moods: new Map(), artists: new Set(), related: new Set(), decades: new Map(), bpm: [], keys: new Set(seeds.map(s => s.key)), co: new Map() };
  const g = coGraph();
  const bump = (m, k, w = 1) => m.set(k, (m.get(k) || 0) + w);
  for (const s of seeds) {
    s.genres.forEach(x => bump(p.genres, norm(x)));
    families(s.genres).forEach(x => bump(p.fams, x));
    s.moods.forEach(x => bump(p.moods, norm(x)));
    const a = norm(s.artists[0] || s.artist);
    p.artists.add(a);
    (cachedRelated(s.artists[0] || s.artist) || []).forEach(r => p.related.add(norm(r)));
    const ca = g.artists.get(a);
    if (ca) for (const [x, n] of ca) if (n >= 2) p.related.add(x);
    if (s.year) bump(p.decades, Math.floor(s.year / 10));
    if (s.bpm) p.bpm.push(s.bpm);
    const cs = g.songs.get(s.key);
    if (cs) for (const [k, n] of cs) bump(p.co, k, n);
  }
  const norm1 = m => { const t = Math.max(1, ...m.values()); for (const [k, v] of m) m.set(k, v / t); };
  norm1(p.genres); norm1(p.fams); norm1(p.moods); norm1(p.decades); if (p.co.size) norm1(p.co);
  p.bpmAvg = p.bpm.length ? p.bpm.reduce((a, b) => a + b, 0) / p.bpm.length : 0;
  // what the audio analysis heard in the seeds (tempo, key, melody fingerprint) and their lyrics
  p.tempo = seeds.map(bpmOf).filter(Boolean);
  const ans = seeds.map(analysisOf).filter(a => a && a.chroma);
  p.chroma = null; p.camelot = seeds.map(s => (s.musicKey || '').split(' ')[0]).filter(Boolean);
  if (ans.length) {
    const ch = Array.from({ length: 12 }, (_, i) => ans.reduce((a, x) => a + x.chroma[i], 0) / ans.length);
    const nn = Math.hypot(...ch) || 1;
    p.chroma = ch.map(x => x / nn);
    p.loud = ans.reduce((a, x) => a + (x.loud ?? -20), 0) / ans.length;
    p.bright = ans.reduce((a, x) => a + (x.bright || 1500), 0) / ans.length;
  }
  p.lyr = null;
  if (lyrIdx) {
    const acc = new Map();
    for (const s of seeds) for (const [w, v] of Object.entries(lyrIdx[s.key] || {})) acc.set(w, (acc.get(w) || 0) + v);
    if (acc.size) { const nn = Math.hypot(...acc.values()) || 1; p.lyr = new Map([...acc].map(([w, v]) => [w, v / nn])); }
  }
  return p;
}

function tempoClose(seedBpms, b) {
  let best = 0;
  for (const a of seedBpms) for (const m of [1, 2, 0.5]) best = Math.max(best, Math.max(0, 1 - Math.abs(a * m - b) / Math.max(a * m, 1) / 0.08));
  return best;
}
// 0..10 for one thing only (tempo / melody / lyrics); null when we can't tell
export function modeScore(p, s, mode) {
  if (mode === 'tempo') {
    const b = bpmOf(s);
    if (!b || !p.tempo.length) return null;
    let sc = 7 * tempoClose(p.tempo, b);
    const an = analysisOf(s);
    if (p.loud !== undefined && an && an.loud !== undefined) sc += 2 * Math.max(0, 1 - Math.abs(p.loud - an.loud) / 9);
    if ([...families(s.genres)].some(f => p.fams.has(f))) sc += 1;
    return sc;
  }
  if (mode === 'melody') {
    const an = analysisOf(s);
    const cam = (s.musicKey || '').split(' ')[0];
    if (!(an && an.chroma && p.chroma) && !(cam && p.camelot.length)) return null;
    let sc = 0;
    if (an && an.chroma && p.chroma) {
      const nn = Math.hypot(...an.chroma) || 1;
      const cos = an.chroma.reduce((a, x, i) => a + x / nn * p.chroma[i], 0);
      sc += 6 * Math.max(0, (cos - 0.6) / 0.4);
      if (p.bright && an.bright) sc += Math.max(0, 1 - Math.abs(p.bright - an.bright) / 1500);
    } else sc += 3;   // only the key is known (synced from your computer)
    if (cam && p.camelot.length) sc += ({ 0: 3, 1: 2.2, 2: 0.8 })[Math.min(...p.camelot.map(c => camelotDistance(c, cam)))] || 0;
    return sc;
  }
  if (mode === 'lyrics') {
    const v = lyrIdx && lyrIdx[s.key];
    if (!v || !p.lyr) return null;
    let cos = 0;
    for (const [w, x] of Object.entries(v)) cos += x * (p.lyr.get(w) || 0);
    return 10 * Math.min(1, cos * 4);
  }
  return null;
}

export function similarity(p, s, { deep = false, mode = 'all' } = {}) {
  if (mode !== 'all') {
    let sc = modeScore(p, s, mode);
    if (sc === null) return 0;
    const st = ctx.lib.stat(s);
    if (st.skips > 3 && st.skips > st.plays) sc *= 0.5;
    return sc * (st.fav ? 1.15 : 1);
  }
  let sc = 0;
  for (const g of s.genres) sc += 3 * (p.genres.get(norm(g)) || 0);
  for (const f of families(s.genres)) sc += 1.5 * (p.fams.get(f) || 0);
  for (const m of s.moods) sc += 2.5 * (p.moods.get(norm(m)) || 0);
  const a = norm(s.artists[0] || s.artist);
  if (p.artists.has(a)) sc += 1.5;
  else if (p.related.has(a)) sc += 2.5;
  if (s.year && p.decades.size) {
    const d = Math.floor(s.year / 10);
    let best = 0;
    for (const [k, w] of p.decades) best = Math.max(best, w * Math.max(0, 1 - Math.abs(k - d) / 3));
    sc += best;
  }
  const b = bpmOf(s);
  if (p.tempo.length && b) sc += tempoClose(p.tempo, b);
  if (p.chroma) { const m = modeScore(p, s, 'melody'); if (m) sc += m * 0.12; }
  sc += 2 * (p.co.get(s.key) || 0);
  const st = ctx.lib.stat(s);
  if (deep) sc *= st.plays ? 1 / (1 + Math.log1p(st.plays)) : 1.6;
  else { if (st.fav) sc += 0.6; if (st.rating) sc += (st.rating - 3) * 0.2; }
  if (st.skips > 3 && st.skips > st.plays) sc *= 0.5;
  return sc;
}

// Pick n songs similar to the seeds, weighted random among the best, artists spread out.
export function pickSimilar(seeds, n = 40, { exclude = new Set(), deep = false, pool = null, recentArtists = [], mode = 'all' } = {}) {
  const p = profileOf(seeds);
  const scored = [];
  const floor = { tempo: 3, melody: 3, lyrics: 1.2 }[mode] || 0.4;
  for (const s of (pool || ctx.lib.songs)) {
    if (exclude.has(s.key) || p.keys.has(s.key) || s.podcast || s.book) continue;
    const sc = similarity(p, s, { deep, mode });
    if (sc > floor) scored.push([s, sc]);
  }
  scored.sort((a, b) => b[1] - a[1]);
  const top = scored.slice(0, Math.max(60, n * 5));
  const out = [];
  const recent = recentArtists.slice(-3);
  while (out.length < n && top.length) {
    const lastArtists = [...recent, ...out.slice(-3).map(s => norm(s.artists[0] || s.artist))].slice(-3);
    let cands = top.filter(([s]) => !lastArtists.includes(norm(s.artists[0] || s.artist)));
    if (!cands.length) cands = top;
    let total = 0;
    for (const [, w] of cands) total += w * w;
    let r = randInt(1 << 30) / (1 << 30) * total, chosen = cands[cands.length - 1];
    for (const c of cands) { r -= c[1] * c[1]; if (r <= 0) { chosen = c; break; } }
    out.push(chosen[0]);
    top.splice(top.indexOf(chosen), 1);
  }
  return out;
}

// ---------- stations ----------
export async function startStation(name, seeds, opts = {}) {
  seeds = seeds.filter(Boolean);
  await loadAnalysis();
  if (opts.mode === 'lyrics') { lyrIdx = await lyricsIndex(); if (!Object.keys(lyrIdx).length) { await buildLyricsIndex(true); lyrIdx = await lyricsIndex(); } }
  if (!seeds.length) { toast('Not enough music to build this station yet'); return; }
  const P = ctx.player;
  const played = new Set();
  const first = opts.startWithSeed ? [seeds[0]] : [];
  const batch = [...first, ...pickSimilar(seeds, 30, { ...opts, exclude: new Set(first.map(s => s.key)) })];
  if (!batch.length) { toast('Couldn’t find similar songs in your library'); return; }
  batch.forEach(s => played.add(s.key));
  P.playList(batch, 0, { shuffle: false, label: 'SmartDJ: ' + name });
  // Keep going: when the queue runs low, add more like the last few songs.
  P.onLowQueue = (pl) => {
    if (!pl.sourceLabel.startsWith('SmartDJ')) { pl.onLowQueue = null; return; }
    const recent = pl.order.slice(Math.max(0, pl.pos - 4), pl.pos + 1);
    const more = pickSimilar([...seeds.slice(0, 3), ...recent], 20, { ...opts, exclude: played, recentArtists: recent.map(s => norm(s.artists[0] || s.artist)) });
    more.forEach(s => played.add(s.key));
    if (more.length) pl.addToQueue(more);
  };
  // Fetch related artists in the background for better picks next time round.
  if (ctx.settings.onlineDj !== false) {
    const artists = [...new Set(seeds.slice(0, 5).map(s => s.artists[0] || s.artist))];
    Promise.all(artists.map(a => relatedArtists(a))).catch(() => {});
  }
}

function topBy(field, n) {
  const count = new Map();
  for (const s of ctx.lib.songs) for (const v of (field === 'moods' ? s.moods : s.genres)) count.set(v, (count.get(v) || 0) + 1 + ctx.lib.stat(s).plays * 0.2);
  return [...count.entries()].sort((a, b) => b[1] - a[1]).slice(0, n).map(x => x[0]);
}
function recentTop(days, n) {
  const since = Date.now() - days * 864e5;
  const c = new Map();
  for (const e of ctx.state.plays) if (e.full && e.ts >= since) c.set(e.k, (c.get(e.k) || 0) + 1);
  return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, n).map(([k]) => ctx.lib.byKey.get(k)).filter(s => s && !s.podcast);
}

// How much of the library SmartDJ has listened to, with Analyse / Stop and the lyrics index.
function analysisPanel(page) {
  const box = h('div.dj-analysis');
  const draw = async () => {
    if (!box.isConnected && page.isConnected) return;
    const run = analysisRunning();
    let text;
    if (run) text = `Listening to your songs: ${run.done} of ${run.total} done`;
    else {
      const c = await analysisCounts().catch(() => null);
      if (!c) return;
      text = c.done >= c.total ? `All ${plural(c.total, 'song')} analysed for tempo and melody.` : `${plural(c.done, 'song')} of ${c.total} analysed for tempo and melody.`;
      box._all = c.done >= c.total;
    }
    box.replaceChildren(h('span.muted', text),
      run ? h('button.btn.danger.small', { type: 'button', onclick: () => { stopAnalysis(); } }, 'Stop analysing')
        : box._all ? null : h('button.btn.primary.small', { type: 'button', title: 'Work out each song’s BPM, key and melody, for the tempo and melody stations. Results sync to your other devices.', onclick: () => { analyseLibrary(); setTimeout(draw, 300); } }, icon('speed'), h('span', 'Analyse songs')),
      h('button.btn.ghost.small', { type: 'button', onclick: () => buildLyricsIndex(true) }, icon('lyrics'), h('span', 'Index lyrics')));
    if (run || box._wasRunning) {
      box._wasRunning = !!run;
      clearTimeout(box._t);
      box._t = setTimeout(() => { if (box.isConnected) draw(); }, 1000);
    }
  };
  draw();
  return box;
}

// An artist SmartDJ suggests that you don't have: look them up.
function lookUpArtist(name, anchor) {
  const q = encodeURIComponent(name);
  const open = url => { if (api.isAndroid) location.href = url; else window.open(url, '_blank', 'noopener'); };
  menu([
    { label: 'Search the web', icon: 'search', onClick: () => open(`https://www.google.com/search?q=${q}+music`) },
    { label: 'YouTube', icon: 'search', onClick: () => open(`https://www.youtube.com/results?search_query=${q}`) },
    { label: 'Bandcamp', icon: 'search', onClick: () => open(`https://bandcamp.com/search?q=${q}&item_type=b`) },
    { label: 'Last.fm', icon: 'search', onClick: () => open(`https://www.last.fm/search/artists?q=${q}`) },
    { label: 'Deezer', icon: 'search', onClick: () => open(`https://www.deezer.com/search/${q}/artist`) },
    '-',
    { label: 'Find in your library', icon: 'dj', onClick: () => import('./songlist.js').then(m => { m.setListQuery('songs', name); ctx.go('#/songs'); }) },
  ], anchor);
}

export function djView() {
  const L = ctx.lib;
  const page = h('div.scroller.dj');
  page.append(h('div.page-head', h('h1.page-title', 'SmartDJ')),
    h('p.muted.pad', 'Endless stations built from your own library: similar genres and moods, related artists, and songs you tend to play together. Artists are kept apart.'));
  if (!L.songs.length) { page.append(h('div.empty-inline', 'Add some music first.')); return page; }
  page.append(analysisPanel(page));
  const card = (title, sub, ic, onClick, big = false) => h('button.station' + (big ? '.big' : ''), { type: 'button', onclick: onClick },
    h('span.st-ico', icon(ic)), h('span.st-text', h('span.st-title', title), h('span.st-sub', sub)));
  const cur = ctx.player.current;
  const lead = h('div.stations.lead');
  if (cur && !cur.podcast) lead.append(card('More like this', `${cur.title}, ${cur.artist}`, 'dj', () => startStation('like ' + cur.title, [cur], { startWithSeed: false }), true));
  const mix = recentTop(90, 25);
  if (mix.length >= 3) {
    lead.append(card('Your mix', 'Built around what you play most', 'heart', () => startStation('Your mix', mix), true));
    lead.append(card('Deep cuts', 'Similar to your favourites, but rarely played', 'smart', () => startStation('Deep cuts', mix, { deep: true }), true));
  } else {
    const any = L.songs.filter(s => ctx.lib.stat(s).fav);
    lead.append(card('Surprise me', 'A station from a random corner of your library', 'shuffle', () => { const s = L.songs[randInt(L.songs.length)]; startStation('from ' + s.artist, [s], { startWithSeed: true }); }, true));
    if (any.length) lead.append(card('Favourites radio', 'Around the songs you love', 'heart', () => startStation('Favourites', any.slice(0, 25)), true));
  }
  page.append(lead);

  // Stations that follow one thing: the tempo, the melody / key, or what the lyrics are about
  const seedsFor = () => (cur && !cur.podcast && !cur.book) ? [cur] : mix.slice(0, 8);
  const about = (cur && !cur.podcast && !cur.book) ? '“' + cur.title + '”' : 'your mix';
  if (seedsFor().length) {
    page.append(h('h2.section-title', 'Match by'));
    const box = h('div.stations');
    page.append(box);
    loadAnalysis().then(async () => {
      lyrIdx = await lyricsIndex();
      const s0 = seedsFor()[0], an = analysisOf(s0) || {}, b = bpmOf(s0);
      const nTempo = L.songs.filter(bpmOf).length, nMel = L.songs.filter(s => (analysisOf(s) || {}).chroma || s.musicKey).length;
      const needAnalysis = () => { toast('SmartDJ needs to listen to your songs first'); import('./analysis.js').then(m => m.analyseLibrary()); };
      box.append(
        card('Same tempo', b && nTempo > 20 ? `${b} BPM, like ${about}` : 'Analyse songs first', 'speed',
          b && nTempo > 20 ? () => startStation('tempo of ' + about, seedsFor(), { mode: 'tempo' }) : needAnalysis),
        card('Similar melody', (an.chroma || s0.musicKey) && nMel > 20 ? 'Key and notes of ' + (an.key || (s0.musicKey || '').split(' · ')[1] || about) : 'Analyse songs first', 'note',
          (an.chroma || s0.musicKey) && nMel > 20 ? () => startStation('melody of ' + about, seedsFor(), { mode: 'melody' }) : needAnalysis),
        card('Similar lyrics', lyrIdx[s0.key] ? 'Songs about the same things' : Object.keys(lyrIdx).length > 20 ? 'No lyrics for this one yet' : 'Reads your lyrics first', 'lyrics',
          () => startStation('lyrics like ' + about, seedsFor(), { mode: 'lyrics' })));
    });
  }

  const moods = topBy('moods', 10);
  page.append(h('h2.section-title', 'Moods'));
  if (moods.length) page.append(h('div.stations', moods.map(m => card(m, plural(L.songs.filter(s => s.moods.includes(m)).length, 'song'), 'dj',
    () => startStation(m, L.songs.filter(s => s.moods.includes(m)).sort(() => 0).slice(0, 30))))));
  else page.append(h('p.muted.pad', 'No moods yet. Turn on “Find moods online” in Settings, or add moods in any song’s Edit info.'));

  const genres = topBy('genres', 12);
  if (genres.length) {
    page.append(h('h2.section-title', 'Genres'));
    page.append(h('div.stations', genres.map(g => card(g, plural(L.songs.filter(s => s.genres.includes(g)).length, 'song'), 'tag',
      () => startStation(g, L.songs.filter(s => s.genres.includes(g)).slice(0, 40))))));
  }
  const decades = [...new Set(L.songs.filter(s => s.year).map(s => Math.floor(s.year / 10) * 10))].sort((a, b) => b - a).slice(0, 8);
  if (decades.length > 1) {
    page.append(h('h2.section-title', 'Time machine'));
    page.append(h('div.stations', decades.map(d => card(d + 's', plural(L.songs.filter(s => Math.floor(s.year / 10) * 10 === d).length, 'song'), 'calendar',
      () => startStation(d + 's', L.songs.filter(s => Math.floor(s.year / 10) * 10 === d).slice(0, 40))))));
  }
  // Related artists you don't have (from Deezer), for discovery.
  if (cur && !cur.podcast && ctx.settings.onlineDj !== false) {
    const box = h('div');
    page.append(box);
    relatedCache().then(() => relatedArtists(cur.artists[0] || cur.artist)).then(names => {
      if (!names.length) return;
      const have = new Set(L.songs.map(s => norm(s.artists[0] || s.artist)));
      const inLib = names.filter(n => have.has(norm(n))), missing = names.filter(n => !have.has(norm(n))).slice(0, 12);
      box.append(h('h2.section-title', 'Artists like ' + cur.artist));
      if (inLib.length) box.append(h('div.chips.wrap', inLib.map(n => h('a.chip', { href: '#/g/artist/' + encodeURIComponent(n) }, n))));
      if (missing.length) {
        box.append(h('p.muted.pad.small', 'Not in your library yet — tap a name to look them up:'));
        box.append(h('div.chips.wrap', missing.map(n => h('button.chip.ghost-chip', { type: 'button', title: 'Look up ' + n, onclick: e => lookUpArtist(n, e.currentTarget) }, n))));
      }
    }).catch(() => {});
  }
  return page;
}

export { api };
let lyrIdx = null;
