/** book: a cell opened as a sheet of its pictures you scroll through (lazy: cards are made as you scroll, thumbnails
 *  fetched as cards come into view), with previous / next cell so you can leaf through a territory, and one picture
 *  at a time, large. Back closes the large picture, then the book (each adds a history entry), as do Esc, × and a tap
 *  outside. Feel copied from visualizer/world3d/sheet.js. */

export function createBook({ root, getB, describe, onStep, onClose, getLit = () => null }) {
  let open = null, ours = 0, depth = 0;
  const STEP = 120;
  root.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">
    <header><div class="where"><div class="b-path"></div><div class="b-count"></div><div class="b-adds"><span class="b-adds-t"></span><button class="b-only small">Only additions</button><button class="b-first small">First addition</button></div></div>
      <div class="b-nav"><button class="b-prev" aria-label="Previous cell">‹ cell</button><button class="b-next" aria-label="Next cell">cell ›</button>
      <button class="b-x icon" aria-label="Close">×</button></div></header>
    <div class="b-grid"></div></div>
    <div class="viewer" hidden><button class="v-x icon" aria-label="Back to the book">×</button><button class="v-prev icon nav" aria-label="Previous">‹</button>
      <figure><img alt=""><figcaption></figcaption><div class="info"></div></figure><button class="v-next icon nav" aria-label="Next">›</button></div>`;
  const $ = s => root.querySelector(s), grid = $('.b-grid'), viewer = $('.viewer'), sheet = $('.sheet');
  let onlyAdds = false;
  $('.b-only').onclick = () => { onlyAdds = !onlyAdds; $('.b-only').classList.toggle('on', onlyAdds); if (open) rebuild(); };
  $('.b-first').onclick = () => { if (!open?.list) return; const i = open.list.findIndex(it => it.coll); if (i < 0) return; while (open.made <= i) more(); grid.children[i]?.scrollIntoView({ block: 'start' }); };
  $('.b-x').onclick = () => close(); $('.b-prev').onclick = () => onStep(-1); $('.b-next').onclick = () => onStep(1);
  root.addEventListener('click', e => { if (e.target === root) close(); });
  $('.v-x').onclick = () => closeViewer(); $('.v-prev').onclick = e => { e.stopPropagation(); step(-1); }; $('.v-next').onclick = e => { e.stopPropagation(); step(1); };
  viewer.addEventListener('click', e => { if (e.target === viewer) closeViewer(); });
  { let sx = 0, sy = 0; viewer.addEventListener('pointerdown', e => { sx = e.clientX; sy = e.clientY; });
    viewer.addEventListener('pointerup', e => { const dx = e.clientX - sx, dy = e.clientY - sy; if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) step(dx < 0 ? 1 : -1); else if (Math.abs(dy) > 90) closeViewer(); }); }
  addEventListener('keydown', e => {
    if (!open) return;
    if (!viewer.hidden) { if (e.key === 'ArrowRight') step(1); else if (e.key === 'ArrowLeft') step(-1); else if (e.key === 'Escape') closeViewer(); else return; }
    else if (e.key === 'Escape') close(); else if (e.key === 'ArrowRight' || e.key === ']') onStep(1); else if (e.key === 'ArrowLeft' || e.key === '[') onStep(-1); else return;
    e.preventDefault(); e.stopImmediatePropagation();
  }, true);
  addEventListener('popstate', () => {
    if (ours > 0) { ours--; return; }
    if (!open) return;
    if (!viewer.hidden) { depth = 1; closeViewer(true); } else { depth = 0; close(true); }
  });

  // thumbnails: a small queue, newest book only
  let gen = 0, busy = 0; const queue = [];
  // newest requests first; a card that has left the view by the time its turn comes is skipped (it asks again when it returns)
  const near = el => { const g = grid.getBoundingClientRect(), r = el.getBoundingClientRect(); return r.bottom > g.top - 600 && r.top < g.bottom + 600; };
  const pump = () => { while (busy < 6 && queue.length) { const j = queue.pop(); if (j.gen !== gen) continue;
    const card = j.img.parentNode; if (card && !near(card)) { card.dataset.loaded = ''; continue; } busy++;
    getB().fetchThumb(j.ref).then(b => { if (b && j.gen === gen) { const u = URL.createObjectURL(b); j.img.src = u; j.img.onload = () => { j.img.parentNode?.classList.add('in'); URL.revokeObjectURL(u); }; } })
      .catch(() => {}).finally(() => { busy--; pump(); }); } };
  // thumbnails load as cards come near the view and are released once they are far from it, so a 40,000-picture
  // book scrolled thousands deep keeps only a few hundred decoded images
  const far = new IntersectionObserver(es => { for (const e of es) if (!e.isIntersecting) { const img = e.target.querySelector('img'); if (img?.src) { img.removeAttribute('src'); e.target.classList.remove('in'); e.target.dataset.loaded = ''; } } }, { root: grid, rootMargin: '2500px' });
  const io = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting && !e.target.dataset.loaded) { e.target.dataset.loaded = '1'; queue.push({ ref: +e.target.dataset.ref, img: e.target.querySelector('img'), gen }); pump(); } }, { root: grid, rootMargin: '300px' });
  window.hexmap && (window.hexmap.bookImgs = () => grid.querySelectorAll('.card img[src]').length);

  async function show(cell) {
    const g = ++gen; queue.length = 0; io.disconnect(); far.disconnect();
    const d = describe(cell);
    $('.b-path').replaceChildren(...d.path); $('.b-count').textContent = d.count;
    $('.b-prev').disabled = !d.hasPrev; $('.b-next').disabled = !d.hasNext;
    grid.replaceChildren(); grid.scrollTop = 0;
    if (!open) { root.classList.add('open'); root.setAttribute('aria-hidden', 'false'); history.pushState({ hex: 'book' }, '', location.hash); depth = 1; }
    open = { cell, list: null, made: 0 };
    let m;
    try { m = await getB().members(cell); } catch (e) { grid.textContent = 'Could not load: ' + e.message; return; }
    if (g !== gen) return;
    const ord = Array.from({ length: m.n }, (_, k) => k).sort((a, b) => m.slot[a] - m.slot[b] || a - b);   // similar pictures together
    open.all = ord.map(k => ({ ref: m.ref[k], coll: m.coll[k], k }));
    // additions in this cell, by collection; are they one run in the book's order? (reported to the page)
    const by = new Map(); let first = -1, last = -1;
    open.all.forEach((it, i) => { if (!it.coll) return; by.set(it.coll, (by.get(it.coll) || 0) + 1); if (first < 0) first = i; last = i; });
    const nAdd = [...by.values()].reduce((a, b) => a + b, 0);
    open.adds = { n: nAdd, by, contiguous: nAdd === 0 || last - first + 1 === nAdd };
    window.hexmap && (window.hexmap.bookAdds = { n: nAdd, total: m.n, contiguous: open.adds.contiguous, first });
    rebuild(); window.hexmap && (window.hexmap.bookShown = () => open?.made);
  }
  /** additions line and dimming follow the map's mode (Light the additions or a collection switched off) */
  function applyLit() {
    const L = getLit(), on = !!L && (L.mode === 1 || L.off.size > 0) && open?.adds?.n > 0, B = getB();
    sheet.classList.toggle('lit', on); $('.b-adds').hidden = !on;
    if (!on) return;
    const names = [...open.adds.by.entries()].sort((a, b) => b[1] - a[1]).map(([id, n]) => (open.adds.by.size > 1 ? `${B.collections.find(c => c.id === id)?.name} ${n.toLocaleString('en-US')}` : B.collections.find(c => c.id === id)?.name));
    $('.b-adds-t').textContent = `${open.adds.n.toLocaleString('en-US')} of ${open.all.length.toLocaleString('en-US')} are additions: ${names.join(', ')}`;
    for (const c of grid.children) c.classList.toggle('offc', !!L.off.size && L.off.has(B.collections.find(x => x.id === +c.dataset.coll)?.key));
  }
  function rebuild() {
    const L = getLit(), lit = !!L && (L.mode === 1 || L.off.size > 0);
    open.list = lit && onlyAdds ? open.all.filter(it => it.coll) : open.all; open.made = 0;
    queue.length = 0; io.disconnect(); far.disconnect(); grid.replaceChildren(); grid.scrollTop = 0; gen++;
    more(); applyLit();
  }
  function more() {
    if (!open?.list) return;
    const end = Math.min(open.list.length, open.made + STEP);
    for (let i = open.made; i < end; i++) {
      const it = open.list[i], c = document.createElement('div'); c.className = 'card' + (it.coll ? ' added' : ''); c.dataset.ref = it.ref; c.dataset.coll = it.coll;
      if (it.coll) c.style.setProperty('--c', getB().collections.find(x => x.id === it.coll)?.colour || '#888');
      c.append(document.createElement('img')); c.onclick = () => openViewer(i); grid.append(c); io.observe(c); far.observe(c);
    }
    open.made = end;
  }
  let rescan = 0; grid.addEventListener('scroll', () => { clearTimeout(rescan); rescan = setTimeout(() => { for (const c of grid.querySelectorAll('.card:not([data-loaded="1"])')) if (near(c)) { c.dataset.loaded = '1'; queue.push({ ref: +c.dataset.ref, img: c.querySelector('img'), gen }); } pump(); }, 120); }, { passive: true });
  grid.addEventListener('scroll', () => { if (open && open.made < (open.list?.length || 0) && grid.scrollTop + grid.clientHeight > grid.scrollHeight - 900) more(); }, { passive: true });

  let vAt = 0, vGen = 0;
  /** the picture's information: collection (colour mark), then its fields labelled from manifest.info.fields */
  const info = viewer.querySelector('.info');
  // a value cut at two lines: tap (or hover, via its title) shows the whole text in a box over the panel
  info.addEventListener('click', e => {
    const v = e.target.closest('.v.cut'), pop = info.querySelector('.pop'); e.stopPropagation();
    if (pop) { pop.remove(); if (!v || pop.dataset.for === v.textContent) return; }
    if (!v) return;
    const p = document.createElement('div'); p.className = 'pop'; p.textContent = v.textContent; p.dataset.for = v.textContent; info.append(p);
  });
  function showInfo(it, c, g) {
    const B = getB(), coll = c || B.collections[0], meta = B.info?.collections?.[coll?.key], F = meta?.fields || [];
    const head = document.createElement('div'); head.className = 'src';
    head.innerHTML = `<span class="dot"></span><span class="nm"></span>`; head.querySelector('.dot').style.background = coll?.colour || '#888'; head.querySelector('.nm').textContent = meta?.name || coll?.name || '';
    if (coll?.commercial_ok === false) { const t = document.createElement('span'); t.className = 'nc'; t.textContent = 'non-commercial'; head.append(t); }
    info.replaceChildren(head); info.classList.add('loading'); window.hexmap && (window.hexmap.infoShown = null);
    // room reserved from the collection's field table (2 lines per text field, 1 per link), so pictures of one
    // collection never move the layout and the panel never scrolls; the picture above gives way on small screens
    const LINE = 15, GAP = 3, need = 24 + F.reduce((n, f) => n + (f.link ? LINE : 2 * LINE) + GAP, 0);
    viewer.style.setProperty('--info-h', `${need}px`);
    if (!B.info) { info.classList.remove('loading'); return; }
    B.fetchInfo(open.cell, it.k).then(r => {
      if (g !== vGen) return; info.classList.remove('loading'); const dl = document.createElement('dl'), shown = [];
      for (const f of F) {
        const v = r?.[f.key]; if (v === undefined || v === null || v === '') continue;
        const dt = document.createElement('dt'); dt.textContent = f.label || f.key;
        const dd = document.createElement('dd'), text = Array.isArray(v) ? v.join(', ') : String(v);
        if (f.link) { const a = document.createElement('a'); a.href = text; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = shortUrl(text); dd.append(a); }
        else { const sp = document.createElement('span'); sp.className = 'v'; sp.textContent = text; sp.title = text; dd.append(sp); }
        dl.append(dt, dd); shown.push(f.key);
      }
      info.append(dl);
      for (const sp of dl.querySelectorAll('.v')) if (sp.scrollHeight > sp.clientHeight + 1) sp.classList.add('cut');      // clamped: tap shows it all
      window.hexmap && (window.hexmap.infoShown = { coll: coll?.key, shown, rec: r });
    }).catch(() => { if (g === vGen) info.classList.remove('loading'); });
  }
  const shortUrl = u => { try { const x = new URL(u); return x.hostname.replace(/^www\./, '') + (x.pathname.length > 1 ? x.pathname.slice(0, 28) + (x.pathname.length > 28 ? '…' : '') : ''); } catch { return u.slice(0, 40); } };
  function openViewer(i) {
    if (!open?.list) return;
    if (viewer.hidden) { viewer.hidden = false; history.pushState({ hex: 'viewer' }, '', location.hash); depth = 2; }
    vAt = i; const g = ++vGen, it = open.list[i], img = viewer.querySelector('img'); img.removeAttribute('src');
    const c = getB().collections.find(x => x.id === it.coll);
    viewer.querySelector('figcaption').textContent = `${(i + 1).toLocaleString('en-US')} of ${open.list.length.toLocaleString('en-US')}`;
    getB().fetchThumb(it.ref).then(b => { if (b && g === vGen) { img.src = URL.createObjectURL(b); } });
    showInfo(it, c, g);
    window.hexmap && (window.hexmap.viewerAt = i);
  }
  const step = d => { if (!open?.list) return; const i = Math.max(0, Math.min(open.list.length - 1, vAt + d)); if (i >= open.made) more(); openViewer(i); };
  function closeViewer(fromHistory = false) {
    if (viewer.hidden) return; viewer.hidden = true;
    if (!fromHistory) { ours++; history.back(); } depth = 1;
  }
  function close(fromHistory = false) {
    if (!open) return;
    const back = fromHistory ? 0 : depth; viewer.hidden = true;
    root.classList.remove('open'); root.setAttribute('aria-hidden', 'true'); gen++; io.disconnect(); far.disconnect(); const was = open.cell; open = null; depth = 0;
    if (back) { ours++; history.go(-back); }
    onClose?.(was);
  }
  return { openMember: k => { const i = open?.list?.findIndex(it => it.k === k) ?? -1; if (i >= 0) { while (open.made <= i) more(); openViewer(i); } return i; }, refreshLit: () => { if (open?.all) { if (onlyAdds && !(getLit()?.mode === 1 || getLit()?.off.size)) rebuild(); else applyLit(); } }, show, close: () => close(), openViewer: i => openViewer(i), get open() { return open; } };
}
