/** gl: WebGL2 drawing for the hexmap page. Plain WebGL, no library.
 *  Camera: cx, cy in map units (hexagon circumradius 1, y down), k = CSS px per map unit. Instance positions are
 *  float32 relative to an origin O near the map centre; the camera is sent relative to O.
 *  Passes: water (procedural, anchored to the map) · land (family country cells, one flat colour) · cells (all ~317K
 *  in one instanced draw, or per-cluster runs when few are in view: flat colour far, thumbnail from an atlas sheet near,
 *  a ring between cells whose brightness can carry count or packing) · borders (screen-width quads per hexagon edge)
 *  · pictures inside opened cells (instanced squares from 2D atlas pages, CSS px relative to the canvas centre). */

const HEX_VS = `#version 300 es
in vec2 a; in vec2 iPos; in vec4 iCol; in uvec4 iInfo; in ivec2 iQR; in ivec2 iLayer; in vec3 iLodC; in ivec2 iLodS; in float iFac;
uniform vec3 uCam; uniform vec2 uView; uniform float uMinPx;
out vec2 vL; out vec2 vW; flat out vec4 vCol; flat out uvec4 vInfo; flat out ivec4 vSheet; flat out vec3 vLodC; flat out ivec2 vLodS; flat out ivec2 vQR; flat out float vFac;
void main(){
  vec2 c = (iPos - uCam.xy) * uCam.z; vec2 h = a * vec2(0.8660254, 1.0) * (1. + 1.5 / max(uCam.z, 1e-3));   // quad a little larger than the hexagon: room for the seam overlap below
  float grow = max(1., uMinPx / (2. * uCam.z));        // far: never smaller than uMinPx on screen, so continents stay solid
  vec2 p = c + h * uCam.z * grow;
  gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.);
  vFac = iFac; vL = h; vW = iPos + h; vLodC = iLodC; vLodS = iLodS; vQR = iQR; vCol = iCol; vInfo = iInfo;
  vSheet = ivec4(iLayer, iQR.x - 16 * (iQR.x >= 0 ? iQR.x / 16 : (iQR.x - 15) / 16), iQR.y - 16 * (iQR.y >= 0 ? iQR.y / 16 : (iQR.y - 15) / 16));
}`;
const HEX_FS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DArray;
uniform sampler2DArray uT32, uT96, uTL; uniform int uMode, uDensity, uThumb, uLand, uFacet; uniform uint uOn; uniform float uDim, uInset, uK, uLodScale, uAlpha, uCountLit; uniform vec2 uFacRamp;
uniform vec3 uLandCol, uGlow; uniform ivec3 uSel; uniform ivec2 uOpen[48]; uniform int uNOpen;
in vec2 vL; in vec2 vW; flat in vec4 vCol; flat in uvec4 vInfo; flat in ivec4 vSheet; flat in vec3 vLodC; flat in ivec2 vLodS; flat in ivec2 vQR; flat in float vFac; out vec4 o;
float hexd(vec2 p){ p = abs(p); return max(p.x, p.x * .5 + p.y * .8660254) / .8660254; }
void main(){
  // each hexagon reaches ~0.75 px past its edge: neighbours overlap instead of leaving pixels where none covers the
  // pixel centre (the dotted lines along rows of hexagon tips at some zooms)
  float d = hexd(vL); if (d > 1. + .75 / max(uK, 1e-3)) discard;
  if (uLand == 1) { o = vec4(uLandCol, uAlpha); return; }
  uint fl = vInfo.x, coll = vInfo.y; float lit = 1.;
  float cw = float(vInfo.w) / 255.;                        // count, log scale
  float cl = mix(1., mix(.42, 1., cw), uCountLit);
  // lit or dimmed is decided per cell from its own arrival share / flags, never from a preview picture; a cell with only a
  // few joined arrivals is partly lit (ramp over 2%..20% of its pictures), so a scattering of arrivals does not read as a new region
  // holding any arrivals lights a cell part way; the share brightens it to full (same rule in the far view)
  if (uMode == 1) lit = max(mix(uDim, 1., smoothstep(.02, .2, vCol.a)), (fl & 1u) != 0u ? mix(uDim, 1., .55) : 0.);
  // a facet filter (a year range): the share of the cell's pictures in range, on the same ramp; any picture in range
  // lights it part way, none leaves it dimmed. With the additions lit too, the two selections multiply.
  // uFacRamp: the share at which a cell is fully lit and the floor for any share at all (.2 and .35 unless the page says otherwise)
  if (uFacet == 1) { float sf = vFac > 0. ? max(uFacRamp.y, smoothstep(.02, uFacRamp.x, vFac)) : 0.; lit = mix(uDim, 1., (lit - uDim) / (1. - uDim) * sf); }
  if (((uOn >> coll) & 1u) == 0u) lit = min(lit, uDim * .6);
  vec3 ring = uLandCol;
  if (uDensity == 1) ring = mix(uLandCol, uGlow, pow(float(vInfo.w) / 255., 1.6) * .8);
  else if (uDensity == 2) ring = mix(uLandCol, uGlow, pow(float(vInfo.z) / 255., 2.) * .7);
  if (uSel.z == 1) { /* selection drawn by the overlay */ }
  if (uDensity == 1) ring = mix(uLandCol * .55, ring, smoothstep(0., .25, cw));     // near-empty cells: a dark rim
  if (uInset < .999 && d > uInset) { o = vec4(ring * mix(.55, 1., lit), uAlpha); return; }      // no ring: the overlap past the edge is the cell itself
  vec3 col = vCol.rgb;
  for (int i = 0; i < 48; i++) { if (i >= uNOpen) break; if (uOpen[i] == vQR) { o = vec4(uLandCol * .7, uAlpha); return; } }   // opened: its pictures are drawn on top
  if (uThumb == 3) {          // continent preview: the group's picture, spread over all of the group's cells
    if (vLodS.x >= 0) {
      vec2 uv = clamp((vW - vLodC.xy) / vLodC.z * .5 + .5, vec2(.004), vec2(.996));   // the picture covers the group's own cells
      vec2 sc = (vec2(float(vLodS.y % 16), float((vLodS.y / 16) % 16)) + uv) / 16.;
      vec4 t = texture(uTL, vec3(sc, float(vLodS.x))); if (t.a > .5) col = t.rgb;
    }
  } else if (uThumb > 0) {
    vec2 uv = clamp(vL / uInset * .5 + .5, vec2(.02), vec2(.98));
    vec2 sc = (vec2(vSheet.zw) + uv) / 16.;
    if (uThumb == 2 && vSheet.y >= 0) col = texture(uT96, vec3(sc, float(vSheet.y))).rgb;
    else if (vSheet.x >= 0) col = texture(uT32, vec3(sc, float(vSheet.x))).rgb;
    else if (vSheet.y >= 0) col = texture(uT96, vec3(sc, float(vSheet.y))).rgb;
  }
  // dimming after the picture is sampled, the same at every level: a dimmed cell becomes a dark grey of its own picture,
  // capped, so a bright picture cannot read as lit
  if (uMode != 0 || uFacet != 0 || lit < 1.) {
    float sel = clamp((lit - uDim) / (1. - uDim), 0., 1.), g = dot(col, vec3(.3, .59, .11));
    col = mix(vec3(min(g, .8)) * uDim * 1.25, col, sel);
  }
  o = vec4(col * cl, uAlpha);
}`;
const LINE_VS = `#version 300 es
in vec2 a; in vec4 iSeg; uniform vec3 uCam; uniform vec2 uView; uniform float uW; out float vX;
void main(){
  vec2 p0 = (iSeg.xy - uCam.xy) * uCam.z, p1 = (iSeg.zw - uCam.xy) * uCam.z;
  vec2 d = p1 - p0; float L = max(length(d), 1e-4); d /= L; vec2 nr = vec2(-d.y, d.x);
  float hw = uW * .5 + .75;
  vec2 p = mix(p0, p1, a.x) + d * (a.x * 2. - 1.) * uW * .5 + nr * a.y * hw;
  gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.); vX = a.y * hw;
}`;
const LINE_FS = `#version 300 es
precision highp float; uniform vec4 uColor; uniform float uW; in float vX; out vec4 o;
void main(){ float e = clamp(uW * .5 + .5 - abs(vX), 0., 1.); o = vec4(uColor.rgb, uColor.a * e); }`;
const WATER_VS = `#version 300 es
in vec2 a; out vec2 vS; void main(){ vS = a; gl_Position = vec4(a, 0., 1.); }`;
const WATER_FS = `#version 300 es
precision highp float; uniform vec3 uCam; uniform vec2 uView; uniform vec2 uO; uniform vec3 uCol; in vec2 vS; out vec4 o;
float h(vec2 p){ p = fract(p * .3183099 + .1); p *= 17.; return fract(p.x * p.y * (p.x + p.y)); }   // no sin(): it bands at large inputs
float n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(h(i), h(i + vec2(1, 0)), f.x), mix(h(i + vec2(0, 1)), h(i + vec2(1, 1)), f.x), f.y); }
void main(){
  vec2 w = uCam.xy + uO + vec2(vS.x * uView.x * .5, -vS.y * uView.y * .5) / uCam.z;   // map point under this pixel
  float t = n(w * .045) * .6 + n(w * .19) * .3 + n(w * .8) * .1;
  o = vec4(uCol * (0.9 + 0.22 * t), 1.);
}`;
const IMG_VS = `#version 300 es
in vec2 a; in vec4 iRect; in vec4 iUv; in float iLit; uniform vec2 uView; out vec2 vUv; out float vLit;
void main(){ vec2 p = mix(iRect.xy, iRect.zw, a); gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.);
  vUv = mix(iUv.xy, iUv.zw, a); vLit = iLit; }`;
const IMG_FS = `#version 300 es
precision highp float; uniform sampler2D uTex; uniform vec4 uSolid; in vec2 vUv; in float vLit; out vec4 o;
void main(){ if (uSolid.a > 0.) { o = vec4(uSolid.rgb, uSolid.a * vLit); return; } o = vec4(texture(uTex, vUv).rgb * vLit, 1.); }`;


// far view: a tile of the baked flat-colour pyramid and its additions twin (R share, G flags, B collection, A log count),
// lit and dimmed with the same rule as the cells so the crossover does not show
const FAR_VS = `#version 300 es
in vec2 a; uniform vec4 uRect; uniform vec2 uView; out vec2 vUv;
void main(){ vec2 p = mix(uRect.xy, uRect.zw, a); gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.); vUv = a; }`;
const FAR_FS = `#version 300 es
precision highp float; precision highp int;
uniform sampler2D uTex, uAdd, uFlag, uShare; uniform int uMode, uHasAdd, uAddFmt, uFacet; uniform uint uOn; uniform float uDim, uCountLit, uAlpha; uniform vec4 uTileMap, uShareBox; uniform vec2 uFacRamp; in vec2 vUv; out vec4 o;
void main(){
  // the colour tile is uploaded premultiplied, so filtering never mixes in the black of the water; the coast is the
  // alpha = 0.5 line, antialiased over one device pixel: the same edge at every level and every magnification, so a
  // level change or a zoom never widens, narrows or brightens a coast (the halo that flickered)
  vec4 c = texture(uTex, vUv);
  float cov = clamp((c.a - .5) / max(fwidth(c.a), 1e-3) + .5, 0., 1.); if (cov <= 0.) discard;
  c.rgb /= max(c.a, 1e-3);
  vec4 m = uHasAdd == 1 ? texelFetch(uAdd, ivec2(vUv * vec2(textureSize(uAdd, 0))), 0) : vec4(0., 0., 0., 1.);
  uint fl = uint(m.g * 255. + .5), coll = uint(m.b * 255. + .5); float lit = 1.;
  float hasCount = 1.;
  if (uAddFmt == 1) { fl = (m.g > .5 ? 2u : 0u) | (m.b > .5 ? 1u : 0u); coll = 0u; hasCount = 0.; }   // baked-1: G new cluster, B holds arrivals, A land
  if (uAddFmt == 3) {     // baked-3 far-meta3 at half resolution: collection id nearest (land texels only), count and share
    ivec2 ts = textureSize(uAdd, 0); vec2 p = vUv * vec2(ts) - .5; ivec2 i0 = ivec2(floor(p)); vec2 fr = p - vec2(i0);
    float wsum = 0., g = 0., b = 0., best = -1.; uint cid = 0u;
    for (int k = 0; k < 4; k++) {        // bilinear over land texels only, so coasts do not fade into the water's zeros
      ivec2 o = ivec2(k & 1, k >> 1); vec4 t = texelFetch(uAdd, clamp(i0 + o, ivec2(0), ts - 1), 0);
      float wb = (o.x == 1 ? fr.x : 1. - fr.x) * (o.y == 1 ? fr.y : 1. - fr.y), land = step(.1, t.a);
      g += t.g * wb * land; b += t.b * wb * land; wsum += wb * land;
      if (land > 0. && wb > best) { best = wb; cid = uint(t.r * 255. + .5); }
    }
    vec4 f2 = texelFetch(uFlag, ivec2(vUv * vec2(textureSize(uFlag, 0))), 0);
    coll = cid; fl = (f2.g > .5 ? 2u : 0u) | (f2.b > .5 ? 1u : 0u); m = wsum > 0. ? vec4(b / wsum, 0., 0., g / wsum) : vec4(0.);
  }
  if (uAddFmt == 2) {     // baked-2 far-meta: R collection, G log count, B arrival share; flags from far-add (G new cluster)
    vec4 f2 = texelFetch(uFlag, ivec2(vUv * vec2(textureSize(uFlag, 0))), 0);
    coll = uint(m.r * 255. + .5); fl = (f2.g > .5 ? 2u : 0u) | (f2.b > .5 ? 1u : 0u); m = vec4(m.b, 0., 0., m.g);
  }
  if (uMode == 1) lit = max(mix(uDim, 1., smoothstep(.02, .2, m.r)), (fl & 1u) != 0u ? mix(uDim, 1., .55) : 0.);
  if (((uOn >> coll) & 1u) == 0u) lit = min(lit, uDim * .6);
  // a facet filter far out (maps too large to draw every cell): the share picture made by facet-worker.js over the land
  // (R share x weight, G weight; linear filtering gives the count-weighted mean), on the same ramp as the cells
  if (uFacet == 1) {
    vec2 su = (mix(uTileMap.xy, uTileMap.zw, vUv) - uShareBox.xy) * uShareBox.zw; vec2 t = texture(uShare, su).rg;
    float sh = (t.g > .02 && su.x >= 0. && su.y >= 0. && su.x <= 1. && su.y <= 1.) ? t.r / t.g : 0.;
    float sf = sh > .002 ? max(uFacRamp.y, smoothstep(.02, uFacRamp.x, sh)) : 0.; lit = mix(uDim, 1., (lit - uDim) / (1. - uDim) * sf);
  }
  vec3 col = c.rgb;
  if (uMode != 0 || lit < 1.) { float sel = clamp((lit - uDim) / (1. - uDim), 0., 1.), g = dot(col, vec3(.3, .59, .11)); col = mix(vec3(min(g, .8)) * uDim * 1.25, col, sel); }
  float cl = mix(1., mix(.42, 1., m.a), uCountLit * float(uHasAdd) * hasCount);
  o = vec4(col * cl, uAlpha * cov);
}`;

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
  return { p, u, a: name => gl.getAttribLocation(p, name) };
}

export function createRenderer(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance' });
  if (!gl) throw new Error('This page needs WebGL2.');
  const farP = program(gl, FAR_VS, FAR_FS);
  const hexP = program(gl, HEX_VS, HEX_FS), lineP = program(gl, LINE_VS, LINE_FS), waterP = program(gl, WATER_VS, WATER_FS), imgP = program(gl, IMG_VS, IMG_FS);
  const quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const lineQuad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, lineQuad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 1, -1, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const unit = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, unit); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const waterVao = gl.createVertexArray(); gl.bindVertexArray(waterVao); gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.enableVertexAttribArray(waterP.a('a')); gl.vertexAttribPointer(waterP.a('a'), 2, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(null);

  let W = 1, H = 1, cam = { cx: 0, cy: 0, k: 1 }, O = [0, 0];
  const R = { gl };
  R.resize = (w, h, ratio) => { W = w; H = h; canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); canvas.style.width = w + 'px'; canvas.style.height = h + 'px'; };
  R.setOrigin = o => { O = o; };

  // ---- instance sets for hexagons ---------------------------------------------------------------------------
  /** cells: { pos Float32Array(2n), col Uint8Array(4n), info Uint8Array(4n), qr Int16Array(2n), layer Int16Array(2n) } */
  R.hexSet = (d, n) => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.enableVertexAttribArray(hexP.a('a')); gl.vertexAttribPointer(hexP.a('a'), 2, gl.FLOAT, false, 0, 0);
    const bufs = {};
    const attr = (name, data, size, type, int, norm = false) => {
      const loc = hexP.a(name); if (loc < 0) return;
      const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, name === 'iLayer' || name === 'iLodS' || name === 'iFac' ? gl.DYNAMIC_DRAW : gl.STATIC_DRAW);
      gl.enableVertexAttribArray(loc);
      if (int) gl.vertexAttribIPointer(loc, size, type, 0, 0); else gl.vertexAttribPointer(loc, size, type, norm, 0, 0);
      gl.vertexAttribDivisor(loc, 1); bufs[name] = { b, loc, size, type, int, norm, bytes: data.BYTES_PER_ELEMENT * size };
    };
    attr('iPos', d.pos, 2, gl.FLOAT, false);
    attr('iCol', d.col || new Uint8Array(n * 4), 4, gl.UNSIGNED_BYTE, false, true);
    attr('iInfo', d.info || new Uint8Array(n * 4), 4, gl.UNSIGNED_BYTE, true);
    attr('iQR', d.qr || new Int16Array(n * 2), 2, gl.SHORT, true);
    attr('iLayer', d.layer || new Int16Array(n * 2).fill(-1), 2, gl.SHORT, true);
    attr('iLodC', new Float32Array(n * 3).fill(1), 3, gl.FLOAT, false);
    attr('iLodS', new Int16Array(n * 2).fill(-1), 2, gl.SHORT, true);
    attr('iFac', d.fac || new Float32Array(n).fill(1), 1, gl.FLOAT, false);      // share of the cell's pictures in the facet range
    gl.bindVertexArray(null);
    return { vao, n, bufs };
  };
  /** a level's own buffers for iLodC / iLodS (bound per draw) */
  R.lodBuffers = (centres, slots) => {
    const c = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, c); gl.bufferData(gl.ARRAY_BUFFER, centres, gl.STATIC_DRAW);
    const s = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, s); gl.bufferData(gl.ARRAY_BUFFER, slots, gl.DYNAMIC_DRAW);
    return { c, s };
  };
  R.updateLod = (lb, slots) => { gl.bindBuffer(gl.ARRAY_BUFFER, lb.s); gl.bufferSubData(gl.ARRAY_BUFFER, 0, slots); };
  R.updateFacet = (set, fac) => { const b = set.bufs.iFac; if (!b) return; gl.bindBuffer(gl.ARRAY_BUFFER, b.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, fac); };
  R.updateLayers = (set, layer) => { gl.bindBuffer(gl.ARRAY_BUFFER, set.bufs.iLayer.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, layer); };
  /** rebind instance attributes to start at instance `first` (WebGL2 has no base instance) */
  const rebase = (set, first, lod) => {
    for (const [name, b] of Object.entries(set.bufs)) {
      gl.bindBuffer(gl.ARRAY_BUFFER, lod && name === 'iLodC' ? lod.c : lod && name === 'iLodS' ? lod.s : b.b);
      if (b.int) gl.vertexAttribIPointer(b.loc, b.size, b.type, 0, first * b.bytes); else gl.vertexAttribPointer(b.loc, b.size, b.type, b.norm, 0, first * b.bytes);
    }
  };
  // sheet arrays
  R.sheetArray = (px, layers) => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.RGBA8, 16 * px, 16 * px, layers);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  R.putSheet = (t, layer, bitmap) => {
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, t); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, layer, bitmap.width, bitmap.height, 1, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
  };
  const emptyArr = R.sheetArray(1, 1);
  // line sets
  R.lineSet = segs => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, lineQuad); gl.enableVertexAttribArray(lineP.a('a')); gl.vertexAttribPointer(lineP.a('a'), 2, gl.FLOAT, false, 0, 0);
    const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, segs, gl.STATIC_DRAW);
    const loc = lineP.a('iSeg'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(loc, 1);
    gl.bindVertexArray(null); return { vao, b, loc, n: segs.length / 4 };
  };
  // pictures
  const imgVao = gl.createVertexArray(); gl.bindVertexArray(imgVao);
  gl.bindBuffer(gl.ARRAY_BUFFER, unit); gl.enableVertexAttribArray(imgP.a('a')); gl.vertexAttribPointer(imgP.a('a'), 2, gl.FLOAT, false, 0, 0);
  const inst = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, inst);
  for (const [name, size, off] of [['iRect', 4, 0], ['iUv', 4, 16], ['iLit', 1, 32]]) { const l = imgP.a(name); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, gl.FLOAT, false, 36, off); gl.vertexAttribDivisor(l, 1); }
  gl.bindVertexArray(null);
  R.atlasPage = size => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, size, size);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); return t;
  };
  R.putInPage = (t, bm, x, y) => { gl.bindTexture(gl.TEXTURE_2D, t); gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, gl.RGBA, gl.UNSIGNED_BYTE, bm); };

  // ---- drawing ----------------------------------------------------------------------------------------------
  R.begin = c => {
    cam = c; gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
    gl.useProgram(waterP.p); gl.bindVertexArray(waterVao);
    gl.uniform3f(waterP.u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(waterP.u.uView, W, H); gl.uniform2f(waterP.u.uO, O[0], O[1]);
    gl.uniform3f(waterP.u.uCol, 0.075, 0.105, 0.13);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  R.rel = (x0, y0, x1, y1) => [(x0 - cam.cx) * cam.k, (y0 - cam.cy) * cam.k, (x1 - cam.cx) * cam.k, (y1 - cam.cy) * cam.k];
  /** draw a hex set; runs = null (all) or [[first, count], ...]; o = { land, mode, on, dim, density, inset, thumb, t32, t96, landCol, glow } */
  R.hexes = (set, runs, o) => {
    gl.useProgram(hexP.p); gl.bindVertexArray(set.vao);
    if ((o.alpha ?? 1) < 1) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); } else gl.disable(gl.BLEND);
    const u = hexP.u;
    gl.uniform3f(u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(u.uView, W, H);
    gl.uniform1i(u.uLand, o.land ? 1 : 0); gl.uniform1i(u.uMode, o.mode | 0); gl.uniform1i(u.uFacet, o.facet ? 1 : 0); gl.uniform2f(u.uFacRamp, o.facRamp?.[0] ?? .2, o.facRamp?.[1] ?? .35); gl.uniform1ui(u.uOn, (o.on ?? 0xFFFFFFFF) >>> 0);
    gl.uniform1f(u.uDim, o.dim ?? .25); gl.uniform1i(u.uDensity, o.density | 0); gl.uniform1f(u.uInset, o.inset ?? 1); gl.uniform1i(u.uThumb, o.thumb | 0);
    gl.uniform3f(u.uLandCol, ...(o.landCol || [0.16, 0.17, 0.165])); gl.uniform3f(u.uGlow, ...(o.glow || [0.98, 0.86, 0.6]));
    const op = o.open || []; gl.uniform1i(u.uNOpen, Math.min(48, op.length / 2)); if (op.length) gl.uniform2iv(u['uOpen[0]'], new Int32Array(op.slice(0, 96).concat(Array(Math.max(0, 96 - op.length)).fill(-32768))));
    gl.uniform3i(u.uSel, 0, 0, 0); gl.uniform1f(u.uK, cam.k); gl.uniform1f(u.uLodScale, o.lodScale || 1); gl.uniform1f(u.uCountLit, o.countLit || 0); gl.uniform1f(u.uMinPx, o.minPx || 0); gl.uniform1f(u.uAlpha, o.alpha ?? 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.tl || emptyArr); gl.uniform1i(u.uTL, 2);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.t32 || emptyArr); gl.uniform1i(u.uT32, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.t96 || emptyArr); gl.uniform1i(u.uT96, 1);
    if (!runs) { rebase(set, 0, o.lod); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n); }
    else for (const [first, n] of runs) { rebase(set, first, o.lod); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n); }
    if (o.lod || runs) rebase(set, 0);
  };
  R.lines = (set, runs, width, color) => {
    if (!set.n || color[3] <= 0.01) return;
    gl.useProgram(lineP.p); gl.bindVertexArray(set.vao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniform3f(lineP.u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(lineP.u.uView, W, H); gl.uniform1f(lineP.u.uW, width); gl.uniform4f(lineP.u.uColor, ...color);
    gl.bindBuffer(gl.ARRAY_BUFFER, set.b);
    if (!runs) { gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n); return; }
    for (const [first, n] of runs) { if (!n) continue; gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, first * 16); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n); }
    gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, 0);
  };
  R.images = (tex, data, n, solid) => {
    if (!n) return;
    gl.useProgram(imgP.p); gl.bindVertexArray(imgVao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferData(gl.ARRAY_BUFFER, data.subarray(0, n * 9), gl.STREAM_DRAW);
    gl.uniform2f(imgP.u.uView, W, H); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(imgP.u.uTex, 0);
    gl.uniform4f(imgP.u.uSolid, ...(solid || [0, 0, 0, 0]));
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n);
  };

  // far tiles
  const farVao = gl.createVertexArray(); gl.bindVertexArray(farVao); gl.bindBuffer(gl.ARRAY_BUFFER, unit);
  gl.enableVertexAttribArray(farP.a('a')); gl.vertexAttribPointer(farP.a('a'), 2, gl.FLOAT, false, 0, 0); gl.bindVertexArray(null);
  R.tileTex = (bm, nearest) => {
    // colour tiles premultiplied (linear filtering and mipmaps then keep coasts clean); data tiles exact, nearest
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, !nearest);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bm); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    const f = nearest ? gl.NEAREST : gl.LINEAR;
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, nearest ? gl.NEAREST : gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, f);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (!nearest) gl.generateMipmap(gl.TEXTURE_2D);
    return t;
  };
  R.dropTex = t => t && gl.deleteTexture(t);
  /** the far view's facet share picture: RG8 (share x weight, weight), linear */
  R.shareTex = (data, size) => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG8, size, size, 0, gl.RG, gl.UNSIGNED_BYTE, data); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  /** a far tile over map rect r = [x0, y0, x1, y1] (absolute map units; made camera-relative here in doubles) */
  R.farTile = (tex, add, r, o, flag) => {
    gl.useProgram(farP.p); gl.bindVertexArray(farVao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const u = farP.u; gl.uniform4f(u.uRect, ...R.rel(...r)); gl.uniform2f(u.uView, W, H);
    gl.uniform1i(u.uMode, o.mode | 0); gl.uniform1ui(u.uOn, (o.on ?? 0xFFFFFFFF) >>> 0); gl.uniform1f(u.uDim, o.dim ?? .25);
    gl.uniform1f(u.uCountLit, o.countLit || 0); gl.uniform1f(u.uAlpha, o.alpha ?? 1); gl.uniform1i(u.uHasAdd, add ? 1 : 0); gl.uniform1i(u.uAddFmt, o.addFormat | 0);
    const sh = o.share; gl.uniform1i(u.uFacet, sh ? 1 : 0); gl.uniform2f(u.uFacRamp, o.facRamp?.[0] ?? .2, o.facRamp?.[1] ?? .35); gl.uniform1i(u.uShare, sh ? 3 : 0);
    if (sh) { gl.uniform4f(u.uTileMap, r[0], r[1], r[2], r[3]); gl.uniform4f(u.uShareBox, sh.box[0], sh.box[1], 1 / (sh.box[2] - sh.box[0]), 1 / (sh.box[3] - sh.box[1])); gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, sh.tex); }
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(u.uTex, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, add || tex); gl.uniform1i(u.uAdd, 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, flag || add || tex); gl.uniform1i(u.uFlag, 2);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  R.dropSet = set => { if (!set) return; for (const b of Object.values(set.bufs || {})) gl.deleteBuffer(b.b); gl.deleteVertexArray(set.vao); };
  R.dropLines = set => { if (!set) return; gl.deleteBuffer(set.b); gl.deleteVertexArray(set.vao); };
  R.dropLod = lb => { if (!lb) return; gl.deleteBuffer(lb.c); gl.deleteBuffer(lb.s); };
  R.maxLayers = gl.getParameter(gl.MAX_ARRAY_TEXTURE_LAYERS);
  R.maxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  return R;
}
