# Text worlds: the WORLDS track (2026-11-27)

Code `pipeline/textworld/`. Data `gsv:/data2/hunt-lab/text/worlds/` (README there; served at
`http://gsv.local:8800/hunt-lab/data/text/worlds/`). CPU only, 8 threads. Nothing was rendered: this track makes data, no pages.

## What exists

| | OpenAlex | Wikipedia |
| --- | --- | --- |
| rows | 18,273,675 works | 4,000,000 passages (uniform sample of 41,969,857, seed 20261127) |
| hierarchy | `openalex/hierarchy/` | `wikipedia/hierarchy/` |
| containers (`top`) | 139 | 143 |
| sub-containers (`sub`) | 1,662 (median 9,979 works) | 1,852 (median 1,903 passages) |
| fine nodes (`fine`) | 31,445 (median 507) | 15,055 (median 228) |
| world, about 75 per leaf | `world-openalex-v1`: 243,667 leaves | `world-wikipedia-v1`: 53,414 leaves |
| world, about 350 per leaf | `world-openalex-v1-leaf350`: 54,570 leaves | `world-wikipedia-v1-leaf350`: 16,377 leaves |

Schema: `HIERARCHY-SCHEMA.md` and `WORLD-FORMAT.md` in the data directory. Result JSON copied here: `*-hierarchy-meta.json`,
`wikipedia-scores.json`, `wikipedia-cut.json`, `<bundle>-sizes.json`, `<bundle>-displacement.json`, `leaf-sweep/`.

## OpenAlex hierarchy: choices and checks

- **Level-1 cut: D-map-bal** (139), not L-skel-cos (152). From the s5b scores: true-15 76.9 against 76.6, home 97.8% against 93.3%,
  Gini 0.216 against 0.253, smallest container 38K against 24K. L-skel-cos has more one-piece shells (19.1% against 11.5%) and is the
  cut stored in the Lance table, so the Lance `container` / `subcontainer` columns do not match this hierarchy's ids.
- **Minimum-size merge** (E3's rule: under 0.3 x the mean, 2,738 works, joins the nearest centre in the same container):
  340 of 2,002 sub-containers merged, leaving 1,662; smallest now 2,755 works (was 59).
- **Fine level: the 2^15 tree nodes, split at sub-container boundaries.** Nesting of candidates in the (merged) sub-containers:

  | candidate | works in the node's majority sub-container | nodes wholly inside one | nodes under 80% inside |
  | --- | ---: | ---: | ---: |
  | 2^15 tree nodes (median 489 works) | 99.55% | 97.4% | 1.2% |
  | 16,384 micro-cells (median 879), before the merge | 98.6% | 92.4% | 3.4% |

  Both nest well but not exactly. The 2^15 nodes are clusters in vector space; the micro-cells are cut on map position.
  Splitting the 2^15 nodes at the boundaries gives 33,414 pieces; the 1,969 under 100 works join the most similar piece of the
  same sub-container: 31,445 fine nodes, 100 / 507 / 4,632 works. Cohesion (cosine of a 2^20 centroid to its fine mean) 0.832
  against 0.833 unsplit, so the split costs nothing. The 2^20 centroids (median 9 works) stay below as map nodes only.
- Cone: norm of the mean vector 0.36 (measured on the 2^20 centroids weighted by works), slightly over the 0.3 line. The existing
  map and clusters were built uncentred and were not rebuilt; mean vectors are stored uncentred with the global mean beside them.
- Titles for all rows (1.57 GB, 4,626 empty). No abstracts on this machine.

## Wikipedia hierarchy: recipe and scores

Recipe (`wiki_hierarchy.py`, following `pipeline/cluster/centroid_layer.py` and s5b): cone 0.149, so not centred; 65,536 fine
centroids by faiss e-means (spherical, 2 epochs, 384-d; 65,526 live); 3D UMAP of the centroids; each passage placed among its 15
nearest centroids; containers = mass-weighted 3D k-means of the centroids on the map, k = 150, map-aware balance (143);
sub-containers = 3D k-means inside each container plus the minimum-size merge (2,005 to 1,852); fine = spherical k-means of the
centroid vectors inside each sub-container at about 250 passages, parts under 50 merged (15,055).

4,096 held-out query passages (and 4,096 member passages), exact neighbours among the 4,000,000:

| level | k | true-15 held-out | true-15 member | home | one piece | fill | Gini |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| top | 143 | 66.9 | 68.3 | 96.3 | 67.1% | 7.78% | 0.218 |
| sub | 1,852 | 49.5 | 50.4 | 93.9 | 33.8% | 3.50% | 0.293 |
| fine | 15,055 | 37.7 | 38.4 | 58.8 | | | 0.345 |

Same measures elsewhere at about 150 containers: OpenAlex 76.9 true-15, 97.8 home, 11.5% one piece; MONET 88 to 89 true-15.
Wikipedia keeps fewer neighbours inside a container, and has the best-shaped containers of the two text sets.
Cost: e-means 28 min, the nearest-15-centroid lookup 21 min (run twice because 10 centroids were empty), everything else under 3 min.
Not done: the other 37.97M passages (they can be assigned through `centroid.emeans.f32.npy` without re-clustering); the map's own
neighbour score; other seeds.

## World bundles

Flat worlds in the `world-monet-v1-e3dbal-flat` format: sub-containers are the top-level shapes, each with a cuboid shrink-wrap
shell (the prototype's `build_shapes.py` and `build_hull.py`, run unchanged against this data root), a spaced layout (the
prototype's `spacing.js` cartogram, run in node, stored as `tilesLayout`), and an interior of leaves. Picture steps are skipped:
no atlases, mosaics or refs, and `thumbs: null`.

A leaf is cut inside one fine node by an equal-count split on map position, so a leaf has one fine name and sizes are tight
(OpenAlex at 75: 56 / 75 / 112). A first cut by plain k-means gave 1 to 814 works per leaf at a target of 100 and was dropped.

| bundle | leaves | per sub-container (median / max) | grid (median / max) | bytes before flight | bytes per entered sub-container (median / max) | leaves in their own cell |
| --- | ---: | --- | --- | ---: | --- | ---: |
| world-openalex-v1 (75) | 243,667 | 133 / 597 | 10 / 16 | 4,835,570 | 116,868 / 528,283 | 11% |
| world-openalex-v1-leaf350 | 54,570 | 30 / 132 | 6 / 10 | 2,684,661 | 103,740 / 465,870 | 39% |
| world-wikipedia-v1 (75) | 53,414 | 25 / 135 | 6 / 10 | 2,615,218 | 21,733 / 115,849 | 56% |
| world-wikipedia-v1-leaf350 | 16,377 | 8 / 41 | 4 / 8 | 1,679,678 | 19,926 / 106,142 | 70% |

Bytes before flight = top.json, shells, voxel shapes, hulls and names as gzip copies (80% of it is the shells). Bytes per
entered sub-container = its json plus its bin (10 bytes per row: row id and position). **No text is in these numbers.**
Leaf-size sweep without building (`leaf-sweep/`): OpenAlex 54,570 / 182,604 / 243,667 / 365,437 leaves at 350 / 100 / 75 / 50;
Wikipedia 16,377 / 40,432 / 53,414 / 80,021.

**Recommended leaf size: about 75.** A leaf is then a list a person can read (75 titles), each sub-container has enough leaves
for its shell to have a shape (OpenAlex 132 shell cubes per shell against 38; Wikipedia 29 against about 9), and the cost is
2.2 MB more before flight on OpenAlex and 13 KB more json per entered sub-container (2 KB gzipped). 50 gives 365K leaves and
grids up to 20 for no gain in reading.

Things the other tracks should know:
- **OpenAlex interiors are crowded.** The map is a thin folded sheet, so in a sub-container's own cube the works sit in few grid
  cells: at 75 per leaf only 11% of leaves get the cell of their own works; the rest are pushed to the nearest free cell (1.15
  cells on average, at most 4). The leaf's `cell` is where to draw; a row's `xyz` is its true map position. Wikipedia: 56%.
- The Wikipedia sample makes small sub-containers (median 1,903 passages, 25 leaves). With all 42M passages they would be ten
  times larger, like OpenAlex's.
- Spaced layout scale: OpenAlex 5.24, Wikipedia 3.15 (MONET flat 2.59), with no shell surfaces overlapping.
- Not checked: no bundle was loaded in the prototype or drawn. The loader will need `thumbs: null` handled and its data root
  pointed at `/hunt-lab/data/text/worlds/`.
