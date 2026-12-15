// Crash reports: told once at start-up after a crash, and listed under Settings → About.
// (The app writes them: see android/…/Crash.java. Errors in this page go to the app log.)
import * as api from './api.js';
import { h, dialog, closeDialog, toast, icon } from './ui.js';

let logging = false;
// Errors in the page go to the app's log (a crash report can then show what led up to it).
export function logErrors() {
  if (logging || !api.isAndroid) return;
  logging = true;
  let sent = 0;
  const send = (level, msg) => { if (sent++ < 50) api.post('/api/log', { level, msg: String(msg).slice(0, 4000) }).catch(() => {}); };
  window.addEventListener('error', e => send('error', (e.message || 'error') + ' at ' + (e.filename || '?').replace(/^.*\/ui\//, '') + ':' + e.lineno + (e.error && e.error.stack ? '\n' + e.error.stack : '')));
  window.addEventListener('unhandledrejection', e => { const r = e.reason; send('error', 'unhandled: ' + (r && (r.stack || r.message) || r)); });
}

export async function checkNewCrashes() {
  if (!api.isAndroid) return;
  let list = [];
  try { list = await api.get('/api/crash/list'); } catch (e) { return; }
  const fresh = list.filter(r => r.new);
  if (!fresh.length) return;
  api.post('/api/crash/seen', {}).catch(() => {});
  toast(fresh[0].title.includes('page') ? 'MuZiqMD’s page crashed and was reloaded. A report was saved.' : 'MuZiqMD closed unexpectedly last time. A crash report was saved.',
    { action: 'View', onAction: () => showCrashReports(fresh[0].name), ms: 10000 });
}

const when = ts => new Date(ts).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

export async function showCrashReports(open = null) {
  let list = [];
  try { list = await api.get('/api/crash/list'); } catch (e) { /* none */ }
  const text = h('pre.crash-text');
  const copy = h('button.btn', { type: 'button', onclick: async () => {
    try { await navigator.clipboard.writeText(text.textContent); toast('Copied'); } catch (e) { toast('Couldn’t copy'); }
  } }, icon('copy'), h('span', 'Copy report'));
  const show = async name => {
    for (const b of rows.querySelectorAll('.crash-row')) b.classList.toggle('on', b.dataset.name === name);
    text.textContent = 'Loading…';
    try { text.textContent = await api.get('/api/crash/read', { name }); } catch (e) { text.textContent = 'Couldn’t read it.'; }
  };
  const rows = h('div.crash-rows', list.map(r => h('button.crash-row', { type: 'button', 'data-name': r.name, onclick: () => show(r.name) },
    h('span.crash-when', when(r.ts)), h('span.crash-title', r.title || r.name))));
  dialog('Crash reports', list.length
    ? h('div.crash-box', h('p.small.muted', 'When MuZiqMD crashes, what it was doing is saved here. To report a problem, copy the report and send it along.'), rows, text)
    : h('p', 'No crash reports — MuZiqMD hasn’t crashed since they were kept.'),
  [list.length ? copy : null, h('button.btn.primary', { type: 'button', onclick: closeDialog }, 'Close')].filter(Boolean));
  if (list.length) show(open || list[0].name);
}
