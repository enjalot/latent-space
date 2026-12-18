/** preview: the continent preview levels (lod1..3), optional. For level L each cell belongs to the group of its cluster
 *  whose coarse hexagon (cube-round of (q, r) / 2^L, the pipeline's rule) contains it; the group's picture is drawn
 *  across the group's cells, so a territory is one shape filled with same-size pictures, clipped to its own cells.
 *  Works per loaded block: addBlock computes each cell's group, picture slot and cover box for every level.
 *  Sheets: manifest.lod[].atlas (atlas/{px}/L{L}/p{page}.webp, group i at page i / 256, slot i % 256). */
import { SQ3 } from './bundle.js';

// the pipeline's grouping, copied from CONTRACT-CHANGES.md "hexmap-1" (exact cube rounding, ties up)
function cround(qf, rf) {
  const x = qf, z = rf, y = -x - z;
  let rx = Math.floor(x + 0.5), ry = Math.floor(y + 0.5), rz = Math.floor(z + 0.5);
  const dx = Math.abs(rx - x), dy = Math.abs(ry - y), dz = Math.abs(rz - z);
  if (dx > dy && dx > dz) rx = -ry - rz; else if (dy > dz) ry = -rx - rz; else rz = -rx - ry;
  return [rx, rz];
}
const NB = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];

export function createPreview(B, R, O, opts = {}) {
  const layersN = opts.layers ?? 16;
  const tex = R.sheetArray(96, layersN); const free = Array.from({ length: layersN }, (_, i) => layersN - 1 - i);
  const P = { levels: [], tex, stats: { sheets: 0, unmatched: 0 }, onChange: () => {} };
  let frame = 0, inflight = 0;
  for (const g of B.lods || []) P.levels.push({ L: g.level, f: 2 ** g.level, g, sheets: new Map(), sheetCells: new Map(), clusterSheets: new Map() });
  const level = L => P.levels.find(l => l.L === L);
  const blocks = new Set();
  /** groups, slots and cover boxes for one block's cells, at every level */
  P.addBlock = blk => {
    blk.lod = {};
    for (const lv of P.levels) {
      const { f, g } = lv, n = blk.n, group = new Int32Array(n), centres = new Float32Array(n * 3), slots = new Int16Array(n * 2).fill(-1);
      const box = new Map();
      for (let i = 0; i < n; i++) {
        const q = blk.qr[i * 2], r = blk.qr[i * 2 + 1], cl = blk.cluster[i];
        let [Q, Rr] = cround(q / f, r / f), k = g.index.get(`${cl}:${Q}:${Rr}`);
        if (k === undefined) {     // rounding ties may differ from the pipeline's: take the nearest coarse hexagon of this cluster
          let bd = Infinity; const x = SQ3 * (q + r / 2), y = 1.5 * r;
          for (const [dq, dr] of NB) { const kk = g.index.get(`${cl}:${Q + dq}:${Rr + dr}`); if (kk === undefined) continue;
            const d = (SQ3 * f * (Q + dq + (Rr + dr) / 2) - x) ** 2 + (1.5 * f * (Rr + dr) - y) ** 2; if (d < bd) { bd = d; k = kk; } }
        }
        group[i] = k ?? -1; if (k === undefined) { P.stats.unmatched++; continue; }
        const x = SQ3 * (q + r / 2), y = 1.5 * r; let b = box.get(k); if (!b) box.set(k, b = [Infinity, Infinity, -Infinity, -Infinity]);
        b[0] = Math.min(b[0], x - .87); b[1] = Math.min(b[1], y - 1); b[2] = Math.max(b[2], x + .87); b[3] = Math.max(b[3], y + 1);
        const page = Math.floor(k / 256); slots[i * 2 + 1] = k % 256;
        let a = lv.sheetCells.get(page); if (!a) lv.sheetCells.set(page, a = []); a.push([blk, i]);
        let cs = lv.clusterSheets.get(cl); if (!cs) lv.clusterSheets.set(cl, cs = new Set()); cs.add(page);
        const st = lv.sheets.get(page); if (st?.state === 'ready') slots[i * 2] = st.layer;
      }
      for (let i = 0; i < n; i++) {     // square covering the group's cells in this block, centred on them
        const b = box.get(group[i]); if (!b) continue;
        centres[i * 3] = (b[0] + b[2]) / 2 - O[0]; centres[i * 3 + 1] = (b[1] + b[3]) / 2 - O[1]; centres[i * 3 + 2] = Math.max(b[2] - b[0], b[3] - b[1]) / 2;
      }
      const pages = new Set(); for (let i = 0; i < n; i++) if (group[i] >= 0) pages.add(Math.floor(group[i] / 256));
      blk.lod[lv.L] = { slots, pages: [...pages], buf: R.lodBuffers(centres, slots), dirty: false };
    }
    blocks.add(blk);
  };
  P.removeBlock = blk => {
    for (const lv of P.levels) {
      for (const p of blk.lod?.[lv.L]?.pages || []) { const a = lv.sheetCells.get(p); if (!a) continue; const b = a.filter(e => e[0] !== blk); if (b.length) lv.sheetCells.set(p, b); else lv.sheetCells.delete(p); }
      R.dropLod(blk.lod?.[lv.L]?.buf);
    }
    blk.lod = null; blocks.delete(blk);
  };
  function setLayer(lv, s, layer) { for (const [blk, i] of lv.sheetCells.get(s) || []) { const d = blk.lod?.[lv.L]; if (d) { d.slots[i * 2] = layer; d.dirty = true; } } }
  function load(lv, s) {
    const st = { state: 'loading', used: frame, ctrl: new AbortController() }; lv.sheets.set(s, st); inflight++;
    B.fetchLodSheet(lv.L, s, st.ctrl.signal).then(bm => {
      if (!bm) { st.state = 'none'; return; }
      let layer = free.pop();
      if (layer === undefined) {
        let victim = null;
        for (const l of P.levels) for (const [k, t] of l.sheets) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[2].used)) victim = [l, k, t];
        if (!victim) { bm.close?.(); st.state = 'full'; return; }
        layer = victim[2].layer; setLayer(victim[0], victim[1], -1); victim[0].sheets.delete(victim[1]);
      }
      R.putSheet(tex, layer, bm); bm.close?.(); st.state = 'ready'; st.layer = layer; setLayer(lv, s, layer); P.stats.sheets++;
    }).catch(e => { if (e.name === 'AbortError') lv.sheets.delete(s); else st.state = 'none'; })
      .finally(() => { inflight--; P.onChange(); });
  }
  /** want the sheets of levels Ls for these visible clusters (nearest first) */
  P.update = (Ls, visibleClusters) => {
    frame++; let want = 0;
    for (const L of Ls) {
      const lv = level(L); if (!lv) continue;
      const list = [];
      for (const c of visibleClusters) for (const s of lv.clusterSheets.get(c.id) || []) if (!list.includes(s)) list.push(s);
      const keep = new Set(list.slice(0, layersN));
      for (const [s, st] of lv.sheets) { if (keep.has(s)) st.used = frame; else if (st.state === 'loading') st.ctrl.abort(); else if (st.state === 'full') lv.sheets.delete(s); }
      for (const s of keep) { if (lv.sheets.has(s)) continue; want++; if (inflight < (opts.inflight ?? 3)) load(lv, s); }
    }
    for (const blk of blocks) for (const lv of P.levels) { const d = blk.lod?.[lv.L]; if (d?.dirty) { R.updateLod(d.buf, d.slots); d.dirty = false; } }
    return want;
  };
  P.level = level;
  P.pending = () => inflight;
  P.dispose = () => { for (const lv of P.levels) for (const st of lv.sheets.values()) st.ctrl?.abort(); for (const b of [...blocks]) P.removeBlock(b); R.dropTex(tex); };
  return P;
}
