# Text tiles (`texttiles-1`)

How a text world's names, titles and passages are stored and fetched. Builder: `pipeline/textpack/build.py`.
Loader: `texttiles.js` (this folder, no dependencies). Measurements behind every choice:
`studies/text/pack/README.md` and the page `http://gsv.local:8800/hunt-lab/text-lab/pack/`.

## Rules the format follows

- **Text ships as text** (UTF-8 strings, drawn in the page from a shared glyph atlas), never as pictures.
- **A block is plain: a few small number columns, then strings joined by `\n`.** One `TextDecoder.decode` and one `split`.
- **Every block is compressed on its own with deflate-raw** and decoded in the page with `DecompressionStream('deflate-raw')`.
  A byte range addresses stored bytes on every server, and neither this LAN server nor a CDN compresses a ranged response,
  so compression has to be inside the file. All files are opaque binary to the server (serve them with
  `application/octet-stream` and `no-transform`).
- **One request per player action.** Entering a container, peeking at a cell, opening an item: one request each
  (Wikipedia's first open in a region needs two).

## Files of a world

```
<world>/manifest.json (+ .gz)   before flight
<world>/labels.json (+ .gz)     label names and link pattern, fetched at the first peek
<world>/c/<top>.pv              preview pack of container <top>          level 2
<world>/c/<top>.tt              titles pack: one block per cell          level 3
<world>/c/<top>.rc              records pack: one block per cell         level 4   (kind "titles", OpenAlex)
<world>/p/<shard>.seg, .idx     passage store, article order             level 4   (kind "passages", Wikipedia)
<world>/build.json              sizes of everything, per container
```

`<top>` is the hierarchy's container id. Cells of a container are numbered 0..n-1 in the hierarchy's nested order
(sub-container by sub-container); for a worlds-track bundle that is the order of `clusters/<sub>.json` `leaves`, so
cell = (cells of the container's earlier sub-containers) + leaf index (`TextTiles.locate(sub, leaf)`).

### `manifest.json`

```
format "texttiles-1", dataset, kind "titles" | "passages", codec "deflate-raw", items, counts {top, sub, cell}
preview {lines, chars}
tops: name[], icon[], items[], sub_start[top+1], cells[], head[], pv[], tt[], rc[]     (one entry per container)
subs: name[], icon[], items[]                                                           (one entry per sub-container)
```

`tops.sub_start[t] .. sub_start[t+1]` are the sub-container ids of container `t`. `head[t]` = bytes of `c/<t>.pv` up to the end
of its cell table (what a phone fetches on entering); `pv`, `tt`, `rc` = file sizes; `null` if the container is not built.
`icon` is a 16-bit id whose meaning belongs to the icons track (until then: the majority subfield id on OpenAlex, 0 on Wikipedia).

### Preview pack `c/<top>.pv`

```
u32 magic "TXP1" | u32 nblocks | u32 offset[nblocks+1] (from file start) | blocks
block 0, the cell table (inflated):
    u32 ncell | u32 tt_len[ncell] | u32 rc_len[ncell] | u16 items[ncell] | u16 icon[ncell] | u16 sub[ncell] | names joined by \n
block 1+s, preview lines of the cells of the container's s-th sub-container (inflated):
    u8 lines[ncell_s] | all lines joined by \n
```

`tt_len` / `rc_len` are the compressed lengths of each cell's block in the `.tt` / `.rc` packs: their running sums are the byte
ranges, so those packs need no header. `sub` is the index of the cell's sub-container inside the container (0-based).
A preview line is a title shortened to 60 characters (whole phrase where possible, see `common.shorten`); on Wikipedia the
cell's three most frequent article titles.

### Titles pack `c/<top>.tt`: cell blocks back to back

```
kind "titles" (inflated):    u16 n | u16 npal | u16 topic[npal] | u8 pal_index[n] (u16 if npal > 256) | u8 year-1850[n] (0 = unknown) | titles joined by \n
kind "passages" (inflated):  u16 n | u16 0 | u32 row[n] | u16 position_in_article[n] | n article titles, then n snippets, joined by \n
```

Item `i` of a cell is the `i`-th row of the cell in the hierarchy's row order. Titles are whole (not shortened), with markup and
entities removed. A snippet is the first 90 characters of the passage. The article title is repeated on every passage
(deflate removes the repeats; a title table per cell measured larger). `row` is the global passage row (chunk parquet / embedding order).

### Records pack `c/<top>.rc` (OpenAlex)

```
inflated:  u8 type[n] | DOIs joined by \n        (DOI without the https://doi.org/ prefix; empty if none)
```

A record = title, year, topic from the titles block; subfield and field through `labels.json`; type and DOI from here.

### Passage store `p/<shard>.seg` + `.idx` (Wikipedia)

Passages in article order, the shard and row order of the chunk parquets. Text is the original article text
(case, accents, punctuation), cut at passage starts so the overlap between neighbours is stored once.

```
<shard>.idx   u32 offset[nblocks+1], not compressed: read 4 KB pages of it by range
<shard>.seg   blocks of 16 consecutive passages; block b = bytes offset[b] .. offset[b+1], inflated:
              u16 k | u16 tail[k] | u8 first[k] | k segments joined by \0
```

Passage `j` = `segment[j]` + the first `tail[j]` UTF-16 units of `segment[j+1]`. `first[j]` = 1 where an article starts.
`labels.json` carries `shard_rows` (first global row of each shard) and `passage_block` (16).

## Using the loader

```js
import { TextTiles } from './texttiles.js';
const tt = new TextTiles('/hunt-lab/data/text/pack/tiles/world-openalex-v1/', { previews: 'whole' });  // 'range' on a phone
const man  = await tt.open();                 // names + icon ids of containers and sub-containers
const box  = await tt.container(top);         // { n, name[], icon[], count[], sub[], subStart[], preview[] }
const pv   = await tt.previews(top, s);       // lines per cell of the s-th sub-container
const list = await tt.titles(top, cell);      // { n, title[], year(i), topic(i) }  or  { n, title(i), snippet[], chunk[], row[] }
const rec  = await tt.record(top, cell, i);   // { title, year, topic, subfield, field, type, doi, link }  or  { title, link, passage, before, after }
tt.stats                                      // { requests, bytes, decodeMs, log[] }
```

Everything is cached (24 MB by default, least recently used out first) and a second call for something in flight shares the
first request.

## Building

```
P=/data2/hunt-lab/cluster/venv/bin/python
$P pipeline/textpack/bundle.py world-openalex-v1          # bundle leaves -> /data2/hunt-lab/text/pack/hier/world-openalex-v1
$P pipeline/textpack/build.py --dataset openalex --hierarchy /data2/hunt-lab/text/pack/hier/world-openalex-v1 \
     --out /data2/hunt-lab/text/pack/tiles/world-openalex-v1 --all [--names names.json]
$P pipeline/textpack/build.py --dataset wikipedia --passages --out <world dir>     # passage store, once, any hierarchy
```

`--names` takes `{"top": [...], "sub": [...], "fine": [...], "top_icon": [...], "sub_icon": [...], "fine_icon": [...]}`
(any subset, indexed by the hierarchy ids of the directory given to `--hierarchy`). Without it names are made from labels:
majority subfield(s) for containers and sub-containers (or the bundle's own labels), majority topic for a cell;
on Wikipedia the most frequent article.
