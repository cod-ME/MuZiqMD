// MuZiqMD logo: a weeping willow — wood-brown trunk, leaves in the accent colour —
// with music notes drifting out of its crown. The drawing comes from tools/willow.py;
// colours are filled in here so the mark always matches the chosen accent.
import { WILLOW } from './willow.js';

function rgb(hex) { return [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16)); }
function mix(a, b, t) {
  const A = rgb(a), B = rgb(b);
  return '#' + A.map((v, i) => Math.round(v * t + B[i] * (1 - t)).toString(16).padStart(2, '0')).join('');
}
function cssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return /^#[0-9a-f]{6}$/i.test(v) ? v : fallback;
}

// SVG text. tile: rounded background square; bg: colour behind the logo (outlines the notes).
export function logoSVG(color = '#ff4fa3', { tile = null, bg = null } = {}) {
  if (!/^#[0-9a-f]{6}$/i.test(color)) color = cssVar('--accent', '#ff4fa3');
  const behind = tile || bg;
  return WILLOW
    .replace('stroke="{BG}"', behind ? `stroke="${behind}"` : 'stroke="none"')
    .replace('{TILE}', tile ? `<rect width="512" height="512" rx="112" fill="${tile}"/>` : '')
    .replaceAll('{AD}', mix(color, '#000000', 0.62))
    .replaceAll('{AL}', mix(color, '#ffffff', 0.55))
    .replaceAll('{A}', color);
}

// The logo as an <img> (drawn once and cached by the WebView, much lighter than inline SVG).
const urls = new Map();
export function logoURL(color, opts = {}) {
  if (!/^#[0-9a-f]{6}$/i.test(color || '')) color = cssVar('--accent', '#ff4fa3');
  const key = color + '|' + (opts.tile || '') + '|' + (opts.bg || '');
  let u = urls.get(key);
  if (!u) {
    u = URL.createObjectURL(new Blob([logoSVG(color, opts)], { type: 'image/svg+xml' }));
    if (urls.size > 24) { for (const v of urls.values()) URL.revokeObjectURL(v); urls.clear(); }
    urls.set(key, u);
  }
  return u;
}
export function logoImg(color, opts = {}) {
  const img = document.createElement('img');
  img.className = 'logo-img';
  img.alt = '';
  img.src = logoURL(color, opts);
  return img;
}
