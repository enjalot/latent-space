// Region borders over the photo grid when zoomed out (an experiment, off by default): three treatments that keep the
// pictures visible. Reads cluster-raster.{json,u16} beside the grid's manifest (experiments/shufflesnap/cluster_raster.py:
// one cluster id per f x f squares) and names.json's clusterFamily, and paints small overlay canvases at the raster's own
// resolution, cached by treatment and line weight; the viewer draws one of them scaled over the pictures.
//   lines   family borders as a light line with a dark casing, cluster borders thinner inside them
//   carved  a dark groove along every border, deeper between families: the regions read as raised tiles
//   color   each region tinted by its family's hue with the 'color' blend (the pictures keep their own light and dark)

const HUES = n => Array.from({ length: n }, (_, i) => (i * 137.508 + 18) % 360);

export function createBorders() {
  let R = null;            // { w, h, f, cid, fam, ec, ef } for the open grid
  let key = '', layers = new Map(), loading = null;

  function dilate(src, w, h, r) {            // square dilation, separable
    if (!r) return src;
    const tmp = new Uint8Array(w * h), out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0, o = y * w; x < w; x++) { let v = 0; for (let k = Math.max(0, x - r), e = Math.min(w - 1, x + r); k <= e && !v; k++) v = src[o + k]; tmp[o + x] = v; }
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) { let v = 0; for (let k = Math.max(0, y - r), e = Math.min(h - 1, y + r); k <= e && !v; k++) v = tmp[k * w + x]; out[y * w + x] = v; }
    return out;
  }

  async function load(base, names, signal) {
    const k = base; if (key === k) return loading;
    key = k; R = null; layers = new Map();
    loading = (async () => {
      const j = await fetch(`${base}/cluster-raster.json`, { signal }).then(r => (r.ok ? r.json() : null)).catch(() => null);
      if (!j || key !== k) return false;
      const buf = await fetch(`${base}/cluster-raster.u16`, { signal }).then(r => (r.ok ? r.arrayBuffer() : null)).catch(() => null);
      if (!buf || key !== k || buf.byteLength !== j.w * j.h * 2) return false;
      const cid = new Uint16Array(buf), n = j.w * j.h, cf = names?.clusterFamily || [];
      const fam = new Uint16Array(n); for (let i = 0; i < n; i++) fam[i] = cid[i] === 65535 ? 65535 : (cf[cid[i]] ?? 0);
      const ec = new Uint8Array(n), ef = new Uint8Array(n);      // an edge sits on the square whose right or lower neighbour differs
      for (let y = 0; y < j.h; y++) for (let x = 0, o = y * j.w; x < j.w; x++) {
        const i = o + x, c = cid[i], r = x + 1 < j.w ? cid[i + 1] : c, d = y + 1 < j.h ? cid[i + j.w] : c;
        if (c !== r || c !== d) { ec[i] = 1; if (fam[i] !== (x + 1 < j.w ? fam[i + 1] : fam[i]) || fam[i] !== (y + 1 < j.h ? fam[i + j.w] : fam[i])) ef[i] = 1; }
      }
      R = { ...j, cid, fam, ec, ef, nFam: Math.max(1, ...cf) + 1 };
      return true;
    })();
    return loading;
  }

  function layer(style, r, light) {
    const id = `${style}|${r}|${light ? 1 : 0}`; let c = layers.get(id); if (c) return c;
    const { w, h, ec, ef, fam, cid, nFam } = R, n = w * h;
    c = document.createElement('canvas'); c.width = w; c.height = h;
    const g = c.getContext('2d'), img = g.createImageData(w, h), px = img.data;
    const put = (i, R_, G, B, A) => { const o = i * 4, a = A / 255, ia = 1 - a; px[o] = px[o] * ia + R_ * a; px[o + 1] = px[o + 1] * ia + G * a; px[o + 2] = px[o + 2] * ia + B * a; px[o + 3] = Math.min(255, px[o + 3] + A * (1 - px[o + 3] / 255)); };
    if (style === 'lines') {
      const fCase = dilate(ef, w, h, r + 1), fLine = dilate(ef, w, h, r), cCase = dilate(ec, w, h, Math.max(0, r)), cLine = dilate(ec, w, h, Math.max(0, r - 1));
      const showClusters = r <= 1;      // far out the cluster lines would fill the picture: families only
      for (let i = 0; i < n; i++) {
        if (showClusters && cCase[i]) put(i, 0, 0, 0, 90);
        if (showClusters && cLine[i]) put(i, 255, 255, 255, 120);
        if (fCase[i]) put(i, 0, 0, 0, 170);
        if (fLine[i]) put(i, 255, 255, 255, 240);
      }
    } else if (style === 'carved') {
      // grooves: three widening bands of shadow along each border, deeper between families
      const bands = [[dilate(ef, w, h, r + 2), 70], [dilate(ef, w, h, r + 1), 80], [dilate(ef, w, h, r), 105], [dilate(ec, w, h, r + 1), r <= 1 ? 45 : 0], [dilate(ec, w, h, r), r <= 1 ? 85 : 40]];
      for (let i = 0; i < n; i++) for (const [m, a] of bands) if (a && m[i]) put(i, 0, 0, 0, a);
    } else {      // color
      const hues = HUES(nFam), rgb = hues.map(hd => { const a = hd * Math.PI / 180, L = 0.72, C = 0.19, A = C * Math.cos(a), B = C * Math.sin(a);      // OKLCH to sRGB
        const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3, m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3, s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3;
        const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
        return lin.map(v => Math.round(255 * Math.min(1, Math.max(0, v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055)))); });
      for (let i = 0; i < n; i++) { if (fam[i] === 65535) continue; const [R_, G, B] = rgb[fam[i] % rgb.length], o = i * 4; px[o] = R_; px[o + 1] = G; px[o + 2] = B; px[o + 3] = 255; }
    }
    g.putImageData(img, 0, 0); layers.set(id, c);
    if (style === 'color') { const e = layer('lines', r, light); c.edge = e; }      // the tint is drawn with its borders
    return c;
  }

  /** draw the chosen treatment; s = screen pixels per raster texel. Full strength zoomed out, gone by ~10 px per texel
   *  (where a border one texel wide would be a fat band) */
  function draw(ctx, style, light, place) {
    if (!R || !style || style === 'off') return false;
    const { x, y, s } = place(R.f), fade = Math.min(1, Math.max(0, (10 - s) / 6)); if (fade <= 0) return false;
    const r = s >= 1.3 ? 0 : s >= 0.65 ? 1 : s >= 0.33 ? 2 : 4;      // keep borders about 1.5 to 3 screen pixels wide
    const c = layer(style, r, light), W = R.w * s, H = R.h * s;
    ctx.save(); ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    if (style === 'color') {
      ctx.globalCompositeOperation = 'color'; ctx.globalAlpha = 0.62 * fade; ctx.drawImage(c, x, y, W, H);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 0.55 * fade; ctx.drawImage(c.edge, x, y, W, H);
    } else { ctx.globalAlpha = (style === 'carved' ? 1 : 0.9) * fade; ctx.drawImage(c, x, y, W, H); }
    ctx.restore(); return true;
  }

  return { load, draw, ready: () => !!R, reset() { key = ''; R = null; layers = new Map(); } };
}
