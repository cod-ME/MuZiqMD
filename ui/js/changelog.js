// The change log of every version (CHANGELOG.md, shipped with the app), in a pop-up.
import { h, dialog, closeDialog, toast } from './ui.js';
import { ctx } from './ctx.js';

let text = null;
async function load() {
  if (text) return text;
  try {
    const r = await fetch(new URL('../CHANGELOG.md', import.meta.url));
    text = r.ok ? await r.text() : '';
  } catch (e) { text = ''; }
  return text || '# What’s new in MuZiqMD\n\nThe change log isn’t included in this copy.';
}

// Just the bits of Markdown the change log uses: headings, bullet lists, paragraphs, **bold**.
function render(md) {
  const out = [];
  let list = null;
  const inline = s => {
    const parts = s.split(/(\*\*[^*]+\*\*)/g).filter(Boolean);
    return parts.map(p => p.startsWith('**') ? h('strong', p.slice(2, -2)) : p);
  };
  for (const raw of md.split('\n')) {
    const line = raw.trimEnd();
    if (/^#\s/.test(line)) { list = null; continue; }                 // the title: the dialog has its own
    if (/^##\s/.test(line)) { list = null; out.push(h('h3.cl-ver', line.replace(/^##\s*/, ''))); continue; }
    if (/^[-*]\s/.test(line)) {
      if (!list) { list = h('ul.cl-list'); out.push(list); }
      list.append(h('li', ...inline(line.replace(/^[-*]\s*/, ''))));
      continue;
    }
    list = null;
    if (line.trim()) out.push(h('p', ...inline(line)));
  }
  return out;
}

export async function showChangelog() {
  const md = await load();
  dialog('What’s new', h('div.changelog', ...render(md)), [h('button.btn', { type: 'button', onclick: closeDialog }, 'Close')]);
}

// Just updated: say so once, with a way to read what changed.
export function whatsNew() {
  const now = ctx.info && ctx.info.version;
  if (!now) return;
  const last = ctx.settings.lastVersion;
  if (last === now) return;
  ctx.saveSettings({ lastVersion: now }).catch(() => {});
  if (last) toast('Updated to MuZiqMD ' + now, { action: 'What’s new', onAction: showChangelog, ms: 10000 });
}
