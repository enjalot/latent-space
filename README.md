# Latent Space

Interactive browser explorers for massive embedding collections — a **2D hexagon map** spanning **1 million to 365 million** images, scientific papers, biological specimens, and audio clips, a **3D flyable world** of **1 million to 104 million** images, and the clustering, layout, naming, baking, and incremental-update pipelines behind both.

Built on the centroid-ladder and local-surgery layouts from [latent-basemap](https://github.com/enjalot/latent-basemap), both viewers are plain static ES modules (**no build step, no bundler**) that stream baked bundles, thumbnails, metadata, and audio previews on demand over HTTP `Range` requests.

![Flying through 103.6 million MONET images organised into 3D rooms](docs/preview-104m.webp)

---

## Live maps and worlds

Hosted on GitHub Pages with static bundles on Cloudflare R2 (`https://assets.latent.download/`):

- **2D Hexagon Maps:** [`https://enjalot.github.io/latent-space/hexmap/`](https://enjalot.github.io/latent-space/hexmap/)
- **3D Flyable Worlds:** [`https://enjalot.github.io/latent-space/`](https://enjalot.github.io/latent-space/)

### 2D hexagon maps (`/hexmap/`)

| Map | Items | Hex cells | Kind | What it shows | Direct link |
| --- | ---: | ---: | --- | --- | --- |
| **British Library** (`bl1m`) | 1,080,814 | 16,382 | Images | 19th-century book illustrations and plates (SigLIP 2); year range filter, colour-by-year, and link to its 3D world | [`#map=bl1m`](https://enjalot.github.io/latent-space/hexmap/#map=bl1m) |
| **MONET + 8 collections** (`monet104`, default) | 106,028,696 | 1,077,400 | Images | Toggle between MONET 103.6M (`monet104-base`) and +2.4M from 8 added collections (British Library, Prelinger, RxRx1, RxRx3, NCT-CRC, Galaxy Zoo 2, NIH ChestX-ray14, Quick, Draw!); collection outlines, "Light the additions", and link to its 3D world | [`#map=monet104`](https://enjalot.github.io/latent-space/hexmap/#map=monet104) |
| **OpenAlex** (`openalex`, *updated monthly*) | 126,257,385 | 1,053,250 | Text | Scholarly works through 2026-11 (`DenseOn`); month-by-month timeline (2025 base + 2026 arrivals, "What arrived", "Color by month"), exact joint year × field-of-study filters, and live paper search | [`#map=openalex`](https://enjalot.github.io/latent-space/hexmap/#map=openalex) |
| **TreeOfLife 233M** (`treeoflife`) | 233,055,986 | 957,919 | Images | Biological organism images (BioCLIP 2); filter and colour by `kingdom`, `phylum`, image type, and source | [`#map=treeoflife`](https://enjalot.github.io/latent-space/hexmap/#map=treeoflife) |
| **LAION-Audio-XL 365M** (`audioxl`) | 364,959,166 | 1,046,727 | Audio | Audio clips (CLAP); filter and colour by sound class, language, duration, and licence, with cell waveforms and in-browser Opus clip playback | [`#map=audioxl`](https://enjalot.github.io/latent-space/hexmap/#map=audioxl) |

### 3D flyable worlds (`/`)

| World | Images | Rooms | What it shows | Direct link |
| --- | ---: | ---: | --- | --- |
| **MONET 104M** (`world-monet-104m-voronoi-flat`, default) | 103,649,675 | 1,821 | Full web-image corpus cut directly on its 2^20 placement centroids into 1,821 shrink-wrapped rooms | [`#world=world-monet-104m-voronoi-flat`](https://enjalot.github.io/latent-space/#world=world-monet-104m-voronoi-flat) |
| **British Library** (`world-v3-voronoi`) | 1,080,814 | 146 | 19th-century book illustrations and plates (SigLIP 2), map-aligned Voronoi cut with refined 3D interiors | [`#world=world-v3-voronoi`](https://enjalot.github.io/latent-space/#world=world-v3-voronoi) |
| **MONET 19.3M + 7 OOD domains** (`surgery-r6-e3dbal-flat`) | 20,277,544 | 1,891 | Local-surgery experiment: 7 arriving collections (engravings, Prelinger films, galaxies, histology, chest X-rays, RxRx1/RxRx3 microscopy) added without rebuilding existing rooms | [`#world=surgery-r6-e3dbal-flat`](https://enjalot.github.io/latent-space/#world=surgery-r6-e3dbal-flat) |

---

## Run locally in 10 seconds

### 3D viewer

[`visualizer/world3d/`](visualizer/world3d/) is plain ES modules with Three.js vendored (**no build step, no `npm install`**). By default, [`visualizer/world3d/config.js`](visualizer/world3d/config.js) streams world bundles and thumbnails directly from the public Cloudflare R2 release (`20261130a`):

```bash
git clone https://github.com/enjalot/latent-space.git
cd latent-space/visualizer/world3d
python3 -m http.server 8000
```

Open `http://localhost:8000/` (MONET 104M) or `http://localhost:8000/#world=world-v3-voronoi` (British Library). On a host that also serves a local mirror at `/hunt-lab/data/`, append `?local=1` to read it instead of R2.

### 2D hexagon map

[`visualizer/hexmap/`](visualizer/hexmap/) is also static ES modules (WebGL2, no dependencies, no build step). Because it reads baked bundles over HTTP `Range` requests, serve it with a server that supports ranges (plain `python -m http.server` does not):

```bash
cd latent-space/visualizer/hexmap
npx http-server -p 8080 .        # point dataRoot in config.js at your bundles (see config.example-r2.js for R2/S3)
```

To bake a hexmap bundle from your own embeddings, follow [`docs/hexmap-build.md`](docs/hexmap-build.md) (`python -m hexmap all --config <map>.toml`; example configs in [`configs/`](configs/)). The binary bundle specification is in [`docs/hexmap-format.md`](docs/hexmap-format.md).

---

## Key capabilities and controls

### 2D hexagon map (`visualizer/hexmap/`)

- **Two themes:** **Deep field** (dark, default) and **Atlas** (light), switchable under *Options › Appearance* with baked distance-field coast contours.
- **Multi-modal inspection:** zooms smoothly from density/colour tiles and family/region names down to per-cell thumbnails (picture maps), wrapped keywords (text maps), or 6-bar waveforms with in-browser Opus audio previews (audio maps). Click any cell near in to open its full picture book, works list, or clip list.
- **Colour by a set & exact joint filters:** toggle territory outlines and value-suppressed fills (`VSUP`) for collections, taxonomies, fields, or time periods; hover or click legend rows to isolate groups. Multi-facet filters (e.g. OpenAlex year × field of study) evaluate exact joint counts via compact far and per-block tables.
- **Timelines & paper search:** timeline bundles (such as OpenAlex Live) scrub month by month from a single bundle — showing newly born cells and regions, arrival lighting, *What arrived*, and *Color by month*. Maps with a baked work locator include header paper search (`/` to focus) that flies straight to any result.

### 3D viewer (`visualizer/world3d/`)

| Action | Desktop | Touch / Phone |
| --- | --- | --- |
| Look around | Drag | Drag anywhere |
| Fly | `W A S D` or arrow keys | Lower-left virtual stick |
| Rise / descend | `Space` or `E` (up), `Shift` or `Q` (down) | On-screen ▲ / ▼ buttons |
| Boost speed | Hold `Ctrl` or `F` | — |
| Enter a room | Click a cluster shape (or aim and press `Enter`) | Tap a cluster |
| Open a leaf gallery | Click a leaf inside a room | Tap a leaf |
| Exit leaf / room | `Esc`, breadcrumb bar, or fly out through the glass wall | Back / breadcrumb / fly out |

**Shortcuts:** `K` settings panel (switch worlds, experiment highlights, link to 2D hexmap), `M` layout modes, `L` neighbour lines, `B` interior cubes vs. pictures, `H` target-hunt mode, `P` FPS and transfer readout.

---

## How it works

1. **Map-aligned rooms & hex cells from fine centroids.** Both viewers build on [latent-basemap](https://github.com/enjalot/latent-basemap)'s centroid ladder (fitting fine centroids and placing every item locally without running global UMAP over hundreds of millions of rows). In 3D, mass-weighted Voronoi cuts partition the finest placement centroids (2^20 on MONET 104M) into balanced rooms; in 2D, items snap onto a continuous hexagon grid with family, region, and district hierarchies.
2. **Shrink-wrapped 3D rooms & baked 2D pyramids.** In 3D, each room's occupied interior leaves undergo morphological closing and shortest-path bridging to produce a tight outer picture skin and a padded glass room wall. In 2D, `pipeline/hexmap` bakes multi-zoom far tiles, block-sharded cell geometry, coast distance fields, set presence pyramids, joint facet tables, timelines, and work locators.
3. **Lightweight range-request streaming at 100M+ scale.** Neither viewer downloads the full corpus: distant views use compact colour/density pyramids, sharp tiles and cell blocks stream only for the active viewport, and per-item metadata, thumbnails, or Opus audio clips load on demand over HTTP `Range` requests.
4. **Contrastive naming & incremental local surgery.** Rooms and hex regions are named by showing a vision-language or text model each region alongside its nearest neighbours to avoid generic collisions. New collections or monthly releases (such as OpenAlex 2026 months or the 8 collections added to MONET) are folded in via local surgery — docking near-novel groups beside related regions and seeding far-novel domains on the outskirts without moving existing points.

---

## Repository map

| Path | Description |
| --- | --- |
| [`visualizer/hexmap/`](visualizer/hexmap/) | The 2D hexagon map (WebGL2, static ES modules, no dependencies): multi-modal image/text/audio viewer, Deep field & Atlas themes (`themes/`), set colouring, exact joint filters, monthly timelines (`timeline.js`), paper search, map chooser, `deploy.sh`, and Playwright smoke/gesture tests. See [`visualizer/hexmap/README.md`](visualizer/hexmap/README.md). |
| [`visualizer/shufflesnap/`](visualizer/shufflesnap/) | Companion ShuffleSnap tiled photo-grid viewer (static ES modules, no build step): full MONET 104M (103.5M individual photos) and TreeOfLife 233M pyramids, HexMap-aligned collapsible options drawer and Deep field / Atlas themes, bidirectional pyramid tile fallback, HexMap `info-1` metadata lookup, and full-screen lightbox. See [`visualizer/shufflesnap/README.md`](visualizer/shufflesnap/README.md). |
| [`visualizer/world3d/`](visualizer/world3d/) | The 3D viewer (Three.js, static ES modules): flyable room/leaf explorer, `deploy.sh`, and headless `tools/`. Building blocks (`stage.js`, `containers.js`, `interior.js`, `enter-transition.js`, `fly-controls.js`, `thumb-atlas.js`) and vendored Three.js 0.185.1 live in [`shared/`](visualizer/world3d/shared/). See [`visualizer/world3d/README.md`](visualizer/world3d/README.md). |
| [`pipeline/`](pipeline/) | Data-building pipelines. [`hexmap/`](pipeline/hexmap/) + [`tests/`](pipeline/tests/): the 2D hexmap package (`python -m hexmap <step> --config map.toml`, including `design` builders for coast, far pyramids, sets, presence masks, timelines, work locators, and name overrides; dependencies in [`pipeline/pyproject.toml`](pipeline/pyproject.toml)). [`cluster/`](pipeline/cluster/): 3D map-aligned Voronoi world builds, balanced interiors, and local-surgery worlds ([`README-surgery.md`](pipeline/cluster/README-surgery.md)). [`world3d/`](pipeline/world3d/): 3D sidecars (thumbnail refs, shells, faces, picture tiles, info). [`naming/`](pipeline/naming/): contrastive room naming. [`scale/`](pipeline/scale/), [`render/`](pipeline/render/), [`search/`](pipeline/search/): benchmarks, atlas packing, local SigLIP 2 search. `textworld/`, `textnaming/`, `textpack/`, `icons/`: 3D text worlds. [`archive/`](pipeline/archive/): historical campaign scripts. See [`pipeline/README.md`](pipeline/README.md). |
| [`configs/`](configs/) | Machine settings (`world3d.toml`, `text.toml`, read by [`pipeline/settings.py`](pipeline/settings.py)) and hexmap map configs (`bl1m.toml`, `monet104.toml`, `openalex125m*.toml`, `treeoflife233m_gsv.toml`, `audioxl365m_gsv.toml`, `relaion514m_gsv.toml`, plus `prep/`). |
| [`docs/`](docs/) | Hexmap build guide ([`hexmap-build.md`](docs/hexmap-build.md)), binary format specification ([`hexmap-format.md`](docs/hexmap-format.md)), and preview assets. |
| [`deploy/`](deploy/) | Public release tooling: R2 planning/upload/verification for 3D (`r2.py`) and hexmaps (`hexmap/r2.py`), 128 px thumbnail refs (`refs128.py`), Cloudflare cache rules, GitHub Pages build/publish scripts (`build-pages.sh`, `publish-pages.sh`), and live headless browser checks (`check-site.mjs`, `check-hexmap.mjs`). See [`deploy/README.md`](deploy/README.md). |
| [`experiments/`](experiments/) | Design studies and kept prototypes: [`hexmap-design/`](experiments/hexmap-design/) & [`hexmap-color/`](experiments/hexmap-color/) (Deep field / Atlas theme and OKLab palette studies), [`explainers/`](experiments/explainers/) (story, shapes, and breach pages), [`text3d/`](experiments/text3d/) (3D viewer adapted to text), [`grid/`](experiments/grid/), `render-lab/`, `text-lab/`, and `bundle/`. |
| [`tools/`](tools/) | `playwright.cjs`: shared Playwright loader for headless browser checks (`PLAYWRIGHT=<folder holding node_modules/playwright-core>`). |
| [`studies/`](studies/) | Recorded benchmark JSONs and research notes from the clustering, grid, scale, rendering, text, world3d, and 2D map studies. |
| [`hub/`](hub/) | Local lab index page linking prototypes and galleries. |

> **Machine paths:** the viewers under `visualizer/` are self-contained. The 3D and text pipelines read `configs/world3d.toml` and `configs/text.toml` via `pipeline/settings.py` (overridable by env vars or CLI flags), and `pipeline/hexmap` reads per-map `.toml` configs. Copy a config to adapt paths for another workstation.

---

## Building and deploying the public site

See [`deploy/README.md`](deploy/README.md) for the full R2 + GitHub Pages release workflow (3D release `20261130a` and hexmap releases `hexmap-20261207a`–`d`):

```bash
# Build static site (3D viewer at /, 2D hexmap at /hexmap/) pointed at R2 releases
deploy/build-pages.sh

# Verify 3D viewer and 2D hexmaps in headless Chromium against R2
node deploy/check-site.mjs --live
GPU=1 node deploy/check-hexmap.mjs

# Publish built site to the gh-pages branch and verify live
deploy/publish-pages.sh --push
GPU=1 node deploy/check-hexmap.mjs --site
```

---

## License and data credits

- **Code:** Released under the [MIT License](LICENSE).
- **Vendored dependencies & fonts:** Three.js (`visualizer/world3d/shared/vendor/three/`) under its [MIT License](visualizer/world3d/shared/vendor/three/LICENSE); Source Sans 3 and Source Code Pro (`visualizer/hexmap/fonts/`) under the SIL Open Font License (OFL).
- **Datasets:** Media, metadata, and embeddings displayed in the published maps and worlds belong to their respective sources and licences, including the British Library 19th-Century Book Illustrations (public domain), MONET, OpenAlex (CC0), TreeOfLife-200M (GBIF, iNaturalist, EOL, BIOSCAN, FathomNet), LAION-Audio-XL (open / CC-BY / CC0 previews), Prelinger Archives, Galaxy Zoo 2, RxRx1 / RxRx3, NCT-CRC-HE-100K, NIH ChestX-ray14, and Quick, Draw!.
