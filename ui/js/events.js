// Event-sourced user data. Every device appends to its own log
// (events/<device>.jsonl); sync just copies missing log entries between
// devices, so merging never conflicts. State here is a fold over all logs.
//
// Event types:
//   play  {k, ts, d (seconds listened), full (counted as a play), m: {ti, ar, al, aa, ge, yr, du}}
//   fav   {k, v: bool}            rate {k, v: 0-5}
//   pl    {id, name, items: [songKey], del}   (playlist snapshot)
//   smart {id, name, q, sort, del}             (saved filter)
//   device {name}
//   meta  {k, f: {field: value|null}, src: 'user'|'online'}  (metadata edits, moods, chosen art)
//   shp   {id, name, cfg, del}                     (advanced shuffle profile)
//   sub   {id, url, title, del}                    (podcast subscription)
//   pos   {k, t}  done {k, v}                      (podcast episode position / played)
import * as api from './api.js';

const newer = (a, b) => !b || a.ts > b.ts || (a.ts === b.ts && (a.dev > b.dev || (a.dev === b.dev && a.seq > b.seq)));

// A rating: 0 (none) to 5 stars in half steps.
export function ratingValue(v) { const x = Math.round((+v || 0) * 2) / 2; return Math.max(0, Math.min(5, x)); }

export class EventState {
  constructor() { this.reset(); this.listeners = new Set(); this.self = null; }
  reset() {
    this.counts = {};          // dev -> events applied
    this.stats = new Map();     // songKey -> {plays, skips, secs, first, last, fav, rating}
    this.favLww = new Map(); this.rateLww = new Map();
    this.playlists = new Map(); this.smart = new Map();
    this.plays = [];            // all play events (for stats)
    this.metaByKey = new Map(); // latest meta snapshot per song key
    this.devices = {};          // dev -> name
    this.metaF = new Map();     // songKey -> {field: {v, pri, ts, dev, seq}}
    this.overrides = new Map(); // songKey -> {values, art}
    this.shuffleProfiles = new Map();
    this.subs = new Map();
    this.positions = new Map();
    this.done = new Map();
    this.ana = new Map();       // songKey -> tempo / key / melody worked out on another device
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit(kind, e) { this.ver = (this.ver || 0) + 1; for (const fn of this.listeners) fn(kind, e); }

  songStat(k) {
    let s = this.stats.get(k);
    if (!s) this.stats.set(k, s = { plays: 0, skips: 0, secs: 0, first: 0, last: 0, fav: false, rating: 0 });
    return s;
  }

  apply(e) {
    this.counts[e.dev] = Math.max(this.counts[e.dev] || 0, e.seq || 0);
    if (!this.devices[e.dev]) this.devices[e.dev] = e.dev.slice(0, 6);
    switch (e.type) {
      case 'play': {
        const s = this.songStat(e.k);
        s.secs += e.d || 0;
        if (e.full) { s.plays++; s.last = Math.max(s.last, e.ts); s.first = s.first ? Math.min(s.first, e.ts) : e.ts; }
        else s.skips++;
        this.plays.push(e);
        if (e.m) this.metaByKey.set(e.k, e.m);
        break;
      }
      case 'fav': if (newer(e, this.favLww.get(e.k))) { this.favLww.set(e.k, e); this.songStat(e.k).fav = !!e.v; } break;
      case 'rate': if (newer(e, this.rateLww.get(e.k))) { this.rateLww.set(e.k, e); this.songStat(e.k).rating = ratingValue(e.v); } break;
      case 'pl': if (newer(e, this.playlists.get(e.id))) this.playlists.set(e.id, e); break;
      case 'smart': if (newer(e, this.smart.get(e.id))) this.smart.set(e.id, e); break;
      case 'device': this.devices[e.dev] = e.name; break;
      case 'meta': {
        let m = this.metaF.get(e.k);
        if (!m) this.metaF.set(e.k, m = {});
        // your own edits beat downloaded values, which beat values worked out from the audio
        const pri = e.src === 'user' ? 2 : e.src === 'auto' ? 0 : 1;
        for (const [f, v] of Object.entries(e.f || {})) {
          const cur = m[f];
          if (!cur || pri > cur.pri || (pri === cur.pri && newer(e, cur))) m[f] = { v, pri, ts: e.ts, dev: e.dev, seq: e.seq };
        }
        const values = {}, auto = [];
        let art = null;
        for (const [f, x] of Object.entries(m)) {
          if (x.v === null || x.v === undefined) continue;
          if (f === 'art') art = x.v; else { values[f] = x.v; if (x.pri === 0) auto.push(f); }
        }
        this.overrides.set(e.k, { values, art, auto });
        break;
      }
      case 'shp': if (newer(e, this.shuffleProfiles.get(e.id))) this.shuffleProfiles.set(e.id, e); break;
      case 'sub': if (newer(e, this.subs.get(e.id))) this.subs.set(e.id, e); break;
      case 'pos': if (newer(e, this.positions.get(e.k))) this.positions.set(e.k, e); break;
      case 'done': if (newer(e, this.done.get(e.k))) this.done.set(e.k, e); break;
      case 'ana':
        // song analysis from another device, so it needn't be worked out twice
        for (const [k, r] of Object.entries(e.items || {})) if (r && r.v) this.ana.set(k, r);
        break;
    }
  }

  async load() {
    const info = await api.get('/api/events/all');
    this.reset();
    this.self = info.self;
    const evs = info.events;
    evs.sort((a, b) => a.ts - b.ts);
    for (const e of evs) this.apply(e);
    this.emit('load');
  }

  // Pull only events we have not seen yet (after a sync or native playback).
  async refresh() {
    const have = await api.get('/api/events/have');
    let changed = false;
    for (const [dev, n] of Object.entries(have)) {
      const mine = this.counts[dev] || 0;
      if (n > mine) {
        const evs = await api.get('/api/events/get', { dev, after: mine });
        for (const e of evs) this.apply(e);
        changed = true;
      }
    }
    if (changed) this.emit('refresh');
    return changed;
  }

  async append(e) {
    e.ts = e.ts || Date.now();
    const res = await api.post('/api/events/append', e);
    Object.assign(e, res);
    this.apply(e);
    this.emit(e.type, e);
    return e;
  }

  // A song another device plays through this phone ("guest|…") isn't in this library: liking or rating it
  // goes to that device (where the song is), through this hook (set by the native player).
  setFav(k, v) {
    if (this.guestMark && String(k).startsWith('guest|')) return this.guestMark('fav', k, !!v);
    return this.append({ type: 'fav', k, v: !!v });
  }
  setRating(k, v) {
    if (this.guestMark && String(k).startsWith('guest|')) return this.guestMark('rate', k, ratingValue(v));
    return this.append({ type: 'rate', k, v: ratingValue(v) });
  }
  // Show the like and rating another device has for a song it plays through this one (not saved).
  seedMarks(k, m) {
    const st = this.songStat(k);
    st.fav = !!(m && m.fav); st.rating = ratingValue((m && m.rating) || 0);
    this.emit('fav'); this.emit('rate');
  }
  // A playlist lists songs by key. With each one goes a hint (title, artist, album, file name, length)
  // so another device whose copy of the song got a slightly different key (other tags, another file
  // name) still finds it. Hints for songs this device doesn't have are kept from before.
  savePlaylist(pl) {
    const items = pl.items || [];
    const old = Object.assign({}, (this.playlists.get(pl.id) || {}).hints || {}, pl.hints || {});
    const hints = {};
    for (const k of items) {
      const h = (this.songHint && this.songHint(k)) || old[k];
      if (h) hints[k] = h;
      else { const m = this.metaByKey.get(k); if (m) hints[k] = [m.ti || '', m.ar || '', m.al || '', '', 0]; }
    }
    return this.append({ type: 'pl', id: pl.id || newId(), name: pl.name, items, hints, del: !!pl.del });
  }
  saveSmart(sm) { return this.append({ type: 'smart', id: sm.id || newId(), name: sm.name, q: sm.q || '', sort: sm.sort || null, del: !!sm.del }); }
  editMeta(k, f, src = 'user') { return this.append({ type: 'meta', k, f, src }); }
  saveShuffleProfile(p) { return this.append({ type: 'shp', id: p.id || newId(), name: p.name, cfg: p.cfg, del: !!p.del }); }
  listShuffleProfiles() { return [...this.shuffleProfiles.values()].filter(p => !p.del).sort((a, b) => a.name.localeCompare(b.name)); }
  listSubs() { return [...this.subs.values()].filter(p => !p.del).sort((a, b) => (a.title || '').localeCompare(b.title || '')); }
  listPlaylists() { return [...this.playlists.values()].filter(p => !p.del).sort((a, b) => a.name.localeCompare(b.name)); }
  listSmart() { return [...this.smart.values()].filter(p => !p.del).sort((a, b) => a.name.localeCompare(b.name)); }
}

export function newId() {
  const a = new Uint8Array(8); crypto.getRandomValues(a);
  return Array.from(a, x => x.toString(16).padStart(2, '0')).join('');
}

export function metaSnapshot(s) {
  return { ti: s.title, ar: s.artist, al: s.album, aa: s.albumArtist, ge: s.genre || undefined, mo: s.mood || undefined, yr: s.year || undefined, du: Math.round(s.dur) || undefined, pod: s.podcast || undefined,
    ho: (s.podcast && s.host) || undefined, book: s.book || undefined };
}

// A listen counts as a play once you've heard half the song or four minutes
// (the usual scrobbling rule); anything 10 s or longer that falls short is a skip.
export function isFullPlay(listened, duration) {
  if (!duration) return listened >= 30;
  return listened >= Math.min(240, duration * 0.5);
}
