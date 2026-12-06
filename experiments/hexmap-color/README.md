# experiments/hexmap-color: colour for subsets and overlays, with density, and 2.5D

**Open:** http://gsv.local:8800/hunt-lab/hexmap-color/ (LAN). Data: `/hunt-lab/data/hexmap-color/fixture/`.

The second design study of the 2D hexagon map (the first is `experiments/hexmap-design/`, whose decisions this one keeps:
Deep field and Atlas, the count pill, the map-anchored coast, nothing crawls, hexagon size never encodes count). The same
real patches of map are drawn under different **encodings** of subsets: one to four side by side at one view, flat or
extruded (2.5D), in both modes.

What is on the page: the scenarios with numbers that say why they are hard; nine encodings (dominant hue, ordered month
palettes, bivariate, value-suppressing, composition glyphs, map-anchored dither, texture, set outlines with names on the
map, the highlight baseline), each a small object in `encodings.js`; legend hover isolation, brushing, a time scrubber
with play, small multiples; a 2.5D view (WebGL prisms, single or stacked by group) with hover lift, see-through
neighbours, drop line and readout; palette evidence (swatches with names, ΔE matrices in four visions, failing pairs that
light on the map, size strips at 2 to 16 px on both grounds, how many colours a palette can hold); a self-test (which
group is this?) kept in the browser; pins, a tweak panel with Copy JSON, contact sheets; the recommendation and the
owner's questions (`notes.js`).

## Files

`index.html`, `style.css`, `app.js` (page, panes, legends with isolation and brushing, readout, hash) · `encodings.js`
(scenario preparation and the encodings, each a small object) · `colour.js` (OKLab/OKLCH, ΔE, CIEDE2000, colour-vision
simulation, the palettes and the palette optimiser) · `flatgl.js` (the flat map's cells on the GPU) · `extrude.js` (the 2.5D view: WebGL prisms) ·
`base/` (a **copy** of the first study's `render.js`, `keyframes.js` and the two mode themes, taken at commit 13f1d1d;
`render.js` gains three hooks: `o.colour`, `o.overlay`, `o.cells === false`) · `build_groups.py` (fixtures) ·
`notes.js` (recommendation, questions, references, designer's pins) · `shots.mjs` (screenshots), `sheets.mjs` +
`contact.py` (contact sheets), `sweep.mjs` (no-crawl zoom sweep), `perf.mjs` (frame times) · `deploy.sh`.

## Add an encoding

In `encodings.js`, copy `dominant` (about 25 lines): `colour(i, S, E)` returns a cell's colour from its counts per group
(`S.cnt`, `S.dom`, `S.share`, `S.cover`, `E.cw` density), `groupColour(g)` the group's colour; `params` become the
card's selects; `carries` and `sacrifices` are shown under it. Add it to `ENCODINGS`.

## Fixtures

```sh
/data2/hunt-lab/cluster/venv/bin/python build_groups.py all    # -> /data2/hunt-lab/hexmap-color/fixture/{monet,world,bl1m,openalex}
```

Each patch is cut with the first study's builder (imported, unchanged), then `groups.json` lists its scenarios and
each scenario is one little-endian u16 file: cells x groups, then a "rest" column (items in no group).

- `monet`: MONET plus 8, 17 regions around "Domestic genre scenes" (4,906 cells). Twelve monthly additions
  (**simulated** from the real arrival pattern: real new territories land whole in a month, the real pictures added inside
  existing cells are split between five months by smooth map-anchored fields, July is a synthetic thin sprinkle); the
  collections present (real); the additions (real).
- `world`: the whole MONET plus 8 map in coarse hexagons of 16 x 16 cells (11,118): nine collections (real).
- `bl1m`: British Library, 13 regions (1,806 cells): twelve periods of publication from the decade facet (real);
  1860-1879 (real).
- `openalex`: OpenAlex, 6 regions around "Signal Processing & Control" (4,148 cells): nine fields + other (real), twelve
  periods (real), field x period from the exact joint table (real), 2020 and later (real).

## Deploy, screenshots, checks

```sh
./deploy.sh
source ~/.nvm/nvm.sh; export PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling
node shots.mjs --fx monet --modes dark,light --zooms 4,9,30 [--tilt 1] [--st '{"hstack":"stack"}']
node sheets.mjs && /data2/hunt-lab/cluster/venv/bin/python contact.py     # -> /data2/hunt-lab/hexmap-color/shots/sheets/
node sweep.mjs [--fx monet --sc months --encs months,dither,texture,composition]   # no residual spikes = nothing crawls or pops
node perf.mjs [--n 2] [--fx world --w 4] [--tilt 1]                                # frame times while wheeling and pinching, settle, hover
node gesture.mjs                                                                     # pinch, lift one finger, pan, lift, wheel: nothing may jump (flat and 2.5D)
```

Headless runs use the GPU (ANGLE on Vulkan, `--use-angle=vulkan --enable-gpu`); the repository's default launch is
software GL (SwiftShader), in which the 2.5D view is about 100 times slower than in a person's browser.

## Interaction (2026-12-05, round 3)

Flat cells are drawn on the GPU (`flatgl.js`: one instanced quad per cell, the hexagon, gap, rounded corners and density
frame cut in the fragment shader). Water, coast contours and borders (below) and glyphs, pills and names (above) are
Canvas 2D layers redrawn at their true size every frame the view changes, so the picture during a gesture is the picture
you get if you stop there: nothing is deferred, scaled or swapped on release. Names are thinned by gates precomputed per
map and mode (the greedy placement run at 122 zooms; a name's alpha is a function of zoom alone), so they never pop while
zooming. Text cells: layouts memoised per 1% zoom step and prefetched in idle time for the next steps; the switch from key
words to the whole label is a cross-fade; a cell's type size moves at most 0.5 px per step. Gestures are pointer events
only, anchored at the pinch midpoint, restarted from the current view whenever a finger goes down or lifts. `gesture.mjs`
checks all of it (anchoring to a pixel; the frame before release equals the frame 500 ms after, for pinch, wheel and
slider; type sizes change by at most a pixel between draws). Main-thread ms per frame while wheeling or pinching (RTX
5090, Chromium, 2x), median (p95): patch 4,906 cells 0.4 to 1.3 (p95 3.0); whole map 11,118 cells 1.1 to 2.4 (p95 6.6);
OpenAlex at 50 px with every cell's words, two panes: 0.4 to 1.8 (wheel bursts p95 13). Not run in WebKit.

## Results so far (2026-12-05)

- Hover costs 0.3 to 0.7 ms flat and 0.5 to 2 ms in 2.5D (only the overlay, and in 2.5D the prisms, redraw); a 2.5D
  pan 1 to 1.3 ms of main thread on 4,906 and 11,118 cells. Flat pan or zoom redraws the map: about 60 ms at 9 px on the
  4,906-cell patch (the first study's Canvas 2D renderer).
- No crawl and no pops on any encoding (sweep.mjs, OpenAlex fields and MONET months, 2 to 60 px).
- Palettes: eight colours hold a worst pair of about ΔE 12 (normal), 10 (protan, deutan), 7 (tritan); twelve hold 8 to
  10 and 6.6 to 7.5. The best four quarter hues with three lightness steps reach about 4 across all visions.
