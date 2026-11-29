# hexmap visualizer

A pan-and-zoom map of a large image collection drawn as hexagons: one flat colour per cell far out, region and family
names in between, one thumbnail per cell near in, and a book of every picture in a cell with per-picture information.
It reads a *baked* hexmap bundle (format: `docs/hexmap-format.md`) and computes nothing about the map's shape itself.

Plain static files: ES modules, WebGL2, no build step, no dependencies.

## Point it at a bundle

Everything deployment-specific is in `config.js`:

| key | meaning |
| --- | --- |
| `dataRoot` | URL of the folder holding one sub-folder per bundle (ends in `/`) |
| `defaultBundle` | bundle opened when the URL names none |
| `toggle` | `[{ bundle, label }, { bundle, label }]`: the two-way map switch (bundles sharing one frame; the view is kept). `[]` hides it |
| `rewrite` | `[[from, to], ...]` URL prefixes applied to every URL a manifest names (thumbnail stores, info files) |
| `maps` | `[{ id, label, bundle, toggle?, world3d?, noun? }]`: the maps offered (replaces `defaultBundle` + `toggle`); `defaultMap` names the one opened first |

Titles, collections, licences, credits and per-picture fields come from each bundle's `manifest.json`.
`config.example-r2.js` shows a static host with data on an object store (R2/S3: range requests and CORS needed).

## Run locally

Serve this folder and the data with any static server that answers HTTP `Range` requests, then open `index.html`:

```sh
# the page at /page/, a bundle folder at /data/ ; set dataRoot: '/data/' in config.js
npx http-server -p 8080 .        # or caddy, nginx, python -m RangeHTTPServer, ...
```

Plain `python -m http.server` does not support ranges and will not work.

## Deploy

`./deploy.sh <out dir> [config file]` copies the page into `<out dir>`, with scripts under `v/<stamp>/` so a reload
never mixes cached modules, and the given config as `config.js`.

## URL hash

`#map=<id>&bundle=<name>&x=<map x>&y=<map y>&z=<log2 px per map unit>&show=<0 everything | 1 light the additions>
&off=<collection keys, comma separated>&glow=<0 none | 1 pictures per cell | 2 packing>&pv=1 (previews)&fo=1 (family
outlines)&zg=1 (zoom guide)`. "Copy link" in the header writes it. An old `show=2` opens as `show=0`.

## Page layout

One header bar across the top (as the 3D page): a button that collapses or expands the options panel, the map's
title, the `family › region` trail with counts (each part fits it on screen; on a phone it is cut short in the middle),
and Whole map / Copy link. The options panel is open by default on wide screens and closed on phones; the choice is
kept in local storage, and fitting and name placement use the screen area it leaves free. The zoom guide is off by
default ("Zoom guide" in the options); without it, the trail says at cell zoom what a tap on the cell does.
"→ 3D version" at the bottom of the options links the same data on the 3D site when `world3dUrl` is set.

## Text maps

A bundle with `manifest.kind = "text"` (format: "Text maps") is a map of titled rows with no pictures, and the page
changes accordingly:

- Cells keep their stored colour at every zoom (it is the density ramp); a legend at the bottom left shows the ramp
  with a few counts. No sheets, previews, thumbnails, members or far twin tiles are requested, and the switches about
  pictures (previews, glow, additions) are hidden.
- Names at four depths: families and regions as on a picture map, then district names (`baked/districts.json`) until
  `z_cell`, then each cell's own text written on its hexagon with its count under it (`baked/celltext.gzm`, read by
  block). Cell text is wrapped to the hexagon's shape, never leaves its hexagon, grows a little with zoom and is cut
  with an ellipsis when it cannot fit; light or dark type by the cell's colour. The zoom stops at hexagons 200 px wide.
- Hover (mouse): a card with the cell's text, count, `district › region` and its first titles (the cell's record,
  fetched after the pointer rests 140 ms, kept for 96 cells). Click or tap: the list of every work in the cell, with
  the collection's field labels; a side panel on wide screens (the map stays usable), the whole screen on a phone;
  ×, Esc or Back closes it.
- Trail: `family › region › district › cell text` as each level starts to show (a phone shows the deepest one).
  Zoom guide: Whole map, Families, Regions, Districts, Cells.
- What a row is called comes from `config.js` (`maps[].noun: ['work', 'works']`), then `manifest.text.noun`, else
  "works".

Code: `text.js` (district names, cell text) and `list.js` (the list); the rest is in `main.js` behind `B.text`.

## Browsers

WebGL2, ES modules, `DecompressionStream('gzip')`, `createImageBitmap`. Current Chrome, Edge, Firefox and Safari 16.4+.

## Test

```sh
python tools/make_test_map.py <data folder> <latent-basemap checkout>   # the pipeline builds test-base and test-plus2
HEXMAP_DATA=<data folder> PLAYWRIGHT=<folder with node_modules/playwright-core> npm test     # tools/playwright.cjs
```

`make_test_map.py` runs the pipeline's own CLI (`python -m hexmap ... --config`) on synthetic vectors, so the test
reads what the real writer writes. The test serves the page and the bundles on 127.0.0.1, opens them headless
(Chromium, software WebGL), and checks that every zoom rung is reached, a book opens, a picture's information shows,
the toggle opens the other bundle at the same view, the header and panel controls work, the zoom guide is off by
default, and an old `show=2` link falls back to Everything. It also sweeps the zoom through the families range at
device scale 2 with far tiles arriving late, and fails if any frame changes much more than its neighbours (mean
luminance difference over the centre, scale-compensated; limit 8 and 3x the median + 3). The synthetic map is too flat
to show a flicker, so add real bundles with `HEXMAP_SWEEP=monet104-plus8,bl1m` (folders under `HEXMAP_DATA`).
`HEXMAP_TEXT=openalex18m` (folders under `HEXMAP_DATA`) adds the text-map checks: every rung reached, nothing about
pictures requested, district names and cell text drawn, a hover showing titles, a click listing the cell's works.
`tools/sweep.mjs <url> [dpr] [w0] [w1] [steps] [far delay ms]` runs the same sweep on a served page.
`tools/shots.mjs` runs scripted screenshot jobs the same way.

The page draws at up to 3 device pixels per CSS pixel. Far tiles are picked in device pixels, and the view hands over
to exact cells once the deepest far level would be magnified (earlier on high-density screens).

## Files

`main.js` camera, input, frame, names, heads-up display and controls · `bundle.js` every fetch (sharded files, range
reads) · `blocks.js` + `block-worker.js` cells and borders by block · `far.js` far tile pyramids · `near.js` sheets and
opened cells · `preview.js` optional continent previews · `book.js` the book and the large picture · `text.js` a text map's district names and cell text · `list.js` its list of works · `gl.js` drawing ·
`polyline.js` baked border decoding · `tools/` synthetic data and screenshots · `test/` the smoke test.
