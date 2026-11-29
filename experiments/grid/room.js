/** room: a block's interior for the GRID prototype. Wraps the shared createInterior (one camera-facing tile per
 *  leaf cell) so the shared enter-transition can drive it, and adds what is specific to this track:
 *    - sharp cards: real 256 px BL thumbnails range-fetched for the nearest leaves, drawn over their atlas tile
 *    - portals: a faint window in each wall that has a neighbouring block, showing that block's mosaic
 *    - a hover ring, and picking helpers (leaf under a ray, portal under a ray, camera's cell)
 *  Everything extra hangs off interior.object, so it inherits the transition's transforms. */
import * as THREE from 'three';
import { createInterior } from 'shared/interior.js';
import { ATLAS_GLSL } from 'shared/thumb-atlas.js';
import { patchSharedMaterial } from './shared-fixes.js';
import { loadBlock, loadLeafAtlas, fetchThumb, thumbRef } from './world.js';

const INNER = 0.86;                      // interior radius as a fraction of the block (shared default)
const WALL = 1 / INNER;                  // the block's wall in interior units
const SHARP_SLOTS = 14, SHARP_CACHE = 60, SHARP_PARALLEL = 4;
const AXES = [[0, 1], [0, -1], [1, 1], [1, -1], [2, 1], [2, -1]];

/**
 * @param {object} o
 * @param {World} o.world   from loadWorld()
 * @param {object} o.block  top.json block
 * @param {Atlas} o.topAtlas  the top-level atlas (portals sample the neighbours' tiles from it)
 * @param {object} o.knobs  { leafSize, placement, tilePx, portals, sharp }
 */
export async function createRoom({ world, block, topAtlas, knobs }) {
  const [I, atlas] = await Promise.all([loadBlock(world, block.id), loadLeafAtlas(world, block, knobs.tilePx)]);
  const { L, g } = I;
  // leaf positions: the cell centre on the g³ inner grid, blended toward the mean of the leaf's images ("map")
  const positions = new Float32Array(L * 3), counts = new Uint32Array(L);
  for (let l = 0; l < L; l++) {
    const a = I.start[l], b = I.start[l + 1]; counts[l] = b - a;
    for (let k = 0; k < 3; k++) {
      const centre = (I.cell[l * 3 + k] + 0.5) / g * 2 - 1;
      let mean = 0; for (let i = a; i < b; i++) mean += I.xyz[i * 3 + k]; mean = b > a ? mean / (b - a) / 32767 : centre;
      positions[l * 3 + k] = centre + (mean - centre) * knobs.placement;
    }
  }
  const cellSize = 2 / g;
  const interior = createInterior({ positions, atlas, size: cellSize * knobs.leafSize, inner: INNER, motes: 160 + Math.min(240, L) });
  patchSharedMaterial(interior.object.children[0].material);          // leaf tiles: same tile-index rounding (shared-fixes.js)
  const extras = new THREE.Group(); interior.object.add(extras);
  const reveal = interior.uniforms.uReveal;

  // ---- portals: neighbours beyond the walls -------------------------------------------------------------
  const portals = [];
  const portalGeo = new THREE.PlaneGeometry(2, 2);
  for (const [axis, dir] of AXES) {
    const nb = world.neighbour(block, axis, dir); if (!nb) continue;
    const material = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      uniforms: { ...topAtlas.uniforms, uTile: { value: nb.id }, uTint: { value: new THREE.Color(nb.color) }, uReveal: reveal, uTime: interior.uniforms.uTime,
        uWarm: { value: 0 }, uHover: { value: 0 }, uStrength: { value: 1 } },
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
      fragmentShader: /* glsl */`uniform float uTile, uReveal, uTime, uWarm, uHover, uStrength; uniform vec3 uTint; varying vec2 vUv; ${ATLAS_GLSL}
        void main(){ vec2 uv = vec2(vUv.x, 1. - vUv.y); float lod;
          vec3 col = atlasBlock(uTile, uv, dFdx(uv), dFdy(uv), lod).rgb;
          vec2 q = abs(vUv - .5) * 2.; float r = max(q.x, q.y);
          float body = 1. - smoothstep(.72, 1., r);                               // soft window, no hard frame
          float rim = smoothstep(.62, .86, r) * (1. - smoothstep(.86, 1., r));
          col = mix(col * uTint * 1.6, col, .4) * (.8 + .25 * uHover);
          vec3 glow = mix(vec3(.55, .62, .95), vec3(1., .66, .28), uWarm) * (.35 + .65 * uWarm * (.75 + .25 * sin(uTime * 3.))) ;
          col += glow * rim * (.9 + uHover);
          float a = (body * (.55 + .2 * uHover + .2 * uWarm) + rim * (.45 + .45 * uWarm)) * smoothstep(.75, 1., uReveal) * uStrength;
          gl_FragColor = vec4(col, a);
          #include <colorspace_fragment>
        }`,
    });
    const mesh = new THREE.Mesh(portalGeo, material); mesh.frustumCulled = false; mesh.renderOrder = 5;
    const p = [0, 0, 0]; p[axis] = dir * (WALL - 0.012); mesh.position.fromArray(p); mesh.scale.setScalar(0.74);
    if (axis === 0) mesh.rotation.y = -dir * Math.PI / 2; else if (axis === 1) mesh.rotation.x = dir * Math.PI / 2; else if (dir > 0) mesh.rotation.y = Math.PI;
    extras.add(mesh);
    portals.push({ axis, dir, block: nb, mesh, uniforms: material.uniforms });
  }

  // ---- sharp cards: real thumbnails for the nearest leaves ---------------------------------------------
  const cardGeo = new THREE.PlaneGeometry(1, 1);
  const cardMat = () => new THREE.ShaderMaterial({
    uniforms: { ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog), uMap: { value: null }, uAspect: { value: 1 }, uSize: interior.uniforms.uSize, uFade: { value: 0 }, uGlow: { value: 0 } },
    fog: true, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -6,
    vertexShader: /* glsl */`uniform float uSize; varying vec2 vUv; varying float vViewZ;
      void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
        view.xy += position.xy * uSize * 1.04 * length(modelMatrix[0].xyz); vUv = uv; vViewZ = -view.z;
        gl_Position = projectionMatrix * view; }`,
    fragmentShader: /* glsl */`uniform sampler2D uMap; uniform float uAspect, uFade, uGlow; uniform vec3 fogColor; uniform float fogNear, fogFar; varying vec2 vUv; varying float vViewZ;
      void main(){ vec2 q = abs(vUv - .5) - .42; if (length(max(q, 0.)) > .08) discard;
        if (uFade < .5) discard;
        vec2 uv = vUv - .5; if (uAspect > 1.) uv.y *= uAspect; else uv.x /= uAspect;       // letterbox: the whole picture, true shape
        vec2 e = abs(uv); vec3 paper = vec3(.62, .56, .43);
        vec3 col = (e.x < .46 && e.y < .46) ? texture2D(uMap, uv / .92 + .5).rgb : paper;
        float edge = max(abs(vUv.x - .5), abs(vUv.y - .5));
        col = mix(col, vec3(1., .72, .4), smoothstep(.465, .5, edge) * (.35 + .65 * uGlow));
        col = mix(col, fogColor, smoothstep(fogNear, fogFar, vViewZ) * .85);
        gl_FragColor = vec4(col, 1.);
        #include <colorspace_fragment>
      }`,
  });
  const slots = Array.from({ length: SHARP_SLOTS }, () => { const m = new THREE.Mesh(cardGeo, cardMat()); m.frustumCulled = false; m.visible = false; extras.add(m); return { mesh: m, leaf: -1 }; });
  const cache = new Map();            // leaf -> { texture, aspect, used } | { pending: true }
  const abort = new AbortController();
  let inflight = 0, sharpBytes = 0, sharpCount = 0, disposed = false, clock = 0, nextScan = 0;
  async function loadSharp(l) {
    cache.set(l, { pending: true }); inflight++;
    try {
      const blob = await fetchThumb(world, thumbRef(I, I.repIndex[l]), abort.signal);
      const bmp = await createImageBitmap(blob, { imageOrientation: 'flipY' });
      if (disposed) { bmp.close?.(); return; }
      const texture = new THREE.Texture(bmp); texture.flipY = false; texture.colorSpace = THREE.SRGBColorSpace;
      texture.generateMipmaps = true; texture.minFilter = THREE.LinearMipmapLinearFilter; texture.needsUpdate = true;
      cache.set(l, { texture, aspect: bmp.width / bmp.height, used: clock }); sharpBytes += blob.size; sharpCount++;
      if (cache.size > SHARP_CACHE) {                                         // drop the least recently shown
        let old = -1, t = Infinity; for (const [k, v] of cache) if (v.texture && v.used < t && !slots.some(s => s.leaf === k)) { old = k; t = v.used; }
        if (old >= 0) { cache.get(old).texture.dispose(); cache.delete(old); }
      }
    } catch (err) { cache.delete(l); if (err.name !== 'AbortError') console.warn('sharp thumbnail unavailable for leaf', l, err.message); }
    finally { inflight--; }
  }
  const local = new THREE.Vector3(), inv = new THREE.Matrix4(), near = [];
  function scanSharp(camera, pxPerUnit) {
    cameraLocal(camera, local);
    const reach = interior.uniforms.uSize.value * pxPerUnit / 72;   // distance (interior units) inside which a tile is over 72 px on screen
    near.length = 0;
    for (let l = 0; l < L; l++) {
      const dx = positions[l * 3] - local.x, dy = positions[l * 3 + 1] - local.y, dz = positions[l * 3 + 2] - local.z, d = Math.hypot(dx, dy, dz);
      if (d < reach) near.push([d, l]);
    }
    near.sort((a, b) => a[0] - b[0]); near.length = Math.min(near.length, SHARP_SLOTS);
    const want = new Set(near.map(x => x[1]));
    for (const s of slots) if (s.leaf >= 0 && !want.has(s.leaf)) { s.leaf = -1; s.mesh.visible = false; }
    for (const [, l] of near) {
      const c = cache.get(l);
      if (!c) { if (inflight < SHARP_PARALLEL) loadSharp(l); continue; }
      if (!c.texture) continue;
      c.used = clock;
      if (slots.some(s => s.leaf === l)) continue;
      const s = slots.find(x => x.leaf < 0); if (!s) break;
      s.leaf = l; s.mesh.position.set(positions[l * 3], positions[l * 3 + 1], positions[l * 3 + 2]);
      const u = s.mesh.material.uniforms; u.uMap.value = c.texture; u.uAspect.value = c.aspect; u.uFade.value = 1; s.mesh.visible = true;
    }
  }
  function cameraLocal(camera, out) {
    interior.object.updateWorldMatrix(true, false); inv.copy(interior.object.matrixWorld).invert();
    return out.copy(camera.position).applyMatrix4(inv);
  }

  // ---- hover ring -----------------------------------------------------------------------------------------
  const ring = new THREE.Mesh(cardGeo, new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, depthTest: false, uniforms: { uSize: interior.uniforms.uSize, uTime: interior.uniforms.uTime, uColor: { value: new THREE.Color(1, 0.78, 0.45) } },
    vertexShader: `uniform float uSize; varying vec2 vUv; void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
      view.xy += position.xy * uSize * 1.5 * length(modelMatrix[0].xyz); vUv = uv; gl_Position = projectionMatrix * view; }`,
    fragmentShader: `uniform float uTime; uniform vec3 uColor; varying vec2 vUv; void main(){ vec2 q = abs(vUv - .5) * 3.; float d = max(q.x, q.y);
      float a = smoothstep(.98, 1.06, d) * (1. - smoothstep(1.1, 1.32, d)) * (.7 + .3 * sin(uTime * 4.)); if (a < .01) discard; gl_FragColor = vec4(uColor, a);
      #include <colorspace_fragment>
    }`,
  }));
  ring.frustumCulled = false; ring.visible = false; ring.renderOrder = 6; extras.add(ring);

  const ray = { o: new THREE.Vector3(), d: new THREE.Vector3() };
  const room = {
    // --- the interface enter-transition needs (delegated to the shared interior) ---
    object: interior.object, uniforms: interior.uniforms, count: L, inner: INNER, positions,
    setReveal: t => interior.setReveal(t), setHit: p => interior.setHit(p),
    update(dt, time, camera, renderer) {
      interior.update(dt, time, camera, renderer); clock = time;
      if (knobs.sharp && camera && time >= nextScan && reveal.value > 0.99) { nextScan = time + 0.2; scanSharp(camera, interior.uniforms.uPxPerUnit.value); }
      if (!knobs.sharp) for (const s of slots) { s.leaf = -1; s.mesh.visible = false; }
      for (const p of portals) p.mesh.visible = knobs.portals;
    },
    pick: worldRay => interior.pick(worldRay),
    dispose() {
      disposed = true; abort.abort();
      for (const c of cache.values()) c.texture?.dispose();
      for (const s of slots) s.mesh.material.dispose();
      for (const p of portals) p.mesh.material.dispose();
      portalGeo.dispose(); cardGeo.dispose(); ring.material.dispose(); interior.dispose();
    },
    // --- extras ---
    block, data: I, g, counts, portals, wall: WALL, cellSize,
    bytes: { bin: I.bytes, atlas: block.interior[`atlas${knobs.tilePx}Bytes`] || 0, get sharp() { return sharpBytes; }, get sharpCount() { return sharpCount; } },
    cameraLocal,
    /** Chebyshev distance in leaf cells from an interior-space point to a leaf's cell */
    cellsFrom(point, leaf) {
      let d = 0; for (let k = 0; k < 3; k++) { const c = Math.min(g - 1, Math.max(0, Math.floor((point.getComponent(k) + 1) / 2 * g))); d = Math.max(d, Math.abs(c - I.cell[leaf * 3 + k])); }
      return d;
    },
    leafCells: (a, b) => Math.max(Math.abs(I.cell[a * 3] - I.cell[b * 3]), Math.abs(I.cell[a * 3 + 1] - I.cell[b * 3 + 1]), Math.abs(I.cell[a * 3 + 2] - I.cell[b * 3 + 2])),
    leafPosition: (l, out = new THREE.Vector3()) => out.set(positions[l * 3], positions[l * 3 + 1], positions[l * 3 + 2]),
    /** the portal a world ray leaves through, if it hits its window before any leaf would matter */
    pickPortal(worldRay) {
      interior.object.updateWorldMatrix(true, false); inv.copy(interior.object.matrixWorld).invert();
      ray.o.copy(worldRay.origin).applyMatrix4(inv); ray.d.copy(worldRay.origin).add(worldRay.direction).applyMatrix4(inv).sub(ray.o);
      for (const p of portals) {
        const dk = ray.d.getComponent(p.axis); if (dk * p.dir <= 1e-6) continue;
        const t = (p.dir * WALL - ray.o.getComponent(p.axis)) / dk; if (t <= 0) continue;
        let inside = true; for (let k = 0; k < 3; k++) if (k !== p.axis && Math.abs(ray.o.getComponent(k) + ray.d.getComponent(k) * t) > 0.74) inside = false;
        if (inside) return p;
      }
      return null;
    },
    setHover(l) { ring.visible = l >= 0; if (l >= 0) ring.position.set(positions[l * 3], positions[l * 3 + 1], positions[l * 3 + 2]); },
    setLeafSize(f) { interior.uniforms.uSize.value = cellSize * f; },
  };
  return room;
}
