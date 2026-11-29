/** Cuboid shells: helpers for the shrink-wrap shapes of the cluster world (a set of cells in a G^3 grid, drawn as flat
 *  unit squares at right angles) and for finding where text can go on them.
 *  Cell coordinates: integers x, y, z in [0, G); a cell spans [x, x+1]. y is up. */
import * as THREE from 'three';

export const DIRS = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
/** for a face with outward normal DIRS[d]: the direction text runs (right) and its up, so it reads correctly from outside */
export const FACE_FRAME = DIRS.map(n => n[1] === 0 ? { right: [n[2], 0, -n[0]], up: [0, 1, 0] } : { right: [1, 0, 0], up: [0, 0, -n[1]] });

/** @param cells typed array with `stride` numbers per cell starting x, y, z  @returns { G, solid: Uint8Array(G^3), at(x, y, z) } */
export function solidFromCells(cells, G, stride = 4) {
  const solid = new Uint8Array(G * G * G); for (let k = 0; k < cells.length; k += stride) solid[cells[k] + G * (cells[k + 1] + G * cells[k + 2])] = 1;
  return { G, solid, at: (x, y, z) => (x < 0 || y < 0 || z < 0 || x >= G || y >= G || z >= G ? 0 : solid[x + G * (y + G * z)]) };
}
/** Fill every pocket the outside cannot reach, so the shape is closed (text and bands only see the outer surface). */
export function closeShape(shape) {
  const { G, solid } = shape, E = G + 2, open = new Uint8Array(E * E * E), q = [0]; open[0] = 1;
  const full = (x, y, z) => (x < 1 || y < 1 || z < 1 || x > G || y > G || z > G ? 0 : solid[(x - 1) + G * ((y - 1) + G * (z - 1))]);
  while (q.length) { const id = q.pop(), x = id % E, y = Math.floor(id / E) % E, z = Math.floor(id / E / E);
    for (const [dx, dy, dz] of DIRS) { const X = x + dx, Y = y + dy, Z = z + dz; if (X < 0 || Y < 0 || Z < 0 || X >= E || Y >= E || Z >= E) continue; const j = X + E * (Y + E * Z); if (!open[j] && !full(X, Y, Z)) { open[j] = 1; q.push(j); } } }
  const out = new Uint8Array(G * G * G); for (let z = 0; z < G; z++) for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) out[x + G * (y + G * z)] = open[(x + 1) + E * ((y + 1) + E * (z + 1))] ? 0 : 1;
  return { G, solid: out, at: (x, y, z) => (x < 0 || y < 0 || z < 0 || x >= G || y >= G || z >= G ? 0 : out[x + G * (y + G * z)]) };
}
/** The surface as unit squares. @returns THREE.BufferGeometry (position in cell units, normal, uv per square, aDir) and faces */
export function shellGeometry(shape) {
  const { G, at } = shape, pos = [], nor = [], uv = [], idx = []; let f = 0;
  for (let z = 0; z < G; z++) for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) { if (!at(x, y, z)) continue;
    for (let d = 0; d < 6; d++) { const n = DIRS[d]; if (at(x + n[0], y + n[1], z + n[2])) continue; const { right: r, up: u } = FACE_FRAME[d];
      for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) { pos.push(x + .5 + (n[0] + r[0] * a + u[0] * b) / 2, y + .5 + (n[1] + r[1] * a + u[1] * b) / 2, z + .5 + (n[2] + r[2] * a + u[2] * b) / 2); nor.push(...n); uv.push((a + 1) / 2, (b + 1) / 2); }
      idx.push(f * 4, f * 4 + 1, f * 4 + 2, f * 4, f * 4 + 2, f * 4 + 3); f++; } }
  const g = new THREE.BufferGeometry(); g.setIndex(idx);
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  return { geometry: g, faces: f };
}

/** Largest flat rectangles of exposed squares, one per direction and plane, biggest first: where a name can be written
 *  on the shell itself. `score` favours wide rectangles (text is wide): min(w, aspect * h) * h.
 *  @returns [{ d, plane, w, h, origin (bottom-left corner, cell units), right, up, normal, centre }] */
export function faceRects(shape, { dirs = [0, 1, 4, 5], aspect = 4, project = false } = {}) {
  if (project) return silhouetteRects(shape, { dirs, aspect });
  const { G, at } = shape, out = [];
  for (const d of dirs) { const n = DIRS[d], { right: r, up: u } = FACE_FRAME[d], axis = n.findIndex(v => v !== 0);
    for (let p = 0; p < G; p++) {
      // exposed squares of this plane as a bitmap in (i along right, j along up)
      const cellAt = (i, j) => { const c = [0, 0, 0]; c[axis] = p; for (let a = 0; a < 3; a++) { if (a === axis) continue; c[a] = (r[a] ? (r[a] > 0 ? i : G - 1 - i) : 0) + (u[a] ? (u[a] > 0 ? j : G - 1 - j) : 0); } return c; };
      const H = new Int32Array(G); let best = null;
      for (let j = 0; j < G; j++) {
        for (let i = 0; i < G; i++) { const c = cellAt(i, j); H[i] = at(c[0], c[1], c[2]) && !at(c[0] + n[0], c[1] + n[1], c[2] + n[2]) ? H[i] + 1 : 0; }
        const st = [];                                       // largest rectangle in a histogram, scored for text
        for (let i = 0; i <= G; i++) { const hgt = i < G ? H[i] : 0; let start = i;
          while (st.length && st[st.length - 1][1] >= hgt) { const [s, hh] = st.pop(), w = i - s; if (hh > 0) { for (let use = 1; use <= hh; use++) { const score = Math.min(w, aspect * use) * use; if (!best || score > best.score) best = { score, i: s, j: j - use + 1, w, h: use }; } } start = s; }
          st.push([start, hgt]); }
      }
      if (!best) continue;
      const c0 = cellAt(best.i, best.j), corner = [0, 1, 2].map(a => c0[a] + .5 + (n[a] - r[a] - u[a]) / 2);
      out.push({ d, plane: p, w: best.w, h: best.h, score: best.score, origin: corner, right: r, up: u, normal: n, centre: corner.map((v, a) => v + r[a] * best.w / 2 + u[a] * best.h / 2) });
    } }
  return out.sort((a, b) => b.score - a.score);
}

/** The same, but across the whole side: the shell seen from far along a direction is a flat silhouette, whatever depth
 *  each square sits at. The largest rectangle inside that silhouette is where a big name can go; it is placed on the
 *  outermost plane the rectangle touches, so it stands in front of the parts that step back (by up to `recess` squares).
 *  @returns one rectangle per direction: { d, w, h, origin, right, up, normal, centre, recess } */
export function silhouetteRects(shape, { dirs = [0, 1, 4, 5], aspect = 4 } = {}) {
  const { G, at } = shape, out = [];
  for (const d of dirs) { const n = DIRS[d], { right: r, up: u } = FACE_FRAME[d], axis = n.findIndex(v => v !== 0), sign = n[axis];
    const cellAt = (i, j, p) => { const c = [0, 0, 0]; c[axis] = p; for (let a = 0; a < 3; a++) { if (a === axis) continue; c[a] = (r[a] ? (r[a] > 0 ? i : G - 1 - i) : 0) + (u[a] ? (u[a] > 0 ? j : G - 1 - j) : 0); } return c; };
    // depth[i, j]: the outermost filled cell along the direction, or -1
    const depth = new Int32Array(G * G).fill(-1);
    for (let j = 0; j < G; j++) for (let i = 0; i < G; i++) for (let k = 0; k < G; k++) { const p = sign > 0 ? G - 1 - k : k, c = cellAt(i, j, p); if (at(c[0], c[1], c[2])) { depth[i + G * j] = p; break; } }
    const H = new Int32Array(G); let best = null;
    for (let j = 0; j < G; j++) { for (let i = 0; i < G; i++) H[i] = depth[i + G * j] >= 0 ? H[i] + 1 : 0; const st = [];
      for (let i = 0; i <= G; i++) { const hgt = i < G ? H[i] : 0; let start = i;
        while (st.length && st[st.length - 1][1] >= hgt) { const [s, hh] = st.pop(), w = i - s; for (let use = 1; use <= hh; use++) { const score = Math.min(w, aspect * use) * use; if (!best || score > best.score) best = { score, i: s, j: j - use + 1, w, h: use }; } start = s; }
        st.push([start, hgt]); } }
    if (!best) continue;
    let front = sign > 0 ? -1 : G, back = sign > 0 ? G : -1;
    for (let j = best.j; j < best.j + best.h; j++) for (let i = best.i; i < best.i + best.w; i++) { const p = depth[i + G * j]; front = sign > 0 ? Math.max(front, p) : Math.min(front, p); back = sign > 0 ? Math.min(back, p) : Math.max(back, p); }
    const c0 = cellAt(best.i, best.j, front), corner = [0, 1, 2].map(a => c0[a] + .5 + (n[a] - r[a] - u[a]) / 2);
    out.push({ d, plane: front, w: best.w, h: best.h, score: best.score, recess: Math.abs(front - back), origin: corner, right: r, up: u, normal: n, centre: corner.map((v, a) => v + r[a] * best.w / 2 + u[a] * best.h / 2) });
  }
  return out.sort((a, b) => b.score - a.score);
}
