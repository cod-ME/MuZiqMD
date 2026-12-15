// Sleep timer, equaliser and shuffle-profile UI.
import { h, icon, btn, menu, dialog, closeDialog, toast, prompt, confirmBox } from './ui.js';
import { ctx } from './ctx.js';
import { EQ_FREQS, EQ_PRESETS } from './engine.js';
import { ATTRS, WEIGHTS, DEFAULT_CFG, normalizeCfg, allProfiles, findProfile } from './smartshuffle.js';

// ---------- sleep timer ----------
export function sleepMenu(anchor) {
  const p = ctx.player;
  const set = (mode, min) => { p.setSleep(mode, min); toast(mode ? sleepLabel() : 'Sleep timer off'); };
  const items = [
    { heading: 'Stop playing' },
    ...[5, 10, 15, 30, 45, 60, 90].map(m => ({ label: m < 60 ? `In ${m} minutes` : m === 60 ? 'In 1 hour' : 'In 1½ hours', onClick: () => set('time', m) })),
    { label: 'After this song', onClick: () => set('track') },
    { label: 'At the end of the queue', onClick: () => set('queue') },
    { label: 'Custom…', onClick: async () => { const v = await prompt('Sleep timer', 'Minutes', '20', 'Start'); if (v && +v > 0) set('time', +v); } },
  ];
  if (p.sleep) items.push('-', { label: 'Turn off sleep timer', icon: 'close', onClick: () => set(null) });
  menu(items, anchor);
}
export function sleepLabel() {
  const sl = ctx.player.sleep;
  if (!sl) return '';
  if (sl.mode === 'track') return 'Stopping after this song';
  if (sl.mode === 'queue') return 'Stopping at the end of the queue';
  const m = Math.max(0, Math.ceil((sl.at - Date.now()) / 60000));
  return `Stopping in ${m} min`;
}

// ---------- equaliser ----------
export function eqDialog() {
  const S = ctx.settings;
  const eq = { on: false, preset: 'Flat', preamp: 0, gains: EQ_PRESETS.Flat.slice(), ...(S.eq || {}) };
  eq.gains = (eq.gains || []).slice(0, 10);
  while (eq.gains.length < 10) eq.gains.push(0);
  const apply = () => { ctx.saveSettings({ eq: { ...eq, gains: eq.gains.slice() } }); ctx.player.applyAudioSettings(); };
  let t;
  const applySoon = () => { clearTimeout(t); t = setTimeout(apply, 80); };
  const onSw = h('input.switch', { type: 'checkbox', checked: eq.on, 'aria-label': 'Equaliser on', onchange: e => { eq.on = e.target.checked; body.classList.toggle('off', !eq.on); apply(); } });
  const presetSel = h('select.field.compact', { 'aria-label': 'Preset', onchange: e => {
    const g = EQ_PRESETS[e.target.value]; if (!g) return;
    eq.preset = e.target.value; eq.gains = g.slice(); eq.on = true; onSw.checked = true; body.classList.remove('off');
    sliders.forEach((s, i) => { s.value = eq.gains[i]; s.dispatchEvent(new Event('paint')); }); apply();
  } }, Object.keys(EQ_PRESETS).map(n => h('option', { value: n, selected: n === eq.preset }, n)), h('option', { value: 'Custom', selected: eq.preset === 'Custom' }, 'Custom'));
  const label = f => f >= 1000 ? (f / 1000) + 'k' : String(f);
  const sliders = EQ_FREQS.map((f, i) => {
    const s = h('input.vslider', { type: 'range', min: -12, max: 12, step: 0.5, value: eq.gains[i], 'aria-label': label(f) + ' Hz', orient: 'vertical' });
    const val = h('span.eq-val');
    const paint = () => { val.textContent = (s.value > 0 ? '+' : '') + (+s.value).toFixed(s.value % 1 ? 1 : 0); };
    s.addEventListener('paint', paint);
    s.addEventListener('input', () => { eq.gains[i] = +s.value; eq.preset = 'Custom'; presetSel.value = 'Custom'; paint(); applySoon(); });
    paint();
    s._wrap = h('div.eq-band', val, s, h('span.eq-f', label(f)));
    return s;
  });
  const pre = h('input', { type: 'range', min: -12, max: 6, step: 0.5, value: eq.preamp, 'aria-label': 'Preamp' });
  const preVal = h('span.small.muted', (eq.preamp > 0 ? '+' : '') + eq.preamp + ' dB');
  pre.addEventListener('input', () => { eq.preamp = +pre.value; preVal.textContent = (eq.preamp > 0 ? '+' : '') + eq.preamp + ' dB'; applySoon(); });
  const body = h('div.eqd' + (eq.on ? '' : '.off'),
    h('div.eq-top', h('label.switch-row.flat', h('span', 'Equaliser'), onSw), presetSel),
    h('div.eq-bands', sliders.map(s => s._wrap)),
    h('label.lbl.inline-lbl', h('span', 'Preamp'), pre, preVal),
    h('p.small.muted', ctx.info.platform === 'android'
      ? 'On Android the bands are mapped onto your phone’s built-in equaliser (usually 5 bands), so neighbouring sliders blend.'
      : 'Boosting several bands can clip; lower the preamp if it sounds harsh.'));
  dialog('Equaliser', body, [h('button.btn.ghost', { type: 'button', onclick: () => { eq.gains = EQ_PRESETS.Flat.slice(); eq.preamp = 0; eq.preset = 'Flat'; presetSel.value = 'Flat'; pre.value = 0; pre.dispatchEvent(new Event('input')); sliders.forEach(s => { s.value = 0; s.dispatchEvent(new Event('paint')); }); apply(); } }, 'Reset'), h('button.btn', { type: 'button', onclick: closeDialog }, 'Done')]);
}

// ---------- shuffle profiles ----------
export function shuffleMenu(anchor) {
  const p = ctx.player;
  const cur = ctx.settings.shuffleProfile || 'true';
  menu([
    { heading: 'Shuffle style' },
    ...allProfiles(ctx.state).map(pr => ({
      label: pr.name, checked: pr.id === cur,
      onClick: async () => { await ctx.saveSettings({ shuffleProfile: pr.id }); if (p.shuffle) p.reshuffle(); else p.setShuffle(true); toast('Shuffle: ' + pr.name); },
    })),
    '-',
    { label: 'Make your own…', icon: 'tune', onClick: () => editProfile(null) },
    { label: 'Edit shuffle styles…', icon: 'edit', onClick: () => ctx.go('#/settings/shuffle') },
  ], anchor);
}

function slider(label, left, right, value, onInput, min = -100, max = 100) {
  const s = h('input', { type: 'range', min, max, step: 5, value, 'aria-label': label });
  s.addEventListener('input', () => onInput(+s.value));
  return h('div.sh-slider', h('div.sh-label', h('span', label)), h('div.sh-track', h('span.small.muted', left), s, h('span.small.muted', right)));
}

export function editProfile(existing) {
  const base = existing ? findProfile(ctx.state, existing) : { name: '', cfg: normalizeCfg(DEFAULT_CFG) };
  const cfg = JSON.parse(JSON.stringify(normalizeCfg(base.cfg || DEFAULT_CFG)));
  const name = h('input.field', { value: base.builtin ? base.name + ' (my version)' : base.name, placeholder: 'e.g. Sunday morning', 'aria-label': 'Name' });
  const num = (label, val, on, max = 50) => { const i = h('input.field.compact', { type: 'number', min: 0, max, value: val, 'aria-label': label }); i.addEventListener('input', () => on(+i.value || 0)); return h('label.lbl.inline-lbl', h('span', label), i); };
  const body = h('div.sh-edit',
    h('label.lbl', h('span', 'Name'), name),
    h('h3.sub-title', 'Spacing'),
    h('p.small.muted', 'Slide right to spread songs that share this apart, left to keep them together.'),
    ATTRS.map(([a, l]) => slider(l, 'Together', 'Apart', cfg.spread[a], v => { cfg.spread[a] = v; })),
    h('div.inline.gap', num('At least this many songs between the same artist', cfg.artistGap, v => { cfg.artistGap = v; }), num('…and the same album', cfg.albumGap, v => { cfg.albumGap = v; })),
    slider('Smooth tempo changes (needs BPM)', 'Off', 'Strong', cfg.tempoFlow, v => { cfg.tempoFlow = v; }, 0, 100),
    h('label.check-row', h('input', { type: 'checkbox', checked: cfg.albumMode, onchange: e => { cfg.albumMode = e.target.checked; } }), ' Shuffle whole albums (songs in an album stay in order)'),
    h('h3.sub-title', 'Which songs to favour'),
    WEIGHTS.map(([k, l, left, right]) => slider(l, left, right, cfg.weights[k], v => { cfg.weights[k] = v; }, k === 'skips' ? 0 : -100, 100)),
    h('h3.sub-title', 'Rules'),
    h('div.form-grid',
      num('Leave out songs played in the last … hours (0 = off)', cfg.exclude.playedWithinHours, v => { cfg.exclude.playedWithinHours = v; }, 24 * 60),
      num('Leave out songs rated below … stars (0 = off)', cfg.exclude.minRating, v => { cfg.exclude.minRating = v; }, 5),
      num('Leave out songs skipped more than … times (0 = off)', cfg.exclude.maxSkips, v => { cfg.exclude.maxSkips = v; }, 999),
      num('Stop after … songs (0 = play everything)', cfg.limit, v => { cfg.limit = v; }, 100000),
      h('label.lbl.inline-lbl', h('span', 'Start with'), h('select.field.compact', { onchange: e => { cfg.start = e.target.value; } },
        [['any', 'Anything'], ['fav', 'A favourite'], ['unplayed', 'Something never played']].map(([v, l]) => h('option', { value: v, selected: cfg.start === v }, l))))));
  const save = async () => {
    const n = name.value.trim() || 'My shuffle';
    const id = existing && !base.builtin ? existing : undefined;
    const e = await ctx.state.saveShuffleProfile({ id, name: n, cfg });
    await ctx.saveSettings({ shuffleProfile: e.id });
    closeDialog();
    toast('Saved shuffle style “' + n + '”');
    if (ctx.player.shuffle) ctx.player.reshuffle();
    if (location.hash.startsWith('#/settings')) ctx.render();
  };
  dialog(existing && !base.builtin ? 'Edit shuffle style' : 'New shuffle style', body, [
    existing && !base.builtin ? h('button.btn.ghost.danger-text', { type: 'button', onclick: async () => {
      if (!await confirmBox('Delete this shuffle style?', 'It’s removed on all your synced devices.')) return;
      await ctx.state.saveShuffleProfile({ id: existing, name: base.name, cfg, del: true });
      if (ctx.settings.shuffleProfile === existing) await ctx.saveSettings({ shuffleProfile: 'true' });
      ctx.render();
    } }, 'Delete') : null,
    h('span.grow1'),
    h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Cancel'),
    h('button.btn', { type: 'button', onclick: save }, 'Save and use'),
  ]).classList.add('wide');
}
