# pipeline/textnaming: names for the text-world hierarchies

`prep.py` -> `arms.py` -> `judge.py` -> `score.py` -> `finish.py` (`report.py` prints the tables, `ceiling.py` the
judge's ceiling, `page/build.py` the gallery). Drivers: `run_full.sh`, `run_round2.sh`, `run_wiki.sh`. Method and
scores: `studies/text/naming/README.md`.

## Configuration

Paths come from `configs/text.toml` through `pipeline/settings.py`. The full description is in
[`../textworld/README.md`](../textworld/README.md#configuring-the-text-pipelines). The keys used here are `naming` (packs,
runs, finals, the call ledger `logs/ledger.jsonl`), `worlds` (the hierarchy), `openalex_pool`, `ruler` and
`openalex_search` (OpenAlex vectors and labels), `ollama_url` (the local qwen arms), `site` (the gallery goes to
`<site>/naming/`), `python` (the drivers), and `naming_page_url` (`page/shot.cjs`, which finds Playwright through `PLAYWRIGHT`, `tools/playwright.cjs`).
Hosted calls cost money and stop at `lm.STOP_AT` dollars. The OpenRouter key comes from the environment or a `.env`
file, through `pipeline/naming/llm.py`.
