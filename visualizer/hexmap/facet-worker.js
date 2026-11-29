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

// ---- facets together (joint-1): the far table, exact counts per (coarse hexagon, joint code) --------------------------
/** fetch with progress messages ({ id, progress: [received, total] }), then inflate */
async function getProgress(url, gz, total, id) {
  const r = await fetch(gz ? url + '.gz' : url); if (!r.ok) throw new Error(`${url.split('/').slice(-2).join('/')}: HTTP ${r.status}`);
  const all = +r.headers.get('content-length') || total || 0, rd = r.body.getReader(), parts = []; let got = 0, last = 0;
  for (;;) { const { done, value } = await rd.read(); if (done) break; parts.push(value); got += value.byteLength; fetched += value.byteLength;
    const now = performance.now(); if (now - last > 80) { last = now; self.postMessage({ id, progress: [got, all] }); } }
  self.postMessage({ id, progress: [got, got] });
  const blob = new Blob(parts);
  return gz ? new Response(blob.stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer() : blob.arrayBuffer();
}
let J = null, JP = null;      // { groups, level, x, y (group centres, map units), total, start (pairs offset per group), code, count, bytes }
const joint = (m) => (JP ??= getProgress(m.url, m.gz, m.total, m.id).then(buf => {
  const d = new DataView(buf), g = d.getUint32(0, true), p = d.getUint32(4, true), level = d.getUint32(8, true); let o = 16;
  const Q = new Int16Array(buf, o, g); o += 2 * g; const Rr = new Int16Array(buf, o, g); o += 2 * g;
  const total = new Uint32Array(buf.slice(o, o + 4 * g)); o += 4 * g; const ppg = new Uint16Array(buf, o, g); o += 2 * g;
  const code = new Uint16Array(buf.slice(o, o + 2 * p)); o += 2 * p; const count = new Uint32Array(buf.slice(o, o + 4 * p));
  const s = 2 ** level, x = new Float32Array(g), y = new Float32Array(g), start = new Uint32Array(g + 1);
  for (let i = 0; i < g; i++) { x[i] = s * SQ3 * (Q[i] + Rr[i] / 2); y[i] = s * 1.5 * Rr[i]; start[i + 1] = start[i] + ppg[i]; }
  const qr = new Int16Array(2 * g); for (let i = 0; i < g; i++) { qr[2 * i] = Q[i]; qr[2 * i + 1] = Rr[i]; }
  J = { groups: g, level, x, y, qr, total, start, code, count, bytes: total.byteLength + code.byteLength + count.byteLength + x.byteLength * 2 + start.byteLength + qr.byteLength };
  return J;      // buf itself is released here: only the copies above are kept
}).catch(e => { JP = null; throw e; }));
const hexd = (x, y) => { x = Math.abs(x); y = Math.abs(y); return Math.max(x, x * .5 + y * .8660254) / .8660254; };
/** m.masks: per key a Uint8Array over its columns (all 1 = the facet is not selected); m.radix; m.far: null | { box, size } */
function jointCompute(m) {
  const { groups, start, code, count, total } = J, nk = m.radix.length, mult = [1]; for (let k = 1; k < nk; k++) mult[k] = mult[k - 1] * m.radix[k - 1];
  const ncodes = mult[nk - 1] * m.radix[nk - 1], match = new Uint8Array(ncodes), col = m.radix.map(() => new Uint16Array(ncodes)), others = m.radix.map(() => new Uint8Array(ncodes));
  for (let c = 0; c < ncodes; c++) { let all = 1; const ok = []; for (let k = 0; k < nk; k++) { const v = Math.floor(c / mult[k]) % m.radix[k]; col[k][c] = v; ok[k] = m.masks[k][v]; all &= ok[k]; }
    match[c] = all; for (let k = 0; k < nk; k++) { let o = 1; for (let j = 0; j < nk; j++) if (j !== k) o &= ok[j]; others[k][c] = o; } }
  const hit = new Uint32Array(groups), cond = m.radix.map(r => new Float64Array(r)); let sum = 0;
  for (let g = 0; g < groups; g++) { let h = 0;
    for (let p = start[g], e = start[g + 1]; p < e; p++) { const c = code[p], n = count[p]; if (match[c]) h += n; for (let k = 0; k < nk; k++) if (others[k][c]) cond[k][col[k][c]] += n; }
    hit[g] = h; sum += h; }
  let far = null;
  if (m.far) {      // each group fills its own coarse hexagon (2^level hexagons across) with its exact share; any match at all stays above zero
    const S = m.far.size, [x0, y0, x1, y1] = m.far.box, kx = S / (x1 - x0), ky = S / (y1 - y0), rad = 2 ** J.level, data = new Uint8Array(S * S * 2);
    for (let g = 0; g < groups; g++) {
      const v = hit[g] ? Math.max(1, Math.round(255 * hit[g] / Math.max(1, total[g]))) : 0, cx = J.x[g], cy = J.y[g];
      const ia = Math.max(0, Math.floor((cx - rad - x0) * kx)), ib = Math.min(S - 1, Math.ceil((cx + rad - x0) * kx)), ja = Math.max(0, Math.floor((cy - rad - y0) * ky)), jb = Math.min(S - 1, Math.ceil((cy + rad - y0) * ky));
      for (let j = ja; j <= jb; j++) for (let i = ia; i <= ib; i++) {
        if (hexd(((i + .5) / kx + x0 - cx) / rad, ((j + .5) / ky + y0 - cy) / rad) > 1.04) continue;
        const k = (j * S + i) * 2; data[k] = v; data[k + 1] = 255;
      }
    }
    far = { data, size: S, box: m.far.box };
  }
  return { hit, total: sum, cond: cond.map(c => Array.from(c)), far };
}

self.onmessage = async e => {
  const m = e.data;
  try {
    if (m.type === 'joint-load') { const j = await joint(m); self.postMessage({ id: m.id, groups: j.groups, level: j.level, x: j.x.slice(), y: j.y.slice(), qr: j.qr.slice(), total: j.total.slice(), held: j.bytes, bytes: fetched }); return; }
    if (m.type === 'joint-compute') { await JP; const r = jointCompute(m); self.postMessage({ id: m.id, ...r, bytes: fetched }, [r.hit.buffer, ...(r.far ? [r.far.data.buffer] : [])]); return; }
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
