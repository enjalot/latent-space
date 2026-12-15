// The home page: one card per map, grouped by kind. The list (sections.js) is written by deploy/build-pages.sh.
import sections from './sections.js';

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const root = document.getElementById('sections');
for (const s of sections) {
  const sec = el('section', 'sec');
  sec.append(el('h2', null, s.title));
  if (s.note) sec.append(el('p', 'sec-note', s.note));
  const grid = el('div', 'cards');
  for (const m of s.maps) {
    const a = el('a', m.cover ? 'card cover' : 'card'); a.href = m.href;
    const pic = el('div', 'pic');
    if (m.thumb) {
      const img = new Image(); img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
      img.onerror = () => img.remove();      // a missing thumbnail leaves the plain panel, never a broken-image icon
      img.src = m.thumb; pic.append(img);
    }
    if (m.count) pic.append(el('span', 'count', m.count));
    const body = el('div', 'body');
    body.append(el('div', 'name', m.name));
    if (m.note) body.append(el('div', 'note', m.note));
    a.append(pic, body); grid.append(a);
  }
  sec.append(grid); root.append(sec);
}
