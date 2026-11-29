# pipeline/textworld: text-world hierarchies and bundles

Builds the naming hierarchies (fine -> sub -> top) of the OpenAlex and Wikipedia text worlds (`oa_hierarchy.py`,
`wiki_hierarchy.py`, shared reader `hier.py`, text reader `rowtext.py`), the flat world bundles the 3D text viewer flies
through (`build_world.sh`: `text_world.py`, `shells.py`, `layout.mjs`, `sizes.py`), and the viewer's sidecars from the
naming and icons tracks (`build_names.py`, `build_icons.py`, `build_iconpicks.py`). Notes and numbers:
`studies/text/worlds/README.md`.

## Configuring the text pipelines

This section covers all four text folders: `textworld/`, `textnaming/`, `icons/` and `textpack/`. None of their
scripts contains a machine path. Every data root, input dataset, model store, interpreter and tool location is a key of
[`configs/text.toml`](../../configs/text.toml), read by [`pipeline/textsettings.py`](../textsettings.py). The values
in that file are the ones used on the workstation where the worlds were built.

- **Another machine:** copy `configs/text.toml`, edit the values and set `TEXT_CONFIG=/path/to/yours.toml`, or pass
  `--text-config <file>` to any script.
- **One value:** set `TEXT_<KEY>` in the environment (`TEXT_DATA=/srv/text` moves `worlds`, `naming`, `icons`, `pack`,
  `proto` and `render`, because they are written as `${data}/...`), or pass `--text-set key=value`. Precedence is
  file, then environment, then command line.
- **Check:** `python3 pipeline/textsettings.py show --check` prints every key, where its value came from and whether
  the path exists. `get <key>` prints one value. `env` prints `export TEXT_<KEY>=...` lines.
- **Python** scripts call `textsettings.load()`. Loading reads one file: it creates no folder and makes no network
  call. **Shell** drivers (`build_world.sh`, `run.sh`, `oa_stats.sh`, `textnaming/run_*.sh`) run
  `eval "$(python3 ../textsettings.py env)"`, so any `TEXT_*` already set in the environment wins over the file.
  **Node** scripts (`layout.mjs`, `textnaming/page/shot.cjs`) read `TEXT_<KEY>` and otherwise ask the module.
  Bootstrapping these needs a `python3` of at least 3.11 on `PATH` (for `tomllib`). The pipelines themselves run under
  `python` (the cluster venv: numpy, faiss-cpu, umap, pyarrow).
- **Keys:** `data`, `worlds`, `naming`, `icons`, `pack`, `proto`, `render`, `site` (written outputs); `openalex_search`,
  `ruler`, `openalex_pool`, `openalex24`, `wiki_chunks`, `wiki_dump`, `wiki_embeddings` (read-only inputs);
  `hf_home`, `ollama_models`, `ollama_url` (models); `python`, `basemap`, `nvm`, `basisu`, `icons_node`,
  `shots_node_modules`, `chromium`, `naming_page_url` (tools); `uv_cache`, `npm_cache`; `host` and `repo_label`, which
  only appear in the provenance lines of generated READMEs.
- **API keys** are never in the config. The hosted language-model calls (`textnaming/lm.py`, `icons/cost.py`) get the
  OpenRouter key through `pipeline/naming/llm.py`'s reader, which takes it from the environment or a `.env` file.

### Not portable without more work

- **Inputs that exist only on the build workstation.** The OpenAlex hierarchy, naming and icons read the OpenAlex
  search-map and ruler campaign artifacts (`openalex_search`, `ruler`), the DenseOn candidate pool (`openalex_pool`)
  and the 24M title / label stores (`openalex24`, made by `pipeline/scale`). None of these is published. The Wikipedia
  side needs the 20231101.en dump, its 120-token chunks and their MiniLM embeddings, laid out as 41 shards in the same
  row order. The dump is public; the chunks and embeddings come from the latent-data pipelines.
- **Code outside this repository.** `wiki_hierarchy.py layer` imports `experiments.openalex_windows_20261024` from a
  latent-basemap checkout (`basemap`). `wiki_hierarchy.py cut` imports `regroup_c18` / `regroup` from `pipeline/cluster`.
- **`shells.py`** runs `pipeline/world3d/build_shapes.py` and `build_hull.py` with their single `ROOT = Path(...)`
  line swapped for `worlds`. If those builders stop setting their root on such a line, the swap's assert fails and
  `shells.py` stops.
- **Services and fixed tools.** The local qwen arms need an ollama service (`ollama_url`, models in
  `ollama_models`). `shot.cjs` needs the naming page served at `naming_page_url` and a Playwright headless-shell build
  (`chromium`, which includes a build number). `run.sh` needs `systemd --user`. The `site` folder is where the study
  pages were served from on the LAN.
