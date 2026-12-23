// Playback queue. Desktop (Linux/Windows/browser) plays through the Web Audio
// engine (gapless, crossfade, EQ); Android hands the queue to a native
// foreground service and mirrors its state here.
import * as api from './api.js';
import { metaSnapshot, isFullPlay } from './events.js';
import { findProfile, shuffleWith } from './smartshuffle.js';
import { WebAudioEngine } from './engine.js';

// how close to the end counts as finished: 30 s for long episodes, less for short ones
export const nearEnd = d => Math.min(30, Math.max(2, (d || 0) * 0.05));

export class Player {
  constructor(library, state, settings) {
    this.lib = library; this.state = state; this.settings = settings;
    this.list = [];    // source order
    this.order = [];   // play order (shuffled or not)
    this.pos = -1;
    this.shuffle = false;
    this.repeat = 'off'; // off | all | one
    this.volume = 1;
    this.speed = 1;      // podcasts / audiobooks only
    this.sleep = null;   // {mode: 'time'|'track'|'queue', at}
    this.pendingLap = null;
    this.listeners = new Set();
    this.sourceLabel = '';
    this.onLowQueue = null; // SmartDJ refill hook
    this.engine = api.isAndroid ? new NativeEngine(this) : new WebAudioEngine(this);
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit(what) { for (const fn of this.listeners) fn(what); }

  get current() { return this.order[this.pos] || null; }
  get playing() { return this.engine.playing; }
  get position() { return this.engine.position; }
  get duration() { return this.engine.duration || (this.current ? this.current.dur : 0); }
  upNext() { return this.order.slice(this.pos + 1); }
  profile() { return findProfile(this.state, this.settings.shuffleProfile || 'true'); }
  makeOrder(songs, opts) { return shuffleWith(this.profile(), songs, this.lib, opts); }

  // Start playing a list. index = song to start with (-1 = let shuffle pick).
  playList(songs, index = 0, { shuffle = this.shuffle, label = '' } = {}) {
    songs = songs.filter(Boolean);
    if (!songs.length) return;
    this.list = songs.slice();
    this.sourceLabel = label;
    this.shuffle = shuffle;
    this.pendingLap = null;
    if (shuffle) {
      this.order = this.makeOrder(songs, { first: index >= 0 ? songs[index] : null });
      this.pos = 0;
    } else {
      this.order = songs.slice();
      this.pos = Math.max(0, index);
    }
    this.queueChanged(true);
    this.emit('queue');
  }
  shuffleAll(songs, label) { this.playList(songs, -1, { shuffle: true, label }); this.emit('shuffled'); }

  setShuffle(on) {
    if (on === this.shuffle) return;
    this.shuffle = on;
    this.pendingLap = null;
    const cur = this.current;
    if (on) {
      this.order = this.makeOrder(this.list, { first: cur });
      this.pos = cur ? 0 : -1;
      this.emit('shuffled');
    } else {
      this.order = this.list.slice();
      this.pos = cur ? Math.max(0, this.order.indexOf(cur)) : -1;
    }
    this.queueChanged(false);
    this.emit('queue');
  }
  // Re-shuffle what's left with the current profile (after switching profiles).
  reshuffle() {
    if (!this.shuffle) return this.setShuffle(true);
    const cur = this.current;
    this.order = this.makeOrder(this.list, { first: cur });
    this.pos = cur ? 0 : -1;
    this.pendingLap = null;
    this.queueChanged(false);
    this.emit('queue'); this.emit('shuffled');
  }
  setRepeat(mode) { this.repeat = mode; this.pendingLap = null; this.engine.setModes(); this.emit('modes'); this.persist(); }
  cycleRepeat() { this.setRepeat({ off: 'all', all: 'one', one: 'off' }[this.repeat]); }

  // Pressing play on a podcast episode you've already finished goes on to the next unplayed one
  // in the queue (rather than playing the finished one again).
  toggle() {
    if (!this.current) return;
    if (this.engine.playing) { this.engine.pause(); return; }
    if (this.skipToUnplayed()) return;
    this.engine.play();
  }
  play() { if (this.current && !this.skipToUnplayed()) this.engine.play(); }
  heardEpisode(s) {
    if (!s || !s.podcast) return false;
    const d = this.state.done && this.state.done.get(s.key);
    if (d) return !!d.v;
    const p = this.state.positions && this.state.positions.get(s.key);
    return !!(p && s.dur && p.t >= s.dur - nearEnd(s.dur));
  }
  // the first episode at or after `from` in the queue you haven't finished (-1: none)
  unplayedFrom(from) {
    for (let i = from; i < this.order.length; i++) if (!this.heardEpisode(this.order[i])) return i;
    return -1;
  }
  skipToUnplayed() {
    if (this.repeat === 'one' || !this.heardEpisode(this.current)) return false;
    const i = this.unplayedFrom(this.pos + 1);
    if (i < 0) return false;
    this.pos = i;
    this.queueChanged(true, true, { manual: true });
    this.afterAdvance();
    return true;
  }
  pause() { this.engine.pause(); }
  seek(t) { this.engine.seek(Math.max(0, Math.min(t, (this.duration || 1e9) - 0.25))); this.emit('seek'); }
  setVolume(v) { this.volume = v; this.engine.setVolume(v); this.emit('volume'); this.persist(); }
  setSpeed(x) { this.speed = x; this.engine.setSpeed(x); this.emit('speed'); }
  applyAudioSettings() { this.engine.applySettings(this.settings); }

  // What plays after the current song when it ends by itself.
  computeNext() {
    if (!this.order.length) return null;
    if (this.repeat === 'one') return { pos: this.pos };
    if (this.sleep && this.sleep.mode === 'track') return null;
    if (this.sleep && this.sleep.mode === 'queue' && this.pos + 1 >= this.order.length) return null;
    if (this.current && this.current.podcast) {
      // podcasts move on to the next episode you haven't finished
      const i = this.unplayedFrom(this.pos + 1);
      if (i >= 0) return { pos: i };
      if (this.repeat !== 'all') return null;
    }
    if (this.pos + 1 < this.order.length) return { pos: this.pos + 1 };
    if (this.repeat === 'all') {
      if (!this.pendingLap) this.pendingLap = this.shuffle ? this.makeOrder(this.list, { avoidFirst: this.current }) : this.list.slice();
      return { pos: 0, order: this.pendingLap };
    }
    return null;
  }
  peekNext() {
    const n = this.computeNext();
    return n ? (n.order || this.order)[n.pos] : null;
  }
  // The engine already started the next song (gapless / crossfade): just move along.
  engineAdvanced() {
    const n = this.computeNext();
    if (!n) return;
    if (n.order) { this.order = n.order; this.pendingLap = null; this.emit('queue'); }
    this.pos = n.pos;
    this.emit('track');
    this.afterAdvance();
  }
  // The current song ended and nothing was scheduled after it.
  engineEnded() {
    if (this.sleep && (this.sleep.mode === 'track' || this.sleep.mode === 'queue')) { this.sleep = null; this.emit('sleep'); }
    const n = this.computeNext();
    if (!n) { this.engine.stopAtEnd(); this.emit('ended'); return; }
    if (n.order) { this.order = n.order; this.pendingLap = null; this.emit('queue'); }
    this.pos = n.pos;
    this.queueChanged(true);
    this.afterAdvance();
  }
  afterAdvance() {
    this.persist();
    if (this.onLowQueue && this.order.length - this.pos < 6) this.onLowQueue(this);
  }

  next() {
    // Android: the native player moves on itself (as it does for the notification, the widget and a
    // headset), so the app's buttons can't disagree with it about where in the queue it is
    if (this.engine.skip) { if (this.order.length || this.engine.playing) this.engine.skip(1); return; }
    if (!this.order.length) return;
    const unplayed = this.current && this.current.podcast ? this.unplayedFrom(this.pos + 1) : -1;
    if (unplayed >= 0) this.pos = unplayed;
    else if (this.pos + 1 < this.order.length) this.pos++;
    else if (this.repeat === 'all') {
      this.order = this.pendingLap || (this.shuffle ? this.makeOrder(this.list, { avoidFirst: this.current }) : this.list.slice());
      this.pendingLap = null;
      this.pos = 0;
      this.emit('queue');
    } else { this.engine.pause(); this.engine.seek(0); this.emit('ended'); return; }
    this.queueChanged(true, true, { manual: true });
    this.afterAdvance();
  }
  prev() {
    if (this.engine.skip) { if (this.order.length || this.engine.playing) this.engine.skip(-1); return; }
    if (this.engine.position > 3 || this.pos <= 0) { this.engine.seek(0); this.emit('seek'); return; }
    this.pos--;
    this.queueChanged(true, true, { manual: true });
  }
  jump(i) { if (i >= 0 && i < this.order.length) { this.pos = i; this.queueChanged(true, true, { manual: true }); } }

  playNext(songs) {
    if (!this.order.length) return this.playList(songs, 0, { shuffle: false });
    this.order.splice(this.pos + 1, 0, ...songs);
    this.list.push(...songs.filter(s => !this.list.includes(s)));
    this.queueChanged(false); this.emit('queue');
  }
  addToQueue(songs) {
    if (!this.order.length) return this.playList(songs, 0, { shuffle: false });
    this.order.push(...songs);
    this.list.push(...songs.filter(s => !this.list.includes(s)));
    this.queueChanged(false); this.emit('queue');
  }
  removeAt(i) {
    if (i === this.pos || i < 0 || i >= this.order.length) return;
    this.order.splice(i, 1);
    if (i < this.pos) this.pos--;
    this.queueChanged(false); this.emit('queue');
  }
  move(from, to) {
    if (from === this.pos || to <= this.pos || from <= this.pos) return;
    const [s] = this.order.splice(from, 1);
    this.order.splice(to, 0, s);
    this.queueChanged(false); this.emit('queue');
  }
  clearUpNext() { this.order = this.order.slice(0, this.pos + 1); this.queueChanged(false); this.emit('queue'); }

  // trackChanged: the current song differs, so (re)load it in the engine.
  queueChanged(trackChanged, autoplay = true, opts = {}) {
    // songs from plugins: asked where they play from first (js/plugins.js), then on to the engine
    const wait = this.prepare ? this.prepare(this.order, this.pos) : null;
    if (wait) {
      const gen = this._prep = (this._prep || 0) + 1;
      if (trackChanged) this.emit('track');
      wait.then(() => { if (gen === this._prep) this._queueChanged(trackChanged, autoplay, opts, true); });
      return;
    }
    this._queueChanged(trackChanged, autoplay, opts);
  }
  _queueChanged(trackChanged, autoplay, opts, told = false) {
    if (!trackChanged) this.pendingLap = null;
    const s = this.current;
    let startAt = opts.startAt || 0;
    if (trackChanged && s && (s.podcast || s.book) && !opts.startAt) startAt = this.resumePoint(s);
    this.engine.sync(trackChanged, autoplay, startAt, opts);
    if (trackChanged && !told) this.emit('track');
    this.persist();
  }

  // ---- sleep timer ----
  setSleep(mode, minutes = 0) {
    this.sleep = mode ? { mode, at: mode === 'time' ? Date.now() + minutes * 60000 : 0, minutes } : null;
    this.engine.setSleep(this.sleep);
    this.emit('sleep');
  }
  sleepFired() { this.sleep = null; this.emit('sleep'); this.emit('state'); }

  // ---- podcasts and audiobooks: remember where you stopped ----
  resumes(s) {
    if (!s) return false;
    if (s.podcast) return this.settings.resumePodcasts !== false;
    if (s.book) return this.settings.resumeBooks !== false;
    return false;
  }
  resumePoint(s) {
    if (!this.resumes(s)) return 0;
    const p = this.state.positions.get(s.key);
    const done = this.state.done.get(s.key);
    if (done && done.v) return 0;
    return p && p.t > 5 && (!s.dur || p.t < s.dur - nearEnd(s.dur)) ? p.t : 0;
  }
  savePosition(s, t, final = false) {
    if (!s || !(s.podcast || s.book) || !this.state.append) return;
    const last = this.state.positions.get(s.key);
    if (!final && last && Math.abs(last.t - t) < 30) return;
    this.state.append({ type: 'pos', k: s.key, t: Math.round(t) }).catch(() => {});
    if (s.dur && t > s.dur - nearEnd(s.dur)) this.state.append({ type: 'done', k: s.key, v: true }).catch(() => {});
  }

  // A listen just finished (desktop engine). Counts as a play past half the song or 4 minutes.
  logListen(song, secs, ended) {
    if (!song || secs < 10) return;
    const dur = song.dur || 0;
    const full = isFullPlay(secs, dur) || (ended && secs >= dur * 0.5);
    this.state.append({ type: 'play', k: song.key, ts: Date.now() - Math.round(secs * 1000), d: Math.round(secs), full, m: metaSnapshot(song) }).catch(() => {});
  }

  // ---- persistence of the queue between launches ----
  persist() {
    clearTimeout(this._pt);
    this._pt = setTimeout(() => {
      const keep = s => !s.remote;
      api.save('state.json', {
        list: this.list.filter(keep).map(s => s.p), order: this.order.filter(keep).map(s => s.p), pos: this.order.slice(0, this.pos).filter(keep).length,
        position: this.engine.position || 0, shuffle: this.shuffle, repeat: this.repeat, volume: this.volume,
        label: this.sourceLabel,
      }).catch(() => {});
    }, 800);
  }
  async restore() {
    const st = await api.load('state.json', null);
    this.applyAudioSettings();
    if (!st) return;
    const get = p => this.lib.byPath.get(p);
    this.list = (st.list || []).map(get).filter(Boolean);
    this.order = (st.order || []).map(get).filter(Boolean);
    this.shuffle = !!st.shuffle; this.repeat = st.repeat || 'off'; this.volume = st.volume ?? 1;
    this.sourceLabel = st.label || '';
    this.pos = Math.min(st.pos ?? -1, this.order.length - 1);
    this.engine.setVolume(this.volume);
    if (await this.engine.adopt()) { this.emit('track'); this.emit('queue'); return; }
    if (this.current) {
      this.engine.sync(true, false, st.position || 0);
      this.emit('track'); this.emit('queue');
    }
  }
}

// A song-shaped object for something playing that isn't in the library (built from the native item).
function standIn(it, remoteByUrl) {
  const m = it.m || {};
  const remote = /^https?:/i.test(it.p || '');
  const title = it.title || m.ti || (it.p || '').split(/[\\/]/).pop() || 'Unknown';
  const artist = it.artist || m.ar || '';
  const album = it.album || m.al || '';
  const s = {
    p: it.p, url: remote ? it.p : undefined, remote, podcast: !!(m.pod || (it.pod && !m.book)), book: !!m.book, key: it.k || it.p,
    title, artist, artists: artist ? [artist] : [], album, albumArtist: m.aa || artist, albumKey: it.ak || ('pod|' + album),
    genre: m.ge || '', genres: m.ge ? String(m.ge).split(/\s*[;/,]\s*/) : [], moods: [], mood: '', year: m.yr || 0,
    dur: it.dur || m.du || 0, track: 0, disc: 0, bpm: 0, file: title, dir: '', t: {}, image: /^https?:/i.test(it.art || '') ? it.art : '',
    artOverride: it.art || null, artCache: it.artCache || null, cv: it.cv || null, codec: remote ? 'Stream' : '', composer: '', comment: '',
    host: m.ho || '', standIn: true,
  };
  if (remote && remoteByUrl) remoteByUrl.set(s.p, s);
  return s;
}

// ---------------- Android native engine ----------------
// The native player tells the page when anything changes (window.__muzEvent('player')), so the page
// doesn't keep asking. While playing, the position is worked out from the last report and the clock
// (the screen still moves twice a second, without crossing to Java); a real check every few seconds
// keeps it honest. Taps show their result at once.
class NativeEngine {
  constructor(player) {
    this.p = player;
    this.n = window.MuziqNative;
    this.st = { playing: false, pos: 0, dur: 0, index: -1, version: 0, at: performance.now() };
    this.version = 0;
    this.timer = 0;
    this.lastPoll = 0;
    this.hold = 0;        // until then, a report that contradicts a tap is too early to believe
    window.__muzEvent = (name) => {
      this.poll(name === 'player');
      if (name === 'events' || name === 'resume') this.p.state.refresh();
      if (name !== 'player') window.dispatchEvent(new CustomEvent('muz-native', { detail: name }));
    };
    document.addEventListener('visibilitychange', () => { if (!document.hidden) this.poll(true); this.schedule(); });
    // Likes and ratings: the song another device plays through this phone is that device's, so they go
    // there; and a change here shows on the device this phone plays on.
    const st = this.p.state;
    st.guestMark = (kind, k, v) => {
      const s = st.songStat(k);
      if (kind === 'fav') s.fav = v; else s.rating = v;
      st.emit(kind);
      this.cmd('mark', { kind, v });
      return Promise.resolve({ type: kind, k, v });
    };
    const marks = k => { const s = st.songStat(k); this.cmd('marks', { k, fav: !!s.fav, rating: s.rating || 0 }); };
    st.on((kind, e) => {
      if ((kind === 'fav' || kind === 'rate') && e && e.k && !String(e.k).startsWith('guest|')) marks(e.k);
      else if (kind === 'refresh' || kind === 'load') {
        this.seedGuest();
        const c = this.p.current;
        if (c && c.key && !String(c.key).startsWith('guest|')) marks(c.key);
      }
    });
    this.poll(true);
  }
  seedGuest() { for (const [k, m] of this.guestSeed || []) this.p.state.seedMarks(k, m); }
  get playing() { return this.st.playing; }
  get position() {
    const s = this.st;
    if (!s.playing) return s.pos;
    const cur = this.p.current;
    const rate = cur && (cur.podcast || cur.book) ? (this.p.speed || 1) : 1;
    const t = s.pos + (performance.now() - s.at) / 1000 * rate;
    return s.dur ? Math.min(s.dur, t) : t;
  }
  get duration() { return this.st.dur; }
  schedule() {
    const want = this.st.playing && !document.hidden;
    if (want && !this.timer) this.timer = setInterval(() => this.beat(), 500);
    if (!want && this.timer) { clearInterval(this.timer); this.timer = 0; }
  }
  beat() {
    if (performance.now() - this.lastPoll > 3000) this.poll(true);
    else this.p.emit('time');
  }
  cmd(c, arg) { try { this.n.player(c, JSON.stringify(arg ?? null)); } catch (e) { console.error(e); } }
  // optimistic: the button changes now; the player's notice confirms it a moment later
  play() { this.st = { ...this.st, playing: true, at: performance.now() }; this.hold = performance.now() + 1500; this.p.emit('state'); this.schedule(); this.cmd('play'); }
  pause() { this.st = { ...this.st, pos: this.position, playing: false, at: performance.now() }; this.hold = performance.now() + 1500; this.p.emit('state'); this.schedule(); this.cmd('pause'); }
  seek(t) { this.st = { ...this.st, pos: t, at: performance.now() }; this.hold = Math.max(this.hold, performance.now() + 600); this.p.emit('time'); this.cmd('seek', t); }
  stopAtEnd() { /* native handles the end of the queue itself */ }
  // Next / Previous run in the native player; its notice (a few ms later) brings the new song here
  skip(dir) { this.hold = 0; this.cmd(dir > 0 ? 'next' : 'prev'); }
  setVolume(v) { this.cmd('volume', v); }
  setSpeed(x) { this.cmd('speed', x); }
  setSleep(sl) { this.cmd('sleep', sl ? { mode: sl.mode, at: sl.at, fade: true } : null); }
  setModes() { this.cmd('modes', { shuffle: this.p.shuffle, repeat: this.p.repeat }); }
  applySettings(s) {
    this.cmd('audio', { crossfade: +s.crossfade || 0, smartCrossfade: s.smartCrossfade !== false, eq: s.eq || null });
  }
  item(s) {
    return { p: s.remote ? (s.url || s.p) : s.p, k: s.key, title: s.title, artist: s.artist, album: s.album, dur: s.dur, pic: s.t && s.t.pic || null,
      cv: s.cv || null, art: s.artOverride || (s.plugin && /^https?:/i.test(s.image || '') ? s.image : null), artCache: s.artCache || null, m: metaSnapshot(s), pod: !!(s.podcast || s.book), disc: s.disc || 0, track: s.track || 0, ak: s.albumKey,
      resume: (s.podcast || s.book) ? this.p.resumePoint(s) : 0,
      fv: !!this.p.state.songStat(s.key).fav, rt: this.p.state.songStat(s.key).rating || 0,
      done: !!(s.podcast ? this.p.heardEpisode(s) : s.book && this.p.state.done.get(s.key) && this.p.state.done.get(s.key).v) };
  }
  sync(trackChanged, autoplay = true, startAt = 0) {
    const sig = this.p.order.length + ':' + this.p.order.map(s => s.url || s.p).join('\n') + ':' + this.p.repeat;
    const play = trackChanged ? autoplay : null;
    if (sig === this.sentSig) {
      this.cmd('jump', { index: this.p.pos, play, startAt });
      return;
    }
    this.sentSig = sig;
    this.cmd('queue', { items: this.p.order.map(s => this.item(s)), index: this.p.pos, play, startAt, shuffle: this.p.shuffle, repeat: this.p.repeat });
  }
  async adopt() {
    try {
      const q = JSON.parse(this.n.playerQueue());
      if (!q || !q.items || !q.items.length) return false;
      this.adoptQueue(q);
      return true;
    } catch (e) { return false; }
  }
  // Take over the queue the native player has (it may have been started from the widget or the
  // notification while the app was closed). Anything not in the library — a podcast episode, say — gets
  // a stand-in made from what the player knows about it, so Now playing always shows what's playing.
  adoptQueue(q) {
    if (!q || !q.items || !q.items.length) return;
    const full = q.full || [];
    const songs = q.items.map((p, i) => this.p.lib.byPath.get(p) || (this.p.remoteByUrl && this.p.remoteByUrl.get(p))
      || (full[i] && full[i].k && this.p.lib.byKey.get(full[i].k)) || standIn(full[i] || { p }, this.p.remoteByUrl));
    this.p.order = songs;
    // the song another device plays through this phone: show that device's like and rating for it
    // (again after the saved state loads or refreshes, which would put this phone's own back)
    this.guestSeed = full.map((f, i) => f && f.gm && songs[i] ? [songs[i].key, f.gm] : null).filter(Boolean);
    this.seedGuest();
    this.sentSig = songs.length + ':' + songs.map(s => s.p).join('\n') + ':' + (q.repeat || this.p.repeat);
    if (!this.p.list.length) this.p.list = songs.slice();
    this.p.pos = Math.min(q.index, songs.length - 1);
    this.p.shuffle = !!q.shuffle; this.p.repeat = q.repeat || this.p.repeat;
  }
  poll(fromNative = false) {
    let s;
    try { s = JSON.parse(this.n.playerState()); } catch (e) { return; }
    const prev = this.st;
    const now = performance.now();
    this.lastPoll = now;
    s.at = now;
    // a check that lands before the player has acted on a tap: keep showing the tap's result
    if (now < this.hold && !fromNative) { s.playing = prev.playing; s.pos = this.position; }
    if (fromNative) this.hold = 0;
    this.st = s;
    if (s.version !== prev.version && s.version !== this.version) {
      try { this.adoptQueue(JSON.parse(this.n.playerQueue())); } catch (e) { /* ignore */ }
      this.version = s.version;
      this.p.emit('queue');
      this.p.emit('track');
    }
    if (s.index !== this.p.pos && s.index >= 0 && s.index < this.p.order.length) { this.p.pos = s.index; this.p.emit('track'); this.p.afterAdvance(); }
    if (s.playing !== prev.playing) { this.p.emit('state'); this.schedule(); }
    if ((s.sleepAt || 0) !== (prev.sleepAt || 0) || !!s.sleepMode !== !!prev.sleepMode) {
      if (!s.sleepMode && this.p.sleep) this.p.sleepFired();
    }
    if (s.events && s.events !== prev.events) this.p.state.refresh();
    if ((s.gw || 0) !== (prev.gw || 0)) this.p.emit('wave');      // the device we play for sent its song's waveform
    if (s.notice) this.p.emit('notice');                          // something to tell you (shown once)
    this.p.emit('time');
  }
}
