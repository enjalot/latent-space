# experiments/hexmap-color: colour for subsets and overlays, with density, and 2.5D

**Open:** http://gsv.local:8800/hunt-lab/hexmap-color/ (LAN). Data: `/hunt-lab/data/hexmap-color/fixture/`.

The second design study of the 2D hexagon map (the first is `experiments/hexmap-design/`, whose decisions this one keeps:
Deep field and Atlas, the count pill, the map-anchored coast, nothing crawls, hexagon size never encodes count). The same
real patches of map are drawn under different **encodings** of subsets: one to four side by side at one view, flat or
extruded (2.5D), in both modes.

## Files

`index.html`, `style.css`, `app.js` (page, panes, legends with isolation and brushing, readout, hash) · `encodings.js`
(scenario preparation and the encodings, each a small object) · `colour.js` (OKLab/OKLCH, ΔE, CIEDE2000, colour-vision
simulation, the palettes and the palette optimiser) · `extrude.js` (the 2.5D view: Canvas 2D, painter's order) ·
`base/` (a **copy** of the first study's `render.js`, `keyframes.js` and the two mode themes, taken at commit 13f1d1d;
`render.js` gains three hooks: `o.colour`, `o.overlay`, `o.cells === false`) · `build_groups.py` (fixtures) ·
`shots.mjs` (screenshots) · `deploy.sh`.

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

## Deploy and screenshots

```sh
./deploy.sh
source ~/.nvm/nvm.sh; PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node shots.mjs --fx monet --modes dark,light --zooms 4,9,30 [--tilt 1]
```
