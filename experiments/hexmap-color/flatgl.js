/** flatgl: the flat map's cells on the GPU. One instanced quad per cell; the fragment shader cuts it into the pointy-top
 *  hexagon of the lattice (circumradius k px) and paints: the cell (its encoding colour) inside a rounded hexagon shrunk
 *  by half the gap, the gap colour between that and the lattice hexagon, and the density frame (Deep field's cyan edge,
 *  alpha by count) just inside the cell's edge. The cut at the lattice edge is hard and overlaps neighbours by half a
 *  pixel (no seams); the cell/gap edge is antialiased. Everything else (water, coast contours, borders, names, pills,
 *  glyphs, patterns) stays in the Canvas 2D layers above and below, which are redrawn only when the view settles.
 *
 *  Same rules as base/render.js (gap, inner radius, rounding, frame width and alpha), so the GPU and the 2D map match. */

const VS = `#version 300 es
in vec2 aQ; in vec2 iC; in vec4 iCol; in float iD;
uniform vec2 uCenter, uWH; uniform float uK;
out vec2 vP; out vec3 vCol; out float vD;
void main() {
  vec2 m = (iC - uCenter + aQ * 1.02) * uK;
  gl_Position = vec4(m.x / (uWH.x * 0.5), -m.y / (uWH.y * 0.5), 0.0, 1.0);
  vP = aQ * 1.02 * uK; vCol = iCol.rgb; vD = iD;
}`;
const FS = `#version 300 es
precision highp float;
in vec2 vP; in vec3 vCol; in float vD;
uniform float uK, uGap, uRad, uEdgeW, uEdgeA, uOverlap; uniform vec3 uGapC, uEdgeC;
out vec4 o;
// signed distance to a hexagon with flat sides at +-r on the x axis (pointy top), corners rounded by rad (iq's sdHexagon, axes swapped)
float sdHex(vec2 p, float r, float rad) {
  const vec3 k = vec3(-0.866025404, 0.5, 0.577350269);
  p = abs(p.yx); r -= rad;
  p -= 2.0 * min(dot(k.xy, p), 0.0) * k.xy;
  p -= vec2(clamp(p.x, -k.z * r, k.z * r), r);
  return length(p) * sign(p.y) - rad;
}
void main() {
  float ap = uK * 0.8660254;
  if (sdHex(vP, ap + uOverlap, 0.0) > 0.0) discard;
  float di = sdHex(vP, ap - uGap * 0.5, uRad);
  vec3 c = vCol;
  if (uEdgeW > 0.0) { float e = smoothstep(-uEdgeW - 0.5, -uEdgeW + 0.5, di); c = mix(c, uEdgeC, e * uEdgeA * (0.25 + 0.75 * vD)); }
  float t = uGap > 0.05 ? clamp(0.5 - di, 0.0, 1.0) : 1.0;
  o = vec4(mix(uGapC, c, t), 1.0);
}`;

export function makeFlatGL(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: true, premultipliedAlpha: true, alpha: true, stencil: true });      // the same attributes as extrude.js: one context serves both
  if (!gl) return null;
  const sh = (t, s) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x)); return x; };
  const p = gl.createProgram(); gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
  const attr = (name, size, type, norm, div, data, usage = gl.STATIC_DRAW) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); if (data) gl.bufferData(gl.ARRAY_BUFFER, data, usage); const l = gl.getAttribLocation(p, name); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, type, norm, 0, 0); gl.vertexAttribDivisor(l, div); return b; };
  attr('aQ', 2, gl.FLOAT, false, 0, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]));
  const S = { gl, p, vao, n: 0, keyGeo: '', keyCol: '',
    bC: attr('iC', 2, gl.FLOAT, false, 1, null), bCol: attr('iCol', 4, gl.UNSIGNED_BYTE, true, 1, null), bD: attr('iD', 1, gl.UNSIGNED_BYTE, true, 1, null) };
  S.u = Object.fromEntries(['uCenter', 'uWH', 'uK', 'uGap', 'uRad', 'uEdgeW', 'uEdgeA', 'uOverlap', 'uGapC', 'uEdgeC'].map(n => [n, gl.getUniformLocation(p, n)]));
  return S;
}

const hex3 = h => { h = h.replace('#', ''); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255); };

/** draw the cells of F at view v = { cx, cy, w, W, H, dpr }; o = { colourKey, colours (Uint8 n x 3, filled lazily by
 *  fill(arr) when colourKey changes), density (F.cw 0..1), gap (px), rad (px), gapColour, edge: { width, alpha, colour } } */
export function drawFlatGL(S, F, v, o) {
  const gl = S.gl, cv = gl.canvas, Wd = Math.round(v.W * v.dpr), Hd = Math.round(v.H * v.dpr);
  if (cv.width !== Wd || cv.height !== Hd) { cv.width = Wd; cv.height = Hd; }
  gl.bindVertexArray(S.vao);
  if (S.keyGeo !== F.version) {
    const C = new Float32Array(F.n * 2), D = new Uint8Array(F.n);
    for (let i = 0; i < F.n; i++) { C[i * 2] = F.x[i]; C[i * 2 + 1] = F.y[i]; D[i] = Math.round(255 * Math.max(0, Math.min(1, F.cwMap[i]))); }
    gl.bindBuffer(gl.ARRAY_BUFFER, S.bC); gl.bufferData(gl.ARRAY_BUFFER, C, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, S.bD); gl.bufferData(gl.ARRAY_BUFFER, D, gl.STATIC_DRAW);
    S.n = F.n; S.keyGeo = F.version; S.col = new Uint8Array(F.n * 4).fill(255); S.keyCol = '';
  }
  if (S.keyCol !== o.colourKey) {
    o.fill(S.col);
    gl.bindBuffer(gl.ARRAY_BUFFER, S.bCol); gl.bufferData(gl.ARRAY_BUFFER, S.col, gl.DYNAMIC_DRAW); S.keyCol = o.colourKey;
  }
  gl.viewport(0, 0, Wd, Hd); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
  gl.useProgram(S.p); const U = S.u, k = v.w / Math.sqrt(3);
  gl.uniform2f(U.uCenter, v.cx, v.cy); gl.uniform2f(U.uWH, v.W, v.H); gl.uniform1f(U.uK, k);
  gl.uniform1f(U.uGap, Math.max(0, o.gap)); gl.uniform1f(U.uRad, Math.max(0, Math.min(o.rad || 0, k * 0.4)));
  gl.uniform1f(U.uOverlap, o.gap < 0.6 ? 0.45 : 0.3);
  gl.uniform3fv(U.uGapC, hex3(o.gapColour)); gl.uniform3fv(U.uEdgeC, hex3(o.edge?.colour || '#000000'));
  gl.uniform1f(U.uEdgeW, o.edge?.width || 0); gl.uniform1f(U.uEdgeA, o.edge?.alpha || 0);
  gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, S.n);
}
