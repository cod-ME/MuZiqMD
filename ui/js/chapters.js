// Chapters inside media files, read straight from the file (the same way tags are):
//   MP3      ID3v2 CHAP frames (with a TIT2 title inside)
//   MP4/M4A/M4B/M4V   the Nero 'chpl' list in moov/udta
//   Matroska / WebM (mkv, mka, webm)   the Chapters element
//   Ogg / Opus   CHAPTER001=00:00:00.000 + CHAPTER001NAME=… comments
// Result: [{ start: seconds, title }] sorted by start, or [] when a file has none.
import * as api from './api.js';
import { RangeReader } from './tags.js';

const cache = new Map();

export function chapterAt(chapters, t) {
  let cur = null;
  for (const c of chapters) { if (c.start <= t + 0.05) cur = c; else break; }
  return cur || chapters[0] || null;
}

export function chaptersOf(song) {
  if (!song || song.remote) return Promise.resolve([]);
  const key = song.p + '|' + (song.s || 0);
  if (!cache.has(key)) {
    cache.set(key, read(song).catch(() => []));
    if (cache.size > 300) cache.delete(cache.keys().next().value);
  }
  return cache.get(key);
}

async function read(song) {
  const size = song.s || 0;
  if (!size) return [];
  const r = new RangeReader((off, len) => api.getBytes('/api/read', { path: song.p, off, len }), size);
  const head = await r.read(0, 12);
  const str = (b, i, n) => String.fromCharCode(...b.subarray(i, i + n));
  let out = [];
  if (str(head, 0, 3) === 'ID3') out = await id3(r);
  else if (str(head, 4, 4) === 'ftyp') out = await mp4(r, size);
  else if (head[0] === 0x1a && head[1] === 0x45 && head[2] === 0xdf && head[3] === 0xa3) out = await mkv(r, size);
  else if (str(head, 0, 4) === 'OggS') out = await ogg(r);
  out = out.filter(c => isFinite(c.start)).sort((a, b) => a.start - b.start);
  return out.length > 1 || (out.length === 1 && out[0].title) ? out : [];
}

// ---------- MP3: ID3v2 CHAP ----------
const be32 = (b, i) => ((b[i] << 24) >>> 0) + (b[i + 1] << 16) + (b[i + 2] << 8) + b[i + 3];
const syncsafe = (b, i) => (b[i] << 21) | (b[i + 1] << 14) | (b[i + 2] << 7) | b[i + 3];
function text(b, enc) {
  try {
    if (enc === 1 || enc === 2) {
      let s = new TextDecoder(enc === 2 ? 'utf-16be' : 'utf-16').decode(b);
      return s.replace(/\u0000+$/, '');
    }
    return new TextDecoder(enc === 3 ? 'utf-8' : 'latin1').decode(b).replace(/\u0000+$/, '');
  } catch (e) { return ''; }
}
async function id3(r) {
  const h = await r.read(0, 10);
  const ver = h[3], size = syncsafe(h, 6);
  const tag = await r.read(10, size);
  const out = [];
  let i = (h[5] & 0x40) ? (ver === 4 ? syncsafe(tag, 0) : be32(tag, 0) + 4) : 0;
  while (i + 10 <= tag.length) {
    const id = String.fromCharCode(tag[i], tag[i + 1], tag[i + 2], tag[i + 3]);
    if (!/^[A-Z0-9]{4}$/.test(id)) break;
    const len = ver === 4 ? syncsafe(tag, i + 4) : be32(tag, i + 4);
    const body = tag.subarray(i + 10, i + 10 + len);
    if (id === 'CHAP') {
      let k = body.indexOf(0);
      if (k >= 0 && k + 17 <= body.length) {
        const start = be32(body, k + 1) / 1000;
        let title = '';
        let j = k + 17;
        while (j + 10 <= body.length) {
          const sid = String.fromCharCode(body[j], body[j + 1], body[j + 2], body[j + 3]);
          const sl = ver === 4 ? syncsafe(body, j + 4) : be32(body, j + 4);
          if (sid === 'TIT2' && sl > 1) title = text(body.subarray(j + 11, j + 10 + sl), body[j + 10]);
          j += 10 + sl;
        }
        out.push({ start, title });
      }
    }
    i += 10 + len;
  }
  return out;
}

// ---------- MP4: moov/udta/chpl ----------
async function boxes(r, start, end) {
  const out = [];
  let i = start;
  while (i + 8 <= end) {
    const b = await r.read(i, 16);
    let len = be32(b, 0);
    const type = String.fromCharCode(b[4], b[5], b[6], b[7]);
    let hdr = 8;
    if (len === 1) { len = be32(b, 8) * 4294967296 + be32(b, 12); hdr = 16; }
    else if (len === 0) len = end - i;
    if (len < 8) break;
    out.push({ type, start: i + hdr, end: Math.min(end, i + len) });
    i += len;
  }
  return out;
}
async function mp4(r, size) {
  const top = await boxes(r, 0, size);
  const moov = top.find(b => b.type === 'moov');
  if (!moov) return [];
  const udta = (await boxes(r, moov.start, moov.end)).find(b => b.type === 'udta');
  if (!udta) return [];
  const chpl = (await boxes(r, udta.start, udta.end)).find(b => b.type === 'chpl');
  if (!chpl) return [];
  const b = await r.read(chpl.start, chpl.end - chpl.start);
  // version(1) flags(3) [reserved(1) in version 1] count(1 or 4)
  let i = 4;
  let n;
  if (b[0] === 1) { i += 1; n = b[i]; i += 1; } else { n = b[i]; i += 1; }
  if (n === 0 && b.length > 9) { n = be32(b, 5); i = 9; }
  const out = [];
  for (let k = 0; k < n && i + 9 <= b.length; k++) {
    const t = (be32(b, i) * 4294967296 + be32(b, i + 4)) / 1e7;   // 100 ns units
    const l = b[i + 8];
    const title = new TextDecoder('utf-8').decode(b.subarray(i + 9, i + 9 + l));
    out.push({ start: t, title });
    i += 9 + l;
  }
  return out;
}

// ---------- Matroska ----------
function vint(b, i, keepMarker = false) {
  const first = b[i];
  let len = 1, mask = 0x80;
  while (len <= 8 && !(first & mask)) { len++; mask >>= 1; }
  if (len > 8) return null;
  let v = keepMarker ? first : first & (mask - 1);
  for (let k = 1; k < len; k++) v = v * 256 + b[i + k];
  return { v, len };
}
function uint(b, i, n) { let v = 0; for (let k = 0; k < n; k++) v = v * 256 + b[i + k]; return v; }
function* elements(b, start, end) {
  let i = start;
  while (i < end) {
    const id = vint(b, i, true); if (!id) return;
    const sz = vint(b, i + id.len); if (!sz) return;
    const dataStart = i + id.len + sz.len;
    const unknown = sz.v === Math.pow(2, 7 * sz.len) - 1;
    const dataEnd = unknown ? end : Math.min(end, dataStart + sz.v);
    yield { id: id.v, start: dataStart, end: dataEnd, size: sz.v, unknown };
    if (unknown) return;
    i = dataStart + sz.v;
  }
}
const ID = { EBML: 0x1a45dfa3, Segment: 0x18538067, SeekHead: 0x114d9b74, Seek: 0x4dbb, SeekID: 0x53ab, SeekPos: 0x53ac,
  Chapters: 0x1043a770, Edition: 0x45b9, Atom: 0xb6, TimeStart: 0x91, Display: 0x80, String: 0x85, Cluster: 0x1f43b675,
  Hidden: 0x98, Enabled: 0x4598 };
function parseChapters(b, start, end) {
  const out = [];
  for (const ed of elements(b, start, end)) {
    if (ed.id !== ID.Edition) continue;
    for (const at of elements(b, ed.start, ed.end)) {
      if (at.id !== ID.Atom) continue;
      let t = 0, title = '', hidden = false;
      for (const f of elements(b, at.start, at.end)) {
        if (f.id === ID.TimeStart) t = uint(b, f.start, f.end - f.start) / 1e9;
        else if (f.id === ID.Hidden) hidden = uint(b, f.start, f.end - f.start) === 1;
        else if (f.id === ID.Display && !title) {
          for (const d of elements(b, f.start, f.end)) if (d.id === ID.String) title = new TextDecoder('utf-8').decode(b.subarray(d.start, d.end));
        }
      }
      if (!hidden) out.push({ start: t, title });
    }
    if (out.length) break;   // the first (default) edition
  }
  return out;
}
async function mkv(r, size) {
  const head = await r.read(0, Math.min(size, 256 * 1024));
  let seg = null;
  for (const e of elements(head, 0, head.length)) { if (e.id === ID.Segment) { seg = e; break; } }
  if (!seg) return [];
  let chaptersAt = null;
  for (const e of elements(head, seg.start, head.length)) {
    if (e.id === ID.Chapters) {
      if (e.end <= head.length && e.start + e.size <= head.length) return parseChapters(head, e.start, e.start + e.size);
      chaptersAt = { pos: e.start, size: e.size }; break;
    }
    if (e.id === ID.SeekHead) {
      for (const sk of elements(head, e.start, e.end)) {
        if (sk.id !== ID.Seek) continue;
        let sid = 0, spos = 0;
        for (const f of elements(head, sk.start, sk.end)) {
          if (f.id === ID.SeekID) sid = uint(head, f.start, f.end - f.start);
          if (f.id === ID.SeekPos) spos = uint(head, f.start, f.end - f.start);
        }
        if (sid === ID.Chapters) chaptersAt = { el: seg.start + spos };
      }
    }
    if (e.id === ID.Cluster) break;
  }
  if (!chaptersAt) return [];
  if (chaptersAt.el != null) {
    const b = await r.read(chaptersAt.el, 16);
    const id = vint(b, 0, true), sz = id && vint(b, id.len);
    if (!id || id.v !== ID.Chapters || !sz) return [];
    chaptersAt = { pos: chaptersAt.el + id.len + sz.len, size: sz.v };
  }
  if (chaptersAt.size > 4 << 20) return [];
  const body = await r.read(chaptersAt.pos, chaptersAt.size);
  return parseChapters(body, 0, body.length);
}

// ---------- Ogg / Opus: CHAPTERxxx comments ----------
async function ogg(r) {
  const b = await r.read(0, 128 * 1024);
  const s = new TextDecoder('utf-8', { fatal: false }).decode(b);
  const out = [];
  const re = /CHAPTER(\d{2,3})=(\d+):(\d+):(\d+(?:\.\d+)?)/gi;
  let m;
  while ((m = re.exec(s))) {
    const n = m[1];
    const t = +m[2] * 3600 + +m[3] * 60 + parseFloat(m[4]);
    const nm = new RegExp('CHAPTER' + n + 'NAME=([^\\u0000-\\u001f]*)', 'i').exec(s);
    out.push({ start: t, title: nm ? nm[1].replace(/[\u0000-\u001f].*$/, '') : '' });
  }
  return out;
}
