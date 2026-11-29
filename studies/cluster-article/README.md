# cluster-article — extra statistics for the Track CLUSTER companion article

Article: http://gsv.local:5201/ (moonshine still project at `gsv:/data2/hunt-lab/cluster-article/hunt-cluster`,
symlinked from `gsv:~/.agent/moonshine/hunt-cluster`; tmux `hunt-cluster-dev`).
Code: `pipeline/archive/cluster-article/` (python = `/data2/hunt-lab/cluster/venv/bin/python`, CPU only, 12 threads).
Everything here extends `studies/cluster/`; nothing there was modified.

| file | made by | content |
| --- | --- | --- |
| `bl-k-sweep.json` | `bl_extra.py` | BL 1.08M, e-means at k = 50/75/100/125/150/175/200/250/300: sizes, cohesion, neighbour preservation (study's 20K full-space queries), 3-seed ARI, and for each k the study's centroid-umap placement and the old-map placement with overlap, adjacency and ray-cast sightlines. k = 75/125/175/250 were fitted here (seeds 1-3); the rest reuse the study labels |
| `scale-extra-monet-2m.json`, `scale-extra-openalex-2m.json` | `scale_extra.py <ds>` | 2M substrates: e-means at k = 50/75/100/150/200/300 (75/100/200 fitted here) plus the study's Lloyd / two-level / EVoC labels: sizeList, cluster positions in the existing 3D layout, neighbour preservation (PCA-128 15-NN). OpenAlex: purity vs field/subfield/topic and per cluster top-3 fields, majority subfield and topic, 3 titles nearest the centroid. MONET: per-cluster source mix |
| `full-assign-monet-19m.json`, `full-assign-monet-104m.json`, `full-assign-openalex-24m.json` | `full_assign.py <name>` | every row of the full corpus streamed through the 2M sample's PCA-128 model and assigned to the nearest e-means centroid for each k: sizes at full N, wall and CPU seconds, OpenAlex purity on all 24.26M works. Centroids are from the 2M runs, not retrained |
| `monet-atlas.json` | `monet_atlas.py` | rows behind the MONET-2M k = 150 thumbnail atlas (16 density modes per cluster, 48 px) |

`build_assets.py` copies / trims these and the study JSON, contact sheets and three world-v1 interiors into the
article's `public/data/` (about 12 MB).

Labels and centroids: `gsv:/data2/hunt-lab/cluster-article/work/{bl,monet-2m,openalex-2m}/`. Logs: `gsv:/data2/hunt-lab/cluster-article/logs/`.

Not done: no e-means training above 2M rows (assignment only); Lloyd / two-level were not assigned at full size;
no interiors on MONET or OpenAlex; zero-shot names were not produced for the new k values.
