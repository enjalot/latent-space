# deploy: public static site + R2 data

Live (2026-12-06, `gh-pages` 28a379c, built from `main` 0331303): https://enjalot.github.io/latent-space/ (3D map,
unchanged: MONET 104M by default, British Library by `#world=world-v3-voronoi`, release `20261130a`) and
https://enjalot.github.io/latent-space/hexmap/ (hexagon maps). The map chooser lists MONET + 8 collections (with its
MONET 103.6M toggle), British Library 1.08M, TreeOfLife 233M, LAION-Audio-XL 365M and ReLAION-Natural 514M (TreeOfLife
and Re-LAION listed since the owner accepted their thumbnails on 2026-12-06). Hidden from the chooser (`hidden: true` in
`build-pages.sh`) but live by their links:

| map | direct link | release |
| --- | --- | --- |
| FineWeb 1.01B / + OpenAlex 1.14B / + FineWeb 2.17B | https://enjalot.github.io/latent-space/hexmap/#map=fineweb (2.17B), `#map=fineweb&bundle=fineweb1b`, `#map=fineweb&bundle=fineweb1b-plus-openalex` | `hexmap-20261206c` |
| OpenAlex 125.1M | https://enjalot.github.io/latent-space/hexmap/#map=openalex | `hexmap-20261206b` |

MONET and British Library read `hexmap-20261206a`; TreeOfLife, LAION-Audio-XL and Re-LAION read `hexmap-20261206d`.
The site is public; the repository is public.

> **Moved by the restructure (2026-11-29), for this folder:** the explanation pages (`story*`, `shapes`, `breach`,
> `gallery.css`, `story.css`, `membrane.js`, `surgery-view/`) left `visualizer/world3d/` for `experiments/explainers/`
> (never part of the site; `PAGES=story.html` no longer works), the viewer's harnesses went to `visualizer/world3d/tools/`
> (`build-pages.sh` excludes `tools`), `visualizer/text` is `experiments/text3d`, and every headless check finds
> Playwright through `tools/playwright.cjs` (`PLAYWRIGHT=<folder with node_modules/playwright-core>`; on gsv
> `python3 pipeline/settings.py world3d get playwright`). `check-site.mjs` now judges what is drawn by reading the WebGL frame
> back; screenshots are best effort (`notes`), because software GL needs minutes per screenshot on the 104M world.

The 3D page is a static page (no build step) that reads a lot of data by HTTP range. Publicly, the page goes on
GitHub Pages and the data on Cloudflare R2 (bucket `latent-craft`, `https://assets.latent.download/`, shared with
latent-craft, whose `docs/r2-operations.md` covers the bucket, tokens and cache rules).

| step | command | touches |
| --- | --- | --- |
| 1. what will be sent, what it costs | `uv run --with boto3 deploy/r2.py plan [--worlds …]` | nothing |
| 2. send the data | `uv run --with boto3 deploy/r2.py upload --publish` | R2 (resumable, never overwrites) |
| 3. check the bucket from outside | `uv run --with boto3 deploy/r2.py check` | reads public URLs |
| 4. build the site | `RELEASE=20261130a deploy/build-pages.sh` | `gsv:/data2/hunt-lab/pages-dist` |
| 5. check the site in a browser | `node deploy/check-site.mjs --live` (without `--live`: R2 answered from the LAN copy) | nothing |
| 6. publish the site | `deploy/publish-pages.sh --push` | `gh-pages` branch |

The hexagon map (`visualizer/hexmap/`, bundles `monet104-base` and `monet104-plus8`, `docs/hexmap-format.md`):

| step | command | touches |
| --- | --- | --- |
| plan | `uv run --with boto3 deploy/hexmap/r2.py plan monet104-base monet104-plus8 --data-root /data2/hunt-lab/hexmap --release hexmap-20261129a` | nothing |
| upload | same with `upload --publish` (resumable, never overwrites, immutable Cache-Control, `.gz`/`.gzm` stored as bytes) | R2 `hunt/hexmap-20261129a/` |
| verify | same with `verify`: GETs and range requests from outside on every file kind and every store, bytes compared with the local files | reads public URLs |
| build | `deploy/build-pages.sh` puts it at `/hexmap/` with a public `config.js` (`HEX_RELEASE`), and a link each way | `pages-dist` |
| check | `EXPECT_LISTED=monet104,bl1m,audioxl node deploy/check-hexmap.mjs` (build folder `DIST`, live R2) or `--site` (the live site): every zoom rung, open water at 4 zooms, a book, a picture's information, the toggle, every map of the chooser; then every map and toggle bundle by its link in dark and light (names, credits, the chooser's list, atlas sheets, a book's pictures, Colour by on bl1m, Light the additions on MONET and FineWeb 2.17B, a clip on the audio map), MONET thumbnails through the rewrite; fails on any 4xx/5xx except analytics | nothing |

Releases of 2026-12-06 (the v2 page and the design data: `baked/design/` and `manifest.design` in every bundle; objects
under a release are immutable and manifests changed, so every map got a new prefix). Made with `deploy/hexmap/r2.py`
under `systemd-run --user`, verified from outside with `r2.py verify` (design kinds coast, far-dark/light, sets and
the picker thumbnails sampled per bundle, stores by range):

| release | bundles | objects | GB | copied (from) | uploaded | verify |
| --- | --- | --- | --- | --- | --- | --- |
| `hexmap-20261206a` | monet104-base, monet104-plus8, bl1m + their stores | 56,043 | 26.22 | 54,617, 26.04 GB (`hexmap-20261130a`), 1,704 s | 1,426, 0.18 GB (design files, manifests) | 190/190 |
| `hexmap-20261206b` | openalex125m | 854 | 9.77 | 455, 9.70 GB (`hexmap-20261130b`) | 399, 0.06 GB | 41/41 |
| `hexmap-20261206c` | fineweb1b, fineweb1b-plus-openalex, fineweb2b-plus-openalex (each whole: the uploader shares no objects between bundles) | 7,977 | 57.46 | none | 7,977, 57.46 GB, 593 s | 120/120 |
| `hexmap-20261206d` | treeoflife233m, audioxl365m, relaion514m + their stores | 105,799 | 277.72 | 102,951, 275.96 GB (`hexmap-20261204a`, staged, never published), 3,850 s | 2,848, 1.76 GB | 153/153 |

Total 170,673 objects, 371.17 GB, USD 5.57 a month; 158,023 objects (311.70 GB) copied inside the bucket and
12,650 (59.46 GB) uploaded. Against the staged `hexmap-20261204a`, `d` changed 31 objects (audio: 24 `baked/opus`
tiles, the waveforms, both manifest files; TreeOfLife and Re-LAION: both manifest files each), added 2,817 design
files and dropped none. No file is over 256 MiB, and the bundle folders hold only files of the format.
`check-hexmap.mjs` (now every map and toggle bundle by its link, in dark and light) passed 125/125 against the build
and against the live site, with 0 failed requests.

Deleted 2026-12-06 with the owner's word ("delete superseded data"), after the live check passed and the live config
files were confirmed to name none of them (`r2.py delete --expect N`: count checked, deleted, listed empty):
`hunt/hexmap-20261130a/` (54,623 objects, 26.04 GB), `hunt/hexmap-20261130b/` (457, 9.70 GB), `hunt/hexmap-20261204a/`
(102,982, 277.32 GB), `hunt/hexmap-20261129g/` (49,536, 26.05 GB) and the 3D `hunt/20261127a/` (31,896, 30.28 GB).

On R2 under `hunt/` afterwards (all read by the live site):

| prefix | reads it | objects | GB | USD / month |
| --- | --- | --- | --- | --- |
| `hunt/20261130a/` | 3D site | 32,297 | 30.29 | 0.45 |
| `hunt/hexmap-20261206a/` | MONET, British Library | 56,043 | 26.22 | 0.39 |
| `hunt/hexmap-20261206b/` | OpenAlex (hidden) | 854 | 9.77 | 0.15 |
| `hunt/hexmap-20261206c/` | FineWeb (hidden) | 7,977 | 57.46 | 0.86 |
| `hunt/hexmap-20261206d/` | TreeOfLife, LAION-Audio-XL, Re-LAION | 105,799 | 277.72 | 4.17 |
| total | | 202,970 | 401.46 | 6.02 |

The MONET 128 px thumbnail store under `monet/` (latent-craft's) is outside `hunt/` and was not touched.

Release `hunt/hexmap-20261130a/hexmap/` + `hunt/20261130a/` (published 2026-11-30, `gh-pages` f1106df; hexmap part superseded 2026-12-06):
Recipe v2 (`DREAMS-openTSNE`) partial rebuilds of `bl1m` (2D + `world-v3-voronoi` 3D) and `monet104`
(`monet104-base` + `monet104-plus8` 2D + `world-monet-104m-voronoi-flat` 3D `1,821` rooms). Hexmap release:
`54,623` objects, `26.04 GB` (`$0.39/mo`, `484` store shards copied server-side from `hexmap-20261129g`).
3D release: `32,297` objects, `30.29 GB` (`$0.45/mo`). Superseded `hexmap-20261129g` and `20261127a` remain
live until Phase 7 cutover and explicit owner deletion confirmation.

Release `hunt/hexmap-20261129g/hexmap/` (current, published 2026-11-29, `gh-pages` 72277ad): as f, with RxRx1,
NCT-CRC and RxRx3 at 256 px (`stores/monet104-base/<key>-256/`, copied from their sources; their 128 px stores are no
longer listed), 49,536 objects, 26.05 GB (USD 0.39 a month); 49,269 copied from f, 267 uploaded (4.72 GB). It is the only hexmap release on R2:
`hexmap-20261129d` (49,478 objects), `e` (49,480) and `f` (49,536) were deleted after g's live check passed, with the
owner's word (`r2.py delete --expect N`), as were `a`, `b` and `c` earlier. The notes below on f are history.

Release `hunt/hexmap-20261129f/hexmap/` (current, published 2026-11-29, `gh-pages` 559a32d): `monet104-base`,
`monet104-plus8`, `bl1m` (baked-8: the year facet) and their stores, 49,536 objects, 23.46 GB (USD 0.35 a month). The
British Library thumbnails are the release's 256 px WebP files, copied without re-encoding into one store shared by both
maps (`stores/shared/bl-256/`, 109 shards, 7.6 GB, largest 85 MiB); the old 128 px copies (`stores/bl1m/bl`,
`stores/monet104-base/bl`) are no longer listed by any manifest and are not in f. Made with `r2.py release ...
--from-release hexmap-20261129e`: 47,806 objects copied inside the bucket, 1,730 uploaded (7.85 GB: the store, the
rebuilt British Library cell sheets, `bl1m` 192 px sheets, members, cells, facet files, manifests).
`hexmap-20261129e` (49,480 objects: d plus the year facet files) was superseded before publishing; Since f is live, nothing
reads `hexmap-20261129d` or `hexmap-20261129e` (kept until the owner says to delete them). Deleted earlier with the owner's word (`r2.py delete --expect N`): `a`, `b`, `c`. Keys mirror `/hunt-lab/data/hexmap/`; MONET thumbnails come from the store already in the
bucket through the page's `rewrite`; the existing `latent_hunt_static_assets` cache rule covers `/hunt/`.
Build from committed state only: e.g.
`git worktree add --detach /data2/hunt-lab/pages-src HEAD`, then run the scripts there.

`export UV_CACHE_DIR=/data/cache/uv` first. Run long uploads under `systemd-run --user`.

- **Where the page looks:** `visualizer/world3d/config.js` (`DATA`, `MONET_THUMBS`, `SEARCH`). The LAN values are in the
  repo; `build-pages.sh` writes the public ones into the build. Search needs the SigLIP 2 service on gsv, so the public
  build hides it.
- **Keys:** `hunt/<release>/` mirrors `/hunt-lab/data/` (`cluster/<world>/…`, `cluster/proto-aux/…`). MONET thumbnails are the
  128 px store already in the bucket (`monet/thumbs/full-128-20260908a/shards/`); a MONET world sends `refs128/`
  (`deploy/refs128.py <world>`) instead of `refs/`. Objects are immutable (`max-age=31536000, immutable`): a rebuilt world
  means a new release name, and the old prefix can be deleted when no published site reads it.
- **Cloudflare cache rule:** `deploy/cloudflare_cache.py` shows the zone's cache rules and (`--apply`) adds
  `latent_hunt_static_assets`, which caches everything under `/hunt/` and respects the objects' Cache-Control. Added
  2026-11-27, next to latent-craft's `/monet/` rule.
- **Objects over 512 MB** (only the local-surgery world's own thumbnail blobs) need an exact-path cache bypass or
  re-sharding before that world is published; `r2.py plan` lists them.
