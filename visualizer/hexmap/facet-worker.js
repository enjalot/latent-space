/** facet-worker: the facet tables (docs/hexmap-format.md "Facets") and every pass over all cells, off the main thread.
 *  in:  { id, type: 'load', spec }                                  fetch one table (kept here); out: { id, bytes }
 *       { id, type: 'compute', n, parts: [{ spec, mask: Uint8Array(width) }], far: null | { cells: { url, gz }, box, size } }
 *  out: { id, share f32(n), inr u32(n), far: null | { data u8(size*size*2), size, box }, bytes }
 *  spec = { key, url, gz, width, u16 }. share = product over parts of (chosen counts / all counts) per cell; inr = the
 *  chosen count (one part: exact; several: share x the cell's count, an estimate, the joint count is not in the data).
 *  far: a low-resolution picture of the share over the land, for maps too large to draw every cell far out: each cell
 *  is splatted bilinearly, weighted by its count, into (share x weight, weight) per texel; RG8, premultiplied, so
 *  linear filtering in the page gives a count-weighted mean share. Cells (q, r, count) come from cells.bin, read once. */
const SQ3 = Math.sqrt(3);
let fetched = 0;
async function get(url, gz) {
  const r = await fetch(gz ? url + '.gz' : url); if (!r.ok) throw new Error(`${url.split('/').slice(-2).join('/')}: HTTP ${r.status}`);
  const raw = await r.arrayBuffer(); fetched += raw.byteLength;
  return gz ? new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer() : raw;
}
const tables = new Map();
function table(spec, n) {
  if (!tables.has(spec.key)) tables.set(spec.key, get(spec.url, spec.gz).then(buf => {
    const a = spec.u16 ? new Uint16Array(buf) : new Uint32Array(buf);
    if (n && a.length !== n * spec.width) throw new Error(`facet ${spec.key}: ${a.length} counts, expected ${n} cells x ${spec.width}`);
    return a;
  }).catch(e => { tables.delete(spec.key); throw e; }));
  return tables.get(spec.key);
}
let cellsP = null;
const cells = c => (cellsP ??= get(c.url, c.gz).then(buf => {
  const n = buf.byteLength / 20, d = new DataView(buf), x = new Float32Array(n), y = new Float32Array(n), count = new Uint16Array(n);
  for (let i = 0, o = 0; i < n; i++, o += 20) { const q = d.getInt16(o, true), r = d.getInt16(o + 2, true); x[i] = SQ3 * (q + r / 2); y[i] = 1.5 * r; count[i] = d.getUint16(o + 6, true); }
  return { x, y, count };
}).catch(e => { cellsP = null; throw e; }));

self.onmessage = async e => {
  const m = e.data;
  try {
    if (m.type === 'load') { await table(m.spec, m.n); self.postMessage({ id: m.id, bytes: fetched }); return; }
    const n = m.n, share = new Float32Array(n).fill(1), inr = new Uint32Array(n), tot = new Uint32Array(n);
    for (let p = 0; p < m.parts.length; p++) {
      const { spec, mask } = m.parts[p], a = await table(spec, n), w = spec.width;
      for (let c = 0, o = 0; c < n; c++, o += w) {
        let s = 0, t = 0; for (let b = 0; b < w; b++) { const v = a[o + b]; t += v; if (mask[b]) s += v; }
        share[c] *= t ? s / t : 0; tot[c] = t; if (m.parts.length === 1) inr[c] = s;
      }
    }
    if (m.parts.length > 1) for (let c = 0; c < n; c++) inr[c] = Math.round(share[c] * tot[c]);
    let far = null;
    if (m.far) {
      const C = await cells(m.far.cells), S = m.far.size, [x0, y0, x1, y1] = m.far.box, kx = S / (x1 - x0), ky = S / (y1 - y0);
      const num = new Float32Array(S * S), den = new Float32Array(S * S);
      for (let c = 0; c < n; c++) {
        const wt = C.count[c] || 1, fx = (C.x[c] - x0) * kx - 0.5, fy = (C.y[c] - y0) * ky - 0.5, ix = Math.floor(fx), iy = Math.floor(fy), ax = fx - ix, ay = fy - iy, sh = share[c];
        for (let j = 0; j < 2; j++) { const yy = iy + j; if (yy < 0 || yy >= S) continue; const wy = j ? ay : 1 - ay;
          for (let i = 0; i < 2; i++) { const xx = ix + i; if (xx < 0 || xx >= S) continue; const k = yy * S + xx, ww = wt * wy * (i ? ax : 1 - ax); num[k] += ww * sh; den[k] += ww; } }
      }
      // weight saturates quickly (a texel any cell reaches is fully "known"); the share keeps 8 bits wherever that is so
      const data = new Uint8Array(S * S * 2);
      for (let k = 0; k < S * S; k++) { const d = den[k]; if (d <= 0) continue; const g = Math.min(1, d / 0.2); data[k * 2] = Math.round(255 * g * num[k] / d); data[k * 2 + 1] = Math.round(255 * g); }
      far = { data, size: S, box: m.far.box };
    }
    self.postMessage({ id: m.id, share, inr, far, bytes: fetched }, [share.buffer, inr.buffer, ...(far ? [far.data.buffer] : [])]);
  } catch (err) { self.postMessage({ id: m.id, error: String(err?.message || err) }); }
};
