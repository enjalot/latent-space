/** world: loads a Track CLUSTER bundle (schema: /data2/hunt-lab/cluster/world-v1/README.md) and the prototype's
 *  sidecar (proto-aux: byte ranges of the full 256 px BL thumbnails). Owns every byte the prototype fetches:
 *  top.json, the top atlas, per-cluster mosaics, interiors (json + bin + atlas pages), thumbnail refs and single
 *  thumbnails by HTTP range. Does not own rendering. */
import * as THREE from 'three';
import { wrapAtlas } from 'shared/thumb-atlas.js';
import { TIER, fetchGz } from './tiles.js';

export const DATA_ROOT = '/hunt-lab/data/cluster/';
export const AUX_ROOT = '/hunt-lab/data/cluster/proto-aux/';
export const BUNDLES = {
  'world-v1': 'e-means · 150 clusters',
  'world-v1-leiden': 'balanced Leiden · 171 clusters',
  'world-v1-alt': 'EVoC · 126 clusters + 200 wilderness motes',
  'world-v1-cleiden': 'Leiden over 2,048 centroids · 153 clusters · interiors are the global map, rescaled',
  'world-v1-cleiden-umap': 'Leiden over 2,048 centroids · 153 clusters · interiors are a fresh UMAP per cluster',
  'world-v1-cleiden-blend': 'Leiden over 2,048 centroids · 153 clusters · global interiors blended half-way to equal mass',
  'world-v1-cleiden-refine': 'Leiden over 2,048 centroids · 153 clusters · global interiors refined by a short UMAP per cluster',
  'world-monet-v0': 'MONET 19.3M images · e-means 150 · the 12M head\'s map · uniform grid leaves',
  'world-monet-v1-leaf16': 'MONET 19.3M images · Leiden ~150 containers › ~2,048 sub-containers › 2^16 centroid leaves (~295 images) · the chained map',
  'world-monet-v1-leaf18': 'MONET 19.3M images · Leiden ~150 containers › ~2,048 sub-containers › 2^18 centroid leaves (~74 images) · the chained map',
  'world-monet-v1-leaf16-flat': 'MONET 19.3M images · all 2,049 sub-containers at the top level, no containers above them · the chained map',
  'world-v2-cleiden65k': 'Leiden over 65,536 centroids · 145 clusters · refined interiors · keeps 75.5% of true neighbours together (2,048 centroids: 70.8%)',
  'world-monet-104m-leaf18': 'MONET 103.6M images · Leiden 146 containers › 2,078 sub-containers › 2^18 centroid leaves (~295 images) · chain c20-18-15, N6 at the top',
  'world-monet-104m-leaf20': 'MONET 103.6M images · Leiden 146 containers › 2,078 sub-containers › 2^20 centroid leaves (~77 images) · chain c20-18-15, N6 at the top',
  // tiles branch only (deployed to tiles-proto-*, never to the live prototype)
  'world-monet-v1-leaf16-tiles': 'MONET 19.3M · flat 2,049 · tiles (far / mid / near rings, KTX2)',
  'world-monet-v1-leaf16-b98': 'MONET 19.3M · 98 containers (E2 arm B, map-only graph, a = 1) › the same 2,049 sub-containers › 2^16 leaves · tiles',
  'world-monet-v1-e3skel': 'MONET 19.3M · E3 skeleton cut: 147 containers (Leiden on a cosine-weighted 3D skeleton of 2^18) › 1,841 sub-containers › merged 2^18 leaves',
  'world-monet-v1-e3dbal': 'MONET 19.3M · E3 Voronoi cut: 138 containers (3D k-means on 2^18, map-aware balance) › 1,805 sub-containers › merged 2^18 leaves',
  'world-monet-v1-e3skel-flat': 'MONET 19.3M · E3 skeleton cut, flat: its 1,841 sub-containers at the top level',
  'world-monet-v1-e3dbal-flat': 'MONET 19.3M · E3 Voronoi cut, flat: its 1,805 sub-containers at the top level',
};
/** the MONET worlds, in the order the N key cycles them (same place kept where it can be) */
export const MONET_WORLDS = ['world-monet-v0', 'world-monet-v1-leaf16', 'world-monet-v1-e3skel', 'world-monet-v1-e3dbal', 'world-monet-v1-leaf18', 'world-monet-104m-leaf18', 'world-monet-104m-leaf20'];
/** top-level bundle of a world name ("world-monet-v1-leaf16/sub/12" -> "world-monet-v1-leaf16") */
export const bundleOf = name => name.split('/sub/')[0];
export const BUNDLE_SHORT = { 'world-v1': 'e-means', 'world-v1-leiden': 'Leiden', 'world-v1-alt': 'EVoC + wilderness', 'world-v1-cleiden': 'centroid Leiden · global', 'world-v1-cleiden-umap': '· fresh UMAP', 'world-v1-cleiden-blend': '· blended', 'world-v1-cleiden-refine': '· refined', 'world-v2-cleiden65k': 'Leiden · 65K centroids',
  'world-monet-v0': 'MONET v0', 'world-monet-v1-leaf16': 'MONET v1 · 2^16', 'world-monet-v1-leaf18': 'MONET v1 · 2^18', 'world-monet-v1-leaf16-flat': 'MONET flat · 2,049', 'world-monet-104m-leaf18': 'MONET 104M · 2^18', 'world-monet-104m-leaf20': 'MONET 104M · 2^20', 'world-monet-v1-leaf16-tiles': 'MONET tiles · 2,049', 'world-monet-v1-leaf16-b98': 'MONET E2 · 98', 'world-monet-v1-e3skel': 'MONET E3 skeleton · 147', 'world-monet-v1-e3dbal': 'MONET E3 Voronoi · 138', 'world-monet-v1-e3skel-flat': 'MONET E3 skeleton · flat', 'world-monet-v1-e3dbal-flat': 'MONET E3 Voronoi · flat' };
export const MONET_THUMBS = '/hunt-lab/data/monet-thumbs256/';
const SUBSETS = ['covers', 'medium', 'embellishments', 'plates'];

async function texture(url, anisotropy = 4) {
  const t = await new THREE.TextureLoader().loadAsync(url);
  t.flipY = false; t.generateMipmaps = true; t.colorSpace = THREE.SRGBColorSpace;
  t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter;
  t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; t.anisotropy = anisotropy; t.needsUpdate = true;
  return t;
}

export async function loadWorld(name) {
  const base = `${DATA_ROOT}${name}/`;
  const res = await fetchGz(base + 'top.json');
  if (!res.ok) throw new Error(`top.json: HTTP ${res.status}`);
  const top = await res.json();
  const clusters = top.clusters;
  const byId = new Map(clusters.map((c, i) => [c.id, i]));
  let lo = Infinity, hi = -Infinity;
  for (const c of clusters) { const l = Math.log10(Math.max(1, c.count)); lo = Math.min(lo, l); hi = Math.max(hi, l); }
  clusters.forEach((c, i) => {
    c.index = i; c.linear = new THREE.Color(c.color).toArray();
    c.fullness = (Math.log10(Math.max(1, c.count)) - lo) / Math.max(1e-6, hi - lo);
    c.p = new THREE.Vector3(...c.pos);
  });
  // spacing of the layout: median distance to the nearest other cluster (scene units); the hunt's unit of "far"
  const nn = clusters.map(c => { let d = Infinity; for (const o of clusters) if (o !== c) d = Math.min(d, c.p.distanceTo(o.p)); return d; }).sort((a, b) => a - b);
  const kinds = { cluster: clusters.filter(c => c.kind !== 'mote').length, mote: clusters.filter(c => c.kind === 'mote').length };
  return {
    name, base, top, clusters, kinds, count: clusters.length, step: nn[nn.length >> 1],
    byId: id => clusters[byId.get(id)],
    /** are a and b each other's kin (nearest clusters in embedding space, from the bundle)? */
    kin: (a, b) => a.neighbours.includes(b.id) || b.neighbours.includes(a.id),
  };
}

/** The one texture of the top level: a 128 px cell per cluster holding a 4×4 mosaic. Block index = cluster id. */
export async function loadTopAtlas(world) {
  const a = world.top.topAtlas, tex = await texture(world.base + a.file);
  return wrapAtlas(tex, { width: tex.image.width, height: tex.image.height, blockPx: a.cellPx, cols: a.cellsPerSide, n: a.tilesPerCell, faces: 1,
    ids: world.clusters.map(c => String(c.id)), colors: world.clusters.map(c => c.linear) });
}

/** Voxel-face pictures (build_faces.py): one cell per cluster holding its 8x8 mosaic scaled down, so a cluster shows
 *  the same 64 images far away as it does once its own 512 px mosaic is swapped in up close. Block index = cluster index. */
export async function loadFaceAtlas(world) {
  const base = `${AUX_ROOT}faces/${world.name}/`, j = await fetch(base + 'faces.json').then(r => { if (!r.ok) throw new Error(`faces.json: HTTP ${r.status}`); return r.json(); });
  const tex = await texture(base + 'faces.webp');
  const atlas = wrapAtlas(tex, { width: j.width, height: j.height, blockPx: j.cellPx, cols: j.cols, n: j.tiles, faces: 1, ids: world.clusters.map(c => String(c.id)), colors: world.clusters.map(c => c.linear) });
  // span (build_faces2.py): each cluster owns `span` blocks in a row and its faces take turns among them, so it shows span x tiles² images
  world.faces = j; if (j.span > 1) { atlas.span = j.span; atlas.firstBlock = i => i * j.span; }
  return atlas;
}

/** A cluster's own 512 px surface (8×8 thumbnails). Wrapped as a one-block atlas: every lookup lands on block 0. */
const mosaics = new WeakMap();               // keyed by the cluster object, so two worlds' cluster 7 never share a surface
export function loadMosaic(world, c) {
  const span = world.faces?.span > 1 ? world.faces.span : 1;      // with span, the near surface is the sidecar's strip of `span` blocks
  if (!mosaics.has(c)) mosaics.set(c, texture(span > 1 ? `${AUX_ROOT}faces/${world.name}/near/${c.id}.webp` : world.base + c.mosaic).then(tex => {
    const atlas = wrapAtlas(tex, { width: tex.image.width, height: tex.image.height, blockPx: tex.image.height, cols: span, n: world.top.mosaic.tilesPerSide, faces: 1 });
    atlas.firstBlock = () => 0; atlas.span = span; atlas.ready = true; mosaics.get(c).atlas = atlas;
    return atlas;
  }, err => { mosaics.delete(c); throw err; }));
  return mosaics.get(c);
}
export const mosaicNow = c => mosaics.get(c)?.atlas || null;

/** Interior of a cluster: metadata, points and its thumbnail atlas pages (64 px tiles, 1,024 per page). */
export async function loadInterior(world, c) {
  const bytes = { meta: 0, bin: 0 };
  const [meta, buf, pages] = await Promise.all([
    fetch(world.base + c.interior.meta).then(r => { if (!r.ok) throw new Error(`interior json: HTTP ${r.status}`); return r.text(); }).then(t => { bytes.meta = t.length; return JSON.parse(t); }),
    fetch(world.base + c.interior.bin).then(r => { if (!r.ok) throw new Error(`interior bin: HTTP ${r.status}`); return r.arrayBuffer(); }),
    Promise.all(Array.from({ length: c.interior.atlasPages }, (_, p) => texture(`${world.base}atlas/${c.id}-${p}.webp`, 2))),
  ]);
  bytes.bin = buf.byteLength;
  const n = meta.count, ia = world.top.interiorAtlas;
  return {
    meta, n, bytes, rows: new Uint32Array(buf, 0, n), xyz: new Int16Array(buf, n * 4, n * 3),
    pages: pages.map(tex => wrapAtlas(tex, { width: tex.image.width, height: tex.image.height, blockPx: ia.tilePx, cols: ia.tilesPerSide, n: 1, faces: 1 })),
    perPage: ia.tilesPerSide * ia.tilesPerSide,
  };
}

/** Sidecar: where each image's full thumbnail lives (same order as the interior's points). */
export async function loadRefs(world, c, n) {
  const res = await fetch(`${AUX_ROOT}${world.name}/refs/${c.id}.bin`);
  if (!res.ok) throw new Error(`thumbnail refs: HTTP ${res.status}`);
  const buf = await res.arrayBuffer();
  if (buf.byteLength !== n * 8) throw new Error(`thumbnail refs: ${buf.byteLength} bytes for ${n} images`);
  // MONET layout (build_monet_aux.py): u32 off | u16 len | u16 shard, shards are /hunt-lab/data/monet-thumbs256/<shard:04d>.blob
  if (world.top.thumbs === 'monet') return { monet: true, off: new Uint32Array(buf, 0, n), len: new Uint16Array(buf, n * 4, n), shard: new Uint16Array(buf, n * 6, n), bytes: buf.byteLength };
  return { off: new Uint32Array(buf, 0, n), len: new Uint16Array(buf, n * 4, n), shard: new Uint8Array(buf, n * 6, n), subset: new Uint8Array(buf, n * 7, n), bytes: buf.byteLength };
}
export const thumbRef = (refs, i) => (refs.monet ? { monet: true, shard: refs.shard[i], off: refs.off[i], len: refs.len[i] }
  : { subset: refs.subset[i], shard: refs.shard[i], off: refs.off[i], len: refs.len[i] });

/** One 256 px WebP by HTTP range. */
export async function fetchThumb(ref, signal) {
  if (ref.monet && !ref.len) throw new Error('no thumbnail for this image');
  const url = ref.monet ? `${MONET_THUMBS}${String(ref.shard).padStart(4, '0')}.blob` : `${AUX_ROOT}thumbs/bl/${SUBSETS[ref.subset]}/${String(ref.shard).padStart(5, '0')}.blob`;
  const res = await fetch(url, { headers: { Range: `bytes=${ref.off}-${ref.off + ref.len - 1}` }, signal });
  if (res.status !== 206) throw new Error(`thumb range: HTTP ${res.status}`);     // a 200 would be the whole 2,048-image shard
  return new Blob([await res.arrayBuffer()], { type: 'image/webp' });
}

// ---- the map sidecar (build_map.py): hull shapes, and the original map of all images as points / fine grid --------
export const MAP_ROOT = AUX_ROOT + 'map/';
/** Core hulls per cluster, in top.json order: [{ c, r, inr, v, f, purity, coverage }]; world.hullStats describes them. */
export async function loadHulls(world) {
  const res = await fetch(`${MAP_ROOT}${world.name}/hulls.json`);
  if (!res.ok) throw new Error(`hulls.json: HTTP ${res.status}`);
  const j = await res.json(); world.hulls = j.hulls; world.hullStats = j.stats; return j;
}
const bin = async url => { const r = await fetchGz(url); if (!r.ok) throw new Error(`${url.split('/').pop()}: HTTP ${r.status}`); return r.arrayBuffer(); };
/** Every image's place in the original 3D UMAP (int16, scene units x 32767) and its cluster index; any prefix is a uniform sample. */
export async function loadMapPoints(world) {
  const [p, l] = await Promise.all([bin(MAP_ROOT + 'points.i16.bin'), bin(`${MAP_ROOT}${world.name}/labels.u16.bin`)]);
  return { xyz: new Int16Array(p), label: new Uint16Array(l), n: l.byteLength / 2 };
}
/** The game's 160^3 grid: occupied voxels, their image counts and majority cluster. */
export async function loadMapGrid(world) {
  const [g, l] = await Promise.all([bin(MAP_ROOT + 'grid.bin'), bin(`${MAP_ROOT}${world.name}/grid.u16.bin`)]);
  const m = l.byteLength / 2;
  return { m, xyz: new Uint8Array(g, 0, m * 3), count: new Uint16Array(g.slice(m * 3)), label: new Uint16Array(l) };
}

/** Linear RGB per cluster (top.json order). 'mono': one amber for everything (colour then only means "how much").
 *  'few': six hues, one per region of the layout (k-means on the bundle positions). 'many': the bundle's own colour per cluster. */
const FEW = ['#e8a35c', '#7fb2d9', '#c98bb9', '#9bc27a', '#d97a6c', '#b9a6e0'];
export function palette(world, mode) {
  const cs = world.clusters;
  if (mode === 'many') return cs.map(c => c.linear);
  if (mode !== 'few') { const amber = new THREE.Color('#f2b66a').toArray(); return cs.map(() => amber); }
  if (!world.few) {
    const k = FEW.length, pts = cs.map(c => c.pos);
    let cen = Array.from({ length: k }, (_, i) => pts[Math.floor((i + 0.5) * pts.length / k)].slice()), asg = new Array(pts.length).fill(0);
    for (let it = 0; it < 30; it++) {
      asg = pts.map(p => { let b = 0, bd = Infinity; cen.forEach((c, j) => { const d = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2; if (d < bd) { bd = d; b = j; } }); return b; });
      cen = cen.map((c, j) => { const m = pts.filter((_, i) => asg[i] === j); return m.length ? [0, 1, 2].map(a => m.reduce((s, p) => s + p[a], 0) / m.length) : c; });
    }
    const lin = FEW.map(h => new THREE.Color(h).toArray()); world.few = asg.map(j => lin[j]);
  }
  return world.few;
}

/** Names from looking at images (pipeline/naming: sample near the median -> caption -> name against neighbours), published by
 *  pipeline/naming/publish.py. Sets on every cluster: .vocabLabel (the bundle's old phrase-list label), .place (its name),
 *  .blurb (one sentence), .places ([{ name, share }]: the stable dense places, EVoC cores, found inside it) and .named
 *  (share of its images inside any such place). */
export async function loadNames(world) {
  const res = await fetchGz(`${AUX_ROOT}names/${world.name}/names.json`);
  if (!res.ok) throw new Error(`names.json: HTTP ${res.status}`);
  const j = await res.json(); world.names = j;
  if (j.parent && world.top.parent) world.top.parent.label = j.parent;      // a sub-world: its container's own name
  world.clusters.forEach((c, i) => {
    const rec = j.clusters[i] || { named: 0, cores: [] };
    c.vocabLabel = c.label; c.named = rec.named;
    c.places = rec.cores.map(([id, n]) => ({ name: j.cores[id].name, share: n / c.count }));
    c.place = j.version === 2 ? rec.name : (c.places[0] && c.places[0].share >= 0.25 ? c.places[0].name : null);
    c.blurb = rec.description || '';
  });
}
/** Switch what a cluster is called everywhere: 'places' = the name made from its images, 'vocabulary' = the bundle's old label. */
export function applyNaming(world, mode) {
  for (const c of world.clusters) c.label = mode === 'places' && world.names ? (c.place || 'between places') : (c.vocabLabel ?? c.label);
}

/** Voxel shapes (build_shapes.py): per cluster, the cells its interior occupies. world.shapes[i] = { g, cells: Uint8Array } */
export async function loadShapes(world) {
  const base = `${AUX_ROOT}shapes/${world.name}/`;
  const [j, b] = await Promise.all([fetch(base + 'shapes.json').then(r => { if (!r.ok) throw new Error(`shapes.json: HTTP ${r.status}`); return r.json(); }), bin(base + 'shapes.bin')]);
  const all = new Uint8Array(b);
  world.shapes = j.clusters.map(c => ({ g: c.g, cells: all.subarray(c.off * 4, (c.off + c.n) * 4) }));
  // shrinkwrapped shells: a one-cell skin around the closed, air-padded leaves, in a grid of G = g + 2 * pad
  const has2 = TIER ? await fetch(base + 'wrap2.json', { method: 'HEAD' }).then(r => r.ok, () => false) : false;   // tiers skip wrap.bin when wrap2 replaces it
  if (j.clusters[0]?.w && !has2) { const w = new Uint8Array(await bin(base + 'wrap.bin'));
    world.wraps = j.clusters.map(c => ({ g: c.w.G, pad: c.w.pad, leaves: c.n, inner: c.g / c.w.G, cells: w.subarray(c.w.off * 4, (c.w.off + c.w.n) * 4) })); }
  // The current shrink wrap (build_hull.py), when the bundle has it: per cluster a TIGHT shell, drawn from outside (its
  // outward faces lie on the cluster's cubes), and inside it as `room` the shell you are in once breached, two cubes off.
  const j2 = await fetch(base + 'wrap2.json').then(r => (r.ok ? r.json() : null), () => null);
  if (j2) { const w2 = new Uint8Array(await bin(base + 'wrap2.bin')), cut = r => w2.subarray(r.off * 4, (r.off + r.n) * 4);
    world.wraps = j2.clusters.map(c => ({ g: c.t.G, pad: c.t.pad, leaves: c.n, inner: c.g / c.t.G, cells: cut(c.t), room: { g: c.r.G, pad: c.r.pad, cells: cut(c.r) } })); world.wrapRoom = j2.room; }
}
