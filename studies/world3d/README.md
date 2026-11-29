# The 3D viewer's design record (began as the playable Track CLUSTER prototype)

> This is the dated record of how `visualizer/world3d/` came to be; the viewer's own README describes it as it is.
> Paths renamed on 2026-11-29: the viewer was `proto/cluster/`, `shared/` was `proto/shared/`; the data builders
> (`build_*.py`) are in `pipeline/world3d/` (`build_members.py` in `experiments/explainers/`), the story, shapes and
> breach pages in `experiments/explainers/`, and `shots.mjs` in `visualizer/world3d/tools/`. Sections below name files
> by name only.

**Play:** http://gsv.local:8800/hunt-lab/cluster-proto/ (LAN). Sibling for comparison: `/hunt-lab/grid-proto/`.

The top level is 150–326 clusters of the British Library set (N = 1,080,814) drawn as picture-covered cells, all
there from the first frame. Aim at one, shrink through its membrane, and arrive in that cluster's own map; grow
back out. Standalone static page on `./shared` (three.js vendored, no build step); it does not touch the game.

| file | owns |
| --- | --- |
| `main.js` | the journey: stage, flight, aim, enter / exit, HUD, name tags, knob reactions, test handles (`window.proto`) |
| `world.js` | every byte fetched: `top.json`, top atlas, per-cluster mosaic, interior (json + bin + atlas pages), thumbnail refs, range-fetched 256 px thumbnails |
| `top.js` | the top level: shapes, far lanterns, near cell look, constellation lines, wilderness, picking, facades for the shared transition |
| `cell.js` | a cluster's inside: pictures on its map, sharp cards, landmarks, kin windows, hover |
| `hunt.js`, `sheet.js`, `knobs.js`, `style.css` | same mechanics and look as the grid prototype's files of the same name |
| `../../pipeline/world3d/build_*.py` | sidecar data builders (`build_aux.py`: thumbnail byte ranges per cluster in `gsv:/data2/hunt-lab/cluster/proto-aux/`, README there, and this folder's `targets.json`) |
| `shots.mjs` | scripted flights in headless Chromium (screenshots + measurements) |
| `shared/` | the three.js building blocks (stage, containers, interior, enter transition, fly controls, thumbnail atlas) and vendored three.js 0.185.1; API in `shared/README.md` |
| `SHARED-NOTES.md` | what I would change in `shared/`, with the local wrap for each |

## Run / deploy

```
./deploy.sh        # rsync to ~/.agent/hunt-lab/cluster-proto/ (shared modules copied in; no build)
/data2/hunt-lab/cluster/venv/bin/python ../../pipeline/world3d/build_aux.py   # only if a bundle or the grid's hunt targets change
source ~/.nvm/nvm.sh && node shots.mjs jobs.json          # job format in the file header
```

Data comes from `/hunt-lab/data/cluster/world-v1{,-leiden,-alt}/` and `/hunt-lab/data/cluster/proto-aux/`.

## Controls (same as the grid prototype unless marked)

- Desktop: drag to look, WASD / arrows fly, Space / E up, Shift / Q down, Ctrl fast. Click a cluster (or aim and
  press Enter) to go in; click a picture inside to open its leaf; click an image to hold it up. Esc backs out
  (leaf, then cluster). Flying out through the membrane also exits.
- Phone: drag to look, lower-left stick to move, tap a cluster / picture. **New here:** ▲ ▼ buttons to rise and
  descend. The dot at screen centre is the aim.
- Keys: `H` hunt, `K` knobs, `P` FPS / bytes readout, `L` constellation lines, **`1` `2` `3` switch clustering**
  (also the three-way switch at the top of the screen; it reloads and keeps the other settings).
- Every knob is in the URL hash, e.g. `#world=world-v1-alt&wild=cells&duration=3`.

## Knobs

| group | knob | notes |
| --- | --- | --- |
| World | clustering | e-means k=150 · balanced Leiden 171 · EVoC 126 clusters + 200 motes |
| | wilderness | EVoC only: `dust` (bubbles of drifting pictures) · `cells` (motes drawn like clusters) · `hidden` |
| Clusters | shape | sphere · ellipsoid (bundle axes) · rounded cube · blob (shared low-poly noise, **not** the bundle's 42 blob radii) |
| | surface look | `cell` (membrane + sparks on the nearest 8) · plain mosaic · triplanar |
| | near surface | `atlas` = the 4×4 top atlas only, nothing on demand (default) · `sharp` = nearest four also get their 8×8 mosaic (≈50 KB each) |
| | world spacing, cluster size | metres per layout unit (260); radius multiplier (1 = bundle radii, zero overlap) |
| | constellation lines, name tags, far lanterns, rim glow, far tint | |
| Going in | treatment, duration | breach · peel · dive · tunnel · fade; 0.6 / 1.5 / 3 s |
| Inside | leaf spacing | metres per leaf cell; sets how much you shrink (next entry) |
| | picture size, shows | pictures (≤ 8 per leaf at their map position) or one face per leaf |
| | ease piles apart | pushes overlapping pictures to about one picture-width apart (≤ 1.5 widths from true position) |
| | sharp near thumbs, kin windows | 16 nearest pictures swap to 256 px; windows on the membrane toward the 5 most similar clusters |
| Air / Readouts | fog, fly speed, FPS / bytes, hunt, hunt target | |

## 2026-11-17 (fourth round): glass walls, hopping, stable pictures, story page

- **Story page, revised the same evening** (owner notes): six stages now. The map as the fine grid → each cell coloured
  by its dominant cluster → the cells fly into their cluster's voxel shape (one instanced layer interpolating between
  map place and a voxel of the shape, then handing over to the cluster's own voxels) → shrinkwrapped → spaced apart →
  pictures on, colours off. Clusters have one distinct colour each (golden-angle hues); the `pictures` pill (key `T`)
  switches colour and images at any stage; the packed-by-similarity stage is gone. Checked on studio, screenshots
  `gsv:/data2/hunt-lab/cluster/shots/studio6/`. The original description follows.
- **Story page:** http://gsv.local:8800/hunt-lab/cluster-proto/story.html (`story.html`, `story.js`). Five stages on
  the refined centroid-Leiden world, animated: the map as the fine grid → clusters as loose voxels → shrinkwrapped
  shells → spaced apart → packed by similarity. Keys 1–5 or `[` `]`, or play. Nothing is rebuilt between stages:
  each voxel layer has a grow uniform, and clusters move through a per-cluster offset texture (`setOffsets`).
- **Inside a shell the walls are glass** (faint panes, bright frames, slow bands of light) and the rest of the world
  stays visible through them. Aiming at a cluster through the wall shimmers it; clicking it flies you out and into it.
  Kin windows are not drawn in shells (the real neighbours are visible).
- **Same pictures far and near.** Voxel faces now come from a per-bundle face atlas (`build_faces.py`,
  `proto-aux/faces/<bundle>/faces.webp`): each cluster's own 8×8 mosaic scaled to 256 px, so 64 images per cluster at
  32 px (26 px for the 326-shape EVoC world), 2.6–4.0 MB per world. Up close the 512 px mosaic replaces it: the same
  64 images in the same places at 64 px. Before, far used the 16-image top atlas and near a different 64.
- **Shells have no gaps** between squares (the loose-voxel shape keeps them).
- Camera depth range is 1 m – 60 km outside (the population-sized world is about 1.5 km across) and 0.15 m – 60 km inside.
- Checked on studio (Chrome, M2 Max): 60 fps top level and inside; hop through a wall and the five story stages pass.
  Screenshots `gsv:/data2/hunt-lab/cluster/shots/studio5/`.

## 2026-11-17 (third round): shrinkwrapped shells, shimmer, live inside knobs, tests on studio

- **Shell shape** (`shape = wrap`, default). The leaves are closed into one piece (dilate then erode, smallest radius
  that leaves a single component), holes filled, grown by two cells of air, and the shell is the one-cell skin around
  that (`build_shapes.py` → `wrap.bin`). Always one connected container; spread-out interiors get large shells
  (closing radius median 1, max 20–40 cells depending on the world). Inside, the skin stays as a dim picture wall, the
  leaves have two cells of air around them, and you leave by crossing the skin. `loose voxels` is the previous shape.
- **Arrival** is just inside the skin (two cells past where the shell is first entered), not 22% of the way to the centre.
- **Only exposed faces are drawn** (one instanced quad per face): 588K triangles for a world of shells, was 1.25M.
- **Z-fighting:** the sharper near copy of a voxel shape was 0.4% larger than the one under it; it is now the same size
  with a polygon offset, and outside the camera's near plane is 1 m (0.08 m inside).
- **Aim** on a voxel shape is a shimmer across all its faces (no ring).
- **Leaf knobs apply while inside:** spacing rescales the world around you; `shows` and `ease` rebuild the interior in place.
- **Cluster size** options are now population / all the same / spread in the original map. The old `bundle` option did
  nothing: the bundles' radii were already proportional to the cube root of the image count.
- **Tests run on studio** (gsv is busy with training): `studio-shots.cjs` drives studio's Chrome over
  `ssh -R 8800:localhost:8800 studio.local` (copy it and a jobs file to `~/.cache/moonshine-webkit-test/`).
  Apple M2 Max, Metal: 58–60 fps at the top level of three worlds and inside; enter, live knob changes and exit pass.
  Screenshots `gsv:/data2/hunt-lab/cluster/shots/studio4/`.

## 2026-11-17 (second round): voxel shapes, size by population, spaced layouts

Owner found the hulls ugly and the rooms inside small clusters cramped. Now the default:

- **Voxel shapes** (`shape = voxels`). A cluster is drawn as the cells its interior occupies: one small cube per leaf
  cell of its own grid, plus gaps filled where 14 of 26 neighbours are occupied (`build_shapes.py`,
  `gsv:/data2/hunt-lab/cluster/proto-aux/shapes/<bundle>/`, about 19K voxels and 75 KB per bundle). Each face shows
  one thumbnail of the cluster's mosaic; the frame is brighter where the leaf holds more images. `shared/containers.js`
  `createVoxels` (one instanced draw, same api as the other shapes; unit space is the grid's bounding cube).
- **The inside is the same lattice.** The room is the grid's bounding cube and the leaves (cubes by default now) sit in
  the cells the outside voxels occupied, so the shape outside is the shape inside. On entry the voxels melt away from
  the entry point.
- **Size by population** (`cluster size = population`): every image gets the same volume, so a cluster's volume is its
  image count; the voxel edge is set per cluster to make that true. `bundle` restores the bundle's radii.
- **Layouts** (`M` cycles): `packed` (the bundle's similarity layout), `spaced` (clusters start at their place in the
  original map and are pushed apart), `map` (true places, shapes overlap; points and fine grid available). Packed and
  spaced are relaxed in the page until bounding spheres are `air between clusters` (1.3) apart.
- Because the shape comes from the interior, worlds 4–7 (same clusters, different interiors) now also look different
  from outside. Before this they were identical outside by construction.
- Hulls remain as `shape = hull`. Screenshots: `gsv:/data2/hunt-lab/cluster/shots/proto3/`. Headless checks only.

## 2026-11-17: hull shapes, the original map, cube leaves, count glow, one colour, faster flight

Owner feedback after flying the first version. What changed (all knobs, all in the URL hash):

| what | where | default |
| --- | --- | --- |
| **Hull shapes.** Each cluster is the convex hull of its core in the original BL 3D UMAP: the 30% of its members nearest its densest spot, reduced to support points along 96 directions (median 41 vertices, about 80 triangles). `shared/containers.js` `createHulls` has the same api as `createContainers` (pick, hero, containerAt) plus `wallAt` and `contains`. | Clusters › shape | `hull` |
| **Map layout** (`M`, or the `map` pill). Clusters sit where their core is in the original map instead of the packed layout. Layers on top: every image as a point (`O`: 300K sample / all 1,080,814 / off), the game's 160³ grid as small cubes (`G`, 14,688 voxels, size and brightness by count), hulls on or off (`C`). Aiming at a hull lights up all of that cluster's points. | World › layout, The original map | `packed` |
| **Cube leaves** (`B`). One cube per leaf at its grid cell, side = cube root of its image count (volume = count, capped at the 95th percentile), frame brightness = count, up to six sampled pictures on the faces. | Inside › shows | `pictures` |
| **Glow means count.** The halo's reach and brightness and the light inside a shape are linear in the number of images (largest cluster = 1). The old coloured lanterns are gone. | Clusters › count halo, count light | 0.7, 0.5 |
| **Colours.** One amber for everything; six by region of the layout; or the bundle's one per cluster. | Clusters › colours | `mono` |
| **Flight.** `speed` is now the speed beside a cluster (60 m/s, was 18) and rises up to 8× with the gap to the nearest cluster. Inside is a fixed 9 m/s. Same rule in the grid prototype (45 m/s beside a block). | Air › fly speed | 60 |
| **Light and air.** Neutral daylight on the pictures (was a blue moonlit multiply), ink deepened (gamma 1.45), near-black sky, fog starts at 1.3 × spacing (was 0.3), 8×8 mosaics for the nearest ten shapes by default, neutral inner wall. | — | — |

The "blob" shape of the first version was decorative noise from a shader, not data; it is still there as `noise blob`.

**What the hulls say** (`build_map.py`, stats in each `hulls.json`): clusters are not convex regions of the original map.
A hull of all members of a cluster contains other clusters' images almost entirely: median purity 1.3–1.7% and 97–98% of
all images inside three or more hulls (e-means, Leiden, centroid Leiden). Half of a cluster sits within 0.02 of its
densest spot (the map is 1 wide) and the rest trails out to 0.10. The 30% core hulls are what is drawn:

| bundle | hull purity, median | images in no / one / two / three+ hulls |
| --- | ---: | --- |
| world-v1 (e-means 150) | 57% | 51% / 33% / 10% / 6% |
| world-v1-leiden (171) | 76% | 59% / 31% / 6% / 3% |
| world-v1-alt (EVoC 126 + 200 motes) | 70% | 24% / 27% / 18% / 31% |
| world-v1-cleiden (153) | 53% | 50% / 34% / 11% / 6% |

Inside a hull the interior is the ball inscribed in it, so the room is smaller than the shape in thin hulls.
Checked only in scripted headless flights (software GL): every bundle, both layouts, cube leaves, enter and exit, no
console errors. Screenshots: `gsv:/data2/hunt-lab/cluster/shots/proto2/`. Sidecar: `gsv:/data2/hunt-lab/cluster/proto-aux/map/` (README there).

## What is built

1. **Top level.** Position = bundle layout × spacing; radius = bundle radius; surface = the cluster's cell of the
   single top atlas. Far: the shape fogs out and a halo in the cluster's colour (hue = district) takes over, so
   the whole constellation stays countable. Near (within ~6 radii): a membrane lifts off the surface with sparks
   under it. Lines join each cluster to its two most similar clusters; aiming at one lights its five kin in amber
   and names them. Up to seven quiet name tags label what is near.
2. **Enter.** Shared transition, all five treatments, three durations. The interior loads while it plays and the
   shared timeline holds at the bulge if it is late. A failed load says so and backs out.
3. **Interior.** The cluster's fresh UMAP mapped from the bundle's cube onto a ball (so nothing pokes through a
   round membrane), up to 2,238 pictures (the largest e-means cluster). The 16 nearest become real 256 px thumbnails. Click a picture →
   a sheet of every image in its leaf (range-fetched as they scroll in). Landmarks glow where sub-groups live.
   Exit by Esc, button, breadcrumb or flying out; Esc returns you to where you stood.
4. **Sense of place.** Breadcrumb `Meadow › label`, `Cluster x of N · images · leaves`; kin windows on the
   membrane show and name the nearest clusters in their true direction.
5. **Wilderness.** Motes are faint blue bubbles holding nine drifting pictures and stray lights; they can be
   aimed at, entered (the bubble tears) and browsed like a cluster.
6. **Hunt.** The grid prototype's twelve target images, located in each bundle. Ember + word: outside it warms
   with distance to the target's cluster (in layout steps); aiming at a cluster says hot / warm / cool / cold
   (hot = the cluster, its kin, or within 1.3 steps: coarse on purpose). Inside the right cluster it warms toward
   the image's place and aiming at a leaf probes it; inside a wrong one it says `not in here · n steps away` and
   the kin window nearest the target's direction glows amber.

## Measured (2026-11-11)

Headless Chromium, **SwiftShader software GL on a CPU that other agents kept at load ≈ 27**, 1280×720, DPR 1,
median of 20–24 frames of render + `readPixels`. **This is not a phone and not a GPU**; the milliseconds rank
fill cost and swing 2× between runs. Draw calls, triangles and bytes are exact.

| | e-means | Leiden | EVoC + wilderness |
| --- | ---: | ---: | ---: |
| things at the top level | 150 | 171 | 326 |
| **top-level data before flight** (`top.json` + atlas) | **740 KB** | 852 KB | 1,634 KB |
| … as a share of the bundle | 0.62% of 118.8 MB | 0.70% of 121.7 MB | 1.26% of 129.9 MB |
| page code on top of that (three.js + modules, uncompressed) | ≈ 0.9 MB | same | same |
| frame, whole constellation from outside | 77 ms · 6 draws · 116K tris | 100 ms · 7 · 132K | 242 ms · 9 · 255K |
| frame, inside the layout | 56 ms | 151 ms | 279 ms |
| frame, 3 radii from the largest cluster (screen full of surface) | 165 ms | 311 ms | 527 ms |
| frame, inside a cluster (largest / mid-sized) | 81 / 183 ms · 32 draws · 5K tris | 62 / 122 ms | 238 / 115 ms; mote 107 ms |
| **bytes to enter a cluster**, min / median / max | 188 / **725** / 2,717 KB | 35 / 687 / 1,600 KB | clusters 29 / 251 / 2,017 KB; motes 135 / 325 / 947 KB |
| … of which thumbnail atlas pages (median) | 595 KB | 564 KB | 201 / 271 KB |
| … of which the prototype's thumbnail refs (median) | 54 KB | 50 KB | 18 / 23 KB |

- Entry bytes are exact file sizes (interior json + bin + all atlas pages + refs); the browser measured the same
  (largest e-means cluster 2.53 MB, a mid-sized one 0.83 MB including 16 sharp thumbnails).
- After entry: 16 sharp thumbnails ≈ 140–170 KB; opening a leaf loads what scrolls into view (30 images ≈ 290 KB).
- The always-on membrane layer over all clusters cost 170 of 250 ms from outside; it is now built only for the
  nearest eight (77 ms). In the EVoC world the 200 blended bubbles and 1,800 sprites are the cost.
- All scripted flights (three bundles, five treatments, four shapes, three wilderness modes, hunt found, wall exit,
  phone 390×844 touch) finished with no console errors on the deployed URL.

Screenshots: `gsv:/data2/hunt-lab/cluster/shots/proto/` (`01` top from outside ×3 bundles, `02` from inside the
layout, `03` near look, `04` breach at t = 0 … 1 and exit, `05` interiors, `06` leaf open, `07` wilderness,
`08` phone portrait, `minimal-*` the shared example's cluster track).

## How it feels (from scripted flights and screenshots, not from hands on a device)

**Works**
- From outside, one glance gives the shape of the collection: lobes in district colours, pictures legible on the
  near side, lanterns on the far side. Inside the layout, 10–20 picture planets fill the view and the amber kin
  lines answer "what is like this one".
- The breach is the Magic School Bus beat: the hole shows the interior small and dense before you cross, and the
  inner wall keeps the cluster's surface pictures, so you know where you are.
- Interiors are places, not walls. The grid prototype found big interiors read as a wall from most angles; here
  the map is a cloud of islands inside a ball and you arrive at its edge looking across it. The largest (312
  leaves, 2,238 pictures) has a dense core you cannot see through, but it is an island with sky around it.
- Kin windows make the two levels feel connected: from inside "fossil" you can see which way "shell" lies.

**Confusing or weak**
- **The 4×4 atlas is not enough up close.** Within ~4 radii the 32 px thumbnails are blur. `near surface: sharp`
  fixes it for 50 KB per approached cluster; it is off by default only to honour "nothing loaded on demand".
  I would turn it on.
- Names repeat (several "decorated initial letter", "portrait of a man"), so tags do not identify a cluster;
  position and pictures do.
- Small interiors (motes and small clusters, 3³–6³ grids) are a few big overlapping pictures at arrival; one leaf
  can hold 100–350 images, so the sheet does the work the map should.
- Piles: before easing, a leaf's eight pictures sat on top of each other. Easing fixes the look but moves
  pictures up to 1.5 widths off their map position.
- Occlusion at the top is real, as the study predicted: from inside, the near planets hide most of the rest.
  Lowering `cluster size` to 0.7 opens sightlines a lot; worth trying.

**The hunt, two levels**
- Mechanically it works end to end (scripted: target cluster → leaf → image → "found").
- A wrong guess costs about the same time as in the grid prototype (1.5 s in + 0.9 s out + up to 1.1 s glide
  back) and a median 0.73 MB (e-means); the grid measured ~2.5 s per wrong container.
- What differs: clusters are far apart and individually aimable, so the aim probe can be trusted before paying to
  enter; and a wrong cluster points at the right one through a kin window. The hot zone is deliberately 6–10
  clusters wide (the target, its kin, anything within 1.3 steps), so one or two wrong entries are still likely.
- Inside, distance to the image works as a cue because the map is continuous; the leaf probe is coarse (grid
  cells in the unwarped map).

**The three methods as places**
- **e-means**: even-sized planets, nothing empty, nothing surprising; many neighbours look and are named alike.
  Median interior 109 leaves: a comfortable room.
- **Leiden**: same scale, but more of the planets are *about* something (marbled paper, adverts, sheet music,
  people in traditional dress); the layout is wider and flatter. The most appealing top level of the three.
- **EVoC + wilderness**: fewer, tighter planets (small interiors, median 251 KB) in a haze of 200 bubbles that
  hold 57% of the images. The haze is pretty and reads as "between places", but it doubles the things at the top
  level, makes the heaviest frame, and a bubble's nine drifting pictures say less about its contents than a
  planet's mosaic. Switch `wilderness` between `dust`, `cells` and `hidden` to feel the question directly; with
  `hidden`, three of twelve hunt targets cannot be reached at all, which is the argument against hiding it.

**Watch for when judging against the grid prototype**
- Does "which cluster?" feel like a decision (pictures + colour + kin) or like guessing among lookalikes?
- Is the empty space between planets restful or just travel time? (`world spacing`, `fly speed`)
- Arrival: is landing at the edge of a cloud better than landing in a lattice room?
- Does a real GPU / phone hold frame rate with the screen full of surface (the near view is the worst case)?

## Rough edges / not done

- Not felt on a device: no phone, no real GPU, no 60 fps judgement of transitions or touch controls. The ▲ ▼
  buttons were rendered and wired, not thumb-tested.
- Clicks during the ≤ 1.1 s return glide after an exit are ignored.
- Ellipsoids and rounded cubes overlap their neighbours (the layout was relaxed for spheres); the ellipsoid
  membrane looks washed out edge-on. The bundle's blob radii are unused.
- Tapping a mote: the bubble gains a solid inner wall the moment the transition starts (visible pop).
- The interior's ambient motes fill a cube, so a few float outside a round membrane during the breach.
- Leaf membership is the bundle's grid cell in cube space; after the ball mapping and easing, a leaf is a loose
  clump, and its halo is only an approximate outline.
- Kin are the bundle's 5 nearest in embedding space; a spatially adjacent non-kin cluster gets no window.
- Interiors wait for every atlas page (up to 3, 2.4 MB) before the reveal; page-by-page reveal is not built.
- Hot/cold thresholds were set by reasoning, not tuned by play.

## 2026-11-19: 65K world as the default, shape gallery page

- The prototype and the story page now open on `world-v2-cleiden65k` (`knobs.js` default, `story.js` fallback).
- `shapes.html` / `shapes.js`: eight clusters picked by `build_members.py` as the extreme of one measure each (largest,
  smallest, most separate pieces, most stretched, flattest, most solid, most scattered and tightest on the map). One
  sequence on a shared clock: images at their map places (zoomed so 90% of the cluster fits the panel, with 90,000
  sampled map points behind), each image moving to its interior place, one cube per occupied interior cell, the
  shrinkwrap skin from `wrap.bin` growing out of the nearest cube, then every shell scaled by the cube root of its
  image count relative to the largest of the eight. `points / cubes / both`: in cubes mode a leaf's cube travels from
  the mean map place of its images to its cell. One canvas, one scissored viewport per panel; `expand` fills the window.
- New sidecar `proto-aux/members/<bundle>/<id>.i16.bin` (map place per image in the interior file's order, 6.5 MB for
  the bundle) and `gallery.json` (per-cluster measures and the picks). `#world=` works for any bundle the sidecar was built for.
- Checked in Chrome on studio (M2 Max): all five stages, the three draw modes, expand, and a 390 px touch viewport;
  default world and MONET v1 at 60 fps. Screenshots `gsv:/data2/hunt-lab/cluster/shots/shapes1/`. Not tried on a phone.

## 2026-11-19 (later): breach into a container, trail at every level

- Three-level worlds (MONET v1): going into a container is now the same breach as going into a cluster (`enterContainer`
  in `main.js`). The interior shown through the tear is the sub-world's own top level, built with `createTop` and drawn
  small inside the shell (`asInterior`, spanning 0.6 of the shell). The transition's scale is set so the sub-containers
  end at their real size; on arrival that top level is adopted as the world at the camera's mapped position
  (`adoptWorld`), so there is no loading curtain and no jump. Going up (`ascend`) is the reverse: the parent world is
  built, the sub-world's top level becomes the interior of its container, and the same transition runs backwards from
  where you are, then glides to 3.2 radii. `descend` / `switchWorld` (no flight) remain for scripts, direct links and `N` / `J`.
- Trail: `Meadow › container › sub-container`. Every part before the last is a button (`#crumb-top`, `#crumb-mid`):
  the middle one leaves the sub-container, the first goes all the way out (from level 3 it leaves, then breaches out).
  On touch screens each part is at least 40 px tall.
- Not done: walls at level 2. Once you arrive among the sub-containers the container's shell and its neighbours are
  gone, so there is no glass to see sibling containers through and no click-to-hop between containers from inside.
- Checked in Chrome on studio: in, in again, trail back to level 2, trail to the top, and all the way out from level 3
  in one tap; world scale back at 1 each time; 56 to 60 fps. A 390 px touch viewport for the trail. British Library
  enter and leave unchanged. Screenshots `gsv:/data2/hunt-lab/cluster/shots/breach2/`.

## 2026-11-19 (third round): shape gallery restyled, story cubes go where their images go

- `shapes.html`: the points / cubes / both switch is gone (images are always points; cubes appear at the cells stage).
  Leaves are rounded cubes in a standard lit material: a warm key light that casts shadows (one 1024² shadow map per
  panel), a cool fill, a sky light and a shadow-only floor; paler and bigger with more images. The skin is now only the
  outward squares of the shell cells (found by flooding the open space around the shape), drawn as frosted glass that
  turns more solid at the last stage. Page restyled: stage track instead of pills, panel backgrounds, type.
- `story.html`: at the flight each map cell splits into parts, one per (cluster, interior cell) that at least 3 of its
  images share, and each part flies to that interior cell of that cluster's shape. Before, the j-th cell of a cluster
  went to an arbitrary voxel. Sidecar `proto-aux/map/<bundle>/grid-parts.bin` (70,534 parts covering 78.6% of images
  for the 65K world; the rest are groups of one or two images and are not drawn), from `build_members.py`.
- Checked in Chrome on studio; screenshots `gsv:/data2/hunt-lab/cluster/shots/shapes2/`. Frame rate with eight shadow
  maps was not measured.

## 2026-11-19 (fourth round): nested level 2, counts on signs, balloon shrinkwrap, MONET names

- **Level 2 stays nested** (`main.js`, `backdrop`). On arriving among a container's sub-containers the world outside is
  no longer thrown away: the parent top level is re-parented into a group scaled by the breach's scale and placed so
  it is exactly where the last frame of the breach showed it, with the container's own glass wall (`hero` with
  `BackSide`) around you. The sub-world is the world at scale 1, so entering a sub-container is the ordinary
  transition and the backdrop rides along. Tapping another container through the wall breaches out and carries on
  into it; flying out through the wall breaches out; `grow back out` shows at level 2. Going up reuses the kept top
  level instead of rebuilding it. A knob that rebuilds the top level, or `N` / `J`, drops the backdrop (the next way
  up rebuilds it). A sub-world opened by a direct link has no backdrop.
- **Signs** carry the image count under the name (`signposts.js`, plate 512×168).
- **Deploys are versioned**: `deploy.sh` copies the scripts into `v/<timestamp>/` and points the pages at it, so a
  browser cannot mix cached old modules with new ones.
- **Shapes page**: bevel radius 0.028 (was 0.09); the skin's squares all appear on the face of their nearest cube and
  swell out together. **Story page**: the shrinkwrap is its own layer of tinted glass squares in the cluster colour
  (152,062 outward faces), the cubes stay solid inside it, and the picture shell only replaces both at the last stage.
- **MONET names**: `pipeline/naming/sample.py --dataset monet` (image i = row i of the ruler's `rows.npy`, PCA-768
  vectors, at most 4,000 sampled members per group for the median), `run_monet_names.sh`, `publish_monet.py` writes
  `proto-aux/names/world-monet-*/names.json` and one per sub-world with the container's name as `parent`.
- Checked in Chrome on studio: in, in again, back, out by button, back in and out by flying through the wall, 58 to
  60 fps, world scale back at 1. Screenshots `gsv:/data2/hunt-lab/cluster/shots/{nested,shapes3}/`. Not tried on a phone.

## 2026-11-19 (fifth round): search on the British Library worlds

- `search` button (key `/`) opens a panel: describe an image, get the 48 nearest images. Results are a strip of
  pictures with a chip per cluster they fall in (tap a chip to keep only that cluster and aim at it). Tapping a
  picture flies to its cluster, goes in, opens its leaf and marks the image; from inside another cluster it leaves
  first. Hidden on MONET worlds.
- Service: `pipeline/search/server.py`, user unit `hunt-lab-search.service` (enabled, port 8812, CPU). The same search
  latent-craft's BL demo uses: SigLIP 2 text tower and the release's FAISS SQ8 index, read from
  `gsv:/data/latent-craft/releases/bl-search-20260907b/`. For the asked world it adds each result's cluster, leaf and
  position in the interior file. About 0.2 s per query. Thumbnails for the strip come from the same service.
- The page calls `http://<host>:8812`, so it works on the LAN and not through a published name that only forwards :8800.
- Checked in Chrome on studio (with :8812 tunnelled): query, results, fly to the first and the 21st result, image
  marked in the leaf both times; 390 px touch viewport. Screenshots `gsv:/data2/hunt-lab/cluster/shots/search/`.

## 2026-11-19 (sixth round): peek, photo viewer gestures, twice the pictures outside

- **Peek** (`peek.js`, knob `peek into leaves`, on by default): the leaf you point at (pointer, or the centre reticle
  on a phone) throws ten of its pictures into a ring on the screen and takes them back when you look away. Each
  picture is drawn at once from the interior atlas tile the cell already holds and replaced by its 256 px thumbnail
  when that arrives (the last 24 leaves' thumbnails are kept). 230 ms out with a small overshoot, 120 ms back.
- **Photo sheet** (`sheet.js`): tapping a card opens a viewer over the sheet. Viewer: swipe left / right or arrow keys
  for the next image, swipe up or down, tap outside, × or Esc to return. Sheet: pull down from the header or from the
  top of the cards, tap outside the cards, close, Esc. The browser's back closes the viewer, then the sheet (each adds
  a history entry and removes it when closed another way).
- **Outer pictures doubled at the same sharpness** (`build_faces2.py`, `faces.json` `span: 2`): every cluster owns two
  blocks of pictures and its faces take turns between them (`containers.js`, `atlas.span`). Block A is the old mosaic,
  block B the members nearest the centroids of a k-means over the cluster. British Library 65K world: 128 pictures per
  cluster, atlas 4096×4864, 5.09 MB (was 2.53 MB); near surfaces 17 MB in all, fetched for the nearest clusters only.
  A device whose largest texture is 4096 gets the atlas scaled down by three.js. MONET v1: see the log
  `gsv:/data2/hunt-lab/cluster/logs/faces2-monet.log`. The first version is kept as `faces.v1.{webp,json}`.
- Checked in Chrome on studio with a mouse: peek (10 pictures, all sharp within 0.7 s), viewer, arrow keys, back twice,
  both close buttons, doubled pictures at 60 fps. The touch gestures (swipes, pull-down) were not driven by a test and
  nothing was tried on a phone. Screenshots `gsv:/data2/hunt-lab/cluster/shots/{peek,faces2}/`.

## 2026-11-19 (seventh round): tight shrinkwrap as an option on the animation pages

- `membrane.js`: the tight shrinkwrap is the set of faces of a cluster's occupied cells that look onto the open space
  around it (flooded from outside, so faces between cells and sealed pockets are left out), drawn as one translucent
  surface with the lines of its squares. `faceQuad` lays picture coordinates so an image reads upright from outside.
- Both pages have a `wrap: tight | balloon` button (`#wrap=balloon` in the URL; key `B` on the story page). Tight is
  the default. `shapes.html`: the membrane fades in on the leaf cells and the camera no longer pulls back.
  `story.html`: one mesh for all 145 clusters (37,588 squares), lines in the cluster's colour; at the pictures stage
  each square's picture fades in where it is, from the cluster's face atlas, and the lines stay. Balloon is unchanged.
- Not done: the prototype's own shells are still the balloon kind. A tight shell there needs a new answer to "am I
  inside" (today that is the space enclosed by a skin two cells out) and the interior drawn smaller than its shell.
- Checked in Chrome on studio; screenshots `gsv:/data2/hunt-lab/cluster/shots/tight/`.

## 2026-11-19 (eighth round): story cubes, bridged shrink wrap with sliders, breach gallery

- **Story cubes** (`story.js`, `cubes`): one instanced set of rounded cubes in the standard lit material from the first
  stage to the last, replacing the cell layer, the parts layer and the flat voxel layer. A cube per cell of every
  cluster's shape (19,316) starts in the map cell most of its images come from (`voxel-source.u16.bin`, from
  `build_members.py`; 5,751 of the 14,688 map cells are some cube's source) and flies to its own cell. Cubes that share a
  start cell nest inside each other, the majority cluster's outermost. The other 8,937 map cells get a cube too, which
  flies to its majority cluster's cell and ends tucked inside the cube there. Nothing is swapped or popped on the way.
- **Shrink wrap** (`build_hull.py`, `membrane.js` `wrapSurface`): the closed shape is the cluster's cells with dents up
  to a third of the grid filled (round probe), pieces still apart tied by shortest bridges (42 of 145 clusters), holes
  filled. Median 1.11 times the cluster's own cells, at most 3.65. Every corner of the surface carries which way is
  out, so one mesh sits at any distance: 0 on the cubes, 1 one cube off, 3 about where the balloon was. Sliders: wrap
  distance and wrap opacity. The old tight / balloon switch and the balloon glass layer are gone from the story page;
  `shapes.html` still has them.
- **Breach gallery** (`breach.html`, `breach.js`): the eight clusters of the shapes page. Outside: the wrap with the
  cluster's 128 pictures (near strips of `build_faces2.py`), presets tight / one cube / balloon, distance, opacity,
  pictures on or off. Breach: the camera goes through the wrap to just inside the wall (found by marching through the
  closed shape) and the leaves, cubes with their own pictures from the interior atlas, are drawn at `room inside` of
  their size about the cluster's centre of mass. From inside the wrap is glass. This is a study page: the prototype's
  own shells and breach are unchanged.
- Checked in Chrome on studio from screenshots: story stages 2 to 6 and three wrap distances; breach gallery outside at
  three distances, glass, breached, expanded. Screenshots `gsv:/data2/hunt-lab/cluster/shots/{story3,breachg}/`.

## 2026-11-19 (ninth round): the wrap is right-angled

- The wrap is no longer pushed out corner by corner (which bent its squares and let it cross itself). `membrane.js`
  `growShape` grows the closed shape by a whole number of cubes with a cube-shaped probe and fills any pocket that
  seals; `wrapSurface` returns its surface as unit squares, all flat, all the same size. Distance is 0, 1, 2 or 3 cubes
  and changing it rebuilds the squares (story page: all 145 clusters, 76,808 squares at one cube, 162,104 at three).
- Defaults: one cube off; breach gallery `room inside` 0.30 (slider now 0.10 to 1). The gallery has a `two` preset.
- Checked in Chrome on studio from screenshots (`gsv:/data2/hunt-lab/cluster/shots/cuboid/`).

## 2026-11-19 (tenth round): breach effect in the gallery, shapes on the current wrap, one gallery bar, peek layout

- **Breach gallery**: the breach itself is drawn. Around the point you will pass through the wrap swells toward you and
  ripples (0.1 to 0.5 of the way), a ragged hole with a hot rim tears open so the leaves show before you pass (0.3 to
  0.62), the camera goes up to the wall and then through, and the hole closes behind you (0.88 to 1). 2.6 s in, 1.6 s out.
  The panels hold still while breaching so the tear stays in front of you.
- **Shapes page**: its wrap is now the same one as the story and the breach gallery (`build_hull.py` shape, grown by
  whole cubes, flat squares, lines in a colour per cluster). The tight / balloon switch and both old skins are gone.
- **Defaults everywhere**: one cube off, opacity 0.15.
- **One bar for both gallery pages** (`gallery.css`): round play button, stage track, scrubber; then `wrap` presets
  (tight, one cube, two, balloon) and `opacity`; the breach page adds `room inside` and `pictures`. Every number, button,
  caption and panel note has a fixed box. Measured on studio: the bar is 1440×188 at the same place on both pages, and
  no control's rectangle changes between outside / breached or between wrap settings.
- **Peek**: the pictures sit along a rounded rectangle near the screen edges (evenly spaced along a superellipse), not a
  circle. When a leaf holds more than fits, one place is a photo stack reading "and N more"; pressing it opens the
  leaf. Knob `“and N more”`: on the cube you point at (default), or at 3 o'clock.
- Checked in Chrome on studio from screenshots: `gsv:/data2/hunt-lab/cluster/shots/{gal2,peek2}/`.

## 2026-11-19 (eleventh round): the prototype on the new shrink wrap; hole-only breach; stack on the cube

- **Prototype shells** (`build_hull.py` writes `wrap2.{json,bin}`; `world.js` prefers it; `containers.js` `vox.room`):
  what you see from outside is the TIGHT shell, the closed shape's own outer cells, so its pictures lie on the cubes.
  Once breached you are in the ROOM, a one-cell glass skin two cubes off the same closed shape (the same grid with a
  wider margin): `contains`, the fly-out test and the inside wall all use the room. You arrive one cube inside the
  room's wall. Built for the British Library 65K world, MONET v0, and MONET v1 at both leaf sizes with all their
  sub-worlds. MONET containers are sparse, so their wrap is mostly bridge: median 4.2 times the container's own cells.
- **Pictures outside**: 128 per cluster on British Library 65K and the MONET v1 containers, 32 per sub-container
  (`faces.json` `span: 2`, from the sixth round). MONET v0 still has 64.
- **Hover shimmer outside** is about half as strong, so the pictures stay readable under it.
- **Breach gallery**: no swelling or ripples. A ragged hole with a hot rim opens where you pass and keeps growing until
  the whole picture wrap is gone (by 0.85 of the way), while the glass wall you will be inside fades in. Defaults: wrap
  tight outside, two cubes inside (new `inside` presets), `room inside` 1.00. Story and shapes default to tight.
- **"And N more" on the cube** (`main.js` `stack`, `cell.leafBox` / `tileImage`): the 2D card and its knob are gone.
  The aimed leaf's cube carries, on the face that looks at you, a plate with three of the leaf's own pictures fanned
  and "+N more images". It is drawn in the scene and catches no clicks; pressing the cube opens the leaf as before.
  The ring shows ten pictures again.
- Checked in Chrome on studio: British Library enter / fly / leave, MONET container, sub-container and trail back out
  (60 fps, world scale back at 1), gallery breach, story and shapes loading tight. Screenshots
  `gsv:/data2/hunt-lab/cluster/shots/port/`. Not tried on a phone.

## 2026-11-19 (twelfth round): face-sized stack, faster flight, cubes that are too close fade by screen share

- The "+N more images" plate is exactly the aimed cube's face (it was 94% of it, on a rounded plate), so it grows and
  shrinks with the cube as you move.
- Flight: `fly speed` default 120 m/s (was 60, range now to 300); new knob `fly speed inside`, default 18 m/s (was a
  fixed 9), live.
- Close cubes: the old rule hid a cube nearer than a fixed number of metres. Now a cube fades out as its height on
  screen passes a share of the screen's height (`cell.js`: side ÷ the height of the view at its distance), from 70% of
  the threshold to the threshold. Knob `hide leaves larger than`, default 0.60, range 0.15 to 2, live. A cube that has
  all but gone (85% of the threshold) cannot be aimed at or clicked. The count halo follows the same rule.
- Checked in Chrome on studio at thresholds 0.25, 0.6 and 1.5, 60 fps. Screenshots `gsv:/data2/hunt-lab/cluster/shots/near/`.

## 2026-11-19 (thirteenth round): breach gallery timing and the inside view

- The tear follows the camera, not the clock. One steady move from far away to where you stop; the hole starts when you
  are 1.5 units from the wrap, is wide enough to pass at 55% of the way from there, and has crossed the whole picture
  wrap by the time you arrive. Before, the camera waited at the wall while the hole burned, then went in.
- Inside, you stand where you came in and dragging turns your head (yaw and pitch). Before, dragging moved you along
  the wall, whose distance from the middle changes with direction, so the leaves grew and shrank as you turned.
- `room inside` defaults to 0.50.

## 2026-11-19 (fourteenth round): defaults, `grow back out` at level 2, no world bar

- `fly speed inside` defaults to 60 m/s (range 5 to 200); `hide leaves larger than` defaults to 0.50.
- `grow back out` shows whenever you are among a container's sub-containers (`body.nested` is now set from the world
  itself in `setCrumb`, so it also shows after a direct link or a knob rebuild), in the same corner as inside a
  cluster. With the knobs open it moves left of the panel instead of sitting under it.
- The row of worlds along the bottom is hidden. Worlds are chosen from `clustering` in the knobs, or keys 1 to 9 and 0.

## 2026-11-19 (fifteenth round): breach keeps your heading; gallery breaches every cluster the same way

- **Prototype** (`enter-transition.js` options `keepHeading`, `arrive`, `exitBack`; `main.js` `arrivalFor`): going in no
  longer turns you toward the middle. You stop on your own line of flight, one cube past the wall of the room, so the
  contents are ahead of you. Leaving (Esc, `grow back out`, the trail, level 2 as well) flies straight backwards from
  where you are, facing the same way, until you are out; there is no glide back to where you stood before. Flying
  forward out through the wall keeps the old way out. `leaf size` (was `picture size`) defaults to 0.32 (was 0.45).
- **Breach gallery**: two clusters did not really breach because the wall was found by marching OUT from the cluster's
  centre of mass, which is empty in some clusters; the wall is now found coming in from outside. The tear starts a set
  lead before where you stop, measured in the cluster's own cubes, so a cluster of few large cubes tears on the way in
  like one of many small ones. You stop one cube past the inner wall, as in the prototype.
- The gallery and the prototype now agree on the rules (tight outside, two-cube room, same stopping point, same heading)
  but still draw the tear differently: the gallery burns a ragged hole, the prototype's squares melt away from the
  point you pass. Checked on studio: `gsv:/data2/hunt-lab/cluster/shots/{heading,breach4}/`.

## 2026-11-19 (sixteenth round): the room at level 2 is built around the sub-containers that are drawn

- The problem: at level 2 the glass wall was the container's own room shell, which comes from the container's grid.
  The sub-containers are laid out separately (the sub-world's own layout) and scaled into the container, so the wall
  could pass between them and leave some outside ("Snowy mountain scenic photos", 24 sub-containers).
- Now (`main.js` `convexRoom`): the room is one convex space around every sub-container as drawn, each taken as a ball
  of its bound, with two cubes of air (a cube is a twentieth of the widest extent). Inside means: in each of 102
  directions (the six axes and 96 spread over the sphere), no farther out than the farthest sub-container. Convex, so
  no wall can come between two sub-containers. The wall is the one-cell skin around it, in the same glass squares.
- The container's own inside wall is no longer drawn during its breach (`innerWall: false`). If you stop short of the
  new room you carry on the way you are facing to one cube inside it. Flying out of the room breaches back out, once
  you have been in it. Level 3 (a sub-container and its leaves) is unchanged: its room is built from the leaves' cells.
- Checked on studio for that container: 24 of 24 sub-containers wholly inside (`proto.backdropInfo()`), 60 fps.
  Screenshots `gsv:/data2/hunt-lab/cluster/shots/room2/`. Not checked: every one of the 145 containers.

## 2026-11-19 (seventeenth round): which worlds have the current shells and pictures

- `world-v1-cleiden-refine` (Leiden over 2,048 centroids, refined interiors) now has `wrap2` (tight shell, two-cube
  room) and 128 pictures per cluster (`build_hull.py`, `build_faces2.py bl`; atlas 4096×5120, 5.36 MB).
- Have both: `world-v2-cleiden65k`, `world-v1-cleiden-refine`, MONET v1 at both leaf sizes. MONET v0 has the shells
  but 64 pictures. The other six British Library worlds still have the old balloon shell and 64 pictures.

## 2026-11-20: all British Library worlds current; HUD; ship; forward exit keeps your heading

- **Worlds**: the remaining six British Library worlds now have `wrap2` shells and 128 pictures per cluster (in the
  wilderness world the 126 clusters; its 200 motes are drawn as before). Every British Library world and MONET v1 is
  on the current shells and pictures; MONET v0 has the shells and 64 pictures.
- **Flying forward out through the wall** no longer turns you round to face the cluster (`enter-transition.js`: with
  `keepHeading` the ordinary way out keeps your orientation too). Measured turn on exit: 0.
- **HUD** (knob `HUD`, on; `hud.css`, `body.hud`): the trail, the one-line description and the buttons sit in a console
  bar across the top; what you aim at is named in a tag beside the pointer (name, image count, its sentence), under the
  reticle on a phone. With the HUD on, an aimed sign no longer grows or turns. The top of the trail reads `Basemap`.
- **Ship** (knob `ship`, on; `ship.js`): a small craft drawn ahead of and below the camera, banking into turns, engines
  brightening with speed. While you are flying forwards, whatever its nose touches is breached (not for 1.5 s after
  coming out of something). Clicking a cluster still flies you in and breaches, as before.
- Checked in Chrome on studio: bar, tag, ship, contact breach, forward exit, two of the rebuilt worlds, a 390 px touch
  viewport. Screenshots `gsv:/data2/hunt-lab/cluster/shots/hud/`. Not tried on a phone.

## 2026-11-20 (second round): prototype tweaks

- The HUD tag sits at a fixed place just under the ship (when the ship is on); it no longer follows the pointer.
- Among the leaves, cubes whose near side is within the ship's reach plus 4 m of you are cleared away (`cell.js`
  `uShip`, `setShipRange`) and cannot be aimed at, so the ship does not sit inside a cube.
- MONET level 2: the room's glass wall had gaps between its squares (shrink 0.93); it is one continuous wall now.
- Clicking a container: its sub-world starts loading as soon as you aim at it. The room is built when the sub-world
  arrives and is shown through the tear with the sub-containers; the transition's stopping point is moved
  (`setArrive`) to one cube inside that room on your line of flight, or toward the room's middle if that line misses
  it. One motion, no second glide, and you always end inside. On studio: inside with all 24 sub-containers contained.
- Flying forward out through a wall hands the world back where you are (`reverse({ stay: true })`): you are not
  carried anywhere, and your speed eases from the inside speed to the open-space one over 3.5 s. Measured: exit 0.9 s,
  no turn.
- Signs always face you. `fly speed inside` defaults to 45 m/s.

## 2026-11-20 (third round): the ship's laser is the cursor

- With the ship on, what is aimed at is whatever lies straight ahead of the ship's nose (`aimRay`, `ship.aim`), not
  what is under the pointer: cluster tags, the shimmer, the leaf pictures ring and the "+N more" plate all follow it.
  A click anywhere acts on that target (enter the cluster, open the leaf, hop through the wall).
- The laser is drawn only while it lands on something: a beam from the nose to the place, with a spot there
  (`ship.setLaser`). The leaf pictures fly out from where it lands.
- With the ship off, the pointer aims as before.
- Checked in Chrome on studio: pointer parked in a corner, the ship's target was named and entered; turning away
  cleared the tag and the beam; inside, leaves ahead of the ship opened their ring.

## 2026-11-20 (fourth round): a straight laser, and aiming in step with the fade

- The laser lands exactly where the ship's ray meets the cube or cluster, not on its middle, so the beam is always
  straight ahead.
- A leaf can be aimed at for exactly as long as it is drawn. Before, a leaf stopped being aimable part-way through its
  fade (at the ship range, and at 85% of the size threshold) while still visible, and the laser passed through it to
  the one behind. Now the pick uses the points where the fade finishes (85% of the ship range for the near side,
  100% of the size threshold), and measures from the camera, as the shader does, not from the ship's nose.

## 2026-11-20 (fifth round): the shell stays whole until you reach it; dither and ship in the breach gallery

- **Prototype** (`enter-transition.js` option `late`, used for every breach): the shell no longer swells and opens while
  you are still far off. It starts to open 0.16 of the way before you pass it, and what is inside (the leaves, or a
  container's sub-containers and room) is hidden until then. So you fly into the picture shell and the larger space
  appears as you go through. Clicking and colliding use the same transition. Leaving runs it backwards and now takes
  0.85 of the way in (was 0.6), and the shell closes over you as you pass back out.
- **Breach gallery**: `breach` = `dither` (default) or `burn`. Dither thins the picture wrap out in a 4×4 screen-door
  pattern within a distance of you that grows from just ahead of the ship to the whole wrap. The prototype's ship is
  drawn in every panel (`ship` toggle).
- Not done: a Tripo3D model for the ship (no key on this machine); the dither is in the gallery only.

## 2026-11-20 (sixth round): the ship is a Tripo3D research vessel

- `assets/research-ship.glb` (2.96 MB, 5,294 triangles, 2048 px base colour): Tripo3D text-to-model `v3.1-20260211`
  with `smart_low_poly` and `face_limit` 5500 (came back at 8,558 triangles), then `mesh/decimate` `v3.0` to 5500.
  65 credits in all. Prompt, task ids and both files: `gsv:/data2/hunt-lab/ship/`. API: `https://openapi.tripo3d.ai/v3`
  (docs moved to developers.tripo3d.ai), key `TRIPO3D_API_KEY` in `gsv:~/code/.env`.
- `ship.js` loads it with the vendored `GLTFLoader` (added to `visualizer/world3d/shared/vendor/three/addons`, three 0.185.1), nose
  to -z, 4.2 m long, drawn unlit with its texture lifted 1.9× (its paint is a mid grey and there is no environment for
  the metal to reflect). The built-in craft shows until it arrives, and stays if it fails. `deploy.sh` copies `assets/`
  into each versioned directory.
- 100M MONET worlds: names from the pipeline are published for both leaf sizes (146 containers, 2,078 sub-containers,
  all distinct; sub-containers $0.57 for names).

## 2026-11-20 (seventh round): a cleaner ship

- The first ship (H-series `smart_low_poly` plus retopology) was lumpy and lopsided. Replaced by a `P2-20260801`
  generation (Tripo's clean-topology model for hard-surface game assets) with a prompt asking for flat machined panels,
  crisp edges and mirrored engine nacelles: 5,060 triangles straight from the model, no retopology, 6.5 MB.
  Mirror error left to right: median 1.2% of the ship's length. Three candidates were made (`p2-a` used, `p2-b`, `p1`;
  `gsv:/data2/hunt-lab/ship/`, previews in `previews2.png`). Cost: 120 credits per P2 with `detailed` textures, 50 for P1.
- Drawn 3.4 m long, texture at 1.15×.

## 2026-11-21: flames on the nozzles, cartogram spacing by default, a flat MONET world

- Ship flames sit on the nacelles' stern ends as measured on the mesh (0.39 of the length either side, 0.112 below).
- Defaults for every world: layout `map, spaced apart` with spacing method `cartogram` (`spacing.js`, written in
  another session and committed unchanged in `8e4ebd4`). 58 ms for 145 clusters.
- `world-monet-v1-leaf16-flat` (`pipeline/cluster/monet_flat.py`): the 2,049 sub-containers of the three-level world at
  the top level, two levels in all. Built in 19 s from the existing sub-worlds (interiors, atlases, mosaics and refs
  are symlinks; shapes, shells and names joined); each sits at the median map position of its images.
  Measured on studio (M2 Max, Chrome), against the three-level world:
  - before flight 25.7 MB (three-level: about 5.3 MB): face atlas 11.7 MB (5888×5760, 16 pictures per cluster at 32 px),
    shells 4.6 MB, top.json 1.8 MB, top atlas 3.5 MB, and more;
  - ready in about 10 s, of which cartogram spacing 3.3 s (145 clusters: 0.06 s);
  - 58 to 60 fps, 12 draws, 457K triangles at the top level;
  - no signs (off above 600 clusters); the tag under the ship names what you aim at.

## 2026-11-22: one prototype, map-aligned British Library, colour ring

The owner gave this session the hunt prototypes. `cluster-proto` is the one prototype; the `tiles-proto-*` folders and
the desktop tier are retired (files left on disk).

- **Tiles in the main prototype.** The tier is picked by device (`tiles.js`: a coarse pointer gets `mobile`, otherwise
  `web`; `?tier=` overrides, `?tier=none` turns tiles off). A world without tiles loads the old way.
- **Interface.** Settings are a gear icon and start closed. The hunt and layout buttons are gone (knobs and keys H, M
  remain). Defaults: layout map-spaced, PRISM spacing, expansion 1.5. `copy view link` (settings, key V) copies a link
  that reopens on the same view (`#view=`).
- **Flying out through a wall** no longer holds you still: the world shrinks back around you while you keep flying
  (`enter-transition.js`, `free`). Measured: the camera moved on every frame of the 1.28 s exit.
- **Colour ring** (`build_tiles.py`, `colour.png`; `containers.js` TILES branch): one texel per mid picture, its mean
  colour. A distant face is that flat colour and turns into its picture between about 4 and 10 px on screen. Pictures
  are fetched only for pages within `range` of you (0.55 of the world's extent on web, 0.3 on mobile). 126 KB for the
  1,805-cluster world; before flight fell from 6.4 MB to 4.0 MB.
- **British Library, map-aligned** (`pipeline/cluster/bl_voronoi.py`, `run_world_voronoi.sh`): k-means on the images'
  positions in the 3D map, balanced. `world-v3-voronoi`, now the default: 138 clusters, true-15 77.5% (65K world
  75.5%), 96.6% of images nearest their own cluster's centre (49.7%), 87.8% within one cluster spacing (47.6%).
  Refined interiors, wrap2 shells, 128 pictures, Haiku names, web and mobile tiles (17 and 14 MB on disk). 1.4 MB
  before flight on studio. The seven older BL worlds are off the list.
- **MONET flat on the mobile budget:** tiles built for `world-monet-v1-e3dbal-flat` (16 pictures per cluster at 23 px
  so the atlas is 3,956 × 3,864). In phone emulation on studio: 3.9 MB before flight, 5.8 MB after flying to one
  region, 9.7 MB of tile GPU memory, 58 to 60 fps. No real phone yet.
- **Not found:** the report that a cluster shows another cluster's pictures from some angles. Not reproduced from
  scripted views of "Pavé and stacked rings"; its shell is 82 cells for 47 of its own, and five neighbours' bounding
  spheres overlap it, so one cluster's bridge passing in front of another is a candidate.
