/** world: loads a Track GRID bundle (schema: /data2/hunt-lab/grid/world-v1/README.md).
 *  Owns every byte the prototype fetches from the bundle: top.json, the top atlases, blocks/<id>.bin,
 *  the per-block leaf atlases and single 256 px thumbnails by HTTP range. Does not own rendering. */
import * as THREE from 'three';
import { loadAtlas, wrapAtlas } from 'shared/thumb-atlas.js';

export const DATA_ROOT = '/hunt-lab/data/grid/';
export const WORLD_METRES = 288;          // world edge; the cell is WORLD_METRES / dims (24 m at G = 12, 18 m at G = 16)
export const WORLDS = { 'world-v1': 'G=12 · 375 blocks', 'world-v1-alt': 'G=16 · 500 blocks' };

const MOSAICS = {
  1: { file: 'top-medoid-64.webp', blockPx: 64, n: 1 },
  4: { file: 'top-mosaic-4x4-32.webp', blockPx: 128, n: 4 },
  8: { file: 'top-mosaic-8x8-32.webp', blockPx: 256, n: 8 },
};

export async function loadWorld(name) {
  const base = `${DATA_ROOT}${name}/`;
  const top = await (await fetch(base + 'top.json')).json();
  const cell = WORLD_METRES / top.dims[0];
  const byCell = new Map();
  const key = (i, j, k) => `${i},${j},${k}`;
  let lo = Infinity, hi = -Infinity;
  for (const b of top.blocks) { byCell.set(key(...b.ijk), b); const l = Math.log10(Math.max(1, b.count)); lo = Math.min(lo, l); hi = Math.max(hi, l); }
  for (const b of top.blocks) {
    b.fullness = (Math.log10(Math.max(1, b.count)) - lo) / Math.max(1e-6, hi - lo);     // 0 emptiest .. 1 fullest (log)
    b.linear = new THREE.Color(b.color).toArray();
  }
  const world = {
    name, base, top, cell, blocks: top.blocks, count: top.blocks.length,
    label: b => (top.clusterLabels ? top.clusterLabels[b.cluster] : null),
    /** block in the touching cell along axis (0..2), direction ±1, or null */
    neighbour(b, axis, dir) { const c = b.ijk.slice(); c[axis] += dir; return byCell.get(key(...c)) || null; },
    /** Chebyshev distance between two blocks, in cells */
    cellsApart: (a, b) => Math.max(Math.abs(a.ijk[0] - b.ijk[0]), Math.abs(a.ijk[1] - b.ijk[1]), Math.abs(a.ijk[2] - b.ijk[2])),
    centre: (b, out = new THREE.Vector3()) => out.set(b.center[0] * cell, b.center[1] * cell, b.center[2] * cell),
  };
  return world;
}

/** Top-level face atlas: density 1 (medoid), 4 (4×4 mosaic) or 8 (8×8). One tile per block, tile index = block id. */
export async function loadTopAtlas(world, density) {
  const m = MOSAICS[density] || MOSAICS[4], side = world.top.atlasSide;
  const index = {
    image: m.file, width: side * m.blockPx, height: side * m.blockPx, blockPx: m.blockPx, cols: side, n: m.n, faces: 1,
    ids: world.blocks.map(b => String(b.id)), colors: world.blocks.map(b => b.linear), bytes: world.top.textures[m.file],
  };
  return loadAtlas({ index, base: world.base }, { anisotropy: 4 });
}

/** blocks/<id>.bin → typed arrays (see the bundle README). */
export async function loadBlock(world, id) {
  const res = await fetch(`${world.base}blocks/${id}.bin`);
  if (!res.ok) throw new Error(`block ${id}: HTTP ${res.status}`);
  const buf = await res.arrayBuffer(), dv = new DataView(buf);
  if (dv.getUint32(0, true) !== 0x31424c48) throw new Error(`block ${id}: not an HLB1 file`);
  const n = dv.getUint32(4, true), L = dv.getUint32(8, true), g = dv.getUint16(12, true);
  let o = 16;
  const take = (T, count) => { const a = new T(buf.slice(o, o + count * T.BYTES_PER_ELEMENT)); o += count * T.BYTES_PER_ELEMENT; return a; };
  const I = { id, n, L, g, bytes: buf.byteLength };
  I.row = take(Uint32Array, n); I.xyz = take(Int16Array, n * 3); I.leaf = take(Uint16Array, n); I.cell = take(Uint16Array, L * 3);
  I.start = take(Uint32Array, L + 1); I.rep = take(Uint32Array, L); I.subset = take(Uint8Array, n); I.thumb = take(Uint32Array, n);
  I.off = take(Uint32Array, n); I.len = take(Uint16Array, n);
  // index (into the per-image arrays) of each leaf's tile image, for sharp near thumbnails
  I.repIndex = new Uint32Array(L);
  for (let l = 0; l < L; l++) { I.repIndex[l] = I.start[l]; for (let i = I.start[l]; i < I.start[l + 1]; i++) if (I.row[i] === I.rep[l]) { I.repIndex[l] = i; break; } }
  return I;
}

/** Leaf atlas of a block: one tile per leaf cell (32 or 64 px), tile l = leaf l. */
export async function loadLeafAtlas(world, block, px = 64) {
  const side = block.interior.atlasSide;
  const texture = await new THREE.TextureLoader().loadAsync(`${world.base}atlas${px}/${block.id}.webp`);
  texture.flipY = false; texture.generateMipmaps = true; texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearMipmapLinearFilter; texture.magFilter = THREE.LinearFilter;
  texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping; texture.anisotropy = 2; texture.needsUpdate = true;
  const w = texture.image.width, h = texture.image.height;
  return wrapAtlas(texture, { width: w, height: h, blockPx: Math.round(w / side), cols: side, n: 1, faces: 1 });
}

export function thumbUrl(world, subset, thumb) {
  return `${world.base}${world.top.thumbs.base}/${world.top.thumbs.subsets[subset]}/${String(Math.floor(thumb / world.top.thumbs.shardRows)).padStart(5, '0')}.blob`;
}

/** One 256 px WebP by HTTP range. `ref` = { subset, thumb, off, len }. Aborts with the signal. */
export async function fetchThumb(world, ref, signal) {
  const res = await fetch(thumbUrl(world, ref.subset, ref.thumb), { headers: { Range: `bytes=${ref.off}-${ref.off + ref.len - 1}` }, signal });
  if (res.status !== 206) throw new Error(`thumb range: HTTP ${res.status}`);     // a 200 would be the whole 2,048-image shard
  return new Blob([await res.arrayBuffer()], { type: 'image/webp' });
}
export const thumbRef = (I, i) => ({ subset: I.subset[i], thumb: I.thumb[i], off: I.off[i], len: I.len[i] });
