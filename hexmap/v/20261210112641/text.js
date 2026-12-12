/** text: what a text map (manifest.kind = "text", docs/hexmap-format.md "Text maps") draws instead of pictures.
 *  - District names (baked/districts.json): at their baked anchors from z_min, styled by the mode (themes/), handing
 *    over to the cells' own words where the design system says (44 px hexagons). The bake thinned them name against name.
 *  - Cell text (baked/celltext.gzm, one gzip member per block, read by range for the blocks in view): the cell's key
 *    words from 44 px, its whole label wrapped to the hexagon from 72 px, at a fixed reading size once it fits; a count
 *    pill at the foot from 120 px. Nothing is listed inside a cell: a click opens the list. Never hyphenated; a label
 *    that cannot fit at the minimum size is cut with an ellipsis. One type colour per mode (its ramp is capped for it).
 *  Layouts are cached per cell and 1% zoom step, so panning only issues fillText calls, grouped by font. */
import { SQ3 } from './bundle.js';
import { layoutLabel, pill, pillFits, drawName, keyWords } from './marks.js';


export function createText(B, G, opts = {}) {
  const TX = B.text, BS = B.baked.block, C = B.cells;
  const W0 = SQ3 * 2 ** TX.zCell;                    // hexagon width (CSS px) of the bake's cell zoom (z_cell)
  const keep = opts.blocks ?? 24, inflightCap = opts.inflight ?? 3, R = opts.R || null, O = opts.O || [0, 0];
  const texts = new Map();                           // block id -> { state, t, d, m, lay: Map(local index -> layout), used }
  let frame = 0, inflight = 0;
  const T = { W0, stats: { blocks: 0, drawn: 0, cut: 0, districts: 0 }, onChange: () => {} };

  // ---- cell text by block ---------------------------------------------------------------------------------------
  function load(blk) {
    const e = { state: 'loading', used: frame, ctrl: new AbortController(), lay: new Map() }; texts.set(blk.id, e); inflight++;
    TX.block(blk.id, e.ctrl.signal).then(j => {
      if (!j) { e.state = 'none'; return; }
      e.t = j.t || []; e.d = j.d || []; e.kw = []; e.wd = []; e.m = j.m || null; e.state = 'ready'; T.stats.blocks++;
      for (let dr = -1; dr <= 1; dr++) for (let dq = -1; dq <= 1; dq++) { const nb = G.byKey.get(`${blk.bq + dq}_${blk.br + dr}`), ne = nb && texts.get(nb.id); if (ne) ne.stale = true; }      // district borders reach across blocks
    }).catch(err => { if (err.name === 'AbortError') texts.delete(blk.id); else { e.state = 'error'; console.warn('cell text', blk.id, err.message); } })
      .finally(() => { inflight--; T.onChange(); });
  }
  /** fetch the text of the blocks in view (nearest first); on = the zoom shows districts or cells. Returns how many are missing. */
  T.update = (v, on) => {
    frame++; if (!on) return 0; let want = 0; const seen = new Set();
    for (const blk of G.visible || []) {
      seen.add(blk.id); const e = texts.get(blk.id);
      if (e) { e.used = frame; if (e.state === 'loading') want++; continue; }
      want++; if (inflight < inflightCap) load(blk);
    }
    for (const [id, e] of texts) if (e.state === 'loading' && !seen.has(id)) e.ctrl.abort();
    if (texts.size > keep) {
      const old = [...texts.entries()].filter(([, e]) => e.state !== 'loading' && e.used < frame).sort((a, b) => a[1].used - b[1].used);
      for (let i = 0; i < old.length && texts.size > keep; i++) { R?.dropLines(old[i][1].lines); texts.delete(old[i][0]); }
    }
    return want;
  };
  T.pending = () => inflight;
  T.resetLayouts = () => { for (const e of texts.values()) e.lay?.clear(); };      // the mode changed: label styles may differ
  T.dispose = () => { for (const e of texts.values()) { e.ctrl?.abort(); R?.dropLines(e.lines); } texts.clear(); };

  const S = [null, 0];
  /** the loaded block holding (q, r) and the cell's index inside it, or null */
  const slot = (q, r) => {
    const b = G.byKey.get(`${Math.floor(q / BS)}_${Math.floor(r / BS)}`); if (!b || b.state !== 'ready') return null;
    const l = b.local[(r - b.br * BS) * BS + (q - b.bq * BS)]; if (!l) return null;
    S[0] = b; S[1] = l - 1; return S;
  };
  /** cell (index in cells.bin) -> { text, district (record or null), model } once its block's text is here, else null */
  T.of = c => {
    if (c < 0 || !C.have[c]) return null;
    const s = slot(C.q[c], C.r[c]); if (!s) return null;
    const e = texts.get(s[0].id); if (e?.state !== 'ready') return null;
    return { text: e.t[s[1]] || '', district: TX.districts[e.d[s[1]]] || null, model: !!e.m?.[s[1]] };
  };

  // ---- district borders ---------------------------------------------------------------------------------------------
  // the hexagon edge shared with each of the six neighbours (dq, dr), as corner offsets from the cell's centre
  const H = SQ3 / 2, EDGES = [[1, 0, H, -.5, H, .5], [0, 1, H, .5, 0, 1], [-1, 1, 0, 1, -H, .5], [-1, 0, -H, .5, -H, -.5], [0, -1, -H, -.5, 0, -1], [1, -1, 0, -1, H, -.5]];
  /** the line set of block blk's district borders: every edge between two neighbouring cells of one region whose
   *  districts differ (region borders are drawn already). An edge inside the block is taken from one side (three of
   *  the six directions); one shared with another block from the block with the lower id, once that block's text is
   *  here too (the set is rebuilt when a neighbouring block's text arrives). null until the block's text is in. */
  T.lines = blk => {
    const e = texts.get(blk.id); if (!R || e?.state !== 'ready' || blk.state !== 'ready') return e?.lines || null;
    if (e.lines && !e.stale) return e.lines;
    const out = [], q0 = blk.bq * BS, r0 = blk.br * BS;
    for (let i = 0; i < blk.n; i++) {
      const q = blk.qr[i * 2], r = blk.qr[i * 2 + 1], d = e.d[i], cl = blk.cluster[i];
      for (let k = 0; k < 6; k++) {
        const E = EDGES[k], nq = q + E[0], nr = r + E[1], inside = nq >= q0 && nq < q0 + BS && nr >= r0 && nr < r0 + BS;
        let nd, ncl;
        if (inside) { if (k > 2) continue; const l = blk.local[(nr - r0) * BS + (nq - q0)]; if (!l) continue; nd = e.d[l - 1]; ncl = blk.cluster[l - 1]; }
        else { const sl = slot(nq, nr); if (!sl || sl[0].id < blk.id) continue; const ne = texts.get(sl[0].id); if (ne?.state !== 'ready') continue; nd = ne.d[sl[1]]; ncl = sl[0].cluster[sl[1]]; }
        if (nd === d || ncl !== cl) continue;
        const x = SQ3 * (q + r / 2) - O[0], y = 1.5 * r - O[1]; out.push(x + E[2], y + E[3], x + E[4], y + E[5]);
      }
    }
    R.dropLines(e.lines); e.lines = R.lineSet(new Float32Array(out)); e.stale = false; T.stats.edges = (T.stats.edges || 0) + out.length / 4;
    return e.lines;
  };

  // ---- a cell's words and count (the design system: themes/system.js cellLabel and cellTag) ---------------------------
  // Layouts are made per 1% zoom step (bucket) from that step's hexagon size, so a zoom meets the same layout at the same
  // zoom whatever path led there (the picture while zooming is the picture when you stop), and a pan lays out nothing.
  // Type size: the largest of the reading size down to the minimum that fits the whole label (marks.js layoutLabel).
  const LOG_B = Math.log(1.01);
  /** write every visible cell's label and count pill on its hexagon. o = { CL, CT, stack, tagStack, at(wb) -> { Ri, up },
   *  keyA (0..1: weight of the key words against the whole label), litOf: null | (block, i) -> 0..1, area } */
  T.drawCells = (ctx, cam, W, H, o) => {
    const k = cam.k, w = SQ3 * k, bucket = Math.round(Math.log(w) / LOG_B), wb = Math.exp(bucket * LOG_B), A = o.at(wb), Rb = A.Ri, Rn = o.at(w).Ri, sc = Rn / Rb;
    const x0 = cam.cx - W / 2 / k, x1 = cam.cx + W / 2 / k, y0 = cam.cy - H / 2 / k, y1 = cam.cy + H / 2 / k, area = o.area;
    const rmin = Math.floor(y0 / 1.5) - 1, rmax = Math.ceil(y1 / 1.5) + 1, groups = new Map(), pills = [];
    const CL = o.CL, CT = o.CT, la = CL.opacity, keyA = CL.content === 'key' ? o.keyA : 0, contents = [];
    if (la > 0.01 && Rb >= 14) { if (keyA > 0.01) contents.push(['key', keyA]); if (keyA < 0.99) contents.push(['full', 1 - keyA]); }
    const pillOn = CT.opacity > 0.01 && pillFits(CT, Rn);
    if (!contents.length && !pillOn) { T.stats.drawn = 0; return 0; }      // far out: nothing to write (and no walk over every hexagon in view)
    let drawn = 0, cut = 0;
    const put = (font, a, str, x, y) => { const key = font + '|' + a; let g = groups.get(key); if (!g) groups.set(key, g = { font, a, items: [] }); g.items.push(str, x, y); };
    for (let r = rmin; r <= rmax; r++) {
      const qa = Math.floor(x0 / SQ3 - r / 2) - 1, qb = Math.ceil(x1 / SQ3 - r / 2) + 1;
      for (let q = qa; q <= qb; q++) {
        const sl = slot(q, r); if (!sl) continue;
        const b = sl[0], i = sl[1], e = texts.get(b.id); if (e?.state !== 'ready') continue;
        const cx = (SQ3 * (q + r / 2) - cam.cx) * k + W / 2, cy = (1.5 * r - cam.cy) * k + H / 2;
        if (cx < area.x0 - w || cx > area.x1 + w || cy < area.y0 - k || cy > area.y1 + k) continue;      // under the header or a panel
        if (o.hide && o.hide(b, i)) continue;      // a timeline map: this cell does not exist yet
        const lit = o.litOf ? o.litOf(b, i) : 1, quiet = lit < 0.3 ? 0.55 : 1;
        if (contents.length) {
          let L = e.lay.get(i);
          if (!L || L.b !== bucket || L.up !== A.up) { const prev = L; L = { b: bucket, up: A.up, z: prev?.z || {}, mv: prev ? 0.25 * Math.max(2, Math.abs(bucket - prev.b)) : undefined }; e.lay.set(i, L); }
          for (const [c, ca] of contents) {
            let lay = L[c];
            if (lay === undefined) { lay = L[c] = layoutLabel(ctx, CL, o.stack, e.t[i], Rb, c, { up: A.up, from: L.z[c], maxMove: L.z[c] !== undefined ? L.mv : undefined, kw: e.kw[i] ??= [keyWords(e.t[i], 2), keyWords(e.t[i], 1)], words: e.wd[i] ??= String(e.t[i] || '').split(/\s+/).filter(Boolean) }) || null; if (lay) { L.z[c] = lay.size; lay.ft = `${CL.weight || 600} ${lay.size}px ${o.stack}`; } }
            if (!lay) continue;
            const a = Math.round(la * ca * quiet * 40) / 40;
            for (const ln of lay.lines) put(lay.ft, a, ln[0], cx, cy + ln[1] * sc);
            if (o.log) o.log.push([`c${b.id}:${i}:${c}`, lay.size]);
            if (c === 'full' && lay.cut) cut++;
          }
        }
        if (pillOn) pills.push(o.countOf ? o.countOf(b, i) : b.count[i], cx, cy, quiet);
        drawn++;
      }
    }
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.letterSpacing = '0px'; ctx.fillStyle = CL.color || '#fff';
    for (const g of groups.values()) { ctx.font = g.font; ctx.globalAlpha = g.a; const it = g.items; for (let j = 0; j < it.length; j += 3) ctx.fillText(it[j], it[j + 1], it[j + 2]); }
    ctx.globalAlpha = 1;
    for (let j = 0; j < pills.length; j += 4) pill(ctx, { ...CT, opacity: CT.opacity * pills[j + 3] }, o.tagStack, pills[j], pills[j + 1], pills[j + 2], Rn);
    T.stats.drawn = drawn; T.stats.cut = cut; T.stats.bucket = bucket;
    return contents.length ? drawn : 0;
  };

  // ---- district names ---------------------------------------------------------------------------------------------
  const FADE = 0.2;
  /** names of the districts in view, each centred on its baked anchor (the bake thinned them name against name), styled
   *  by the mode's districtLabel layer; DL.opacity carries the hand-over to the cells' own words */
  T.drawDistricts = (ctx, cam, W, H, z, DL, stack) => {
    let n = 0; const k = cam.k; if (!(DL.opacity > 0.01)) { T.stats.districts = 0; return 0; }
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.lineJoin = 'round';
    for (const d of TX.districts) {
      if (d.z_min === null || z < d.z_min) continue;
      const a = DL.opacity * Math.min(1, (z - d.z_min) / FADE + 0.15); if (a < 0.03) continue;
      const x = (d.x - cam.cx) * k + W / 2, y = (d.y - cam.cy) * k + H / 2;
      if (x < -(d.w || 80) || x > W + (d.w || 80) || y < -40 || y > H + 40) continue;
      n++; drawName(ctx, DL, stack, d.lines, x, y, DL.size || 11, a);
    }
    T.stats.districts = n; return n;
  };
  return T;
}
