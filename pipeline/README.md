# pipeline — what builds the data

Three things a newcomer needs.

**1. Machine settings live in `configs/`, read by `pipeline/settings.py`.** No script names a path, host or tool of the
machine it runs on. Each pipeline family has one file of values:

| family | file | env prefix | used by |
| --- | --- | --- | --- |
| `world3d` | `configs/world3d.toml` | `WORLD3D_` | `cluster/`, `world3d/`, `naming/`, `scale/`, `render/`, `search/`, `experiments/explainers/*.py` |
| `text` | `configs/text.toml` | `TEXT_` | `textworld/`, `textnaming/`, `icons/`, `textpack/` |

```python
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # this folder
import settings; CFG = settings.load('world3d')                    # CFG.cluster, CFG.ruler_m ... (Paths), CFG.host (str)
```

`python3 pipeline/settings.py world3d show --check` prints every key, its value and whether the path exists; `get <key>`
prints one; shell drivers start with `eval "$(python3 ../settings.py world3d env)"`. The files hold the values of the
workstation the work was done on; copy one and change the values for your machine.

**2. Map configs are something else.** `pipeline/hexmap` (`python -m hexmap <step> --config map.toml`) reads a config that
describes *a map* (its collections, inputs, layout, naming): `configs/bl1m.toml`, `configs/monet104.toml`, schema in
`docs/hexmap-build.md`. It is loaded by `hexmap/config.py` and does not use `settings.py`.

**3. Overrides, last one wins:** the config file (or another one: `WORLD3D_CONFIG=<file>` / `--world3d-config <file>`,
`TEXT_CONFIG` / `--text-config`), then the environment (`WORLD3D_DATA=/srv/hunt`, `TEXT_PYTHON=...`), then the command
line (`--world3d-set data=/srv/hunt`, `--text-set key=value`). Values may name other keys (`cluster = "${data}/cluster"`),
so moving `data` moves everything under it.

Also here: `tests/` (the hexmap end-to-end test: `BASEMAP_ROOT=<latent-basemap checkout> python -m pytest pipeline/tests`),
`pyproject.toml` (the hexmap package's dependencies), and `archive/` (one-off campaign scripts kept as a record; they still
name gsv's paths and are not maintained).
