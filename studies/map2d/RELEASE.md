# Releasing the 2D hexagon map: can strangers build their own, what to open-source, how to host it

Written 2026-11-29 by the `release` agent, from branch `map2d-20261128` at 6e717c3. Nothing was uploaded, pushed or
published. Data from the trial runs: `gsv:/data2/hunt-lab/hexmap/release-prep/` (logs, work folders, screenshots,
`plan-104m.json`). Bundles: `generic-bl200k`, `generic-bl1m` under `gsv:/data2/hunt-lab/hexmap/` →
`http://gsv.local:8800/hunt-lab/hexmap/#bundle=generic-bl1m`.

## 1. Can someone with `latent-basemap` and `latent-space` build their own interactive map?

**Today, from the two repositories as they are: no, not without writing the glue that was missing.** I wrote that glue
(`pipeline/generic/`, about 660 lines, no change to either repository's code) and with it went from the British Library
SigLIP 2 vectors (1,080,814 × 1152) plus the BL thumbnail release to a baked `hexmap-1` bundle that opens in
`proto/hexmap/` in **8 min 18 s on the CPU** (12 processes, 6.2 GB peak; a 200K sample in about 2 min). Screenshots:
`release-prep/shots/bl1m-{d,p}-{whole,region,cells,book,viewer}.png`. With `pipeline/generic/` a stranger with a Linux
box, a `.npy` and a list of image paths can do the same at about 1M rows; the gaps below are what they would hit
without it, and what still needs work for 100M rows, updates and good names.

### What the recipe gives, and what lies between it and the hexmap builder

- **Positions:** the recipe is 3D. `top` only accepts `(k, 3)` (`__main__.py step_top` asserts the shape); there is no
  2D top in the package. The README says a UMAP top "was also tested … That variant is not in this package". The 2D
  top layout exists only in the campaign folder (`research/campaigns/2026-11_recipe/map2d_20261128/base2d.py`, which
  imports `experiments.local_surgery_20261123.*`) and in `pipeline/world104/base.py` here (hard-coded 104M paths).
- **What works without code changes:** a 2D layout padded to `(k, 3)` with z = 0 and given as `top --positions`. Every
  later step keeps z exactly 0, because `place.place` is linear in the anchors' positions. Checked by running:
  - `chain`, `rows`: max |z| = 0.0 over 1,080,814 rows.
  - `rooms --flat`.
  - `update` with docking inside the map (30,000 held-out BL covers onto a 200K map without covers: 394 new
    centroids, 4 rooms, max |z| = 0, base rows bitwise unmoved).
- **Scale:** a UMAP layout has an arbitrary scale, while the frozen update settings are in the 3D maps' units. The
  driver multiplies the top by one factor so the median ~10,000-row room radius is 0.2306, as `world104/base.py` did.
- **Between the recipe's directory and the hexmap inputs:**
  - Display clusters and families. The recipe's rooms are surgery obstacles, not display clusters.
  - Row → finest-centroid cell (`top15[:, 0]`).
  - The leaf layout.
  - A thumbnail store addressed by 32-bit refs.
  - Cluster and family records with names.
  - None of these existed as a reusable step; each lived inside a MONET driver (`world104/leaf.py`, `world104/world.py`).

### Gaps, ranked by how hard they stop a stranger

1. **No entry point and no input contract (closed by `pipeline/generic/`).**
   - Every driver reads gsv paths: `world104/w104.py` (ruler build, `Pop` reader over three MONET segments, `/data2/monet`), `hexmap/build.py` (`R1`, `OUT`), `build_leaf.py` (`R1W`, `M1`, `K0 = 262144`, `N_FAM = 45`), `world104/base.py` (`K_CLUSTERS = 1790`), `world.py` (`SEQ`, `COLOURS`, `monet_store`).
   - `hexout.py` (the only `hexmap-1` writer at scale) imports `HEX, log` from `w104`. Importing `w104` creates `/data2/hunt-lab/hexmap/world104/{work,logs,raw}`, so on another machine `write_bundle` cannot be imported. The driver passes a two-name stand-in module.
   - **Fix for the pipeline agent:** `hexout.py`, take `out_dir` as a parameter of `write_bundle` and `log` from `hexlib`. Then drop `from w104 import`.
2. **No 2D top in the recipe (worked around here).**
   - **Fix for `latent-basemap`:** in `basemap/recipe/__main__.py step_top`, accept `(k, 2)` and pad it. Add `--umap` (as `base2d.py cmd_top`). Record `dims: 2` in `recipe.json`.
3. **No thumbnail packer (closed here).**
   - The page needs refs into stores: `single` (one blob + u64 offsets) or `sharded` (14-bit shard, 14-bit row).
   - `world104/adds.py` builds blobs only for its own nine collections.
   - The driver re-encodes any source to sharded WebP stores of 10,000 rows (about 21 MB per shard for BL).
4. **Anisotropic encoders (closed here, partly).**
   - The recipe assumes unit rows and does not centre them. BL SigLIP 2 has a mean-of-unit-vectors norm of 0.777, which is 0.018 after centring.
   - Arrivals for an update must be centred with the base's mean. The driver saves `center-mean.npy`, but there is no arrivals command.
5. **Data root and URLs in the page (patch prepared).**
   - `bundle.js DATA_ROOT` and `entry.js ROOT` are `/hunt-lab/data/hexmap/`.
   - `entry.js` / `main.js DEFAULTS` and `main.js WORLDS`/`parseName` only know `monet|monet104` names. Other bundles work, but without the version/layout switches.
   - Thumbnail store URLs in every manifest are absolute LAN paths, and so is `manifest.baked.info.files` (info-1).
   - See section 3.
6. **Names.**
   - Good names need pictures and a vision model. `hexmap/rename104.py` used Haiku through OpenRouter on contact sheets (`pipeline/naming/llm.py`, key from the environment or `~/code/.env`), and only for the 104M bundles.
   - `hexmap/names.py` names families from cluster names with local qwen2.5. Its bundle list is hard-coded.
   - The driver offers `placeholder`, `words` (distinctive words of a metadata text column) and `ollama` (text only). On BL, word names follow book titles, not pictures. For example, a cell of printed ornaments sits in a region named "Novel & Tale" (`bl1m-d-book.png`).
   - `ollama` (qwen2.5 7b on the CPU, 839 s for 149 clusters + 12 families) reads better ("Fortified Cities", "East Asia Exploration"), but it gave 126 distinct names of 149: eight "Travel And Exploration", six "British Library Fiction". The ornaments region became "Novel And Poetry". Without pictures, names describe the books, not the images.
   - The page says every name was "written by a language model from sample pictures of each area" (`main.js`, hard-coded). The driver writes the truth into `manifest.names_note`, and the viewer patch makes the page show it.
7. **Updates (surgery) in 2D: half there.**
   - `basemap.recipe update` docks familiar and near-novel arrivals in the plane.
   - Far-novel islands are 3D only: `basemap/recipe/update.py place_coarse_outskirts` uses `_fibonacci_sphere`, `_local_3d_pca_layout`, `_align_rotation_3d` and `np.cross` (lines 58–121, 247–249, 293). A far-novel collection on a 2D map would leave the plane.
   - The plane version exists: `research/campaigns/2026-11_recipe/map2d_20261128/surgery2d.py` (`_ring`, `_local_2d_pca_layout`, `_rot2d`, `place_coarse_outskirts_2d`).
   - **Fix for `latent-basemap`:** in `update.py apply_arrival`, branch on `W.shape[1]` or on all-zero z, and call the 2D functions.
   - On the hexmap side, `world104/world.py` (`cmd_layout_surgery`, `cmd_bundle_surgery`; FFT placement class at line 172) is MONET-specific (`arrivals()`, `adds.INFO`, `SEQ`). It needs the same treatment as the base writer before a stranger can publish an update. `pipeline/generic/` does not do surgery bundles.
8. **Undeclared dependencies (found by running in a fresh PyPI environment).**
   - `bake.py family_outlines` imports `contourpy`; the first run (200K) failed on it.
   - `bake.py FONTS` reads `/usr/share/fonts/truetype/dejavu/*.ttf` (label boxes are measured with it).
   - `torch` is needed even on the CPU (`recipe/topk.py`).
   - `umap-learn` 0.6.0 (what pip gives today) warns that its default layout changes in a future release. Pin it (gsv's own environment has 0.5.12) or pass `compatibility_layout=True` for repeatable maps.
   - Good news: `faiss-cpu` 1.16.0 from PyPI ships `faiss.contrib.e_means`, so one environment runs every step (versions in "Environment").
9. **Small things:**
   - `bake.py` writes `.gz` only beside files over 100 KB, but the page asks for `<file>.gz` first. Every small file costs one 404: 6 on the first load of `generic-bl1m` (`startup`, `fits`, `labels`, `blocks`, `locate`, `borders.far`), found from the page's resource timings. On R2 each 404 is a billed request; a `gz: [...]` list in the manifest would avoid them.
   - Generic bundles' files are written mode 600 by `write_bytes` under `systemd-run`. The LAN server runs as the owner, so this is harmless there.

### Environment actually used

A fresh `uv venv` (Python 3.12) with only PyPI packages: numpy 2.5.5, scipy 1.18.1, scikit-learn 1.9.1, threadpoolctl,
torch 2.15.0+cpu, umap-learn 0.6.0, pillow 13.0.0, pandas, pyarrow, faiss-cpu 1.16.0, contourpy 1.4.0 (1.6 GB on disk,
`release-prep/env/stranger`). No GPU, no lease. The recipe was run as a stranger would, `python -m basemap.recipe …` with
`PYTHONPATH` at the checkout.

### Time and memory: 1M measured, 100M from the 104M record

| step | BL 1.08M, CPU (measured) | MONET 103.6M (studies/map2d/README.md and the recipe README) |
| --- | --- | --- |
| levels | 2,048 + 16,384 centroids, 1152-d: 158 s | 2^15 / 2^18 / 2^20, 768-d: 652 + 819 + 3,080 s on the 5090 |
| top (UMAP of the top level) | 9 s | 53 s |
| chain | 2 s | 44 + 139 s |
| rows: search + placement | 65 + 39 s | 2.3 GPU-hours + 1,883–2,263 s (12–20 processes) |
| layout (patches + spacing) | 2 s | 277 s spacing (78 iterations), patches in parallel |
| bundle (atlas from thumbnails) | 8 s | 183 s on 22 processes |
| bake | 4 s | 54–110 s, 0.9 GB |
| thumbnails | 143 s (2.2 GB) | MONET's store already existed; re-encoding 104M at this rate is about 4 h |

Scaling `levels` and the row search by n·k·d from the 1M run gives about 4,100× (≈ 7 days and ≈ 3 days on this CPU).
**So 100M needs a GPU** (`--device cuda`), as the 104M build did. Everything after the recipe ran at 104M under 48–56 GB
caps in `world104`. In `pipeline/generic` three steps are single-process Python loops that would need rewriting
before 100M:
- `prep`: writes a full float16 copy, 160 GB at 104M × 768.
- `names --names words`.
- `info`: one JSON object per picture.

They were not run beyond 1.08M.

### And for 3D

The 3D page (`proto/cluster/`) and its builders (`pipeline/cluster/`) are further from a stranger than the 2D path
was:
- **No builder reads the recipe's map directory.**
  - The BL worlds read `common.py`'s constants: `ROOT`, the BL substrate, `RELEASE`, `COORDS3D = /data2/hunt-lab/scale/bl-1m/coords3d.f32.npy`, `N = 1_080_814`.
  - The MONET worlds (`monet_world.py`, `monet_world104.py`, `monet_flat104.py`, `surgery_world.py`) read the ruler builds and `/data2/monet`.
- **Build order:** a world is built in steps:
  1. a labels file (`centroid_leiden.py` / `methods.py` / `bl_voronoi.py`)
  2. `sheets.py`
  3. `layout.py`
  4. `interior.py` (per-cluster interiors and leaves, atlases)
  5. `bundle.py` (`top.json`, mosaics)
  6. five sidecar builders in `proto/cluster/` (`build_aux`, `build_faces`, `build_shapes`, `build_map`, `build_hull`), whose default bundle lists are BL names
- **Naming:** `pipeline/naming` (sample → caption → name) needs a vision model API key (`OPENROUTER_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, from the environment or `~/code/.env`). Its `DATASETS` dict knows only `bl`, `monet`, `monet104`.
- **Formats:** there is no format document; they live in docstrings (`interior.py:5-11`, `monet_world.py:12-21`) and in READMEs written into each bundle on gsv.
- **Data roots:** the page hard-codes them (`proto/cluster/world.js:9,10,25`; `config.js` exists only on `master` from the deploy branch). Thumbnail URLs are built for two layouts only (BL subsets or MONET shards, `world.js:142`).
- **How far a stranger would get:** they could run the recipe and get 3D positions, then would have to write the equivalent of `pipeline/generic` for nine scripts with no spec to write against. The 3D sizing rules (rooms, interiors, shells) are richer than the 2D leaf layout, so that is several days of work, not an afternoon.

## 2. What is new, for open-sourcing

### Inventory (branch `map2d-20261128`, 33 commits ahead of `master`, none pushed)

| folder | purpose | entry points | lines | verdict |
| --- | --- | --- | --- | --- |
| `pipeline/map2d/` | round 1: square quadtree tiles (`map2d-1`), cluster overlay | `build_real.py`, `fixture.py`, `bundle.py` | 919 | superseded. `bundle.py` (`ThumbReader`, `monet_ref`, `single_ref`) and `common.py` are imported by hexmap: move those first, then remove |
| `pipeline/hexmap/` core | hexagon grid, layouts, exporter, bake, checks | `hexlib.py`, `place.py`, `build_leaf.py patch`, `build.py` (`cluster_records`, `family_records`, `family_names`), `bake.py`, `verify_baked.py`, `render.py` | ~2,000 | reusable; `bake.py` is the format's reference writer |
| `pipeline/hexmap/` campaign | 19.3M place/even/leaf drivers, measures, explorations, the 104M naming and info passes | `build_place.py`, `build_even.py`, `measure*.py`, `explore_place.py`, `render_names.py`, `relod.py`, `rename104.py`, `info104.py`, `names.py` | ~1,250 | one-off record; keep as campaign code. `place`/`even` are working alternative layouts |
| `pipeline/world104/` | the 104M world: vectors, base map, leaf layout, nine additions, surgery, bundles | `base.py`, `leaf.py`, `adds.py`, `surgery.py`, `world.py`, `hexout.py` | 1,995 | campaign code. Reusable inside: `hexout.py` (writer at scale), `leaf.py build_patches`/`s0_of`, `world.py` FFT placement and `cluster_reps` |
| `proto/map2d/` | round 1 page | `index.html`, `main.js` | 1,395 | superseded, removable |
| `proto/hexmap/` | the page: baked path, legacy path for unbaked bundles, book, picture panel | `index.html` → `entry.js` → `main.js` (or `legacy.js`) | 2,969 + 301 in `tools/` | keep. `legacy*.js` (739 lines) can go once every published bundle is baked. `tools/` makes synthetic bundles (test fixtures). `shots.mjs` is the test harness (hard-codes `/data2/hunt-lab/hexmap/tooling/`) |
| `studies/map2d/` | briefs (the specs), contract log, findings, result JSON | `BRIEF.md`, `BRIEF-HEX.md`, `CONTRACT-CHANGES.md`, `README.md` | – | keep as the record; extract a format document (below) |
| `pipeline/generic/` (new) | driver for any dataset | `build_map.py` | 664 | new; candidate home for the public "build your own" path |
| `deploy/hexmap/` (new) | hosting plan, page build, viewer patch | `plan.py`, `build-pages.sh` | 160 + patch | new |

### Formats and where each is specified

- `hexmap-1`: `BRIEF-HEX.md` "Contract: bundle format hexmap-1", then `CONTRACT-CHANGES.md` "# hexmap-1" (cell order, atlas blocks, packing, slot, lod rule made exact, lod sheets by record index, world104 additions: `lod4`, u64 single stores, `placement`, `commercial_ok`, `title`). Each bundle's `README.md` is the final word.
- `baked-1` … `baked-4`: `CONTRACT-CHANGES.md` (baked-1 full spec; baked-2 far-meta, per-block gzip members, slim startup, id rule; baked-3 far-meta3, `weak_name`, `find`; baked-4 label rules and `family-outlines.json`). Reference implementation `pipeline/hexmap/bake.py`.
- `info-1`: `CONTRACT-CHANGES.md` 2026-11-29 (per-cell 16-byte index into block gzip members; base files shared by the surgery bundle). The page reads it since 6e717c3, and `pipeline/generic` writes it (checked in the page: `shots/bl1m-final-p-viewer.png`). `proto/hexmap/tools/fake_info.py` still writes the earlier `manifest.info` layout.
- `map2d-1` (round 1): `BRIEF.md` + `CONTRACT-CHANGES.md` top part. Superseded.

**Proposal:** one `docs/hexmap-format.md` that states the current format as it is, not as a history: hexmap-1 with its
amendments folded in, baked-4, info-1, the ref/store scheme, the zoom definition and the lod rule (with the JS
snippet). Keep `CONTRACT-CHANGES.md` as the change log it is, and the briefs as the design record. The deploy branch's
publication commit (`e4771f8`, now `master`) removed `AGENTS.md` and tracked `.pyc` files and added an MIT `LICENSE`;
this branch still tracks 18 `.pyc` files (one modified, `pipeline/naming/__pycache__/llm.cpython-312.pyc`), which will
conflict when merged into `master`: drop them on this branch first.

### Proposed shape for publication (nothing moved; for the owner to decide)

- `pipeline/hexmap/`: the library: `hexlib.py`, `place.py` (spacing), `leaf.py` (from `build_leaf.patch` +
  `world104/leaf.py build_patches, s0_of`), `writer.py` (`world104/hexout.py` without `w104`), `bake.py`,
  `verify_baked.py`, `render.py`, `names.py` (generic, no bundle list).
- `pipeline/hexmap/cli.py` (or keep `pipeline/generic/build_map.py`): the one command a stranger runs.
- `campaigns/map2d-20261128/`: everything one-off: `world104/*`, `build_place.py`, `build_even.py`, `build.py`'s round 1
  readers, `measure*.py`, `explore_place.py`, `rename104.py`, `info104.py`, the round 1 `pipeline/map2d/` and
  `proto/map2d/` (or delete those two outright; their findings are in `studies/map2d/README.md`).
- `proto/hexmap/`: the page with `config.js`; `legacy*.js` removed after the published bundles are all baked.
- `docs/hexmap-format.md` as above; `studies/map2d/` stays.

### Licences of code and assets inside the 2D folders

- **Third-party code:** none vendored. The page is plain ES modules and WebGL2 with no libraries. The Python
  dependencies are installed from PyPI and are not shipped.
- **Fonts:** none shipped. `bake.py` measures labels with the system DejaVu fonts (Bitstream Vera licence; not
  redistributed). The page draws with `system-ui` and Georgia.
- **This repository:** `master` has `LICENSE` (MIT, "Copyright (c) 2026 Ian Johnson"). `latent-basemap` says "no licence
  has been chosen yet" (its README). A stranger needs both, so the recipe's licence is a decision before the 2D path can
  be called open source.

### Secrets and private paths (grep over `pipeline/{map2d,hexmap,world104}`, `proto/{map2d,hexmap}`, `studies/map2d`)

- **Keys:** none in these folders. `rename104.py` calls `pipeline/naming/llm.py`, which reads `OPENROUTER_KEY` (and the
  OpenAI and Anthropic keys) from the environment or `~/code/.env`. That file is outside the repository, and `.env` is
  in `master`'s `.gitignore`. The naming ledger (`/data2/hunt-lab/hexmap/work/naming104/ledger.jsonl`) is not in git;
  it records costs, not keys.
- **Home paths:**
  - `w104.py` (`BASEMAP = /home/enjalot/code/latent-basemap`)
  - `map2d/measure3d.py`
  - `proto/{map2d,hexmap}/deploy.sh` (`~/.agent/hunt-lab/...`)
  - `proto/map2d/shots.mjs`
  - `BRIEF.md`, `BRIEF-HEX.md`, `README.md`
- **LAN hosts:** `127.0.0.1:11434` (ollama) in `names.py`, `famnames.py`; `gsv.local:8800` in both `deploy.sh`, the
  briefs and `README.md`. The `/data`, `/data2` absolute paths are in 20 code files. None of these is a secret, but they
  say what this machine holds. Replace them with parameters (or move the files to the campaign folder) before
  publishing.
- **Data:** the bundles and stores are not in git. The `studies/map2d/*.json` results hold numbers only.

### What the 2D map's README should say

- What it is: a 2D hexagon map of a large image collection. Each hexagon is one finest centroid of the basemap recipe.
  Clusters are territories separated by water and grouped into families. You zoom from flat colours to thumbnails to a
  book of pictures.
- How to see it: the public URL, and `#bundle=` for others.
- How to build your own: install, the `build_map.py` command, the input adapters, the time and memory table above, what
  is not supported yet (2D far-novel updates, picture-based names, 100M without a GPU).
- The format: a link to `docs/hexmap-format.md`, and that a bundle is static files read by range requests.
- How it relates to `latent-basemap`: which recipe version it was built with, and that positions come from a 2D UMAP
  top plus the recipe's chain.
- Data and licences: the collections table from section 3, with each collection's credit line. Say plainly which
  collections are non-commercial or unresolved.
- What the numbers mean: neighbour keeping 2D against 3D (README tables). Link `studies/map2d/README.md`.

## 3. Hosting (prepared, nothing sent)

### What the page needs from a static host plus R2

- **Data root, today:** `proto/hexmap/bundle.js` (`DATA_ROOT`) and `entry.js` (`ROOT`), both `/hunt-lab/data/hexmap/`.
- **Absolute URLs inside manifests:**
  - Thumbnail stores: `/hunt-lab/data/monet-thumbs128/{shard:04d}.blob` for MONET, `/hunt-lab/data/hexmap/world104/thumbs/<key>.blob` for the additions.
  - `manifest.baked.info.files` (info-1): 747 absolute paths in the surgery bundle.
- **`deploy/hexmap/viewer-config.patch`, for the viewer agent to apply (43 changed lines).** It applies cleanly at 6e717c3:
  - Adds `proto/hexmap/config.js`: `DATA_ROOT` (LAN on `gsv.local`/`127.0.0.1`/`?local=1`, else `https://assets.latent.download/hunt/<release>/hexmap/`), `STORE_PREFIXES` (rewrite `/hunt-lab/data/monet-thumbs128/` → `https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/` and `/hunt-lab/data/hexmap/` → the release), `DEFAULTS`, and `resolveData(url, base)`. A URL with no leading `/` or scheme is read relative to the bundle.
  - `bundle.js` sends thumbnail store URLs and `manifest.baked.info.files` through `resolveData`.
  - `entry.js` and `main.js` take `DATA_ROOT`/`DEFAULTS` from it.
  - `main.js` shows `manifest.names_note` when a bundle has one.
- **`deploy/hexmap/build-pages.sh`:** writes a static copy with the public `config.js`.
- **Checked on the LAN.** The patch was applied to a copy and the page built with `TEST_DATA=/hunt-lab/data/hexmap/` (published to `~/.agent/hunt-lab/hexmap-release-test/` for the check, removed after).
  - `monet104-leaf-surgery`: it filled a book from the real public R2 MONET store, with CORS `*`, `Range` allowed and 206 responses. The picture panel showed info-1 fields read from the base bundle's files (`shots/r2test2-book.png`, `r2test2-viewer.png`).
  - `generic-bl1m`: thumbnails and info came through the same resolver (`shots/r2test-bl-viewer.png`).
- **Latency on a cold cache:** in the first run, 3 s after opening a 146-picture book only 6 thumbnails had arrived (`shots/r2test-book.png`), because each picture is two dependent range requests. 6 s after a second opening most of the visible ones were there.

### The MONET 128 px store on R2 matches what `thumb_stores` expects

The local store (`/data/latent-craft/releases/monet-thumbs128-20260908a/shards/`) has 21,760 files, i.e. 10,880 shards
of `{shard:04d}.blob` + `{shard:04d}.offsets.u64`; 4-digit padding still yields `10879`, and the page's `fill()` pads
the same way. The first 16 bytes of `0000.offsets.u64` are identical on R2 and on disk. R2 answers HEAD and 206 range
requests with `cache-control: public, max-age=31536000, immutable` and `cf-cache-status` HIT/MISS. The page reads
16 bytes at `row * 8` of the offsets, then the blob range: the same two-request lookup as on the LAN. Largest shard
blob 39.7 MB, so all are under the CDN limit.

### Object plan for the two 104M bundles (`python3 deploy/hexmap/plan.py`, local files only)

| group | base: objects / GB | surgery: objects / GB |
| --- | --- | --- |
| atlas sheets, cells (`atlas/{32,96}/{bq}_{br}.webp`) | 19,736 / 1.968 | 20,218 / 2.007 |
| atlas sheets, continent previews (`atlas/{px}/L{1..4}/p*.webp`) | 3,394 / 0.854 | 3,506 / 0.875 |
| members (`members.idx`, `members.bin`) | 2 / 0.838 | 2 / 0.871 |
| per-picture info (`baked/info/`, info-1; the surgery bundle shares the base's files) | 370 / 4.592 | 379 / 2.088 |
| baked far pyramids | 568 / 0.022 | 580 / 0.030 |
| baked geometry, labels, startup | 26 / 0.072 | 26 / 0.075 |
| top files (manifest, cells, clusters, families, lod) | 17 / 0.050 | 17 / 0.053 |
| **bundle total** | **24,113 / 8.40** | **24,728 / 6.00** |

Arrival thumbnails (`world104/thumbs/`, one blob + offsets per collection): BL 2.23 GB, RxRx1 0.13, NCT-CRC 0.51,
RxRx3 1.47, Prelinger 0.09, Galaxy Zoo 2 0.21, NIH 0.16, Places365 7.37, Quick, Draw! 0.48 = **12.64 GB in 18
objects**. MONET thumbnails: already on R2, not counted.

**Total: 48,859 objects, 27.0 GB, about USD 0.41 per month** at USD 0.015/GB-month (the rate `deploy/r2.py` uses; the
free 10 GB is already used by latent-craft). Upload is about 49K Class A operations.

| subset | GB | USD per month |
| --- | --- | --- |
| base bundle alone (MONET only) | 8.4 | 0.13 |
| without Places365 | about 19.7 | 0.30 |

Without Places365, the surgery bundle must be rebuilt without it (`world.py` takes `W104_SEQ`), because its cells and
refs are in the bundle. Per-picture info is complete for both bundles as of 03:20 UTC: the base 4.59 GB (about 44 bytes
a picture, gzip), the surgery bundle 2.09 GB of its own (747 file entries, 369 shared with the base).

**Five objects are over 512 MB.** Cloudflare does not cache them, so a cold range request goes to R2. Each needs
re-sharding or an exact-path cache bypass:

| object | size | fix |
| --- | --- | --- |
| `members.bin` (base) | 0.83 GB | split by cell range, with a page change in `members.idx` addressing |
| `members.bin` (surgery) | 0.86 GB | same |
| `bl.blob` | 2.22 GB | re-write as a sharded store (≤ 16,384 rows a shard; `pipeline/generic` already writes stores this way) |
| `rxrx3.blob` | 1.47 GB | same |
| `places365.blob` | 7.36 GB | same |

**Cache rules:**
- Upload every object with `public, max-age=31536000, immutable` under a new release prefix (`hunt/hexmap-<date>/`).
- The existing `latent_hunt_static_assets` rule (all of `/hunt/`, respecting Cache-Control; `deploy/cloudflare_cache.py`) already covers that prefix, so no new rule is needed. The page would read `https://assets.latent.download/hunt/<release>/hexmap/<bundle>/`.
- Range requests on objects ≤ 512 MB are served from the cache after the first fetch.
- The `.gz` probes for small files return 404s, which carry none of our Cache-Control, so they reach R2 again on every cold edge. Either list the gzip copies in the manifest (a page change) or upload a `.gz` for every small file too.

### Licence review for public hosting, collection by collection

Read on 2026-11-29 from the sources' own pages (quotes are short). "Thumbnails OK?" means: does the stated text permit
redistributing 128 px thumbnails on a free public demo. This is a reading, not legal advice.

| collection | as stated by the source | thumbnails OK? | attribution | needs the owner |
| --- | --- | --- | --- | --- |
| MONET pool | dataset card <https://huggingface.co/datasets/jasperai/monet>: "License: Apache-2.0" for the compilation. Per-source rows: LAION, COYO, CommonCatalog CC-BY-4.0; CC12M "Google (Permissive)"; Megalith-10M "MIT (metadata)"; synthetic Apache-2.0. Its filters "are exclusion controls, not a representation of legal clearance" | **unclear**: the images belong to their web and Flickr owners, and the card puts upstream due diligence on the user | cite the MONET paper (arXiv 2605.21272) | yes. These thumbnails are already public on R2 (latent-craft's store answers without authentication), and the 3D release reads them, so the decision has in effect been taken once; confirm it holds for this demo, and add the card's takedown route to the credits |
| British Library book images | <https://huggingface.co/datasets/biglam/british-library-book-images>: tag `cc0-1.0`; "no known copyright restrictions" (Public Domain Mark). Flickr Commons <https://www.flickr.com/commons/usage/>: "no known copyright restrictions", "without … warranty" | yes, as stated | expected practice, not required: "British Library" | low. BL's own Flickr/Commons terms page not read (it returned only a script shell) |
| RxRx1 | <https://www.rxrx.ai/rxrx1>: "Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License" | **unclear**: a free demo is plausibly non-commercial, but ShareAlike may cover the thumbnails as adaptations | CC BY-NC-SA credit to Recursion | yes (NC + SA; what licence the demo's derived files carry) |
| RxRx3-core | <https://www.rxrx.ai/rxrx3>: its table says "CC-BY-NC-SA", its licence section says "Recursion's Non-Commercial End User License Agreement" (EULA not read). The Hugging Face card <https://huggingface.co/datasets/recursionpharma/rxrx3-core> shows no licence | **unclear** (conflicting statements; EULA unread) | cite Fay et al. 2023 | yes: read the EULA or ask Recursion |
| NCT-CRC-HE-100K | <https://zenodo.org/records/1214456>: "Creative Commons Attribution 4.0 International" | yes, with attribution | Kather, Halama, Marx (2018), DOI 10.5281/zenodo.1214456 | no licence issue. Patient-derived tissue: the ethics note says consent was obtained or waived ("fully anonymized") |
| Prelinger Archives | <https://www.panix.com/~footage/prelarch.html> (linked from archive.org's rights field): "DO NOT ASSUME that all Prelinger Archives films are in the public domain … Some are. Many are not." Many items carry a CC Public Domain Dedication | **unclear**: our 23,125 frames come from 1,864 films and their per-item licences were not checked. `studies/map2d/README.md` and `info104.py` say "public domain", which is wrong as a blanket statement | Prelinger Archives / Internet Archive | yes: keep only films with a CC PD dedication (check each item's `licenseurl`) or drop the collection |
| Galaxy Zoo 2 | <https://huggingface.co/datasets/mwalmsley/gz2>: "cc-by-nc-sa-4.0". <https://data.galaxyzoo.org/>: no licence, "please cite". SDSS image use <https://www.sdss.org/collaboration/image-use-policy/>: "may be … used for any purpose, provided that you maintain the image credits"; "Creative Commons Attribution license (CC-BY)" | **unclear**: the packaging says NC-SA, the image source says CC BY | Willett et al. 2013; "Sloan Digital Sky Survey" | yes: which terms govern the cutouts we used |
| NIH ChestX-ray14 | primary pages not readable (Box returned a script shell, nih.gov returned 403). A mirror card <https://huggingface.co/datasets/alkzar90/NIH-Chest-X-ray-dataset> quotes NIH: "There are no restrictions on the use of the NIH chest x-ray images"; it asks users to link the download site, cite Wang et al. (CVPR 2017) and "acknowledge that the NIH Clinical Center is the data provider" | **unclear**: probably yes, but NIH's own text was not read | as quoted | yes: read NIH's README on Box before publishing; medical images of patients, even de-identified |
| Places365-Standard | <http://places2.csail.mit.edu/download-private.html>, terms of use: "You will use the data only for non-commercial research and educational purposes. You will NOT distribute the above images." <http://places.csail.mit.edu/>: "The copyright of all the images belongs to the image owners" | **no**, as written: hosting thumbnails publicly is distributing them | Zhou et al., MIT CSAIL | yes: leave Places365 out of the public release (rebuild the surgery bundle without it) or get permission from MIT CSAIL |
| Quick, Draw! | <https://github.com/googlecreativelab/quickdraw-dataset>: "made available by Google, Inc. under the Creative Commons Attribution 4.0 International license" | yes, with attribution | Google Creative Lab, Quick, Draw! (CC BY 4.0) | no (the README warns some drawings "may still contain inappropriate content") |

Of the ten collections, only three have a clear yes: the British Library, NCT-CRC-HE and Quick, Draw!. Places365 is a
no as written. The other six are unclear: MONET, RxRx1, RxRx3, Prelinger, Galaxy Zoo 2 and NIH. The demo's own credits
(`info104.py FIELDS`) say "public domain" for Prelinger. For Places365 they say "non-commercial research and
education", which leaves out its no-distribution term. Correct both before publishing.

### Checklist to go live (in order; every step needs the owner's go-ahead)

1. **Owner:** decide the collections (table above). Places365 is out unless MIT CSAIL agrees. Decide RxRx1/RxRx3/Galaxy Zoo 2 (NC-SA or EULA), Prelinger (per-film check) and NIH (primary terms). Choose a licence for `latent-basemap`.
2. If anything is dropped, rebuild `monet104-leaf-surgery` without it (`W104_SEQ=…`), then `bake.py`, `info104.py`. This is local work.
3. Re-shard the three arrival blobs over 512 MB as sharded stores, and split or bypass the two `members.bin`. These are local work, with a page change for `members`.
4. The viewer agent applies `deploy/hexmap/viewer-config.patch`, extends the resolver to `baked.info.files`, and commits. Local.
5. `python3 deploy/hexmap/plan.py` again for the final numbers. Local.
6. **Owner:** upload to R2 under `hunt/hexmap-<date>/` with immutable Cache-Control (`deploy/r2.py upload` extended to the hexmap bundles and `world104/thumbs`). Network, cost.
7. **Owner:** confirm the Cloudflare rule covers the new prefix (`deploy/cloudflare_cache.py` shows it; `--apply` only if it does not). Cloudflare change.
8. `deploy/hexmap/build-pages.sh`, then the browser check against R2 (`deploy/check-site.mjs --live` adapted, or `proto/hexmap/shots.mjs`). Reads public URLs only.
9. **Owner:** publish the page beside the 3D one (`deploy/publish-pages.sh --push`, `gh-pages`). Push.
10. **Owner:** merge `map2d-20261128` into `master` (drop the tracked `.pyc` first) and push. Make `enjalot/latent-space` public. Push, visibility change.

## What I did not verify

- Any upload, the Cloudflare rules from the API, or a page served from GitHub Pages.
- The patched page with R2 bundle data: only R2 MONET thumbnails were read; the bundle files came from the LAN.
- A real phone or a GPU. Screenshots are headless SwiftShader.
- A machine other than gsv: the "stranger" environment was fresh, but the fonts, paths and the BL release were gsv's.
- The 2D far-novel island path, and any surgery bundle through `pipeline/generic`.
- Anything above 1.08M rows through `pipeline/generic`.
- The BL terms page, the RxRx3 EULA, NIH's own terms, Prelinger per-film licences, and MONET's full card text (read in part through a summary).
