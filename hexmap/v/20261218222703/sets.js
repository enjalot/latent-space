/** sets: "Colour by" a set (docs/hexmap-format.md "Sets"; the colour study experiments/hexmap-color/). A set groups a
 *  map's items (its collections, or a facet regrouped to at most 12 groups). When one is chosen:
 *  - outlines (on by default): each group's territory (cells whose largest group it is, holding 10% or more of the
 *    cell) outlined in the group's colour, near in from the cells' counts by block, far out from the set's pyramid;
 *  - value-suppressed fill (off by default, a toggle; both can be on): cells take their group's colour only as far as
 *    they are pure and dense (VSUP), the rest sink to the quiet ground;
 *  - isolation (legend hover or tap): the chosen groups lit by their share of each cell, everything else dimmed, the
 *    same lighting as "Light the additions" (a third selection that multiplies with additions and filters).
 *  The palette is the study's automatic one (colour.js): optimised, one basic name per colour, neighbouring groups far
 *  apart (sets.json adjacency); ordered sets (years, periods) get quarters. A map's base collection is the ground, not a
 *  colour. No set names are drawn on the map. */
import { setPalette } from './colour.js';
import { SQ3 } from './bundle.js';

const NB = [[1, 0], [0, 1], [-1, 1], [-1, 0], [0, -1], [1, -1]];
const BACKOFF = [1000, 3000, 10000, 30000];
const COS = [], SIN = []; for (let c = 0; c < 7; c++) { const a = Math.PI / 180 * (60 * c - 30); COS.push(Math.cos(a)); SIN.push(Math.sin(a)); }

export function createSets(B, R, D, G, O) {
  const BS = B.baked.block, data = new Map();      // block id -> { state, counts, dom, pur, iset, lines, stale, tries, next }
  const S = { key: null, set: null, fill: false, line: true, iso: null, lock: new Set(), filter: null, hover: null, ix: null, version: 0, onChange: () => {}, stats: { built: 0, buildMs: 0 } };
  let inflight = 0, palKey = '', pal = null, groundMask = 0;
  /** the sets worth offering: a set whose largest group holds three quarters or more of the items (leaving out a map's
   *  base collection, which is the ground) shows nothing a viewer can read, so it is not offered (tree of life source,
   *  audio licence, the photo host and web domain sets, dominated by one value or by "Other") */
  const base = B.collections.find(c => c.kind === 'base');
  S.weak = set => { const gs = set.groups.filter((g, i) => !(set.kind === 'collection' && (g.label === base?.name || g.label === base?.key))), n = gs.reduce((a, g) => a + g.n, 0);
    if (set.kind === 'collection') return !gs.length;      // the added collections, however few: their territories are the point
    return gs.length < 2 || !n || Math.max(...gs.map(g => g.n)) / n >= 0.75; };
  S.available = () => D.sets.filter(s => !S.weak(s));
  /** choose a set (null: none). Resolves when its index (sets.json) is in. */
  S.choose = async key => {
    if (key === S.key) return;
    for (const [, d] of data) { R.dropSetLines(d.lines); d.ctrl?.abort(); }
    for (const blk of G.ready()) if (blk.set) R.updateSet(blk.set, new Uint8Array(blk.n * 4).fill(255));
    data.clear(); if (S.key) D.dropSet(S.key);
    S.key = key; S.set = key ? D.sets.find(s => s.key === key) || null : null; S.ix = null; S.lock = new Set(); S.filter = null; S.hover = null; S.iso = null; palKey = ''; S.version++;
    if (!S.set) { S.key = null; S.onChange(); return; }
    const ix = (await D.index())[key]; if (S.key !== key) return;
    S.ix = ix; groundMask = 0;
    if (S.set.kind === 'collection') { const base = B.collections.find(c => c.kind === 'base'); const g = base ? ix.columns?.[base.id] : -1; if (g >= 0) groundMask |= 1 << g; }
    S.onChange();
  };
  /** the palette for a mode: { rgb, hex, mid, low, names } (cached per set and mode) */
  S.palette = (mode, grounds) => {
    if (!S.set) return null; const k = S.key + mode; if (k === palKey) return pal;
    const set = { ...S.set, groups: S.set.groups.map((g, i) => ({ ...g, other: g.other || !!(groundMask >> i & 1) })) };
    if (S.set === D.timeline) set.dates = S.set.groups.map((g, i) => D.timelineMeta?.months?.[i]?.date ?? null);      // months: the calendar quarters
    pal = setPalette(set, mode, grounds, S.ix?.adjacency || null); palKey = k; return pal;
  };
  S.groundMask = () => groundMask;
  const isoMask = () => { let m = 0; for (const g of S.iso || []) m |= 1 << g; return m; };
  S.isoMask = isoMask;
  /** the isolated groups: hover wins over manually pinned groups (lock), which win over active category filter values; null = none */
  S.setIso = () => { const base = S.lock.size ? S.lock : S.filter?.size ? S.filter : null; const s = S.hover ? new Set(S.hover) : base ? new Set(base) : null; const was = [...(S.iso || [])].join(); S.iso = s; if ([...(s || [])].join() !== was) { for (const blk of G.ready()) applyIso(blk); S.version++; S.onChange(); } };
  function applyIso(blk) {
    const d = data.get(blk.id); if (!d?.iset || !blk.set) return;
    const Gn = S.set.groups.length, C = d.counts, m = isoMask();
    for (let i = 0; i < blk.n; i++) {
      let s = 0, t = 0; for (let g = 0; g <= Gn; g++) { const v = C[i * (Gn + 1) + g]; t += v; if (g < Gn && (m >> g & 1)) s += v; }
      d.iset[i * 4 + 2] = m ? (s > 0 ? Math.max(1, Math.round(255 * s / t)) : 0) : 255;      // one item is enough to light a cell (a share under 0.2% rounded to nothing)
    }
    R.updateSet(blk.set, d.iset);
  }
  function ingest(blk, counts) {
    const Gn = S.set.groups.length, n = blk.n, dom = new Int16Array(n), pur = new Uint8Array(n), iset = new Uint8Array(n * 4);
    for (let i = 0; i < n; i++) {
      let b = -1, bv = 0, t = 0; for (let g = 0; g <= Gn; g++) { const v = counts[i * (Gn + 1) + g]; t += v; if (g < Gn && v > bv) { bv = v; b = g; } }
      const p = t ? bv / t : 0; dom[i] = b >= 0 && !(groundMask >> b & 1) && p >= 0.1 ? b : -1; pur[i] = Math.round(255 * p);
      iset[i * 4] = b >= 0 ? b : 255; iset[i * 4 + 1] = pur[i]; iset[i * 4 + 2] = 255; iset[i * 4 + 3] = 0;
    }
    const d = data.get(blk.id); Object.assign(d, { state: 'ready', counts, dom, pur, iset, stale: true });
    if (S.iso) applyIso(blk); else R.updateSet(blk.set, iset);
    for (let dr = -1; dr <= 1; dr++) for (let dq = -1; dq <= 1; dq++) { const nb = G.byKey.get(`${blk.bq + dq}_${blk.br + dr}`), nd = nb && data.get(nb.id); if (nd?.state === 'ready') nd.stale = true; }
  }
  /** the member group at (q, r): >= 0 a group, -1 land with none, -2 water, null = not known yet (its block or data not in) */
  const memberAt = (q, r) => {
    const b = G.byKey.get(`${Math.floor(q / BS)}_${Math.floor(r / BS)}`); if (!b) return -2; if (b.state !== 'ready') return null;
    const l = b.local[(r - b.br * BS) * BS + (q - b.bq * BS)]; if (!l) return -2;
    const d = data.get(b.id); return d?.state === 'ready' ? d.dom[l - 1] : null;
  };
  function build(blk) {
    const d = data.get(blk.id), segs = [], grp = []; let complete = true;
    for (let i = 0; i < blk.n; i++) {
      const g = d.dom[i]; if (g < 0) continue;
      const q = blk.qr[i * 2], r = blk.qr[i * 2 + 1], x = SQ3 * (q + r / 2) - O[0], y = 1.5 * r - O[1];
      // with the fill on, a lone cell (fewer than two neighbours of its group) gets no outline: the fill already shows it,
      // and rings around scattered single cells read as noise; territories of three or more touching cells keep theirs
      if (S.fillOn) { let k = 0; for (let e = 0; e < 6 && k < 2; e++) if (memberAt(q + NB[e][0], r + NB[e][1]) === g) k++; if (k < 2) continue; }
      for (let e = 0; e < 6; e++) {
        const m = memberAt(q + NB[e][0], r + NB[e][1]); if (m === null) { complete = false; continue; } if (m === g) continue;
        segs.push(x + COS[e], y + SIN[e], x + COS[e + 1], y + SIN[e + 1]); grp.push(g);
      }
    }
    R.dropSetLines(d.lines); d.lines = R.setLineSet(new Float32Array(segs), new Uint8Array(grp)); d.stale = false; d.partial = !complete; S.stats.built++;      // a missing neighbour marks it stale when its data arrives
  }
  /** fetch and prepare the set data of the blocks being drawn; build outlines within a time budget. Returns how many are missing. */
  S.update = (blocks, needLines) => {
    if (!S.set || !S.ix) return S.set ? 1 : 0;
    let want = 0; const now = performance.now(), key = S.key;
    for (const blk of blocks) {
      let d = data.get(blk.id);
      if (!d) data.set(blk.id, d = { state: 'none', tries: 0 });
      if (d.state === 'ready') continue;
      want++;
      if (d.state === 'loading' || (d.state === 'retry' && now < d.next) || inflight >= 3) continue;
      d.state = 'loading'; d.ctrl = new AbortController(); inflight++;
      D.blockCounts(key, blk, d.ctrl.signal).then(c => { if (S.key !== key || blk.state !== 'ready') { data.delete(blk.id); return; } ingest(blk, c); S.version++; })
        .catch(e => { if (e.name === 'AbortError') { data.delete(blk.id); return; } d.tries++; d.state = 'retry'; d.next = performance.now() + BACKOFF[Math.min(d.tries - 1, 3)]; setTimeout(() => S.onChange(), BACKOFF[Math.min(d.tries - 1, 3)] + 20); })
        .finally(() => { inflight--; S.onChange(); });
    }
    if (needLines) { const t0 = performance.now();
      const needs = blk => { const d = data.get(blk.id); return d?.state === 'ready' && (d.stale || !d.lines); };
      for (const blk of blocks) { if (needs(blk)) { build(blk); if (performance.now() - t0 > 6) {      // over the frame's budget: the rest next frame, which is asked for (nothing else may ask: no load is pending)
        if (blocks.some(needs)) { want++; S.onChange(); } break; } } }
      S.stats.buildMs = Math.max(S.stats.buildMs, performance.now() - t0); }
    return want;
  };
  /** a newly loaded block: give it the set's attributes at once if its data is here (its cells were evicted and came back) */
  S.addBlock = blk => { const d = data.get(blk.id); if (d?.state === 'ready' && blk.set) { d.stale = true; if (S.iso) applyIso(blk); else R.updateSet(blk.set, d.iset); } };
  S.removeBlock = blk => { const d = data.get(blk.id); if (d) { R.dropSetLines(d.lines); d.ctrl?.abort(); data.delete(blk.id); } };
  S.lines = blk => data.get(blk.id)?.lines || null;
  S.fillOn = false;
  /** the fill switched: outlines are rebuilt (lone cells are left to the fill while it is on) */
  S.setFill = on => { if (S.fillOn === !!on) return; S.fillOn = !!on; for (const d of data.values()) d.stale = true; S.onChange(); };
  S.pending = () => inflight;
  /** cell c's breakdown: [{ g, label, n, share }] largest first, then "no group"; null until its block's data is here */
  S.breakdown = c => {
    if (!S.set || c < 0 || !B.cells.have[c]) return null;
    const C = B.cells, b = G.byKey.get(`${Math.floor(C.q[c] / BS)}_${Math.floor(C.r[c] / BS)}`), d = b && data.get(b.id); if (d?.state !== 'ready') return null;
    const l = b.local[(C.r[c] - b.br * BS) * BS + (C.q[c] - b.bq * BS)]; if (!l) return null;
    const Gn = S.set.groups.length, i = l - 1, out = []; let t = 0;
    for (let g = 0; g <= Gn; g++) { const v = d.counts[i * (Gn + 1) + g]; t += v; if (v) out.push({ g: g < Gn ? g : -1, label: g < Gn ? S.set.groups[g].label : S.set.no_group?.label || 'no group', n: v }); }
    out.sort((a, b) => (a.g < 0) - (b.g < 0) || b.n - a.n); for (const o of out) o.share = t ? o.n / t : 0;
    return out;
  };
  S.dispose = () => { for (const d of data.values()) { R.dropSetLines(d.lines); d.ctrl?.abort(); } data.clear(); };
  return S;
}
