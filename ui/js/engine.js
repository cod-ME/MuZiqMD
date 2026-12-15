// Desktop audio engine (Linux, Windows, browser) on the Web Audio API.
//  - Gapless: songs are decoded ahead and the next one is scheduled to start on
//    the exact sample the current one ends, with encoder padding trimmed
//    (LAME/iTunes gapless info), so albums play without a gap or a click.
//  - Crossfade (optional): equal-power fade over N seconds; can stay gapless
//    for consecutive tracks of the same album.
//  - 10-band equaliser + preamp, sleep-timer fade, podcast speed.
// Long files (podcasts, mixes over 25 min) stream through a media element instead.
import * as api from './api.js';

export const EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000];
export const EQ_PRESETS = {
  Flat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  'Bass boost': [6, 5, 4, 2, 0, 0, 0, 0, 0, 0],
  'Bass cut': [-6, -5, -3, -1, 0, 0, 0, 0, 0, 0],
  'Treble boost': [0, 0, 0, 0, 0, 1, 2, 4, 5, 6],
  Vocal: [-2, -2, -1, 1, 3, 4, 3, 1, 0, -1],
  Rock: [4, 3, 1, -1, -2, -1, 1, 3, 4, 4],
  Pop: [-1, 1, 3, 4, 3, 0, -1, -1, 1, 2],
  Jazz: [3, 2, 1, 2, -1, -1, 0, 1, 2, 3],
  Classical: [4, 3, 2, 1, 0, 0, 0, 2, 3, 4],
  Electronic: [5, 4, 1, 0, -2, 1, 0, 1, 4, 5],
  'Hip-hop': [5, 4, 2, 3, -1, -1, 1, 0, 2, 3],
  Loudness: [5, 3, 0, 0, -1, 0, -1, 0, 3, 5],
  'Spoken word': [-4, -3, -1, 1, 3, 4, 4, 2, 0, -3],
};
const STREAM_OVER = 25 * 60; // seconds
const PREPARE_AHEAD = 40;    // decode the next song this many seconds before the end

export class WebAudioEngine {
  constructor(player) {
    this.p = player;
    const AC = window.AudioContext || window.webkitAudioContext;
    this.ctx = new AC({ latencyHint: 'playback' });
    const c = this.ctx;
    this.bus = c.createGain();      // songs mix here
    this.preamp = c.createGain();
    this.bands = EQ_FREQS.map((f, i) => {
      const b = c.createBiquadFilter();
      b.type = i === 0 ? 'lowshelf' : i === EQ_FREQS.length - 1 ? 'highshelf' : 'peaking';
      b.frequency.value = f; b.Q.value = 1.1; b.gain.value = 0;
      return b;
    });
    this.limiter = c.createDynamicsCompressor();
    Object.assign(this.limiter, {});
    this.limiter.threshold.value = -1; this.limiter.knee.value = 0; this.limiter.ratio.value = 20;
    this.limiter.attack.value = 0.002; this.limiter.release.value = 0.12;
    this.fader = c.createGain();    // sleep-timer fade and click-free pause
    this.master = c.createGain();   // volume
    let node = this.bus;
    for (const n of [this.preamp, ...this.bands, this.limiter, this.fader, this.master]) { node.connect(n); node = n; }
    // In the Windows/Electron app the sound goes through an <audio> element so
    // the system media controls and media keys see MuZiqMD.
    if (window.muzDesktop && window.muzDesktop.mediaOutput) {
      const dest = c.createMediaStreamDestination();
      node.connect(dest);
      this.out = new Audio();
      this.out.srcObject = dest.stream;
    } else node.connect(c.destination);

    this.cur = null;  // {song, mode, src|el, gain, buf, ts, dur, startCtx, offset, listened, lastPos}
    this.nxt = null;  // scheduled next (buffer mode only)
    this.cache = new Map(); // path -> Promise<decoded>
    this.paused = true;
    this.cfg = { crossfade: 0, smart: true, skipFade: true };
    this.sleepState = null;
    setInterval(() => this.tick(), 250);
    window.addEventListener('beforeunload', () => this.finishListen(this.cur, false));
    this.setupMediaSession();
  }

  // ---------- state ----------
  get playing() { return !this.paused && !!this.cur; }
  get position() {
    const k = this.cur;
    if (!k) return 0;
    if (k.mode === 'stream') return k.el.currentTime || 0;
    if (!k.startCtx) return k.offset;
    return Math.min(k.dur, Math.max(0, this.ctx.currentTime - k.startCtx + k.offset));
  }
  get duration() { const k = this.cur; return k ? (k.mode === 'stream' ? (isFinite(k.el.duration) ? k.el.duration : k.song.dur) : k.dur) : 0; }

  // ---------- settings ----------
  applySettings(s) {
    this.cfg = { crossfade: Math.max(0, Math.min(12, +s.crossfade || 0)), smart: s.smartCrossfade !== false, skipFade: s.skipFade !== false };
    const eq = s.eq || {};
    const on = !!eq.on;
    const gains = eq.gains || EQ_PRESETS.Flat;
    this.bands.forEach((b, i) => this.setParam(b.gain, on ? (gains[i] || 0) : 0));
    this.setParam(this.preamp.gain, on ? Math.pow(10, (eq.preamp || 0) / 20) : 1);
    this.cancelNext(); // crossfade length may have changed
  }
  // Smooth while playing; immediate while paused (a suspended clock would freeze the ramp).
  setParam(param, v) {
    if (this.ctx.state === 'running') param.setTargetAtTime(v, this.ctx.currentTime, 0.03);
    else { param.cancelScheduledValues(0); param.value = v; }
  }
  setVolume(v) { this.setParam(this.master.gain, v * v); }
  // the visualiser: loudness of n frequency bands (0..1, log-spaced) of what's playing now
  levels(n) {
    if (!this.analyser) {
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 2048;
      this.analyser.smoothingTimeConstant = 0.5;
      this.fader.connect(this.analyser);
      this.fbuf = new Uint8Array(this.analyser.frequencyBinCount);
    }
    if (!this.playing) return new Array(n).fill(0);
    this.analyser.getByteFrequencyData(this.fbuf);
    const nyq = this.ctx.sampleRate / 2, bins = this.fbuf.length, out = new Array(n);
    for (let i = 0; i < n; i++) {
      const f0 = 35 * Math.pow(16000 / 35, i / n), f1 = 35 * Math.pow(16000 / 35, (i + 1) / n);
      const a = Math.max(1, Math.floor(f0 / nyq * bins)), b = Math.max(a + 1, Math.floor(f1 / nyq * bins));
      let m = 0; for (let k = a; k < b && k < bins; k++) m = Math.max(m, this.fbuf[k]);
      out[i] = m / 255;
    }
    return out;
  }
  setSpeed(x) { if (this.cur && this.cur.mode === 'stream') this.cur.el.playbackRate = x; }
  setModes() { this.cancelNext(); this.report(); }
  setSleep(sl) { this.sleepState = sl; this.fader.gain.cancelScheduledValues(this.ctx.currentTime); this.fader.gain.setTargetAtTime(1, this.ctx.currentTime, 0.05); this.cancelNext(); }
  async adopt() { return false; }

  // ---------- loading ----------
  srcUrl(song) {
    if (song.remote) return api.url('/api/proxy', { url: song.url });
    return api.mediaUrl(song.p);
  }
  isStream(song) { return song.remote || song.podcast || (song.dur || 0) > STREAM_OVER; }

  decode(song) {
    let pr = this.cache.get(song.p);
    if (pr) return pr;
    pr = (async () => {
      const r = await fetch(this.srcUrl(song));
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const buf = await this.ctx.decodeAudioData(await r.arrayBuffer());
      // Trim encoder priming/padding when the decoder left it in (true gapless).
      const R = buf.sampleRate, gl = song.t && song.t.gl, F = (song.t && song.t.sampleRate) || R;
      let ts = 0, te = 0;
      if (gl && gl.valid) {
        const valid = Math.round(gl.valid * R / F);
        const extra = buf.length - valid;
        if (extra > R * 0.004) { ts = Math.min(Math.round(gl.pre * R / F), extra); te = extra - ts; }
      }
      return { buf, ts: ts / R, dur: (buf.length - ts - te) / R };
    })();
    this.cache.set(song.p, pr);
    pr.catch(() => this.cache.delete(song.p));
    // keep memory bounded: current + next + one spare
    while (this.cache.size > 3) {
      const k = [...this.cache.keys()].find(k => k !== song.p && (!this.cur || k !== this.cur.song.p) && (!this.nxt || k !== this.nxt.song.p));
      if (!k) break;
      this.cache.delete(k);
    }
    return pr;
  }

  // Player asks for the current song to (re)load.
  sync(trackChanged, autoplay = true, startAt = 0, opts = {}) {
    if (!trackChanged) { this.cancelNext(); this.report(); return; }
    const song = this.p.current;
    const old = this.cur;
    this.cancelNext();
    if (old) {
      this.finishListen(old, false);
      this.stopVoice(old, opts.manual && this.cfg.skipFade ? 0.25 : 0.03);
    }
    this.cur = null;
    if (!song) { this.paused = true; this.p.emit('state'); return; }
    this.loadToken = (this.loadToken || 0) + 1;
    const token = this.loadToken;
    this.paused = !autoplay;
    if (this.isStream(song)) this.startStream(song, startAt, autoplay);
    else {
      this.cur = { song, mode: 'buffer', offset: startAt, startCtx: 0, dur: song.dur || 0, listened: 0, lastPos: startAt, loading: true };
      this.decode(song).then(d => {
        if (token !== this.loadToken) return;
        Object.assign(this.cur, { buf: d.buf, ts: d.ts, dur: d.dur, loading: false });
        if (!this.paused) this.startBuffer(this.cur, this.ctx.currentTime + 0.02, startAt, 0);
        this.p.emit('time'); this.report();
      }).catch(err => {
        if (token !== this.loadToken) return;
        // Decoder couldn't handle it: let the media element try.
        console.warn('decode failed, streaming instead', err);
        this.startStream(song, startAt, !this.paused);
      });
    }
    this.updateMediaSession(song);
    this.p.emit('state');
    this.report();
  }

  startBuffer(k, when, offset, fadeIn) {
    const c = this.ctx;
    const src = c.createBufferSource();
    src.buffer = k.buf;
    const g = c.createGain();
    src.connect(g); g.connect(this.bus);
    if (fadeIn > 0) {
      g.gain.setValueAtTime(0, when);
      g.gain.setValueCurveAtTime(equalPower(true), when, fadeIn);
    }
    const off = Math.min(Math.max(0, offset), Math.max(0, k.dur - 0.01));
    src.start(when, k.ts + off, k.dur - off);
    Object.assign(k, { src, gain: g, startCtx: when, offset: off, lastPos: off });
    src.onended = () => this.onVoiceEnded(k);
    if (this.ctx.state === 'suspended') this.ctx.resume();
    this.fadeIn();
    if (this.out) this.out.play().catch(() => {});
  }

  startStream(song, startAt, autoplay) {
    const el = new Audio();
    el.preload = 'auto';
    el.src = this.srcUrl(song);
    el.playbackRate = song.podcast ? this.p.speed : 1;
    el.preservesPitch = true;
    const node = this.ctx.createMediaElementSource(el);
    const g = this.ctx.createGain();
    node.connect(g); g.connect(this.bus);
    const k = { song, mode: 'stream', el, gain: g, node, listened: 0, lastPos: startAt, dur: song.dur || 0 };
    this.cur = k;
    if (startAt) el.addEventListener('loadedmetadata', () => { el.currentTime = startAt; }, { once: true });
    el.addEventListener('ended', () => { if (this.cur === k) { this.finishListen(k, true); this.p.savePosition(k.song, k.dur || el.duration || 0, true); this.cur = null; this.p.engineEnded(); } });
    el.addEventListener('error', () => {
      if (this.cur !== k) return;
      this.p.emit({ error: 'Can’t play ' + (song.file || song.title) + '. This format may need extra codecs (gst-libav on Linux).' });
      if (this.p.pos + 1 < this.p.order.length) setTimeout(() => { if (this.cur === k) this.p.next(); }, 1200);
    });
    el.addEventListener('loadedmetadata', () => this.p.emit('time'));
    if (autoplay) { this.paused = false; this.resumeCtx(); el.play().catch(e => this.p.emit({ error: 'Playback blocked: ' + e.message })); }
  }

  stopVoice(k, fade = 0.03) {
    if (!k) return;
    const t = this.ctx.currentTime;
    try {
      if (k.gain) { k.gain.gain.cancelScheduledValues(t); k.gain.gain.setValueAtTime(k.gain.gain.value, t); k.gain.gain.linearRampToValueAtTime(0, t + fade); }
      if (k.mode === 'stream') {
        if (k.podcastSaved !== true) this.p.savePosition(k.song, k.el.currentTime, true);
        setTimeout(() => { k.el.pause(); k.el.removeAttribute('src'); k.el.load(); try { k.node.disconnect(); } catch (e) { /* ignore */ } }, fade * 1000 + 30);
      } else if (k.src) {
        k.src.onended = null;
        k.src.stop(t + fade + 0.01);
      }
    } catch (e) { /* already stopped */ }
  }

  // ---------- gapless / crossfade scheduling ----------
  cancelNext() {
    const n = this.nxt;
    this.nxt = null;
    if (n && n.src) { n.src.onended = null; try { n.src.stop(); } catch (e) { /* not started */ } }
    if (n && n.src && this.cur && this.cur.gain) {
      // undo a crossfade fade-out that was already scheduled on the current song
      const g = this.cur.gain.gain, t = this.ctx.currentTime;
      g.cancelScheduledValues(t); g.setValueAtTime(1, t);
    }
  }
  crossfadeFor(a, b) {
    const cf = this.cfg.crossfade;
    if (!cf) return 0;
    if (this.cfg.smart && a.albumKey === b.albumKey && b.track && a.track && b.track === a.track + 1 && (a.disc || 0) === (b.disc || 0)) return 0;
    return Math.min(cf, (a.dur || 0) / 3, (b.dur || 0) / 3);
  }
  async prepareNext() {
    const k = this.cur;
    const song = this.p.peekNext();
    if (!song || this.isStream(song)) { this.nxt = { song, none: true }; return; }
    this.nxt = { song, pending: true };
    const marker = this.nxt;
    let d;
    try { d = await this.decode(song); } catch (e) { if (this.nxt === marker) this.nxt = { song, none: true }; return; }
    if (this.nxt !== marker || this.cur !== k || !k.startCtx) return;
    const cf = this.crossfadeFor(k.song, song);
    const end = k.startCtx + (k.dur - k.offset);     // exact moment the current song ends
    let when = end - cf;
    if (when < this.ctx.currentTime + 0.05) { this.nxt = { song, none: true }; return; } // too late; plain switch on end
    const n = { song, mode: 'buffer', buf: d.buf, ts: d.ts, dur: d.dur, listened: 0, lastPos: 0, cf };
    this.startBuffer(n, when, 0, cf);
    if (cf > 0) {
      const g = k.gain.gain;
      g.setValueAtTime(1, when);
      g.setValueCurveAtTime(equalPower(false), when, cf);
    }
    n.switchAt = when + cf / 2;
    this.nxt = n;
  }

  onVoiceEnded(k) {
    if (k !== this.cur) return;
    // Natural end with nothing scheduled.
    if (this.nxt && this.nxt.src) return this.promote();
    this.finishListen(k, true);
    this.cur = null;
    this.p.engineEnded();
  }
  promote() {
    const old = this.cur, n = this.nxt;
    this.finishListen(old, true);
    this.nxt = null;
    this.cur = n;
    n.offset = 0;
    this.p.engineAdvanced();
    this.updateMediaSession(n.song);
    this.report();
  }

  // ---------- transport ----------
  resumeCtx() { if (this.ctx.state !== 'running') this.ctx.resume().catch(() => {}); }
  fadeIn() { const g = this.fader.gain, t = this.ctx.currentTime; g.cancelScheduledValues(t); g.setValueAtTime(g.value, t); g.linearRampToValueAtTime(1, t + 0.04); }
  play() {
    const k = this.cur;
    if (!k) { if (this.p.current) this.sync(true, true, 0); return; }
    this.paused = false;
    this.resumeCtx();
    this.fadeIn();
    if (k.mode === 'stream') k.el.play().catch(() => {});
    else if (!k.startCtx && !k.loading) this.startBuffer(k, this.ctx.currentTime + 0.02, k.offset, 0);
    if (this.out) this.out.play().catch(() => {});
    this.p.emit('state'); this.report();
  }
  pause() {
    this.paused = true;
    const k = this.cur;
    const g = this.fader.gain, t = this.ctx.currentTime;
    g.cancelScheduledValues(t); g.setValueAtTime(g.value, t); g.linearRampToValueAtTime(0, t + 0.04);
    setTimeout(() => {
      if (!this.paused) return;
      if (k && k.mode === 'stream') { k.el.pause(); this.p.savePosition(k.song, k.el.currentTime, true); }
      else this.ctx.suspend().catch(() => {});
      if (this.out) this.out.pause();
    }, 50);
    this.p.emit('state'); this.report(); this.p.persist();
  }
  stopAtEnd() {
    this.paused = true;
    this.cur = null;
    this.p.pos = Math.max(0, this.p.pos);
    // Leave the last song loaded at the start so Play restarts it.
    const s = this.p.current;
    if (s) this.sync(true, false, 0);
    this.p.emit('state');
  }
  seek(t) {
    const k = this.cur;
    if (!k) return;
    this.cancelNext();
    if (k.mode === 'stream') { k.el.currentTime = t; k.lastPos = t; this.report(true); return; }
    if (!k.startCtx || k.loading) { k.offset = t; k.lastPos = t; return; }
    this.stopVoice(k, 0.02);
    const fresh = { ...k, src: null, gain: null, startCtx: 0 };
    this.cur = fresh;
    fresh.lastPos = t;
    if (this.paused) { fresh.offset = t; return; }
    this.startBuffer(fresh, this.ctx.currentTime + 0.03, t, 0.02);
    this.report(true);
  }

  // ---------- housekeeping every 250 ms ----------
  tick() {
    const k = this.cur;
    if (k && !this.paused) {
      const pos = this.position;
      const d = pos - k.lastPos;
      if (d > 0 && d < 1.5) k.listened += d * (k.mode === 'stream' ? 1 / Math.max(0.5, k.el.playbackRate || 1) : 1);
      k.lastPos = pos;
      if (k.mode === 'stream' && k.song.podcast && (!k.saveAt || Date.now() > k.saveAt)) { k.saveAt = Date.now() + 120000; if (k.listened > 5) this.p.savePosition(k.song, pos); }
      if (k.mode === 'buffer' && k.startCtx && !this.nxt && k.dur - pos < PREPARE_AHEAD) this.prepareNext();
      if (this.nxt && this.nxt.switchAt && this.ctx.currentTime >= this.nxt.switchAt) this.promote();
      this.p.emit('time');
    }
    this.sleepTick();
  }

  sleepTick() {
    const sl = this.sleepState;
    if (!sl || sl.mode !== 'time' || this.paused) return;
    const left = (sl.at - Date.now()) / 1000;
    const g = this.fader.gain, t = this.ctx.currentTime;
    if (left <= 0) {
      this.sleepState = null;
      this.pause();
      setTimeout(() => { g.cancelScheduledValues(this.ctx.currentTime); g.setValueAtTime(1, this.ctx.currentTime); }, 300);
      this.p.sleepFired();
    } else if (left < 20 && !sl.fading) {
      sl.fading = true; // gentle 20-second fade before stopping
      g.cancelScheduledValues(t); g.setValueAtTime(g.value, t); g.linearRampToValueAtTime(0.0001, t + left);
    }
  }

  finishListen(k, ended) {
    if (!k || k.logged) return;
    k.logged = true;
    this.p.logListen(k.song, k.listened, ended);
  }

  // ---------- MPRIS (Linux) / system media controls ----------
  report(seeked = false) {
    clearTimeout(this._rt);
    this._rt = setTimeout(() => {
      const s = this.p.current;
      api.post('/api/mpris', {
        status: s ? (this.playing ? 'Playing' : 'Paused') : 'Stopped',
        position: this.position, length: s ? (this.duration || s.dur) : 0,
        title: s ? s.title : '', artist: s ? s.artist : '', album: s ? s.album : '',
        art: s ? api.artUrl(s) : null, shuffle: this.p.shuffle, repeat: this.p.repeat, volume: this.p.volume,
        id: s ? s.key : '', seeked,
      }).catch(() => {});
      if ('mediaSession' in navigator) navigator.mediaSession.playbackState = s ? (this.playing ? 'playing' : 'paused') : 'none';
    }, 150);
  }
  setupMediaSession() {
    if (!('mediaSession' in navigator)) return;
    const ms = navigator.mediaSession;
    const hd = { play: () => this.play(), pause: () => this.pause(), nexttrack: () => this.p.next(), previoustrack: () => this.p.prev(), seekto: d => this.p.seek(d.seekTime) };
    for (const [k, f] of Object.entries(hd)) { try { ms.setActionHandler(k, f); } catch (e) { /* unsupported */ } }
  }
  updateMediaSession(s) {
    if (!('mediaSession' in navigator) || !window.MediaMetadata || !s) return;
    const art = api.artUrl(s);
    const abs = art && !/^https?:/.test(art) ? new URL(art, location.href).href : art;
    navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist, album: s.album, artwork: abs ? [{ src: abs, sizes: '512x512' }] : [] });
  }
}

// Equal-power fade curves (constant loudness through a crossfade).
function equalPower(up) {
  const n = 64, a = new Float32Array(n);
  for (let i = 0; i < n; i++) { const x = i / (n - 1); a[i] = up ? Math.sin(x * Math.PI / 2) : Math.cos(x * Math.PI / 2); }
  return a;
}
