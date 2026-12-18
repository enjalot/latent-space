// Region borders over the photo grid (an experiment, off by default). Borders are vector paths along the edges of the
// squares, stroked at a steady width on screen, so they stay crisp at every zoom; far out, where a path would be
// hundreds of thousands of sub-pixel segments, a small raster of the same borders stands in and cross-fades to the paths.
//
// Data (experiments/shufflesnap/cluster_raster.py), beside the grid's manifest:
//   cluster-raster.{json,u16}   one cluster id per f x f squares (f = 1 on grids up to ~1.4M squares): the overview
//   cluster-tiles/{ty}_{tx}.u16.gz   when f > 1: every square's cluster, 1024 x 1024 squares per tile plus one row and
//                                column of overlap, fetched for the tiles in view once squares are a pixel or more
// and names.json's clusterFamily (which family a cluster belongs to).
//
// Treatments: lines (light line, dark casing; families heavier than clusters), carved (dark grooves, a faint lit
// edge), color (each family tinted with the 'color' blend, so pictures keep their light and dark, plus the lines).

const BLOCK = 128;                 // squares per side of one cached path block (in the level's own texels)
const HUES = n => Array.from({ length: n }, (_, i) => (i * 137.508 + 18) % 360);

export function createBorders({ onChange = () => {} } = {}) {
  let R = null, key = '', loading = null;
  let layers = new Map(), blocks = new Map(), tiles = new Map();

  function dilate(src, w, h, r) {
    if (!r) return src;
    const tmp = new Uint8Array(w * h), out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0, o = y * w; x < w; x++) { let v = 0; for (let k = Math.max(0, x - r), e = Math.min(w - 1, x + r); k <= e && !v; k++) v = src[o + k]; tmp[o + x] = v; }
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) { let v = 0; for (let k = Math.max(0, y - r), e = Math.min(h - 1, y + r); k <= e && !v; k++) v = tmp[k * w + x]; out[y * w + x] = v; }
    return out;
  }

  async function load(base, names, signal) {
    const k = base; if (key === k) return loading;
    key = k; R = null; layers = new Map(); blocks = new Map(); tiles = new Map();
    loading = (async () => {
      const j = await fetch(`${base}/cluster-raster.json`, { signal }).then(r => (r.ok ? r.json() : null)).catch(() => null);
      if (!j || key !== k) return false;
      const buf = await fetch(`${base}/cluster-raster.u16`, { signal }).then(r => (r.ok ? r.arrayBuffer() : null)).catch(() => null);
      if (!buf || key !== k || buf.byteLength !== j.w * j.h * 2) return false;
      const cid = new Uint16Array(buf), n = j.w * j.h, cf = names?.clusterFamily || [];
      const famOf = c => (c === 65535 ? 65535 : (cf[c] ?? 0));
      const fam = new Uint16Array(n); for (let i = 0; i < n; i++) fam[i] = famOf(cid[i]);
      const ec = new Uint8Array(n), ef = new Uint8Array(n);
      for (let y = 0; y < j.h; y++) for (let x = 0, o = y * j.w; x < j.w; x++) {
        const i = o + x, c = cid[i], r = x + 1 < j.w ? cid[i + 1] : c, d = y + 1 < j.h ? cid[i + j.w] : c;
        if (c !== r || c !== d) { ec[i] = 1; if (fam[i] !== famOf(r) || fam[i] !== famOf(d)) ef[i] = 1; }
      }
      R = { ...j, base, cid, fam, famOf, ec, ef, nFam: Math.max(1, ...cf) + 1, nClu: new Set(cid).size };
      return true;
    })();
    return loading;
  }

  // ---- the far-out raster (family and cluster borders dilated to a steady weight), and the color tint ----------------
  function layer(style, r) {
    const id = `${style}|${r}`; let c = layers.get(id); if (c) return c;
    const { w, h, ec, ef, fam, nFam } = R, n = w * h;
    c = document.createElement('canvas'); c.width = w; c.height = h;
    const g = c.getContext('2d'), img = g.createImageData(w, h), px = img.data;
    const put = (i, R_, G, B, A) => { const o = i * 4, a = A / 255, ia = 1 - a; px[o] = px[o] * ia + R_ * a; px[o + 1] = px[o + 1] * ia + G * a; px[o + 2] = px[o + 2] * ia + B * a; px[o + 3] = Math.min(255, px[o + 3] + A * (1 - px[o + 3] / 255)); };
    if (style === 'lines') {
      const fCase = dilate(ef, w, h, r + 1), fLine = dilate(ef, w, h, r), show = r <= 1, cCase = show ? dilate(ec, w, h, r) : null, cLine = show ? dilate(ec, w, h, Math.max(0, r - 1)) : null;
      for (let i = 0; i < n; i++) { if (show && cCase[i]) put(i, 0, 0, 0, 90); if (show && cLine[i]) put(i, 255, 255, 255, 120); if (fCase[i]) put(i, 0, 0, 0, 170); if (fLine[i]) put(i, 255, 255, 255, 240); }
    } else if (style === 'carved') {
      const bands = [[dilate(ef, w, h, r + 2), 70], [dilate(ef, w, h, r + 1), 80], [dilate(ef, w, h, r), 105], [dilate(ec, w, h, r + 1), r <= 1 ? 45 : 0], [dilate(ec, w, h, r), r <= 1 ? 85 : 40]];
      for (let i = 0; i < n; i++) for (const [m, a] of bands) if (a && m[i]) put(i, 0, 0, 0, a);
    } else {      // tint: one hue per family
      const rgb = HUES(nFam).map(hd => { const a = hd * Math.PI / 180, L = 0.72, C = 0.19, A = C * Math.cos(a), B = C * Math.sin(a);      // OKLCH to sRGB
        const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3, m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3, s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3;
        const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
        return lin.map(v => Math.round(255 * Math.min(1, Math.max(0, v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055)))); });
      for (let i = 0; i < n; i++) { if (fam[i] === 65535) continue; const [R_, G, B] = rgb[fam[i] % rgb.length], o = i * 4; px[o] = R_; px[o + 1] = G; px[o + 2] = B; px[o + 3] = 255; }
    }
    g.putImageData(img, 0, 0); layers.set(id, c); return c;
  }

  // ---- vector paths: borders along square edges, by block, in grid units --------------------------------------------
  /** the cluster ids a block reads: the overview raster (lvl 0: texels of f squares) or a full-resolution tile (lvl 1) */
  function source(lvl, bx, by) {
    if (lvl === 0) return { arr: R.cid, stride: R.w, x0: bx * BLOCK, y0: by * BLOCK, w: R.w, h: R.h, f: R.f };
    const T = R.tiles.size, tx = Math.floor(bx * BLOCK / T), ty = Math.floor(by * BLOCK / T), id = `${ty}_${tx}`;
    let t = tiles.get(id);
    if (t === undefined) {
      tiles.set(id, null); const k = key;
      fetch(`${R.base}/${R.tiles.pattern.replace('{ty}', ty).replace('{tx}', tx)}`).then(r => { if (!r.ok) throw 0; return new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer(); })
        .then(b => { if (key !== k) return; tiles.set(id, new Uint16Array(b)); onChange(); }).catch(() => { if (key === k) tiles.set(id, false); });
      return null;
    }
    if (!t) return null;
    return { arr: t, stride: T + 1, x0: bx * BLOCK - tx * T, y0: by * BLOCK - ty * T, w: T + 1, h: T + 1, f: 1, wx: tx * T, wy: ty * T };
  }
  function block(lvl, bx, by) {
    const id = `${lvl}:${bx}:${by}`; let b = blocks.get(id); if (b) { blocks.delete(id); blocks.set(id, b); return b; }
    const S = source(lvl, bx, by); if (!S) return null;
    const { arr, stride, x0, y0, w, h, f } = S, famOf = R.famOf;
    const X = x => (lvl ? S.wx + x : x) * f, Y = y => (lvl ? S.wy + y : y) * f;      // texel -> grid units
    const fam = new Path2D(), clu = new Path2D(); let nf = 0, nc = 0;
    const x1 = Math.min(x0 + BLOCK, w - 1), y1 = Math.min(y0 + BLOCK, h - 1);      // the last row and column have no neighbour to compare
    // vertical edges (between a square and its right neighbour), runs merged down each column
    for (let x = x0; x < x1; x++) { let run = -1, kind = 0;
      for (let y = y0; y <= Math.min(y0 + BLOCK, h); y++) {
        let k = 0; if (y < Math.min(y0 + BLOCK, h)) { const a = arr[y * stride + x], b2 = arr[y * stride + x + 1]; if (a !== b2) k = famOf(a) !== famOf(b2) ? 2 : 1; }
        if (k !== kind) { if (kind) { const p = kind === 2 ? fam : clu; p.moveTo(X(x + 1), Y(run)); p.lineTo(X(x + 1), Y(y)); kind === 2 ? nf++ : nc++; } run = y; kind = k; }
      } }
    // horizontal edges (between a square and the one below), runs merged along each row
    for (let y = y0; y < y1; y++) { let run = -1, kind = 0;
      for (let x = x0; x <= Math.min(x0 + BLOCK, w); x++) {
        let k = 0; if (x < Math.min(x0 + BLOCK, w)) { const a = arr[y * stride + x], b2 = arr[(y + 1) * stride + x]; if (a !== b2) k = famOf(a) !== famOf(b2) ? 2 : 1; }
        if (k !== kind) { if (kind) { const p = kind === 2 ? fam : clu; p.moveTo(X(run), Y(y + 1)); p.lineTo(X(x), Y(y + 1)); kind === 2 ? nf++ : nc++; } run = x; kind = k; }
      } }
    b = { fam, clu, nf, nc }; blocks.set(id, b);
    if (blocks.size > 900) blocks.delete(blocks.keys().next().value);
    return b;
  }

  /** view = { ox, oy: screen position of the grid's corner, tp: screen pixels per square, x0, y0, x1, y1: squares in view } */
  function draw(ctx, style, light, view) {
    if (!R || !style || style === 'off') return false;
    const { ox, oy, tp } = view, s0 = tp * R.f;                           // screen pixels per overview texel
    const vecA = Math.min(1, Math.max(0, (s0 - 1.0) / 0.6)), rasA = 1 - vecA;      // raster far out, paths from about a pixel per texel
    ctx.save(); ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    const W = R.w * s0, H = R.h * s0;
    if (style === 'color') {      // the tint under the lines, at every zoom (exact squares close in)
      ctx.globalCompositeOperation = 'color'; ctx.globalAlpha = 0.5; if (s0 > 2) ctx.imageSmoothingEnabled = false;
      ctx.drawImage(layer('tint', 0), ox, oy, W, H); ctx.globalCompositeOperation = 'source-over'; ctx.imageSmoothingEnabled = true;
    }
    const kind = style === 'carved' ? 'carved' : 'lines';
    if (rasA > 0.01) { const r = s0 >= 0.65 ? 1 : s0 >= 0.33 ? 2 : 4; ctx.globalAlpha = (style === 'color' ? 0.6 : kind === 'carved' ? 1 : 0.9) * rasA; ctx.drawImage(layer(kind, r), ox, oy, W, H); }
    if (vecA > 0.01) {
      // exact squares once they are a pixel or more and the grid has tiles; else the overview's texels
      const lvl = R.tiles && tp >= 1 ? 1 : 0, f = lvl ? 1 : R.f, bw = BLOCK * f;
      const bx0 = Math.max(0, Math.floor(view.x0 / bw)), by0 = Math.max(0, Math.floor(view.y0 / bw)), bx1 = Math.floor(view.x1 / bw), by1 = Math.floor(view.y1 / bw);
      const got = []; let missing = false;
      for (let by = by0; by <= by1; by++) for (let bx = bx0; bx <= bx1; bx++) { const b = block(lvl, bx, by); if (b) got.push(b); else missing = true; }
      if (missing && lvl === 1) {      // tiles on their way: the overview's paths meanwhile
        const bw0 = BLOCK * R.f; got.length = 0;
        for (let by = Math.max(0, Math.floor(view.y0 / bw0)); by <= Math.floor(view.y1 / bw0); by++) for (let bx = Math.max(0, Math.floor(view.x0 / bw0)); bx <= Math.floor(view.x1 / bw0); bx++) { const b = block(0, bx, by); if (b) got.push(b); }
      }
      // cluster borders come in as their regions grow past a few dozen pixels across; family borders always
      const cluPx = Math.sqrt(R.w * R.h * R.f * R.f / Math.max(1, R.nClu)) * tp, cluA = Math.min(1, Math.max(0, (cluPx - 18) / 22));
      ctx.translate(ox, oy); ctx.scale(tp, tp); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      const stroke = (which, px, color, alpha, dx = 0) => { ctx.lineWidth = px / tp; ctx.strokeStyle = color; ctx.globalAlpha = alpha * vecA; if (dx) ctx.translate(dx / tp, dx / tp); for (const b of got) ctx.stroke(b[which]); if (dx) ctx.translate(-dx / tp, -dx / tp); };
      const soft = style === 'color' ? 0.7 : 1;
      if (kind === 'lines') {
        if (cluA > 0.01) { stroke('clu', 3.4, '#000', 0.45 * cluA * soft); stroke('clu', 1.5, '#fff', 0.85 * cluA * soft); }
        stroke('fam', 5.6, '#000', 0.6 * soft); stroke('fam', 2.8, '#fff', 0.97 * soft);
      } else {
        // a groove: a dark core between two pale rims, so it reads on dark pictures as well as light ones
        if (cluA > 0.01) { stroke('clu', 4.4, '#fff', 0.2 * cluA); stroke('clu', 2, '#000', 0.82 * cluA); }
        stroke('fam', 8.5, '#fff', 0.22); stroke('fam', 5.5, '#000', 0.4); stroke('fam', 2.8, '#000', 0.92);
      }
    }
    ctx.restore(); return true;
  }

  return { load, draw, ready: () => !!R, reset() { key = ''; R = null; layers = new Map(); blocks = new Map(); tiles = new Map(); } };
}
