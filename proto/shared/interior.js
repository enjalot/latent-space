/** interior: a sub-world from { positions in [-1,1]^3, atlas tiles } as instanced camera-facing thumbnails.
 *  One draw call for the thumbnails + one Points draw for warm motes. LOD is mips + a minimum on-screen size,
 *  so far images stay visible as coloured dots and near ones resolve.
 *  The reveal animation is built in: every item starts on the container's shell (the point its interior
 *  position projects to) and flies to its place, staggered by distance from the entry point. */
import * as THREE from 'three';
import { ATLAS_GLSL, loadAtlas } from './thumb-atlas.js';

/**
 * @param {object} o
 * @param {ArrayLike<number>} o.positions  flat xyz in [-1,1]^3
 * @param {Atlas} o.atlas                  n=1 atlas: one image per block; item i uses block tiles[i] ?? i
 * @param {number} [o.size=0.05]          thumbnail edge in interior units
 * @param {number} [o.shellRound=0]        0 cube shell, 1 sphere shell (where items start)
 * @param {number} [o.inner=0.86]          interior radius as a fraction of the container (used by enter-transition)
 * @returns {{object, uniforms, count, inner, setReveal(t), setHit(v3), update(dt,time,camera,renderer), pick(ray), dispose()}}
 */
export function createInterior({ positions, atlas, tiles = null, size = 0.05, shellRound = 0, inner = 0.86, motes = 220 }) {
  const n = Math.floor(positions.length / 3);
  const end = new Float32Array(positions), tile = new Float32Array(n), phase = new Float32Array(n);
  for (let i = 0; i < n; i++) { tile[i] = tiles ? tiles[i] : i; phase[i] = (i * 0.61803398875) % 1; }
  const g = new THREE.InstancedBufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-.5, -.5, 0, .5, -.5, 0, .5, .5, 0, -.5, .5, 0]), 3));
  g.setIndex([0, 1, 2, 0, 2, 3]);
  g.setAttribute('aEnd', new THREE.InstancedBufferAttribute(end, 3));
  g.setAttribute('aTile', new THREE.InstancedBufferAttribute(tile, 1));
  g.setAttribute('aPhase', new THREE.InstancedBufferAttribute(phase, 1));
  g.instanceCount = n;
  const uniforms = {
    ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), ...atlas.uniforms,
    uReveal: { value: 1 }, uTime: { value: 0 }, uSize: { value: size }, uSizeStart: { value: size * 1.6 }, uShellRound: { value: shellRound },
    uInner: { value: inner }, uHit: { value: new THREE.Vector3(0, 0, 1) }, uMinPx: { value: 4 }, uPxPerUnit: { value: 800 }, uOpacity: { value: 1 },
  };
  const material = new THREE.ShaderMaterial({
    uniforms, fog: true,
    vertexShader: /* glsl */`
      attribute vec3 aEnd; attribute float aTile, aPhase;
      uniform float uReveal, uTime, uSize, uSizeStart, uShellRound, uInner, uMinPx, uPxPerUnit; uniform vec3 uHit;
      varying vec2 vUv; varying float vViewZ, vFly; flat varying float vTile;
      void main(){
        vec3 a = abs(aEnd); float m = max(max(a.x, a.y), max(a.z, 1e-4));
        vec3 shell = mix(aEnd / m, normalize(aEnd + vec3(1e-5)), uShellRound);        // container unit space
        float delay = distance(shell, uHit) / 3.47 + (aPhase - .5) * .1;
        float s = clamp(uReveal * 2.2 - delay * 1.2, 0., 1.);
        float e = s * s * (3. - 2. * s);
        vec3 p = mix(shell / uInner, aEnd, e);
        p += cross(normalize(shell), vec3(.3, 1., .2)) * sin(e * 3.14159) * .18;       // a little arc on the way in
        p += vec3(sin(uTime * .5 + aPhase * 6.283), cos(uTime * .43 + aPhase * 9.), sin(uTime * .37 + aPhase * 4.)) * .006 * e;
        vec4 view = modelViewMatrix * vec4(p, 1.);
        float scale = length(modelMatrix[0].xyz);
        float sz = mix(uSizeStart, uSize, e) * scale * step(.0005, s);
        sz = max(sz, step(.0005, s) * uMinPx * max(.1, -view.z) / uPxPerUnit);
        view.xy += position.xy * sz;
        vUv = position.xy + .5; vTile = aTile; vViewZ = -view.z; vFly = sin(e * 3.14159);
        gl_Position = projectionMatrix * view;
      }`,
    fragmentShader: /* glsl */`
      uniform vec3 fogColor; uniform float fogNear, fogFar, uOpacity; varying vec2 vUv; varying float vViewZ, vFly; flat varying float vTile;
      ${ATLAS_GLSL}
      void main(){
        vec2 uv = vec2(vUv.x, 1. - vUv.y); vec2 q = abs(vUv - .5) - .42; 
        if (length(max(q, 0.)) > .08) discard;                                       // rounded corners
        float lod; vec3 col = atlasBlock(vTile, uv, dFdx(uv), dFdy(uv), lod).rgb;
        col += vec3(1., .7, .4) * vFly * .35;                                         // glows while it flies
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ) * .85);
        gl_FragColor = vec4(col, 1.);
        #include <colorspace_fragment>
      }`,
  });
  const mesh = new THREE.Mesh(g, material); mesh.frustumCulled = false;
  const object = new THREE.Group(); object.add(mesh);
  // warm motes: the inside is alive
  let s = 4242; const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const mp = new Float32Array(motes * 3), mph = new Float32Array(motes);
  for (let i = 0; i < motes; i++) { mp.set([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1], i * 3); mph[i] = rnd(); }
  const mg = new THREE.BufferGeometry(); mg.setAttribute('position', new THREE.BufferAttribute(mp, 3)); mg.setAttribute('aPhase', new THREE.BufferAttribute(mph, 1));
  const moteMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { uTime: uniforms.uTime, uReveal: uniforms.uReveal, uPxPerUnit: uniforms.uPxPerUnit },
    vertexShader: `attribute float aPhase; uniform float uTime, uPxPerUnit; varying float vG;
      void main(){ vec3 p = position + vec3(sin(uTime * .3 + aPhase * 6.), cos(uTime * .24 + aPhase * 9.), sin(uTime * .2 + aPhase * 3.)) * .05;
        vec4 view = modelViewMatrix * vec4(p, 1.); gl_Position = projectionMatrix * view;
        gl_PointSize = clamp(.012 * length(modelMatrix[0].xyz) * uPxPerUnit / max(.1, -view.z), 1., 22.); vG = .5 + .5 * sin(uTime * 1.1 + aPhase * 30.); }`,
    fragmentShader: `uniform float uReveal; varying float vG; void main(){ float r = length(gl_PointCoord - .5) * 2.; if (r > 1.) discard;
        float a = pow(1. - r, 2.) * vG * .7 * smoothstep(.3, 1., uReveal); gl_FragColor = vec4(vec3(1., .72, .42) * a, a);
        #include <colorspace_fragment>
      }`,
  });
  const motePoints = new THREE.Points(mg, moteMat); motePoints.frustumCulled = false; if (motes) object.add(motePoints);
  const v = new THREE.Vector3(), invM = new THREE.Matrix4();
  return {
    object, uniforms, count: n, inner, positions: end,
    setReveal(t) { uniforms.uReveal.value = t; },
    setHit(p) { uniforms.uHit.value.copy(p); },
    update(dt, time, camera, renderer) {
      uniforms.uTime.value = time;
      if (camera && renderer) uniforms.uPxPerUnit.value = renderer.domElement.height / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
    },
    /** Ray (world) -> { index, distance } of the nearest thumbnail the ray passes through, or null. */
    pick(worldRay) {
      object.updateWorldMatrix(true, false); invM.copy(object.matrixWorld).invert();
      const o = worldRay.origin.clone().applyMatrix4(invM), d = worldRay.origin.clone().add(worldRay.direction).applyMatrix4(invM).sub(o);
      const len = d.length(); d.divideScalar(len); let best = null; const r = uniforms.uSize.value * 0.6;
      for (let i = 0; i < n; i++) {
        v.set(end[i * 3] - o.x, end[i * 3 + 1] - o.y, end[i * 3 + 2] - o.z); const t = v.dot(d);
        if (t <= 0 || (best && t >= best.t)) continue;
        if (v.lengthSq() - t * t < r * r) best = { index: i, t };
      }
      return best ? { index: best.index, distance: best.t / len } : null;
    },
    dispose() { g.dispose(); material.dispose(); mg.dispose(); moteMat.dispose(); atlas.dispose?.(); },
  };
}

/** Load one of the render-lab test interiors: JSON { positions, atlas:{image,...} } next to its WebP. */
export async function loadInteriorBundle(url, options = {}) {
  const base = new URL(url, location.href);
  const data = await (await fetch(base)).json();
  const atlas = await loadAtlas({ index: { ...data.atlas, ids: null }, base: base.href }, { anisotropy: 2 });
  if (options.spread !== false) data.positions = spreadPositions(data.positions);
  return Object.assign(createInterior({ positions: data.positions, atlas, ...options }), { data });
}

/** Fill the volume: scale so the 85th-percentile coordinate sits at 0.7, then soft-clip into (-1,1). Keeps the map's shape. */
export function spreadPositions(positions, target = 0.62) {
  const mags = Array.from(positions, Math.abs).sort((a, b) => a - b), k = target / Math.max(1e-6, mags[Math.floor(mags.length * 0.85)]);
  return Array.from(positions, v => { const x = v * k, a = Math.abs(x); return a < 0.7 ? x : Math.sign(x) * (0.7 + 0.28 * Math.tanh((a - 0.7) / 0.28)); });
}
