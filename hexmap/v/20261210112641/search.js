/** search: map-linked paper search powered by ScienceMadeReadable (ask.sciencemadereadable.com) with automatic
 *  OpenAlex API fallback, locating hits on this map via baked/work_locate/ (HTTP Range on sharded sorted blocks,
 *  or an optional Cloudflare Worker endpoint in config.locateUrl).
 *
 *  Credits & linking: every paper links back to ScienceMadeReadable (?work=...) and OpenAlex (openalex.org/W...),
 *  and each search offers a direct link to the query's full field map on ask.sciencemadereadable.com/map/<q>. */

import config from './config.js';
import { dataRootOf, fetchRange, fetchMaybeGz, resolveData, hexX, hexY } from './bundle.js';

const SMR_DEFAULT = 'https://api.sciencemadereadable.com/api/data';
const SMR_HOME = 'https://sciencemadereadable.com';
const SMR_ASK = 'https://ask.sciencemadereadable.com';
const OA_DEFAULT = 'https://api.openalex.org';
const OA_HOME = 'https://openalex.org';

const u64 = (dv, off) => dv.getUint32(off + 4, true) * 4294967296 + dv.getUint32(off, true);
const u40 = (dv, off) => dv.getUint32(off, true) + dv.getUint8(off + 4) * 4294967296;
const u24 = (dv, off) => dv.getUint8(off) | (dv.getUint8(off + 1) << 8) | (dv.getUint8(off + 2) << 16);
const widNum = s => { const m = /W(\d+)$/i.exec(String(s || '').trim()); return m ? Number(m[1]) : 0; };
const fmt = n => Number(n || 0).toLocaleString('en-US');

/** Binary search for the largest index i with arr[i] <= target (-1 if target < arr[0]). */
function upperBoundLE(arr, target) {
  let lo = 0, hi = arr.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    if (arr[mid] <= target) { ans = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  return ans;
}

/** Run async work over items with bounded concurrency. */
async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i], i);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

/** Per-bundle work_id -> { cell, q, r, x, y } locator (lazy-loaded on first search). */
function createLocator(B, extra = null) {
  const base = `${dataRootOf(B.name)}${B.name}/`;
  const idxRel = B.manifest.baked?.work_locate || extra;      // the bundle's own locator, else the map's (config.js maps[].search.workLocate)
  const workerUrl = config.locateUrl || B.manifest.search?.locate_url || null;
  let metaP = null;
  const blockCache = new Map();
  const CACHE_MAX = 256;

  async function ensureMeta() {
    if (!metaP) {
      metaP = (async () => {
        const idx = JSON.parse(new TextDecoder().decode(await fetchMaybeGz(resolveData(idxRel, base), 'work_locate')));
        const raw = await fetchMaybeGz(resolveData(idx.blocks_file, base), 'work_locate');
        const dv = new DataView(raw);
        const nBlocks = idx.n_blocks;
        const firstWids = new Float64Array(nBlocks);
        for (let i = 0; i < nBlocks; i++) firstWids[i] = u64(dv, i * 8);
        const shards = idx.shards.map(s => ({ ...s, url: resolveData(s.file, base) }));
        return { idx, firstWids, shards };
      })().catch(e => { metaP = null; throw e; });
    }
    return metaP;
  }

  function shardForBlock(shards, bi) {
    for (const s of shards) if (bi >= s.block_start && bi < s.block_start + s.blocks) return s;
    return null;
  }

  function searchBlock(buf, recBytes, wid) {
    const dv = new DataView(buf);
    const n = Math.floor(buf.byteLength / recBytes);
    let lo = 0, hi = n - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >>> 1;
      const off = mid * recBytes;
      const w = u40(dv, off);
      if (w === wid) {
        const cell = u24(dv, off + 5);
        const q = dv.getInt16(off + 8, true);
        const r = dv.getInt16(off + 10, true);
        return { cell, q, r, x: hexX(q, r), y: hexY(r) };
      }
      if (w < wid) lo = mid + 1;
      else hi = mid - 1;
    }
    return null;
  }

  async function locateMany(wids, signal) {
    const uniq = [...new Set(wids.filter(w => w > 0))];
    const out = new Map();
    if (!uniq.length) return out;

    // Optional Cloudflare Worker batch endpoint (1 round-trip in R2 production)
    if (workerUrl) {
      const res = await fetch(workerUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ bundle: B.name, ids: uniq }),
        signal,
      });
      if (!res.ok) throw new Error(`locate worker HTTP ${res.status}`);
      const data = await res.json();
      for (const [k, v] of Object.entries(data.found || {})) {
        if (!Array.isArray(v) || v.length < 3) continue;
        const [cell, q, r] = v;
        out.set(Number(k), { cell, q, r, x: hexX(q, r), y: hexY(r) });
      }
      return out;
    }

    if (!idxRel) return out;
    const { idx, firstWids, shards } = await ensureMeta();
    const byBlock = new Map();
    for (const wid of uniq) {
      if (wid < idx.min_work_id || wid > idx.max_work_id) continue;
      const bi = upperBoundLE(firstWids, wid);
      if (bi < 0) continue;
      let list = byBlock.get(bi);
      if (!list) byBlock.set(bi, list = []);
      list.push(wid);
    }
    const blocks = [...byBlock.keys()];
    await mapLimit(blocks, 12, async bi => {
      let buf = blockCache.get(bi);
      if (!buf) {
        const sh = shardForBlock(shards, bi);
        if (!sh) return;
        const off = (bi - sh.block_start) * idx.block_bytes;
        const end = Math.min(sh.bytes, off + idx.block_bytes);
        buf = await fetchRange(sh.url, off, end, 'work_locate', signal);
        if (!buf) return;
        blockCache.set(bi, buf);
        if (blockCache.size > CACHE_MAX) blockCache.delete(blockCache.keys().next().value);
      }
      for (const wid of byBlock.get(bi)) {
        const hit = searchBlock(buf, idx.record_bytes, wid);
        if (hit) out.set(wid, hit);
      }
    });
    return out;
  }

  return { locateMany };
}

/** Normalize a ScienceMadeReadable API paper result. */
function normSMR(r, rank, smrHome = SMR_HOME) {
  const wid = widNum(r.id);
  const doi = r.doi ? String(r.doi).replace(/^https?:\/\/doi\.org\//i, '') : null;
  const versionWids = (r.versions || []).map(v => widNum(v.id)).filter(Boolean);
  const authors = r.authors ? String(r.authors).split(/\s*\|\s*/).filter(Boolean) : [];
  return {
    rank,
    id: r.id || (wid ? `W${wid}` : ''),
    wid,
    versionWids,
    title: r.title || 'Untitled',
    year: r.year || null,
    venue: r.venue || null,
    authors: authors.slice(0, 3).join(', ') + (authors.length > 3 ? ` +${authors.length - 3}` : ''),
    citations: r.citations ?? null,
    type: r.type || null,
    doi,
    doiUrl: doi ? `https://doi.org/${doi}` : null,
    pdfUrl: r.pdf_url || null,
    openalexUrl: r.openalex || (wid ? `${OA_HOME}/W${wid}` : null),
    smrUrl: doi ? `${smrHome}/?work=${encodeURIComponent(doi)}` : (wid ? `${smrHome}/?work=W${wid}` : smrHome),
    smrReadable: !!r.smr,
    score: r.score ?? null,
    source: 'smr',
    loc: null,
  };
}

/** Normalize an OpenAlex API paper result. */
function normOA(r, rank, smrHome = SMR_HOME) {
  const wid = widNum(r.id);
  const id = wid ? `W${wid}` : String(r.id || '');
  const doi = r.doi ? String(r.doi).replace(/^https?:\/\/doi\.org\//i, '') : null;
  const auths = (r.authorships || []).map(a => a.author?.display_name).filter(Boolean);
  const venue = r.primary_location?.source?.display_name || null;
  return {
    rank,
    id,
    wid,
    versionWids: [],
    title: r.title || 'Untitled',
    year: r.publication_year || null,
    venue,
    authors: auths.slice(0, 3).join(', ') + (auths.length > 3 ? ` +${auths.length - 3}` : ''),
    citations: r.cited_by_count ?? null,
    type: r.type || null,
    doi,
    doiUrl: doi ? `https://doi.org/${doi}` : null,
    pdfUrl: r.open_access?.oa_url || r.primary_location?.pdf_url || null,
    openalexUrl: wid ? `${OA_HOME}/W${wid}` : null,
    smrUrl: doi ? `${smrHome}/?work=${encodeURIComponent(doi)}` : (wid ? `${smrHome}/?work=W${wid}` : smrHome),
    smrReadable: false,
    score: r.relevance_score ?? null,
    source: 'openalex',
    loc: null,
  };
}

async function fetchJSONTimed(url, signal, timeoutMs = 15000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort('timeout'), timeoutMs);
  const onAbort = () => ctl.abort(signal.reason);
  signal?.addEventListener('abort', onAbort);
  try {
    const res = await fetch(url, { signal: ctl.signal });
    if (!res.ok) {
      const err = new Error(`HTTP ${res.status}`);
      err.status = res.status;
      err.retryAfter = res.headers.get('retry-after');
      throw err;
    }
    return await res.json();
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', onAbort);
  }
}

export function createSearch({ root, getB, flyTo, fitBox, openCell, openPanel, onChange, toast, locateOf = () => null, onLocate = null }) {
  let provider = 'auto';        // 'auto' | 'smr' | 'openalex'
  let locator = null;
  let ctl = null;
  let results = [];
  let byCell = new Map();       // cell -> { cell, q, r, x, y, hits: [...] }
  let activeIdx = -1;
  let hoverIdx = -1;
  let lastQuery = '';
  let lastMode = '';            // 'search' | 'similar'
  const queryCache = new Map(); // cacheKey -> { items, providerUsed, apiMs, fallbackNote, modeLabel }

  // in the header bar: the box, then a drop-down (source, credit, results) while the box has focus or there are results
  root.innerHTML = `
    <form class="sr-form" autocomplete="off" role="search">
      <input class="sr-in" type="search" placeholder="Search papers… (/)" aria-label="Search papers by meaning or &quot;exact phrase&quot;">
      <button class="sr-go" type="submit">Go</button>
      <button class="sr-clr" type="button" title="Clear search results" aria-label="Clear search results" hidden>×</button>
    </form>
    <div class="sr-drop">
    <div class="sr-head">
      <div class="label">Search papers</div>
      <div class="seg sr-prov" role="group" aria-label="Search source">
        <button type="button" data-p="auto" class="on" title="ScienceMadeReadable first, with automatic OpenAlex fallback">Auto</button>
        <button type="button" data-p="smr" title="ScienceMadeReadable semantic &amp; keyword search">SMR</button>
        <button type="button" data-p="openalex" title="OpenAlex full-text &amp; metadata search">OpenAlex</button>
      </div>
    </div>
    <div class="sr-credit">
      Search by <a href="${SMR_ASK}" target="_blank" rel="noopener noreferrer">ScienceMadeReadable</a>
      · fallback <a href="${OA_HOME}" target="_blank" rel="noopener noreferrer">OpenAlex</a>
    </div>
    <div class="sr-bar" hidden>
      <span class="sr-stat"></span>
      <span class="sr-acts">
        <button type="button" class="sr-fit" hidden>Fit all</button>
        <a class="sr-fmap" target="_blank" rel="noopener noreferrer" hidden>Field map ↗</a>
      </span>
    </div>
    <ol class="sr-list" hidden></ol>
    </div>
  `;

  const $ = s => root.querySelector(s);
  const input = $('.sr-in'), goBtn = $('.sr-go'), clrBtn = $('.sr-clr');
  const bar = $('.sr-bar'), stat = $('.sr-stat'), fitBtn = $('.sr-fit'), fmapLink = $('.sr-fmap'), listEl = $('.sr-list');

  function syncProv() {
    for (const b of root.querySelectorAll('.sr-prov button')) b.classList.toggle('on', b.dataset.p === provider);
  }
  root.querySelector('.sr-prov').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    provider = b.dataset.p; syncProv();
    if (lastQuery && lastMode === 'search') runSearch(lastQuery);
  });

  function clearResults() {
    ctl?.abort(); ctl = null;
    results = []; byCell = new Map(); activeIdx = -1; hoverIdx = -1; lastQuery = ''; lastMode = '';
    bar.hidden = true; listEl.hidden = true; listEl.replaceChildren(); root.classList.remove('has-results');
    goBtn.disabled = false;
    clrBtn.hidden = !input.value.trim();
    syncDebug();
    onChange?.();
  }

  clrBtn.addEventListener('click', () => { input.value = ''; clearResults(); input.focus(); });
  input.addEventListener('input', () => { clrBtn.hidden = !input.value.trim() && !results.length; });
  input.addEventListener('keydown', e => { if (e.key === 'Escape') { input.blur(); } });

  root.querySelector('.sr-form').addEventListener('submit', e => {
    e.preventDefault();
    const q = input.value.trim();
    if (!q) { clearResults(); return; }
    runSearch(q);
  });

  // Keyboard shortcut `/` focuses search box (when not already typing in an input)
  addEventListener('keydown', e => {
    if (root.hidden || e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
    const tag = document.activeElement?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || document.activeElement?.isContentEditable) return;
    e.preventDefault();
    openPanel?.();
    input.focus();
    input.select();
  });

  function rebuildCellIndex() {
    byCell = new Map();
    for (let i = 0; i < results.length; i++) {
      const r = results[i];
      if (!r.loc) continue;
      let g = byCell.get(r.loc.cell);
      if (!g) byCell.set(r.loc.cell, g = { ...r.loc, hits: [] });
      g.hits.push({ idx: i, item: r });
    }
    root.classList.toggle('has-results', results.length > 0);
  }

  function fitResults() {
    const pts = [...byCell.values()];
    if (!pts.length) return;
    if (pts.length === 1) { flyToCell(pts[0]); return; }
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const p of pts) {
      if (p.x < x0) x0 = p.x; if (p.x > x1) x1 = p.x;
      if (p.y < y0) y0 = p.y; if (p.y > y1) y1 = p.y;
    }
    const pad = Math.max(12, Math.hypot(x1 - x0, y1 - y0) * 0.08);
    flyTo(fitBox([x0 - pad, y0 - pad, x1 + pad, y1 + pad], 1.25), 700);
  }
  fitBtn.addEventListener('click', fitResults);

  function flyToCell(loc, ms = 650) {
    const B = getB();
    // Zoom comfortably to readable cell zoom (around z_cell + 0.4, or ~55 px hex width)
    const zTarget = B?.text?.zCell ? B.text.zCell + 0.45 : 5.6;
    flyTo({ cx: loc.x, cy: loc.y, k: Math.pow(2, zTarget) }, ms);
  }

  function selectResult(idx, shouldFly = true) {
    activeIdx = idx;
    const item = results[idx];
    for (const li of listEl.children) li.classList.toggle('active', Number(li.dataset.idx) === idx);
    const li = listEl.querySelector(`li[data-idx="${idx}"]`);
    li?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    if (shouldFly && item?.loc) { flyToCell(item.loc); onLocate?.(item); }
    syncDebug();
    onChange?.();
  }

  function renderList() {
    listEl.replaceChildren();
    if (!results.length) { listEl.hidden = true; return; }
    const frag = document.createDocumentFragment();
    results.forEach((r, idx) => {
      const li = document.createElement('li');
      li.dataset.idx = String(idx);
      li.className = r.loc ? 'sr-hit' : 'sr-hit offmap';
      if (idx === activeIdx) li.classList.add('active');

      const head = document.createElement('div'); head.className = 'sr-row';
      const rk = document.createElement('span'); rk.className = 'sr-rk'; rk.textContent = String(r.rank);
      const ttl = document.createElement('span'); ttl.className = 'sr-t'; ttl.textContent = r.title;
      head.append(rk, ttl);

      const meta = document.createElement('div'); meta.className = 'sr-meta';
      const bits = [];
      if (r.year) bits.push(String(r.year));
      if (r.venue) bits.push(r.venue);
      if (r.citations !== null && r.citations !== undefined) bits.push(`${fmt(r.citations)} cit.`);
      if (!r.loc) bits.push('not on this map');
      meta.textContent = bits.join(' · ');

      const acts = document.createElement('div'); acts.className = 'sr-links';
      const mkBtn = (label, title, fn) => {
        const b = document.createElement('button'); b.type = 'button'; b.textContent = label; b.title = title;
        b.addEventListener('click', e => { e.stopPropagation(); fn(); });
        return b;
      };
      const mkLink = (label, href, title) => {
        const a = document.createElement('a'); a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
        a.textContent = label; a.title = title;
        a.addEventListener('click', e => e.stopPropagation());
        return a;
      };

      if (r.loc) {
        acts.append(mkBtn('Open cell', 'Open all works in this hexagon', async () => {
          selectResult(idx, true);
          const B = getB();
          try { await B.cellRecord(r.loc.cell); } catch {}
          openCell?.(r.loc.cell, { wid: r.locWid, via: r.via });
        }));
      }
      if (r.wid) {
        acts.append(mkBtn('Similar', 'Find semantically similar papers via ScienceMadeReadable', () => runSimilar(r)));
      }
      const links = document.createElement('div'); links.className = 'sr-links';      // the links on a line of their own, under the buttons
      if (r.smrUrl) {
        links.append(mkLink(r.smrReadable ? 'Read on SMR ↗' : 'SMR ↗', r.smrUrl, 'Open on ScienceMadeReadable (map, citations & plain-language view)'));
      }
      if (r.openalexUrl) {
        links.append(mkLink('OpenAlex ↗', r.openalexUrl, 'Open record on OpenAlex'));
      }
      if (r.doiUrl) {
        links.append(mkLink('DOI ↗', r.doiUrl, `https://doi.org/${r.doi}`));
      }

      li.append(head, meta, acts); if (links.childNodes.length) li.append(links);
      li.addEventListener('click', () => {
        if (r.loc) selectResult(idx, true);
        else toast?.('This paper is not included in this map snapshot.');
      });
      li.addEventListener('mouseenter', () => { if (hoverIdx !== idx) { hoverIdx = idx; onChange?.(); } });
      li.addEventListener('mouseleave', () => { if (hoverIdx === idx) { hoverIdx = -1; onChange?.(); } });
      frag.append(li);
    });
    listEl.append(frag);
    listEl.hidden = false;
  }

  async function querySMR(q, k, signal) {
    const B = getB();
    const smrBase = B?.manifest?.search?.smr_base || SMR_DEFAULT;
    const smrHome = B?.manifest?.search?.smr_home || SMR_HOME;
    const url = `${smrBase}/search?${new URLSearchParams({ q, k: String(k), abstracts: 'false' })}`;
    const t0 = performance.now();
    const d = await fetchJSONTimed(url, signal);
    const items = (d.results || []).map((r, i) => normSMR(r, i + 1, smrHome));
    return { items, providerUsed: 'smr', modeLabel: d.mode || 'semantic', apiMs: Math.round(performance.now() - t0) };
  }

  async function querySMRSimilar(wid, k, signal) {
    const B = getB();
    const smrBase = B?.manifest?.search?.smr_base || SMR_DEFAULT;
    const smrHome = B?.manifest?.search?.smr_home || SMR_HOME;
    const url = `${smrBase}/similar/W${wid}?${new URLSearchParams({ k: String(k), abstracts: 'false' })}`;
    const t0 = performance.now();
    const d = await fetchJSONTimed(url, signal);
    const items = (d.results || []).map((r, i) => normSMR(r, i + 1, smrHome));
    return { items, providerUsed: 'smr', modeLabel: 'similar', apiMs: Math.round(performance.now() - t0) };
  }

  async function queryOpenAlex(q, k, signal) {
    const B = getB();
    const oaBase = B?.manifest?.search?.openalex_base || OA_DEFAULT;
    const smrHome = B?.manifest?.search?.smr_home || SMR_HOME;
    const params = new URLSearchParams({
      search: q,
      'per-page': String(k),
      select: 'id,doi,title,publication_year,cited_by_count,open_access,primary_location,authorships,type',
    });
    const url = `${oaBase}/works?${params}`;
    const t0 = performance.now();
    const d = await fetchJSONTimed(url, signal);
    const items = (d.results || []).map((r, i) => normOA(r, i + 1, smrHome));
    return { items, providerUsed: 'openalex', modeLabel: 'keyword', apiMs: Math.round(performance.now() - t0) };
  }

  async function locateItems(items, signal) {
    if (!locator || !items.length) return 0;
    const allWids = [];
    for (const it of items) {
      if (it.wid) allWids.push(it.wid);
      for (const vw of it.versionWids || []) allWids.push(vw);
    }
    const found = await locator.locateMany(allWids, signal);
    let n = 0;
    for (const it of items) {
      let loc = it.wid ? found.get(it.wid) : null; it.locWid = loc ? it.wid : 0; it.via = false;
      if (!loc && it.versionWids?.length) {      // on the map as another version of the work (often its preprint)
        for (const vw of it.versionWids) { loc = found.get(vw); if (loc) { it.locWid = vw; it.via = true; break; } }
      }
      it.loc = loc || null;
      if (it.loc) n++;
    }
    return n;
  }

  function setBusy(msg) {
    bar.hidden = false;
    stat.textContent = msg;
    fitBtn.hidden = true;
    fmapLink.hidden = true;
    goBtn.disabled = true;
    clrBtn.hidden = false;
  }

  async function runSearch(q) {
    const B = getB();
    if (!B) return;
    ctl?.abort();
    ctl = new AbortController();
    const { signal } = ctl;
    const k = B.manifest.search?.default_k || 50;
    lastQuery = q; lastMode = 'search';
    input.value = q;
    activeIdx = -1; hoverIdx = -1;

    const cacheKey = `${B.name}|${provider}|${q}`;
    const cached = queryCache.get(cacheKey);
    if (cached) {
      results = cached.items;
      rebuildCellIndex();
      finishUI(q, cached);
      return;
    }

    setBusy(provider === 'openalex' ? 'Searching OpenAlex…' : 'Searching ScienceMadeReadable…');
    try {
      let resp = null, fallbackNote = '';
      if (provider === 'openalex') {
        resp = await queryOpenAlex(q, k, signal);
      } else if (provider === 'smr') {
        resp = await querySMR(q, k, signal);
      } else {
        try {
          resp = await querySMR(q, k, signal);
        } catch (err) {
          if (signal.aborted) return;
          fallbackNote = err.status === 429 ? 'SMR rate-limited → OpenAlex' : 'SMR unavailable → OpenAlex';
          setBusy(`${fallbackNote}…`);
          resp = await queryOpenAlex(q, k, signal);
        }
      }
      if (signal.aborted) return;
      stat.textContent = `Locating ${resp.items.length} papers on the map…`;
      const tLoc = performance.now();
      const nOnMap = await locateItems(resp.items, signal);
      if (signal.aborted) return;
      const locMs = Math.round(performance.now() - tLoc);
      const rec = { ...resp, nOnMap, locMs, fallbackNote };
      queryCache.set(cacheKey, rec);
      if (queryCache.size > 40) queryCache.delete(queryCache.keys().next().value);
      results = rec.items;
      rebuildCellIndex();
      finishUI(q, rec);
    } catch (e) {
      if (signal.aborted) return;
      goBtn.disabled = false;
      const msg = e.status === 429 && e.retryAfter ? `Rate limited — try again in ${e.retryAfter}s (or switch to OpenAlex)` : `Search failed: ${e.message}`;
      stat.textContent = msg;
      toast?.(msg);
    }
  }

  async function runSimilar(seed) {
    const B = getB();
    if (!B || !seed?.wid) return;
    ctl?.abort();
    ctl = new AbortController();
    const { signal } = ctl;
    const k = B.manifest.search?.default_k || 50;
    lastQuery = `Similar to: ${seed.title}`; lastMode = 'similar';
    input.value = seed.title;
    activeIdx = -1; hoverIdx = -1;
    setBusy('Finding similar papers via ScienceMadeReadable…');
    try {
      const resp = await querySMRSimilar(seed.wid, k, signal);
      if (signal.aborted) return;
      // Include the seed paper first if not already returned
      if (!resp.items.some(it => it.wid === seed.wid)) {
        resp.items.unshift({ ...seed, rank: 0 });
        resp.items.forEach((it, i) => { it.rank = i + 1; });
      }
      stat.textContent = `Locating ${resp.items.length} similar papers on the map…`;
      const tLoc = performance.now();
      const nOnMap = await locateItems(resp.items, signal);
      if (signal.aborted) return;
      const rec = { ...resp, nOnMap, locMs: Math.round(performance.now() - tLoc), fallbackNote: '' };
      results = rec.items;
      rebuildCellIndex();
      finishUI(seed.title, rec);
    } catch (e) {
      if (signal.aborted) return;
      goBtn.disabled = false;
      const msg = e.status === 404 ? 'Paper not found in ScienceMadeReadable semantic index' : `Similar search failed: ${e.message}`;
      stat.textContent = msg;
      toast?.(msg);
    }
  }

  function finishUI(q, rec) {
    goBtn.disabled = false;
    clrBtn.hidden = false;
    bar.hidden = false;
    const srcName = rec.providerUsed === 'smr' ? `SMR ${rec.modeLabel}` : (rec.fallbackNote || 'OpenAlex');
    stat.textContent = `${rec.nOnMap} of ${rec.items.length} on map · ${srcName} (${rec.apiMs + rec.locMs} ms)`;
    fitBtn.hidden = !byCell.size;
    if (lastMode === 'search' && q) {
      const smrAsk = getB()?.manifest?.search?.smr_ask || SMR_ASK;
      fmapLink.href = `${smrAsk}/map/${encodeURIComponent(q)}`;
      fmapLink.title = 'Open the full research-group field map on ScienceMadeReadable';
      fmapLink.hidden = false;
    } else {
      fmapLink.hidden = true;
    }
    renderList();
    syncDebug();
    onChange?.();
    if (byCell.size && activeIdx < 0) fitResults();
  }

  /** Draw search hit pins (far/mid zoom) and glowing hexagon outlines (near zoom) on the 2D overlay canvas. */
  function draw(ctx, sx, sy, cam, W, H, w) {
    if (!byCell.size) return;
    const activeCell = activeIdx >= 0 ? results[activeIdx]?.loc?.cell : -1;
    const hoverCell = hoverIdx >= 0 ? results[hoverIdx]?.loc?.cell : -1;

    const hexOutline = (cx, cy, r, stroke, lw, fill) => {
      ctx.beginPath();
      for (let k = 0; k < 6; k++) {
        const an = (Math.PI / 180) * (60 * k - 30);
        const px = cx + r * Math.cos(an), py = cy + r * Math.sin(an);
        k ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
      }
      ctx.closePath();
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      ctx.lineWidth = lw; ctx.strokeStyle = stroke; ctx.stroke();
    };

    let focus = null;
    if (w >= 14) {
      // Near zoom: highlight every hit hexagon cleanly
      for (const g of byCell.values()) {
        const cx = sx(g.x), cy = sy(g.y);
        if (cx < -w || cx > W + w || cy < -w || cy > H + w) continue;
        if (g.cell === activeCell || g.cell === hoverCell) { focus = { g, cx, cy }; continue; }
        hexOutline(cx, cy, cam.k, 'rgba(94, 230, 208, 0.92)', 2.2, 'rgba(94, 230, 208, 0.14)');
      }
      if (focus) {
        hexOutline(focus.cx, focus.cy, cam.k * 1.12, 'rgba(8, 11, 14, 0.9)', 5.5, null);
        hexOutline(focus.cx, focus.cy, cam.k, '#f0c25a', 3, 'rgba(240, 194, 90, 0.22)');
      }
    } else {
      // Far / mid zoom: glowing constellation markers
      for (const g of byCell.values()) {
        const cx = sx(g.x), cy = sy(g.y);
        if (cx < -20 || cx > W + 20 || cy < -20 || cy > H + 20) continue;
        if (g.cell === activeCell || g.cell === hoverCell) { focus = { g, cx, cy }; continue; }
        const rad = Math.min(9, 4 + Math.sqrt(g.hits.length - 1) * 2.2);
        ctx.beginPath(); ctx.arc(cx, cy, rad + 2.2, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(8, 11, 14, 0.82)'; ctx.fill();
        ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(94, 230, 208, 0.94)'; ctx.fill();
      }
      if (focus) {
        const { g, cx, cy } = focus;
        const rad = Math.min(11, 6 + Math.sqrt(g.hits.length - 1) * 2.2);
        ctx.beginPath(); ctx.arc(cx, cy, rad + 5.5, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(240, 194, 90, 0.55)'; ctx.lineWidth = 2.5; ctx.stroke();
        ctx.beginPath(); ctx.arc(cx, cy, rad + 2.5, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(8, 11, 14, 0.92)'; ctx.fill();
        ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2);
        ctx.fillStyle = '#f0c25a'; ctx.fill();
      }
    }
  }

  /** Pick a search marker near screen coordinates (px, py) at far/mid zoom; returns result index or -1. */
  function pickAt(px, py, sx, sy, w) {
    if (!byCell.size || w >= 14) return -1;
    let best = -1, bestD2 = 14 * 14;
    for (const g of byCell.values()) {
      const dx = sx(g.x) - px, dy = sy(g.y) - py, d2 = dx * dx + dy * dy;
      if (d2 < bestD2) { bestD2 = d2; best = g.hits[0].idx; }
    }
    return best;
  }

  function onBundle(B) {
    clearResults();
    const extra = locateOf(B), enabled = !!(B?.manifest?.baked?.work_locate || extra || config.locateUrl);
    root.hidden = !enabled;
    locator = enabled ? createLocator(B, extra) : null;
    syncDebug();
  }

  function syncDebug() {
    if (!window.hexmap) return;
    window.hexmap.search = {
      enabled: !root.hidden,
      query: lastQuery,
      provider,
      nResults: results.length,
      nCells: byCell.size,
      activeIdx,
      run: q => runSearch(q), select: i => selectResult(i, true),
      items: () => results.map(r => ({ wid: r.wid, locWid: r.locWid, via: r.via, title: r.title, loc: r.loc ? { cell: r.loc.cell, x: r.loc.x, y: r.loc.y } : null })),
      clear: clearResults,
    };
  }

  return { onBundle, draw, pickAt, selectResult, clear: clearResults, get hasResults() { return byCell.size > 0; } };
}
