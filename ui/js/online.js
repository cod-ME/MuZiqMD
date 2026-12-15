// Online lookups (all free, no account needed unless noted):
//   cover art      iTunes Search API, Deezer API
//   moods          MusicBrainz tags (+ Last.fm tags if you add a free API key)
//   related artists (SmartDJ)  Deezer
//   podcasts       iTunes podcast search + the show's own RSS feed
import * as api from './api.js';
import { norm, hash16 } from './library.js';

const UA = 'MuZiqMD/2.0 (personal music player)';

async function getJSON(url, headers = {}) {
  const r = await api.net({ url, method: 'GET', headers: { 'User-Agent': UA, Accept: 'application/json', ...headers } });
  if (r.status === 0) throw new Error(r.error || 'no connection');
  if (r.status === 404) return null;
  if (r.status === 429 || r.status === 503) { const e = new Error('rate limited'); e.retry = true; throw e; }
  if (r.status >= 400) throw new Error('HTTP ' + r.status);
  try { return JSON.parse(r.body); } catch (e) { return null; }
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ---------------- cover art ----------------
const sim = (a, b) => {
  a = norm(a); b = norm(b);
  if (!a || !b) return 0;
  if (a === b) return 1;
  if (a.includes(b) || b.includes(a)) return 0.8;
  const A = new Set(a.split(' ')), B = new Set(b.split(' '));
  return [...A].filter(x => B.has(x)).length / Math.max(A.size, B.size);
};

export async function searchArt(artist, album) {
  const out = [];
  const term = encodeURIComponent((artist + ' ' + album).trim());
  const [it, dz] = await Promise.allSettled([
    getJSON(`https://itunes.apple.com/search?term=${term}&entity=album&limit=10`),
    getJSON(`https://api.deezer.com/search/album?q=${encodeURIComponent(`artist:"${artist}" album:"${album}"`)}&limit=10`),
  ]);
  if (it.status === 'fulfilled' && it.value) for (const r of it.value.results || []) {
    if (!r.artworkUrl100) continue;
    out.push({ source: 'iTunes', url: r.artworkUrl100.replace(/\/\d+x\d+bb\./, '/1000x1000bb.'), thumb: r.artworkUrl100, album: r.collectionName, artist: r.artistName, score: sim(r.collectionName, album) * 0.6 + sim(r.artistName, artist) * 0.4 });
  }
  if (dz.status === 'fulfilled' && dz.value) for (const r of dz.value.data || []) {
    if (!r.cover_xl) continue;
    out.push({ source: 'Deezer', url: r.cover_xl, thumb: r.cover_medium || r.cover_xl, album: r.title, artist: r.artist && r.artist.name, score: sim(r.title, album) * 0.6 + sim(r.artist && r.artist.name, artist) * 0.4 + 0.01 });
  }
  return out.sort((a, b) => b.score - a.score);
}

export async function downloadTo(url, name) {
  const r = await api.post('/api/download', { url, name });
  if (!r || !r.ok) throw new Error((r && r.error) || 'download failed');
  return r;
}

// Download art for one album into the cache (art/<hash>.jpg). Returns true if found.
export async function fetchAlbumArt(song) {
  if (!song.album || song.album === 'Unknown album') return false;
  const hits = await searchArt(song.albumArtist === 'Various artists' ? '' : song.albumArtist, song.album);
  const best = hits[0];
  if (!best || best.score < 0.55) return false;
  await downloadTo(best.url, 'art/' + hash16(song.albumKey) + '.jpg');
  return true;
}

// ---------------- moods ----------------
// Community tags -> a small set of moods.
const MOOD_WORDS = {
  "Happy": ["happy", "cheerful", "joyful", "joy", "fun", "feel good", "feelgood", "sunny", "good mood", "carefree"],
  "Sad": ["sad", "sadness", "melancholy", "melancholic", "melancolic", "depressing", "depressive", "sorrow", "tearjerker", "mournful", "grief", "crying"],
  "Heartbroken": ["heartbreak", "heartbroken", "breakup", "break up", "break-up", "heartache", "unrequited love"],
  "Lonely": ["lonely", "loneliness", "alone", "isolation", "solitude"],
  "Chill": ["chill", "chillout", "chill out", "relaxing", "relax", "mellow", "laid back", "laidback", "easy listening", "lounge", "downtempo", "smooth"],
  "Calm": ["calm", "peaceful", "serene", "tranquil", "soothing", "quiet", "gentle", "soft"],
  "Sleep": ["sleep", "sleepy", "lullaby", "bedtime", "relaxation"],
  "Focus": ["study", "focus", "concentration", "background", "studying", "work music", "instrumental focus"],
  "Reflective": ["reflective", "introspective", "thoughtful", "contemplative", "pensive", "meditative"],
  "Energetic": ["energetic", "energy", "upbeat", "high energy", "powerful", "fast", "adrenaline"],
  "Workout": ["workout", "gym", "running", "training", "pump up", "motivation", "motivational", "beast mode"],
  "Party": ["party", "dance", "danceable", "club", "dancefloor", "banger", "bangers"],
  "Euphoric": ["euphoric", "ecstatic", "blissful", "bliss", "rave", "uplifting trance"],
  "Aggressive": ["aggressive", "angry", "anger", "rage", "brutal", "furious", "violent", "heavy"],
  "Rebellious": ["rebellious", "rebel", "defiant", "protest", "riot", "anarchy"],
  "Confident": ["confident", "swagger", "empowering", "empowerment", "bold", "badass", "boss"],
  "Romantic": ["romantic", "love", "love songs", "love song", "tender", "in love", "wedding"],
  "Sensual": ["sensual", "sexy", "seductive", "steamy", "sultry", "slow jam", "slow jams"],
  "Dark": ["dark", "ominous", "haunting", "gloomy", "sinister", "brooding", "creepy", "eerie", "spooky"],
  "Tense": ["tense", "anxious", "anxiety", "nervous", "suspense", "suspenseful", "paranoid", "unsettling"],
  "Mysterious": ["mysterious", "mystical", "enigmatic", "mystery", "cryptic"],
  "Dreamy": ["dreamy", "ethereal", "atmospheric", "hypnotic", "spacey", "trippy", "psychedelic", "floating"],
  "Uplifting": ["uplifting", "inspiring", "inspirational", "anthemic", "feel-good", "life affirming"],
  "Hopeful": ["hopeful", "optimistic", "hope", "positive", "bright"],
  "Epic": ["epic", "cinematic", "majestic", "grand", "triumphant", "heroic", "orchestral epic"],
  "Nostalgic": ["nostalgic", "nostalgia", "bittersweet", "wistful", "sentimental", "memories", "throwback"],
  "Groovy": ["groovy", "funky", "groove", "grooves"],
  "Playful": ["playful", "quirky", "whimsical", "silly", "goofy", "humorous", "funny", "cute"],
  "Cozy": ["cozy", "cosy", "rainy day", "rainy", "rain", "autumn", "fall", "winter", "warm"],
  "Summer": ["summer", "summery", "beach", "tropical", "sunshine", "vacation", "holiday"],
  "Night": ["night", "late night", "nocturnal", "midnight", "night drive", "nighttime", "after hours"],
  "Driving": ["driving", "road trip", "roadtrip", "cruising", "drive", "highway"],
  "Spiritual": ["spiritual", "worship", "devotional", "sacred", "prayer", "praise", "meditation"],
};
export const MOODS = Object.keys(MOOD_WORDS);
// the moods offered when tagging: built-in ones you haven't removed, then your own
export function moodList(settings) {
  const hidden = new Set((settings.hiddenMoods || []).map(m => m.toLowerCase()));
  return [...MOODS.filter(m => !hidden.has(m.toLowerCase())), ...(settings.customMoods || [])];
}
const WORD_TO_MOOD = new Map();
for (const [m, ws] of Object.entries(MOOD_WORDS)) for (const w of ws) WORD_TO_MOOD.set(w, m);

// built-in moods you removed are never guessed for your songs (kept up to date by the settings page)
export const hiddenMoods = new Set();
export function moodsFromTags(tags) {
  const score = new Map();
  for (const t of tags) {
    const m = WORD_TO_MOOD.get(norm(t.name));
    if (m && !hiddenMoods.has(m.toLowerCase())) score.set(m, (score.get(m) || 0) + (t.count || 1));
  }
  return [...score.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(x => x[0]);
}

let mbLast = 0;
async function mb(url) {
  const wait = 1100 - (Date.now() - mbLast); // MusicBrainz allows one request per second
  if (wait > 0) await sleep(wait);
  mbLast = Date.now();
  return getJSON(url);
}
const q = s => '"' + String(s).replace(/["\\]/g, ' ') + '"';
const artistTagCache = new Map();

export async function fetchMoods(song, settings) {
  let tags = [];
  const key = settings.lastfmKey;
  if (key) {
    const j = await getJSON(`https://ws.audioscrobbler.com/2.0/?method=track.gettoptags&artist=${encodeURIComponent(song.artist)}&track=${encodeURIComponent(song.title)}&api_key=${key}&format=json&autocorrect=1`);
    tags = ((j && j.toptags && j.toptags.tag) || []).map(t => ({ name: t.name, count: +t.count || 1 }));
  }
  if (!moodsFromTags(tags).length) {
    const j = await mb(`https://musicbrainz.org/ws/2/recording/?query=${encodeURIComponent('recording:' + q(song.title) + ' AND artist:' + q(song.artist))}&fmt=json&limit=5`);
    for (const r of (j && j.recordings) || []) if ((r.score || 0) >= 80) tags.push(...(r.tags || []));
  }
  let moods = moodsFromTags(tags);
  if (!moods.length) {
    // Fall back to how the artist is usually tagged.
    const ak = norm(song.artist);
    if (!artistTagCache.has(ak)) {
      let at = [];
      if (key) {
        const j = await getJSON(`https://ws.audioscrobbler.com/2.0/?method=artist.gettoptags&artist=${encodeURIComponent(song.artist)}&api_key=${key}&format=json&autocorrect=1`);
        at = ((j && j.toptags && j.toptags.tag) || []).slice(0, 30).map(t => ({ name: t.name, count: +t.count || 1 }));
      } else {
        const j = await mb(`https://musicbrainz.org/ws/2/artist/?query=${encodeURIComponent('artist:' + q(song.artist))}&fmt=json&limit=1`);
        const a = j && j.artists && j.artists[0];
        if (a && a.score >= 90) at = a.tags || [];
      }
      artistTagCache.set(ak, at);
    }
    moods = moodsFromTags(artistTagCache.get(ak));
  }
  return moods;
}

// ---------------- related artists (SmartDJ) ----------------
let related = null;
async function relatedCache() {
  if (!related) related = await api.load('cache/related.json', {}).catch(() => ({}));
  return related;
}
export async function relatedArtists(artist) {
  const c = await relatedCache();
  const k = norm(artist);
  const hit = c[k];
  if (hit && Date.now() - hit.ts < 60 * 864e5) return hit.names;
  try {
    const s = await getJSON(`https://api.deezer.com/search/artist?q=${encodeURIComponent(artist)}&limit=3`);
    const a = ((s && s.data) || []).find(x => norm(x.name) === k) || (s && s.data && s.data[0]);
    let names = [];
    if (a) {
      const r = await getJSON(`https://api.deezer.com/artist/${a.id}/related?limit=40`);
      names = ((r && r.data) || []).map(x => x.name);
    }
    c[k] = { names, ts: Date.now() };
    api.save('cache/related.json', c).catch(() => {});
    return names;
  } catch (e) { return hit ? hit.names : []; }
}
export function cachedRelated(artist) {
  return related && related[norm(artist)] ? related[norm(artist)].names : null;
}
export { relatedCache };

// ---------------- podcasts ----------------
export async function searchPodcasts(term) {
  const j = await getJSON(`https://itunes.apple.com/search?media=podcast&entity=podcast&limit=25&term=${encodeURIComponent(term)}`);
  return ((j && j.results) || []).filter(r => r.feedUrl).map(r => ({
    title: r.collectionName, author: r.artistName, url: r.feedUrl, image: r.artworkUrl600 || r.artworkUrl100, genre: r.primaryGenreName,
  }));
}

function decodeXml(s) {
  if (!s) return '';
  const cdata = s.match(/^\s*<!\[CDATA\[([\s\S]*?)\]\]>\s*$/);
  if (cdata) return cdata[1].trim();
  return s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'")
    .replace(/&#(x?[0-9a-f]+);/gi, (m, n) => String.fromCodePoint(n[0].toLowerCase() === 'x' ? parseInt(n.slice(1), 16) : +n)).replace(/&amp;/g, '&').trim();
}
function tag(xml, name) {
  const m = xml.match(new RegExp('<' + name + '(?:\\s[^>]*)?>([\\s\\S]*?)</' + name + '>', 'i'));
  return m ? decodeXml(m[1]) : '';
}
function attr(xml, name, a) {
  const m = xml.match(new RegExp('<' + name + '\\s[^>]*' + a + '\\s*=\\s*["\']([^"\']*)["\']', 'i'));
  return m ? decodeXml(m[1]) : '';
}
const stripHtml = s => s.replace(/<br\s*\/?>/gi, '\n').replace(/<\/p>/gi, '\n\n').replace(/<[^>]+>/g, '').replace(/\n{3,}/g, '\n\n').trim();
function parseDuration(s) {
  if (!s) return 0;
  if (/^\d+$/.test(s)) return +s;
  const p = s.split(':').map(Number);
  return p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : p.length === 2 ? p[0] * 60 + p[1] : 0;
}

// Parse an RSS podcast feed (regex based so it also works in the CLI, which has no DOM).
export function parseFeed(xml, url) {
  const head = xml.split(/<item[\s>]/i)[0];
  const feed = {
    url, title: tag(head, 'title'), author: tag(head, 'itunes:author'),
    description: stripHtml(tag(head, 'description') || tag(head, 'itunes:summary')),
    image: attr(head, 'itunes:image', 'href') || tag(tag(head, 'image'), 'url'),
    episodes: [],
  };
  const items = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) || [];
  for (const it of items) {
    const enc = attr(it, 'enclosure', 'url');
    if (!enc) continue;
    const guid = tag(it, 'guid') || enc;
    feed.episodes.push({
      key: 'ep|' + hash16(url + '|' + guid),
      title: tag(it, 'title') || 'Episode',
      url: enc, type: attr(it, 'enclosure', 'type') || 'audio/mpeg',
      date: Date.parse(tag(it, 'pubDate')) || 0,
      dur: parseDuration(tag(it, 'itunes:duration')),
      image: attr(it, 'itunes:image', 'href') || feed.image,
      notes: stripHtml(tag(it, 'content:encoded') || tag(it, 'description') || tag(it, 'itunes:summary')).slice(0, 4000),
    });
  }
  feed.episodes.sort((a, b) => b.date - a.date);
  return feed;
}

export async function fetchFeed(url) {
  const r = await api.net({ url, method: 'GET', headers: { 'User-Agent': UA, Accept: 'application/rss+xml, application/xml, text/xml, */*' }, timeout: 30000 });
  if (r.status === 0) throw new Error(r.error || 'no connection');
  if (r.status >= 400) throw new Error('Feed returned HTTP ' + r.status);
  if (!/<rss|<feed|<channel/i.test(r.body || '')) throw new Error('That address isn’t a podcast feed');
  return parseFeed(r.body, url);
}
