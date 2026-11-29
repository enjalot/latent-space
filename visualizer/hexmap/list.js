/** list: a text map's cell opened as a list of its works (the book's place on a picture map). Every record of the
 *  cell (baked/info, one range request), one row each: the title, then the collection's other fields with the labels
 *  from manifest.baked.info.collections, link fields as links. A panel at the right on a wide screen (the map stays
 *  usable beside it, and a click on another cell swaps the list), the whole screen on a phone. Closes with ×, Esc or
 *  Back (it adds one history entry). */

export function createList({ root, getB, describe, onClose }) {
  let open = null, gen = 0, ours = 0;
  root.innerHTML = `<div class="l-sheet" role="dialog" aria-label="The works in this cell">
    <header><div class="l-where"><div class="l-title"></div><div class="l-path"></div><div class="l-count"></div></div>
      <button class="l-x icon" aria-label="Close">×</button></header>
    <ol class="l-rows"></ol></div>`;
  const $ = s => root.querySelector(s), rows = $('.l-rows');
  $('.l-x').onclick = () => close();
  addEventListener('keydown', e => { if (open && e.key === 'Escape') { close(); e.preventDefault(); } });
  addEventListener('popstate', () => { if (ours > 0) { ours--; return; } if (open) close(true); });

  const linkOf = v => { const s = String(v).trim(); return /^https?:\/\//i.test(s) ? s : /^10\.\d{4,9}\//.test(s) ? 'https://doi.org/' + s : /^doi:/i.test(s) ? 'https://doi.org/' + s.slice(4).trim() : null; };
  const shortLink = u => u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
  const STEP = 150; let made = 0;
  function more() {
    if (!open?.recs) return;
    const B = getB(), coll = B.collections[0], F = B.info?.collections?.[coll?.key]?.fields || [];
    const tf = F.find(f => f.key === 't') || F.find(f => !f.link) || { key: 't' }, end = Math.min(open.recs.length, made + STEP), frag = document.createDocumentFragment();
    for (let i = made; i < end; i++) {
      const r = open.recs[i] || {}, li = document.createElement('li'), t = document.createElement('div'); t.className = 'l-t';
      t.textContent = r[tf.key] ? String(r[tf.key]) : 'Untitled'; if (!r[tf.key]) t.classList.add('none'); li.append(t);
      const m = document.createElement('div'); m.className = 'l-m';
      for (const f of F) {
        if (f === tf) continue; const v = r[f.key]; if (v === undefined || v === null || v === '') continue;
        const text = Array.isArray(v) ? v.join(', ') : String(v), it = document.createElement('span'); it.className = 'l-f';
        const k = document.createElement('span'); k.className = 'k'; k.textContent = f.label || f.key; it.append(k, ' ');
        const href = f.link ? linkOf(text) : null;
        if (href) { const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = shortLink(href).replace(/^doi\.org\//, ''); it.append(a); }
        else it.append(text);
        m.append(it);
      }
      if (m.childNodes.length) li.append(m);
      frag.append(li);
    }
    rows.append(frag); made = end;
  }
  rows.addEventListener('scroll', () => { if (open && made < (open.recs?.length || 0) && rows.scrollTop + rows.clientHeight > rows.scrollHeight - 800) more(); }, { passive: true });

  function head(cell) { const d = describe(cell); $('.l-title').textContent = d.title; $('.l-path').replaceChildren(...d.path); $('.l-count').textContent = d.count; }
  async function show(cell) {
    const g = ++gen; head(cell);
    rows.replaceChildren(); rows.scrollTop = 0; made = 0;
    const note = document.createElement('li'); note.className = 'l-note'; note.textContent = 'Loading…'; rows.append(note);
    if (!open) { root.classList.add('open'); root.setAttribute('aria-hidden', 'false'); history.pushState({ hex: 'list' }, '', location.hash); }
    open = { cell, recs: null };
    let recs;
    try { recs = await getB().cellInfo(cell); } catch (e) { if (g === gen) note.textContent = 'Could not load this cell: ' + e.message; return; }
    if (g !== gen || !open) return;
    if (!recs?.length) { note.textContent = 'No records for this cell.'; return; }
    open.recs = recs; rows.replaceChildren(); more(); head(cell);        // the header again: the cell's text may have arrived meanwhile
    window.hexmap && (window.hexmap.listShown = { cell, n: recs.length, rows: made });
  }
  function close(fromHistory = false) {
    if (!open) return; const was = open.cell; open = null; gen++;
    root.classList.remove('open'); root.setAttribute('aria-hidden', 'true'); window.hexmap && (window.hexmap.listShown = null);
    if (!fromHistory) { ours++; history.back(); }
    onClose?.(was);
  }
  return { show, close: () => close(), refresh: () => { if (open) head(open.cell); }, get open() { return open; } };
}
