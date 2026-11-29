# grid-article: data behind the Track GRID moonshine article

Article: http://gsv.local:5200/ (project `gsv:/data2/hunt-lab/grid-article/hunt-grid`, symlinked from
`gsv:~/.agent/moonshine/hunt-grid`; README at `gsv:/data2/hunt-lab/grid-article/README.md`).

- `pipeline/archive/grid-article/build_data.py` packs block lists and interior samples for the figures (CPU, ~2 min).
- `pipeline/archive/grid-article/build_study.py` trims `studies/grid/*.json` into the article's `src/data/study.json`.
- `derived.json`: what was counted here beyond the grid study. `scale.<name>.rows[]` per G in
  {6,8,10,12,16,20,24,32,40,48}: occupied cells, blocks with >= 10, their median, point-weighted typical block,
  largest, images in cells under 10. New relative to `studies/grid/scale.json`: `openalex-24m` and `openalex-2m`
  in the tight (1-99 pct) frame, and `openalex-24m-std`. MONET rows reproduce the grid study
  (e.g. monet-104m G=12: 333 blocks, median 46,334, largest 3,036,956). `interior`: the four blocks shipped to the page.

Numbers the article states that are not in the grid study README: OpenAlex 24M tight frame has 92% of papers in
blocks over the two-level capacity (37,440) at G = 12 and 65% at G = 24; OpenAlex 2M tight has one block over at
G = 12 and none at G = 24; the per-block interior recipe results for blocks 99 and 62 under g <= 20 (block 99:
alpha 0 -> 12 leaves, largest 5,566; alpha 0.5 -> 281 leaves, mean 33; alpha 1 -> 753 leaves); four of the nine
built interiors at the g = 20 cap have mean leaves of 26 to 33 (from `world-v1/top.json`).
