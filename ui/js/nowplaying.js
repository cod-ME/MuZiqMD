// Player bar, now-playing panel (desktop) / screen (phone), queue, lyrics.
import { h, icon, btn, menu, dialog, closeDialog, toast, fmtTime, dominantColor, VList, plural, pushOverlay } from './ui.js';
import { castMenu, devicesChip, onLinks, whereText, linkStatus } from './devices.js';
import { ctx } from './ctx.js';
import { songMenu, thumb, rateDialog, songMeta, starsEl } from './songlist.js';
import { getLyrics, saveManual, clearCache, PROVIDERS, pickedSource, setPickedSource } from './lyrics.js';
import * as api from './api.js';
import { sleepMenu, sleepLabel, eqDialog, shuffleMenu } from './audioui.js';
import { SPEEDS } from './podcasts.js';
import { chaptersOf, chapterAt } from './chapters.js';
import { startExpand, setLayoutOptions, setGhostArt, layout as layoutObj } from './layout.js';
import { waveformOf } from './waveform.js';

const P = () => ctx.player;

// Several quick seeks (the wheel, a held button, arrow keys) each start from where the last one
// went, not from the position the player last reported (which lags a little behind).
let seekTarget = null, seekAt = 0;
export function seekRel(d) {
  const p = P();
  if (!p.current) return;
  const base = seekTarget != null && Date.now() - seekAt < 900 ? seekTarget : p.position;
  seekTarget = Math.max(0, Math.min(base + d, Math.max(0, (p.duration || 0) - 1)));
  seekAt = Date.now();
  p.seek(seekTarget);
}
const spoken = () => { const c = P().current; return !!(c && (c.podcast || c.book)); };
const stepBack = () => spoken() ? 15 : (ctx.settings.seekStep || 10);
const stepFwd = () => spoken() ? 30 : (ctx.settings.seekStep || 10);

// A seek button: a tap jumps one step; held down it keeps going, faster the longer it's held.
function seekButton(ic, label, dir) {
  const b = btn(ic, label, () => { if (b._held) { b._held = false; return; } seekRel(dir * (dir < 0 ? stepBack() : stepFwd())); }, 'seek-btn');
  let timer = 0, t0 = 0;
  const tick = () => {
    const held = Date.now() - t0;
    const mult = held < 1600 ? 1 : held < 3200 ? 2 : held < 5000 ? 4 : 8;
    b._held = true;
    seekRel(dir * mult * (dir < 0 ? stepBack() : stepFwd()));
    timer = setTimeout(tick, 130);
  };
  b.addEventListener('pointerdown', e => { if (e.button) return; t0 = Date.now(); b._held = false; clearTimeout(timer); timer = setTimeout(tick, 380); });
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => b.addEventListener(ev, () => { clearTimeout(timer); timer = 0; }));
  b.addEventListener('contextmenu', e => e.preventDefault());
  return b;
}

// ---------- seek bar ----------
// With the whole song's waveform (Settings → Look) the bar draws it; chapters show as small marks.
function seekBar() {
  const range = h('input.seek', { type: 'range', min: 0, max: 1000, value: 0, step: 1, 'aria-label': 'Seek' });
  const wave = h('canvas.seek-wave', { 'aria-hidden': 'true' });
  const cur = h('span.time', '0:00'), tot = h('span.time', '0:00');
  const track = h('div.seek-track', wave, range);
  let dragging = false, last = 0, pending = null, peaks = null, chapters = [], wheel = 0;
  // you hear the song move while you drag (a seek every 80 ms at most), not only when you let go
  const scrub = () => { pending = null; last = Date.now(); P().seek(range.value / 1000 * P().duration); };
  range.addEventListener('input', () => {
    dragging = true; const d = P().duration; cur.textContent = fmtTime(range.value / 1000 * d); paint();
    if (Date.now() - last > 80) scrub(); else if (!pending) pending = setTimeout(scrub, 80);
  });
  range.addEventListener('change', () => { clearTimeout(pending); pending = null; P().seek(range.value / 1000 * P().duration); setTimeout(() => { dragging = false; }, 250); });
  // the mouse wheel steps through the song: every notch counts (5 s a notch, Shift: 30 s)
  range.addEventListener('wheel', e => {
    e.preventDefault();
    wheel += e.deltaMode === 1 ? (e.deltaY || e.deltaX) * 33 : (e.deltaY || e.deltaX);
    const notches = Math.trunc(wheel / 100);
    if (!notches) return;
    wheel -= notches * 100;
    seekRel(-notches * (e.shiftKey ? 30 : 5));
  }, { passive: false });
  range.addEventListener('mousemove', e => {
    if (!chapters.length) { range.title = ''; return; }
    const r = range.getBoundingClientRect();
    const t = (e.clientX - r.left) / r.width * (P().duration || 0);
    const c = chapterAt(chapters, t);
    range.title = c ? c.title : '';
  });
  function paint() {
    range.style.setProperty('--p', (range.value / 10) + '%');
    drawWave();
  }
  function drawWave() {
    if (!peaks && !chapters.length) return;
    const r = track.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    if (!r.width) return;
    if (wave.width !== Math.round(r.width * dpr) || wave.height !== Math.round(r.height * dpr)) { wave.width = Math.round(r.width * dpr); wave.height = Math.round(r.height * dpr); }
    const g = wave.getContext('2d');
    g.clearRect(0, 0, wave.width, wave.height);
    const cs = getComputedStyle(document.documentElement);
    const acc = cs.getPropertyValue('--accent').trim() || '#ff4fa3', faint = cs.getPropertyValue('--faint').trim() || '#666';
    const frac = range.value / 1000, Wc = wave.width, Hc = wave.height;
    if (peaks) {
      const bw = Math.max(1, 2.2 * dpr), gap = Math.max(1, 1.4 * dpr), n = Math.max(8, Math.floor(Wc / (bw + gap)));
      for (let i = 0; i < n; i++) {
        const a = Math.floor(i / n * peaks.length), b = Math.max(a + 1, Math.floor((i + 1) / n * peaks.length));
        let v = 0; for (let k = a; k < b && k < peaks.length; k++) v = Math.max(v, peaks[k]);
        const bh = Math.max(2 * dpr, v * (Hc - 2 * dpr)), x = i * (bw + gap);
        g.fillStyle = (x + bw / 2) / Wc <= frac ? acc : faint;
        g.globalAlpha = (x + bw / 2) / Wc <= frac ? 1 : 0.55;
        g.fillRect(x, (Hc - bh) / 2, bw, bh);
      }
      g.globalAlpha = 1;
    }
    const d = P().duration || 0;
    if (chapters.length > 1 && d) {
      g.fillStyle = cs.getPropertyValue('--text').trim() || '#fff';
      g.globalAlpha = 0.75;
      for (const c of chapters.slice(1)) g.fillRect(Math.round(c.start / d * Wc) - dpr, Hc * 0.15, 2 * dpr, Hc * 0.7);
      g.globalAlpha = 1;
    }
  }
  new ResizeObserver(drawWave).observe(track);
  const el = h('div.seekbar', cur, track, tot);
  el.setWave = pk => { peaks = pk && ctx.settings.waveformSeek !== false ? pk : null; el.classList.toggle('has-wave', !!peaks); drawWave(); };
  el.setChapters = ch => { chapters = ch || []; drawWave(); };
  el.update = () => {
    const d = P().duration || 0, p = P().position || 0;
    tot.textContent = fmtTime(d);
    if (!dragging) { cur.textContent = fmtTime(p); range.value = d ? Math.round(p / d * 1000) : 0; paint(); }
  };
  // the waveform and chapters of whatever is playing
  el.load = () => {
    const s = P().current;
    el.setWave(null); el.setChapters([]);
    if (!s) return;
    waveformOf(s).then(pk => { if (P().current === s) el.setWave(pk); }).catch(() => {});
    if (s.remote) return;
    chaptersOf(s).then(ch => { if (P().current === s) el.setChapters(ch); }).catch(() => {});
  };
  // a waveform sent by the device this phone plays for (it comes a moment after the song)
  el.loadWave = () => {
    const s = P().current;
    if (s && s.remote) waveformOf(s).then(pk => { if (P().current === s && pk) el.setWave(pk); }).catch(() => {});
  };
  return el;
}

function controls(big = false) {
  const p = P();
  const shuf = btn('shuffle', 'Shuffle', () => { if (shuf._long) { shuf._long = false; return; } p.setShuffle(!p.shuffle); }, 'mode');
  // Right-click or press-and-hold the shuffle button to pick a shuffle style.
  shuf.addEventListener('contextmenu', e => { e.preventDefault(); shuffleMenu(shuf); });
  let lp;
  shuf.addEventListener('pointerdown', () => { lp = setTimeout(() => { shuf._long = true; shuffleMenu(shuf); }, 550); });
  ['pointerup', 'pointerleave', 'pointercancel'].forEach(ev => shuf.addEventListener(ev, () => clearTimeout(lp)));
  const rep = btn('repeat', 'Repeat', () => p.cycleRepeat(), 'mode');
  const play = h('button.playbtn' + (big ? '.big' : ''), { type: 'button', 'aria-label': 'Play', onclick: () => p.toggle() }, icon('play'));
  const back = seekButton('rewind', 'Seek back', -1);
  const fwd = seekButton('forward', 'Seek forward', 1);
  const speed = h('button.speed-btn.pod-only', { type: 'button', title: 'Playback speed', onclick: e => menu(SPEEDS.map(x => ({ label: x + '×', checked: p.speed === x, onClick: () => p.setSpeed(x) })), e.currentTarget) }, '1×');
  const el = h('div.controls', shuf, back, btn('prev', 'Previous', () => p.prev()), play, btn('next', 'Next', () => p.next()), fwd, rep, speed);
  el.update = () => {
    const pod = spoken();
    el.classList.toggle('podcast', pod);
    back.title = 'Back ' + stepBack() + ' seconds (hold to keep going)'; fwd.title = 'Forward ' + stepFwd() + ' seconds (hold to keep going)';
    speed.textContent = p.speed + '×';
    shuf.classList.toggle('on', p.shuffle);
    shuf.title = p.shuffle ? 'Shuffle is on (' + p.profile().name + ') — tap to turn it off; hold for the style'
      : 'Shuffle is off — tap to turn it on; hold for the style';
    shuf.setAttribute('aria-pressed', String(!!p.shuffle));
    rep.classList.toggle('on', p.repeat !== 'off');
    rep.replaceChildren(icon(p.repeat === 'one' ? 'repeatOne' : 'repeat'));
    rep.title = { off: 'Repeat is off', all: 'Repeating the queue', one: 'Repeating this song' }[p.repeat];
    play.replaceChildren(icon(p.playing ? 'pause' : 'play'));
    play.setAttribute('aria-label', p.playing ? 'Pause' : 'Play');
  };
  el.riffle = () => { shuf.classList.remove('riffling'); void shuf.offsetWidth; shuf.classList.add('riffling'); };
  return el;
}

// ---------- bottom bar / mini player ----------
// The bar keeps its size: a strip with the visualiser on top (a line under it), then the player.
// Drag it up and it grows into Now playing.
const STRIP = 26;
export function mountBar(el) {
  const p = P();
  const art = h('div.bar-art'), title = h('div.bar-title');
  // the artist and the album are separate links: songs by that artist / that album's songs
  const artistL = h('a.bar-link', { onclick: e => e.stopPropagation() }), albumL = h('a.bar-link', { onclick: e => e.stopPropagation() });
  const sep = h('span.bar-sep', ' — ');
  // the chapter you're in (videos, audiobooks…): tap for all of them
  const chapSep = h('span.bar-sep', ' · '), chapL = h('a.bar-link.chap', { onclick: e => { e.stopPropagation(); chapterMenu(e.currentTarget); } });
  chapSep.hidden = chapL.hidden = true;
  const sub = h('div.bar-sub', artistL, sep, albumL, chapSep, chapL);
  const fav = h('button.ibtn.fav', { type: 'button', 'aria-label': 'Favourite', onclick: () => { const s = p.current; if (s) ctx.state.setFav(s.key, !ctx.lib.stat(s).fav); } });
  // where it plays (another device, a TV) or who it plays for, under the song
  const where = h('div.bar-where', { hidden: true, onclick: e => { e.stopPropagation(); castMenu(e.currentTarget); } });
  const info = h('div.bar-info', { onclick: e => { if (layoutObj.justDragged()) return; if (e.target.closest('.bar-link')) return; if (matchMedia('(max-width: 760px)').matches || e.target === art || art.contains(e.target) || e.target === title) ctx.go('#/now'); } }, art, h('div.bar-text', title, sub, where));
  const viz = vizCanvas(20);     // the thin strip on the player: 20 frames a second is plenty
  viz.addEventListener('dblclick', openFullViz);
  const strip = h('div.bar-strip', viz);
  const ctl = controls();
  const seek = seekBar();
  const vol = h('input.vol', { type: 'range', min: 0, max: 100, value: Math.round(p.volume * 100), 'aria-label': 'Volume', oninput: e => p.setVolume(e.target.value / 100) });
  const volBtn = btn('volume', 'Mute', () => { if (p.volume > 0) { el._lastVol = p.volume; p.setVolume(0); } else p.setVolume(el._lastVol || 1); vol.value = Math.round(p.volume * 100); });
  const miniPlay = h('button.ibtn.mini-play', { type: 'button', 'aria-label': 'Play or pause', onclick: e => { e.stopPropagation(); p.toggle(); } }, icon('play'));
  const mini = h('div.mini-actions',
    btn('cast', 'Play on another device or a TV', e => { e.stopPropagation(); castMenu(e.currentTarget); }, 'mini-cast'),
    btn('prev', 'Previous', e => { e.stopPropagation(); p.prev(); }, 'mini-prev'),
    miniPlay,
    btn('next', 'Next', e => { e.stopPropagation(); p.next(); }));
  const progress = h('div.mini-progress', h('i'), h('b.mp-knob'), h('span.mp-time'));
  // The thin line is a seek bar too: touch it and it thickens (easier to hold), drag to move through
  // the song (you hear it move as you go), let go and it thins again.
  {
    let held = false, frac = 0, lastSeek = 0, later = null;
    const at = e => { const r = progress.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / (r.width || 1))); };
    const show = () => {
      progress.firstChild.style.width = (frac * 100) + '%';
      progress.style.setProperty('--x', (frac * 100) + '%');
      progress.lastChild.textContent = fmtTime(frac * (p.duration || 0));
    };
    const go = () => { later = null; lastSeek = Date.now(); if (p.duration) p.seek(frac * p.duration); };
    progress.addEventListener('pointerdown', e => {
      if (!p.current || !p.duration) return;
      e.preventDefault(); e.stopPropagation();
      held = true; progress.setPointerCapture(e.pointerId); progress.classList.add('held'); el.classList.add('seek-held');
      frac = at(e); show();
    });
    progress.addEventListener('pointermove', e => {
      if (!held) return;
      frac = at(e); show();
      if (Date.now() - lastSeek > 120) go(); else if (!later) later = setTimeout(go, 120);
    });
    const end = () => {
      if (!held) return;
      held = false; clearTimeout(later); go();
      setTimeout(() => { if (!held) { progress.classList.remove('held'); el.classList.remove('seek-held'); } }, 300);
    };
    progress.addEventListener('pointerup', end);
    progress.addEventListener('pointercancel', end);
    progress.addEventListener('click', e => e.stopPropagation());
    progress.isHeld = () => held;
  }
  const sleepBtn = h('button.ibtn.sleep-btn', { type: 'button', title: 'Sleep timer', 'aria-label': 'Sleep timer', onclick: e => sleepMenu(e.currentTarget) }, icon('moon'), h('span.sleep-left'));
  const whereUpd = () => {
    const st = (p.engine && p.engine.st) || {};
    const t = whereText(st.output || st.guest ? st : linkStatus());
    where.textContent = t;
    where.hidden = !t;
    el.classList.toggle('elsewhere', !!(st.output || linkStatus().output));
    if (st.notice) { toast(st.notice, { kind: 'warn' }); st.notice = null; }
  };
  p.on(w => { if (w === 'state' || w === 'track' || w === 'queue' || w === 'notice') whereUpd(); });
  onLinks(whereUpd);
  const right = h('div.bar-right',
    api.isAndroid ? devicesChip('.bar-link-pill') : null,
    api.isAndroid ? btn('cast', 'Play on another device or a TV', e => castMenu(e.currentTarget), 'bar-cast') : null,
    api.isAndroid ? null : h('div.volume', volBtn, vol),
    sleepBtn,
    btn('eq', 'Equaliser', eqDialog),
    btn('lyrics', 'Lyrics', () => togglePanel('lyrics')),
    btn('queue', 'Up next', () => openUpNext()),
    btn('chevronDown', 'Hide the player', () => layoutObj.toggleBar(), 'hide-btn'),
    // when the bar is short of room the extra buttons fold into this menu
    btn('more', 'More player options', e => menu([
      api.isAndroid ? { label: 'Play on…', icon: 'cast', onClick: () => castMenu(e.currentTarget) } : null,
      { label: 'Sleep timer', icon: 'moon', onClick: () => sleepMenu(e.currentTarget) },
      { label: 'Equaliser', icon: 'eq', onClick: eqDialog },
      { label: 'Lyrics', icon: 'lyrics', onClick: () => togglePanel('lyrics') },
      { label: 'Up next', icon: 'queue', onClick: () => openUpNext() },
      chapters.length ? { label: 'Chapters', icon: 'chapters', onClick: () => chapterMenu(e.currentTarget) } : null,
      '-',
      { label: 'Hide the player', icon: 'chevronDown', onClick: () => layoutObj.toggleBar() },
    ], e.currentTarget), 'bar-more'));
  const sleepUpd = () => {
    const sl = p.sleep;
    sleepBtn.classList.toggle('on', !!sl);
    sleepBtn.title = sl ? sleepLabel() : 'Sleep timer';
    sleepBtn.lastChild.textContent = sl && sl.mode === 'time' ? Math.max(0, Math.ceil((sl.at - Date.now()) / 60000)) + 'm' : sl ? '•' : '';
  };
  setInterval(sleepUpd, 15000);
  el.replaceChildren(strip, progress, h('div.bar-left', info, fav), h('div.bar-center', ctl, seek), right, mini);
  // drag the bar upwards (not on its buttons or the seek bar): it grows into Now playing
  el.addEventListener('pointerdown', e => { if (!e.target.closest('button, input, a.bar-link, .seekbar, .mini-progress')) startExpand(e); });
  setGhostArt(() => p.current ? thumb(p.current, 400) : null);
  // the bar rearranges itself for its width; the visualiser strip shows when it's on (and allowed)
  // (the bar's size comes from its ResizeObserver: reading it on a page change would make the
  //  browser lay the new page out there and then)
  let bw = 0, bh = 0;
  const fit = () => {
    const Wd = bw;
    el.classList.toggle('slim', bh < 60);
    el.classList.toggle('cramped', Wd < 1020);
    el.classList.toggle('tight', Wd < 860);
    const want = ctx.settings.visualizer !== false && vizAvailable() && !document.body.classList.contains('on-now') && !!p.current;
    if (want !== el.classList.contains('with-strip')) {
      el.classList.toggle('with-strip', want);
      setLayoutOptions({ barExtra: want ? STRIP : 0 });
    }
    viz.active(want && p.playing);
  };
  new ResizeObserver(() => { bw = el.clientWidth; bh = el.clientHeight; fit(); }).observe(el);
  window.addEventListener('hashchange', () => setTimeout(fit, 0));
  window.addEventListener('muz-native', e => { if (e.detail === 'permissions') fit(); });
  ctx.onSettings && ctx.onSettings(fit);

  let chapters = [];
  function chapterMenu(anchor) {
    if (!chapters.length) return;
    const cur = chapterAt(chapters, p.position);
    menu([{ heading: 'Chapters' }, ...chapters.map((c, i) => ({ label: fmtTime(c.start) + '  ' + (c.title || 'Chapter ' + (i + 1)), checked: c === cur, onClick: () => p.seek(c.start + 0.01) }))], anchor);
  }
  const chapUpd = () => {
    const c = chapters.length ? chapterAt(chapters, p.position) : null;
    chapSep.hidden = chapL.hidden = !c;
    if (c) { const i = chapters.indexOf(c); chapL.textContent = c.title || 'Chapter ' + (i + 1); chapL.title = 'Chapter ' + (i + 1) + ' of ' + chapters.length + ' — tap for all chapters'; }
  };
  const track = () => {
    const s = p.current;
    title.textContent = s ? s.title : 'Nothing playing';
    if (s) {
      const pod = s.albumKey && s.albumKey.startsWith('pod|');
      artistL.textContent = s.artist || 'Unknown artist';
      artistL.href = pod ? '#/podcast/' + s.albumKey.slice(4) : '#/g/artist/' + encodeURIComponent((s.artists && s.artists[0]) || s.artist);
      artistL.title = pod ? 'This podcast' : 'Songs by ' + s.artist;
      albumL.textContent = s.album || '';
      albumL.href = pod ? '#/podcast/' + s.albumKey.slice(4) : s.book ? '#/book/' + encodeURIComponent(s.albumKey) : '#/album/' + encodeURIComponent(s.albumKey);
      albumL.title = 'Open ' + (s.album || 'the album');
      albumL.hidden = sep.hidden = !s.album || s.album === s.artist;
    } else {
      artistL.textContent = ctx.lib.songs.length ? 'Pick a song, or press Shuffle' : '';
      artistL.removeAttribute('href'); albumL.hidden = sep.hidden = true;
    }
    art.replaceChildren(s ? thumb(s, 52) : h('span.thumb', icon('note')));
    el.classList.toggle('idle', !s);
    chapters = [];
    chapUpd();
    seek.load();
    if (s && !s.remote) chaptersOf(s).then(ch => { if (p.current === s) { chapters = ch || []; chapUpd(); } }).catch(() => {});
    favUpd();
    fit();
  };
  const favUpd = () => { const s = p.current; const on = s && ctx.lib.stat(s).fav; fav.classList.toggle('on', !!on); fav.replaceChildren(icon(on ? 'heartFill' : 'heart')); fav.hidden = !s; };
  const time = () => { seek.update(); const d = p.duration; if (!progress.isHeld()) progress.firstChild.style.width = d ? (p.position / d * 100) + '%' : '0'; chapUpd(); };
  const state = () => { ctl.update(); miniPlay.replaceChildren(icon(p.playing ? 'pause' : 'play')); volBtn.replaceChildren(icon(p.volume > 0 ? 'volume' : 'mute')); viz.active(el.classList.contains('with-strip') && p.playing); };
  p.on(w => {
    if (w === 'track') { track(); state(); time(); }
    else if (w === 'time' || w === 'seek') time();
    else if (w === 'state' || w === 'modes' || w === 'queue' || w === 'volume' || w === 'speed') state();
    else if (w === 'sleep') sleepUpd();
    else if (w === 'shuffled') ctl.riffle();
    else if (w === 'wave') seek.loadWave();
  });
  ctx.state.on(k => { if (k === 'fav' || k === 'refresh' || k === 'load') favUpd(); });
  track(); state(); time();
}

// ---------- lyrics / up next: the Now playing screen ----------
let panelTab = localStorage.getItem('muz-panel') || 'lyrics';
export function togglePanel(tab) {
  panelTab = tab;
  try { localStorage.setItem('muz-panel', tab); } catch (e) { /* ignore */ }
  if (location.hash.startsWith('#/now')) { const v = document.querySelector('.nowview'); v && v.setTab && v.setTab(tab); return; }
  ctx.go('#/now');
}

// ---------- visualiser ----------
// Bars drawn from what's playing: Android reads the native player's output (needs the microphone
// permission, Android's rule for any visualiser); in a browser the Web Audio analyser.
export function vizAvailable() {
  if (api.isAndroid) {
    try { return !(window.MuziqNative && window.MuziqNative.vizStatus && window.MuziqNative.vizStatus() === 'noperm'); } catch (e) { return false; }
  }
  return !!(P().engine && P().engine.levels);
}
export function askVizPermission() { api.post('/api/vizperm', {}).catch(() => {}); }
let vizUsers = 0;
function nativeViz(on) {
  vizUsers = Math.max(0, vizUsers + (on ? 1 : -1));
  if (api.isAndroid && window.MuziqNative && window.MuziqNative.vizOn) { try { window.MuziqNative.vizOn(vizUsers > 0); } catch (e) { /* ignore */ } }
}
// after you allow the microphone, start listening for whoever wanted the visualiser
window.addEventListener('muz-native', e => {
  if (e.detail === 'permissions' && vizUsers > 0 && window.MuziqNative && window.MuziqNative.vizOn) { try { window.MuziqNative.vizOn(true); } catch (err) { /* ignore */ } }
});
// One reading of the native visualiser per frame, shared by every visualiser on screen.
let nativeLv = { t: -1, a: null };
function nativeLevels() {
  const t = performance.now();
  if (t - nativeLv.t < 12) return nativeLv.a;
  let a = null;
  try { a = JSON.parse(window.MuziqNative.viz() || '[]'); } catch (e) { a = null; }
  nativeLv = { t, a };
  return a;
}

function vizCanvas(fps = 0) {
  const c = h('canvas.viz', { title: 'Visualiser — double-tap for full screen' });
  let raf = 0, on = false, prev = null, last = 0, w = 0, ht = 0, dpr = 1, grad = null, gradFor = '';
  // Sizes come from a ResizeObserver, not a layout read every frame; colours are looked up only when
  // the theme changes. Frames are capped (30 a second on phones, 60 elsewhere) and stop when hidden.
  const FRAME = 1000 / (fps || (api.isAndroid ? 30 : 60));
  const ro = new ResizeObserver(es => {
    const r = es[0].contentRect;
    dpr = Math.min(window.devicePixelRatio || 1, 2);   // sharper than this costs battery and isn't visible
    w = Math.round(r.width * dpr); ht = Math.round(r.height * dpr);
    if (w && ht && (c.width !== w || c.height !== ht)) { c.width = w; c.height = ht; grad = null; }
  });
  ro.observe(c);
  const levels = n => {
    let a = null;
    try {
      if (api.isAndroid && window.MuziqNative && window.MuziqNative.viz) a = nativeLevels();
      else if (P().engine && P().engine.levels) a = P().engine.levels(n);
    } catch (e) { a = null; }
    if (!a || !a.length) return null;
    const out = new Array(n);
    for (let i = 0; i < n; i++) out[i] = a[Math.floor(i * a.length / n)] || 0;
    return out;
  };
  const draw = t => {
    raf = 0;
    if (!on) return;
    raf = requestAnimationFrame(draw);
    if (t - last < FRAME - 2 || !w || !ht || document.hidden) return;
    last = t;
    const g = c.getContext('2d');
    const key = document.documentElement.dataset.accent + '|' + document.documentElement.dataset.theme + '|' + ht;
    if (!grad || gradFor !== key) {
      const cs = getComputedStyle(document.documentElement);
      grad = g.createLinearGradient(0, ht, 0, 0);
      grad.addColorStop(0, cs.getPropertyValue('--accent').trim() || '#ff4fa3');
      grad.addColorStop(1, cs.getPropertyValue('--accent-ink').trim() || '#ff9fcb');
      gradFor = key;
    }
    const n = Math.max(12, Math.min(96, Math.floor(w / dpr / 9)));
    let v = levels(n) || new Array(n).fill(0);
    if (prev && prev.length === n) for (let i = 0; i < n; i++) v[i] = v[i] > prev[i] ? v[i] : prev[i] * 0.86 + v[i] * 0.14;
    prev = v;
    g.clearRect(0, 0, w, ht);
    g.fillStyle = grad;
    const bw = w / n;
    for (let i = 0; i < n; i++) { const bh = Math.max(2 * dpr, Math.min(1, v[i]) * ht); g.fillRect(i * bw + bw * 0.15, ht - bh, bw * 0.7, bh); }
  };
  c.active = want => {
    if (want === on) return;
    on = want;
    nativeViz(on);
    if (on && !raf) raf = requestAnimationFrame(draw);
    if (!on) { if (raf) cancelAnimationFrame(raf); raf = 0; const g = c.getContext('2d'); g && g.clearRect(0, 0, c.width, c.height); prev = null; }
  };
  return c;
}

// The visualiser on the whole screen (double-tap a visualiser, or its button on Now playing).
export function openFullViz() {
  const p = P();
  const c = vizCanvas();
  const title = h('div.fv-title'), sub = h('div.fv-sub');
  const playB = btn('play', 'Play / pause', () => p.toggle());
  const layer = h('div.full-viz', { role: 'dialog', 'aria-label': 'Visualiser' },
    h('div.fv-box', c), h('div.fv-foot', h('div.fv-meta', title, sub), btn('prev', 'Previous', () => p.prev()), playB, btn('next', 'Next', () => p.next()),
      btn('exitFullscreen', 'Leave full screen', () => close())));
  const upd = () => { const s = p.current; title.textContent = s ? s.title : 'Nothing playing'; sub.textContent = s ? s.artist : ''; playB.replaceChildren(icon(p.playing ? 'pause' : 'play')); c.active(p.playing); };
  const off = p.on(w => { if (w === 'track' || w === 'state') upd(); });
  const esc = e => { if (e.key === 'Escape') close(); };
  let unOverlay = null;
  function close() {
    off(); c.active(false); layer.remove();
    document.removeEventListener('keydown', esc);
    if (unOverlay) unOverlay();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    api.post('/api/keepawake', { on: false }).catch(() => {});
  }
  c.addEventListener('dblclick', close);
  document.getElementById('layer').append(layer);
  document.addEventListener('keydown', esc);
  unOverlay = pushOverlay(close);
  if (layer.requestFullscreen) layer.requestFullscreen().catch(() => {});
  api.post('/api/keepawake', { on: true }).catch(() => {});
  upd();
}

export function nowView() {
  const el = h('div.scroller.nowview');
  const np = nowPlaying(el, true);
  el.destroy = np.destroy;
  el.setTab = np.setTab;
  return el;
}

function nowPlaying(root, full) {
  const p = P();
  let fitLater = () => {};
  const art = h('div.np-art');
  const title = h('h2.np-title'), artist = h('a.np-artist.link'), album = h('a.np-album.link');
  const fav = h('button.ibtn.fav', { type: 'button', 'aria-label': 'Favourite' });
  const stars = h('div.np-stars', { 'aria-label': 'Rating' });
  const moreB = btn('more', 'Song options', e => p.current && songMenu(p.current, e.currentTarget));
  const head = h('div.np-head', art, h('div.np-meta', title, artist, album), h('div.np-acts', fav, stars, moreB));
  const tabs = h('div.np-tabs', { role: 'tablist' });
  const body = h('div.np-body');
  const parts = [], offs = [];
  if (full) {
    // Now playing is home: this button opens your library (the last section you were in)
    const back = btn('down', 'Your library', () => ctx.go(ctx.lastSection ? ctx.lastSection() : '#/songs'), 'np-close');
    const seek = seekBar(); const ctl = controls(true);
    const extras = h('div.np-extras',
      api.isAndroid ? devicesChip() : null,
      api.isAndroid ? h('button.btn.ghost.small.np-cast', { type: 'button', onclick: e => castMenu(e.currentTarget) }, icon('cast'), h('span', 'Play on…')) : null,
      h('button.btn.ghost.small', { type: 'button', onclick: e => sleepMenu(e.currentTarget) }, icon('moon'), h('span', 'Sleep timer')),
      h('button.btn.ghost.small', { type: 'button', onclick: eqDialog }, icon('eq'), h('span', 'Equaliser')),
      h('button.btn.ghost.small', { type: 'button', onclick: () => openFullLyrics() }, icon('expand'), h('span', 'Lyrics')));
    // the visualiser, between those buttons and lyrics / up next / details
    const viz = vizCanvas();
    viz.addEventListener('dblclick', openFullViz);
    const vbox = h('div.np-viz', viz, btn('fullscreen', 'Visualiser full screen', openFullViz, 'np-viz-full'));
    const vizUpd = () => {
      const want = ctx.settings.visualizer !== false;
      vbox.hidden = !want;
      if (!want) { viz.active(false); return; }
      if (!vizAvailable()) {
        viz.active(false);
        if (!vbox.querySelector('.viz-ask')) vbox.append(h('button.btn.ghost.small.viz-ask', { type: 'button', onclick: askVizPermission },
          icon('wave'), h('span', 'Show the visualiser — Android asks for microphone access for it')));
        return;
      }
      const ask = vbox.querySelector('.viz-ask'); if (ask) ask.remove();
      viz.active(p.playing);
    };
    parts.push(back, head, seek, ctl, extras, vbox);
    // The cover gives way (down to a small square) so the seek bar and the controls are on the screen
    // without scrolling, on any phone, at any display size, with any title; the rest of the page scrolls.
    const fitArt = () => {
      if (!root.isConnected || !root.clientHeight) return;
      root.style.removeProperty('--np-art');
      const box = root.getBoundingClientRect();
      const over = ctl.getBoundingClientRect().bottom - box.top + root.scrollTop + 10 - root.clientHeight;
      if (over > 0) root.style.setProperty('--np-art', Math.max(96, Math.floor(art.getBoundingClientRect().width - over)) + 'px');
    };
    fitLater = () => requestAnimationFrame(fitArt);
    window.addEventListener('resize', fitLater);
    offs.push(() => window.removeEventListener('resize', fitLater));
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => fitLater());
    offs.push(p.on(w => { if (w === 'time' || w === 'seek') seek.update(); if (w === 'track') seek.load(); if (w === 'wave') seek.loadWave(); if (w === 'state' || w === 'modes' || w === 'track' || w === 'queue') ctl.update(); if (w === 'state') vizUpd(); if (w === 'shuffled') ctl.riffle(); }));
    const onPerm = e => { if (e.detail === 'permissions' || e.detail === 'resume') vizUpd(); };
    window.addEventListener('muz-native', onPerm);
    offs.push(() => { window.removeEventListener('muz-native', onPerm); viz.active(false); });
    seek.update(); seek.load(); ctl.update(); vizUpd();
  } else parts.push(head);
  root.append(...parts, tabs, body);
  root.classList.add('np');

  const panes = { lyrics: lyricsPane(), queue: queuePane(), details: detailsPane() };
  const tabBtns = {};
  for (const [k, l] of [['lyrics', 'Lyrics'], ['queue', 'Up next'], ['details', 'Details']]) {
    tabBtns[k] = h('button.tab', { type: 'button', role: 'tab', onclick: () => setTab(k) }, l);
    tabs.append(tabBtns[k]);
  }
  function setTab(k) {
    panelTab = k;
    try { localStorage.setItem('muz-panel', k); } catch (e) { /* ignore */ }
    for (const [n, b] of Object.entries(tabBtns)) { b.classList.toggle('on', n === k); b.setAttribute('aria-selected', n === k); }
    body.replaceChildren(panes[k]);
    panes[k].show && panes[k].show();
  }

  function track() {
    const s = p.current;
    art.replaceChildren();
    root.style.removeProperty('--tint');
    if (s) {
      const url = api.artUrl(s);
      if (url) {
        const img = h('img', { src: url, alt: '', draggable: 'false' });
        img.onload = () => { const c = dominantColor(img); if (c) root.style.setProperty('--tint', `rgb(${c.join(',')})`); };
        img.onerror = () => { img.remove(); art.append(icon('note')); };
        art.append(img);
      } else art.append(icon('note'));
    } else art.append(icon('note'));
    title.textContent = s ? s.title : 'Nothing playing';
    title.title = s ? s.title : '';
    const n = s ? s.title.length : 0;
    title.classList.toggle('long', n > 28 && n <= 56);
    title.classList.toggle('longer', n > 56);
    artist.textContent = s ? s.artist : '';
    artist.href = s ? '#/g/artist/' + encodeURIComponent(s.artists[0] || s.artist) : '#/';
    album.textContent = s ? s.album + (s.year ? ' (' + s.year + ')' : '') : '';
    album.href = s ? '#/album/' + encodeURIComponent(s.albumKey) : '#/';
    meta();
    fitLater();
  }
  function meta() {
    const s = p.current;
    head.classList.toggle('empty', !s);
    const st = s ? ctx.lib.stat(s) : {};
    fav.classList.toggle('on', !!st.fav); fav.replaceChildren(icon(st.fav ? 'heartFill' : 'heart'));
    fav.onclick = () => s && ctx.state.setFav(s.key, !st.fav);
    stars.replaceChildren(starsEl(st.rating || 0, v => s && ctx.state.setRating(s.key, v)));
    stars.onclick = null;
    stars.title = st.rating ? st.rating + ' of 5 stars' : 'Rate this song';
  }
  offs.push(p.on(w => {
    if (w === 'track') { track(); for (const pn of Object.values(panes)) pn.track && pn.track(); }
    if (w === 'time') panes.lyrics.time();
    if (w === 'queue' || w === 'track') panes.queue.update();
    if (w === 'shuffled') panes.queue.riffle();
  }));
  offs.push(ctx.state.on(() => { meta(); panes.details.track(); }));
  track();
  setTab(full && location.hash.includes('queue') ? 'queue' : panelTab);
  for (const pn of Object.values(panes)) pn.track && pn.track();
  return { setTab, destroy: () => offs.forEach(f => f()) };
}

// ---------- lyrics ----------
function lyricsPane({ full = false } = {}) {
  const el = h('div.lyrics' + (full ? '.full' : ''));
  let song = null, result = null, active = -1, lines = [], userScroll = 0, loadingFor = null;
  el.addEventListener('wheel', () => { userScroll = Date.now(); }, { passive: true });
  el.addEventListener('touchmove', () => { userScroll = Date.now(); }, { passive: true });
  // another source was picked for a song: show it again if it's this one
  window.addEventListener('muz-lyrics-source', e => { if (song && song.key === e.detail && el.isConnected) load(true); });

  async function load(force = false, only = null) {
    song = P().current;
    result = null; active = -1;
    if (!song) { el.replaceChildren(h('p.muted.center', 'Lyrics appear here while a song plays.')); return; }
    const forSong = song;
    loadingFor = forSong;
    el.replaceChildren(h('p.muted.center.pulse', 'Looking for lyrics…'));
    try {
      result = await getLyrics(song, ctx.settings, { force, only });
    } catch (e) {
      if (loadingFor !== forSong) return;
      el.replaceChildren(h('div.lyr-none', h('p', 'Couldn’t reach the lyrics sites.'), h('p.muted.small', e.message), actions()));
      return;
    }
    if (loadingFor !== forSong) return;
    draw();
  }
  function actions() {
    return h('div.lyr-actions',
      h('button.btn.ghost.small', { type: 'button', onclick: () => load(true) }, icon('refresh'), h('span', 'Search again')),
      h('button.btn.ghost.small', { type: 'button', onclick: pasteDialog }, icon('edit'), h('span', 'Paste lyrics')));
  }
  function draw() {
    if (!result) {
      el.replaceChildren(h('div.lyr-none', h('p', 'No lyrics found for this song.'),
        h('p.muted.small', 'Checked: ' + (ctx.settings.lyricsOrder || []).filter(x => !(ctx.settings.lyricsOff || []).includes(x)).map(x => PROVIDERS[x].split(' (')[0]).join(', ') + '.'), actions()));
      return;
    }
    const foot = h('div.lyr-foot', h('span.muted.small', 'Lyrics: ' + (result.source === 'manual' ? 'added by you' : PROVIDERS[result.source] || result.source) + (result.partial ? ' (partial — free Musixmatch keys only return 30%)' : '')),
      h('span.inline',
        full ? null : btn('expand', 'Full-screen lyrics', () => openFullLyrics()),
        btn('more', 'Lyrics options', e => lyrMenu(e.currentTarget))));
    if (result.synced) {
      lines = result.synced;
      const box = h('div.lyr-lines', lines.map((l, i) => h('p.lyr-line', { dataset: { i }, onclick: () => P().seek(l.t + 0.05) }, l.text || '♪')));
      el.replaceChildren(box, foot);
      pad(box);
      active = -1;
      time(true);
    } else {
      lines = [];
      el.replaceChildren(h('div.lyr-plain', result.plain), foot);
    }
  }
  function lyrMenu(anchor) {
    const pick = song ? pickedSource(ctx.settings, song) : null;
    menu([
      { label: 'Search again', icon: 'refresh', onClick: () => load(true) },
      { heading: 'Lyrics for this song from' },
      { label: 'Usual order (Settings)', checked: !pick, onClick: () => song && setPickedSource(ctx, song, null) },
      ...Object.entries(PROVIDERS).map(([k, l]) => ({ label: l, checked: pick === k, onClick: () => song && setPickedSource(ctx, song, k) })),
      '-',
      { label: 'Paste or edit lyrics…', icon: 'edit', onClick: pasteDialog },
      { label: 'Forget saved lyrics', icon: 'trash', onClick: async () => { await clearCache(song); load(true); } },
    ], anchor);
  }
  function pasteDialog() {
    if (!song) return;
    const ta = h('textarea.field.tall', { 'aria-label': 'Lyrics', placeholder: 'Plain text, or LRC with [mm:ss.xx] timestamps for synced lyrics' });
    ta.value = result && result.raw ? (typeof result.raw.synced === 'string' ? result.raw.synced : result.plain) : '';
    dialog('Lyrics for “' + song.title + '”', ta, [
      h('button.btn.ghost', { onclick: closeDialog }, 'Cancel'),
      h('button.btn', { onclick: async () => { await saveManual(song, ta.value); closeDialog(); load(); toast('Lyrics saved'); } }, 'Save'),
    ]);
  }
  // Room above and below the lines so the first and last can reach the reading position.
  function pad(box) {
    const hgt = el.clientHeight || 400;
    box.style.paddingTop = Math.round(hgt * 0.25) + 'px';
    box.style.paddingBottom = Math.round(hgt * 0.7) + 'px';
  }
  new ResizeObserver(() => { const b = el.querySelector('.lyr-lines'); if (b) { pad(b); scrollTo(true); } }).observe(el);
  // The current line sits a quarter of the way down the visible area.
  function scrollTo(instant) {
    const box = el.querySelector('.lyr-lines');
    const cur = box && box.children[Math.max(0, active)];
    if (!cur) return;
    const target = cur.offsetTop - el.clientHeight * 0.25;
    const smooth = !instant && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    el.scrollTo({ top: Math.max(0, target), behavior: smooth ? 'smooth' : 'auto' });
  }
  function time(force = false) {
    if (!lines.length || !el.isConnected) return;
    const pos = P().position + 0.15;
    let i = -1;
    for (let k = 0; k < lines.length; k++) { if (lines[k].t <= pos) i = k; else break; }
    if (i === active && !force) return;
    const box = el.querySelector('.lyr-lines');
    if (!box) return;
    if (active >= 0 && box.children[active]) box.children[active].classList.remove('on');
    active = i;
    const cur = box.children[i];
    if (cur) cur.classList.add('on');
    if (Date.now() - userScroll > 4000) scrollTo(force);
  }
  el.track = () => { if (P().current !== song) { if (el.isConnected) load(); else song = null; } };
  el.show = () => { if (P().current !== song || !result) load(); };
  el.time = time;
  return el;
}

// ---------- lyrics beside the page (wide screens; Settings → Look) ----------
export function mountLyricsSide(el) {
  const p = P();
  const pane = lyricsPane();
  el.replaceChildren(h('div.lyrside-head', h('span.lyrside-title', 'Lyrics'), h('span.grow1'),
    btn('fullscreen', 'Full-screen lyrics', () => openFullLyrics()),
    btn('close', 'Hide the lyrics panel', () => import('./layout.js').then(m => m.layout.toggleLyrics()))), pane);
  const visible = () => el.offsetWidth > 0;
  p.on(w => {
    if (w === 'track' && visible()) pane.track();
    if (w === 'time' && visible()) pane.time();
  });
  new ResizeObserver(() => { if (visible()) pane.show(); }).observe(el);
}

// ---------- full-screen lyrics ----------
export function openFullLyrics() {
  const p = P();
  const pane = lyricsPane({ full: true });
  const title = h('div.fl-title'), sub = h('div.fl-sub');
  const seek = seekBar(), ctl = controls(true);
  const close = () => {
    off();
    layer.dispatchEvent(new Event('remove-overlay'));
    layer.remove();
    api.post('/api/keepawake', { on: false }).catch(() => {});
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    document.removeEventListener('keydown', esc);
  };
  const esc = e => { if (e.key === 'Escape') close(); };
  const layer = h('div.full-lyrics', { role: 'dialog', 'aria-label': 'Lyrics' },
    h('div.fl-head', btn('down', 'Close full-screen lyrics', close), h('div.fl-meta', title, sub)),
    pane,
    h('div.fl-foot', seek, ctl));
  const track = () => {
    const s = p.current;
    title.textContent = s ? s.title : '';
    sub.textContent = s ? s.artist : '';
    layer.style.removeProperty('--tint');
    const url = s && api.artUrl(s);
    if (url) {
      const img = new Image();
      img.onload = () => { const c = dominantColor(img); if (c) layer.style.setProperty('--tint', `rgb(${c.join(',')})`); };
      img.src = url;
    }
    pane.track();
  };
  const off = p.on(w => {
    if (w === 'track') track();
    if (w === 'wave') seek.loadWave();
    if (w === 'time') { pane.time(); seek.update(); }
    if (w === 'state' || w === 'modes' || w === 'track') ctl.update();
  });
  document.getElementById('layer').append(layer);
  document.addEventListener('keydown', esc);
  const unOverlay = pushOverlay(() => close());
  layer.addEventListener('remove-overlay', unOverlay);
  api.post('/api/keepawake', { on: true }).catch(() => {}); // phone: keep the screen on while reading
  track(); pane.show(); seek.update(); ctl.update();
}

// ---------- queue ----------
function queuePane() {
  const el = h('div.queue');
  const headTxt = h('div.q-from');
  const listBox = h('div.q-list');
  const head = h('div.q-head', headTxt, h('button.btn.ghost.small', { type: 'button', onclick: () => P().clearUpNext() }, 'Clear'));
  el.append(head, listBox);
  let vl = null;
  function row(s, i) {
    const p = P();
    const qi = p.pos + 1 + i;
    const r = h('div.qrow', { draggable: 'true', onclick: e => { if (!e.target.closest('.ibtn')) p.jump(qi); } },
      thumb(s, 36), h('div.stext', h('div.stitle', s.title), h('div.ssub', s.artist)), h('span.sdur', fmtTime(s.dur)),
      btn('close', 'Remove from queue', () => p.removeAt(qi)));
    r.addEventListener('dragstart', e => e.dataTransfer.setData('text/muz-q', String(qi)));
    r.addEventListener('dragover', e => { e.preventDefault(); r.classList.add('dropover'); });
    r.addEventListener('dragleave', () => r.classList.remove('dropover'));
    r.addEventListener('drop', e => { e.preventDefault(); r.classList.remove('dropover'); p.move(+e.dataTransfer.getData('text/muz-q'), qi); });
    return r;
  }
  el.update = () => {
    const p = P();
    const up = p.upNext();
    headTxt.replaceChildren(
      h('div.small.muted', p.sourceLabel ? 'Playing from ' + p.sourceLabel : 'Queue'),
      h('div', plural(up.length, 'song') + ' up next' + (p.shuffle ? ', true shuffle' : '') + (p.repeat === 'all' ? ', repeating' : p.repeat === 'one' ? ', repeating one' : '')));
    if (!up.length) { if (vl) { vl.destroy(); vl = null; } listBox.replaceChildren(h('p.muted.center', p.current ? 'Nothing after this song.' : 'The queue is empty.')); return; }
    if (!vl) { listBox.replaceChildren(); vl = new VList(listBox, { rowHeight: 52, render: (s, i) => row(s, i) }); }
    vl.setItems(up);
  };
  el.riffle = () => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    listBox.classList.remove('muziqmd'); void listBox.offsetWidth; listBox.classList.add('muziqmd');
    setTimeout(() => listBox.classList.remove('muziqmd'), 900);
  };
  el.show = () => el.update();
  el.update();
  return el;
}

// The coming songs in a pop-up, from the player bar: tap one to play it, ✕ to take it out.
export function openUpNext() {
  const pane = queuePane();
  pane.classList.add('upnext-pop');
  const d = dialog('Up next', pane, [
    h('button.btn.ghost', { type: 'button', onclick: () => { closeDialog(); togglePanel('queue'); } }, 'Open in Now playing'),
  ]);
  d.classList.add('upnext-dlg');
  requestAnimationFrame(() => pane.update());   // the list measures itself once it's on screen
  const off = P().on(w => {
    if (!d.isConnected) { off && off(); return; }
    if (w === 'queue' || w === 'track') pane.update();
  });
}

// ---------- details ----------
function detailsPane() {
  const el = h('div.np-details');
  el.track = () => {
    const s = P().current;
    if (!s) { el.replaceChildren(h('p.muted.center', 'Nothing playing.')); return; }
    const st = ctx.lib.stat(s), t = s.t || {};
    const rows = [
      ['Plays', st.plays ? plural(st.plays, 'time') + (st.skips ? `, skipped ${st.skips}` : '') : 'Not yet'],
      ['Listened', st.secs ? fmtTime(st.secs) : '—'],
      ['Last played', st.last ? new Date(st.last).toLocaleString() : '—'],
      ['Genre', s.genre || '—'], ['Year', s.year || '—'], ['Track', s.track ? s.track + (t.trackTotal ? ' of ' + t.trackTotal : '') : '—'],
      ['Format', [s.codec, t.bitrate && t.bitrate + ' kbps', t.sampleRate && t.sampleRate / 1000 + ' kHz', t.bits && t.bits + '-bit'].filter(Boolean).join(', ')],
      ['File', s.p],
    ];
    el.replaceChildren(h('dl.details', rows.map(([k, v]) => [h('dt', k), h('dd', String(v))])));
  };
  el.show = el.track;
  return el;
}
