# Render studies — how the big things look, and how you get inside

Gallery: http://gsv.local:8800/hunt-lab/render-gallery/ (every card opens a live demo).
Code: `visualizer/world3d/shared/` (modules, API in its README), `experiments/render-lab/` (study pages, benchmark, gallery builder),
`pipeline/render/` (atlas builder, BL test content). Data: `gsv:/data2/hunt-lab/render/` (README there).

Test content, all BL (N = 1,080,814): **165 grid blocks** (160³ voxels coarsened to 8³, blocks under 10 points
absorbed; counts 11 … 140,750, median 603) and **150 clusters** (spherical k-means on a 64-d PCA of mean-centred
embeddings; counts 3,462 … 16,712, median 6,859). Each container also has a stand-in interior: 512 members with a
fresh 3-D UMAP and a 64 px thumbnail atlas (mean 340 KB WebP).

## How the numbers were measured

`experiments/render-lab/measure.mjs`: headless Chromium (chrome-headless-shell 1234), **SwiftShader software GL on the
desktop CPU**, 1280×720, DPR 1, median of 40 frames of `render + glFinish`, all containers in view. 2,000 containers
= the same world repeated on a lattice and viewed from further away. **This is not a phone and not a GPU.** The
table is one pass on 2026-11-11 18:50–18:59 UTC with other agents' jobs running (load average 13–30 on 32 cores),
so read the milliseconds as a ranking of fill and vertex cost; an earlier pass at load ≈ 70 gave 3–5× larger numbers
with the same ordering. Draw calls, triangles and bytes are exact. Not measured: a real phone, real GPU memory,
KTX2 transcode time.

## Comparison table

Draws exclude the two sky draws (stars, fireflies). GPU memory is the atlas with mips: ETC2 (what KTX2/ETC1S
transcodes to on a phone) / uncompressed RGBA8 (what a WebP becomes).

<!-- table:start -->
| study | variant | atlas | WebP | KTX2 | GPU (ETC2 / RGBA8, with mips) | draws | tris @200 | ms @200 | tris @2,000 | ms @2,000 |
|---|---|---|---|---|---|---|---|---|---|---|
| Cube mosaic | n=2 · same on all faces | 4096² | 1.7 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.8 | 24,000 | 46.6 |
| Cube mosaic | n=4 · same on all faces | 4096² | 2.1 MB | 1.6 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.1 | 24,000 | 44.9 |
| Cube mosaic | n=8 · same on all faces | 4096² | 2.4 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.6 | 24,000 | 47.7 |
| Cube mosaic | n=16 · same on all faces | 4096² | 2.7 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 65.3 | 24,000 | 65.1 |
| Cube mosaic | n=4 · six different samples | 4096² | 3.8 MB | – | 10.7 MB / 85.3 MB | 1 | 2,400 | 41.8 | 24,000 | 47.2 |
| Cube mosaic | n=4 · each face shows its side | 4096² | 3.8 MB | 2.5 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 43.4 | 24,000 | 47.5 |
| Cube mosaic | budget 2048² · n=4 at 32 px | 2048² | 625 KB | 453 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.4 | 24,000 | 45.4 |
| Cube mosaic | budget 2048² · six faces, n=4 at 16 px | 2048² | 1.1 MB | 655 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.2 | 24,000 | 47.1 |
| Cube mosaic | budget 2048² · six faces, n=2 at 32 px | 2048² | 981 KB | 657 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 41.2 | 24,000 | 47.6 |
| Glass block | 8 billboards per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 3 | 5,600 | 106.5 | 56,000 | 269.8 |
| Glass block | 20 billboards per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 3 | 10,400 | 130.9 | 104,000 | 525.7 |
| Interior mapping | one tile per block | 4096² | 2.2 MB | 1.6 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 76 | 24,000 | 72.6 |
| Interior mapping | six tiles (walls differ) | 4096² | 3.8 MB | 2.5 MB | 10.7 MB / 85.3 MB | 1 | 2,400 | 78.5 | 24,000 | 71.4 |
| Interior mapping | budget 2048² tile | 2048² | 625 KB | 453 KB | 2.7 MB / 21.3 MB | 1 | 2,400 | 70.1 | 24,000 | 69.9 |
| Cluster shape | sphere · cubemap mosaic | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 58.7 | 864,000 | 234 |
| Cluster shape | sphere · six-face mosaic | 4096² | 3.4 MB | 2.4 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 52 | 864,000 | 221.1 |
| Cluster shape | sphere · triplanar | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 128.5 | 864,000 | 481.7 |
| Cluster shape | ellipsoid · cubemap mosaic | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 49.3 | 864,000 | 227.7 |
| Cluster shape | rounded cube | 4096² | 3.4 MB | 2.4 MB | 10.7 MB / 85.3 MB | 1 | 86,400 | 96 | 864,000 | 349.2 |
| Cluster shape | low-poly blob | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 21,600 | 45 | 216,000 | 103.5 |
| Cluster shape | impostor disc | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 1 | 400 | 27 | 4,000 | 31.4 |
| Cluster shape | cell · membrane, motes, nucleus | 4096² | 1.9 MB | 1.5 MB | 10.7 MB / 85.3 MB | 3 | 172,800 | 192.3 | 1,728,000 | 884.8 |
| LOD stack | grid blocks | 4096² | (same atlas) | | | 4 | 8,800 | 81.1 | 88,000 | 427.1 |
| LOD stack | cluster cells | 4096² | (same atlas) | | | 4 | 176,800 | 144.3 | 1,768,000 | 1000.3 |
<!-- table:end -->

## Findings

1. **For cubes, geometry and container count are free; the atlas is the whole cost.** Every opaque look is one
   draw call and 12 triangles per cube. The flat mosaic costs the same at 200 and 2,000 blocks (41–47 ms in software
   GL) and the same from a 2048² or a 4096² atlas; what differs is memory. Uncompressed, a 4096² atlas is 85 MB of GPU
   memory with mips and a 2048² one 21 MB; as KTX2 they are 10.7 MB and 2.7 MB. On a phone only the KTX2 path is
   acceptable for 4096².
2. **Interior mapping is the best value for the grid.** Same 12 triangles, same atlas tile, no extra texture, and the
   block reads as a room of pictures with real parallax as you fly past. It costs about 1.7× the flat mosaic per
   frame in software GL (70–78 ms vs 41–47 ms) and, like it, does not grow with count. Its weakness is distance: once
   a face is small on screen the depth is invisible, so the shader hands over to the flat mosaic there (blend between
   ~60 and ~30 px per face; thresholds chosen by eye).
3. **Glass + real billboards is the expensive way to get the same idea**: 107–131 ms at 200 and 270–526 ms at 2,000
   (4–7× interior mapping there) from alpha-tested quads plus a blended shell, and the pictures are smaller. Keep
   real billboards for the *near* LOD only.
4. **n = 4 is the sweet spot.** At a 256 px tile, n = 2 shows too little, n = 8 is already texture rather than
   pictures at flying distance, n = 16 is noise that only reads as average colour. Coverage (below) says the same:
   16 well-chosen images already stand for most of a container.
5. **Density sampling makes the inside most guessable; “diverse” is a trap.** Coverage = mean best cosine between
   everything inside and the images shown (64-d PCA space, mean over containers):

   | shown | random | medoid + farthest-point | density (k-means mode medoids) |
   |---|---|---|---|
   | grid, 4 | 0.775 | 0.786 | **0.832** |
   | grid, 16 | 0.850 | 0.829 | **0.880** |
   | grid, 64 | 0.897 | 0.872 | **0.914** |
   | cluster, 4 | 0.627 | 0.658 | **0.707** |
   | cluster, 16 | 0.704 | 0.670 | **0.754** |
   | cluster, 64 | 0.760 | 0.700 | **0.791** |

   Farthest-point picks the outliers (typicality 0.45–0.65 vs 0.70–0.79 for random and 0.77–0.85 for density), so
   from 16 images up it is *worse than random*. Density with 16 images covers about as well as random with 64.
   Grid blocks are much easier to summarise than k-means clusters (0.88 vs 0.75 at 16): a map neighbourhood is
   visually tighter than a 7,000-image cluster. Not done: a human guessing test; coverage is a proxy.
6. **Six-face “nearest side” mosaics are worth it for cubes, less so for spheres.** They make the block a literal
   preview of what you meet entering from that side, and they double as interior-mapping walls. Cost: six tiles per
   container, so 128 px tiles in a 4096² atlas (170 containers max) or 64 px tiles in a 2048² one.
7. **Cluster shapes:** a mosaic sphere is clean and cheap at 150–200 (52–59 ms, one draw, 432 triangles each), but
   2,000 of them is 864 k triangles and 4× the frame time in software GL (221–234 ms): past a few hundred, far ones
   should be impostor discs (2 triangles, 27–31 ms at any count; blended, so they sort badly up close). Triplanar
   costs 2.2× the cubemap mapping and blurs at the blend seams. Ellipsoids from map covariance cost nothing extra
   but add little and make entering fussier. The low-poly blob looks like a rock, wrong for this world. The **cell**
   look (membrane rim, motes, mosaic nucleus) is the one that matches the story; it is 3 draws and 3.5–4× the plain
   sphere (192 ms at 200, 885 ms at 2,000), so use it as the near/mid look, not for everything.
8. **Density cues that read:** size (clusters), rim glow and mote count, all ∝ log(count). Rim glow alone is too
   subtle on bright BL paper; motes inside an opening shell are the clearest “there is a lot in here” signal.

## Recommendation per track

**Grid:** cubes with the six-face nearest-side atlas and `look: 'interior'` (it falls back to the flat mosaic by
itself when a face is small on screen); density sampling if a single tile per block is used instead. Near LOD: the
shell dithers open (`uNearFade`) onto warm inner walls, billboards and motes. One draw call far, four near.

**Cluster:** spheres (`shape: 'sphere'`, radius ∝ count^⅓) with a density-sampled n = 4 mosaic; inside ~3 radii add
the cell layers (membrane shell + motes). Impostor discs if the count ever goes past a few thousand.

**Budget — bytes before flight for the whole top level (≤ 256 containers):**

| item | bytes |
|---|---|
| world JSON (positions, sizes, counts, colours), gzip | 4–10 KB |
| atlas 2048², n = 4 at 32 px, one tile per container, KTX2 | 440–465 KB (WebP 570–640 KB) |
| or atlas 2048², six faces, n = 4 at 16 px, KTX2 | 670 KB (WebP 1.0–1.1 MB) |
| GPU memory (ETC2 with mips) | 2.7 MB |

So **under 0.7 MB on the wire and 2.7 MB of GPU memory** for the entire top level, about the game’s existing
619 KB overview atlas. The 4096² versions (1.6–2.6 MB KTX2, 10.7 MB GPU) look sharper within ~60 m but are not needed
to read the world; better to spend those bytes on the interior you are about to enter (≈ 340 KB per interior here).

## Going inside

All treatments share one mechanism (`visualizer/world3d/shared/enter-transition.js`): the player stays put and `worldRoot`
scales up 6× and slides so the target grows from object to landscape to sky; fog is in player units, so the
neighbours become fading giants. The interior is real geometry inside the shell, so a hole in the wall shows it
through ordinary depth testing.

| treatment | what you see | passes / extra draws | hides loading? | comfort |
|---|---|---|---|---|
| **breach** (primary) | wall bulges, ripples, tears open with a hot rim; inside visible through the hole before you pass | 1 pass; +3 draws (+1 motes) | yes: holds at the rippling bulge until the interior resolves | forward motion, target centred; 1.5 s good, 0.6 s abrupt, 3 s stately |
| **dive** (fallback) | no surface effect; shell dithers away as you pass | 1 pass; +3 | no | gentlest; the right 0.6 s “quick re-entry” |
| peel | tiles let go from the touch point, thumbnails fly to their map positions | 1 pass; +3 | only before the first tile lifts | busy; needs 1.5–3 s |
| tunnel | streaked passage between the spaces | 1 pass; +4 (tube drawn over the scene) | yes, indefinitely | radial streaks + 26° FOV kick: the most provoking; never with reduced motion |
| fade | short warm dip, no travel | 1 pass; +1 | no | the reduced-motion path |

- **No treatment needs a stencil buffer or render target.** A true portal (stencil or render-to-texture) would only
  be needed if the interior were *not* placed inside the shell (for example a sub-world much larger than the
  container at the same scale). Scaling the world instead keeps the game’s single-pass posture. The one visible
  compromise: through the hole you see the interior at container scale (small and dense), and it becomes vast as
  you cross. That reads as the shrink, which is the point.
- **Primary: breach.** It is the only one that shows the hidden world *before* you are in it, which is the Magic
  School Bus beat, and its waiting state (a membrane that keeps rippling) is in-world rather than a spinner.
- **Fallback: dive.** Same camera move with nothing else: cheapest, calmest, and what breach degrades to if the
  hero shell is ever too expensive. Use the tunnel only if interiors routinely take over ~1 s to arrive.
- **Peel** explains the mechanic best (the outside pictures are the inside things) but is the busiest; a candidate
  for the first entry of a session.
- **Exit** is the same timeline backwards in 0.6× the time, re-anchored on wherever the player has flown, backing
  out through the nearest wall with the camera turning to face the container as it closes.
- Interior mood: night blue outside, dim plum walls and amber motes inside (`stage.setMood`), so arriving feels like
  somewhere else.

## Not done / not verified

- No phone or real-GPU measurement; no measurement of KTX2 transcode time or memory on device.
- The KTX2 path was checked once (`study.html?…&format=ktx2`: loads as a compressed texture with 13 mip levels and
  renders); the demos and benchmarks run on WebP, and thumbnail orientation under KTX2 was not inspected up close.
- Interiors are a 512-image sample with a quick UMAP; the real sub-worlds come from the grid / cluster agents.
- Transitions were judged from scrubbed frames and loops in headless Chromium, not felt at 60 fps on a device.
- The game’s wand, HUD and kernel are not involved; these are standalone prototypes.

## Fixes after the prototypes started using `visualizer/world3d/shared` (2026-11-11)

Reported by the grid prototype (`experiments/grid/SHARED-NOTES.md`), fixed in the shared modules, public API unchanged:

- **Tile index and other per-instance constants were interpolated varyings.** Blocks whose tile index is a multiple
  of the atlas column count sampled the neighbouring tile in speckles (19 of 375 in grid `world-v1`; every 16th
  container in the test worlds here). Now `flat` varyings, and `atlasBlock()` rounds its index. The speckle in the
  interior-mapping ("room") look was the same class of bug through a different variable: the per-instance seed fed a
  hash, so a seed off by one ulp flipped floating thumbnails on and off per pixel. Before / after, same frame, old vs
  new modules: `gsv:/data2/hunt-lab/render/shots/tile-index-before-after.png` (3,399 of 504,000 pixels changed) and
  `room-look-before-after.png` (5,381 changed).
- Fresnel `pow()` base clamped (was undefined for a slightly negative base).
- `stage.stop()` cancels the queued frame: five stop/start pairs still give one render per animation frame.
- The exit no longer ends inside a neighbouring container: it steps in from 2.6 half-sizes until the point is clear
  (`exitDistance` overrides; `containers.containerAt()` is the test). Added `stage.setFogScale()`.
- Verified in headless Chromium: `minimal.html?track=cluster` click → inside → Esc → outside; staged copies of the
  grid and cluster prototypes on the fixed modules load, enter and exit with no console errors or warnings, with
  their `shared-fixes.js` still applied on top.
