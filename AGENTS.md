# latent-hunt-lab — shared brief for every agent

Read this whole file before starting. It is the contract between parallel agents.

## What the owner wants

Latent Hunt is a flying image-hunt game over the British Library (BL) image map
(source game: `gsv:~/code/idavoll-games/games/g_latent-hunt__6528a050c54e`, read
its `README__game-spec.md` and `references/implementation-map.md`; **do not edit
the game or `~/code/latent-craft`** — this lab is standalone prototypes). Today
the world is 14,688 small voxels on a 160³ grid, streamed on demand.

The owner wants to prototype a **two-level world** and compare two designs:

- **Track GRID** — a much coarser top-level grid so each block holds many
  points. A block with fewer than ~10 points gives its points to its
  neighbours. Each surviving block gets its own fresh UMAP of its interior,
  laid out on a finer grid. The player *shrinks and flies into* a block
  (Magic School Bus entering the body) and arrives in that new space.
- **Track CLUSTER** — the top level is 100–200 clusters drawn as simple
  geometry (no fine detail, nothing loaded on demand); the player enters a
  cluster to see its sub-world the same way. Methods to compare include
  e-means (`gsv:~/code/latent-labs/research/markdowns/0309-e-means.md`) and
  EVoC (`0271-evoc-embedding-vector-clustering.md`), whose noise points are a
  known problem that must be handled explicitly.

Only two levels for now. Shared themes: the enter transition should feel like
breaking through a boundary into a revealed space; big cubes / cluster shapes
should use sampled thumbnails on simple geometry (textures) so they hint at
what is inside without heavy GPU, CPU or transfer cost. The goal is that
exploring very large datasets (MONET 19M–104M images, OpenAlex) feels
ergonomic, fun and exploratory, never overwhelming. Design parameters (grid
size, density thresholds, cluster count, noise handling) should be things the
owner can play with in figures, including previews at MONET / OpenAlex scale.

## Data (all read-only unless under /data2/hunt-lab)

- BL embeddings: `gsv:/data/latent-basemap/substrates/bl-siglip2-1m/substrate.f16.npy`
  (1,080,814 × 1152 f16, SigLIP2; `rows.parquet` beside it). **Anisotropic cone
  (mean-norm ≈ 0.85): mean-centre + renormalise before any cosine kNN / clustering.**
  Open with `np.load(..., mmap_mode='r')`; never materialise as f32 in one go
  without thinking (2.5 GB f16 is fine in RAM, cast in chunks).
- BL release (voxels, thumbnails): `gsv:/data/latent-craft/releases/bl-20260907a`
  (`chunks/bl-siglip2-160-stream-20260907a/row_to_voxel.bin`, `row_xy.bin`,
  `hierarchy.json`; thumbs under `thumbs/bl/<subset>/{offsets.bin,NNNNN.blob}`).
  The game's `scripts/build-corpus.py` / `build-clusters.py` show exactly how to
  read voxel membership and thumbnail bytes — copy those readers.
- MONET: `gsv:/data2/monet/pool-20m/` (19.3M; `clip512.f32.npy`, `dino1536.f16.npy`),
  256px thumbs `gsv:/data2/monet/pool-20m-thumbs256` (reader
  `lsvoxel.monet_thumbs.MonetThumbStore` in `~/code/latent-scope-3d/pipeline`).
  Never write under `/data2/monet`.
- OpenAlex: `gsv:/data/openalex-denseon/20261012T073823Z/candidate-pool/`
  (`embeddings.f16.npy`, `metadata/*.parquet` with field/subfield/topic labels).
- Shared scale substrates (3D coords for MONET / OpenAlex samples) are being
  prepared by the `scale` agent at `gsv:/data2/hunt-lab/scale/` — read its
  `README.md` when it exists; until then work on BL.

## Where things go

- Code: this repo. `pipeline/<track>/` python (run with `uv run --with ...`,
  uv cache is on /data), `studies/<track>/` notes + result JSON (small),
  `proto/<name>/` browser prototypes, `hub/` the landing site.
- Data and anything > 2 MB: `gsv:/data2/hunt-lab/<track>/…`. It is served at
  `http://gsv.local:8800/hunt-lab/data/<track>/…` (range requests work).
  **`/` has only ~5 GB free and filled up once already on 2026-11-11: no
  datasets, caches or model downloads under `~` or `/tmp`.** `HF_HOME=/data/hf`.
  The default uv cache (`~/.cache/uv`) is on `/`: **always
  `export UV_CACHE_DIR=/data/cache/uv`** before any `uv` command, and never
  pull torch/CUDA wheels unless you truly need them (use `faiss-cpu`,
  CPU-only torch index). npm: `export npm_config_cache=/data2/hunt-lab/cache/npm`.
  Projects that need `node_modules` live under `/data2/hunt-lab/…` with a
  symlink from where they are expected. Check `df -h /` before and after
  installs; stop if it drops under 3 GB.
- Served static pages: `gsv:~/.agent/hunt-lab/<name>/` →
  `http://gsv.local:8800/hunt-lab/<name>/`. Prefer plain static builds (no
  dev server to keep alive). Galleries are static pages there.
- Each agent owns only its own directories (named in its task). Do not edit
  another agent's files; if you need something from them, read their README.
- Every data directory gets a short `README.md`: what each file is, shapes,
  dtypes, how it was made (command), so the next agent can consume it cold.

## Machine rules

- The GPU is in use by another project's job (basemap ruler, ~27 GB). **Do not
  use the GPU and never touch that process.** CPU only: 32 cores, ~85 GB RAM
  available; cap yourself around 12 threads and ~20 GB so parallel agents fit.
- Jobs longer than ~5 minutes: `systemd-run --user --unit=huntlab-<name>
  -p MemoryMax=24G …` (nohup/setsid gets reaped), log to
  `/data2/hunt-lab/<track>/logs/`.
- Node: `source ~/.nvm/nvm.sh` first (system node is too old).
- Screenshots for checking pages: see
  `~/.claude/projects/-home-enjalot-code/memory/reference_playwright_screenshot_gsv.md`.
  Look at your own pages before reporting; a page you have not seen rendered
  is not done.
- Git: commit your own files locally in this repo when a unit of work is
  done (`git add <your paths>` only — other agents commit concurrently; never
  `git add -A`, never push).

## Standards

- Numbers, not vibes: every design claim comes with the measurement behind it.
- Use consistent sizes so tracks are comparable: BL full 1.08M is the main
  dataset; state N for everything.
- Say what you did not do or could not verify.
- Final report back to the orchestrator: what exists (paths + URLs), the 3–6
  findings that matter for the game design, open questions, and anything
  another agent needs to know. Keep it under ~500 words.
