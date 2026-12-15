// Podcasts: subscribe by search or feed address, stream or download episodes,
// pick up where you left off (synced), playback speed. Local podcast or
// audiobook folders from your library show up here too.
import { h, icon, btn, toast, prompt, confirmBox, dialog, closeDialog, fmtTime, plural, ago, menu } from './ui.js';
import { ctx } from './ctx.js';
import { hash16, norm } from './library.js';
import { searchPodcasts, fetchFeed, downloadTo } from './online.js';
import * as api from './api.js';
import { songList, doneTick } from './songlist.js';

const feeds = new Map(); // sub id -> parsed feed
export const remoteByUrl = new Map();

async function loadFeed(sub, force = false) {
  if (!force && feeds.has(sub.id)) return feeds.get(sub.id);
  const cacheName = 'cache/feed-' + sub.id + '.json';
  if (!force) {
    const c = await api.load(cacheName, null).catch(() => null);
    if (c && Date.now() - c.fetched < 6 * 3600e3) { feeds.set(sub.id, c); return c; }
  }
  const f = await fetchFeed(sub.url);
  f.fetched = Date.now();
  f.id = sub.id;
  feeds.set(sub.id, f);
  api.save(cacheName, f).catch(() => {});
  return f;
}

let downloaded = null;
async function downloads() {
  if (!downloaded) {
    try { downloaded = new Map((await api.get('/api/downloads')).map(d => [d.name, d.path])); } catch (e) { downloaded = new Map(); }
  }
  return downloaded;
}
// Downloads in progress: name -> 0..1 (the phone reports progress; tap again to stop)
const dlActive = new Map();
let dlPoll = null;
function pollDownloads() {
  if (dlPoll) return;
  dlPoll = setInterval(async () => {
    let pr = null;
    try { pr = await api.get('/api/downloads/progress'); } catch (e) { pr = null; }
    if (pr) for (const [n, f] of Object.entries(pr)) if (dlActive.has(n)) dlActive.set(n, f);
    document.querySelectorAll('.ep-dl[data-name]').forEach(paintDl);
    if (!dlActive.size) { clearInterval(dlPoll); dlPoll = null; }
  }, 600);
}
function paintDl(b) {
  const name = b.dataset.name;
  const f = dlActive.get(name);
  const done = !!(downloaded && downloaded.has(name));
  b.classList.toggle('done', done);
  b.classList.toggle('busy', f !== undefined && !done);
  if (done) {
    b.replaceChildren(icon('check'));
    b.title = 'Downloaded — plays without the internet';
    b.setAttribute('aria-label', 'Downloaded');
    b.disabled = true;
  } else if (f !== undefined) {
    b.replaceChildren(h('span.dl-ring', { style: { '--p': Math.round(f * 100) + '%' } }), icon('close'));
    b.title = `Downloading ${Math.round(f * 100)}% — tap to stop`;
    b.setAttribute('aria-label', b.title);
    b.disabled = false;
  } else {
    b.replaceChildren(icon('download'));
    b.title = 'Download';
    b.setAttribute('aria-label', 'Download');
    b.disabled = false;
  }
}
async function startDownload(feed, ep) {
  const name = fileName(feed, ep);
  await downloads();
  if (downloaded.has(name) || dlActive.has(name)) return;     // never downloaded twice
  dlActive.set(name, 0);
  document.querySelectorAll('.ep-dl[data-name]').forEach(paintDl);
  pollDownloads();
  try {
    const r = await downloadTo(ep.url, name);
    dlActive.delete(name);
    downloaded.set(name, r.path);
    if (!r.already) toast('Downloaded ' + ep.title);
  } catch (err) {
    dlActive.delete(name);
    if (!/cancel/i.test(err.message)) toast('Download failed: ' + err.message, { kind: 'warn' });
  }
  document.querySelectorAll('.ep-dl[data-name]').forEach(paintDl);
}
function stopDownload(feed, ep) { api.post('/api/downloads/cancel', { name: fileName(feed, ep) }).catch(() => {}); }
function dlButton(feed, ep) {
  const name = fileName(feed, ep);
  const b = h('button.ibtn.ep-dl', { type: 'button', 'data-name': name, onclick: e => {
    e.stopPropagation();
    if (downloaded && downloaded.has(name)) return;
    if (dlActive.has(name)) stopDownload(feed, ep); else startDownload(feed, ep);
  } });
  paintDl(b);
  if (!downloaded) downloads().then(() => paintDl(b));
  return b;
}

const fileName = (feed, ep) => 'podcasts/' + feed.id + '/' + hash16(ep.key) + '.' + ((ep.url.match(/\.(mp3|m4a|aac|ogg|opus|wav)(\?|$)/i) || [, 'mp3'])[1].toLowerCase());

// Turn an episode into something the player understands.
export function episodeSong(feed, ep, localPath) {
  const s = {
    p: localPath || ep.url, url: ep.url, remote: !localPath, podcast: true, key: ep.key,
    title: ep.title, artist: feed.title, artists: [feed.title], album: feed.title, albumArtist: feed.title,
    albumKey: 'pod|' + feed.id, genre: 'Podcast', genres: ['Podcast'], moods: [], mood: '', year: ep.date ? new Date(ep.date).getFullYear() : 0,
    dur: ep.dur || 0, track: 0, disc: 0, bpm: 0, file: ep.title, dir: '', a: ep.date, t: {}, image: ep.image || feed.image,
    codec: 'Podcast', composer: '', comment: '', host: feed.author || '',
  };
  remoteByUrl.set(s.p, s);
  return s;
}

export async function subscribe(url, title = '') {
  url = url.trim();
  if (!/^https?:\/\//i.test(url)) url = 'https://' + url;
  const id = hash16(url);
  toast('Adding podcast…');
  try {
    const f = await fetchFeed(url);
    await ctx.state.append({ type: 'sub', id, url, title: f.title || title, image: f.image || '' });
    f.id = id; f.fetched = Date.now();
    feeds.set(id, f);
    api.save('cache/feed-' + id + '.json', f).catch(() => {});
    toast('Subscribed to ' + (f.title || title));
    ctx.go('#/podcast/' + id);
  } catch (e) { toast('Couldn’t add it: ' + e.message, { kind: 'warn' }); }
}

function addDialog() {
  const input = h('input.field', { placeholder: 'Search podcasts, or paste a feed address', 'aria-label': 'Search podcasts' });
  const results = h('div.pod-results');
  const go = async () => {
    const v = input.value.trim();
    if (!v) return;
    if (/^https?:\/\/|\.(xml|rss)\b|\/feed/i.test(v)) { closeDialog(); subscribe(v); return; }
    results.replaceChildren(h('p.muted.pulse', 'Searching…'));
    try {
      const hits = await searchPodcasts(v);
      results.replaceChildren(...(hits.length ? hits.map(p => h('button.pod-hit', { type: 'button', onclick: () => { closeDialog(); subscribe(p.url, p.title); } },
        h('img', { src: p.image, alt: '', loading: 'lazy' }), h('span.stext', h('span.stitle', p.title), h('span.ssub', p.author + (p.genre ? ', ' + p.genre : ''))))) : [h('p.muted', 'Nothing found.')]));
    } catch (e) { results.replaceChildren(h('p.error', 'Search failed: ' + e.message)); }
  };
  input.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
  dialog('Add a podcast', h('div', h('div.inline', input, h('button.btn', { type: 'button', onclick: go }, 'Search')), results), []);
}

function progressOf(ep) {
  const pos = ctx.state.positions.get(ep.key), done = ctx.state.done.get(ep.key);
  if (done && done.v) return 1;
  return pos && ep.dur ? Math.min(1, pos.t / ep.dur) : 0;
}

export function podcastsView() {
  const st = ctx.state;
  const page = h('div.scroller.pods', h('div.page-head', h('h1.page-title', 'Podcasts'),
    h('button.btn', { type: 'button', onclick: addDialog }, icon('plus'), h('span', 'Add podcast'))));
  const subs = st.listSubs();
  // Continue listening
  const cont = h('div');
  page.append(cont);
  if (!subs.length && !ctx.lib.podcasts.length) {
    page.append(h('div.empty-big', h('h2', 'No podcasts yet'),
      h('p.muted', 'Search for a show or paste its feed address. You can also mark a library folder as podcasts or audiobooks in Settings, so those files live here instead of mixing with your music.'),
      h('button.btn.big', { type: 'button', onclick: addDialog }, icon('search'), h('span', 'Find a podcast'))));
    return page;
  }
  if (subs.length) {
    page.append(h('h2.section-title', 'Shows'));
    const grid = h('div.grid');
    for (const s of subs) grid.append(h('a.card', { href: '#/podcast/' + s.id }, h('div.cover', s.image ? h('img', { src: s.image, alt: '', loading: 'lazy' }) : icon('podcast')), h('div.card-title', s.title || s.url)));
    page.append(grid);
    // Fill "continue listening" from cached feeds.
    (async () => {
      await downloads();
      const items = [];
      for (const s of subs) {
        let f; try { f = await loadFeed(s); } catch (e) { continue; }
        for (const ep of f.episodes.slice(0, 50)) { const pr = progressOf(ep); if (pr > 0.01 && pr < 0.97) items.push([f, ep, st.positions.get(ep.key).ts]); }
      }
      items.sort((a, b) => b[2] - a[2]);
      if (items.length) cont.append(h('h2.section-title', 'Continue listening'), h('div.rows', items.slice(0, 6).map(([f, ep]) => episodeRow(f, ep))));
    })();
  }
  if (ctx.lib.podcasts.length) {
    page.append(h('h2.section-title', 'On this device'), h('p.muted.pad', plural(ctx.lib.podcasts.length, 'file') + ' from your podcast and audiobook folders.'));
    const list = songList({ key: 'pods-local', title: 'Podcasts on this device', label: 'Podcasts', songs: () => ctx.lib.podcasts, defaultSort: [{ field: 'album', dir: 1 }, { field: 'track', dir: 1 }, { field: 'file', dir: 1 }], groupable: false });
    list.classList.add('embedded');
    page.append(list);
  }
  return page;
}

function episodeRow(feed, ep) {
  const pr = progressOf(ep);
  const local = downloaded && downloaded.get(fileName(feed, ep));
  const play = async () => {
    const dl = await downloads();
    // this episode, then the ones after it in the list you haven't finished (so the player moves on to
    // an unplayed episode by itself, with the app closed too)
    const after = feed.episodes.slice(feed.episodes.indexOf(ep) + 1).filter(e => progressOf(e) < 1);
    const eps = [ep, ...after].slice(0, 30).map(e => episodeSong(feed, e, dl.get(fileName(feed, e))));
    ctx.player.playList(eps, 0, { shuffle: false, label: feed.title });
  };
  const row = h('div.ep-row' + (pr >= 1 ? '.done' : ''),
    h('button.ep-play', { type: 'button', 'aria-label': 'Play ' + ep.title, onclick: play }, icon('play')),
    h('div.stext', h('div.stitle', pr >= 1 ? doneTick({ podcast: true }, true) : null, ep.title),
      h('div.ssub', [ep.date ? new Date(ep.date).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '', ep.dur ? fmtTime(ep.dur) : '', pr >= 1 ? 'Played' : pr > 0 ? Math.round((1 - pr) * ep.dur / 60) + ' min left' : '', local ? 'Downloaded' : ''].filter(Boolean).join(', ')),
      pr > 0 && pr < 1 ? h('div.ep-bar', h('i', { style: { width: (pr * 100).toFixed(1) + '%' } })) : null),
    dlButton(feed, ep),
    btn('more', 'Episode options', e => menu([
      (downloaded && downloaded.has(fileName(feed, ep))) ? { label: 'Delete download', icon: 'trash', onClick: async () => { await api.post('/api/downloads/delete', { name: fileName(feed, ep) }); downloaded = null; ctx.render(); } }
        : dlActive.has(fileName(feed, ep)) ? { label: 'Stop downloading', icon: 'close', onClick: () => stopDownload(feed, ep) }
          : { label: 'Download', icon: 'download', onClick: () => startDownload(feed, ep) },
      { label: pr >= 1 ? 'Mark as not played' : 'Mark as played', icon: 'check', onClick: async () => { await ctx.state.append({ type: 'done', k: ep.key, v: pr < 1 }); if (pr >= 1) await ctx.state.append({ type: 'pos', k: ep.key, t: 0 }); ctx.render(); } },
      { label: 'Play next', icon: 'queue', onClick: async () => { const dl = await downloads(); ctx.player.playNext([episodeSong(feed, ep, dl.get(fileName(feed, ep)))]); } },
      { label: 'Show notes', icon: 'info', onClick: () => dialog(ep.title, h('div.notes', ep.notes || 'No notes.')) },
    ], e.currentTarget)));
  return row;
}

export function podcastView(id) {
  const sub = ctx.state.subs.get(id);
  const page = h('div.scroller.pods');
  if (!sub || sub.del) { page.append(h('div.empty-inline', 'You’re not subscribed to this podcast.')); return page; }
  const body = h('div', h('p.muted.pulse.pad', 'Loading episodes…'));
  page.append(body);
  const draw = async (force) => {
    let f;
    try { [f] = await Promise.all([loadFeed(sub, force), downloads()]); }
    catch (e) { body.replaceChildren(h('p.error.pad', 'Couldn’t load the feed: ' + e.message), h('button.btn.ghost', { type: 'button', onclick: () => draw(true) }, 'Try again')); return; }
    body.replaceChildren(
      h('header.hero', h('div.cover.hero-art', f.image ? h('img', { src: f.image, alt: '' }) : icon('podcast')),
        h('div.hero-text', h('div.kicker', 'Podcast'), h('h1.hero-title', f.title || sub.title),
          f.author ? h('div.hero-line', f.author) : null,
          h('div.hero-line.muted', plural(f.episodes.length, 'episode') + ', updated ' + ago(f.fetched)),
          h('div.hero-actions',
            h('button.btn', { type: 'button', onclick: () => { const ep = f.episodes.find(e => progressOf(e) < 1) || f.episodes[0]; if (ep) episodeRow(f, ep).querySelector('.ep-play').click(); } }, icon('play'), h('span', 'Play latest unplayed')),
            btn('refresh', 'Check for new episodes', () => { body.replaceChildren(h('p.muted.pulse.pad', 'Refreshing…')); draw(true); }),
            btn('trash', 'Unsubscribe', async () => { if (await confirmBox('Unsubscribe?', `“${f.title}” will be removed on all your synced devices. Downloaded episodes are deleted from this device.`, 'Unsubscribe')) { await ctx.state.append({ type: 'sub', id, url: sub.url, title: sub.title, del: true }); api.post('/api/downloads/delete', { name: 'podcasts/' + id }).catch(() => {}); ctx.go('#/podcasts'); } })))),
      f.description ? h('p.pod-desc', f.description.slice(0, 600)) : null,
      h('div.rows', f.episodes.slice(0, 200).map(ep => episodeRow(f, ep))));
  };
  draw(false);
  return page;
}

// Speed control shown for podcasts.
export const SPEEDS = [0.75, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5];
export { norm };
