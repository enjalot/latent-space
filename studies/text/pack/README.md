# Pack track: how a text world stores and sends its text

2026-11-27, gsv, CPU only, no language-model calls. Page with the tables, charts and a live demo on real tiles:
`http://gsv.local:8800/hunt-lab/text-lab/pack/`. Format: `experiments/text-lab/pack/README.md`. Data and commands:
`gsv:/data2/hunt-lab/text/pack/README.md`. Every number below is in `results/*.json` (the page reads the same files).

## What exists

| | |
| --- | --- |
| builder | `pipeline/textpack/build.py` (+ `bundle.py`: worlds-track bundle -> cells; `common.py`: readers, title shortening, encoders) |
| loader | `experiments/text3d/texttiles.js`, no dependencies: `open`, `container`, `previews`, `titles`, `record`, `locate`, with a cache and request / byte counters |
| built worlds | `tiles/world-openalex-v1` (18,273,675 works, 243,667 cells, 36 s to build), `tiles/world-wikipedia-v1` (4,000,000 passages, 53,414 cells, 13 s), the passage store for all 41,969,857 Wikipedia passages (`tiles/wikipedia-passages`, 8.76 GB), and two comparison cuts (`openalex-interim`, `wikipedia-standin`) |
| measurements | `measure_openalex.py`, `measure_wikipedia.py`, `pictures.py`, `bench_export.py` + `experiments/text-lab/pack/bench.js` (headless Chromium), `totals.py` |
| page | `experiments/text-lab/pack/{index.html,page.js,report.js,page.css}`, deployed by `deploy.sh` to `~/.agent/hunt-lab/text-lab/pack/` |

## The format in one paragraph

Text ships as strings, never as pictures. Per container there are three files: a **preview pack** (cell table: name, icon id,
size of every cell; then up to 3 lines of 60 characters per cell, one block per sub-container), a **titles pack** (one block
per cell: every title with year and topic) and a **records pack** (one block per cell: DOI and type). Every block is newline-joined
UTF-8 after a few small number columns, compressed on its own with deflate-raw and inflated in the page with
`DecompressionStream`. The preview pack's cell table carries the compressed length of every cell's block in the other two packs,
so a peek and an open are one byte range each with no separate index. Wikipedia replaces the records pack with one passage store
for the whole corpus, in article order, blocks of 16 passages, read through a small offsets file.

## Levels and what they cost (bundle worlds, as built)

| level | OpenAlex (`world-openalex-v1`) | Wikipedia (`world-wikipedia-v1`) |
| --- | --- | --- |
| 1 before flight: names + icon ids of containers and sub-containers | 15.6 KB gzip (139 + 1,662 names), 1 request | 32.3 KB (143 + 1,852), 1 request |
| 2 entering: every cell's name, icon, size, 3 lines | median 110 KB per container (largest 253 KB), 70 B per cell; cell table alone median 12.7 KB | median 17.3 KB per container, 48 B per cell |
| 3 peek: the cell's items | 3.0 KB per cell, 39.5 B per title, 1 range | 4.2 KB per cell, 56.7 B per passage (title + first 90 characters), 1 range |
| 4 open | 644 B per cell (DOI, type), 1 range; label names 56.9 KB once | index page 4 KB + block of 16 passages 3.3 KB, 2 ranges first time |

A flight (enter 1 container, look at 30 cells, peek 5, open 3) through the loader over HTTP: OpenAlex 10 requests / 285 KB on the
web setting (of which 201 KB is that container's whole preview pack and 57 KB the label names), 13 requests / 135 KB on the phone
setting; Wikipedia 14 requests / 90 KB and 17 / 80 KB.

## Findings

1. **Compressed range requests do not exist; blocks must be compressed inside the file.** Probed: this LAN server never
   compresses; R2 sends whole JSON as zstd but ranges as stored bytes; CloudFront sends whole JSON as brotli and, for a
   compressible type, ignores `Range` and returns the whole compressed file. Chromium's `DecompressionStream` takes gzip /
   deflate / deflate-raw and rejects brotli and zstd. So: opaque files, independent deflate-raw blocks, index in the preview pack.
2. **Encoding tricks do not pay.** Per cell block under gzip, bytes per title: newline text 35.0, 32-bit offsets 37.9,
   length-prefixed 36.0, front-coded 36.2, per-tile dictionary 43.2 (N = 378,076 titles, 3,264 cells). Only a world vocabulary of
   16-bit token ids (27.5, 308 KB vocabulary) and brotli-11 (27.7) do better, each about a fifth. Newline text is also the
   fastest to decode (0.16 ms to inflate a cell, 0.01 ms to split).
3. **Reading by cell costs a fifth in compression** (35.0 against 28.7 B per title for a whole container), and buys a 3 KB peek
   instead of a multi-megabyte file. File per container: 3 requests, 3.3 to 4.6 MB for the flight. File per leaf: 1,063 requests
   and 161K files per tier with 45% lost to disk blocks. Packed blocks: 8 requests, 90 KB (interim cut).
4. **Titles are long.** Median 82 characters; 5% / 12% / 28% / 48% fit whole in 24 / 40 / 60 / 80. Dropping the subtitle and
   stock words keeps another 11 to 15% as whole phrases; at 60 characters 57% still end in an ellipsis. Previews are built at 60.
5. **Text beats pictures by 35 to 70 times on the wire** (15 B per preview line against 531 B WebP to 1,088 B KTX2 at 16 px) and
   about 8 to 15 times on the GPU for a room of 300 cells (0.85 MB of glyph instances + a 2.5 MB shared atlas against 6.5 to 13 MB).
   Pictures only for far signs and for the 0.9% of titles with characters outside Latin / Greek / punctuation (draw those in a canvas on demand).
6. **Wikipedia's original text is recoverable locally** from the dump already on disk (11 GB, nothing downloaded): exact spans for all
   41,969,857 passages, 74 CPU-minutes. The lower-cased chunk text loses 23 capitals per passage and accents in 36% of passages.
   Stored without the 12-token overlap, the original costs 219 B per passage against 215 B for the lower-cased chunks.
7. **Do not dedupe titles inside a Wikipedia cell.** At full density a cell is 81% distinct articles; a per-cell title table is
   larger than repeated titles after deflate (9.8 against 8.4 B per passage). Passages go in article order (neighbours come with
   the block); cell order would be 175 B per passage but 21.6 KB per open and no neighbours.

## Totals

| tier | OpenAlex 18.27M | OpenAlex 125M (scaled) | Wikipedia 4M bundle | Wikipedia 41.97M (scaled from a full-density stand-in) |
| --- | ---: | ---: | ---: | ---: |
| before flight | 15.6 KB | 15.6 KB | 32.3 KB | about the same |
| all cell names | 1.85 MB | 12.7 MB | 0.77 MB | 5.0 MB |
| all preview packs | 17.0 MB | 116 MB | 2.5 MB | 14.7 MB |
| titles packs | 722 MB | 4.94 GB | 227 MB | 2.09 GB |
| records / passages | 157 MB | 1.07 GB | 8.76 GB (whole corpus) | 8.76 GB |

Fits a 100 MB web tier outright: everything down to the preview packs, except at 125M where previews (116 MB) are fetched per
container like the rest. Titles, records and passages always stream.

## Not done or not checked

- No real phone, no bucket of our own on a CDN; decode times are headless Chromium 151 with software rendering.
- GPU sizes for text are computed, not measured in WebGL; picture tiles were rendered with Pillow.
- Token ids and brotli blocks were measured, not built.
- Which three titles best preview a cell was not judged (the builder takes the bundle's rows nearest the leaf centre).
- The Wikipedia 41.97M column is scaled from a stand-in cut (48 exact neighbourhoods); the bundle itself is a 4M sample.
- Names and icon ids are placeholders (label-made names, subfield ids) until the naming and icons tracks deliver; `--names` takes theirs.
- No entry was written to the latent-labs research log (outside this track's paths).
