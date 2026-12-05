/** The written parts of the colour study: the recommendation, the owner's questions, what it draws on, and the
 *  designer's pins (each a full view: map, question, encodings, zoom, 2.5D settings). */

const V = (fx, cx, cy, w) => ({ fx, cx, cy, w });
const pin = (title, note, s) => ({ title, note, s: { mode: 'dark', n: 2, tilt3d: false, tilt: 52, rot: 0, hsrc: 'density', hscale: 'log', hmax: '4', hstack: 'single', bins: null, time: null, lock: null, pics: false, names: true, cvd: 'none', ...s } });

export const STARTER_PINS = [
  pin('Twelve hues against quarters, 8 px', 'Left: the best twelve colours the optimiser finds (ΔE only). Right: quarters as hue, months as lightness. Try to name the month of a few cells on each side, then switch Colour vision to deuteranopia. The red strip at the bottom of each pane lists the pairs that fail.',
    { fx: 'monet', sc: 'months', view: V('monet', 565, 100, 8), panes: [{ enc: 'dominant', P: { palette: 'maxmin', share: 'none' } }, { enc: 'months', P: { palette: 'quarters' } }] }),
  pin('The year filling in (press Play)', 'Up to June, quarters as hue on the left, value-suppressing on the right: cells with nothing yet stay in the fog. Press Play (or space) and watch the map fill month by month.',
    { fx: 'monet', sc: 'months', view: V('monet', 575, 105, 5.5), time: { m: 5, mode: 'cumulative' }, panes: [{ enc: 'months', P: { palette: 'quarters' } }, { enc: 'vsup', P: {} }] }),
  pin('Dominant hides the mix', 'Every OpenAlex cell holds several fields and in a third of them the largest is under half. Left, dominant field as hue: territories look pure. Right, the same data sampled (map-anchored dither): the mix is visible at a distance.',
    { fx: 'openalex', sc: 'fields', view: V('openalex', -86, 205, 5), panes: [{ enc: 'dominant', P: { palette: 'optimised' } }, { enc: 'dither', P: {} }] }),
  pin('Stacked columns, fields', 'Height = works per cell (log), split by field, largest three on top. Reads here because fields are large shares of each cell. Hover a column: it lifts, the ones in front turn see-through, the readout gives the breakdown.',
    { fx: 'openalex', sc: 'fields', n: 1, tilt3d: true, tilt: 45, rot: -20, hstack: 'stack', hmax: '8', names: false, view: V('openalex', -86, 205, 22), panes: [{ enc: 'dominant', P: { palette: 'optimised', share: 'none' } }] }),
  pin('Stacked columns, months: does not read', 'The same treatment on the monthly additions. The added pictures are a thin share of each cell, so a column is mostly ground with a thin coloured cap: the stack says nothing the top face does not.',
    { fx: 'monet', sc: 'months', n: 1, tilt3d: true, tilt: 50, rot: 20, hstack: 'stack', hmax: '8', view: V('monet', 570, 110, 16), panes: [{ enc: 'months', P: { palette: 'quarters' } }] }),
  pin('Eight collections, the whole map', 'The original pool is the ground. The added collections are islands, except British Library engravings, sprinkled through thousands of existing cells (the orange speckle). Right: outlines and names on the map, no legend needed.',
    { fx: 'world', sc: 'collections', view: V('world', 0.9, -3, 3.2), panes: [{ enc: 'dominant', P: { palette: 'optimised' } }, { enc: 'outline', P: { fill: 'quiet' } }] }),
  pin('Height for one subset', 'One subset in 2.5D: the highlight colour, height = pictures published 1860-1879 per cell (linear). The case where height earns its place: colour says where, height says how many, and neither fights the other.',
    { fx: 'bl1m', sc: 'subset', n: 1, tilt3d: true, tilt: 48, rot: 10, hsrc: 'group', hscale: 'linear', hmax: '4', view: V('bl1m', -161.5, -37.5, 9), panes: [{ enc: 'highlight', P: {} }] }),
  pin('Ordered periods, glyphs near in', 'British Library at 30 px: left, quarters as hue (the dominant period); right, a stacked bar per cell (every period present, in order). The bar shows the spread the colour hides.',
    { fx: 'bl1m', sc: 'periods', view: V('bl1m', -160, -35, 30), panes: [{ enc: 'months', P: { palette: 'quarters' } }, { enc: 'composition', P: { glyph: 'bar', palette: 'quarters' } }] }),
];

export const RECOMMENDATION = `
<p>Short version: <b>colour answers one question at a time</b>. Hue can carry about eight groups on small hexagons if
the colours are chosen with care; it cannot carry twelve, and it cannot carry a group and a density at once without
losing one of them. So: give hue to the group (or the quarter), take density off the fill, and let interaction (isolate,
brush, scrub, readout) answer the precise question.</p>

<table>
<tr><th></th><th>without density</th><th>with density</th></tr>
<tr><td><b>(a) One subset</b><br><span class="dim">the additions, a year range</span></td>
<td>Production's highlight, unchanged: one accent lit by the subset's share of the cell (2% to 20%, any at all 0.55), everything else dimmed to the quiet ground.</td>
<td>Same colour rule; density in the frame brightness (Deep field) or not at all far out; in 2.5D, height = the subset's count per cell (linear). This is where 2.5D is best: colour says where, height says how many.</td></tr>
<tr><td><b>(b) About eight unordered groups</b><br><span class="dim">collections, fields</span></td>
<td>Dominant group as hue, from the "optimised, one name each" palette (for 8 colours the worst pair is about ΔE 12 in normal vision, 10 to 11 under protan and deutan simulation, 7 to 8 under tritan); mixed cells greyer (purity as chroma). Past nine groups, fold the tail into "other". Near in (from about 26 px): a stacked bar or ring in each cell. Hover a legend entry to isolate; outlines and names on the map for the isolated group.</td>
<td>Value-suppressing: sparse or mixed cells lose saturation and drop toward the ground, so a strong colour always means "pure and full". Or density as height in 2.5D. Not bivariate lightness: eight hues at five lightness steps collapse at both ends.</td></tr>
<tr><td><b>(c) Twelve ordered months</b><br><span class="dim">additions by month, periods</span></td>
<td>Quarters as hue, months as lightness (four hues found by search for colour-blind robustness), dominant month. Far out, value-suppress to the quarter in mixed cells. The exact month is read with interaction: brush on the month wheel, the time scrubber with play (the map fills in month by month), small multiples beside the map for "where did March land", the readout for one cell.</td>
<td>Density never in the fill: frame brightness, height, or the count pill near in. A thin sprinkle of a month is real information: at far zoom, show it with the map-anchored dither (or isolate the month), because "dominant" hides it entirely.</td></tr>
</table>

<h3>What I would refuse, because it cannot be read</h3>
<ul>
<li>Twelve months as twelve independent hues and nothing else. The best twelve colours the optimiser finds have a worst pair of about ΔE 8 to 10 in normal vision and 6.6 to 7.5 under colour-blind simulation; a month that has to be found by matching a legend swatch is guessed, not read. (Pane warnings and the matrices show which pairs.)</li>
<li>Twelve hues times lightness for density (a 12 x 5 bivariate legend), or any bivariate scheme past about six groups.</li>
<li>A constant-lightness hue wheel as the only cue for a cycle: it disappears in greyscale and folds under deuteranopia (pairs months apart become identical).</li>
<li>A twelve-slice pie in a hexagon smaller than about 40 px, and any glyph that switches on or off at a zoom without a cross-fade.</li>
<li>The original collection as a colour. It is 78 to 98% of every map here; given a hue it paints everything and the additions vanish. It is the ground.</li>
<li>"Mean month" colour without the spread shown: half January and half July would read as April.</li>
<li>Stacked columns for more than three groups, or for groups that are a thin share of the cell (the months over the original pictures): the stack is a thin cap on a ground-coloured column and says nothing the top face does not.</li>
</ul>

<h3>2.5D: when height beats lightness, and when it is a gimmick</h3>
<p><b>Beats lightness</b> when colour is already spent on groups (height frees the fill), for one subset's count, for
finding peaks and the mass of a distribution at middle zoom, and with hover (lift, see-through neighbours, drop line,
readout) as the way to read a value. <b>Gimmick</b> far out (hexagons under about 4 px become noise, and the coast is
hidden behind columns), for reading exact values (perspective and occlusion make heights hard to compare across the
map), and when stacked by more than two or three groups. Treatment used here: the top face keeps the encoding's colour
exactly; sides carry only form (fixed light from the upper left, a darker foot); cast shadows on the ground; ground,
coast contours and names stay flat and anchored; tilt limited to 20 to 65 degrees, turn to plus or minus 60.</p>

<h3>Game-design principles, made explicit</h3>
<ul>
<li><b>Read hierarchy (what reads in 100 ms):</b> far out, the territory of each group and the ground; middle, the group of a
cell and whether it is pure; near, the composition of a cell and its count. Each encoding is judged at all three in
the contact sheets.</li>
<li><b>Faction colours:</b> a group keeps its colour across zooms, panes, the readout, small multiples and 2.5D. Colours with
distinct basic names are easier to talk about ("the yellow ones"), so the palette optimiser forbids shared names.</li>
<li><b>One state language:</b> hovered = thin bright outline on a casing (and a lift in 2.5D), selected = a thicker outline
that stays, isolated = the group in its colour and everything else in the dimmed ground, failing = the red strip.</li>
<li><b>Restraint with juice:</b> a hover eases in over 120 ms and never bounces; the tilt eases over 480 ms; play steps
every 0.7 s; nothing else moves.</li>
<li><b>Fog of war:</b> the scrubber shows the map filling in, cells with nothing yet in the dimmed ground.</li>
<li><b>Colour-blind team markings:</b> texture as a redundant second channel (patterns anchored in map units, fading in
from 6 px).</li>
</ul>

<h3>What the production WebGL page would need</h3>
<ul>
<li><b>Encodings:</b> per-cell counts per group for the scenario in view (the joint table, the facets, or the members'
collections, as here), and a colour per cell computed on the CPU or in a shader from a small palette texture. VSUP,
dominant, bivariate and isolation are a few lines in the cell shader; the stacked bar or ring near in is a second
instanced quad per cell; the dither is a per-cell threshold from the R2 sequence over (q, r), so it is stable and
needs no texture.</li>
<li><b>2.5D:</b> exactly what extrude.js does: one instanced hexagonal prism (54 indices) with per-instance centre,
base and top height, colour and id; a tilt and turn uniform; heights in a separate buffer so a height change does not
touch colours; cast shadows as the same mesh flattened along the light with a stencil; the ground as the existing
far tiles and border lines drawn on a tilted plane; names as billboards. Picking: an id render target read at the
pointer (one pixel) rather than the CPU test used here.</li>
<li><b>Cost at 300,000 cells in view:</b> about 10 million triangles a frame for prisms and shadows (18 per prism each),
instance data about 7 MB. Trivial for a desktop GPU; on a phone, draw only the three sides that face the viewer, skip
shadows, and below about 4 px hexagons render heights from the far tiles (or switch back to flat): at that size a
prism is a pixel and extrusion is noise. Measured here (4,906 and 11,118 cells, RTX 5090, Chromium): a hover or a pan
in 2.5D costs 0.5 to 2 ms of main-thread time.</li>
</ul>
<p class="dim small">Flat redraws on pan or zoom cost about 60 ms on the 4,906-cell patch at 9 px in this Canvas 2D
renderer (inherited from the first study: coast contours and names); hover never redraws the map (0.3 to 0.7 ms).
Production's WebGL does not have that cost.</p>`;

export const QUESTIONS = [
  'For "each month its own colour": is the question <b>which month exactly</b>, or <b>roughly when</b> (which quarter, early or late)? I recommend colour for the quarter and interaction (brush, scrubber, readout) for the month. If the exact month must be read from colour alone, I would say no.',
  'Is the original collection always the quiet ground, never a colour? (I think yes, on every map: it is 78 to 98% of the pictures.)',
  'Density beside groups: frame brightness (Deep field\'s cyan frame), value suppression (sparse cells lose saturation), or height in 2.5D? Pick one for production; I lean to value suppression flat and height in 2.5D.',
  'A palette for collections: optimised per map ("one name each"), or fixed faction colours per collection that stay the same on every map (and cap the number of collections that get a colour)?',
  'Sprinkles: show a month or collection that is a thin share of thousands of cells (the map-anchored dither, or isolation), or let "dominant" hide it far out?',
  '2.5D in production: a switch any visitor can flip (with tilt and turn), or reserved for specific views (one subset\'s count, additions over time)? Keep stacked columns at all?',
  'Near in, the composition glyph: a stacked bar under the label (works with text and pictures), a ring around the edge, or wedges (pictures only)?',
  'Try the self-test on your phone at 8 px: best twelve hues against quarters as hue, both modes. If your accuracy does not match my argument, the argument loses.',
];

export const NOTES = `
<h3>Method</h3>
<ul>
<li>Colour differences: ΔE<sub>OK</sub> = 100 x Euclidean distance in OKLab (Ottosson 2020), the space of CSS <code>oklch()</code>
(CSS Color Module Level 4). CIEDE2000 (Sharma, Wu and Dalal 2005) is implemented too (colour.js) for comparison with the
first study. The working line, ΔE 10, is set by eye on the size strips; small marks need much larger differences than
large patches (Stone, Szafir and Setlur 2014; Szafir 2018), so no single threshold is right at every zoom.</li>
<li>Colour-vision simulation: Machado, Oliveira and Fernandes 2009, severity 1 (dichromats), in linear sRGB, for both the
numbers and the page filter.</li>
<li>Palettes: greedy farthest-point selection with swap refinement over in-gamut OKLCH candidates in each mode's lightness
band, maximising the worst pair across the four visions, optionally with one basic colour name per colour (a coarse
hue-sector heuristic in the spirit of Heer and Stone 2012, not their model). The same family as Glasbey et al. 2007
(maximally distinct categorical colours in CIELAB) and Colorgorical (Gramazio, Laidlaw and Schloss 2017), without
their preference terms. Quarter hues: exhaustive search every 15 degrees.</li>
<li>Data: real counts per cell per group from the bundles' members files, decade and year facets and OpenAlex's exact
field x year joint table; the twelve monthly additions are simulated from the real arrival pattern (and labelled so).</li>
<li>No crawl: every pattern, dither and glyph is anchored to the lattice or to power-of-two map units, and every zoom
hand-over is a cross-fade; checked with sweep.mjs (no residual spikes on any encoding).</li>
</ul>
<h3>What it draws on</h3>
<ul>
<li>Bertin, <i>Sémiologie graphique</i> (1967): hue, value, texture and size as separate visual variables; value (lightness) is ordered, hue is not.</li>
<li>Ware, <i>Information Visualization: Perception for Design</i>: preattentive channels; a handful of hues can be found at a glance, not twelve.</li>
<li>Harrower and Brewer, "ColorBrewer.org" (The Cartographic Journal, 2003): sequential, diverging and qualitative schemes for maps.</li>
<li>Glasbey, van der Heijden, Toh and Gray, "Colour displays for categorical images" (Color Research and Application, 2007).</li>
<li>Gramazio, Laidlaw and Schloss, "Colorgorical" (IEEE TVCG, 2017).</li>
<li>Heer and Stone, "Color Naming Models for Color Selection, Image Editing and Palette Design" (CHI 2012).</li>
<li>Stone, Szafir and Setlur, "An Engineering Model for Color Difference as a Function of Size" (IS&amp;T Color and Imaging Conference, 2014); Szafir, "Modeling Color Difference for Visualization Design" (IEEE TVCG, 2018): discriminability falls as marks shrink and depends on mark type.</li>
<li>Correll, Moritz and Heer, "Value-Suppressing Uncertainty Palettes" (CHI 2018).</li>
<li>Roth, Woodruff and Johnson, "Value-by-alpha maps" (The Cartographic Journal, 2010): equalising a map by fading low-weight units, the idea behind suppressing sparse cells.</li>
<li>Collins, Penn and Carpendale, "Bubble Sets" (IEEE TVCG, 2009): set outlines over an existing layout.</li>
<li>Machado, Oliveira and Fernandes, "A Physiologically-based Model for Simulation of Color Vision Deficiency" (IEEE TVCG, 2009).</li>
<li>Okabe and Ito, "Color Universal Design" (web, 2002): the eight-colour set offered here.</li>
<li>Tableau 10 (Tableau's default categorical palette since 2016): offered for reference.</li>
<li>van der Walt and Smith, viridis (SciPy 2015): the model for the multi-hue sequential month palette.</li>
<li>Kovesi, "Good Colour Maps: How to Design Them" (arXiv 1509.03700, 2015): why cyclic maps are hard and need lightness structure.</li>
<li>Ottosson, "A perceptual color space for image processing" (2020): OKLab.</li>
<li>Roberts, "The Unreasonable Effectiveness of Quasirandom Sequences" (2018): the R2 sequence behind the map-anchored dither.</li>
<li>Tufte, <i>Envisioning Information</i> (1990): small multiples.</li>
<li>Munzner, <i>Visualization Analysis and Design</i> (2014): "no unjustified 3D", the test the 2.5D view is held to.</li>
<li>Mitchell, Francke and Eng, "Illustrative Rendering in Team Fortress 2" (SIGGRAPH 2007 course; NPAR 2007): read hierarchy and silhouette first, team colours as the strongest cue.</li>
</ul>`;
