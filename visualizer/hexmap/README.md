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
outlines)&zg=1 (zoom guide)&fc=<facet>:<from>-<to> (a facet range by its bins' bounds, an open end left empty, e.g.
`fc=year:1840-1870`, `fc=year:-1700`)`. "Copy link" in the header writes it. An old `show=2` opens as `show=0`.

## Page layout

One header bar across the top (as the 3D page): a button that collapses or expands the options panel, the map's
title, the `family › region` trail with counts (each part fits it on screen; on a phone it is cut short in the middle),
and Whole map / Copy link. The options panel is open by default on wide screens and closed on phones; the choice is
kept in local storage, and fitting and name placement use the screen area it leaves free. The zoom guide is off by
default ("Zoom guide" in the options); without it, the trail says at cell zoom what a tap on the cell does.
"→ 3D version" at the bottom of the options links the same data on the 3D site when `world3dUrl` is set.

## Filters (facets)

A map whose manifest lists facets (`manifest.baked.facets`, baked-8: the British Library year on `bl1m`, year and
field of study on `openalex18m`) gets one control per facet in the options. Maps without facets show nothing.

- A number facet: a two-handle range over its bins with the map-wide totals as a histogram behind it, the chosen
  range written out, and Clear. A category facet: its values with their totals, each a switch (one or several), and
  Clear.
- A selection lights each cell by the share of its pictures (or works) inside it, through the same path as "Light
  the additions" (the same ramp and dimming, applied after the cell is drawn); cells with nothing inside are dimmed.
  With additions lit too, a cell's light is the product of the two.
- **Several facets at once multiply their shares per cell** (a cell with half its works in the 1990s and half in
  Medicine is lit as a quarter). The tables hold one facet each, so the true joint count is not in the data: counts
  in the trail are then marked "about". Per row (the book, the list, the hover card) the test is exact, from the
  info records (`value_field`).
- Far tiles cannot carry an arbitrary selection. A map whose cells all fit the cell budget (700,000 desktop, 250,000
  phone) draws real cells at every zoom while a filter is on. A larger map (`openalex18m`: 1,048,569 cells) gets a
  share picture instead: `facet-worker.js` splats every cell (from `cells.bin`, read once) into a 2,048 px picture of
  the land (1,024 px on a phone; about one texel per hexagon at most), weighted by count, and the far tiles are lit
  from it with the same ramp; cells are lit exactly once they are drawn.
- The tables are fetched when a filter is first touched, by the worker, which also does every pass over all cells
  (the page stays live; "working…" shows beside the control). On `openalex18m`: year 4.6 MB, field 5.4 MB and, for
  the share picture, `cells.bin.gz` 11 MB (about 110 MB of memory in the worker). The options say how much was fetched.
- The trail's counts, the tag over a cell, the pictures opened on the map, the book (dimmed outside the selection,
  a count line, Only / First in range) and, on a text map, the list (rows outside dimmed, "n of m in ...", Only
  these) and the hover card (works inside first, the others dimmed) follow the filter.
- Hash: `fc=<key>:<from>-<to>` for a range (an open end left empty), `fc=<key>:=<Label>|<Label>` for values, facets
  joined by `;`.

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
- Districts as areas: from the zoom where district names show, a thin line runs between neighbouring cells of
  different districts (from each block's cell text, `d`); region borders stay stronger.
- The whole-map view fits the main land (the box holding all but the outermost 1% of regions, by cells, on each
  side); zooming out further reaches the far islands.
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
`HEXMAP_FACETS=bl1m` checks a filter on a picture map (lit count against the manifest's totals, every cell drawn, the
book's count in range, Clear). `HEXMAP_TEXT=openalex18m` (folders under `HEXMAP_DATA`) adds the text-map checks (with
the bundle's filters, alone and combined, the far share picture, the hash and the list's marking when it has facets): every rung reached, nothing about
pictures requested, district names and cell text drawn, a hover showing titles, a click listing the cell's works.
`tools/sweep.mjs <url> [dpr] [w0] [w1] [steps] [far delay ms]` runs the same sweep on a served page.
`tools/shots.mjs` runs scripted screenshot jobs the same way.

The page draws at up to 3 device pixels per CSS pixel. Far tiles are picked in device pixels, and the view hands over
to exact cells once the deepest far level would be magnified (earlier on high-density screens).

## Files

`main.js` camera, input, frame, names, heads-up display and controls · `bundle.js` every fetch (sharded files, range
reads) · `blocks.js` + `block-worker.js` cells and borders by block · `far.js` far tile pyramids · `near.js` sheets and
opened cells · `preview.js` optional continent previews · `book.js` the book and the large picture · `text.js` a text map's district names, district borders and cell text · `list.js` its list of works · `facets.js` + `facet-worker.js` filters (a year range, a set of values) · `gl.js` drawing ·
`polyline.js` baked border decoding · `tools/` synthetic data and screenshots · `test/` the smoke test.
