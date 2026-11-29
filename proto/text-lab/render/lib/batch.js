/** Instanced text batch: every glyph of every string in ONE draw call (plus one for backing plates).
 *
 *  A glyph instance is 12 bytes: Int16 x, y (1/128 em from the string's origin), glyph index, spare; Float32 string index.
 *  Everything a string shares lives once in a float texture (8 texels = 128 bytes per string):
 *    0  origin.xyz, size (world units per em)
 *    1  right.xyz, mode (0 fixed and hidden from behind, 1 faces the camera, 2 fixed and readable from both sides)
 *    2  up.xyz, opacity
 *    3  colour.rgb, weight shift (ems, + is bolder)
 *    4  plate box x0, y0, x1, y1 (ems; a backing plate is drawn when x1 > x0)
 *    5  plate colour.rgb, plate opacity
 *    6  halo colour.rgb, halo width (ems)
 *    7  fade start, fade end (distance from the camera; 0 = never; start > end means the string appears with distance
 *       instead: what an icon that stands in for far text wants), smallest and largest size on screen (pixels per em; 0 = free)
 *  The glyph's box and its place in the atlas come from the font's glyph table texture. Levels of detail are decided in
 *  the vertex shader from the string's distance and size on screen, so nothing is rewritten per frame; a glyph that is
 *  not drawn is moved outside the clip volume and costs no fragments.
 *
 *  const batch = createTextBatch(font, { glyphs: 20000, strings: 500 });
 *  const id = batch.add({ glyphs: layoutText(font, 'A title', {...}), origin, right, up, size, color, plate, halo, ... });
 *  batch.set(id, { opacity: .5 });  batch.commit();  scene.add(batch.object);
 *  each frame: batch.view(camera, viewportHeightInPixels)                                                            */
import * as THREE from 'three';
import { FIELD_GLSL, fieldUniforms } from './shader.js';
import { GLYPH_ROW } from './atlas.js';

export const STRING_ROW = 128, STRING_TEXELS = 8, UNIT = 128;

const HEAD = /* glsl */`
precision highp sampler2D;
uniform sampler2D uStrings, uGlyphs; uniform float uPxPerUnit, uMinPx, uFarScale; uniform vec2 uAtlasPx;
attribute float aString;
vec4 sRec(int s, int k) { return texelFetch(uStrings, ivec2((s - (s / ${STRING_ROW}) * ${STRING_ROW}) * ${STRING_TEXELS} + k, s / ${STRING_ROW}), 0); }
/** where a point e (ems, in the string's plane) lands in view space; also the string's size on screen and its fade */
vec4 sPlace(int s, vec2 e, out float pxPerEm, out float fade, out float facing) {
  vec4 t0 = sRec(s, 0), t1 = sRec(s, 1), t2 = sRec(s, 2), t7 = sRec(s, 7);
  vec4 o = modelViewMatrix * vec4(t0.xyz, 1.); float dist = max(length(o.xyz), 1e-4), scale = length(modelViewMatrix[0].xyz), size = t0.w * scale;
  float want = size * uPxPerUnit / dist;
  if (t7.z > 0.) want = max(want, t7.z); if (t7.w > 0.) want = min(want, t7.w);
  size = want * dist / uPxPerUnit; pxPerEm = want;
  vec3 r = t1.xyz, u = t2.xyz; facing = 1.;
  if (t1.w < .5 || t1.w > 1.5) { r = normalize(mat3(modelViewMatrix) * r); u = normalize(mat3(modelViewMatrix) * u); facing = dot(cross(r, u), -o.xyz) / dist; }
  fade = t2.w * smoothstep(uMinPx, uMinPx * 1.25, want);
  if (t7.y > 0.) { float dd = dist / scale / uFarScale; fade *= t7.x <= t7.y ? 1. - smoothstep(t7.x, t7.y, dd) : smoothstep(t7.y, t7.x, dd); }
  if (t1.w < .5) fade *= smoothstep(.02, .12, facing);
  return vec4(o.xyz + (r * e.x + u * e.y) * size, 1.);
}`;

export function createTextBatch(font, { glyphs: capG = 4096, strings: capS = 256, depthTest = true, polygonOffset = true } = {}) {
  let nG = 0, nS = 0;
  let aGlyph = new Int16Array(capG * 4), aString = new Float32Array(capG);
  let rows = Math.ceil(capS / STRING_ROW), sData = new Float32Array(rows * STRING_ROW * STRING_TEXELS * 4);
  const sTex = new THREE.DataTexture(sData, STRING_ROW * STRING_TEXELS, rows, THREE.RGBAFormat, THREE.FloatType); sTex.minFilter = sTex.magFilter = THREE.NearestFilter;
  const quad = new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]);
  const geo = new THREE.InstancedBufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(quad, 3)); geo.setIndex([0, 1, 2, 0, 2, 3]);
  const pgeo = new THREE.InstancedBufferGeometry(); pgeo.setAttribute('position', new THREE.BufferAttribute(quad, 3)); pgeo.setIndex([0, 1, 2, 0, 2, 3]);
  let plateIds = new Float32Array(capS), nP = 0;
  const bind = () => {
    geo.setAttribute('aGlyph', new THREE.InstancedBufferAttribute(aGlyph, 4)); geo.setAttribute('aString', new THREE.InstancedBufferAttribute(aString, 1));
    pgeo.setAttribute('aString', new THREE.InstancedBufferAttribute(plateIds, 1));
  };
  bind();
  const shared = { uStrings: { value: sTex }, uGlyphs: { value: font.table }, uPxPerUnit: { value: 800 }, uMinPx: { value: 0 }, uFarScale: { value: 1 }, uAtlasPx: { value: [font.w, font.h] } };
  const common = { transparent: true, depthWrite: false, depthTest, side: THREE.DoubleSide, polygonOffset, polygonOffsetFactor: -4, polygonOffsetUnits: -4 };
  const material = new THREE.ShaderMaterial({ ...common, uniforms: { ...fieldUniforms(font), ...shared, uSizePx: { value: font.size } },
    vertexShader: HEAD + /* glsl */`
      attribute vec4 aGlyph; uniform float uSizePx;
      varying vec2 vUv; varying vec4 vColor, vHalo; varying float vBias;
      void main() {
        int s = int(aString + .5), g = int(aGlyph.z + .5); ivec2 gb = ivec2((g - (g / ${GLYPH_ROW}) * ${GLYPH_ROW}) * 2, g / ${GLYPH_ROW});
        vec4 box = texelFetch(uGlyphs, gb, 0), at = texelFetch(uGlyphs, gb + ivec2(1, 0), 0), t3 = sRec(s, 3), t6 = sRec(s, 6);
        float px, fade, facing; vec4 mv = sPlace(s, aGlyph.xy / ${UNIT}. + mix(box.xy, box.zw, position.xy), px, fade, facing);
        vUv = vec2(mix(at.x, at.z, position.x), mix(at.w, at.y, position.y)) / uAtlasPx;
        vColor = vec4(t3.rgb, fade); vBias = t3.w * uSizePx; vHalo = vec4(t6.rgb, t6.w * uSizePx);
        gl_Position = fade < .004 ? vec4(0., 0., 2., 1.) : projectionMatrix * mv;
      }`,
    fragmentShader: FIELD_GLSL + /* glsl */`
      varying vec2 vUv; varying vec4 vColor, vHalo; varying float vBias;
      void main() {
        vec2 c = tlCoverage(vUv, vBias, vHalo.w); float halo = vHalo.w > 0. ? c.y : 0., a = max(c.x, halo * .92);
        if (a < .004) discard;
        gl_FragColor = vec4(mix(vHalo.rgb, vColor.rgb, halo > 0. ? c.x / max(a, 1e-4) : 1.), a * vColor.a);
        #include <colorspace_fragment>
      }` });
  const plateMaterial = new THREE.ShaderMaterial({ ...common, polygonOffsetFactor: -2, polygonOffsetUnits: -2, uniforms: { ...shared, uRadius: { value: 0.18 } },
    vertexShader: HEAD + /* glsl */`
      varying vec2 vP, vHalf; varying vec4 vColor; varying float vPx;
      void main() {
        int s = int(aString + .5); vec4 b = sRec(s, 4), c = sRec(s, 5);
        float px, fade, facing; vec4 mv = sPlace(s, mix(b.xy, b.zw, position.xy), px, fade, facing);
        vHalf = (b.zw - b.xy) * .5; vP = (position.xy - .5) * (b.zw - b.xy); vColor = vec4(c.rgb, c.a * fade); vPx = px;
        gl_Position = vColor.a < .004 ? vec4(0., 0., 2., 1.) : projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */`
      uniform float uRadius; varying vec2 vP, vHalf; varying vec4 vColor; varying float vPx;
      void main() {
        float r = min(uRadius, min(vHalf.x, vHalf.y)); vec2 q = abs(vP) - vHalf + r; float d = length(max(q, 0.)) + min(max(q.x, q.y), 0.) - r;
        float a = clamp(.5 - d / max(fwidth(d), 1e-5), 0., 1.); if (a < .004) discard;
        gl_FragColor = vec4(vColor.rgb, vColor.a * a);
        #include <colorspace_fragment>
      }` });
  const mesh = new THREE.Mesh(geo, material), plates = new THREE.Mesh(pgeo, plateMaterial);
  mesh.frustumCulled = plates.frustumCulled = false; plates.renderOrder = 10; mesh.renderOrder = 11;
  const object = new THREE.Group(); object.add(plates, mesh);
  const col = new THREE.Color(), rgb = c => { if (Array.isArray(c)) return c; col.set(c); return [col.r, col.g, col.b]; };

  function grow(needG, needS) {
    const g0 = capG, s0 = capS;
    if (needG > capG) { while (capG < needG) capG *= 2; const g = new Int16Array(capG * 4), s = new Float32Array(capG); g.set(aGlyph.subarray(0, nG * 4)); s.set(aString.subarray(0, nG)); aGlyph = g; aString = s; }
    if (needS > capS) { while (capS < needS) capS *= 2; rows = Math.ceil(capS / STRING_ROW); const d = new Float32Array(rows * STRING_ROW * STRING_TEXELS * 4); d.set(sData.subarray(0, nS * STRING_TEXELS * 4)); sData = d;
      sTex.dispose(); sTex.image = { data: sData, width: STRING_ROW * STRING_TEXELS, height: rows }; const p = new Float32Array(capS); p.set(plateIds.subarray(0, nP)); plateIds = p; }
    if (g0 !== capG || s0 !== capS) bind();
  }
  /** change fields of a string. Any of: origin, right, up, size, mode ('fixed' | 'billboard' | 'both'), opacity, color,
   *  weight, plate ([x0, y0, x1, y1] in ems or null), plateColor, plateOpacity, halo (ems), haloColor, fade ([start, end]), px ([min, max]) */
  function set(id, f) {
    const o = id * STRING_TEXELS * 4, d = sData;
    if (f.origin) d.set(f.origin, o); if (f.size !== undefined) d[o + 3] = f.size;
    if (f.right) d.set(f.right, o + 4); if (f.mode !== undefined) d[o + 7] = f.mode === 'billboard' ? 1 : f.mode === 'both' ? 2 : 0;
    if (f.up) d.set(f.up, o + 8); if (f.opacity !== undefined) d[o + 11] = f.opacity;
    if (f.color !== undefined) d.set(rgb(f.color), o + 12); if (f.weight !== undefined) d[o + 15] = f.weight;
    if (f.plate !== undefined) d.set(f.plate || [0, 0, 0, 0], o + 16);
    if (f.plateColor !== undefined) d.set(rgb(f.plateColor), o + 20); if (f.plateOpacity !== undefined) d[o + 23] = f.plateOpacity;
    if (f.haloColor !== undefined) d.set(rgb(f.haloColor), o + 24); if (f.halo !== undefined) d[o + 27] = f.halo;
    if (f.fade) { d[o + 28] = f.fade[0]; d[o + 29] = f.fade[1]; } if (f.px) { d[o + 30] = f.px[0]; d[o + 31] = f.px[1]; }
    dirtyS = true;
  }
  let dirtyS = true, dirtyG = true;
  /** @param s.glyphs { n, x, y, id } from layout.js (x, y in ems; id = index in the font's glyph table)  @returns the string's index */
  function add(s) {
    const g = s.glyphs, n = g ? g.n : 0; grow(nG + n, nS + 1);
    for (let k = 0; k < n; k++) { const q = (nG + k) * 4; aGlyph[q] = Math.round(g.x[k] * UNIT); aGlyph[q + 1] = Math.round(g.y[k] * UNIT); aGlyph[q + 2] = g.id[k]; aString[nG + k] = nS; }
    nG += n; const id = nS++;
    set(id, { origin: [0, 0, 0], right: [1, 0, 0], up: [0, 1, 0], size: 1, mode: 'fixed', opacity: 1, color: [1, 1, 1], weight: 0, plate: null, plateColor: [0, 0, 0], plateOpacity: 0.8, haloColor: [0, 0, 0], halo: 0, fade: [0, 0], px: [0, 0], ...s });
    if (s.plate) plateIds[nP++] = id;
    dirtyG = true; return id;
  }
  function commit() {
    if (dirtyG) { geo.instanceCount = nG; pgeo.instanceCount = nP; for (const k of ['aGlyph', 'aString']) { geo.attributes[k].needsUpdate = true; } pgeo.attributes.aString.needsUpdate = true; dirtyG = false; }
    if (dirtyS) { sTex.needsUpdate = true; dirtyS = false; }
    mesh.visible = nG > 0; plates.visible = nP > 0;
  }
  return {
    object, mesh, plates, material, plateMaterial, font, add, set, commit,
    clear() { nG = nS = nP = 0; dirtyG = dirtyS = true; },
    /** call before rendering: sizes on screen need the viewport height (pixels) and the camera's field of view */
    view(camera, heightPx) { shared.uPxPerUnit.value = camera.isPerspectiveCamera ? heightPx / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2)) : heightPx * camera.zoom / (camera.top - camera.bottom); },
    /** strings whose em is smaller than this many pixels on screen are not drawn (cap height is about 0.7 em) */
    set minPx(v) { shared.uMinPx.value = v; }, get minPx() { return shared.uMinPx.value; },
    set farScale(v) { shared.uFarScale.value = v; },
    get stats() { return { glyphs: nG, strings: nS, plates: nP, glyphBytes: nG * 12, stringBytes: nS * STRING_TEXELS * 16, drawCalls: (nG ? 1 : 0) + (nP ? 1 : 0) }; },
    dispose() { geo.dispose(); pgeo.dispose(); material.dispose(); plateMaterial.dispose(); sTex.dispose(); },
  };
}
