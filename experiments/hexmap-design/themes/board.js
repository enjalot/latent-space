/** Board: territories that read as land on a table, in the manner of Civilization and printed strategy maps. */
const INK = '#3b2a1a', OXBLOOD = '#7a2e24', PAPER = '#efe4c8', CARD = '#f7f0dd';

export default {
  id: 'board',
  name: 'Board',
  short: 'strategy board',
  accent: '#b5482f',
  intent: 'Paper water with engraved water-lines around every coast, land as tiles. Each family is a country with its own '
    + 'muted colour, and that colour stays the cells\' fill until the pictures arrive, so far out the map is a political '
    + 'map (three or so colours, never the pictures\' average). How many pictures a cell holds is tone: denser cells are '
    + 'printed darker. Countries are bounded at sea by dashed oxblood lines with a tint of each country on its own side, '
    + 'the way national borders are drawn on a map; regions are provinces with an inked coast and a coloured band just '
    + 'inside it. Closer, every cell is a bevelled tile and its picture sits on a cream card inside the tile; from 30 px '
    + 'small ink pips (1 to 5) count the pictures, like resource markers. Region names are set in a serif on small '
    + 'cartouche plates; country names in wide-spaced capitals. A highlight is a fog of war: dimmed cells are covered with '
    + 'a paper wash and hatching, lit cells keep their colour and get a red ink outline.',
  rationale: {
    for: 'The owner\'s own words: a board game, a real-world map, a map in a video game. Few colours, territories you can name at a glance, and density as print tone rather than glow.',
    costs: 'Political colours say "family" louder than anything else; a cell\'s own content is invisible until 15 px. Bevels, mats, pips and plates add up: it is the busiest of the three near in. Paper water is light, so the photographs no longer sit on dark.',
    port: 'Bevel = two line sets per cell (cheap). Family tint, tone and fog are per-cell colour (cheap). The water-lines need a distance-to-coast field: bake a small distance texture per far tile (or per block) and band it in the shader; here they are wide strokes cut out on a scratch canvas. The band inside each region needs the same distance (or a second, inset polyline baked with the borders). Paper and hatching are tiled textures. Dashed lines need a running length per border vertex (bake it with the polylines).',
  },
  stops: {
    hand: { w: 1.92, note: 'far raster hands over to real cells (as production)' },
    full: { w: 2.69, note: 'cells fully drawn' },
    regions: { w: 4.8, note: 'region cartouches start' },
    tiles: { w: 8, note: 'cells become bevelled tiles' },
    thumb: { w: 15, note: 'pictures start, on cream cards' },
    pips: { w: 30, note: 'ink pips count the pictures' },
    tag: { w: 90, note: 'the count is written on the tile' },
    open: { w: 230, note: 'a cell opens into its pictures (as production)' },
  },
  fonts: {
    family: "'Source Serif 4', 'DejaVu Serif', Georgia, serif",
    region: "'Source Serif 4', 'DejaVu Serif', Georgia, serif",
    tag: "'Source Serif 4', 'DejaVu Serif', Georgia, serif",
  },
  palette: {
    water: '#cdd8d0', land: '#cbb98f', ink: INK, accent: '#a3271b', paper: PAPER,
    // ochre, slate blue, rose: separated in lightness and hue, checked under the three common colour-vision deficiencies
    families: ['#ddb466', '#8aa3c4', '#b47689'],
  },
  density: {
    label: 'Pictures per cell: print tone (denser is darker) far and mid; 1 to 5 ink pips near in',
    stops: [[0, '#fbf5e6'], [0.45, '#e9d8b0'], [0.75, '#9c7a45'], [1, '#4f3820']],
    pips: [30, 60, 120, 240],
    legendCounts: [10, 30, 100, 300],
    check: 'Tone is lightness (about x 1.25 to x 0.85 of the family colour), so it reads in grey; pips are shape, not colour. Family colours (ochre L* 75, slate blue 66, rose 57) were lightened and darkened apart after a first check: under simulated protanopia, deuteranopia and tritanopia (Machado 2009, CIEDE2000) the closest pair is now dE00 14.8 (protanopia), was 8.1 (tritanopia).',
  },
  highlight: {
    label: 'Fog of war: dimmed cells under a paper wash and hatching; lit cells keep their colour, red ink outline',
    lit: '#a3271b',
    check: 'Lit vs dimmed is a pattern (hatching) plus a lightness change, so it holds in grey and under every simulation; the red outline is extra, not needed.',
  },
  layers: {
    water: { color: '#cdd8d0', texture: 'paper', textureStrength: 0.8,
      rule: 'Pale sea-green paper with grain and fibres, the same at every zoom.' },
    coast: { opacity: [[0.5, 0.6], [3, 1], [40, 0.9], [160, 0.5]], width: 0,
      contours: Array.from({ length: 14 }, (_, i) => 32 / 2 ** i), contourStyle: 'line', contourColor: '#4f7480', contourAlpha: 0.62, contourWidth: 0.7, contourMinPx: 2.5, contourMaxPx: 26,
      rule: 'Engraved water-lines follow every coast at fixed distances in map units (a nested set, each level half the last), each shown while 2.5 to 26 px from the coast: about three at any zoom, and none slides while zooming (round 2: they were fixed screen distances, which crawled).' },
    familyArea: { opacity: [[0.5, 0.42], [5, 0.34], ['thumb', 0.2], [60, 0.12]], fill: 'family',
      rule: 'Each country\'s waters (its land grown four cells out, split at mid-water) washed in its colour.' },
    familyBorder: { opacity: [[0.5, 0.9], ['thumb', 0.8], [60, 0.45]], width: [[0.5, 1.1], [8, 1.5], [40, 2]], color: OXBLOOD,
      dash: [[0.5, [4, 3]], [6, [7, 4]]], band: [[0.5, 1.5], [8, 3.5], [40, 6]], bandColor: 'family', bandOpacity: 0.75,
      rule: 'National borders at sea: a dashed oxblood line with a band of each country\'s colour on its own side.' },
    far: { opacity: [['full', 1], ['full*1.04', 0]], rule: 'Pre-rendered far raster of the political colours with tone.' },
    land: { opacity: [['hand', 0], ['full', 1]], color: '#cbb98f', rule: 'Darker parchment under the tiles: the grout between them.' },
    fill: { opacity: [['hand', 0], ['full', 1]], source: 'family', saturation: 1,
      rule: 'Every cell in its country\'s colour (never the pictures\' average), printed darker where it holds more pictures.' },
    gap: { width: [['tiles*0.55', 0], ['tiles', 0.8], [20, 1.4], [60, 2.2], [200, 3.2]], color: 'land',
      rule: 'Grout between tiles from 4.4 px, growing to 3 px.' },
    edge: { opacity: [['tiles*0.8', 0], ['tiles*1.3', 0.75], [60, 0.85]], width: [[8, 0.6], [30, 1.1], [120, 1.8]], style: 'bevel', light: '#fffaf0', dark: '#5e4a2e',
      rule: 'Each tile bevelled: light on its upper-left edges, dark on its lower-right, from 8 px.' },
    regionBorder: { opacity: [[0.5, 0.55], [3, 0.95]], width: [[0.5, 0.7], [6, 1.1], [40, 1.6]], color: INK,
      band: [['regions*0.6', 0], ['regions', 2], [16, 3.5], [40, 3.5], [90, 0]], bandColor: 'family', bandOpacity: 0.85,
      rule: 'Inked coasts on every province; a band of the country\'s colour just inside, 2 to 3.5 px, gone by 90 px.' },
    density: { opacity: 1, fill: 0, tone: [[0.5, 0.42], ['thumb', 0.38], ['thumb*1.6', 0]], light: 0, ring: 0, markers: [['pips*0.75', 0], ['pips', 1]],
      markerColor: INK, markerPlate: '#f7f0ddeb', markerLine: '#6b5536', markerY: 0.64,
      rule: 'Tone: each tile is its country\'s colour printed darker the more pictures it holds (about x 1.25 for the sparsest, x 0.85 for the densest, the typical cell unchanged; stronger turns to glitter, since neighbouring cells differ a lot), until pictures cover it; from 30 px, 1 to 5 ink pips (30, 60, 120, 240 pictures).' },
    highlight: { opacity: 1, style: 'wash', washColor: '#ece2c6', dim: 0.22, hatch: 0.4, hatchColor: '#7e6846', hatchGap: 6,
      edge: [['tiles*0.6', 0], ['tiles', 1.2], [30, 1.8], [100, 2.4]], litColor: '#a3271b', labelColor: '#a3271b', glow: 0,
      rule: 'Fog of war: dimmed tiles washed with paper and hatched; lit tiles untouched, with a red ink outline from 8 px.' },
    thumb: { opacity: [['thumb', 0], ['thumb*1.6', 1]], inset: [['thumb', 0.6], [40, 1.6], [140, 3]], matColor: CARD, radius: 0, countLight: 0,
      rule: 'Pictures fade in from 15 to 24 px on a cream card inset in the tile (0.6 to 3 px of card showing).' },
    pictures: { opacity: [['open*0.999', 0], ['open', 1]], gap: 3, radius: 0, bg: CARD,
      rule: 'From 230 px a cell opens into its pictures, laid out on its card 3 px apart.' },
    familyLabel: { opacity: [[0.5, 1], [3.4, 1], ['regions', 0]], useBaked: false, size: [[0.5, 13], [3, 16], [6, 18]], weight: 600, upper: true, tracking: 0.3,
      color: '#6e2a20', halo: 3.5, haloColor: '#efe4c8bf', plate: 0,
      rule: 'Country names in wide-spaced serif capitals, oxblood with a paper halo, until provinces are named.' },
    regionLabel: { opacity: [['regions*0.85', 0], ['regions', 1], [17, 1], [26, 0]], useBaked: true, size: [[4.8, 12], [16, 13.5]], weight: 600,
      color: '#2e2014', halo: 0, plate: 0.93, plateColor: CARD, plateLine: 0.9, plateLineColor: '#6b5536', plateDouble: true, plateRadius: 1.5, padX: 9, padY: 5,
      rule: 'Province names in a serif on small cream cartouches with a double ink rule; they stay over the first pictures and leave by 26 px.' },
    cellTag: { opacity: [['tag*0.8', 0], ['tag', 1]], size: 10.5, weight: 600, position: 'top', color: '#2e2014', litColor: '#a3271b',
      plate: 0.92, plateColor: CARD, plateLine: 0.8, plateLineColor: '#6b5536', plateRadius: 1.5, padX: 4, padY: 1.5,
      rule: 'From 90 px the count is written on a small cartouche at the top of the tile.' },
  },
  tweaks: [
    { label: 'Grout (gap) width', path: 'layers.gap.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Bevel width', path: 'layers.edge.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Border band', path: 'layers.familyBorder.band', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Province name size', path: 'layers.regionLabel.size', kind: 'scale', min: 0.7, max: 1.6, step: 0.02 },
    { label: 'Tone (density)', path: 'layers.density.tone', kind: 'scale', min: 0, max: 1.6, step: 0.02 },
    { label: 'Fog hatching', path: 'layers.highlight.hatch', kind: 'number', min: 0, max: 1, step: 0.01 },
    { label: 'Pictures from', path: 'stops.thumb', kind: 'stop', min: 8, max: 60, step: 0.5 },
    { label: 'Tiles from', path: 'stops.tiles', kind: 'stop', min: 3, max: 30, step: 0.5 },
    { label: 'Pips from', path: 'stops.pips', kind: 'stop', min: 14, max: 120, step: 1 },
  ],
};
