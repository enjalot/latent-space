# Local-surgery worlds

Code from the local-surgery campaign (adding new image collections to the MONET 19.3M map without rebuilding it), merged
from branch `surgery-20261123` on 2026-11-27. The method itself lives in `latent-basemap`
(`experiments/local_surgery_20261123/`); what is here turns a finished campaign run into a world the cluster prototype can fly.

## What to use

| file | what it does |
| --- | --- |
| `surgery_datasets.py` | The seven arriving collections: thumbnail shard ids, names, licence flag, image-path tables. One home for all builders. |
| `interior.py` | Reusable interior builder for a new room (UMAP of its vectors, equal-mass blend, leaves of about 74 images). |
| `r6_outskirts_hunt_world.py` | The newest world builder (round 6: far-novel rooms placed at the map's outskirts). Stages: `place`, `build`, `viewer`. |
| `r5_seq_hunt_world.py` | Round 5 builder (new rooms where the campaign placed them, balanced room sizes). The world on the prototype's list starts from this one. |
| `surgery_joined_world.py` | Adds the arriving images that joined **existing** rooms to those rooms. The round builders leave them out (they symlink every original cluster unchanged). Run it after a round builder. |
| `proto/cluster/build_experiment.py` | Writes the groups (original, with new arrivals, new rooms, per collection) that the prototype's experiment controls read. |
| `proto/cluster/surgery-view/` | A small standalone 3D page that diffs a map before and after an update. |

To make the world on the prototype's list from a campaign end state:

```
python r5_seq_hunt_world.py --stage place && python r5_seq_hunt_world.py --stage build
python surgery_joined_world.py
python ../../proto/cluster/build_experiment.py surgery-r5-joined-e3dbal-flat --base world-monet-v1-e3dbal-flat
```

## Things to know

- **The round builders are a chain, not alternatives.** `r6` imports from `r5`, `r4_d4` and `r2_b6_bl`; `r5` from `r4_d4` and
  `r2_b6_bl`. `r2_b6_*`, `r3_c7_*` and `r4_d4_*` are kept because later rounds import them and because the campaign reports
  cite them. They have not been folded into one builder.
- **Names of new rooms are inherited across rounds.** `r5` and `r6` reuse the names earlier rounds paid for by matching
  rooms on shared images, so a fresh machine needs the earlier worlds on disk (or a naming run).
- **`--stage viewer` is legacy.** It copies the deployed prototype and patches its `world.js` by text replacement to make a
  dedicated viewer per round. The prototype now opens any world by `#world=<name>` and reads a world's own thumbnail blobs,
  so that stage is not needed; it is left in place and untouched.
- **Paths are this machine's.** Data roots (`/data2/hunt-lab/cluster`, `/data2/latent-basemap-research/local-surgery-20261123`)
  and `~/code/latent-basemap` are hard-coded. Imports between these files are relative to the file.
- **Non-commercial collections** (RxRx1, RxRx3, Galaxy Zoo 2) are named from their own labels and never sent to a naming API.
- The `*_screenshots.mjs` files are the Playwright checks each round ran against its dedicated viewer.
