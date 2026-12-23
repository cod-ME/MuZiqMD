// Small DOM toolkit: element builder, icons, virtual list, menus, dialogs, toasts.

// tags are parsed once ("div.row.on#x" -> tag, id, class list); building a page makes thousands of elements
const TAGS = new Map();
const SVG_TAG = /^(svg|path|rect|circle|g|line|polyline|text)$/;
function parseTag(tag) {
  let t = TAGS.get(tag);
  if (t) return t;
  const m = tag.match(/^([a-z0-9-]+)?((?:[.#][\w-]+)*)$/i);
  const name = m[1] || 'div', cls = [];
  let id = '';
  for (const part of (m[2].match(/[.#][\w-]+/g) || [])) { if (part[0] === '.') cls.push(part.slice(1)); else id = part.slice(1); }
  t = { name, svg: SVG_TAG.test(name), cls: cls.join(' '), id };
  TAGS.set(tag, t);
  return t;
}
export function h(tag, props, ...kids) {
  const t = parseTag(tag);
  const el = t.svg ? document.createElementNS('http://www.w3.org/2000/svg', t.name) : document.createElement(t.name);
  if (t.cls) { if (t.svg) el.setAttribute('class', t.cls); else el.className = t.cls; }
  if (t.id) el.id = t.id;
  if (props != null && (typeof props !== 'object' || props instanceof Node || Array.isArray(props))) { kids.unshift(props); props = null; }
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') String(v).split(/\s+/).filter(Boolean).forEach(c => el.classList.add(c));
    else if (k === 'style' && typeof v === 'object') {
      for (const [sk, sv] of Object.entries(v)) {
        if (sv == null) continue;
        if (sk.startsWith('--')) el.style.setProperty(sk, sv); else el.style[sk] = sv;
      }
    }
    else if (k === 'html') el.innerHTML = v;
    else if (k === 'value' || k === 'checked' || k === 'selected' || k === 'indeterminate') el[k] = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  add(el, kids);
  return el;
}
export function add(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

// ---------- icons ----------
const P = {
  play: '<path d="M8 5.2v13.6c0 .8.9 1.3 1.6.9l10.6-6.8c.6-.4.6-1.3 0-1.7L9.6 4.3C8.9 3.9 8 4.4 8 5.2z" fill="currentColor" stroke="none"/>',
  pause: '<rect x="6.5" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" stroke="none"/><rect x="13.7" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" stroke="none"/>',
  next: '<path d="M6 6.2v11.6c0 .7.8 1.1 1.4.7l8.2-5.8c.5-.4.5-1.1 0-1.5L7.4 5.5C6.8 5.1 6 5.5 6 6.2z" fill="currentColor" stroke="none"/><path d="M18.5 5.5v13"/>',
  prev: '<path d="M18 6.2v11.6c0 .7-.8 1.1-1.4.7l-8.2-5.8a.9.9 0 0 1 0-1.5l8.2-5.7c.6-.4 1.4 0 1.4.7z" fill="currentColor" stroke="none"/><path d="M5.5 5.5v13"/>',
  shuffle: '<path d="M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 4.6c1 1.7 2.3 2.7 4.3 2.7H21"/><path d="M3 17h3.5c1.4 0 2.4-.5 3.2-1.4M14 8.4c.8-.9 1.8-1.4 3.2-1.4H21"/><path d="M18.5 4.5 21 7l-2.5 2.5M18.5 14.5 21 17l-2.5 2.5"/>',
  repeat: '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H19"/><path d="m16 3 3 3-3 3"/><path d="M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H5"/><path d="m8 21-3-3 3-3"/>',
  repeatOne: '<path d="M4 11V9.5A3.5 3.5 0 0 1 7.5 6H19"/><path d="m16 3 3 3-3 3"/><path d="M20 13v1.5a3.5 3.5 0 0 1-3.5 3.5H5"/><path d="m8 21-3-3 3-3"/><path d="M11.2 10.4 12.6 9.5v5"/>',
  heart: '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z"/>',
  heartFill: '<path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.4 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" fill="currentColor"/>',
  star: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/>',
  starFill: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z" fill="currentColor"/>',
  search: '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
  filter: '<path d="M4 6h16M7 12h10M10 18h4"/>',
  sort: '<path d="M7 4v16M4 17l3 3 3-3M17 20V4M14 7l3-3 3 3"/>',
  group: '<rect x="4" y="4" width="16" height="5" rx="1.5"/><rect x="4" y="11" width="16" height="4" rx="1.2"/><rect x="4" y="17" width="16" height="3" rx="1"/>',
  columns: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M9.5 5v14M14.5 5v14"/>',
  folder: '<path d="M3.5 7.5A1.5 1.5 0 0 1 5 6h4.2l2 2H19a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/>',
  note: '<path d="M9 18V6.5l10-2V16"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
  disc: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="2.5"/>',
  person: '<circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20c1.2-3.6 4-5.5 7.5-5.5s6.3 1.9 7.5 5.5"/>',
  tag: '<path d="M4 4h7.5L20 12.5 12.5 20 4 11.5z"/><circle cx="8.5" cy="8.5" r="1.3"/>',
  calendar: '<rect x="4" y="5.5" width="16" height="14" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
  list: '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.8" cy="6.5" r=".9" fill="currentColor"/><circle cx="4.8" cy="12" r=".9" fill="currentColor"/><circle cx="4.8" cy="17.5" r=".9" fill="currentColor"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
  chart: '<path d="M4 20h16"/><rect x="5.5" y="11" width="3" height="6.5" rx="1"/><rect x="10.5" y="6" width="3" height="11.5" rx="1"/><rect x="15.5" y="9" width="3" height="8.5" rx="1"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 13.5a7.6 7.6 0 0 0 0-3l2-1.6-2-3.4-2.4.9a7.6 7.6 0 0 0-2.6-1.5L14 2.5h-4l-.4 2.4A7.6 7.6 0 0 0 7 6.4l-2.4-.9-2 3.4 2 1.6a7.6 7.6 0 0 0 0 3l-2 1.6 2 3.4 2.4-.9a7.6 7.6 0 0 0 2.6 1.5l.4 2.4h4l.4-2.4a7.6 7.6 0 0 0 2.6-1.5l2.4.9 2-3.4z"/>',
  queue: '<path d="M4 6h12M4 11h12M4 16h7"/><path d="M15 14.5v6l5-3z" fill="currentColor"/>',
  lyrics: '<path d="M5 6.5h14M5 11h9M5 15.5h11M5 20h6"/>',
  more: '<circle cx="5.5" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.5" fill="currentColor" stroke="none"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  back: '<path d="m14.5 5-7 7 7 7"/>',
  chevron: '<path d="m9.5 5 7 7-7 7"/>',
  down: '<path d="m5 9.5 7 7 7-7"/>',
  sync: '<path d="M19.5 9A8 8 0 0 0 5 7.5M4.5 15A8 8 0 0 0 19 16.5"/><path d="M5 3.5v4h4M19 20.5v-4h-4"/>',
  volume: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/>',
  mute: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="m16 9.5 5 5M21 9.5l-5 5"/>',
  trash: '<path d="M5 7h14M10 7V5h4v2M7 7l1 12.5h8L17 7"/>',
  edit: '<path d="M5 19h4L19.5 8.5a2.1 2.1 0 0 0-3-3L6 16z"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  playlist: '<path d="M4 6h11M4 11h11M4 16h6"/><path d="M18 9v8.5"/><circle cx="16" cy="17.5" r="2"/><path d="M18 9l3-1"/>',
  smart: '<path d="M12 3.5 13.8 9l5.7 1.5-5.7 1.6L12 17.5l-1.8-5.4L4.5 10.5 10.2 9z"/><path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.8v.2"/>',
  refresh: '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19.5 4v4.5H15"/>',
  device: '<rect x="7" y="3" width="10" height="18" rx="2.5"/><path d="M11 17.5h2"/>',
  coin: '<circle cx="12" cy="12" r="8.5"/><path d="M14.5 9.2c-.5-.9-1.4-1.3-2.5-1.3-1.5 0-2.5.8-2.5 2s1.1 1.6 2.5 1.9c1.5.3 2.6.8 2.6 2.1s-1.1 2.2-2.6 2.2c-1.2 0-2.2-.5-2.7-1.4M12 6v1.9M12 16.1V18"/>',
  grip: '<circle cx="9" cy="7" r="1" fill="currentColor"/><circle cx="15" cy="7" r="1" fill="currentColor"/><circle cx="9" cy="12" r="1" fill="currentColor"/><circle cx="15" cy="12" r="1" fill="currentColor"/><circle cx="9" cy="17" r="1" fill="currentColor"/><circle cx="15" cy="17" r="1" fill="currentColor"/>',
  home: '<path d="M4 11 12 4l8 7v8.5H14.5v-5h-5v5H4z"/>',
  expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  moon: '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
  eq: '<path d="M5 20v-6M5 10V4M12 20v-9M12 7V4M19 20v-4M19 12V4"/><path d="M3 14h4M10 7h4M17 16h4"/>',
  dj: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3"/><path d="M12 3.5v3M18 12h2.5"/>',
  podcast: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
  warning: '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r=".6" fill="currentColor"/>',
  github: '<path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/>',
  cast: '<path d="M3 8V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6"/><path d="M3 12a9 9 0 0 1 9 9M3 16a5 5 0 0 1 5 5"/><circle cx="3.6" cy="20.4" r=".9" fill="currentColor"/>',
  speaker: '<rect x="6" y="3" width="12" height="18" rx="2.5"/><circle cx="12" cy="14" r="3.5"/><circle cx="12" cy="7" r="1" fill="currentColor"/>',
  link: '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
  connected: '<rect x="2.5" y="5" width="11" height="8" rx="1.5"/><path d="M5.5 16h5"/><rect x="15.5" y="8" width="6" height="11" rx="1.5"/><path d="M8 13v3"/>',
  update: '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v4.5h-4.5"/><path d="M12 8v5l3 2"/>',
  external: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v4.5A1.5 1.5 0 0 1 16.5 20h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
  tune: '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
  speed: '<path d="M5 17a8 8 0 1 1 14 0"/><path d="m12 13 4-4"/>',
  rewind: '<path d="M11 6 5 12l6 6M19 6l-6 6 6 6"/>',
  forward: '<path d="m13 6 6 6-6 6M5 6l6 6-6 6"/>',
  browse: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><circle cx="16.5" cy="7.5" r="3.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><path d="M13 13h7v7h-7z"/>',
  plugin: '<path d="M9 4.5a2 2 0 1 1 4 0V6h3.5a1.5 1.5 0 0 1 1.5 1.5V11h-1.5a2 2 0 1 0 0 4H18v3.5a1.5 1.5 0 0 1-1.5 1.5H13v-1.5a2 2 0 1 0-4 0V20H5.5A1.5 1.5 0 0 1 4 18.5V15h1.5a2 2 0 1 0 0-4H4V7.5A1.5 1.5 0 0 1 5.5 6H9z"/>',
  cloud: '<path d="M7 18a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 9.5a4.25 4.25 0 0 1-.5 8.5z"/>',
  chevronRight: '<path d="m9.5 5 7 7-7 7"/>',
  chevronLeft: '<path d="m14.5 5-7 7 7 7"/>',
  chevronUp: '<path d="m5 14.5 7-7 7 7"/>',
  chevronDown: '<path d="m5 9.5 7 7 7-7"/>',
  arrowLeft: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  arrowRight: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  sidebar: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M9.5 4.5v15"/>',
  panelBottom: '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5"/><path d="M3.5 14.5h17"/>',
  focus: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
  arrange: '<path d="M8 5v14M5 8l3-3 3 3M16 19V5M13 16l3 3 3-3"/>',
  book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 0 6.5 23H20v-5"/><path d="M8.5 7.5h7"/>',
  wave: '<path d="M3 12h2l2-6 3 12 3-9 2 6 2-3h4"/>',
  starHalf: '<path d="m12 4 2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/><path d="M12 4 9.6 9l-5.4.6 4 3.7-1.1 5.3L12 16z" fill="currentColor"/>',
  fullscreen: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
  exitFullscreen: '<path d="M9 4v5H4M20 9h-5V4M15 20v-5h5M4 15h5v5"/>',
  chapters: '<path d="M5 5.5h3v13H5zM10.5 5.5h3v13h-3z"/><path d="m16 6.2 2.9-.8 3.3 12.4-2.9.8z"/>',
  library: '<path d="M5 4.5v15M9.5 4.5v15"/><path d="m14 5 4.5 14"/>',
};
// Each icon is parsed once and then copied: making them from markup every time was a good part of
// the time a page change took on a phone.
const ICONS = new Map();
// icons plugins add or replace (an icon pack): name -> what was there before (undefined: nothing)
const REPLACED = new Map();
export function setIcon(name, body) {
  const m = /<svg[^>]*>([\s\S]*)<\/svg>/i.exec(body || '');
  if (m) body = m[1];
  if (!REPLACED.has(name)) REPLACED.set(name, P[name]);
  P[name] = body;
  ICONS.delete(name);
}
export function resetIcon(name) {
  if (!REPLACED.has(name)) return;
  const old = REPLACED.get(name);
  REPLACED.delete(name);
  if (old === undefined) delete P[name]; else P[name] = old;
  ICONS.delete(name);
}
export const hasIcon = name => !!P[name];
export function icon(name, cls = '') {
  let tpl = ICONS.get(name);
  if (!tpl) {
    tpl = document.createElement('span');
    tpl.className = 'icon';
    tpl.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (P[name] || '') + '</svg>';
    ICONS.set(name, tpl);
  }
  const el = tpl.cloneNode(true);
  if (cls) for (const c of cls.split('.')) if (c) el.classList.add(c);
  return el;
}
export function btn(iconName, label, onClick, cls = '') {
  return h('button.ibtn' + (cls ? '.' + cls : ''), { type: 'button', title: label, 'aria-label': label, onclick: onClick }, icon(iconName));
}

// ---------- formatters ----------
export function fmtTime(s) {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
  return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0');
}
export function fmtHours(secs) {
  const hrs = secs / 3600;
  if (hrs >= 10) return Math.round(hrs).toLocaleString() + ' h';
  if (hrs >= 1) return hrs.toFixed(1) + ' h';
  return Math.round(secs / 60) + ' min';
}
export function plural(n, one, many) { return n.toLocaleString() + ' ' + (n === 1 ? one : (many || one + 's')); }
export function fmtMoney(v, cur) {
  try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: cur || 'GBP' }).format(v); }
  catch (e) { return (cur || '') + ' ' + v.toFixed(2); }
}
export function ago(t) {
  if (!t) return 'never';
  const d = (Date.now() - t) / 1000;
  if (d < 60) return 'just now';
  if (d < 3600) return Math.round(d / 60) + ' min ago';
  if (d < 86400) return Math.round(d / 3600) + ' h ago';
  if (d < 86400 * 30) return Math.round(d / 86400) + ' days ago';
  return new Date(t).toLocaleDateString();
}

// ---------- building long pages in pieces ----------
// Put the first `now` items in at once and the rest in batches between frames, so a page with
// hundreds of cards shows straight away. Returns a function that stops the filling.
export function fillLater(parent, items, render, now = 24, batch = 48) {
  let i = 0, timer = 0, stopped = false;
  const put = n => { const f = document.createDocumentFragment(); for (const end = Math.min(items.length, i + n); i < end; i++) f.append(render(items[i], i)); parent.append(f); };
  put(now);
  // a page built ahead of time or kept out of sight fills in more slowly, leaving the phone to what's on screen
  const step = () => { if (stopped) return; put(batch); if (i < items.length) timer = setTimeout(step, parent.closest && parent.closest('.parked') ? 120 : 16); };
  if (i < items.length) timer = setTimeout(step, 60);
  return () => { stopped = true; clearTimeout(timer); };
}

// ---------- virtual list ----------
export class VList {
  constructor(scroller, { rowHeight, render, overscan = 8 }) {
    this.sc = scroller; this.rowH = rowHeight; this.render = render; this.over = overscan;
    this.items = [];
    this.sizer = h('div.vsizer');
    this.sc.append(this.sizer);
    this.rows = new Map();
    this.onScroll = () => { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.update(); }); };
    this.sc.addEventListener('scroll', this.onScroll, { passive: true });
    this.onShown = () => this.update();
    this.sc.addEventListener('muz-shown', this.onShown);
    this.ro = new ResizeObserver(() => this.update());
    this.ro.observe(this.sc);
  }
  setItems(items, keepScroll = true) {
    this.items = items;
    for (const el of this.rows.values()) el.remove();
    this.rows.clear();
    // an "empty" message from before (the list had nothing): gone now that it may have something
    for (const el of [...this.sizer.children]) if (!el.classList.contains('vrow')) el.remove();
    this.sizer.style.height = (items.length * this.rowH) + 'px';
    if (!keepScroll) this.sc.scrollTop = 0;
    this.update();
  }
  refresh() { for (const el of this.rows.values()) el.remove(); this.rows.clear(); this.update(); }
  offset() { return this.sizer.offsetTop; }
  update() {
    if (this.sc.parked) return;   // a kept page out of sight: it catches up when it's shown
    const top = this.sc.scrollTop - this.offset();
    const hgt = this.sc.clientHeight;
    const first = Math.max(0, Math.floor(top / this.rowH) - this.over);
    const last = Math.min(this.items.length - 1, Math.ceil((top + hgt) / this.rowH) + this.over);
    for (const [i, el] of this.rows) if (i < first || i > last) { el.remove(); this.rows.delete(i); }
    for (let i = first; i <= last; i++) {
      if (this.rows.has(i)) continue;
      const el = this.render(this.items[i], i);
      el.style.transform = `translateY(${i * this.rowH}px)`;
      el.classList.add('vrow');
      el.style.height = this.rowH + 'px';
      this.sizer.append(el);
      this.rows.set(i, el);
    }
  }
  scrollToIndex(i) { this.sc.scrollTop = this.offset() + i * this.rowH - this.sc.clientHeight / 3; }
  destroy() { this.sc.removeEventListener('scroll', this.onScroll); this.ro.disconnect(); }
}

// ---------- layer: menus, dialogs, toasts ----------
const layer = () => document.getElementById('layer');
let openMenu = null;
export function closeMenu() { if (openMenu) { openMenu.remove(); openMenu = null; } }

// Things the back button closes before it leaves the page: menus, dialogs, then anything that
// registered itself (full-screen lyrics or visualiser, the sidebar opened over a phone screen…).
const overlays = [];
export function pushOverlay(close) {
  overlays.push(close);
  return () => { const i = overlays.lastIndexOf(close); if (i >= 0) overlays.splice(i, 1); };
}
export function closeTopOverlay() {
  if (openMenu) { closeMenu(); return true; }
  if (openDlg) { closeDialog(); return true; }
  const f = overlays.pop();
  if (f) { f(); return true; }
  return false;
}
document.addEventListener('pointerdown', e => { if (openMenu && !openMenu.contains(e.target)) closeMenu(); }, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeMenu(); closeDialog(); } });

// items: [{label, icon, onClick, danger, checked, sub: [...] }] or '-' for a divider, or {heading}
export function menu(items, anchor) {
  closeMenu();
  const m = h('div.menu', { role: 'menu' });
  const build = (list) => list.forEach(it => {
    if (!it) return;
    if (it === '-') return m.append(h('div.menu-sep'));
    if (it.heading) return m.append(h('div.menu-head', it.heading));
    m.append(h('button.menu-item' + (it.danger ? '.danger' : '') + (it.checked ? '.checked' : ''), {
      type: 'button', role: 'menuitem', disabled: it.disabled,
      onclick: () => { closeMenu(); it.onClick && it.onClick(); },
    }, it.icon ? icon(it.icon) : h('span.icon'), h('span', it.label), it.checked ? icon('check', 'tick') : null));
  });
  build(items);
  layer().append(m);
  openMenu = m;
  const mobile = matchMedia('(max-width: 760px)').matches;
  if (mobile) { m.classList.add('sheet'); return m; }
  let x, y;
  if (anchor instanceof Event) { x = anchor.clientX; y = anchor.clientY; }
  else { const r = anchor.getBoundingClientRect(); x = r.left; y = r.bottom + 4; }
  const mw = m.offsetWidth, mh = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(x, innerWidth - mw - 8)) + 'px';
  m.style.top = (y + mh > innerHeight - 8 ? Math.max(8, y - mh - (anchor instanceof Event ? 0 : 40)) : y) + 'px';
  return m;
}

let openDlg = null;
export function closeDialog() { if (openDlg) { openDlg.remove(); openDlg = null; } }
export function dialog(title, body, actions = []) {
  closeDialog();
  const d = h('div.scrim', { onclick: e => { if (e.target === d) closeDialog(); } },
    h('div.dialog', { role: 'dialog', 'aria-label': title },
      h('div.dialog-head', h('h2', title), btn('close', 'Close', closeDialog)),
      h('div.dialog-body', body),
      actions.length ? h('div.dialog-actions', actions) : null));
  layer().append(d);
  openDlg = d;
  const f = d.querySelector('input, select, textarea');
  if (f) setTimeout(() => f.focus(), 30);
  return d;
}
export function prompt(title, label, value = '', okLabel = 'Save') {
  return new Promise(resolve => {
    const input = h('input.field', { value, 'aria-label': label });
    const ok = () => { const v = input.value.trim(); closeDialog(); resolve(v || null); };
    input.addEventListener('keydown', e => { if (e.key === 'Enter') ok(); });
    dialog(title, h('label.lbl', label, input), [
      h('button.btn.ghost', { onclick: () => { closeDialog(); resolve(null); } }, 'Cancel'),
      h('button.btn', { onclick: ok }, okLabel),
    ]);
  });
}
export function confirmBox(title, text, okLabel = 'Delete') {
  return new Promise(resolve => {
    dialog(title, h('p', text), [
      h('button.btn.ghost', { onclick: () => { closeDialog(); resolve(false); } }, 'Cancel'),
      h('button.btn.danger', { onclick: () => { closeDialog(); resolve(true); } }, okLabel),
    ]);
  });
}

export function toast(text, { action, onAction, ms = 3800, kind = '' } = {}) {
  let box = document.getElementById('toasts');
  if (!box) { box = h('div#toasts'); layer().append(box); }
  const t = h('div.toast' + (kind ? '.' + kind : ''), { role: 'status' }, h('span', text),
    action ? h('button.toast-act', { onclick: () => { onAction(); t.remove(); } }, action) : null);
  box.append(t);
  setTimeout(() => t.classList.add('out'), ms);
  setTimeout(() => t.remove(), ms + 400);
}

// Average colour of an image, for tinting the now-playing area.
export function dominantColor(img) {
  try {
    const c = document.createElement('canvas'); c.width = c.height = 16;
    const x = c.getContext('2d', { willReadFrequently: true });
    x.drawImage(img, 0, 0, 16, 16);
    const d = x.getImageData(0, 0, 16, 16).data;
    let r = 0, g = 0, b = 0, n = 0;
    for (let i = 0; i < d.length; i += 4) {
      const mx = Math.max(d[i], d[i + 1], d[i + 2]), mn = Math.min(d[i], d[i + 1], d[i + 2]);
      const w = 1 + (mx - mn) / 32; // favour saturated pixels
      r += d[i] * w; g += d[i + 1] * w; b += d[i + 2] * w; n += w;
    }
    return [r / n, g / n, b / n].map(Math.round);
  } catch (e) { return null; }
}
