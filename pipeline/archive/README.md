# pipeline/archive — campaign scripts kept as a record

These ran once, on the workstation gsv, to produce results recorded in `studies/`. They are kept so the record can be
read next to the code that made it; they are **not maintained**, still name gsv's paths (`/data2/...`, `~/code/...`),
and are not expected to run elsewhere (or here: they were moved one folder deeper, so their relative imports of
`pipeline/cluster/` no longer resolve). The maintained pipelines read every path from `configs/world3d.toml`.

| folder | what it was | record |
| --- | --- | --- |
| `surgery_rounds/` | the local-surgery campaign, rounds r2 to r6 and the s4 pages: arrivals, hunt worlds, screenshots | `pipeline/cluster/README-surgery.md`, `studies/cluster/` |
| `grid/` | builders of the GRID track, the design that lost the comparison (its viewer is `experiments/grid/`) | `studies/grid/` |
| `cluster-article/`, `grid-article/` | data for the two published articles on the cluster and grid tracks | `studies/cluster-article/`, `studies/grid-article/` |

The reusable steps they used (world builds, interiors, sidecars, surgery) are in `pipeline/cluster/` and `pipeline/world3d/`.
