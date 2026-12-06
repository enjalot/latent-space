/** extrude: the 2.5D view, three layers per pane.
 *
 *  - base (Canvas 2D): the flat map's own ground (water, coast contours, borders) rendered once into a square offscreen
 *    canvas and laid down with the tilt's affine transform, so the coast stays anchored and nothing crawls; then the
 *    Redrawn only when the view or the tilt changes.
 *  - prisms (WebGL2): one instanced hexagonal prism per cell, or per segment when heights are stacked by group, with a
 *    depth buffer, after the cast shadows (each prism flattened along the light onto the ground, a stencil so overlaps
 *    darken once). The top face carries the encoding's colour exactly (no lighting); side faces carry form: the top
 *    colour darkened by a fixed light from the upper left, with a darker foot where neighbours crowd (an ambient-
 *    occlusion stand-in) and a faint rim on the top face. A hover changes only uniforms and the see-through flags.
 *  - overlay (Canvas 2D): the hovered and selected cells (outline, dashed drop line, footprint ring) and region names
 *    as billboards over the tallest cell near their anchor.
 *  Projection (orthographic, shared by the shader, the overlay and picking): a map point is rotated by `rot` about the
 *  vertical, then the plane is tilted back by `tilt`: X = W/2 + rx, Y = H/2 + ry cos(tilt) - h sin(tilt).
 *  Picking is exact: front to back, the first column whose top face or visible side contains the point. */
import { draw as drawFlat } from './base/render.js';
import { resolve, SQ3 } from './base/keyframes.js';

const COS = [], SIN = [];
for (let c = 0; c < 6; c++) { const a = Math.PI / 180 * (60 * c - 30); COS.push(Math.cos(a)); SIN.push(Math.sin(a)); }
const GROUND = new Map();
export const PROF = {};
const tick = (k, t0) => { PROF[k] = +(performance.now() - t0).toFixed(1); return performance.now(); };

function inPoly(px, py, pts) {
  let s = 0;
  for (let i = 0; i < pts.length; i += 2) {
    const j = (i + 2) % pts.length, c = (pts[j] - pts[i]) * (py - pts[i + 1]) - (pts[j + 1] - pts[i + 1]) * (px - pts[i]);
    if (c !== 0) { const sg = Math.sign(c); if (s && sg !== s) return false; s = sg; }
  }
  return true;
}

// ---- WebGL2 -------------------------------------------------------------------------------------------------------------
const VS = `#version 300 es
in vec3 aPos; in vec3 aNrm; in vec2 iC; in vec2 iH; in vec4 iCol; in float iId;
uniform vec2 uCenter, uWH, uRot, uTilt; uniform float uK, uR, uHS, uHover, uLift, uDepth, uShadow;
out vec3 vCol; out float vShade; out vec2 vLocal; out float vTop; out float vZ; out float vFootMax; out float vX; out float vColH;
void main() {
  float lift = abs(iId - uHover) < 0.5 ? uLift : 0.0;
  float z = mix(iH.x, iH.y, aPos.z) * uHS;
  float h = z + lift;
  vec2 m = (iC - uCenter + aPos.xy * uR) * uK;
  float rx = m.x * uRot.x - m.y * uRot.y, ry = m.x * uRot.y + m.y * uRot.x;
  if (uShadow > 0.5) { rx += 0.39 * h; ry += 0.29 * h; h = 0.0; }      // the prism swept along the light onto the ground
  float Y = ry * uTilt.x - h * uTilt.y, depth = ry * uTilt.y + h * uTilt.x;
  gl_Position = vec4(rx / (uWH.x * 0.5), -Y / (uWH.y * 0.5), -depth / uDepth, 1.0);
  vec2 n = vec2(aNrm.x * uRot.x - aNrm.y * uRot.y, aNrm.x * uRot.y + aNrm.y * uRot.x);
  vShade = aNrm.z > 0.5 ? 1.0 : 0.45 + 0.5 * max(0.0, dot(n, vec2(-0.78, -0.62))) + 0.12 * max(n.y, 0.0);
  vCol = iCol.rgb; vX = iCol.a; vLocal = aPos.xy; vTop = aNrm.z; vZ = z; vColH = iH.y * uHS;
  vFootMax = min(iH.y * uHS * 0.35, 14.0);
}`;
const FS = `#version 300 es
precision highp float;
in vec3 vCol; in float vShade; in vec2 vLocal; in float vTop; in float vZ; in float vFootMax; in float vX; in float vColH;
uniform float uPass, uXray, uRimW, uTintMix, uShadow, uShadowA; uniform vec3 uTint, uRim, uFoot, uShadowC;
out vec4 o;
void main() {
  if (uShadow > 0.5) { o = vec4(uShadowC * uShadowA, uShadowA); return; }
  if (uPass < 0.5 && vX < 0.5) discard;
  if (uPass > 0.5 && vX > 0.5) discard;
  vec3 c = vCol;
  if (vTop > 0.5) {
    vec2 p = abs(vLocal); float d = max(p.x, 0.5 * p.x + 0.8660254 * p.y) / 0.8660254;
    if (vColH > 0.6 && d > 1.0 - uRimW) c = mix(c, uRim, 0.38);
  } else {
    c = c * vShade; c = mix(c, uTint, uTintMix);
    if (vZ < vFootMax) c = mix(c, uFoot, 0.32);
  }
  float a = uPass > 0.5 ? uXray : 1.0;
  o = vec4(c * a, a);
}`;
function program(gl) {
  const sh = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x)); return x; };
  const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p)); return p;
}
function unitPrism() {
  const P = [], N = [], I = [];
  P.push(0, 0, 1); N.push(0, 0, 1);
  for (let c = 0; c < 6; c++) { P.push(COS[c], SIN[c], 1); N.push(0, 0, 1); }
  for (let c = 0; c < 6; c++) I.push(0, 1 + c, 1 + (c + 1) % 6);
  for (let j = 0; j < 6; j++) {
    const a = j, b = (j + 1) % 6, nx = Math.cos(Math.PI / 3 * j), ny = Math.sin(Math.PI / 3 * j), o = P.length / 3;
    P.push(COS[a], SIN[a], 1, COS[b], SIN[b], 1, COS[b], SIN[b], 0, COS[a], SIN[a], 0);
    for (let q = 0; q < 4; q++) N.push(nx, ny, 0);
    I.push(o, o + 1, o + 2, o, o + 2, o + 3);
  }
  return { P: new Float32Array(P), N: new Float32Array(N), I: new Uint16Array(I) };
}
/** the GL state of one pane's prism canvas */
export function makeGL(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: true, premultipliedAlpha: true, alpha: true, stencil: true });
  if (!gl) return null;
  const p = program(gl), u = n => gl.getUniformLocation(p, n), vao = gl.createVertexArray(); gl.bindVertexArray(vao);
  const m = unitPrism(), buf = (data, loc, size, type = gl.FLOAT, norm = false, div = 0) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); if (data) gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); const l = gl.getAttribLocation(p, loc); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, type, norm, 0, 0); gl.vertexAttribDivisor(l, div); return b; };
  buf(m.P, 'aPos', 3); buf(m.N, 'aNrm', 3);
  const ib = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, m.I, gl.STATIC_DRAW);
  const S = { gl, p, vao, nIdx: m.I.length, n: 0, keyGeo: '', keyX: '',
    bC: buf(null, 'iC', 2, gl.FLOAT, false, 1), bH: buf(null, 'iH', 2, gl.FLOAT, false, 1), bCol: buf(null, 'iCol', 4, gl.UNSIGNED_BYTE, true, 1), bId: buf(null, 'iId', 1, gl.FLOAT, false, 1),
    u: Object.fromEntries(['uCenter', 'uWH', 'uRot', 'uTilt', 'uK', 'uR', 'uHS', 'uHover', 'uLift', 'uDepth', 'uPass', 'uXray', 'uRimW', 'uTintMix', 'uTint', 'uRim', 'uFoot', 'uShadow', 'uShadowA', 'uShadowC'].map(n => [n, u(n)])) };
  return S;
}

/** layers = { base: ctx2d, glS: makeGL state, over: ctx2d }; v = { cx, cy, w, W, H, dpr, tilt, rot } (radians);
 *  o = { colour(i), height(i) 0..1, segments(i) -> [[h0, h1, rgb], ...] or null, hMax (map units at full height),
 *  grow, hover, hoverT, select, mode, regionNames, keys: { colour, height } (change detection) }. Returns the frame for
 *  picking. */
export function drawExtruded(layers, F, theme, v, o) {
  const { W, H, dpr, w } = v, k = w / SQ3, ct = Math.cos(v.rot), st = Math.sin(v.rot), cp = Math.cos(v.tilt), sp = Math.sin(v.tilt);
  const pal = theme.palette, dark = o.mode !== 'light', L = resolve(theme, w), n = F.n;
  const gap = Math.max(0, L.gap?.width ?? 0), Ri = Math.max(0.3, k - (gap / 2) / 0.8660254 + (gap < 0.6 ? 0.45 * (1 - gap / 0.6) : 0));
  const hScale = o.hMax * k * (o.grow ?? 1);
  let T0 = performance.now();
  // heights (top of each column, 0..1) and the rotated centres: for shadows, x-ray, labels and picking
  const HT = o._HT && o._HT.length === n ? o._HT : new Float32Array(n);
  for (let i = 0; i < n; i++) HT[i] = Math.max(0, o.height(i));
  const RX = new Float32Array(n), RY = new Float32Array(n), vis = [];
  let hTop = 0; for (let i = 0; i < n; i++) if (HT[i] > hTop) hTop = HT[i];
  const mx = k * 1.5, my1 = H + k * 1.5 + hTop * hScale * sp;
  for (let i = 0; i < n; i++) {
    const dx = (F.x[i] - v.cx) * k, dy = (F.y[i] - v.cy) * k, rx = dx * ct - dy * st, ry = dx * st + dy * ct;
    RX[i] = rx; RY[i] = ry; const X = W / 2 + rx, Y = H / 2 + ry * cp;
    if (X > -mx && X < W + mx && Y > -mx && Y < my1) vis.push(i);
  }
  vis.sort((a, b) => RY[a] - RY[b]);
  const cxo = [], cyo = []; for (let c = 0; c < 6; c++) { const dx = Ri * COS[c], dy = Ri * SIN[c]; cxo.push(dx * ct - dy * st); cyo.push(dx * st + dy * ct); }
  const faces = []; for (let j = 0; j < 6; j++) { const a = Math.PI / 3 * j + v.rot; if (Math.sin(a) > 0.02) faces.push(j); }
  const liftPx = Math.max(5, Math.min(18, k * 0.5)), lift = i => (i === o.hover ? (o.hoverT || 0) * liftPx : 0);
  const topY = i => HT[i] * hScale * sp + lift(i);

  T0 = tick('project', T0);
  // 1. base: ground and shadows, only when something but the hover changed
  const B = layers.base, bkey = [F.version, theme.version, v.cx.toFixed(4), v.cy.toFixed(4), w.toFixed(4), W, H, dpr, v.tilt.toFixed(4), v.rot.toFixed(4), (o.grow ?? 1).toFixed(3), o.keys?.height, o.hMax].join('|');
  if (B.canvas._tkey !== bkey) {
    B.canvas._tkey = bkey;
    const S = Math.ceil(Math.hypot(W, H / Math.max(0.35, cp))) + 40, gd = Math.min(dpr, 1.5);
    const gkey = [F.version, theme.version, v.cx.toFixed(4), v.cy.toFixed(4), w.toFixed(4), S, gd].join('|');
    let G = GROUND.get(theme.version);
    if (!G || G.key !== gkey) {
      const cv = G?.cv || document.createElement('canvas'); cv.width = Math.ceil(S * gd); cv.height = Math.ceil(S * gd);
      drawFlat(cv.getContext('2d'), F, theme, { cx: v.cx, cy: v.cy, w, W: S, H: S, dpr: gd }, { cells: false, labels: false });
      G = { cv, key: gkey, S, gd, cx: v.cx, cy: v.cy, k }; GROUND.set(theme.version, G); if (GROUND.size > 4) GROUND.delete(GROUND.keys().next().value);
    }
    T0 = tick('groundRender', T0);
    B.setTransform(dpr, 0, 0, dpr, 0, 0); B.globalAlpha = 1; B.fillStyle = pal.water; B.fillRect(0, 0, W, H);
    // ground pixel (u, v) is map point ((u / gd - S / 2) / k0 + cx0, ...); on screen: A . ((x - cx) k) + centre
    const A00 = ct, A01 = -st, A10 = st * cp, A11 = ct * cp, a = k / G.k, gx = -a * G.S / 2 + (G.cx - v.cx) * k, gy = -a * G.S / 2 + (G.cy - v.cy) * k;
    B.setTransform(A00 * a * dpr / G.gd, A10 * a * dpr / G.gd, A01 * a * dpr / G.gd, A11 * a * dpr / G.gd, dpr * (W / 2 + A00 * gx + A01 * gy), dpr * (H / 2 + A10 * gx + A11 * gy));
    B.imageSmoothingEnabled = true; B.drawImage(G.cv, 0, 0); B.setTransform(dpr, 0, 0, dpr, 0, 0);
    T0 = tick('groundBlit', T0);
  }
  T0 = tick('shadows', T0);
  // 2. prisms
  const S = layers.glS, gl = S?.gl;
  let xr = new Set();
  if (o.hover >= 0 && (o.hoverT || 0) > 0) {      // columns in front of the hovered one that overlap it on screen turn see-through
    const i = o.hover, t = topY(i), hb = [W / 2 + RX[i] - Ri, H / 2 + RY[i] * cp - t - Ri, W / 2 + RX[i] + Ri, H / 2 + RY[i] * cp + Ri];
    for (const j of vis) {
      if (j === i || RY[j] <= RY[i]) continue; const h = topY(j); if (h < 2) continue;
      const x0 = W / 2 + RX[j] - Ri, x1 = W / 2 + RX[j] + Ri, y0 = H / 2 + RY[j] * cp - h - Ri, y1 = H / 2 + RY[j] * cp + Ri;
      if (x1 > hb[0] && x0 < hb[2] && y1 > hb[1] && y0 < hb[3]) xr.add(j);
    }
  }
  if (gl) {
    const cv = gl.canvas, Wd = Math.round(W * dpr), Hd = Math.round(H * dpr);
    if (cv.width !== Wd || cv.height !== Hd) { cv.width = Wd; cv.height = Hd; }
    const geoKey = [o.keys?.colour, o.keys?.height, F.version].join('|');
    if (S.keyGeo !== geoKey) {      // one instance per column, or per segment when stacked
      const C = [], Hh = [], Id = [], Col = [];
      for (let i = 0; i < n; i++) {
        const seg = o.segments ? o.segments(i, HT[i]) : null;
        if (seg) for (const [h0, h1, c] of seg) { C.push(F.x[i], F.y[i]); Hh.push(h0, h1); Id.push(i); Col.push(c[0], c[1], c[2], 255); }
        else { const c = o.colour(i); C.push(F.x[i], F.y[i]); Hh.push(0, HT[i]); Id.push(i); Col.push(c[0], c[1], c[2], 255); }
      }
      S.n = Id.length; S.col = new Uint8Array(Col); S.id = Id;
      gl.bindBuffer(gl.ARRAY_BUFFER, S.bC); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(C), gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, S.bH); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(Hh), gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, S.bId); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(Id), gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, S.bCol); gl.bufferData(gl.ARRAY_BUFFER, S.col, gl.DYNAMIC_DRAW);
      S.keyGeo = geoKey; S.keyX = '';
    }
    const xkey = [...xr].join(',');
    if (S.keyX !== xkey) { for (let q = 0; q < S.n; q++) S.col[q * 4 + 3] = xr.has(S.id[q]) ? 0 : 255; gl.bindBuffer(gl.ARRAY_BUFFER, S.bCol); gl.bufferSubData(gl.ARRAY_BUFFER, 0, S.col); S.keyX = xkey; }
    gl.viewport(0, 0, Wd, Hd); gl.clearColor(0, 0, 0, 0); gl.clearStencil(0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    gl.useProgram(S.p); gl.bindVertexArray(S.vao); const U = S.u;
    gl.uniform2f(U.uCenter, v.cx, v.cy); gl.uniform2f(U.uWH, W, H); gl.uniform2f(U.uRot, ct, st); gl.uniform2f(U.uTilt, cp, sp);
    gl.uniform1f(U.uK, k); gl.uniform1f(U.uR, Ri / k); gl.uniform1f(U.uHS, hScale); gl.uniform1f(U.uHover, o.hover >= 0 ? o.hover : -9); gl.uniform1f(U.uLift, liftPx * (o.hoverT || 0));
    gl.uniform1f(U.uDepth, 4 * (W + H) + hScale * 2 + 100); gl.uniform1f(U.uRimW, Math.min(0.3, (Ri > 10 ? 1 : 0.6) / Math.max(1, Ri)));
    gl.uniform1f(U.uTintMix, dark ? 0 : 0.08); gl.uniform3f(U.uTint, 60 / 255, 52 / 255, 40 / 255);
    gl.uniform3fv(U.uRim, dark ? [0.9, 0.98, 1] : [1, 1, 1]); gl.uniform3fv(U.uFoot, dark ? [0, 0, 0] : [0.35, 0.31, 0.24]);
    // cast shadows: every prism flattened along the light onto the ground, each pixel darkened once (stencil)
    if (sp > 0.05) {
      gl.disable(gl.DEPTH_TEST); gl.depthMask(false); gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.EQUAL, 0, 0xff); gl.stencilOp(gl.KEEP, gl.KEEP, gl.INCR);
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.uniform1f(U.uShadow, 1); gl.uniform1f(U.uShadowA, dark ? 0.42 : 0.17); gl.uniform3fv(U.uShadowC, dark ? [0, 0, 0] : [70 / 255, 58 / 255, 40 / 255]);
      gl.drawElementsInstanced(gl.TRIANGLES, S.nIdx, gl.UNSIGNED_SHORT, 0, S.n);
      gl.disable(gl.STENCIL_TEST); gl.uniform1f(U.uShadow, 0);
    }
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.disable(gl.BLEND); gl.depthMask(true);
    gl.uniform1f(U.uPass, 0); gl.drawElementsInstanced(gl.TRIANGLES, S.nIdx, gl.UNSIGNED_SHORT, 0, S.n);
    if (xr.size) {
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
      gl.uniform1f(U.uPass, 1); gl.uniform1f(U.uXray, 1 - 0.72 * (o.hoverT || 0)); gl.drawElementsInstanced(gl.TRIANGLES, S.nIdx, gl.UNSIGNED_SHORT, 0, S.n);
      gl.depthMask(true);
    }
  }

  T0 = tick('gl', T0);
  // 3. overlay: hovered and selected cells, names
  const O = layers.over; O.setTransform(1, 0, 0, 1, 0, 0); O.clearRect(0, 0, O.canvas.width, O.canvas.height); O.setTransform(dpr, 0, 0, dpr, 0, 0);
  const SX = (i, c) => W / 2 + RX[i] + cxo[c], SY = (i, c, h) => H / 2 + (RY[i] + cyo[c]) * cp - h;
  for (const [i, strong] of [[o.select, 1], [o.hover, 0]]) {
    if (!(i >= 0)) continue;
    const h = topY(i), sel = pal.select || pal.ink, lw = strong ? 2.5 : 1.8, X = W / 2 + RX[i], Y = H / 2 + RY[i] * cp;
    if (X < -50 || X > W + 50 || Y < -50 || Y - h > H + 50) continue;
    O.setLineDash([3, 3]); O.strokeStyle = sel; O.lineWidth = 1; O.beginPath(); O.moveTo(X, Y - h); O.lineTo(X, Y); O.stroke(); O.setLineDash([]);
    O.globalAlpha = 0.8; O.beginPath(); for (let q = 0; q < 6; q++) { const x = SX(i, q), y = SY(i, q, 0); q ? O.lineTo(x, y) : O.moveTo(x, y); } O.closePath(); O.stroke(); O.globalAlpha = 1;
    O.beginPath(); for (let q = 0; q < 6; q++) { const x = SX(i, q), y = SY(i, q, h); q ? O.lineTo(x, y) : O.moveTo(x, y); } O.closePath();
    O.strokeStyle = dark ? 'rgba(0,0,0,0.8)' : 'rgba(255,255,255,0.9)'; O.lineWidth = lw + 2.5; O.lineJoin = 'round'; O.stroke();
    O.strokeStyle = sel; O.lineWidth = lw; O.stroke();
  }
  if (o.regionNames) {
    const RL = L.regionLabel || {}, fs = 11.5, placed = [], top = new Float32Array(F.man.regions.length);
    for (let i = 0; i < n; i++) if (HT[i] > top[F.reg[i]]) top[F.reg[i]] = HT[i];
    O.font = `600 ${fs}px ${theme.fonts?.region || 'sans-serif'}`; O.textAlign = 'center'; O.textBaseline = 'middle';
    for (const reg of [...F.man.regions].sort((a, b) => b.n - a.n)) {
      const lab = reg.label; if (!lab) continue;
      const dx = (lab.anchor[0] - v.cx) * k, dy = (lab.anchor[1] - v.cy) * k, rx = dx * ct - dy * st, ry = dx * st + dy * ct;
      const X = W / 2 + rx, Y = H / 2 + ry * cp - top[reg.i] * hScale * sp - 16;
      const t = RL.upper ? reg.name.toUpperCase() : reg.name, tw = O.measureText(t).width + 14, th = fs + 8;
      // thinning: the flat map's precomputed zoom gates (a pure function of zoom, so names never pop while zooming);
      // without them, a greedy check against names already placed
      const b = [X - tw / 2, Y - th / 2, X + tw / 2, Y + th / 2]; if (b[0] < 4 || b[2] > W - 4 || b[1] < 30 || b[3] > H - 4) continue;
      let ga = 1;
      if (o.gate) { ga = o.gate('r', reg.i, w); if (ga < 0.02) continue; }
      else { if (placed.some(p => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) continue; placed.push(b); }
      O.globalAlpha = ga;
      O.fillStyle = dark ? 'rgba(3,8,12,0.88)' : 'rgba(255,255,255,0.94)'; O.beginPath(); O.roundRect(b[0], b[1], tw, th, dark ? 1 : th / 2); O.fill();
      if (dark) { O.fillStyle = pal.line; O.fillRect(b[0], b[1], 2, th); } else { O.strokeStyle = '#c9c2b5'; O.lineWidth = 0.6; O.stroke(); }
      O.fillStyle = pal.ink; O.fillText(t, X, Y + 0.5); O.globalAlpha = 1;
    }
  }
  tick('overlay', T0);
  return { vis, RX, RY, cxo, cyo, faces, cp, W, H, topY };
}

/** the cell under screen point (px, py) in the last extruded frame, or -1: front to back, top face then visible sides */
export function pickExtruded(fr, px, py) {
  if (!fr) return -1;
  const { vis, RX, RY, cxo, cyo, faces, cp, W, H, topY } = fr, rr = Math.hypot(cxo[0], cyo[0]) + 2;
  for (let q = vis.length - 1; q >= 0; q--) {
    const i = vis[q], h = topY(i), X = W / 2 + RX[i], Y = H / 2 + RY[i] * cp;
    if (Math.abs(px - X) > rr || py > Y + rr || py < Y - h - rr) continue;
    const top = []; for (let c = 0; c < 6; c++) top.push(X + cxo[c], Y + cyo[c] * cp - h);
    if (inPoly(px, py, top)) return i;
    for (const j of faces) { const a = j, b = (j + 1) % 6;
      if (inPoly(px, py, [X + cxo[a], Y + cyo[a] * cp - h, X + cxo[b], Y + cyo[b] * cp - h, X + cxo[b], Y + cyo[b] * cp, X + cxo[a], Y + cyo[a] * cp])) return i; }
  }
  return -1;
}
