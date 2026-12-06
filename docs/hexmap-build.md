# Build a hexagon map from your own embeddings

`pipeline/hexmap` (`python -m hexmap`) turns a collection of embedding vectors plus a way to get a thumbnail for each
row into a baked hexagon-map bundle that `visualizer/hexmap/` opens. The map itself (centroid levels, positions,
local surgery for additions) comes from the basemap recipe; `hexmap` cuts clusters and families, lays out one hexagon
per finest centroid, writes thumbnails, names, per-picture records, bakes geometry and labels, and verifies the result.
Format: `docs/hexmap-format.md`.

## Install

```bash
git clone <latent-basemap>          # the recipe, a checkout with `--dim 2` (branch recipe-2d-20261129 until merged)
git clone <latent-space>            # this repository
python -m venv env && env/bin/pip install -e latent-space/pipeline
# CPU-only torch is enough below ~2M rows:  env/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
```

Dependencies are declared in `pipeline/pyproject.toml`: numpy, scipy, scikit-learn, threadpoolctl, pillow,
contourpy, pandas, pyarrow, torch, umap-learn 0.5.12, pynndescent 0.6.0 and numba 0.65.1 (the recipe's pins and the numba of the environment it was checked in: a seeded UMAP top
repeats only with the same versions; with other versions give saved positions as `top`), faiss-cpu >= 1.16.
**faiss-cpu 1.16.0 from PyPI ships `faiss.contrib.e_means`**: tested 2026-11-29 in a clean `uv venv` (faiss-cpu,
numpy, torch CPU, scipy, scikit-learn only), where the recipe's `levels` step fitted 64 and 512 centroids, and in the
British Library build (2,048 + 16,384 centroids over 1.08M rows). The label fonts (DejaVu) are bundled.

## One config file

Everything about a map is in one TOML file; nothing in the code knows a path, a dataset or a machine. Relative paths are
read from the config file's folder; `${VAR}` is taken from the environment. Examples: `configs/bl1m.toml` (one
collection, built from scratch), `configs/monet104.toml` (103.6M rows from an existing build, eight additions).

```toml
[map]
name = "my-map"                  # bundle folder name
title = "My images"
out = "/srv/hexmap"              # bundles (and shared thumbnail stores) go here; serve this folder
work = "/scratch/my-map"         # working files
threads = 12
device = "cpu"                   # or "cuda"

[recipe]
basemap = "../latent-basemap"    # the recipe checkout
mode = "build"                   # or "from_levels" (existing centroid levels + row assignments)
center = true                    # mean-centre first: for cone-shaped encoders (SigLIP, CLIP)
top = "umap"                     # or a (k, 2) .npy of positions for the coarsest level

[layout]
cells_per_cluster = 110          # or clusters = N; families = N (default sqrt(clusters))

[naming]
order = ["carry", "labels", "api", "placeholder"]   # first source that answers wins; see below

[[collections]]
key = "main"
name = "My images"
role = "base"                    # one base; more collections with role = "addition" are added by `--target update`
licence = "CC BY 4.0"
licence_status = "clear"
credit = "Who made it"
send_to_api = false              # may its pictures be sent to a naming API?
fields = [{key = "t", label = "title", link = false}]
vectors = {kind = "npy", files = ["emb.npy"]}
thumbs = {kind = "files", files = "paths.txt"}     # copied as they are when WebP/JPEG
meta = {kind = "table", path = "meta.parquet", columns = {t = "title"}, label = "t"}
```

Adapters (`pipeline/hexmap/adapters.py` lists every option):
- vectors `npy` (files, optional row subset), `gather` (segments of other arrays by index; a segment may be built once
  by a frozen PCA), `py` (your class);
- thumbnails `files` (one path per line), `blob` (one blob + u64 offsets), `subset-shards`, `store` (an existing
  sharded store, used as it is), `hexstore` (a store this pipeline wrote, used in place; `rows` maps this map's rows
  when another map wrote it in another order), `py`;
- `encode`: **`"copy"` is the default**: thumbnails are stored byte for byte as the source has them, and the store's
  `px` is the source's (given as `px`, or measured). WebP and JPEG sources are never resized or re-compressed unless
  the collection asks for it with `encode = "webp"` (and `px`, the longest side). Only `files` sources in another
  format (PNG, TIFF, ...) are re-encoded by default. Before 2026-11-29 the British Library store was written with an
  explicit `encode = "webp"` at the 128 px default: 256 px originals of about 7 KB became 128 px copies of about 2 KB
  and looked blurry beside MONET; a re-encode now has to be asked for. `store_dir` writes a store into a folder of
  its own (one store can serve several maps), and `shard_rows` / `shard_mib` can be set per collection (shards stay
  under 256 MiB)
  `same_layout_as` keeps an earlier store's shard boundaries, so a map's refs stay valid when a store is replaced
  (how the RxRx1, NCT-CRC and RxRx3 stores of `monet104-plus8` went from 128 to 256 px without rebuilding the bundle);
- `[atlas] sizes` (default `[32, 96]`): cell sheet sizes in px; add `192` for maps whose hexagons get large.
- records `table` (parquet/csv columns), `records` (JSON record buffer with offsets, optionally keyed by thumbnail).

## Steps

```bash
python -m hexmap all --config my-map.toml                    # prep? no: map, layout, stores, names, bundle, bake, info, verify
python -m hexmap score --config my-map.toml                  # optional: wider score per collection (exact truth)
python -m hexmap all --config my-map.toml --target update    # add the role = "addition" collections, in config order
```

| step | does |
| --- | --- |
| prep | builds `gather` segments that have a `build` block; copies `py` vectors for the recipe |
| map | base: the recipe (center, levels, top, chain, rows; or init from existing levels), one scale factor, rooms. update: `basemap.recipe update` once per addition (docked, island, or joined to existing centroids, as the recipe decides) |
| layout | base: clusters (mass-weighted k-means over finest centroids), families, the leaf layout, water between territories. update: new clusters (the recipe's balanced rooms), families (islands: one per collection; docked: the nearest base family), patches moved to the nearest free water |
| stores | thumbnail stores, sharded (<= 16,384 rows, <= 64 MiB a shard) |
| names | `carry` (an earlier bundle's names by membership), `labels` (new clusters: the collection's two most common labels), `api` (a vision model on a contact sheet; only `send_to_api` collections; stops at `cap_usd`; ledger), `ollama` (a local text model from labels), `placeholder` |
| bundle | `hexmap-2` files, members in 128 MiB shards |
| bake | baked geometry, far pyramids, labels |
| info | per-picture records (`info-1`); an update shares its base's files |
| verify | baked-file checks (labels never overlap; cluster names only over their land), territories, file sizes, record read-back; update: base cells unchanged, no new cell touching a base cell |

Each step skips what is done; delete a step's output (or pass `--force` for the bundle) to redo it. Long runs:
`systemd-run --user --unit=<name> -p MemoryMax=48G ...`. A GPU lease hook (`[gpu] lease = "module:Class"`) is called
around GPU steps; it is off by default.

## Walk-through: the British Library (1,080,814 SigLIP 2 vectors)

`configs/bl1m.toml`. The vectors are a cone (mean-of-unit-vectors norm 0.777), so `center = true`. Thumbnails come
from the release's 256 px WebP subset shards, copied as they are into a store shared with the MONET map
(`stores/shared/bl-256`, 7.6 GB; this map reads it through a row index, see the config); cell sheets at 32, 96 and 192 px.
(The timing below is from the first build, which re-encoded them to 128 px.) Measured on gsv (CPU only, 12 processes):
24.6 minutes while other jobs held most of the CPU (8 minutes on an idle machine with the earlier trial driver);
2,048 + 16,384 centroids, 16,384 cells, 149 clusters, 12 families; thumbnails 2.1 GB in shards of at most 64 MiB;
verify clean. Open it at `<page>#bundle=bl1m`.

```bash
python -m hexmap all --config configs/bl1m.toml
```

## Text maps (no pictures)

`[map] kind = "text"` builds a map of titled rows: hexagons coloured by rows per cell, names at four depths
(families, clusters, districts, cells) and the titles of a cell on demand. `python -m hexmap all` then runs
`map, layout, celltext, names, bundle, bake, info, verify` (no `stores`). Example: `configs/openalex125m_gsv.toml`
(125.1M OpenAlex works from an existing 2D placement). Code: `pipeline/hexmap/text.py`; format: `docs/hexmap-format.md`,
"Text maps".

```toml
[map]
kind = "text"

[text]
# optional: district names carried from an earlier naming of the same rows ({groups: [{id, name}]} + a group id per row)
district_names = {names = "names.json", rows = "rows.group.i32.npy", min_share = 0.5}
api_families = [3, 17]           # `cellnames`: which cells a text model labels (also api_clusters = [...], api_cells = N fullest)
api_min_rows = 3

[naming]
subject = "scholarly works"      # how the prompts describe the rows
order = ["file", "api", "districts"]

[naming.api]
enabled = true
model = "anthropic/claude-haiku-5.5"
cap_usd = 5.0                    # every call is in the ledger; spending stops at the cap

[[collections]]                  # one collection
text = {titles = "titles.bin", offsets = "titles.off"}     # utf-8 titles + u64 offsets (rows + 1), in row order
meta = {kind = "records", rec = "rows.rec", off = "rows.off"}   # the list a cell opens: one JSON record per row
```

| step | does |
| --- | --- |
| celltext | one phrase per cell from terms its titles share (no model: words and adjacent pairs, weighted by rarity across all titles; a cell with nothing shared shows its first title, cut); districts = each cell's node of the coarsest centroid level, named by `district_names` or their cells' commonest term |
| names | clusters: a text model reads the district names inside and 14 random titles, then one pass per family makes sibling names distinct; families from their clusters' names |
| cellnames | optional, after `celltext`: a text model labels the chosen cells (24 per call, 8 titles each); re-run `bake-text` to put them in a built bundle |
| bake | as a picture map, then `baked/districts.json`, `baked/celltext.gzm`, `baked/text.json` |

## Design additions (`design-1`): coast field, sets, picker thumbnails

For the 2D map's new design, after a bundle is baked (and its facets written), from the bundle's own files only:

```bash
cd pipeline
python -m hexmap.design all    <bundle dir> [--workers 12]   # coast + sets + thumb; or one step: coast | sets | thumb
python -m hexmap.design verify <bundle dir> --shots <dir>    # checks (printed as JSON) and a verification sheet <dir>/<bundle>.png
python -m hexmap.design clean  <bundle dir>                  # remove baked/design/ and manifest.design
```

Everything goes to `<bundle>/baked/design/` plus the top-level manifest key `design` (manifest.json and its `.gz` are
re-read just before and replaced atomically; nothing else changes, so a page that does not know the key is unaffected).
Re-run after a re-bake. Code: `pipeline/hexmap/design.py` (CLI, shared parts, thumbnails), `design_coast.py`,
`design_sets.py`, `design_verify.py`; format: `docs/hexmap-format.md`, "Design additions".

| step | does |
| --- | --- |
| coast | signed distance to the coast (map units, water clamped at 32, land at -4) as a tile pyramid on the far frame, one level deeper than the far pyramid (texel 0.25 map units; `--texel 0.15` for 0.125): exact EDT per tile with a 32-unit border, refined to the true hexagon outline; coarser levels by 2 x 2 means |
| sets | the collections (maps with more than one) and every facet, regrouped to at most 12 groups; per-block cell counts, a far pyramid per set (dominant group, purity, count, land), adjacency of groups for the palette |
| thumb | `thumb-dark.webp`, `thumb-light.webp`: the whole map, land only, 320 px wide, tuned colour per cell (pictures) or the mode's density ramp (text, audio) |

Long runs: `systemd-run --user --unit=design-bake-<name> -p MemoryMax=32G ...` (a 1M-cell bundle peaks near 4 GB with
12 workers). Test: `python -m pytest -q pipeline/tests/test_hexmap_design.py` (a copy of the synthetic bundle, under a
minute).

## Sizes

| rows | levels + rows search | where |
| --- | --- | --- |
| 1M | about 3 min on CPU | measured (BL) |
| 100M | 2^15/2^18/2^20 levels: 652 + 819 + 3,080 s; search 2.3 GPU-hours | the MONET 104M build on an RTX 5090 |

At 100M use `--device cuda` (`[map] device`) for levels, rows and the score; `from_levels` reuses an existing build.

## Test

```bash
BASEMAP_ROOT=<latent-basemap checkout> python -m pytest -q pipeline/tests/test_hexmap_synthetic.py
```

Builds a 24,000-row synthetic map, adds a docked batch (part of it joining existing cells) and an island batch, bakes,
writes records, verifies; about two minutes on four CPU threads.
