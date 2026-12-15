// Sync client: exchange event-log entries with another MuZiqMD (the desktop
// app runs the sync server). Each device's log is append-only and numbered,
// so a sync is "send what they lack, take what I lack" — nothing to merge.
import * as api from './api.js';

async function call(peer, path, payload) {
  const url = `http://${peer.host}:${peer.port || 47800}${path}`;
  const r = await api.net({ url, method: 'POST', body: JSON.stringify({ code: peer.code, ...payload }), headers: { 'Content-Type': 'application/json' }, timeout: 20000 });
  if (r.status === 403) throw new Error('Pairing code rejected by ' + peer.host);
  if (r.status === 0) {
    const e = new Error('Can’t reach ' + peer.host + ':' + (peer.port || 47800) + ' — ' + (r.error || 'no response'));
    e.unreachable = true;
    throw e;
  }
  if (r.status !== 200) throw new Error('Sync failed (HTTP ' + r.status + ')');
  return JSON.parse(r.body);
}

export async function syncWith(peer, state) {
  const info = await api.get('/api/info');
  const have = await api.get('/api/events/have');
  const remote = await call(peer, '/sync/have', { from: { id: info.deviceId, name: info.deviceName } });
  const send = [];
  for (const [dev, n] of Object.entries(have)) {
    const theirs = remote.have[dev] || 0;
    if (n > theirs) send.push(...await api.get('/api/events/get', { dev, after: theirs }));
  }
  const res = await call(peer, '/sync/exchange', { from: { id: info.deviceId, name: info.deviceName }, have, events: send });
  let received = 0;
  if (res.events && res.events.length) {
    const r = await api.post('/api/events/import', res.events);
    received = r.imported;
  }
  await state.refresh();
  return { sent: send.length, received, peer: remote.device };
}

export async function discover() {
  return api.get('/api/sync/discover');
}

// A device that moved to another address (routers hand out new ones): ask the network who's there,
// first by broadcast, then by knocking on every address of this Wi-Fi.
export async function findPeer(peer) {
  const match = o => (peer.id ? o.id === peer.id : (peer.name && o.name === peer.name));
  let list = [];
  try { list = await api.get('/api/sync/discover'); } catch (e) { list = []; }
  let hit = list.find(match);
  if (!hit) {
    try { list = await api.get('/api/sync/scan', { port: peer.port || 47800 }); } catch (e) { list = []; }
    hit = list.find(match);
  }
  return hit || null;
}

// Sync, and if the device can't be reached where it was: find where it is now, remember it, try again.
export async function syncWithRetry(peer, state) {
  try {
    return await syncWith(peer, state);
  } catch (e) {
    if (!e.unreachable) throw e;
    const hit = await findPeer(peer);
    if (hit && (hit.host !== peer.host || (hit.port || 47800) !== (peer.port || 47800))) {
      peer.host = hit.host;
      peer.port = hit.port || peer.port || 47800;
      const r = await syncWith(peer, state);
      r.moved = true;
      return r;
    }
    // maybe Wi-Fi was still waking up: one more go
    await new Promise(res => setTimeout(res, 1500));
    try { return await syncWith(peer, state); } catch (e2) {
      if (!e2.unreachable) throw e2;
      throw new Error(`Couldn’t find ${peer.name || peer.host} on this network. Is it on the same Wi-Fi, with MuZiqMD open?`);
    }
  }
}
