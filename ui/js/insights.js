// Fun facts for the Listening page, for whatever time frame is picked: how your listening compares
// with an average listener (published studies, each figure with its source), and what your
// listening says about you (a few "listening style" badges, each with the numbers behind it).
// The desktop app has the same rules in desktop/muziqmd/core/insights.py; keep the two in step.
import { norm } from './library.js';

const DAY = 864e5;
export const SOURCES = {
  ifpi: ['IFPI, Engaging with Music 2023 (43,000 people in 26 countries)', 'https://www.ifpi.org/ifpis-global-study-finds-were-listening-to-more-music-in-more-ways-than-ever'],
  ifpi_genres: ['IFPI, Engaging with Music 2022', 'https://www.ifpi.org/ifpi-releases-engaging-with-music-2022-report/'],
  lamere: ['Paul Lamere, “The Skip”, from billions of Spotify plays (2014)', 'http://musicmachinery.com/2014/05/02/the-skip/'],
  edison_hours: ['Edison Research, Share of Ear (US listeners 13+, 2022)', 'https://ssrs.com/insights/weekly-insights-11-16-22-weekends-are-for-music-listening/'],
  midia: ['MIDiA Research, Spotify Wrapped of 10 of its analysts (2023) — keen listeners, not a survey', 'https://www.midiaresearch.com/blog/overanalysing-our-spotify-wrapped-what-midias-stats-say-about-the-industry'],
  edison_pod: ['Edison Research, Share of Ear (US podcast listeners, 2025)', 'https://podnews.net/article/time-spent-podcasting-weekly-us'],
  apa: ['Audio Publishers Association, 2026 Consumer Survey (US audiobook listeners)', 'https://www.shelf-awareness.com/theshelf/2026-06-08/apa:_audiobook_sales_rise_9_to_$2.43_billion_in_2025.html'],
};
const MUSIC_MIN_A_DAY = 20.7 * 60 / 7;        // 20.7 hours a week (IFPI 2023)
const MUSIC_SONGS_A_DAY = 20.7 * 60 / 3 / 7;   // IFPI counts its hours as three-minute songs
// Lamere: 28.97% of plays stop in the first 10 s, 48.6% before the end. MuZiqMD doesn't log listens
// under 10 s, so the fair comparison is the share of the rest that stops early.
const SKIP_AFTER_10S = (48.6 - 28.97) / (100 - 28.97);
const GENRES = 8, DIFFERENT_SONGS_A_YEAR = 3272, PODCAST_HOURS_A_WEEK = 7.7, BOOKS_A_YEAR = 3.8;
const NIGHT = [22, 23, 0, 1, 2, 3], MORNING = [5, 6, 7, 8], COMMUTE = [7, 8, 16, 17, 18], BEDTIME = [21, 22, 23, 0, 1];

const hourLabel = h => h === 0 ? 'midnight' : h === 12 ? 'noon' : `${h % 12} ${h < 12 ? 'am' : 'pm'}`;
const span = h => `${hourLabel(h)}–${hourLabel((h + 1) % 24)}`;
const when = (mine, theirs) => { const a = (mine - 5 + 24) % 24, b = (theirs - 5 + 24) % 24; return a === b ? 'same as most people' : a < b ? 'earlier than most' : 'later than most'; };
const pct = x => Math.round(x * 100) + '%';
function mins(m) {
  m = Math.round(m);
  if (m >= 90) return m < 600 ? (m / 60).toFixed(1) + ' hours' : Math.round(m / 60) + ' hours';
  return m + (m === 1 ? ' minute' : ' minutes');
}
function verdict(mine, avg, more = 'more', less = 'less') {
  if (avg <= 0) return '';
  const r = mine / avg;
  if (r >= 1.9) return (r < 10 ? String(+r.toFixed(1)) : String(Math.round(r))) + '× the average';
  if (r >= 1.1) return Math.round((r - 1) * 100) + `% ${more} than average`;
  if (r > 0.9) return 'about average';
  if (r > 0) return Math.round((1 - r) * 100) + `% ${less} than average`;
  return 'none yet';
}
const dayOf = t => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
const isWeekend = t => { const w = new Date(t).getDay(); return w === 0 || w === 6; };
function days(start, end) {
  const d0 = dayOf(start), d1 = dayOf(end - 1);
  let n = 0, we = 0;
  for (let t = d0; t <= d1; t = dayOf(t + DAY * 1.5)) { n++; if (isWeekend(t)) we++; }
  return [Math.max(1, n), we];
}
function sessions(evs) {
  const out = []; let cur = 0, end = null;
  for (const e of evs) {
    if (end !== null && e.ts - end > 30 * 60000) { out.push(cur); cur = 0; }
    cur += e.d || 0; end = e.ts + (e.d || 0) * 1000;
  }
  if (end !== null) out.push(cur);
  return out;
}
const top = map => { let best = null; for (const [k, v] of map) if (!best || v > best[1]) best = [k, v]; return best; };
const bump = (map, k, v = 1) => map.set(k, (map.get(k) || 0) + v);

// events: the plays of this kind in the time frame; all: every play of this kind; start/end: ms
export function insights(library, events, all, start, end, kind = 'music') {
  const evs = events.slice().sort((a, b) => a.ts - b.ts);
  if (!evs.length) return { compare: [], style: [], headline: null, days: 0 };
  const now = Date.now();
  const first = evs[0].ts;
  const s0 = start > 0 ? start : first;
  const e0 = Math.min(end, now);
  const [spanDays, weekendDays] = days(s0, Math.max(e0, s0 + 1));
  const weekdayDays = Math.max(0, spanDays - weekendDays);
  const secs = evs.reduce((a, e) => a + (e.d || 0), 0);
  const full = evs.filter(e => e.full);
  const starts = evs.length, skips = starts - full.length;
  const hours = new Array(24).fill(0), wdH = new Array(24).fill(0), weH = new Array(24).fill(0);
  let weS = 0, wdS = 0;
  for (const e of evs) {
    const hr = new Date(e.ts).getHours(), v = e.d || 0;
    hours[hr] += v;
    if (isWeekend(e.ts)) { weS += v; weH[hr] += v; } else { wdS += v; wdH[hr] += v; }
  }
  const share = set => secs ? set.reduce((a, h) => a + hours[h], 0) / secs : 0;
  const meta = evs.map(e => {
    const s = library && library.byKey.get(e.k), m = e.m || {};
    return {
      artist: (s ? s.artist : m.ar) || '', album: (s ? s.album : m.al) || '',
      albumKey: s ? s.albumKey : norm(m.aa || m.ar || '') + '|' + norm(m.al || ''),
      track: s ? s.track || 0 : 0,
      genres: (s ? s.genres : (m.ge || '').split(/\s*[;/,]\s*/).filter(Boolean)) || [],
      year: (s ? s.year : m.yr) || 0,
    };
  });
  const perDayMin = secs / 60 / spanDays;
  const compare = [], style = [];
  const cmp = (key, title, mine, avg, src, note = '', v = '') => compare.push({ key, title, mine, avg, verdict: v, note, source: SOURCES[src][0], url: SOURCES[src][1] });
  const badge = (key, title, line, why, score) => style.push({ key, title, line, why, score });

  const fullKeys = full.map(e => e.k);
  const uniq = new Set(fullKeys).size;
  const firstSeen = new Map();
  for (const e of all) if (e.full && (!firstSeen.has(e.k) || e.ts < firstSeen.get(e.k))) firstSeen.set(e.k, e.ts);
  const newSongs = [...new Set(fullKeys)].filter(k => (firstSeen.get(k) || 0) >= s0).length;
  const skipRate = starts ? skips / starts : 0;
  const sess = sessions(evs);
  const avgSession = sess.length ? sess.reduce((a, b) => a + b, 0) / sess.length / 60 : 0;
  const active = new Set(full.filter(e => e.ts <= now).map(e => dayOf(e.ts)));
  const wdPer = weekdayDays ? wdS / 60 / weekdayDays : 0, wePer = weekendDays ? weS / 60 / weekendDays : 0;
  const peak = arr => arr.some(Boolean) ? arr.indexOf(Math.max(...arr)) : -1;
  const peakWd = peak(wdH), peakWe = peak(weH);
  const allDays = new Set(all.filter(e => e.full).map(e => dayOf(e.ts)));
  let streak = 0, t = dayOf(now);
  if (!allDays.has(t)) t = dayOf(t - DAY / 2);
  while (allDays.has(t)) { streak++; t = dayOf(t - DAY / 2); }
  const firstAll = all.reduce((a, e) => Math.min(a, e.ts || 0), Infinity);

  if (kind === 'music') {
    cmp('time', 'Time with music', mins(perDayMin) + ' a day', mins(MUSIC_MIN_A_DAY) + ' a day', 'ifpi',
      'The average counts every way of listening: radio, streaming, videos, concerts.', verdict(perDayMin, MUSIC_MIN_A_DAY));
    const songsDay = full.length / spanDays;
    cmp('plays', 'Songs a day', songsDay < 10 ? songsDay.toFixed(1) : String(Math.round(songsDay)), 'about ' + Math.round(MUSIC_SONGS_A_DAY), 'ifpi',
      'IFPI counts its 20.7 hours a week as three-minute songs.', verdict(songsDay, MUSIC_SONGS_A_DAY));
    if (starts >= 10) cmp('skips', 'Songs left early', pct(skipRate), 'about ' + pct(SKIP_AFTER_10S), 'lamere',
      'Spotify listeners leave 48.6% of songs before the end, 29% of them within 10 seconds. MuZiqMD doesn’t count listens under 10 seconds, and counts a skip only before halfway.',
      verdict(skipRate, SKIP_AFTER_10S, 'more often', 'less often'));
    const genres = new Set();
    meta.forEach((m, i) => { if (evs[i].full) for (const g of m.genres) if (g.trim()) genres.add(norm(g)); });
    if (genres.size && spanDays >= 28) cmp('genres', 'Different genres', String(genres.size), '8 or more', 'ifpi_genres', '', verdict(genres.size, GENRES));
    if (peakWd >= 0) cmp('weekday_peak', 'Busiest hour on weekdays', span(peakWd), '3–4 pm', 'edison_hours', 'When the most music is played on a weekday (US).', when(peakWd, 15));
    if (peakWe >= 0) cmp('weekend_peak', 'Busiest hour at weekends', span(peakWe), '10–11 am', 'edison_hours', '', when(peakWe, 10));
    if (weekdayDays && weekendDays && (wdPer || wePer)) {
      const r = wdPer ? wePer / wdPer : 9.9;
      cmp('weekend', 'A weekend day', wdPer ? r.toFixed(1) + '× a weekday' : 'all of it', 'more than a weekday', 'edison_hours',
        'Most people play more music on Saturdays and Sundays, from 9 am to 11 pm.', r > 1.05 ? 'like most people' : r < 0.95 ? 'the other way round' : 'about even');
    }
    if (spanDays >= 300 && uniq) {
      const perYear = uniq * 365 / spanDays;
      cmp('variety', 'Different songs a year', String(Math.round(perYear)), 'about 3,272 (keen listeners)', 'midia', '', verdict(perYear, DIFFERENT_SONGS_A_YEAR));
    }

    if (secs >= 3600) {
      const n = share(NIGHT), m = share(MORNING);
      if (n >= 0.25) badge('night', 'Night owl', 'The music comes out after dark.', `${pct(n)} of your listening is between 10 pm and 4 am.`, 1 + (n - 0.25) * 4);
      if (m >= 0.25) badge('morning', 'Early bird', 'You start the day with music.', `${pct(m)} of your listening is between 5 and 9 am.`, 1 + (m - 0.25) * 4);
      if (weekdayDays && weekendDays && wdPer && wePer >= 1.5 * wdPer) badge('weekend', 'Weekend listener', 'Saturdays and Sundays are for music.', `A weekend day has ${(wePer / wdPer).toFixed(1)}× the music of a weekday.`, 0.8 + wePer / wdPer / 4);
      else if (weekdayDays && weekendDays && wePer && wdPer >= 1.5 * wePer) badge('weekday', 'Workday soundtrack', 'Music keeps your week going.', `A weekday has ${(wdPer / wePer).toFixed(1)}× the music of a weekend day.`, 0.8 + wdPer / wePer / 4);
      if (perDayMin >= 1.5 * MUSIC_MIN_A_DAY) badge('heavy', 'Always on', 'Music is the soundtrack to your day.', `${mins(perDayMin)} a day, ${verdict(perDayMin, MUSIC_MIN_A_DAY)}.`, 0.9 + perDayMin / MUSIC_MIN_A_DAY / 3);
    }
    if (full.length >= 20) {
      if (uniq / full.length >= 0.75) badge('explorer', 'Explorer', 'You rarely play the same song twice.', `${uniq} different songs in ${full.length} plays.`, 1 + (uniq / full.length - 0.75) * 3);
      else if (full.length / Math.max(1, uniq) >= 3) badge('repeat', 'Comfort listener', 'You know what you love and play it again.', `Each song you played, you played ${(full.length / uniq).toFixed(1)} times on average.`, 0.8 + full.length / uniq / 6);
      if (uniq && newSongs / uniq >= 0.5 && s0 > firstAll + 7 * DAY) badge('discover', 'Discoverer', 'Always on the lookout for something new.', `${pct(newSongs / uniq)} of the songs you played were new to you.`, 1 + (newSongs / uniq - 0.5) * 2);
      const arts = new Map(), gs = new Map(), decs = new Map();
      let years = 0;
      meta.forEach((m, i) => {
        if (!evs[i].full) return;
        const a = m.artist.split(/\s*;\s*/).filter(Boolean)[0];
        if (a) bump(arts, a);
        for (const g of m.genres) if (g.trim()) bump(gs, g.trim());
        if (m.year) { years++; bump(decs, Math.floor(m.year / 10) * 10); }
      });
      const ta = top(arts);
      if (ta && ta[1] / full.length >= 0.25) badge('superfan', 'Superfan', 'One artist has your heart.', `${ta[0]} is ${pct(ta[1] / full.length)} of your plays.`, 1 + (ta[1] / full.length - 0.25) * 3);
      if (gs.size >= 12) badge('genres', 'Genre-hopper', 'No one style can hold you.', `You played ${gs.size} genres.`, 0.9 + gs.size / 30);
      else {
        const tg = top(gs);
        if (tg && tg[1] / full.length >= 0.6) badge('devoted', tg[0] + ' devotee', 'You know your sound.', `${pct(tg[1] / full.length)} of your plays are ${tg[0]}.`, 0.9 + (tg[1] / full.length - 0.6) * 3);
      }
      if (years >= 20) {
        const [d, n] = top(decs), thisDec = Math.floor(new Date().getFullYear() / 10) * 10;
        if (d <= thisDec - 20 && n / years >= 0.35) badge('retro', 'Time traveller', 'Your heart lives in another decade.', `${pct(n / years)} of your plays are from the ${d}s.`, 1 + (n / years - 0.35) * 2);
        else if (d >= thisDec - 10 && n / years >= 0.6) badge('fresh', 'Fresh ears', 'You keep up with new music.', `${pct(n / years)} of your plays are from the ${d}s.`, 0.8 + (n / years - 0.6) * 2);
      }
    }
    if (starts >= 20) {
      if (skipRate <= 0.08) badge('patient', 'Patient listener', 'You give every song its chance.', `${pct(1 - skipRate)} of the songs you start play past halfway.`, 1 + (0.08 - skipRate) * 6);
      else if (skipRate >= 0.35) badge('picky', 'Curator', 'You know within seconds if it’s right.', `You moved on from ${pct(skipRate)} of the songs you started.`, 0.9 + (skipRate - 0.35) * 2);
      let runs = 0;
      for (let i = 1; i < evs.length; i++) {
        const a = meta[i - 1], b = meta[i];
        if (a.albumKey === b.albumKey && a.track && b.track === a.track + 1 && evs[i].ts - (evs[i - 1].ts + (evs[i - 1].d || 0) * 1000) < 30 * 60000) runs++;
      }
      if (runs / (evs.length - 1) >= 0.4) badge('albums', 'Album listener', 'You hear records the way they were made.', `${pct(runs / (evs.length - 1))} of your songs followed the track before them on the same album.`, 1 + (runs / (evs.length - 1) - 0.4) * 2);
    }
    if (sess.length >= 3) {
      if (avgSession >= 90) badge('marathon', 'Marathoner', 'When you press play, you settle in.', `Your listening sessions last ${mins(avgSession)} on average.`, 0.9 + avgSession / 240);
      else if (avgSession <= 15 && sess.length >= 6) badge('snacker', 'Quick dips', 'A song or three, then on with the day.', `Your listening sessions last ${mins(avgSession)} on average.`, 0.8 + (15 - avgSession) / 30);
    }
    if (spanDays >= 7 && active.size / spanDays >= 0.8) badge('daily', 'Every day', 'Music is part of your routine.', `You listened on ${active.size} of ${spanDays} days.`, 1 + (active.size / spanDays - 0.8) * 3);
    else if (streak >= 14) badge('streak', 'On a roll', 'Day after day, you keep listening.', `Your streak is ${streak} days and counting.`, 0.9 + streak / 60);
  } else if (kind === 'podcasts') {
    const perWeek = secs / 3600 / spanDays * 7;
    cmp('time', 'Podcasts a week', perWeek < 10 ? perWeek.toFixed(1) + ' hours' : Math.round(perWeek) + ' hours', '7.7 hours', 'edison_pod',
      'The average among people who listen to podcasts.', verdict(perWeek, PODCAST_HOURS_A_WEEK));
    const shows = new Map();
    meta.forEach((m, i) => bump(shows, m.album, evs[i].d || 0));
    if (secs >= 3600) {
      if (share(COMMUTE) >= 0.5) badge('commute', 'Commute companion', 'Podcasts get you there and back.', `${pct(share(COMMUTE))} of your listening is 7–9 am or 4–7 pm.`, 1 + (share(COMMUTE) - 0.5) * 2);
      if (share(NIGHT) >= 0.3) badge('night', 'Night owl', 'Voices to keep you company late.', `${pct(share(NIGHT))} of your listening is between 10 pm and 4 am.`, 1 + (share(NIGHT) - 0.3) * 3);
      if (perWeek >= 1.5 * PODCAST_HOURS_A_WEEK) badge('heavy', 'Superlistener', 'There’s always an episode on.', `${perWeek.toFixed(1)} hours a week, ${verdict(perWeek, PODCAST_HOURS_A_WEEK)}.`, 0.9 + perWeek / 20);
      const ts = top(shows);
      if (ts && ts[1] / secs >= 0.5 && shows.size > 1) badge('loyal', 'Loyal listener', 'You have a show and you stick with it.', `${ts[0]} is ${pct(ts[1] / secs)} of your listening.`, 1 + (ts[1] / secs - 0.5) * 2);
      else if (shows.size >= 8) badge('wide', 'Wide-ranging', 'So many shows, so little time.', `You listened to ${shows.size} shows.`, 0.9 + shows.size / 40);
    }
    const perDayShow = new Map();
    meta.forEach((m, i) => { if (evs[i].full) bump(perDayShow, dayOf(evs[i].ts) + '|' + m.album); });
    const b = top(perDayShow);
    if (b && b[1] >= 3) {
      const [d, show] = [Number(b[0].split('|')[0]), b[0].split('|').slice(1).join('|')];
      badge('binge', 'Binge listener', 'One more episode… and another.', `You finished ${b[1]} episodes of ${show} on ${new Date(d).toLocaleDateString(undefined, { day: 'numeric', month: 'long' })}.`, 0.9 + b[1] / 10);
    }
    if (starts >= 5) {
      if (skipRate <= 0.15) badge('finisher', 'Finisher', 'You hear every episode out.', `You finished ${pct(1 - skipRate)} of the episodes you started.`, 1 + (0.15 - skipRate) * 4);
      else if (skipRate >= 0.5) badge('sampler', 'Sampler', 'You try a lot of episodes to find the good ones.', `You finished ${pct(1 - skipRate)} of ${starts} episodes you started.`, 0.8 + skipRate / 2);
    }
  } else {
    const books = new Set(meta.map(m => m.album).filter(Boolean));
    if (spanDays >= 30 && books.size) {
      const perYear = books.size * 365 / spanDays;
      cmp('books', 'Books a year', 'on pace for ' + (perYear < 10 ? perYear.toFixed(1) : Math.round(perYear)), '3.8', 'apa', 'Counting every book you listened to in this time.', verdict(perYear, BOOKS_A_YEAR));
      if (perYear >= 12) badge('bookworm', 'Bookworm', 'A book is never far away.', `You’re on pace for ${Math.round(perYear)} books a year.`, 0.9 + perYear / 40);
    }
    if (secs >= 3600) {
      if (share(BEDTIME) >= 0.4) badge('bedtime', 'Bedtime stories', 'A chapter before sleep.', `${pct(share(BEDTIME))} of your listening is between 9 pm and 2 am.`, 1 + (share(BEDTIME) - 0.4) * 2);
      if (share(COMMUTE) >= 0.5) badge('commute', 'Commute reader', 'Books for the road.', `${pct(share(COMMUTE))} of your listening is 7–9 am or 4–7 pm.`, 1 + (share(COMMUTE) - 0.5) * 2);
    }
    if (sess.length >= 3 && avgSession >= 60) badge('marathon', 'Marathon reader', 'Once you’re in, you’re in.', `Your listening sessions last ${mins(avgSession)} on average.`, 0.9 + avgSession / 180);
    if (starts >= 10 && skipRate <= 0.1) badge('finisher', 'Finisher', 'Every chapter, start to end.', `You finished ${pct(1 - skipRate)} of the chapters you started.`, 1 + (0.1 - skipRate) * 5);
  }
  style.sort((a, b) => b.score - a.score);
  return { compare, style: style.slice(0, 5), headline: style[0] || null, days: spanDays };
}
