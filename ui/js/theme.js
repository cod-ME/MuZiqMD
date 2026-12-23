// Themes (dark, pitch black, light) and accent colours, including a custom one.
import * as api from './api.js';
import { logoSVG, logoImg } from './logo.js';

export const THEMES = {
  dark: { label: 'Dark', bg: '#17131f', bar: '#1c1726' },
  black: { label: 'Pitch black', bg: '#000000', bar: '#000000' },
  light: { label: 'Light', bg: '#f8f6fa', bar: '#f0edf4' },
};
export const ACCENTS = {
  fuchsia: ['Fuchsia', '#ff4fa3'], cyan: ['Cyan', '#4fd2f0'], amber: ['Amber', '#ffb547'],
  lime: ['Lime', '#a6e35d'], violet: ['Violet', '#a98bff'], coral: ['Coral', '#ff7a6b'],
};

export function accentColor(s) {
  if (s.accent === 'custom' && /^#[0-9a-f]{6}$/i.test(s.customAccent || '')) return s.customAccent;
  return (ACCENTS[s.accent] || ACCENTS.fuchsia)[1];
}

function luminance(hex) {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

// Looks plugins add (js/plugins.js): THEMES['plugin:<plugin>:<look>'] = { label, bg, bar, light, plugin,
// colors: {bg, bg2, surface, surface2, line, text, muted, faint, scrim}, accent, font, css }. They sit on
// top of the dark or light look: their colours as CSS variables, their font and style sheet added.
const VARS = { bg: '--bg', bg2: '--bg-2', surface: '--surface', surface2: '--surface-2', line: '--line', text: '--text',
  muted: '--muted', faint: '--faint', scrim: '--scrim' };
export function addTheme(key, t) {
  const c = t.colors || {};
  THEMES[key] = { label: t.label, bg: c.bg || (t.light ? THEMES.light.bg : THEMES.dark.bg), bar: c.bg2 || c.bg || (t.light ? THEMES.light.bar : THEMES.dark.bar),
    light: !!t.light, plugin: t.plugin, colors: c, accent: t.accent || '', font: t.font || '', css: t.css || '' };
}
export function removeThemes(plugin) { for (const k of Object.keys(THEMES)) if (THEMES[k].plugin === plugin) delete THEMES[k]; }
function pluginLook(t) {
  const root = document.documentElement;
  for (const v of Object.values(VARS)) root.style.removeProperty(v);
  for (const v of ['--display', '--body', '--mono']) root.style.removeProperty(v);
  let st = document.getElementById('plugin-look');
  if (!t || !t.plugin) { if (st) st.remove(); return; }
  for (const [k, v] of Object.entries(t.colors || {})) if (VARS[k]) root.style.setProperty(VARS[k], v);
  if (t.font) for (const v of ['--display', '--body']) root.style.setProperty(v, `'${t.font}', 'Fira Code', ui-monospace, monospace`);
  if (!st) { st = document.createElement('style'); st.id = 'plugin-look'; document.head.append(st); }
  st.textContent = t.css || '';
}

let lastSent = '';
export function applyTheme(s) {
  const theme = THEMES[s.theme] ? s.theme : 'dark';
  const accent = accentColor(s);
  const root = document.documentElement;
  const look = THEMES[theme];
  root.dataset.theme = look.plugin ? (look.light ? 'light' : 'dark') : theme;
  pluginLook(look);
  root.dataset.accent = accent;      // canvases (visualisers) redo their colours when this changes
  root.style.setProperty('--accent', accent);
  // Text on top of the accent: dark ink on bright accents, white on deep ones.
  root.style.setProperty('--on-accent', luminance(accent) > 0.32 ? '#160e14' : '#ffffff');
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = THEMES[theme].bg;
  document.querySelectorAll('.logo-live').forEach(el => el.replaceChildren(logoImg(accent)));
  // The tab icon, for a browser. The phone app has no tab, and the WebView redrew the detailed willow
  // (1,400 shapes) on every page change, so there it goes.
  const fav = document.querySelector('link[rel="icon"]');
  if (fav && api.isAndroid) fav.remove();
  else if (fav) fav.href = 'data:image/svg+xml,' + encodeURIComponent(logoSVG(accent, { tile: THEMES[theme].bg }));
  const key = theme + accent + (look.bg || '');
  if (key !== lastSent) {
    lastSent = key;
    api.post('/api/theme', { theme: look.plugin ? (look.light ? 'light' : 'dark') : theme, bg: look.bg, bar: look.bar, accent,
      light: theme === 'light' || !!look.light }).catch(() => {});
  }
}

export function logoEl(cls = 'brand-mark') {
  const el = document.createElement('span');
  el.className = cls + ' logo-live';
  el.append(logoImg());
  return el;
}
