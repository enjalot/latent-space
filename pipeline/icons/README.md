# pipeline/icons: icons that stand for clusters of text

`catalog.py` -> `embed.py` -> `clusters.py` -> `pick.py` -> `judge.py` -> `score.py`; `final.py` makes the deliverable
picks and atlases (`atlas.py` bakes them with `draw.py`); `names.py` picks icons for the naming track's final names;
`build_page.py` assembles the gallery. Findings: `studies/text/icons/README.md`.

## Configuration

Paths come from `configs/text.toml` through `pipeline/textsettings.py`. The full description is in
[`../textworld/README.md`](../textworld/README.md#configuring-the-text-pipelines). The keys used here are `icons` (sources,
catalogues, picks, atlases, the call ledger and cache under `llm/`), `openalex_search` (the s5b test clusters), `naming`
and `worlds` (`names.py`), `site` (the gallery goes to `<site>/icons/`), `icons_node` and `nvm` (the msdf baker in
`atlas.py`), and `hf_home` (`HF_HOME` for the scripts whose usage line asks for it). Every paid call goes through
`cost.call()`: answers are cached by prompt and spending stops at `cost.STOP_AT` dollars.
