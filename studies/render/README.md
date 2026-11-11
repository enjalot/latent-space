# Render studies — how the big things look, and how you get inside

Gallery: http://gsv.local:8800/hunt-lab/render-gallery/ (every card opens a live demo).
Code: `proto/shared/` (modules, API in its README), `proto/render-lab/` (study pages, benchmark, gallery builder),
`pipeline/render/` (atlas builder, BL test content). Data: `gsv:/data2/hunt-lab/render/` (README there).

Test content, all BL (N = 1,080,814): **165 grid blocks** (160³ voxels coarsened to 8³, blocks under 10 points
absorbed; counts 11 … 140,750, median 603) and **150 clusters** (spherical k-means on a 64-d PCA of mean-centred
embeddings; counts 3,462 … 16,712, median 6,859). Each container also has a stand-in interior: 512 members with a
fresh 3-D UMAP and a 64 px thumbnail atlas (mean 340 KB WebP).

## How the numbers were measured

`proto/render-lab/measure.mjs`: headless Chromium (chrome-headless-shell 1234), **SwiftShader software GL on the
desktop CPU**, 1280×720, DPR 1, median of 40 frames of `render + glFinish`, all containers in view. 2,000 containers
= the same world repeated on a lattice and viewed from further away. **This is not a phone and not a GPU.** The
machine was also heavily loaded by other agents (load average ≈ 70 on 32 cores) during the run, so absolute
milliseconds are inflated several-fold and noisy (±20%); read them as a ranking of fill cost, nothing more.
Draw calls, triangles and bytes are exact. Not measured: a real phone, real GPU memory, KTX2 transcode time.

## Comparison table

Draws exclude the two sky draws (stars, fireflies). GPU memory is the atlas with mips: ETC2 (what KTX2/ETC1S
transcodes to on a phone) / uncompressed RGBA8 (what a WebP becomes).

<!-- table:start -->
<!-- table:end -->

## Findings

1. **Geometry is free; the atlas is the whole cost.** Every opaque look is one draw call and 12 triangles per cube
   (768 per sphere). Software-GL frame time barely moves between 200 and 2,000 containers and tracks screen coverage
   and texture size instead: the 2048² atlases are consistently cheaper per frame than the 4096² ones. Uncompressed,
   a 4096² atlas is 85 MB of GPU memory with mips, a 2048² one 21 MB; as KTX2 they are 10.7 MB and 2.7 MB. On a phone
   only the KTX2 path is acceptable for 4096².
2. **Interior mapping is the best value for the grid.** Same 12 triangles, same atlas tile, no extra texture, and the
   block reads as a room of pictures with real parallax as you fly past. In software GL it cost the same as the flat
   mosaic within noise. Its weakness is distance: under ~40 px on screen the depth is invisible, so it should hand
   over to the flat mosaic there (same atlas, same shader family).
3. **Glass + real billboards is the expensive way to get the same idea**: 2–3× the frame time of interior mapping at
   2,000 containers (overdraw from 16–40 k alpha-tested quads plus a blended shell), and the pictures are smaller.
   Keep real billboards for the *near* LOD only.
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
7. **Cluster shapes:** the six-face mosaic on a sphere is clean and cheap. Triplanar blurs at the blend seams and
   costs three texture reads. Ellipsoids from map covariance add little and make picking and entering fussier. The
   low-poly blob looks like a rock, wrong for this world. The impostor disc is 2 triangles and good past ~100 m but
   it is blended, so it sorts badly up close. The **cell** look (membrane rim, motes, mosaic nucleus) is the one
   that matches the story; it is 3 draws and blended overdraw, so use it as the near/mid look, not for 2,000.
8. **Density cues that read:** size (clusters), rim glow and mote count, all ∝ log(count). Rim glow alone is too
   subtle on bright BL paper; motes inside an opening shell are the clearest “there is a lot in here” signal.

## Recommendation per track

**Grid:** cubes with the six-face nearest-side atlas, `look: 'interior'` when a block is larger than ~40 px on
screen and `look: 'mosaic'` beyond; sampling = density for the far tile. Near LOD: shell dithers open
(`uNearFade`) onto warm inner walls. One draw call far, three near.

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

All treatments share one mechanism (`proto/shared/enter-transition.js`): the player stays put and `worldRoot`
scales up 8× and slides so the target grows from object to landscape to sky; fog is in player units, so the
neighbours become fading giants. The interior is real geometry inside the shell, so a hole in the wall shows it
through ordinary depth testing.

| treatment | what you see | passes / extra draws | hides loading? | comfort |
|---|---|---|---|---|
| **breach** (primary) | wall bulges, ripples, tears open with a hot rim; inside visible through the hole before you pass | 1 pass; +3 draws (+1 motes) | yes: holds at the rippling bulge until the interior resolves | forward motion, target centred; 1.5 s good, 0.6 s abrupt, 3 s stately |
| **dive** (fallback) | no surface effect; shell dithers away as you pass | 1 pass; +3 | no | gentlest; the right 0.6 s “quick re-entry” |
| peel | tiles let go from the touch point, thumbnails fly to their map positions | 1 pass; +3 | only before the first tile lifts | busy; needs 1.5–3 s |
| tunnel | streaked passage between the spaces | 1 pass; +4 (tube drawn over the scene) | yes, indefinitely | radial streaks + 26° FOV kick: the most provoking; never with reduced motion |
| fade | 0.3 s warm dip, no travel | 1 pass; +1 | no | the reduced-motion path |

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
- The KTX2 loader path exists in `thumb-atlas.js` but the demos run on WebP.
- Interior-mapping → flat-mosaic hand-over by distance is recommended, not implemented (two looks exist separately).
- Interiors are a 512-image sample with a quick UMAP; the real sub-worlds come from the grid / cluster agents.
- Transitions were judged from scrubbed frames and loops in headless Chromium, not felt at 60 fps on a device.
- The game’s wand, HUD and kernel are not involved; these are standalone prototypes.
