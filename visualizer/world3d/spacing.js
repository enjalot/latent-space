/** spacing: overlap-removal and spatial-arrangement strategies for top-level cluster shapes (up to thousands of rooms).
 *  Modes:
 *    legacy     the original sequential Gauss-Seidel bounding-sphere push (top.js default)
 *    jacobi     estimate natural uniform scale first, then order-independent damped Jacobi on bounding spheres
 *    shape      actual-shape directional clearance (shape-SAT on sampled shell voxels) + scale-first Jacobi
 *    prism      3D PRISM: k-NN + MST edge-preserving stress majorization + actual-shape clearance
 *    cartogram  smooth density-equalizing 3D warp (equal flight corridors everywhere) + shape-SAT polish
 *  All modes mutate `items[i].position` in place and return live faithfulness metrics against `mapHome`. */

const MAX_SURF = 48;

/** Sample up to MAX_SURF representative outer points in item-local metres for directional support queries. */
function surfaceOf(it) {
  if (it.vox) {
    const sh = it.vox, cells = sh.cells, g = sh.g, s = it.size, n = cells.length / 4;
    if (!n) return null;
    const pts = [];
    // Always keep the 6 axial extremes so narrow/elongated tips are never missed
    let minX = 0, maxX = 0, minY = 0, maxY = 0, minZ = 0, maxZ = 0;
    for (let k = 1; k < n; k++) {
      const o = k * 4;
      if (cells[o] < cells[minX * 4]) minX = k; if (cells[o] > cells[maxX * 4]) maxX = k;
      if (cells[o + 1] < cells[minY * 4 + 1]) minY = k; if (cells[o + 1] > cells[maxY * 4 + 1]) maxY = k;
      if (cells[o + 2] < cells[minZ * 4 + 2]) minZ = k; if (cells[o + 2] > cells[maxZ * 4 + 2]) maxZ = k;
    }
    const picked = new Set([minX, maxX, minY, maxY, minZ, maxZ]);
    const step = Math.max(1, n / Math.max(1, MAX_SURF - picked.size));
    for (let f = 0; f < n && picked.size < MAX_SURF; f += step) picked.add(Math.floor(f));
    const halfCell = s / g;
    for (const k of picked) {
      const o = k * 4;
      const x = ((cells[o] + 0.5) / g * 2 - 1) * s;
      const y = ((cells[o + 1] + 0.5) / g * 2 - 1) * s;
      const z = ((cells[o + 2] + 0.5) / g * 2 - 1) * s;
      pts.push(x, y, z);
    }
    return { pts: new Float32Array(pts), pad: halfCell * 1.15 };
  }
  if (it.hull?.v?.length) {
    const v = it.hull.v, s = it.size, step = Math.max(1, Math.floor(v.length / MAX_SURF)), pts = [];
    for (let k = 0; k < v.length; k += step) pts.push(v[k][0] * s, v[k][1] * s, v[k][2] * s);
    return { pts: new Float32Array(pts), pad: 0 };
  }
  return null;
}

/** Max projection of local surface points along unit vector (ux, uy, uz), or bounding sphere fallback. */
function support(surf, fallbackR, ux, uy, uz) {
  if (!surf) return fallbackR;
  const p = surf.pts;
  let m = -Infinity;
  for (let k = 0; k < p.length; k += 3) {
    const d = p[k] * ux + p[k + 1] * uy + p[k + 2] * uz;
    if (d > m) m = d;
  }
  return m + surf.pad;
}

function median(arr) {
  if (!arr.length) return 1;
  const s = arr.slice().sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}

function percentile(arr, p) {
  if (!arr.length) return 1;
  const s = arr.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.max(0, Math.floor(s.length * p)))];
}

function meanCenter(pts) {
  const n = pts.length || 1;
  let x = 0, y = 0, z = 0;
  for (let i = 0; i < pts.length; i++) { x += pts[i][0]; y += pts[i][1]; z += pts[i][2]; }
  return [x / n, y / n, z / n];
}

function distMatrix(pts) {
  const n = pts.length, D = new Float64Array(n * n);
  for (let i = 0; i < n; i++) {
    const a = pts[i];
    for (let j = i + 1; j < n; j++) {
      const b = pts[j], d = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
      D[i * n + j] = D[j * n + i] = d;
    }
  }
  return D;
}

function kNearest(D, n, k) {
  const out = new Array(n);
  // Only 5–8 neighbours are needed. Keep the short sorted prefix instead
  // of sorting every distance in each row of the world.
  for (let i = 0; i < n; i++) {
    const row = i * n, near = [];
    for (let j = 0; j < n; j++) {
      if (i === j) continue;
      const d = D[row + j];
      if (near.length === k && d >= D[row + near[k - 1]]) continue;
      let at = near.length;
      while (at && d < D[row + near[at - 1]]) at--;
      near.splice(at, 0, j);
      if (near.length > k) near.pop();
    }
    out[i] = near;
  }
  return out;
}

/** Build a connected symmetric k-NN + Prim MST edge list from distance matrix D. */
function neighborEdges(D, n, k = 8) {
  const seen = new Set(), edges = [];
  const add = (a, b) => {
    const i = Math.min(a, b), j = Math.max(a, b), key = i * n + j;
    if (i === j || seen.has(key)) return;
    seen.add(key);
    edges.push([i, j, D[i * n + j]]);
  };
  const knn = kNearest(D, n, k);
  for (let i = 0; i < n; i++) for (const j of knn[i]) add(i, j);
  // Prim MST guarantees one connected component so no island drifts free
  const inTree = new Uint8Array(n); inTree[0] = 1;
  const bestD = new Float64Array(n), bestP = new Int32Array(n);
  for (let i = 1; i < n; i++) { bestD[i] = D[i]; bestP[i] = 0; }
  for (let step = 1; step < n; step++) {
    let u = -1, bd = Infinity;
    for (let i = 1; i < n; i++) if (!inTree[i] && bestD[i] < bd) { bd = bestD[i]; u = i; }
    if (u < 0) break;
    inTree[u] = 1; add(bestP[u], u);
    for (let v = 1; v < n; v++) if (!inTree[v] && D[u * n + v] < bestD[v]) { bestD[v] = D[u * n + v]; bestP[v] = u; }
  }
  return edges;
}

function spearman(a, b) {
  const m = a.length; if (m < 2) return 1;
  const rank = v => {
    const ord = Array.from({ length: m }, (_, i) => i).sort((i, j) => v[i] - v[j]);
    const r = new Float64Array(m);
    for (let i = 0; i < m; i++) r[ord[i]] = i;
    return r;
  };
  const ra = rank(a), rb = rank(b), mean = (m - 1) / 2;
  let num = 0, da = 0, db = 0;
  for (let i = 0; i < m; i++) { const x = ra[i] - mean, y = rb[i] - mean; num += x * y; da += x * x; db += y * y; }
  return num / (Math.sqrt(da * db) || 1);
}

function measureFaithfulness(refPts, finPts, surfs, bounds, pad, mode, ms, overlaps) {
  const n = refPts.length;
  if (n < 2) return { mode, scale: 1, disp: 0, maxDisp: 0, nn5: 1, rho: 1, ms, overlaps };
  const c0 = meanCenter(refPts), c1 = meanCenter(finPts);
  let r0sq = 0, r1sq = 0;
  for (let i = 0; i < n; i++) {
    r0sq += (refPts[i][0] - c0[0]) ** 2 + (refPts[i][1] - c0[1]) ** 2 + (refPts[i][2] - c0[2]) ** 2;
    r1sq += (finPts[i][0] - c1[0]) ** 2 + (finPts[i][1] - c1[1]) ** 2 + (finPts[i][2] - c1[2]) ** 2;
  }
  const r0 = Math.sqrt(r0sq / n) || 1, r1 = Math.sqrt(r1sq / n) || 1, scale = r1 / r0;
  let dispSum = 0, maxDisp = 0;
  for (let i = 0; i < n; i++) {
    const dx = (finPts[i][0] - c1[0]) / scale - (refPts[i][0] - c0[0]);
    const dy = (finPts[i][1] - c1[1]) / scale - (refPts[i][1] - c0[1]);
    const dz = (finPts[i][2] - c1[2]) / scale - (refPts[i][2] - c0[2]);
    const d = Math.hypot(dx, dy, dz) / r0;
    dispSum += d; if (d > maxDisp) maxDisp = d;
  }
  const D0 = distMatrix(refPts), D1 = distMatrix(finPts);
  const k = Math.min(5, n - 1), nn0 = kNearest(D0, n, k), nn1 = kNearest(D1, n, k);
  let hits = 0;
  for (let i = 0; i < n; i++) { const s = new Set(nn0[i]); for (const j of nn1[i]) if (s.has(j)) hits++; }
  const nn5 = hits / (n * k);
  // Spearman over up to ~3000 pairs (subsampled deterministically if n is large)
  const totalPairs = (n * (n - 1)) / 2, stride = Math.max(1, Math.floor(totalPairs / 3000));
  const v0 = [], v1 = [];
  let idx = 0;
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    if (idx++ % stride === 0) { v0.push(D0[i * n + j]); v1.push(D1[i * n + j]); }
  }
  const rho = spearman(v0, v1);
  // Count true surface overlaps (directional SAT with 0 pad)
  let surfOv = 0;
  for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
    const d = D1[i * n + j];
    if (d >= bounds[i] + bounds[j]) continue;
    if (!surfs[i] && !surfs[j]) { surfOv++; continue; }
    const inv = 1 / (d || 1e-6);
    const ux = (finPts[j][0] - finPts[i][0]) * inv, uy = (finPts[j][1] - finPts[i][1]) * inv, uz = (finPts[j][2] - finPts[i][2]) * inv;
    if (support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz) > d + 1e-3) surfOv++;
  }
  return { mode, scale, disp: dispSum / n, maxDisp, nn5, rho, ms, overlaps, surfOv, pad };
}

export function spaceItems(list, { mode = 'legacy', gap = 1.3, expand = 1.0, mapHome = null } = {}) {
  const t0 = performance.now();
  const n = list.length;
  const start = list.map(it => it.position.slice());
  const refPts = mapHome && mapHome.length === n ? mapHome : start;
  if (n < 2) return { mode, scale: 1, disp: 0, maxDisp: 0, nn5: 1, rho: 1, ms: 0, overlaps: 0, surfOv: 0 };

  const bounds = list.map(it => it.bound ?? it.reach);
  const radii = list.map(it => it.baseRadius ?? it.reach);
  const surfs = mode === 'legacy' || mode === 'jacobi' ? list.map(() => null) : list.map(surfaceOf);
  const medR = median(radii);
  // Map the existing `gap` slider (0.6..2.5, default 1.3) onto an actual surface corridor width for shape-based modes
  const corridorPad = medR * Math.max(0.05, (gap - 0.55) * 0.7);

  let overlaps = 0;

  if (mode === 'legacy') {
    for (let pass = 0; pass < 240; pass++) {
      let moved = false; overlaps = 0;
      for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
        const a = list[i], b = list[j];
        const dx = b.position[0] - a.position[0], dy = b.position[1] - a.position[1], dz = b.position[2] - a.position[2];
        const d = Math.hypot(dx, dy, dz) || 1e-6, need = (bounds[i] + bounds[j]) * gap;
        if (d >= need) continue;
        overlaps++;
        const push = (need - d) / d, wa = b.reach / (a.reach + b.reach), wb = 1 - wa; moved = true;
        a.position[0] -= dx * push * wa; a.position[1] -= dy * push * wa; a.position[2] -= dz * push * wa;
        b.position[0] += dx * push * wb; b.position[1] += dy * push * wb; b.position[2] += dz * push * wb;
      }
      if (!moved) break;
      if (pass < 200) for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) list[i].position[k] += (start[i][k] - list[i].position[k]) * 0.02;
    }
  } else if (mode === 'jacobi') {
    const D0 = distMatrix(start), nn6 = kNearest(D0, n, 6), c0 = meanCenter(start);
    const ratios = [];
    for (let i = 0; i < n; i++) for (const j of nn6[i]) {
      const d = D0[i * n + j];
      if (d > 1e-6) ratios.push(((bounds[i] + bounds[j]) * gap) / d);
    }
    const s0 = Math.min(9, Math.max(0.8, percentile(ratios, 0.72) * expand));
    const home = start.map(p => [c0[0] + (p[0] - c0[0]) * s0, c0[1] + (p[1] - c0[1]) * s0, c0[2] + (p[2] - c0[2]) * s0]);
    for (let i = 0; i < n; i++) list[i].position = home[i].slice();
    const disp = new Float64Array(n * 3), cnt = new Int32Array(n);
    for (let pass = 0; pass < 220; pass++) {
      disp.fill(0); cnt.fill(0); overlaps = 0;
      for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
        const a = list[i].position, b = list[j].position;
        const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
        const d = Math.hypot(dx, dy, dz) || 1e-6, need = (bounds[i] + bounds[j]) * gap;
        if (d >= need) continue;
        overlaps++;
        const ov = (need - d) / d, wa = bounds[j] / (bounds[i] + bounds[j]), wb = 1 - wa;
        disp[i * 3] -= dx * ov * wa; disp[i * 3 + 1] -= dy * ov * wa; disp[i * 3 + 2] -= dz * ov * wa;
        disp[j * 3] += dx * ov * wb; disp[j * 3 + 1] += dy * ov * wb; disp[j * 3 + 2] += dz * ov * wb;
        cnt[i]++; cnt[j]++;
      }
      if (!overlaps) break;
      for (let i = 0; i < n; i++) {
        if (cnt[i]) {
          const w = 0.75 / cnt[i], p = list[i].position;
          p[0] += disp[i * 3] * w; p[1] += disp[i * 3 + 1] * w; p[2] += disp[i * 3 + 2] * w;
        }
        if (pass < 160) {
          const p = list[i].position, h = home[i];
          p[0] += (h[0] - p[0]) * 0.06; p[1] += (h[1] - p[1]) * 0.06; p[2] += (h[2] - p[2]) * 0.06;
        }
      }
    }
  } else if (mode === 'shape') {
    const D0 = distMatrix(start), nn6 = kNearest(D0, n, 6), c0 = meanCenter(start);
    const ratios = [];
    for (let i = 0; i < n; i++) for (const j of nn6[i]) {
      const d = D0[i * n + j];
      if (d <= 1e-6) continue;
      const ux = (start[j][0] - start[i][0]) / d, uy = (start[j][1] - start[i][1]) / d, uz = (start[j][2] - start[i][2]) / d;
      const need = support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz) + corridorPad;
      ratios.push(need / d);
    }
    const s0 = Math.min(7, Math.max(0.8, percentile(ratios, 0.72) * expand));
    const home = start.map(p => [c0[0] + (p[0] - c0[0]) * s0, c0[1] + (p[1] - c0[1]) * s0, c0[2] + (p[2] - c0[2]) * s0]);
    for (let i = 0; i < n; i++) list[i].position = home[i].slice();
    overlaps = runShapeSat(list, home, surfs, bounds, radii, corridorPad, 220, 165, 0.06);
  } else if (mode === 'prism') {
    const D0 = distMatrix(start), edges = neighborEdges(D0, n, 8), c0 = meanCenter(start);
    const ratios = [];
    for (const [i, j, d] of edges) {
      if (d <= 1e-6) continue;
      const ux = (start[j][0] - start[i][0]) / d, uy = (start[j][1] - start[i][1]) / d, uz = (start[j][2] - start[i][2]) / d;
      const need = support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz) + corridorPad;
      ratios.push(need / d);
    }
    // Start slightly tighter than pure anchor so dense pockets expand coherently through neighbor springs
    const s0 = Math.min(6, Math.max(0.75, percentile(ratios, 0.58) * expand));
    const home = start.map(p => [c0[0] + (p[0] - c0[0]) * s0, c0[1] + (p[1] - c0[1]) * s0, c0[2] + (p[2] - c0[2]) * s0]);
    for (let i = 0; i < n; i++) list[i].position = home[i].slice();

    // Precompute normalized edge rest lengths & inverse-distance weights
    const medD = median(edges.map(e => e[2])) || 1;
    const edgeData = edges.map(([i, j, d]) => {
      const dd = Math.max(d, medD * 0.15);
      return { i, j, rest: dd * s0, w: 1 / ((dd / medD) ** 1.5 + 0.15) };
    });
    const wSum = new Float64Array(n);
    for (const e of edgeData) { wSum[e.i] += e.w; wSum[e.j] += e.w; }

    const sDisp = new Float64Array(n * 3), cDisp = new Float64Array(n * 3), cCnt = new Int32Array(n);
    for (let pass = 0; pass < 200; pass++) {
      // 1) Stress-majorization step on k-NN + MST graph (preserves coherent neighborhoods & edge directions)
      if (pass < 150) {
        sDisp.fill(0);
        for (const e of edgeData) {
          const a = list[e.i].position, b = list[e.j].position;
          const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
          const d = Math.hypot(dx, dy, dz) || 1e-6;
          // Target length expands smoothly when two graph neighbors need more clearance than s0 * d0
          const ux = dx / d, uy = dy / d, uz = dz / d;
          const need = support(surfs[e.i], bounds[e.i], ux, uy, uz) + support(surfs[e.j], bounds[e.j], -ux, -uy, -uz) + corridorPad;
          const target = Math.max(e.rest, need);
          const diff = (d - target) / d * e.w;
          sDisp[e.i * 3] += dx * diff; sDisp[e.i * 3 + 1] += dy * diff; sDisp[e.i * 3 + 2] += dz * diff;
          sDisp[e.j * 3] -= dx * diff; sDisp[e.j * 3 + 1] -= dy * diff; sDisp[e.j * 3 + 2] -= dz * diff;
        }
        const step = 0.28 * (1 - pass / 170);
        for (let i = 0; i < n; i++) {
          const inv = step / (wSum[i] || 1), p = list[i].position, h = home[i];
          p[0] += sDisp[i * 3] * inv + (h[0] - p[0]) * 0.015;
          p[1] += sDisp[i * 3 + 1] * inv + (h[1] - p[1]) * 0.015;
          p[2] += sDisp[i * 3 + 2] * inv + (h[2] - p[2]) * 0.015;
        }
      }
      // 2) Non-overlap shape-SAT step across all pairs
      overlaps = shapeSatStep(list, surfs, bounds, radii, corridorPad, cDisp, cCnt, 0.72);
      if (pass >= 150 && !overlaps) break;
    }
  } else if (mode === 'cartogram') {
    // Density-equalizing 3D warp: smoothly opens crowded cores and pulls sparse outer clusters inward
    // so flight corridors feel evenly canyon-like across the entire world while preserving topology.
    const D0 = distMatrix(start), edges = neighborEdges(D0, n, 8), c0 = meanCenter(start);
    const ratios = [];
    for (const [i, j, d] of edges) {
      if (d <= 1e-6) continue;
      const ux = (start[j][0] - start[i][0]) / d, uy = (start[j][1] - start[i][1]) / d, uz = (start[j][2] - start[i][2]) / d;
      const need = support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz) + corridorPad;
      ratios.push(need / d);
    }
    const s0 = Math.min(5.5, Math.max(0.75, percentile(ratios, 0.5) * expand));
    for (let i = 0; i < n; i++) {
      list[i].position = [c0[0] + (start[i][0] - c0[0]) * s0, c0[1] + (start[i][1] - c0[1]) * s0, c0[2] + (start[i][2] - c0[2]) * s0];
    }
    // Equal-corridor target length for each neighbor edge: blend actual clearance + desired open air
    // This compresses very long sparse edges and expands very short crowded edges!
    const targetGap = corridorPad * 1.35 * expand;
    const wDisp = new Float64Array(n * 3), wCnt = new Int32Array(n);
    const cDisp = new Float64Array(n * 3), cCnt = new Int32Array(n);
    for (let pass = 0; pass < 90; pass++) {
      wDisp.fill(0); wCnt.fill(0);
      for (const [i, j] of edges) {
        const a = list[i].position, b = list[j].position;
        const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
        const d = Math.hypot(dx, dy, dz) || 1e-6;
        const ux = dx / d, uy = dy / d, uz = dz / d;
        const ext = support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz);
        const want = ext + targetGap;
        // Pull sparse edges gently inward (0.45) and push cramped edges firmly outward (0.8)
        const strength = d > want ? 0.35 : 0.75;
        const f = ((d - want) / d) * strength;
        wDisp[i * 3] += dx * f; wDisp[i * 3 + 1] += dy * f; wDisp[i * 3 + 2] += dz * f;
        wDisp[j * 3] -= dx * f; wDisp[j * 3 + 1] -= dy * f; wDisp[j * 3 + 2] -= dz * f;
        wCnt[i]++; wCnt[j]++;
      }
      const step = 0.32 * (1 - pass / 110);
      for (let i = 0; i < n; i++) {
        const p = list[i].position, inv = step / (wCnt[i] || 1);
        p[0] += wDisp[i * 3] * inv; p[1] += wDisp[i * 3 + 1] * inv; p[2] += wDisp[i * 3 + 2] * inv;
      }
      shapeSatStep(list, surfs, bounds, radii, corridorPad, cDisp, cCnt, 0.65);
    }
    // Recenter on original mean and polish any remaining surface overlaps cleanly
    const c1 = meanCenter(list.map(it => it.position));
    const warped = list.map(it => [it.position[0] - c1[0] + c0[0], it.position[1] - c1[1] + c0[1], it.position[2] - c1[2] + c0[2]]);
    for (let i = 0; i < n; i++) list[i].position = warped[i].slice();
    overlaps = runShapeSat(list, warped, surfs, bounds, radii, corridorPad, 140, 100, 0.05);
  }

  const ms = Math.round((performance.now() - t0) * 10) / 10;
  return measureFaithfulness(refPts, list.map(it => it.position), surfs, bounds, corridorPad, mode, ms, overlaps);
}

function shapeSatStep(list, surfs, bounds, radii, pad, disp, cnt, damping) {
  const n = list.length;
  disp.fill(0); cnt.fill(0);
  let overlaps = 0;
  // Sweep the left edges of the bounding spheres. No position changes
  // until the pass ends, so we can stop at the first non-overlapping interval.
  const left = list.map((it, i) => it.position[0] - bounds[i]);
  const order = Array.from({ length: n }, (_, i) => i).sort((i, j) => left[i] - left[j]);
  for (let x = 0; x < n; x++) for (let y = x + 1; y < n; y++) {
    const i = order[x], j = order[y];
    if (left[j] >= list[i].position[0] + bounds[i] + pad) break;
    const a = list[i].position, b = list[j].position;
    const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
    const d2 = dx * dx + dy * dy + dz * dz, broad = bounds[i] + bounds[j] + pad;
    if (d2 >= broad * broad) continue;
    const d = Math.sqrt(d2) || 1e-6, inv = 1 / d;
    const ux = dx * inv, uy = dy * inv, uz = dz * inv;
    const need = support(surfs[i], bounds[i], ux, uy, uz) + support(surfs[j], bounds[j], -ux, -uy, -uz) + pad;
    if (d >= need) continue;
    overlaps++;
    const ov = need - d, wa = radii[j] / (radii[i] + radii[j]), wb = 1 - wa;
    disp[i * 3] -= ux * ov * wa; disp[i * 3 + 1] -= uy * ov * wa; disp[i * 3 + 2] -= uz * ov * wa;
    disp[j * 3] += ux * ov * wb; disp[j * 3 + 1] += uy * ov * wb; disp[j * 3 + 2] += uz * ov * wb;
    cnt[i]++; cnt[j]++;
  }
  if (!overlaps) return 0;
  for (let i = 0; i < n; i++) {
    if (!cnt[i]) continue;
    const w = damping / cnt[i], p = list[i].position;
    p[0] += disp[i * 3] * w; p[1] += disp[i * 3 + 1] * w; p[2] += disp[i * 3 + 2] * w;
  }
  return overlaps;
}

function runShapeSat(list, home, surfs, bounds, radii, pad, maxPasses, anchorUntil, anchor) {
  const n = list.length, disp = new Float64Array(n * 3), cnt = new Int32Array(n);
  let overlaps = 0;
  for (let pass = 0; pass < maxPasses; pass++) {
    overlaps = shapeSatStep(list, surfs, bounds, radii, pad, disp, cnt, 0.75);
    if (!overlaps) break;
    if (pass < anchorUntil) {
      for (let i = 0; i < n; i++) {
        const p = list[i].position, h = home[i];
        p[0] += (h[0] - p[0]) * anchor; p[1] += (h[1] - p[1]) * anchor; p[2] += (h[2] - p[2]) * anchor;
      }
    }
  }
  return overlaps;
}
