// Metadata editor for one or many songs. Every field can be changed; edits are
// stored as MuZiqMD overrides (synced to your other devices), files stay untouched.
import { h, icon, btn, dialog, closeDialog, toast, plural } from './ui.js';
import { ctx } from './ctx.js';
import { EDITABLE, NUMERIC_FIELDS, hash16 } from './library.js';
import { searchArt, downloadTo, MOODS, moodList } from './online.js';
import * as api from './api.js';

const LABELS = {
  title: 'Title', artist: 'Artist', album: 'Album', albumArtist: 'Album artist', genre: 'Genre', year: 'Year',
  track: 'Track', trackTotal: 'of', disc: 'Disc', discTotal: 'of', composer: 'Composer', bpm: 'BPM', mood: 'Mood',
  comment: 'Comment', compilation: 'Part of a compilation',
};

// Value currently shown for a field (after earlier edits).
function current(s, f) {
  const ov = ctx.state.overrides.get(s.key);
  if (ov && f in ov.values) return ov.values[f];
  const t = s.t || {};
  const map = { title: s.title, artist: s.artist, album: s.album, albumArtist: t.albumArtist || '', genre: s.genre, year: s.year || '', track: s.track || '', trackTotal: t.trackTotal || '', disc: s.disc || '', discTotal: t.discTotal || '', composer: s.composer, bpm: s.bpm || '', mood: s.mood, comment: s.comment, compilation: s.compilation };
  return map[f] ?? '';
}

export function editSongs(songs) {
  if (!songs.length) return;
  const many = songs.length > 1;
  const inputs = {};
  const orig = {};
  for (const f of EDITABLE) {
    const vals = [...new Set(songs.map(s => String(current(s, f) ?? '')))];
    orig[f] = vals.length === 1 ? vals[0] : null; // null = mixed
  }
  const field = (f, opts = {}) => {
    let el;
    if (f === 'compilation') {
      el = h('input', { type: 'checkbox', checked: orig[f] === 'true', indeterminate: orig[f] === null });
    } else if (f === 'comment') {
      el = h('textarea.field', { rows: 2, value: orig[f] ?? '', placeholder: orig[f] === null ? 'Different on each song' : '' });
    } else {
      el = h('input.field', {
        value: orig[f] ?? '', placeholder: orig[f] === null ? 'Different on each song' : '',
        type: NUMERIC_FIELDS.has(f) ? 'number' : 'text', min: NUMERIC_FIELDS.has(f) ? 0 : null,
        list: opts.list || null, spellcheck: 'false', autocomplete: 'off',
      });
    }
    inputs[f] = el;
    if (f === 'compilation') return h('label.check-row', el, ' ', LABELS[f]);
    return h('label.lbl', h('span', LABELS[f]), el);
  };
  const datalist = (id, values) => h('datalist', { id }, [...new Set(values)].filter(Boolean).sort().slice(0, 400).map(v => h('option', { value: v })));
  const L = ctx.lib;
  const lists = [
    datalist('dl-artist', L.allSongs.flatMap(s => s.artists)),
    datalist('dl-album', L.allSongs.map(s => s.album)),
    datalist('dl-genre', L.allSongs.flatMap(s => s.genres)),
    datalist('dl-mood', [...moodList(ctx.settings), ...L.allSongs.flatMap(s => s.moods)]),
  ];
  const toggleMood = m => {
    const cur = inputs.mood.value.split(/\s*;\s*/).filter(Boolean);
    const i = cur.indexOf(m);
    if (i >= 0) cur.splice(i, 1); else cur.push(m);
    inputs.mood.value = cur.join('; ');
  };
  const moodChip = m => h('button.chip.small', { type: 'button', onclick: () => toggleMood(m) }, m);
  // built-in moods, your own, and "+ New mood" (it's added to your list for next time)
  const moodChips = h('div.mood-chips', moodList(ctx.settings).map(moodChip));
  // "+ New mood" turns into a little box: type a name, Enter adds it (and keeps it for next time)
  const newMood = h('button.chip.small.add', { type: 'button', onclick: () => {
    const box = h('input.field.mood-new', { type: 'text', placeholder: 'New mood', 'aria-label': 'New mood' });
    const done = async () => {
      const name = box.value.trim();
      box.replaceWith(newMood);
      if (!name) return;
      const mine = ctx.settings.customMoods || [];
      if (![...MOODS, ...mine].some(x => x.toLowerCase() === name.toLowerCase())) {
        await ctx.saveSettings({ customMoods: mine.concat(name) });
        newMood.before(moodChip(name));
      }
      toggleMood(name);
    };
    box.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); done(); } else if (e.key === 'Escape') { e.stopPropagation(); box.replaceWith(newMood); } });
    box.addEventListener('blur', done);
    newMood.replaceWith(box);
    box.focus();
  } }, '+ New mood');
  moodChips.append(newMood);

  // Cover art
  const s0 = songs[0];
  const artBox = h('div.edit-art');
  let artChoice; // undefined = unchanged, null = reset, string = cache path
  const drawArt = (url) => {
    artBox.replaceChildren(url ? h('img', { src: url, alt: '' }) : h('span.blank', icon('note')));
  };
  drawArt(api.artUrl(s0));
  const findArt = async () => {
    const res = h('div.art-results', h('p.muted.pulse', 'Searching…'));
    const back = () => { closeDialog(); editSongs(songs); };
    dialog('Choose cover art', res, [h('button.btn.ghost', { onclick: back }, 'Back')]);
    let hits = [];
    try { hits = await searchArt(s0.albumArtist === 'Various artists' ? '' : s0.albumArtist, s0.album); }
    catch (e) { res.replaceChildren(h('p.error', 'Couldn’t search: ' + e.message)); return; }
    res.replaceChildren();
    if (!hits.length) res.append(h('p.muted', 'No covers found for this album.'));
    for (const hit of hits.slice(0, 12)) {
      res.append(h('button.art-pick', {
        type: 'button', title: `${hit.album} (${hit.artist}, ${hit.source})`,
        onclick: async () => {
          const name = 'art/u' + hash16(hit.url).slice(1) + '.jpg';
          try { await downloadTo(hit.url, name); } catch (e) { toast('Download failed: ' + e.message, { kind: 'warn' }); return; }
          for (const s of songs) await ctx.state.editMeta(s.key, { art: name });
          closeDialog(); toast('Cover saved'); ctx.lib.rehydrate();
        },
      }, h('img', { src: hit.thumb, alt: '', loading: 'lazy' }), h('span.small', hit.album), h('span.small.muted', hit.source)));
    }
  };

  const body = h('div.editor',
    h('div.edit-top', artBox, h('div.edit-art-actions',
      h('div.small.muted', many ? plural(songs.length, 'song') + ' selected' : s0.file),
      h('button.btn.ghost.small', { type: 'button', onclick: findArt }, icon('search'), h('span', 'Find cover online')),
      h('button.btn.ghost.small', { type: 'button', onclick: () => { artChoice = null; drawArt(null); } }, h('span', 'Use the file’s cover')))),
    h('div.edit-grid',
      many ? null : field('title'),
      field('artist', { list: 'dl-artist' }), field('album', { list: 'dl-album' }), field('albumArtist', { list: 'dl-artist' }),
      field('genre', { list: 'dl-genre' }), field('year'),
      h('div.pair', field('track'), field('trackTotal')), h('div.pair', field('disc'), field('discTotal')),
      field('composer'), field('bpm'),
      h('div.span2', field('mood', { list: 'dl-mood' }), moodChips),
      h('div.span2', field('comment')),
      h('div.span2', field('compilation'))),
    lists,
    h('p.small.muted', 'Separate several artists, genres or moods with “;”. Changes are kept by MuZiqMD and synced to your other devices; your music files aren’t modified.'));

  const save = async () => {
    const changed = {};
    for (const f of EDITABLE) {
      const el = inputs[f];
      if (!el) continue;
      if (f === 'compilation') { if (!el.indeterminate && String(el.checked) !== orig[f]) changed[f] = el.checked; continue; }
      const v = el.value.trim();
      if (orig[f] === null && v === '') continue; // mixed and left empty: keep each song's value
      if (v === String(orig[f] ?? '')) continue;
      changed[f] = NUMERIC_FIELDS.has(f) ? (v === '' ? '' : +v) : v;
    }
    if (artChoice === null) changed.art = null;
    if (!Object.keys(changed).length) { closeDialog(); return; }
    for (const s of songs) await ctx.state.editMeta(s.key, changed);
    closeDialog();
    ctx.lib.rehydrate();
    toast(many ? `Updated ${plural(songs.length, 'song')}` : 'Saved');
  };
  const reset = async () => {
    const all = Object.fromEntries([...EDITABLE, 'art'].map(f => [f, null]));
    for (const s of songs) await ctx.state.editMeta(s.key, all);
    closeDialog(); ctx.lib.rehydrate();
    toast('Back to the file’s own tags');
  };
  dialog(many ? 'Edit ' + plural(songs.length, 'song') : 'Edit info', body, [
    songs.some(s => s.edited || s.artOverride) ? h('button.btn.ghost', { type: 'button', onclick: reset }, 'Undo all edits') : null,
    h('span.grow1'),
    h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Cancel'),
    h('button.btn', { type: 'button', onclick: save }, 'Save'),
  ]).classList.add('wide');
}
