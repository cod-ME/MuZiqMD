// Expandable folder tree built from the library, mirroring the folders on disk.
import { h, icon, plural } from './ui.js';
import { ctx } from './ctx.js';
import { collator } from './library.js';

const OPEN_KEY = 'muz-tree-open';
let open;
try { open = new Set(JSON.parse(localStorage.getItem(OPEN_KEY) || '[]')); } catch (e) { open = new Set(); }
const saveOpen = () => { try { localStorage.setItem(OPEN_KEY, JSON.stringify([...open].slice(-400))); } catch (e) { /* ignore */ } };

let cache = { version: -1, roots: null };
export function buildTree() {
  const L = ctx.lib;
  if (cache.version === L.version && cache.roots) return cache.roots;
  const roots = [];
  for (const r of ctx.settings.roots) {
    const node = { name: r.split('/').filter(Boolean).pop() || r, path: r, kids: new Map(), count: 0, here: 0 };
    roots.push(node);
  }
  for (const s of L.allSongs) {
    const root = roots.find(n => s.p.startsWith(n.path + '/'));
    if (!root) continue;
    root.count++;
    const parts = s.p.slice(root.path.length + 1).split('/');
    parts.pop();
    let node = root;
    let path = root.path;
    for (const part of parts) {
      path += '/' + part;
      let k = node.kids.get(part);
      if (!k) node.kids.set(part, k = { name: part, path, kids: new Map(), count: 0, here: 0 });
      k.count++;
      node = k;
    }
    node.here++;
  }
  cache = { version: L.version, roots };
  return roots;
}

export function findNode(path) {
  const walk = n => { if (n.path === path) return n; for (const k of n.kids.values()) { if (path === k.path || path.startsWith(k.path + '/')) return walk(k); } return null; };
  for (const r of buildTree()) if (path === r.path || path.startsWith(r.path + '/')) return walk(r);
  return null;
}

// compact: sidebar style. current: path of the folder being shown.
export function folderTree({ compact = false, current = '' } = {}) {
  const box = h('div.ftree' + (compact ? '.compact' : ''), { role: 'tree' });
  const roots = buildTree();
  if (!roots.length) { box.append(h('p.muted.small.pad', 'No music folders yet.')); return box; }
  // Make sure the folder being viewed is visible.
  if (current) for (const r of roots) if (current.startsWith(r.path)) {
    let p = r.path; open.add(p);
    for (const part of current.slice(r.path.length).split('/').filter(Boolean)) { p += '/' + part; if (p !== current) open.add(p); }
  }
  const row = (n, depth) => {
    const hasKids = n.kids.size > 0;
    const isOpen = open.has(n.path);
    const li = h('div.fnode', { role: 'treeitem', 'aria-expanded': hasKids ? String(isOpen) : null });
    const caret = h('button.fcaret' + (isOpen ? '.open' : ''), {
      type: 'button', 'aria-label': (isOpen ? 'Collapse ' : 'Expand ') + n.name, tabindex: hasKids ? null : '-1',
      style: { visibility: hasKids ? 'visible' : 'hidden' },
      onclick: e => {
        e.preventDefault(); e.stopPropagation();
        if (open.has(n.path)) open.delete(n.path); else open.add(n.path);
        saveOpen();
        const fresh = row(n, depth); li.replaceWith(fresh);
      },
    }, icon('chevron'));
    const link = h('a.frow' + (n.path === current ? '.on' : ''), { href: '#/folders/' + encodeURIComponent(n.path), style: { paddingLeft: (depth * (compact ? 12 : 18) + 2) + 'px' } },
      caret, icon('folder'), h('span.fname', n.name), h('span.fcount', String(n.count)));
    li.append(link);
    if (hasKids && isOpen) {
      const kids = h('div.fkids', { role: 'group' });
      for (const k of [...n.kids.values()].sort((a, b) => collator.compare(a.name, b.name))) kids.append(row(k, depth + 1));
      li.append(kids);
    }
    return li;
  };
  for (const r of roots) box.append(row(r, 0));
  return box;
}

export function folderSummary(n) {
  return plural(n.count, 'song') + (n.kids.size ? ', ' + plural(n.kids.size, 'folder') : '');
}
