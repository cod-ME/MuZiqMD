// Shared application context (filled in by app.js).
import * as api from './api.js';
import { DEFAULT_ORDER } from './lyrics.js';

export const DEFAULT_SETTINGS = {
  roots: [],
  scanOnStart: true,
  updateCheck: true,         // check GitHub for a newer version at start (Android; not when F-Droid brings updates)
  autoUpdate: false,         // download and install new versions by themselves (off unless you turn it on)
  plugins: {},               // plugins: id -> {on, settings, catalogue} (js/plugins.js)
  pluginCatalogue: '',       // where Browse plugins looks ('' = MuZiqMD's own catalogue)
  guessFromFolders: true,
  lyricsOrder: DEFAULT_ORDER,
  lyricsOff: [],
  musixmatchKey: '',
  currency: /GB|IE|UK/.test(navigator.language || '') || (navigator.language || '').startsWith('en-GB') ? 'GBP' : 'USD',
  service: 'spotify',
  price: null,
  theme: 'dark',
  accent: 'fuchsia',
  customAccent: '#ff4fa3',
  columns: ['track', 'title', 'artist', 'album', 'year', 'genre', 'duration', 'plays'],
  songSort: [{ field: 'artist', dir: 1 }, { field: 'year', dir: 1 }, { field: 'album', dir: 1 }, { field: 'track', dir: 1 }],
  peers: [],
  autoSync: true,
  syncEvery: 15,
  crossfade: 0,
  smartCrossfade: true,
  skipFade: true,
  eq: { on: false, preset: 'Flat', preamp: 0, gains: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0] },
  shuffleProfile: 'true',
  autoArt: true,
  autoLyrics: true,
  autoMoods: true,
  onlineDj: true,
  wifiOnly: true,
  lastfmKey: '',
  podcastRoots: [],
  // v3
  audiobookRoots: [], resumePodcasts: true, resumeBooks: true, videoFiles: true,
  navOrder: null, navHidden: [], sideFold: {}, sideH: {},
  thumbs: true, visualizer: true, followPlaying: true, seekStep: 10,
  customMoods: [],
  autoDuck: false, duckLevel: 0.35, duckMic: true, duckVoice: false, duckVoiceDb: -45,
  // the whole song's waveform in the seek bar; lyrics beside the page (wide screens); how far a section
  // is dragged before it fills the screen (%); built-in moods you removed; the bottom tabs' order
  waveformSeek: true, lyricsPanel: true, fillAt: 85, hiddenMoods: [], tabOrder: null,
};

export const ctx = {
  lib: null, state: null, player: null, info: {}, settings: { ...DEFAULT_SETTINGS },
  view: { query: '', group: '', browseSort: 'name' },
  go(hash) { if (location.hash !== hash) location.hash = hash; else ctx.render(); },
  render() {},
  async saveSettings(patch) {
    Object.assign(ctx.settings, patch || {});
    for (const fn of settingsListeners) { try { fn(patch || {}); } catch (e) { console.error(e); } }
    await api.save('settings.json', ctx.settings);
  },
  onSettings(fn) { settingsListeners.push(fn); },
};
const settingsListeners = [];
