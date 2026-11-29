# Latent Space

An interactive 3D browser explorer for massive image embedding collections (from **1 million** to **104 million** images), a 2D hexagon map of the same collections, and the clustering, layout, naming, and incremental-update pipelines behind both.

Instead of rendering one undifferentiated point cloud or a rigid 3D voxel grid, Latent Space organises an embedding map into **two navigable levels**: balanced, named rooms shrink-wrapped around their own interior shapes at the top level, and flyable leaf galleries inside each room that stream sharp thumbnails on demand over HTTP byte ranges.

![Flying through 103.6 million MONET images organised into 1,790 3D rooms](docs/preview-104m.webp)

## Published worlds

Once GitHub Pages is enabled on `gh-pages`, the viewer runs directly in the browser with static data hosted on Cloudflare R2 (`https://assets.latent.download/hunt/20261127a/`):

| World | Images | Rooms | What it shows | Direct hash |
| --- | ---: | ---: | --- | --- |
| **British Library** (`world-v3-voronoi`) | 1,080,814 | 138 | 19th-century book illustrations and plates (SigLIP 2), map-aligned Voronoi cut with refined 3D interiors | `#world=world-v3-voronoi` |
| **MONET 104M** (`world-monet-104m-voronoi-flat`) | 103,649,675 | 1,790 | Full web-image corpus cut directly on its 2^20 placement centroids into 1,790 rooms and 292,994 interior leaves | `#world=world-monet-104m-voronoi-flat` |
| **MONET 19.3M + 7 OOD domains** (`surgery-r6-e3dbal-flat`) | 20,277,544 | 1,891 | Local-surgery experiment: 7 arriving collections (engravings, Prelinger films, galaxies, histology, chest X-rays, RxRx1/RxRx3 microscopy) added without rebuilding existing rooms | `#world=surgery-r6-e3dbal-flat` |

Live URL (when `gh-pages` is published): `https://enjalot.github.io/latent-space/`

---

## Run locally in 10 seconds

The 3D viewer ([`visualizer/world3d/`](visualizer/world3d/)) is plain ES modules with Three.js vendored (**no build step, no `npm install`**). By default, [`visualizer/world3d/config.js`](visualizer/world3d/config.js) streams world bundles and thumbnails directly from the public Cloudflare R2 release:

```bash
git clone https://github.com/enjalot/latent-space.git
cd latent-space/visualizer/world3d
python3 -m http.server 8000
```

Open `http://localhost:8000/` (British Library) or `http://localhost:8000/#world=world-monet-104m-voronoi-flat` (MONET 104M). On a host that also serves a copy of the data at `/hunt-lab/data/` (the LAN mirror), append `?local=1` to read it instead of R2.

### The 2D hexagon map

[`visualizer/hexmap/`](visualizer/hexmap/) is a pan-and-zoom map of a collection drawn as hexagons: flat colours far out, region and family names in between, one thumbnail per cell near in, and a book of every picture in a cell. It is static files too (WebGL2, no libraries, no build step) and reads a *baked* bundle by HTTP range requests, so serve it with a server that answers `Range` (plain `python -m http.server` does not):

```bash
cd latent-space/visualizer/hexmap
npx http-server -p 8080 .        # then set dataRoot in config.js to the folder holding your bundles
```

There is no public hexmap release yet: point `config.js` at your own bundles (`config.example-r2.js` shows an object store). To build a bundle from your own embeddings, follow [`docs/hexmap-build.md`](docs/hexmap-build.md) (`python -m hexmap all --config <map>.toml`; examples in [`configs/`](configs/)); the format is [`docs/hexmap-format.md`](docs/hexmap-format.md).

---

## Controls

| Action | Desktop | Touch / Phone |
| --- | --- | --- |
| Look around | Drag | Drag anywhere |
| Fly | `W A S D` or arrow keys | Lower-left virtual stick |
| Rise / descend | `Space` or `E` (up), `Shift` or `Q` (down) | On-screen ▲ / ▼ buttons |
| Boost speed | Hold `Ctrl` or `F` | — |
| Enter a room | Click a cluster shape (or aim and press `Enter`) | Tap a cluster |
| Open a leaf gallery | Click a leaf inside a room | Tap a leaf |
| Exit leaf / room | `Esc`, breadcrumb bar, or fly out through the glass wall | Back / breadcrumb / fly out |

**Useful shortcuts:** `K` opens the settings panel (switch worlds, experiment highlights, and layout controls), `M` cycles layout modes, `L` toggles neighbour lines, `B` switches interior leaves between cubes and pictures, `H` toggles the target-hunt mode, and `P` toggles the FPS / transfer readout.

---

## How it works

1. **Map-aligned rooms from fine centroids.** Rather than clustering raw embeddings independently of the 3D map, rooms are partitioned directly on the map's finest placement centroids (2^20 centroids for MONET 104M) so rooms stay spatially coherent while keeping close visual neighbours together.
2. **Shrink-wrapped two-shell geometry.** Inside each room, images are arranged into balanced leaves on a compact 3D grid. Morphological closing plus shortest-path bridging produces two right-angled shells: a tight outer picture skin (showing sampled thumbnails from the room) and a slightly larger glass room wall that lets you fly among the leaves inside while seeing real neighbouring rooms outside.
3. **Lightweight streaming at 100M scale.** Only exposed outward faces are drawn, distant rooms use a low-res colour/tile ring, sharp surface tiles load only for the immediate neighbourhood, and full leaf thumbnails stream on demand via HTTP `Range` requests. A full world opens in a few megabytes before flight.
4. **Contrastive naming and local updates.** Rooms are named by showing a vision-language model each room's contact sheet alongside the names of its 5 nearest neighbouring rooms (naming all 1,790 MONET rooms cost under $1 with zero duplicate names). New collections can be inserted later via local surgery: near-novel domains dock inside the map beside related rooms, while far-novel domains form distinct coastal islands without moving existing rooms.

---

## Repository map

| Path | Description |
| --- | --- |
| [`visualizer/world3d/`](visualizer/world3d/) | The 3D viewer (Three.js, static ES modules), plus study animations (`story.html`, `shapes.html`, `breach.html`). Its building blocks (`stage.js`, `containers.js`, `interior.js`, `enter-transition.js`, `fly-controls.js`, `thumb-atlas.js`) and vendored Three.js 0.185.1 are in [`shared/`](visualizer/world3d/shared/). See [`visualizer/world3d/README.md`](visualizer/world3d/README.md). |
| [`visualizer/hexmap/`](visualizer/hexmap/) | The 2D hexagon map (WebGL2, static ES modules, no dependencies) with its own `config.js`, `deploy.sh` and smoke test. See [`visualizer/hexmap/README.md`](visualizer/hexmap/README.md). |
| [`visualizer/text/`](visualizer/text/) | The 3D viewer adapted to text collections (OpenAlex titles, Wikipedia passages): signs, icons and titles instead of pictures. Reads the text worlds from the LAN data only. See [`visualizer/text/README.md`](visualizer/text/README.md). |
| [`deploy/`](deploy/) | Public release tooling: R2 inventory/upload/verification (`r2.py`), 128 px thumbnail ref builder (`refs128.py`), Cloudflare cache rule helper, and GitHub Pages build/publish scripts. See [`deploy/README.md`](deploy/README.md). |
| [`pipeline/cluster/`](pipeline/cluster/) | Python scripts for clustering sweeps, map-aligned Voronoi world builds, balanced interiors, and local-surgery worlds. See [`pipeline/cluster/README-surgery.md`](pipeline/cluster/README-surgery.md). |
| [`pipeline/world3d/`](pipeline/world3d/) | The 3D viewer's sidecar builders (`build_*.py`: thumbnail refs, shapes, shells, faces, map hulls, picture tiles, per-picture info), run after a world is built. |
| [`pipeline/hexmap/`](pipeline/hexmap/), [`pipeline/tests/`](pipeline/tests/), [`configs/`](configs/) | The 2D map's package (`python -m hexmap <step> --config map.toml`; dependencies in `pipeline/pyproject.toml`), its end-to-end test on synthetic data, and the two example configs (British Library 1.08M, MONET 104M + 8 additions). |
| [`pipeline/textworld/`](pipeline/textworld/), [`pipeline/textnaming/`](pipeline/textnaming/), [`pipeline/textpack/`](pipeline/textpack/), [`pipeline/icons/`](pipeline/icons/) | Text worlds: hierarchy and shells, names, text tiles, icons. Notes in [`studies/text/`](studies/text/). |
| [`pipeline/naming/`](pipeline/naming/) | Three-step contrastive room naming pipeline (`sample.py` -> `caption.py` -> `name.py`). See [`pipeline/naming/README.md`](pipeline/naming/README.md). |
| [`pipeline/scale/`](pipeline/scale/) | Occupancy and frame-sensitivity benchmarks from 1M to 104M points (British Library, MONET, OpenAlex). |
| [`pipeline/grid/`](pipeline/grid/), [`pipeline/render/`](pipeline/render/), [`pipeline/search/`](pipeline/search/) | Grid-track builders, thumbnail atlas packer, and optional local SigLIP 2 text-search server. |
| [`docs/`](docs/) | The hexmap format specification and the build-your-own guide. |
| [`experiments/`](experiments/) | Kept for the record, not maintained: the GRID prototype that lost the comparison ([`experiments/grid/`](experiments/grid/)), the rendering study pages (`render-lab/`), the text-worlds study pages (`text-lab/`) and an Electron desktop bundle trial (`bundle/`). |
| [`studies/`](studies/) | Recorded benchmark JSONs and research notes from the clustering, grid, scale, rendering, text and 2D map studies (e.g. [`studies/cluster/README.md`](studies/cluster/README.md), [`studies/scale/README.md`](studies/scale/README.md)). |
| [`hub/`](hub/) | Local lab index page linking prototypes and galleries. |

> **Research scripts note:** The viewers under `visualizer/` and the deployment tooling under `deploy/` are self-contained, and `pipeline/hexmap` reads every path from its config file. The other Python scripts under `pipeline/` are research pipelines recorded as run on a Linux workstation and reference local data directories (such as `/data2/hunt-lab`); expect to adjust paths if adapting them to your own embeddings.

---

## Building and deploying the public site

See [`deploy/README.md`](deploy/README.md) for the full R2 + GitHub Pages release workflow:

```bash
# Build static site pointed at the R2 release
RELEASE=20261127a deploy/build-pages.sh

# Verify cross-origin R2 loading in headless Chromium
node deploy/check-site.mjs --live

# Publish built site to the gh-pages branch
deploy/publish-pages.sh --push
```

---

## License and data credits

- **Code:** Released under the [MIT License](LICENSE).
- **Vendored dependency:** Three.js (`visualizer/world3d/shared/vendor/three/`) is included under its own [MIT License](visualizer/world3d/shared/vendor/three/LICENSE).
- **Datasets:** Image thumbnails and embeddings displayed in the demo worlds belong to their respective dataset sources and licences, including the British Library 19th-Century Book Illustrations (public domain), MONET web-image corpus, Prelinger Archives, Galaxy Zoo 2, RxRx1 / RxRx3, NCT-CRC-HE-100K, and NIH ChestX-ray14.
