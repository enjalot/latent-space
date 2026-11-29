# Local-surgery worlds

Turning a finished local-surgery run (new image collections added to the MONET 19.3M map without rebuilding it) into a world
the cluster prototype can fly. The method itself lives in `latent-basemap` (`experiments/local_surgery_20261123/`).

## Build a world

```
python surgery_world.py --state /data2/latent-basemap-research/local-surgery-20261123/r6_outskirts/forward_end_state \
                        --dst surgery-r6-e3dbal-flat --names-from surgery-r5-seq-e3dbal-flat
```

`surgery_world.py` is the one builder. Its header documents the stages (`place`, `rooms`, `joined`, `top`, `aux`, `tiles`,
`compare`), the placement rule (round 6: near-novel collections dock beside their nearest base rooms, far-novel ones sit on
islands outside the map, every base room stays exactly where it was) and the inputs. The world it writes holds:

- every base cluster, with the arriving images that joined it added to the leaf they were placed in;
- one new room per room the run cut for the arriving collections, with interiors from `interior.py`;
- one thumbnail blob per arriving collection, in the world's folder;
- a stored layout marked `pinned`, which the page uses whatever its spacing knobs say;
- shapes, shells, names, picture tiles for both budgets, and the experiment groups (original, with new arrivals, new rooms,
  per collection) the prototype's experiment controls read.

On gsv a full build of the seven-collection run takes about 25 minutes, most of it thumbnails and picture tiles.

| file | what it is |
| --- | --- |
| `surgery_world.py` | the builder |
| `surgery_datasets.py` | the arriving collections: thumbnail shard ids, names, licence flag, image-path tables |
| `interior.py` | interior of a new room: UMAP of its vectors, equal-mass blend, leaves of about 74 images |
| `surgery_joined_world.py` | the joined-images step alone, for a world a round builder made (superseded by `surgery_world.py`'s `joined` stage) |
| `pipeline/world3d/build_experiment.py` | the experiment groups |
| `experiments/explainers/surgery-view/` | a standalone 3D page that diffs a map before and after an update |

## Things to know

- **Names of new rooms cost nothing here.** Collections whose licence forbids sending images to an API (RxRx1, RxRx3, Galaxy
  Zoo 2) are named from their own labels. The others take the name an earlier world gave the room sharing most images
  (`--names-from`); with no earlier world they are numbered. Fresh names need a run of `pipeline/naming`.
- **Paths are this machine's**: `/data2/hunt-lab/cluster`, `/data2/latent-basemap-research/local-surgery-20261123`,
  `~/code/latent-basemap` (for the overlap-removal routine). Imports between these files are relative to the file.
- **The base world's files are never changed.** A base cluster that gains images is rewritten in the new world's folder; the
  rest are symlinks.

## `surgery_rounds/`: the record

The builders each round of the campaign used, kept because the campaign reports cite them and because they are how
`surgery_world.py`'s output was checked. They are a chain (`r6` imports `r5`, `r4_d4`, `r2_b6_bl`), they leave the joined
images out, they append to the base world's shape and tile files by hand, and their `--stage viewer` copies the deployed
prototype and patches its `world.js` by text replacement. None of that is needed any more. The `*_screenshots.mjs` files are
the Playwright checks each round ran against its dedicated viewer.
