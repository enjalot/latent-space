/** preview: the continent preview levels (lod1..3). For level L each cell belongs to the group of its cluster whose
 *  coarse hexagon (cube-round of (q, r) / 2^L) contains it; the group's picture is drawn across all of the group's
 *  cells, so a territory is one shape filled with same-size pictures, clipped to its own cells (no cell edges).
 *  Sheets: as the pipeline builds them, atlas/{px}/L{L}/{bq}_{br}.webp over blocks of the coarse (Q, R) (manifest.lod[].atlas);
 *  or atlas/{px}/L{L}/{s}.webp with s = floor(group / 256) (the viewer's synthetic bundle). */
import { SQ3 } from './bundle.js';

function cround(qf, rf) {
  const sf = -qf - rf; let q = Math.round(qf), r = Math.round(rf); const s = Math.round(sf);
  const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
  if (dq > dr && dq > ds) q = -r - s; else if (dr > ds) r = -q - s;
  return [q, r];
}

export function createPreview(B, R, O, opts = {}) {
  const C = B.cells, n = C.n, layersN = opts.layers ?? 16;
  const tex = R.sheetArray(96, layersN); const free = Array.from({ length: layersN }, (_, i) => layersN - 1 - i);
  const P = { levels: [], tex, stats: { sheets: 0, unmatched: 0 }, onChange: () => {} };
  let frame = 0, inflight = 0;
  for (const g of B.lods || []) {
    const f = 2 ** g.level, group = new Int32Array(n), centres = new Float32Array(n * 2), slots = new Int16Array(n * 2).fill(-1);
    const sheetCells = new Map(), clusterSheets = new Map(), byBlock = /\{bq\}/.test(g.meta.atlas || '');
    for (let i = 0; i < n; i++) {
      let [Q, Rr] = cround(C.q[i] / f, C.r[i] / f), k = g.index.get(`${C.cluster[i]}:${Q}:${Rr}`);
      if (k === undefined) {     // rounding ties may differ from the pipeline's: take the nearest coarse hexagon of this cluster
        let bd = Infinity; const x = C.x[i], y = C.y[i], q0 = Q, r0 = Rr;
        for (const [dq, dr] of [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]]) {
          const kk = g.index.get(`${C.cluster[i]}:${q0 + dq}:${r0 + dr}`); if (kk === undefined) continue;
          const d = (SQ3 * f * (q0 + dq + (r0 + dr) / 2) - x) ** 2 + (1.5 * f * (r0 + dr) - y) ** 2; if (d < bd) { bd = d; k = kk; Q = q0 + dq; Rr = r0 + dr; }
        }
      }
      group[i] = k ?? -1; if (k === undefined) { P.stats.unmatched++; continue; }
      centres[i * 2] = SQ3 * f * (Q + Rr / 2) - O[0]; centres[i * 2 + 1] = 1.5 * f * Rr - O[1];
      let s;
      if (byBlock) { const bq = Math.floor(Q / 16), br = Math.floor(Rr / 16); s = `${bq}_${br}`; slots[i * 2 + 1] = (Rr - 16 * br) * 16 + (Q - 16 * bq); }
      else { s = Math.floor(k / 256); slots[i * 2 + 1] = k % 256; } let a = sheetCells.get(s); if (!a) sheetCells.set(s, a = []); a.push(i);
      let cs = clusterSheets.get(C.cluster[i]); if (!cs) clusterSheets.set(C.cluster[i], cs = new Set()); cs.add(s);
    }
    P.levels.push({ L: g.level, f, group, slots, sheetCells, clusterSheets, buf: R.lodBuffers(centres, slots), sheets: new Map(), dirty: false });
  }
  const level = L => P.levels.find(l => l.L === L);
  function setLayer(lv, s, layer) { for (const i of lv.sheetCells.get(s) || []) lv.slots[i * 2] = layer; lv.dirty = true; }
  function load(lv, s) {
    const st = { state: 'loading', used: frame, ctrl: new AbortController() }; lv.sheets.set(s, st); inflight++;
    B.fetchLodSheet(lv.L, s, st.ctrl.signal).then(bm => {
      if (!bm) { st.state = 'none'; return; }
      let layer = free.pop();
      if (layer === undefined) {
        let victim = null;
        for (const l of P.levels) for (const [k, t] of l.sheets) if (t.state === 'ready' && t.used < frame && (!victim || t.used < victim[2].used)) victim = [l, k, t];
        if (!victim) { bm.close?.(); lv.sheets.delete(s); return; }
        layer = victim[2].layer; setLayer(victim[0], victim[1], -1); victim[0].sheets.delete(victim[1]);
      }
      R.putSheet(tex, layer, bm); bm.close?.(); st.state = 'ready'; st.layer = layer; setLayer(lv, s, layer); P.stats.sheets++;
    }).catch(e => { if (e.name === 'AbortError') lv.sheets.delete(s); else st.state = 'none'; })
      .finally(() => { inflight--; P.onChange(); });
  }
  /** want the sheets of level L for these visible clusters (nearest first) */
  P.update = (Ls, visibleClusters) => {
    frame++; let want = 0;
    for (const L of Ls) {
      const lv = level(L); if (!lv) continue;
      const list = [];
      for (const c of visibleClusters) for (const s of lv.clusterSheets.get(c.id) || []) if (!list.includes(s)) list.push(s);
      const keep = new Set(list.slice(0, layersN));
      for (const [s, st] of lv.sheets) { if (keep.has(s)) st.used = frame; else if (st.state === 'loading') st.ctrl.abort(); }
      for (const s of keep) { if (lv.sheets.has(s)) continue; want++; if (inflight < (opts.inflight ?? 3)) load(lv, s); }
    }
    for (const lv of P.levels) if (lv.dirty) { R.updateLod(lv.buf, lv.slots); lv.dirty = false; }
    return want;
  };
  P.level = level;
  P.pending = () => inflight;
  P.dispose = () => { for (const lv of P.levels) for (const st of lv.sheets.values()) st.ctrl?.abort(); };
  return P;
}
