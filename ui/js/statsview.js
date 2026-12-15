// Listening statistics page.
import { h, icon, fmtHours, fmtMoney, plural } from './ui.js';
import { ctx } from './ctx.js';
import { computeStats, moneySaved, RANGES, WEEKDAYS, SERVICES, monthLabel, KINDS, TOPS, customLabel } from './stats.js';
import * as api from './api.js';
import { thumb } from './songlist.js';

const st = { range: 'all', device: 'all', metric: 'plays', topTab: 'songs', topN: 10, kind: 'music', from: null, to: null };
const isoDay = t => { const d = new Date(t); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const EMPTY = {
  music: ['No listening history yet', 'Every song you play for at least half its length (or four minutes) counts as a play. Plays from your other devices show up here after a sync.'],
  podcasts: ['No podcast listening yet', 'Episodes you listen to show up here: your shows, their hosts and the episodes you spent the most time with.'],
  books: ['No audiobook listening yet', 'Books you listen to show up here: your books, their authors and how much time you spent with them.'],
};
const hourLabel = h => String(h).padStart(2, '0') + ':00';

let tip;
function tooltip(e, text) {
  if (!tip) { tip = h('div.chart-tip'); document.body.append(tip); }
  tip.textContent = text;
  tip.style.display = 'block';
  const x = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8);
  tip.style.left = x + 'px'; tip.style.top = (e.clientY - tip.offsetHeight - 10) + 'px';
}
function hideTip() { if (tip) tip.style.display = 'none'; }

// Column chart (HTML so labels stay crisp at any width): thin bars with
// rounded tops on a shared baseline, one hue, peak labelled.
function columns(values, labels, { height = 150, tickEvery = 1, fmt = v => v, peakLabel = null, aria }) {
  const max = Math.max(1, ...values);
  const peak = values.indexOf(Math.max(...values));
  const box = h('div.cols', { role: 'img', 'aria-label': aria + '. Peak: ' + (peakLabel || 'none'), style: { '--n': values.length, height: height + 'px' } });
  values.forEach((v, i) => {
    const pct = v ? Math.max(1.5, v / max * 100) : 0;
    const c = h('div.colc', h('div.colbar', h('i', { style: { height: pct + '%' } }),
      i === peak && peakLabel && v > 0 ? h('span.peak', { style: { bottom: pct + '%' } }, peakLabel) : null),
      h('span.tick', i % tickEvery === 0 ? labels[i] : ''));
    c.addEventListener('pointermove', e => tooltip(e, labels[i] + ': ' + fmt(v)));
    c.addEventListener('pointerleave', hideTip);
    box.append(c);
  });
  return box;
}

function heatmap(heat, fmt) {
  const max = Math.max(1, ...heat.flat());
  const grid = h('div.heat', { role: 'img', 'aria-label': 'Listening by weekday and hour' });
  grid.append(h('span'));
  for (let hr = 0; hr < 24; hr++) grid.append(h('span.heat-h', hr % 3 === 0 ? String(hr).padStart(2, '0') : ''));
  heat.forEach((row, d) => {
    grid.append(h('span.heat-d', WEEKDAYS[d]));
    row.forEach((v, hr) => {
      const c = h('span.cell', { style: { '--a': v ? (0.12 + 0.88 * v / max).toFixed(3) : 0 } });
      c.addEventListener('pointermove', e => tooltip(e, `${WEEKDAYS[d]} ${hourLabel(hr)}: ${fmt(v)}`));
      c.addEventListener('pointerleave', hideTip);
      grid.append(c);
    });
  });
  return grid;
}

function showRoute(label) {
  const sub = ctx.state.listSubs().find(x => (x.title || '').toLowerCase() === label.toLowerCase());
  return sub ? '#/podcast/' + sub.id : null;
}
function topList(items, kind, metric) {
  if (!items.length) return h('p.muted', 'Nothing yet.');
  const max = Math.max(...items.map(i => metric === 'time' ? i.secs : i.plays), 1);
  const ol = h('ol.top');
  items.slice(0, st.topN).forEach((it, i) => {
    const v = metric === 'time' ? it.secs : it.plays;
    const href = (kind === 'songs' || kind === 'chapters' || kind === 'episodes') ? (it.song && !it.song.remote ? '#/album/' + encodeURIComponent(it.song.albumKey) : null)
      : kind === 'shows' ? (showRoute(it.label) || (it.song ? '#/album/' + encodeURIComponent(it.song.albumKey) : null))
      : kind === 'books' ? (it.song ? '#/book/' + encodeURIComponent(it.song.albumKey) : null)
      : (kind === 'artists' || kind === 'hosts' || kind === 'authors') ? '#/g/artist/' + encodeURIComponent(it.label)
      : kind === 'albums' ? (it.song ? '#/album/' + encodeURIComponent(it.song.albumKey) : null)
      : kind === 'genres' ? '#/g/genre/' + encodeURIComponent(it.label)
      : kind === 'moods' ? '#/g/mood/' + encodeURIComponent(it.label)
      : kind === 'decades' ? '#/g/decade/' + encodeURIComponent(it.label) : null;
    const art = ['songs', 'albums', 'shows', 'books', 'episodes', 'chapters'].includes(kind) && it.song ? thumb(it.song, 36) : null;
    ol.append(h(art ? 'li' : 'li.no-art', h('span.rank', i + 1), art,
      h(href ? 'a.top-name' : 'span.top-name', href ? { href } : {}, h('span.stitle', it.label), it.sub ? h('span.ssub', it.sub) : null),
      h('span.top-bar', h('i', { style: { width: (v / max * 100).toFixed(1) + '%' } })),
      h('span.top-val', metric === 'time' ? fmtHours(it.secs) : plural(it.plays, 'play'))));
  });
  return ol;
}

const openLink = url => e => { e.preventDefault(); if (api.isAndroid) location.href = url; else window.open(url, '_blank', 'noopener'); };

// "You're a Night owl." — or, for styles that aren't a kind of person, "Your style: Every day."
const NOT_A_NOUN = new Set(['weekday', 'heavy', 'daily', 'streak', 'snacker', 'fresh', 'wide', 'bedtime']);
function styleHead(b) {
  if (NOT_A_NOUN.has(b.key)) return ['Your listening style: ', h('strong', b.title), '. ', b.line];
  return [/^[AEIOU]/.test(b.title) ? 'You’re an ' : 'You’re a ', h('strong', b.title), '. ', b.line];
}

// "You and the average listener" and "Your listening style", for the chosen time frame
function insightSections(I, kind) {
  const out = [];
  if (!I) return out;
  if (I.compare.length) {
    out.push(h('section.sect.compare',
      h('h2.sect-title', kind === 'music' ? 'You and the average listener' : kind === 'podcasts' ? 'You and the average podcast listener' : 'You and the average audiobook listener'),
      h('p.sect-note', 'Fun comparisons with published studies. Your numbers are for the time frame above.'),
      h('div.cmp-rows', I.compare.map(c => h('div.cmp',
        h('div.cmp-title', c.title),
        h('div.cmp-vals', h('span.cmp-you', h('span.small.muted', 'You '), h('strong', c.mine)), h('span.cmp-avg', h('span.small.muted', 'Average '), c.avg)),
        c.verdict ? h('span.cmp-verdict', c.verdict) : null,
        c.note ? h('p.small.muted.cmp-note', c.note) : null,
        h('a.small.cmp-src', { href: c.url, onclick: openLink(c.url), title: c.url }, c.source))))));
  }
  if (I.style.length) {
    const head = I.headline;
    out.push(h('section.sect.style',
      h('h2.sect-title', 'What your listening says about you'),
      h('p.style-head', ...styleHead(head)),
      h('div.badges', I.style.map(b => h('div.badge', h('div.badge-title', b.title), h('div.badge-line', b.line), h('div.small.muted', b.why)))),
      h('p.small.faint', 'Worked out from your own plays in this time frame; nothing leaves your devices.')));
  }
  return out;
}

export function statsView() {
  const page = h('div.scroller.stats');
  const draw = () => {
    if (!TOPS[st.kind]) st.kind = 'music';
    if (!TOPS[st.kind].some(([k]) => k === st.topTab)) st.topTab = TOPS[st.kind][0][0];
    if (!st.from) st.from = ctx.settings.statsFrom || isoDay(Date.now() - 30 * 864e5);
    if (!st.to) st.to = ctx.settings.statsTo || isoDay(Date.now());
    const S = computeStats(ctx.state, ctx.lib, st);
    const K = st.kind;
    const fmt = v => st.metric === 'time' ? Math.round(v) + ' min' : plural(Math.round(v), 'play');
    const devs = Object.entries(ctx.state.devices);

    // music, podcasts and audiobooks each have their own numbers and top lists
    const kinds = h('div.seg.kind-seg', { role: 'tablist', 'aria-label': 'What you listened to' },
      KINDS.map(([k, l]) => h('button' + (K === k ? '.on' : ''), { type: 'button', role: 'tab', 'aria-selected': K === k, onclick: () => { st.kind = k; draw(); } }, l)));
    const controls = h('div.stat-controls',
      h('div.chips', RANGES.map(([k, l]) => h('button.chip' + (st.range === k ? '.on' : ''), { type: 'button', onclick: () => { st.range = k; draw(); } },
        k === 'custom' && st.range === 'custom' ? customLabel(st.from, st.to) : l))),
      // your own time frame: from one day to another (both included)
      st.range === 'custom' ? h('div.inline.custom-range',
        h('label.lbl.inline-lbl', h('span', 'From'), dateIn('from')),
        h('label.lbl.inline-lbl', h('span', 'To'), dateIn('to'))) : null,
      h('div.inline',
        devs.length > 1 ? h('select.field.compact', { 'aria-label': 'Device', onchange: e => { st.device = e.target.value; draw(); } },
          h('option', { value: 'all' }, 'All devices'), devs.map(([id, n]) => h('option', { value: id, selected: st.device === id }, n + (id === ctx.state.self ? ' (this one)' : '')))) : null,
        h('div.seg', { role: 'group', 'aria-label': 'Measure' },
          h('button' + (st.metric === 'plays' ? '.on' : ''), { type: 'button', onclick: () => { st.metric = 'plays'; draw(); } }, 'Plays'),
          h('button' + (st.metric === 'time' ? '.on' : ''), { type: 'button', onclick: () => { st.metric = 'time'; draw(); } }, 'Time'))));

    const T = S.totals;
    page.replaceChildren(h('div.page-head', h('h1.page-title', 'Listening')), kinds, controls);
    if (!T.plays && !T.secs) {
      page.append(h('div.empty-big', h('h2', EMPTY[K][0]), h('p.muted', EMPTY[K][1])));
      if (K === 'music') page.append(moneySection());
      return;
    }
    const since = T.first ? new Date(T.first).toLocaleDateString(undefined, { month: 'long', year: 'numeric' }) : '';
    const sinceTxt = st.range === 'all' && since ? `, since ${since}.` : '.';
    const minutes = h('span.lede-min', ` (${Math.round(T.secs / 60).toLocaleString()} minutes)`);
    page.append(K === 'podcasts' ? h('p.lede', h('strong', fmtHours(T.secs)), minutes, ' of podcasts, ', h('strong', T.plays.toLocaleString()), ' episodes finished',
      h('span.lede-sub', `${plural(T.albums, 'show')}, ${plural(T.songs, 'episode')}` + (T.artists ? `, ${plural(T.artists, 'host')}` : '') + sinceTxt))
      : K === 'books' ? h('p.lede', h('strong', fmtHours(T.secs)), minutes, ' of audiobooks, ', h('strong', plural(T.albums, 'book')),
        h('span.lede-sub', `${plural(T.artists, 'author')}, ${plural(T.plays, 'chapter')} finished` + sinceTxt))
        : h('p.lede', h('strong', fmtHours(T.secs)), minutes, ' of music, ', h('strong', T.plays.toLocaleString()), ' plays',
          h('span.lede-sub', `${plural(T.songs, 'song')} by ${plural(T.artists, 'artist')}` + sinceTxt)));

    // When
    const ph = S.peakHour, pd = S.peakDay;
    page.append(h('section.sect',
      h('h2.sect-title', 'When you listen'),
      h('p.sect-note', ph >= 0 ? `Most active hour: ${hourLabel(ph)}–${hourLabel((ph + 1) % 24)}. Most active day: ${['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'][pd]}.` : ''),
      h('div.two',
        h('figure', h('figcaption', 'Time of day'), columns(S.hours, S.hours.map((_, i) => hourLabel(i)), { tickEvery: 3, fmt, peakLabel: ph >= 0 ? hourLabel(ph) : null, aria: 'Listening by hour of day' })),
        h('figure', h('figcaption', 'Day of the week'), columns(S.weekdays, WEEKDAYS, { fmt, peakLabel: pd >= 0 ? WEEKDAYS[pd] : null, aria: 'Listening by day of week' }))),
      h('figure', h('figcaption', 'Week at a glance'), heatmap(S.heat, fmt))));

    // You and an average listener; what your listening says about you
    page.append(...insightSections(S.insights, K));

    // What
    const tabs = S.tops;
    page.append(h('section.sect',
      h('h2.sect-title', K === 'music' ? 'What you play' : K === 'podcasts' ? 'What you listen to' : 'What you read'),
      h('div.seg.tabs-seg', { role: 'tablist' }, tabs.map(([k, l]) => h('button' + (st.topTab === k ? '.on' : ''), { type: 'button', role: 'tab', onclick: () => { st.topTab = k; draw(); } }, l))),
      topList(S.top[st.topTab], st.topTab, st.metric),
      S.top[st.topTab].length > st.topN ? h('button.btn.ghost.small', { type: 'button', onclick: () => { st.topN = st.topN === 10 ? 50 : 10; draw(); } }, st.topN === 10 ? 'Show top 50' : 'Show top 10') : null));

    // Over time
    const months = S.months.slice(-24);
    if (months.length > 1) {
      const vals = months.map(m => st.metric === 'time' ? m.secs / 60 : m.plays);
      page.append(h('section.sect', h('h2.sect-title', 'Month by month'),
        columns(vals, months.map(m => monthLabel(m.key)), { height: 170, tickEvery: Math.ceil(months.length / 12), fmt, aria: 'Listening per month' })));
    }

    // Habits
    const skipRate = T.plays + T.skips ? Math.round(T.skips / (T.plays + T.skips) * 100) : 0;
    page.append(h('section.sect', h('h2.sect-title', 'Habits'),
      h('dl.facts',
        h('div', h('dt', 'Longest streak'), h('dd', plural(S.streak.longest, 'day'))),
        h('div', h('dt', 'Current streak'), h('dd', plural(S.streak.current, 'day'))),
        K === 'music' ? h('div', h('dt', 'Plays per day'), h('dd', T.perDay.toFixed(1)))
          : h('div', h('dt', 'Per listening day'), h('dd', fmtHours(T.activeDays ? T.secs / T.activeDays : 0))),
        h('div', h('dt', K === 'music' ? 'Days with music' : 'Days listening'), h('dd', T.activeDays.toLocaleString())),
        h('div', h('dt', K === 'music' ? 'Skipped' : 'Left unfinished'), h('dd', skipRate + '% of starts')),
        h('div', h('dt', K === 'music' ? 'Albums touched' : K === 'podcasts' ? 'Shows' : 'Books'), h('dd', T.albums.toLocaleString())))));

    // Money (your own music instead of a streaming plan)
    if (K === 'music') page.append(moneySection());

    // Devices
    if (S.devices.length > 1) {
      page.append(h('section.sect', h('h2.sect-title', 'By device'), topList(S.devices.map(d => ({ ...d, label: d.label + (d.id === ctx.state.self ? ' (this one)' : '') })), 'devices', st.metric)));
    }
  };

  function dateIn(which) {
    const inp = h('input.field.compact', { type: 'date', value: st[which], max: isoDay(Date.now()), 'aria-label': which === 'from' ? 'From' : 'To' });
    inp.addEventListener('change', () => {
      if (!inp.value) return;
      st[which] = inp.value;
      ctx.saveSettings({ statsFrom: st.from, statsTo: st.to }).catch(() => {});
      draw();
    });
    return inp;
  }

  function moneySection() {
    const s = ctx.settings;
    const cur = s.currency || 'GBP';
    const table = SERVICES[cur] || {};
    const svc = table[s.service] || null;
    const price = s.price != null ? s.price : (svc ? svc[1] : 10);
    const name = svc ? svc[0] : 'a streaming service';
    const m = moneySaved(ctx.state, { price, device: st.device, library: ctx.lib });
    const svcSel = h('select.field.compact', { 'aria-label': 'Compare with', onchange: e => { ctx.saveSettings({ service: e.target.value, price: null }).then(draw); } },
      Object.entries(table).map(([k, [n, p]]) => h('option', { value: k, selected: k === s.service }, `${n} (${fmtMoney(p, cur)})`)),
      h('option', { value: 'custom', selected: !svc }, 'Custom price'));
    const priceIn = h('input.field.compact.price', { type: 'number', step: '0.01', min: 0, value: price, 'aria-label': 'Monthly price' });
    priceIn.addEventListener('change', () => ctx.saveSettings({ price: parseFloat(priceIn.value) || 0 }).then(draw));
    const curSel = h('select.field.compact', { 'aria-label': 'Currency', onchange: e => ctx.saveSettings({ currency: e.target.value, price: null }).then(draw) },
      ['GBP', 'USD', 'EUR', 'CAD', 'AUD', 'INR', 'JPY'].map(c => h('option', { value: c, selected: c === cur }, c)));
    return h('section.sect.money',
      h('h2.sect-title', 'What it’s worth'),
      m.months ? h('p.money-line',
        'Listening to your own files instead of paying for ', name, ' has saved you ',
        h('strong.money-amt', fmtMoney(m.saved, cur)), '.',
        h('span.lede-sub', `That’s ${plural(m.months, 'month')} with music at ${fmtMoney(price, cur)} a month, about ${fmtMoney(m.perPlay, cur)} per play. Counting every month since your first play (${new Date(m.since).toLocaleDateString(undefined, { month: 'short', year: 'numeric' })}), it’s ${fmtMoney(m.sinceSaved, cur)}.`))
        : h('p.muted', 'Play some music and this fills in.'),
      h('div.inline.money-controls', h('label.lbl.inline-lbl', h('span', 'Compare with'), svcSel), h('label.lbl.inline-lbl', h('span', 'Price per month'), priceIn), h('label.lbl.inline-lbl', h('span', 'Currency'), curSel)),
      h('p.small.muted', 'Preset prices are single-person plans as of December 2026; change them if yours differ.'));
  }

  draw();
  const off = ctx.state.on(() => draw());
  page.destroy = () => { off(); hideTip(); };
  return page;
}
