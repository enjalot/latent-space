# Notes for `visualizer/world3d/shared` from the cluster prototype

> Moved here from the viewer folder on 2026-11-29; `visualizer/world3d/shared` is the folder these notes are about.

`visualizer/world3d/shared` is not edited from here. These are things found while building on it, each with the change I
would make. Nothing below blocks the prototype; every item is wrapped locally.

Verified early, as asked: `render-lab/minimal.html?track=cluster` through a scripted click → enter → Esc → exit in
headless Chromium. It works (states `entering → inside → exiting → outside`, root scale back to 1, no console
errors; shots `gsv:/data2/hunt-lab/cluster/shots/proto/minimal-*.png`). The only thing it showed was the tile
speckle the grid prototype reported, since fixed in `8b351b0`.

## Fixed upstream while this was being built

- Tile index as an interpolated varying, fresnel `pow`, stop/start double loop, exit landing inside a neighbour:
  all fixed in `8b351b0`. This prototype first carried a copy of `experiments/grid/shared-fixes.js`; it was removed after
  the fix and the flights re-run (no speckle, no errors). The facade described in item 1 forwards `containerAt`,
  so the neighbour-safe exit also works across the two layers of the EVoC world.

## 1. The transition assumes one `createContainers` is the whole top level

`createEnterTransition` hides `containers.object` when inside and takes `items`, `round`, `look`, `atlas`,
`hero()`, `setHidden()`, `containerAt()` from the same object. The cluster top level is several layers (solid
shapes, wilderness bubbles, lanterns, membrane, lines), and two of them are enterable. Worked around with a small
facade per enterable layer whose `object` is the group holding every layer (`top.js`, `facade()`).
Change I would make: accept `{ hide: Object3D[] }` (what to hide while inside) separately from the container set.

## 2. `heroAtlas` cannot be a different kind of atlas

`hero(i, { atlas })` looks the tile up with the *top* atlas index (`tileOf` → block id), so a per-cluster surface
texture (one 512 px block) samples block 40 of a one-block atlas. Worked around by giving the mosaic atlas
`firstBlock = () => 0` (`world.js`, `loadMosaic`). Change: a `heroTile` option, or let `heroAtlas` carry its own
`tileOf`.

## 3. `setHidden()` also removes the instance from `pick()`

Reasonable for the transition, surprising for anything else: re-skinning a near shape by hiding the instance and
drawing a one-off replacement made it unpickable, and the aim fell through to the shape behind. The prototype
now draws the replacement 0.4% larger over the instance instead. Change: document it, or split `setHidden(i, v,
{ pickable })`.

## 4. `createInterior` takes one atlas

A cluster's interior thumbnails span up to 3 atlas pages (1,024 tiles each). Worked around with one
`createInterior` per page inside one group, and a proxy `uniforms.uShellRound` so the transition's single write
reaches all of them (`cell.js`). This relies on the transition touching only `uShellRound`, `setHit`,
`setReveal`, `update`, `inner`, `object`, `dispose`. Change: `atlases: []` with a per-item page, or state that
list as the interior interface.

## 5. A cube of positions inside a round shell

`inner = 0.86` scales the interior's [-1,1]³ cube to 86% of the container; in a sphere the cube's corners then sit
at 1.49 radii, outside the membrane (visible from outside during the breach, and unreachable). The prototype maps
the cube radially onto a ball before handing positions over (`cell.js`, `place`). The interior's own motes are
still scattered in the cube, so a few drift outside a round shell during the transition. Change: when
`uShellRound` is 1, do the same mapping (and for the motes) in the shader, or default `inner` to 0.5 for round
shells.

## 6. Touch has no rise / descend

`fly-controls.js` has keys for up/down but no touch control; on a phone the only way to climb is to pitch and
push the stick. The prototype adds two on-screen buttons that dispatch the `KeyE` / `KeyQ` events the controls
already listen for. Change: a `lift` input (`controls.setLift(-1..1)`) or a second touch zone.

## 7. Small things patched by string replacement (fragile)

- Membrane alpha is hard-coded (`uShellAlpha + fres * (.3 + .35 * vGlow)`); two hundred wilderness bubbles needed
  it quieter, so `top.js` rewrites that line. A `uRimAlpha` uniform would do.
- The near "cell" membrane (lifts off the surface inside ~6 radii, collapses to nothing beyond) is a vertex-shader
  insertion after `p *= 1. - aHidden;`. A per-instance scale attribute or a `uNearOnly` distance gate would make
  the cell look usable from the shared module directly.
- The transition's hero is always opaque (`look === 'membrane' ? 'mosaic' : look`). For bubbles the facade
  overrides `hero()` to keep the outer shell a membrane, so the breach tears a bubble instead of a solid ball
  appearing from nowhere.
