/** Current: the production page (visualizer/hexmap, 2026-12-03) as faithfully as Canvas 2D allows.
 *  Every number below is read from the production code; the comment names the line it comes from.
 *  Production draws at the screen's own density, so the thresholds that depend on it are given for a 2x screen. */
const ringGap = w => { const k = w / Math.sqrt(3); return 2 * 0.866 * k * Math.min(0.12 * Math.min(1, Math.max(0, (w - 6) / 24)), 5 / k); };
const ca = w => Math.min(1, Math.max(0, (w - 1.2) / 2.5));

export default {
  id: 'current',
  name: 'Current',
  short: 'production',
  accent: '#f0c25a',
  intent: 'The page as it is today: one flat colour per cell far out (pre-rendered tiles), real cells from about 2 px, '
    + 'a ring between cells whose amber brightness carries the count, family names in spaced serif capitals far out, '
    + 'region names in bold sans with a dark halo (a dark plate from 12 px), one thumbnail per cell from 14 px, and the '
    + 'cell opening into its own pictures at 230 px. This is the baseline every other direction is measured against.',
  rationale: {
    for: 'The baseline. It is already tuned against flicker and seams; it works on the 104-million-picture map.',
    costs: 'Several hard switches (line colour at 6 px, plate at 12 px, thumbnails at 14 px) and a brightness-for-count rule that also darkens the thumbnails of sparse cells. The ring between cells is the count glow, so "the space between" and "how many" are the same thing.',
    port: 'Nothing to port: this is the WebGL page. Differences here come from Canvas 2D (no texture mipmaps for the far raster, slightly different antialiasing).',
  },
  stops: {
    hand: { w: 1.92, note: 'far tiles hand over to real cells (cellA starts): min(2.5, sqrt3 x deepTexelsPerUnit / (0.9 x dpr)); 2.5 px on a 1x screen' },
    full: { w: 2.69, note: 'cells fully drawn, far tiles gone (wHand x 1.4)' },
    families: { w: 2.2, note: 'the "Families" rung' },
    regions: { w: 5.5, note: 'region names start (labels.json z_regions)' },
    ring: { w: 6, note: 'ring between cells and region lines turn light (ringFrom = 6 without previews)' },
    busy: { w: 12, note: 'region names swap their halo for a dark plate' },
    thumb: { w: 14, note: 'thumbnails switch on (near.js thumbOn) and region names end (z_thumb)' },
    cells: { w: 24, note: 'the "Cells" rung' },
    open: { w: 230, note: 'a cell of 91 pictures or fewer opens into its pictures (near.js openPx)' },
    pictures: { w: 300, note: 'the "Pictures" rung' },
  },
  fonts: {
    family: "Georgia, 'DejaVu Serif', 'Times New Roman', serif",
    region: "system-ui, -apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif",
    tag: "system-ui, -apple-system, 'DejaVu Sans', sans-serif",
  },
  palette: {
    water: '#131b21',        // gl.js R.begin: uCol 0.075, 0.105, 0.13
    land: '#2a2c2b',         // main.js LAND 0.165, 0.172, 0.168 (the ring's base)
    families: ['#2a2c2b', '#2a2c2b', '#2a2c2b'],
    ink: '#f4f0e6',
    accent: '#f0c25a',
  },
  density: {
    label: 'Pictures per cell: amber ring between cells (from 6 px) and brightness of the cell (all zooms)',
    // gl.js: ring = mix(LAND, glow, pow(cw, 1.6) * 0.8), near-empty cells a dark rim; cw = log1p(count) / log1p(p995)
    ring: { from: '#2a2c2b', to: '#f2b861', gamma: 1.6, max: 0.8, rim: true },
    stops: [[0, '#171818'], [0.25, '#2a2c2b'], [0.6, '#7a6142'], [1, '#c79a5e']],
    legendCounts: [10, 30, 100, 300],
    check: 'Amber on near-black: L* 8 / 18 / 43 / 67, monotonic, so it reads in grey and under all three simulations (adjacent dE00 about 6, the weakest of the five); but it is visible only where the ring is wider than a pixel (from about 20 px).',
  },
  highlight: {
    label: 'Lit by the share of added pictures (2% to 20% of the cell); others become a dark grey of their own picture',
    lit: '#f0c25a',
    check: 'Lit versus dimmed is a lightness difference (dimmed = 30% grey), safe under every colour-vision deficiency; new region names turn amber.',
  },
  layers: {
    water: { color: '#131b21', texture: 'noise', textureStrength: 0.07, rule: 'Procedural noise anchored to the map, 0.9 to 1.12 of the water colour (gl.js WATER_FS).' },
    far: {
      opacity: [['full', 1], ['full*1.04', 0]],
      rule: 'Pre-rendered tiles: a flat colour per cell at hexagons 3.5 px wide, brightness by count; drawn until the cells are complete (w < wFull + 0.1).',
    },
    land: { opacity: [['hand', 0], ['full', 1]], color: '#2a2c2b', rule: 'Under the cells: the ring colour (LAND), seen only where the ring is wider than zero.' },
    fill: {
      opacity: [['hand', 0], ['full', 1]], source: 'mean', saturation: 1,
      rule: 'Cells cross-fade in over the far tiles between wHand and 1.4 x wHand, each the mean colour of its representative picture.',
    },
    gap: {
      width: [[6, 0], [10, ringGap(10)], [14, ringGap(14)], [20, ringGap(20)], [30, ringGap(30)], [40, ringGap(40)], [72, ringGap(72)]],
      color: 'land',
      rule: 'The ring: 0 below 6 px, then 12% of the hexagon by 30 px, capped at 5 map px each side (8.7 px between two cells) (main.js inset).',
    },
    edge: { opacity: 0, rule: 'No line around each cell: the ring is the edge.' },
    coast: { opacity: 0, rule: 'No coast treatment: water meets land at the region line.' },
    regionBorder: {
      opacity: [[1.2, 0], [2, ca(2) * 0.55], [3, ca(3) * 0.55], [3.7, 0.55], ['ring*0.999', 0.55], ['ring', 0.8]],
      width: [[7.99, 0.7], [8, 1.1], [29.9, 1.1], [30, 1.5]],
      color: [['ring*0.999', '#0d1214'], ['ring', '#e0d9c4']],
      rule: 'Region outline: dark 0.7 px lines fade in from 1.2 px; at 6 px they swap to cream at 0.8, widths step 0.7 / 1.1 / 1.5 px at 8 and 30 px.',
    },
    familyBorder: { opacity: 0, rule: 'Off (famLineA = 0): the baked family borders wrap every territory and read as busy. Family outlines are an optional switch.' },
    familyArea: { opacity: 0, rule: 'No country fill.' },
    density: {
      opacity: 1, ring: [['ring', 0], ['ring*1.01', 1]], light: 0.45, fill: 0, markers: 0,
      rule: 'Count as brightness (0.42 to 1 of the colour, at 0.45 strength) at every zoom, thumbnails included; from 6 px the ring glows amber by count.',
    },
    highlight: {
      opacity: 1, style: 'grey', dim: 0.24, edge: 0, labelColor: '#f0c25a',
      rule: 'Dimmed cells turn a dark grey of their own picture (0.3 of its grey); lit by smoothstep(2%, 20%) of added pictures, part-lit if any.',
    },
    thumb: {
      opacity: [['thumb*0.999', 0], ['thumb', 1]], inset: 0, radius: 0, saturation: 1,
      rule: 'From 14 px each cell shows its representative picture, filling the hexagon inside the ring; 32 px sheets, 96 px once the hexagon is wider than 32 device px.',
    },
    pictures: {
      opacity: [['open*0.999', 0], ['open', 1]], gap: 1, radius: 0, bg: '#1d1e1e',
      rule: 'From 230 px a cell of 91 pictures or fewer is replaced by its own pictures on a square grid inside the hexagon (Morton order).',
    },
    familyLabel: {
      opacity: 1, useBaked: true, size: 15, weight: 400, tracking: 0.2, upper: true, color: '#f6ecce', halo: 5, haloColor: '#080b0ee6', plate: 0,
      rule: 'Family names from the baked table (here about 0.4 to 4 px): Georgia 15 px capitals, 0.2 em tracking, cream with a 5 px dark halo; 0.25 zoom-step fades.',
    },
    regionLabel: {
      opacity: [['regions', 0], ['regions*1.19', 1], ['thumb*0.92', 1], ['thumb', 0]], useBaked: true, size: 13, weight: 600, color: '#f4f0e6',
      halo: [['busy*0.999', 4.5], ['busy', 0]], haloColor: '#080b0eeb',
      plate: [['busy*0.999', 0], ['busy', 0.78]], plateColor: '#101214', plateRadius: 5, plateLine: 0,
      rule: 'Region names at the baked anchor and wrap from 5.5 to 14 px: bold sans 13 px with a 4.5 px dark halo, swapping to a dark plate at 12 px.',
    },
    cellTag: { opacity: 0, rule: 'No text on cells; a hover tag ("86 pictures, click to open") follows the pointer from 14 px.' },
  },
  tweaks: [
    { label: 'Ring (gap) width', path: 'layers.gap.width', kind: 'scale', min: 0, max: 2, step: 0.05 },
    { label: 'Region line width', path: 'layers.regionBorder.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Region name size', path: 'layers.regionLabel.size', kind: 'scale', min: 0.6, max: 1.6, step: 0.02 },
    { label: 'Name halo', path: 'layers.regionLabel.halo', kind: 'scale', min: 0, max: 2, step: 0.05 },
    { label: 'Count brightness', path: 'layers.density.light', kind: 'number', min: 0, max: 1, step: 0.01 },
    { label: 'Dimmed level', path: 'layers.highlight.dim', kind: 'number', min: 0, max: 0.8, step: 0.01 },
    { label: 'Thumbnails from', path: 'stops.thumb', kind: 'stop', min: 6, max: 60, step: 0.5 },
    { label: 'Cells open at', path: 'stops.open', kind: 'stop', min: 80, max: 400, step: 5 },
  ],
};
