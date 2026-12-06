# Writing a theme

**Round 2 (2026-12-04):** the two themes going forward are one design system, `themes/system.js`, in two modes:
`deep-field.js` (dark) and `atlas.js` (light). `system(M)` builds the whole theme (stops, layers, keyframe positions,
what a text or audio map changes, the picture-colour option) from a mode object `M` that holds only palette and
character (fonts, plates or halos, texture, frames). To change when something happens, edit `system.js`, and both
modes follow; to change how it looks in one mode, edit that mode's file. A third mode is a third `system({...})` call.
`current.js` (production), `board.js` and `atlas-dark.js` (round-1 references) are standalone objects in the format below.

A theme is one file, `themes/<id>.js`, exporting a plain object. List its id in `themes/index.js`. The renderer
(`render.js`) and the timeline (`timeline.js`) both read it through `keyframes.js`, so what the timeline shows is what
is drawn. Edit the file, press **Reload theme file** on the page; or tweak on the page and **Copy theme JSON** back
into the file. `atlas-dark.js` shows how to derive a theme from another (clone, then override colours).

## Zoom and keyframes

Zoom `w` is the hexagon's width on screen in CSS px, on a log scale from 0.5 to 400. Any property may be a constant or
a keyframe list `[[at, value], ...]`:

- `at` is a number (px), a named stop (`'thumb'`), or a stop times a factor (`'thumb*1.5'`). Use stops for anything you
  may want to move: dragging a stop on the timeline (or its tweak slider) moves every keyframe that names it.
- Values interpolate linearly in log(w) between keyframes and hold flat outside them. Numbers and colours
  (`'#rrggbb'`, `'#rrggbbaa'`) interpolate; anything else (a string, a boolean, a dash array) is held until the next
  keyframe: a swap. For a hard switch use two keyframes, `[['busy*0.999', 4.5], ['busy', 0]]`.

## Kinds of map and variants

- `kinds: { text: {...}, audio: {...} }`: what a text or audio map changes, as `{ 'dotted.path': value }`; applied by the
  page when such a fixture is open (before your tweaks).
- `variants: { picture: {...} }`: the same, applied on picture maps when Cell colour = the pictures' own colour.

## The rules every theme keeps

- **Nothing crawls.** Anything placed along or across the map is in map units: coast contours sit at fixed map
  distances (`coast.contours`) and fade in and out by their on-screen distance; dashes (`mapDash`, the default for
  every dashed border) are power-of-two lengths in map units with a cross-fade between levels and their phase counted
  from each line's start; grids and paper step between power-of-two map sizes. Check with `node sweep.mjs`.
- **Shared density.** `density.scale: 'map'` (the default): position = (log count - log lo) / (log hi - log lo) with lo,
  hi the map's own 2nd and 99.5th percentile (production's text-map rule); `'production'` = log1p(count) /
  log1p(p995), production's picture rule (Current only). One ramp per mode, the same for pictures, text and audio.
- **One ink per mode.** A ramp that text sits on is capped in luminance so one type colour has 4.5:1 or more on every
  cell (dark: L* 43 at most under ice type; light: L* 72 at least under dark type).
- **Count pill**: bottom centre, centre at 0.66 R, height at most 0.3 R (never over the middle of a picture),
  abbreviated (`format: 'short'`: 999, 1.2K, 12K, 1.2M), opaque with a hairline in the other tone; the count
  only (no coordinates: they read as noise); left out when even the count does not fit the narrowing foot.
- **Text and audio cells never list their contents.** The largest state is the full label, the count pill and (audio)
  the small waveform and playing state; a click outlines the cell (`palette.select`) and opens its titles or clips in
  the page's side panel.
- **The coast is always there.** Contours are a nested set at fixed map distances (each level half the last); a level
  shows while 5 to 44 px from the coast, so two or three lines stay near it at every zoom.
- **Pictures are optional.** Sheets are at most 1024 px a side, fetched lazily (only pages holding cells in view at a
  zoom that draws pictures), capped in memory with eviction, tried twice; a cell whose page is missing keeps its flat
  colour. Start-up needs only the cell tables and the theme files.

## Top level

| key | meaning |
| --- | --- |
| `id`, `name`, `short`, `accent` | identity; `accent` colours the theme's timeline band, pins and chips |
| `intent` | a paragraph: what the direction is (shown on the page) |
| `rationale: { for, costs, port }` | what it is for, what it costs, what would be hard to port to the WebGL page |
| `stops: { name: { w, note } }` | named zooms; `hand` and `full` (far tiles to cells) and `open` (cells open into pictures) are production's and should stay |
| `fonts: { family, region, tag }` | CSS font stacks. Bundled: Source Serif 4, Source Sans 3, Source Code Pro (`fonts/`, OFL) |
| `palette: { water, land, ink, accent, families: [3 colours] }` | `families[i]` is used wherever a layer says `'family'` |
| `density: { label, stops, legendCounts, check, ring?, pips? }` | `stops`: ramp `[[0..1, colour]]` over the production count scale `log1p(count) / log1p(p995)` (most cells sit between 0.55 and 1: spend the ramp there). `ring`: the count glow between cells (Current). `pips`: count thresholds for 1..5 markers |
| `highlight: { label, lit, check }` | legend text; `check` states the colour-vision check you ran (`check_colours.py`) |
| `layers: { ... }` | below; a missing layer is off |
| `tweaks: [{ label, path, kind, min, max, step }]` | the page's live controls. `kind`: `scale` (multiplies a constant or every keyframe value), `number` (replaces), `stop` (moves a named stop) |

## Layers and their properties

Every layer has `opacity` (default 1) and `rule`, one plain sentence the timeline shows on hover. Widths and sizes are
CSS px on screen.

| layer | properties |
| --- | --- |
| `water` | `color`, `texture` (`none` · `noise` production's map-anchored noise · `grid` graticule, `ticks`, `gridPx` · `paper` · `scan`), `textureStrength`, `textureColor` |
| `familyArea` | country fill: each family's land grown four cells into the water, split at mid-water. `fill` (`'family'` or a colour) |
| `familyBorder` | the country outline: `width`, `color` (`'family'` allowed), `dash` ([on, off]), `band` (px of the country's colour inside its own outline: two countries sharing a border each show theirs), `bandColor`, `bandOpacity`, `casing`, `casingColor`, `casingOpacity` |
| `coast` | the water side of every region outline, under the land: `width` + `color` + `alpha` (a shore band or glow), `ripples` (count of water-lines), `rippleStart`, `rippleGap`, `rippleWidth`, `rippleColor`, `rippleAlpha` |
| `far` | the pre-rendered far raster (the theme's own cell fill at hexagons 3.5 px wide, as production's far tiles). Keep `[['full', 1], ['full*1.04', 0]]` |
| `land` | under the cells, fills the gap: `color` (a colour or `'family'`) |
| `fill` | the cell: `source` (`mean` picture colour · `family` · `land` · `density`), `saturation`, `tint` + `tintMix`, `radius` (rounded corners, px) |
| `gap` | `width` (total px between two cells), `color` (`land` · `family` · `water`) |
| `edge` | a line inside each cell: `width`, `color`, `style` (`line` · `bevel` with `light`, `dark`), `byDensity` (alpha follows the count) |
| `regionBorder` | the region outline over the cells: `width`, `color` (`'family'` allowed), `dash`, `band` (px of tint just inside), `bandColor`, `bandOpacity`, `casing` |
| `density` | `fill` (mix the ramp into the cell), `tone` (darken/lighten the cell's own colour by count), `light` (production's count brightness, also on thumbnails), `ring` (count glow in the gap, needs `density.ring`), `markers` (pips), `markerColor`, `markerPlate`, `markerLine`, `markerY` |
| `highlight` | strength when highlights are on: `style` (`grey` production: dimmed = dark grey of its own picture · `wash` into `washColor`), `dim` (how much of a dimmed cell remains), `glow` (lit flat fill tinted `litColor`), `edge` (px outline on lit cells), `litColor`, `labelColor` (added regions' names), `hatch` + `hatchColor` + `hatchGap` (fog over dimmed cells) |
| `thumb` | the representative picture: `inset` (mat px), `matColor`, `radius`, `saturation`, `tint` + `tintMix`, `countLight` (0 turns off count brightness on pictures), `frame`, `frameColor`, `frameOpacity` |
| `pictures` | a cell's own pictures (from 230 px, cells of 91 pictures or fewer; 8 cells per fixture carry them): `gap`, `radius`, `bg` |
| `familyLabel`, `regionLabel` | `size`, `weight`, `italic`, `upper`, `tracking` (em), `lineHeight`, `color`, `halo` (px), `haloColor`, `plate` (opacity), `plateColor`, `plateRadius`, `plateLine`, `plateLineColor`, `plateDouble`, `plateRule` (a bar on the left), `padX`, `padY`, `readout` (opacity of a counts line), `readoutSize`, `readoutColor`, `useBaked` (families: the baked zoom range per name; regions: the baked later start of thinned names). Wraps and anchors are always the baked ones; names are thinned against each other, most pictures first |
| `cellTag` | the count pill: `size`, `weight`, `color`, `litColor`, `format` (`short` · plain · `pad`), `padX`, `padY`, plate properties as above |
| `districtLabel` | district names on text and audio maps (baked anchors, thinned under region names): label properties as above |
| `cellLabel` | a text or audio cell's own words: `content` (`key`: the two longest words of the label's first part on one line · `full`: the whole label wrapped to the hexagon, never hyphenated, cut with an ellipsis), `position` (`upper` for audio, above the waveform), `size`, `weight`, `color`, `lineHeight`, `count: 'line'` (production: the count under the text) |
| `cellTitles` | the first titles or captions under the label: `size`, `weight`, `color`, `max` |
| `clip` | audio: `content` (`dot` · `mini` 6 bars · `full` 32 bars), `dotFrom`, `color` (a colour or `centroid`) |
| `playing` | audio, the clip under the crosshair: `color`, `ring` (px), `cross`, `backing` |
| `coast` (round 2) | `contours` (map units, e.g. doubling 0.375 .. 24), `contourStyle` (`line` · `band`), `contourColor`, `contourAlpha`, `contourWidth`, `contourMinPx`, `contourMaxPx` |
| `fill` (round 2) | also `lumFloor` (dark: lift dark colours to this share of white), `lumCeil` (light: cap pale colours) |
| `density` (round 2) | also `fade` (light: sparse cells fade toward the land) |

## Porting notes (Canvas 2D here, WebGL2 in production)

Cheap in WebGL: anything per cell (fill, tone, tint, saturation, dimming, alpha, rounded hexagon by distance test, bevel
as two line sets, edge alpha by count), lines along baked polylines, tiled textures (paper, hatching, noise, scan
lines), text as sprites with the halo or plate baked in, quads for pills and pips.

Needs new baked data: water-lines and inside bands need a distance to the coast (a small distance texture per far tile
or block, or inset polylines baked with the borders); dashes need a running length per polyline vertex; family
countries need their grown, split outlines baked like `borders.family.bin`.

Avoid: blur and drop shadows (two strokes at low alpha instead), blend modes other than alpha (the canvas uses
`saturation` to desaturate, which in WebGL is one `mix` with the luma), per-pixel noise on pictures.
