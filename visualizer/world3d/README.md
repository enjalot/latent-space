# visualizer/world3d — the 3D viewer

A flyable two-level world of a large image collection: named rooms shrink-wrapped around their own shapes at the top
level; inside a room, its leaves on a 3D grid, each opening onto its pictures. Plain ES modules with three.js 0.185.1
vendored in `shared/`: no build step, no `npm install`.

## Run

```bash
python3 -m http.server 8000 --bind 127.0.0.1      # in this folder, then open http://localhost:8000/
```

`config.js` is the only file that knows where data lives (`DATA`, `MONET_THUMBS`, `MONET_REFS`, `SEARCH`). By default
it reads the public R2 release; with `?local=1` (or on `gsv.local`) it reads `/hunt-lab/data/` on the same host and
turns on the SigLIP 2 search service (`pipeline/search/server.py`). `deploy/build-pages.sh` writes an R2-only
`config.js` into the public build.

The URL hash carries the world and every setting, e.g. `#world=world-monet-104m-voronoi-flat`. Keys: drag to look,
`W A S D` / arrows fly, `Space`/`E` up, `Shift`/`Q` down, `Ctrl` fast, click a room to enter, click a leaf to open it,
`Esc` back out; `K` settings, `P` frame rate and bytes, `H` hunt, `L` neighbour lines. `?tier=mobile|web|desktop`
picks how many picture tiles stream (`tiles.js`).

## Files

| file | owns |
| --- | --- |
| `index.html`, `style.css`, `hud.css` | the page |
| `main.js` | the journey: stage, flight, aim, enter / exit, HUD, name tags, test handles (`window.proto`) |
| `world.js` | every byte fetched: `top.json`, atlases, interiors, sidecars (`proto-aux/`), thumbnail refs and range reads |
| `top.js`, `spacing.js`, `maplayer.js`, `signposts.js` | the top level: room shapes and their spacing, the map layer, signs |
| `cell.js` | a room's inside: leaves, pictures, hover |
| `tiles.js` | picture tiers (colour ring, far / mid / near tiles, KTX2) |
| `sheet.js`, `peek.js`, `hunt.js`, `knobs.js`, `experiment.js`, `ship.js` | the leaf sheet and picture viewer, aim card, target hunt, settings panel, experiment highlights, the ship (`assets/`) |
| `config.js`, `targets.json` | data locations; the hunt's targets (`pipeline/world3d/build_aux.py`) |
| `shared/` | three.js building blocks (stage, containers, interior, enter transition, fly controls, thumbnail atlas); API in `shared/README.md` |
| `deploy.sh`, `deploy-tiles.sh` | copy to the LAN server: `~/.agent/hunt-lab/cluster-proto/`, `~/.agent/hunt-lab/tiles-proto-<tier>/` |
| `tools/` | headless flights (`shots.mjs`, job format in its header) and the studio measurement scripts (`*.cjs`) |

The data a world needs is built by `pipeline/cluster/` (bundles) and `pipeline/world3d/` (sidecars: thumbnail refs,
shapes and shells, faces, map hulls, tiles, picture info). The explanation pages that grew out of this viewer (story,
shapes, breach) are in `experiments/explainers/`; the viewer's dated design record is `studies/world3d/README.md`.

## Headless checks

```bash
source ~/.nvm/nvm.sh
PLAYWRIGHT=<folder holding node_modules/playwright-core> node tools/shots.mjs jobs.json
```

`PLAYWRIGHT` (or `NODE_PATH`) is how every harness in the repository finds `playwright-core`; see the root README.

### Studio GPU checks

On Studio, serve the viewer on loopback and run the checks from this directory with
`PLAYWRIGHT` set as above. The harness uses installed Chrome and checks that WebGL reports Apple Metal.

```bash
node tools/quality.cjs http://127.0.0.1:8000/ /tmp/world-shots
node tools/quality.cjs http://127.0.0.1:8000/ /tmp/world-shots --flight
```

The first run saves desktop and touch screenshots, checks control placement after rotation,
moves the touch stick, enters and exits a room, and switches back to the base atlas.
The second samples actual frame intervals and triangle counts over a six-second approach
with 4× CPU throttling. The GPU remains the Mac's GPU.

### Rendering and assets

- Touch rendering targets up to 2.5 device pixels per CSS pixel within roughly two megapixels.
  Sustained missed frames reduce the resolution. Three consecutive smooth windows restore a step.
- `shared/voxel-batch.js` packs the static tiled shells by room and face direction. It streams
  visible ranges into a single instanced draw and omits rooms already drawn with sharp tiles.
  Animated breach shells and nested worlds use the full voxel renderer.
- `assets/research-ship-lite.glb` keeps the original ship geometry and a 768 px base colour texture.
  The painted material needs neither the original normal map nor the metallic texture.
- `assets/monet-104m-20261130a.json` is the default PRISM layout of the public 104M world.
  It uses the same fields as a bundle's `tilesLayout`. To reproduce it, block the layout asset
  for one reload, use the default settings, and save the eight layout settings from `proto.state`
  (layout, spacer, gap, expand, spread, size, sizing, shape), `proto.top.spacing` as `stats`
  without its timing, and `proto.top.solidItems.map(it => it.position.map(Math.fround))` as
  `positions`. Other releases and settings can always compute their own spacing.
