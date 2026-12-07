# Releasing the 2D hexagon map: can strangers build their own, what to open-source, how to host it

Written 2026-11-29 by the `release` agent, from branch `map2d-20261128` at 6e717c3. Nothing was uploaded, pushed or
published. Data from the trial runs: `gsv:/data2/hunt-lab/hexmap/release-prep/` (logs, work folders, screenshots,
`plan-104m.json`). Bundles: `generic-bl200k`, `generic-bl1m` under `gsv:/data2/hunt-lab/hexmap/` →
`http://gsv.local:8800/hunt-lab/hexmap/#bundle=generic-bl1m`.

## Releases `hexmap-20261207a`-`d` (2026-12-07, published, current): OpenAlex Live, dark by default, presence masks

The owner approved OpenAlex Live and the other agents' edits ("make OpenAlex available publicly"), then asked for dark as
the default on every map, British Library first in the chooser (MONET stays the map opened without a link), and, to get
OpenAlex out at once, TreeOfLife, LAION-Audio-XL and Re-LAION hidden until they are announced. `gh-pages` c55e5fd is built
from `main` 984e9e9 (1fc0511 dark default, b32ffd2 / b14d84c / ae38a4a the releases and picker, 9efcc44 another agent's
Year-legend fix, 5a2720d the set outlines' loading state, 984e9e9 the checks).

| map | before (2026-12-06, 28a379c) | after (2026-12-07, c55e5fd) |
| --- | --- | --- |
| British Library 1.08M | listed, `hexmap-20261206a` | listed first, `hexmap-20261207a` |
| MONET + 8 collections (default map) | listed, `hexmap-20261206a` | listed, `hexmap-20261207a` |
| OpenAlex | hidden, OpenAlex 125.1M (`openalex125m`), `hexmap-20261206b` | listed, OpenAlex Live `2026-11` (126,257,385 works, 1,053,250 cells, 1,867 regions, 12 months), `hexmap-20261207b` |
| TreeOfLife 233M | listed, `hexmap-20261206d` | hidden (`#map=treeoflife`), `hexmap-20261207d` |
| LAION-Audio-XL 365M | listed, `hexmap-20261206d` | hidden (`#map=audioxl`), `hexmap-20261207d` |
| ReLAION-Natural 514M | listed, `hexmap-20261206d` | hidden (`#map=relaion`), `hexmap-20261207d` |
| FineWeb (three steps) | hidden, `hexmap-20261206c` | hidden (`#map=fineweb`), `hexmap-20261207c` |
| 3D site | `20261130a` | `20261130a` (unchanged) |

OpenAlex Live was checked before upload: quiet for 30 minutes after another agent's rebuild (02:33 to 02:45 UTC), not
open; `python -m hexmap.design verify` (tiles, coast, three sets, timeline month totals equal to the manifest, cells born
summing to 1,053,250, regions to 1,867), the presence bit check (1,000 of 1,000 texels per set and level) and the locator
check (200 of 200 works) passed; it opened in the page with no error. `2025-base`, the other months' bundles,
`2026-11.pre-tier2`, `2026-single-jan-nov` and the rest of `live/openalex` were not uploaded, except the 390 info files
`2026-11` names in `../2025-base/` and `../2026-01..10/` (see `deploy/README.md`: they live under those paths in
`hexmap-20261207b` and belong to it).

R2 afterwards: `hunt/20261130a/` and `hunt/hexmap-20261207a`-`d`, 208,110 objects, 423.99 GB, USD 6.36 a month;
`hexmap-20261206a`-`d` (170,673 objects, 371.17 GB) were deleted with the owner's word once nothing read them. The
hotlinked source pictures (TreeOfLife 96% of members, Re-LAION 97%, MONET 8%) are recorded in `deploy/README.md`.
Not verified: a real phone, Safari / iOS.

## Releases `hexmap-20261206a`-`d` (2026-12-06, published; superseded 2026-12-07, deleted): the v2 page, design data, hidden maps

The owner approved the v2 page on 2026-12-06 and asked to hide FineWeb (1B and 2B) and OpenAlex from the index but
keep them live. TreeOfLife and Re-LAION were first published hidden, then listed the same day when the owner accepted
their thumbnails (licence table and pictureless cells below). `gh-pages` 28a379c is built from `main` 0331303 (first c3aa849 from 0846ef0) (merges b6e44e7 `maps[].hidden`, afda7de
the empty atlas slot drawn as the cell's flat colour, 0846ef0 the releases in `build-pages.sh`).

| map (chooser) | before (2026-11-30, f1106df) | after (2026-12-06, c3aa849) |
| --- | --- | --- |
| MONET + 8 collections (toggle MONET 103.6M), listed | `hexmap-20261130a` | `hexmap-20261206a` |
| British Library 1.08M, listed | `hexmap-20261130a` | `hexmap-20261206a` |
| LAION-Audio-XL 365M | not public (staged in `hexmap-20261204a`) | listed, `hexmap-20261206d` |
| OpenAlex 125.1M | listed, `hexmap-20261130b` | hidden, `#map=openalex`, `hexmap-20261206b` |
| TreeOfLife 233M | not public (staged in `hexmap-20261204a`) | listed (owner, 2026-12-06), `hexmap-20261206d` |
| ReLAION-Natural 514M | not public (staged in `hexmap-20261204a`) | listed (owner, 2026-12-06), `hexmap-20261206d` |
| FineWeb 1.01B / 1.14B / 2.17B | not on R2 | hidden, `#map=fineweb` (+ `&bundle=fineweb1b` or `&bundle=fineweb1b-plus-openalex`), `hexmap-20261206c` |
| 3D site | `20261130a` | `20261130a` (unchanged) |

Links: `https://enjalot.github.io/latent-space/hexmap/#map=<id>`. Objects, bytes, cost, verification and the prefixes
the deleted prefixes are in `deploy/README.md`. After the owner's "delete superseded data" the five superseded prefixes
(`hexmap-20261130a`, `hexmap-20261130b`, `hexmap-20261204a`, `hexmap-20261129g`, 3D `20261127a`; 239,494 objects,
369.39 GB) were deleted: `hunt/` now holds the five prefixes the site reads, 202,970 objects, 401.46 GB, USD 6.02 a month. The LAN page `~/.agent/hunt-lab/hexmap` was redeployed from `main` 0846ef0 with every map listed;
`hexmap-next` was left as it was. Not verified: a real phone, Safari / iOS (its audio goes through the WASM Opus fallback).

## Release `hexmap-20261130a` (2026-11-30, published 2026-11-30; superseded 2026-12-06): Recipe v2 (`DREAMS-openTSNE`) partial rebuilds

- **Rebuilt on Recipe v2 (`latent-basemap` tag `recipe-v2`, `FROZEN_RECIPE_V2_SHA256 = 860da7b0...`):**
  - **`bl1m` (2D):** `top = "dreams"` (`openTSNE 1.0.4`), `16,382` cells, `149` clusters, `12` families, `0` adjacent cluster conflicts, `0` split patches, single-neighbour cells halved (`12 -> 6`), `20/20` info read-back, `$0.035` Haiku naming, global Shepard $\rho$ **`0.4498` vs v1 `0.3088` (`+45.7%`)**, `wide15 = 76.33`, `wide400 = 35.29`, `B15 = 14.13`. Reuses existing 256 px shared store `stores/shared/bl-256`.
  - **`monet104-base` (2D):** `DREAMS-2D` `map104-v2-2d` (reusing ruler levels/`top15`/parents, zero vector re-search), `1,048,455` cells, `1,790` clusters, `45` families, `0` territory conflicts, `0` split patches, `20/20` info read-back, `wide10000 = 71.59` vs v1 `60.15` (**`+11.44 pt`**), `wide400 = 93.42`, `B15 = 9.63`. Carried `1,123/1,790` cluster names + `31/45` family names from archived v1 (`archive-v1-umap/monet104-base`), Haiku named remaining `664` shifted clusters + `13` families.
  - **`monet104-plus8` (2D):** Recipe v2 scale-invariant, hubness-aware, mutual-5NN per-component, bitwise-deterministic GPU local surgery across all 8 collections (`bl`, `rxrx1`, `nct_crc`, `rxrx3`, `prelinger`, `gz2`, `nih_cxr`, `quickdraw`): `+28,945` new cells, `+237` new clusters, `7` collection island families, **100% base cells unchanged** (`base_cells_changed_* = 0`, `1,015,194` base cells byte-identical, `1,790/1,790` base cluster borders identical), `0` new cells touching base cells, `20/20` info read-back across all 9 collections. Total MONET naming spend `$0.293`.
- **R2 Stage:** `hunt/hexmap-20261130a/hexmap/`, `54,623` objects, `26.04 GB`, `$0.39/month` (`484` shared store shards / `13.24 GB` copied server-side from `hexmap-20261129g`; `54,139` rebuilt files / `12.80 GB` uploaded). Old `hexmap-20261129g` untouched until Phase 7 cutover & owner confirmation.

## Release g (2026-11-29, published, current): the other added collections at 256 px where a source exists

- **Upgraded** (256 px WebP from the 3D surgery world's round-6 blobs, copied byte for byte, `inputs/monet104/thumbs256`;
  row i matched by content: the same row is the best of its 17 neighbours in 50 of 50 samples each; store rows
  byte-identical to the source, 100 of 100): RxRx1 (2.0 KB/picture, was 1.0), NCT-CRC (11.2 KB, was 5.1), RxRx3
  (14.9 KB, was 6.6). Shards keep the 128 px stores' boundaries, so refs are unchanged. Cell sheets rebuilt: 72
  sheets and 15 continent pages with one of them as representative.
- **Left at 128 px:** Prelinger (the 256 px blob holds 4 x 4 contact sheets of frames, not the single frames the map
  shows); Galaxy Zoo 2 (256 px source covers only the 166,850 train rows of 208,563) and NIH ChestX-ray14 (55,305 of
  100,908): not row for row; Quick, Draw! (no 256 px source; 28 px drawings). No 192 px sheets for the MONET maps:
  the page reads one size list per map, so they would have to cover MONET's own 128 px pictures too.
- **Checks:** `check-site.mjs` and `check-hexmap.mjs` no longer count failing requests to googletagmanager.com and
  google-analytics.com, and print how many they ignored.
- **Release:** `hunt/hexmap-20261129g/hexmap/`, 49,536 objects, 26.05 GB, USD 0.39 a month (f: 23.46 GB, USD 0.35):
  49,269 copied server-side from f, 267 uploaded (4.72 GB); 151 of 151 outside checks byte-identical.
- **Published:** `gh-pages` 72277ad from `main` 4f43354; live `check-hexmap --site` 641 requests, 0 failed (0 analytics
  ignored); an opened NCT-CRC picture came from `stores/monet104-base/nct_crc-256` at 256 px (drawn 512 px wide).
- **Deleted** (owner's word, after the live check; guarded delete, counts matched, prefixes empty): `hexmap-20261129d`
  (49,478 objects), `e` (49,480), `f` (49,536). Left: `hunt/20261127a/` (3D) and `hunt/hexmap-20261129g/`.

## Release f (2026-11-29, published; superseded by g, deleted): the year filter, British Library thumbnails at 256 px

- **Year facet** (`baked-8`, `bl1m` only): 24 bins (before 1680, 1680s .. 1890s, 1900 and later); 5,291 of 1,080,814
  pictures (0.49%) have no year (the source's "Unknown"); 20 of 20 random pictures match the source metadata.
- **256 px thumbnails:** the British Library release's own WebP files (256 px, about 7 KB), copied byte for byte into
  one store used by both maps (`stores/shared/bl-256`; `bl1m` reads it through a row index, its rows being in another
  subset order); 400 sampled rows across the four subsets byte-identical to the source in both maps' order. The earlier
  stores were 128 px re-encodes at about 2 KB. Cell sheets rebuilt from them: all 238 of `bl1m` (now 32, 96 and 192 px),
  the 300 `monet104-plus8` sheets and 29 continent pages holding a British Library representative.
- `encode` now defaults to copy; a re-encode must be asked for (`docs/hexmap-build.md`).
- **Release:** `hunt/hexmap-20261129f/hexmap/`, 49,536 objects, 23.46 GB, USD 0.35 a month (d: 20.18 GB, USD 0.30);
  151 of 151 outside checks byte-identical.
- **Published:** `gh-pages` 559a32d from `main` 516ee27. Live `check-hexmap --site` 641 requests, 0 failed; on the
  live British Library map the year range 1850s lit 81,512 pictures and an opened picture came from
  `stores/shared/bl-256` at 256 px (86 store requests, 0 failed); `check-site --live` (world-v3-voronoi) drew and read
  all its data, with two Google Analytics beacons aborted by the headless browser closing the page (not data).
  Nothing reads `hexmap-20261129d` or `hexmap-20261129e` now; both stay until the owner says to delete them.

## Release d (2026-11-29, published; superseded, deleted): names wrapped to fit their territory (baked-7)

- **Rule.** Per cluster name: wraps of 1 to 4 lines (spaces, after hyphens or slashes, never after a short function
  word), at 100% or 88%, anchor moved at most a quarter of the box's smaller side towards the deepest cell or on two
  rings (on its own land); score = text share on other land + 0.4 x on water, mean of start / middle / end of the
  regions range, small penalties for lines, unevenness, orphans and shift. 88% only when it halves a > 3% overhang.
- **Before -> after** (share of text outside own land mean / p90; labels covering other land > 1%):
  bl1m 0.387/0.662, 31.9% -> 0.212/0.428, 7.4%; monet104-base 0.167/0.431, 9.7% -> 0.107/0.258, 4.5%;
  monet104-plus8 0.187/0.481, 14.1% -> 0.117/0.285, 6.6%. Coverage (clusters labelled, start/middle/end) bl1m
  55.7/83.9/96.6 -> 57.7/92.0/100; base 94.0/99.6/100 -> 95.1/100/100; plus8 90.0/97.9/99.5 -> 90.8/99.1/100.
  Side-by-side renders: `gsv:/data2/hunt-lab/hexmap/shots/labels-wrap/side-*.png`.
- **Release:** `hunt/hexmap-20261129d/hexmap/`, 49,478 objects: 49,420 copied server-side from c, 58 uploaded; 157 of
  157 outside checks byte-identical. **Pages:** `gh-pages` a76c18a, built from `main` e84af53; live `check-hexmap --site`
  628 requests, 0 failed; `check-site --live` both worlds 0 failed; wrapped names seen live on both maps.
- **Deleted** (owner's word, after the live checks; guarded delete, counts matched): `hunt/hexmap-20261129b/` and
  `hunt/hexmap-20261129c/`, 49,478 objects (20.18 GB) each; both prefixes list empty. Release a was deleted earlier.
  `hunt/20261127a/` (3D, 31,896 objects) and release d untouched.

## Release c (2026-11-29, superseded by d, deleted): cluster labels placed by the baked-6 rule

- **Labels.** Each cluster name sits at its territory's centre of mass (or its nearest own cell) from `z_regions`
  (1.667, the Regions rung) until thumbnails (3.015); names may overhang their land; thinning is label against label,
  bigger clusters first; families yield to cluster names. Coverage at the start / middle / end of the range (clusters,
  pictures; desktop and phone identical): bl1m 55.7/69.5, 83.9/88.7, 96.6/97.4; monet104-base 94.0/96.2, 99.6/99.8,
  100/100; monet104-plus8 90.0/95.5, 97.9/99.5, 99.5/99.9. 0 overlapping labels at 400 zooms per bundle.
- **`far-add`** stays: the "additions" view (mode 1) still reads it.
- **Release:** `hunt/hexmap-20261129c/hexmap/`, 49,478 objects: 49,420 copied server-side from release b, 58 uploaded
  (labels, manifests, `.gz` copies). Release a deleted (48,643 objects, 17.83 GB, owner's word).

## Release b (2026-11-29, later; deleted): no 404s, the British Library map, MONET as the 3D default

- **404s fixed.** `baked-5`: `manifest.baked.present` lists the far tiles that exist (4 pyramids, per level; 3.2 KB for
  a 104M bundle) and the files with `.gz` copies (now every whole-fetched file has one). The page asks only for listed
  files; `npm test` and `deploy/check-hexmap.mjs` fail on any 4xx/5xx and pan over open water at four zooms. Live
  session before: 10 to 11 far-tile 404s per visit; after: 605 requests, 0 failed (both maps, water panned).
- **British Library 1.08M** (`bl1m`): 149 regions and 12 families named by Haiku from contact sheets (a draft per
  family, then one sibling pass), USD 0.036 (ledger `inputs/bl1m/naming-ledger.jsonl`); per-picture records with the
  MONET map's BL fields and credits; on small territories 116 of 149 region names do not fit before thumbnails, so
  families carry the far view.
- **Release:** `hunt/hexmap-20261129b/hexmap/`, 49,478 objects, 20.18 GB, USD 0.30 a month: 48,639 copied server-side
  from release a, 839 uploaded; 157 of 157 outside checks byte-identical. Release a stays until the owner removes it.
- **Pages:** `gh-pages` e55da6b. `/hexmap/` has a map chooser (MONET 103.6M with its toggle; British Library 1.08M
  with no additions controls) and links to the matching 3D world; the 3D page opens MONET 104M with no hash and links
  to the matching 2D map. Both 3D worlds pass `check-site.mjs --live`.

## Published (2026-11-29, owner's go-ahead)

- **Site:** https://enjalot.github.io/latent-space/hexmap/ (default `monet104-plus8`, toggle to `monet104-base`), linked
  from and to the 3D map at https://enjalot.github.io/latent-space/. Pages build of `gh-pages` 8b705ac.
- **Data:** R2 `hunt/hexmap-20261129a/hexmap/`: 48,643 objects, 17.83 GB, USD 0.27 a month at USD 0.015/GB-month;
  uploaded in about 5.5 minutes (`deploy/hexmap/r2.py upload --publish --workers 48`). Every object carries
  `public, max-age=31536000, immutable`; `.gz` and `.gzm` have no Content-Encoding. MONET thumbnails: the existing
  store `monet/thumbs/full-128-20260908a/shards/` through the page's `rewrite`. Cache rule: the existing
  `latent_hunt_static_assets` (`/hunt/`); nothing changed in Cloudflare.
- **Verified from outside:** 118 of 118 GETs and range requests (every file kind in both bundles: blocks, cells, member
  shards, info pieces, far tiles, atlas sheets, gzip members; three files of each of the eight stores) byte-identical
  to the local files, 206 for ranges, CORS `*`, no encoding on ranges (whole JSON files may arrive brotli-compressed by
  Cloudflare, which browsers undo). Live headless check of `/hexmap/`: every zoom rung, a book, a picture's information,
  the toggle at the same view, 131 MONET thumbnail requests through the rewrite, no page errors, no failed requests.
  The 3D map's live check (British Library) passed too.
- **Known:** the page asks for far tiles over pure water, which bake does not write (the manifest gives only a tile
  count): about 10 404s per session; harmless, fixed by listing present tiles in a later release.
- **Credits:** every collection carries its source's licence, link, attribution and a non-commercial flag; the
  takedown/contact line is https://github.com/enjalot.
- Not checked: a real phone, Safari, a GPU browser (all checks are headless Chromium with software GL).

## 0. Rebuild through the generic pipeline (2026-11-29, after the owner's decision)

`python -m hexmap` with `configs/monet104.toml` only (no campaign code), recipe from `latent-basemap-2d` (`--dim 2`).
Results: `studies/map2d/rebuild-104m-{base,update}-{verify,score}.json`, `rebuild-104m-update-compare.json`.
Bundles `gsv:/data2/hunt-lab/hexmap/{monet104-base,monet104-plus8}/`, stores `stores/monet104-base/`.

- **Base reproduces `monet104-leaf-base` exactly**: all 1,048,455 cells identical in every field, member index and
  every member ref and slot identical, all 1,790 cluster and 45 family names identical (carried by membership). The
  scale rule gives 9.802085798362638, the campaign's factor to the last digit. Map from the recipe's own 2D map
  (`recipe2d-check/map104-2d`, byte-identical to the campaign's), then rooms (40 min, mostly one k-means; the second
  copy is now skipped), layout 222 s, bundle 203 s, bake 102 s, info 35 s, verify 30 s.
- **Update without Places365** (`monet104-plus8`, 2,379,021 rows from 8 collections): placement modes identical to
  the campaign for all eight (BL, Prelinger, Quick, Draw! docked; RxRx1, NCT-CRC, Galaxy Zoo 2, NIH islands; RxRx3
  beside RxRx1); share in new clusters identical to 4 digits; new centroids identical except RxRx1 (1,595 vs 1,596);
  joined rows identical except NCT-CRC (6,184 vs 6,185) and Galaxy Zoo 2 (798 vs 773). New clusters per collection
  differ by 1 or 2 (RxRx1 12 vs 13, NCT-CRC 12 vs 10, RxRx3 21 vs 23, Galaxy Zoo 2 18 vs 20, Quick, Draw! 48 vs 47; 214
  in all vs 216 without Places): the recipe's `update` cuts and balances the new display rooms with its own seeds,
  where the campaign used its own loop. Quick, Draw! scored the same far ratio (2.479) and docked as before; its new
  clusters moved median 5.19 radii from their docks (4.95 before). These differences are not explained by Places'
  absence (it arrived after all but Quick, Draw!).
- Verify: base cells unchanged in every field (0 of 1,048,455), base members first and in order, 33,314 base cells
  joined (412,165 before, 393,500 of them by Places365), 1,015,141 byte-identical, no new cell on or next to a base
  cell, no two territories touching; labels: 0 overlapping pairs at 400 zooms, 0 cluster labels over water or other
  land; base cluster borders identical for all 1,790; per-picture records read back and matched for 20 pictures of
  each of the 9 collections; no file over 256 MiB.
- Scores (1,024 queries per collection, exact top 0.1% of 106.0M rows; the campaign's over 107.8M with Places), wide
  400 / 2,000 / 10,000, B15, new (before): MONET 93.63 / 84.60 / 60.21 / 9.08 (93.73 / 84.75 / 60.42 / 8.98); BL 87.10 /
  72.73 / 44.05 / 11.73 (87.19 / 72.79 / 44.16 / 11.71); RxRx1 99.56 / 97.45 / 95.30 / 6.18 (99.44 / 98.34 / 95.77 / 6.33);
  NCT-CRC 98.26 / 96.84 / 92.15 / 8.96 (98.27 / 96.89 / 91.92 / 9.17); RxRx3 97.79 / 95.98 / 91.90 / 3.99 (97.98 / 96.49 /
  92.97 / 4.10); Prelinger 66.23 / 45.91 / 25.91 / 6.58 (66.34 / 46.02 / 26.09 / 6.51); Galaxy Zoo 2 96.39 / 92.88 / 82.70 /
  6.23 (96.20 / 92.85 / 84.34 / 6.47); NIH 100 / 100 / 100 / 1.00 (same, degenerate); Quick, Draw! 86.59 / 75.58 / 41.25 /
  9.20 (84.97 / 73.28 / 40.85 / 9.31; its query sample differs: the seeded draws no longer pass through Places365).
- Names: 1,790 base names kept; of 214 new clusters 180 carried from `monet104-leaf-surgery` by membership, 34 (RxRx1,
  RxRx3, Galaxy Zoo 2: not sent to an API) from their own labels; no API call, USD 0 spent.
- Places365 appears nowhere in the new bundles (collections, stores, names, credits, records). Nothing was deleted.
- The British Library walk-through (`configs/bl1m.toml`) ran through the same package: 16,384 cells, 149 clusters,
  12 families, verify clean, 24.6 min on a loaded CPU (levels 2.5x slower than idle).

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

The 3D page (`visualizer/world3d/`) and its builders (`pipeline/cluster/`) are further from a stranger than the 2D path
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
  6. five sidecar builders in `visualizer/world3d/` (`build_aux`, `build_faces`, `build_shapes`, `build_map`, `build_hull`), whose default bundle lists are BL names
- **Naming:** `pipeline/naming` (sample → caption → name) needs a vision model API key (`OPENROUTER_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, from the environment or `~/code/.env`). Its `DATASETS` dict knows only `bl`, `monet`, `monet104`.
- **Formats:** there is no format document; they live in docstrings (`interior.py:5-11`, `monet_world.py:12-21`) and in READMEs written into each bundle on gsv.
- **Data roots:** the page hard-codes them (`visualizer/world3d/world.js:9,10,25`; `config.js` exists only on `main` from the deploy branch). Thumbnail URLs are built for two layouts only (BL subsets or MONET shards, `world.js:142`).
- **How far a stranger would get:** they could run the recipe and get 3D positions, then would have to write the equivalent of `pipeline/generic` for nine scripts with no spec to write against. The 3D sizing rules (rooms, interiors, shells) are richer than the 2D leaf layout, so that is several days of work, not an afternoon.

## 2. What is new, for open-sourcing

### The 2D parts after the restructure (2026-11-29, on the owner's decision)

| folder | what | lines |
| --- | --- | --- |
| `pipeline/hexmap/` | the package `hexmap` (`python -m hexmap <step> --config map.toml`): config, adapters, recipe calls, layout, stores, naming, writer, info, bake, verify, render | ~3,460 |
| `pipeline/pyproject.toml` | declared dependencies (contourpy, faiss-cpu >= 1.16, umap-learn < 0.7, ...); DejaVu fonts bundled in `hexmap/fonts/` | |
| `pipeline/tests/test_hexmap_synthetic.py` | end to end on synthetic data: base, a docked batch (part joins existing cells), an island batch, bake, info, verify (~2 min, CPU) | 119 |
| `configs/` | `monet104.toml` (the 104M map and its eight additions: every machine path is here), `bl1m.toml` (British Library from scratch) | |
| `docs/` | `hexmap-format.md` (the one specification: hexmap-2, baked-4, info-1), `hexmap-build.md` (build your own) | |
| `visualizer/hexmap/` | the page (moved from `proto/hexmap/` by the viewer agent; its own `config.js`, `deploy.sh`, smoke test) | ~1,900 |
| `deploy/hexmap/plan.py` | objects, bytes and cost of what would go to R2; flags objects over 256 MiB | |
| `studies/map2d/` | the record: briefs, `CONTRACT-CHANGES.md` (change log only), findings, result JSON | |

**Removed** (git history keeps them): `pipeline/world104/` (1,995 lines: the 104M campaign drivers), `pipeline/map2d/`
(919, round 1), `pipeline/generic/` (636, the trial driver, folded in), and from `pipeline/hexmap/` the one-off
scripts `build.py`, `build_place.py`, `build_even.py`, `build_leaf.py`, `place.py`, `measure.py`, `measure_meta.py`,
`explore_place.py`, `render_names.py`, `relod.py`, `names.py`, `rename104.py`, `info104.py`. The `place` and `even`
layouts are not in the package (only `leaf`); `proto/map2d/` and the page's unbaked path were removed by the viewer
agent; `.pyc` files are untracked and ignored.

**Grep** `grep -rnE "/data2?/|/home/|gsv|enjalot" pipeline/hexmap pipeline/tests pipeline/pyproject.toml`: empty.
Over all of `pipeline/` it is not: the 3D code (`pipeline/cluster`, `naming`, `scale`, `grid`, `render`, `search`,
the articles) still hard-codes gsv paths in about 75 files; that is the 3D map's restructure, not done here.
`visualizer/` matches only in its README/test examples (`/data/`) and one comment in `config.js`.

### Formats

`docs/hexmap-format.md` is the specification; `CONTRACT-CHANGES.md` is the change log. `hexmap-2` (2026-11-29) shards
members (`manifest.files.members = {shards: [{url, bytes}]}`, 128 MiB pieces), makes every thumbnail store sharded
(<= 16,384 rows, <= 64 MiB a shard), and makes manifest URLs relative to the bundle unless absolute. No file a
browser fetches exceeds 256 MiB, and `python -m hexmap verify` checks it.

### Licences of code and assets inside the 2D folders

- **Third-party code:** none vendored. The page is plain ES modules and WebGL2 with no libraries. The Python
  dependencies are installed from PyPI and are not shipped.
- **Fonts:** none shipped. `bake.py` measures labels with the system DejaVu fonts (Bitstream Vera licence; not
  redistributed). The page draws with `system-ui` and Georgia.
- **This repository:** `main` has `LICENSE` (MIT, "Copyright (c) 2026 Ian Johnson"). `latent-basemap` says "no licence
  has been chosen yet" (its README). A stranger needs both, so the recipe's licence is a decision before the 2D path can
  be called open source.

### Secrets and private paths (first review, before the restructure; the 2D code now passes the grep in section 2)

- **Keys:** none in these folders. `rename104.py` calls `pipeline/naming/llm.py`, which reads `OPENROUTER_KEY` (and the
  OpenAI and Anthropic keys) from the environment or `~/code/.env`. That file is outside the repository, and `.env` is
  in `main`'s `.gitignore`. The naming ledger (`/data2/hunt-lab/hexmap/work/naming104/ledger.jsonl`) is not in git;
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

The visualizer (`visualizer/hexmap/`, the viewer agent's) now has its own `config.js` (`dataRoot`, `defaultBundle`,
`toggle`, `rewrite`) and `config.example-r2.js`; the patch I prepared earlier is dropped. Bundles in `hexmap-2` name
their stores, member shards and info files by URLs relative to the bundle (resolved by the page), except the MONET
128 px store, which keeps its absolute LAN path for `rewrite` to map to
`https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/` (layout checked against R2 earlier: same
shard names, same offsets, CORS `*`, `Range` allowed). The one change the page still needs is to accept the format
string `hexmap-2` (`bundle.js:88`; checked on a deployed copy with that one line changed: `bl1m`, `monet104-base`
and `monet104-plus8` open, books fill, records show).

### Object plan for the rebuilt bundles (`python3 deploy/hexmap/plan.py`, local files only)

| | `monet104-base` | `monet104-plus8` |
| --- | --- | --- |
| atlas sheets (cells) | 19,736 objects, 1.968 GB | 20,202, 2.006 GB |
| atlas sheets (continent previews) | 3,394, 0.854 GB | 3,504, 0.875 GB |
| members (8 shards of 128 MiB) | 8, 0.838 GB | 8, 0.857 GB |
| per-picture info (64 MiB files; plus8 shares 69 of the base's) | 70, 4.592 GB | 5, 0.278 GB |
| baked far pyramids, geometry, labels, startup; top files | 611, 0.144 GB | 623, 0.150 GB |
| **bundle total** | **23,819, 8.40 GB** | **24,342, 4.17 GB** |

Thumbnail stores of the eight additions, re-sharded (bytes copied, not re-encoded) into
`/data2/hunt-lab/hexmap/stores/monet104-base/<key>/`: 484 objects, 5.27 GB (BL 2.23, RxRx3 1.47, NCT-CRC 0.51,
Quick, Draw! 0.48, Galaxy Zoo 2 0.21, NIH 0.16, RxRx1 0.13, Prelinger 0.09). MONET's store is already on R2.

**Total: 48,645 objects, 17.8 GB, about USD 0.27 a month** at USD 0.015/GB-month (down from 27.0 GB: Places365's
7.4 GB of thumbnails and its 2.1 GB share of the update's records are gone). **No object exceeds 256 MiB**: the
largest are the member shards (134 MB) and a store shard (67 MB). Cache: objects uploaded with
`public, max-age=31536000, immutable` under a new release prefix are covered by the existing `/hunt/` rule; every
object is under Cloudflare's 512 MB cache limit.

### Decision (2026-11-29): all nine collections go out

The owner accepted the six collections whose terms are unclear (MONET, RxRx1, RxRx3, Prelinger, Galaxy Zoo 2, NIH)
for the public release on 2026-11-29; Places365 is removed. Each collection's manifest entry (`collections[]` and
`baked.info.collections`, from `configs/monet104.toml`) now carries the source's licence as the source states it
(`licence`), its link (`licence_url`), the attribution the source asks for (`attribution`), `credit`,
`noncommercial` (true for RxRx1, RxRx3, Galaxy Zoo 2) and `licence_status` (`clear`, or "accepted for the public
release by the owner on 2026-11-29 (the source terms leave it unclear)"). `manifest.credits_contact` holds a
takedown/contact placeholder for the owner to fill. The table below is the review the decision was taken on.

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
| Places365-Standard | <http://places2.csail.mit.edu/download-private.html>, terms of use: "You will use the data only for non-commercial research and educational purposes. You will NOT distribute the above images." <http://places.csail.mit.edu/>: "The copyright of all the images belongs to the image owners" | **no**, as written: hosting thumbnails publicly is distributing them | Zhou et al., MIT CSAIL | decided 2026-11-29: removed; `monet104-plus8` has no Places365 rows, thumbnails, names, credits or records |
| Quick, Draw! | <https://github.com/googlecreativelab/quickdraw-dataset>: "made available by Google, Inc. under the Creative Commons Attribution 4.0 International license" | yes, with attribution | Google Creative Lab, Quick, Draw! (CC BY 4.0) | no (the README warns some drawings "may still contain inappropriate content") |

Added 2026-12-06 for the maps first released that day. These rows quote each bundle's own manifest
(`collections[0]`), which is what the page shows under credits. The upstream pages were not re-read.

| collection | as the manifest states it | thumbnails OK? | attribution (manifest `credit`, `home`) | needs the owner |
| --- | --- | --- | --- | --- |
| TreeOfLife-200M (`treeoflife233m`) | "CC0-1.0 (embeddings & catalog metadata)", `licence_status` "clear", `commercial_ok` true | **unclear**: the licence covers the embeddings and catalog metadata, not the images we serve as thumbnails. Those come from GBIF, iNaturalist, EOL, BIOSCAN and FathomNet under their contributors' own (mixed) licences | "Imageomics Institute / TreeOfLife-200M-Embeddings (BioCLIP 2)", <https://huggingface.co/datasets/imageomics/TreeOfLife-200M-Embeddings> | **accepted by the owner on 2026-12-06** ("I'm ok with showing thumbnails"); listed in the picker since then |
| ReLAION-Natural-514M (`relaion514m`) | "CC-BY-4.0 (embeddings & metadata)", `licence_status` "clear", `commercial_ok` true | **unclear**: the licence covers the embeddings and metadata, not the images. Those are web images from ReLAION-2B (LAION), owned by their web owners, as with MONET's LAION part | "Roth & Hebart (CCN 2025) / LAION-Natural Embeddings (CLIP ViT-H/14)", <https://huggingface.co/datasets/andropar/relaion2b-natural-embeddings> | **accepted by the owner on 2026-12-06** ("I'm ok with showing thumbnails"); listed in the picker since then |
| LAION-Audio-XL (`audioxl365m`) | "Open / CC-BY / CC0 previews from open & sharealike splits; metadata from laion/laion-audio-xl", `licence_status` "clear", `commercial_ok` **false** (the page says "non-commercial use only"; note its `noncommercial` field says false) | the 3 s Opus previews come only from the open and share-alike splits; per-clip licence and attribution are shown in the clip list (`opus_meta`) | "LAION-Audio-XL (CLAPNaFlex-v3-M 640-d)", <https://huggingface.co/datasets/laion/laion-audio-xl-embeddings> | listed in the picker since 2026-12-06 (managing session's call) |

Known limitation, kept as is when the owner accepted the two maps. Cells without a picture (measured 2026-12-06 on the local bundles; the representative's ref points past the store's
shards, or at an empty store row, i.e. a failed image). Until 2026-12-06 the page drew such a cell as a dark empty
mat. Since then (`gl.js`, an empty atlas slot) it keeps the cell's flat colour:

| map | cells | no picture | past the store | empty row | regions with 200+ cells: median / p90 | regions over 25% / 50% | worst regions |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Re-LAION | 2,095,721 | 5.38% | 4.13% | 1.25% | 3.9% / 9.5% | 29 / 7 of 2,281 | Art prints in room mockups 92%, Minimal walls, yellow 91%, Framed art in rooms 87%, Home interiors for rent 86%, Snowmobile riders 77% |
| TreeOfLife | 957,919 | 5.69% | 5.62% | 0.06% | 1.2% / 14.5% | 38 / 13 of 1,271 | Slides and museum labels 98%, Microscope slide specimens 83%, Crabs and insect specimens 81%, Pressed broadleaf shrubs 76%, Museum moth specimens 69% |

Of the ten collections, only three have a clear yes: the British Library, NCT-CRC-HE and Quick, Draw!. Places365 is a
no as written. The other six are unclear: MONET, RxRx1, RxRx3, Prelinger, Galaxy Zoo 2 and NIH. The demo's own credits
said "public domain" for Prelinger; `configs/monet104.toml` now carries the wording above, with `licence_status` per collection.

### Checklist to go live (in order; every step needs the owner's go-ahead)

1. Done 2026-11-29: the six unclear collections are accepted, Places365 is out, `latent-basemap` is MIT. **Owner:** fill
   in the takedown/contact address (`[map] credits_contact` in `configs/monet104.toml`, then `python -m hexmap credits`
   for both targets).
2. If a collection is dropped: remove it from `configs/monet104.toml` and run the update target again
   (`python -m hexmap map,layout,stores,names,bundle,bake,info,verify --target update`, about 40 minutes). Local.
3. The viewer agent accepts `hexmap-2` in `visualizer/hexmap/bundle.js`, shows `names_note` and the new credit fields,
   and sets `visualizer/hexmap/config.js` (or an R2 copy of `config.example-r2.js`): `dataRoot` = the release folder,
   `defaultBundle: 'monet104-plus8'`, `toggle` = `monet104-base` / `monet104-plus8`, `rewrite` mapping
   `/hunt-lab/data/monet-thumbs128/` to the R2 MONET store. Local.
4. `python3 deploy/hexmap/plan.py ...` for the final numbers. Local.
5. **Owner:** upload the two bundles and `stores/monet104-base/` to R2 under a new `hunt/<release>/` prefix with
   immutable Cache-Control (extend `deploy/r2.py upload` to these folders). Network, cost.
6. **Owner:** confirm the Cloudflare `/hunt/` cache rule covers the prefix. Cloudflare change.
7. Build the page with `visualizer/hexmap/deploy.sh <out> config.r2.js` and check it against R2 in a browser. Reads
   public URLs only.
8. **Owner:** publish the page beside the 3D one (`gh-pages`). Push.
9. **Owner:** merge `map2d-20261128` into `main` and make `enjalot/latent-space` public. Push, visibility change.
10. Done 2026-11-29: the replaced bundles and scratch are deleted (75 GiB freed). What a rebuild needs is in
    `gsv:/data2/hunt-lab/hexmap/inputs/monet104/` (20 GB: the recipe's 104M 2D map, the UMAP top, the eight additions'
    vectors, per-picture record buffers, the names files); thumbnails of the additions are read from
    `stores/monet104-base/` in place. MONET's segment C vectors (39.5 GB) were deleted; `hexmap prep` rebuilds them,
    digest-checked, in the interpreter whose BLAS made the digests.

## What I did not verify

- Any upload, the Cloudflare rules from the API, or a page served from GitHub Pages.
- The patched page with R2 bundle data: only R2 MONET thumbnails were read; the bundle files came from the LAN.
- A real phone or a GPU. Screenshots are headless SwiftShader.
- A machine other than gsv: the "stranger" environment was fresh, but the fonts, paths and the BL release were gsv's.
- The 2D far-novel island path, and any surgery bundle through `pipeline/generic`.
- Anything above 1.08M rows through `pipeline/generic`.
- The BL terms page, the RxRx3 EULA, NIH's own terms, Prelinger per-film licences, and MONET's full card text (read in part through a summary).
