/** sheet: a cell opened as its full list. OpenAlex: every title with year, field and topic, linking to its DOI.
 *  Wikipedia: every passage as its article title plus how the passage starts, linking to the article; a row opens to
 *  the whole passage (one more ranged request). Close: the × button, Esc, a click outside the list.
 *  Rows are fixed height and the panel is a fixed size, so nothing moves as text arrives. */
export function createSheet({ root, source, noun, onClose }) {
  let open = null, openedAt = 0;
  root.addEventListener('click', e => { if (e.target === root && performance.now() - openedAt > 500) close(); });
  function close() { if (!open) return; open = null; root.classList.remove('open'); root.replaceChildren(); onClose?.(); }
  const el = (tag, cls, text) => { const x = document.createElement(tag); if (cls) x.className = cls; if (text != null) x.textContent = text; return x; };
  return {
    get open() { return !!open; }, close,
    /** @param cell from createCell()  @param leaf index  @param head { title, sub }: the cell's name and where it is */
    show(cell, leaf, head) {
      close(); const mine = open = { cell, leaf }; openedAt = performance.now();
      const L = cell.leaves[leaf], panel = el('div', 'tsheet'), hd = el('header'), x = el('button', 'pill x', '×'); x.type = 'button'; x.setAttribute('aria-label', 'Close'); x.onclick = close;
      const ht = el('div', 'ht'); ht.append(el('div', 'k', head.sub || ''), el('h2', '', head.title || `${L.count} ${noun[1]}`), el('div', 'n', `${L.count} ${L.count === 1 ? noun[0] : noun[1]} · loading…`));
      hd.append(ht, x); const list = el('ol', 'tlist'); panel.append(hd, list); root.append(panel); root.classList.add('open');
      source.titles(cell.cluster, leaf).then(items => {
        if (open !== mine) return; ht.querySelector('.n').textContent = `${items.length} ${items.length === 1 ? noun[0] : noun[1]}${source.kind === 'passages' ? ' · tap a row to read the passage' : ''}`;
        const frag = document.createDocumentFragment();
        items.forEach((it, i) => {
          const li = el('li'), main = el('div', 'm'), t = el('div', 't', it.title), s = el('div', 's', it.snippet ? it.snippet.replace(/[…\s]+$/, '') + '…' : it.meta);
          main.append(t, s); li.append(el('span', 'i', String(i + 1)), main);
          if (it.link) { const a = el('a', 'go', source.kind === 'passages' ? 'Wikipedia ↗' : 'DOI ↗'); a.href = it.link; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.onclick = e => e.stopPropagation(); li.append(a); } else li.append(el('span', 'go none', 'no DOI'));
          if (source.kind === 'passages') { li.classList.add('more'); li.onclick = () => {
            if (li.classList.toggle('openrow') && !li.dataset.got) { li.dataset.got = 1; const p = el('div', 'p', '…'); main.append(p);
              source.passage(cell.cluster, leaf, i).then(r => { p.textContent = r.passage; }, err => { p.textContent = `could not load the passage (${err.message})`; }); } }; }
          frag.append(li);
        });
        list.append(frag);
      }, err => { if (open === mine) ht.querySelector('.n').textContent = `the list would not load (${err.message})`; });
    },
  };
}
