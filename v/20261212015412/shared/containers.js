/** containers: instanced cube / cluster-shape renderers over one shared mosaic atlas, with CPU picking.
 *
 *  One geometry family: a box whose vertices are blended toward the unit sphere by `roundness`
 *  (0 cube, ~0.45 rounded cube, 1 sphere; 'blob' adds low-poly noise). Face uv always comes from the box,
 *  so cube mosaics and cubemap-style sphere mosaics share atlases and shader.
 *
 *  Looks (fragment variants of one ShaderMaterial; one draw call per createContainers):
 *    'mosaic'    opaque thumbnails; mips take it from sharp images to average colour, then to flat tint
 *    'triplanar' the block projected along three axes (cluster shapes without face seams)
 *    'interior'  interior mapping: fake depth inside the box from the same atlas (back walls + floating sprites)
 *    'membrane'  translucent shell with fresnel rim (glass cube / cell wall); pair with createSprites / createMotes
 */
import * as THREE from 'three';
import { createVoxelBatch, BATCH_VERT } from './voxel-batch.js';
import { ATLAS_GLSL } from './thumb-atlas.js';

export const SHAPES = { cube: 0, rounded: 0.45, sphere: 1, blob: 1 };

/** Face frames shared with pipeline/render/build_bl_test.py: right/down across each face seen from outside. */
export const FACE_GLSL = /* glsl */`
void faceFrame(vec3 n, out float face, out vec3 r, out vec3 d){
  vec3 a = abs(n);
  if (a.x > a.y && a.x > a.z) { face = n.x > 0. ? 0. : 1.; r = vec3(0., 0., n.x > 0. ? -1. : 1.); d = vec3(0., -1., 0.); }
  else if (a.y > a.z) { face = n.y > 0. ? 2. : 3.; r = vec3(1., 0., 0.); d = vec3(0., 0., n.y > 0. ? 1. : -1.); }
  else { face = n.z > 0. ? 4. : 5.; r = vec3(n.z > 0. ? 1. : -1., 0., 0.); d = vec3(0., -1., 0.); }
}`;

export const NOISE_GLSL = /* glsl */`
float hash13(vec3 p){ p = fract(p * .1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
float hash12(vec2 p){ vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float vnoise(vec3 p){ vec3 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(mix(hash13(i), hash13(i + vec3(1,0,0)), f.x), mix(hash13(i + vec3(0,1,0)), hash13(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(hash13(i + vec3(0,0,1)), hash13(i + vec3(1,0,1)), f.x), mix(hash13(i + vec3(0,1,1)), hash13(i + vec3(1,1,1)), f.x), f.y), f.z); }
float ign(vec2 p){ return fract(52.9829189 * fract(dot(p, vec2(.06711056, .00583715)))); }`;

const VERT = /* glsl */`
attribute float aTile, aGlow, aSeed, aHidden; attribute vec3 aColor;
uniform float uRound, uTime, uBulge, uBlob; uniform vec3 uHit;
varying vec3 vBox, vBoxN, vPos, vNormalW, vWorld, vDirObj; varying float vViewZ;
flat varying float vTile, vGlow, vSeed; flat varying vec3 vColor;   // per-instance constants: never interpolate them
${NOISE_GLSL}
void main(){
  vec3 sph = normalize(position);
  vec3 p = mix(position, sph, uRound);
  vec3 n = normalize(mix(normal, sph, uRound));
  if (uBlob > 0.) p *= 1. + uBlob * (vnoise(sph * 1.9 + aSeed * 17.) - .5);
  vPos = p;
  if (uBulge > 0.) { float d = distance(p, uHit);
    p += n * uBulge * (.22 * exp(-d * d * 2.2) + .035 * sin(d * 11. - uTime * 7.) * exp(-d * 1.1)); }
  p *= 1. - aHidden;
  mat4 m = modelMatrix * instanceMatrix;
  vec4 world = m * vec4(p, 1.);
  vWorld = world.xyz; vNormalW = normalize(mat3(m) * n);
  vBox = position; vBoxN = normal; vTile = aTile; vGlow = aGlow; vColor = aColor; vSeed = aSeed;
  #ifdef LOOK_INTERIOR
  vDirObj = inverse(mat3(m)) * (world.xyz - cameraPosition);
  #endif
  vec4 view = viewMatrix * world; vViewZ = -view.z;
  gl_Position = projectionMatrix * view;
}`;

const FRAG = /* glsl */`
uniform float uRound, uTime, uOpen, uPeel, uNearFade, uTintLod, uRim, uShellAlpha, uShellMosaic, uInside, uTriScale, uLodBias, uAmbient, uLit, uGamma;
uniform vec3 uHit, uRimColor, uLight, uWallDark, uWallLight, fogColor; uniform float fogNear, fogFar;
varying vec3 vBox, vBoxN, vPos, vNormalW, vWorld, vDirObj; varying float vViewZ;
flat varying float vTile, vGlow, vSeed; flat varying vec3 vColor;
${ATLAS_GLSL}
${FACE_GLSL}
${NOISE_GLSL}
vec3 shapePoint(vec3 box){ return mix(box, normalize(box), uRound); }
#ifdef LOOK_INTERIOR
vec3 interiorLook(vec3 ro, vec3 rd, vec3 nBox, vec3 fr, vec3 fd, float g){
  vec3 inv = 1. / (rd + vec3(1e-5));
  vec3 tf = (sign(rd) - ro) * inv; float tFar = min(min(tf.x, tf.y), tf.z);
  vec3 pe = ro + rd * tFar;
  vec3 nb = tf.x <= tFar + 1e-4 ? vec3(sign(rd.x), 0., 0.) : (tf.y <= tFar + 1e-4 ? vec3(0., sign(rd.y), 0.) : vec3(0., 0., sign(rd.z)));
  float f2, lod; vec3 r2, d2; faceFrame(nb, f2, r2, d2);
  vec2 wuv = vec2(-dot(pe, r2), dot(pe, d2)) * .5 + .5;                   // wall seen from inside: mirrored
  vec3 wall = atlasBlock(vTile + (uFaces > 1.5 ? f2 : 0.), wuv, vec2(g, 0.), vec2(0., g), lod).rgb;
  vec2 ed = min(wuv, 1. - wuv); float ao = smoothstep(0., .22, min(ed.x, ed.y));
  vec3 col = wall * mix(.34, .8, ao) * mix(vec3(1.), vec3(1.25, .92, .7), .55) * mix(1., .55, tFar / 3.46);
  float dn = dot(rd, nBox);
  for (int k = 0; k < 3; k++) {                                          // floating thumbnails on three depth planes
    float depth = .45 + float(k) * .55;
    float t = -depth / min(dn, -1e-3);
    if (t < tFar) {
      vec3 q = ro + rd * t;
      vec2 quv = vec2(dot(q, fr), dot(q, fd)) * .5 + .5 + vec2(hash12(vec2(float(k), vSeed * 91.)), hash12(vec2(vSeed * 57., float(k)))) ;
      vec2 cell = floor(quv * 2.6), f = fract(quv * 2.6);
      float h = hash13(vec3(cell, float(k) + vSeed * 13.));
      vec2 s = (f - .5) / .66 + .5;
      if (h < .46 && s.x > 0. && s.x < 1. && s.y > 0. && s.y < 1.) {
        vec2 ij = floor(vec2(hash13(vec3(cell, 3. + float(k))), hash13(vec3(cell.yx, 7. + float(k)))) * uCells);
        vec2 e2 = min(s, 1. - s); float edge = smoothstep(0., .05, min(e2.x, e2.y));
        vec3 sp = atlasBlock(vTile + (uFaces > 1.5 ? float(k) : 0.), (ij + s) / uCells, vec2(g * 2.6 / .66 / uCells, 0.), vec2(0., g * 2.6 / .66 / uCells), lod).rgb;
        col = mix(col * .5, sp * (1.08 - .14 * float(k)), edge); break;
      }
    }
  }
  return col;
}
#endif
void main(){
  vec3 N = normalize(vNormalW);
  #ifdef FLAT_SHADE
  N = normalize(cross(dFdx(vWorld), dFdy(vWorld)));
  #endif
  vec3 V = normalize(cameraPosition - vWorld);
  if (!gl_FrontFacing) N = -N;
  float face; vec3 fr, fd; faceFrame(vBoxN, face, fr, fd);
  vec2 buv = vec2(dot(vBox, fr), dot(vBox, fd)) * .5 + .5;
  vec2 dx = dFdx(buv), dy = dFdy(buv);
  float block = vTile + (uFaces > 1.5 ? face : 0.);
  float glowEdge = 0.;
  if (uPeel > 0.) {                                                      // tiles shrink away from the hit point outward
    vec2 cell = floor(buv * uCells), f = fract(buv * uCells);
    vec2 cuv = (cell + .5) / uCells * 2. - 1.;
    vec3 pc = shapePoint(vBoxN + fr * cuv.x + fd * cuv.y);
    float delay = distance(pc, uHit) / 3.47 + (hash13(pc * 9.) - .5) * .08;
    float s = clamp(uPeel * 2.2 - delay * 1.2, 0., 1.);
    vec2 q = (f - .5) / max(1. - s, 1e-3);
    if (max(abs(q.x), abs(q.y)) > .5) discard;
    glowEdge = max(glowEdge, s * .8);
  }
  if (uOpen > 0.) {                                                      // membrane tear: radial dissolve, noisy edge, rim light
    float d = distance(vPos, uHit);
    float edge = d + (vnoise(vPos * 5.5) - .5) * .55 + (vnoise(vPos * 17.) - .5) * .12 - uOpen * 4.1;
    if (edge < 0.) discard;
    glowEdge = max(glowEdge, smoothstep(.34, 0., edge));
  }
  if (uNearFade > 0.) { if (smoothstep(uNearFade * .35, uNearFade, vViewZ) < ign(gl_FragCoord.xy) + .001) discard; }
  float lod = 0.; vec3 col; float alpha = 1.;
  #if defined(LOOK_TRIPLANAR)
    vec3 w = pow(abs(normalize(vPos)), vec3(6.)); w /= w.x + w.y + w.z;
    vec3 tp = vPos * uTriScale * .5 + .5;
    vec3 cx = atlasBlock(vTile, fract(vec2(-tp.z * sign(vPos.x), -tp.y)), dFdx(tp.zy), dFdy(tp.zy), lod).rgb;
    vec3 cy = atlasBlock(vTile, fract(vec2(tp.x, tp.z * sign(vPos.y))), dFdx(tp.xz), dFdy(tp.xz), lod).rgb;
    vec3 cz = atlasBlock(vTile, fract(vec2(tp.x * sign(vPos.z), -tp.y)), dFdx(tp.xy), dFdy(tp.xy), lod).rgb;
    col = cx * w.x + cy * w.y + cz * w.z;
  #elif defined(LOOK_INTERIOR)
    float g = max(length(dx), length(dy));
    col = interiorLook(vPos, normalize(vDirObj), vBoxN, fr, fd, g);
    float flatLod; vec3 flatCol = atlasBlock(block, buv, dx, dy, flatLod).rgb;
    col = mix(col, flatCol, smoothstep(1. / 64., 1. / 28., g));          // under ~30-60 px on screen the depth is invisible: flat mosaic
    lod = flatLod;
    vec2 eb = min(buv, 1. - buv); float frame = smoothstep(.0, .035, min(eb.x, eb.y));
    col = mix(vColor * .35 + vec3(.05, .06, .09), col, frame);
    col += pow(clamp(1. - dot(N, V), 0., 1.), 3.) * vec3(.35, .45, .6) * .5;   // glass sheen
  #else
    col = atlasBlock(block, buv, dx * exp2(uLodBias), dy * exp2(uLodBias), lod).rgb;
  #endif
  col = pow(col, vec3(uGamma));                                           // > 1 deepens the ink on pale paper
  float tint = smoothstep(uTintLod - 1.5, uTintLod, lod);                 // far: flat tint (the block's mean colour)
  col = mix(col, vColor, tint);
  float lambert = uAmbient + (1. - uAmbient) * max(dot(N, normalize(vec3(-.45, .75, .35))), 0.);
  float fres = pow(clamp(1. - dot(N, V), 0., 1.), 2.5);
  #ifdef LOOK_MEMBRANE
    vec3 rimC = mix(uRimColor, vec3(1.), .25);
    col = mix(mix(vColor * .35, col, uShellMosaic), rimC, fres * .7);
    alpha = clamp(uShellAlpha + fres * (.3 + .35 * vGlow) + glowEdge, 0., 1.);
  #else
    col *= mix(lambert * uLight * (1. + uLit * vGlow), vec3(1.), uInside);            // outside light; uLit: fuller containers are lit from within
    col += uRimColor * fres * uRim * (.15 + .85 * vGlow);                 // density cue: denser containers glow more
  #endif
  col = mix(col, vec3(1., .78, .5) * 1.5, clamp(glowEdge, 0., 1.));
  if (uInside > 0.) { float lum = dot(col, vec3(.3, .5, .2));                                       // warm inner wall: dim, so thumbnails pop
    col = mix(col, mix(uWallDark, uWallLight, lum) * (.75 + 1.1 * fres), uInside); }
  float fog = smoothstep(fogNear, fogFar, vViewZ);
  col = mix(col, fogColor, fog * (1. - uInside * .7));
  gl_FragColor = vec4(col, alpha);
  #include <colorspace_fragment>
}`;

function shapeGeometry(segments) { return new THREE.BoxGeometry(2, 2, 2, segments, segments, segments); }

/** @returns matrix for an item: translate * basis * scale(size * axes). */
export function itemMatrix(item, out = new THREE.Matrix4()) {
  const s = item.size, a = item.axes || [1, 1, 1], b = item.basis;
  if (b) out.set(b[0] * s * a[0], b[3] * s * a[1], b[6] * s * a[2], item.position[0], b[1] * s * a[0], b[4] * s * a[1], b[7] * s * a[2], item.position[1], b[2] * s * a[0], b[5] * s * a[1], b[8] * s * a[2], item.position[2], 0, 0, 0, 1);
  else out.set(s * a[0], 0, 0, item.position[0], 0, s * a[1], 0, item.position[1], 0, 0, s * a[2], item.position[2], 0, 0, 0, 1);
  return out;
}

/**
 * @param {object} o
 * @param {Array<{id:string, position:number[], size:number, count?:number, color?:number[], axes?:number[], basis?:number[]}>} o.items
 * @param {Atlas} o.atlas                 from loadAtlas()
 * @param {'cube'|'rounded'|'sphere'|'blob'|number} [o.shape='cube']
 * @param {'mosaic'|'triplanar'|'interior'|'membrane'} [o.look='mosaic']
 * @param {number} [o.segments]           box subdivisions per edge (cube 1, sphere 6, blob 3)
 * @param {(item, i) => number} [o.tileOf] atlas container index for an item (default: atlas.indexOf(id), else i)
 * @returns {{object, mesh, uniforms, items, pick(ray), setHidden(i, hidden), matrixOf(i), hero(i, opts), dispose()}}
 */
export function createContainers({ items, atlas, shape = 'cube', look = 'mosaic', segments, tileOf, side, uniforms: extra = {} }) {
  const round = typeof shape === 'number' ? shape : SHAPES[shape] ?? 0;
  const blob = shape === 'blob';
  segments = segments || (blob ? 3 : round > 0 ? 6 : 1);
  const geometry = shapeGeometry(segments);
  const n = items.length;
  const tile = new Float32Array(n), glow = new Float32Array(n), seed = new Float32Array(n), hidden = new Float32Array(n), color = new Float32Array(n * 3);
  const counts = items.map(it => Math.log10(Math.max(1, it.count || 1)));
  const lo = Math.min(...counts), hi = Math.max(...counts, lo + 1e-6);
  items.forEach((it, i) => {
    let ai = tileOf ? tileOf(it, i) : atlas.indexOf(it.id); if (ai < 0) ai = i % Math.max(1, atlas.count);
    tile[i] = atlas.firstBlock(ai);
    glow[i] = it.glow ?? (counts[i] - lo) / (hi - lo);
    seed[i] = ((i * 0.61803398875) % 1);
    color.set(it.color || atlas.color(ai), i * 3);
  });
  geometry.setAttribute('aTile', new THREE.InstancedBufferAttribute(tile, 1));
  geometry.setAttribute('aGlow', new THREE.InstancedBufferAttribute(glow, 1));
  geometry.setAttribute('aSeed', new THREE.InstancedBufferAttribute(seed, 1));
  geometry.setAttribute('aHidden', new THREE.InstancedBufferAttribute(hidden, 1));
  geometry.setAttribute('aColor', new THREE.InstancedBufferAttribute(color, 3));
  const membrane = look === 'membrane';
  const uniforms = {
    ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms,
    uRound: { value: round }, uBlob: { value: blob ? 0.42 : 0 }, uTime: { value: 0 },
    uHit: { value: new THREE.Vector3(0, 0, 1) }, uBulge: { value: 0 }, uOpen: { value: 0 }, uPeel: { value: 0 }, uNearFade: { value: 0 },
    uTintLod: { value: Math.log2(atlas.blockPx) + 0.5 }, uLodBias: { value: 0 }, uRim: { value: 0.55 }, uRimColor: { value: new THREE.Color(1.0, 0.72, 0.36) },
    uShellAlpha: { value: 0.1 }, uShellMosaic: { value: 0.5 }, uInside: { value: 0 }, uTriScale: { value: 1 },
    uAmbient: { value: 0.58 }, uLight: { value: new THREE.Color(0.576, 0.64, 0.8) }, uLit: { value: 0 }, uGamma: { value: 1 },
    uWallDark: { value: new THREE.Color(0.018, 0.005, 0.014) }, uWallLight: { value: new THREE.Color(0.085, 0.028, 0.04) }, ...extra,
  };
  const defines = {};
  if (look === 'triplanar') defines.LOOK_TRIPLANAR = 1;
  if (look === 'interior') defines.LOOK_INTERIOR = 1;
  if (membrane) defines.LOOK_MEMBRANE = 1;
  if (blob) defines.FLAT_SHADE = 1;
  const material = new THREE.ShaderMaterial({
    uniforms, defines, vertexShader: VERT, fragmentShader: FRAG, fog: true,
    transparent: membrane, depthWrite: !membrane, side: side ?? (membrane ? THREE.DoubleSide : THREE.FrontSide),
  });
  const mesh = new THREE.InstancedMesh(geometry, material, n);
  const m = new THREE.Matrix4(), inverses = [];
  items.forEach((it, i) => { itemMatrix(it, m); mesh.setMatrixAt(i, m); inverses.push(m.clone().invert()); });
  mesh.instanceMatrix.needsUpdate = true; mesh.computeBoundingSphere(); mesh.frustumCulled = false;
  const object = new THREE.Group(); object.add(mesh);
  const inv = new THREE.Matrix4(), o = new THREE.Vector3(), d = new THREE.Vector3();
  const api = {
    object, mesh, uniforms, items, atlas, shape, round, look,
    /** Ray (world space) -> nearest container: { index, id, item, distance, point (world), local (unit-space point on the shell) } or null. */
    pick(worldRay, maxDistance = Infinity) {
      object.updateWorldMatrix(true, false);
      inv.copy(object.matrixWorld).invert();
      const lo = worldRay.origin.clone().applyMatrix4(inv);
      const ld = worldRay.origin.clone().add(worldRay.direction).applyMatrix4(inv).sub(lo);   // unnormalised: t stays in world units
      let best = null;
      for (let i = 0; i < n; i++) {
        if (hidden[i]) continue;
        o.copy(lo).applyMatrix4(inverses[i]); d.copy(lo).add(ld).applyMatrix4(inverses[i]).sub(o);
        const t = round >= 0.5 ? hitSphere(o, d) : hitBox(o, d);
        if (t === null || t >= maxDistance || (best && t >= best.distance)) continue;
        best = { index: i, id: items[i].id, item: items[i], distance: t, local: o.clone().addScaledVector(d, t) };
      }
      if (best) best.point = worldRay.origin.clone().addScaledVector(worldRay.direction, best.distance);
      return best;
    },
    /** Index of the container whose shape (grown by `margin`, 1 = exact) contains a point given in the containers'
     *  own space (= worldRoot space), or -1. `skip` ignores one index. Used to keep exit points out of neighbours. */
    containerAt(point, margin = 1, skip = -1) {
      for (let i = 0; i < n; i++) {
        if (i === skip) continue;
        o.copy(point).applyMatrix4(inverses[i]);
        if (round >= 0.5 ? o.lengthSq() < margin * margin : Math.max(Math.abs(o.x), Math.abs(o.y), Math.abs(o.z)) < margin) return i;
      }
      return -1;
    },
    setHidden(i, value) { hidden[i] = value ? 1 : 0; geometry.attributes.aHidden.needsUpdate = true; },
    matrixOf: (i, out = new THREE.Matrix4()) => itemMatrix(items[i], out),
    /** A one-instance copy of container i at high tessellation, for transition effects (bulge / tear / peel). */
    hero(i, { segments: seg = 20, look: heroLook = look, side: heroSide = THREE.FrontSide, atlas: heroAtlas = atlas } = {}) {
      const ai = tileOf ? tileOf(items[i], i) : atlas.indexOf(items[i].id);
      return createContainers({ items: [items[i]], atlas: heroAtlas, shape: blob ? 'blob' : round, look: heroLook, segments: seg, side: heroSide, tileOf: () => (ai < 0 ? i : ai) });
    },
    dispose() { geometry.dispose(); material.dispose(); },
  };
  return api;
}

/* ---- hulls: one convex low-poly shape per item (item.hull = { v: unit-space vertices, f: triangle indices }) -------------
 * Same fragment shader and the same api as createContainers, so picking and the enter-transition treat them alike.
 * Not instanced: all hulls are merged into one flat-shaded geometry (one draw), per-vertex copies of the item attributes. */
const HULL_VERT = /* glsl */`
attribute float aTile, aGlow, aSeed, aHidden, aSize; attribute vec3 aColor, aCenter;
uniform float uTime, uBulge; uniform vec3 uHit;
varying vec3 vBox, vBoxN, vPos, vNormalW, vWorld, vDirObj; varying float vViewZ;
flat varying float vTile, vGlow, vSeed; flat varying vec3 vColor;
void main(){
  vec3 p = position, n = normal;
  vPos = p;
  if (uBulge > 0.) { float d = distance(p, uHit);
    p += normalize(p) * uBulge * (.22 * exp(-d * d * 2.2) + .035 * sin(d * 11. - uTime * 7.) * exp(-d * 1.1)); }
  p *= 1. - aHidden;
  vec4 world = modelMatrix * vec4(aCenter + p * aSize, 1.);
  vWorld = world.xyz; vNormalW = normalize(mat3(modelMatrix) * n);
  vBox = position; vBoxN = normal; vTile = aTile; vGlow = aGlow; vColor = aColor; vSeed = aSeed; vDirObj = vec3(0.);
  vec4 view = viewMatrix * world; vViewZ = -view.z;
  gl_Position = projectionMatrix * view;
}`;

function subdivide(v, f, levels) {
  let verts = Array.from(v), faces = Array.from(f);
  for (let l = 0; l < levels; l++) {
    const mid = new Map(), out = [];
    const m = (a, b) => { const k = a < b ? a * 1e6 + b : b * 1e6 + a; if (!mid.has(k)) { mid.set(k, verts.length / 3); for (let c = 0; c < 3; c++) verts.push((verts[a * 3 + c] + verts[b * 3 + c]) / 2); } return mid.get(k); };
    for (let i = 0; i < faces.length; i += 3) { const a = faces[i], b = faces[i + 1], c = faces[i + 2], ab = m(a, b), bc = m(b, c), ca = m(c, a); out.push(a, ab, ca, ab, b, bc, ca, bc, c, ab, bc, ca); }
    faces = out;
  }
  return { v: verts, f: faces };
}

/**
 * @param {object} o
 * @param {Array<{id, position:number[], size:number, hull:{v:number[], f:number[]}, count?, color?, glow?}>} o.items   size = circumradius
 * @param {'triplanar'|'mosaic'|'membrane'} [o.look]   mosaic is drawn triplanar (a hull has no box faces)
 * @param {number} [o.levels=0]  midpoint subdivisions (the transition's hero uses 2 so the bulge has vertices to move)
 */
export function createHulls({ items, atlas, look = 'triplanar', tileOf, side, levels = 0, uniforms: extra = {} }) {
  const n = items.length, membrane = look === 'membrane';
  const counts = items.map(it => Math.log10(Math.max(1, it.count || 1))), lo = Math.min(...counts), hi = Math.max(...counts, lo + 1e-6);
  const planes = items.map(it => {                         // unit-space face planes: n.x <= h
    const { v, f } = it.hull, out = new Float32Array(f.length / 3 * 4);
    for (let i = 0; i < f.length; i += 3) {
      const a = f[i] * 3, b = f[i + 1] * 3, c = f[i + 2] * 3;
      const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2], wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
      let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx; const len = Math.hypot(nx, ny, nz) || 1; nx /= len; ny /= len; nz /= len;
      out.set([nx, ny, nz, nx * v[a] + ny * v[a + 1] + nz * v[a + 2]], i / 3 * 4);
    }
    return out;
  });
  const meshes = items.map(it => (levels ? subdivide(it.hull.v, it.hull.f, levels) : it.hull));
  const total = meshes.reduce((a, m) => a + m.f.length, 0);
  const pos = new Float32Array(total * 3), nor = new Float32Array(total * 3), center = new Float32Array(total * 3), color = new Float32Array(total * 3);
  const size = new Float32Array(total), tile = new Float32Array(total), glow = new Float32Array(total), seed = new Float32Array(total), hidden = new Float32Array(total);
  const range = []; let k = 0;
  items.forEach((it, i) => {
    let ai = tileOf ? tileOf(it, i) : atlas.indexOf(it.id); if (ai < 0) ai = i % Math.max(1, atlas.count);
    const { v, f } = meshes[i], col = it.color || atlas.color(ai), start = k, gl = it.glow ?? (counts[i] - lo) / (hi - lo);
    for (let t = 0; t < f.length; t += 3) {
      const a = f[t] * 3, b = f[t + 1] * 3, c = f[t + 2] * 3;
      const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2], wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
      let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx; const len = Math.hypot(nx, ny, nz) || 1; nx /= len; ny /= len; nz /= len;
      for (const q of [a, b, c]) {
        pos.set([v[q], v[q + 1], v[q + 2]], k * 3); nor.set([nx, ny, nz], k * 3); center.set(it.position, k * 3); color.set(col, k * 3);
        size[k] = it.size; tile[k] = atlas.firstBlock(ai); glow[k] = gl; seed[k] = (i * 0.61803398875) % 1; k++;
      }
    }
    range.push([start, k]);
  });
  const geometry = new THREE.BufferGeometry();
  for (const [name, arr, sz] of [['position', pos, 3], ['normal', nor, 3], ['aCenter', center, 3], ['aColor', color, 3], ['aSize', size, 1], ['aTile', tile, 1], ['aGlow', glow, 1], ['aSeed', seed, 1], ['aHidden', hidden, 1]])
    geometry.setAttribute(name, new THREE.BufferAttribute(arr, sz));
  const uniforms = {
    ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms,
    uRound: { value: 1 }, uTime: { value: 0 }, uHit: { value: new THREE.Vector3(0, 0, 1) }, uBulge: { value: 0 }, uOpen: { value: 0 }, uPeel: { value: 0 }, uNearFade: { value: 0 },
    uTintLod: { value: Math.log2(atlas.blockPx) + 0.5 }, uLodBias: { value: 0 }, uRim: { value: 0.55 }, uRimColor: { value: new THREE.Color(1.0, 0.72, 0.36) },
    uShellAlpha: { value: 0.1 }, uShellMosaic: { value: 0.5 }, uInside: { value: 0 }, uTriScale: { value: 1 },
    uAmbient: { value: 0.58 }, uLight: { value: new THREE.Color(0.576, 0.64, 0.8) }, uLit: { value: 0 }, uGamma: { value: 1 },
    uWallDark: { value: new THREE.Color(0.018, 0.005, 0.014) }, uWallLight: { value: new THREE.Color(0.085, 0.028, 0.04) }, ...extra,
  };
  const defines = { HULL: 1, FLAT_SHADE: 1 }; if (membrane) defines.LOOK_MEMBRANE = 1; else defines.LOOK_TRIPLANAR = 1;
  const material = new THREE.ShaderMaterial({ uniforms, defines, vertexShader: HULL_VERT, fragmentShader: FRAG, fog: true,
    transparent: membrane, depthWrite: !membrane, side: side ?? (membrane ? THREE.DoubleSide : THREE.FrontSide) });
  const mesh = new THREE.Mesh(geometry, material); mesh.frustumCulled = false;
  const object = new THREE.Group(); object.add(mesh);
  const inv = new THREE.Matrix4(), o = new THREE.Vector3(), d = new THREE.Vector3();
  const inside = (i, x, y, z, margin) => { const P = planes[i]; for (let q = 0; q < P.length; q += 4) if (P[q] * x + P[q + 1] * y + P[q + 2] * z > P[q + 3] * margin) return false; return true; };
  const api = {
    object, mesh, uniforms, items, atlas, shape: 'hull', round: 1, look: membrane ? 'membrane' : 'triplanar',
    pick(worldRay, maxDistance = Infinity) {
      object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
      const lo2 = worldRay.origin.clone().applyMatrix4(inv), ld = worldRay.origin.clone().add(worldRay.direction).applyMatrix4(inv).sub(lo2);
      let best = null;
      for (let i = 0; i < n; i++) {
        if (hidden[range[i][0]]) continue;
        const it = items[i], s = it.size;
        o.set((lo2.x - it.position[0]) / s, (lo2.y - it.position[1]) / s, (lo2.z - it.position[2]) / s); d.copy(ld).divideScalar(s);
        const bb = o.dot(d), h = bb * bb - d.dot(d) * (o.dot(o) - 1); if (h < 0) continue;                 // misses the circumsphere
        let t0 = -Infinity, t1 = Infinity; const P = planes[i]; let miss = false;
        for (let q = 0; q < P.length; q += 4) {
          const nd = P[q] * d.x + P[q + 1] * d.y + P[q + 2] * d.z, no = P[q] * o.x + P[q + 1] * o.y + P[q + 2] * o.z - P[q + 3];
          if (Math.abs(nd) < 1e-12) { if (no > 0) { miss = true; break; } continue; }
          const t = -no / nd; if (nd < 0) t0 = Math.max(t0, t); else t1 = Math.min(t1, t);
          if (t0 > t1) { miss = true; break; }
        }
        if (miss || t0 <= 0 || t0 >= maxDistance || (best && t0 >= best.distance)) continue;
        best = { index: i, id: it.id, item: it, distance: t0, local: o.clone().addScaledVector(d, t0) };
      }
      if (best) best.point = worldRay.origin.clone().addScaledVector(worldRay.direction, best.distance);
      return best;
    },
    containerAt(point, margin = 1, skip = -1) {
      for (let i = 0; i < n; i++) { if (i === skip) continue; const it = items[i], s = it.size;
        if (inside(i, (point.x - it.position[0]) / s, (point.y - it.position[1]) / s, (point.z - it.position[2]) / s, margin)) return i; }
      return -1;
    },
    /** unit-space point where the ray from the centre along `u` leaves hull i */
    wallAt(i, u, out = new THREE.Vector3()) {
      const P = planes[i]; let t = Infinity;
      for (let q = 0; q < P.length; q += 4) { const nd = P[q] * u.x + P[q + 1] * u.y + P[q + 2] * u.z; if (nd > 1e-9) t = Math.min(t, P[q + 3] / nd); }
      return out.copy(u).multiplyScalar(Number.isFinite(t) ? t : 1);
    },
    /** is a unit-space point inside hull i? */
    contains: (i, u, margin = 1) => inside(i, u.x, u.y, u.z, margin),
    setHidden(i, value) { hidden.fill(value ? 1 : 0, range[i][0], range[i][1]); geometry.attributes.aHidden.needsUpdate = true; },
    matrixOf: (i, out = new THREE.Matrix4()) => itemMatrix(items[i], out),
    hero(i, { look: heroLook = api.look, side: heroSide = THREE.FrontSide, atlas: heroAtlas = atlas, segments = 8 } = {}) {
      const ai = tileOf ? tileOf(items[i], i) : atlas.indexOf(items[i].id);
      return createHulls({ items: [items[i]], atlas: heroAtlas, look: heroLook === 'membrane' ? 'membrane' : 'triplanar', side: heroSide, levels: segments > 12 ? 3 : 1, tileOf: () => (ai < 0 ? i : ai) });
    },
    dispose() { geometry.dispose(); material.dispose(); },
  };
  return api;
}

/* ---- voxels ("metacubes"): each item is a set of cells of its own g^3 grid, drawn as small picture cubes ------------
 * item.vox = { g, cells: Uint8Array (x, y, z, full per voxel) }; item.size = half the edge of the grid's bounding cube.
 * Unit space is that bounding cube, so the enter-transition treats an item as a cube container (round = 0).
 * One instanced draw for all voxels of all items. Each face shows one thumbnail of the item's mosaic block. */
const VOX_COMMON = /* glsl */`
uniform float uShrink, uHot;
varying vec2 vUv; varying vec3 vN, vWorld; varying float vViewZ, vFull, vGlow, vEdgeGlow;
flat varying float vTile, vSub, vHot; flat varying vec3 vColor; flat varying vec2 vFx;
`;
const VOX_VERT = /* glsl */`
attribute vec3 aPos, aUnit, aColor; attribute float aEdge, aTile, aFull, aGlow, aHidden, aSeed, aItem; attribute vec3 aN, aFrom; attribute vec2 aFx;
uniform float uOpen, uPeel, uTime, uGrow, uWrap; uniform vec3 uHit; uniform sampler2D uOffsets;
void main(){
  vHot = step(abs(aItem - uHot), .5); vFx = aFx;
  vec3 n = aN; float f = dot(aN, vec3(1., 2., 3.)) + 3.;             // the face's outward normal, and a number 0..6 that tells the six faces apart
  vec3 tx = abs(n.y) > .5 ? vec3(1., 0., 0.) : cross(vec3(0., 1., 0.), n), ty = cross(n, tx);       // pictures stand upright on the side faces
  vec3 corner = n * .5 + tx * position.x + ty * position.y;
  float d = distance(aUnit, uHit), k = 1. - aHidden; vEdgeGlow = 0.;
  if (uOpen > 0.) { float o = uOpen * 4.1; k *= smoothstep(o - .7, o, d); vEdgeGlow = 1. - smoothstep(o, o + .5, d); }   // voxels melt away from the entry point outward
  if (uPeel > 0.) { float o = uPeel * 4.1; k *= smoothstep(o - .9, o, d); }
  k *= smoothstep(0., 1., clamp(uGrow * 1.6 - aSeed * .6, 0., 1.));                    // uGrow: the whole layer grows in or out, voxel by voxel
  vec3 off = texelFetch(uOffsets, ivec2(int(aItem + .5), 0), 0).xyz;                   // per-item offset: layouts can be animated without rebuilding
  float wr = clamp(uWrap * 1.25 - aSeed * .25, 0., 1.); wr = wr * wr * (3. - 2. * wr);    // uWrap: 0 = every voxel sits at its aFrom place, 1 = at its own
  vec4 world = modelMatrix * vec4(mix(aFrom, aPos, wr) + off + corner * aEdge * uShrink * k, 1.);
  vWorld = world.xyz; vN = normalize(mat3(modelMatrix) * n); vUv = uv; vTile = aTile; vFull = aFull; vGlow = aGlow; vColor = aColor;
  vSub = floor(fract(sin(aSeed * 91.7 + f * 13.1) * 43758.5453) * 4096.);
  vec4 view = viewMatrix * world; vViewZ = -view.z; gl_Position = projectionMatrix * view;
}`;
const FAR_GLSL = /* glsl */`
#ifdef TILES
uniform sampler2D uFar, uMask, uCol; uniform float uFCols, uFBlockPx, uMaskW, uMaskH, uMidLevels, uHasCol, uTilePx; uniform vec2 uFBlockUv, uColSize;
vec4 farBlock(float block, vec2 buv, vec2 dx, vec2 dy, out float lod){
  block = floor(block + .5); float brow = floor((block + .5) / uFCols); vec2 bc = vec2(block - brow * uFCols, brow);
  lod = log2(max(max(length(dx), length(dy)) * uFBlockPx, 1e-6));
  float e = clamp(.5 * exp2(max(lod, 0.)) / uFBlockPx, .5 / uFBlockPx, .5);
  return textureGrad(uFar, (bc + clamp(buv, e, 1. - e)) * uFBlockUv, dx * uFBlockUv, dy * uFBlockUv);
}
#endif`;

const VOX_FRAG = /* glsl */`
uniform float uNearFade, uTintLod, uRim, uAmbient, uLit, uGamma, uInside, uTime, uShimmer, uFogScale, uGlass, uPaint; uniform vec3 uLight, uRimColor, fogColor; uniform float fogNear, fogFar;
varying vec2 vUv; varying vec3 vN, vWorld; varying float vViewZ, vFull, vGlow, vEdgeGlow; flat varying float vTile, vSub, vHot; flat varying vec3 vColor; flat varying vec2 vFx;
${ATLAS_GLSL}
${FAR_GLSL}
${NOISE_GLSL}
void main(){
  if (uNearFade > 0.) { if (smoothstep(uNearFade * .35, uNearFade, vViewZ) < ign(gl_FragCoord.xy) + .001) discard; }
  #ifdef GLASS
  {                                                                    // the shell seen from inside: faint panes with a bright frame and slow bands of light
    vec2 ge = min(vUv, 1. - vUv); float frame = 1. - smoothstep(.0, .035, min(ge.x, ge.y));
    float band = dot(vWorld, vec3(.52, .74, .43)) * uShimmer;
    float sh = pow(.5 + .5 * sin(band - uTime * 1.1), 8.) + .5 * pow(.5 + .5 * sin(band * 2.3 + uTime * 1.7), 14.);
    // frosted: mostly opaque, so the room reads first and what is outside is a dim shape behind the pane
    float grain = hash12(gl_FragCoord.xy) - .5;
    vec3 pane = mix(vec3(.016,.026,.052), vec3(.09,.042,.034), .5 + .5 * vN.y)
        * (1. + .12 * grain) + vec3(.98,.63,.32) * (.035 * sh + .095 * frame);
    float a = clamp(uGlass + frame * .25 * (1. - uGlass) + sh * .04, 0., 1.);
    gl_FragColor = vec4(pane, a);
    #include <colorspace_fragment>
    return;
  }
  #endif
  // vFx.x: how solid this item is drawn (an experiment's dimmed group). Screen-door: a share of the pixels is left out, so
  // nothing needs sorting and what is behind shows through; the pattern is fixed to the screen.
  if (vFx.x < .999 && vFx.x <= ign(gl_FragCoord.xy + 31.)) discard;
  float cells = uCells * uCells, sub = mod(vSub, cells), row = floor((sub + .5) / uCells); vec2 ij = vec2(sub - row * uCells, row);
  vec2 uv = vec2(vUv.x, 1. - vUv.y); float lod;
  #ifdef TILES
  // tiles (visualizer/world3d/tiles.js). Far away, a face is one flat colour: the mean colour of the picture it will show
  // (uCol: one texel per picture, laid out like the mid atlas). As the picture grows past a few pixels on screen, and once
  // its page has arrived, the colour gives way to the picture itself. Without a colour ring: the far ring's one picture.
  float fl; vec3 farc = farBlock(vTile, uv * .96 + .02, dFdx(uv), dFdy(uv), fl).rgb;
  if (uHasCol > .5) { float b = floor(vTile + .5), brow = floor((b + .5) / uCols); farc = texture2D(uCol, ((vec2(b - brow * uCols, brow) * uCells) + ij + .5) / uColSize).rgb; }
  float mk = texture2D(uMask, vec2((mod(vTile, uMaskW) + .5) / uMaskW, (floor((vTile + .5) / uMaskW) + .5) / uMaskH)).r;
  vec3 col = farc; lod = fl - log2(uCells);
  if (mk > .5) { float ml; vec3 midc = atlasBlock(vTile, (ij + uv * .96 + .02) / uCells, dFdx(uv) / uCells, dFdy(uv) / uCells, ml).rgb;
    midc = mix(midc / 12.92, pow((midc + .055) / 1.055, vec3(2.4)), step(.04045, midc));          // the mid atlas holds sRGB bytes in a linear format
    // ml: how many atlas texels one screen pixel covers, as a power of two. A picture is uTilePx texels wide, so it is
    // about 10 px on screen at log2(uTilePx) - 3.3 and about 4 px at log2(uTilePx) - 2: colours beyond, pictures within
    float px = log2(uTilePx); float a = mix(uMidLevels - 1.5, px - 3.3, uHasCol), c = mix(uMidLevels - .5, px - 2., uHasCol);
    col = mix(midc, farc, smoothstep(a, c, ml)); lod = ml; }
  #else
  vec3 col = atlasBlock(vTile, (ij + uv * .96 + .02) / uCells, dFdx(uv) / uCells, dFdy(uv) / uCells, lod).rgb;   // one thumbnail of the block per face
  #endif
  col = pow(col, vec3(uGamma));
  col = mix(col, vColor, smoothstep(uTintLod - 1.5, uTintLod, lod + log2(uCells)));
  col = mix(col, vColor, uPaint);                                      // uPaint 1: flat cluster colour instead of pictures
  vec3 nn = normalize(vN) * (gl_FrontFacing ? 1. : -1.);
  // Cool shadow faces and warm skylight give the mosaic relief. Fade the
  // picture frames below a few pixels instead of aliasing to flecks of gold.
  float key = dot(nn, normalize(vec3(-.45, .75, .5)));
  vec3 light = mix(vec3(.55,.72,1.), vec3(1.,.98,.93), key * .5 + .5);
  col *= light * (uAmbient + (1. - uAmbient) * max(key, 0.)) * uLight * (1. + uLit * vGlow);
  vec2 e = min(vUv, 1. - vUv);
  float footprint = max(fwidth(vUv.x), fwidth(vUv.y));
  float detail = 1. - smoothstep(.055, .22, footprint);
  float edge = (1. - smoothstep(0., .035 + .4 * footprint, min(e.x, e.y))) * detail;
  float bevel = .5 + .5 * dot(sign(vUv - .5), e.x < e.y ? vec2(-1.,0.) : vec2(0.,1.));
  col = mix(col, uRimColor * (.1 + 1.3 * vFull) * uRim * 2. + .23 * bevel, edge * step(.004, vFull));
  col = mix(col, vec3(1., .78, .5) * 1.5, vEdgeGlow * .6);
  if (vHot > .5) {                                                     // the aimed cluster shimmers: bands of light sweep across every face
    float band = dot(vWorld, vec3(.52, .74, .43));
    float s = pow(.5 + .5 * sin(band * uShimmer - uTime * 2.6), 6.) + .35 * pow(.5 + .5 * sin(band * uShimmer * 2.7 + uTime * 4.1), 12.);
    col += vec3(1., .66, .28) * (.022 + .14 * s + edge * .4);          // kept faint: the pictures on the faces should still read
  }
  if (vFx.y > .5) { col = col * 1.2 + vec3(1., .6, .16) * (.2 + .12 * sin(uTime * 2.6)); col = mix(col, vec3(1., .72, .25) * 1.7, edge * .75); }      // lit up (an experiment's highlighted group): warm, slowly breathing, bright frames
  if (uInside > 0.) col = mix(col, col * .32 + vec3(.02, .014, .01), uInside);      // seen from inside: a dim wall, so the leaves stand out
  float haze = smoothstep(fogNear * uFogScale, fogFar * uFogScale, vViewZ);
  col = mix(col, fogColor, (haze * (2. - haze)) * (1. - .6 * uInside) * (1. - .7 * vFx.y));      /* a lit item stays readable from far off */
  gl_FragColor = vec4(col, 1.);
  #include <colorspace_fragment>
}`;

function animatedVoxels(items, atlas, tileOf, geometry, empty) {
  // Only faces that are exposed (no voxel of the same item on the other side) are drawn: one instanced quad per face.
  const n = items.length, starts = [], faces = [];          // faces: [item, voxel k, face 0..5] flattened
  const DIRS = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  items.forEach((it, i) => {
    starts.push(faces.length / 3); if (empty) return;
    const { g, cells } = it.vox, has = new Uint8Array(g * g * g), at = (x, y, z) => (x * g + y) * g + z;
    for (let k = 0; k < cells.length; k += 4) has[at(cells[k], cells[k + 1], cells[k + 2])] = 1;
    for (let k = 0; k < cells.length; k += 4) for (let f = 0; f < 6; f++) {
      const x = cells[k] + DIRS[f][0], y = cells[k + 1] + DIRS[f][1], z = cells[k + 2] + DIRS[f][2];
      if (x >= 0 && y >= 0 && z >= 0 && x < g && y < g && z < g && has[at(x, y, z)]) continue;
      faces.push(i, k, f);
    }
  });
  starts.push(faces.length / 3);
  const total = faces.length / 3;
  const pos = new Float32Array(total * 3), unit = new Float32Array(total * 3), color = new Float32Array(total * 3);
  const edge = new Float32Array(total), tile = new Float32Array(total), full = new Float32Array(total), glow = new Float32Array(total), hidden = new Float32Array(total), seed = new Float32Array(total), which = new Float32Array(total), face = new Float32Array(total * 3), fromPos = new Float32Array(total * 3);
  const tiles = items.map((it, i) => { let ai = tileOf ? tileOf(it, i) : atlas.indexOf(it.id); if (ai < 0) ai = i % Math.max(1, atlas.count); return ai; });
  const fxArr = new Float32Array(total * 2);      // per face: how solid (0..1) and lit (0 | 1), from item.fx
  for (let j = 0; j < total; j++) {
    const i = faces[j * 3], k = faces[j * 3 + 1], it = items[i], { g, cells } = it.vox, col = it.color || atlas.color(tiles[i]);
    const ux = (cells[k] + .5) / g * 2 - 1, uy = (cells[k + 1] + .5) / g * 2 - 1, uz = (cells[k + 2] + .5) / g * 2 - 1;
    unit.set([ux, uy, uz], j * 3); pos.set([it.position[0] + ux * it.size, it.position[1] + uy * it.size, it.position[2] + uz * it.size], j * 3);
    color.set(col, j * 3); edge[j] = 2 * it.size / g; tile[j] = atlas.firstBlock(tiles[i]) + (atlas.span > 1 ? (k / 4 + faces[j * 3 + 2]) % atlas.span : 0); full[j] = cells[k + 3] / 255; glow[j] = it.glow ?? 0;
    fxArr[j * 2] = it.fx ? it.fx[0] : 1; fxArr[j * 2 + 1] = it.fx ? it.fx[1] : 0;
    seed[j] = ((k / 4 + (it.seed ?? i) * 131) * 0.61803398875) % 1; which[j] = i;     // it.seed: the same pictures on a copy of this item
    face.set(DIRS[faces[j * 3 + 2]], j * 3);
    // it.vox.from (optional): a unit-space start place per voxel, e.g. the leaf cell a shell voxel wraps (see uWrap)
    const fr = it.vox.from, q = k / 4 * 3;
    if (fr) fromPos.set([it.position[0] + fr[q] * it.size, it.position[1] + fr[q + 1] * it.size, it.position[2] + fr[q + 2] * it.size], j * 3); else fromPos.set(pos.subarray(j * 3, j * 3 + 3), j * 3);
  }
  for (const [name, arr, w] of [['aPos', pos, 3], ['aUnit', unit, 3], ['aColor', color, 3], ['aEdge', edge, 1], ['aTile', tile, 1], ['aFull', full, 1], ['aGlow', glow, 1], ['aHidden', hidden, 1], ['aSeed', seed, 1], ['aItem', which, 1], ['aN', face, 3], ['aFrom', fromPos, 3], ['aFx', fxArr, 2]])
    geometry.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));
  geometry.instanceCount = total;
  return {
    count: total,
    setFx(i, alpha, lit) {
      for (let j = starts[i]; j < starts[i + 1]; j++) { fxArr[j * 2] = alpha; fxArr[j * 2 + 1] = lit; }
      geometry.attributes.aFx.needsUpdate = true;
    },
    hide(i, value) { hidden.fill(value ? 1 : 0, starts[i], starts[i + 1]); geometry.attributes.aHidden.needsUpdate = true; },
  };
}

export function createVoxels({ items, atlas, tileOf, uniforms: extra = {}, empty = false, offset = 0, glass = false, staticBatch = false }) {
  const geometry = new THREE.InstancedBufferGeometry().copy(new THREE.PlaneGeometry(1, 1));
  const n = items.length, hidden = new Uint8Array(n);
  const faces = staticBatch ? createVoxelBatch(items, atlas, tileOf, geometry, hidden) : animatedVoxels(items, atlas, tileOf, geometry, empty);
  const uniforms = {
    ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms,
    uTime: { value: 0 }, uHit: { value: new THREE.Vector3(0, 0, 1) }, uBulge: { value: 0 }, uOpen: { value: 0 }, uPeel: { value: 0 }, uNearFade: { value: 0 },
    uTintLod: { value: 99 }, uLodBias: { value: 0 }, uRim: { value: 0.3 }, uRimColor: { value: new THREE.Color(1.0, 0.72, 0.36) }, uInside: { value: 0 }, uShrink: { value: 0.93 }, uHot: { value: -1 }, uShimmer: { value: 1 }, uFogScale: { value: 1 }, uGlass: { value: 0.75 }, uPaint: { value: 0 }, uWrap: { value: 1 }, uGrow: { value: 1 }, uOffsets: { value: null },
    uAmbient: { value: 0.7 }, uLight: { value: new THREE.Color(0.9, 0.89, 0.86) }, uLit: { value: 0 }, uGamma: { value: 1 },
    uWallDark: { value: new THREE.Color() }, uWallLight: { value: new THREE.Color() }, ...extra,
  };
  // offset: draw this copy in front of (negative) or behind (positive) another copy of the same voxels without z-fighting
  const offsets = new Float32Array(Math.max(1, n) * 4), offTex = new THREE.DataTexture(offsets, Math.max(1, n), 1, THREE.RGBAFormat, THREE.FloatType); offTex.needsUpdate = true;
  if (!uniforms.uOffsets.value) uniforms.uOffsets.value = offTex;
  if (staticBatch) uniforms.uRooms = { value: faces.texture };
  if (glass && items[0]) uniforms.uShimmer.value = 9 / Math.max(1e-6, items[0].size);
  const material = new THREE.ShaderMaterial({ uniforms, defines: { ...(glass ? { GLASS: 1 } : {}), ...(atlas.uniforms.uFar ? { TILES: 1 } : {}) }, transparent: glass, depthWrite: !glass,  vertexShader: VOX_COMMON + (staticBatch ? BATCH_VERT : VOX_VERT), fragmentShader: VOX_FRAG, fog: true, polygonOffset: offset !== 0, polygonOffsetFactor: offset, polygonOffsetUnits: offset * 4 });
  const mesh = new THREE.Mesh(geometry, material); mesh.frustumCulled = false;
  const object = new THREE.Group(); if (faces.count) object.add(mesh);
  const inv = new THREE.Matrix4(), o = new THREE.Vector3(), d = new THREE.Vector3();
  const slab = (ox, oy, oz, dx, dy, dz, cx, cy, cz, h) => {          // ray vs axis-aligned cube: entry t or null
    let t0 = -Infinity, t1 = Infinity;
    for (const [oo, dd, cc] of [[ox, dx, cx], [oy, dy, cy], [oz, dz, cz]]) {
      if (Math.abs(dd) < 1e-12) { if (Math.abs(oo - cc) > h) return null; continue; }
      let a = (cc - h - oo) / dd, b = (cc + h - oo) / dd; if (a > b) [a, b] = [b, a];
      t0 = Math.max(t0, a); t1 = Math.min(t1, b); if (t0 > t1) return null;
    }
    return t1 > 0 ? t0 : null;
  };
  const api = {
    object, mesh, uniforms, items, atlas, shape: 'voxels', round: 0, look: 'mosaic',
    updateVisibility(camera, sharp) { faces.update?.(camera, object, sharp); },
    pick(worldRay, maxDistance = Infinity) {
      object.updateWorldMatrix(true, false); inv.copy(object.matrixWorld).invert();
      const lo = worldRay.origin.clone().applyMatrix4(inv), ld = worldRay.origin.clone().add(worldRay.direction).applyMatrix4(inv).sub(lo);
      let best = null;
      for (let i = 0; i < n; i++) {
        const it = items[i], s = it.size; if (hidden[i]) continue; if (it.fx && it.fx[0] < 0.05) continue;      /* drawn away entirely: not in the way of what is behind it */
        o.set((lo.x - it.position[0]) / s, (lo.y - it.position[1]) / s, (lo.z - it.position[2]) / s); d.copy(ld).divideScalar(s);
        const tb = slab(o.x, o.y, o.z, d.x, d.y, d.z, 0, 0, 0, 1); if (tb === null || tb >= maxDistance || (best && tb >= best.distance)) continue;
        const { g, cells } = it.vox, h = 1 / g;
        for (let k = 0; k < cells.length; k += 4) {
          const t = slab(o.x, o.y, o.z, d.x, d.y, d.z, (cells[k] + .5) * 2 * h - 1, (cells[k + 1] + .5) * 2 * h - 1, (cells[k + 2] + .5) * 2 * h - 1, h);
          if (t === null || t <= 0 || t >= maxDistance || (best && t >= best.distance)) continue;
          best = { index: i, id: it.id, item: it, distance: t, local: o.clone().addScaledVector(d, t) };
        }
      }
      if (best) best.point = worldRay.origin.clone().addScaledVector(worldRay.direction, best.distance);
      return best;
    },
    containerAt(point, margin = 1, skip = -1) {
      for (let i = 0; i < n; i++) { if (i === skip) continue; const it = items[i], s = it.size * margin;
        if (Math.abs(point.x - it.position[0]) < s && Math.abs(point.y - it.position[1]) < s && Math.abs(point.z - it.position[2]) < s) {
          const { g, cells } = it.vox, q = v => Math.floor(((v / it.size) + 1) / 2 * g), x = q(point.x - it.position[0]), y = q(point.y - it.position[1]), z = q(point.z - it.position[2]);
          for (let k = 0; k < cells.length; k += 4) if (Math.abs(cells[k] - x) <= 1 && Math.abs(cells[k + 1] - y) <= 1 && Math.abs(cells[k + 2] - z) <= 1) return i;
        } }
      return -1;
    },
    /** move item i by (x, y, z) from where it was built: arr is flat xyz per item */
    setOffsets(arr) { for (let i = 0; i < n; i++) { offsets[i * 4] = arr[i * 3]; offsets[i * 4 + 1] = arr[i * 3 + 1]; offsets[i * 4 + 2] = arr[i * 3 + 2]; } offTex.needsUpdate = true; },
    /** how solid item i is drawn (0..1) and whether it is lit; also kept on the item, so a copy of it (hero) looks the same */
    setFx(i, alpha, lit) { items[i].fx = [alpha, lit]; faces.setFx(i, alpha, lit); },
    /** every face of item i shimmers (-1: none) */
    setHot(i) { uniforms.uHot.value = i; if (i >= 0) uniforms.uShimmer.value = 14 / Math.max(1e-6, items[i].size); },
    /** shells only (item.vox.pad): is a unit-space point inside the shell or in its skin? Flood-fills the outside once per item.
     *  A shell with a `room` (item.vox.room: a second, larger shell around the same leaves) is asked about its room: what
     *  you see from outside is tight on the cubes, where you are once inside has air around them. */
    contains: items.some(it => it.vox.pad) ? (i, u) => {
      const v0 = items[i].vox; if (!v0.pad) return Math.max(Math.abs(u.x), Math.abs(u.y), Math.abs(u.z)) <= 1;
      const v = v0.room || v0, G = v.g, shift = v0.room ? v.pad - v0.pad : 0;
      if (!v.outside) {
        const skin = new Uint8Array(G * G * G), out = new Uint8Array(G * G * G), at = (x, y, z) => (x * G + y) * G + z;
        for (let k = 0; k < v.cells.length; k += 4) skin[at(v.cells[k], v.cells[k + 1], v.cells[k + 2])] = 1;
        const stack = [];
        for (let a = 0; a < G; a++) for (let b = 0; b < G; b++) for (const [x, y, z] of [[0, a, b], [G - 1, a, b], [a, 0, b], [a, G - 1, b], [a, b, 0], [a, b, G - 1]]) if (!skin[at(x, y, z)] && !out[at(x, y, z)]) { out[at(x, y, z)] = 1; stack.push(x, y, z); }
        while (stack.length) { const z = stack.pop(), y = stack.pop(), x = stack.pop();
          for (const [dx, dy, dz] of [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]) { const X = x + dx, Y = y + dy, Z = z + dz;
            if (X < 0 || Y < 0 || Z < 0 || X >= G || Y >= G || Z >= G || skin[at(X, Y, Z)] || out[at(X, Y, Z)]) continue; out[at(X, Y, Z)] = 1; stack.push(X, Y, Z); } }
        v.outside = out;
      }
      // unit space spans the drawn shell's grid; the room's grid is the same cells with a wider margin
      const q = t => Math.floor((t + 1) / 2 * v0.g) + shift, x = q(u.x), y = q(u.y), z = q(u.z);
      if (x < 0 || y < 0 || z < 0 || x >= G || y >= G || z >= G) return false;
      return !v.outside[(x * G + y) * G + z];
    } : null,
    setHidden(i, value) { hidden[i] = value ? 1 : 0; faces.hide?.(i, value); },
    matrixOf: (i, out = new THREE.Matrix4()) => itemMatrix(items[i], out),
    /** The transition's shells: the outer one is this item's voxels (they melt from the entry point); there is no inner wall. */
    hero(i, { side: heroSide = THREE.FrontSide, atlas: heroAtlas = atlas } = {}) {
      const ai = tileOf ? tileOf(items[i], i) : atlas.indexOf(items[i].id);
      const back = heroSide === THREE.BackSide;                // a shell keeps its wall once you are inside it; loose voxels do not
      // the wall you are inside is the room, when there is one: the same centre, a grid with a wider margin
      const room = back && items[i].vox.room, it = room ? { ...items[i], size: items[i].size * room.g / items[i].vox.g, vox: room } : items[i];
      return createVoxels({ items: [it], atlas: heroAtlas, tileOf: () => (ai < 0 ? i : ai), empty: back && !items[i].vox.pad, offset: back ? 2 : 0, glass: back });
    },
    dispose() { geometry.dispose(); material.dispose(); offTex.dispose(); faces.texture?.dispose(); },
  };
  return api;
}

function hitBox(o, d) {
  let t0 = -Infinity, t1 = Infinity;
  for (const k of ['x', 'y', 'z']) {
    if (Math.abs(d[k]) < 1e-12) { if (Math.abs(o[k]) > 1) return null; continue; }
    let a = (-1 - o[k]) / d[k], b = (1 - o[k]) / d[k]; if (a > b) [a, b] = [b, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, b); if (t0 > t1) return null;
  }
  return t0 > 0 ? t0 : null;
}
function hitSphere(o, d) {
  const a = d.dot(d), b = o.dot(d), c = o.dot(o) - 1, h = b * b - a * c;
  if (h < 0) return null; const t = (-b - Math.sqrt(h)) / a;
  return t > 0 ? t : null;
}

const BILLBOARD_VERT = /* glsl */`
attribute vec3 aCenter; attribute float aSize, aTile, aPhase;
uniform float uTime, uSizeScale; varying vec2 vUv; varying float vViewZ; flat varying float vTile, vPhase;
void main(){
  vec3 c = aCenter; c.y += sin(uTime * .6 + aPhase * 6.283) * aSize * .12 * FLOAT_AMOUNT;
  vec4 view = modelViewMatrix * vec4(c, 1.);
  float s = aSize * uSizeScale * length(modelMatrix[0].xyz);
  view.xy += position.xy * s; vViewZ = -view.z; vUv = position.xy + .5; vTile = aTile; vPhase = aPhase;
  gl_Position = projectionMatrix * view;
}`;

function billboardMesh(n, attrs, material) {
  const g = new THREE.InstancedBufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-.5, -.5, 0, .5, -.5, 0, .5, .5, 0, -.5, .5, 0]), 3));
  g.setIndex([0, 1, 2, 0, 2, 3]);
  for (const [name, arr, size] of attrs) g.setAttribute(name, new THREE.InstancedBufferAttribute(arr, size));
  g.instanceCount = n;
  const mesh = new THREE.Mesh(g, material); mesh.frustumCulled = false; return mesh;
}

/** Floating thumbnail billboards inside each container (glass-cube look). One draw call, 2 triangles per sprite. */
export function createSprites({ items, atlas, perItem = 8, size = 0.3, spread = 0.62, tileOf }) {
  const n = items.length * perItem, center = new Float32Array(n * 3), sz = new Float32Array(n), tile = new Float32Array(n), phase = new Float32Array(n);
  let s = 12345; const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const m = new THREE.Matrix4(), v = new THREE.Vector3(), cells = atlas.n * atlas.n;
  items.forEach((it, i) => {
    itemMatrix(it, m); let ai = tileOf ? tileOf(it, i) : atlas.indexOf(it.id); if (ai < 0) ai = i;
    for (let k = 0; k < perItem; k++) {
      const j = i * perItem + k;
      v.set((rnd() * 2 - 1) * spread, (rnd() * 2 - 1) * spread, (rnd() * 2 - 1) * spread).applyMatrix4(m);
      center.set([v.x, v.y, v.z], j * 3); sz[j] = it.size * size * (0.8 + rnd() * 0.5);
      tile[j] = atlas.firstBlock(ai) * 4096 + ((k * 7 + i) % cells); phase[j] = rnd();
    }
  });
  const material = new THREE.ShaderMaterial({
    uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms, uTime: { value: 0 }, uSizeScale: { value: 1 } },
    defines: { FLOAT_AMOUNT: '1.' }, fog: true, vertexShader: BILLBOARD_VERT,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec2 vUv; varying float vViewZ; flat varying float vTile; ${ATLAS_GLSL}
      void main(){ float tile = floor(vTile + .5), block = floor((tile + .5) / 4096.), cell = tile - block * 4096.;
        float crow = floor((cell + .5) / uCells); vec2 ij = vec2(cell - crow * uCells, crow); vec2 uv = vec2(vUv.x, 1. - vUv.y);
        vec2 e = min(uv, 1. - uv); if (min(e.x, e.y) < .0) discard; float lod;
        vec3 col = atlasBlock(block, (ij + uv) / uCells, dFdx(uv) / uCells, dFdy(uv) / uCells, lod).rgb;
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ));
        gl_FragColor = vec4(col, 1.);
        #include <colorspace_fragment>
      }`,
  });
  const mesh = billboardMesh(n, [['aCenter', center, 3], ['aSize', sz, 1], ['aTile', tile, 1], ['aPhase', phase, 1]], material);
  return { object: mesh, uniforms: material.uniforms, dispose() { mesh.geometry.dispose(); material.dispose(); } };
}

/** Warm motes inside containers: count per container grows with log(count) (density cue). One Points draw. */
export function createMotes({ items, min = 6, max = 60, spread = 0.8, color = [1.0, 0.74, 0.36], round = 1 }) {
  const logs = items.map(it => Math.log10(Math.max(1, it.count || 1))), lo = Math.min(...logs), hi = Math.max(...logs, lo + 1e-6);
  const per = logs.map(l => Math.round(min + (max - min) * ((l - lo) / (hi - lo)) ** 1.5));
  const n = per.reduce((a, b) => a + b, 0), pos = new Float32Array(n * 3), phase = new Float32Array(n), sz = new Float32Array(n);
  let s = 777, j = 0; const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const m = new THREE.Matrix4(), v = new THREE.Vector3();
  items.forEach((it, i) => {
    itemMatrix(it, m);
    for (let k = 0; k < per[i]; k++, j++) {
      do v.set(rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1); while (round > 0.5 && v.lengthSq() > 1);
      v.multiplyScalar(spread).applyMatrix4(m); pos.set([v.x, v.y, v.z], j * 3); phase[j] = rnd(); sz[j] = it.size * (0.05 + rnd() * 0.05);
    }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aPhase', new THREE.BufferAttribute(phase, 1)); g.setAttribute('aSize', new THREE.BufferAttribute(sz, 1));
  const material = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    uniforms: { uTime: { value: 0 }, uColor: { value: new THREE.Color(...color) }, uPx: { value: 600 } },
    vertexShader: `attribute float aPhase, aSize; uniform float uTime, uPx; varying float vGlow;
      void main(){ vec3 p = position; p.y += sin(uTime * .5 + aPhase * 6.283) * aSize * 2.; p.x += cos(uTime * .37 + aPhase * 9.) * aSize * 2.;
        vec4 view = modelViewMatrix * vec4(p, 1.); gl_Position = projectionMatrix * view;
        gl_PointSize = clamp(aSize * length(modelMatrix[0].xyz) * uPx / max(.1, -view.z), 1., 48.);
        vGlow = .55 + .45 * sin(uTime * 1.3 + aPhase * 40.); }`,
    fragmentShader: `uniform vec3 uColor; varying float vGlow; void main(){ float r = length(gl_PointCoord - .5) * 2.; if (r > 1.) discard;
        float a = pow(1. - r, 2.) * vGlow; gl_FragColor = vec4(uColor * a, a);
        #include <colorspace_fragment>
      }`,
  });
  const points = new THREE.Points(g, material); points.frustumCulled = false;
  return { object: points, uniforms: material.uniforms, count: n, dispose() { g.dispose(); material.dispose(); } };
}

/** Camera-facing impostor discs: mosaic on a faked sphere with a soft edge. 2 triangles per container, one draw. */
export function createImpostors({ items, atlas, tileOf }) {
  const n = items.length, center = new Float32Array(n * 3), sz = new Float32Array(n), tile = new Float32Array(n), phase = new Float32Array(n);
  const logs = items.map(it => Math.log10(Math.max(1, it.count || 1))), lo = Math.min(...logs), hi = Math.max(...logs, lo + 1e-6);
  items.forEach((it, i) => { let ai = tileOf ? tileOf(it, i) : atlas.indexOf(it.id); if (ai < 0) ai = i;
    center.set(it.position, i * 3); sz[i] = it.size * 2.5; tile[i] = atlas.firstBlock(ai); phase[i] = (logs[i] - lo) / (hi - lo); });
  const material = new THREE.ShaderMaterial({
    uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms, uTime: { value: 0 }, uSizeScale: { value: 1 } },
    defines: { FLOAT_AMOUNT: '0.' }, fog: true, transparent: true, depthWrite: false, vertexShader: BILLBOARD_VERT,
    fragmentShader: /* glsl */`uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec2 vUv; varying float vViewZ; flat varying float vTile, vPhase; ${ATLAS_GLSL}
      void main(){ vec2 p = (vUv - .5) * 2.5; float r = length(p); if (r > 1.25) discard;
        float z = sqrt(max(0., 1. - min(r, 1.) * min(r, 1.)));
        vec2 uv = p / (1. + z) * .92 + .5; uv.y = 1. - uv.y; float lod;       // stereographic-ish bulge reads as a ball
        vec3 col = atlasBlock(vTile, clamp(uv, 0., 1.), dFdx(uv), dFdy(uv), lod).rgb;
        col *= .55 + .45 * max(dot(normalize(vec3(p, z)), normalize(vec3(-.45, .75, .5))), 0.);
        float rim = pow(1. - z, 2.5); col += vec3(1., .72, .36) * rim * (.2 + .7 * vPhase);
        float a = 1. - smoothstep(.93, 1.02, r);
        float halo = (1. - smoothstep(1., 1.25, r)) * (1. - a) * (.12 + .4 * vPhase);
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ));
        gl_FragColor = vec4(mix(vec3(1., .72, .36), col, a), max(a, halo) * (1. - .6 * smoothstep(fogNear, fogFar, vViewZ) * (1. - a)));
        #include <colorspace_fragment>
      }`,
  });
  const mesh = billboardMesh(n, [['aCenter', center, 3], ['aSize', sz, 1], ['aTile', tile, 1], ['aPhase', phase, 1]], material);
  return { object: mesh, uniforms: material.uniforms, dispose() { mesh.geometry.dispose(); material.dispose(); } };
}
