/** top: the whole top level of the CLUSTER track, present from the first frame (top.json + one atlas).
 *  Layers, all inside one Group so the shared enter-transition can scale / hide them together:
 *    solid      every cluster as a mosaic shape (shared createContainers, one draw)            mid look
 *    lanterns   a coloured glow per cluster that takes over as fog swallows the shape          far look
 *    membrane   a rim-lit shell that lifts off the surface + drifting sparks when you are near  near "cell" look
 *    sharp      (knob) the nearest few shapes re-skinned with their own 8×8 mosaic              near, on demand
 *    links      constellation lines to each cluster's most similar clusters; the aimed one's kin light up
 *    wilderness (EVoC bundle) motes as bubbles of drifting pictures and stray lights instead of solid cells
 *  Owns picking and the facades the transition needs. Does not own the camera, the HUD or any DOM. */
import * as THREE from 'three';
import { createContainers, createHulls, createVoxels, createSprites, createMotes } from 'shared/containers.js';
import { loadMosaic, mosaicNow, palette } from './world.js';
import { createMapLayers } from './maplayer.js';
import { createSignposts } from './signposts.js';
import { spaceItems } from './spacing.js';
import { TIER, tierConfig, nearNow, createNearSigns } from './tiles.js';

const ROUNDED_HALF = 0.887;          // rounded cube half-extent ÷ sphere radius at roughly equal volume
const MOTE_SPRITES = 9;
const SHARP_MAX = tierConfig ? tierConfig.sharp : 10, NEAR_MAX = 8;

export function createTop({ world, atlas, faceAtlas = null, state, onError }) {
  const object = new THREE.Group();
  const S = state.spread;
  // layout 'map': every cluster sits where its core is in the original map of all images, so it is drawn as that core's hull
  // layouts: 'packed' the bundle's spaced layout; 'map' true places in the original map (shapes may overlap);
  // 'spaced' starts from the map places and pushes shapes apart until none touch
  const onMap = state.layout !== 'packed' && !!world.hulls, mapped = state.layout === 'map' && onMap;
  const wrap = state.shape === 'wrap' && !!world.wraps, vox = wrap || (state.shape === 'voxels' && !!world.shapes), hull = state.shape === 'hull' && !!world.hulls;
  const ellipsoid = state.shape === 'ellipsoid';
  const shapeArg = vox ? 'voxels' : hull ? 'hull' : state.shape === 'rounded' ? 'rounded' : state.shape === 'blob' ? 'blob' : 'sphere';
  // size by population: every image gets the same volume, so a cluster's volume is its image count.
  // The volume per image is set so the whole world has the volume of the bundle's own spheres.
  const meanR = Math.cbrt(world.clusters.reduce((a, c) => a + 4.19 * c.radius ** 3, 0) / world.clusters.length / 4.19);
  const perImage = world.clusters.reduce((a, c) => a + 4.19 * c.radius ** 3, 0) / world.clusters.reduce((a, c) => a + c.count, 0);
  const dust = state.wild === 'dust';
  const colors = palette(world, state.palette), mono = state.palette === 'mono';
  const most = Math.max(...world.clusters.map(c => c.count));
  // one factory for every shape layer, so hulls and the instanced shapes are interchangeable below
  const fogScale = { value: 1 };        // > 1 while you are inside a cluster, so the clusters beyond its walls are not lost in the room's fog
  const shapes = o => (o.shape === 'sphere' ? createContainers(o) : vox ? createVoxels({ ...o, uniforms: { ...(o.uniforms || {}), uFogScale: fogScale } }) : hull ? createHulls(o) : createContainers(o));
  // voxel faces come from the 64-image face atlas (cell = cluster index); everything else from the 16-image top atlas (cell = cluster id)
  const vatlas = vox && faceAtlas ? faceAtlas : atlas;

  function itemOf(c, asMote) {
    const h = world.hulls?.[c.index];
    const byCount = Math.cbrt(c.count * perImage / 4.19);            // radius of a sphere holding this many images
    // population: volume = images. equal: every cluster the same. footprint: how far its core spreads in the original map.
    const r = (state.sizing === 'equal' ? meanR : state.sizing === 'footprint' && h ? Math.min(3 * meanR, Math.max(0.35 * meanR, h.r)) : byCount) * S * state.size;
    const position = onMap ? [h.c[0] * S, h.c[1] * S, h.c[2] * S] : [c.pos[0] * S, c.pos[1] * S, c.pos[2] * S];
    // glow = how much is inside: linear in the image count, so a cluster with twice the images is twice as bright
    const item = { id: String(c.id), position, size: r, baseRadius: r, count: c.count, color: colors[c.index], cluster: c, reach: r, glow: c.count / most, seed: c.index };
    if (asMote) return item;
    if (vox) {
      // voxel edge so that (voxels x edge^3) is the cluster's volume; the item is the grid's bounding cube
      const sh = wrap ? world.wraps[c.index] : world.shapes[c.index], m = wrap ? sh.leaves : sh.cells.length / 4, edge = Math.cbrt(4.19 * r ** 3 / m);
      let far = 0; for (let k = 0; k < sh.cells.length; k += 4) far = Math.max(far, Math.hypot(...[0, 1, 2].map(a => Math.abs((sh.cells[k + a] + .5) / sh.g * 2 - 1) + 1 / sh.g)));
      item.vox = sh; item.size = sh.g * edge / 2; item.reach = item.size * far * 0.8; item.bound = item.size * far; item.inner = wrap ? sh.inner : 1;
      if (wrap) item.entryDepth = 3.6 / sh.g;               // arrive just inside the skin (1.8 cells), not at the centre
      return item;
    }
    if (hull) { item.hull = h; item.inner = Math.max(0.12, h.inr * 0.92); return item; }
    if (ellipsoid && c.axes) {
      item.axes = c.axes.map(a => a / c.radius); item.reach = r * Math.max(...item.axes);
      item.basis = [c.rot[0][0], c.rot[1][0], c.rot[2][0], c.rot[0][1], c.rot[1][1], c.rot[2][1], c.rot[0][2], c.rot[1][2], c.rot[2][2]];
    }
    if (state.shape === 'rounded') { item.size = r * ROUNDED_HALF; item.reach = item.size * 1.4; }
    return item;
  }
  const solidItems = [], moteItems = [];
  for (const c of world.clusters) {
    if (c.kind !== 'mote' || state.wild === 'cells') solidItems.push(itemOf(c, false));
    else if (dust) moteItems.push(itemOf(c, true));
  }
  // spacing: push shapes apart until none overlap using the chosen spacing method
  let spacing = null;
  const pre = world.top.tilesLayout;          // tiles: the spaced layout measured once at build time (same knobs), not computed in the page
  // pinned: the world's builder placed the rooms (a surgery world keeps the base rooms where they were and puts new ones
  // around them), so the stored positions are used whatever the spacing knobs say, as long as the scale they were made at holds
  const preOk = pre && TIER && state.layout === pre.layout && S === pre.spread && state.size === pre.size && state.sizing === pre.sizing && state.shape === pre.shape
    && (pre.pinned || (state.spacer === pre.spacer && state.gap === pre.gap && (state.expand ?? 1) === pre.expand));
  if (preOk) { solidItems.forEach((it, i) => { it.position = pre.positions[i].slice(); }); spacing = { ...pre.stats, mode: `precomputed (${pre.stats.mode})`, ms: 0 }; }
  else if (state.layout !== 'map') {
    const list = [...solidItems, ...moteItems];
    const mapHome = world.hulls ? list.map(it => { const h = world.hulls[it.cluster.index]; return h ? [h.c[0] * S, h.c[1] * S, h.c[2] * S] : it.position.slice(); }) : null;
    spacing = spaceItems(list, { mode: state.spacer, gap: state.gap, expand: state.expand ?? 1, mapHome });
  }
  const tileOf = world.tiles ? it => world.tiles.slot[it.cluster.index] : it => it.cluster.id;      // tiles: the far atlas, block = slot

  // ---- mid: mosaic shapes ---------------------------------------------------------------------------------
  const segments = shapeArg === 'blob' ? 3 : 8;      // rounder silhouettes than the shared default of 6: these are seen close
  // Nested worlds also draw the parent without updating it. Keep its complete geometry.
  const staticBatch = vox && !!world.tiles && world.top.levels !== 3 && !world.top.parent;
  const solid = shapes({ staticBatch, items: solidItems, atlas: vatlas, shape: shapeArg, look: state.look === 'triplanar' ? 'triplanar' : 'mosaic', tileOf: vatlas === atlas ? tileOf : vatlas.slot ? it => vatlas.slot[it.cluster.index] : it => it.cluster.index, segments });
  object.add(solid.object);

  // ---- near: the cell look. A membrane that sits on the surface when far and lifts off it as you approach ---
  let entered = -1;                    // solid index of the shape being entered, or -1
  const cellUniforms = { uCellNear: { value: 2.6 }, uCellFar: { value: 6.5 }, uCellLift: { value: 0.11 } };
  // Built only for the few nearest shapes (rebuilt when that set changes): as an always-on layer over every cluster it
  // tripled the frame time in software GL even with the far ones collapsed.
  function makeNear(list) {
    let membrane = null, sparks = null;
    const items = list.map(i => solidItems[i]);
    membrane = createContainers({ items, atlas, shape: shapeArg, look: 'membrane', tileOf, segments, uniforms: cellUniforms });
    const m = membrane.mesh.material;
    m.vertexShader = m.vertexShader.replace('uniform float uRound,', 'uniform float uCellNear, uCellFar, uCellLift, uRound,')
      .replace('p *= 1. - aHidden;', `p *= 1. - aHidden;
      { mat4 mc = modelMatrix * instanceMatrix; float rw = length(mc[0].xyz);
        float lift = 1. - smoothstep(uCellNear, uCellFar, distance(mc[3].xyz, cameraPosition) / rw);
        p *= step(.001, lift) * (1.004 + uCellLift * lift); }`);
    m.needsUpdate = true;
    membrane.uniforms.uShellAlpha.value = 0.015; membrane.uniforms.uShellMosaic.value = 0;
    membrane.mesh.renderOrder = 2; object.add(membrane.object);
  // sparks drifting between surface and membrane (one Points draw)
  {
    const per = 26, n = items.length * per;
    const center = new Float32Array(n * 3), offset = new Float32Array(n * 3), rad = new Float32Array(n), phase = new Float32Array(n), hid = new Float32Array(n);
    let s = 9001; const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
    const v = new THREE.Vector3();
    items.forEach((it, i) => {
      const a = it.axes || [1, 1, 1], b = it.basis;
      for (let k = 0; k < per; k++) {
        const j = i * per + k, z = rnd() * 2 - 1, t = rnd() * 6.2832, q = Math.sqrt(1 - z * z);
        v.set(q * Math.cos(t) * a[0], z * a[1], q * Math.sin(t) * a[2]);
        if (b) v.set(b[0] * v.x + b[3] * v.y + b[6] * v.z, b[1] * v.x + b[4] * v.y + b[7] * v.z, b[2] * v.x + b[5] * v.y + b[8] * v.z);
        center.set(it.position, j * 3); offset.set([v.x * it.size, v.y * it.size, v.z * it.size], j * 3); rad[j] = it.size; phase[j] = rnd();
      }
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(center, 3)); g.setAttribute('aOffset', new THREE.BufferAttribute(offset, 3));
    g.setAttribute('aRadius', new THREE.BufferAttribute(rad, 1)); g.setAttribute('aPhase', new THREE.BufferAttribute(phase, 1)); g.setAttribute('aHidden', new THREE.BufferAttribute(hid, 1));
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: { ...cellUniforms, uTime: { value: 0 }, uPx: { value: 800 }, uSpin: { value: shapeArg === 'sphere' && !ellipsoid ? 1 : 0 } },
      vertexShader: /* glsl */`attribute vec3 aOffset; attribute float aRadius, aPhase, aHidden; uniform float uTime, uPx, uSpin, uCellNear, uCellFar, uCellLift; varying float vGlow;
        void main(){ float scale = length(modelMatrix[0].xyz), rw = aRadius * scale;
          vec3 cw = (modelMatrix * vec4(position, 1.)).xyz;
          float lift = (1. - smoothstep(uCellNear, uCellFar, distance(cw, cameraPosition) / rw)) * (1. - aHidden);
          float a = uTime * (.08 + .22 * aPhase) * uSpin, c = cos(a), s = sin(a);
          vec3 o = vec3(c * aOffset.x + s * aOffset.z, aOffset.y, -s * aOffset.x + c * aOffset.z);
          o *= 1.01 + uCellLift * lift * (.15 + .8 * fract(aPhase * 7.31)) + .012 * sin(uTime * .9 + aPhase * 40.);
          vec4 view = modelViewMatrix * vec4(position + o, 1.);
          gl_Position = lift > .001 ? projectionMatrix * view : vec4(2., 2., 2., 1.);
          gl_PointSize = clamp(rw * (.012 + .02 * fract(aPhase * 3.7)) * uPx / max(.1, -view.z), 1., 14.);
          vGlow = lift * (.5 + .5 * sin(uTime * 1.4 + aPhase * 50.)); }`,
      fragmentShader: `varying float vGlow; void main(){ float r = length(gl_PointCoord - .5) * 2.; if (r > 1.) discard;
          float a = pow(1. - r, 2.) * vGlow; gl_FragColor = vec4(vec3(1., .78, .46) * a, a);
          #include <colorspace_fragment>
        }`,
    });
    const points = new THREE.Points(g, mat); points.frustumCulled = false; points.renderOrder = 3; object.add(points);
    sparks = { points, mat, dispose() { object.remove(points); g.dispose(); mat.dispose(); } };
  }
    return { list, membrane, sparks, dispose() { object.remove(membrane.object); membrane.dispose(); sparks.dispose(); } };
  }
  let near = null, nearKey = '', nextNear = 0;
  function scanNear(camLocal) {
    const found = [];
    solidItems.forEach((it, i) => {
      if (i === entered) return;
      const k = Math.hypot(it.position[0] - camLocal.x, it.position[1] - camLocal.y, it.position[2] - camLocal.z) / it.reach;
      if (k < cellUniforms.uCellFar.value + 0.5) found.push([k, i]);
    });
    found.sort((a, b) => a[0] - b[0]);
    const list = found.slice(0, NEAR_MAX).map(f => f[1]).sort((a, b) => a - b), key = list.join(',');
    if (key === nearKey) return;
    nearKey = key; near?.dispose(); near = list.length ? makeNear(list) : null;
  }

  // ---- wilderness: motes as bubbles of drifting pictures ---------------------------------------------------
  let moteShell = null, moteSprites = null, moteLights = null;
  if (moteItems.length) {
    moteShell = createContainers({ items: moteItems, atlas, shape: 'sphere', look: 'membrane', tileOf, segments: 8 });
    moteShell.uniforms.uShellAlpha.value = 0.0; moteShell.uniforms.uShellMosaic.value = 0; moteShell.uniforms.uRimColor.value.setRGB(0.5, 0.66, 1.0);
    // the shared membrane rim is tuned for one hero cell; two hundred of them need to whisper
    const mm = moteShell.mesh.material;
    mm.fragmentShader = mm.fragmentShader.replace('alpha = clamp(uShellAlpha + fres * (.3 + .35 * vGlow) + glowEdge, 0., 1.);', 'alpha = clamp(uShellAlpha + fres * fres * .34 + glowEdge, 0., 1.);');
    mm.needsUpdate = true;
    moteShell.mesh.renderOrder = 2; object.add(moteShell.object);
    moteSprites = createSprites({ items: moteItems, atlas, perItem: MOTE_SPRITES, size: 0.27, spread: 0.6, tileOf });
    object.add(moteSprites.object);
    moteLights = createMotes({ items: moteItems, min: 5, max: 12, spread: 1.05, color: [0.62, 0.78, 1.0] });
    moteLights.object.renderOrder = 3; object.add(moteLights.object);
  }
  const spriteSize = moteSprites ? moteSprites.object.geometry.attributes.aSize : null;
  const spriteSize0 = spriteSize ? spriteSize.array.slice() : null;

  // ---- far: lanterns ---------------------------------------------------------------------------------------
  const all = [...solidItems, ...moteItems], nAll = all.length;
  const lantern = (() => {
    const center = new Float32Array(nAll * 3), rad = new Float32Array(nAll), col = new Float32Array(nAll * 3), kind = new Float32Array(nAll), hid = new Float32Array(nAll), full = new Float32Array(nAll);
    all.forEach((it, i) => { center.set(it.position, i * 3); rad[i] = it.reach; col.set(mono ? [.12, .56, 1] : it.color, i * 3); kind[i] = i >= solidItems.length ? 1 : 0; full[i] = it.glow; });
    const g = new THREE.InstancedBufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0]), 3)); g.setIndex([0, 1, 2, 0, 2, 3]);
    g.setAttribute('aCenter', new THREE.InstancedBufferAttribute(center, 3)); g.setAttribute('aRadius', new THREE.InstancedBufferAttribute(rad, 1));
    g.setAttribute('aColor', new THREE.InstancedBufferAttribute(col, 3)); g.setAttribute('aKind', new THREE.InstancedBufferAttribute(kind, 1));
    g.setAttribute('aHidden', new THREE.InstancedBufferAttribute(hid, 1)); g.setAttribute('aFull', new THREE.InstancedBufferAttribute(full, 1)); g.instanceCount = nAll;
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: { uNear: { value: 4 }, uFar: { value: 22 }, uStrength: { value: 1 }, uMinPx: { value: 4 }, uPx: { value: 800 }, uTime: { value: 0 }, uHot: { value: -1 } },
      // A halo behind the shape (its own body hides the middle) that swells as distance and fog take the pictures away,
      // plus a small ember in front of it once it is too far to read: the constellation stays countable from anywhere.
      vertexShader: /* glsl */`attribute vec3 aCenter, aColor; attribute float aRadius, aKind, aHidden, aFull; uniform float uNear, uFar, uStrength, uMinPx, uPx, uTime;
        varying vec2 vP; varying vec3 vColor; varying float vA, vCore;
        void main(){ vec4 view = modelViewMatrix * vec4(aCenter, 1.); float rw = aRadius * length(modelMatrix[0].xyz), dist = length(view.xyz);
          float far = smoothstep(uNear, uFar, dist / rw);
          // the halo is the count: its reach and brightness grow with the number of images inside (aFull = count / largest)
          float s = max(rw * (1.35 + 1.1 * aFull) * mix(1., .8, aKind), uMinPx * max(.1, -view.z) / uPx);
          view.xy += position.xy * s; vP = position.xy; vColor = aColor; vCore = rw / s;
          vA = (.1 + .9 * aFull) * mix(.75, 1., far) * uStrength * (1. - aHidden) * mix(1., .55, aKind) * (.94 + .06 * sin(uTime * .8 + aRadius * 37.));
          gl_Position = vA > .002 ? projectionMatrix * view : vec4(2., 2., 2., 1.); }`,
      fragmentShader: `varying vec2 vP; varying vec3 vColor; varying float vA, vCore; void main(){ float r = length(vP); if (r > 1.) discard;
          float edge = clamp((r - vCore * .8) / max(1e-3, 1. - vCore * .8), 0., 1.);
          float a = pow(1. - edge, 2.1) * .68 * vA;
          vec3 c = vColor;
          gl_FragColor = vec4(c * a, a);
          #include <colorspace_fragment>
        }`,
    });
    const mesh = new THREE.Mesh(g, mat); mesh.frustumCulled = false; mesh.renderOrder = 1; object.add(mesh);
    return { mesh, mat, hid, setHidden(i, v) { hid[i] = v ? 1 : 0; g.attributes.aHidden.needsUpdate = true; }, dispose() { g.dispose(); mat.dispose(); } };
  })();

  // ---- constellation lines ------------------------------------------------------------------------------------
  const indexOfCluster = new Map(all.map((it, i) => [it.cluster.id, i]));
  const P = i => new THREE.Vector3(...all[i].position);
  function segment(i, j, out) {
    const a = P(i), b = P(j), d = b.clone().sub(a), len = d.length(); d.divideScalar(len || 1);
    out.push(a.addScaledVector(d, Math.min(len / 2, all[i].reach * 1.02)).toArray(), b.addScaledVector(d, -Math.min(len / 2, all[j].reach * 1.02)).toArray());
  }
  const links = (() => {
    const pos = [], col = [], seen = new Set();
    all.forEach((it, i) => {
      for (const id of it.cluster.neighbours.slice(0, 2)) {
        const j = indexOfCluster.get(id); if (j === undefined) continue;
        const key = i < j ? i * 4096 + j : j * 4096 + i; if (seen.has(key)) continue; seen.add(key);
        const pts = []; segment(i, j, pts); pos.push(...pts[0], ...pts[1]); col.push(...(mono ? [0.42, 0.47, 0.58, 0.42, 0.47, 0.58] : [...all[i].color, ...all[j].color]));
      }
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
    const mat = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: mono ? 0.21 : 0.4, depthWrite: false, fog: true });
    const lines = new THREE.LineSegments(g, mat); lines.frustumCulled = false; lines.visible = state.lines; object.add(lines);
    return { lines, count: pos.length / 6, dispose() { g.dispose(); mat.dispose(); } };
  })();
  const aim = (() => {
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(5 * 6), 3)); g.setDrawRange(0, 0);
    const mat = new THREE.LineBasicMaterial({ color: 0xffcf8a, transparent: true, opacity: 0.85, depthWrite: false, fog: false });
    const lines = new THREE.LineSegments(g, mat); lines.frustumCulled = false; lines.renderOrder = 4; object.add(lines);
    // ring around the aimed shape: follows its silhouette, drawn over everything
    const ringMat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, depthTest: false, uniforms: { uRadius: { value: 1 }, uTime: { value: 0 }, uColor: { value: new THREE.Color(1, 0.8, 0.5) } },
      vertexShader: `uniform float uRadius; varying vec2 vP; void main(){ vec4 view = modelViewMatrix * vec4(0., 0., 0., 1.);
        float rw = uRadius * length(modelMatrix[0].xyz), d = max(length(view.xyz), rw * 1.02);
        view.xy += position.xy * rw * d / sqrt(d * d - rw * rw) * 1.16; vP = position.xy * 1.16; gl_Position = projectionMatrix * view; }`,
      fragmentShader: `uniform float uTime; uniform vec3 uColor; varying vec2 vP; void main(){ float r = length(vP);
        float a = smoothstep(1.0, 1.035, r) * (1. - smoothstep(1.05, 1.15, r)) * (.75 + .25 * sin(uTime * 4.)); if (a < .01) discard; gl_FragColor = vec4(uColor, a);
        #include <colorspace_fragment>
      }`,
    });
    const ring = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), ringMat); ring.frustumCulled = false; ring.visible = false; ring.renderOrder = 6; object.add(ring);
    return { g, lines, ring, ringMat, dispose() { g.dispose(); mat.dispose(); ring.geometry.dispose(); ringMat.dispose(); } };
  })();

  // ---- near, on demand: the closest shapes wear their own 8×8 mosaic -----------------------------------------
  const sharp = new Map();           // solid index -> one-shape containers drawn a hair outside the atlas-skinned shape
  let nextScan = 0;
  const pending = new Set();
  let wanted = new Set();
  let wall = null;                      // the glass wall of the cluster being visited (its opacity follows the knob)
  let hot = -1;                         // solid index of the aimed shape (voxel shimmer)
  function dropSharp(i) { const h = sharp.get(i); if (!h) return; object.remove(h.object); h.dispose(); sharp.delete(i); }
  const view = new THREE.Frustum(), clip = new THREE.Matrix4(), sphere = new THREE.Sphere();
  function scanSharp(camLocal, camera, root) {
    const near = [];
    clip.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).multiply(root.matrixWorld);
    view.setFromProjectionMatrix(clip);
    solidItems.forEach((it, i) => {
      if (i === entered || it.fx?.[0] === 0) return;
      sphere.center.fromArray(it.position);
      sphere.radius = (it.bound ?? it.reach) * 1.1;
      const k = sphere.center.distanceTo(camLocal) / it.reach;
      if (k > (world.tiles ? 14 : 9) || !view.intersectsSphere(sphere)) return;
      // Prefer the target, then the largest apparent rooms. Give a small
      // advantage to resident textures so two close candidates don't flicker.
      near.push([i === hot ? 0 : sharp.has(i) ? k * .9 : k, i]);
    });
    near.sort((a, b) => a[0] - b[0]);
    wanted = new Set(near.slice(0, SHARP_MAX).map(pair => pair[1]));
    for (const i of sharp.keys()) if (!wanted.has(i)) dropSharp(i);
    // Refresh the cache entries of active materials, including the entry shell.
    if (world.tiles) {
      for (const i of sharp.keys()) nearNow(solidItems[i].cluster);
      if (entered >= 0) nearNow(solidItems[entered].cluster);
    }
  }
  function streamSharp() {
    // Re-evaluate priority after each scan. Do not enqueue a flight's worth
    // of requests or upload a burst of newly decoded textures in one frame.
    let uploads = TIER === 'mobile' ? 1 : 3;
    for (const i of wanted) {
      if (sharp.has(i) || pending.has(i) || i === entered) continue;
      const it = solidItems[i], c = it.cluster, m = world.tiles ? nearNow(c) : mosaicNow(c);
      if (!m) {
        if (pending.size >= (tierConfig?.parallel ?? 4)) continue;
        pending.add(i);
        (world.tiles ? world.tiles.near(c) : loadMosaic(world, c))
          .catch(err => { wanted.delete(i); onError?.(`surface of ${c.label}`, err); })
          .finally(() => pending.delete(i));
        continue;
      }
      // voxels: an exact copy pulled toward the camera by polygon offset (a slightly larger copy z-fights on every face)
      const h = shapes({ items: [vox ? it : { ...it, size: it.size * 1.004 }], atlas: m, shape: shapeArg, look: solid.look, segments: 12, tileOf: () => 0, offset: -2 });
      if (vox && i === hot) h.setHot(0);
      h.uniforms.uTintLod.value = 99; light(h.uniforms);
      object.add(h.object); sharp.set(i, h);
      if (--uploads === 0) break;
    }
  }

  // ---- facades for the shared enter-transition -----------------------------------------------------------------
  function facade(layer) {
    const base = layer === 'mote' ? moteShell : solid, shift = layer === 'mote' ? solidItems.length : 0;
    return {
      items: base.items, round: base.round, look: layer === 'mote' ? 'mosaic' : solid.look, atlas, object,
      wallAt: base.wallAt ? (i, u, out) => base.wallAt(i, u, out) : null, contains: base.contains ? (i, u, m) => base.contains(i, u, m) : null,
      hero(i, opts = {}) {
        const c = base.items[i].cluster, m = layer === 'mote' ? null : world.tiles ? nearNow(c) : mosaicNow(c);
        const outer = opts.side !== THREE.BackSide;
        const h = base.hero(i, { ...opts, atlas: m || (layer === 'mote' ? atlas : vatlas), look: layer === 'mote' && outer ? 'membrane' : opts.look });
        if (h.uniforms.uShrink) h.uniforms.uShrink.value = wrap ? 1 : 0.93;
        if (h.uniforms.uFogScale && !outer) h.uniforms.uFogScale = fogScale;
        if (h.uniforms.uGlass && !outer) { h.uniforms.uGlass.value = state.glass; wall = h; }
        h.uniforms.uWallDark.value.setRGB(0.012, 0.008, 0.007); h.uniforms.uWallLight.value.setRGB(0.05, 0.036, 0.028);
          if (layer === 'mote' && outer) { h.uniforms.uShellAlpha.value = 0.05; h.uniforms.uShellMosaic.value = 0.35; h.uniforms.uRimColor.value.setRGB(0.6, 0.74, 1.0); }
        else if (outer) light(h.uniforms);
        return h;
      },
      /** shape (of either layer) containing a root-local point, or -1: lets the shared exit stop short of a neighbour */
      containerAt(point, margin = 1, skip = -1) {
        const a = solid.containerAt(point, margin, layer === 'mote' ? -1 : skip); if (a >= 0) return a;
        const b = moteShell ? moteShell.containerAt(point, margin, layer === 'mote' ? skip : -1) : -1;
        return b >= 0 ? b + solidItems.length : -1;
      },
      setHidden(i, v) {
        entered = v ? (layer === 'mote' ? -1 : i) : -1;
        if (layer !== 'mote') { dropSharp(i); nextNear = 0; }
        else if (spriteSize) {
          for (let k = i * MOTE_SPRITES; k < (i + 1) * MOTE_SPRITES; k++) spriteSize.array[k] = v ? 0 : spriteSize0[k];
          spriteSize.needsUpdate = true;
        }
        base.setHidden(i, v); lantern.setHidden(i + shift, v);
      },
    };
  }
  const facades = { solid: facade('solid'), mote: moteShell ? facade('mote') : null };
  // daylight on the pictures: neutral and bright so the thumbnails read; fuller clusters are also lit from within
  function light(u) { if (u.uShrink) u.uShrink.value = wrap ? 1 : 0.93;        // a shell has no gaps between its squares
    u.uRim.value = state.rim * 0.3; u.uAmbient.value = 0.66; u.uLight.value.setRGB(1.12, 1.1, 1.05); u.uLit.value = state.rim * 0.3; u.uGamma.value = 1.18;
    u.uWallDark.value.setRGB(0.012, 0.008, 0.007); u.uWallLight.value.setRGB(0.05, 0.036, 0.028); }
  // a name sign on a post on top of every cluster; the aimed one turns to face the camera
  const posts = tierConfig ? createNearSigns({ items: solidItems, count: tierConfig.signs }) : createSignposts({ items: solidItems }); object.add(posts.object);
  world.tiles?.setItems(solidItems);
  // the original map under (or instead of) the clusters: every image as a point, or the game's 160^3 grid
  const map = mapped ? createMapLayers({ world, state, colors, mono, scale: S, onError }) : null;
  if (map) object.add(map.object);

  const tmp = new THREE.Vector3();
  const api = {
    object, items: all, solidItems, moteItems, solid, moteShell, lantern, links, uniforms: solid.uniforms, mapped, hull, vox, wrap, map, fogScale, posts, spacing,
    get sharpCount() { return sharp.size; },
    /** an experiment's view: fx = 2 numbers per cluster of the world (how solid 0..1, lit 0 | 1). Shrink-wrap and voxel shapes only. */
    setFx(fx) { if (!solid.setFx) return false; solidItems.forEach((it, i) => { const c = it.cluster.index; solid.setFx(i, fx[c * 2], fx[c * 2 + 1]); }); for (const i of [...sharp.keys()]) dropSharp(i); nextScan = 0; return true; },
    indexOf: id => indexOfCluster.get(id),
    /** World ray -> nearest shape: { index (into items), item, cluster, layer, containers (for the transition), ...shared hit } */
    pick(ray, maxDistance = Infinity) {
      const a = solid.object.visible ? solid.pick(ray, maxDistance) : null, b = moteShell ? moteShell.pick(ray, maxDistance) : null;
      const hit = !b || (a && a.distance <= b.distance) ? a : b; if (!hit) return null;
      const layer = hit === a ? 'solid' : 'mote';
      return Object.assign(hit, { layer, containers: facades[layer], cluster: hit.item.cluster, global: hit.index + (layer === 'mote' ? solidItems.length : 0) });
    },
    /** A hit on shape `global` on the side facing `fromLocal` (a root-local point), for scripted or keyboard entry. */
    hitFor(global, fromLocal, root) {
      const item = all[global], layer = global >= solidItems.length ? 'mote' : 'solid', index = layer === 'mote' ? global - solidItems.length : global;
      const base = layer === 'mote' ? moteShell : solid, M = base.matrixOf(index);
      const o = fromLocal.clone().applyMatrix4(M.clone().invert());
      const local = base.wallAt ? base.wallAt(index, o.normalize(), new THREE.Vector3()) : base.round >= 0.5 ? o.normalize() : o.multiplyScalar(1 / Math.max(Math.abs(o.x), Math.abs(o.y), Math.abs(o.z)));
      root.updateWorldMatrix(true, false);
      const point = local.clone().applyMatrix4(M).applyMatrix4(root.matrixWorld);
      return { index, id: item.id, item, local, point, distance: 0, layer, containers: facades[layer], cluster: item.cluster, global };
    },
    setAim(global) {
      if (vox) {
        hot = global >= 0 && global < solidItems.length ? global : -1; solid.setHot(hot);
        for (const [i, h] of sharp) h.setHot(i === hot ? 0 : -1);
      }
      posts.setHot(!state.hud && global >= 0 && global < solidItems.length ? global : -1);      // with the HUD on, the tag under the pointer names it and the sign stays as it is
      aim.ring.visible = global >= 0 && !(vox && hot >= 0); map?.setHot(global >= 0 ? all[global].cluster.index : -1);
      if (global < 0) { aim.g.setDrawRange(0, 0); return; }
      const it = all[global]; aim.ring.position.fromArray(it.position); aim.ringMat.uniforms.uRadius.value = it.reach;
      const arr = aim.g.attributes.position.array; let n = 0;
      if (state.lines) for (const id of it.cluster.neighbours) {
        const j = indexOfCluster.get(id); if (j === undefined) continue;
        const pts = []; segment(global, j, pts); arr.set(pts[0], n * 6); arr.set(pts[1], n * 6 + 3); n++;
      }
      aim.g.attributes.position.needsUpdate = true; aim.g.setDrawRange(0, n * 2);
    },
    applyKnobs() {
      light(solid.uniforms); if (wall) wall.uniforms.uGlass.value = state.glass;
      solid.uniforms.uTintLod.value = mono ? 99 : Math.log2(atlas.blockPx) + 0.5 - state.tint * 6;
      solid.object.visible = !mapped || state.hulls; lantern.mesh.visible = solid.object.visible; links.lines.visible = state.lines && solid.object.visible;
      if (!solid.object.visible) for (const i of [...sharp.keys()]) dropSharp(i);
      map?.apply();
      lantern.mat.uniforms.uStrength.value = state.glow;
      if (state.surface !== 'sharp') for (const i of [...sharp.keys()]) dropSharp(i);
    },
    update(dt, time, camera, pxPerUnit, root) {
      camera.updateWorldMatrix(true, false);
      posts.setVisible(state.tags && solid.object.visible); posts.update(dt, camera);
      map?.update(pxPerUnit); solid.uniforms.uTime.value = time; lantern.mat.uniforms.uTime.value = time; lantern.mat.uniforms.uPx.value = pxPerUnit; aim.ringMat.uniforms.uTime.value = time;
      if (state.look === 'cell' && !hull && !vox && object.visible && time >= nextNear) { nextNear = time + 0.25; scanNear(root.worldToLocal(tmp.copy(camera.position))); }
      if (near) { near.membrane.uniforms.uTime.value = time; near.sparks.mat.uniforms.uTime.value = time; near.sparks.mat.uniforms.uPx.value = pxPerUnit; }
      for (const h of sharp.values()) h.uniforms.uTime.value = time;
      if (moteShell) { moteShell.uniforms.uTime.value = time; moteSprites.uniforms.uTime.value = time; moteLights.uniforms.uTime.value = time; moteLights.uniforms.uPx.value = pxPerUnit * 0.75; }
      if (state.surface === 'sharp' && object.visible && solid.object.visible) {
        if (time >= nextScan) { nextScan = time + .2; scanSharp(root.worldToLocal(tmp.copy(camera.position)), camera, root); }
        if (sharp.size < wanted.size) streamSharp();
      }
      solid.updateVisibility?.(camera, sharp);
      if (world.tiles && object.visible) world.tiles.update(root.worldToLocal(tmp.copy(camera.position)));
    },
    dispose() {
      for (const i of [...sharp.keys()]) dropSharp(i);
      posts.dispose(); map?.dispose(); solid.dispose(); near?.dispose(); moteShell?.dispose(); moteSprites?.dispose(); moteLights?.dispose(); lantern.dispose(); links.dispose(); aim.dispose();
    },
  };
  api.applyKnobs();
  return api;
}
