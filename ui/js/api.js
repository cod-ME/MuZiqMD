// Platform layer. Both backends (Linux Python server, Android WebView shell)
// expose the same /api/* routes; only POSTs differ on Android, where they go
// through the async JavaScript bridge because intercepted requests have no body.
const native = window.MuziqNative || null;
export const isAndroid = !!native;

let token = '';
(() => {
  const m = location.hash.match(/t=([\w-]+)/);
  if (m) {
    token = m[1];
    try { sessionStorage.setItem('muz-token', token); } catch (e) { /* ignore */ }
    history.replaceState(null, '', location.pathname);
  } else {
    try { token = sessionStorage.getItem('muz-token') || ''; } catch (e) { /* ignore */ }
  }
})();

export class ApiError extends Error {
  constructor(status, message) { super(message || ('HTTP ' + status)); this.status = status; }
}

export function url(path, params = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null) p.set(k, v);
  if (token) p.set('t', token);
  const q = p.toString();
  return path + (q ? '?' + q : '');
}

export async function get(path, params) {
  const r = await fetch(url(path, params));
  if (!r.ok) throw new ApiError(r.status, await r.text().catch(() => ''));
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r.text();
}

export async function getBytes(path, params) {
  const r = await fetch(url(path, params));
  if (!r.ok || r.status === 204) throw new ApiError(r.status === 204 ? 404 : r.status, '');
  return r.arrayBuffer();
}

// Android async bridge: Java calls window.__muzCb(id, json) when done.
let cbSeq = 0;
const pending = new Map();
window.__muzCb = (id, payload) => {
  const p = pending.get(id);
  if (!p) return;
  pending.delete(id);
  let o;
  try { o = JSON.parse(payload); } catch (e) { p.reject(new ApiError(500, 'bad response')); return; }
  if (o && o.__error) p.reject(new ApiError(o.status || 500, o.__error));
  else p.resolve(o);
};

export async function post(path, body, params) {
  const data = typeof body === 'string' ? body : JSON.stringify(body ?? {});
  if (native) {
    const id = ++cbSeq;
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject });
      native.post(id, url(path, params), data);
    });
  }
  const r = await fetch(url(path, params), { method: 'POST', body: data, headers: { 'Content-Type': 'application/json', 'X-Muz-Token': token } });
  if (!r.ok) throw new ApiError(r.status, await r.text().catch(() => ''));
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r.text();
}

export function mediaUrl(path) { return url('/media', { path }); }

// The cover, made small on Android for where it's drawn (`px` CSS pixels across): a big embedded
// cover shown as a thumbnail otherwise takes its full size in the WebView's memory.
const THUMB_STEPS = [64, 128, 256, 384, 512, 768];
export function thumbUrl(song, px) {
  const u = artUrl(song);
  if (!u || !isAndroid || !u.startsWith('/api/')) return u;
  const want = Math.ceil(px * (window.devicePixelRatio || 1));
  const w = THUMB_STEPS.find(x => x >= want) || 1024;
  return url('/api/thumb', { src: u.replace(/([?&])t=[^&]*&?/, '$1').replace(/[?&]$/, ''), w });
}

export function artUrl(song) {
  if (!song) return null;
  if (song.artOverride) return url('/api/cache', { name: song.artOverride });
  const pic = song.t && song.t.pic;
  if (pic) return url('/api/read', { path: song.p, off: pic[0], len: pic[1], type: pic[2] || 'image/jpeg' });
  if (song.cover) return url('/api/read', { path: song.cover, off: 0, len: 0, type: 'image/jpeg' });
  if (song.artCache) return url('/api/cache', { name: song.artCache });
  if (song.image) return song.image; // podcast artwork (remote)
  if (song.video && !song.remote) return url('/api/vart', { path: song.p }); // a video's cover, else a frame from it
  return null;
}

// Simple JSON file storage in the app's config folder.
export async function load(name, fallback) {
  try {
    const t = await get('/api/store', { name });
    const v = typeof t === 'string' ? (t ? JSON.parse(t) : null) : t;
    return v == null ? fallback : v;
  }
  catch (e) { if (e.status === 404) return fallback; throw e; }
}
export async function save(name, obj) { return post('/api/store', obj, { name }); }

// HTTP request performed by the backend (no CORS, allowlisted hosts + LAN only).
export async function net(req) { return post('/api/net', req); }
