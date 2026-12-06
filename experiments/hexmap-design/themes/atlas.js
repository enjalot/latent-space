/** Atlas: the light mode of the design system (themes/system.js), in the manner of Apple Maps and Google Maps.
 *  Everything about when things appear is in system.js; this file is palette and character. */
import { system } from './system.js';

const TEXT = '#2d3134', ACCENT = '#1a73e8';
const SANS = "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif";

export default system({
  id: 'atlas', name: 'Atlas', short: 'light mode', mode: 'light', accent: ACCENT, accentName: 'blue',
  intent: 'The light mode. Calm and quiet: pale blue water whose tone steps lighter toward every coast (quiet bands at '
    + 'fixed distances), neutral land, hairline coasts and white space between cells that grows as you come close. '
    + 'Density is a sand-to-amber tint on the land, the same ramp for pictures, works and clips (kept light enough that '
    + 'dark type reads on every cell). The type does the work: families in small tracked capitals, regions in a medium '
    + 'sans on a white halo, then on white pills; cells carry a white count pill at their foot. One blue accent for '
    + 'highlights and the clip that plays. Pictures are rounded tiles with a faint hairline.',
  rationale: {
    for: 'The light mode: the look people already read without thinking, the most legible over photographs, engravings and text alike.',
    costs: 'Reads as a reference map rather than a world; density is only a tint, and pale engravings need a hairline to keep their edge.',
    port: 'Cheap: flat tints, hairlines, a rounded hexagon as a distance test, text sprites with halos, quads for pills. The water bands need the baked distance-to-coast field.',
  },
  fonts: { family: SANS, region: SANS, tag: SANS, cell: SANS },
  palette: {
    select: '#1a73e8', water: '#c3d9e6', land: '#f3f0e9', space: '#fcfbf8', ink: TEXT, inkMuted: '#5f6368', accent: ACCENT, line: '#a2977f', coast: '#a2977f',
    contour: '#d9e8f0', familyLine: '#9a8f80', wash: '#f6f4ef', families: ['#f3f0e9', '#f3f0e9', '#f3f0e9'],
  },
  // shared density, light: L* 96 to 72, so dark type (#2d3134) has 6:1 or more on every cell
  ramp: [[0, '#f6f3ec'], [0.25, '#f3e9d5'], [0.5, '#eed6ab'], [0.75, '#e6bd85'], [1, '#dca468']],
  rampCheck: 'L* 96 / 93 / 87 / 79 / 71, monotonic; dark type on the densest cell 6.0:1 (WCAG). A quiet ramp on purpose: light to dark, not exact values. Adjacent stops dE00 5.5 or more under the three simulations (check_colours.py); blue accent vs the ramp top dE00 52 or more.',
  highlightLabel: 'Lit cells tinted blue far out, outlined blue near in; dimmed cells washed into the land',
  highlightCheck: 'Blue accent vs the warm ramp: dE00 50 or more under every simulation; dimmed is a lightness change, so it reads in grey too.',
  highlightStyle: 'wash', highlightDim: 0.3,
  waterTexture: { texture: 'none' },
  waterRule: 'Flat pale blue; the only texture is the lighter water near coasts.',
  coastGlow: 0, contourStyle: 'band', contourAlpha: 0.38,
  contourRule: 'Quiet tone bands: the water steps lighter toward every coast, like shallow water on a printed chart.',
  coastRule: 'Hairline coasts in a warm grey, 0.6 to 1.2 px.',
  familyArea: 0, familyBorderOpacity: 0.7, familyBorderWidth: 0.9, familyDash: [3, 3], familyCasing: 1.2,
  radius: [['thumb', 0.6], [40, 3], [120, 6], [320, 10]],
  edge: { opacity: 0, rule: 'No line around cells: the white space is the edge.' },
  thumb: { inset: 0, frame: [[14, 0.5], [60, 0.75]], frameColor: '#9f9686', frameOpacity: 0.55, paleFrame: [[15, 1], [60, 1.4]], paleColor: '#8c8273', paleOpacity: 0.95 },
  thumbRule: ' as rounded tiles in the white space, each with a faint warm-grey hairline so pale engravings keep their edge',
  pictureRadius: 3,
  familyLabel: { size: [[0.5, 11.5], [4, 13]], weight: 600, upper: true, tracking: 0.16, color: '#6f665a', halo: 3, haloColor: '#f3f0e9d9', plate: 0 },
  regionLabel: { size: [[5, 14], [14, 15.5]], weight: 600, color: TEXT, halo: [['pills*0.85', 3], ['pills', 0]], haloColor: '#ffffffeb',
    plate: [['pills*0.85', 0], ['pills', 0.95]], plateColor: '#ffffff', plateRadius: 11, padX: 9, padY: 3 },
  districtLabel: { size: 11.5, weight: 600, color: '#4a4f55', halo: 2.5, haloColor: '#ffffffd9', plate: 0, padX: 4, padY: 1 },
  cellLabel: { readingSize: 13, minSize: 10.5, sizeStep: 0.5, weight: 600, color: TEXT, lineHeight: 1.18 },
  cellTitles: { size: 11, weight: 400, color: TEXT, max: 6 },
  pill: { color: '#3c4043', plateColor: '#ffffff', plateLine: 0.6, plateLineColor: '#c9c2b5', weight: 600 },
  clip: { color: '#3c4043', dotRadius: 0.15, glyph: 'bars' },
  playing: { color: ACCENT, ring: 2 },
  pictureVariant: {
    'layers.fill.source': 'mean', 'layers.fill.saturation': 0.8, 'layers.fill.lumCeil': 0.72, 'layers.fill.tint': '#f3f0e9', 'layers.fill.tintMix': 0.1,
    'layers.density.fade': [[0.5, 0.5], ['thumb', 0.4], ['thumb*1.6', 0]],
    'layers.fill.rule': 'Pictures\' own mean colour, desaturated to 80%, capped at 72% luminance (pale engravings and white backgrounds would otherwise vanish into the land) and laid 10% over the land tone; sparse cells fade toward the land (up to 50%), dense ones keep their colour.',
    'density.label': 'Pictures per cell as how strongly a cell shows its own colour (sparse cells fade into the land)',
  },
});
