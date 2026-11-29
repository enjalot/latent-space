# visualizer/world3d/shared — three.js building blocks for the two-level world

Plain ES modules, three.js 0.185.1 vendored (`vendor/three/`), **no build step**. Pages are static HTML with an
import map; open them straight from the LAN server. Owner: `render-study` agent. Keep the API small; if you need
something changed, ask rather than fork.

Working example: `experiments/render-lab/minimal.html` →
http://gsv.local:8800/hunt-lab/render-gallery/render-lab/minimal.html (`?track=cube|cluster`, `?treatment=breach|peel|dive|tunnel`).
Fly among ~150 containers, click one, the transition plays, the interior appears, Esc grows you back out.

## Using it from your prototype

Deployed copy (always current after `experiments/render-lab/deploy.sh`): `http://gsv.local:8800/hunt-lab/render-gallery/shared/`.
In a page under `~/.agent/hunt-lab/<your-name>/`:

```html
<script type="importmap">{"imports":{
  "three":"/hunt-lab/render-gallery/shared/vendor/three/three.module.min.js",
  "three/addons/":"/hunt-lab/render-gallery/shared/vendor/three/addons/"}}</script>
<script type="module">
import { createStage } from '/hunt-lab/render-gallery/shared/stage.js';
// ...
</script>
```

Inside this repo use relative paths: `./shared/…` from the 3D viewer, `../shared/…` from `experiments/` (where
`experiments/shared` links here), as `experiments/render-lab/*.html` do. Vite also works (alias `three`
to the vendored file or install `three@0.185.1`); nothing here needs it.

## The whole flow in 30 lines

```js
import * as THREE from 'three';
import { createStage } from '../shared/stage.js';
import { loadAtlas } from '../shared/thumb-atlas.js';
import { createContainers } from '../shared/containers.js';
import { createInterior } from '../shared/interior.js';
import { createEnterTransition } from '../shared/enter-transition.js';
import { createFlyControls } from '../shared/fly-controls.js';

const stage = createStage({ canvas });                      // night scene, camera, worldRoot, frame loop
const atlas = await loadAtlas('/hunt-lab/data/<track>/top-atlas.json');
const containers = createContainers({ items, atlas, shape: 'cube' });   // or 'sphere'
stage.worldRoot.add(containers.object);                     // must be a direct, untransformed child of worldRoot

let transition = null;
const raycaster = new THREE.Raycaster();
const fly = createFlyControls({ camera: stage.camera, domElement: canvas, speed: 18, onTap(ndc) {
  if (transition) return;
  raycaster.setFromCamera(ndc, stage.camera);
  const hit = containers.pick(raycaster.ray);               // { index, id, item, point, local, distance } | null
  if (!hit) return;
  transition = createEnterTransition({ stage, containers, hit, treatment: 'breach', duration: 1.5,
    interior: async () => createInterior({ positions, atlas: await loadAtlas(interiorAtlasUrl) }) });
  transition.onState(s => { if (s === 'inside') fly.sync(); if (s === 'outside') { transition.dispose(); transition = null; fly.sync(); } });
  transition.play();
} });
stage.onFrame((dt, time) => { fly.enabled = !(transition && transition.update(dt, time)); fly.update(dt); });
stage.start();
// later: transition.reverse()  → backs out through the wall from wherever the player is
```

## Modules

### `stage.js`
`createStage({ canvas, fov=66, pixelRatio, stars=true })` →
`{ renderer, scene, camera, worldRoot, stats, setMood(m), setFogScale(k), onFrame(cb(dt,time)), start(), stop(), renderOnce(dt), resize() }`.
One renderer, one scene submission, no post-processing. **Put the world in `worldRoot`**: the transition scales and
moves it. `setMood(0..1)` blends night (outside) → warm (inside): background, fog colour/range, stars fade.
`setFogScale(k)` multiplies fog near/far in every mood (draw-distance knob). `stop()` cancels the queued frame, so
stop/start pairs never stack loops. `stats` = `{ frameMs, calls, triangles }`. Exports `NIGHT`, `WARM` palettes.

### `thumb-atlas.js` (+ `pipeline/render/thumb_atlas.py`)
An atlas is a uniform grid of square **blocks**; a block is one n×n mosaic. A container owns `faces` consecutive
blocks (1 = same mosaic on every face; 6 = +x,−x,+y,−y,+z,−z), in the order of `ids`.

- Python: `build_atlas(reader, containers, out_stem, n=4, block_px=256, faces=1, ktx2=False)` where
  `containers = [{'id': str, 'rows': [[row,…n*n] × faces]}]` and `reader.square(row, px)` returns a PIL RGB image
  (`pipeline/render/bl_data.ThumbReader` for BL). Writes `<stem>.webp`, `<stem>.json`, optionally `<stem>.ktx2`
  (ETC1S + mips via `basisu`; put `~/.local/bin` on PATH). Run with `export UV_CACHE_DIR=/data/cache/uv` first. CLI: `python thumb_atlas.py spec.json out_stem`.
  A 4096² atlas holds 256 blocks of 256 px or 1,024 of 128 px (170 six-face containers); 2048² holds a quarter of that.
- JSON index: `{ image, ktx2?, width, height, blockPx, cols, n, cellPx, faces, ids[], colors[][3], bytes, gpuBytes }`.
- JS: `loadAtlas(url, { renderer?, format: 'webp'|'ktx2' })` →
  `{ texture, index, count, indexOf(id), firstBlock(i), rect(i, face) → [u0,v0,u1,v1], color(i), uniforms, dispose() }`.
  v runs **down** (`flipY=false`). `format:'ktx2'` needs `renderer` and stays GPU-compressed.
  `ATLAS_GLSL` exports `atlasBlock(block, buv, dx, dy, out lod)` for custom shaders (seam-free mips via `textureGrad`).

### `containers.js`
`createContainers({ items, atlas, shape='cube', look='mosaic', segments?, tileOf?, side? })`

- `items[i] = { id, position:[x,y,z], size, count?, color?:[r,g,b], axes?:[a,b,c], basis?:[9] }`.
  `size` is the half-extent (cube) or radius (sphere). `axes`+`basis` (three unit vectors, flat) make ellipsoids.
  `count` drives the density cue (rim glow ∝ log count). `color` defaults to the atlas block's mean colour.
- `shape`: `'cube' | 'rounded' | 'sphere' | 'blob'` or a roundness number 0..1.
- `look`: `'mosaic'` (opaque; mips → flat tint when tiny), `'triplanar'`, `'interior'` (interior-mapping fake room for
  cubes; hands over to the flat mosaic when a face is under ~30–60 px on screen), `'membrane'` (translucent shell; pair with `createSprites` / `createMotes`).
- `tileOf(item, i)` → atlas container index (default `atlas.indexOf(item.id)`, falling back to `i`).
- Returns `{ object, mesh, uniforms, items, atlas, round, pick(ray, maxDistance?), setHidden(i, bool), containerAt(point, margin?, skip?), matrixOf(i), hero(i, opts), dispose() }`.
  `pick` takes a **world-space** `THREE.Ray` and returns the nearest hit
  `{ index, id, item, distance, point (world), local (unit-space point on the shell) }` or `null`; it respects
  `worldRoot` transforms and hidden instances. One draw call for all containers (12 triangles per cube, 432 per sphere).
- Useful uniforms: `uRim` (rim strength), `uRimColor`, `uTintLod` (mip level at which the mosaic gives way to flat
  colour), `uNearFade` (metres: shell dithers away this close to the camera), `uShellAlpha` (membrane), `uTime`.
- Extras (each one draw call): `createSprites({ items, atlas, perItem, size, spread })` thumbnail billboards inside
  containers; `createMotes({ items, min, max, spread, round })` glow motes, count ∝ log(count);
  `createImpostors({ items, atlas })` camera-facing mosaic discs (2 triangles per container).
- `FACE_GLSL` / `itemMatrix(item)` are exported for anyone writing a matching shader or placing things at a container.

### `interior.js`
`createInterior({ positions, atlas, tiles?, size=0.05, shellRound=0, inner=0.86, motes=220 })` →
`{ object, uniforms, count, positions, setReveal(t), setHit(v3), update(dt,time,camera,renderer), pick(ray), dispose() }`

- `positions`: flat xyz in **[-1,1]³**. `atlas`: an `n=1` atlas (one image per block); item `i` uses block `tiles[i] ?? i`.
- One draw for all thumbnails (camera-facing quads, rounded corners), one for motes. LOD = mips + a 4 px minimum
  on-screen size, so distant images stay as coloured dots. Fine for a few thousand items; above ~20k add your own culling.
- `setReveal(0..1)` plays the built-in arrival: every item starts on the container's shell where its position projects
  to, and flies in, staggered by distance from the entry point. The transition drives this for you.
- `pick(worldRay)` → `{ index, distance }` of the thumbnail under the ray.
- `loadInteriorBundle(url)` loads the render-lab test format `{ positions, rows, atlas }` and returns an interior
  (`.data` holds the JSON). `spreadPositions(positions)` rescales a clumped map to fill the volume.

### `enter-transition.js`
`createEnterTransition({ stage, containers, hit, interior, treatment='breach', duration=1.5, scale=6, exitFactor=0.6, exitDistance? })` →
`{ t, state, ready, held, play(), reverse(), scrub(t), update(dt, time), onState(cb), interior, dispose() }`

- `hit` is what `containers.pick()` returned. `interior` is an interior or a (possibly async) function returning one;
  the timeline **holds just before the reveal until it resolves**, so loading hides behind the rippling membrane.
- `treatment`: `'breach'` (recommended), `'peel'`, `'dive'`, `'tunnel'`, `'fade'` (use for reduced motion).
- `state`: `'outside' → 'entering' → 'inside' → 'exiting' → 'outside'`. Call `update()` every frame; it returns `true`
  while the transition owns the camera (disable fly controls), `false` otherwise.
- `scrub(t)` jumps to `t∈[0,1]` and pauses (sliders). `reverse()` from inside re-anchors on the player's current
  position and backs out through the nearest wall in `exitFactor × duration`. It ends `exitDistance` half-sizes
  outside the wall; by default 2.6, stepping closer until the point is clear of every neighbouring container (on a
  lattice that is the gap between blocks).
- `scale` is how many times bigger the world is once inside. While inside, `stage.worldRoot` is scaled and offset;
  the camera stays in ordinary player units, so fly speed and fog need no changes. After the exit completes the root
  is back at identity. Call `dispose()` once `state === 'outside'` again.
- No stencil, no render target, no second pass: the interior is real geometry inside the shell. Costs 3 extra draws
  while active (hero shell, warm inner wall, interior) + 1 for motes (+1 for the tunnel).

### `fly-controls.js`
`createFlyControls({ camera, domElement, speed=6, boost=4, onTap })` → `{ enabled, speed, update(dt), sync(), dispose() }`.
WASD/arrows, Space/E up, Shift/Q down, Ctrl fast; drag to look; touch: lower-left drag is a move stick, elsewhere looks.
`onTap(ndc, event)` fires for a short press that did not move. Call `sync()` after anything else moves the camera.
6 m/s is the game's speed; the 320 m test worlds use 18 outside and 6 inside.

### `test-world.js`
`loadTestWorld('cube'|'cluster', { variant })` → `{ world, items, atlas, interiorUrl(item) }` over the BL test content
at `gsv:/data2/hunt-lab/render/bl-test` (165 grid blocks from an 8³ coarsening, 150 k-means clusters; README there).
Use it until your own track's bundle exists; the `items` shape is the one `createContainers` takes.

## Conventions

- Units: metres, y up, the game's frame (`(voxel − 79.5) × 2 m`).
- Face order +x,−x,+y,−y,+z,−z; mosaic cell (col,row) runs right/down as seen from outside
  (`FACE_FRAMES` in `pipeline/render/build_bl_test.py` ↔ `FACE_GLSL`).
- Colours are linear RGB floats 0..1 in data; textures are sRGB.
- Everything is `ShaderMaterial` with manual fog; no lights are needed in the scene.
- Per-instance constants (tile index, seed, colour) reach the fragment shader as `flat` varyings, and `atlasBlock()`
  rounds its block index. If you write a shader on `ATLAS_GLSL`, pass indices the same way: an interpolated
  constant is not exact and lands on the wrong tile (fixed 2026-11-11, found by the grid prototype).
