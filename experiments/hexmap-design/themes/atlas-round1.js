/** Round-1 Atlas, frozen as the base of atlas-dark.js (a reference, no longer developed). Atlas: modern digital cartography in the manner of Apple Maps and Google Maps (light). atlas-dark.js is its dark twin. */
const TEXT = '#3c4043', ACCENT = '#1a73e8';

export default {
  id: 'atlas-round1',
  name: 'Atlas',
  short: 'modern cartography',
  accent: ACCENT,
  intent: 'Calm and quiet: soft neutral land on pale blue water with a lighter shore band, hairline coasts, and generous '
    + 'white space between cells that grows as you come close. Density is a quiet sequential tint on the land (sand to '
    + 'burnt orange, like a population map) and the only strong colour is a single blue accent for highlights. The type '
    + 'does the work: families in small tracked capitals in a warm grey, regions in a medium-weight sans with a white halo, '
    + 'turning into white pills once pictures sit under them; cells carry a small count pill near in. Pictures are '
    + 'inset tiles with rounded corners. Names fade and re-rank smoothly; nothing switches.',
  rationale: {
    for: 'The look people already know how to read: it gets out of the way of the pictures, it is the most legible over photographs and engravings alike, and it has a natural light and dark mode.',
    costs: 'The least "game-like" of the three: it reads as a reference map, not a world. Light water and land make the photographs feel brighter and the map paler; dense regions are only a tint. A dark mode is needed for the 3D viewer\'s look (atlas-dark).',
    port: 'Cheap: flat tints, hairlines, a rounded hexagon as a signed-distance test in the cell shader, text sprites with a halo baked in. The white casing under dashed family lines is a second line. Pills are quads.',
  },
  stops: {
    hand: { w: 1.92, note: 'far raster hands over to real cells (as production)' },
    full: { w: 2.69, note: 'cells fully drawn' },
    regions: { w: 5, note: 'region names start' },
    space: { w: 5.5, note: 'white space opens between cells' },
    thumb: { w: 14, note: 'pictures start (as production) and cross-fade in over 8 px' },
    pills: { w: 18, note: 'region names swap their halo for a white pill' },
    tag: { w: 64, note: 'cells carry a count pill' },
    open: { w: 230, note: 'a cell opens into its pictures (as production)' },
  },
  fonts: {
    family: "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif",
    region: "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif",
    tag: "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif",
  },
  palette: {
    water: '#c3d9e6', land: '#f3f0e9', ink: TEXT, accent: ACCENT, space: '#fcfbf8',
    families: ['#f3f0e9', '#f3f0e9', '#f3f0e9'],
  },
  density: {
    label: 'Pictures per cell: a quiet tint on the land, sand to burnt orange',
    // spread over 0.5..1, where the production scale puts nearly every cell (median MONET cell 0.79)
    stops: [[0, '#f5f2eb'], [0.55, '#f3ecdd'], [0.74, '#f0dcb7'], [0.88, '#e8b882'], [1, '#cf8446']],
    legendCounts: [10, 30, 100, 300],
    check: 'Sequential, L* 94 / 89 / 78 / 62 over the range cells use, monotonic; adjacent stops dE00 8.3 or more under simulated protanopia, deuteranopia and tritanopia (Machado 2009): a quiet ramp on purpose, readable as light to dark, not as exact values. The blue accent is on the other axis from the orange ramp, so lit vs dense never confuses.',
  },
  highlight: {
    label: 'Lit cells tinted blue far out and outlined blue near in; dimmed cells washed into the land',
    lit: ACCENT,
    check: 'Blue accent vs the warm ramp: dE00 50 or more under every simulation; dimmed cells are a lightness change (washed out), so it also reads in grey.',
  },
  layers: {
    water: { color: '#c3d9e6', texture: 'none', rule: 'Flat pale blue, no texture.' },
    coast: { opacity: 1, width: [[0.5, 1.6], [20, 3.5], [80, 5]], color: '#d6e6ee', alpha: 1, ripples: 0,
      rule: 'A lighter band of shallow water along every coast, 1.6 to 5 px.' },
    familyArea: { opacity: 0, rule: 'No country fill: families are named and bounded, not coloured.' },
    familyBorder: { opacity: [[0.5, 0.75], ['regions', 0.6], [10, 0]], width: 0.9, color: '#9a8f80', dash: [3, 3], casing: 1.2, casingColor: '#ffffff', casingOpacity: 0.55,
      rule: 'Family boundaries at sea as a dashed grey hairline on a white casing, like administrative borders, gone by 10 px.' },
    far: { opacity: [['full', 1], ['full*1.04', 0]], rule: 'Pre-rendered far raster of the tinted land.' },
    land: { opacity: [['hand', 0], ['full', 1]], color: '#fcfbf8', rule: 'Near-white under the cells: the space between them.' },
    fill: { opacity: [['hand', 0], ['full', 1]], source: 'land', radius: [['thumb', 0.6], [40, 3], [120, 6], [320, 10]],
      rule: 'Every cell is plain land, tinted by its count; corners round off as cells grow.' },
    gap: { width: [['space*0.6', 0], ['space', 0.5], ['thumb', 1.4], [40, 3], [120, 5], [300, 7]], color: 'land',
      rule: 'White space opens between cells from 3.3 px and grows to 7 px: quiet, never a line.' },
    edge: { opacity: 0, rule: 'No line around cells: the white space is the edge.' },
    regionBorder: { opacity: [[0.5, 0.95], [20, 0.8], [80, 0.5]], width: [[0.5, 0.7], [10, 1], [60, 1.2]], color: '#a2977f',
      rule: 'Hairline coasts in a warm grey, 0.6 to 1.1 px, quieter as you come close.' },
    density: { opacity: 1, fill: [[0.5, 0.95], ['thumb', 0.85], ['thumb*1.6', 0]], light: 0, ring: 0, markers: 0,
      rule: 'Count as a tint of the land on the sand-to-orange ramp, until pictures cover it; then a count pill on each cell from 64 px.' },
    highlight: { opacity: 1, style: 'wash', washColor: '#f6f4ef', dim: 0.3, glow: [[0.5, 0.8], ['thumb', 0.7], ['thumb*1.6', 0]],
      edge: [['space', 0], ['space*1.4', 1.2], [40, 2], [120, 2.6]], litColor: ACCENT, labelColor: ACCENT,
      rule: 'Lit cells tinted blue far out, outlined in blue from 8 px; dimmed cells washed most of the way into the land.' },
    thumb: { opacity: [['thumb', 0], ['thumb*1.55', 1]], inset: 0, countLight: 0, frame: [[14, 0.5], [60, 0.75]], frameColor: '#9f9686', frameOpacity: 0.55,
      rule: 'Pictures cross-fade in from 14 to 22 px, as rounded tiles in the white space, each with a faint warm-grey hairline so pale engravings keep their edge against the white.' },
    pictures: { opacity: [['open*0.999', 0], ['open', 1]], gap: 3, radius: 3, bg: '#fcfbf8',
      rule: 'From 230 px a cell opens into its pictures, rounded, 3 px apart on white.' },
    familyLabel: { opacity: [[0.5, 1], [3, 1], [6, 0]], useBaked: false, size: [[0.5, 11.5], [4, 13]], weight: 600, upper: true, tracking: 0.16,
      color: '#6f665a', halo: 3, haloColor: '#f3f0e9d9', plate: 0,
      rule: 'Family names in small tracked capitals, warm grey with a land-coloured halo, handing over to region names around 4 to 6 px.' },
    regionLabel: { opacity: [['regions*0.8', 0], ['regions', 1], [26, 1], [34, 0]], useBaked: true, size: [[5, 14], [14, 15.5]], weight: 600,
      color: '#2d3134', halo: [['pills*0.85', 3], ['pills', 0]], haloColor: '#ffffffeb',
      plate: [['pills*0.85', 0], ['pills', 0.95]], plateColor: '#ffffff', plateRadius: 11, padX: 9, padY: 3,
      rule: 'Region names in a medium sans with a white halo; over pictures (from 18 px) on a white pill; they leave by 34 px.' },
    cellTag: { opacity: [['tag*0.8', 0], ['tag', 1]], size: 11, weight: 600, position: 'bottom', color: TEXT, litColor: ACCENT,
      plate: 0.94, plateColor: '#ffffff', plateRadius: 8, padX: 5, padY: 1,
      rule: 'From 64 px each cell carries a small white count pill at its foot.' },
  },
  tweaks: [
    { label: 'White space', path: 'layers.gap.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Corner radius', path: 'layers.fill.radius', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Coast hairline', path: 'layers.regionBorder.width', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Region name size', path: 'layers.regionLabel.size', kind: 'scale', min: 0.7, max: 1.6, step: 0.02 },
    { label: 'Name halo', path: 'layers.regionLabel.halo', kind: 'scale', min: 0, max: 2, step: 0.05 },
    { label: 'Density tint', path: 'layers.density.fill', kind: 'scale', min: 0, max: 1.1, step: 0.02 },
    { label: 'Highlight outline', path: 'layers.highlight.edge', kind: 'scale', min: 0, max: 3, step: 0.05 },
    { label: 'Pictures from', path: 'stops.thumb', kind: 'stop', min: 8, max: 60, step: 0.5 },
    { label: 'Pills from', path: 'stops.pills', kind: 'stop', min: 8, max: 60, step: 0.5 },
  ],
};
