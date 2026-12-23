// Settings → About → Check for updates (the phone app): the newest release on GitHub, its APK
// downloaded into Downloads, then Android's installer (which first asks to let MuZiqMD install apps).
// If you'd rather not, the APK stays in Downloads to install yourself. Installed from F-Droid (or a store
// using its repositories), that store brings the updates instead, and this only says so.
import * as api from './api.js';
import { ctx } from './ctx.js';
import { h, icon, dialog, closeDialog, toast } from './ui.js';

// Each time the app starts (unless it's turned off in Settings → About): ask GitHub quietly, and only when
// there's a newer MuZiqMD say so and offer to update. Nothing at all otherwise: up to date, offline, no
// Android app in that release, or F-Droid (or a store using its repositories) brings the updates.
//
// With automatic updates on (off unless you turn it on), the new version downloads in the background
// instead and goes in when nothing is playing and MuZiqMD is out of sight; Android asks once (a
// notification) the first time, and then it happens by itself.
export async function checkAtStart() {
  const auto = !!ctx.settings.autoUpdate;
  if (!api.isAndroid || (ctx.settings.updateCheck === false && !auto)) return;
  let info;
  try { info = await api.get('/api/update/check'); } catch (e) { return; }
  if (!info || info.managedBy || !info.newer || !info.asset) return;
  if (auto) {
    const r = await api.post('/api/update/auto', info).catch(() => null);
    if (r && r.started) toast(`MuZiqMD ${info.latest} is downloading. It installs by itself when you’re not using MuZiqMD.`, { ms: 6000 });
    if (r && (r.started || r.busy)) return;
  }
  // not over another window (what's new after an update, a crash notice): once that's closed
  while (document.querySelector('.scrim')) await new Promise(r => setTimeout(r, 1500));
  const later = h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Not now');
  const go = h('button.btn', { type: 'button', onclick: () => checkForUpdates({ info, start: true }) }, icon('download'), h('span', 'Update'));
  dialog('Update available', h('div.upd', h('p.upd-head', `MuZiqMD ${info.latest} is available`),
    h('p.small.muted', `You have ${info.current}. Update now? It downloads, then Android asks you to install it.`)), [later, go]);
}

// With `info` (from the check at start) it doesn't ask GitHub again, and `start` begins the download at once.
export async function checkForUpdates({ info: known = null, start = false } = {}) {
  const head = h('p.upd-head', 'Checking GitHub for a newer MuZiqMD…');
  const msg = h('p.small.muted');
  const notes = h('div.upd-notes');
  notes.hidden = true;
  const bar = h('div.upd-bar', h('i'));
  bar.hidden = true;
  const go = h('button.btn', { type: 'button', hidden: true }, icon('download'), h('span', 'Download and install'));
  const page = h('a.btn.ghost', { href: 'https://github.com/cod-ME/MuZiqMD/releases', target: '_blank', rel: 'noopener' }, icon('github'), h('span', 'Releases page'));
  dialog('Updates', h('div.upd', head, msg, notes, bar), [page, h('button.btn.ghost', { type: 'button', onclick: closeDialog }, 'Close'), go]);
  let info = known;
  if (!info) {
    try { info = await api.get('/api/update/check'); } catch (e) { head.textContent = 'Couldn’t check for updates'; msg.textContent = e.message; return; }
  }
  if (info.managedBy) {
    // installed from F-Droid (or an app using its repositories): that store brings the updates
    head.textContent = 'Updates come from ' + info.managedBy;
    msg.textContent = `You have ${info.current}. ${info.managedBy} installed MuZiqMD and keeps it up to date: new versions show up there, usually a few days after they’re released on GitHub.`;
    return;
  }
  if (!info.newer) { head.textContent = 'You have the newest MuZiqMD'; msg.textContent = `Version ${info.current} is the latest release on GitHub.`; return; }
  head.textContent = `MuZiqMD ${info.latest} is available`;
  if (info.notes) { notes.textContent = info.notes; notes.hidden = false; }
  if (!info.asset) { msg.textContent = `You have ${info.current}. That release has no Android app yet; its page has the details.`; return; }
  msg.textContent = `You have ${info.current}. It downloads into your Downloads folder, then Android asks you to install it.`;
  go.hidden = false;
  let downloaded = false;
  go.onclick = async () => {
    go.disabled = true;
    if (!downloaded) {
      bar.hidden = false;
      head.textContent = `Downloading MuZiqMD ${info.latest}…`;
      await api.post('/api/update/download', info.asset);
      for (;;) {
        await new Promise(r => setTimeout(r, 400));
        const p = await api.get('/api/update/progress').catch(() => ({ state: 'failed', error: 'lost track of the download' }));
        bar.firstChild.style.width = (p.total ? Math.round(p.done / p.total * 100) : 5) + '%';
        if (p.state === 'failed') { head.textContent = 'The download didn’t work'; msg.textContent = p.error || ''; go.disabled = false; bar.hidden = true; return; }
        if (p.state === 'downloaded') { downloaded = true; msg.textContent = 'Saved in ' + p.where + '.'; break; }
      }
    }
    head.textContent = `Installing MuZiqMD ${info.latest}`;
    try {
      const r = await api.post('/api/update/install', {});
      if (r.needsPermission) {
        head.textContent = 'Allow MuZiqMD to install apps';
        msg.textContent = 'Android opened that setting: turn on “Allow from this source”, come back and tap Install. '
          + 'Or install it yourself: open ' + r.where + ' in your Files app.';
        go.lastChild.textContent = 'Install';
        go.disabled = false;
        return;
      }
      msg.textContent = 'Android’s installer opens now; confirm there. (The APK is also in ' + r.where + '.)';
    } catch (e) {
      head.textContent = 'It couldn’t be installed from here';
      msg.textContent = e.message + ' Install it yourself from your Downloads folder.';
      go.disabled = false;
    }
  };
  if (start) go.onclick();
  else toast('MuZiqMD ' + info.latest + ' is available', { ms: 2500 });
}
