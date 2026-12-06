# experiments/hexmap-design: a design study of the 2D hexagon map

**Open:** http://gsv.local:8800/hunt-lab/hexmap-design/ (LAN). Data: `/hunt-lab/data/hexmap-design/fixture/`.

The same small piece of real map drawn under several themes, with tools for studying what changes with zoom: a log
zoom slider (hexagon width in CSS px) with presets, one to four themes side by side locked to one view (tabs on a
phone), pins with notes (local storage, the link, JSON export/import; a starter set marks the transitions that matter),
a timeline of every layer against zoom read from the same keyframes the renderer uses, a tweak panel with "copy theme
JSON", legends, switches for highlights, names, thumbnails, 1x/2x pixels and simulated colour vision, and the
rationale per theme with the open decisions at the bottom.

Round 2 (2026-12-04): **Deep field** (dark) and **Atlas** (light) are the two modes of one design system
(`themes/system.js`; the header's light/dark button swaps them at the same view), on four kinds of map: photos,
engravings, text (OpenAlex) and audio (LAION-Audio-XL), with one shared density scale, a count pill, map-anchored
coast contours and dashes, and on picture maps a switch between density and the pictures' own colour. **Current**
(production, thresholds read from `visualizer/hexmap/`, its text and audio drawing from `text.js` and `audio.js`) is
the baseline; **Board** and **Atlas dark** are round-1 references. Canvas 2D, not the production WebGL, so a rule is a few lines to change; what would be costly to port is
written in each theme's `rationale.port` and in `THEMES.md`.

## Files

`index.html`, `style.css`, `app.js` (page, panes, slider, pins, tweaks, legends, hash) · `render.js` (the renderer) ·
`keyframes.js` (zoom stops and interpolation, shared by renderer and timeline) · `timeline.js` · `themes/*.js` (one per
theme, `themes/index.js` lists them) · `pins-starter.js` (the designer's pins) · `notes.js` (contact sheets, questions)
· `fonts/` (Source Serif 4, Source Sans 3, Source Code Pro; OFL) · `build_fixture.py` · `shots.mjs` + `contact.py`
(screenshots and contact sheets) · `check_colours.py` (the colour-vision check) · `fixture/` (the committed tables of
the two fixtures, for the record; the page reads the copies on /data2).

## Add a theme

Write `themes/<id>.js` (start from a copy of `atlas.js`; every token is listed in `THEMES.md`), add the id to
`themes/index.js`, deploy. While iterating: edit the file and press **Reload theme file**, or tweak on the page and
**Copy theme JSON** back into the file.

## Rebuild the fixture

```sh
/data2/hunt-lab/cluster/venv/bin/python build_fixture.py all     # or monet / bl1m / openalex / audio; writes /data2/hunt-lab/hexmap-design/fixture/
cp /data2/hunt-lab/hexmap-design/fixture/monet/{manifest,cells,geometry}.json fixture/monet/   # (and bl1m) to update the record
```

`monet`: 8 regions of `monet104-plus8` in 3 families (4,100 cells, 9 to 545 pictures per cell), including the
Prelinger region docked beside the original map (the highlight = "Light the additions"), long and short names, one-cell
straits and wider water. `openalex`: 7 regions of `openalex125m` (history, politics, law; 2,136 cells) with each cell's
label, district and first titles. `audio`: 7 regions of `audioxl365m` (piano and music-box sounds; 1,943 cells, 15%
with a playable clip) with labels, captions and the 32-bin waveforms. `bl1m`: 6 regions of British Library engravings (446 cells), highlight = published 1860 to 1879
(the year filter). Each cell's representative thumbnail comes from the bundle's own 32 and 96 px atlas sheets; 8 cells
per fixture carry their member pictures for the innermost zoom. Regions on these maps never touch: the coast is every
region's border.

## Deploy and screenshots

```sh
./deploy.sh                                             # -> ~/.agent/hunt-lab/hexmap-design/ (scripts under v/<stamp>/)
source ~/.nvm/nvm.sh
PLAYWRIGHT=/data2/hunt-lab/hexmap/tooling node shots.mjs --sheet --page     # -> /data2/hunt-lab/hexmap-design/shots/
```

`shots.mjs` reads the deployed page on the LAN server (127.0.0.1:8800); options `--themes`, `--fx`, `--zooms`, `--hl`,
`--col picture`. `sweep.mjs` steps the zoom 3% at a time and compares each frame with the previous one scaled about the
centre: anything that crawls, swims or pops shows as a spike.
Headless Chromium on gsv has only DejaVu system fonts, so Current's Georgia and system-ui fall back to DejaVu there.
