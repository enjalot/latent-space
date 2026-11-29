# Notes for `visualizer/world3d/shared` from the grid prototype

`visualizer/world3d/shared` is not edited from here. These are things found while building on it, each with the fix I would
make. Items 1 and 2 are worked around locally in `shared-fixes.js` (it rewrites the shader source of the materials
this prototype creates); the cluster prototype will hit both unless it does the same or the shared files change.

## 1. Tile index travels as an interpolated float varying (real bug, visible)

`containers.js` and `interior.js` pass the atlas tile number to the fragment shader as `varying float vTile`, and
`atlasBlock()` computes the tile column with `mod(block, uCols)`. Interpolating a constant across a triangle is not
exact: tile 320 can arrive as 319.99997, and `mod(319.99997, 20)` is 19.99997, so those pixels sample the last
column instead of column 0. The row uses `floor(block / uCols + 1e-4)` and is safe; the column has no guard.

Seen as: speckle of another block's pictures over every container (or interior tile) whose tile index is a multiple
of the atlas column count. In `world-v1` that is 19 of the 375 blocks. Reproduced in headless Chromium with
SwiftShader; whether a given GPU shows it depends on its interpolation, so it may look fine on one device and not
another. Before / after: `gsv:/data2/hunt-lab/grid/shots/proto/shared-bug-tile-speckle.png`.

Fix (either): declare the varying `flat` (GLSL ES 3: `flat varying` → `flat out` / `flat in`), or round in the
fragment shader: `float block = floor(vTile + .5) + …` in `containers.js` (three places use `vTile`) and
`atlasBlock(floor(vTile + .5), …)` in `interior.js`. The sprite/impostor shaders in `containers.js` decode
`vTile / 4096.` and want the same rounding.

Not covered by the local workaround: the two hero shells that `enter-transition.js` builds through
`containers.hero()` (they are created inside the shared module). For those 19 blocks the shell speckles for the
length of the transition.

## 2. Fresnel `pow()` with a possibly negative base (latent bug)

`containers.js`: `pow(1. - max(dot(N, V), 0.), 2.5)` (rim) and `pow(1. - max(dot(N, V), 0.), 3.)` (interior-look
sheen). On a face seen head-on `dot(N, V)` can exceed 1 by rounding, the base goes slightly negative, and `pow` of a
negative base is undefined in GLSL (NaN on many GPUs, which no later `mix` can remove). I did not see it produce
pixels in SwiftShader (the speckle I first blamed on it was item 1), so this is a correctness fix, not an observed
artifact. Fix: `pow(clamp(1. - dot(N, V), 0., 1.), k)`.

## 3. `stage.stop()` then `stage.start()` in the same task runs two frame loops

`stop()` only clears `running`; the `requestAnimationFrame` callback already queued still fires, sees `running`
true again after `start()`, and re-queues itself next to the loop `start()` began. Every stop/start pair adds one
more render per frame. I hit it in a benchmark (frame time ×6 after five pairs). Fix: keep the rAF id and
`cancelAnimationFrame` it in `stop()`. Not worked around here; the prototype never stops the stage.

## 4. Exit point on a lattice (design note, worked around in `main.js`)

`reverse()` ends 2.6 container half-sizes outside the wall. For cubes on a grid that is about one cell away, i.e.
inside the neighbouring block (invisible from inside because of back-face culling, but the player is then "in" a
block they did not enter). The prototype glides the camera to the cell boundary (or back to where the player
stood before entering) after the shared exit finishes. A cleaner version would be an `exitDistance` option, or a
callback that supplies the outside point.

## 5. Things I wrapped rather than asked for

- Fog range: `stage.setMood()` is replaced by a wrapper that calls the original and then rescales fog near/far
  (draw-distance knob; inside a block the range is fitted to the room so depth reads). A `fogScale` on the stage
  would make this unnecessary.
- `scale` per entry: the prototype computes the transition's `scale` from the block's inner grid so one leaf cell
  is the same number of metres in every room. Works with the API as it is.
- Interior extras (portals, sharp cards, hover ring) are added as children of `interior.object`; this relies on
  `interior.object` being a `Group` whose first child is the thumbnail mesh.
