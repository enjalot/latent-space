# experiments/grid — the playable Track GRID prototype

> Kept for the record, not maintained: the GRID design lost the side-by-side comparison to the cluster design, which became
> `visualizer/world3d/`. Paths renamed on 2026-11-29 (this folder was `proto/grid/`).

**Play:** http://gsv.local:8800/hunt-lab/grid-proto/ (LAN). British Library SigLIP2, N = 1,080,814.

Top level: all 375 blocks of the coarse grid (`world-v1`, G = 12), each a cube wearing a mosaic of 16 sampled
thumbnails. Aim at one, click, and you shrink through its wall into that block's own map: a fresh UMAP of only its
images, laid on a finer grid of leaf cells (about 12 images each). Click a leaf to spread its images out. Esc (or
fly out through a wall) grows you back.

It is a sibling of the cluster prototype: same shared modules (`visualizer/world3d/shared`: stage, containers, enter-transition,
interior, fly-controls), same controls, same enter/exit. What differs is what the top level *is*.

## Run / deploy

No build step: static ES modules with an import map, three.js vendored in `visualizer/world3d/shared`.

```
experiments/grid/deploy.sh        # rsync to gsv:~/.agent/hunt-lab/grid-proto/ (copies visualizer/world3d/shared in as ./shared)
```

`./shared` in this directory is a symlink to `../shared`, so the same relative imports work in the repo and in
the deployed snapshot. Data is fetched from `/hunt-lab/data/grid/<world>/…` on the same origin
(`gsv:/data2/hunt-lab/grid/world-v1`, schema in its README). Nothing is installed; the scripts below borrow
`playwright-core` from `~/code/latent-basemap/web`.

```
source ~/.nvm/nvm.sh; export LD_LIBRARY_PATH=/tmp/libs/extracted/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
node shots.mjs '<json jobs>'          # scripted flights + screenshots (see the header of the file)
node measure.mjs > measurements.json  # the numbers below
python pick_targets.py … ; python map_targets.py …   # how targets.json was made (umap06dev-env python)
```

## Controls

| | desktop | phone |
| --- | --- | --- |
| look | drag | drag |
| fly | WASD / arrows, Space or E up, Shift or Q down, Ctrl fast | move stick, lower-left |
| aim | mouse pointer (the block or leaf under it is outlined and named top-left) | the dot at screen centre |
| go into a block | click it, or Enter on the aimed block | tap it |
| open a leaf | click a picture inside, or Enter | tap it |
| hold an image up | click a card in the open leaf (click again to put it back) | tap |
| leave a leaf | Esc, `close`, or click outside the cards | `close` |
| grow back out | Esc, the `grow back out` button, the `✦ Meadow` breadcrumb, or fly through a wall | button / breadcrumb / fly out |
| hunt on/off | H or the `hunt` button | `hunt` button |
| knobs | K or the `knobs` button (open by default on wide screens, closed on phones) | `knobs` button |
| FPS / bytes readout | P, or the toggle in the knobs | knobs |

Esc / button exit backs out through the wall nearest to you; if that is the side you came in by, the camera carries
on back to where you stood before entering. Flying out through a wall leaves you in the gap just outside that wall.

## Knobs (all persist in the URL hash; `copy link` shares the setting)

| knob | what it does | default |
| --- | --- | --- |
| world | `world-v1` (G = 12, 375 blocks) or `world-v1-alt` (G = 16, 500 blocks, min_dist 0.3). Reloads. | world-v1 |
| cube fill | cube edge ÷ cell. 1 = the solid mass the grid study measured (74% of images in buried blocks); 0.55–0.7 = open lattice you can see into and fly through. Live. | 0.62 |
| size by count | 0 = every cube the same; 1 = the emptiest block draws at half size (log scale). The "how much is in here" cue, together with rim glow. | 0.5 |
| face mosaic | 1 medoid image, 4×4 or 8×8 thumbnails per face (three atlases from the bundle; 8×8 is a 5120² texture and is refused on GPUs that cannot hold it). | 4×4 |
| face look | flat mosaic, or the shared "room" interior-mapping look (parallax depth inside the cube). | flat |
| rim glow | warm fresnel rim, brighter on fuller blocks. | 0.5 |
| far tint | how soon a distant face gives way to its cluster colour (the ten hand-named block clusters). | 0.15 |
| treatment | breach (recommended by the render study), peel, dive, tunnel, fade. | breach |
| duration | 0.6 / 1.5 / 3 s to enter; exit takes 0.6× that. | 1.5 s |
| leaf spacing | metres between leaf cells once inside. The world grows by whatever factor makes that true, so a block with a 20³ inner grid becomes a 100 m room and a 4³ one a 20 m room. Next entry. | 5 m |
| leaf size | leaf tile edge ÷ leaf cell. Live. | 0.5 |
| grid ↔ map | 0 = leaves sit at their cell centres (a lattice); 1 = at the mean position of their images in the block's UMAP (organic). Next entry. | 0 |
| leaf tiles | 32 or 64 px atlas tile per leaf. Next entry. | 64 |
| sharp near thumbs | range-fetch the real 256 px thumbnail for the 14 nearest leaves and draw it, uncropped, over the atlas tile. | on |
| neighbour portals | a faint window in each wall that has a block beyond it, showing that block's mosaic. | on |
| fog / draw distance | scales the fog range (outside: 40–480 m; inside: fitted to the room). | 1 |
| fly speed | m/s outside; inside is a third of it. | 18 |
| FPS / bytes | readout: fps, CPU ms, draw calls, triangles, bytes loaded, bytes before flight, bytes for this block. | off |
| hunt, hunt target | the tiny hunt and which of its 12 targets. | off, 0 |

## The tiny hunt

`hunt` shows one target image (12 fixed rows from the bundle, `targets.json`; six are their leaf's atlas tile, six
are not and need the leaf opened). The ember at the bottom is the wand tip from the game: brighter and faster as
you get warmer, amber when you face the answer, pale side-on, blue with your back to it; one word beside it.

- **Outside:** warmth is the distance from you to the target's *block* (burning < 1.3 cells … cold > 5.8).
  Aiming at a block probes it: hot = it is the block or touches it (27 cells), warm = within 2, cool = within 4.
  The probe is deliberately not exact, so the last step is choosing by what the faces show.
- **Inside the right block:** the same, toward the target's *leaf* (thresholds scale with the inner grid), and
  aiming at a leaf probes it (hot = that leaf or one touching it).
- **Inside a wrong block:** "not in here · N blocks away", the ember goes cold and blue, and the portal on the
  wall facing the target block glows amber.
- Open a leaf, hold up the right card: found, with time, blocks entered and leaves opened. `next image` moves on.

No score, no rounds, timer only for information. It exists to feel whether two-level hot/cold works.

## Files

| file | owns |
| --- | --- |
| `index.html`, `style.css` | page, HUD, knobs panel and leaf sheet styling |
| `main.js` | the whole journey: stage, top level, aiming, enter/exit, place indicator, frame loop, `window.proto` test handles |
| `world.js` | every fetch from the bundle (top.json, atlases, block bins, leaf atlases, thumbnails by byte range) |
| `room.js` | a block's interior: wraps the shared interior, adds sharp cards, neighbour portals, hover ring, picking |
| `sheet.js` | the opened leaf (DOM) |
| `hunt.js` | hunt state, cues, ember |
| `knobs.js` | knob schema, URL-hash state, panel |
| `shared-fixes.js`, `SHARED-NOTES.md` | two shader workarounds for `visualizer/world3d/shared` and the notes for its owner |
| `targets.json`, `pick_targets.py`, `map_targets.py` | hunt targets and how they were chosen / located in each world |
| `shots.mjs`, `measure.mjs`, `measurements.json` | scripted flights, measurements |

## Measured

`measure.mjs` → `measurements.json`, 2026-11-11. Headless Chromium (chrome-headless-shell) with **SwiftShader:
software GL on the desktop CPU, while other agents held the machine at load average ≈ 30. This is not a phone and
not a GPU.** Frame times below rank fill cost and nothing more; a frame over 50 ms also stretches the transition,
because the stage caps dt (a 1.5 s entry took 2–9 s of wall clock here). Bytes, requests, draw calls and triangles
are exact (fresh browser context, no cache). The LAN server does not gzip, so JSON and JS travel at full size.

**Before flight (top level complete, nothing more is ever fetched for it):**

| | world-v1 (375 blocks) | world-v1-alt (500 blocks) |
| --- | ---: | ---: |
| total on the wire, 19 requests | **2.51 MB** | **3.06 MB** |
| – face atlas, 4×4 mosaics (WebP) | 1.28 MB | 1.73 MB |
| – three.js (two files, uncompressed) | 0.75 MB | 0.75 MB |
| – top.json (uncompressed; 123 KB gzipped, 33 KB without the unused `reps64`) | 0.34 MB | 0.45 MB |
| – shared modules + this prototype's code | 0.13 MB | 0.13 MB |
| draw calls / triangles (blocks 1, floor 1, outline 1, sky 2) | 5 / 4,548 | 5 / 6,048 |
| software-GL frame, 1280×720, start view | 46 ms | 42 ms |
| … fill 1.0 / 0.62 / 0.4 | 82 / 48 / 26 ms | 80 / 48 / 28 ms |
| … "room" face look at fill 0.62 | 65 ms | 67 ms |

With a gzipping server this would be about 1.4 MB of data (atlas + 123 KB of JSON) plus roughly 0.2 MB of
three.js (an estimate; not measured).
Frame cost follows the screen area the cubes cover (fill 1.0 costs three times fill 0.4), not the block count.

**Entering a block** (`blocks/<id>.bin` + the 64 px leaf atlas, both fetched during the transition):

| | world-v1 | world-v1-alt |
| --- | ---: | ---: |
| bytes at arrival, median block / 90th percentile / largest (all blocks, from `top.json`) | 89 KB / 658 KB / 2.24 MB | 45 KB / 548 KB / 2.04 MB |
| bytes at arrival for the block a random image lives in (image-weighted mean) | 745 KB | 681 KB |
| same with 32 px leaf tiles, median / largest / image-weighted | 49 KB / 1.09 MB / 375 KB | 23 KB / 969 KB / 339 KB |
| sharp near thumbnails, first 2.5 s inside (median of 10 blocks; 14 at a time, 4–10 KB each) | +37 KB | +58 KB |
| draw calls inside (walls 2, leaves 1, motes 1, portals ≤ 6, sharp cards ≤ 14, ring, sky) | 10–26 | 10–26 |
| software-GL frame inside, 10 blocks from 10 to 25,476 images, median / worst | 81 / 133 ms | 96 / 164 ms |
| time the transition was held waiting for bytes (LAN) | 0 ms | 0 ms |

Opening one leaf of 18 images fetched 104 KB (18 range requests). At 390×844 @2× (still software GL): 129 ms per
frame at the top level, 181 ms inside a 585-leaf block.

Checked by scripted flight, each with no console errors: entry and exit with all five treatments; a 5 s delayed
interior (the breach holds at the rippling tear with "opening…" in the place line, then completes:
`15-enter-held.png`); a failed interior fetch (toast, backs out, top level keeps working); exit by Esc, by button
and by flying through a wall; leaf open, card held; hunt found; both worlds; phone portrait with touch taps.

Screenshots: `gsv:/data2/hunt-lab/grid/shots/proto/` (`00`–`09` top level and knob extremes, `10`–`17` transition
frames, `20`–`23` inside, `30`–`31` leaf, `40`–`43` exit, `50`–`54` hunt, `60`–`65` phone,
`shared-bug-tile-speckle.png`).

**Not measured / not verified:** any real GPU or phone; touch feel (taps were synthetic; the move stick was not
driven); frame pacing at 60 fps; KTX2 (the atlases here are WebP, 26 MB of GPU memory for the 4×4 atlas as RGBA);
a slow real network; how the 8×8 atlas (5120²) behaves on a phone.

## How it feels (from scripted flights and screenshots, not from play)

What works:

- **The open lattice is the top level.** At fill 1.0 the world is one lump with a skin (`04-fill-100.png`); at
  0.62 you fly down corridors between cubes and see dozens of faces at once (`03-top-among.png`). The fill slider
  is the first thing to play with. Somewhere around 0.5–0.7 the gaps read as streets; below 0.4 the cubes become
  specks and the grid structure is all you see.
- **Block faces are legible as kinds of thing.** Sixteen density-sampled thumbnails per face is enough to say
  "initials", "portraits", "red bindings", "seals" from a distance, and neighbouring blocks visibly run into each
  other (a street of initials sorted roughly by letter: `51-hunt-hot.png`). This is the grid track's best
  argument: the map's continuity survives the coarsening.
- **The breach is the moment.** Mid-transition the block is torn open and its own little map hangs inside it
  (`12-enter-t055.png`). The interior you see through the tear is the one you arrive in.
- **Leaf → images is cheap and sharp.** The sheet shows real 256 px thumbnails; leaves are visually coherent
  (eighteen engravings of the same kind of harbour view: `30-leaf.png`).
- **The exit puts you back where you stood** when you leave the way you came, which makes "peek inside, come
  back out, try the next block" a quick loop.

What is confusing or weak:

- **Inside, a big block is another solid mass.** 585 leaves on a 10³ lattice is a wall of pale paper from most
  angles (`20-inside.png`, `23-inside-corner.png`); looking down an axis gives corridors, which helps, and the
  room-fitted fog gives some depth. Leaf size 0.35–0.5, `grid ↔ map` toward 1, and larger leaf spacing all open
  it up; none makes a 1,948-leaf room readable at a glance. The two-level structure moves the "too much at once"
  problem down a level for the biggest blocks rather than removing it. Compare this directly with the cluster
  prototype's interiors.
- **Room size is uneven.** Spacing is constant, so rooms run from 18 m (one leaf) to 100 m (inner grid 20). A few
  blocks have a large inner grid but few leaves (block 307: 101 leaves on 17³, probably a few stray points stretching its UMAP) and feel
  empty; you arrive facing a mostly dark room.
- **Faces are soft up close.** The top atlas has 32 px thumbnails; within a few metres a face is a blur
  (`02-top-near.png`). The bundle's `mosaics/<id>_256.webp` (64 px thumbnails) is not used yet; a near-LOD swap for
  the aimed block would fix the last ten metres.
- **You cannot see where in the room a block's face pictures are.** One mosaic is repeated on all six faces, so
  the side you enter by says nothing about what is behind it (the render study recommends six-face "nearest side"
  mosaics; the bundle does not have them).
- **Portals are a weak cue.** They are honest (the neighbour's own mosaic, its name on aim, amber toward the hunt
  target) but they sit behind the leaves and read as a tinted patch of wall more than a window. Flying through one
  exits the block; it does not carry you into the neighbour. A direct hop would make the two levels feel more
  connected and is the obvious next thing to try.
- **Flying out through a wall ends facing the block you left**, a few metres from its face, which fills the view.
  It is correct but momentarily blank.
- **BL is pale.** Most blocks are cream paper with grey ink; the far tint (cluster colour) is the only colour at a
  distance and it is weak by default because it also flattens grazing faces. Covers and plates are the landmarks.

The hunt, honestly: the outside cue is spatial (distance to the block), so it mostly tests flying, the same as the
game today. What is new is the hand-off: "hot" outside covers the target block and its 26 neighbours, and the
player has to pick the block by its face, go in, and read "not in here · 1 block away" if wrong. In the scripted
run of target 1 (an initial L) the right block was obvious from its face. For targets in visually mixed regions
(the cover targets) I expect several wrong entries; each costs one transition in and one out (about 2.5 s at the
default duration) plus the block's bytes. That cost per wrong guess is the number to watch when comparing with the
cluster prototype. Inside, six of the twelve targets are their leaf's tile (findable by eye) and six are not
(you open leaves near "hot"): try one of each (targets 0–5 are on a tile, 6–11 are not).

What to pay attention to when judging against the cluster prototype:

1. Fill 1.0 vs 0.62 vs 0.45 at the top level: which one would you want to fly in for ten minutes?
2. Does a block's face predict its inside? Enter five blocks you think you understand and five you do not.
3. Wrong-block cost in the hunt (count the entries; the found line reports blocks entered and leaves opened).
4. The largest block (25,476 images, labelled "story scenes & figures"; `proto.enterBlock(62)` in the browser console): is a
   1,948-leaf room browsable at all, or does it need a third level / bigger leaves?
5. `world-v1-alt` (500 smaller blocks): more, smaller rooms; does the top level stop feeling coarse?
6. Duration 0.6 s for repeat entries: after the third block the 1.5 s breach starts to feel long.

## Known rough edges

- Shared-shader workarounds live in `shared-fixes.js`; the transition's hero shell is not covered, so 19 of 375
  blocks (tile index a multiple of 20) speckle during the breach. See `SHARED-NOTES.md`.
- The "room" face look shows speckle on its floating sprites in software GL (not investigated; may be the same
  class of problem inside the shared interior-mapping code, or SwiftShader only).
- Changing `face mosaic`, `cube fill` etc. while inside a block applies when you are back outside; `leaf spacing`,
  `grid ↔ map`, `leaf tiles`, treatment and duration apply on the next entry.
- With fill near 1.0 there is no gap to settle in after an exit, so the camera ends against the face.
- The 12 hunt targets are one fixed list chosen by eye from a 40-image candidate sheet
  (`target-candidates.png`); no scoring, no similarity, no rounds.
- Sharp thumbnails load for the 14 nearest leaves only, and only once a tile is over 72 px on screen; in sparse
  big rooms you can arrive with none in range.
- The hover outline and place line use the mouse pointer on desktop and the screen centre on touch devices; there
  is no on-screen up/down control on phones (look up and push the stick).
- No keyboard path to individual cards in the leaf sheet beyond Tab; no reduced-motion default (pick `fade`).
