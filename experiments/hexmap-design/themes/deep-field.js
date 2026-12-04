/** Deep field: the dark mode of the design system (themes/system.js). The map as a ship's tactical display: an
 *  instrument, not a decoration. Everything about when things appear is in system.js; this file is palette and character. */
import { system } from './system.js';

const CYAN = '#5fd3e6', ICE = '#e6fbff', SIGNAL = '#ffb547', SPACE = '#04070b';
const MONO = "'Source Code Pro', 'DejaVu Sans Mono', ui-monospace, Menlo, Consolas, monospace";
const SANS = "'Source Sans 3', -apple-system, 'SF Pro Text', 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif";

export default system({
  id: 'deep-field', name: 'Deep field', short: 'dark mode', mode: 'dark', accent: CYAN, accentName: 'amber',
  intent: 'The dark mode. A near-black field with a faint map-anchored graticule and luminous thin lines. Cells are lit '
    + 'panels: far out their light is how many pictures, works or clips they hold, on one cyan ramp shared by every kind of '
    + 'map (capped at a mid cyan so light type reads on every cell). Coasts are traced by faint sonar contours at fixed '
    + 'distances in the water. Names and counts are instrument readouts: monospaced capitals on dark plates with a cyan '
    + 'rule, the count in a dark pill at the foot of each cell. A text cell\'s own words are set in a plain sans, the '
    + 'reading face, so they stay legible at 10 px. One signal colour, amber, for highlights and the clip that plays.',
  rationale: {
    for: 'The dark mode: the 3D viewer\'s console look, and a map that feels like a tool for exploring an unknown space. Density is the first thing you see.',
    costs: 'The capped cyan ramp is quieter than round 1\'s bright cores (the price of one ink colour on every text cell). Monospaced names are wide; long region names take two or three lines.',
    port: 'Cheap: per-cell colour, edge alpha by count, a few screen lines for the graticule, text sprites with plates. Coast contours and map-anchored dashes need a baked distance-to-coast field and a running length per border vertex.',
  },
  fonts: { family: MONO, region: MONO, tag: MONO, cell: SANS },
  palette: {
    select: '#e6fbff', water: SPACE, land: '#0b171e', space: '#010306', ink: ICE, inkMuted: '#b9dbe3', accent: SIGNAL, line: CYAN, coast: '#8fe6f5',
    contour: CYAN, familyLine: CYAN, wash: '#0a0f13', families: ['#0c3442', '#1a2846', '#2e1f3e'],
  },
  // shared density, dark: L* 7 to 43, so ice type (#e6fbff) has 5.2:1 or more on every cell
  ramp: [[0, '#0b171e'], [0.25, '#0d2833'], [0.5, '#11414f'], [0.75, '#185d70'], [1, '#1f7186']],
  rampCheck: 'L* 7 / 15 / 25 / 36 / 44, monotonic; ice type on the densest cell 5.2:1 (WCAG), on the sparsest 17:1. Adjacent stops dE00 5.5 or more under simulated protanopia, deuteranopia and tritanopia (Machado 2009; check_colours.py): a lightness ramp that reads in grey, closer steps than round 1 because it is capped for type. Amber vs the ramp top: dE00 47 or more.',
  highlightLabel: 'Lit cells: amber light far out, amber frame near in; dimmed cells: a dark grey of their own colour',
  highlightCheck: 'Amber (L* 79) against dim grey (L* < 25) and the cyan ramp: dE00 > 40 under all three simulations.',
  highlightStyle: 'grey', highlightDim: 0.22,
  waterTexture: { texture: 'grid', ticks: true, gridPx: 120, textureColor: CYAN, textureStrength: [[0.5, 0.07], [10, 0.07], [40, 0.045], [120, 0]] },
  waterRule: 'Near-black space with a map-anchored graticule (power-of-two spacing, the finer level fading in) and cross ticks; gone by 120 px.',
  coastGlow: 0.1, contourStyle: 'line', contourAlpha: 0.2,
  contourRule: 'Sonar contours: thin cyan lines in the water around every coast, fainter further out.',
  coastRule: 'Region coasts as a bright 0.6 to 1.2 px cyan line.',
  familyArea: 0.32, familyBorderOpacity: 0.6, familyBorderWidth: 1, familyDash: [6, 4],
  radius: 0,
  edge: { opacity: [['space*0.85', 0], ['space*1.2', 0.7], [30, 0.75], [120, 0.6]], width: [[8, 0.6], [40, 0.9], [200, 1.2]], color: CYAN, byDensity: true,
    rule: 'A thin cyan frame inside each cell from 8 px, its brightness the cell\'s count: density stays visible once pictures cover the fill.' },
  thumb: { inset: [['thumb', 0.8], [60, 1.6], [200, 2.5]], matColor: '#010306', saturation: [['thumb', 0.7], [40, 0.9], [90, 1]], paleFrame: [[15, 0.8], [60, 1.2]], paleColor: '#5fd3e6', paleOpacity: 0.55 },
  thumbRule: ' on a black mat, slightly desaturated at first (70%), full colour by 90 px',
  pictureRadius: 0,
  familyLabel: { size: [[0.5, 11], [4, 12.5]], weight: 600, upper: true, tracking: 0.26, color: ICE, halo: 0, plate: 0.72, plateColor: '#03080ce6', plateRadius: 1, padX: 8, padY: 4,
    readout: 0.9, readoutSize: 9, readoutColor: CYAN },
  regionLabel: { size: 11, weight: 600, upper: true, tracking: 0.06, color: ICE, halo: 0, plate: 0.86, plateColor: '#03080ce6', plateRadius: 1, plateRule: 2, plateLineColor: CYAN, padX: 7, padY: 3,
    readout: [['regions*1.4', 0], ['regions*1.9', 0.95]], readoutSize: 9, readoutColor: CYAN },
  districtLabel: { size: 9.5, weight: 600, upper: true, tracking: 0.05, color: '#cfeff6', halo: 0, plate: 0.8, plateColor: '#03080cdd', plateRadius: 1, plateRule: 1.5, plateLineColor: '#3d97a8', padX: 5, padY: 2 },
  cellLabel: { readingSize: 13, minSize: 10.5, sizeStep: 0.5, weight: 600, color: ICE, lineHeight: 1.18 },
  cellTitles: { size: 11, weight: 400, color: ICE, max: 6 },
  pill: { color: ICE, plateColor: '#03080c', plateLine: 0.7, plateLineColor: '#3d97a8', weight: 600 },
  clip: { color: ICE, dotRadius: 0.15, glyph: 'bars' },
  playing: { color: SIGNAL, ring: 2 },
  pictureVariant: {
    'layers.fill.source': 'mean', 'layers.fill.lumFloor': 0.3, 'layers.fill.saturation': 0.92,
    'layers.density.light': [[0.5, 0.75], ['thumb', 0.6], ['thumb*1.6', 0]],
    'layers.fill.rule': 'Pictures\' own mean colour, lifted to a luminance floor (30% of white) so dark pictures do not sink into the black, then dimmed by count: the sparsest cells keep about 55% of their brightness, the densest all of it.',
    'density.label': 'Pictures per cell as brightness of the cell\'s own colour (sparse cells dimmer)',
  },
});
