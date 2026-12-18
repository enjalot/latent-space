// Region borders over the photo grid (a setting, off by default). Borders are vector paths along the edges of the
// squares, stroked at a steady width on screen, so they stay crisp at every zoom; far out, where a path would be
// hundreds of thousands of sub-pixel segments, a small raster of the same borders stands in and cross-fades to the paths.
//
// Data (experiments/shufflesnap/cluster_raster.py), in borders-v1/ beside the grid's manifest (a changed format gets a
// new folder name: published files are cached for a year):
//   raster.{json,u16}   one cluster id per f x f squares (f = 1 on grids up to ~1.4M squares): the overview
//   tiles/{ty}_{tx}.u16.gz   when f > 1: every square's cluster, 1024 x 1024 squares per tile plus one row and
//                                column of overlap, fetched for the tiles in view once squares are a pixel or more
// and names.json's clusterFamily (which family a cluster belongs to).
//
// Treatments: lines (light line, dark casing; families heavier than clusters) and color (each family tinted with the
// 'color' blend, so pictures keep their light and dark, plus the lines).

const BLOCK = 128;                 // squares per side of one cached path block (in the level's own texels)
const HUES = n => Array.from({ length: n }, (_, i) => (i * 137.508 + 18) % 360);
/** one sRGB color per family, from OKLCH (lightness L, chroma C) at golden-angle hues */
const PALETTE = (n, L, C) => HUES(n).map(hd => { const a = hd * Math.PI / 180, A = C * Math.cos(a), B = C * Math.sin(a);
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3, m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3, s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3;
  const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
  return lin.map(v => Math.round(255 * Math.min(1, Math.max(0, v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055)))); });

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
      const j = await fetch(`${base}/borders-v1/raster.json`, { signal }).then(r => (r.ok ? r.json() : null)).catch(() => null);
      if (!j || key !== k) return false;
      const buf = await fetch(`${base}/borders-v1/raster.u16`, { signal }).then(r => (r.ok ? r.arrayBuffer() : null)).catch(() => null);
      if (!buf || key !== k || buf.byteLength !== j.w * j.h * 2) return false;
      const cid = new Uint16Array(buf), n = j.w * j.h, cf = names?.clusterFamily || [];
      const famOf = c => (c === 65535 ? 65535 : (cf[c] ?? 0));
      const fam = new Uint16Array(n); for (let i = 0; i < n; i++) fam[i] = famOf(cid[i]);
      const ec = new Uint8Array(n), ef = new Uint8Array(n);
      for (let y = 0; y < j.h; y++) for (let x = 0, o = y * j.w; x < j.w; x++) {
        const i = o + x, c = cid[i], r = x + 1 < j.w ? cid[i + 1] : c, d = y + 1 < j.h ? cid[i + j.w] : c;
        if (c !== r || c !== d) { ec[i] = 1; if (fam[i] !== famOf(r) || fam[i] !== famOf(d)) ef[i] = 1; }
      }
      const nFam = Math.max(1, ...cf) + 1;
      R = { ...j, base, cid, fam, famOf, ec, ef, nFam, nClu: new Set(cid).size, css: PALETTE(nFam, 0.8, 0.17).map(c => `rgb(${c[0]} ${c[1]} ${c[2]})`) };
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
      const fLine = dilate(ef, w, h, r), show = r <= 1, cLine = show ? dilate(ec, w, h, Math.max(0, r - 1)) : null;
      // far out the lines are light only: a dark casing around every line there darkened the whole picture and swallowed the white
      for (let i = 0; i < n; i++) { if (show && cLine[i]) put(i, 255, 255, 255, 235); if (fLine[i]) put(i, 255, 255, 255, 240); }
    } else {      // tint: one hue per family
      const rgb = PALETTE(nFam, 0.72, 0.19);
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
      fetch(`${R.base}/borders-v1/${R.tiles.pattern.replace('{ty}', ty).replace('{tx}', tx)}`).then(r => { if (!r.ok) throw 0; return new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer(); })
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
    const fam = new Path2D(), clu = new Path2D();
    // for the color treatment: by family, its cluster borders (in) and the family's own side of each family border,
    // by which way that side lies (xn = the family is to the left of the edge, xp right, yn above, yp below)
    const col = new Map(), of = f => { let c = col.get(f); if (!c) col.set(f, c = { in: new Path2D(), xn: new Path2D(), xp: new Path2D(), yn: new Path2D(), yp: new Path2D() }); return c; };
    const x1 = Math.min(x0 + BLOCK, w - 1), y1 = Math.min(y0 + BLOCK, h - 1);      // the last row and column have no neighbour to compare
    const seg = (p, ax, ay, bx2, by2) => { p.moveTo(ax, ay); p.lineTo(bx2, by2); };
    // a run of edge is cut where the pair of families changes; key: 0 none, else 1 + fa * 65536 + fb (fa = fb: a cluster border)
    const keyOf = (a, b2) => (a === b2 ? 0 : 1 + famOf(a) * 65536 + famOf(b2));
    const emit = (k, vertical, c, from, to) => {
      const fa = Math.floor((k - 1) / 65536), fb = (k - 1) % 65536, ax = vertical ? X(c) : X(from), ay = vertical ? Y(from) : Y(c), bx2 = vertical ? X(c) : X(to), by2 = vertical ? Y(to) : Y(c);
      if (fa === fb) { seg(clu, ax, ay, bx2, by2); if (fa !== 65535) seg(of(fa).in, ax, ay, bx2, by2); return; }
      seg(fam, ax, ay, bx2, by2);
      if (fa !== 65535) seg(of(fa)[vertical ? 'xn' : 'yn'], ax, ay, bx2, by2);
      if (fb !== 65535) seg(of(fb)[vertical ? 'xp' : 'yp'], ax, ay, bx2, by2);
    };
    // vertical edges (between a square and its right neighbour), runs merged down each column
    for (let x = x0; x < x1; x++) { let run = -1, kind = 0; const yEnd = Math.min(y0 + BLOCK, h);
      for (let y = y0; y <= yEnd; y++) {
        const k = y < yEnd ? keyOf(arr[y * stride + x], arr[y * stride + x + 1]) : 0;
        if (k !== kind) { if (kind) emit(kind, true, x + 1, run, y); run = y; kind = k; }
      } }
    // horizontal edges (between a square and the one below), runs merged along each row
    for (let y = y0; y < y1; y++) { let run = -1, kind = 0; const xEnd = Math.min(x0 + BLOCK, w);
      for (let x = x0; x <= xEnd; x++) {
        const k = x < xEnd ? keyOf(arr[y * stride + x], arr[(y + 1) * stride + x]) : 0;
        if (k !== kind) { if (kind) emit(kind, false, y + 1, run, x); run = x; kind = k; }
      } }
    b = { fam, clu, col }; blocks.set(id, b);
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
    // color: zoomed out, the families are tinted; zooming in, the tint lifts off the pictures and the lines take the colors
    const lift = style === 'color' ? Math.min(1, Math.max(0, (s0 - 1.5) / 3.5)) : 0;
    if (style === 'color' && lift < 0.99) {
      ctx.globalCompositeOperation = 'color'; ctx.globalAlpha = 0.5 * (1 - lift); if (s0 > 2) ctx.imageSmoothingEnabled = false;
      ctx.drawImage(layer('tint', 0), ox, oy, W, H); ctx.globalCompositeOperation = 'source-over'; ctx.imageSmoothingEnabled = true;
    }
    if (rasA > 0.01) { const r = s0 >= 0.65 ? 1 : s0 >= 0.33 ? 2 : 4; ctx.globalAlpha = (style === 'color' ? 0.6 : 0.9) * rasA; ctx.drawImage(layer('lines', r), ox, oy, W, H); }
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
      const soft = style === 'color' ? 0.7 : 1, white = 1 - lift;
      // the dark casing comes in with zoom (none while the whole grid is in view, full by ~4 px per overview texel);
      // cluster lines get it later and lighter than family lines
      const cas = Math.min(1, Math.max(0, (s0 - 1.6) / 2.4)), casC = Math.min(1, Math.max(0, (s0 - 2.5) / 3.5));
      if (cluA > 0.01) { if (casC > 0.01) stroke('clu', lift > 0.5 ? 4.2 : 3.4, '#000', 0.4 * cluA * (lift > 0 ? 1 : soft) * casC); if (white > 0.01) stroke('clu', 1.5, '#fff', 0.85 * cluA * soft * white); }
      if (cas > 0.01) stroke('fam', lift > 0.5 ? 7.4 : 5.6, '#000', 0.6 * (lift > 0 ? 1 : soft) * cas); if (white > 0.01) stroke('fam', 2.8, '#fff', 0.97 * soft * white);
      if (lift > 0.01) {
        // colored lines: a cluster border in its family's color; a family border as two half-lines, each family's color
        // on its own side
        const half = 2.5, off = half / 2 / tp;
        const side = (f, which, px, alpha, dx, dy) => { ctx.lineWidth = px / tp; ctx.strokeStyle = R.css[f % R.css.length]; ctx.globalAlpha = alpha * vecA * lift; if (dx || dy) ctx.translate(dx, dy);
          for (const b of got) { const c = b.col.get(f); if (c) ctx.stroke(c[which]); } if (dx || dy) ctx.translate(-dx, -dy); };
        const fams = new Set(); for (const b of got) for (const f of b.col.keys()) fams.add(f);
        ctx.lineCap = 'butt';
        for (const f of fams) {
          if (cluA > 0.01) side(f, 'in', 2.2, 0.95 * cluA, 0, 0);
          side(f, 'xn', half, 1, -off, 0); side(f, 'xp', half, 1, off, 0); side(f, 'yn', half, 1, 0, -off); side(f, 'yp', half, 1, 0, off);
        }
      }
    }
    ctx.restore(); return true;
  }

  return { load, draw, ready: () => !!R, reset() { key = ''; R = null; layers = new Map(); blocks = new Map(); tiles = new Map(); } };
}
