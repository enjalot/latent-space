/** block-worker: decodes one baked block off the main thread.
 *  in:  { id, cells: ArrayBuffer (20-byte records), idx: ArrayBuffer (u32 per record), bc, bf: ArrayBuffer (f32 x0,y0,x1,y1 segments),
 *         O: [x, y], P: count_p995, BS: block size, bq, br }
 *  out: { id, n, pos f32(2n) rel. O, col u8(4n), info u8(4n), qr i16(2n), orig i32(n), count u16(n), cluster u16(n),
 *         local i32(BS*BS) (cell + 1 by (q, r) inside the block), bc, bf f32 rel. O } (all transferred) */
import { polylineSegments } from './polyline.js';
const SQ3 = Math.sqrt(3);
const inflate = async buf => (buf.byteLength ? new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer() : buf);
self.onmessage = async e => {
  const m = e.data;
  if (m.gz) [m.cells, m.idx, m.bc, m.bf] = await Promise.all([inflate(m.cells), inflate(m.idx), inflate(m.bc), inflate(m.bf)]);
  const n = m.cells.byteLength / 20, d = new DataView(m.cells), idx = new Uint32Array(m.idx);
  const pos = new Float32Array(n * 2), col = new Uint8Array(n * 4), info = new Uint8Array(n * 4), qr = new Int16Array(n * 2);
  const orig = new Int32Array(n), count = new Uint16Array(n), cluster = new Uint16Array(n), local = new Int32Array(m.BS * m.BS);
  const lt = Math.log1p(Math.max(1, m.P)), [ox, oy] = m.O;      // the far-meta pyramid's scale: log1p(count) / log1p(p995)
  for (let i = 0; i < n; i++) {
    const o = i * 20, q = d.getInt16(o, true), r = d.getInt16(o + 2, true);
    qr[i * 2] = q; qr[i * 2 + 1] = r; pos[i * 2] = SQ3 * (q + r / 2) - ox; pos[i * 2 + 1] = 1.5 * r - oy;
    cluster[i] = d.getUint16(o + 4, true); count[i] = d.getUint16(o + 6, true);
    col[i * 4] = d.getUint8(o + 12); col[i * 4 + 1] = d.getUint8(o + 13); col[i * 4 + 2] = d.getUint8(o + 14); col[i * 4 + 3] = d.getUint8(o + 16);
    info[i * 4] = d.getUint8(o + 15); info[i * 4 + 1] = d.getUint8(o + 17); info[i * 4 + 2] = d.getUint8(o + 18);
    info[i * 4 + 3] = Math.min(255, Math.round(255 * Math.log1p(count[i]) / lt));
    orig[i] = idx[i];
    const lq = q - m.bq * m.BS, lr = r - m.br * m.BS; if (lq >= 0 && lq < m.BS && lr >= 0 && lr < m.BS) local[lr * m.BS + lq] = i + 1;
  }
  const bc = polylineSegments(m.bc, m.O).cluster, bf = polylineSegments(m.bf, m.O).family;
  self.postMessage({ id: m.id, n, pos, col, info, qr, orig, count, cluster, local, bc, bf },
    [pos.buffer, col.buffer, info.buffer, qr.buffer, orig.buffer, count.buffer, cluster.buffer, local.buffer, bc.buffer, bf.buffer]);
};
