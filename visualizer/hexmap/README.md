# hexmap visualizer

A pan-and-zoom map of a large image, text or audio collection drawn as hexagons: one colour per cell far out, region
and family names in between, one thumbnail (or a cell's words) per cell near in, and a book (or list) of everything in a
cell with per-item information. It reads a *baked* hexmap bundle (format: `docs/hexmap-format.md`) and computes nothing
about the map's shape itself.

Plain static files: ES modules, WebGL2, no build step, no dependencies.

## Point it at a bundle

Everything deployment-specific is in `config.js`:

| key | meaning |
| --- | --- |
| `dataRoot` | URL of the folder holding one sub-folder per bundle (ends in `/`). A map in `maps` may carry its own `dataRoot` (its bundles live in another release or on another host); it then applies to that map's bundles |
| `defaultBundle` | bundle opened when the URL names none |
| `toggle` | `[{ bundle, label }, { bundle, label }]`: the two-way map switch (bundles sharing one frame; the view is kept). `[]` hides it |
| `rewrite` | `[[from, to], ...]` URL prefixes applied to every URL a manifest names (thumbnail stores, info files) |
| `maps` | `[{ id, label, bundle, toggle?, world3d?, noun?, colourBy?, hidden? }]`: the maps offered (replaces `defaultBundle` + `toggle`); `defaultMap` names the one opened first. `colourBy`: the set (a key of `manifest.design.sets`) coloured by when the map opens; none when missing. `hidden: true`: not listed in the map chooser, but live and opened by its link (`#map=<id>`) |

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

## The design system (themes/)

The look is one design system in two modes, **Deep field** (dark) and **Atlas** (light), approved from the studies in
`experiments/hexmap-design/` and `experiments/hexmap-color/`. All of it is data:

- `themes/system.js` holds *when* things happen: named zoom stops (hexagon width in CSS px: `hand`, `full`, `regions`,
  `space` 8, `thumb` 15, `label` 44, `tag` 64, `wrap` 72, `tagText` 120, `max` 256) and every layer as constants or
  keyframes `[[at, value], ...]` (`at` a px value, a stop or `stop*factor`; linear in log zoom; `keyframes.js`).
  `themes/deep-field.js` and `themes/atlas.js` hold *how* it looks in that mode: palette, type, plates or halos, the
  graticule, frames, the density ramp, the page's chrome (CSS custom properties), the set palette's lightness band.
  `kinds` (text, audio) and `variants.picture` are applied by `themes/index.js`. Token reference:
  `experiments/hexmap-design/THEMES.md`. To move a transition edit `system.js`; to restyle one mode edit its file.
- **Appearance**: every map opens in Deep field (dark) unless the visitor chose otherwise, whatever the system's
  setting (owner, 2026-12-07). Options › Appearance (Dark / Light / Auto) changes it and is remembered
  (`localStorage['hexmap.appearance']`, Auto stored too; nothing stored means dark); Auto follows the system's
  `prefers-color-scheme`, live. Before 2026-12-07 nothing stored meant Auto (choosing Auto removed the key), so a visitor
  who had chosen Auto now opens dark. `index.html` sets `data-mode` before the first paint (no flash on a light system).
  Header, panels, book, list, picker, hover card, the audio pill and the theme-color meta follow the page's mode; nothing
  reads the system setting except Auto.
- **Picture maps far out**: one colour per cell, tuned for the mode (dark: lifted to a 30% luminance floor, sparse cells
  dimmer; light: capped at 72% luminance, desaturated, sparse cells fading into the land). The same rule runs on the
  far tiles (count from far-meta) and on the cells, so the hand-over never changes a colour. **Text and audio maps**:
  the mode's density ramp on the shared scale `(ln count - ln lo) / (ln hi - ln lo)` (`design.density`, else the text
  ramp's bounds, else `cells_per_picture_stats.p05` .. `count_p995`); far out from far-meta.
- **Cells near in** (cell shader, `gl.js`): space between cells from 6 px in the mode's space colour; Deep field's cyan frame whose brightness is the count; Atlas's
  rounded tiles with a hairline; pictures fade in 15-18 px on a mat (Deep field) with a darker edge on pale pictures.
  A count pill at the foot from 64 px (pictures) or 120 px (text, audio), abbreviated, left out when it does not fit.
- **Text and audio cells**: labels stay at 13 px, revealing more of the same prefix as cells grow; overflow uses an
  ellipsis. Layouts depend only on the zoom bucket, with no font-size history or keyword/full-label crossfade. Audio:
  a dot from 5 px, 8 waveform bars from 44 px, 16 from 80 px and all 32 from 140 px. Peak aggregation preserves transients.
  The detail waveform refines to 192 peaks from already-decoded audio, without another download.
- **Names**: the baked label table as before, styled per mode (Deep field: monospaced capitals on plates with a cyan
  rule; Atlas: tracked capitals for families, regions on a halo, then on white pills from 18 px).
- **Coast** (`design.coast`): contours at fixed map distances (24, 12, 6 ... map units), each shown while 5 to 44 px from
  the coast, drawn in a shader from the baked distance field: thin lines in Deep field, tone bands in Atlas. Nothing
  slides; the line weight is constant on screen. A bundle without design data has no contours.
- **Gestures**: the picture during a gesture is the picture when it stops (no settle pass); pinch anchored at the
  midpoint, lifting a finger continues as a pan; labels at constant screen size every frame (`test/gesture.mjs`).

## Deepest zoom and details

Every map stops where a hexagon is 256 CSS px wide (pinch, wheel, keys, the zoom guide and fits; a link with a deeper
zoom opens at it). The camera is clamped on each input, so nothing springs back on release. A picture cell's largest
state is its one thumbnail (the sharpest sheet the map has: 192 px on `bl1m`, else 96 px) and its count pill; there is
no in-cell view of a cell's pictures any more. A click or tap on a cell from 14 px hexagons opens its details directly:
the book on a picture map, the list on a text map, the clip list on an audio map; the hover card says so first.

## Maps that grow by month (timeline)

A bundle whose design data declares a timeline (`manifest.design.timeline`, timeline-1: OpenAlex Live, the base to
the end of 2025 and one collection per month of 2026) is shown month by month from one bundle (`timeline.js`):

- **Time bar** at the bottom of the map (one row; a narrower one on a phone): the months as steps, play / pause (a
  month a second, eased, stopping at the end), previous / next, drag, arrow keys, Home / End, Space; the month named
  with its works and the running total; "This month" or "2026 so far"; "Colour by month"; "What arrived". Hash `tm=<month
  index>` (absent = the latest), `tmm=1` (the year so far).
- **As of month m**: cells born later are not drawn and fade in as their month arrives; region names likewise (the
  region's birth from `timeline.json`, names from the design data's override when present); coast contours never ring
  land not yet born (coast birth, with the base land's own field where needed); pills, the trail's totals for the map,
  a family and a region are as of m. The pre-2026 map never moves; a few hundred cells made by early months were moved
  by later surgeries and are shown where they are at the end.
- **Arrivals are lit by default**: a cell that received works in month m is marked in the accent (0.45 for one work, full
  from five), earlier 2026 months in a quieter tone; "2026 so far" over 1 to 25 works. A month's arrivals are one to five
  works in each of about 15% of the cells, so the lighting is by count, not by share of the cell (a share against the
  map's average read as nearly nothing at the whole-map view). On a desktop such a map draws every cell at every zoom
  (budget 1.2M cells; cells under a few pixels lose their gap and rounding so the whole map stays crisp, not blobby); far
  out elsewhere the design's month strength tiles (presence-1: few / some / many per month under each texel) light thin
  months by the same rule in three steps, else the timeline far tiles (a texel lit by its month with the most arrivals).
- **Time and filters**: the time bar says what exists (as of month m); a filter says which of it is lit; the arrivals'
  accent only shows where the filters leave a cell lit, and steps aside while another set colours the map. Works added
  in 2026 all carry year 2026, so a Year filter without its last bin lights no arrivals: the time bar says so and offers
  to clear it. Filter counts come from the joint table, which has no month: before the last month the time bar notes
  that the counts are for all months.
- **Counts as of the month**: the hover card's count line, the works list's header and its rows (each work's month from
  its member's collection) are as of m. A located search result that arrived after m moves the time bar to its month and
  says so. Cells not yet arrived are not hovered or opened.
- **Color by month** colors the timeline set by calendar quarter (a hue per quarter, its three months as three
  lightness steps; eleven months leave the fourth quarter its first two), with outlines and the fill; the accent
  lighting steps aside; the time bar's steps are the legend (hover isolates a month, Shift and drag keeps a range; on
  touch a tap goes to a month and keeps it isolated, a second tap lets go).
- **What arrived** lists, for the month, the regions where most works landed and the regions it made (each flies there)
  and its emerging topics (a topic without a region is listed as text). While playing, new regions get a brief ring.
- **Hover**: a cell's works by month as a small bar chart (the current month marked, later months greyed).
- Stepping and playing change uniforms only; each block's works by month are uploaded once (`gl.js` `iTL0..2`).

## Paper search

On maps whose bundle has a work locator (`manifest.baked.work_locate`) or whose config names one
(`maps[].search.workLocate`), as the OpenAlex bundle's `baked/work_locate/` made by `python -m hexmap.design locate`
from its per-member ids (format in `docs/hexmap-format.md`), the header bar holds a search box (ScienceMadeReadable, OpenAlex as fallback; `/` focuses it; on a phone an icon
opens it under the bar). Results drop down under the box, each located on the map; every work in the lists links to
OpenAlex and SMR.

## Map chooser

The header's button (the current map's thumbnail and title) opens a panel of cards, one per map in `config.maps`: the
map's baked thumbnail for the current mode (`design.thumb`) on the mode's water colour, its title, item count and kind;
the current one is marked. Arrow keys, Home / End, Enter, Esc; Tab stays inside. A sheet from the bottom on a phone.
A map with `hidden: true` has no card; opened by its link (`#map=<id>`) it is shown as the current map and listed
while it is open, without the other hidden maps.
A map without a baked thumbnail gets a placeholder drawn from its id. Switching keeps the mode and fits the new map.

## Colour by a set

A bundle with `manifest.design.sets` offers "Colour by" in the options: None (the default; or the map's
`config.maps[].colourBy`) and each set (its collections, or a facet regrouped into at most 12 groups).

- **Outlines** (on by default): each group's territory (the cells where it is the largest group and holds 10% or more of
  the cell) outlined in its colour on a casing; where two groups meet each line sits on its own side. Near in from the
  set's per-cell counts by block (`sets.js`), far out from the set's pyramid (`R.setTile`). No set names on the map.
- **Fill by largest group** (value-suppressed fill; on by default with the outlines, each can be switched off, the
  choice remembered per browser and kept in the hash): the cell takes its group's colour as far as it is pure and dense
  (VSUP: certain = the group's colour, middle = its branch, uncertain = the quiet ground, the density ramp at a third of
  its chroma). With pictures showing, the set colour stays as a frame. With the fill on, lone cells (fewer than two
  neighbours of their group) get no outline: the fill shows them and rings around scattered cells read as noise. Each
  option has an "i" that explains it in plain words.
- **Isolated groups** (a legend row kept): a cell holding any of the group takes the group's colour, stronger with its
  share (as far out); far out the set's presence tiles (presence-1) show a group present under a texel even where it is
  never the largest (a single minority collection, a thin month).
- **Palette** (`colour.js`, the colour study's automatic choice): unordered sets get the optimised palette (OKLab,
  colour-vision simulation, one basic name per colour) permuted so the groups that touch most (`sets.json` adjacency)
  are farthest apart; ordered sets (years, periods, durations) get quarters (four hues, lightness within each).
  Deterministic per set and mode; the lightness band and grounds differ by mode, so a group's colour differs between
  Deep field and Atlas. A map's base collection is the ground, not a colour.
- **Legend**: a row per group with its share of the map; hover (or focus) isolates the group, a click or tap keeps it
  (several can be kept; click again or Esc lets go). The hover card adds the cell's breakdown by the set.
- **With the other selections**: Colour by changes the cells' fill and adds outlines; "Light the additions", a
  collection switched off and the facet filters still decide which cells are lit or dimmed, exactly as before; an
  isolated group is a third selection whose share multiplies with them. So a set colour can be dimmed by a filter, and
  a filter's lit cells keep their set colours.

## Embedding

`…/hexmap/#map=<id>&embed=1` (optionally `&mode=dark|light`, `&bundle=<name>`, `&interactive=1`) shows the map alone,
filling its frame: no header, options, picker, time bar, legends, hints or pending note (`&loading=1` brings back the map's
own small "Loading this view…" note; the `loading` message to the host is sent either way); names, coast, count pills and
pictures are drawn as on the page. Input is ignored unless `interactive=1` (then pan, zoom and the hover card work);
nothing opens on a click. It works in a cross-origin `<iframe>`. `embed.js` is loaded only in this mode, so the page
itself pays nothing for it; the mode set by a host is not remembered.

**Coordinates.** `x, y` are map coordinates, the units of the page's `x=` / `y=` hash parameters: a hexagon at axial
`(q, r)` is centred at `x = sqrt(3) * (q + r / 2)`, `y = 1.5 * r` (pointy-top, circumradius 1, y down). `w` is the
width of one hexagon on screen in CSS px (flat side to flat side: `w = sqrt(3) * k`, `k` the CSS px per map unit; the hash
has `z = log2(k)`). The camera is clamped to `limits` (`wMin` the whole map at 0.6 of its fit, `wMax` 256) and to the
bundle's `bounds` `[xmin, ymin, xmax, ymax]`.

**Messages** (`window.postMessage`; each an object with `source` and `type`; anything else is ignored; replies go to
the sender of the last host message, before that to `window.parent`):

- host → map (`source: 'hexmap-host'`):
  - `{type: 'track', id, keyframes: [{t, x, y, w}, …]}`: a camera track, `t` in seconds, increasing. The map plays it
    itself, every frame, from its own clock: position along a monotone cubic in time through the keyframes (per axis,
    Fritsch–Carlson: continuous velocity at keyframes, no overshoot between them), the same interpolation for `log w`. Thousands of
    keyframes are fine (one binary search per frame at most). The camera moves to the track at the current time.
  - `{type: 'seek', t}` (camera to the track at `t`; playing continues if it was), `{type: 'play', rate?}` (rate: track
    seconds per second, default 1; from the start if at the end), `{type: 'pause'}`, `{type: 'camera', x, y, w}` (a jump,
    pauses the track), `{type: 'mode', mode: 'dark' | 'light' | 'auto'}`.
- map → host (`source: 'hexmap'`):
  - `{type: 'ready', map, bounds, limits: {wMin, wMax}}` once the map is drawn and accepts a track.
  - `{type: 'time', t, playing}` about ten times a second while playing, after each seek, play and pause.
  - `{type: 'at', t, region: {id, name, n} | null, family: {id, name} | null, cell?: {count, title?}}` when the region under
    the view's centre changes (`title`: a text map's cell text).
  - `{type: 'loading', pending}` when the view starts to need data not yet drawn (`pending` > 0: requests and uploads still
    open), and `{type: 'loading', pending: 0}` when it is all drawn.
  - `{type: 'ended', id}` when a playing track reaches its end; `{type: 'error', message, for}` for a message it could not
    take (a track whose times do not increase).

**Look-ahead.** While a track plays, every 150 ms the map asks for what the views of the next 5 s (wall time, at the
current rate, every 0.4 s) will need, soonest first, after the view in hand: blocks (`blocks.js` `prefetch`) and atlas
sheets at the sizes in use (`near.js` `prefetch`, never more sheets than the layers left beside the view's own; an
embedded map on a desktop keeps 20 large-sheet layers instead of 10). These requests share the existing caps (4 in flight
each) and are kept from cancellation for 20 frames; what falls behind is released by the usual least-recently-used
eviction. A seek loads its own view first (look-ahead uses only the slots left free). Arriving atlas sheets and far tiles are put on the GPU
from the frame loop, not from the fetch's callback: sheets in 256-row strips, far tiles one or two at a time, about 2 ms
a frame each (a whole 1536 px sheet in one call held the main thread long enough to drop frames while panning). The map draws atlas sheets (32 and
96 px on MONET) in its cells; there is no separate 256 px picture per cell on the map, so at 200 px hexagons the
pictures are the 96 px sheets, magnified.

## ShuffleSnap grid: highlights

The grid (`shuffle.js`, `grid-tiles.js`) shows the same cells at other places, so it shows the hex view's highlights by
looking them up. When anything is highlighted (a filter, "Highlight additions", a collection switched off, a set's
isolated groups or its fill), `main.js` `litPicture` draws the hex view of the whole land once, offscreen
(4096 px on its longer side, `R.renderTarget`), with every selection in force but writing how lit each place is (`gl.js`
`uOut` 1: far tiles, set tiles for isolation multiplied in, and real cells where the map fits its cell budget) and, with
a set's fill, its set colors (`uOut` 2). Each grid square reads both at its cell's hex position (an RG16I texture of
the layout's `(q, r)`): photos of unlit cells are dimmed as the hex view dims them, a fill draws a frame in the group's
color, and the points of the hex ⇄ grid transition carry the same light and color. The picture is redrawn only when the
selection changes or while data it needs arrives; nothing is done when nothing is highlighted. Set outlines and region
previews are hex-only.

**Precision.** The lit picture has about 1.5 px per hexagon on MONET + 8 and TreeOfLife, about 1.1 on Re-LAION, and 14
on British Library (whose filters draw real cells): on the large maps a square can take its light from a neighbouring
cell (or, far out, from the far tiles' texels, which are coarser still), so isolated single cells can bleed; places the
land barely covers read the coverage-weighted texels around them.

## URL hash

`#map=<id>&bundle=<name>&x=<map x>&y=<map y>&z=<log2 px per map unit>&show=<0 everything | 1 light the additions>
&off=<collection keys, comma separated>&pv=1 (previews)&zg=1 (zoom guide)&fc=<facet>:<from>-<to> (a facet range by its bins' bounds, an open end left empty, e.g.
`fc=year:1840-1870`, `fc=year:-1700`)&cb=<set key | none>&so=0 (set outlines off)&sv=0 (fill by largest group off; both are on unless switched off, remembered per browser; old links with sv=1 still work)&iso=<kept groups,
comma separated>`. "Copy link" in the header writes it. An old `show=2` opens as `show=0`; `glow=` and `fo=` (options removed
2026-12-06) are ignored. The mode is not in the link: it
is each viewer's own setting.

## Page layout

One header bar across the top (as the 3D page): a button that collapses or expands the options panel, the map's
title, the `family › region` trail with counts (each part fits it on screen; on a phone it is cut short in the middle),
and Whole map / Copy link. The options panel is open by default on wide screens and closed on phones; the choice is
kept in local storage, and fitting and name placement use the screen area it leaves free. The zoom guide is off by
default ("Zoom guide" in the options); without it, the trail says at cell zoom what a tap on the cell does.
"→ 3D version" at the bottom of the options links the same data on the 3D site when `world3dUrl` is set.

## Filters (facets)

A map whose manifest lists facets (`manifest.baked.facets`, baked-8: the British Library year on `bl1m`, year and
field of study on `openalex125m`) gets one control per facet in the options. Maps without facets show nothing.

- A number facet: a two-handle range over its bins with the map-wide totals as a histogram behind it, the chosen
  range written out, and Clear. A category facet: its values with their totals, each a switch (one or several), and
  Clear.
- A selection lights each cell by the share of its pictures (or works) inside it, through the same path as "Light
  the additions" (the same ramp and dimming, applied after the cell is drawn); cells with nothing inside are dimmed.
  With additions lit too, a cell's light is the product of the two.
- **Several facets at once are counted exactly** when the bundle has a joint table (`manifest.baked.facets_joint`,
  joint-1; `openalex125m`): a cell's light is its works matching every filter over its works, so a lit cell always
  holds at least one such work and a cell with none is unlit. Two tables, and none of the per-facet tables nor
  `cells.bin`:
  - the far table (`joint.far.bin.gz`, 4.3 MB; exact counts per coarse hexagon of about 16 cells) is fetched by the
    worker in the background shortly after the map is up and idle, or at once when the options are opened or a filter
    is touched. The filter section shows the bytes arriving, then "ready"; a choice made earlier applies when it
    lands. It gives the far view's share picture (each coarse hexagon filled with its exact share), the map's exact
    total, and each facet's totals under the other's selection (the histogram and the value bars show those).
    The worker holds about 21 MB (it was about 110 MB with the per-facet tables and `cells.bin`), plus the share
    picture while it is made (8 MB at 2,048 px, 2 MB at 1,024 px on a phone).
  - per-cell pairs (`joint.blk.gzm`, one gzip member per block, about 40 KB) come by Range for the blocks being
    drawn. Until a block's pairs land its cells show their coarse hexagon's share (what the far view showed).
  - Trail: the map's count and a cell's are exact; a region's is exact once every block holding its cells is drawn
    (until then, and for a family, it is summed from coarse hexagons and marked "about").
  - How this scales: both tables are per cell and per coarse hexagon, not per work. 125M works on the same roughly
    1M cells grow them only by how many distinct year-field pairs a cell or hexagon holds (today 7.4 pairs per cell,
    38 per coarse hexagon), bounded by the 378 codes.
- Without a joint table, several facets multiply their shares per cell (a cell with half its works in the 1990s
  and half in Medicine is lit as a quarter); the true joint count is not in the data then, counts are marked
  "about", and a lit cell may hold no work matching both. One facet alone (`bl1m`) is always exact.
- Far tiles cannot carry an arbitrary selection. A map whose cells all fit the cell budget (700,000 desktop, 250,000
  phone) draws real cells at every zoom while a filter is on. A larger map lights its far tiles from a share picture
  of the land (2,048 px, 1,024 px on a phone) with the same ramp: from the joint far table, or else splatted by
  `facet-worker.js` from `cells.bin` and the per-facet tables (on the earlier 18.3M OpenAlex build that path would fetch year 4.6 MB,
  field 5.4 MB and `cells.bin.gz` 11 MB); cells are lit exactly once they are drawn.
- On a text map a cell is fully lit at twice the selection's map-wide share (at most the usual 20%) and any match at
  all lights it to 42%, so a thin selection still shows where it is and a match never looks like none.
- The trail's counts, the tag over a cell, the book (dimmed outside the selection,
  a count line, Only / First in range) and, on a text map, the list (rows outside dimmed, "n of m in ...", Only
  these) and the hover card (works inside first, the others dimmed) follow the filter.
- Hash: `fc=<key>:<from>-<to>` for a range (an open end left empty), `fc=<key>:=<Label>|<Label>` for values, facets
  joined by `;`.

## Text maps

A bundle with `manifest.kind = "text"` (format: "Text maps") is a map of titled rows with no pictures, and the page
changes accordingly:

- Cells keep their stored colour at every zoom (it is the density ramp); a legend at the bottom left shows the ramp
  with a few counts. No sheets, previews, thumbnails, members or far twin tiles are requested, and the switches about
  pictures (previews, additions) are hidden.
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

`HEXMAP_TIMELINE=<bundle folder>` (a timeline map, e.g. `.../live/openalex/bundles/2026-11`) checks the time bar, the
total rising month by month, a cell born later absent before its month, the hash round-trip and play stopping at the end.
`HEXMAP_DESIGN=bl1m` (bundles with `manifest.design`) checks coast contours, "Colour by" (none at first, outlines near
and far, legend isolation and keeping, the hover breakdown, the fill toggle, the link) and the baked picker thumbnail.
Every run also checks that the mode follows the system setting, that Appearance overrides it and is remembered, the
map chooser's keyboard behaviour, and hidden maps (the page again at `/hidden/` with one listed and two hidden maps: none
hidden in the chooser, one opened by `#map=<id>` listed as current without the other, gone again after choosing another).

`test/gesture.mjs` (GPU Chromium on the served page, default `http://127.0.0.1:5240/hunt-lab/hexmap/`, 2x and 3x,
both modes): pinch anchoring, lifting a finger, pan, wheel, "the picture after release is the picture before it", and
type sizes during a slow pinch on a picture map and a text map. `tools/modes.mjs` takes screenshots of maps at given
zooms in both modes on the GPU and reports main-thread ms per frame while panning and while zooming 1.5% a frame.

`make_test_map.py` runs the pipeline's own CLI (`python -m hexmap ... --config`) on synthetic vectors, so the test
reads what the real writer writes. The test serves the page and the bundles on 127.0.0.1, opens them headless
(Chromium, software WebGL), and checks that every zoom rung is reached, a book opens, a picture's information shows,
the toggle opens the other bundle at the same view, the header and panel controls work, the zoom guide is off by
default, and an old `show=2` link falls back to Everything. It also sweeps the zoom through the families range at
device scale 2 with far tiles arriving late, and fails if any frame changes much more than its neighbours (mean
luminance difference over the centre, scale-compensated; limit 8 and 3x the median + 3). The synthetic map is too flat
to show a flicker, so add real bundles with `HEXMAP_SWEEP=monet104-plus8,bl1m` (folders under `HEXMAP_DATA`).
`HEXMAP_FACETS=bl1m` checks a filter on a picture map (lit count against the manifest's totals, every cell drawn, the
book's count in range, Clear). `HEXMAP_TEXT=openalex125m` (folders under `HEXMAP_DATA`) adds the text-map checks (with
the bundle's filters, alone and combined, the far share picture, the hash and the list's marking when it has facets): every rung reached, nothing about
pictures requested, district names and cell text drawn, a hover showing titles, a click listing the cell's works.
`tools/sweep.mjs <url> [dpr] [w0] [w1] [steps] [far delay ms]` runs the same sweep on a served page.
`tools/shots.mjs` runs scripted screenshot jobs the same way.

The page draws at up to 3 device pixels per CSS pixel. Far tiles are picked in device pixels, and the view hands over
to exact cells once the deepest far level would be magnified (earlier on high-density screens).

## Files

`themes/` the design system (`system.js`, `deep-field.js`, `atlas.js`; `index.js` the appearance) · `keyframes.js` zoom
keyframes · `marks.js` names, count pills and a text cell's layout · `picker.js` the map chooser · `design.js` the
bundle's design data (coast field, set pyramids and counts) · `sets.js` colour by a set · `colour.js` the set palettes ·
`main.js` camera, input, frame, names, heads-up display and controls · `bundle.js` every fetch (sharded files, range
reads) · `blocks.js` + `block-worker.js` cells and borders by block · `far.js` far tile pyramids · `near.js` sheets and
`preview.js` optional continent previews · `book.js` the book and the large picture · `text.js` a text map's district names, district borders and cell text · `list.js` its list of works · `facets.js` + `facet-worker.js` filters (a year range, a set of values) · `gl.js` drawing ·
`polyline.js` baked border decoding · `fonts/` Source Sans 3 and Source Code Pro (OFL) · `tools/` synthetic data and screenshots · `test/` the smoke test and the gesture check.

## Audio source investigation

The drawer separates the cell's browsing preview, a selected source recording, and group-name evidence. Providers load
on request: YouTube (at the source start), Freesound, Internet Archive, SoundCloud, Jamendo, and native audio/video for
direct media files. Unsupported dataset/archive pages remain links. Closing/switching the source stops the old player;
starting a local preview removes the external player. Source segment bounds and stored preview bounds are distinct;
older previews explicitly have unknown extraction offsets. Details and records share one scroll surface on phones.

`audio_opus.meta_tile_pattern` optionally names gzip JSON records keyed by cell, partitioned on the audio 16×16 grid
(`{tq}`, `{tr}`); the drawer caches at most 24 tiles. Older bundles retain the bulk metadata fallback.
See `docs/audio-map-review-20261212.md` for source counts, naming findings, sampler changes and validation.
