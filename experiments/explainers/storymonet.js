/** Cluster story sequence (works for both MONET flat and British Library Voronoi worlds via data-world / #world=):
 *    1 the map as a fine 3D grid                2 coloured by fine e-means centroids (cool cyan-blue-indigo)
 *    3 cut into clusters (cubes form shapes)    4 spaced apart via PRISM 3D (1.5x)
 *    5 shrink-wrapped + unified cluster colours (warm gold-amber-coral-rose)
 *    6 pictures fade in on the wrap
 *  No settings box, steady camera (zero auto-pan jitter), map-matched cube sizes. Press H to hide chrome. */
import * as THREE from 'three';
import { createStage } from 'shared/stage.js';
import { createFlyControls } from 'shared/fly-controls.js';
import { loadWorld, loadHulls, loadShapes, loadFaceAtlas, loadNames, applyNaming, AUX_ROOT } from 'world3d/world.js';
import { DIRS, faceQuad } from './membrane.js';
import { spaceItems } from 'world3d/spacing.js';

const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const hash0 = new URLSearchParams(location.hash.slice(1));
const DEFAULT_WORLD = document.body.dataset.world || 'world-monet-v1-e3dbal-flat';
const WORLD = hash0.get('world') || DEFAULT_WORLD;
const SNAPSHOT = hash0.get('snap') || document.body.dataset.snapshot || '';
const STORY_ROOT = `${AUX_ROOT}story/${SNAPSHOT || WORLD}/`;
const SPREAD = 260;
const SPACE_CFG = {
  mode: hash0.get('spacer') || 'prism',
  gap: Math.min(2.5, Math.max(0.6, Number(hash0.get('gap') ?? 1.3) || 1.3)),
  expand: Math.min(1.8, Math.max(0.5, Number(hash0.get('expand') ?? 1.5) || 1.5)),
};
const WRAP_OPACITY = Math.min(1, Math.max(0.05, Number(hash0.get('wrap-alpha') ?? 0.24) || 0.24));
const DURATION = { 2: 3.6, 3: 2.3, 4: 3.2, 5: 2.3 };

let lastMetrics = null;
let storyMeta = null;

const datasetName = meta => (meta?.datasetLabel || 'MONET').replace(/\s+\d+M$/i, '');

const STAGES = [
  {
    name: 'the map',
    move: 0, tint: 0, unify: 0, shell: 0, paint: 1, layout: 'map',
    say: (n, k, m, G, meta) => `Every image where it sits in the original 3D map: ${fmt(n)} ${datasetName(meta)} images in ${fmt(m)} occupied cells of a ${G}³ grid. Bigger, brighter cubes hold more images.`,
  },
  {
    name: 'e-means centroids',
    move: 0, tint: 1, unify: 0, shell: 0, paint: 1, layout: 'map',
    say: (n, k, m, G, meta) => `First, the images are quantized into ${fmt(meta.leafCount || 0)} fine ${meta.leafLabel || 'e-means centroids'} — each cube coloured in cool tones by its fine centroid.`,
  },
  {
    name: 'cut into clusters',
    move: 1, tint: 1, unify: 0, shell: 0, paint: 1, layout: 'map',
    say: (n, k) => `The Voronoi cut groups those fine centroids into ${fmt(k)} clusters: each centroid cube flies into its cluster’s 3D shape, keeping its cool centroid colour so you can see the pieces inside.`,
  },
  {
    name: 'shrinkwrapped',
    move: 1, tint: 1, unify: 1, shell: 1, paint: 1, layout: 'map',
    say: (n, k, m, G, meta) => `Each cluster gets shrink-wrapped into one continuous outer skin (${fmt(meta.wrapFaces)} faces) and switches to its own warm cluster colour.`,
  },
  {
    name: 'spaced apart',
    move: 1, tint: 1, unify: 1, shell: 1, paint: 1, layout: 'spaced',
    say: (n, k) => {
      const sp = lastMetrics;
      return sp
        ? `All ${fmt(k)} shrink-wrapped clusters push apart with PRISM 3D (${SPACE_CFG.expand.toFixed(1)}× expansion, ${SPACE_CFG.gap.toFixed(1)} gap) until none touch: ${Math.round(sp.nn5 * 100)}% of 5-NN kept, ρ ${sp.rho.toFixed(3)}, ${sp.scale.toFixed(2)}× spread.`
        : `All ${fmt(k)} shrink-wrapped clusters push apart from their map places with PRISM 3D until none touch.`;
    },
  },
  {
    name: 'pictures',
    move: 1, tint: 1, unify: 1, shell: 1, paint: 0, layout: 'spaced',
    say: () => 'Pictures fade in on the shrink-wrap: every square shows an image from its cluster, framed in the cluster’s colour.',
  },
];

const canvas = $('c');
const stage = createStage({ canvas, night: { background: '#080c14', fog: '#0b1019' } });
const { camera, worldRoot, scene } = stage;
camera.near = 1;
camera.far = 60000;
camera.updateProjectionMatrix();

const get = (url, kind = 'arrayBuffer') =>
  fetch(url).then(r => { if (!r.ok) throw new Error(`${url.split('/').pop()}: HTTP ${r.status}`); return r[kind](); });

let world, faceAtlas, grid, source, dest, voxelLeaf, wrapBuf, prePrism;
try {
  const meta = await get(STORY_ROOT + 'meta.json', 'json');
  storyMeta = meta;
  const xyzFile = meta.G > 256 ? 'grid-xyz.u16.bin' : 'grid-xyz.u8.bin';
  if (SNAPSHOT) {
    // Self-contained frozen snapshot (immune to live bundle overwrites)
    const [top, hullsJson, shapesJson, shapesBuf, facesJson, faceTex, namesJson, gXyzBuf, gCnt, gLab, gLeaf, vSrc, vLeaf, gDest, wBuf, prismJson] = await Promise.all([
      get(STORY_ROOT + 'top.json', 'json'),
      get(STORY_ROOT + 'hulls.json', 'json'),
      get(STORY_ROOT + 'shapes.json', 'json'),
      get(STORY_ROOT + 'shapes.bin'),
      get(STORY_ROOT + 'faces.json', 'json'),
      new THREE.TextureLoader().loadAsync(STORY_ROOT + 'faces.webp').then(t => {
        t.flipY = false; t.generateMipmaps = true; t.colorSpace = THREE.SRGBColorSpace;
        t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
        t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; t.anisotropy = 4; t.needsUpdate = true;
        return t;
      }),
      fetch(STORY_ROOT + 'names.json').then(r => (r.ok ? r.json() : null), () => null),
      get(STORY_ROOT + xyzFile),
      get(STORY_ROOT + 'grid-count.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'grid-label.u16.bin').then(b => new Uint16Array(b)),
      get(STORY_ROOT + 'grid-leaf.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'voxel-source.u16.bin').then(b => new Uint16Array(b)),
      get(STORY_ROOT + 'voxel-leaf.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'grid-dest.u8.bin').then(b => new Uint8Array(b)),
      get(STORY_ROOT + 'wrap-faces.bin'),
      fetch(STORY_ROOT + 'prism-1.5.json').then(r => (r.ok ? r.json() : null), () => null),
    ]);
    const clusters = top.clusters;
    clusters.forEach((c, i) => {
      c.index = i;
      if (namesJson?.clusters?.[i]?.name) c.label = namesJson.clusters[i].name;
    });
    const allShapes = new Uint8Array(shapesBuf);
    world = {
      name: WORLD, top, clusters,
      hulls: hullsJson.hulls,
      shapes: shapesJson.clusters.map(c => ({ g: c.g, cells: allShapes.subarray(c.off * 4, (c.off + c.n) * 4) })),
      faces: facesJson,
    };
    faceAtlas = { texture: faceTex };
    const gXyz = meta.G > 256 ? new Uint16Array(gXyzBuf) : new Uint8Array(gXyzBuf);
    grid = { G: meta.G, m: meta.gridCount, xyz: gXyz, count: gCnt, label: gLab, leaf: gLeaf };
    source = vSrc; voxelLeaf = vLeaf; dest = gDest; wrapBuf = wBuf; prePrism = prismJson;
  } else {
    world = await loadWorld(WORLD);
    const [_, __, fa, gXyzBuf, gCnt, gLab, gLeaf, vSrc, vLeaf, gDest, wBuf, prismJson] = await Promise.all([
      loadHulls(world),
      loadShapes(world),
      loadFaceAtlas(world),
      get(STORY_ROOT + xyzFile),
      get(STORY_ROOT + 'grid-count.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'grid-label.u16.bin').then(b => new Uint16Array(b)),
      get(STORY_ROOT + 'grid-leaf.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'voxel-source.u16.bin').then(b => new Uint16Array(b)),
      get(STORY_ROOT + 'voxel-leaf.u32.bin').then(b => new Uint32Array(b)),
      get(STORY_ROOT + 'grid-dest.u8.bin').then(b => new Uint8Array(b)),
      get(STORY_ROOT + 'wrap-faces.bin'),
      fetch(STORY_ROOT + 'prism-1.5.json').then(r => (r.ok ? r.json() : null), () => null),
      loadNames(world).then(() => applyNaming(world, 'places'), () => {}),
    ]);
    const gXyz = meta.G > 256 ? new Uint16Array(gXyzBuf) : new Uint8Array(gXyzBuf);
    faceAtlas = fa;
    grid = { G: meta.G, m: meta.gridCount, xyz: gXyz, count: gCnt, label: gLab, leaf: gLeaf };
    source = vSrc; voxelLeaf = vLeaf; dest = gDest; wrapBuf = wBuf; prePrism = prismJson;
  }
} catch (err) {
  $('loading').textContent = `could not load ${SNAPSHOT || WORLD}: ${err.message}`;
  throw err;
}

const CLUSTER_SIZE = Math.min(1.5, Math.max(0.15, Number(hash0.get('size') ?? storyMeta.clusterSize ?? 0.38) || 0.38));

// High-contrast warm palette for final clusters (rose -> crimson -> coral -> tangerine -> amber -> gold)
// so the transition from cool cyan/blue/indigo e-means centroids (Stages 2-4) to unified clusters (Stage 5) pops immediately.
const n = world.clusters.length;
const colors = world.clusters.map((c, i) => {
  const t = (i * 0.61803398875) % 1;
  const h = (0.93 + 0.23 * t) % 1;
  const s = [0.86, 0.80, 0.74][i % 3];
  const l = [0.48, 0.60, 0.68][i % 3];
  const lin = new THREE.Color().setHSL(h, s, l).toArray();
  c.linear = lin;
  return lin;
});

// Population-sized cluster items scaled cleanly to match the fine map grid
const perImage = world.clusters.reduce((a, c) => a + 4.19 * c.radius ** 3, 0) / world.clusters.reduce((a, c) => a + c.count, 0);
const looseItems = world.clusters.map((c, i) => {
  const h = world.hulls[i], sh = world.shapes[i];
  const r = Math.cbrt(c.count * perImage / 4.19) * SPREAD * CLUSTER_SIZE;
  const mCells = sh.cells.length / 4;
  const edge = Math.cbrt(4.19 * r ** 3 / mCells);
  const size = sh.g * edge / 2;
  let far = 0;
  for (let k = 0; k < sh.cells.length; k += 4)
    far = Math.max(far, Math.hypot(...[0, 1, 2].map(a => Math.abs((sh.cells[k + a] + 0.5) / sh.g * 2 - 1) + 1 / sh.g)));
  return {
    cluster: c, count: c.count, color: colors[i], vox: sh, baseRadius: r, edge, size,
    reach: size * far * 0.8, bound: size * far,
    mapPos: [h.c[0] * SPREAD, h.c[1] * SPREAD, h.c[2] * SPREAD],
  };
});

const places = { map: new Float32Array(n * 3), spaced: new Float32Array(n * 3) };
for (let i = 0; i < n; i++) places.map.set(looseItems[i].mapPos, i * 3);

// Use precomputed PRISM 1.5 layout if parameters match; otherwise compute live with spacing.js
const usePre = prePrism
  && prePrism.spacer === SPACE_CFG.mode
  && Math.abs(prePrism.expand - SPACE_CFG.expand) < 1e-4
  && Math.abs(prePrism.gap - SPACE_CFG.gap) < 1e-4
  && Math.abs((prePrism.size ?? 1) - CLUSTER_SIZE) < 1e-4
  && prePrism.positions?.length === n;

if (usePre) {
  for (let i = 0; i < n; i++) places.spaced.set(prePrism.positions[i], i * 3);
  lastMetrics = prePrism.stats;
} else {
  const mapStart = looseItems.map(it => it.mapPos.slice());
  const list = world.clusters.map((c, i) => {
    const sh = world.wraps ? world.wraps[i] : world.shapes[i];
    const r = looseItems[i].baseRadius;
    const leaves = sh.leaves ?? sh.cells.length / 4;
    const edge = Math.cbrt(4.19 * r ** 3 / leaves);
    let far = 0;
    for (let k = 0; k < sh.cells.length; k += 4)
      far = Math.max(far, Math.hypot(...[0, 1, 2].map(a => Math.abs((sh.cells[k + a] + 0.5) / sh.g * 2 - 1) + 1 / sh.g)));
    const size = sh.g * edge / 2;
    return { position: mapStart[i].slice(), size, baseRadius: r, reach: size * far * 0.8, bound: size * far, vox: sh, hull: world.hulls[i], cluster: c };
  });
  lastMetrics = spaceItems(list, { mode: SPACE_CFG.mode, gap: SPACE_CFG.gap, expand: SPACE_CFG.expand, mapHome: mapStart });
  for (let i = 0; i < n; i++) places.spaced.set(list[i].position, i * 3);
}

// Compute framing centre & 95th-percentile radius for each layout
function frameOf(pos) {
  const c = new THREE.Vector3();
  let w = 0;
  for (let i = 0; i < n; i++) {
    const cnt = looseItems[i].count;
    c.x += pos[i * 3] * cnt; c.y += pos[i * 3 + 1] * cnt; c.z += pos[i * 3 + 2] * cnt;
    w += cnt;
  }
  c.divideScalar(w);
  const far = new Float32Array(n);
  for (let i = 0; i < n; i++)
    far[i] = Math.hypot(pos[i * 3] - c.x, pos[i * 3 + 1] - c.y, pos[i * 3 + 2] - c.z) + looseItems[i].bound;
  far.sort();
  return { centre: c, extent: far[Math.floor(n * 0.95)] };
}
const frames = { map: frameOf(places.map), spaced: frameOf(places.spaced) };
const maxExt = Math.max(frames.map.extent, frames.spaced.extent);
scene.fog.near = Math.max(SPREAD * 2.5, maxExt * 2.2);
scene.fog.far = Math.max(SPREAD * 14, maxExt * 9.5);

// Per-cluster animated offset texture (cur.pos - places.map): shared by cubes and shrink-wrap
const offsetData = new Float32Array(n * 4);
const offsetTex = new THREE.DataTexture(offsetData, n, 1, THREE.RGBAFormat, THREE.FloatType);
offsetTex.minFilter = THREE.NearestFilter;
offsetTex.magFilter = THREE.NearestFilter;
offsetTex.generateMipmaps = false;
offsetTex.needsUpdate = true;

// ---- lighting ----------------------------------------------------------------------------------------------------------
scene.add(new THREE.HemisphereLight(0xdfe6ff, 0x1c1814, 1.18));
{
  const key = new THREE.DirectionalLight(0xfff1dc, 2.35);
  key.position.set(-0.45, 0.75, 0.35);
  const fill = new THREE.DirectionalLight(0x8fa8ff, 0.52);
  fill.position.set(0.6, 0.1, -0.7);
  scene.add(key, fill);
}

// ---- the cubes (one instanced draw; simple 12-tri unrounded boxes for crisp fine grid) ---------------------------------
const CELL = (2 / grid.G) * SPREAD;
let topCount = 1;
for (let i = 0; i < grid.m; i++) if (grid.count[i] > topCount) topCount = grid.count[i];
const logTop = Math.log(1 + topCount);
const mapPlace = (i, a) => ((grid.xyz[i * 3 + a] + 0.5) / grid.G * 2 - 1) * SPREAD;
const fullOf = v => Math.log(1 + grid.count[v]) / logTop;

const U = { uMove: { value: 0 }, uTint: { value: 0 }, uUnify: { value: 0 }, uOffsets: { value: offsetTex }, uCount: { value: n } };
const cubes = (() => {
  let total = 0;
  for (let c = 0; c < n; c++) total += world.shapes[c].cells.length / 4;
  const fed = new Uint8Array(grid.m);
  for (let k = 0; k < total; k++) fed[source[k]] = 1;
  let orphans = 0;
  for (let v = 0; v < grid.m; v++) if (!fed[v] && grid.label[v] < n && dest[v * 3] !== 255) orphans++;

  const m = total + orphans;
  const start = new Float32Array(m * 3);
  const end = new Float32Array(m * 3);
  const size = new Float32Array(m * 2);
  const color = new Float32Array(m * 3);
  const leafColor = new Float32Array(m * 3);
  const clusterId = new Float32Array(m);
  const full = new Float32Array(m);
  const seed = new Float32Array(m);
  const firstFlag = new Float32Array(m);
  const stacked = new Uint16Array(grid.m);
  const tmpCol = new THREE.Color();
  // Cool spectrum (seafoam -> teal -> cyan -> sky -> cobalt -> indigo) for fine e-means centroids
  const setLeafRgb = (out, off, id) => {
    const u = (Math.imul(id ^ 0x9e3779b9, 2654435761) >>> 0) / 4294967296;
    const h = 0.47 + 0.25 * u;
    const s = [0.72, 0.64, 0.58][id % 3];
    const l = [0.38, 0.52, 0.66][id % 3];
    tmpCol.setHSL(h, s, l);
    out[off] = tmpCol.r; out[off + 1] = tmpCol.g; out[off + 2] = tmpCol.b;
  };

  const put = (k, v, c, leafId, cell3, first, endScale) => {
    const it = looseItems[c], g = it.vox.g, edge = it.edge, rank = first ? 0 : 1 + stacked[v]++;
    for (let a = 0; a < 3; a++) {
      start[k * 3 + a] = mapPlace(v, a);
      end[k * 3 + a] = places.map[c * 3 + a] + ((cell3[a] + 0.5) / g * 2 - 1) * it.size;
    }
    clusterId[k] = c;
    full[k] = fullOf(v);
    firstFlag[k] = first ? 1 : 0;
    size[k * 2] = CELL * (0.62 + 0.38 * full[k]) * Math.max(0.5, 1 - rank * 0.03);
    size[k * 2 + 1] = edge * endScale;
    color.set(it.color, k * 3);
    setLeafRgb(leafColor, k * 3, leafId);
    seed[k] = (k * 0.61803398875) % 1;
  };

  // Pass 0: pick each map voxel's representative cube matching its majority leaf (fallback: majority cluster), then rest
  const firstDone = new Uint8Array(grid.m);
  for (const pass of [0, 1, 2]) {
    let k = 0;
    for (let c = 0; c < n; c++) {
      const cells = world.shapes[c].cells;
      for (let j = 0; j < cells.length; j += 4, k++) {
        const v = source[k], lf = voxelLeaf[k];
        if (pass === 0 && lf === grid.leaf[v] && !firstDone[v]) {
          firstDone[v] = 1;
          put(k, v, c, lf, cells.subarray(j, j + 3), true, 0.985);
          size[k * 2] = -size[k * 2];
        } else if (pass === 1 && size[k * 2] >= 0 && grid.label[v] === c && !firstDone[v]) {
          firstDone[v] = 1;
          put(k, v, c, lf, cells.subarray(j, j + 3), true, 0.985);
          size[k * 2] = -size[k * 2];
        } else if (pass === 2 && size[k * 2] >= 0) {
          const isFirst = !firstDone[v];
          if (isFirst) firstDone[v] = 1;
          put(k, v, c, lf, cells.subarray(j, j + 3), isFirst, 0.985);
        }
      }
    }
  }
  for (let k = 0; k < total; k++) size[k * 2] = Math.abs(size[k * 2]);
  {
    let k = total;
    for (let v = 0; v < grid.m; v++)
      if (!fed[v] && grid.label[v] < n && dest[v * 3] !== 255)
        put(k++, v, grid.label[v], grid.leaf[v], dest.subarray(v * 3, v * 3 + 3), true, 0.58);
  }

  const box = new THREE.BoxGeometry(1, 1, 1);
  const g = new THREE.InstancedBufferGeometry().copy(box);
  g.instanceCount = m;
  for (const [name, arr, w] of [
    ['aStart', start, 3], ['aEnd', end, 3], ['aSize', size, 2], ['aColor', color, 3], ['aLeafColor', leafColor, 3],
    ['aCluster', clusterId, 1], ['aFull', full, 1], ['aSeed', seed, 1], ['aFirst', firstFlag, 1],
  ]) g.setAttribute(name, new THREE.InstancedBufferAttribute(arr, w));

  const mat = new THREE.MeshStandardMaterial({ roughness: 0.62, metalness: 0 });
  mat.onBeforeCompile = sh => {
    Object.assign(sh.uniforms, U);
    sh.vertexShader = 'attribute vec3 aStart, aEnd, aColor, aLeafColor; attribute vec2 aSize; attribute float aCluster, aFull, aSeed, aFirst; uniform float uMove, uTint, uUnify, uCount; uniform sampler2D uOffsets; varying vec3 vCube;\n'
      + sh.vertexShader.replace('#include <begin_vertex>',
        `float tt = clamp(uMove * 1.5 - aSeed * .5, 0., 1.);
         tt = tt * tt * (3. - 2. * tt);
         float vis = mix(smoothstep(0.0, 0.08, tt), 1.0, aFirst);
         vec3 pp = mix(aStart, aEnd, tt);
         pp += normalize(aEnd - aStart + vec3(1e-4)).yzx * sin(tt * 3.14159) * .12 * distance(aStart, aEnd);
         vec3 cOff = texture2D(uOffsets, vec2((aCluster + .5) / uCount, .5)).xyz;
         vec3 transformed = position * (mix(aSize.x, aSize.y, tt) * vis) + pp + cOff;
         vec3 tintCol = mix(aLeafColor, aColor, uUnify);
         vCube = mix(vec3(.72, .7, .66) * (.25 + .75 * aFull), tintCol, uTint);`);
    sh.fragmentShader = 'varying vec3 vCube;\n'
      + sh.fragmentShader.replace('vec4 diffuseColor = vec4( diffuse, opacity );', 'vec4 diffuseColor = vec4( vCube, opacity );');
  };
  const mesh = new THREE.Mesh(g, mat);
  mesh.frustumCulled = false;
  worldRoot.add(mesh);
  return { mesh, m, total, orphans };
})();

// ---- the tight shrink-wrap (one draw call built directly from precomputed wrap-faces.bin) ------------------------------
const wrapper = (() => {
  const uniforms = {
    ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog),
    uShow: { value: 0 },
    uPics: { value: 0 },
    uOpacity: { value: WRAP_OPACITY },
    uMap: { value: faceAtlas.texture },
    uOffsets: { value: offsetTex },
    uCount: { value: n },
  };
  const mat = new THREE.ShaderMaterial({
    uniforms,
    fog: true,
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
    vertexShader: /* glsl */`
      attribute vec3 aColor;
      attribute vec2 aPic;
      attribute float aCluster;
      uniform sampler2D uOffsets;
      uniform float uCount;
      varying vec2 vUv, vPic;
      varying vec3 vN, vV, vColor;
      varying float vViewZ;
      void main() {
        vUv = uv; vPic = aPic; vN = normalMatrix * normal; vColor = aColor;
        vec3 cOff = texture2D(uOffsets, vec2((aCluster + .5) / uCount, .5)).xyz;
        vec4 v = modelViewMatrix * vec4(position + cOff, 1.);
        vV = -v.xyz; vViewZ = -v.z;
        gl_Position = projectionMatrix * v;
      }`,
    fragmentShader: /* glsl */`
      uniform vec3 fogColor;
      uniform float fogNear, fogFar, uShow, uPics, uOpacity;
      uniform sampler2D uMap;
      varying vec2 vUv, vPic;
      varying vec3 vN, vV, vColor;
      varying float vViewZ;
      void main() {
        if (uShow < .01) discard;
        vec2 e = min(vUv, 1. - vUv);
        float line = 1. - smoothstep(.02, .06, min(e.x, e.y));
        vec3 n = normalize(vN);
        float l = .62 + .38 * abs(dot(n, normalize(vec3(-.45, .75, .35))));
        float fres = pow(1. - abs(dot(n, normalize(vV))), 2.);
        vec3 glass = mix(vColor, vec3(1.), .42) * l;
        vec3 picture = texture2D(uMap, vPic).rgb * (.82 + .18 * l);
        vec3 c = mix(mix(glass, picture, uPics), vColor * (1.05 + .25 * l), line);
        float a = mix(clamp(uOpacity + .25 * fres * uOpacity, 0., 1.), 1., uPics);
        a = mix(a, clamp(uOpacity * 1.6 + .22, a, 1.), line);
        gl_FragColor = vec4(mix(c, fogColor, smoothstep(fogNear, fogFar, vViewZ)), a * uShow);
        #include <colorspace_fragment>
      }`,
  });

  const dv = new DataView(wrapBuf);
  const faceCount = Math.floor(wrapBuf.byteLength / 6);
  const pad = storyMeta.wrapPad ?? 1;
  const quads = [0, 1, 2, 3, 4, 5].map(faceQuad);
  const F = world.faces;
  const bu = F.cellPx / F.width, bv = F.cellPx / F.height;
  const span = F.span > 1 ? F.span : 1, T = F.tiles;

  const pos = new Float32Array(faceCount * 12);
  const nor = new Float32Array(faceCount * 12);
  const uv = new Float32Array(faceCount * 8);
  const pic = new Float32Array(faceCount * 8);
  const col = new Float32Array(faceCount * 12);
  const cid = new Float32Array(faceCount * 4);
  const idx = new Uint32Array(faceCount * 6);
  const perCluster = new Uint32Array(n);

  for (let f = 0; f < faceCount; f++) {
    const o = f * 6;
    const c = dv.getUint16(o, true);
    const x = dv.getUint8(o + 2), y = dv.getUint8(o + 3), z = dv.getUint8(o + 4), d = dv.getUint8(o + 5);
    const it = looseItems[c], g = it.vox.g, sz = it.size;
    const mx = places.map[c * 3], my = places.map[c * 3 + 1], mz = places.map[c * 3 + 2];
    const dir = DIRS[d], quad = quads[d], cl = it.color;

    const cf = perCluster[c]++;
    const hsh = (cf * 7 + c * 31) >>> 0;
    const block = c * span + (hsh % span);
    const tile = (Math.imul(hsh, 2654435761) >>> 8) % (T * T);
    const x0 = (block % F.cols) * bu + (tile % T) * bu / T;
    const y0 = Math.floor(block / F.cols) * bv + Math.floor(tile / T) * bv / T;

    const vBase = f * 4;
    for (let k = 0; k < 4; k++) {
      const q = quad[k], vi = vBase + k, p3 = vi * 3, p2 = vi * 2;
      pos[p3] = mx + ((x + 0.5 + q[0] - pad) / g * 2 - 1) * sz;
      pos[p3 + 1] = my + ((y + 0.5 + q[1] - pad) / g * 2 - 1) * sz;
      pos[p3 + 2] = mz + ((z + 0.5 + q[2] - pad) / g * 2 - 1) * sz;
      nor[p3] = dir[0]; nor[p3 + 1] = dir[1]; nor[p3 + 2] = dir[2];
      uv[p2] = q[3]; uv[p2 + 1] = q[4];
      pic[p2] = x0 + (0.02 + q[3] * 0.96) * bu / T;
      pic[p2 + 1] = y0 + (0.02 + q[4] * 0.96) * bv / T;
      col[p3] = cl[0]; col[p3 + 1] = cl[1]; col[p3 + 2] = cl[2];
      cid[vi] = c;
    }
    const i6 = f * 6;
    idx[i6] = vBase; idx[i6 + 1] = vBase + 1; idx[i6 + 2] = vBase + 2;
    idx[i6 + 3] = vBase; idx[i6 + 4] = vBase + 2; idx[i6 + 5] = vBase + 3;
  }

  const geom = new THREE.BufferGeometry();
  geom.setIndex(new THREE.BufferAttribute(idx, 1));
  geom.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geom.setAttribute('normal', new THREE.BufferAttribute(nor, 3));
  geom.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  geom.setAttribute('aPic', new THREE.BufferAttribute(pic, 2));
  geom.setAttribute('aColor', new THREE.BufferAttribute(col, 3));
  geom.setAttribute('aCluster', new THREE.BufferAttribute(cid, 1));

  const mesh = new THREE.Mesh(geom, mat);
  mesh.frustumCulled = false;
  mesh.renderOrder = 3;
  mesh.visible = false;
  worldRoot.add(mesh);
  return { mesh, mat, uniforms, faces: faceCount };
})();

// ---- animation state (steady camera: never auto-moves between stages) --------------------------------------------------
const KEYS = ['move', 'tint', 'unify', 'shell', 'paint'];
const cur = { move: 0, tint: 0, unify: 0, shell: 0, paint: 1, pos: places.map.slice() };
let from = null, to = null, t = 1, index = 0, duration = 2.0, pictures = null;
const ss = (a, b, x) => { const v = Math.min(1, Math.max(0, (x - a) / (b - a))); return v * v * (3 - 2 * v); };

const fly = createFlyControls({ camera, domElement: canvas, speed: 80 });

function apply() {
  const paint = pictures === null ? cur.paint : pictures ? 0 : 1;
  const pics = (1 - paint) * ss(0.85, 1, cur.shell);
  U.uMove.value = cur.move;
  U.uTint.value = cur.tint;
  U.uUnify.value = cur.unify;
  wrapper.uniforms.uShow.value = ss(0, 0.9, cur.shell);
  wrapper.uniforms.uPics.value = pics;
  wrapper.mat.depthWrite = pics > 0.5 || WRAP_OPACITY > 0.97;
  wrapper.mesh.visible = cur.shell > 0.002;
  cubes.mesh.visible = pics < 0.995;

  for (let i = 0; i < n; i++) {
    offsetData[i * 4] = cur.pos[i * 3] - places.map[i * 3];
    offsetData[i * 4 + 1] = cur.pos[i * 3 + 1] - places.map[i * 3 + 1];
    offsetData[i * 4 + 2] = cur.pos[i * 3 + 2] - places.map[i * 3 + 2];
  }
  offsetTex.needsUpdate = true;
}

function go(i, instant = false) {
  index = Math.max(0, Math.min(STAGES.length - 1, i));
  const s = STAGES[index];
  from = { ...Object.fromEntries(KEYS.map(k => [k, cur[k]])), pos: cur.pos.slice() };
  to = { move: s.move, tint: s.tint, unify: s.unify, shell: s.shell, paint: s.paint, pos: places[s.layout].slice() };
  t = instant ? 1 : 0;
  duration = DURATION[index] ?? 2.0;
  pictures = null;
  syncPictures();
  $('caption').textContent = s.say(world.top.n, n, grid.m, grid.G, storyMeta);
  for (const b of $('steps').children) b.setAttribute('aria-checked', Number(b.dataset.i) === index);
  if (instant) step(0);
}

function step(dt) {
  if (!to) return;
  t = Math.min(1, t + dt / duration);
  const e = t * t * (3 - 2 * t);
  for (const k of KEYS) cur[k] = from[k] + (to[k] - from[k]) * (k === 'move' ? t : e);
  for (let i = 0; i < n * 3; i++) cur.pos[i] = from.pos[i] + (to.pos[i] - from.pos[i]) * e;
  apply();
  if (t >= 1) to = null;
}

// ---- UI wiring ---------------------------------------------------------------------------------------------------------
STAGES.forEach((s, i) => {
  const b = Object.assign(document.createElement('button'), { type: 'button', className: 'pill', textContent: `${i + 1} · ${s.name}` });
  b.setAttribute('role', 'radio');
  b.dataset.i = i;
  b.onclick = () => { playing = false; syncPlay(); go(i); };
  $('steps').append(b);
});

let playing = false, wait = 0;
const syncPlay = () => $('play').setAttribute('aria-pressed', playing);
const syncPictures = () => $('pictures').setAttribute('aria-pressed', pictures === null ? STAGES[index].paint === 0 : pictures);
const toggleClean = () => document.body.classList.toggle('clean');

$('play').onclick = () => {
  playing = !playing; wait = 0; syncPlay();
  if (playing && index === STAGES.length - 1) go(0);
};
$('pictures').onclick = () => {
  const on = pictures === null ? STAGES[index].paint === 0 : pictures;
  pictures = !on;
  syncPictures();
  apply();
};
$('hide-ui').onclick = toggleClean;

{
  const pq = new URLSearchParams({
    world: WORLD,
    layout: 'spaced',
    spacer: SPACE_CFG.mode,
    expand: SPACE_CFG.expand.toFixed(2),
    gap: SPACE_CFG.gap.toFixed(2),
  });
  $('proto-link').href = `${$('proto-link').getAttribute('href').split('#')[0]}#${pq.toString()}`;
}

/** Frame a layout cleanly on demand (key R), or frame the full spaced extent at startup so all 6 stages stay in view. */
function reframe(mode = null) {
  const f = frames[mode || STAGES[index].layout];
  const dir = new THREE.Vector3(0.42, 0.30, 1.82).normalize();
  const mul = innerWidth < innerHeight ? 2.75 : 2.05;
  camera.position.copy(f.centre).addScaledVector(dir, f.extent * mul);
  camera.lookAt(f.centre);
  fly.sync();
}
$('frame').onclick = () => reframe();

const touch = matchMedia('(pointer: coarse)').matches;
// Capture phase so Space toggles play/pause without also triggering fly-controls' vertical rise
addEventListener('keydown', e => {
  if (e.target && ['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;
  const k = ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5', 'Digit6'].indexOf(e.code);
  if (k >= 0) { playing = false; syncPlay(); go(k); }
  if (e.code === 'BracketRight' || e.code === 'KeyN') { playing = false; syncPlay(); go(index + 1); }
  if (e.code === 'BracketLeft' || e.code === 'KeyP') { playing = false; syncPlay(); go(index - 1); }
  if (e.code === 'Space') { e.preventDefault(); e.stopImmediatePropagation(); $('play').click(); }
  if (e.code === 'KeyT') $('pictures').click();
  if (e.code === 'KeyR') reframe();
  if (e.code === 'KeyH') toggleClean();
}, true);

const helpEl = $('help');
if (helpEl) {
  helpEl.textContent = touch
    ? 'Tap a stage below. Drag to look; lower-left to move.'
    : 'Keys 1–6 or [ ] change stage · Space play · T pictures · R reframe · H hide UI · WASD / EQ to fly';
  setTimeout(() => helpEl.classList.add('gone'), 9000);
}
$('place-detail').textContent = `${fmt(world.top.n)} ${datasetName(storyMeta)} images · ${fmt(n)} clusters · ${grid.G}³ grid · PRISM ${SPACE_CFG.expand}×`;

// Fast ray-sphere hover picking over the clusters
const raycaster = new THREE.Raycaster(), ndc = new THREE.Vector2();
let hoverDirty = false;
canvas.addEventListener('pointermove', e => {
  const r = canvas.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  hoverDirty = true;
});

const AIM_IDLE = 'hover a cluster to inspect';
const setAim = text => {
  const el = $('aim');
  if (!el) return;
  if (text) { el.textContent = text; el.classList.remove('idle'); }
  else { el.textContent = AIM_IDLE; el.classList.add('idle'); }
};
setAim('');

function updateHover() {
  hoverDirty = false;
  if (to || (cur.move < 0.95 && cur.shell < 0.5)) { setAim(''); return; }
  raycaster.setFromCamera(ndc, camera);
  const ro = raycaster.ray.origin, rd = raycaster.ray.direction;
  let best = -1, bestT = Infinity;
  for (let i = 0; i < n; i++) {
    const cx = cur.pos[i * 3] - ro.x, cy = cur.pos[i * 3 + 1] - ro.y, cz = cur.pos[i * 3 + 2] - ro.z;
    const proj = cx * rd.x + cy * rd.y + cz * rd.z;
    if (proj <= 0 || proj >= bestT) continue;
    const r = looseItems[i].reach;
    const d2 = cx * cx + cy * cy + cz * cz - proj * proj;
    if (d2 <= r * r) { best = i; bestT = proj; }
  }
  setAim(best >= 0 ? `${looseItems[best].cluster.label} · ${fmt(looseItems[best].count)} images` : '');
}

let frame = 0;
stage.onFrame(dt => {
  frame++;
  step(dt);
  const f = frames[STAGES[index].layout];
  fly.speed = 65 * Math.max(0.5, Math.min(12, camera.position.distanceTo(f.centre) / (SPREAD * 1.1)));
  fly.update(dt);
  if (hoverDirty && frame % 3 === 0) updateHover();
  if (playing && !to) {
    wait += dt;
    if (wait > 2.6) {
      wait = 0;
      if (index < STAGES.length - 1) go(index + 1);
      else { playing = false; syncPlay(); }
    }
  }
});

const startStage = Math.min(STAGES.length - 1, Math.max(0, Number(hash0.get('stage') ?? 0) || 0));
go(startStage, true);
reframe('spaced');
stage.start();
requestAnimationFrame(() => requestAnimationFrame(() => $('loading').classList.add('gone')));

window.story = {
  stage, go, reframe, toggleClean,
  get index() { return index; },
  get busy() { return !!to; },
  get metrics() { return lastMetrics; },
  meta: storyMeta, cur, frames, cubes, wrapper,
};
