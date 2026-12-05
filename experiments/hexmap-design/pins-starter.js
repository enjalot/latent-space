/** Starter pins (round 2, 2026-12-04): transitions the designer marked as important or unresolved, with notes, for the
 *  two modes (Deep field dark, Atlas light), the production baseline, and the four kinds of picture (photos,
 *  engravings, text, audio). They can be hidden, edited (an edited copy becomes yours) and exported like your own.
 *  theme '*' = every theme; state = switches the pin turns on (highlight, colour: 'picture'). */
const M = { fx: 'monet' }, B = { fx: 'bl1m' }, T = { fx: 'openalex' }, A = { fx: 'audio' };
const PATCH = { cx: 580, cy: 480 }, PRELINGER = { cx: 556, cy: 487 }, CARTOON = { cx: 579.5, cy: 481.5 }, MEMBER = { cx: 570.71, cy: 490.5 }, ARCTIC = { cx: 69.7, cy: 30.7 };
const TPATCH = { cx: -690, cy: 1061 }, TCELL = { cx: -692.82, cy: 1071 }, APATCH = { cx: 1288, cy: -408 }, ACELL = { cx: 1261.8, cy: -406.5 };
const HL = { state: { highlight: true } }, PIC = { state: { colour: 'picture' } };

export const STARTER_PINS = [
  // every theme
  { id: 's-hand', ...M, theme: '*', w: 2.2, ...PATCH, note: 'Far tiles hand over to real cells (1.92 to 2.69 px on a 2x screen), right on the Families rung. Only sharpness may change here, never colour or brightness. On a 1x screen the handover is 2.5 to 3.5 px.' },
  { id: 's-names', ...M, theme: '*', w: 5, ...PATCH, note: 'Family names hand over to region names here (4.6 to 5.5 px) in both modes; production leaves 4 to 5.5 px unnamed.' },
  { id: 's-inside', ...M, theme: '*', w: 300, ...MEMBER, note: 'Inside a cell. Only 8 cells per fixture carry their own pictures; the rest stay blurred 96 px thumbnails (as production for cells of more than 91 pictures). Still unresolved: a blurred big picture beside a sharp grid of 80 small ones reads as two maps.' },
  { id: 's-paper', ...B, theme: '*', w: 40, ...ARCTIC, note: 'Engravings at 40 px: pale paper on pale paper. Atlas keeps the tile edge with a warm-grey hairline; Deep field frames them in black for free.' },
  { id: 's-colour', ...M, theme: '*', w: 2.7, ...PATCH, state: { colour: 'raw' }, note: 'One colour per cell, raw: every cell its representative picture\'s mean colour as stored, the map as a tiny image, one pixel per cell (production\'s far view). Switch Cell colour in the header between Density, Raw and Tuned here and at 9 px; the contact sheets "density, raw, tuned" show all three side by side on both picture maps.' },
  // Deep field (dark mode)
  { id: 'd-sonar', ...M, theme: 'deep-field', w: 3.2, ...PATCH, note: 'Sonar contours: thin cyan lines at fixed map distances from every coast, a nested set (each level half the last), each shown while 5 to 44 px from the coast: two or three stay near the coast at every zoom, finer ones arriving as you zoom in, and none slides (sweep.mjs). Is 20% alpha subtle enough, or too faint on a phone?' },
  { id: 'd-pic', ...M, theme: 'deep-field', w: 6, ...PATCH, ...PIC, note: 'Pictures\' own colour on black: lifted to a 30% luminance floor so dark pictures do not sink, then dimmed by count (the sparsest cells keep about 55% of their light). Unsure: on mixed colours brightness is a weaker count signal than the cyan ramp.' },
  { id: 'd-pill', ...M, theme: 'deep-field', w: 150, ...MEMBER, note: 'Count pill at the foot of each cell: dark with a cyan hairline, abbreviated (1.2K), never above the lower third of the picture. The count only: grid coordinates are in the hover readout under the map, not on it.' },
  { id: 'd-key', ...T, theme: 'deep-field', w: 46, ...TPATCH, note: 'Text cells at 44 to 72 px show key words: the two longest words of the label\'s first part. Cheap and often right ("Greek philosophy"), sometimes empty or odd ("York"). A short label baked per cell would do better.' },
  { id: 'd-text', ...T, theme: 'deep-field', w: 80, ...TCELL, note: 'Whole labels from 72 px, wrapped to the hexagon (shorter lines near the tips), never hyphenated, cut with an ellipsis after three lines. Ice type on a ramp capped at L* 43: 5.2:1 on the densest cell, so every cell takes the same type colour.' },
  { id: 'd-play', ...A, theme: 'deep-field', w: 160, ...ACELL, note: 'The clip under the crosshair: amber ring, the small waveform filled to the playhead (a static frame here). Motion: the playhead sweeps the bars over 3 s and the ring breathes once per loop; nothing else moves. The full waveform and the clip list are in the panel, not in the cell.' },
  { id: 'd-open', ...A, theme: 'deep-field', w: 120, ...ACELL, state: { open: 1259 }, note: 'An audio cell opened: the panel shows the full waveform and the cell\'s clips, each with a play mark; the cell keeps a selected outline on the map.' },
  // Atlas (light mode)
  { id: 'a-bands', ...M, theme: 'atlas', w: 3.2, ...PATCH, note: 'Tone bands: the water steps lighter toward each coast at fixed map distances. Quiet on purpose; possibly too quiet far out.' },
  { id: 'a-coast-near', ...T, theme: 'atlas', w: 160, cx: -650, cy: 1040, note: 'Close in the coast keeps its bands: finer levels arrive as the outer ones spread off screen, at least 5 px from the coast so they do not merge with the white space between cells.' },
  { id: 'a-pic', ...B, theme: 'atlas', w: 14, cx: 71, cy: 30, ...PIC, note: 'Pictures\' own colour on light: capped at 72% luminance (pale engravings otherwise vanished into the land, first try), desaturated to 80%; sparse cells fade toward the land. Compare with Colour = Density.' },
  { id: 'a-label', ...T, theme: 'atlas', w: 160, ...TCELL, note: 'Label plus count pill at 160 px. Dark type has 6:1 on the densest cell. Neighbouring labels are kept apart by the white space and centring, not by plates.' },
  { id: 'a-open', ...T, theme: 'atlas', w: 160, ...TCELL, state: { open: 1357 }, note: 'Details on click: nothing is listed inside a text cell at any zoom. A click outlines the cell and opens a side panel (a bottom sheet on a phone) with its label, district, count and works. The pointer cursor and "click to open its works" in the readout under the map say it can be opened.' },
  { id: 'a-dots', ...A, theme: 'atlas', w: 30, ...APATCH, note: 'Clip cells marked by a dot (15% of this patch\'s cells hold a clip, 7.6% of the whole map). District names carry the area until cells speak at 44 px.' },
  // Current (production)
  { id: 'c-greylit', ...M, theme: 'current', w: 9, ...PRELINGER, ...HL, note: 'Production highlight: the added Prelinger pictures are grey film stills, so "lit keeps its colour" looks almost like "dimmed to grey". Both modes add an outline and a tint.' },
  { id: 'c-ring', ...B, theme: 'current', w: 120, ...ARCTIC, note: 'Production\'s count ring at full width (8.7 px between cells): amber-brown frames around every engraving, the light fill that was disliked.' },
  { id: 'c-text', ...T, theme: 'current', w: 84, ...TCELL, note: 'Production text map: cell text from 76 px on the ember ramp. Its steps change hue (blue, purple, red) more than lightness, which is why the modes use one hue each.' },
  { id: 'c-audio', ...A, theme: 'current', w: 60, ...ACELL, note: 'Production audio: waveforms coloured by spectral centroid (amber, mint, sky) on top of the ember ramp, a third palette. The modes draw waveforms in the mode\'s ink.' },
];
