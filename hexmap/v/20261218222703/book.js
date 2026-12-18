/** book: a cell opened as a sheet of its pictures you scroll through (lazy: cards are made as you scroll, thumbnails
 *  fetched as cards come into view), with previous / next cell so you can leaf through a territory, and one picture
 *  at a time, large. Back closes the large picture, then the book (each adds a history entry), as do Esc, × and a tap
 *  outside. Feel copied from visualizer/world3d/sheet.js. */

export function createBook({ root, getB, describe, onStep, onClose, getLit = () => null, colourOf = () => null, nounOf = () => ['picture', 'pictures'] }) {
  // a collection's colour exists only while the map is coloured by collection (main.js: the set palette); else none
  let open = null, ours = 0, depth = 0;
  const STEP = 120;
  root.innerHTML = `<div class="sheet" role="dialog" aria-modal="true">
    <header><div class="where"><div class="b-path"></div><div class="b-count"></div><div class="b-adds"><span class="b-adds-t"></span><button class="b-only small">Only additions</button><button class="b-first small">First addition</button></div></div>
      <div class="b-nav"><button class="b-prev" aria-label="Previous cell">‹ cell</button><button class="b-next" aria-label="Next cell">cell ›</button>
      <button class="b-x icon" aria-label="Close">×</button></div></header>
    <div class="b-grid"></div></div>
    <div class="viewer" hidden><button class="v-x icon" aria-label="Back to the book">×</button><button class="v-prev icon nav" aria-label="Previous">‹</button>
      <figure><div class="vframe"><img alt=""><div class="vfail" hidden><span class="cf-t"></span><span class="cf-n"></span></div></div><figcaption></figcaption><div class="info"></div></figure><button class="v-next icon nav" aria-label="Next">›</button></div>`;
  const $ = s => root.querySelector(s), grid = $('.b-grid'), viewer = $('.viewer'), sheet = $('.sheet');
  let onlyAdds = false;
  // what the book highlights: additions (Light the additions, or a collection switched off), pictures in a facet range
  // (values from the info records), or with both on, additions in range. Others are dimmed; Only / First use the same test.
  const litOn = L => !!L && (L.mode === 1 || L.off.size > 0 || !!L.facet);
  // one rule with the map: a picture is a hit when it is from a selected collection (an added collection not switched
  // off); with a facet range, a selected addition in range (or any picture in range when additions are not lit)
  const keyOf = id => getB().collections.find(c => c.id === id)?.key;
  const selOf = (L, it) => !!it.coll && !L?.off?.has(keyOf(it.coll));
  const hitOf = (L, it) => (L?.facet ? (L.mode !== 1 || selOf(L, it)) && L.facet.inRange(it.v) : selOf(L, it));
  async function loadVals() {
    const L = getLit(); if (!open?.all || !L?.facet || open.fv === L.facet) return;
    const o = open, f = L.facet, vals = await L.values(o.cell).catch(() => null); if (open !== o || getLit()?.facet !== f) return;
    for (const it of o.all) it.v = vals?.[it.k]; o.fv = f;
  }
  $('.b-only').onclick = () => { onlyAdds = !onlyAdds; $('.b-only').classList.toggle('on', onlyAdds); if (open) rebuild(); };
  // First: scroll the sheet to the first picture of the selection (making the cards up to it) and flash it, so it visibly
  // does something even when that picture is already on screen (pictures of updates come after the base's in a cell)
  $('.b-first').onclick = () => { if (!open?.list) return; const L = getLit(), i = open.list.findIndex(it => hitOf(L, it)); if (i < 0) return; while (open.made <= i) more();
    const c = grid.children[i]; if (!c) return; c.scrollIntoView({ block: 'center', behavior: 'smooth' }); c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash'); window.hexmap && (window.hexmap.bookFirst = i); };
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

  // image URL helper for sparse-thumb maps (e.g. TreeOfLife 233M, ReLAION 514M): when a member has no local WebP in
  // the representative store, fall back to its external image URL (`u` / `url` / `image_url`) from baked/info/.
  const INAT_ORIG = /^(https?:\/\/inaturalist-open-data\.s3\.amazonaws\.com\/photos\/\d+\/)original(\.[a-zA-Z0-9]+)$/;
  const isHttpUrl = s => typeof s === 'string' && (s.startsWith('https://') || s.startsWith('http://'));
  const imgUrlCandidates = (rec, mode = 'card') => {
    if (!rec) return [];
    const raw = isHttpUrl(rec.u) ? rec.u : isHttpUrl(rec.url) ? rec.url : isHttpUrl(rec.image_url) ? rec.image_url : '';
    if (!raw) return [];
    const out = [], add = u => { if (u && !out.includes(u)) out.push(u); };
    const m = raw.match(INAT_ORIG);
    if (m) {
      if (mode === 'card') { add(`${m[1]}small${m[2]}`); add(`${m[1]}medium${m[2]}`); }
      else { add(`${m[1]}medium${m[2]}`); add(`${m[1]}large${m[2]}`); }
    }
    // on HTTPS pages try upgrading plain http:// museum/herbarium links first so browsers do not block mixed content
    if (location.protocol === 'https:' && raw.startsWith('http://')) add('https://' + raw.slice(7));
    add(raw);
    return out;
  };
  const labelOf = rec => {
    if (!rec) return '';
    const t = rec.t || rec.title || rec.sn || rec.caption || '';
    const sn = rec.sn && rec.sn !== t ? rec.sn : '';
    return t ? (sn ? `${t} · ${sn}` : String(t)) : '';
  };
  // a picture from its own site: each candidate in turn; an error, no answer in 9 s or a 1-pixel answer is a failure
  const loadExternalImg = (img, urls, { onOk, onFail } = {}) => {
    let idx = 0, t = 0;
    const next = () => {
      clearTimeout(t);
      if (idx >= urls.length) { img.onload = img.onerror = null; img.removeAttribute('src'); onFail?.(); return; }
      img.referrerPolicy = 'no-referrer'; img.decoding = 'async';
      img.onload = () => { clearTimeout(t); if (img.naturalWidth < 8) { idx++; return next(); } img.onload = img.onerror = null; onOk?.(); };
      img.onerror = () => { idx++; next(); };
      t = setTimeout(() => { idx++; next(); }, 9000);
      img.src = urls[idx];
    };
    next();
  };
  const hostOf = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return ''; } };
  /** a picture that cannot be shown: its title or name in its place (two lines), and a note saying so, with the site it
   *  was to come from when it was a link; the card still opens the large view with its information */
  const markFail = (card, rec, urls = []) => {
    if (!card) return; card.classList.remove('wait', 'in'); card.classList.add('noimg');
    let f = card.querySelector('.card-fail'); if (!f) { f = document.createElement('span'); f.className = 'card-fail'; f.innerHTML = '<span class="cf-t"></span><span class="cf-n"></span>'; card.append(f); }
    const t = labelOf(rec || {}), host = urls.length ? hostOf(urls[urls.length - 1]) : '';
    f.querySelector('.cf-t').textContent = t; f.querySelector('.cf-t').hidden = !t;
    f.querySelector('.cf-n').textContent = host ? `Picture unavailable · ${host}` : 'Picture unavailable';
    card.title = [t, host ? `picture unavailable from ${host}` : 'picture unavailable'].filter(Boolean).join(' · ');
  };

  // thumbnails: a small queue, newest book only (local WebPs first, else lazy external URL from cellInfo)
  let gen = 0, busy = 0; const queue = [];
  // newest requests first; a card that has left the view by the time its turn comes is skipped (it asks again when it returns)
  const near = el => { const g = grid.getBoundingClientRect(), r = el.getBoundingClientRect(); return r.bottom > g.top - 600 && r.top < g.bottom + 600; };
  const setCardCaption = (card, rec) => {
    if (!card || !rec) return;
    const lbl = labelOf(rec); if (!lbl) return;
    let el = card.querySelector('.card-lbl');
    if (!el) { el = document.createElement('span'); el.className = 'card-lbl'; card.append(el); }
    el.textContent = lbl; card.title = lbl;
  };
  const pump = () => { while (busy < 8 && queue.length) { const j = queue.pop(); if (j.gen !== gen) continue;
    const card = j.img.parentNode; if (card && !near(card)) { card.dataset.loaded = ''; continue; } busy++;
    card?.classList.add('wait');                              // a quiet shimmer while its picture is on the way (from the store or its own site)
    const done = () => { busy--; card?.classList.remove('wait'); pump(); };
    const B = getB();
    const tryExternal = async () => {
      if (j.gen !== gen || !open) return done();
      let recs = open.recs;
      if (!recs && open.recsP) recs = await open.recsP.catch(() => null);
      if (j.gen !== gen || !open) return done();
      const rec = recs?.[j.k];
      setCardCaption(card, rec);
      const urls = imgUrlCandidates(rec, 'card');
      if (!urls.length) { markFail(card, rec); return done(); }
      loadExternalImg(j.img, urls, {
        onOk: () => { if (j.gen === gen) { card?.classList.remove('noimg'); card?.querySelector('.card-fail')?.remove(); card?.classList.add('in', 'ext'); } done(); },
        onFail: () => { if (j.gen === gen) markFail(card, rec, urls); done(); },
      });
    };
    if (B.refPlace(j.ref)) {
      B.fetchThumb(j.ref).then(b => {
        if (j.gen !== gen) return done();
        if (open?.recs?.[j.k]) setCardCaption(card, open.recs[j.k]);
        if (b) {
          const u = URL.createObjectURL(b);
          j.img.onload = () => { j.img.parentNode?.classList.add('in', 'local'); URL.revokeObjectURL(u); done(); };
          j.img.onerror = () => { URL.revokeObjectURL(u); tryExternal(); };
          j.img.src = u;
        } else tryExternal();
      }).catch(() => tryExternal());
    } else {
      tryExternal();
    }
  } };
  // thumbnails load as cards come near the view and are released once they are far from it, so a 40,000-picture
  // book scrolled thousands deep keeps only a few hundred decoded images
  const far = new IntersectionObserver(es => { for (const e of es) if (!e.isIntersecting) { const img = e.target.querySelector('img'); if (img?.src) { img.onload = img.onerror = null; img.removeAttribute('src'); e.target.classList.remove('in'); e.target.dataset.loaded = ''; } } }, { root: grid, rootMargin: '2500px' });
  const io = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting && !e.target.dataset.loaded) { e.target.dataset.loaded = '1'; queue.push({ ref: +e.target.dataset.ref, k: +e.target.dataset.k, img: e.target.querySelector('img'), gen }); pump(); } }, { root: grid, rootMargin: '300px' });
  window.hexmap && (window.hexmap.bookImgs = () => grid.querySelectorAll('.card img[src]').length);

  async function show(cell) {
    const g = ++gen; queue.length = 0; io.disconnect(); far.disconnect();
    const d = describe(cell);
    $('.b-path').replaceChildren(...d.path); $('.b-count').textContent = d.count;
    $('.b-prev').disabled = !d.hasPrev; $('.b-next').disabled = !d.hasNext;
    grid.replaceChildren(); grid.scrollTop = 0;
    if (!open) { root.classList.add('open'); root.setAttribute('aria-hidden', 'false'); history.pushState({ hex: 'book' }, '', location.hash); depth = 1; }
    const B = getB();
    const recsP = B.info ? B.cellInfo(cell).catch(() => null) : Promise.resolve(null);
    open = { cell, list: null, made: 0, recs: null, recsP };
    recsP.then(r => { if (g !== gen || !open) return; open.recs = r; for (const c of grid.children) { const rec = r?.[+c.dataset.k]; if (rec) setCardCaption(c, rec); } });
    let m;
    try { m = await B.members(cell); } catch (e) { grid.textContent = 'Could not load: ' + e.message; return; }
    if (g !== gen) return;
    // Pin members that have locally stored thumbnails first (e.g. 12 representative 256px WebPs), preserving slot order inside each group
    const hasLocal = k => (B.refPlace(m.ref[k]) ? 0 : 1);
    const ord = Array.from({ length: m.n }, (_, k) => k).sort((a, b) => hasLocal(a) - hasLocal(b) || m.slot[a] - m.slot[b] || a - b);
    open.all = ord.map(k => ({ ref: m.ref[k], coll: m.coll[k], k, local: !hasLocal(k) }));
    // additions in this cell, by collection; are they one run in the book's order? (reported to the page)
    const by = new Map(); let first = -1, last = -1;
    open.all.forEach((it, i) => { if (!it.coll) return; by.set(it.coll, (by.get(it.coll) || 0) + 1); if (first < 0) first = i; last = i; });
    const nAdd = [...by.values()].reduce((a, b) => a + b, 0);
    open.adds = { n: nAdd, by, contiguous: nAdd === 0 || last - first + 1 === nAdd };
    window.hexmap && (window.hexmap.bookAdds = { n: nAdd, total: m.n, contiguous: open.adds.contiguous, first });
    await loadVals(); if (g !== gen) return;
    rebuild(); window.hexmap && (window.hexmap.bookShown = () => open?.made);
  }
  /** the highlight line and dimming follow the map: Light the additions, a collection switched off, a facet range */
  function applyLit() {
    const L = getLit(), B = getB(), fOn = !!L?.facet, addOn = !!L && (L.mode === 1 || L.off.size > 0) && open?.adds?.n > 0, on = fOn || addOn;
    sheet.classList.toggle('lit', on); $('.b-adds').hidden = !on;
    if (!on) return;
    if (fOn) {
      const ready = open.fv === L.facet, n = ready ? open.all.filter(it => hitOf(L, it)).length : 0;
      $('.b-adds-t').textContent = ready ? `${n.toLocaleString('en-US')} of ${open.all.length.toLocaleString('en-US')}${L.mode === 1 ? ' additions' : ''} in ${L.facet.text}` : `Counting ${nounOf()[1]} in ${L.facet.text}…`;
      $('.b-only').textContent = 'Only in range'; $('.b-first').textContent = 'First in range';
      window.hexmap && (window.hexmap.bookFacet = ready ? { n, total: open.all.length } : null);
    } else {
      // the numbers of the selection only: "12 of 340 are from Prelinger Archives"
      const sel = [...open.adds.by.entries()].filter(([id]) => !L.off.has(keyOf(id))).sort((a, b) => b[1] - a[1]), n = sel.reduce((a, e) => a + e[1], 0);
      const names = sel.map(([id, k]) => (sel.length > 1 ? `${B.collections.find(c => c.id === id)?.name} ${k.toLocaleString('en-US')}` : B.collections.find(c => c.id === id)?.name));
      $('.b-adds-t').textContent = n ? `${n.toLocaleString('en-US')} of ${open.all.length.toLocaleString('en-US')} from ${L.subset ? names.join(', ') : `additions: ${names.join(', ')}`}` : `None of ${open.all.length.toLocaleString('en-US')} are from ${L.selName || 'the selected collections'}`;
      const what = L.subset ? (L.selName && L.selName !== 'the selected collections' ? L.selName : 'selected collections') : 'additions';
      $('.b-only').textContent = `Only ${what}`; $('.b-first').textContent = `First of ${what}`;
      $('.b-first').disabled = !n; $('.b-first').title = n ? 'Scroll to the first of them and mark it' : `This cell holds none of ${what}`; $('.b-only').disabled = !n;
      window.hexmap && (window.hexmap.bookSel = { n, total: open.all.length, by: Object.fromEntries(sel.map(([id, k]) => [keyOf(id), k])) });
    }
    const kids = grid.children;
    for (let i = 0; i < kids.length; i++) { const c = kids[i], it = open.list[i]; c.classList.toggle('hit', !!it && hitOf(L, it)); c.classList.toggle('offc', !!L.off.size && L.off.has(B.collections.find(x => x.id === +c.dataset.coll)?.key)); }
  }
  function rebuild() {
    const L = getLit(), lit = litOn(L);
    open.list = lit && onlyAdds ? open.all.filter(it => hitOf(L, it)) : open.all; open.made = 0;
    queue.length = 0; io.disconnect(); far.disconnect(); grid.replaceChildren(); grid.scrollTop = 0; gen++;
    more(); applyLit();
  }
  function more() {
    if (!open?.list) return;
    const end = Math.min(open.list.length, open.made + STEP);
    for (let i = open.made; i < end; i++) {
      const it = open.list[i], c = document.createElement('div'); c.className = 'card' + (it.coll ? ' added' : '') + (it.local ? ' has-local' : ''); c.dataset.ref = it.ref; c.dataset.coll = it.coll; c.dataset.k = it.k;
      if (it.coll) c.style.setProperty('--c', colourOf(it.coll) || 'var(--signal)');
      if (sheet.classList.contains('lit') && hitOf(getLit(), it)) c.classList.add('hit');
      c.append(document.createElement('img')); if (open.recs?.[it.k]) setCardCaption(c, open.recs[it.k]); c.onclick = () => openViewer(i); grid.append(c); io.observe(c); far.observe(c);
    }
    open.made = end;
  }
  let rescan = 0; grid.addEventListener('scroll', () => { clearTimeout(rescan); rescan = setTimeout(() => { for (const c of grid.querySelectorAll('.card:not([data-loaded="1"])')) if (near(c)) { c.dataset.loaded = '1'; queue.push({ ref: +c.dataset.ref, k: +c.dataset.k, img: c.querySelector('img'), gen }); } pump(); }, 120); }, { passive: true });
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
    head.innerHTML = `<span class="dot"></span><span class="nm"></span>`; const cc = colourOf(coll?.id); head.querySelector('.dot').style.background = cc || 'transparent'; head.querySelector('.dot').hidden = !cc; head.querySelector('.nm').textContent = meta?.name || coll?.name || '';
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
    vAt = i; const g = ++vGen, it = open.list[i], img = viewer.querySelector('img'); img.onload = img.onerror = null; img.removeAttribute('src');
    // a large picture that cannot load: its title and a note in the frame (the information below as always)
    const vf = viewer.querySelector('.vfail'); vf.hidden = true; viewer.classList.remove('failed');
    const vFail = (rec, urls = []) => { if (g !== vGen) return; img.removeAttribute('src'); const t = labelOf(rec || {}), host = urls.length ? hostOf(urls[urls.length - 1]) : '';
      vf.querySelector('.cf-t').textContent = t; vf.querySelector('.cf-t').hidden = !t; vf.querySelector('.cf-n').textContent = host ? `Picture unavailable · ${host}` : 'Picture unavailable'; vf.hidden = false; viewer.classList.add('failed'); window.hexmap && (window.hexmap.viewerFailed = { t, host }); };
    window.hexmap && (window.hexmap.viewerFailed = null);
    const B = getB(), c = B.collections.find(x => x.id === it.coll);
    viewer.querySelector('figcaption').textContent = `${(i + 1).toLocaleString('en-US')} of ${open.list.length.toLocaleString('en-US')}`;
    // the large picture: up to twice its store's size in CSS px (a 256 px thumbnail 512, never under 440; external URLs 560)
    const place = B.refPlace?.(it.ref);
    const spx = place?.px || 256; viewer.style.setProperty('--vmax', `${Math.max(440, 2 * spx)}px`);
    const loadExt = async () => {
      if (g !== vGen || !open) return;
      const rec = open.recs?.[it.k] ?? await (open.recsP ? open.recsP.then(r => r?.[it.k]) : B.fetchInfo(open.cell, it.k)).catch(() => null);
      if (g !== vGen) return;
      const urls = imgUrlCandidates(rec, 'viewer');
      if (urls.length) loadExternalImg(img, urls, { onFail: () => vFail(rec, urls) }); else vFail(rec);
    };
    if (place) {
      B.fetchThumb(it.ref).then(b => {
        if (g !== vGen) return;
        if (b) { const u = URL.createObjectURL(b); img.onload = () => URL.revokeObjectURL(u); img.onerror = () => { URL.revokeObjectURL(u); loadExt(); }; img.src = u; }
        else loadExt();
      }).catch(() => loadExt());
    } else loadExt();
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
  return { openMember: k => { const i = open?.list?.findIndex(it => it.k === k) ?? -1; if (i >= 0) { while (open.made <= i) more(); openViewer(i); } return i; }, refreshLit: async () => { if (!open?.all) return; const o = open; await loadVals(); if (open !== o) return; if (onlyAdds) rebuild(); else applyLit(); }, show, close: () => close(), openViewer: i => openViewer(i), get open() { return open; } };
}
