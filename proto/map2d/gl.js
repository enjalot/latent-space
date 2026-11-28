/** gl: the WebGL2 drawing for the map2d viewer. Plain WebGL, no library.
 *  Camera: cx, cy (map units, unit square, y down), k (CSS px per map unit). Rectangles are made camera-relative in
 *  float64 on the CPU before they reach the GPU, so the deepest zoom (k of several million) does not jitter.
 *  Passes: tiles (one quad per tile, deepest first, depth-tested so a coarser tile never paints over a finer one),
 *  the overview (behind everything), picture squares (instanced, from atlas pages), outlines (lines). */

const TILE_VS = `#version 300 es
in vec2 a; uniform vec4 uRect; uniform vec2 uView; uniform float uDepth; uniform vec4 uUv; out vec2 vUv; out vec2 vSlot;
void main(){ vec2 p = mix(uRect.xy, uRect.zw, a); gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), uDepth, 1.);
  vUv = mix(uUv.xy, uUv.zw, a); vSlot = vUv; }`;
// mask texel per cell: r = arrival share, g = dominant collection, b = flags, a = occupied
const TILE_FS = `#version 300 es
precision highp float; precision highp int;
uniform sampler2D uTex, uMask; uniform int uMode; uniform uint uOn; uniform float uDim, uBright, uUseMask;
in vec2 vUv; in vec2 vSlot; out vec4 o;
void main(){
  vec4 c = texture(uTex, vUv); float lit = 1.;
  if (uUseMask > .5) {
    vec4 m = texture(uMask, vSlot); int coll = int(m.g * 255. + .5); int fl = int(m.b * 255. + .5);
    bool on = ((uOn >> uint(coll)) & 1u) == 1u;
    if (uMode == 1) lit = m.r > 0. ? mix(.7, 1., clamp(m.r * 2., 0., 1.)) : uDim;
    else if (uMode == 2) lit = (fl & 4) != 0 ? 1. : uDim;
    if (!on) lit = min(lit, uDim * .6);
  } else if (uMode != 0) lit = uDim;
  o = vec4(c.rgb * lit * uBright, c.a);
}`;
const IMG_VS = `#version 300 es
in vec2 a; in vec4 iRect; in vec4 iUv; in float iLit; uniform vec2 uView; uniform float uDepth; out vec2 vUv; out float vLit;
void main(){ vec2 p = mix(iRect.xy, iRect.zw, a); gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), uDepth, 1.);
  vUv = mix(iUv.xy, iUv.zw, a); vLit = iLit; }`;
const IMG_FS = `#version 300 es
precision highp float; uniform sampler2D uTex; uniform vec4 uSolid; in vec2 vUv; in float vLit; out vec4 o;
void main(){ if (uSolid.a > 0.) { o = vec4(uSolid.rgb, uSolid.a * vLit); return; } vec4 c = texture(uTex, vUv); o = vec4(c.rgb * vLit, 1.); }`;
const LINE_VS = `#version 300 es
in vec2 p; in float s; uniform vec3 uCam; uniform vec2 uView; uniform vec3 uAlpha; out float vA;
void main(){ vec2 q = (p - uCam.xy) * uCam.z; gl_Position = vec4(q.x / (uView.x * .5), -q.y / (uView.y * .5), 0., 1.);
  vA = s < .5 ? uAlpha.x : (s < 1.5 ? uAlpha.y : uAlpha.z); }`;
const LINE_FS = `#version 300 es
precision highp float; uniform vec3 uColor; in float vA; out vec4 o; void main(){ o = vec4(uColor, vA); }`;

function program(gl, vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const name = gl.getActiveUniform(p, i).name; u[name] = gl.getUniformLocation(p, name); }
  return { p, u };
}

export function createRenderer(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, premultipliedAlpha: false, powerPreference: 'high-performance' });
  if (!gl) throw new Error('This page needs WebGL2.');
  const tileP = program(gl, TILE_VS, TILE_FS), imgP = program(gl, IMG_VS, IMG_FS), lineP = program(gl, LINE_VS, LINE_FS);
  const quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
  // tile VAO
  const tileVao = gl.createVertexArray(); gl.bindVertexArray(tileVao);
  let loc = gl.getAttribLocation(tileP.p, 'a'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  // image VAO (instanced)
  const imgVao = gl.createVertexArray(); gl.bindVertexArray(imgVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, quad); loc = gl.getAttribLocation(imgP.p, 'a'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const inst = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, inst);
  for (const [name, size, off] of [['iRect', 4, 0], ['iUv', 4, 16], ['iLit', 1, 32]]) {
    loc = gl.getAttribLocation(imgP.p, name); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 36, off); gl.vertexAttribDivisor(loc, 1);
  }
  // line VAO
  const lineVao = gl.createVertexArray(); gl.bindVertexArray(lineVao);
  const lineBuf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf);
  loc = gl.getAttribLocation(lineP.p, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 12, 0);
  loc = gl.getAttribLocation(lineP.p, 's'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 1, gl.FLOAT, false, 12, 8);
  let lineCount = 0;
  const selBuf = gl.createBuffer(); const selVao = gl.createVertexArray(); gl.bindVertexArray(selVao); gl.bindBuffer(gl.ARRAY_BUFFER, selBuf);
  loc = gl.getAttribLocation(lineP.p, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 12, 0);
  loc = gl.getAttribLocation(lineP.p, 's'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 1, gl.FLOAT, false, 12, 8);
  gl.bindVertexArray(null);

  const maxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const blank = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, blank);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));

  let W = 1, H = 1, dpr = 1, cam = { cx: .5, cy: .5, k: 1 };
  const R = {
    gl, maxTex,
    resize(w, h, ratio) {
      W = w; H = h; dpr = ratio;
      canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio);
      canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
    },
    /** upload an ImageBitmap as a mipmapped texture */
    texture(bitmap, mip = true) {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (mip) gl.generateMipmap(gl.TEXTURE_2D);
      return t;
    },
    /** n×n cell mask (RGBA8, nearest) */
    mask(data, n) {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, n, n, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    },
    /** an empty atlas page for single pictures */
    atlasPage(size) {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, size, size);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    },
    putInPage(tex, bitmap, x, y) {
      gl.bindTexture(gl.TEXTURE_2D, tex); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
    },
    drop(t) { if (t) gl.deleteTexture(t); },
    /** cluster outlines: polygons [[x,y],...] with a state per polygon (0 base, 1 joined, 2 new) */
    setOutlines(polys) {
      const v = [];
      for (const { P, s } of polys) for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; v.push(a[0], a[1], s, b[0], b[1], s); }
      gl.bindBuffer(gl.ARRAY_BUFFER, lineBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW); lineCount = v.length / 3;
    },
    begin(c) {
      cam = c; gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clearColor(0.043, 0.043, 0.047, 1); gl.clearDepth(1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    },
    /** screen-relative rect (CSS px from the canvas centre) of a map rect */
    rel(x0, y0, x1, y1) { return [(x0 - cam.cx) * cam.k, (y0 - cam.cy) * cam.k, (x1 - cam.cx) * cam.k, (y1 - cam.cy) * cam.k]; },
    /** a textured quad over map rect r = [x0,y0,x1,y1]; uv = [u0,v0,u1,v1]; o = { depth, mask, mode, on, dim, bright, test } */
    quad(tex, r, uv, o) {
      gl.useProgram(tileP.p); gl.bindVertexArray(tileVao);
      if (o.test) { gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS); gl.depthMask(true); } else { gl.disable(gl.DEPTH_TEST); gl.depthMask(false); }
      gl.uniform4f(tileP.u.uRect, ...R.rel(...r)); gl.uniform2f(tileP.u.uView, W, H); gl.uniform1f(tileP.u.uDepth, o.depth ?? 0.5);
      gl.uniform4f(tileP.u.uUv, ...uv);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(tileP.u.uTex, 0);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, o.mask || blank); gl.uniform1i(tileP.u.uMask, 1);
      gl.uniform1f(tileP.u.uUseMask, o.mask ? 1 : 0); gl.uniform1i(tileP.u.uMode, o.mode | 0); gl.uniform1ui(tileP.u.uOn, o.on >>> 0);
      gl.uniform1f(tileP.u.uDim, o.dim ?? .25); gl.uniform1f(tileP.u.uBright, o.bright ?? 1);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    },
    /** instanced squares: data = Float32Array of [x0,y0,x1,y1 (CSS px from centre), u0,v0,u1,v1, lit] */
    images(tex, data, n, solid) {
      if (!n) return;
      gl.useProgram(imgP.p); gl.bindVertexArray(imgVao); gl.disable(gl.DEPTH_TEST); gl.depthMask(false);
      gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferData(gl.ARRAY_BUFFER, data.subarray(0, n * 9), gl.STREAM_DRAW);
      gl.uniform2f(imgP.u.uView, W, H); gl.uniform1f(imgP.u.uDepth, 0);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex || blank); gl.uniform1i(imgP.u.uTex, 0);
      gl.uniform4f(imgP.u.uSolid, ...(solid || [0, 0, 0, 0]));
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
    },
    outlines(alpha, color = [1, 1, 1]) {
      if (!lineCount) return;
      gl.useProgram(lineP.p); gl.bindVertexArray(lineVao); gl.disable(gl.DEPTH_TEST);
      gl.uniform3f(lineP.u.uCam, cam.cx, cam.cy, cam.k); gl.uniform2f(lineP.u.uView, W, H); gl.uniform3f(lineP.u.uAlpha, ...alpha); gl.uniform3f(lineP.u.uColor, ...color);
      gl.drawArrays(gl.LINES, 0, lineCount);
    },
    /** a rectangle outline in map units, drawn camera-relative (exact at any zoom) */
    rectLine(r, color, a) {
      const [x0, y0, x1, y1] = r, v = [], s = 0;
      // pass camera-relative coordinates with a camera at the origin and k = 1 to keep float precision
      const q = R.rel(x0, y0, x1, y1);
      v.push(q[0], q[1], s, q[2], q[1], s, q[2], q[1], s, q[2], q[3], s, q[2], q[3], s, q[0], q[3], s, q[0], q[3], s, q[0], q[1], s);
      gl.useProgram(lineP.p); gl.bindVertexArray(selVao); gl.disable(gl.DEPTH_TEST);
      gl.bindBuffer(gl.ARRAY_BUFFER, selBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STREAM_DRAW);
      gl.uniform3f(lineP.u.uCam, 0, 0, 1); gl.uniform2f(lineP.u.uView, W, H); gl.uniform3f(lineP.u.uAlpha, a, a, a); gl.uniform3f(lineP.u.uColor, ...color);
      gl.drawArrays(gl.LINES, 0, 8);
    },
  };
  return R;
}
