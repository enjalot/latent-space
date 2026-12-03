/** Starter pins: transitions the designer marked as important or unresolved, with notes. They can be hidden, edited
 *  (an edited copy becomes yours) and exported like your own. theme '*' = every theme. */
const M = { fx: 'monet' }, B = { fx: 'bl1m' };
const PATCH = { cx: 580, cy: 480 }, PRELINGER = { cx: 556, cy: 487 }, CARTOON = { cx: 579.5, cy: 481.5 }, MEMBER = { cx: 570.71, cy: 490.5 }, ARCTIC = { cx: 69.7, cy: 30.7 };
const HL = { state: { highlight: true } };

export const STARTER_PINS = [
  // every theme
  { id: 's-hand', ...M, theme: '*', w: 2.2, ...PATCH, note: 'Far tiles hand over to real cells (1.92 to 2.69 px on a 2x screen), right on the Families rung. Only sharpness may change here, never colour or brightness. Unsure: on a 1x screen the handover is 2.5 to 3.5 px, after the rung.' },
  { id: 's-nameless', ...M, theme: '*', w: 4.6, ...PATCH, note: 'Between family and region names. In production family names end at about 3.7 to 4 px and region names start at 5.5, so for most of an octave nothing is named. Deep field and Atlas cross-fade the two; Board keeps country names until 4.8.' },
  { id: 's-busy', ...M, theme: '*', w: 14, ...CARTOON, note: 'The busiest zoom. Production switches on thumbnails, ends region names and widens the gap all at 14 px. The directions spread these over 14 to 30 px. Pictures at 14 to 20 px are mud on photos and grey paper on engravings.' },
  { id: 's-inside', ...M, theme: '*', w: 300, ...MEMBER, note: 'Inside a cell. Only 8 cells per fixture carry their own pictures; the rest stay blurred 96 px thumbnails (production does the same for cells of more than 91 pictures). Unresolved for every theme: a blurred big picture beside a sharp grid of 80 small ones reads as two different maps.' },
  { id: 's-paper', ...B, theme: '*', w: 40, ...ARCTIC, note: 'Engravings at 40 px: pale paper on pale paper. Light themes lose the tile edge unless they add one (Atlas: a hairline frame, Board: a bevel and a card). Dark themes frame them for free.' },
  // Current
  { id: 'c-swap6', ...M, theme: 'current', w: 6, ...PATCH, note: 'Production\'s biggest swap: at 6 px the region lines flip from dark to cream and the count ring starts. The ring is under 0.6 px wide until 14 px and under 1.5 px until 20 px, so from 6 to 20 px the count shows only as brightness.' },
  { id: 'c-plate', ...M, theme: 'current', w: 12, ...CARTOON, note: 'Region names swap their dark halo for a dark plate at 12 px: a hard switch you can see while zooming. Two px later the names are gone.' },
  { id: 'c-greylit', ...M, theme: 'current', w: 9, ...PRELINGER, ...HL, note: 'Highlights on. The added Prelinger pictures are grey film stills, so "lit keeps its colour" looks almost like "dimmed to grey". Engravings under the year filter do the same. A lit cell needs a mark of its own (outline, tint), not only its colours.' },
  { id: 'c-ring', ...B, theme: 'current', w: 120, ...ARCTIC, note: 'The count ring at full width (8.7 px between cells): amber-brown frames around every engraving. This is the light fill between cells that was disliked; it carries the count but reads as decoration.' },
  { id: 'c-darkthumbs', ...M, theme: 'current', w: 40, ...CARTOON, note: 'Count brightness also darkens the pictures of sparse cells (to 0.74 at most), so the same kind of picture looks dimmer beside a dense cell. The three directions turn it off once pictures show.' },
  // Deep field
  { id: 'd-light', ...M, theme: 'deep-field', w: 3.8, ...PATCH, note: 'Far out the only colour is density light. Clear at a glance, but two regions of equal density look alike until their names come. Is losing the pictures\' average colour acceptable?' },
  { id: 'd-panels', ...M, theme: 'deep-field', w: 9, ...PATCH, note: 'Panels start here (0.8 px of black between cells). At 6 px a sub-pixel black grid shimmered, so I moved the stop to 9. Check on a 1x screen with the Pixels switch.' },
  { id: 'd-desat', ...M, theme: 'deep-field', w: 20, ...CARTOON, note: 'Pictures enter desaturated (30%) and reach full colour by 90 px. It keeps small pictures quiet, but grey pictures may feel wrong. Region plates stay over them until 24 px.' },
  { id: 'd-readout', ...M, theme: 'deep-field', w: 140, ...MEMBER, note: 'Readouts: a zero-padded count and the grid coordinates in each cell\'s corner. Coordinates are flavour; drop them if they read as noise.' },
  { id: 'd-signal', ...M, theme: 'deep-field', w: 9, ...PRELINGER, ...HL, note: 'Highlights on: one amber signal on a cyan instrument. The clearest of the dark themes; amber light far out, amber frames near in.' },
  // Board
  { id: 'b-political', ...M, theme: 'board', w: 3, ...PATCH, note: 'A political map: three family colours, printed darker where denser. Tone is kept weak: at full strength neighbouring cells, whose counts differ a lot, turned to glitter. Strong at a glance. Unsure whether a family is a firm enough grouping to deserve its own colour.' },
  { id: 'b-strait', ...M, theme: 'board', w: 14, ...PRELINGER, note: 'Water-lines on every coast, banded dashed borders at sea, bevelled tiles. The most "board game", also the most ink: look at the one-cell strait where two coasts\' water-lines meet.' },
  { id: 'b-fog', ...M, theme: 'board', w: 40, ...PRELINGER, ...HL, note: 'Fog of war: dimmed tiles washed and hatched, lit tiles untouched with a red outline. The hatching is a strong pattern; at 40 px it competes with the pictures. Lighter hatching is one tweak away.' },
  { id: 'b-pips', ...M, theme: 'board', w: 60, ...CARTOON, note: 'Pips, 1 to 5 by count, on a small plate at each tile\'s foot. They read from 30 px up; below that they become dirt, so they start at 30.' },
  // Atlas
  { id: 'a-tint', ...M, theme: 'atlas', w: 6, ...PATCH, note: 'Density as a quiet tint, light sand to burnt orange. Narrow on purpose: it says denser or sparser, not how many. Region names sit on a white halo and read on any land.' },
  { id: 'a-pills', ...M, theme: 'atlas', w: 18, ...CARTOON, note: 'Names swap their halo for a white pill as pictures arrive (a cross-fade over 15 to 18 px), then leave by 34 px.' },
  { id: 'a-accent', ...M, theme: 'atlas', w: 9, ...PRELINGER, ...HL, note: 'Highlights on: one blue accent, lit cells tinted, dimmed cells washed into the land. The clearest highlight of the five, but dimmed regions lose their shape (only the hairline coast remains).' },
  { id: 'a-dark', ...M, theme: 'atlas-dark', w: 40, ...CARTOON, note: 'The dark version, for the 3D viewer\'s look. Same rules; the picture frames are slate instead of warm grey.' },
];
