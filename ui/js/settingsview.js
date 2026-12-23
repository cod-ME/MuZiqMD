// Settings: library folders, sync, lyrics, appearance, about.
import { h, icon, btn, dialog, closeDialog, toast, prompt, confirmBox, plural, ago, menu } from './ui.js';
import { linkStatus, refreshLinks } from './devices.js';
import { ctx } from './ctx.js';
import * as api from './api.js';
import { MOODS } from './online.js';
import { PROVIDERS, DEFAULT_ORDER } from './lyrics.js';
import { discover } from './sync.js';
import { SERVICES } from './stats.js';
import { fmtMoney } from './ui.js';
import { THEMES, ACCENTS, applyTheme, accentColor } from './theme.js';
import { allProfiles } from './smartshuffle.js';
import { editProfile, eqDialog } from './audioui.js';
import { runAutoFetch } from './autofetch.js';
import { logoImg } from './logo.js';

// ---------- folder browser ----------
export function pickFolder(title = 'Add a music folder', note = 'Everything inside, including subfolders, is added.') {
  return new Promise(resolve => {
    const list = h('div.fb-list');
    const pathEl = h('div.fb-path');
    const useBtn = h('button.btn', { type: 'button', disabled: true }, 'Use this folder');
    let current = null;
    async function open(path) {
      list.replaceChildren(h('p.muted', 'Loading…'));
      let res;
      try { res = await api.get('/api/ls', path ? { path } : {}); }
      catch (e) { list.replaceChildren(h('p.error', e.status === 403 ? 'MuZiqMD isn’t allowed to open this folder.' : 'Couldn’t open this folder.')); return; }
      list.replaceChildren();
      if (res.places) {
        current = null; useBtn.disabled = true;
        pathEl.textContent = 'Choose where your music is';
        if (res.needsPermission) list.append(h('p.error', 'MuZiqMD needs permission to read your music. Allow it when Android asks, then try again.'));
        for (const p of res.places) list.append(h('button.fb-row', { type: 'button', onclick: () => open(p.path) }, icon(p.icon || 'folder'), h('span', p.name), h('span.muted.small', p.path)));
        return;
      }
      current = res.path; useBtn.disabled = false;
      pathEl.replaceChildren(h('code', res.path), h('span.muted.small', res.audio ? ' ' + plural(res.audio, 'audio file') + ' directly in here' : ''));
      list.append(h('button.fb-row.up', { type: 'button', onclick: () => open(res.parent || '') }, icon('back'), h('span', res.parent ? 'Up one level' : 'All locations')));
      if (!res.dirs.length) list.append(h('p.muted.pad', 'No folders inside.'));
      for (const d of res.dirs) list.append(h('button.fb-row', { type: 'button', onclick: () => open(res.path.replace(/\/$/, '') + '/' + d) }, icon('folder'), h('span', d)));
    }
    useBtn.onclick = () => { closeDialog(); resolve(current); };
    dialog(title, h('div.fb', pathEl, list), [
      h('p.small.muted.grow1', note),
      h('button.btn.ghost', { type: 'button', onclick: () => { closeDialog(); resolve(null); } }, 'Cancel'), useBtn]);
    open('');
  });
}

export async function addFolder() {
  const path = await pickFolder();
  if (!path) return;
  const roots = ctx.settings.roots.slice();
  if (roots.some(r => path === r || path.startsWith(r + '/'))) { toast('That folder is already in your library'); return; }
  const merged = roots.filter(r => !r.startsWith(path + '/')).concat(path);
  await ctx.saveSettings({ roots: merged });
  ctx.scan();
}

// ---------- page ----------
export function settingsView(anchor = '') {
  const page = h('div.scroller.settings');
  const S = ctx.settings;
  const section = (id, title, ...kids) => h('section.sect', { id: 'set-' + id, 'aria-label': title }, ...kids);
  const toggle = (label, key, note, onChange, dflt = false) => h('label.switch-row',
    h('span', h('span', label), note ? h('span.small.muted.block', note) : null),
    h('input.switch', { type: 'checkbox', checked: S[key] === undefined ? dflt : !!S[key], onchange: async e => { await ctx.saveSettings({ [key]: e.target.checked }); onChange && onChange(e.target.checked); } }));
  const SECTIONS = [['library', 'Library'], ['look', 'Look'], ['playback', 'Playback'], ['shuffle', 'Shuffle'], ['online', 'Online'], ['sync', 'Sync'], ['plugins', 'Plugins'], ['money', 'Money saved'], ['about', 'About']];
  // One part of the settings at a time, picked with the row of tabs (it used to be one long page);
  // the part you were on last opens next time.
  const known = id => SECTIONS.some(([k]) => k === id);
  let tab = known(anchor) ? anchor : known(S.settingsTab) ? S.settingsTab : 'library';
  const open = id => {
    if (id === tab) return;
    tab = id;
    history.replaceState(null, '', '#/settings/' + id);
    ctx.saveSettings({ settingsTab: id }).catch(() => {});
    draw().then(() => { page.scrollTop = 0; });
  };

  const draw = async () => {
    const info = ctx.info;
    const android = info.platform === 'android';
    page.replaceChildren(h('div.page-head', h('h1.page-title', 'Settings')),
      h('nav.chips.set-nav', { role: 'tablist' }, SECTIONS.map(([id, l]) => h('a.chip' + (id === tab ? '.on' : ''), {
        href: '#/settings/' + id, role: 'tab', 'aria-selected': String(id === tab),
        onclick: e => { e.preventDefault(); open(id); } }, l))));
    // the chosen tab in view (on a phone the row scrolls sideways)
    requestAnimationFrame(() => { const on = page.querySelector('.set-nav .on'); if (on) on.scrollIntoView({ inline: 'center', block: 'nearest' }); });

    if (tab === 'library') {
      // ---- Library
      const folders = h('div.rows');
      const podRoots = S.podcastRoots || [], bookRoots = S.audiobookRoots || [];
      for (const r of S.roots) {
        const n = ctx.lib.allSongs.filter(s => s.r === r).length;
        const kind = podRoots.includes(r) ? 'podcasts' : bookRoots.includes(r) ? 'books' : 'music';
        const setKind = async k => {
          const pr = podRoots.filter(x => x !== r).concat(k === 'podcasts' ? [r] : []);
          const br = bookRoots.filter(x => x !== r).concat(k === 'books' ? [r] : []);
          await ctx.saveSettings({ podcastRoots: pr, audiobookRoots: br });
          ctx.lib.opts.podcastRoots = pr; ctx.lib.opts.audiobookRoots = br; ctx.lib.rehydrate(); draw();
        };
        folders.append(h('div.set-row', icon(kind === 'podcasts' ? 'podcast' : kind === 'books' ? 'book' : 'folder'),
          h('div.stext', h('div.stitle', r), h('div.ssub', plural(n, 'file') + (kind === 'podcasts' ? ', podcasts' : kind === 'books' ? ', audiobooks' : ''))),
          h('button.btn.ghost.small', { type: 'button', title: 'Podcast and audiobook folders keep their files out of your music, remember where you stopped, and allow playback speed',
            onclick: e => menu([{ label: 'Music', checked: kind === 'music', onClick: () => setKind('music') },
              { label: 'Podcasts', icon: 'podcast', checked: kind === 'podcasts', onClick: () => setKind('podcasts') },
              { label: 'Audiobooks', icon: 'book', checked: kind === 'books', onClick: () => setKind('books') }], e.currentTarget) },
            kind === 'music' ? 'Music' : kind === 'podcasts' ? 'Podcasts' : 'Audiobooks', icon('chevronDown')),
          btn('trash', 'Remove folder', async () => {
            if (!await confirmBox('Remove this folder?', 'Its songs leave the library. Files on disk aren’t touched, and play history is kept.', 'Remove')) return;
            await ctx.saveSettings({ roots: S.roots.filter(x => x !== r), podcastRoots: podRoots.filter(x => x !== r), audiobookRoots: bookRoots.filter(x => x !== r) });
            await ctx.scan(); draw();
          })));
      }
      if (!S.roots.length) folders.append(h('p.muted', 'No folders yet.'));
      page.append(section('library', 'Music library',
        android && !info.hasAudioPermission ? h('p.error', 'MuZiqMD needs permission to read your music. Reopen the app and choose Allow, or grant “Music and audio” in Android Settings → Apps → MuZiqMD.') : null,
        folders,
        h('div.inline.gap',
          h('button.btn', { type: 'button', onclick: addFolder }, icon('plus'), h('span', 'Add folder')),
          h('button.btn.ghost', { type: 'button', onclick: () => ctx.scan() }, icon('refresh'), h('span', 'Rescan')),
          h('button.btn.ghost', { type: 'button', onclick: () => ctx.scan({ full: true }) }, h('span', 'Re-read all tags'))),
        android && info.canAskAllFiles && !info.allFiles ? h('div.set-row', icon('info'),
          h('div.stext', h('div.stitle', 'Full file access is off'), h('div.ssub', 'Music plays fine without it. Allow it so MuZiqMD can also read .lrc lyrics files and cover images in your music folders.')),
          h('button.btn.small', { type: 'button', onclick: () => api.post('/api/allfiles', {}) }, 'Allow')) : null,
        toggle('Look for new music when MuZiqMD starts', 'scanOnStart'),
        toggle('Fill in missing artist and album from folder names', 'guessFromFolders', 'For untagged files in Artist/Album/ folders.', v => { ctx.lib.opts.guess = v; ctx.lib.rehydrate(); }),
        toggle('Play the sound of video files too', 'videoFiles', 'mkv, mp4, avi, mov, webm… found in your music folders.', v => { ctx.lib.opts.video = v; ctx.scan(); }, true),
        h('h3.sub-title', 'Listen to the music (tempo, key, melody)'),
        h('p.small.muted', 'Works out each song’s BPM, musical key and melody from the audio itself, for SmartDJ’s tempo and melody stations. Songs with a BPM tag keep it. Results also sync to your computer (and from it, if you analyse there).'),
        h('div.inline.gap',
          h('button.btn', { type: 'button', onclick: () => import('./analysis.js').then(m => m.analyseLibrary()) }, icon('speed'), h('span', 'Analyse songs (scan BPM and key)')),
          h('button.btn.ghost', { type: 'button', onclick: () => import('./analysis.js').then(m => m.buildLyricsIndex(true)) }, icon('lyrics'), h('span', 'Index lyrics for SmartDJ'))),
        h('h3.sub-title', 'Moods'),
        h('p.small.muted', 'Your own moods are offered next to the built-in ones when you edit a song.'),
        moodsEditor()));
    }

    if (tab === 'look') {
      // ---- Appearance
      const theme = THEMES[S.theme] ? S.theme : 'dark';
      const accent = accentColor(S);
      const custom = h('input', { type: 'color', value: S.customAccent || '#ff4fa3', 'aria-label': 'Custom accent colour', class: 'color-input' });
      custom.addEventListener('input', () => { S.customAccent = custom.value; S.accent = 'custom'; applyTheme(S); });
      custom.addEventListener('change', async () => { await ctx.saveSettings({ customAccent: custom.value, accent: 'custom' }); draw(); });
      page.append(section('look', 'Appearance',
        h('div.themes', Object.entries(THEMES).map(([k, t]) => h('button.theme-card' + (theme === k ? '.on' : ''), {
          type: 'button', 'aria-pressed': String(theme === k), style: { '--tb': t.bg, '--tf': k === 'light' || t.light ? '#1c1624' : '#f3f0f7' },
          onclick: async () => { await ctx.saveSettings(t.accent ? { theme: k, accent: 'custom', customAccent: t.accent } : { theme: k }); applyTheme(S); draw(); },
        }, h('span.theme-swatch', logoImg(accent, { tile: t.bg })), h('span', t.label)))),
        h('h3.sub-title', 'Accent colour'),
        h('div.swatches',
          Object.entries(ACCENTS).map(([k, [n, c]]) => h('button.swatch' + (S.accent === k ? '.on' : ''), {
            type: 'button', title: n, 'aria-label': n + ' accent', style: { '--c': c },
            onclick: async () => { await ctx.saveSettings({ accent: k }); applyTheme(S); draw(); },
          })),
          h('label.swatch.custom' + (S.accent === 'custom' ? '.on' : ''), { title: 'Custom colour', style: { '--c': S.customAccent || '#888' } }, custom, h('span.custom-label', 'Custom'))),
        h('p.small.muted', 'The willow’s leaves in the logo, highlights and charts follow the accent. Pitch black turns pixels fully off on OLED screens.'),
        h('h3.sub-title', 'Lists, visualiser and layout'),
        toggle('Small album covers in song lists', 'thumbs', null, () => ctx.render(), true),
        toggle('Lists follow the song that’s playing', 'followPlaying', null, null, true),
        toggle('Visualiser — a strip on top of the player, and on Now playing (double-tap it for full screen)', 'visualizer',
          android ? 'Android asks for the microphone permission for this (its rule for any visualiser); nothing is recorded.' : null,
          v => { if (v && android) api.post('/api/vizperm', {}).catch(() => {}); ctx.render(); }, true),
        toggle('Show the whole song’s waveform in the seek bar', 'waveformSeek', null, () => ctx.player.emit('track'), true),
        toggle('Lyrics beside the page on wide screens (tablets)', 'lyricsPanel', 'It steps aside on Now playing and on narrower screens; full-screen lyrics are always a tap away.', null, true),
        h('p.small.muted', 'Drag the lines between the sidebar, the page and the lyrics to resize them, all the way across if you like; one squeezed too small hides (a small tab on the edge brings it back). Double-tap a line to reset. The player keeps its size — drag it up for Now playing. Hold a sidebar item or a tab to move or hide it.'),
        h('label.lbl', 'A section dragged this far fills the screen',
          h('select.field', { onchange: async e => { await ctx.saveSettings({ fillAt: +e.target.value }); } },
            [60, 70, 75, 80, 85, 90, 95, 100].map(v => h('option', { value: v, selected: (+S.fillAt || 85) === v }, v === 100 ? 'Never' : 'Past ' + v + '% of the screen')))),
        h('div.inline.gap.wrap',
          h('button.btn.ghost', { type: 'button', onclick: () => import('./app.js').then(m => m.arrangeDialog()) }, icon('arrange'), h('span', 'Arrange sidebar…')),
          h('button.btn.ghost', { type: 'button', onclick: () => import('./app.js').then(m => m.arrangeTabs()) }, icon('arrange'), h('span', 'Arrange tabs…')),
          h('button.btn.ghost', { type: 'button', onclick: () => import('./layout.js').then(m => m.layout.reset()) }, h('span', 'Reset layout')))));
    }

    if (tab === 'playback') {
      // ---- Playback
      const cf = +S.crossfade || 0;
      const cfOut = h('span.small.muted', cf ? cf + ' s' : 'Off (gapless)');
      const cfIn = h('input', { type: 'range', min: 0, max: 12, step: 1, value: cf, 'aria-label': 'Crossfade seconds' });
      cfIn.addEventListener('input', () => { cfOut.textContent = +cfIn.value ? cfIn.value + ' s' : 'Off (gapless)'; });
      cfIn.addEventListener('change', async () => { await ctx.saveSettings({ crossfade: +cfIn.value }); ctx.player.applyAudioSettings(); });
      page.append(section('playback', 'Playback',
        h('p.muted', 'With crossfade off, songs follow each other with no gap at all: the next song starts on the exact sample the last one ends, so live albums and mixes play through seamlessly.'),
        h('label.lbl.inline-lbl.cf', h('span', 'Crossfade'), cfIn, cfOut),
        toggle('Keep albums gapless', 'smartCrossfade', 'Don’t crossfade between consecutive tracks of the same album.', () => ctx.player.applyAudioSettings(), true),
        android ? null : toggle('Quick fade when you skip', 'skipFade', 'Avoids a click when changing songs by hand.', () => ctx.player.applyAudioSettings(), true),
        h('div.inline.gap', h('button.btn.ghost', { type: 'button', onclick: eqDialog }, icon('eq'), h('span', 'Equaliser' + (S.eq && S.eq.on ? ' (on: ' + (S.eq.preset || 'Custom') + ')' : '')))),
        h('h3.sub-title', 'Automatic volume'),
        toggle('Lower the music while other apps make sound', 'autoDuck', android ? 'Games, videos, navigation, calls and ringtones. (Android always lowers or pauses for calls and alarms.)' : 'Games, videos in the browser, calls and notifications.',
          () => sendDuck()),
        toggle('…and while another app records (a call, a voice message)', 'duckMic', null, () => sendDuck(), true),
        android ? voiceToggle(() => draw()) : null,
        android && S.duckVoice ? voiceThreshold() : null,
        duckSlider(),
        h('h3.sub-title', 'Podcasts and audiobooks'),
        toggle('Podcasts: resume where you left off', 'resumePodcasts', null, null, true),
        toggle('Audiobooks: resume where you left off', 'resumeBooks', null, null, true),
        android ? downloadDirRow(draw) : null,
        seekStepRow()));
    }

    if (tab === 'shuffle') {
      // ---- Shuffle
      const cur = S.shuffleProfile || 'true';
      page.append(section('shuffle', 'Shuffle',
        h('p.muted', 'Pick how the shuffle button orders songs. Make your own style to decide how often artists, albums, genres, moods and decades repeat, what’s favoured and what’s left out.'),
        h('div.rows', allProfiles(ctx.state).map(pr => h('div.set-row.profile' + (pr.id === cur ? '.on' : ''),
          h('input', { type: 'radio', name: 'shp', checked: pr.id === cur, 'aria-label': pr.name, onchange: async () => { await ctx.saveSettings({ shuffleProfile: pr.id }); if (ctx.player.shuffle) ctx.player.reshuffle(); draw(); } }),
          h('div.stext', h('div.stitle', pr.name), h('div.ssub', pr.note || describe(pr.cfg))),
          pr.builtin ? (pr.cfg ? btn('tune', 'Make a copy to adjust', () => editProfile(pr.id)) : null) : btn('edit', 'Edit', () => editProfile(pr.id))))),
        h('div.inline.gap', h('button.btn', { type: 'button', onclick: () => editProfile(null) }, icon('plus'), h('span', 'New shuffle style')))));
    }

    if (tab === 'online') {
      // ---- Online
      const order = (S.lyricsOrder || DEFAULT_ORDER).filter(k => PROVIDERS[k]);
      for (const k of DEFAULT_ORDER) if (!order.includes(k)) order.push(k);
      const lyrList = h('ol.prov');
      order.forEach((k, i) => {
        const on = !(S.lyricsOff || []).includes(k);
        lyrList.append(h('li.set-row',
          h('input', { type: 'checkbox', checked: on, 'aria-label': 'Use ' + PROVIDERS[k], onchange: async e => {
            const off = new Set(S.lyricsOff || []); e.target.checked ? off.delete(k) : off.add(k);
            await ctx.saveSettings({ lyricsOff: [...off] });
          } }),
          h('span.stext', PROVIDERS[k]),
          btn('back', 'Move up', async () => { if (i === 0) return; const o = order.slice(); [o[i - 1], o[i]] = [o[i], o[i - 1]]; await ctx.saveSettings({ lyricsOrder: o }); draw(); }, 'rot90'),
          btn('down', 'Move down', async () => { if (i === order.length - 1) return; const o = order.slice(); [o[i + 1], o[i]] = [o[i], o[i + 1]]; await ctx.saveSettings({ lyricsOrder: o }); draw(); })));
      });
      const keyField = (key, label, note) => {
        const f = h('input.field', { value: S[key] || '', placeholder: 'API key', 'aria-label': label, spellcheck: 'false' });
        f.addEventListener('change', () => ctx.saveSettings({ [key]: f.value.trim() }));
        return h('label.lbl', h('span', label), f, h('span.small.muted', note));
      };
      page.append(section('online', 'Downloads & lyrics',
        toggle('Download missing album covers', 'autoArt', 'From the iTunes and Deezer catalogues, for albums with no picture in the files or folder.', null, true),
        toggle('Download lyrics in the background', 'autoLyrics', 'From LRCLIB, ready before you open the lyrics.', null, true),
        toggle('Find moods online', 'autoMoods', 'From MusicBrainz tags (and Last.fm, if you add a key below). You can change any mood in Edit info.', null, true),
        toggle('SmartDJ can look up related artists', 'onlineDj', 'Uses Deezer to know which artists sound alike.', null, true),
        android ? toggle('Only on Wi-Fi', 'wifiOnly', 'Background downloads wait until you’re not on mobile data.', null, true) : null,
        h('div.inline.gap', h('button.btn.ghost', { type: 'button', onclick: () => { runAutoFetch(t => ctx.setStatus(t, !!t)); toast('Looking for missing covers, lyrics and moods…'); } }, icon('download'), h('span', 'Fetch missing now'))),
        h('h3.sub-title', 'Lyrics sources'),
        h('p.muted', 'Tried in this order; the first match wins. Lyrics found online are saved, so each song is only looked up once.'),
        lyrList,
        keyField('musixmatchKey', 'Musixmatch API key', 'From developer.musixmatch.com. The free plan returns about 30% of each song’s lyrics.'),
        keyField('lastfmKey', 'Last.fm API key (optional)', 'From last.fm/api. Gives better mood results than MusicBrainz alone.'),
        h('p.small.muted', 'AZLyrics has no API, so MuZiqMD reads its web page. It sometimes blocks automated requests; LRCLIB and Musixmatch are more reliable.')));
    }

    if (tab === 'sync') {
      // ---- Sync
      const nameIn = h('input.field', { value: info.deviceName || '', 'aria-label': 'Device name' });
      const syncBox = section('sync', 'Sync between devices',
        h('p.muted', 'Plays, favourites, ratings, playlists, edits, moods, shuffle styles, podcast subscriptions and progress, and song analysis are shared between your devices over your home network. Each device keeps its own files.'),
        h('label.lbl', h('span', 'This device is called'), h('div.inline', nameIn,
          h('button.btn.ghost', { onclick: async () => { ctx.info = await api.post('/api/device', { name: nameIn.value }); toast('Renamed to ' + ctx.info.deviceName); } }, 'Rename'))));
      page.append(syncBox);
      if (info.canSyncServer) {
        const srv = h('div.server-box', h('p.muted', 'Checking…'));
        syncBox.append(srv);
        api.get('/api/sync/server').then(st => drawServer(srv, st)).catch(() => srv.replaceChildren(h('p.error', 'Couldn’t read sync status.')));
      }
      const peers = h('div.rows');
      for (const p of S.peers) {
        const on = (linkStatus().devices || []).some(d => d.connected && d.id === p.id);
        peers.append(h('div.set-row' + (on ? '.is-connected' : ''), icon('device'), h('div.stext', h('div.stitle', p.name || p.host, on ? h('span.conn-dot', { title: 'Connected' }) : null),
          h('div.ssub', (on ? 'Connected · ' : '') + `${p.host}:${p.port || 47800}, last synced ${ago(p.last)}`)),
          h('button.btn.ghost.small', { type: 'button', onclick: () => ctx.syncNow(p) }, icon('sync'), h('span', 'Sync now')),
          btn('trash', 'Forget device', async () => { await ctx.saveSettings({ peers: S.peers.filter(x => x !== p) }); draw(); })));
      }
      syncBox.append(h('h3.sub-title', 'Devices this one syncs with'), S.peers.length ? peers : h('p.muted',
        'Find your other device below and enter the pairing code it shows in its Settings — or enter this device’s code on the other one. Pairing either way pairs both, and while both are on the same Wi-Fi they show as connected.'),
      h('div.inline.gap',
        h('button.btn', { type: 'button', onclick: findDevices }, icon('search'), h('span', 'Find devices on this network')),
        h('button.btn.ghost', { type: 'button', onclick: () => addPeer() }, icon('plus'), h('span', 'Add by address'))),
      toggle('Sync automatically', 'autoSync', 'When MuZiqMD opens, then every ' + (S.syncEvery || 15) + ' minutes while it’s open. Off: sync only when you press Sync now (next to the green connected button).'));
    }

    if (tab === 'money') {
      // ---- Money
      const ccy = S.currency || 'GBP';
      const tbl = SERVICES[ccy] || {};
      page.append(section('money', 'Money saved',
        h('p.muted', 'The Listening page compares your plays with what a streaming subscription would cost.'),
        h('div.inline.gap',
          h('label.lbl.inline-lbl', h('span', 'Currency'), h('select.field.compact', { onchange: e => ctx.saveSettings({ currency: e.target.value, price: null }).then(draw) },
            ['GBP', 'USD', 'EUR', 'CAD', 'AUD', 'INR', 'JPY'].map(c => h('option', { value: c, selected: c === ccy }, c)))),
          h('label.lbl.inline-lbl', h('span', 'Compare with'), h('select.field.compact', { onchange: e => ctx.saveSettings({ service: e.target.value, price: null }).then(draw) },
            Object.entries(tbl).map(([k, [n, pr]]) => h('option', { value: k, selected: k === S.service }, `${n} (${fmtMoney(pr, ccy)})`)),
            h('option', { value: 'custom', selected: !tbl[S.service] }, 'Custom'))),
          h('label.lbl.inline-lbl', h('span', 'Price per month'), h('input.field.compact.price', { type: 'number', step: '0.01', min: 0,
            value: S.price != null ? S.price : (tbl[S.service] ? tbl[S.service][1] : 10), onchange: e => ctx.saveSettings({ price: parseFloat(e.target.value) || 0 }) })))));
    }

    if (tab === 'plugins') {
      const { pluginsSection } = await import('./plugins.js');
      page.append(section('plugins', 'Plugins', ...pluginsSection(draw)));
    }

    if (tab === 'about') {
      // ---- About
      const accent = accentColor(S);
      page.append(section('about', 'About',
        h('div.about-brand', h('span.about-logo', logoImg(accent)), h('div', h('div.brand-name', 'MuZiqMD'), h('div.small.muted', 'Version ' + (info.version || '')), h('div.about-author', 'Author: CodME',
          h('a.about-gh', { href: 'https://github.com/cod-ME/MuZiqMD', target: '_blank', rel: 'noopener', title: 'MuZiqMD on GitHub: the source, releases and issues' }, icon('github'), h('span', 'github.com/cod-ME/MuZiqMD'))),
          h('div.about-links',
            android ? h('button.btn.small.cl-btn', { type: 'button', onclick: () => import('./updates.js').then(m => m.checkForUpdates()) }, icon('update'), h('span', 'Check for updates')) : null,
            h('button.btn.ghost.small.cl-btn', { type: 'button', onclick: () => import('./changelog.js').then(m => m.showChangelog()) }, icon('info'), h('span', 'View change log')),
            h('button.btn.ghost.small.cl-btn', { type: 'button', onclick: () => import('./crashes.js').then(m => m.showCrashReports()) }, icon('warning'), h('span', 'Crash reports'))))),
        android ? toggle('Check for updates when MuZiqMD starts', 'updateCheck', 'Says something only when there’s a new version (not when F-Droid brings the updates)', null, true) : null,
        android ? toggle('Update by itself', 'autoUpdate', 'New versions download in the background and install when nothing is playing and MuZiqMD is closed. The first time, Android asks you once (a notification). Plugins from the catalogue update too. Not when F-Droid brings the updates.', null, false) : null,
        h('dl.details',
          h('dt', 'Licence'), h('dd', 'Free software: GNU GPL, version 3 or later'),
          h('dt', 'Platform'), h('dd', { android: 'Android', linux: 'Linux', windows: 'Windows', browser: 'Browser' }[info.platform] || info.platform),
          h('dt', 'Data folder'), h('dd', h('code', info.configDir || '')),
          h('dt', 'Library'), h('dd', plural(ctx.lib.songs.length, 'song') + ', ' + plural(Object.values(ctx.state.counts).reduce((a, b) => a + b, 0), 'history entry', 'history entries'))),
        android ? null : h('div',
          h('h3.sub-title', 'Keyboard'),
          h('dl.details.keys',
            h('dt', h('kbd', 'Space')), h('dd', 'Play or pause'),
            h('dt', h('kbd', 'Ctrl'), ' ', h('kbd', '→'), ' / ', h('kbd', '←')), h('dd', 'Next / previous song'),
            h('dt', h('kbd', 'Shift'), ' ', h('kbd', '→'), ' / ', h('kbd', '←')), h('dd', 'Forward / back 10 seconds'),
            h('dt', h('kbd', '/')), h('dd', 'Filter the current list'),
            h('dt', h('kbd', 'S'), ' ', h('kbd', 'R')), h('dd', 'Shuffle, repeat'),
            h('dt', h('kbd', 'L'), ' ', h('kbd', 'Q')), h('dd', 'Lyrics, queue'),
            h('dt', h('kbd', 'F')), h('dd', 'Favourite the playing song'),
            h('dt', h('kbd', 'E')), h('dd', 'Edit info of the playing song')))));
    }
  };

  function drawServer(box, st) {
    const toggleIn = h('input.switch', { type: 'checkbox', checked: st.enabled, onchange: async e => drawServer(box, await api.post('/api/sync/server', { enabled: e.target.checked })) });
    const what = api.isAndroid ? 'this phone' : 'this computer';
    box.replaceChildren(h('label.switch-row', h('span', h('span', 'Let your other devices connect to ' + what),
      h('span.small.muted.block', 'To sync, to play here, and to play from here without the files. Your local network only; devices need the pairing code.')), toggleIn));
    if (st.enabled) {
      if (st.error) box.append(h('p.error', st.error + (api.isAndroid ? '.' : '. Pick another port with `muziqmd --sync-port`.')));
      box.append(h('div.pairing',
        h('div', h('div.small.muted', 'Address'), h('div.mono', (st.addresses[0] || 'unknown') + ':' + st.port), st.addresses.length > 1 ? h('div.small.muted', 'also ' + st.addresses.slice(1).join(', ')) : null),
        h('div', h('div.small.muted', 'Pairing code'), h('div.code', st.code.slice(0, 3) + ' ' + st.code.slice(3))),
        h('button.btn.ghost.small', { type: 'button', onclick: async () => drawServer(box, await api.post('/api/sync/server', { regenerate: true })) }, 'New code')));
    }
  }

  async function findDevices() {
    const list = h('div.rows', h('p.muted.pulse', 'Looking on your network…'));
    dialog('Find devices', list, [h('button.btn.ghost', { onclick: closeDialog }, 'Close')]);
    let found = [];
    try { found = await discover(); } catch (e) { /* ignore */ }
    list.replaceChildren();
    if (!found.length) list.append(h('p', 'No other MuZiqMD found.'), h('p.small.muted', 'Open MuZiqMD on your computer, turn on “Let other devices sync with this computer”, and make sure both devices are on the same Wi-Fi. Or add it by address.'));
    for (const d of found) list.append(h('div.set-row', icon('device'), h('div.stext', h('div.stitle', d.name), h('div.ssub', d.host + ':' + d.port)),
      h('button.btn.small', { type: 'button', onclick: () => { closeDialog(); addPeer(d); } }, 'Pair')));
  }

  async function addPeer(d = {}) {
    const host = h('input.field', { value: d.host || '', placeholder: '192.168.1.20', 'aria-label': 'Address' });
    const port = h('input.field.compact', { type: 'number', value: d.port || 47800, 'aria-label': 'Port' });
    const code = h('input.field', { placeholder: '6-digit code', inputmode: 'numeric', 'aria-label': 'Pairing code', maxlength: 7 });
    dialog(d.name ? 'Pair with ' + d.name : 'Add a device', h('div.form-grid',
      h('label.lbl', h('span', 'Address'), host), h('label.lbl', h('span', 'Port'), port),
      h('label.lbl', h('span', 'Pairing code'), code, h('span.small.muted', 'Shown in Settings on the computer you’re pairing with.'))), [
      h('button.btn.ghost', { onclick: closeDialog }, 'Cancel'),
      h('button.btn', { onclick: async () => {
        const peer = { host: host.value.trim(), port: +port.value || 47800, code: code.value.replace(/\D/g, ''), name: d.name || '', id: d.id || '' };
        if (!peer.host || peer.code.length !== 6) { toast('Enter the address and the 6-digit code'); return; }
        closeDialog();
        const ok = await ctx.syncNow(peer, true);
        // the same device again (paired before, perhaps at another address): replace it
        if (ok) {
          await ctx.saveSettings({ peers: S.peers.filter(p => !(peer.id && p.id === peer.id) && (p.host !== peer.host || p.port !== peer.port)).concat(peer) });
          api.post('/api/link/poke', {}).catch(() => {});
          setTimeout(() => refreshLinks().then(draw), 2500);
          draw();
        }
      } }, 'Pair and sync'),
    ]);
  }

  draw();
  page.redraw = draw;
  return page;
}

function moodsEditor() {
  const box = h('div');
  const draw = () => {
    const mine = ctx.settings.customMoods || [];
    const hidden = new Set((ctx.settings.hiddenMoods || []).map(m => m.toLowerCase()));
    const input = h('input.field', { type: 'text', placeholder: 'New mood, e.g. Rainy Sunday', 'aria-label': 'New mood' });
    const add = async () => {
      const v = input.value.trim();
      if (!v) return;
      if (MOODS.concat(mine).some(m => m.toLowerCase() === v.toLowerCase())) { toast('“' + v + '” is already a mood'); return; }
      await ctx.saveSettings({ customMoods: mine.concat(v) }); draw();
    };
    input.addEventListener('keydown', e => { if (e.key === 'Enter') add(); });
    box.replaceChildren(
      h('p.small.muted', 'Tap ✕ to remove a mood you don’t want — the built-in ones too (songs already tagged with it keep it).'),
      h('div.chips.wrap', MOODS.filter(m => !hidden.has(m.toLowerCase())).map(m => h('button.chip', { type: 'button', title: 'Remove ' + m,
        onclick: async () => { await ctx.saveSettings({ hiddenMoods: [...(ctx.settings.hiddenMoods || []), m] }); draw(); } }, m + ' ✕')),
        mine.map(m => h('button.chip.on', { type: 'button', title: 'Remove ' + m, onclick: async () => { await ctx.saveSettings({ customMoods: mine.filter(x => x !== m) }); draw(); } }, m + ' ✕'))),
      hidden.size ? h('button.btn.ghost.small', { type: 'button', onclick: async () => { await ctx.saveSettings({ hiddenMoods: [] }); draw(); } }, icon('refresh'), h('span', 'Bring back the ' + hidden.size + ' built-in mood' + (hidden.size === 1 ? '' : 's') + ' you removed')) : null,
      h('div.inline.gap', input, h('button.btn', { type: 'button', onclick: add }, icon('plus'), h('span', 'Add mood'))));
  };
  draw();
  return box;
}

function duckSlider() {
  const S = ctx.settings;
  const v = Math.round((S.duckLevel || 0.35) * 100);
  const out = h('span.small.muted', 'down to ' + v + '%');
  const inp = h('input', { type: 'range', min: 5, max: 90, step: 5, value: v, 'aria-label': 'How far to lower the music' });
  inp.addEventListener('input', () => { out.textContent = 'down to ' + inp.value + '%'; });
  inp.addEventListener('change', async () => {
    await ctx.saveSettings({ duckLevel: +inp.value / 100 });
    sendDuck();
  });
  return h('label.lbl.inline-lbl.cf', h('span', 'Music goes'), inp, out);
}

// Everything the native player needs for automatic volume (also sent when the app starts: app.js).
export function sendDuck() {
  const S = ctx.settings;
  return api.post('/api/duck', { on: !!S.autoDuck, level: S.duckLevel || 0.35, mic: S.duckMic !== false,
    voice: !!S.duckVoice, voiceDb: S.duckVoiceDb ?? -45 }).catch(() => {});
}

// Android: lower the music when someone talks to you. Turning it on explains what the microphone is
// for (and asks Android for it) first.
function voiceToggle(redraw) {
  const S = ctx.settings;
  const box = h('input.switch', { type: 'checkbox', checked: !!S.duckVoice });
  box.addEventListener('change', async () => {
    if (!box.checked) { await ctx.saveSettings({ duckVoice: false }); sendDuck(); redraw(); return; }
    box.checked = false;
    const yes = await new Promise(resolve => {
      dialog('Listen for voices?', h('div.voice-ask',
        h('p', 'When someone talks to you, MuZiqMD turns the music down so you can hear them, and back up when they stop.'),
        h('p', h('b', 'To do that it uses your microphone. '), 'While music plays (and while this page shows the level), it measures how loud voices are around you. Nothing is recorded, saved or sent anywhere: each moment of sound is measured and thrown away.'),
        h('p', 'Android shows the microphone dot at the top of the screen while it listens.'),
        h('p', h('b', 'Battery: '), 'listening the whole time music plays keeps the microphone on, so the battery runs down faster than with music alone.'),
        h('p.small.muted', 'It works best with headphones. With the phone’s speaker, a voice has to be louder than the music the microphone hears.')), [
        h('button.btn.ghost', { onclick: () => { closeDialog(); resolve(false); } }, 'Not now'),
        h('button.btn', { onclick: () => { closeDialog(); resolve(true); } }, 'Use the microphone'),
      ]);
    });
    if (!yes) return;
    await ctx.saveSettings({ duckVoice: true, duckVoiceAsked: true });
    await api.post('/api/micperm', {}).catch(() => {});
    sendDuck();
    redraw();
  });
  return h('label.switch-row',
    h('span', h('span', 'Lower the music when someone talks to you'),
      h('span.small.muted.block', 'Listens to the microphone while music plays. Nothing is recorded. Uses more battery.')),
    box);
}

// The line a voice has to cross, with the microphone's level live on the same track: talk the way
// people talk to you and set the line just under where the bar gets to.
function voiceThreshold() {
  const S = ctx.settings;
  const LO = -70, HI = -15;
  const pct = db => Math.max(0, Math.min(100, (db - LO) / (HI - LO) * 100));
  const v0 = Math.round(S.duckVoiceDb ?? -45);
  const val = h('span.small.muted', v0 + ' dB');
  const inp = h('input.vth-range', { type: 'range', min: LO, max: HI, step: 1, value: v0, 'aria-label': 'Voices count when louder than' });
  const fill = h('i.vth-fill'), peak = h('b.vth-peak');
  const track = h('div.vth-track', fill, peak, inp);
  const note = h('p.small.muted.vth-note', '');
  inp.addEventListener('input', () => { val.textContent = inp.value + ' dB'; });
  inp.addEventListener('change', async () => { await ctx.saveSettings({ duckVoiceDb: +inp.value }); sendDuck(); });
  let pk = -120, timer = 0, shown = false;
  const tick = async () => {
    if (!track.isConnected) { if (shown) clearInterval(timer); return; }    // (not on the page yet, or gone)
    shown = true;
    if (document.hidden) return;
    let st;
    try { st = await api.post('/api/duck/level', { calibrate: true }); } catch (e) { return; }
    if (!st || !st.allowed) {
      note.textContent = 'MuZiqMD may not use the microphone yet: allow it when Android asks, or in Android’s settings (Apps, MuZiqMD, Permissions).';
      fill.style.width = '0'; return;
    }
    const lv = st.running ? st.level : -120;
    pk = lv > pk ? lv : pk - 0.6;
    // (the thumb's centre runs from 11 px in to 11 px from the end: the bar and the mark use the same span)
    fill.style.width = 'calc((100% - 22px) * ' + pct(lv) / 100 + ')';
    peak.style.left = 'calc(11px + (100% - 22px) * ' + pct(pk) / 100 + ')';
    peak.hidden = pk < LO;
    track.classList.toggle('talking', !!st.talking);
    note.textContent = st.silenced ? st.status
      : st.talking ? 'Voice heard: the music goes down.'
      : 'Talk the way people talk to you, and set the line just under where the bar gets to. The small mark is the loudest moment.';
  };
  timer = setInterval(tick, 160);
  return h('div.vth', h('div.lbl.inline-lbl.cf', h('span', 'Voices louder than'), val), track, note);
}

// Where downloaded podcast episodes go (this phone only; not synced).
function downloadDirRow(redraw) {
  const info = ctx.info || {};
  const where = (info.downloadDir || '') + '/podcasts';
  async function setDir(path) {
    const r = await api.post('/api/downloaddir', { path, move: true }).catch(e => ({ ok: false, error: e.message }));
    if (!r || !r.ok) { toast((r && r.error) || 'Couldn’t use that folder', { kind: 'warn' }); return; }
    ctx.info = await api.get('/api/info').catch(() => ctx.info);
    await ctx.saveSettings({ downloadDir: path });
    toast('Episodes now download to ' + r.path + '/podcasts' + (r.moved ? ` (moved ${plural(r.moved, 'episode')})` : ''));
    redraw();
  }
  const change = e => menu([
    { label: 'App storage (default; removed if you uninstall)', icon: 'device', onClick: () => setDir('') },
    info.podcastsDir ? { label: 'Podcasts folder: ' + info.podcastsDir, icon: 'podcast', onClick: () => setDir(info.podcastsDir) } : null,
    { label: 'Choose a folder…', icon: 'folder', onClick: async () => {
      const p = await pickFolder('Folder for downloaded episodes', 'Episodes go in a “podcasts” folder inside; they won’t show up as songs.');
      if (p) setDir(p);
    } },
  ], e.currentTarget);
  return h('div.set-row', icon('download'),
    h('div.stext', h('div.stitle', 'Downloaded episodes go to'), h('div.ssub', h('code', where))),
    h('button.btn.ghost.small', { type: 'button', onclick: change }, 'Change'));
}

function seekStepRow() {
  const S = ctx.settings;
  const sel = h('select.field', { 'aria-label': 'Seek step', onchange: e => ctx.saveSettings({ seekStep: +e.target.value }) },
    [5, 10, 15, 30, 60].map(n => h('option', { value: n, selected: (S.seekStep || 10) === n }, n + ' seconds')));
  return h('label.lbl.inline-lbl', h('span', 'Seek buttons jump (music)'), sel, h('span.small.muted', 'podcasts and books: 15 back, 30 forward'));
}

function describe(cfg) {
  if (!cfg) return '';
  const bits = [];
  for (const [a, v] of Object.entries(cfg.spread || {})) if (v) bits.push(`${a} ${v > 0 ? 'spread' : 'grouped'}`);
  for (const [w, v] of Object.entries(cfg.weights || {})) if (v) bits.push(`${w} ${v > 0 ? '+' : '−'}`);
  if (cfg.albumMode) bits.push('whole albums');
  return bits.join(', ') || 'No rules';
}
