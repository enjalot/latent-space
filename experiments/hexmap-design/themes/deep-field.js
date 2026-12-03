/** Deep field: the map as a ship's tactical display or a star chart. An instrument, not a decoration. */
const CYAN = '#5fd3e6', ICE = '#d8f7ff', SIGNAL = '#ffb547', SPACE = '#04070b';

export default {
  id: 'deep-field',
  name: 'Deep field',
  short: 'science fiction',
  accent: CYAN,
  intent: 'A near-black field with luminous thin lines. Far out the cells are points of light whose brightness is how many '
    + 'pictures they hold, so dense regions read as bright nebulae and sparse edges fade into space; nothing on the map '
    + 'is coloured by the pictures until the pictures themselves appear. Closer, each cell becomes a lit panel inside a thin '
    + 'cyan frame on black, and the frame itself carries the count. Highlights are one signal colour (amber) on an '
    + 'otherwise cyan instrument. Type is monospaced capitals on dark readout plates with a cyan rule, so names and '
    + 'counts stay legible over any photograph; region names carry a readout line (cells, pictures), cells carry their '
    + 'count and, deep in, their grid coordinates. A faint map-anchored graticule with cross ticks is the only texture.',
  rationale: {
    for: 'A map that feels like a tool for exploring an unknown space; it fits the 3D viewer\'s console look the owner liked. Density is the first thing you see, and the single signal colour makes highlights unmistakable.',
    costs: 'Far out it throws away the pictures\' colours (every cell is cyan light), so two regions of equal density look alike until their names or pictures show. Black between cells makes thumbnails look like a contact sheet more than a land. Monospaced capitals are wide: long region names take more room.',
    port: 'All cheap: density colour is a per-cell ramp, the frame a line per cell edge with per-cell alpha, the graticule a few screen lines, the glow on the coast a second wider line at low alpha (no blur). Desaturating thumbnails at entry is one mix in the cell shader (here a canvas blend mode).',
  },
  stops: {
    hand: { w: 1.92, note: 'far raster hands over to real cells (as production)' },
    full: { w: 2.69, note: 'cells fully drawn' },
    regions: { w: 4.6, note: 'region names start (earlier than production: plated names can overlap land)' },
    panels: { w: 9, note: 'cells become framed panels (gap and edge lines)' },
    thumb: { w: 17, note: 'pictures start to show, desaturated' },
    readout: { w: 48, note: 'cells carry their count' },
    coords: { w: 140, note: 'cells carry their grid coordinates' },
    open: { w: 230, note: 'a cell opens into its pictures (as production)' },
  },
  fonts: {
    family: "'Source Code Pro', 'DejaVu Sans Mono', ui-monospace, Menlo, Consolas, monospace",
    region: "'Source Code Pro', 'DejaVu Sans Mono', ui-monospace, Menlo, Consolas, monospace",
    tag: "'Source Code Pro', 'DejaVu Sans Mono', ui-monospace, Menlo, Consolas, monospace",
  },
  palette: {
    water: SPACE, land: '#010306', ink: ICE, accent: SIGNAL, line: CYAN,
    families: ['#0c3442', '#1a2846', '#2e1f3e'],      // sector tints, seen only as a faint wash far out
  },
  density: {
    label: 'Pictures per cell: emitted light (cell brightness far out, frame brightness near in)',
    // the production scale puts most cells between 0.55 and 1 (median MONET cell 0.79), so the ramp spends its range there
    stops: [[0, '#07141b'], [0.5, '#0a2630'], [0.68, '#0f4554'], [0.82, '#1f7d92'], [0.93, '#6fd6ea'], [1, '#e6fbff']],
    legendCounts: [10, 30, 100, 300],
    check: 'Single-hue cyan ramp over the range cells actually use, L* 14 / 27 / 48 / 80 / 97, monotonic; under simulated protanopia, deuteranopia and tritanopia (Machado 2009, CIEDE2000) adjacent steps stay apart (min dE00 9.2, deuteranopia). Amber highlight vs cyan density is a blue-yellow contrast, the axis every common deficiency keeps.',
  },
  highlight: {
    label: 'Lit cells: amber frame and amber light; dimmed cells: a dark grey of their own picture',
    lit: SIGNAL,
    check: 'Amber (L* 79) against dim grey (L* < 25) and the cyan ramp: dE00 > 40 under all three simulations.',
  },
  layers: {
    water: { color: SPACE, texture: 'grid', ticks: true, gridPx: 120, textureColor: CYAN,
      textureStrength: [[0.5, 0.07], [10, 0.07], [40, 0.045], [120, 0]],
      rule: 'Near-black space with a map-anchored graticule (power-of-two spacing, the finer level fading in) and cross ticks; gone by 120 px.' },
    familyArea: { opacity: [[0.5, 0.35], [5, 0.22], ['thumb', 0]], fill: 'family',
      rule: 'Each family\'s sector (its land grown four cells into the water) as a faint coloured wash, fading out as pictures arrive.' },
    familyBorder: { opacity: [[0.5, 0.7], ['regions', 0.55], ['thumb', 0]], width: 1, color: CYAN, dash: [6, 4],
      rule: 'Sector boundaries: a dashed 1 px cyan line around each family\'s sector, until pictures arrive.' },
    far: { opacity: [['full', 1], ['full*1.04', 0]], rule: 'Pre-rendered far raster of the same density light (production\'s far tiles would carry it).' },
    land: { opacity: [['hand', 0], ['full', 1]], color: '#010306', rule: 'Pure black under the cells: the gap is empty space.' },
    fill: { opacity: [['hand', 0], ['full', 1]], source: 'density',
      rule: 'Every cell is lit by its count on a cyan ramp: far out the map is a field of light, dense regions brightest.' },
    gap: { width: [['panels*0.7', 0], ['panels', 0.8], [16, 1.4], [40, 2.2], [140, 3.2]], color: 'land',
      rule: 'Black between cells from 6 px (0.8 px at 9 px), growing to 3 px: each cell becomes a separate panel. Not earlier: a sub-pixel black grid shimmers.' },
    edge: { opacity: [['panels*0.8', 0], ['panels*1.3', 0.7], [30, 0.75], [120, 0.6]], width: [[7, 0.6], [40, 0.9], [200, 1.2]], color: CYAN, byDensity: true,
      rule: 'A thin cyan frame inside each cell, its brightness the cell\'s count (0.25 to 1): density stays visible once pictures cover the fill.' },
    coast: { opacity: [[0.5, 1], [20, 0.7], [80, 0.35]], width: [[0.5, 2.5], [10, 4], [60, 5]], color: CYAN, alpha: 0.13,
      rule: 'A soft cyan glow on the water side of every coast (a wide line at 13%), weakening as you come close.' },
    regionBorder: { opacity: [[0.5, 0.75], [4, 0.95]], width: [[0.5, 0.6], [5, 1], [30, 1.3]], color: '#8fe6f5',
      rule: 'Region coasts as a bright 0.6 to 1.3 px cyan line.' },
    density: { opacity: 1, fill: 0, light: 0, ring: 0, markers: 0,
      rule: 'Count is light: the cell\'s fill far out (fill source = density), the frame\'s brightness near in, a padded readout from 48 px.' },
    highlight: { opacity: 1, style: 'grey', dim: 0.22, glow: [[0.5, 0.85], ['thumb', 0.6], [40, 0]], edge: [['panels*0.8', 0], ['panels', 1.1], [30, 1.6], [120, 2.2]], litColor: SIGNAL, labelColor: SIGNAL,
      rule: 'Lit cells glow amber far out and get an amber frame from 6 px; dimmed cells drop to a dark grey of their own picture.' },
    thumb: { opacity: [['thumb', 0], ['thumb*1.55', 1]], inset: [['thumb', 0.8], [60, 1.6], [200, 2.5]], matColor: '#010306',
      saturation: [['thumb', 0.3], ['thumb*2.4', 0.85], [90, 1]], countLight: 0,
      rule: 'Pictures fade in from 17 to 26 px on a black mat, desaturated at first (30%) and in full colour by 90 px, so small mud reads as texture, not noise.' },
    pictures: { opacity: [['open*0.999', 0], ['open', 1]], gap: 2, radius: 0, bg: '#010306',
      rule: 'From 230 px a cell opens into its own pictures on a black panel, 2 px apart.' },
    familyLabel: { opacity: [[0.5, 1], [3.8, 1], ['regions*1.15', 0]], useBaked: false, size: [[0.5, 11], [4, 12.5]], weight: 600, upper: true, tracking: 0.26,
      color: ICE, halo: 0, plate: 0.72, plateColor: '#03080ce6', plateRadius: 1, padX: 8, padY: 4, readout: [[0.5, 0.9], [3.8, 0.9], ['regions*1.15', 0]], readoutSize: 9, readoutColor: CYAN,
      rule: 'Sector names: monospaced capitals tracked wide on a dark plate, with a readout line (regions, pictures), cross-fading with region names around 4.6 to 5.3 px.' },
    regionLabel: { opacity: [['regions*0.85', 0], ['regions', 1], ['thumb', 1], ['thumb*1.4', 0]], useBaked: true, size: 11, weight: 600, upper: true, tracking: 0.06,
      color: ICE, halo: 0, plate: 0.86, plateColor: '#03080ce6', plateRadius: 1, plateRule: 2, plateLineColor: CYAN, padX: 7, padY: 3,
      readout: [['regions*1.4', 0], ['regions*1.9', 0.95], ['thumb', 0.95], ['thumb*1.4', 0]], readoutSize: 9, readoutColor: CYAN,
      rule: 'Region names in monospaced capitals on a dark plate with a cyan rule, a readout line (cells, pictures) from 9 px; they leave as pictures come in.' },
    cellTag: { opacity: [['readout*0.8', 0], ['readout', 1]], size: 9.5, weight: 600, format: 'pad', coords: [[0.5, false], ['coords', true]], position: 'corner',
      color: ICE, litColor: SIGNAL, plate: 0.85, plateColor: '#02060ae6', plateRule: 1.5, plateLineColor: CYAN, padX: 4, padY: 1.5, plateRadius: 1,
      rule: 'From 48 px each cell carries its count, zero-padded, on a dark corner plate; from 140 px its grid coordinates too.' },
  },
  tweaks: [
    { label: 'Gap width', path: 'layers.gap.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Frame line width', path: 'layers.edge.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Coast glow', path: 'layers.coast.alpha', kind: 'number', min: 0, max: 0.5, step: 0.01 },
    { label: 'Region name size', path: 'layers.regionLabel.size', kind: 'scale', min: 0.7, max: 1.6, step: 0.02 },
    { label: 'Graticule', path: 'layers.water.textureStrength', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Highlight frame', path: 'layers.highlight.edge', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Pictures from', path: 'stops.thumb', kind: 'stop', min: 8, max: 60, step: 0.5 },
    { label: 'Panels from', path: 'stops.panels', kind: 'stop', min: 3, max: 30, step: 0.5 },
    { label: 'Readouts from', path: 'stops.readout', kind: 'stop', min: 20, max: 200, step: 1 },
  ],
};
