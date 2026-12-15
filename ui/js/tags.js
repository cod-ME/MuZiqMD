// Audio tag + stream-info parser shared by Linux and Android, so both devices
// read identical metadata (which keeps song identities in sync).
// Formats: MP3 (ID3v2.2-2.4, ID3v1, APEv2), FLAC, Ogg Vorbis/Opus/FLAC, MP4/M4A
// (AAC/ALAC), WAV, AIFF, APE, WavPack, WMA/ASF.

export class RangeReader {
  constructor(fetchRange, size, blockSize = 65536) {
    this.fetchRange = fetchRange; this.size = size; this.bs = blockSize; this.cache = new Map();
  }
  block(i) {
    let p = this.cache.get(i);
    if (!p) {
      const off = i * this.bs;
      const len = Math.min(this.bs, this.size - off);
      p = this.fetchRange(off, len).then(b => new Uint8Array(b));
      this.cache.set(i, p);
      if (this.cache.size > 48) this.cache.delete(this.cache.keys().next().value);
    }
    return p;
  }
  async read(off, len) {
    off = Math.max(0, Math.floor(off));
    if (off >= this.size || len <= 0) return new Uint8Array(0);
    len = Math.min(len, this.size - off);
    if (len > 4 * this.bs) return new Uint8Array(await this.fetchRange(off, len));
    const first = Math.floor(off / this.bs), last = Math.floor((off + len - 1) / this.bs);
    const out = new Uint8Array(len);
    let pos = 0;
    for (let i = first; i <= last; i++) {
      const b = await this.block(i);
      const start = i * this.bs;
      const s = Math.max(off, start) - start;
      const e = Math.min(off + len, start + b.length) - start;
      if (e <= s) break;
      out.set(b.subarray(s, e), pos);
      pos += e - s;
    }
    return out.subarray(0, pos);
  }
}

const dec = {
  latin1: new TextDecoder('latin1'), utf8: new TextDecoder('utf-8'),
  u16le: new TextDecoder('utf-16le'), u16be: new TextDecoder('utf-16be'),
};
const u32be = (b, i) => ((b[i] << 24) >>> 0) + (b[i + 1] << 16) + (b[i + 2] << 8) + b[i + 3];
const u32le = (b, i) => ((b[i + 3] << 24) >>> 0) + (b[i + 2] << 16) + (b[i + 1] << 8) + b[i];
const u16le = (b, i) => b[i] | (b[i + 1] << 8);
const u16be = (b, i) => (b[i] << 8) | b[i + 1];
const u64le = (b, i) => u32le(b, i + 4) * 4294967296 + u32le(b, i);
const syncsafe = (b, i) => ((b[i] & 0x7f) << 21) | ((b[i + 1] & 0x7f) << 14) | ((b[i + 2] & 0x7f) << 7) | (b[i + 3] & 0x7f);
const ascii = (b, i, n) => dec.latin1.decode(b.subarray(i, i + n));
const clean = s => (s || '').replace(/\u0000+$/g, '').replace(/^﻿/, '').trim();

export const GENRES = ('Blues,Classic Rock,Country,Dance,Disco,Funk,Grunge,Hip-Hop,Jazz,Metal,New Age,Oldies,Other,Pop,R&B,Rap,Reggae,Rock,Techno,Industrial,Alternative,Ska,Death Metal,Pranks,Soundtrack,Euro-Techno,Ambient,Trip-Hop,Vocal,Jazz+Funk,Fusion,Trance,Classical,Instrumental,Acid,House,Game,Sound Clip,Gospel,Noise,AlternRock,Bass,Soul,Punk,Space,Meditative,Instrumental Pop,Instrumental Rock,Ethnic,Gothic,Darkwave,Techno-Industrial,Electronic,Pop-Folk,Eurodance,Dream,Southern Rock,Comedy,Cult,Gangsta,Top 40,Christian Rap,Pop/Funk,Jungle,Native American,Cabaret,New Wave,Psychedelic,Rave,Showtunes,Trailer,Lo-Fi,Tribal,Acid Punk,Acid Jazz,Polka,Retro,Musical,Rock & Roll,Hard Rock,Folk,Folk-Rock,National Folk,Swing,Fast Fusion,Bebop,Latin,Revival,Celtic,Bluegrass,Avantgarde,Gothic Rock,Progressive Rock,Psychedelic Rock,Symphonic Rock,Slow Rock,Big Band,Chorus,Easy Listening,Acoustic,Humour,Speech,Chanson,Opera,Chamber Music,Sonata,Symphony,Booty Bass,Primus,Porn Groove,Satire,Slow Jam,Club,Tango,Samba,Folklore,Ballad,Power Ballad,Rhythmic Soul,Freestyle,Duet,Punk Rock,Drum Solo,A Cappella,Euro-House,Dance Hall,Goa,Drum & Bass,Club-House,Hardcore,Terror,Indie,BritPop,Afro-Punk,Polsk Punk,Beat,Christian Gangsta Rap,Heavy Metal,Black Metal,Crossover,Contemporary Christian,Christian Rock,Merengue,Salsa,Thrash Metal,Anime,JPop,Synthpop').split(',');

function normGenre(g) {
  g = clean(g);
  if (!g) return '';
  if (/^\d+$/.test(g)) return GENRES[+g] || g;
  return g.replace(/\((\d+)\)([^(]*)/g, (m, n, rest) => (rest.trim() ? rest.trim() : (GENRES[+n] || '')) + ';')
    .replace(/\(RX\)/g, 'Remix;').replace(/\(CR\)/g, 'Cover;').replace(/;+$/, '').trim();
}

function setNum(meta, key, totalKey, v) {
  const m = String(v).match(/(\d+)(?:\s*\/\s*(\d+))?/);
  if (!m) return;
  if (!meta[key]) meta[key] = +m[1];
  if (m[2] && totalKey && !meta[totalKey]) meta[totalKey] = +m[2];
}

function setField(meta, field, value) {
  if (value == null) return;
  value = Array.isArray(value) ? value.map(clean).filter(Boolean) : [clean(String(value))].filter(Boolean);
  if (!value.length) return;
  switch (field) {
    case 'track': setNum(meta, 'track', 'trackTotal', value[0]); break;
    case 'disc': setNum(meta, 'disc', 'discTotal', value[0]); break;
    case 'trackTotal': case 'discTotal': case 'bpm': { const n = parseInt(value[0], 10); if (n && !meta[field]) meta[field] = n; break; }
    case 'year': case 'origYear': { const m = value[0].match(/(\d{4})/); if (m && !meta[field]) meta[field] = +m[1]; break; }
    case 'genre': if (!meta.genre) meta.genre = value.map(normGenre).filter(Boolean).join('; '); break;
    case 'compilation': meta.compilation = meta.compilation || value[0] === '1' || /^true$/i.test(value[0]); break;
    case 'lyrics': meta.hasLyrics = true; if (meta._wantLyrics && !meta.lyrics) meta.lyrics = value.join('\n'); break;
    default: if (!meta[field]) meta[field] = value.join('; ');
  }
}

// ---------- ID3v2 ----------
const ID3_TEXT = {
  TIT2: 'title', TT2: 'title', TPE1: 'artist', TP1: 'artist', TALB: 'album', TAL: 'album',
  TPE2: 'albumArtist', TP2: 'albumArtist', TCON: 'genre', TCO: 'genre', TYER: 'year', TYE: 'year',
  TDRC: 'year', TDOR: 'origYear', TORY: 'origYear', TRCK: 'track', TRK: 'track', TPOS: 'disc', TPA: 'disc',
  TCOM: 'composer', TCM: 'composer', TCMP: 'compilation', TCP: 'compilation', TBPM: 'bpm', TBP: 'bpm', TMOO: 'mood',
  TLEN: '_tlen', TLE: '_tlen',
};

function decodeText(b, enc) {
  if (enc === 0) return dec.latin1.decode(b);
  if (enc === 3) return dec.utf8.decode(b);
  if (enc === 2) return dec.u16be.decode(b);
  if (b[0] === 0xFE && b[1] === 0xFF) return dec.u16be.decode(b.subarray(2));
  if (b[0] === 0xFF && b[1] === 0xFE) return dec.u16le.decode(b.subarray(2));
  return dec.u16le.decode(b);
}
// Find end of a terminated string in an ID3 frame; returns [text, nextIndex].
function termString(b, i, enc) {
  if (enc === 0 || enc === 3) {
    let j = i; while (j < b.length && b[j] !== 0) j++;
    return [decodeText(b.subarray(i, j), enc), j + 1];
  }
  let j = i; while (j + 1 < b.length && !(b[j] === 0 && b[j + 1] === 0)) j += 2;
  return [decodeText(b.subarray(i, j), enc), j + 2];
}
function splitValues(s) { return s.split('\u0000').map(clean).filter(Boolean); }
function deunsync(b) {
  const out = new Uint8Array(b.length); let j = 0;
  for (let i = 0; i < b.length; i++) { out[j++] = b[i]; if (b[i] === 0xFF && b[i + 1] === 0x00) i++; }
  return out.subarray(0, j);
}

async function parseID3v2(r, off, meta) {
  const h = await r.read(off, 10);
  if (h.length < 10 || ascii(h, 0, 3) !== 'ID3') return off;
  const ver = h[3], flags = h[5], size = syncsafe(h, 6);
  const tagEnd = off + 10 + size;
  const end = tagEnd + ((flags & 0x10) ? 10 : 0);
  if (ver < 2 || ver > 4) return end;
  meta._tags = (meta._tags || []).concat('ID3v2.' + ver);
  if ((flags & 0x80) && ver < 4) {
    // Whole-tag unsynchronisation: parse a cleaned in-memory copy (no art offsets).
    const data = deunsync(await r.read(off + 10, Math.min(size, 8 << 20)));
    await parseID3Frames(new RangeReader(async (o, l) => data.slice(o, o + l), data.length), 0, data.length, ver, meta, false);
    return end;
  }
  let pos = off + 10;
  if (flags & 0x40) {
    const eh = await r.read(pos, 4);
    pos += ver === 4 ? syncsafe(eh, 0) : u32be(eh, 0) + 4;
  }
  await parseID3Frames(r, pos, tagEnd, ver, meta, true);
  return end;
}

async function parseID3Frames(r, pos, tagEnd, ver, meta, offsetsValid) {
  const hlen = ver === 2 ? 6 : 10;
  while (pos + hlen <= tagEnd) {
    const fh = await r.read(pos, hlen);
    if (fh.length < hlen || fh[0] === 0) break;
    const id = ascii(fh, 0, ver === 2 ? 3 : 4);
    if (!/^[A-Z0-9]{3,4}$/.test(id)) break;
    let fsize, fflags = 0;
    if (ver === 2) fsize = (fh[3] << 16) | (fh[4] << 8) | fh[5];
    else {
      fsize = ver === 4 && !((fh[4] | fh[5] | fh[6] | fh[7]) & 0x80) ? syncsafe(fh, 4) : u32be(fh, 4);
      fflags = (fh[8] << 8) | fh[9];
      // Some v2.4 writers use plain sizes; if the syncsafe size lands on garbage, try plain.
      if (ver === 4 && fsize !== u32be(fh, 4) && pos + hlen + fsize + 4 <= tagEnd) {
        const nx = await r.read(pos + hlen + fsize, 4);
        if (nx[0] !== 0 && !/^[A-Z0-9]{4}$/.test(ascii(nx, 0, 4))) {
          const plain = u32be(fh, 4);
          if (pos + hlen + plain <= tagEnd) fsize = plain;
        }
      }
    }
    if (fsize <= 0 || pos + hlen + fsize > tagEnd) break;
    let dataOff = pos + hlen, dataLen = fsize, frameUnsync = false;
    if (ver === 4) {
      if (fflags & 0x000C) { pos += hlen + fsize; continue; } // compressed/encrypted
      if (fflags & 0x0040) { dataOff += 1; dataLen -= 1; }     // grouping id
      if (fflags & 0x0001) { dataOff += 4; dataLen -= 4; }     // data length indicator
      frameUnsync = !!(fflags & 0x0002);
    } else if (ver === 3) {
      if (fflags & 0x00C0) { pos += hlen + fsize; continue; }
      if (fflags & 0x0020) { dataOff += 1; dataLen -= 1; }
    }
    await id3Frame(r, id, dataOff, dataLen, ver, meta, offsetsValid && !frameUnsync, frameUnsync);
    pos += hlen + fsize;
  }
}

async function id3Frame(r, id, off, len, ver, meta, offsetsValid, unsync) {
  const read = async (n) => { const b = await r.read(off, Math.min(len, n)); return unsync ? deunsync(b) : b; };
  if (ID3_TEXT[id]) {
    const b = await read(1 << 16);
    const vals = splitValues(decodeText(b.subarray(1), b[0]));
    if (ID3_TEXT[id] === '_tlen') { if (vals[0] && +vals[0] > 0) meta._tlen = +vals[0] / 1000; }
    else setField(meta, ID3_TEXT[id], vals);
  } else if (id === 'TXXX' || id === 'TXX') {
    const b = await read(1 << 18);
    const [desc, i] = termString(b, 1, b[0]);
    const val = splitValues(decodeText(b.subarray(i), b[0]));
    const d = desc.toUpperCase();
    if (d === 'ALBUM ARTIST' || d === 'ALBUMARTIST') setField(meta, 'albumArtist', val);
    else if (d === 'MOOD') setField(meta, 'mood', val);
    else if (d === 'LYRICS' || d === 'UNSYNCEDLYRICS' || d === 'USLT') setField(meta, 'lyrics', val.join('\n'));
    else if (d === 'ORIGINALYEAR' || d === 'ORIGINALDATE') setField(meta, 'origYear', val);
  } else if (id === 'USLT' || id === 'ULT') {
    const b = await read(1 << 18);
    const [, i] = termString(b, 4, b[0]);
    setField(meta, 'lyrics', decodeText(b.subarray(i), b[0]).replace(/\r\n?/g, '\n'));
  } else if (id === 'SYLT' || id === 'SLT') {
    meta.hasLyrics = true;
    if (!meta._wantLyrics || meta.synced) return;
    const b = await read(1 << 18);
    const enc = b[0], fmt = b[4];
    let [, i] = termString(b, 6, enc);
    const lines = [];
    while (i < b.length) {
      const [text, j] = termString(b, i, enc);
      if (j + 4 > b.length) break;
      const t = u32be(b, j);
      i = j + 4;
      if (fmt === 2) lines.push([t / 1000, text.replace(/^\n/, '')]);
    }
    if (lines.length) meta.synced = lines.map(([t, s]) => '[' + lrcTime(t) + ']' + s).join('\n');
  } else if (id === 'APIC' || id === 'PIC') {
    if (!offsetsValid || (meta.pic && meta._picType === 3)) return;
    const b = await read(1024);
    const enc = b[0];
    let mime, i;
    if (id === 'PIC') { const f = ascii(b, 1, 3).toUpperCase(); mime = f === 'PNG' ? 'image/png' : 'image/jpeg'; i = 4; }
    else { [mime, i] = termString(b, 1, 0); mime = mime.toLowerCase(); if (!mime.includes('/')) mime = 'image/' + (mime || 'jpeg'); }
    const ptype = b[i];
    const [, j] = termString(b, i + 1, enc);
    if (j >= b.length && len > 1024) return;
    if (!meta.pic || ptype === 3) { meta.pic = [off + j, len - j, mime === 'image/jpg' ? 'image/jpeg' : mime]; meta._picType = ptype; }
  }
}

export function lrcTime(t) {
  const m = Math.floor(t / 60), s = t - m * 60;
  return String(m).padStart(2, '0') + ':' + s.toFixed(2).padStart(5, '0');
}

// ---------- ID3v1 / APEv2 (end of file) ----------
async function parseTail(r, meta) {
  let end = r.size;
  if (r.size >= 128) {
    const b = await r.read(r.size - 128, 128);
    if (ascii(b, 0, 3) === 'TAG') {
      end -= 128;
      const s = (i, n) => clean(dec.latin1.decode(b.subarray(i, i + n)).replace(/\u0000.*$/, ''));
      const v1 = { title: s(3, 30), artist: s(33, 30), album: s(63, 30), year: s(93, 4) };
      meta._v1 = v1;
      if (b[125] === 0 && b[126]) v1.track = String(b[126]);
      if (b[127] < GENRES.length) v1.genre = GENRES[b[127]];
    }
  }
  if (end >= 32) {
    const f = await r.read(end - 32, 32);
    if (ascii(f, 0, 8) === 'APETAGEX') {
      const size = u32le(f, 12), count = u32le(f, 16);
      const start = end - size;
      if (start >= 0) {
        const items = await r.read(start, size - 32);
        parseApeItems(items, count, start, meta);
        end = start - ((u32le(f, 20) & 0x80000000) ? 32 : 0);
      }
    }
  }
  return end; // end of audio data
}

const APE_MAP = { TITLE: 'title', ARTIST: 'artist', ALBUM: 'album', 'ALBUM ARTIST': 'albumArtist', ALBUMARTIST: 'albumArtist', GENRE: 'genre', YEAR: 'year', DATE: 'year', TRACK: 'track', DISC: 'disc', COMPOSER: 'composer', LYRICS: 'lyrics', COMPILATION: 'compilation', BPM: 'bpm', MOOD: 'mood' };
function parseApeItems(b, count, fileOff, meta) {
  let i = 0;
  meta._tags = (meta._tags || []).concat('APEv2');
  for (let n = 0; n < count && i + 8 < b.length; n++) {
    const vlen = u32le(b, i), flags = u32le(b, i + 4);
    let k = i + 8; while (k < b.length && b[k] !== 0) k++;
    const key = ascii(b, i + 8, k - i - 8).toUpperCase();
    const vstart = k + 1;
    if ((flags & 6) === 2 && key === 'COVER ART (FRONT)') {
      let z = vstart; while (z < vstart + vlen && b[z] !== 0) z++;
      const name = ascii(b, vstart, z - vstart).toLowerCase();
      if (!meta.pic) meta.pic = [fileOff + z + 1, vlen - (z + 1 - vstart), name.endsWith('.png') ? 'image/png' : 'image/jpeg'];
    } else if (APE_MAP[key] && (flags & 6) === 0) {
      setField(meta, APE_MAP[key], dec.utf8.decode(b.subarray(vstart, vstart + vlen)).split('\u0000'));
    }
    i = vstart + vlen;
  }
}

// ---------- MPEG audio ----------
const BR = {
  V1L1: [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
  V1L2: [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
  V1L3: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
  V2L1: [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],
  V2L23: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
};
const SR = { 1: [44100, 48000, 32000], 2: [22050, 24000, 16000], 2.5: [11025, 12000, 8000] };
function mpegHeader(b, i) {
  if (i + 4 > b.length || b[i] !== 0xFF || (b[i + 1] & 0xE0) !== 0xE0) return null;
  const vb = (b[i + 1] >> 3) & 3, lb = (b[i + 1] >> 1) & 3, bri = (b[i + 2] >> 4) & 15, sri = (b[i + 2] >> 2) & 3;
  if (vb === 1 || lb === 0 || bri === 0 || bri === 15 || sri === 3) return null;
  const ver = vb === 3 ? 1 : vb === 2 ? 2 : 2.5, layer = 4 - lb;
  const bitrate = BR[ver === 1 ? 'V1L' + layer : layer === 1 ? 'V2L1' : 'V2L23'][bri] * 1000;
  const sampleRate = SR[ver][sri], pad = (b[i + 2] >> 1) & 1, mode = (b[i + 3] >> 6) & 3;
  const spf = layer === 1 ? 384 : layer === 2 ? 1152 : ver === 1 ? 1152 : 576;
  const frameLen = layer === 1 ? Math.floor(12 * bitrate / sampleRate + pad) * 4 : Math.floor(spf / 8 * bitrate / sampleRate) + pad;
  return { ver, layer, bitrate, sampleRate, spf, channels: mode === 3 ? 1 : 2, mono: mode === 3, frameLen };
}

async function parseMPEG(r, start, audioEnd, meta) {
  const b = await r.read(start, 131072);
  for (let i = 0; i + 4 < b.length; i++) {
    if (b[i] !== 0xFF) continue;
    const h = mpegHeader(b, i);
    if (!h || h.frameLen < 21) continue;
    const nx = mpegHeader(b, i + h.frameLen);
    if (!nx && i + h.frameLen + 4 <= b.length) continue;
    meta.codec = h.layer === 3 ? 'MP3' : 'MP' + h.layer;
    meta.sampleRate = h.sampleRate; meta.channels = h.channels;
    const side = h.ver === 1 ? (h.mono ? 17 : 32) : (h.mono ? 9 : 17);
    const x = i + 4 + side;
    const tag = ascii(b, x, 4);
    const audioBytes = audioEnd - (start + i);
    if (tag === 'Xing' || tag === 'Info') {
      const fl = u32be(b, x + 4);
      let p = x + 8, frames = 0, bytes = 0;
      if (fl & 1) { frames = u32be(b, p); p += 4; }
      if (fl & 2) { bytes = u32be(b, p); p += 4; }
      if (fl & 4) p += 100;
      if (fl & 8) p += 4;
      const enc = ascii(b, p, 4);
      if (frames && (enc === 'LAME' || enc === 'Lavf' || enc === 'Lavc' || enc === 'GOGO')) {
        const delay = (b[p + 21] << 4) | (b[p + 22] >> 4), pad = ((b[p + 22] & 15) << 8) | b[p + 23];
        if (delay < 3000 && pad < 4000) meta.gl = { pre: delay + 529, valid: frames * h.spf - delay - pad };
      }
      if (frames) meta.duration = (meta.gl ? meta.gl.valid : frames * h.spf) / h.sampleRate;
      if (meta.duration) meta.bitrate = Math.round((bytes || audioBytes) * 8 / meta.duration / 1000);
    } else if (ascii(b, i + 36, 4) === 'VBRI') {
      const bytes = u32be(b, i + 36 + 10), frames = u32be(b, i + 36 + 14);
      meta.duration = frames * h.spf / h.sampleRate;
      if (meta.duration) meta.bitrate = Math.round(bytes * 8 / meta.duration / 1000);
    }
    if (!meta.duration) {
      meta.duration = audioBytes * 8 / h.bitrate;
      meta.bitrate = h.bitrate / 1000;
    }
    return true;
  }
  return false;
}

// ---------- FLAC ----------
async function parseFlacPictureBlock(r, off, len, meta) {
  const b = await r.read(off, Math.min(len, 2048));
  const type = u32be(b, 0);
  const ml = u32be(b, 4);
  const mime = ascii(b, 8, ml);
  const dl = u32be(b, 8 + ml);
  const dataOff = 8 + ml + 4 + dl + 16;
  const n = u32be(b, dataOff);
  if (dataOff + 4 > b.length) return;
  if (!meta.pic || type === 3) { meta.pic = [off + dataOff + 4, n, mime || 'image/jpeg']; meta._picType = type; }
}

async function parseFLAC(r, off, meta) {
  let pos = off + 4, last = false;
  meta.codec = 'FLAC';
  meta._tags = (meta._tags || []).concat('Vorbis');
  let total = 0;
  while (!last && pos + 4 <= r.size) {
    const h = await r.read(pos, 4);
    last = !!(h[0] & 0x80);
    const type = h[0] & 0x7f, len = (h[1] << 16) | (h[2] << 8) | h[3];
    const d = pos + 4;
    if (type === 0) {
      const b = await r.read(d, 34);
      meta.sampleRate = (b[10] << 12) | (b[11] << 4) | (b[12] >> 4);
      meta.channels = ((b[12] >> 1) & 7) + 1;
      meta.bits = (((b[12] & 1) << 4) | (b[13] >> 4)) + 1;
      total = (b[13] & 0x0f) * 4294967296 + u32be(b, 14);
    } else if (type === 4) {
      parseVorbisComments(await r.read(d, Math.min(len, 4 << 20)), 0, meta);
    } else if (type === 6) {
      await parseFlacPictureBlock(r, d, len, meta);
    } else if (type === 127 || len === 0 && type > 6) break;
    pos = d + len;
  }
  if (total && meta.sampleRate) {
    meta.duration = total / meta.sampleRate;
    meta.bitrate = Math.round((r.size - pos) * 8 / meta.duration / 1000);
  }
}

const VORBIS = {
  TITLE: 'title', ARTIST: 'artist', ALBUM: 'album', ALBUMARTIST: 'albumArtist', 'ALBUM ARTIST': 'albumArtist',
  ALBUM_ARTIST: 'albumArtist', GENRE: 'genre', DATE: 'year', YEAR: 'year', ORIGINALDATE: 'origYear', ORIGINALYEAR: 'origYear',
  TRACKNUMBER: 'track', TRACKTOTAL: 'trackTotal', TOTALTRACKS: 'trackTotal', DISCNUMBER: 'disc', DISCTOTAL: 'discTotal',
  TOTALDISCS: 'discTotal', COMPOSER: 'composer', COMPILATION: 'compilation', LYRICS: 'lyrics', UNSYNCEDLYRICS: 'lyrics',
  'UNSYNCED LYRICS': 'lyrics', BPM: 'bpm', MOOD: 'mood',
};
function parseVorbisComments(b, i, meta) {
  if (i + 8 > b.length) return;
  const vl = u32le(b, i); i += 4 + vl;
  const n = u32le(b, i); i += 4;
  const acc = {};
  for (let k = 0; k < n && i + 4 <= b.length; k++) {
    const l = u32le(b, i); i += 4;
    if (i + l > b.length) break;
    const s = dec.utf8.decode(b.subarray(i, i + Math.min(l, 1 << 20)));
    i += l;
    const eq = s.indexOf('=');
    if (eq < 1) continue;
    const key = s.slice(0, eq).toUpperCase(), val = s.slice(eq + 1);
    if (key === 'METADATA_BLOCK_PICTURE') { meta._b64pic = true; continue; }
    if (key === 'LYRICS' && /^\s*\[\d+:\d+/.test(val)) { meta.hasLyrics = true; if (meta._wantLyrics) meta.synced = val; continue; }
    if (VORBIS[key]) (acc[VORBIS[key]] = acc[VORBIS[key]] || []).push(val);
  }
  for (const [f, v] of Object.entries(acc)) setField(meta, f, f === 'lyrics' ? v.join('\n') : v);
}

// ---------- Ogg ----------
class OggPackets {
  constructor(r) { this.r = r; this.pos = 0; this.segs = null; this.si = 0; this.dataPos = 0; this.serial = null; }
  async page() {
    while (this.pos + 27 <= this.r.size) {
      const h = await this.r.read(this.pos, 27);
      if (ascii(h, 0, 4) !== 'OggS') return false;
      const n = h[26];
      const segs = await this.r.read(this.pos + 27, n);
      const serial = u32le(h, 14);
      const dataPos = this.pos + 27 + n;
      let total = 0; for (const s of segs) total += s;
      this.pos = dataPos + total;
      if (this.serial === null) this.serial = serial;
      if (serial !== this.serial) continue;
      this.segs = segs; this.si = 0; this.dataPos = dataPos;
      return true;
    }
    return false;
  }
  async next(limit) {
    const parts = []; let size = 0;
    for (;;) {
      if (!this.segs || this.si >= this.segs.length) { if (!(await this.page())) break; continue; }
      const len = this.segs[this.si++];
      if (size < limit) parts.push(this.r.read(this.dataPos, Math.min(len, limit - size)));
      this.dataPos += len; size += len;
      if (len < 255) break;
    }
    const chunks = await Promise.all(parts);
    const out = new Uint8Array(chunks.reduce((a, c) => a + c.length, 0));
    let o = 0; for (const c of chunks) { out.set(c, o); o += c.length; }
    return out;
  }
}

async function parseOgg(r, meta) {
  const ogg = new OggPackets(r);
  const p1 = await ogg.next(4096);
  let rate = 0, preskip = 0, kind = '';
  if (p1[0] === 1 && ascii(p1, 1, 6) === 'vorbis') {
    kind = 'Vorbis'; meta.channels = p1[11]; meta.sampleRate = rate = u32le(p1, 12);
    const nominal = u32le(p1, 20); if (nominal > 0 && nominal < 2e6) meta.bitrate = Math.round(nominal / 1000);
  } else if (ascii(p1, 0, 8) === 'OpusHead') {
    kind = 'Opus'; meta.channels = p1[9]; preskip = u16le(p1, 10); rate = 48000; meta.sampleRate = u32le(p1, 12) || 48000;
  } else if (p1[0] === 0x7F && ascii(p1, 1, 4) === 'FLAC') {
    kind = 'FLAC'; const si = 13 + 4;
    meta.sampleRate = rate = (p1[si + 10] << 12) | (p1[si + 11] << 4) | (p1[si + 12] >> 4);
    meta.channels = ((p1[si + 12] >> 1) & 7) + 1;
  } else if (ascii(p1, 0, 8) === 'Speex   ') {
    kind = 'Speex'; meta.sampleRate = rate = u32le(p1, 36); meta.channels = u32le(p1, 48);
  }
  meta.codec = kind || 'Ogg';
  meta._tags = (meta._tags || []).concat('Vorbis');
  const p2 = await ogg.next(16 << 20);
  if (kind === 'Vorbis' && p2[0] === 3) parseVorbisComments(p2, 7, meta);
  else if (kind === 'Opus' && ascii(p2, 0, 8) === 'OpusTags') parseVorbisComments(p2, 8, meta);
  else if (kind === 'FLAC' && (p2[0] & 0x7f) === 4) parseVorbisComments(p2, 4, meta);
  else if (kind === 'Speex') parseVorbisComments(p2, 0, meta);
  // Duration from the last page's granule position.
  if (rate && ogg.serial !== null) {
    const n = Math.min(r.size, 131072);
    const tail = await r.read(r.size - n, n);
    for (let i = tail.length - 27; i >= 0; i--) {
      if (tail[i] === 0x4F && tail[i + 1] === 0x67 && tail[i + 2] === 0x67 && tail[i + 3] === 0x53 && u32le(tail, i + 14) === ogg.serial) {
        const g = u64le(tail, i + 6);
        if (g > 0 && g < 1e15) { meta.duration = Math.max(0, g - preskip) / rate; break; }
      }
    }
    if (meta.duration && (!meta.bitrate || kind !== 'Vorbis')) meta.bitrate = Math.round(r.size * 8 / meta.duration / 1000);
  }
}

// ---------- MP4 / M4A ----------
const MP4_TEXT = { '©nam': 'title', '©ART': 'artist', '©alb': 'album', aART: 'albumArtist', '©gen': 'genre', '©day': 'year', '©wrt': 'composer', '©lyr': 'lyrics', tmpo: 'bpm' };
async function parseMP4(r, meta) {
  const st = { timescale: 0, duration: 0, audioScale: 0, audioDur: 0, mdat: 0 };
  async function atoms(start, end, cb) {
    let pos = start, guard = 0;
    while (pos + 8 <= end && guard++ < 4096) {
      const h = await r.read(pos, 16);
      let size = u32be(h, 0), hdr = 8;
      const type = ascii(h, 4, 4);
      if (size === 1) { size = u32be(h, 8) * 4294967296 + u32be(h, 12); hdr = 16; }
      else if (size === 0) size = end - pos;
      if (size < hdr) break;
      await cb(type, pos + hdr, Math.min(pos + size, end));
      pos += size;
    }
  }
  const metaAtom = async (s, e) => {
    const peek = await r.read(s, 8);
    const start = u32be(peek, 0) === 0 ? s + 4 : s; // full box (version/flags) vs QuickTime style
    await atoms(start, e, async (t, cs, ce) => { if (t === 'ilst') await atoms(cs, ce, item); });
  };
  const item = async (type, s, e) => {
    let found = null, mean = '', name = '';
    await atoms(s, e, async (t, cs, ce) => {
      if (t === 'data' && !found) found = [cs, ce];
      else if (t === 'mean') mean = ascii(await r.read(cs + 4, ce - cs - 4), 0, ce - cs - 4);
      else if (t === 'name') name = dec.utf8.decode(await r.read(cs + 4, ce - cs - 4));
    });
    if (!found) return;
    const [ds, de] = found;
    const hd = await r.read(ds, 8);
    const dtype = u32be(hd, 0) & 0xFFFFFF;
    const vs = ds + 8, vl = de - vs;
    if (type === 'covr') {
      if (!meta.pic) meta.pic = [vs, vl, dtype === 14 ? 'image/png' : 'image/jpeg'];
      return;
    }
    const v = await r.read(vs, Math.min(vl, 1 << 18));
    if (type === 'trkn' || type === 'disk') {
      const n = u16be(v, 2), tot = u16be(v, 4);
      if (n) setField(meta, type === 'trkn' ? 'track' : 'disc', tot ? n + '/' + tot : String(n));
    } else if (type === 'gnre') {
      const g = u16be(v, 0); if (g) setField(meta, 'genre', GENRES[g - 1] || '');
    } else if (type === 'cpil') {
      meta.compilation = meta.compilation || v[0] === 1;
    } else if (type === 'tmpo') {
      if (v.length >= 2) setField(meta, 'bpm', String(u16be(v, 0)));
    } else if (MP4_TEXT[type]) {
      setField(meta, MP4_TEXT[type], dec.utf8.decode(v));
    } else if (type === '----' && name) {
      const key = name.toUpperCase();
      if (key === 'ITUNSMPB') {
        const f = dec.utf8.decode(v).trim().split(/\s+/).map(x => parseInt(x, 16));
        if (f.length >= 4 && f[3] > 0) st.smpb = { pre: f[1], valid: f[3] };
      } else if (VORBIS[key]) setField(meta, VORBIS[key], dec.utf8.decode(v));
    }
  };
  const stbl = async (t, s, e) => {
    if (t !== 'stsd') return;
    const b = await r.read(s, 64);
    const fmt = ascii(b, 12, 4);
    meta.codec = { mp4a: 'AAC', alac: 'ALAC', fLaC: 'FLAC', Opus: 'Opus', 'ac-3': 'AC-3', 'ec-3': 'E-AC-3' }[fmt] || fmt;
    meta.channels = u16be(b, 8 + 24); meta.bits = u16be(b, 8 + 26);
    meta.sampleRate = u32be(b, 8 + 32) >>> 16;
  };
  const trak = async (t, s, e) => {
    if (t === 'edts') await atoms(s, e, async (t2, s2) => {
      if (t2 !== 'elst') return;
      const b = await r.read(s2, 32);
      if (u32be(b, 4) < 1) return;
      if (b[0] === 1) { st.elstDur = u32be(b, 8) * 4294967296 + u32be(b, 12); st.elstMedia = u32be(b, 16) * 4294967296 + u32be(b, 20); }
      else { st.elstDur = u32be(b, 8); st.elstMedia = u32be(b, 12); }
    });
    if (t === 'mdia') await atoms(s, e, async (t2, s2, e2) => {
      if (t2 === 'mdhd') {
        const b = await r.read(s2, 32);
        if (b[0] === 1) { st.audioScale = u32be(b, 20); st.audioDur = u32be(b, 24) * 4294967296 + u32be(b, 28); }
        else { st.audioScale = u32be(b, 12); st.audioDur = u32be(b, 16); }
      } else if (t2 === 'minf') await atoms(s2, e2, async (t3, s3, e3) => {
        if (t3 === 'stbl') await atoms(s3, e3, stbl);
      });
    });
  };
  await atoms(0, r.size, async (t, s, e) => {
    if (t === 'mdat') st.mdat = e - s;
    if (t !== 'moov') return;
    await atoms(s, e, async (t2, s2, e2) => {
      if (t2 === 'mvhd') {
        const b = await r.read(s2, 32);
        if (b[0] === 1) { st.timescale = u32be(b, 20); st.duration = u32be(b, 24) * 4294967296 + u32be(b, 28); }
        else { st.timescale = u32be(b, 12); st.duration = u32be(b, 16); }
      } else if (t2 === 'trak') await atoms(s2, e2, trak);
      else if (t2 === 'udta') await atoms(s2, e2, async (t3, s3, e3) => { if (t3 === 'meta') await metaAtom(s3, e3); });
      else if (t2 === 'meta') await metaAtom(s2, e2);
    });
  });
  meta._tags = (meta._tags || []).concat('MP4');
  if (st.audioScale && st.audioDur) meta.duration = st.audioDur / st.audioScale;
  else if (st.timescale) meta.duration = st.duration / st.timescale;
  // Gapless info: priming samples to skip and the exact number of real samples.
  if (st.smpb) meta.gl = st.smpb;
  else if (st.elstMedia > 0 && st.elstDur > 0 && st.timescale && meta.sampleRate) {
    meta.gl = { pre: Math.round(st.elstMedia * meta.sampleRate / (st.audioScale || meta.sampleRate)), valid: Math.round(st.elstDur / st.timescale * meta.sampleRate) };
  }
  if (meta.gl && meta.sampleRate) meta.duration = meta.gl.valid / meta.sampleRate;
  if (meta.duration) meta.bitrate = Math.round((st.mdat || r.size) * 8 / meta.duration / 1000);
}

// ---------- RIFF WAV / AIFF ----------
async function parseWAV(r, meta) {
  let pos = 12, byteRate = 0, dataSize = 0;
  meta.codec = 'WAV';
  while (pos + 8 <= r.size) {
    const h = await r.read(pos, 8);
    const id = ascii(h, 0, 4), size = u32le(h, 4), d = pos + 8;
    if (id === 'fmt ') {
      const b = await r.read(d, 16);
      const fmt = u16le(b, 0);
      meta.codec = fmt === 3 ? 'WAV (float)' : fmt === 0x55 ? 'MP3 in WAV' : 'WAV';
      meta.channels = u16le(b, 2); meta.sampleRate = u32le(b, 4); byteRate = u32le(b, 8); meta.bits = u16le(b, 14);
    } else if (id === 'data') {
      dataSize = Math.min(size, r.size - d);
    } else if (id === 'LIST') {
      const b = await r.read(d, Math.min(size, 1 << 16));
      if (ascii(b, 0, 4) === 'INFO') {
        const map = { INAM: 'title', IART: 'artist', IPRD: 'album', IGNR: 'genre', ICRD: 'year', ITRK: 'track', IPRT: 'track' };
        let i = 4;
        while (i + 8 <= b.length) {
          const k = ascii(b, i, 4), l = u32le(b, i + 4);
          if (map[k]) setField(meta, map[k], dec.utf8.decode(b.subarray(i + 8, i + 8 + l)));
          i += 8 + l + (l & 1);
        }
      }
    } else if (id === 'id3 ' || id === 'ID3 ') {
      await parseID3v2(r, d, meta);
    }
    if (size === 0 && id !== 'data') break;
    pos = d + size + (size & 1);
  }
  if (byteRate && dataSize) { meta.duration = dataSize / byteRate; meta.bitrate = Math.round(byteRate * 8 / 1000); }
}

function ext80(b, i) {
  const exp = ((b[i] & 0x7f) << 8) | b[i + 1];
  const mant = u32be(b, i + 2) * 4294967296 + u32be(b, i + 6);
  return exp === 0 && mant === 0 ? 0 : mant * Math.pow(2, exp - 16383 - 63);
}
async function parseAIFF(r, meta) {
  let pos = 12;
  meta.codec = 'AIFF';
  while (pos + 8 <= r.size) {
    const h = await r.read(pos, 8);
    const id = ascii(h, 0, 4), size = u32be(h, 4), d = pos + 8;
    if (id === 'COMM') {
      const b = await r.read(d, 18);
      meta.channels = u16be(b, 0); const frames = u32be(b, 2); meta.bits = u16be(b, 6); meta.sampleRate = Math.round(ext80(b, 8));
      if (meta.sampleRate) { meta.duration = frames / meta.sampleRate; meta.bitrate = Math.round(meta.sampleRate * meta.bits * meta.channels / 1000); }
    } else if (id === 'ID3 ' || id === 'id3 ') {
      await parseID3v2(r, d, meta);
    } else if (id === 'NAME') setField(meta, 'title', dec.latin1.decode(await r.read(d, size)));
    else if (id === 'AUTH') setField(meta, 'artist', dec.latin1.decode(await r.read(d, size)));
    if (size === 0) break;
    pos = d + size + (size & 1);
  }
}

// ---------- APE / WavPack / ASF ----------
async function parseAPE(r, meta) {
  const b = await r.read(0, 128);
  const ver = u16le(b, 4);
  meta.codec = 'APE';
  if (ver >= 3980) {
    const hd = u32le(b, 8);
    const h = await r.read(hd, 24);
    const bpf = u32le(h, 4), fin = u32le(h, 8), frames = u32le(h, 12);
    meta.bits = u16le(h, 16); meta.channels = u16le(h, 18); meta.sampleRate = u32le(h, 20);
    if (frames && meta.sampleRate) meta.duration = ((frames - 1) * bpf + fin) / meta.sampleRate;
  } else {
    const level = u16le(b, 6);
    meta.channels = u16le(b, 10); meta.sampleRate = u32le(b, 12);
    const frames = u32le(b, 24), fin = u32le(b, 28);
    const bpf = ver >= 3950 ? 73728 * 4 : (ver >= 3900 || (ver >= 3800 && level === 4000)) ? 73728 : 9216;
    if (frames && meta.sampleRate) meta.duration = ((frames - 1) * bpf + fin) / meta.sampleRate;
  }
  if (meta.duration) meta.bitrate = Math.round(r.size * 8 / meta.duration / 1000);
}
async function parseWavPack(r, meta) {
  const b = await r.read(0, 32);
  const total = u32le(b, 12), flags = u32le(b, 24);
  const rates = [6000, 8000, 9600, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000, 192000];
  meta.codec = 'WavPack';
  meta.sampleRate = rates[(flags >> 23) & 0xF] || 44100;
  meta.channels = (flags & 4) ? 1 : 2;
  meta.bits = ((flags & 3) + 1) * 8;
  if (total !== 0xFFFFFFFF) meta.duration = total / meta.sampleRate;
  if (meta.duration) meta.bitrate = Math.round(r.size * 8 / meta.duration / 1000);
}
const guid = (b, i) => Array.from(b.subarray(i, i + 16), x => x.toString(16).padStart(2, '0')).join('');
async function parseASF(r, meta) {
  const h = await r.read(0, 30);
  const hsize = Math.min(u32le(h, 16), r.size), count = u32le(h, 24);
  meta.codec = 'WMA';
  let pos = 30;
  const u16s = (b, i, n) => clean(dec.u16le.decode(b.subarray(i, i + n)));
  for (let k = 0; k < count && pos + 24 <= hsize; k++) {
    const oh = await r.read(pos, 24);
    const id = guid(oh, 0), size = u32le(oh, 16);
    if (size < 24) break;
    if (id === 'a1dcab8c47a9cf118ee400c00c205365') {
      const b = await r.read(pos, 104);
      const dur = u64le(b, 64) / 1e7 - u64le(b, 80) / 1000;
      if (dur > 0) meta.duration = dur;
      const maxBr = u32le(b, 100); if (maxBr) meta.bitrate = Math.round(maxBr / 1000);
    } else if (id === '3326b2758e66cf11a6d900aa0062ce6c') {
      const b = await r.read(pos + 24, size - 24);
      const tl = u16le(b, 0), al = u16le(b, 2);
      setField(meta, 'title', u16s(b, 10, tl));
      setField(meta, 'artist', u16s(b, 10 + tl, al));
    } else if (id === '40a4d0d207e3d21197f000a0c95ea850') {
      const b = await r.read(pos + 24, Math.min(size - 24, 1 << 20));
      const map = { 'WM/ALBUMTITLE': 'album', 'WM/ALBUMARTIST': 'albumArtist', 'WM/GENRE': 'genre', 'WM/YEAR': 'year', DATE: 'year', YEAR: 'year', 'WM/TRACKNUMBER': 'track', 'WM/PARTOFSET': 'disc', 'WM/COMPOSER': 'composer', 'WM/LYRICS': 'lyrics' };
      let i = 2;
      for (let n = u16le(b, 0); n > 0 && i + 6 <= b.length; n--) {
        const nl = u16le(b, i); const name = u16s(b, i + 2, nl).toUpperCase(); i += 2 + nl;
        const vt = u16le(b, i), vl = u16le(b, i + 2); i += 4;
        const key = map[name];
        if (key) setField(meta, key, vt === 0 ? u16s(b, i, vl) : vt === 3 ? String(u32le(b, i)) : vt === 5 ? String(u16le(b, i)) : '');
        if (name === 'WM/PICTURE' && vt === 1 && !meta.pic) {
          let j = i + 5, z = j; while (z + 1 < i + vl && !(b[z] === 0 && b[z + 1] === 0)) z += 2;
          const mime = u16s(b, j, z - j); z += 2; while (z + 1 < i + vl && !(b[z] === 0 && b[z + 1] === 0)) z += 2; z += 2;
          meta.pic = [pos + 24 + z, u32le(b, i + 1), mime || 'image/jpeg'];
        }
        i += vl;
      }
    }
    pos += size;
  }
}

// ---------- entry point ----------
export async function parse(r, { lyrics = false } = {}) {
  const meta = { _wantLyrics: lyrics };
  try {
    const head = await r.read(0, 64);
    const magic = ascii(head, 0, 4);
    if (magic === 'fLaC') await parseFLAC(r, 0, meta);
    else if (magic === 'OggS') await parseOgg(r, meta);
    else if (ascii(head, 4, 4) === 'ftyp') await parseMP4(r, meta);
    else if (magic === 'RIFF' && ascii(head, 8, 4) === 'WAVE') await parseWAV(r, meta);
    else if (magic === 'FORM' && /^AIF[FC]$/.test(ascii(head, 8, 4))) await parseAIFF(r, meta);
    else if (magic === 'MAC ') { await parseAPE(r, meta); await parseTail(r, meta); }
    else if (magic === 'wvpk') { await parseWavPack(r, meta); await parseTail(r, meta); }
    else if (guid(head, 0) === '3026b2758e66cf11a6d900aa0062ce6c') await parseASF(r, meta);
    else {
      // MP3 / AAC with optional ID3v2 (possibly repeated) at the start.
      let start = 0;
      for (let k = 0; k < 4; k++) {
        const next = await parseID3v2(r, start, meta);
        if (next === start) break;
        start = next;
      }
      const after = await r.read(start, 8);
      if (ascii(after, 0, 4) === 'fLaC') await parseFLAC(r, start, meta);
      else {
        const audioEnd = await parseTail(r, meta);
        if (after[0] === 0xFF && (after[1] & 0xF6) === 0xF0) {
          meta.codec = 'AAC';
          const sri = (after[2] >> 2) & 0xF;
          meta.sampleRate = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350][sri];
          meta.channels = ((after[2] & 1) << 2) | (after[3] >> 6);
        } else {
          await parseMPEG(r, start, audioEnd, meta);
        }
      }
    }
  } catch (e) {
    meta._error = String(e && e.message || e);
  }
  if (meta._v1) for (const [k, v] of Object.entries(meta._v1)) setField(meta, k, v);
  if (!meta.duration && meta._tlen) meta.duration = meta._tlen;
  if (!meta.year && meta.origYear) meta.year = meta.origYear;
  if (meta.duration) meta.duration = Math.round(meta.duration * 1000) / 1000;
  const out = {};
  for (const [k, v] of Object.entries(meta)) if (k[0] !== '_' && v !== undefined && v !== '' && v !== null && v !== false) out[k] = v;
  if (meta._b64pic) out.b64pic = true;
  return out;
}
