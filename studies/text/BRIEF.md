# Text worlds: shared brief (started 2026-11-27)

> Paths renamed on 2026-11-29: `proto/` became `visualizer/` (3D viewer `world3d/`, 2D map `hexmap/`, text viewer
> `text/`) and `experiments/`. Paths below are as they were when this was written; see the root `README.md`.

Read `AGENTS.md` at the repo root first (disk, uv cache, units, screenshots, git rules all apply),
then this file. Work only in this worktree: `gsv:~/code/latent-hunt-lab-text` (branch `text-20261127`).
The main tree `~/code/latent-hunt-lab` has another session's uncommitted files: do not touch it,
and do not run `proto/cluster/deploy.sh` (it would overwrite the live prototype).

## What the owner asked for (2026-11-27, paraphrased)

Make TEXT legible in the Latent Hunt style 3D world. Datasets: OpenAlex (paper titles) and
Wikipedia (passages with article titles). No thumbnails exist for either.

1. Better names: name the FINE centroids and go up the chain to sub-containers and containers.
   Think through and test naming pipeline improvements on both datasets.
2. A world with 3D clusters for both datasets.
3. Cluster previews from outside: iconography and other visual representations, plus banded text
   wrapping the cluster "almost like signs". Optimise for legibility of the names.
4. Inside a cluster, the cells show passages with their titles instead of thumbnails. Previews on
   the cells should hopefully be icons; text on the cube faces may be too tight: experiment.
5. Package text for efficient previews, network transfer and storage.
6. Invest in really high quality, really legible WebGL text rendering, building on existing work.
   Mock up what all of this could look like.
7. A moonshine article that lays out the experiments like the earlier galleries (breach, how
   clusters get their shape): list the techniques, show examples, evaluate visually.

Standing owner taste from earlier rounds: few colours; textures must be legible; glow encodes
quantity; gallery pages share `proto/cluster/gallery.css` and one control bar, and NOTHING shifts
layout when a value changes (fixed-size boxes); signs face the camera; cuboid shells with flat
equal squares; search is a guide that flies you there, not a results page.

## Tracks, owners, directories

Each track owns only its own paths. Data over 2 MB goes on `/data2`, never in the repo.

| track | code | data | served page |
| --- | --- | --- | --- |
| worlds | `pipeline/textworld/` | `/data2/hunt-lab/text/worlds/` | (bundles under data) |
| naming | `pipeline/textnaming/` | `/data2/hunt-lab/text/naming/` | `~/.agent/hunt-lab/text-lab/naming/` |
| render | `proto/text-lab/render/` | `/data2/hunt-lab/text/render/` | `~/.agent/hunt-lab/text-lab/render/` |
| icons | `pipeline/icons/`, `proto/text-lab/icons/` | `/data2/hunt-lab/text/icons/` | `~/.agent/hunt-lab/text-lab/icons/` |
| pack | `pipeline/textpack/`, `proto/text-lab/pack/` | `/data2/hunt-lab/text/pack/` | `~/.agent/hunt-lab/text-lab/pack/` |

Notes and result JSON (small): `studies/text/<track>/README.md`. Each data directory gets a README
(files, shapes, dtypes, the command that made them). `/data2/hunt-lab/…` is served read-only at
`http://gsv.local:8800/hunt-lab/data/…` and `~/.agent/hunt-lab/…` at
`http://gsv.local:8800/hunt-lab/…`. Static pages only: do not start web servers. Anything served
is visible to the whole network, so no keys or `.env` content in served folders.

## Data

- **OpenAlex.** 18,273,675 works. Vectors, titles, labels and the map are described in
  `~/code/latent-labs/guides/plan-openalex-search-map-20261122.md` and the pages in
  `~/code/latent-labs/research/campaigns/openalex-search-20261122/` (read `s0`, `s4`, `s5`, `s5b`).
  Artifacts: `/data2/latent-basemap-research/openalex-search-20261122/`
  (`s4/tree/`: rows in one nested order under 2^15 / 2^18 / 2^20 centroids; `s5b/`: containers
  about 150 and sub-containers about 2,000 with label shares and label-made signs; Lance table
  under `lance/`). Titles and field / subfield / topic labels:
  `/data/openalex-denseon/20261012T073823Z/candidate-pool/metadata/*.parquet`. Only titles are
  local, not abstracts. Code that made these: `~/code/latent-basemap/experiments/openalex_search_20261122/`
  (read-only).
- **Wikipedia.** 41,969,857 passages of 120 tokens: text in
  `/data/chunks/wikipedia-en-chunked-120/train/*.parquet` (`chunk_text` lower-cased WordPiece
  output starting with `[CLS]`, `title`, `url`, `chunk_index`), vectors (MiniLM, 384-d f32) in
  `/data/embeddings/wikipedia-en-chunked-120-all-MiniLM-L6-v2/train/*.npy`, same shard and row
  order. No map, no clusters. Check the cone first (mean norm of unit vectors) and centre if needed.
  The worlds track builds the hierarchy; its README says where.
- Never write under `/data/openalex-denseon`, `/data/chunks`, `/data/embeddings`,
  `/data2/latent-basemap-research` or `/data2/monet`.

## Machine

- CPU: cap yourself at about 8 threads and 20 GB; five tracks run at once.
- GPU (RTX 5090, 32 GB) is free today. Only the naming track may use it (local language model
  through ollama, `OLLAMA_MODELS=/data/ollama`). Everyone else is CPU only.
- Language-model calls over the network: OpenRouter, key `OPENROUTER_KEY` in `~/code/.env`
  (read it at run time, never print or copy it). The existing client is `pipeline/naming/llm.py`.
  Budgets are in each track's task. Log every call's token counts and keep a running cost file.
  Only public text (titles, Wikipedia passages) may be sent.
- Python env with numpy / faiss-cpu / umap / pyarrow: `/data2/hunt-lab/cluster/venv/bin/python`.
  Add packages with `UV_CACHE_DIR=/data/cache/uv uv pip install --python <that python> …` only if
  small; no torch / CUDA wheels.
- Node: `source ~/.nvm/nvm.sh`. npm cache `/data2/hunt-lab/cache/npm`; `node_modules` live on
  `/data2/hunt-lab/text/…` with a symlink.
- three.js and the shared modules are in `proto/shared/` (vendor copy inside). Reuse them.
- Look at every page you make in headless Chromium (screenshot recipe in the memory file named in
  AGENTS.md) before reporting. Software GL only; say so.

## Standards

- Every claim comes with its number and its N. Use the same sizes across arms.
- Commit your own paths locally when a unit is done (`git add <paths>`; never `-A`; never push).
- Write for the owner: plain words, no invented shorthand, say what was not done or not checked.
- Final report to the coordinator, under 500 words: what exists (paths and URLs), the findings
  that matter for the design, open questions, and what another track needs from you.
