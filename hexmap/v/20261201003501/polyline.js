/** baked-1 borders: polylines of a 12-byte header (u32 n_vertices, u32 id, u8 flags, u8 kind 0 cluster / 1 family,
 *  u16 reserved) + n x (f32 x, f32 y) map units. Turned into segment lists (x0, y0, x1, y1 relative to O) for the
 *  line renderer, which draws each segment as a screen-width quad with square caps: at a hexagon corner the caps of the
 *  two segments overlap, which joins cleanly for the 120-degree corners of this lattice. */
export function polylineSegments(buf, O) {
  const d = new DataView(buf), out = { cluster: [], family: [] };
  let o = 0;
  while (o + 12 <= buf.byteLength) {
    const n = d.getUint32(o, true), kind = d.getUint8(o + 9); o += 12;
    const a = kind === 1 ? out.family : out.cluster;
    for (let i = 0; i + 1 < n; i++) {
      const p = o + i * 8;
      a.push(d.getFloat32(p, true) - O[0], d.getFloat32(p + 4, true) - O[1], d.getFloat32(p + 8, true) - O[0], d.getFloat32(p + 12, true) - O[1]);
    }
    o += n * 8;
  }
  return { cluster: new Float32Array(out.cluster), family: new Float32Array(out.family) };
}
