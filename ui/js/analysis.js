// Listening to the music on Android: BPM, key and a 12-note melody fingerprint, worked out by
// the phone itself (Java decodes 75 s from the middle of each song), plus a word index of the
// lyrics you have — for SmartDJ's tempo, melody and lyrics stations.
// BPM and key are also saved as low-priority metadata ("auto"), so they sync both ways with
// your computer and never overwrite a BPM from the file's tags or one you typed.
import { ctx } from './ctx.js';
import * as api from './api.js';
import { toast, plural } from './ui.js';

export const ANALYSIS_VERSION = 1;
let db = null, running = false, lyrIndex = null;

export async function loadAnalysis() {
  if (!db) {
    db = (await api.load('analysis.json', null).catch(() => null)) || {};
    publishAnalysis().catch(() => {});   // results from before they were shared: share them once
  }
  return db;
}
// Worked out here, or on another device and synced (the computer usually does the heavy lifting).
function theirs(k) {
  const r = ctx.state && ctx.state.ana ? ctx.state.ana.get(k) : null;
  return r && r.v === ANALYSIS_VERSION ? r : null;
}
export function analysisOf(s) {
  const own = db ? db[s.key] : null;
  return own && !own.err ? own : (theirs(s.key) || own || null);
}
export function bpmOf(s) { const a = analysisOf(s); return s.bpm || (a && a.bpm) || 0; }
function isDone(k) { return (db && db[k] && db[k].v === ANALYSIS_VERSION) || !!theirs(k); }

// Put results worked out on this phone (and not shared yet) into the synced log, in batches.
const SHARE = ['v', 'bpm', 'key', 'camelot', 'chroma', 'loud', 'bright'];
let publishing = false;
export async function publishAnalysis() {
  if (!db || publishing || !ctx.state) return 0;
  publishing = true;
  let n = 0;
  try {
    const todo = Object.entries(db).filter(([, r]) => r && r.v === ANALYSIS_VERSION && !r.err && !r.sent);
    for (let i = 0; i < todo.length; i += 150) {
      const items = {};
      for (const [k, r] of todo.slice(i, i + 150)) { const o = {}; for (const f of SHARE) if (r[f] !== undefined) o[f] = r[f]; items[k] = o; }
      await ctx.state.append({ type: 'ana', items });
      for (const [, r] of todo.slice(i, i + 150)) r.sent = 1;
      n += Object.keys(items).length;
    }
    if (n) await api.save('analysis.json', db).catch(() => {});
  } finally { publishing = false; }
  return n;
}

let progress = null, stopWanted = false;
export function analysisRunning() { return running ? (progress || { done: 0, total: 0 }) : null; }
export function stopAnalysis() { if (running) { stopWanted = true; toast('Stopping after this song…'); } }
// How many of your songs SmartDJ has listened to (here or on another device).
export async function analysisCounts() {
  await loadAnalysis();
  const songs = ctx.lib.songs.filter(s => !s.remote && !s.podcast);
  return { total: songs.length, done: songs.filter(s => isDone(s.key)).length };
}

export async function analyseLibrary() {
  if (running) { toast('Already analysing…'); return; }
  if (!api.isAndroid) { toast('Analyse on your computer: Settings → Library there; the results sync here.'); return; }
  await loadAnalysis();
  const todo = ctx.lib.songs.filter(s => !s.remote && !isDone(s.key));
  if (!todo.length) { toast('Every song is already analysed'); return; }
  running = true;
  stopWanted = false;
  progress = { done: 0, total: todo.length };
  toast(`Analysing ${plural(todo.length, 'song')} — you can keep listening`);
  let done = 0, failed = 0, sinceSave = 0;
  try {
    for (const s of todo) {
      if (stopWanted) break;
      let r;
      try { r = await api.post('/api/analyze', { path: s.p }); } catch (e) { r = { err: String(e.message || e) }; }
      db[s.key] = r && !r.err ? { v: ANALYSIS_VERSION, ...r } : { v: ANALYSIS_VERSION, err: true };
      if (r && !r.err) {
        const f = { musicKey: r.camelot + ' · ' + r.key };
        if (r.bpm && !s.bpm) f.bpm = r.bpm;
        await ctx.state.append({ type: 'meta', k: s.key, f, src: 'auto' }).catch(() => {});
      } else failed++;
      done++;
      progress = { done, total: todo.length };
      if (done % 3 === 0 || done === todo.length) ctx.setStatus && ctx.setStatus(`Analysing songs ${done} / ${todo.length}`, true);
      if (++sinceSave >= 25) { sinceSave = 0; await api.save('analysis.json', db).catch(() => {}); }
    }
  } finally {
    running = false;
    progress = null;
    await api.save('analysis.json', db).catch(() => {});
    await publishAnalysis().catch(() => {});
    ctx.setStatus && ctx.setStatus(plural(ctx.lib.songs.length, 'song'));
    ctx.lib.rehydrate();
    toast(`Analysed ${plural(done - failed, 'song')}` + (failed ? ` (${failed} couldn’t be read)` : ''));
  }
}

// ---- lyrics word index (TF-IDF), for "similar lyrics" ----
const STOP = new Set(`a about above after again against all am an and any are as at be because been before being below between both but by can could
did do does doing down during each few for from further had has have having he her here hers herself him himself his how i if in into is it its
itself just me more most my myself no nor not now of off on once only or other our ours ourselves out over own same she should so some such than
that the their theirs them themselves then there these they this those through to too under until up very was we were what when where which while
who whom why will with you your yours yourself yourselves oh ooh yeah yea na la da hey uh woah whoa ah aah gonna wanna gotta cause cuz dont im ive
ill youre thats cant wont aint got get gets let lets like know ya yo baby`.split(/\s+/));
export function words(text) {
  return ((text || '').toLowerCase().replace(/\[[^\]]*\]/g, ' ').match(/\p{L}{3,}/gu) || []).filter(w => !STOP.has(w));
}
export async function lyricsIndex() {
  if (!lyrIndex) lyrIndex = (await api.load('lyrics-index.json', null).catch(() => null)) || {};
  return lyrIndex;
}
export async function buildLyricsIndex(loud = false) {
  const { readCachedLyrics } = await import('./lyrics.js');
  const tf = new Map();
  const songs = ctx.lib.songs.filter(s => !s.remote);
  if (loud) toast('Reading the lyrics you have…');
  let i = 0;
  for (const s of songs) {
    i++;
    if (i % 100 === 0) ctx.setStatus && ctx.setStatus(`Indexing lyrics ${i} / ${songs.length}`, true);
    let text = null;
    try { text = await readCachedLyrics(s); } catch (e) { text = null; }
    if (!text) continue;
    const ws = words(text);
    if (ws.length < 12) continue;
    const c = new Map();
    for (const w of ws) c.set(w, (c.get(w) || 0) + 1);
    tf.set(s.key, c);
  }
  const df = new Map();
  for (const c of tf.values()) for (const w of c.keys()) df.set(w, (df.get(w) || 0) + 1);
  const n = Math.max(1, tf.size), out = {};
  for (const [k, c] of tf) {
    const v = [...c.entries()].map(([w, x]) => [w, (1 + Math.log(x)) * Math.log((1 + n) / (1 + df.get(w)))]).sort((a, b) => b[1] - a[1]).slice(0, 80);
    const nn = Math.sqrt(v.reduce((a, [, x]) => a + x * x, 0)) || 1;
    out[k] = Object.fromEntries(v.map(([w, x]) => [w, +(x / nn).toFixed(4)]));
  }
  lyrIndex = out;
  await api.save('lyrics-index.json', out).catch(() => {});
  ctx.setStatus && ctx.setStatus(plural(ctx.lib.songs.length, 'song'));
  if (loud) toast(`Lyrics indexed: ${plural(tf.size, 'song')} can be matched by their words`);
  return tf.size;
}

// Camelot wheel distance: 0 same key, 1 a neighbour that mixes well
export function camelotDistance(a, b) {
  if (!a || !b) return 3;
  const na = parseInt(a, 10), nb = parseInt(b, 10), la = a.slice(-1), lb = b.slice(-1);
  const d = Math.min((na - nb + 12) % 12, (nb - na + 12) % 12);
  if (d === 0 && la !== lb) return 1;
  return d + (la === lb ? 0 : 1);
}
