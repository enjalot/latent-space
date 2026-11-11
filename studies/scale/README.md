# Scale study: what grid choices look like from 1M to 104M points

Substrates and how to load them: `gsv:/data2/hunt-lab/scale/README.md`
(`http://gsv.local:8800/hunt-lab/data/scale/README.md`). Previews:
`http://gsv.local:8800/hunt-lab/data/scale/previews/`.

Files here:

- `occupancy.json` — per dataset × grid G ∈ {8,10,12,16,20,24,32,40,64,80,160} (+512 for
  monet-104m): occupied cells, points per occupied cell (min/median/mean/p90/p99/max),
  share of occupied cells with <10 points, share of points in such cells, cells with ≥10
  points, Gini of occupied-cell counts, largest cell's share of all points; plus cross-checks.
- `occupancy_table.md` — the same as one markdown table (all datasets in one table).
- `frame_sensitivity.json` — the same statistics at G=16/32 when the frame is fitted on
  0.1–99.9 / 0.5–99.5 / 1–99 / 2.5–97.5 percentiles.

Method: every layout is normalised to a cube with the game's own rule (per-axis 0.1–99.9
percentile, 2% pad, cubified, clipped), then binned into G³ cells. All counts come from
the full coordinate arrays (no sampling). Cross-checks: BL coarse grids from integer
division of the 160³ `row_to_voxel.bin` voxels give identical occupied counts for
G ∈ {8,10,16,20,32,40,80}; MONET-104M at 512³ gives 1,395,579 occupied voxels / max 77,917
vs 1,395,664 / 77,597 in the release audit (frame recomputed, 0.006% apart).

## Headline numbers (cells with ≥10 points = blocks that survive the "<10 gives to neighbours" rule)

| dataset | N | G=8 | G=12 | G=16 | G=24 | G=32 | G=64 | G=160 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| bl-1m | 1.08M | 165 | 314 | 468 | 790 | 1,067 | 2,237 | 8,704 |
| monet-2m | 2M | 96 | 209 | 364 | 726 | 1,129 | 2,110 | 4,999 |
| monet-19m | 19.3M | 122 | 272 | 508 | 1,162 | 2,138 | 7,028 | 14,307 |
| monet-104m | 103.8M | 141 | 333 | 657 | 1,654 | 3,139 | 13,625 | 56,443 |
| openalex-2m (std frame) | 2M | 42 | 79 | 131 | 284 | 510 | 2,000 | 8,435 |
| openalex-2m (tight frame) | 2M | 183 | 450 | 833 | 1,809 | 3,056 | 8,624 | 29,500 |
| openalex-24m (std frame) | 24.26M | 49 | 95 | 158 | 351 | 675 | 3,349 | 24,417 |
| openalex-24m (tight frame) | 24.26M | 224 | 579 | 1,147 | 2,982 | 5,925 | 25,239 | 102,043 |

Largest single cell (points):

| dataset | G=8 | G=16 | G=32 | G=64 | G=160 |
| --- | ---: | ---: | ---: | ---: | ---: |
| bl-1m | 140,750 (13.0%) | 70,286 | 30,632 | 8,634 | 3,129 |
| monet-2m | 122,664 (6.1%) | 48,199 | 34,572 | 13,921 | 4,012 |
| monet-104m | 6,363,077 (6.1%) | 2,474,984 | 1,802,417 | 738,871 | 210,290 |
| openalex-2m (tight) | 73,923 (3.7%) | 27,785 | 14,590 | 7,222 | 7,097 |
| openalex-24m (tight) | 898,190 (3.7%) | 336,513 | 178,504 | 88,604 | 84,774 |

(OpenAlex tight-frame maxima at G≥64 are the pile of clipped points on the cube faces, not a real dense region.)

## Findings

1. **The number of surviving top-level blocks is set by G, not by N.** From 1M (BL) to 104M
   (MONET), and on OpenAlex in its tight frame, the count of ≥10-point cells at G=8 stays between 96 and 224, and at G=16 between
   364 and 1,147. A coarse top level of G≈8–12 gives a 100–600 block world on every dataset;
   what grows with N is what is *inside* a block.
2. **Block contents are extremely unequal, and get more unequal with scale.** Gini of
   occupied-cell counts at G=16: BL 0.86, MONET-2M 0.78, MONET-19M 0.84, MONET-104M 0.87; at
   G=64: 0.80 / 0.93 / 0.96 / 0.97. At 104M and G=8 the median occupied cell holds 11,368 images
   and the largest 6.36M; at G=32 the largest still holds 1.80M. A per-block UMAP therefore
   ranges from tens of points to millions: the biggest blocks need a cap, a sample, or a
   further split, at any G that keeps the top level small.
3. **The <10-point rule removes many cells but almost no points.** Share of occupied cells
   under 10 points at G=16: BL 9.7%, MONET-104M 30.5%, OpenAlex-tight 29.7%; share of points
   in them: 0.024%, 0.001%, 0.056%. Even at G=160 it is 1.8% (BL), 0.4% (MONET-104M) and 12.5%
   (OpenAlex-2M tight). The merge rule is cheap in points on the coarse level; it only starts to
   bite when the grid is fine relative to N.
4. **Finer grids mostly add dust on parametric layouts.** MONET-104M: G=32 → 64 → 160 raises
   occupied cells 5,244 → 27,649 → 211,517, but the median cell falls 23 → 9 → 3 points. The
   MONET and OpenAlex layouts (neural heads) are filamentary: a few very dense strands and a
   thin halo. BL (classic UMAP) keeps a median of 17 even at 160³.
5. **The frame matters as much as G for OpenAlex.** A few far-out islands stretch the standard
   frame; G=16 has 165 occupied cells in the standard frame and 1,185 in the 1–99 percentile
   frame (1.58% of points clipped to the faces). BL and MONET move far less (BL 518 → 661,
   MONET-2M 561 → 655). A world builder for a new dataset needs an outlier-robust frame or the
   top-level grid is mostly empty space.
6. **Sampling down preserves the coarse picture.** MONET-2M (a 10% sample of the pool) has 96
   / 364 / 1,129 surviving cells at G=8/16/32 against 122 / 508 / 2,138 for the 19.3M pool:
   a 2M preview under-counts thin regions but shows the same dense structure, so parameter
   sweeps on 2M are a fair preview of the top level (not of block interiors).

## Not done / caveats

- No new UMAP was fitted. MONET and OpenAlex coordinates come from existing parametric heads;
  OpenAlex 3D keeps field / subfield / topic 15-NN vote accuracy of 59% / 36% / 23% on the 2M
  sample (majority baselines 17% / 3.5% / 0.7%), i.e. coarse topical structure, weak fine
  structure. MONET's layout was not re-scored here (release receipt: 88–90% reception).
- Gini is over occupied cells only. Statistics use axis-aligned cells in one fixed frame; no
  rotation or offset sensitivity was measured beyond the percentile sweep.
- `openalex-24m` is the whole candidate pool through the same head (trained on 12M of those rows); no PCA copy was made for it.
