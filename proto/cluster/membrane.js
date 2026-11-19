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
