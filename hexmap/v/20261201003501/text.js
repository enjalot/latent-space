/** text: what a text map (manifest.kind = "text", docs/hexmap-format.md "Text maps") draws instead of pictures.
 *  - District names (baked/districts.json): at their baked anchors while z_min <= z < z_cell. The bake thinned them
 *    name against name, so they never overlap each other.
 *  - Cell text (baked/celltext.gzm, one gzip member per block, read by range for the blocks in view): from z_cell each
 *    visible cell's text is written on its own hexagon with its count under it. Text is wrapped to the hexagon's shape
 *    (a line near the top or bottom tip is shorter), never leaves its hexagon, and is cut with an ellipsis when it
 *    cannot fit, so no text overlaps other text. Light or dark type by the cell's own colour.
 *  Layouts are cached per cell and zoom step (6% apart) and scaled in 2% steps in between, so panning only issues
 *  fillText calls, grouped by font and colour, and a zoom meets few distinct type sizes. */
import { SQ3 } from './bundle.js';

const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const STEP = 1.06, LOG_STEP = Math.log(STEP);
const fmt = n => Math.round(n).toLocaleString('en-US');

export function createText(B, G, opts = {}) {
  const TX = B.text, BS = B.baked.block, C = B.cells;
  const W0 = SQ3 * 2 ** TX.zCell;                    // hexagon width (CSS px) at which cell text starts
  const keep = opts.blocks ?? 24, inflightCap = opts.inflight ?? 3, R = opts.R || null, O = opts.O || [0, 0];
  const texts = new Map();                           // block id -> { state, t, d, m, lay: Map(local index -> layout), used }
  let frame = 0, inflight = 0;
  const T = { W0, stats: { blocks: 0, drawn: 0, cut: 0, districts: 0 }, onChange: () => {} };

  // ---- cell text by block ---------------------------------------------------------------------------------------
  function load(blk) {
    const e = { state: 'loading', used: frame, ctrl: new AbortController(), lay: new Map() }; texts.set(blk.id, e); inflight++;
    TX.block(blk.id, e.ctrl.signal).then(j => {
      if (!j) { e.state = 'none'; return; }
      e.t = j.t || []; e.d = j.d || []; e.m = j.m || null; e.state = 'ready'; T.stats.blocks++;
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

  // ---- measuring and wrapping ---------------------------------------------------------------------------------------
  const mctx = (typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(8, 8) : document.createElement('canvas')).getContext('2d');
  const REF = 100; let widths = new Map();
  const setRef = () => { mctx.font = `600 ${REF}px ${FONT}`; };
  /** width of a string at 1 px font size (bold), measured once at 100 px */
  const wd = s => { let v = widths.get(s); if (v === undefined) { if (widths.size > 60000) widths = new Map(); setRef(); v = mctx.measureText(s).width / REF; widths.set(s, v); } return v; };
  /** the widest prefix of `word` (at least one character) that fits `room`, leaving space for `tail` */
  const prefix = (word, fs, room, tail) => {
    let n = word.length; const tw = wd(tail) * fs;
    while (n > 1 && wd(word.slice(0, n)) * fs + tw > room) n--;
    return n;
  };
  /** greedy fill of `words` into lines of the given widths. A word longer than an empty line is broken with a hyphen;
   *  `forced` says a break was made although the word would have fitted the hexagon's widest line (`widest`): such a
   *  layout is not used (the text is cut short instead: "networ- ks" reads worse than "networks…"). */
  const fill = (words, fs, room, widest) => {
    const sp = wd(' ') * fs, lines = []; let wi = 0, rest = null, forced = false;
    for (let i = 0; i < room.length && (rest !== null || wi < words.length); i++) {
      let line = '', lw = 0;
      while (rest !== null || wi < words.length) {
        const word = rest ?? words[wi], ww = wd(word) * fs, need = lw ? lw + sp + ww : ww;
        if (need <= room[i]) { line = lw ? line + ' ' + word : word; lw = need; if (rest !== null) rest = null; else wi++; continue; }
        if (!lw) {
          let m = prefix(word, fs, room[i], '-'); if (word.length - m < 4) m = word.length - 4;      // never leave a tail of a few letters
          if (ww <= widest || m < 4) forced = true;
          m = Math.max(1, m);
          line = word.slice(0, m) + '-'; if (rest === null) wi++; rest = word.slice(m);
        }
        break;
      }
      lines.push(line);
    }
    return { lines, done: rest === null && wi >= words.length, forced };
  };
  /** Lay `words` out inside a pointy-top hexagon of circumradius k (px) with `pad` px kept free at its edge: a block of
   *  1..maxLines lines and the count line under it, centred on the hexagon; each line as wide as the hexagon is at the
   *  line's farther edge. The fewest lines that hold every word; with cut, the deepest block that fits the hexagon,
   *  its last line ending in an ellipsis. Returns { lines: [[text, y]], cy, fs, cs, done } or null. */
  function wrap(words, countW, fs, k, pad, maxLines, cut, hyphens = true) {
    const lh = fs * 1.2, cs = Math.max(8.5, fs * 0.8), ch = cs * 1.25, gap = fs * 0.2;
    const half = y => (y <= k / 2 ? SQ3 / 2 * k : SQ3 * Math.max(0, k - y));
    let last = null;
    for (let n = 1; n <= maxLines; n++) {
      // the text lines sit a little above the middle and the short count line hangs into the narrowing bottom
      const top = -(n * lh) / 2 - (gap + ch) * (n > 1 ? 0.32 : 0.5), room = [], ys = [];
      for (let i = 0; i < n; i++) { const a = top + i * lh; room.push(2 * half(Math.max(Math.abs(a), Math.abs(a + lh))) - 2 * pad); ys.push(a + lh / 2); }
      const cy = top + n * lh + gap + ch / 2;
      if (room.some(r => r < fs * 2.6) || 2 * half(Math.abs(cy) + ch / 2) - 2 * pad < countW * cs) break;      // too tall for this hexagon
      const f = fill(words, fs, room, hyphens ? SQ3 * k - 2 * pad : Infinity);      // no hyphens: any broken word rules the layout out
      if (f.forced && !(cut && n === 1)) break;                   // deeper blocks only get narrower at the top; a last resort keeps one broken line
      last = { lines: f.lines.map((t, i) => [t, ys[i]]), cy, fs, cs, done: f.done, room };
      if (f.done) return last;
    }
    if (!cut || !last) return null;
    const ln = last.lines[last.lines.length - 1], room = last.room[last.lines.length - 1];
    let t = ln[0].replace(/[-\s,;:·/(]+$/, '');
    while (t.length > 1 && wd(t + '…') * fs > room) t = t.slice(0, -1).replace(/[-\s,;:·/(]+$/, '');
    ln[0] = t + '…';
    return last;
  }
  /** a cell's layout for hexagons `w` px wide (the bucket's own width; drawn scaled up to 6% larger) */
  function layout(text, count, w) {
    const k = w / SQ3, pad = 2.5 + 3.5;                // the ring between cells, then a little air
    const target = Math.min(15, Math.max(10, w * 0.135)), small = Math.max(9.5, target * 0.86);
    const words = String(text || '').split(/\s+/).filter(Boolean), cnt = fmt(count), cw = wd(cnt);
    if (!words.length) { const cs = Math.max(8.5, target * 0.8); return { lines: [], fs: target, cs, cy: 0, cnt, cut: false }; }
    // the whole text at the full size without breaking a word; else smaller; else smaller with long words hyphenated; else cut short
    const L = wrap(words, cw, target, k, pad, 4, false, false) || wrap(words, cw, small, k, pad, 4, false, false) || wrap(words, cw, small, k, pad, 4, false) || wrap(words, cw, small, k, pad, 4, true);
    if (!L) return { lines: [], fs: small, cs: Math.max(8.5, small * 0.8), cy: 0, cnt, cut: true };
    return { lines: L.lines, fs: L.fs, cs: L.cs, cy: L.cy, cnt, cut: !L.done };
  }
  T.layout = layout;      // checks

  /** light or dark type on a cell colour (sRGB bytes): the one with the higher contrast, leaning a little to light type */
  const ONE = B.manifest.text?.ramp?.type || null;
  const lumOf = (r, g, b) => 0.2126 * (r / 255) ** 2.2 + 0.7152 * (g / 255) ** 2.2 + 0.0722 * (b / 255) ** 2.2;
  const INK = { 0: [250, 246, 236], 1: [12, 15, 18] };

  /** write every visible cell's text and count on its hexagon. alpha: the fade-in at z_cell; litOf: null, or (block,
   *  index in it) -> 0..1, how lit a filter leaves it (a dimmed cell is drawn dark, so its type turns light and quiet) */
  T.drawCells = (ctx, cam, W, H, alpha, area, litOf = null) => {
    const k = cam.k, w = SQ3 * k, bucket = Math.max(0, Math.floor(Math.log(w / W0) / LOG_STEP + 1e-9)), wb = W0 * STEP ** bucket,
      s = 1 + Math.floor((w / wb - 1) / 0.02 + 1e-9) * 0.02;      // type size in 2% steps: a zoom reuses rasterised glyphs instead of making a new size every frame
    const x0 = cam.cx - W / 2 / k, x1 = cam.cx + W / 2 / k, y0 = cam.cy - H / 2 / k, y1 = cam.cy + H / 2 / k;
    const rmin = Math.floor(y0 / 1.5) - 1, rmax = Math.ceil(y1 / 1.5) + 1, groups = new Map();
    let drawn = 0, cut = 0;
    const put = (font, ink, a, str, x, y) => { const key = font + '|' + ink + '|' + a; let g = groups.get(key); if (!g) groups.set(key, g = { font, ink, a, items: [] }); g.items.push(str, x, y); };
    for (let r = rmin; r <= rmax; r++) {
      const qa = Math.floor(x0 / SQ3 - r / 2) - 1, qb = Math.ceil(x1 / SQ3 - r / 2) + 1;
      for (let q = qa; q <= qb; q++) {
        const sl = slot(q, r); if (!sl) continue;
        const b = sl[0], i = sl[1], e = texts.get(b.id); if (e?.state !== 'ready') continue;
        let L = e.lay.get(i);
        if (!L || L.b !== bucket) {
          L = layout(e.t[i], b.count[i], wb); L.b = bucket; L.lum = lumOf(b.col[i * 4], b.col[i * 4 + 1], b.col[i * 4 + 2]);
          L.ft = `600 ${(L.fs * s).toFixed(2)}px ${FONT}`; L.fc = `500 ${(L.cs * s).toFixed(2)}px ${FONT}`; L.s = s;
          e.lay.set(i, L);
        } else if (L.s !== s) { L.ft = `600 ${(L.fs * s).toFixed(2)}px ${FONT}`; L.fc = `500 ${(L.cs * s).toFixed(2)}px ${FONT}`; L.s = s; }
        const cx = (SQ3 * (q + r / 2) - cam.cx) * k + W / 2, cy = (1.5 * r - cam.cy) * k + H / 2;
        if (cx < area.x0 - w || cx > area.x1 + w || cy < area.y0 - k || cy > area.y1 + k) continue;      // under the header or a panel
        const lit = litOf ? litOf(b, i) : 1, dark = ONE ? (ONE === 'dark' ? 1 : 0) : L.lum * lit > 0.24 ? 1 : 0, quiet = lit < 0.3 ? 2 : 0;      // a ramp with `type` keeps one colour of type on every cell
        for (const ln of L.lines) put(L.ft, dark, 1 + quiet, ln[0], cx, cy + ln[1] * s);
        put(L.fc, dark, quiet, L.cnt, cx, cy + L.cy * s);
        drawn++; if (L.cut) cut++;
      }
    }
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const g of groups.values()) {
      const c = INK[g.ink]; ctx.font = g.font; ctx.fillStyle = `rgba(${c[0]},${c[1]},${c[2]},${(alpha * (g.a & 1 ? 1 : 0.68) * (g.a & 2 ? 0.55 : 1)).toFixed(3)})`;
      const it = g.items; for (let j = 0; j < it.length; j += 3) ctx.fillText(it[j], it[j + 1], it[j + 2]);
    }
    T.stats.drawn = drawn; T.stats.cut = cut; T.stats.bucket = bucket;
    return drawn;
  };

  // ---- district names ---------------------------------------------------------------------------------------------
  const FADE = 0.2, DFS = 11, DLH = 13;
  /** names of the districts in view, each centred on its baked anchor, in a dark plate so they read on any density */
  T.drawDistricts = (ctx, cam, W, H, z, roundRect) => {
    let n = 0; const k = cam.k;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.font = `600 ${DFS}px ${FONT}`;
    for (const d of TX.districts) {
      if (d.z_min === null || z < d.z_min || z >= TX.zCell) continue;
      const a = Math.min(1, (z - d.z_min) / FADE + 0.15, (TX.zCell - z) / 0.1); if (a < 0.03) continue;
      const x = (d.x - cam.cx) * k + W / 2, y = (d.y - cam.cy) * k + H / 2;
      if (x < -d.w || x > W + d.w || y < -40 || y > H + 40) continue;
      n++;
      const bw = d.w || 60, bh = d.h || d.lines.length * DLH + 4;
      ctx.fillStyle = `rgba(14,17,20,${(0.72 * a).toFixed(3)})`; roundRect(x - bw / 2, y - bh / 2, bw, bh, 4); ctx.fill();
      ctx.fillStyle = `rgba(240,236,226,${a.toFixed(3)})`;
      const y0 = y - (d.lines.length - 1) * DLH / 2;
      for (let i = 0; i < d.lines.length; i++) ctx.fillText(d.lines[i], x, y0 + i * DLH);
    }
    T.stats.districts = n; return n;
  };
  return T;
}
