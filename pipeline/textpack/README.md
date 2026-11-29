# pipeline/textpack: text tiles for the text worlds

`build.py` writes the `texttiles-1` tiles (format: `experiments/text-lab/pack/README.md`). `bundle.py` turns a worlds
bundle into the cells the builder reads, and `common.py` holds the readers and encoders. `prep_openalex.py` and
`prep_wikipedia.py` make the text sources. The measurement scripts (`measure_*.py`, `pictures.py`, `bench_export.py`,
`wiki_sample.py`, `totals.py`) write `studies/text/pack/results/`. Notes: `studies/text/pack/README.md`.

## Configuration

Paths come from `configs/text.toml` through `pipeline/textsettings.py`. The full description is in
[`../textworld/README.md`](../textworld/README.md#configuring-the-text-pipelines). The keys used here are `pack` (tiles,
`hier/`, `src/`, `exp/`), `worlds` (`bundle.py`), `openalex_search`, `openalex_pool` and `openalex24` (OpenAlex rows,
titles, labels, DOIs), `wiki_dump`, `wiki_chunks`, `wiki_embeddings` and `hf_home` (Wikipedia passages, the MiniLM
tokenizer), `render` (fonts and atlases for `pictures.py`) and `basisu`. `build.py` takes its hierarchy and output
folders as arguments, for example:

    python pipeline/textpack/build.py --dataset openalex --hierarchy "$(python3 pipeline/textsettings.py get pack)/hier/world-openalex-v1" \
        --out "$(python3 pipeline/textsettings.py get pack)/tiles/world-openalex-v1" --all --procs 6
