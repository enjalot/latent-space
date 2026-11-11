# world-v1 — two-level GRID world bundle (BL SigLIP2, N = 1,080,814)

Served at `http://gsv.local:8800/hunt-lab/data/grid/world-v1/` (range requests work).
Built by `gsv:~/code/latent-hunt-lab/pipeline/grid/build_world.py`:

```
PY=/data/latent-basemap/umap06dev-env/bin/python
$PY build_world.py /data2/hunt-lab/grid/world-v1 c_md06 uniform 12 10 point_embed_26   # top + all interiors, ~6 min on 12 cores
```

Config (also in `top.json.config`): top-level layout `c_md06` = fresh 3D UMAP of BL (mean-centred, PCA96, cosine,
n_neighbors 30, **min_dist 0.6**), uniform cubic grid **G = 12**, blocks with fewer than **T = 10** images dissolved
with rule `point_embed_26` (each image goes to the surviving 26-neighbour block whose mean embedding is closest;
any-distance fallback). Interior of every block: fresh 3D UMAP of only that block (block-local mean-centring,
n_neighbors 15, min_dist 0.3), coordinates blended half-way to a per-axis rank transform (`alpha` 0.5), inner grid `g`
picked per block so the mean leaf holds ≈ 12 images (g ≤ 20).

Result: **375 blocks**, 86,328 leaf cells, all 375 interiors built. `world-v1-alt/` has the same schema for
`c_md03` (min_dist 0.3), G = 16.

## Files

| file | what |
| --- | --- |
| `top.json` | the whole top level (265 KB, 123 KB gzip; 33 KB gzip without `reps64`). Schema below. |
| `top-mosaic-4x4-32.webp` | 2560² atlas, one 128 px tile per block = 4×4 mosaic of 32 px thumbs (`reps`). Tile of block `id`: column `id % atlasSide`, row `floor(id / atlasSide)`. 1.28 MB. |
| `top-mosaic-8x8-32.webp` | 5120² atlas, 256 px tile per block = 8×8 mosaic of 32 px thumbs (`reps64`). 5.08 MB. |
| `top-medoid-64.webp` | 1280² atlas, one 64 px image per block (the medoid). 275 KB. |
| `mosaics/<id>.webp`, `mosaics/<id>_256.webp` | the same 4×4 mosaic as separate files at 128 px and 256 px (near LOD). |
| `blocks/<id>.bin` | interior of block `id` (binary, little-endian, layout below). |
| `atlas32/<id>.webp`, `atlas64/<id>.webp` | interior atlas: one tile per **leaf cell** (the leaf's most central image), 32 / 64 px tiles, `interior.atlasSide` tiles per row, tile `l` = leaf `l`. |
| `thumbs/` | symlink to the BL release thumbs (`bl/<subset>/<NNNNN>.blob`, 256 px WebP each) for per-image fetches by byte range. |
| `assign.npz` | `block` (N,) int32 block id per source row; `moved` (N,) bool absorbed; `ijk` (B,3); `dims`. |

## `top.json`

```
{ version, dataset, n, config, dims: [12,12,12], atlasSide: 20, textures: {file: bytes}, palette: [10 hex],
  clusterLabels: [10 names], thumbs: {base:"thumbs/bl", subsets:[...], shardRows: 2048}, interiorRegion: "all",
  blocks: [ {
    id,                    // 0..B-1, also the atlas tile index and the blocks/<id>.bin name
    ijk: [i,j,k],          // grid cell
    center: [x,y,z],       // cell centre in grid units, world centred on 0 (multiply by your block size in metres)
    size: 1,               // edge in grid units (draw smaller to open sightlines, see studies/grid/README.md)
    count,                 // images in the block after absorption;  native + absorbed
    medoid,                // source row id of the most central image
    reps: [16 row ids],    // summary: k-means (k=16) in embedding space, one medoid per cluster, biggest cluster first
    reps64: [64 row ids],  // same with k=64
    cluster, color,        // 0..9 semantic cluster of the block mean + its palette colour (distant tint)
    coherence,             // mean cosine of the block's images to the block mean (centred PCA96 space)
    interior: { g, leaves, leafMed, leafMean, leafP90, leafMax, fill, atlasSide, binBytes, atlas32Bytes, atlas64Bytes }
  } ] }
```

Row ids are rows of `/data/latent-basemap/substrates/bl-siglip2-1m/substrate.f16.npy` (= the game's row ids).

## `blocks/<id>.bin`

```
header (16 B): char[4] "HLB1", u32 n, u32 L, u16 g, u16 dim(=3)
u32 row[n]          source row ids, sorted by leaf
i16 xyz[n*3]        interior position, value/32767 in [-1,1]^3
u16 leaf[n]         leaf index 0..L-1 of each image
u16 cell[L*3]       leaf cell (i,j,k) on the g^3 inner grid; cell centre = (i+0.5)/g*2-1
u32 start[L+1]      images of leaf l are indices start[l] .. start[l+1]-1
u32 rep[L]          row id shown on the leaf's atlas tile
u8  subset[n]       thumbnail location of each image: thumbs/bl/<subsets[subset]>/<floor(thumb/2048) as %05d>.blob
u32 thumb[n]
u32 off[n]          byte offset in that blob
u16 len[n]          byte length (one WebP)
```

## Loading (plain JS)

```js
const base = 'http://gsv.local:8800/hunt-lab/data/grid/world-v1/';
const top = await (await fetch(base + 'top.json')).json();
// top level: one instanced cube per block, UV into the 4x4 atlas
for (const b of top.blocks) {
  const u = (b.id % top.atlasSide) / top.atlasSide, v = Math.floor(b.id / top.atlasSide) / top.atlasSide; // tile origin, tile = 1/atlasSide
  // place at b.center * BLOCK_METRES, tint with b.color when far
}
async function loadInterior(id) {
  const buf = await (await fetch(`${base}blocks/${id}.bin`)).arrayBuffer(), dv = new DataView(buf);
  const n = dv.getUint32(4, true), L = dv.getUint32(8, true), g = dv.getUint16(12, true);
  let o = 16; const take = (T, count) => { const a = new T(buf.slice(o, o + count * T.BYTES_PER_ELEMENT)); o += count * T.BYTES_PER_ELEMENT; return a; };
  const row = take(Uint32Array, n), xyz = take(Int16Array, n * 3), leaf = take(Uint16Array, n), cell = take(Uint16Array, L * 3),
        start = take(Uint32Array, L + 1), rep = take(Uint32Array, L), subset = take(Uint8Array, n), thumb = take(Uint32Array, n),
        off = take(Uint32Array, n), len = take(Uint16Array, n);
  return { n, L, g, row, xyz, leaf, cell, start, rep, subset, thumb, off, len };   // xyz[i]/32767 -> [-1,1]
}
async function thumbBlob(I, i) {   // one 256 px WebP by HTTP range
  const url = `${base}thumbs/bl/${top.thumbs.subsets[I.subset[i]]}/${String(Math.floor(I.thumb[i] / 2048)).padStart(5, '0')}.blob`;
  return (await fetch(url, { headers: { Range: `bytes=${I.off[i]}-${I.off[i] + I.len[i] - 1}` } })).blob();
}
```

Interior atlas: `atlas32/<id>.webp`, tile of leaf `l` at column `l % interior.atlasSide`, row `floor(l / interior.atlasSide)`.
A leaf holds `start[l+1]-start[l]` images (median 8.5, mean 12; the largest leaf in the world holds 470): show the
tile on the leaf cube, fan the images on open, as the game does today.
