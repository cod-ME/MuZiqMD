// Your other devices on this network: which are connected (a green dot), Sync now with them, and
// where the music plays — this phone, another of your devices (it plays from here, without the files),
// or a TV or speaker (DLNA or Chromecast). The phone keeps the queue; the native player does the talking.
import * as api from './api.js';
import { ctx } from './ctx.js';
import { h, icon, menu, toast } from './ui.js';

let status = { devices: [], output: null, guest: null };
let found = [];          // TVs and speakers from the last search
let foundAt = 0;
let searching = null;
const listeners = new Set();

export const linkStatus = () => status;
export const connected = () => (status.devices || []).filter(d => d.connected);
export function onLinks(fn) { listeners.add(fn); return () => listeners.delete(fn); }

export async function refreshLinks() {
  if (!api.isAndroid) return status;
  try { status = await api.get('/api/link/status'); } catch (e) { return status; }
  for (const fn of listeners) { try { fn(status); } catch (e) { /* a view that went away */ } }
  return status;
}

// every few seconds while the app is on screen (the phone says hello to your devices on its own)
export function watchLinks() {
  if (!api.isAndroid) return;
  refreshLinks();
  setInterval(() => { if (!document.hidden) refreshLinks(); }, 6000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { api.post('/api/link/poke', {}).catch(() => {}); setTimeout(refreshLinks, 1500); } });
}

// Sync with the devices that are connected right now (not the ones that are away).
export async function syncConnected() {
  const list = connected();
  if (!list.length) { toast('None of your devices is connected right now'); return; }
  for (const d of list) {
    const known = ctx.settings.peers.find(p => p.id === d.id);
    const peer = known || { id: d.id, name: d.name, host: d.host, port: d.port, code: d.code };
    if (known) { known.host = d.host; known.port = d.port; }
    await ctx.syncNow(peer);
  }
}

async function search(force = false) {
  if (searching) return searching;
  if (!force && Date.now() - foundAt < 45000) return found;
  searching = api.get('/api/out/find').then(list => { found = list || []; foundAt = Date.now(); return found; })
    .catch(() => found).finally(() => { searching = null; });
  return searching;
}

async function choose(id, name) {
  try {
    await api.post('/api/out/select', { id });
    toast(id ? 'Playing on ' + name : 'Playing on this phone');
    setTimeout(refreshLinks, 600);
    setTimeout(() => ctx.player.engine.poll && ctx.player.engine.poll(true), 700);
  } catch (e) { toast(e.message, { kind: 'warn' }); }
}

// "Play on": this phone, your connected devices, TVs and speakers.
export async function castMenu(anchor) {
  if (!api.isAndroid) { toast('Playing on other devices is in the phone and computer apps'); return; }
  await refreshLinks();
  const draw = () => {
    const cur = status.output && status.output.id;
    const items = [{ heading: 'Play on' },
      { label: 'This phone', icon: 'speaker', checked: !cur, onClick: () => cur && choose(null) }];
    const conn = connected();
    if (conn.length) {
      items.push('-', { heading: 'Your devices' });
      for (const d of conn) items.push({ label: d.name, icon: 'connected', checked: cur === 'dev:' + d.id, onClick: () => choose('dev:' + d.id, d.name) });
    }
    items.push('-', { heading: 'TVs and speakers' });
    if (cur && !cur.startsWith('dev:') && !found.some(o => o.id === cur)) items.push({ label: status.output.name, icon: 'cast', checked: true, onClick: () => {} });
    for (const o of found) items.push({ label: o.name, icon: 'cast', checked: o.id === cur, onClick: () => choose(o.id, o.name) });
    if (searching) items.push({ label: 'Looking on your network…', icon: 'search', disabled: true });
    else if (!found.length) items.push({ label: 'None found (DLNA or Chromecast, on this Wi-Fi)', disabled: true });
    items.push('-', { label: 'Look again', icon: 'search', onClick: () => { search(true); castMenu(anchor); } });
    if (!conn.length) items.push({ label: 'Pair one of your devices…', icon: 'plus', onClick: () => ctx.go('#/settings/sync') });
    return menu(items, anchor);
  };
  let m = draw();
  if (Date.now() - foundAt >= 45000 || searching) {
    await search();
    if (m && m.isConnected) m = draw();
  }
}

// The green "connected" chip with Sync now beside it (Now playing, the wide bar). Hidden when none is.
export function devicesChip(extraCls = '') {
  const label = h('span.link-name');
  const chip = h('button.link-pill' + extraCls, { type: 'button', title: 'Your devices', onclick: e => devicesMenu(e.currentTarget) }, icon('connected'), label);
  const sync = h('button.ibtn.link-sync', { type: 'button', title: 'Sync now', 'aria-label': 'Sync now', onclick: () => syncConnected() }, icon('sync'));
  const box = h('div.link-box', chip, sync);
  const draw = st => {
    const list = (st.devices || []).filter(d => d.connected);
    box.hidden = !list.length;
    label.textContent = list.length === 1 ? list[0].name : list.length + ' devices';
    chip.title = 'Connected: ' + list.map(d => d.name).join(', ');
    sync.title = 'Sync now with ' + list.map(d => d.name).join(', ');
  };
  draw(status);
  const off = onLinks(draw);
  box.destroy = off;
  return box;
}

function devicesMenu(anchor) {
  const items = [{ heading: 'Your devices' }];
  for (const d of status.devices || []) items.push({ label: d.name + (d.connected ? ' — connected' : ' — not connected'), icon: 'connected', disabled: !d.connected, onClick: () => {} });
  if (!(status.devices || []).length) items.push({ label: 'No devices paired yet', disabled: true });
  items.push('-', { label: 'Sync now', icon: 'sync', onClick: syncConnected },
    { label: 'Play on…', icon: 'cast', onClick: () => castMenu(anchor) },
    { label: 'Pair a device…', icon: 'plus', onClick: () => ctx.go('#/settings/sync') });
  menu(items, anchor);
}

// "Playing on the TV" / "Playing for Laptop" under the song in the bar
export function whereText(st) {
  if (st && st.output) return st.output.away ? st.output.name + ' is playing its own music' : 'Playing on ' + st.output.name;
  if (st && st.guest) return 'Playing for ' + (st.guest.name || 'another device');
  return '';
}
