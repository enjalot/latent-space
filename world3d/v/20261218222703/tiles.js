/** Tiles (plan latent-labs/guides/plan-hunt-tiles-three-tiers-20261122.md, steps 3 to 6): one world, three delivery tiers.
 *
 *  A tier is chosen by `?tier=mobile|web|desktop` (or `window.TILES_TIER`, set by each deployed folder). With no tier the
 *  prototype behaves exactly as before. Per tier, proto-aux/tiles/<world>/<tier>/manifest.json (build_tiles.py) gives:
 *    colour  one texel per mid picture (its mean colour), one small PNG for the whole world, fetched first: a distant
 *          cluster's faces are flat colours that turn into their pictures as it nears (range: how far out pictures are fetched)
 *    far   one picture per cluster in one small KTX2 atlas (stands in for the old top atlas; the faces' fallback without colours)
 *    mid   the world's mid atlas as horizontal strips (pages); pages are fetched nearest first, transcoded, and copied
 *          into ONE compressed GPU atlas at their row offset (no second copy on the GPU); a mask says which blocks are in
 *    near  a cluster's own block of pictures (near/<slot>.ktx2), for the nearest few, on demand (the old `sharp` layer)
 *  A byte cap (per tier) stops fetching; the far ring stays wherever the mid ring did not arrive. Signs: a pool of N
 *  plates re-labelled for the nearest N clusters in view (N = 0: the tag under the ship names the aimed one only).
 *  window.tilesStats: bytes fetched, pages, near surfaces, texture bytes held on the GPU (computed from formats and sizes). */
import * as THREE from 'three';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { wrapAtlas } from 'shared/thumb-atlas.js';
import { DATA } from './config.js';

export const TIERS = {
  mobile:  { label: 'mobile',  byteCap: 60e6,  range: 0.3, parallel: 2, sharp: 16, signs: 0,   shadows: false, preload: false },
  web:     { label: 'web workhorse', byteCap: 100e6, range: 0.55, parallel: 3, sharp: 40, signs: 30,  shadows: true,  preload: false },
  desktop: { label: 'desktop bundle', byteCap: Infinity, range: Infinity, parallel: 6, sharp: 24, signs: 100, shadows: true, preload: true },
};
const q = new URLSearchParams(location.search);
// which budget: ?tier=, else the folder's own, else by device (a phone or tablet gets the mobile one). ?tier=none: no tiles at all.
const phone = typeof matchMedia !== 'undefined' && matchMedia('(pointer: coarse)').matches;
export const TIER = q.get('tier') === 'none' ? null : TIERS[q.get('tier')] ? q.get('tier') : (TIERS[window.TILES_TIER] ? window.TILES_TIER : (phone ? 'mobile' : 'web'));
export const tierConfig = TIER ? TIERS[TIER] : null;
const AUX = DATA + 'cluster/proto-aux/';
/** fetch `url`, preferring a gzip copy beside it (`url.gz`, decompressed in the page): the LAN server sends no Content-Encoding */
export async function fetchGz(url) {
  if (TIER && typeof DecompressionStream !== 'undefined') {
    const r = await fetch(url + '.gz').catch(() => null);
    if (r && r.ok) { stats.bytes += Number(r.headers.get('content-length') || 0); return new Response(r.body.pipeThrough(new DecompressionStream('gzip'))); }
  }
  return fetch(url);
}
export const stats = window.tilesStats = { tier: TIER, bytes: 0, requests: 0, pages: 0, pagesTotal: 0, near: 0, gpuBytes: 0, transcodeMs: [], log: [] };

let loader = null;
export function initTiles(renderer) {
  if (!TIER || loader) return loader;
  loader = new KTX2Loader().setTranscoderPath(new URL('./shared/vendor/three/addons/libs/basis/', import.meta.url).href).detectSupport(renderer);
  stats.renderer = renderer; return loader;
}

function blockBytes(tex) {
  const m = tex.mipmaps[0]; return m.data.length / (Math.ceil(m.width / 4) * Math.ceil(m.height / 4));
}
function texBytes(tex) { return tex.mipmaps ? tex.mipmaps.reduce((a, m) => a + m.data.length, 0) : 0; }

async function ktx2(url) {
  const t0 = performance.now(); const res = await fetch(url); if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const buf = await res.arrayBuffer(); stats.bytes += buf.byteLength; stats.requests++;
  const t1 = performance.now();
  const tex = await new Promise((ok, bad) => loader.parse(buf, ok, bad));
  stats.transcodeMs.push(Math.round(performance.now() - t1)); if (stats.transcodeMs.length > 400) stats.transcodeMs.shift();
  tex.colorSpace = THREE.SRGBColorSpace; tex.flipY = false; tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping; tex.magFilter = THREE.LinearFilter;
  tex.minFilter = tex.mipmaps.length > 1 ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; tex.generateMipmaps = false;
  return { tex, bytes: buf.byteLength, ms: Math.round(performance.now() - t0) };
}

/** Load a world's tiles for the current tier. Returns the face atlas the top level draws with (wrapAtlas-compatible). */
export async function loadTiles(world) {
  if (!TIER || !loader) return null;
  const base = `${AUX}tiles/${world.name}/${TIER}/`, res = await fetch(base + 'manifest.json'); if (!res.ok) throw new Error(`tiles manifest: HTTP ${res.status}`);
  const man = await res.json(); stats.bytes += Number(res.headers.get('content-length') || 0); stats.requests++;
  // the far ring and the colour ring are not waited for: the clusters are drawn as flat shapes first and these arrive on top
  // (tiles.ready says which are in, tiles.coloursReady resolves when both are)
  const farP = ktx2(base + man.far.file), colour = null;
  const colourP = man.colour ? new THREE.TextureLoader().loadAsync(base + man.colour.file).then(t => { t.flipY = false; t.colorSpace = THREE.SRGBColorSpace; t.generateMipmaps = false; t.minFilter = t.magFilter = THREE.NearestFilter; stats.bytes += man.colour.bytes; stats.gpuBytes += man.colour.width * man.colour.height * 4; return t; }, () => null) : Promise.resolve(null);
  const m = man.mid, n = man.clusters;
  // mask: one texel per atlas block, 255 once its page is in
  const MW = 64, MH = Math.ceil(n / MW), mask = new Uint8Array(MW * MH);
  const maskTex = new THREE.DataTexture(mask, MW, MH, THREE.RedFormat, THREE.UnsignedByteType); maskTex.magFilter = maskTex.minFilter = THREE.NearestFilter; maskTex.needsUpdate = true;
  const placeholder = new THREE.DataTexture(new Uint8Array([24, 20, 18, 255]), 1, 1); placeholder.needsUpdate = true;
  const atlas = wrapAtlas(placeholder, { width: m.width, height: m.height, blockPx: m.blockPx, cols: m.cols, n: m.cells, faces: 1, ids: world.clusters.map(c => String(c.id)), colors: world.clusters.map(c => c.linear) });
  Object.assign(atlas.uniforms, {
    uFar: { value: placeholder }, uFCols: { value: man.far.cols }, uFBlockPx: { value: man.far.blockPx }, uFBlockUv: { value: new THREE.Vector2(man.far.blockPx / man.far.width, man.far.blockPx / man.far.height) },
    uMask: { value: maskTex }, uMaskW: { value: MW }, uMaskH: { value: MH }, uMidLevels: { value: m.levels },
    uCol: { value: colour || placeholder }, uColSize: { value: new THREE.Vector2(colour ? man.colour.width : 1, colour ? man.colour.height : 1) }, uHasCol: { value: colour ? 1 : 0 }, uTilePx: { value: m.tilePx },
  });
  const slot = man.slot, clusterOfSlot = new Int32Array(n); slot.forEach((s, i) => { clusterOfSlot[s] = i; });
  atlas.slot = slot;                 // the atlas is laid out by slot (map order), not by cluster index: top.js reads this to give each cluster its own block
  let midTex = null, inflight = 0, renderer = stats.renderer;
  const maxTex = renderer.capabilities.maxTextureSize, midFits = m.width <= maxTex && m.height <= maxTex;
  if (!midFits) console.warn(`tiles: mid atlas ${m.width}x${m.height} exceeds this GPU's ${maxTex} px; drawing the far ring only`);
  stats.maxTexture = maxTex; stats.midFits = midFits;
  const pages = m.pages.map((p, k) => ({ ...p, k, state: midFits ? 'wait' : 'skipped', centre: null }));
  stats.pagesTotal += midFits ? pages.length : 0;
  const recent = new Map();
  const tiles = {
    manifest: man, atlas, slot, pages, base,
    /** item positions (top-level local coords) -> each page's centre, for nearest-first fetching */
    setItems(items) {
      const byCluster = new Map(items.map(it => [it.cluster.index, it]));
      for (const p of pages) {
        const c = [0, 0, 0]; let k = 0;
        for (let b = p.blocks[0]; b < p.blocks[1]; b++) { const it = byCluster.get(clusterOfSlot[b]); if (!it) continue; c[0] += it.position[0]; c[1] += it.position[1]; c[2] += it.position[2]; k++; }
        p.centre = k ? c.map(v => v / k) : [0, 0, 0];
      }
      // how far the world reaches, for `range`: pictures are fetched for pages within range x that of you
      const mid3 = [0, 1, 2].map(a => items.reduce((x, it) => x + it.position[a], 0) / Math.max(1, items.length)); tiles.extent = items.reduce((x, it) => Math.max(x, Math.hypot(it.position[0] - mid3[0], it.position[1] - mid3[1], it.position[2] - mid3[2])), 1);
    },
    /** called every frame with the camera in top-level local coords */
    update(camLocal) {
      if (inflight >= tierConfig.parallel) return;
      if (!tierConfig.preload && !document.getElementById('loading')?.classList.contains('gone')) return;   // the mid ring is background: after the page is ready
      const waiting = pages.filter(p => p.state === 'wait'); if (!waiting.length) return;
      if (stats.bytes >= tierConfig.byteCap) return;
      const d = p => (p.centre ? Math.hypot(p.centre[0] - camLocal.x, p.centre[1] - camLocal.y, p.centre[2] - camLocal.z) : 0);
      waiting.sort((a, b) => d(a) - d(b));
      const reach = (tierConfig.range ?? Infinity) * (tiles.extent || Infinity);          // beyond this a cluster stays colours
      for (const p of waiting.slice(0, tierConfig.parallel - inflight)) if (d(p) <= reach) fetchPage(p);
    },
    near(c) { return nearOf(tiles, c); },
    // Keep a few turns of flight cached. The world owns this list, so it
    // cannot keep another world's textures alive after navigation.
    touch(c) {
      recent.delete(c); recent.set(c, true);
      if (recent.size <= tierConfig.sharp * 4) return;
      const oldest = recent.keys().next().value;
      recent.delete(oldest);
      nears.get(oldest).atlas.dispose();
      nears.delete(oldest);
    },
    get midLoaded() { return pages.filter(p => p.state === 'in').length; },
    get midTex() { return midTex; },
  };
  async function fetchPage(p) {
    p.state = 'fetching'; inflight++;
    try {
      const { tex, ms } = await ktx2(base + p.file);
      if (!midTex) {             // the one GPU atlas, allocated in the page's transcoded format
        const bb = blockBytes(tex), mips = [];
        for (let L = 0; L < m.levels; L++) { const w = m.width >> L, h = m.height >> L; mips.push({ data: new Uint8Array(Math.ceil(w / 4) * Math.ceil(h / 4) * bb), width: w, height: h }); }
        midTex = new THREE.CompressedTexture(mips, m.width, m.height, tex.format, tex.type);
        midTex.colorSpace = THREE.NoColorSpace; midTex.flipY = false; midTex.minFilter = m.levels > 1 ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;      // an atlas with one level has no mip chain to filter through
        midTex.magFilter = THREE.LinearFilter; midTex.generateMipmaps = false; midTex.needsUpdate = true;
        // NoColorSpace: the atlas keeps the pages' linear format and the shader decodes sRGB
        renderer.initTexture(midTex); stats.gpuBytes += mips.reduce((a, x) => a + x.data.length, 0); stats.format = tex.format;
        for (const x of mips) x.data = new Uint8Array(0);           // allocated on the GPU; the zeros are not needed on the CPU
        atlas.uniforms.uMap.value = midTex; atlas.texture = midTex;
      }
      // a page is a full-width strip, so each level's data is one contiguous run of blocks: write it straight into the atlas
      const gl = renderer.getContext(), glTex = renderer.properties.get(midTex).__webglTexture;
      renderer.state.bindTexture(gl.TEXTURE_2D, glTex); gl.pixelStorei(gl.UNPACK_ROW_LENGTH, 0); gl.pixelStorei(gl.UNPACK_SKIP_PIXELS, 0); gl.pixelStorei(gl.UNPACK_SKIP_ROWS, 0);
      for (let L = 0; L < m.levels && L < tex.mipmaps.length; L++) { const mm = tex.mipmaps[L]; gl.compressedTexSubImage2D(gl.TEXTURE_2D, L, 0, p.y >> L, mm.width, mm.height, midTex.format, mm.data); }
      const err = gl.getError(); if (err) { stats.glErrors = (stats.glErrors || 0) + 1; console.warn('tile page upload: GL error', err, p.file); }
      tex.dispose();
      for (let b = p.blocks[0]; b < p.blocks[1]; b++) mask[b] = 255;
      maskTex.needsUpdate = true; p.state = 'in'; stats.pages++; stats.log.push({ t: Math.round(performance.now()), page: p.k, bytes: p.bytes, ms });
    } catch (err) { console.warn('tile page', p.file, err.message); p.state = 'failed'; }
    inflight--;
  }
  if (tierConfig.preload && midFits) for (const p of pages) fetchPage(p);       // desktop: everything up front, no loading holds
  // the far atlas also stands in for the old 16-picture top atlas (membrane look, motes): block = slot, one picture
  tiles.farAtlas = wrapAtlas(placeholder, { width: man.far.width, height: man.far.height, blockPx: man.far.blockPx, cols: man.far.cols, n: 1, faces: 1, ids: world.clusters.map(c => String(c.id)), colors: world.clusters.map(c => c.linear) });
  tiles.ready = { far: false, colour: false };
  tiles.coloursReady = Promise.all([
    farP.then(far => { stats.gpuBytes += texBytes(far.tex); atlas.uniforms.uFar.value = far.tex; tiles.farAtlas.uniforms.uMap.value = far.tex; tiles.farAtlas.texture = far.tex; tiles.ready.far = true; }, err => console.warn('tiles: far ring', err.message)),
    colourP.then(t => { if (t) { atlas.uniforms.uCol.value = t; atlas.uniforms.uColSize.value.set(man.colour.width, man.colour.height); atlas.uniforms.uHasCol.value = 1; } tiles.ready.colour = true; }),
  ]);
  /** pictures near you: pages in, and pages wanted (in, being fetched, or waiting within range) */
  tiles.progress = camLocal => {
    const reach = (tierConfig.range ?? Infinity) * (tiles.extent || Infinity); let done = 0, total = 0;
    for (const p of pages) { if (p.state === 'in') { done++; total++; } else if (p.state === 'fetching' || (p.state === 'wait' && p.centre && Math.hypot(p.centre[0] - camLocal.x, p.centre[1] - camLocal.y, p.centre[2] - camLocal.z) <= reach)) total++; }
    return { done, total };
  };
  world.tiles = tiles; return atlas;
}

const nears = new WeakMap();
function nearOf(tiles, c) {
  if (!nears.has(c)) {
    const s = tiles.slot[c.index], nm = tiles.manifest.near;
    nears.set(c, ktx2(tiles.base + nm.pattern.replace('{slot}', s)).then(({ tex }) => {
      stats.near++; stats.gpuBytes += texBytes(tex);
      const a = wrapAtlas(tex, { width: nm.blockPx, height: nm.blockPx, blockPx: nm.blockPx, cols: 1, n: nm.cells, faces: 1 });
      a.firstBlock = () => 0; a.ready = true; nears.get(c).atlas = a; a.dispose = () => { stats.gpuBytes -= texBytes(tex); stats.near--; tex.dispose(); };
      a.touch = () => tiles.touch(c); a.touch();
      return a;
    }, err => { nears.delete(c); throw err; }));
  }
  return nears.get(c);
}
export function nearNow(c) {
  const a = nears.get(c)?.atlas;
  a?.touch();
  return a || null;
}

/** Signs for the nearest N clusters in view: a fixed pool of N plates, re-labelled as the nearest set changes. */
export function createNearSigns({ items, count, onName = it => it.cluster.label }) {
  const object = new THREE.Group(), N = Math.min(count, items.length);
  const none = { object, setHot() {}, setVisible() {}, update() {}, dispose() {} };
  if (!N) return none;
  const CW = 512, CH = 160, canvas = Object.assign(document.createElement('canvas'), { width: CW, height: CH * N }), ctx = canvas.getContext('2d');
  const map = new THREE.CanvasTexture(canvas); map.colorSpace = THREE.SRGBColorSpace; map.minFilter = THREE.LinearFilter;
  const mat = new THREE.MeshBasicMaterial({ map, fog: false, transparent: true });
  const meanReach = items.reduce((a, it) => a + it.reach, 0) / items.length, H = meanReach * 0.2, W = H * CW / CH;
  const pool = []; for (let k = 0; k < N; k++) {
    const geo = new THREE.PlaneGeometry(W, H), uv = geo.attributes.uv;
    for (let j = 0; j < uv.count; j++) uv.setXY(j, uv.getX(j), 1 - (k + 1 - uv.getY(j)) / N);
    const mesh = new THREE.Mesh(geo, mat); mesh.visible = false; object.add(mesh); pool.push({ mesh, geo, item: -1 });
  }
  function draw(k, it) {
    const y = k * CH; ctx.clearRect(0, y, CW, CH); ctx.fillStyle = 'rgba(5,20,37,.94)'; ctx.beginPath(); ctx.roundRect(4, y + 4, CW - 8, CH - 8, 14); ctx.fill();
    ctx.strokeStyle = '#66c9e3'; ctx.lineWidth = 3; ctx.beginPath(); ctx.roundRect(9, y + 9, CW - 18, CH - 18, 10); ctx.stroke();
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = '#f4fbff'; let px = 42; const text = String(onName(it) || '');
    ctx.font = `600 ${px}px system-ui, sans-serif`; while (ctx.measureText(text).width > CW - 40 && px > 14) { px -= 2; ctx.font = `600 ${px}px system-ui, sans-serif`; }
    ctx.fillText(text, CW / 2, y + 62); ctx.fillStyle = '#f0bf78'; ctx.font = '26px monospace'; ctx.fillText(`${Number(it.count).toLocaleString('en-US')} images`, CW / 2, y + 118);
  }
  const cam = new THREE.Vector3(), fr = new THREE.Frustum(), pm = new THREE.Matrix4(), v = new THREE.Vector3(), sph = new THREE.Sphere(); let next = 0, t = 0;
  return {
    object, setHot() {}, setVisible(x) { object.visible = x; },
    update(dt, camera) {
      if (!object.visible) return;
      t += dt; object.updateWorldMatrix(true, false); cam.copy(camera.position); object.worldToLocal(cam);
      if (t >= next) {
        next = t + 0.3; pm.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse); fr.setFromProjectionMatrix(pm);
        const inView = [];
        items.forEach((it, i) => { v.fromArray(it.position).applyMatrix4(object.matrixWorld); sph.set(v, it.reach); if (fr.intersectsSphere(sph)) inView.push([Math.hypot(it.position[0] - cam.x, it.position[1] - cam.y, it.position[2] - cam.z), i]); });
        inView.sort((a, b) => a[0] - b[0]); const want = new Set(inView.slice(0, N).map(x => x[1]));
        const free = pool.filter(p => !want.has(p.item)); const have = new Set(pool.map(p => p.item)); let dirty = false;
        for (const i of want) if (!have.has(i)) { const p = free.shift(); if (!p) break; p.item = i; draw(pool.indexOf(p), items[i]); dirty = true; }
        for (const p of pool) { p.mesh.visible = want.has(p.item); if (p.mesh.visible) { const it = items[p.item]; p.mesh.position.set(it.position[0], it.position[1] + it.reach * 1.15 + H, it.position[2]); } }
        if (dirty) map.needsUpdate = true;
      }
      for (const p of pool) if (p.mesh.visible) p.mesh.lookAt(camera.position);
    },
    dispose() { for (const p of pool) p.geo.dispose(); map.dispose(); mat.dispose(); },
  };
}
