/** extrude: the 2.5D view. Canvas 2D, painter's order, orthographic: the map plane is rotated by `rot` about the
 *  vertical and tilted back by `tilt`; a cell is a hexagonal prism whose height carries a quantity.
 *
 *  Treatment (the rules, in order of importance):
 *  - The top face carries the encoding's colour exactly (no lighting on it), so a colour means the same flat or tilted.
 *    Side faces carry form only: the top colour darkened by a fixed light from the upper left (Lambert on the side's
 *    normal, ambient 0.45), with a darker band at their foot where neighbours crowd (a cheap ambient-occlusion stand-in).
 *  - The ground is the flat map's own water, coast contours and borders, drawn once into an offscreen canvas and laid
 *    down with the same affine transform, so the coast stays anchored and nothing crawls as you tilt.
 *  - A soft cast shadow on the ground (the prism swept along the light), one fill for all cells, so tall cells read as
 *    tall without outlines.
 *  - Hover: the cell lifts (a quick ease, no bounce), gets a bright outline, a dashed drop line to its footprint and a
 *    footprint ring; cells in front of it that overlap it on screen turn see-through, so it is never hidden.
 *  Picking is exact: front to back, the first prism whose top face or visible side contains the point. */
import { draw as drawFlat } from './base/render.js';
import { resolve, SQ3 } from './base/keyframes.js';

const COS = [], SIN = [];
for (let c = 0; c < 6; c++) { const a = Math.PI / 180 * (60 * c - 30); COS.push(Math.cos(a)); SIN.push(Math.sin(a)); }
let GROUND = null;
const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
const shade = (c, f, tint, t = 0) => [c[0] * f + tint[0] * t, c[1] * f + tint[1] * t, c[2] * f + tint[2] * t];

function hull(P) {      // monotone chain, P = [[x, y], ...]
  P.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lo = [], up = [];
  for (const p of P) { while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); }
  for (let i = P.length - 1; i >= 0; i--) { const p = P[i]; while (up.length >= 2 && cr(up[up.length - 2], up[up.length - 1], p) <= 0) up.pop(); up.push(p); }
  return lo.slice(0, -1).concat(up.slice(0, -1));
}
function inPoly(px, py, pts) {      // convex, either winding
  let s = 0;
  for (let i = 0; i < pts.length; i += 2) {
    const j = (i + 2) % pts.length, c = (pts[j] - pts[i]) * (py - pts[i + 1]) - (pts[j + 1] - pts[i + 1]) * (px - pts[i]);
    if (c !== 0) { const sg = Math.sign(c); if (s && sg !== s) return false; s = sg; }
  }
  return true;
}

/** v = { cx, cy, w, W, H, dpr, tilt, rot } (radians); o = { colour(i), height(i) 0..1, hMax (map units at full
 *  height), grow (0..1, the tilt animation), hover, hoverT, select, xray, labels, mode }. Returns the frame for picking. */
export function drawExtruded(ctx, F, theme, v, o) {
  const { W, H, dpr, w } = v, k = w / SQ3, ct = Math.cos(v.rot), st = Math.sin(v.rot), cp = Math.cos(v.tilt), sp = Math.sin(v.tilt);
  const pal = theme.palette, dark = o.mode !== 'light', L = resolve(theme, w);
  // 1. the ground: the flat map without cells, rendered square and large enough to cover the tilted view
  const S = Math.ceil(Math.hypot(W, H / Math.max(0.35, cp))) + 40, gd = Math.min(dpr, 1.5);
  const gkey = `${F.version}|${theme.id}|${theme.version || 0}|${v.cx.toFixed(3)}|${v.cy.toFixed(3)}|${w.toFixed(3)}|${S}|${gd}`;
  if (!GROUND || GROUND.key !== gkey) {
    const cv = GROUND?.cv || document.createElement('canvas'); cv.width = Math.ceil(S * gd); cv.height = Math.ceil(S * gd);
    drawFlat(cv.getContext('2d'), F, theme, { cx: v.cx, cy: v.cy, w, W: S, H: S, dpr: gd }, { cells: false, labels: false });
    GROUND = { cv, key: gkey };
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.globalAlpha = 1; ctx.fillStyle = pal.water; ctx.fillRect(0, 0, W, H);
  const A00 = ct, A01 = -st, A10 = st * cp, A11 = ct * cp;
  ctx.setTransform(A00 * dpr / gd, A10 * dpr / gd, A01 * dpr / gd, A11 * dpr / gd, dpr * (W / 2 - (A00 + A01) * S / 2), dpr * (H / 2 - (A10 + A11) * S / 2));
  ctx.imageSmoothingEnabled = true; ctx.drawImage(GROUND.cv, 0, 0);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  // 2. cells in view, rotated; heights in px
  const gap = Math.max(0, L.gap?.width ?? 0), Ri = Math.max(0.3, k - (gap / 2) / 0.8660254 + (gap < 0.6 ? 0.45 * (1 - gap / 0.6) : 0));
  const hScale = o.hMax * k * (o.grow ?? 1), n = F.n, RX = new Float32Array(n), RY = new Float32Array(n), HP = new Float32Array(n);
  const vis = []; let hTop = 0;
  for (let i = 0; i < n; i++) { HP[i] = Math.max(0, o.height(i)) * hScale; if (HP[i] > hTop) hTop = HP[i]; }
  const mx = k * 1.5, my0 = -k * 1.5, my1 = H + k * 1.5 + hTop * sp;
  for (let i = 0; i < n; i++) {
    const dx = (F.x[i] - v.cx) * k, dy = (F.y[i] - v.cy) * k, rx = dx * ct - dy * st, ry = dx * st + dy * ct;
    RX[i] = rx; RY[i] = ry;
    const X = W / 2 + rx, Y = H / 2 + ry * cp;
    if (X > -mx && X < W + mx && Y > my0 && Y < my1) vis.push(i);
  }
  vis.sort((a, b) => RY[a] - RY[b] || HP[a] - HP[b]);
  // corner offsets of a hexagon in the rotated plane (px), and which sides face the viewer
  const cxo = [], cyo = [];
  for (let c = 0; c < 6; c++) { const dx = Ri * COS[c], dy = Ri * SIN[c]; cxo.push(dx * ct - dy * st); cyo.push(dx * st + dy * ct); }
  const lx = -0.78, ly = -0.62, faces = [];
  for (let j = 0; j < 6; j++) {
    const a = Math.PI / 180 * 60 * j + v.rot, ny = Math.sin(a), nx = Math.cos(a);
    if (ny > 0.02) faces.push([j, 0.45 + 0.5 * Math.max(0, nx * lx + ny * ly) + 0.12 * ny]);
  }
  const lift = i => (i === o.hover ? (o.hoverT || 0) * Math.max(5, Math.min(18, k * 0.5)) : 0);
  const topY = i => HP[i] * sp + lift(i);
  const SX = (i, c) => W / 2 + RX[i] + cxo[c], SY = (i, c, h) => H / 2 + (RY[i] + cyo[c]) * cp - h;

  // 3. cast shadows on the ground (light from the upper left, so they fall down and right)
  if (sp > 0.05) {
    const sdx = 0.55, sdy = 0.42; ctx.beginPath();
    for (const i of vis) {
      const h = HP[i]; if (h < 0.5) continue; const P = [];
      for (let c = 0; c < 6; c++) { const gx = RX[i] + cxo[c], gy = RY[i] + cyo[c]; P.push([W / 2 + gx, H / 2 + gy * cp], [W / 2 + gx + sdx * h * 0.7, H / 2 + (gy + sdy * h * 0.7) * cp]); }
      const Hh = hull(P); ctx.moveTo(Hh[0][0], Hh[0][1]); for (let q = 1; q < Hh.length; q++) ctx.lineTo(Hh[q][0], Hh[q][1]); ctx.closePath();
    }
    ctx.fillStyle = dark ? 'rgba(0,0,0,0.42)' : 'rgba(70,58,40,0.17)'; ctx.fill('nonzero');
  }

  // 4. prisms, back to front
  const tint = dark ? [2, 6, 10] : [60, 52, 40], rim = dark ? 'rgba(230,251,255,0.32)' : 'rgba(255,255,255,0.7)', base = dark ? 'rgba(0,0,0,0.3)' : 'rgba(90,80,60,0.25)';
  let hb = null;
  if (o.hover >= 0 && o.xray !== false) { const i = o.hover, t = topY(i); hb = [W / 2 + RX[i] - Ri, H / 2 + RY[i] * cp - t - Ri, W / 2 + RX[i] + Ri, H / 2 + RY[i] * cp + Ri]; }
  const frame = { vis, RX, RY, HP, cxo, cyo, faces, cp, sp, W, H, topY };
  for (const i of vis) {
    const c = o.colour(i), h = topY(i);
    let alpha = 1;
    if (hb && i !== o.hover && RY[i] > RY[o.hover] && h > 2) {      // in front of the hovered cell and over it on screen: see-through
      const x0 = W / 2 + RX[i] - Ri, x1 = W / 2 + RX[i] + Ri, y0 = H / 2 + RY[i] * cp - h - Ri, y1 = H / 2 + RY[i] * cp + Ri;
      if (x1 > hb[0] && x0 < hb[2] && y1 > hb[1] && y0 < hb[3]) alpha = 1 - 0.72 * (o.hoverT || 0);
    }
    ctx.globalAlpha = alpha;
    if (h > 0.6) for (const [j, f] of faces) {
      const a = j, b = (j + 1) % 6;      // side j runs from corner j to corner j + 1
      ctx.fillStyle = rgba(shade(c, f, tint, dark ? 0 : 0.08), 1); ctx.beginPath();
      ctx.moveTo(SX(i, a), SY(i, a, h)); ctx.lineTo(SX(i, b), SY(i, b, h)); ctx.lineTo(SX(i, b), SY(i, b, 0)); ctx.lineTo(SX(i, a), SY(i, a, 0)); ctx.closePath(); ctx.fill();
      if (h > 6) {      // a darker foot: neighbours crowd the light out near the ground
        const hf = Math.min(h * 0.35, 14); ctx.fillStyle = base; ctx.beginPath();
        ctx.moveTo(SX(i, a), SY(i, a, hf)); ctx.lineTo(SX(i, b), SY(i, b, hf)); ctx.lineTo(SX(i, b), SY(i, b, 0)); ctx.lineTo(SX(i, a), SY(i, a, 0)); ctx.closePath(); ctx.fill();
      }
    }
    ctx.fillStyle = rgba(c, 1); ctx.beginPath();
    for (let q = 0; q < 6; q++) { const x = SX(i, q), y = SY(i, q, h); q ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.closePath(); ctx.fill();
    if (h > 0.6 && Ri > 3) { ctx.strokeStyle = rim; ctx.lineWidth = Ri > 10 ? 1 : 0.6; ctx.stroke(); }
  }
  ctx.globalAlpha = 1;

  // 5. the hovered and the selected cell: outline, drop line, footprint ring (drawn last, over everything)
  for (const [i, strong] of [[o.select, 1], [o.hover, 0]]) {
    if (!(i >= 0) || !vis.includes(i)) continue;
    const h = topY(i), sel = pal.select || pal.ink, lw = strong ? 2.5 : 1.8;
    ctx.setLineDash([3, 3]); ctx.strokeStyle = sel; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(W / 2 + RX[i], H / 2 + RY[i] * cp - h); ctx.lineTo(W / 2 + RX[i], H / 2 + RY[i] * cp); ctx.stroke(); ctx.setLineDash([]);
    ctx.globalAlpha = 0.8; ctx.beginPath(); for (let q = 0; q < 6; q++) { const x = SX(i, q), y = SY(i, q, 0); q ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.closePath(); ctx.stroke(); ctx.globalAlpha = 1;
    ctx.beginPath(); for (let q = 0; q < 6; q++) { const x = SX(i, q), y = SY(i, q, h); q ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.closePath();
    ctx.strokeStyle = dark ? 'rgba(0,0,0,0.8)' : 'rgba(255,255,255,0.9)'; ctx.lineWidth = lw + 2.5; ctx.stroke();
    ctx.strokeStyle = sel; ctx.lineWidth = lw; ctx.stroke();
  }

  // 6. region names as billboards over the tallest cell near their anchor
  if (o.labels !== false && o.regionNames) {
    const RL = L.regionLabel || {}, fs = 11.5, placed = [];
    ctx.font = `600 ${fs}px ${theme.fonts?.region || 'sans-serif'}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const reg of [...F.man.regions].sort((a, b) => b.n - a.n)) {
      const lab = reg.label; if (!lab) continue;
      const dx = (lab.anchor[0] - v.cx) * k, dy = (lab.anchor[1] - v.cy) * k, rx = dx * ct - dy * st, ry = dx * st + dy * ct;
      const hm = o.regionTop ? o.regionTop[reg.i] * hScale * sp : 0, X = W / 2 + rx, Y = H / 2 + ry * cp - hm - 16;
      if (X < -100 || X > W + 100 || Y < -20 || Y > H + 20) continue;
      const t = RL.upper ? reg.name.toUpperCase() : reg.name, tw = ctx.measureText(t).width + 14, th = fs + 8;
      const b = [X - tw / 2, Y - th / 2, X + tw / 2, Y + th / 2]; if (b[0] < 4 || b[2] > W - 4 || b[1] < 30 || b[3] > H - 4) continue; if (placed.some(p => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) continue; placed.push(b);
      ctx.fillStyle = dark ? 'rgba(3,8,12,0.88)' : 'rgba(255,255,255,0.94)'; ctx.beginPath(); ctx.roundRect(b[0], b[1], tw, th, dark ? 1 : th / 2); ctx.fill();
      if (dark) { ctx.fillStyle = pal.line; ctx.fillRect(b[0], b[1], 2, th); } else { ctx.strokeStyle = '#c9c2b5'; ctx.lineWidth = 0.6; ctx.stroke(); }
      ctx.fillStyle = pal.ink; ctx.fillText(t, X, Y + 0.5);
    }
  }
  return frame;
}

/** the cell under screen point (px, py) in the last extruded frame, or -1: front to back, top face then visible sides */
export function pickExtruded(fr, px, py) {
  if (!fr) return -1;
  const { vis, RX, RY, cxo, cyo, faces, cp, W, H, topY } = fr;
  for (let q = vis.length - 1; q >= 0; q--) {
    const i = vis[q], h = topY(i), X = W / 2 + RX[i], Y = H / 2 + RY[i] * cp;
    if (Math.abs(px - X) > 2 * Math.abs(cxo[0]) + 2 * Math.abs(cyo[0]) + 2 || py > Y + 60 || py < Y - h - 60) continue;
    const top = []; for (let c = 0; c < 6; c++) top.push(X + cxo[c], Y + cyo[c] * cp - h);
    if (inPoly(px, py, top)) return i;
    for (const [j] of faces) { const a = j, b = (j + 1) % 6;
      if (inPoly(px, py, [X + cxo[a], Y + cyo[a] * cp - h, X + cxo[b], Y + cyo[b] * cp - h, X + cxo[b], Y + cyo[b] * cp, X + cxo[a], Y + cyo[a] * cp])) return i; }
  }
  return -1;
}
