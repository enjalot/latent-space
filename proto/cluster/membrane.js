/** membrane: the tight shrinkwrap. A surface that lies exactly on a cluster's cubes: the faces of its occupied cells
 *  that look onto the open space around the shape (not the faces between two cells, not the walls of sealed pockets).
 *  Helpers shared by the two animation pages; each builds its own mesh and material. */
export const DIRS = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];

/** @param cells typed array, `stride` numbers per cell starting with x, y, z in a g³ grid
 *  @returns [[cell index, direction index], ...] for every outward face */
export function outerFaces(cells, stride, g) {
  const E = g + 2, at = (x, y, z) => (x + 1) + E * ((y + 1) + E * (z + 1)), full = new Uint8Array(E * E * E), n = cells.length / stride;
  for (let k = 0; k < n; k++) full[at(cells[k * stride], cells[k * stride + 1], cells[k * stride + 2])] = 1;
  const open = new Uint8Array(E * E * E), queue = [0]; open[0] = 1;            // the open space, flooded from a corner of the padded grid
  while (queue.length) { const id = queue.pop(), x = id % E, y = Math.floor(id / E) % E, z = Math.floor(id / E / E);
    for (const [dx, dy, dz] of DIRS) { const X = x + dx, Y = y + dy, Z = z + dz; if (X < 0 || Y < 0 || Z < 0 || X >= E || Y >= E || Z >= E) continue; const j = X + E * (Y + E * Z); if (!open[j] && !full[j]) { open[j] = 1; queue.push(j); } } }
  const out = [];
  for (let k = 0; k < n; k++) for (let d = 0; d < 6; d++) if (open[at(cells[k * stride] + DIRS[d][0], cells[k * stride + 1] + DIRS[d][1], cells[k * stride + 2] + DIRS[d][2])]) out.push([k, d]);
  return out;
}

/** The four corners of face `d` of a unit cube centred on the origin, each [x, y, z, u, v], with u, v (v down) laid so
 *  a picture reads upright and unmirrored from outside. */
export function faceQuad(d) {
  const n = DIRS[d], up = n[1] === 0 ? [0, 1, 0] : [0, 0, -n[1]], r = n[1] === 0 ? [n[2], 0, -n[0]] : [1, 0, 0];
  return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => [(n[0] + r[0] * a + up[0] * b) / 2, (n[1] + r[1] * a + up[1] * b) / 2, (n[2] + r[2] * a + up[2] * b) / 2, (a + 1) / 2, (1 - b) / 2]);
}

// ---- shrink wrap: one surface around all of a cluster's cubes -----------------------------------------------------------
// The closed shape itself comes from build_hull.py (proto-aux/shapes/<bundle>/hull.bin): the cluster's cells with their
// dents filled and their separate pieces tied together. loadHull turns one cluster's record into { G, pad, solid }.
export function hullOf(cells, G, pad) {
  const solid = new Uint8Array(G * G * G); for (let k = 0; k < cells.length; k += 4) solid[cells[k] + G * (cells[k + 1] + G * cells[k + 2])] = 1;
  return { G, pad, solid };
}
/** The shape grown by `d` whole cells in every direction (a cube-shaped probe, so it stays made of right angles),
 *  with any pocket that growing sealed off filled in. d = 0 returns the shape itself. */
export function growShape({ G, pad, solid }, d) {
  d = Math.max(0, Math.round(d)); if (!d) return { G, pad, solid };
  const H = G + 2 * d, P = pad + d; let s = new Uint8Array(H * H * H);
  for (let z = 0; z < G; z++) for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) if (solid[x + G * (y + G * z)]) s[(x + d) + H * ((y + d) + H * (z + d))] = 1;
  for (let step = 0; step < d; step++) for (let axis = 0; axis < 3; axis++) {      // a 3x3x3 cube is three passes of a 3-wide line
    const o = new Uint8Array(s.length), st = axis === 0 ? 1 : axis === 1 ? H : H * H;
    for (let z = 0; z < H; z++) for (let y = 0; y < H; y++) for (let x = 0; x < H; x++) { const i = x + H * (y + H * z), c = axis === 0 ? x : axis === 1 ? y : z;
      o[i] = s[i] || (c > 0 && s[i - st]) || (c < H - 1 && s[i + st]) ? 1 : 0; }
    s = o;
  }
  const open = new Uint8Array(s.length), q = [0]; open[0] = 1;
  while (q.length) { const id = q.pop(), x = id % H, y = Math.floor(id / H) % H, z = Math.floor(id / H / H);
    for (const [dx, dy, dz] of DIRS) { const X = x + dx, Y = y + dy, Z = z + dz; if (X < 0 || Y < 0 || Z < 0 || X >= H || Y >= H || Z >= H) continue; const j = X + H * (Y + H * Z); if (!open[j] && !s[j]) { open[j] = 1; q.push(j); } } }
  for (let i = 0; i < s.length; i++) s[i] = open[i] ? 0 : 1;
  return { G: H, pad: P, solid: s };
}
/** The surface of a shape as unit squares: every face of a cell that has no cell beyond it. All flat, all the same size,
 *  all at right angles; nothing overlaps. @returns { faces, pos, uv, dir }: per face 4 corners; pos in cell units of the
 *  ORIGINAL grid (a cell spans [x, x+1]); uv laid so a picture reads upright from outside. */
export function wrapSurface({ G, pad, solid }) {
  const at = (x, y, z) => (x < 0 || y < 0 || z < 0 || x >= G || y >= G || z >= G) ? 0 : solid[x + G * (y + G * z)];
  const list = [], quads = [0, 1, 2, 3, 4, 5].map(faceQuad);
  for (let z = 0; z < G; z++) for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) { if (!solid[x + G * (y + G * z)]) continue;
    for (let d = 0; d < 6; d++) if (!at(x + DIRS[d][0], y + DIRS[d][1], z + DIRS[d][2])) list.push([x, y, z, d]); }
  const F = list.length, pos = new Float32Array(F * 12), uv = new Float32Array(F * 8), dir = new Uint8Array(F);
  list.forEach(([x, y, z, d], f) => { dir[f] = d; quads[d].forEach((q, c) => { pos.set([x + 0.5 + q[0] - pad, y + 0.5 + q[1] - pad, z + 0.5 + q[2] - pad], f * 12 + c * 3); uv.set([q[3], q[4]], f * 8 + c * 2); }); });
  return { faces: F, pos, uv, dir };
}
