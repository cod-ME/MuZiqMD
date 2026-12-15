// Resizable sections: the sidebar, the page and (on wide screens) the lyrics beside it.
//  - drag the line between them anywhere (finger or mouse); dragged past the fill size (85% unless
//    changed in Settings → Look) a section fills the screen when you let go;
//  - squeezed too small a section hides, leaving a little tab on its edge to bring it back;
//  - double-tap a line to reset; the buttons at the top of each page hide / show sections.
// The player bar keeps its size. Drag it upwards and it grows into Now playing.
// It also adapts by itself: narrow screens hide the sidebar (the tabs take over), landscape
// phones get a rail of icons, and the lyrics panel only shows when there's room for it.
import { h, icon, pushOverlay } from './ui.js';

const KEY = 'muz-layout';
const SIDE = { def: 232, min: 56, rail: 150 };
const LYR = { def: 300, min: 200 };
const opts = { fillAt: 0.85, lyrics: true, barExtra: 0 };

let st = load();
let app, hs, vs, ls, tabs = {};
const listeners = [];
let dragEndAt = 0;
let closeSideOverlay = null;

function load() {
  try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; }
}
function save() { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) { /* ignore */ } }
// The app's size, kept up to date by a ResizeObserver. Reading clientWidth right after a page is
// put in would make the browser lay the whole new page out there and then (a forced layout that
// cost a phone 50-120 ms on every page change); the app's own size never depends on the page.
let aw = 0, ah = 0;
const W = () => aw || (aw = app.clientWidth), H = () => ah || (ah = app.clientHeight);

export function onLayout(fn) { listeners.push(fn); }
// Settings that shape the layout: how far a section is dragged before it fills the screen
// (0.6–1; 1 = never), the lyrics panel on or off, and the visualiser strip on top of the bar.
export function setLayoutOptions(o) { Object.assign(opts, o); if (app) apply(); }
export const layout = {
  get sideHidden() { return sideW() === 0; },
  get barHidden() { return barH() === 0; },
  get full() { return effFull(); },
  toggleSide() {
    if (st.full) st.full = null;
    if (narrow()) st.sideOpenNarrow = effSideHidden();
    else st.sideHidden = !effSideHidden();
    apply(); save();
  },
  toggleBar() { st.barHidden = !st.barHidden; apply(); save(); },
  toggleLyrics() { st.lyrHidden = !st.lyrHidden; apply(); save(); },
  fill(which) {
    if (which === 'bar') { location.hash = '#/now'; return; }   // the player "fills the screen" as Now playing
    st.full = st.full === which ? null : which; if (!st.full) { st.sideHidden = false; st.barHidden = false; } apply(); save();
  },
  focusPage() {
    const both = effSideHidden() && st.barHidden;
    if (narrow()) st.sideOpenNarrow = both; else st.sideHidden = !both;
    st.barHidden = !both; st.full = null; apply(); save();
  },
  showMain() { if (st.full === 'side') { st.full = null; apply(); save(); } },
  reset() { st = {}; apply(); save(); },
  justDragged() { return Date.now() - dragEndAt < 350; },
  refresh() { apply(); },
};

function narrow() { return W() < 600; }
function medium() { return W() >= 600 && W() < 900; }
function effSideHidden() {
  if (narrow()) return !st.sideOpenNarrow;    // phones: the tabs do the navigating unless you open it
  return !!st.sideHidden;
}
// A page squeezed below this is hidden, and the sidebar takes the whole width instead.
const MAIN_MIN = 220;
function sideWanted() {
  let w = st.side || SIDE.def;
  if (medium() && !st.sideUser) w = 64;   // landscape phone: icons only, until you drag it wider
  return w;
}
function sideSqueezes() {
  if (st.full || effSideHidden()) return false;
  return W() - sideWanted() - 8 < MAIN_MIN;
}
function effFull() { return st.full || (sideSqueezes() ? 'side' : null); }
function sideW() {
  if (effFull() === 'side') return W();
  if (st.full === 'main' || effSideHidden()) return 0;
  return Math.max(SIDE.min, Math.min(sideWanted(), W() - 160));
}
function lyrW() {
  const onNow = document.body.classList.contains('on-now');
  if (!opts.lyrics || st.lyrHidden || effFull() || onNow || W() < 1000) return 0;
  return Math.max(LYR.min, Math.min(st.lyr || LYR.def, W() - sideW() - 420));
}
function barH() {
  if (effFull() === 'side' || st.full === 'main' || st.barHidden) return 0;
  if (narrow() && document.body.classList.contains('on-now')) return 0;   // a phone's Now playing has its own controls
  return (narrow() ? 64 : 84) + (opts.barExtra || 0);
}

const vars = {};
function setVar(name, val) { if (vars[name] !== val) { vars[name] = val; app.style.setProperty(name, val); } }

function apply() {
  if (!app) return;
  const sw = sideW(), bh = barH(), lw = lyrW();
  const full = effFull();
  // (the sizes are inherited by every element on the page, so setting one again even to the same
  // value had the browser restyle the whole app on every page change)
  setVar('--side-w', sw + 'px');
  setVar('--hs-w', sw && full !== 'side' ? '8px' : '0px');
  setVar('--lyr-w', lw + 'px');
  setVar('--ls-w', lw ? '8px' : '0px');
  setVar('--bar-h', bh + 'px');
  setVar('--vs-h', bh ? '1px' : '0px');
  app.classList.toggle('side-hidden', !sw);
  app.classList.toggle('side-rail', sw > 0 && sw < SIDE.rail && full !== 'side');
  app.classList.toggle('side-full', full === 'side');
  app.classList.toggle('bar-hidden', !bh);
  app.classList.toggle('lyr-hidden', !lw);
  app.classList.toggle('show-tabs', !sw && narrow());
  // the little tabs hidden sections leave behind
  tabs.side.hidden = !!sw || narrow();
  tabs.bar.hidden = !!bh || full === 'side' || (narrow() && document.body.classList.contains('on-now'));
  tabs.main.hidden = full !== 'side';
  tabs.lyr.hidden = !(st.lyrHidden && opts.lyrics && !full && W() >= 1000 && !document.body.classList.contains('on-now'));
  // the sidebar opened over a phone screen: the back button closes it
  if (narrow() && st.sideOpenNarrow && !closeSideOverlay) closeSideOverlay = pushOverlay(() => { closeSideOverlay = null; st.sideOpenNarrow = false; apply(); save(); });
  else if (!(narrow() && st.sideOpenNarrow) && closeSideOverlay) { closeSideOverlay(); closeSideOverlay = null; }
  // only tell the page when something moved (a page change refreshes the layout; rebuilding the
  // page header for nothing every time cost a phone a few milliseconds per tap)
  const key = [sw, bh, lw, full, !!st.sideHidden, !!st.barHidden].join();
  if (key === lastKey) return;
  lastKey = key;
  for (const fn of listeners) fn({ sideW: sw, barH: bh, lyrW: lw, full });
}
let lastKey = '';

function startDrag(e, kind) {
  e.preventDefault();
  const el = e.currentTarget;
  el.setPointerCapture(e.pointerId);
  el.classList.add('dragging');
  const startPos = e.clientX;
  const start = kind === 'h' ? sideW() : lyrW();
  const total = W();
  let size = start, target = null;
  const move = ev => {
    const d = ev.clientX - startPos;
    size = Math.max(0, Math.min(total, kind === 'h' ? start + d : start - d));
    if (kind === 'h') {
      st.side = Math.max(SIDE.min, size); st.sideUser = true;
      if (narrow()) st.sideOpenNarrow = size >= SIDE.min / 2; else st.sideHidden = size < SIDE.min / 2;
      target = opts.fillAt < 1 && size > total * opts.fillAt ? 'side' : null;
    } else {
      st.lyr = Math.max(LYR.min, size); st.lyrHidden = size < LYR.min / 2;
    }
    apply();
  };
  const up = () => {
    el.classList.remove('dragging');
    el.removeEventListener('pointermove', move);
    el.removeEventListener('pointerup', up);
    el.removeEventListener('pointercancel', up);
    dragEndAt = Date.now();
    if (target) { st.full = target; st.side = Math.min(st.side, Math.round(total * 0.4)); }
    apply(); save();
  };
  el.addEventListener('pointermove', move);
  el.addEventListener('pointerup', up);
  el.addEventListener('pointercancel', up);
}

// ---------- drag the player bar up: it grows into Now playing ----------
let ghostArt = () => null;
export function setGhostArt(fn) { ghostArt = fn; }
export function startExpand(e) {
  if (e.button !== undefined && e.button !== 0) return;
  if (e.target.closest && e.target.closest('input, .seekbar, .vol')) return;   // the seek bar drags sideways
  const src = e.currentTarget;
  const y0 = e.clientY, x0 = e.clientX;
  let grow = 0, active = false, ghost = null, lastY = y0, lastT = performance.now(), speed = 0;
  const base = barH();
  const move = ev => {
    const dy = y0 - ev.clientY, dx = Math.abs(ev.clientX - x0);
    if (!active) {
      if (dy > 10 && dy > dx * 1.2) {
        active = true;
        try { src.setPointerCapture(ev.pointerId); } catch (err) { /* ignore */ }
        ghost = h('div.bar-ghost', h('div.bg-art', ghostArt() || icon('note')));
        ghost.style.height = base + 'px';
        document.getElementById('layer').append(ghost);
      } else if (dx > 16 || dy < -16) { stop(); return; } else return;
    }
    ev.preventDefault();
    const now = performance.now();
    speed = (lastY - ev.clientY) / Math.max(1, now - lastT) * 1000;
    lastY = ev.clientY; lastT = now;
    grow = Math.max(0, dy);
    const hh = Math.min(H(), base + grow);
    ghost.style.height = hh + 'px';
    ghost.style.setProperty('--k', Math.min(1, grow / (H() * 0.6)).toFixed(3));
  };
  const stop = () => {
    src.removeEventListener('pointermove', move);
    src.removeEventListener('pointerup', up);
    src.removeEventListener('pointercancel', up);
  };
  const up = () => {
    stop();
    if (!active) return;
    dragEndAt = Date.now();
    const open = grow > H() * 0.22 || speed > 900;
    ghost.classList.add('settle');
    ghost.style.height = (open ? H() : base) + 'px';
    ghost.style.setProperty('--k', open ? '1' : '0');
    const done = () => {
      if (open) {
        location.hash = '#/now';
        ghost.classList.add('fade');
        setTimeout(() => ghost.remove(), 220);
      } else ghost.remove();
    };
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) done();
    else setTimeout(done, 230);
  };
  src.addEventListener('pointermove', move);
  src.addEventListener('pointerup', up);
  src.addEventListener('pointercancel', up);
}

function handle(kind) {
  const el = h('div.handle.' + kind, { role: 'separator', 'aria-orientation': kind === 'v' ? 'horizontal' : 'vertical',
    title: kind === 'v' ? 'Drag up for Now playing' : 'Drag to resize · double-tap to reset', tabindex: '0' });
  if (kind === 'v') {
    el.addEventListener('pointerdown', startExpand);
    el.addEventListener('keydown', e => { if (e.key === 'ArrowUp') location.hash = '#/now'; });
    return el;
  }
  el.addEventListener('pointerdown', e => startDrag(e, kind));
  let last = 0;
  el.addEventListener('pointerup', () => {
    const now = Date.now();
    if (now - last < 320) {
      if (kind === 'h') { delete st.side; delete st.sideUser; } else { delete st.lyr; st.lyrHidden = false; }
      st.full = null; apply(); save();
    }
    last = now;
  });
  el.addEventListener('keydown', e => {
    const step = e.shiftKey ? 48 : 16;
    if (kind === 'h' && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) { st.side = sideW() + (e.key === 'ArrowRight' ? step : -step); st.sideUser = true; apply(); save(); }
    if (kind === 'l' && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) { st.lyr = lyrW() + (e.key === 'ArrowLeft' ? step : -step); apply(); save(); }
  });
  return el;
}

function revealTab(cls, ic, label, fn) {
  return h('button.reveal.' + cls, { type: 'button', title: label, 'aria-label': label, hidden: true, onclick: fn }, icon(ic));
}

export function mountLayout() {
  app = document.getElementById('app');
  hs = handle('h'); vs = handle('v'); ls = handle('l');
  hs.id = 'hs'; vs.id = 'vs'; ls.id = 'ls';
  document.getElementById('side').after(hs);
  document.getElementById('lyr').before(ls);
  document.getElementById('lyr').after(vs);
  tabs.side = revealTab('left', 'chevronRight', 'Show the sidebar', () => { st.full = null; if (narrow()) st.sideOpenNarrow = true; else st.sideHidden = false; apply(); save(); });
  tabs.bar = revealTab('bottom', 'chevronUp', 'Show the player', () => { st.barHidden = false; apply(); save(); });
  // The sidebar fills the screen: the tab on its right edge brings the page back. (On a phone the
  // sidebar was opened over the page, so it closes; on a wider screen it shrinks to leave room.)
  tabs.main = revealTab('right', 'chevronLeft', 'Show the page again', () => {
    if (sideSqueezes()) {
      if (narrow()) st.sideOpenNarrow = false;
      else st.side = Math.max(SIDE.min, W() - MAIN_MIN - 16);
    }
    st.full = null; apply(); save();
  });
  tabs.lyr = revealTab('right.lyr', 'chevronLeft', 'Show the lyrics', () => { st.lyrHidden = false; apply(); save(); });
  app.append(tabs.side, tabs.bar, tabs.main, tabs.lyr);
  // (layout has just been done when this runs, so reading the size here costs nothing)
  new ResizeObserver(() => { aw = app.clientWidth; ah = app.clientHeight; apply(); }).observe(app);
  apply();
}

// Narrow screens: the sidebar opened from the header button closes again after you pick something.
export function sideClosesAfterNav() {
  if (narrow() && st.sideOpenNarrow) { st.sideOpenNarrow = false; apply(); save(); }
}
export function openSideNarrow(on) { st.sideOpenNarrow = on; st.full = null; apply(); save(); }
