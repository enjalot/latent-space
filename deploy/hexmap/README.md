# deploy/hexmap: what the hexagon map would send to R2 (nothing is sent from here)

The page (`visualizer/hexmap/`) is static and is configured by its own `config.js` (`dataRoot`, `rewrite`; see
`visualizer/hexmap/config.example-r2.js` and `deploy.sh`). The data are bundles (`docs/hexmap-format.md`) plus the
thumbnail stores they name. Plan, numbers and the licence review: `studies/map2d/RELEASE.md`.

```bash
python3 deploy/hexmap/plan.py --data-root <folder holding the bundles> --served-prefix /hunt-lab/data/ \
    --on-r2 /hunt-lab/data/monet-thumbs128/ monet104-base monet104-plus8 --json plan.json
```

Counts every object a bundle needs (cells, atlas sheets, member shards, baked files, per-picture files) and the stores
it names (relative URLs from the bundle folder; absolute ones under `--served-prefix`), the monthly cost at USD 0.015
per GB-month, and every object over 256 MiB (there should be none in a `hexmap-2` bundle). Reads local files only.
