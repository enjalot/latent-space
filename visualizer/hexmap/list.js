/** list: a text map's cell opened as a list of its works (the book's place on a picture map). Every record of the
 *  cell (baked/info, one range request), one row each: the title, then the collection's other fields with the labels
 *  from manifest.baked.info.collections, link fields as links. A panel at the right on a wide screen (the map stays
 *  usable beside it, and a click on another cell swaps the list), the whole screen on a phone. Closes with ×, Esc or
 *  Back (it adds one history entry). */

export function createList({ root, getB, describe, onClose, getFacet = () => null }) {
  let open = null, gen = 0, ours = 0;
  root.innerHTML = `<div class="l-sheet" role="dialog" aria-label="The works in this cell">
    <header><div class="l-where"><div class="l-title"></div><div class="l-path"></div><div class="l-count"></div><button class="l-only small" hidden>Only these</button></div>
      <button class="l-x icon" aria-label="Close">×</button></header>
    <ol class="l-rows"></ol></div>`;
  const $ = s => root.querySelector(s), rows = $('.l-rows');
  $('.l-x').onclick = () => close();
  $('.l-only').onclick = () => { only = !only; if (open) head(open.cell); };
  addEventListener('keydown', e => { if (open && e.key === 'Escape') { close(); e.preventDefault(); } });
  addEventListener('popstate', () => { if (ours > 0) { ours--; return; } if (open) close(true); });

  const linkOf = v => { const s = String(v).trim(); return /^https?:\/\//i.test(s) ? s : /^10\.\d{4,9}\//.test(s) ? 'https://doi.org/' + s : /^doi:/i.test(s) ? 'https://doi.org/' + s.slice(4).trim() : null; };
  const shortLink = u => u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
  const STEP = 150; let made = 0;
  /** the source ids of a cell's works (manifest.baked.ids: 5-byte unsigned integers in members order, sharded), or null */
  async function cellIds(cell, n) {
    const B = getB(), I = B.manifest?.baked?.ids; if (!I?.shards?.length || !n) return null;
    const st = await B.memberStart(cell), rb = I.record_bytes || 5, out = new Array(n); let a = st * rb, end = (st + n) * rb, k = 0, base = 0, parts = [];
    for (const sh of I.shards) {
      const lo = Math.max(a, base), hi = Math.min(end, base + sh.bytes);
      if (lo < hi) parts.push(fetch(B.base + sh.file, { headers: { Range: `bytes=${lo - base}-${hi - base - 1}` } }).then(r => { if (r.status !== 206) throw new Error(`ids: HTTP ${r.status}`); return r.arrayBuffer(); }));
      base += sh.bytes;
    }
    const bufs = await Promise.all(parts), all = new Uint8Array(n * rb); let o = 0; for (const b of bufs) { all.set(new Uint8Array(b), o); o += b.byteLength; }
    if (o !== n * rb) return null;
    for (; k < n; k++) { const p = k * rb; out[k] = all[p] + all[p + 1] * 256 + all[p + 2] * 65536 + all[p + 3] * 16777216 + all[p + 4] * 4294967296; }
    return out;
  }
  function more() {
    if (!open?.recs) return;
    const B = getB(), coll = B.collections[0], F = B.info?.collections?.[coll?.key]?.fields || [];
    const tf = F.find(f => f.key === 't') || F.find(f => !f.link) || { key: 't' }, end = Math.min(open.recs.length, made + STEP), frag = document.createDocumentFragment();
    const fa = getFacet();
    for (let i = made; i < end; i++) {
      const r = open.recs[i] || {}, li = document.createElement('li'), t = document.createElement('div'); t.className = 'l-t';
      if (fa && !fa.inRange(r)) li.className = 'out';
      t.textContent = r[tf.key] ? String(r[tf.key]) : 'Untitled'; if (!r[tf.key]) t.classList.add('none'); li.append(t);
      const m = document.createElement('div'); m.className = 'l-m';
      for (const f of F) {
        if (f === tf) continue; const v = r[f.key]; if (v === undefined || v === null || v === '') continue;
        const text = Array.isArray(v) ? v.join(', ') : String(v), it = document.createElement('span'); it.className = 'l-f';
        const k = document.createElement('span'); k.className = 'k'; k.textContent = f.label || f.key; it.append(k, ' ');
        const href = f.link ? linkOf(text) : null;
        if (href) {
          const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = shortLink(href).replace(/^doi\.org\//, ''); it.append(a);
          const smrHome = B.manifest?.search?.smr_home;
          if (smrHome && !open.ids && /^https?:\/\/doi\.org\//i.test(href)) {      // with ids every work gets its links on the line below
            const doi = href.replace(/^https?:\/\/doi\.org\//i, '');
            const sa = document.createElement('a'); sa.href = `${smrHome}/?work=${encodeURIComponent(doi)}`; sa.target = '_blank'; sa.rel = 'noopener noreferrer'; sa.textContent = 'SMR ↗'; sa.title = 'Open on ScienceMadeReadable';
            it.append(' · ', sa);
          }
        }
        else it.append(text);
        m.append(it);
      }
      if (m.childNodes.length) li.append(m);
      const id = open.ids?.[i], LK = B.manifest?.baked?.ids?.links || [];
      if (id && LK.length) {                                  // a line of links for every work, whether or not it has a DOI
        const ln = document.createElement('div'); ln.className = 'l-m l-links';
        for (const k of LK) { const a = document.createElement('a'); a.href = k.url.replace('{id}', id); a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = `${k.label} ↗`; if (k.title) a.title = k.title; ln.append(a); }
        li.append(ln);
      }
      frag.append(li);
    }
    rows.append(frag); made = end;
  }
  rows.addEventListener('scroll', () => { if (open && made < (open.recs?.length || 0) && rows.scrollTop + rows.clientHeight > rows.scrollHeight - 800) more(); }, { passive: true });

  /** with a filter on: how many of the cell's works are inside it, and a switch to list only those */
  let only = false;
  function head(cell) {
    const d = describe(cell), fa = getFacet(), hits = fa && open?.recs ? open.recs.filter(r => fa.inRange(r)).length : null;
    $('.l-title').textContent = d.title; $('.l-path').replaceChildren(...d.path);
    $('.l-count').textContent = fa && hits !== null ? `${hits.toLocaleString('en-US')} of ${d.count} in ${fa.text}` : d.count;
    $('.l-only').hidden = !fa || hits === null; $('.l-only').classList.toggle('on', only); root.classList.toggle('only', only && !!fa);
    window.hexmap && (window.hexmap.listFacet = fa && hits !== null ? { n: hits, total: open.recs.length } : null);
  }
  async function show(cell) {
    const g = ++gen; head(cell);
    rows.replaceChildren(); rows.scrollTop = 0; made = 0;
    const note = document.createElement('li'); note.className = 'l-note'; note.textContent = 'Loading…'; rows.append(note);
    if (!open) { root.classList.add('open'); root.setAttribute('aria-hidden', 'false'); history.pushState({ hex: 'list' }, '', location.hash); }
    open = { cell, recs: null };
    let recs;
    const idsP = Promise.resolve().then(() => getB().cellInfo(cell)).then(r => cellIds(cell, r?.length || 0)).catch(() => null);
    try { recs = await getB().cellInfo(cell); } catch (e) { if (g === gen) note.textContent = 'Could not load this cell: ' + e.message; return; }
    if (g !== gen || !open) return;
    if (!recs?.length) { note.textContent = 'No records for this cell.'; return; }
    const ids = await idsP; if (g !== gen) return;
    open.recs = recs; open.ids = ids; rows.replaceChildren(); more(); head(cell);        // the header again: the cell's text may have arrived meanwhile
    window.hexmap && (window.hexmap.listShown = { cell, n: recs.length, rows: made });
  }
  function close(fromHistory = false) {
    if (!open) return; const was = open.cell; open = null; gen++;
    root.classList.remove('open'); root.setAttribute('aria-hidden', 'true'); window.hexmap && (window.hexmap.listShown = null);
    if (!fromHistory) { ours++; history.back(); }
    onClose?.(was);
  }
  /** the header again (the cell's text arrived); rows = true: the filter changed, so mark the rows again too */
  const refresh = (rowsToo = false) => { if (!open) return; if (rowsToo && open.recs) { const fa = getFacet(); [...rows.children].forEach((li, i) => li.classList.toggle('out', !!fa && !fa.inRange(open.recs[i] || {}))); } head(open.cell); };
  return { show, close: () => close(), refresh, get open() { return open; } };
}
