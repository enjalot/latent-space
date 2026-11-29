/** geom: everything derived from cell adjacency, built once per bundle.
 *  - a (q, r) lookup grid (cell index + 1, 0 = water)
 *  - cluster borders: every hexagon edge between a territory's cell and a cell that is not in that territory
 *  - family land (see below); family borders = the edges of that land
 *  Segments are hexagon edges in map units, relative to origin O (float32 keeps precision near O). */
import { SQ3 } from './bundle.js';

export const NB = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];
const CORNER = Array.from({ length: 6 }, (_, k) => { const a = (Math.PI / 180) * (60 * k - 30); return [Math.cos(a), Math.sin(a)]; });
// the two corners shared with the neighbour in direction j
const EDGE = NB.map(([dq, dr]) => {
  const vx = SQ3 * (dq + dr / 2), vy = 1.5 * dr;
  const ord = CORNER.map((c, k) => [c[0] * vx + c[1] * vy, k]).sort((a, b) => b[0] - a[0]);
  return [ord[0][1], ord[1][1]];
});

export function buildGeom(B, O) {
  const t0 = performance.now(), C = B.cells, n = C.n;
  let q0 = Infinity, q1 = -Infinity, r0 = Infinity, r1 = -Infinity;
  for (let i = 0; i < n; i++) { q0 = Math.min(q0, C.q[i]); q1 = Math.max(q1, C.q[i]); r0 = Math.min(r0, C.r[i]); r1 = Math.max(r1, C.r[i]); }
  q0 -= 3; r0 -= 3; q1 += 3; r1 += 3;
  const GW = q1 - q0 + 1, GH = r1 - r0 + 1, grid = new Int32Array(GW * GH);
  for (let i = 0; i < n; i++) grid[(C.r[i] - r0) * GW + (C.q[i] - q0)] = i + 1;
  const at = (q, r) => (q < q0 || q > q1 || r < r0 || r > r1 ? 0 : grid[(r - r0) * GW + (q - q0)]);
  const famOfCluster = id => B.byId.get(id)?.family ?? -1;
  const fam = new Int32Array(n); for (let i = 0; i < n; i++) fam[i] = famOfCluster(C.cluster[i]);

  const seg = (out, x, y, j) => { const [a, b] = EDGE[j]; out.push(x + CORNER[a][0] - O[0], y + CORNER[a][1] - O[1], x + CORNER[b][0] - O[0], y + CORNER[b][1] - O[1]); };
  // cluster borders, grouped by cluster (cells are sorted by cluster)
  const cs = [], clusterRange = new Map();
  for (const c of B.clusters) {
    const start = cs.length / 4;
    for (let i = c.cell_start; i < c.cell_start + c.n_cells; i++) for (let j = 0; j < 6; j++) {
      const o = at(C.q[i] + NB[j][0], C.r[i] + NB[j][1]); if (o && C.cluster[o - 1] === C.cluster[i]) continue;
      seg(cs, C.x[i], C.y[i], j);
    }
    clusterRange.set(c.id, [start, cs.length / 4 - start]);
  }
  // family land: closing of the family's cells (within 3 hexagons, then keep those whose neighbours are all within 3),
  // so a family is one country with a one-hexagon coast and no single-hexagon lakes; where two families come within
  // 3 hexagons of each other the hexagon belongs to neither, so countries keep water between them
  const N2 = [];
  const RAD = 3;
  for (let dq = -RAD; dq <= RAD; dq++) for (let dr = -RAD; dr <= RAD; dr++) if ((Math.abs(dq) + Math.abs(dr) + Math.abs(dq + dr)) / 2 <= RAD && (dq || dr)) N2.push([dq, dr]);
  const near = new Int16Array(GW * GH).fill(-1);          // -1 none, >= 0 family, -2 two families
  const mark = (q, r, f) => { const k = (r - r0) * GW + (q - q0); const v = near[k]; near[k] = v === -1 || v === f ? f : -2; };
  for (let i = 0; i < n; i++) { mark(C.q[i], C.r[i], fam[i]); for (const [dq, dr] of N2) { const q = C.q[i] + dq, r = C.r[i] + dr; if (q >= q0 && q <= q1 && r >= r0 && r <= r1) mark(q, r, fam[i]); } }
  const land = new Int16Array(GW * GH).fill(-1);
  for (let r = r0 + 1; r < r1; r++) for (let q = q0 + 1; q < q1; q++) {
    const k = (r - r0) * GW + (q - q0), f = near[k];
    if (grid[k]) { land[k] = fam[grid[k] - 1]; continue; }
    if (f < 0) continue;
    let ok = true; for (const [dq, dr] of NB) { const v = near[(r + dr - r0) * GW + (q + dq - q0)]; if (v !== f) { ok = false; break; } }
    if (ok) land[k] = f;
  }
  const regionFam = (q, r) => (q < q0 || q > q1 || r < r0 || r > r1 ? -1 : land[(r - r0) * GW + (q - q0)]);
  const landPts = [], fs = [];
  for (let k = 0; k < land.length; k++) {
    const f = land[k]; if (f < 0) continue;
    const q = q0 + (k % GW), r = r0 + Math.floor(k / GW), x = SQ3 * (q + r / 2), y = 1.5 * r;
    landPts.push(x - O[0], y - O[1]);
    for (let j = 0; j < 6; j++) if (regionFam(q + NB[j][0], r + NB[j][1]) !== f) seg(fs, x, y, j);
  }
  const g = {
    grid, q0, r0, GW, GH, at,
    clusterSegs: new Float32Array(cs), clusterRange, familySegs: new Float32Array(fs), land: new Float32Array(landPts),
    ms: Math.round(performance.now() - t0),
  };
  /** cell index at map point (x, y), or -1 (axial rounding) */
  g.cellAt = (x, y) => {
    const rf = y / 1.5, qf = x / SQ3 - rf / 2, sf = -qf - rf;
    let q = Math.round(qf), r = Math.round(rf); const s = Math.round(sf);
    const dq = Math.abs(q - qf), dr = Math.abs(r - rf), ds = Math.abs(s - sf);
    if (dq > dr && dq > ds) q = -r - s; else if (dr > ds) r = -q - s;
    return at(q, r) - 1;
  };
  /** nearest cell within `rings` hexagons of map point (x, y), or -1 */
  g.nearCell = (x, y, rings = 6) => {
    const c = g.cellAt(x, y); if (c >= 0) return c;
    const rf = y / 1.5, qc = Math.round(x / SQ3 - rf / 2), rc = Math.round(rf); let best = -1, bd = Infinity;
    for (let dr = -rings; dr <= rings; dr++) for (let dq = -rings; dq <= rings; dq++) {
      const o = at(qc + dq, rc + dr); if (!o) continue;
      const d = (C.x[o - 1] - x) ** 2 + (C.y[o - 1] - y) ** 2; if (d < bd) { bd = d; best = o - 1; }
    }
    return best;
  };
  return g;
}
