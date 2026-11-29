# pipeline/generic: your own hexagon map from your own embeddings

`build_map.py` goes from "a `.npy` of vectors plus a way to get a thumbnail per row" to a baked `hexmap-1` bundle that
`proto/hexmap/` opens with `#bundle=<name>`. It calls the public recipe (`python -m basemap.recipe`, a
`latent-basemap` checkout) and the existing hexmap code in this repository, and changes neither.

```bash
python -m venv env && env/bin/pip install numpy scipy scikit-learn threadpoolctl torch umap-learn pillow pandas pyarrow faiss-cpu contourpy
# (torch: the CPU wheel is enough: --index-url https://download.pytorch.org/whl/cpu)
env/bin/python pipeline/generic/build_map.py \
  --vectors my-embeddings.f16.npy --thumbs files:my-image-paths.txt \
  --out /srv/hexmap/my-map --work /scratch/my-map --basemap ../latent-basemap \
  --center --collection-name "My images" --licence "CC BY 4.0" \
  --meta my-meta.parquet --meta-cols title,date --names words --name-col title
```

Serve the folder that holds `my-map/` at the page's data root (`/hunt-lab/data/hexmap/` today; `config.js` after
`deploy/hexmap/viewer-config.patch`), with HTTP range requests. `--url-root` must be the URL path of that folder,
because thumbnail URLs in the manifest are absolute today.

## Inputs

- **Vectors:** one or more `.npy` (float16/32), rows in the order of your items. Any norm (rows are normalised).
  `--center` mean-centres and renormalises first; use it when the log line "mean-of-unit-vectors norm" is above ~0.3
  (SigLIP / CLIP image embeddings are cones: the British Library SigLIP 2 set is 0.777, 0.018 after centring).
- **Thumbnails** (`adapters.py`): `files:<list.txt>` (one image path per line), `blob:<blob>,<offsets.u64>`,
  `py:<file.py>:<Class>` (any object with `__len__` and `get(i) -> bytes`), or `bl-release:<dir>` (the gsv BL release,
  as an example of a custom store). Images are re-encoded to WebP, longest side `--thumb-px` (128), in shards of
  `--thumb-shard-rows` (10,000) rows, so no object passes Cloudflare's 512 MB cache limit.
- **Metadata** (optional): a parquet/csv with one row per vector row. `--meta-cols` become the picture panel's fields
  (`--meta-labels "col=Label;..."`); `--name-col` feeds the names.

## Steps and what they do

`prep, recipe, score, layout, thumbs, names, bundle, bake, info` (`--steps` picks; each skips itself when done).

| step | does | from |
| --- | --- | --- |
| prep | unit rows as float16, optional sample (`--sample N`), optional centring (mean saved as `center-mean.npy`) | here |
| recipe | `levels` (spherical e-means; sizes from `--rows-per-cell`, default 64 rows per finest centroid, top = finest / 8), a 2D UMAP of the top level (cosine, 15 neighbours, min_dist 0.1, seed 0) given as `top --positions` with z = 0, `chain`, `rows`, one scale so the median ~10,000-row room has radius 0.2306 (the unit the frozen update settings use), `rooms --flat` | recipe CLI; UMAP here |
| score | recipe `score` on `--queries` rows (truth = each query's top 0.1%) | recipe CLI |
| layout | clusters = mass-weighted k-means over the finest centroids (`--cells-per-cluster`, 110), families = k-means over cluster centres (`--families`, default sqrt(clusters)); `leaf` layout: one hexagon per finest centroid with rows, compact patch per cluster (`build_leaf.patch`), grid scale from a 5-step ladder (least median site move), patches spaced with water (`place.space`) | pipeline/hexmap |
| thumbs | sharded WebP store in `<out>/thumbs/<key>/` | here |
| names | `placeholder` (Region N / Family N), `words` (most distinctive words of `--name-col` per cluster, counted over distinct texts), `ollama` (local model writes cluster names from those words + 20 sample texts, families from cluster names with `pipeline/hexmap/names.py`'s prompt; CPU, `num_gpu 0`) | here + names.py |
| bundle | `hexmap-1` files (`pipeline/world104/hexout.py write_bundle`, given a two-name stand-in for `w104`) + `manifest.names_note` | hexout.py, build.py |
| bake | `pipeline/hexmap/bake.py <out>` (baked-4) | bake.py |
| info | per-picture fields for the picture panel, format `info-1` (`baked/info/cells.bin` + `f<i>.gzm`, `manifest.baked.info`); runs after bake | here |

## Measured (gsv, CPU only, 12 processes, 2026-11-29)

British Library SigLIP 2 (1152-d), `--center`, names `words`:

| rows | levels | finest cells | clusters / families | wall | peak RSS | bundle + baked |
| --- | --- | --- | --- | --- | --- | --- |
| 200,000 sample | 512, 4,096 | 4,096 | 37 / 6 | about 2 min | – | 0.44 GB (thumbnails 0.41) |
| 1,080,814 | 2,048, 16,384 | 16,382 | 149 / 12 | 8 min 18 s | 6.2 GB | 2.3 GB (thumbnails 2.2 in 109 shards) |

Per-step seconds at 1.08M: levels 158, UMAP 9, rows 105 (search 65, placement 39), score 18, layout 2, thumbnails 143,
bundle 8, bake 4, info 11. `--names ollama` (qwen2.5 7b on the CPU, 149 clusters + 12 families) took 839 s and gave 126
distinct names of 149 ("Fortified Cities", "East Asia Exploration", eight regions called "Travel And Exploration", six "British Library Fiction"). Recipe scores (1,024 queries, truth 1,080 rows): wide 15 / 100 / 400 = 74.6 / 58.6 / 35.5,
B15 12.8. These are not comparable with the 104M MONET numbers (a 0.1% truth set is 1,080 rows here).

## Not done here

- Surgery bundles. `python -m basemap.recipe update` runs on these 2D maps (checked: interior docking keeps z = 0 and
  base rows bitwise unmoved), but the recipe's far-novel island placement is 3D only, and the hexmap surgery writer is
  `pipeline/world104/world.py` (MONET-specific). See `studies/map2d/RELEASE.md`.
- Picture-based names (a vision model on contact sheets, as `pipeline/hexmap/rename104.py` did with a paid API).
- 100M rows: tested to 1.08M. `levels` and `rows` need `--device cuda` at that size, and the `prep` copy, `words`
  names and `info` steps are single-process Python loops (see RELEASE.md).
