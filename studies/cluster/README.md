# Track CLUSTER — data studies

Dataset: British Library, **N = 1,080,814** SigLIP2 images (`bl-siglip2-1m`), CPU only.
Gallery: http://gsv.local:8800/hunt-lab/cluster-gallery/ · Bundles: `gsv:/data2/hunt-lab/cluster/world-v1/`,
`world-v1-alt/`, `world-v1-leiden/` · Code: `pipeline/cluster/` (python = `/data2/hunt-lab/cluster/venv/bin/python`).

The machine ran at load ≈ 60–80 on 32 cores throughout (other agents), so **wall times are inflated
and noisy**; CPU-seconds are given where they were recorded. Rankings are reliable, absolute seconds are not.

## Recommendation

| choice | value | why |
| --- | --- | --- |
| method | **e-means, 2 epochs, spherical** (`faiss.contrib.e_means.NumpyEmeans`, faiss-cpu 1.16) | same quality as Lloyd@25 in a tenth of the time; every image assigned; balanced; scales to 104M |
| k | **150** (100 is the real alternative) | median 6,790 images → ~110 leaves inside; 89 distinct names over 150 tiles |
| input | unit → subtract mean → unit → PCA 128 → unit | cone norm 0.777; PCA costs 0.8 points of neighbour preservation and is 4× faster |
| placement | **fresh 3D UMAP of the 150 centroids + collision relaxation** (`centroid-umap`) | zero overlap; 82% of clusters have their nearest embedding neighbour among their 5 nearest in the scene |
| shape | **sphere, volume ∝ count** (radius ∝ ∛count) | ellipsoid / blob add collisions; their orientation is meaningless after re-placement |
| surface | 16 **density-sampled** thumbnails (16 k-means modes) | covers the inside best (0.685 vs 0.63–0.66) |
| interior | fresh 3D UMAP per cluster, grid side by count (5³…20³), 8 thumbnails per leaf, 3–12 sub-cluster landmarks | 18,235 leaves in total, median 109 per cluster |

World bundle for exactly this: `world-v1/` (115 MB; schema in its README).

**Late result that challenges the method row.** The last arm run, Leiden on the 15-NN graph with dwarfs
merged and giants split (`leiden_r4_balanced`, 171 clusters, 1,161 / 6,236 / 12,079), beats e-means at
equal balance on every fidelity measure taken: neighbour preservation 75.0% vs 68.1%, raw seed ARI
0.72 vs 0.54, surface coverage 0.715 vs 0.685, and its tiles are more specific (adverts, harbours,
Egyptian ruins, one cluster per initial letter W / M / H). It is bundled as `world-v1-leiden/` with
the same schema. It rests on two seeds, one resolution and one balancing setting, has three more
parameters, and has no tested path past a few million rows (it needs the whole kNN graph in memory).
So: **build the prototype on e-means `world-v1`, and compare `world-v1-leiden` before locking the
method**; if neighbours-together and specific names matter more than simplicity and scale, Leiden wins on BL.

## 1. Methods at k ≈ 100–200 (`methods.json`)

Same input for all. Neighbour preservation = share of an image's 15 exact nearest neighbours (full
1,152-d centred space, 20,000 queries) that share its cluster; noise counts as a miss. Cohesion = mean
cosine to own centroid (128-d). Stability = adjusted Rand index (ARI) between seeds, 300K sample.

| arm | k | noise | min / median / max | Gini | cohesion | nbr. pres. | seed ARI | fit (wall) |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| **e-means, 2 epochs** | 150 | 0 | 2,584 / 6,790 / 20,768 | 0.20 | 0.673 | 68.1% | 0.54 | 13.5 s |
| Lloyd, 25 iterations | 150 | 0 | 1,977 / 6,931 / 16,631 | 0.18 | 0.673 | 67.7% | 0.53 | 136 s |
| two-level: e-means 4,096 → Ward | 150 | 0 | 1,279 / 6,179 / 32,777 | 0.33 | 0.641 | 71.5% | 0.48 | 57 s |
| EVoC layer 4, clusters only | 126 | **66.3%** | 908 / 1,809 / 13,249 | 0.42 | 0.740 | 26.0% (78.0% of assigned) | 0.92 on 25% | 521 s |
| EVoC `approx_n_clusters=150` | 150 | 66.7% | 694 / 1,448 / 13,248 | 0.45 | 0.748 | 25.6% | – | 172 s |
| EVoC layer 4 + nearest centroid | 126 | 0 | 1,510 / 6,778 / 36,014 | 0.36 | 0.648 | 72.3% | – | +2 s |
| EVoC layer 4 + kNN vote | 126 | 1.1% | 1,399 / 6,057 / 55,574 | 0.45 | 0.627 | 75.5% | – | +1 min |
| Leiden on 15-NN graph, res. 4 | 199 | 0 | 16 / 2,024 / 28,596 | 0.64 | 0.631 | 83.3% | 0.72 (2 seeds) | 37 s (1 thread) + graph |
| Leiden res. 4, giants split, dwarfs merged | 171 | 0 | 1,161 / 6,236 / 12,079 | 0.23 | 0.659 | **75.0%** | – | – |

- **e-means vs Lloyd**: indistinguishable to a player. Mean cosine 0.6734 (e-means, 2 epochs) vs 0.6733
  (Lloyd, 25). One epoch 0.6723 (nbr. 67.4%), five 0.6736 (67.7%). e-means' own last-epoch labels differ
  from exact nearest-centroid labels for 2.7% of images; the arms here use exact reassignment (+0.7 s).
  An implementation exists upstream (`faiss/contrib/e_means`, faiss-cpu ≥ 1.16); nothing in
  `~/code/latent-basemap` (grep `emeans|e_means` finds none), so nothing was re-implemented.
- **Seeds matter more than the method**: ARI 0.54, AMI 0.77 at k = 150. A third of pairwise
  co-memberships change with the seed. Cluster ids are not stable identities; pin the seed and ship labels.
- **PCA check** (same seed, k = 150): 96-d 67.2%, 128-d 68.1%, full 1,152-d 68.9% neighbour preservation;
  ARI to the 128-d clustering 0.80 (96-d) and 0.75 (1,152-d), i.e. closer than a seed change (0.54).
  Fit 9 / 13.5 / 52 s. PCA-128 keeps 74% of variance and 67% of exact 15-NN; fine for 150 clusters.
- **Two-level** (the arm that scales): better neighbours, worse balance, least stable.
- **Leiden** keeps neighbours together far better than anything centroid-based (it optimises exactly
  that) but its raw sizes are unusable: 40 of 199 communities have under 100 images, the largest
  28,596. After merging the 89 dwarfs and splitting 35 giants with k-means it is a serious candidate
  (see table). Not studied further: seed stability beyond two runs, scaling (needs the full kNN
  graph in RAM), HDBSCAN on a low-d UMAP (not run: a 1.08M UMAP was not cheap on this machine).
- **September cluster tree**: built on MONET / Jina-text discovery samples (100K–1M rows) under
  `gsv:/data/latent-basemap/sandbox/overseer-codex/clustering-20260916/`, never joined to a map, not on
  BL SigLIP2. Not reusable here. Whether its MONET rows overlap the `monet-2m` sample was not checked.

## 2. The EVoC noise problem (`noise-evoc_s1_L4.json`)

EVoC (0.3.2, defaults, 128-d input) returns 8 layers. Noise share by layer, seed 1: 78.6% (19,801
clusters), 79.1% (3,193), 74.8% (976), 71.8% (352), **66.3% (126)**, 63.6% (51), 57.8% (18), 53.5% (7).
Seed 2's layers have different counts (1,739 / 503 / 168 / 73 / 21 / 8 / 4), so "layer 4" is not a
handle; `approx_n_clusters=150` gives exactly 150 clusters at 66.7% noise.

What noise is: ordinary images in thinner parts of the space. Mean cosine to 15 nearest neighbours
0.760 (noise) vs 0.828 (clustered); cosine to nearest core centroid 0.590 vs 0.745. By BL subset,
noise is 39.0% plates / 36.1% embellishments / 22.5% medium / 2.4% covers; clustered images are
29.1% / 43.4% / 15.4% / 12.2%. Contact sheets (gallery → EVoC noise): clustered = initials, ornaments,
bindings, portraits in ovals; noise = scenes, landscapes, towns, figures, one-off diagrams. The
sparsest 2% of noise are the rare, odd images a hunt would want.

| handling | noise moved | left outside | cluster cohesion | nbr. pres. (all) | nbr. pres. (original members) | sizes min / med / max |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| keep (wilderness) | 0 | 66.3% | 0.740 | 26.0% | 78.0% | 908 / 1,809 / 13,249 |
| nearest centroid | 716,519 | 0 | 0.648 | 72.3% | 93.3% | 1,510 / 6,778 / 36,014 |
| kNN vote (label propagation) | 704,414 | 1.1% | 0.627 | 75.5% | 95.3% | 1,399 / 6,057 / 55,574 |
| confident only | 103,095 (14.4%) | 56.8% | 0.733 | 35.6% | 87.5% | 991 / 2,291 / 21,271 |
| confident + 200 motes | 103,095 | 0 in clusters' terms; 56.8% in motes | 0.733 (motes 0.64) | 62.8% | 87.5% | motes 1,411 / 2,878 / 7,989 |

"Original members" asks whether receiving noise dilutes EVoC's clusters: it does the opposite, because
their former-noise neighbours now share their label. Nearest-centroid and kNN-vote agree on the
target cluster for only 62.5% of noise images; 40.3% of noise images have no clustered image among
their 15 neighbours, so a one-step vote cannot place them (propagation took 25 rounds).

**Recommended handling: nearest centroid** ("cores, grown") if EVoC is used at all: complete,
simple, reproducible, and the grown clusters keep neighbours better than e-means at the same count
(72.3% vs ≈70%). **For the game**: EVoC's cores are the instantly readable things (and stable across
seeds, ARI 0.92), so they make good *surfaces* and landmarks; but the images worth hunting are mostly
in the noise, so a wilderness that hides or de-emphasises 57–66% of the collection is the wrong
default. The wilderness variant is built as `world-v1-alt/` so the difference can be felt: 126 tight
clusters among 200 looser stray groups.

## 3. What makes a good game cluster (`methods.json`, `sheets-*.json`)

k sweep, e-means, seed 1 (3 seeds for ARI):

| k | min / median / max | max ÷ median | Gini | cohesion | nbr. pres. | seed ARI | distinct names | tiles with a unique name |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | 10,660 / 19,351 / 46,263 | 2.4 | 0.19 | 0.618 | 75.6% | 0.71 | 42 | 34 |
| 100 | 4,699 / 9,629 / 33,814 | 3.5 | 0.20 | 0.655 | 71.5% | 0.64 | 71 | 49 |
| **150** | 2,584 / 6,790 / 20,768 | 3.1 | 0.20 | 0.673 | 68.1% | 0.54 | 89 | 50 |
| 200 | 1,830 / 5,095 / 13,587 | 2.7 | 0.19 | 0.687 | 66.4% | 0.55 | 97 | 37 |
| 300 | 1,534 / 3,276 / 11,780 | 3.6 | 0.19 | 0.703 | 63.7% | 0.56 | 118 | 42 |

Lloyd tracks e-means within a point at every k; two-level is +3 points of neighbour preservation and
+0.13 Gini at every k (rows in `methods.json`).

- **Legibility.** Contact-sheet wall for 9 configurations (gallery → Contact-sheet wall). At k = 150
  almost every tile is nameable at a glance; the weak ones are mixed "objects / tools" and "text in
  odd scripts" tiles. Names are zero-shot from the SigLIP2 text tower over a 172-phrase vocabulary, so
  "distinct names" is capped by the vocabulary; read it as a trend. Past k ≈ 100 new clusters mostly
  repeat a name (at k = 200: 8 × "decorated initial letter", 7 × "portrait of a man").
- **Sampling for the surface.** Coverage (mean over members of the best cosine to any of 16 shown):
  density 0.685, nearest 0.658, random 0.629, farthest-point 0.628 (k = 150; same order for Lloyd,
  two-level, EVoC). Farthest-point shows the edges, not the cluster.
- **Size balancing.** Splitting the 5 clusters above 2× median and dissolving the 3 below 0.5× gives
  153 clusters, 3,500 / 6,850 / 13,458, Gini 0.17, at a cost of 0.9 points of neighbour preservation
  (68.1 → 67.2%). Worth doing only if a 20K cluster next to a 2.6K one reads badly in play; e-means
  already has no 100K-next-to-300 problem. Density methods do (Leiden raw: 28,596 next to 16).
- **What the player gets at k = 150**: 8–17 clusters at least half visible from inside the
  scene in a 90° view (27–33 in view), 50–67 from outside; each holds 2.6K–21K images; nothing is a
  junk drawer by the contact sheets, but ~10 tiles are generic ("small vignette", "pen sketch").

## 4. Placing and shaping (`layout-emeans_k150_e2_s1.json`)

In the existing BL 3D map the clusters are not objects: 40.8% of an image's 8 nearest map neighbours
belong to another cluster, and equal-volume spheres at cluster means overlap (27–38% of filled
volume, 407–959 colliding pairs depending on sphere size).

Medium sphere size, spheres (ellipsoid / cube / blob rows are in the JSON):

| layout | overlap | nbr. agreement (5) | nearest cluster adjacent | distance rank corr. | outside: ≥half visible / in view | inside: ≥half visible / in view |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| umap-mean (existing map) | 31.4% | 53% | 71% | 0.52 | 41 / 145 | 8.7 / 33 |
| umap-relaxed | 0 | 45% | 56% | 0.52 | 56 / 144 | 9.4 / 31 |
| **centroid-umap + relax** | 0 | **62%** | **82%** | 0.70 | 63 / 139 | 10.8 / 27 |
| centroid-mds + relax | 0 | 40% | 51% | **0.79** | 73 / 149 | 23.5 / 29 |
| force (seeded from umap-mean) | 0 | 42% | 49% | 0.60 | 77 / 144 | 14.2 / 28 |

- **centroid-umap** is the only layout where similar clusters are reliably adjacent, which is what
  makes "districts" (all the initials together, all the maps together). It discards the old map's
  geography entirely (mean displacement 1.1 scene units).
- **centroid-mds** has the best sightlines and global distances but poor local adjacency: a ball with
  everything visible and no neighbourhoods.
- **force** was tuned once (first version collapsed into a ball hiding 60 of 147 clusters); as
  implemented it is not better than the two centroid layouts on any axis that matters.
- **Occlusion is the real constraint**: from outside, fewer than half of the clusters are ever half
  visible, whatever the layout; from inside about 10–15. Smaller spheres help (centroid-umap: 67 → 63
  → 50 visible from outside for small / medium / large). The top level wants the player *inside* it.
- **Shapes** (centroid-umap, medium): sphere 0 colliding pairs; rounded-cube proxy 7; ellipsoid 38;
  blob 39. Ellipsoid axes and blob radii come from each cluster's member cloud in the old BL map; once
  clusters are re-placed that orientation is decoration, not data. All four are in `top.json`.
- Scene fill is low by design: spheres occupy 1.3–3.9% of the scene cube (the "size" setting).

## 5. Interior worlds (`interiors-emeans_k150_e2_s1.json`)

Recipe per cluster: members' full 1,152-d vectors → subtract the cluster mean → unit → PCA 50 → 3D
UMAP (cosine, 15 neighbours, min_dist 0.1) → cubify (0.5–99.5 percentile) → leaf grid G³ with G the
smallest of {1…64} whose mean occupied leaf ≤ 74 images → 8 thumbnails per leaf → 3–12 k-means
sub-clusters as landmarks.

| cluster size | clusters | grid (median) | leaves (median) | fullest leaf (median) | neighbours kept in 3D |
| --- | ---: | ---: | ---: | ---: | ---: |
| < 4K | 11 | 6³ | 61 | 236 | 40% |
| 4–7K | 73 | 6³ | 96 | 225 | 32% |
| 7–10K | 42 | 8³ | 130 | 245 | 29% |
| 10–15K | 19 | 10³ | 170 | 302 | 31% |
| 15–21K | 5 | 20³ | 312 | 370 | 36% |

- Totals: 18,235 leaves (today's game: 14,688 blocks), mean 60 images per leaf, 132,185 atlas
  thumbnails in 197 pages (98 MB). All 150 interiors: 225 s wall on 8 single-thread workers
  (1,776 CPU-s including atlases); one interior 3–58 s.
- Interior neighbour preservation: 32% of 15 true neighbours are among the 15 nearest in 3D; 50% are
  in the same leaf and **88% in the same or a touching leaf**. Landmarks are spatially coherent (74% of
  a point's 8 nearest 3D neighbours share its sub-cluster).
- Leaves are uneven: 16% hold fewer than 8 images, and the fullest leaf is 145–570. The uniform grid
  is the weak part; big tight clusters (ornaments, 20K) are archipelagos of small islands, which
  forces a 20³ grid with mostly empty cells. A density-adaptive leaf (k-d split or k-means leaves)
  would fix both; not built.
- **How it adapts**: grid side by count as above (the rule is automatic); cap the *display* at 8
  per leaf, never the membership; landmarks give the interior something to steer by. A third level is
  forced when a cluster needs more than ~400 leaves, i.e. above ~30K images at 74 per leaf.

## 6. Scale preview (`scale-monet-2m.json`, `scale-openalex-2m.json`, `scale-extrapolation.json`)

2,000,000-row substrates from the scale agent (PCA-128 of de-coned vectors). Neighbour preservation
here is against exact 15-NN in the PCA-128 space (not the full space), so it is not comparable to BL.

| dataset | arm | k | min / median / max | Gini | nbr. pres. | wall | CPU-s |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |
| MONET DINO 2M | e-means | 150 | 3,871 / 12,563 / 45,044 | 0.20 | 81.2% | 18 s | 59 |
| | Lloyd | 150 | 3,737 / 12,472 / 40,607 | 0.21 | 80.8% | 34 s | 241 |
| | two-level | 150 | 4,145 / 12,814 / 36,407 | 0.22 | 85.3% | 45 s | 265 |
| OpenAlex 2M | e-means | 150 | 1,993 / 13,001 / 25,900 | 0.13 | 64.3% | 24 s | 62 |
| | Lloyd | 150 | 7,947 / 12,909 / 21,928 | 0.13 | 64.1% | 173 s | 645 |
| | two-level | 150 | 4,039 / 12,449 / 46,622 | 0.25 | 69.5% | 70 s | 330 |
| | EVoC layer 4, clusters only | 201 | 673 / 1,403 / 17,136 (76.0% noise) | 0.46 | 16.6% | 85 s | 535 |
| | EVoC layer 4 + nearest | 201 | 2,300 / 8,976 / 59,020 | 0.30 | 64.5% | | |

OpenAlex ground truth (purity = share of works whose cluster's majority label is their own; chance =
largest class share: field 17.2%, subfield 3.5%, topic 0.7%):

| arm | field purity (27) | subfield purity (246) | topic purity (4,517) | AMI field / subfield / topic |
| --- | ---: | ---: | ---: | --- |
| e-means k = 50 | 49.0% | 19.4% | 3.0% | 0.30 / 0.31 / 0.33 |
| e-means k = 150 | 51.2% | 23.9% | 5.9% | 0.29 / 0.33 / 0.36 |
| e-means k = 300 | 53.0% | 26.8% | 9.3% | 0.28 / 0.34 / 0.36 |
| two-level k = 150 | 50.3% | 23.5% | 6.5% | 0.29 / 0.34 / 0.37 |
| EVoC layer 4 cores (24% of works) | 62.2% | 39.2% | 18.4% | 0.39 / 0.49 / 0.54 |
| EVoC layer 4 + nearest (all works) | 51.5% | 25.8% | 8.2% | 0.29 / 0.34 / 0.37 |

- Clusters are real (3× chance on field, 7× on subfield) but **they are not the field taxonomy**: half
  of a typical cluster is outside its majority field. EVoC's dense cores are purer, and the advantage
  vanishes once the other 76% of works are assigned.
- **Extrapolation** (linear in N from the 2M runs; nothing was run above 2M): e-means k = 150 at
  19.3M ≈ 0.16 CPU-h (1–3 min wall), at 103.8M ≈ 0.85 CPU-h (4–16 min) with 25 GB of f16 PCA-128
  streamed in batches (50 GB as f32 does not fit the 24 GB cap); Lloyd ≈ 4–10× that. e-means' CPU did not
  grow from k = 50 to 300, so k is not the cost driver at this size. Not included: the PCA-128 pass
  over the raw embeddings (319 GB of DINO f16 at 104M). EVoC: a direct fit is blocked above 16.7M rows
  (float32 ids, per lit note 0271; not re-verified), so it would be sample-then-assign.
- **Cluster sizes at scale**: k = 150 means 129K images per cluster at 19.3M (1,743 leaves) and 692K
  at 103.8M (9,353 leaves). Two levels hold 150 × 150 × 74 = 1.67M images. Beyond that, pick one:
  (a) a third level (19M: 42 sub-clusters × 42 leaves; 104M: 97 × 97); (b) sampled interiors
  (11,100 images shown per cluster: 8.6% at 19M, 1.6% at 104M); (c) leaves of 860 / 4,614 images;
  (d) raise k to 1,000–14,000 and lose the 100–200 top level. MONET's size distribution at 2M has the
  same shape as BL's (Gini 0.20, max 3.6× median), so balance is not the problem, capacity is.

## Open questions for the owner

1. **k = 100 or 150?** Both are legible. 100 gives bigger, more distinct things; 150 gives smaller
   interiors. The wall has both.
2. **Is seed instability acceptable?** A rebuild with another seed moves a third of the boundaries.
   Fine for a shipped, pinned world; a problem if clusters are meant to be durable named places.
   EVoC cores (stable) could anchor names while e-means cells carry membership.
3. **Do we want the old BL geography at all?** centroid-umap throws it away. `umap-relaxed` keeps it
   (clusters move 0.14 units) at the price of weaker adjacency (56% vs 82%).
4. **Wilderness: feature or bug?** Play `world-v1-alt`. If roaming among stray groups is fun, a
   hybrid (EVoC cores as bright landmarks inside e-means cells) is the next thing to build.
5. **e-means or balanced Leiden?** Compare the two walls and the two bundles. Leiden needs a second
   look (more seeds, a resolution sweep, the balancing thresholds) before it is trusted.
6. **At MONET scale**: third level, sampled interiors, or bigger leaves? This is a game-design call,
   not a clustering one.

## Not done / not verified

- No run above 2M rows; all 19M / 104M figures are extrapolations.
- Timings were taken on a saturated machine; e-means vs Lloyd ratios (4–10× in CPU-seconds) are steadier than the seconds.
- Lloyd at full 1,152-d was started and skipped (too slow under load); the PCA check uses e-means.
- HDBSCAN-on-UMAP not run. Leiden: two seeds at resolution 4, one run at 1; the balanced variant was run once and its own seed stability was not measured. EVoC `noise_level` not swept
  (one run at 0.0 was stopped to stay inside the CPU cap).
- Zero-shot names are suggestions from a 172-phrase list, checked by eye on the wall, not validated.
- Sightlines are ray casts against spheres / ellipsoids from 80 random viewpoints, not a renderer.
- The bundles were schema-checked and their images viewed, but not loaded by a prototype.
- No MONET world bundle; no interiors built on MONET / OpenAlex.

## Files

| file | content |
| --- | --- |
| `methods.json` | every arm: sizes, Gini, cohesion, neighbour preservation, cluster positions, seed stability, prep (PCA) |
| `noise-evoc_s1_L4.json` | noise description + five handlings |
| `sheets-<labels>.json` | per cluster: representative rows per strategy, coverage, zero-shot names, cohesion |
| `layout-<labels>.json` | 5 layouts × 4 shapes × 3 sizes: metrics + geometry (pos, radius, axes, rot, blob) |
| `interiors-<labels>.json` | per cluster: grid sweep, chosen grid, leaf stats, preservation, timings |
| `scale-<ds>.json`, `scale-extrapolation.json` | 2M runs, OpenAlex ground truth, extrapolations |
| `index-extra.json` | gallery overview text + recommended config |

All are copied to `gsv:/data2/hunt-lab/cluster/figures/json/` (served at
`/hunt-lab/data/cluster/figures/json/`) by `pipeline/cluster/publish.py`, with `index.json` listing what exists.
Contact-sheet images: `/data2/hunt-lab/cluster/figures/sheets/<labels>/<id>-<strategy>.webp`;
noise sheets: `figures/noise/evoc_s1_L4/`.

Gallery source (served copy lives at `~/.agent/hunt-lab/cluster-gallery/`): `gallery-src/`.

## Leiden over centroids and global interiors (2026-11-12, follow-up to ruler F4)

Bundle: `/data2/hunt-lab/cluster/world-v1-cleiden/` (key `4` in the cluster prototype). The ruler's F4
page found, on OpenAlex and MONET at 4M, that Leiden over fine centroids keeps more neighbours than
e-means at 150 containers and that global positions match a fresh per-container UMAP. This repeats
both on BL 1.08M. Build: `pipeline/cluster/run_worlds.sh cleiden`, then `centroid_layer.py`.

**Containers** (share of the exact 15 nearest in the query's container, 20,000 queries):

| method | k | share | sizes min / median / max | Gini |
| --- | ---: | ---: | --- | ---: |
| e-means | 150 | 68.1% | 2,584 / 6,790 / 20,768 | 0.20 |
| **Leiden over 2,048 centroids, seed 1** | 153 | **70.8%** | 1,863 / 6,744 / 17,633 | 0.27 |
| Leiden over 2,048 centroids, seed 2 | 150 | 71.4% | 1,969 / 6,723 / 20,210 | 0.26 |
| balanced Leiden over points (world-v1-leiden) | 171 | 75.0% | 1,161 / 6,236 / 12,079 | 0.23 |

The lead over e-means is +2.7 to +3.3 points, smaller than F4's +8.0 (OpenAlex) and +5.9 (MONET).
BL has one centroid per 528 images here, as in F4. Run time 18 s on CPU including the e-means fit.

**Interiors** (the same 153 containers; 1,000 sampled members each; truth = exact cosine among the
members in the centred 1,152-d space; score = share of the true 15 found among the 15 nearest in 3D;
mean over containers; difference to the fresh UMAP with a 95% interval over containers):

| interior coordinates | score | vs fresh UMAP | images in leaves > 300 | largest leaf |
| --- | ---: | --- | ---: | ---: |
| fresh 3D UMAP per container (what world-v1 does) | 26.0% | | 6% | 771 |
| existing BL map (UMAP, min_dist 0, uncentred vectors) | 14.0% | −12.0 ± 0.7 | 72% | 7,690 |
| grid track's fresh global UMAP, min_dist 0 / 0.3 / 0.6 | 12.7 / 11.7 / 9.9% | −13.3 / −14.3 / −16.1 | 72 / 61 / 50% | 8,116 / 3,497 / 2,205 |
| 65,536-centroid layer, centroids at member means in the BL map (**bundle**) | 21.3% | −4.8 ± 0.4 | 72% | 6,975 |
| centroid layer, centroids at member means in the fresh global UMAP (min_dist 0.3) | 21.5% | −4.5 ± 0.4 | 65% | 4,660 |
| centroid layer, centroids laid out by their own global 3D UMAP | 21.6% | −4.4 ± 0.4 | 69% | 5,659 |

- A plain global map is 12 to 16 points worse inside a container than a fresh UMAP. This matches F4's
  network-alone row (about −10).
- The fine centroid layer recovers most of it, but not all: −4.4 to −4.8 points on BL, where F4 measured
  a tie. Not the same construction: F4's centroids were projected through a trained network and there
  were 262K of them for 4M points (15 each; here 16.5 each).
- Where the centroids sit hardly matters (21.3 to 21.6%), so the existing BL geography can be kept.
- Rescaled global positions are clumpy at the leaf grid: 65 to 72% of images sit in leaves of more than
  300, against 6% for a fresh UMAP. The grid track's equal-mass blend is the known remedy; not tried here.
- Cost: centroid layer 5 min (e-means 65,536 centroids) + 30 s placement for all 1.08M images, against
  98 s wall on 8 workers for 153 per-container UMAPs. At BL size the fresh UMAPs are not the expensive part.
- Not done: seeds for the interiors, other centroid counts, a second home, equal-mass blending, any
  judgment of how it plays.

JSON: `interiors-cleiden_f2048_k150_s1{,-umap,-global-old,-global-md00,-global-md03,-global-md06,-layer-umap,-layer-mean-old,-layer-mean-md03}.json`
(the untagged file is the bundle).

**Flyable interior variants** (same 153 containers and top level; prototype keys 4 / 5 / 6):

| bundle | interior | score | images in leaves > 300 | largest leaf | atlas |
| --- | --- | ---: | ---: | ---: | ---: |
| `world-v1-cleiden` (4) | centroid-layer global positions, rescaled | 21.3% | 72% | 6,975 | 58.9 MB |
| `world-v1-cleiden-umap` (5) | fresh 3D UMAP per container | 26.0% | 6% | 771 | 94.6 MB |
| `world-v1-cleiden-blend` (6) | global positions blended half-way to equal mass (per-axis rank, α 0.5) | 21.1% | 34% | 2,322 | 81.5 MB |

**Second-stage refinement on CPU** (2026-11-12). Each container's members start at their global
positions and a short UMAP of the members only (15 neighbours, min_dist 0.1) runs for a fixed number
of epochs. Same score and containers as above; "axis agreement" is the mean rank correlation, axis by
axis, between a member's global and final interior coordinate (0 = unrelated orientation).

| interior | score | vs fresh UMAP | images in leaves > 300 | largest leaf | axis agreement | wall, 8 workers |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| global positions (key 4) | 21.3% | −4.8 ± 0.4 | 72% | 6,975 | 1 | 21 s |
| refined, 20 epochs | 19.3% | −6.7 ± 0.2 | 7% | 654 | 0.67 | 39 s |
| refined, 50 epochs | 22.7% | −3.3 ± 0.2 | 6% | 832 | 0.63 | 42 s |
| **refined, 200 epochs** (`world-v1-cleiden-refine`, key 7) | 25.4% | −0.6 ± 0.1 | 5% | 623 | 0.58 | 67 s |
| fresh UMAP (key 5) | 26.0% | | 6% | 771 | −0.01 | 98–140 s |

Clumping is gone after 20 epochs; the neighbour score needs about 200. The refined interior keeps the
global orientation (0.58) where a fresh UMAP has none. Not measured: seeds, whether a new image can
be placed into a refined interior, cost at MONET container sizes (650K members).

## Hull shapes in the original map (2026-11-17)

Owner asked for convex hulls as cluster shapes and for the original UMAP under the clusters. Result: a cluster is
not a convex region of the existing BL 3D UMAP (umap 0.6.0, min_dist 0). The hull of all of a cluster's members has
a median purity of 1.3–1.7% (share of the images inside it that are its own), and 97–98% of all images lie inside
three or more such hulls, for e-means 150, balanced Leiden 171 and Leiden over centroids 153 alike. Half of a
cluster's members sit within 0.021 of its densest spot (map width 1) and 90% within 0.10: a tight knot and a long
tail. The prototype therefore draws the hull of the densest 30% of each cluster (purity 53–76%, half of all images
in no hull). Table, sidecar format and what was built: `visualizer/world3d/README.md`, section dated 2026-11-17;
`pipeline/world3d/build_map.py`. A non-convex shape (the cluster's majority voxels of the 160³ grid) was not built;
the prototype's fine-grid layer coloured by cluster shows what it would look like.

## Leiden grain sweep and the 65,536-centroid world (2026-11-18)

**Sweep** (`leiden-sweep/summary.json`, one JSON per arm and seed). Leiden (CPM, balanced, target 150) over finer and
finer units of the BL 1,080,814 images: e-means centroids at 2,048 / 8,192 / 32,768, the 65,536 centroids of the
centroid layer, and every image. Neighbour share = share of the exact 15 nearest in the query's container (20,000
queries, as above). Seed ARI is between the two seeds' labellings. Time is the whole arm per seed (e-means fit and
graph included); Leiden alone in brackets.

| units | images per unit | k (seed 1 / 2) | neighbour share (seed 1 / 2) | Gini (seed 1 / 2) | seed ARI | time per seed (Leiden) |
| --- | ---: | --- | --- | --- | ---: | --- |
| 2,048 centroids | 528 | 153 / 150 | 70.8 / 71.4% | 0.27 / 0.26 | 0.52 | 73 / 78 s (0.4 / 0.2 s) |
| 8,192 centroids | 132 | 150 / 148 | 72.8 / 73.5% | 0.23 / 0.26 | 0.50 | 251 / 230 s (4.3 / 2.2 s) |
| 32,768 centroids (32,749 used) | 33 | 149 / 145 | 74.0 / 74.2% | 0.24 / 0.25 | 0.48 | 268 / 139 s (3.9 / 3.0 s) |
| **65,536 layer centroids** | 16.5 | 145 / 145 | **75.5 / 76.1%** | 0.26 / 0.29 | **0.69** | 79 / 66 s (8.3 / 8.6 s) |
| every image | 1 | 146 / 152 | 79.9 / 78.7% | 0.29 / 0.29 | 0.64 | 4,230 / 2,574 s (510 / 445 s) |

Finer units keep more neighbours together, 1 to 2 points per step, and every image is 3 to 4 points above the
65,536 layer at about 40 to 55 times the time. The 65,536 arm reuses the centroid layer's existing fit, so it is the
cheapest of the fine arms and the most stable across seeds (ARI 0.69 against 0.48 to 0.64).

**The 65K world** (`world-v2-cleiden65k`, key `8` in the cluster prototype; bundle `gsv:/data2/hunt-lab/cluster/world-v2-cleiden65k/`).
Leiden over the 65,536 layer centroids, seed 1, 145 containers, interiors refined from global positions by a
200-epoch UMAP per container, the same recipe as world 7 (`world-v1-cleiden-refine`). Built by
`pipeline/cluster/run_world65k.sh` (finished 2026-11-17 10:24 PM Eastern), named by `pipeline/naming` with
claude-haiku-5.5 through OpenRouter (145 names, $0.044, 46 s). Interiors, same score as the refinement table above
(`interiors-cleiden_f65536_k150_s1-refine-e200.json`; mean over containers):

| | world 7 (2,048 centroids, 153 containers) | world 8 (65,536 centroids, 145 containers) |
| --- | ---: | ---: |
| containers: neighbour share | 70.8% | 75.5% |
| container sizes min / median / max | 1,863 / 6,744 / 17,633 | 2,115 / 7,259 / 17,260 |
| interior score (true 15 among 15 nearest in 3D, global truth) | 25.4% | 29.4% |
| same, truth among the 1,000 sampled members | 31.2% | 35.5% |
| a true neighbour in the same or an adjacent leaf | 91.5% | 91.5% |
| images in leaves over 300 / largest leaf | 5.0% / 623 | 3.4% / 630 |
| leaves / leaves under 8 images | 18,566 / 3,799 | 18,742 / 3,119 |
| landmark coherence in 3D | 82.7% | 80.4% |
| interior build wall (workers) | 86 s (8) | 188 s (6) |

Checked on studio (Chrome on Metal, 2026-11-18): 145 clusters at the top, 60 fps at the top and inside, entering
the largest (17,260 images, 380 leaves) and the median container both reach the inside state, signposts and the
aimed name plate draw, the inside header lists the places inside. No console errors (one 404 for `favicon.ico`).
Screenshots `gsv:/data2/hunt-lab/cluster/shots/cleiden65k/`. The default world is still 7; the owner has not flown
world 8 yet.
