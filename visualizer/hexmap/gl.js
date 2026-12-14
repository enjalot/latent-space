/** gl: WebGL2 drawing for the hexmap page. Plain WebGL, no library.
 *  Camera: cx, cy in map units (hexagon circumradius 1, y down), k = CSS px per map unit. Instance positions are
 *  float32 relative to an origin O near the map centre; the camera is sent relative to O.
 *  Passes: water (procedural, anchored to the map) · land (family country cells, one flat colour) · cells (all ~317K
 *  in one instanced draw, or per-cluster runs when few are in view: flat colour far, thumbnail from an atlas sheet near,
 *  a ring between cells whose brightness can carry count or packing) · borders (screen-width quads per hexagon edge)
 * . */

const HEX_VS = `#version 300 es
in vec2 a; in vec2 iPos; in vec4 iCol; in uvec4 iInfo; in ivec2 iQR; in ivec2 iLayer; in vec3 iLodC; in ivec2 iLodS; in float iFac; in uvec4 iSet; flat out uvec4 vSet;
in uvec4 iTL0, iTL1, iTL2; flat out uvec4 vT0, vT1, vT2; in float iAdd; flat out float vAdd;
uniform vec3 uCam; uniform vec2 uView; uniform float uMinPx;
out vec2 vL; out vec2 vW; flat out float vGrow; flat out vec4 vCol; flat out uvec4 vInfo; flat out ivec4 vSheet; flat out vec3 vLodC; flat out ivec2 vLodS; flat out ivec2 vQR; flat out float vFac;
void main(){
  // far: never smaller than uMinPx on screen, so continents stay solid; the quad a little (1.5 px) larger than the grown
  // hexagon, room for the seam overlap below (in px of the grown cell: margins in map units blew sub-pixel cells up)
  float grow = max(1., uMinPx / (2. * uCam.z)), s = uCam.z * grow;
  vec2 c = (iPos - uCam.xy) * uCam.z; vec2 h = a * vec2(0.8660254, 1.0) * (1. + 1.5 / max(s, 1e-3));
  vec2 p = c + h * s; vGrow = grow;
  gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.);
  vAdd = iAdd; vSet = iSet; vT0 = iTL0; vT1 = iTL1; vT2 = iTL2; vFac = iFac; vL = h; vW = iPos + h; vLodC = iLodC; vLodS = iLodS; vQR = iQR; vCol = iCol; vInfo = iInfo;
  vSheet = ivec4(iLayer, iQR.x - 16 * (iQR.x >= 0 ? iQR.x / 16 : (iQR.x - 15) / 16), iQR.y - 16 * (iQR.y >= 0 ? iQR.y / 16 : (iQR.y - 15) / 16));
}`;
// the design system's colour rules (themes/system.js), shared by the cells and the far tiles so the hand-over never
// changes a colour: a cell's colour from its stored mean colour (picture maps: tuned for the mode) or its count (text and
// audio maps: the mode's density ramp), then the selection's lighting (dimmed: a dark grey of its own colour in Deep
// field, washed into the land in Atlas; lit: tinted with the accent far out)
const LOOK = `
uniform int uKind; uniform float uSat, uFloor, uCeil, uTintMix, uFade, uLight; uniform vec3 uTint, uLandC;
uniform vec4 uRamp[6]; uniform int uNRamp; uniform vec3 uCwS;
uniform int uHlStyle; uniform float uHlDim, uGlow; uniform vec3 uWash, uLit;
// what a fragment writes: 0 its colour; 1 how lit it is (grey, 1 = not dimmed by any selection); 2 its set colour (a set's
// fill, alpha 0 where none): the grid view (shuffle.js) looks both up through each square's hex position
uniform int uOut;
float lum(vec3 c){ return dot(c, vec3(.3, .59, .11)); }
// count on the map's shared scale from the log count byte (255 log1p(count) / log1p(count_p995), as far-meta and block-worker)
float cwOf(float g){ float c = exp(g * uCwS.x) - 1.; return clamp((log(max(c, 1.)) - uCwS.y) * uCwS.z, 0., 1.); }
vec3 rampAt(float t){ vec3 c = uRamp[0].rgb; for (int i = 1; i < 6; i++) { if (i >= uNRamp) break; float p0 = uRamp[i - 1].a, p1 = uRamp[i].a;
  if (t >= p0) c = mix(uRamp[i - 1].rgb, uRamp[i].rgb, clamp((t - p0) / max(p1 - p0, 1e-4), 0., 1.)); } return c; }
vec3 tune(vec3 c, float cw){
  float l = lum(c); c = mix(vec3(l), c, uSat);
  if (uFloor > 0.) { l = lum(c); if (l < uFloor) c = min(vec3(1.), c * (uFloor / max(l, 6. / 255.))); }      // dark: lift dark pictures off the black
  if (uCeil > 0.) { l = lum(c); if (l > uCeil) c *= uCeil / l; }                                            // light: pale pictures a step darker than the land
  c = mix(c, uTint, uTintMix);
  c = mix(c, uLandC, uFade * (1. - cw));                                                                      // light: sparse cells fade toward the land
  return c * (1. + (.42 + .58 * cw - 1.) * uLight);                                                           // dark: sparse cells dimmer
}
vec3 cellColour(vec3 stored, float cw){ return uKind == 1 ? rampAt(cw) : uKind == 0 ? tune(stored, cw) : stored; }
vec3 lighting(vec3 c, float sel){
  if (uHlStyle == 0) { float g = min(lum(c), .8) * uHlDim * 1.25; c = mix(vec3(g), c, sel); }
  else { vec3 grey = mix(vec3(lum(c)), c, .25); c = mix(mix(uWash, grey, uHlDim), c, sel); }
  return mix(c, uLit, uGlow * sel);
}
// signed distance (px) to a pointy-top hexagon with flat sides at +-r on x, corners rounded by rad (iq's sdHexagon, axes swapped)
float sdHex(vec2 p, float r, float rad){
  const vec3 k = vec3(-0.866025404, 0.5, 0.577350269);
  p = abs(p.yx); r -= rad; p -= 2.0 * min(dot(k.xy, p), 0.0) * k.xy; p -= vec2(clamp(p.x, -k.z * r, k.z * r), r);
  return length(p) * sign(p.y) - rad;
}`;
// colour by a set (themes/ + colour.js): the group palette and its value-suppressing tiers, groups that are the
// ground (a map's base collection), the isolated groups (bitmask, 0 = none)
const SETS = `
uniform vec3 uPal[12], uMid[12], uLow[12]; uniform int uG, uOwnGround; uniform uint uGround, uIso; uniform vec3 uDimTo; uniform float uDimMix;      // uOwnGround: picture maps, whose ground is the cell's own colour (never the density ramp)
vec3 groundOf(float cw){ vec3 c = rampAt(cw); return mix(vec3(lum(c)), c, .35); }
float strength(float s){ return s <= 0. ? 0. : max(.55, smoothstep(.02, .2, s)); }
bool isGround(int g){ return g < 0 || g >= uG || ((uGround >> uint(g)) & 1u) != 0u; }
// value-suppressing (Correll, Moritz and Heer 2018): certainty = purity x density; certain cells show the group, middle
// ones its branch (an ordered set's quarter, an unordered group's muted colour), uncertain ones sink to the ground
vec3 vsup(int g, float pur, float cw, vec3 ground){
  if (isGround(g)) return ground;
  float u = pow(min(smoothstep(.35, .9, pur), smoothstep(.1, .65, cw)), .85);
  return u > .66 ? uPal[g] : u > .33 ? mix(ground, uMid[g], .8) : mix(ground, uLow[g], .3);
}`;
const HEX_FS = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DArray;
uniform sampler2DArray uT32, uT96, uTL; uniform int uMode, uThumb, uLand, uFacet; uniform uint uOn; uniform vec3 uAddR; uniform float uDim, uK, uLodScale, uAlpha; uniform vec2 uFacRamp;
uniform ivec3 uSel;
uniform float uGap, uRad, uEdgeW, uEdgeA, uEdgeByD, uThumbA, uMat, uTRad, uTSat, uFrameW, uFrameA, uPaleW, uPaleA, uHlEdge; uniform vec3 uGapC, uEdgeC, uMatC, uFrameC, uPaleC;
uniform int uSetFill, uSetIso;
// a timeline map (timeline.js): each cell's works by month (base, then one per month) decide whether it exists as of
// month uTLm (uTLmf eases between months) and how strongly its arrivals show: this month's (or this year's so far) share
// of the cell against a ramp around the map's own share that month
uniform int uTLon, uTLm, uTLmode; uniform float uTLmf; uniform vec2 uTLR, uTLR2; uniform vec3 uTLacc, uTLacc2;
flat in uvec4 vT0, vT1, vT2; flat in float vAdd;
uniform int uSubset;
uint tlc(int k){ uvec4 v = k < 4 ? vT0 : k < 8 ? vT1 : vT2; int j = k & 3; return j == 0 ? v.x : j == 1 ? v.y : j == 2 ? v.z : v.w; }
${LOOK}
${SETS}
flat in uvec4 vSet;
in vec2 vL; in vec2 vW; flat in float vGrow; flat in vec4 vCol; flat in uvec4 vInfo; flat in ivec4 vSheet; flat in vec3 vLodC; flat in ivec2 vLodS; flat in ivec2 vQR; flat in float vFac; out vec4 o;
void main(){
  // in px of the cell as drawn (grown far out); a cell under a few px has no space or rounding (they made it a blob)
  float gk = uK * vGrow; vec2 p = vL * gk; float ap = gk * .8660254, fine = smoothstep(3., 8., 2. * ap), gap = uGap * fine, rad = uRad * fine;
  // each hexagon reaches ~0.75 px past its edge: neighbours overlap instead of leaving pixels where none covers the
  // pixel centre (the dotted lines along rows of hexagon tips at some zooms)
  if (sdHex(p, ap, 0.) > .75) discard;
  if (uLand == 1) { o = vec4(uGapC, uAlpha); return; }
  uint fl = vInfo.x, coll = vInfo.y; float lit = 1.;
  float cw = cwOf(float(vInfo.w) / 255.);                  // count on the map's shared scale
  // lit or dimmed is decided per cell from its own arrival share / flags, never from a preview picture; a cell with only a
  // few joined arrivals is partly lit (ramp over 2%..20% of its pictures); any arrival lights it part way
  // "Light the additions" (main.js additionsSelection): the selected collections' share of the cell, from the collection
  // set's per-cell counts (vAdd; -1 until the block's counts are in). One rule: lit if and only if the cell holds at least
  // one item from a selected collection (a floor), brighter with that share on the map's ramp. Before the counts arrive
  // the stored share of all additions stands in, and only while every collection is selected (else the cell stays dim).
  if (uMode == 1) {
    if (vAdd >= 0.) lit = vAdd > 0. ? mix(uDim, 1., max(uAddR.z, smoothstep(uAddR.x, uAddR.y, vAdd))) : uDim;
    else lit = uSubset == 1 ? uDim : max(mix(uDim, 1., smoothstep(uAddR.x, uAddR.y, vCol.a)), (fl & 1u) != 0u ? mix(uDim, 1., max(uAddR.z, .3)) : 0.);
  }
  // a facet filter: the share of the cell's pictures in range, on the same ramp; with the additions lit too, the two multiply
  if (uFacet == 1) { float sf = vFac > 0. ? max(uFacRamp.y, smoothstep(.02, uFacRamp.x, vFac)) : 0.; lit = mix(uDim, 1., (lit - uDim) / (1. - uDim) * sf); }
  if (uSetIso == 1) lit = mix(uDim, 1., (lit - uDim) / (1. - uDim) * strength(float(vSet.z) / 255.));      // isolated groups: their share of the cell
  if ((uMode != 1 || vAdd < 0.) && ((uOn >> coll) & 1u) == 0u) lit = min(lit, uDim * .6);      // Everything, or no counts yet: a cell whose largest collection is switched off
  float sel = clamp((lit - uDim) / (1. - uDim), 0., 1.); bool lighted = uMode != 0 || uFacet != 0 || uSetIso == 1 || lit < 1.;
  vec3 ring = uGapC;      // the space between cells: the mode's space colour
  float di = sdHex(p, ap - gap * .5, rad);              // the cell inside the space, corners rounded
  float tlA = 1., tl1 = 0., tl2 = 0.;
  if (uTLon == 1) {
    float tot = 0., to = 0., cm = 0., cy = 0.; int born = 99;
    for (int k = 0; k < 12; k++) { float v = float(tlc(k)); tot += v; if (born == 99 && v > 0.) born = k; if (k <= uTLm) to += v; if (k == uTLm) cm = v; if (k >= 1 && k <= uTLm) cy += v; }
    if (tot > 0.) {      // no data yet for this block: the cell is drawn as it is
      tlA = clamp(uTLmf - float(born) + 1., 0., 1.); if (tlA <= 0.) discard;
      float sm = to > 0. ? cm / to : 0., sy = to > 0. ? cy / to : 0.;
      // lit by the number of arrivals (a month's arrivals are one to five works in each of 15% of the cells): any arrival
      // marks a cell (.45), five or more fully; the year so far the same over 1 to 25. Share-based lighting (sm, sy against
      // the map's own share) read as almost nothing far out for a month of 0.25% of the map.
      tl1 = uTLm >= 1 && cm > 0. ? .45 + .55 * smoothstep(0., 1.609, log(cm)) : 0.; tl2 = cy > 0. ? .45 + .55 * smoothstep(0., 3.219, log(cy)) : 0.;
    }
  }
  vec3 col = cellColour(vCol.rgb, cw), setCol = col; bool setOn = uSetFill == 1 && vSet.x != 255u;
  vec3 own = col; if (setOn) col = setCol = vsup(int(vSet.x), float(vSet.y) / 255., cw, uOwnGround == 1 ? col : groundOf(cw));
  // isolated groups: a cell holding any of them takes that group's colour (the dominant one if it is isolated), stronger with
  // the isolated share, as the set's far tiles draw it; the rest keep the quiet ground. Before, such cells kept their
  // dominant group's fill (mostly another group, so grey) under the filter's accent edge: a colourless picture that did
  // not change from far out to the cells and read as frozen.
  int ig = -1;
  if (uSetIso == 1 && vSet.x != 255u) { int d = int(vSet.x); if (d < 12 && ((uIso >> uint(d)) & 1u) != 0u) ig = d; else for (int k = 0; k < 12; k++) if (ig < 0 && ((uIso >> uint(k)) & 1u) != 0u) ig = k; }
  if (ig >= 0 && uSetFill == 1 && vSet.z > 0u) col = setCol = mix(uOwnGround == 1 ? own : groundOf(cw), uPal[ig], strength(float(vSet.z) / 255.));
  if (uThumb == 3) {          // continent preview: the group's picture, spread over all of the group's cells
    if (vLodS.x >= 0) {
      vec2 uv = clamp((vW - vLodC.xy) / vLodC.z * .5 + .5, vec2(.004), vec2(.996));
      vec2 sc = (vec2(float(vLodS.y % 16), float((vLodS.y / 16) % 16)) + uv) / 16.;
      vec4 t = texture(uTL, vec3(sc, float(vLodS.x))); if (t.a > .5) col = t.rgb;
    }
  } else if (uThumb > 0 && uThumbA > 0.) {
    // the representative picture: a square of side 2 Rt (Rt = the cell's circumradius less the mat) clipped to the rounded
    // hexagon; the mat around it in the mode's mat colour; a hairline frame (Atlas) and a darker edge on pale pictures
    float Rt = max(1., (ap - gap * .5 - uMat) / .8660254);
    vec2 sc = (vec2(vSheet.zw) + clamp(p / Rt * .5 + .5, vec2(.02), vec2(.98))) / 16.;
    bool has = true; vec4 t4 = vec4(0.);
    if (uThumb == 2 && vSheet.y >= 0) t4 = texture(uT96, vec3(sc, float(vSheet.y)));
    else if (vSheet.x >= 0) t4 = texture(uT32, vec3(sc, float(vSheet.x)));
    else if (vSheet.y >= 0) t4 = texture(uT96, vec3(sc, float(vSheet.y)));
    else has = false;
    vec3 tc = t4.rgb;
    if (has && t4.a < .5) has = false;      // an empty atlas slot (no picture in the store): the cell's flat colour, as before its sheet arrives, not a dark mat
    if (has) {
      tc = mix(vec3(lum(tc)), tc, uTSat);
      float dt = sdHex(p, Rt * .8660254, uTRad), inPic = clamp(.5 - dt, 0., 1.);
      if (uFrameW > 0.) tc = mix(tc, uFrameC, uFrameA * smoothstep(-uFrameW - .5, -uFrameW + .5, dt));
      if (uPaleW > 0. && lum(vCol.rgb) > 175. / 255.) tc = mix(tc, uPaleC, uPaleA * smoothstep(-uPaleW - .5, -uPaleW + .5, dt));
      col = mix(col, mix(uMat > .05 ? uMatC : col, tc, inPic), uThumbA);
    }
  }
  // with a set's fill on, pictures keep a frame in the cell's set colour
  if (setOn && uThumbA > 0. && uThumb > 0 && uThumb < 3) col = mix(col, setCol, smoothstep(-2.6, -1.6, di) * uThumbA);
  // dimming after the picture is sampled, the same at every level
  // (an isolated group's cells keep their group colour where lit: the filters' glow toward the accent is for filters)
  if (lighted) col = ig >= 0 ? mix(lighting(col, sel), col, sel) : lighting(col, sel);
  // the arrivals' accent (2: none, the months coloured or another set coloured) only where a filter leaves the cell lit:
  // the time bar says what exists, a filter which of it is lit, so dimmed cells are not relit by their arrivals
  if (uTLon == 1) { float tg = uFacet != 0 || uSetIso == 1 ? sel : 1.; if (uTLmode == 0) { col = mix(col, uTLacc2, tl2 * .55 * tg); col = mix(col, uTLacc, tl1 * .9 * tg); } else if (uTLmode == 1) col = mix(col, uTLacc, tl2 * .9 * tg); }
  // the cell's own frame (Deep field: cyan, its brightness the cell's count) and the lit cells' outline
  if (uEdgeW > 0.) col = mix(col, uEdgeC, smoothstep(-uEdgeW - .5, -uEdgeW + .5, di) * uEdgeA * (uEdgeByD > .5 ? .25 + .75 * cw : 1.));
  if (lighted && uHlEdge > 0. && sel >= .5 && (uMode != 0 || uFacet != 0 || uSetIso == 1)) col = mix(col, ig >= 0 ? uPal[ig] : uLit, smoothstep(-uHlEdge - .5, -uHlEdge + .5, di));      // an isolated group's cells: its colour
  float t = gap > .05 ? clamp(.5 - di, 0., 1.) : 1.;
  if (uOut == 1) { o = vec4(vec3(lighted ? sel : 1.), 1.); return; }
  if (uOut == 2) { o = setOn ? vec4(setCol, 1.) : vec4(0.); return; }
  o = vec4(mix(ring, col, t), uAlpha * tlA);
}`;
const LINE_VS = `#version 300 es
in vec2 a; in vec4 iSeg; uniform vec3 uCam; uniform vec2 uView; uniform float uW; out float vX;
void main(){
  vec2 p0 = (iSeg.xy - uCam.xy) * uCam.z, p1 = (iSeg.zw - uCam.xy) * uCam.z;
  vec2 d = p1 - p0; float L = max(length(d), 1e-4); d /= L; vec2 nr = vec2(-d.y, d.x);
  float hw = uW * .5 + .75;
  vec2 p = mix(p0, p1, a.x) + d * (a.x * 2. - 1.) * uW * .5 + nr * a.y * hw;
  gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.); vX = a.y * hw;
}`;
const LINE_FS = `#version 300 es
precision highp float; uniform vec4 uColor; uniform float uW; in float vX; out vec4 o;
void main(){ float e = clamp(uW * .5 + .5 - abs(vX), 0., 1.); o = vec4(uColor.rgb, uColor.a * e); }`;
// a set's outlines near in: per segment its group (palette from uniforms, so a mode change or an isolation needs no
// rebuild); segments run with their own cell on the left of travel, shifted inward so two groups' lines sit side by side
const SLINE_VS = `#version 300 es
in vec2 a; in vec4 iSeg; in uint iG; uniform vec3 uCam; uniform vec2 uView; uniform float uW, uShift; uniform vec3 uPal[12]; uniform uint uIso; uniform vec4 uCasing;
out float vX; out vec4 vC;
void main(){
  vec2 p0 = (iSeg.xy - uCam.xy) * uCam.z, p1 = (iSeg.zw - uCam.xy) * uCam.z;
  vec2 d = p1 - p0; float L = max(length(d), 1e-4); d /= L; vec2 nr = vec2(-d.y, d.x);
  float hw = uW * .5 + .75;
  vec2 p = mix(p0, p1, a.x) + d * (a.x * 2. - 1.) * uW * .5 + nr * (a.y * hw + uShift);
  gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.); vX = a.y * hw;
  bool on = iG < 12u && (uIso == 0u || ((uIso >> iG) & 1u) != 0u);
  vC = on ? (uCasing.a > 0. ? uCasing : vec4(uPal[min(iG, 11u)], 1.)) : vec4(0.);
}`;
const SLINE_FS = `#version 300 es
precision highp float; uniform float uW, uAlpha; in float vX; in vec4 vC; out vec4 o;
void main(){ if (vC.a <= 0.) discard; float e = clamp(uW * .5 + .5 - abs(vX), 0., 1.); o = vec4(vC.rgb, vC.a * e * uAlpha); }`;
// coast contours (themes/: coast) from the baked distance field: lines (Deep field) or tone bands (Atlas) at fixed map
// distances, each level's alpha set by its on-screen distance (main.js); the line weight is in device pixels from the
// field's own derivative, so it is the same on screen at every zoom
const COAST_FS = `#version 300 es
precision highp float; uniform sampler2D uTex, uBirth, uBase; uniform float uCD[13], uCA[13]; uniform int uN, uBand, uHasBirth, uHasBase; uniform float uBirthMax; uniform vec3 uCol, uEnc; uniform float uWd; in vec2 vUv; out vec4 o;
void main(){
  // a timeline map: where the land this distance is measured to is not born yet (coast birth), the base land's own field
  // (coast-base) instead, so contours never ring land to come and older land keeps whole contours; without it, none
  bool later = uHasBirth == 1 && floor(texelFetch(uBirth, ivec2(vUv * vec2(textureSize(uBirth, 0))), 0).r * 255. + .5) > uBirthMax;
  if (later && uHasBase == 0) discard;
  float u = (later ? texture(uBase, vUv).r : texture(uTex, vUv).r) * 255. - uEnc.x;
  float d = u >= 0. ? uEnc.y * (u / (255. - uEnc.x)) * (u / (255. - uEnc.x)) : -uEnc.z * (u / uEnc.x) * (u / uEnc.x);
  if (d <= 0.) discard;
  float fw = max(fwidth(d), 1e-5), a = 0.;
  if (uBand == 1) { float keep = 1.; for (int i = 0; i < 13; i++) { if (i >= uN) break; keep *= 1. - uCA[i] * clamp((uCD[i] - d) / fw + .5, 0., 1.); } a = 1. - keep; }
  else for (int i = 0; i < 13; i++) { if (i >= uN) break; a = max(a, uCA[i] * clamp(uWd * .5 + .5 - abs(d - uCD[i]) / fw, 0., 1.)); }
  if (a <= .002) discard;
  o = vec4(uCol, a);
}`;
// a set far out (themes/ + colour.js), from its baked pyramid (R dominant group, G purity, B count, A land): the
// value-suppressed fill, and outlines where the dominant group changes, uLineW CSS px wide on each side
const SETFAR_FS = `#version 300 es
precision highp float; precision highp int; uniform sampler2D uSet, uPres; uniform int uFill, uLine, uHasPres; uniform float uLineW, uDpr, uAlpha;
${LOOK}
${SETS}
in vec2 vUv; out vec4 o;
int idAt(ivec2 q, ivec2 ts){ vec4 t = texelFetch(uSet, clamp(q, ivec2(0), ts - 1), 0); if (t.a < .3) return -1; int g = int(t.r * 255. + .5); return g == 255 ? -2 : g; }
void main(){
  ivec2 ts = textureSize(uSet, 0); vec2 p = vUv * vec2(ts); ivec2 ip = ivec2(floor(p));
  vec4 t = texelFetch(uSet, clamp(ip, ivec2(0), ts - 1), 0); if (t.a < .3) discard;
  int g = int(t.r * 255. + .5); if (g == 255) g = -2;
  float pur = t.g, cw = cwOf(t.b);
  // presence-1: an isolated group present under the texel but not its largest (a minority everywhere, a thin month) is
  // still shown, in its colour at the weakest strength
  int pg = -1; if (uIso != 0u && uHasPres == 1 && !(g >= 0 && ((uIso >> uint(g)) & 1u) != 0u)) {
    vec4 pt = texelFetch(uPres, clamp(ip, ivec2(0), textureSize(uPres, 0) - 1), 0); uint pm = (uint(pt.r * 255. + .5) | (uint(pt.g * 255. + .5) << 8)) & uIso;
    for (int k = 0; k < 16; k++) if (pg < 0 && ((pm >> uint(k)) & 1u) != 0u) pg = k; }
  vec4 c = vec4(0.);
  if (uFill == 1 && uOwnGround == 1) {
    // picture maps: the ground is the far tile's own tuned colour under this one, so each tier is laid over it with the
    // alpha the cells mix with (certain 1, branch 0.8, uncertain 0.3), and the ground is left as it is
    bool in_ = g >= 0 && ((uIso >> uint(g)) & 1u) != 0u;
    if (uIso != 0u) c = in_ ? vec4(uPal[g], strength(pur)) : pg >= 0 ? vec4(uPal[pg], .55) : vec4(uDimTo, uDimMix);
    else if (!isGround(g)) { float u = pow(min(smoothstep(.35, .9, pur), smoothstep(.1, .65, cw)), .85); c = u > .66 ? vec4(uPal[g], 1.) : u > .33 ? vec4(uMid[g], .8) : vec4(uLow[g], .3); }
  } else if (uFill == 1) {
    vec3 gr = groundOf(cw), col = vsup(g, pur, cw, gr);
    if (uIso != 0u) { bool in_ = g >= 0 && ((uIso >> uint(g)) & 1u) != 0u; col = mix(mix(gr, uDimTo, uDimMix), in_ ? uPal[g] : pg >= 0 ? uPal[pg] : gr, in_ ? strength(pur) : pg >= 0 ? .55 : 0.); }
    c = vec4(col, 1.);
  }
  if (uLine == 1 && g >= 0 && !isGround(g) && pur >= .1 && (uIso == 0u || ((uIso >> uint(g)) & 1u) != 0u)) {
    vec2 tpp = fwidth(p); float r = uLineW * uDpr * max(tpp.x, tpp.y);      // the line's half width in texels
    bool edge = false;
    for (int k = 0; k < 8; k++) { vec2 off = vec2(k == 0 ? 1. : k == 1 ? -1. : k < 4 ? 0. : (k == 4 || k == 6) ? .7 : -.7, k == 2 ? 1. : k == 3 ? -1. : k < 2 ? 0. : k < 6 ? .7 : -.7) * r;
      if (idAt(ivec2(floor(p + off)), ts) != g) { edge = true; break; } }
    if (edge) c = vec4(uPal[g], 1.);
  }
  if (uOut == 1) { if (uIso == 0u || t.a < .3) discard; bool on = (g >= 0 && ((uIso >> uint(g)) & 1u) != 0u) || pg >= 0; o = vec4(vec3(on ? (g >= 0 && ((uIso >> uint(g)) & 1u) != 0u ? strength(pur) : .55) : 0.), 1.); return; }      // isolated groups, multiplied in
  if (c.a <= 0.) discard;
  o = vec4(c.rgb, c.a * uAlpha);
}`;
const WATER_VS = `#version 300 es
in vec2 a; out vec2 vS; void main(){ vS = a; gl_Position = vec4(a, 0., 1.); }`;
const WATER_FS = `#version 300 es
precision highp float; uniform vec3 uCam; uniform vec2 uView; uniform vec2 uO; uniform vec3 uCol; uniform vec4 uGrid; uniform vec2 uGridU; uniform int uTicks; in vec2 vS; out vec4 o;
// px (CSS) from w to the nearest line of a square grid of unit map units, per axis
vec2 gd(vec2 w, float unit){ return abs(fract(w / unit + .5) - .5) * unit * uCam.z; }
void main(){
  vec2 w = uCam.xy + uO + vec2(vS.x * uView.x * .5, -vS.y * uView.y * .5) / uCam.z;   // map point under this pixel
  vec3 c = uCol;
  if (uGrid.a > .001) {
    // a graticule anchored to the map: spacing a power of two in map units, the finer level fading in (nothing crawls)
    vec2 a = gd(w, uGridU.x), b = gd(w, uGridU.x * .5);
    float g = (1. - smoothstep(.3, .8, min(a.x, a.y))) * uGrid.a + (1. - smoothstep(.3, .8, min(b.x, b.y))) * uGrid.a * uGridU.y * .6;
    if (uTicks == 1 && ((a.x < .6 && a.y < 3.6) || (a.y < .6 && a.x < 3.6))) g = max(g, min(1., uGrid.a * 2.2));
    c = mix(c, uGrid.rgb, clamp(g, 0., 1.));
  }
  o = vec4(c, 1.);
}`;
// far view: a tile of the baked flat-colour pyramid and its additions twin (R share, G flags, B collection, A log count),
// lit and dimmed with the same rule as the cells so the crossover does not show
const FAR_VS = `#version 300 es
in vec2 a; uniform vec4 uRect; uniform vec2 uView; out vec2 vUv;
void main(){ vec2 p = mix(uRect.xy, uRect.zw, a); gl_Position = vec4(p.x / (uView.x * .5), -p.y / (uView.y * .5), 0., 1.); vUv = a; }`;
const FAR_FS = `#version 300 es
precision highp float; precision highp int;
uniform sampler2D uTex, uAdd, uFlag, uShare; uniform int uMode, uHasAdd, uAddFmt, uFacet, uHasFlag, uTuned; uniform vec3 uAddR;
uniform sampler2D uPres, uStr; uniform int uHasPres, uHasStr; uniform uint uPresMask;
uniform int uTLon, uTLm, uTLmode, uTLlast, uHasTLt, uSubsetF; uniform float uTLmf; uniform vec2 uTLR2; uniform vec3 uTLacc, uTLacc2; uniform sampler2D uTLt; uniform uint uOn; uniform float uDim, uAlpha; uniform vec4 uTileMap, uShareBox; uniform vec2 uFacRamp;
${LOOK}
in vec2 vUv; out vec4 o;
void main(){
  // the colour tile is uploaded premultiplied, so filtering never mixes in the black of the water; the coast is the
  // alpha = 0.5 line, antialiased over one device pixel: the same edge at every level and every magnification
  vec4 c = texture(uTex, vUv);
  float cov = clamp((c.a - .5) / max(fwidth(c.a), 1e-3) + .5, 0., 1.); if (cov <= 0.) discard;
  c.rgb /= max(c.a, 1e-3);
  vec4 m = uHasAdd == 1 ? texelFetch(uAdd, ivec2(vUv * vec2(textureSize(uAdd, 0))), 0) : vec4(0., 0., 0., 1.);
  uint fl = uint(m.g * 255. + .5), coll = uint(m.b * 255. + .5); float lit = 1.;
  float hasCount = 1.;
  if (uAddFmt == 1) { fl = (m.g > .5 ? 2u : 0u) | (m.b > .5 ? 1u : 0u); coll = 0u; hasCount = 0.; }   // baked-1: G new cluster, B holds arrivals, A land
  if (uAddFmt == 3) {     // baked-3 far-meta3 at half resolution: collection id nearest (land texels only), count and share
    ivec2 ts = textureSize(uAdd, 0); vec2 p = vUv * vec2(ts) - .5; ivec2 i0 = ivec2(floor(p)); vec2 fr = p - vec2(i0);
    float wsum = 0., g = 0., b = 0., best = -1.; uint cid = 0u;
    for (int k = 0; k < 4; k++) {        // bilinear over land texels only, so coasts do not fade into the water's zeros
      ivec2 o = ivec2(k & 1, k >> 1); vec4 t = texelFetch(uAdd, clamp(i0 + o, ivec2(0), ts - 1), 0);
      float wb = (o.x == 1 ? fr.x : 1. - fr.x) * (o.y == 1 ? fr.y : 1. - fr.y), land = step(.1, t.a);
      g += t.g * wb * land; b += t.b * wb * land; wsum += wb * land;
      if (land > 0. && wb > best) { best = wb; cid = uint(t.r * 255. + .5); }
    }
    vec4 f2 = texelFetch(uFlag, ivec2(vUv * vec2(textureSize(uFlag, 0))), 0);
    coll = cid; fl = uHasFlag == 1 ? (f2.g > .5 ? 2u : 0u) | (f2.b > .5 ? 1u : 0u) : 0u; m = wsum > 0. ? vec4(b / wsum, 0., 0., g / wsum) : vec4(0.);
  }
  if (uAddFmt == 2) {     // baked-2 far-meta: R collection, G log count, B arrival share; flags from far-add (G new cluster)
    vec4 f2 = texelFetch(uFlag, ivec2(vUv * vec2(textureSize(uFlag, 0))), 0);
    coll = uint(m.r * 255. + .5); fl = uHasFlag == 1 ? (f2.g > .5 ? 2u : 0u) | (f2.b > .5 ? 1u : 0u) : 0u; m = vec4(m.b, 0., 0., m.g);
  }
  // far out only tiles exist: with every collection selected, the stored share of all additions is exact per texel. With a
  // subset selected the tiles hold only the dominant collection, so a texel is lit when that one is selected: approximate,
  // a selected collection that is a minority in every texel (one picture here and there) is not shown far out, and is
  // exact again from the cell zoom (counts per cell)
  // presence-1: a texel is lit when any selected collection is present under it (exact for presence at every level)
  uint pm = 0u; if (uHasPres == 1) { vec4 pt = texelFetch(uPres, ivec2(vUv * vec2(textureSize(uPres, 0))), 0); pm = uint(pt.r * 255. + .5) | (uint(pt.g * 255. + .5) << 8); }
  if (uMode == 1 && uSubsetF == 1 && uHasPres == 1) lit = (pm & uPresMask) != 0u ? mix(uDim, 1., max(uAddR.z, .55)) : uDim; else
  if (uMode == 1) lit = uSubsetF == 1 ? (((uOn >> coll) & 1u) != 0u && coll != 0u ? mix(uDim, 1., max(uAddR.z, .55)) : uDim)
    : max(mix(uDim, 1., smoothstep(uAddR.x, uAddR.y, m.r)), (fl & 1u) != 0u ? mix(uDim, 1., max(uAddR.z, .3)) : 0.);
  if (uMode != 1 && ((uOn >> coll) & 1u) == 0u) lit = min(lit, uDim * .6);
  // a facet filter far out (maps too large to draw every cell): the share picture made by facet-worker.js over the land
  if (uFacet == 1) {
    vec2 su = (mix(uTileMap.xy, uTileMap.zw, vUv) - uShareBox.xy) * uShareBox.zw; vec2 t = texture(uShare, su).rg;
    float sh = (t.g > .02 && su.x >= 0. && su.y >= 0. && su.x <= 1. && su.y <= 1.) ? t.r / t.g : 0.;
    float sf = sh > .002 ? max(uFacRamp.y, smoothstep(.02, uFacRamp.x, sh)) : 0.; lit = mix(uDim, 1., (lit - uDim) / (1. - uDim) * sf);
  }
  // count on the shared scale where the tile carries it (far-meta), else a typical cell
  float cw = uHasAdd == 1 && hasCount > 0. ? cwOf(m.a) : .75;
  vec3 col = uTuned == 1 ? c.rgb : cellColour(c.rgb, cw);      // tuned tiles (design far-{mode}) are drawn as they are
  if (uMode != 0 || uFacet != 0 || lit < 1.) col = lighting(col, clamp((lit - uDim) / (1. - uDim), 0., 1.));
  // a timeline map far out: a texel exists as of the month its dominant collection arrived (new land is wholly one month's;
  // base land is the base's) and is lit when that month is the current one; the year so far also lights by the arrival
  // share at the latest month (far-meta B). The bake's timeline pyramid will replace this approximation.
  float tlA = 1.; vec3 c0 = col; float tg = uMode != 0 || uFacet != 0 ? clamp((lit - uDim) / (1. - uDim), 0., 1.) : 1.;      // the accent only where a filter leaves the texel lit
  if (uTLon == 1 && uHasTLt == 1) {
    // timeline-1 far tile: R birth, G the month with most arrivals, B the additions' final share (sqrt)
    vec4 tt = texelFetch(uTLt, ivec2(vUv * vec2(textureSize(uTLt, 0))), 0);
    float born = floor(tt.r * 255. + .5); int gm = int(tt.g * 255. + .5); float sh = tt.b * tt.b;
    tlA = clamp(uTLmf - born + 1., 0., 1.); if (tlA <= 0.) discard;
    float st = smoothstep(uTLR2.x, uTLR2.y, sh);
    if (uHasStr == 1) {
      // presence-1 strength: each month's few / some / many under the texel (its strongest cell), the cells' count rule in
      // three steps: this month in the accent, earlier months of the year in the quieter one; the year so far, the largest
      vec4 sv = texelFetch(uStr, ivec2(vUv * vec2(textureSize(uStr, 0))), 0); uint bits = uint(sv.r * 255. + .5) | (uint(sv.g * 255. + .5) << 8) | (uint(sv.b * 255. + .5) << 16);
      float sNow = 0., sPrev = 0.; for (int k = 1; k < 12; k++) { if (k > uTLm) break; float q = float((bits >> uint(2 * k)) & 3u); if (k == uTLm) sNow = q; else sPrev = max(sPrev, q); }
      float a1 = sNow > 0. ? .45 + .55 * (sNow - 1.) / 2. : 0., a0 = sPrev > 0. ? .45 + .55 * (sPrev - 1.) / 2. : 0.;
      if (uTLmode == 0) { col = mix(col, uTLacc2, .55 * a0); col = mix(col, uTLacc, .9 * a1); }
      else if (uTLmode == 1) col = mix(col, uTLacc, .9 * max(a0, a1));
    } else {
    if (uTLmode == 0) { if (gm == uTLm && uTLm >= 1) col = mix(col, uTLacc, .9 * max(st, .5)); else if (gm >= 1 && gm < uTLm) col = mix(col, uTLacc2, .55 * st); }
    else if (uTLmode == 1 && gm >= 1 && gm <= uTLm) col = mix(col, uTLacc, .9 * st);
    }
  } else if (uTLon == 1 && uHasAdd == 1) {
    float born = float(coll); tlA = clamp(uTLmf - born + 1., 0., 1.); if (tlA <= 0.) discard;
    if (uTLmode == 0) { if (int(coll) == uTLm && uTLm >= 1) col = mix(col, uTLacc, .9); else if (int(coll) >= 1 && int(coll) < uTLm) col = mix(col, uTLacc2, .5); }
    else if (int(coll) >= 1 && int(coll) <= uTLm) col = mix(col, uTLacc, .9);
    else if (uTLm == uTLlast) col = mix(col, uTLacc, .9 * smoothstep(uTLR2.x, uTLR2.y, m.r));
  }
  col = mix(c0, col, tg);
  if (uOut == 1) { o = vec4(vec3(uMode != 0 || uFacet != 0 || lit < 1. ? clamp((lit - uDim) / (1. - uDim), 0., 1.) : 1.), uAlpha * cov * tlA); return; }
  o = vec4(col, uAlpha * cov * tlA);
}`;

export function program(gl, vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s); gl.deleteShader(s);
  }
  gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const name = gl.getActiveUniform(p, i).name; u[name] = gl.getUniformLocation(p, name); }
  return { p, u, a: name => gl.getAttribLocation(p, name) };
}

export function createRenderer(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance' });
  if (!gl) throw new Error('This page needs WebGL2.');
  const farP = program(gl, FAR_VS, FAR_FS);
  const hexP = program(gl, HEX_VS, HEX_FS), lineP = program(gl, LINE_VS, LINE_FS), waterP = program(gl, WATER_VS, WATER_FS);
  const slineP = program(gl, SLINE_VS, SLINE_FS), coastP = program(gl, FAR_VS, COAST_FS), setP = program(gl, FAR_VS, SETFAR_FS);
  const quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const lineQuad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, lineQuad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, -1, 1, -1, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const unit = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, unit); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
  const waterVao = gl.createVertexArray(); gl.bindVertexArray(waterVao); gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.enableVertexAttribArray(waterP.a('a')); gl.vertexAttribPointer(waterP.a('a'), 2, gl.FLOAT, false, 0, 0);
  gl.bindVertexArray(null);

  let W = 1, H = 1, cam = { cx: 0, cy: 0, k: 1 }, O = [0, 0], outMode = 0;
  // alpha blending; in the offscreen passes (outMode) the target keeps colour premultiplied and alpha as coverage
  const blendOver = () => { gl.enable(gl.BLEND); if (outMode) gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA); else gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); };
  const R = { gl };
  R.resize = (w, h, ratio) => { W = w; H = h; canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); canvas.style.width = w + 'px'; canvas.style.height = h + 'px'; };
  R.setOrigin = o => { O = o; };

  // ---- instance sets for hexagons ---------------------------------------------------------------------------
  /** cells: { pos Float32Array(2n), col Uint8Array(4n), info Uint8Array(4n), qr Int16Array(2n), layer Int16Array(2n) } */
  R.hexSet = (d, n) => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.enableVertexAttribArray(hexP.a('a')); gl.vertexAttribPointer(hexP.a('a'), 2, gl.FLOAT, false, 0, 0);
    const bufs = {};
    const attr = (name, data, size, type, int, norm = false) => {
      const loc = hexP.a(name); if (loc < 0) return;
      const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, name === 'iLayer' || name === 'iLodS' || name === 'iFac' || name === 'iAdd' || name === 'iSet' || name.startsWith('iTL') ? gl.DYNAMIC_DRAW : gl.STATIC_DRAW);
      gl.enableVertexAttribArray(loc);
      if (int) gl.vertexAttribIPointer(loc, size, type, 0, 0); else gl.vertexAttribPointer(loc, size, type, norm, 0, 0);
      gl.vertexAttribDivisor(loc, 1); bufs[name] = { b, loc, size, type, int, norm, bytes: data.BYTES_PER_ELEMENT * size };
    };
    attr('iPos', d.pos, 2, gl.FLOAT, false);
    attr('iCol', d.col || new Uint8Array(n * 4), 4, gl.UNSIGNED_BYTE, false, true);
    attr('iInfo', d.info || new Uint8Array(n * 4), 4, gl.UNSIGNED_BYTE, true);
    attr('iQR', d.qr || new Int16Array(n * 2), 2, gl.SHORT, true);
    attr('iLayer', d.layer || new Int16Array(n * 2).fill(-1), 2, gl.SHORT, true);
    attr('iLodC', new Float32Array(n * 3).fill(1), 3, gl.FLOAT, false);
    attr('iLodS', new Int16Array(n * 2).fill(-1), 2, gl.SHORT, true);
    attr('iFac', d.fac || new Float32Array(n).fill(1), 1, gl.FLOAT, false);      // share of the cell's pictures in the facet range
    attr('iSet', d.set || new Uint8Array(n * 4).fill(255), 4, gl.UNSIGNED_BYTE, true);
    attr('iAdd', new Float32Array(n).fill(-1), 1, gl.FLOAT, false);      // the selected additions' share of the cell (-1: not known yet)
    for (const t of ['iTL0', 'iTL1', 'iTL2']) attr(t, new Uint16Array(n * 4), 4, gl.UNSIGNED_SHORT, true);      // works by month (timeline maps), zeros = no data      // colour by a set: dominant group (255 none), purity, isolated share, -
    gl.bindVertexArray(null);
    return { vao, n, bufs };
  };
  /** a level's own buffers for iLodC / iLodS (bound per draw) */
  R.lodBuffers = (centres, slots) => {
    const c = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, c); gl.bufferData(gl.ARRAY_BUFFER, centres, gl.STATIC_DRAW);
    const s = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, s); gl.bufferData(gl.ARRAY_BUFFER, slots, gl.DYNAMIC_DRAW);
    return { c, s };
  };
  R.updateLod = (lb, slots) => { gl.bindBuffer(gl.ARRAY_BUFFER, lb.s); gl.bufferSubData(gl.ARRAY_BUFFER, 0, slots); };
  R.updateAdd = (set, a) => { const b = set.bufs.iAdd; if (!b) return; gl.bindBuffer(gl.ARRAY_BUFFER, b.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, a); };
  R.updateTL = (set, parts) => { ['iTL0', 'iTL1', 'iTL2'].forEach((k, j) => { const b = set.bufs[k]; if (!b) return; gl.bindBuffer(gl.ARRAY_BUFFER, b.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, parts[j]); }); };
  /** the timeline uniforms, for cells and far tiles: t = null (off) or { m, mf, mode, last, r: [lo, hi], r2, acc, acc2 } */
  R.setTimeline = t => { for (const P of [hexP, farP]) { const u = P.u; gl.useProgram(P.p); gl.uniform1i(u.uTLon, t ? 1 : 0); if (!t) continue; gl.uniform1i(u.uTLm, t.m); gl.uniform1f(u.uTLmf, t.mf); gl.uniform1i(u.uTLmode, t.mode); if (u.uTLlast) gl.uniform1i(u.uTLlast, t.last); if (u.uTLR) gl.uniform2f(u.uTLR, ...t.r); gl.uniform2f(u.uTLR2, ...t.r2); gl.uniform3f(u.uTLacc, ...t.acc); gl.uniform3f(u.uTLacc2, ...t.acc2); } };
  R.updateSet = (set, data) => { const b = set.bufs.iSet; if (!b) return; gl.bindBuffer(gl.ARRAY_BUFFER, b.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); };
  R.updateFacet = (set, fac) => { const b = set.bufs.iFac; if (!b) return; gl.bindBuffer(gl.ARRAY_BUFFER, b.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, fac); };
  R.updateLayers = (set, layer) => { gl.bindBuffer(gl.ARRAY_BUFFER, set.bufs.iLayer.b); gl.bufferSubData(gl.ARRAY_BUFFER, 0, layer); };
  /** rebind instance attributes to start at instance `first` (WebGL2 has no base instance) */
  const rebase = (set, first, lod) => {
    for (const [name, b] of Object.entries(set.bufs)) {
      gl.bindBuffer(gl.ARRAY_BUFFER, lod && name === 'iLodC' ? lod.c : lod && name === 'iLodS' ? lod.s : b.b);
      if (b.int) gl.vertexAttribIPointer(b.loc, b.size, b.type, 0, first * b.bytes); else gl.vertexAttribPointer(b.loc, b.size, b.type, b.norm, 0, first * b.bytes);
    }
  };
  // sheet arrays
  R.sheetArray = (px, layers) => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.RGBA8, 16 * px, 16 * px, layers);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  /** rows y0 .. y0 + h of a sheet's bitmap into its layer (a large sheet goes in over a few frames: one 1536 px sheet in one
   *  call held the main thread for several ms, and a few arriving together dropped frames while panning) */
  R.putSheetRows = (t, layer, bitmap, y0, h) => {
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, t); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.pixelStorei(gl.UNPACK_SKIP_ROWS, y0);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, y0, layer, bitmap.width, h, 1, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
    gl.pixelStorei(gl.UNPACK_SKIP_ROWS, 0);
  };
  R.putSheet = (t, layer, bitmap) => {
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, t); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, layer, bitmap.width, bitmap.height, 1, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
  };
  const emptyArr = R.sheetArray(1, 1);
  // line sets
  R.lineSet = segs => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, lineQuad); gl.enableVertexAttribArray(lineP.a('a')); gl.vertexAttribPointer(lineP.a('a'), 2, gl.FLOAT, false, 0, 0);
    const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, segs, gl.STATIC_DRAW);
    const loc = lineP.a('iSeg'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(loc, 1);
    gl.bindVertexArray(null); return { vao, b, loc, n: segs.length / 4 };
  };
  // ---- drawing ----------------------------------------------------------------------------------------------
  /** the frame's look (themes/, resolved at this zoom by main.js): water, the colour rules and the cell treatments */
  let look = null;
  const setLookU = (P) => {
    const u = P.u, L = look; gl.useProgram(P.p);
    gl.uniform1i(u.uKind, L.kind); gl.uniform1f(u.uSat, L.sat); gl.uniform1f(u.uFloor, L.floor); gl.uniform1f(u.uCeil, L.ceil); gl.uniform1f(u.uTintMix, L.tintMix);
    gl.uniform1f(u.uFade, L.fade); gl.uniform1f(u.uLight, L.light); gl.uniform3f(u.uTint, ...L.tint); gl.uniform3f(u.uLandC, ...L.land);
    gl.uniform4fv(u['uRamp[0]'], L.ramp); gl.uniform1i(u.uNRamp, L.ramp.length / 4); gl.uniform3f(u.uCwS, ...L.cwS);
    gl.uniform1i(u.uHlStyle, L.hlStyle); gl.uniform1f(u.uHlDim, L.hlDim); gl.uniform1f(u.uGlow, L.glow); gl.uniform3f(u.uWash, ...L.wash); gl.uniform3f(u.uLit, ...L.lit);
  };
  R.setLook = L => {
    look = L; setLookU(hexP); setLookU(farP); setLookU(setP);
    const u = hexP.u; gl.useProgram(hexP.p);
    gl.uniform1f(u.uGap, L.gap); gl.uniform1f(u.uRad, L.rad); gl.uniform3f(u.uGapC, ...L.gapC);
    gl.uniform1f(u.uEdgeW, L.edgeW); gl.uniform1f(u.uEdgeA, L.edgeA); gl.uniform1f(u.uEdgeByD, L.edgeByD ? 1 : 0); gl.uniform3f(u.uEdgeC, ...L.edgeC);
    gl.uniform1f(u.uThumbA, L.thumbA); gl.uniform1f(u.uMat, L.mat); gl.uniform3f(u.uMatC, ...L.matC); gl.uniform1f(u.uTRad, L.trad); gl.uniform1f(u.uTSat, L.tsat);
    gl.uniform1f(u.uFrameW, L.frameW); gl.uniform1f(u.uFrameA, L.frameA); gl.uniform3f(u.uFrameC, ...L.frameC);
    gl.uniform1f(u.uPaleW, L.paleW); gl.uniform1f(u.uPaleA, L.paleA); gl.uniform3f(u.uPaleC, ...L.paleC); gl.uniform1f(u.uHlEdge, L.hlEdge);
  };
  /** colour by a set: palette (rgb 0..255 arrays per group), its VSUP tiers, ground groups, isolated groups (bitmasks),
   *  and whether the cells take the fill / the isolation. s = null: off */
  let sets = null;
  R.setSets = S => {
    sets = S; const pal = new Float32Array(36), mid = new Float32Array(36), low = new Float32Array(36);
    if (S) S.rgb.forEach((c, g) => { for (let j = 0; j < 3; j++) { pal[g * 3 + j] = c[j] / 255; mid[g * 3 + j] = S.mid[g][j] / 255; low[g * 3 + j] = S.low[g][j] / 255; } });
    for (const P of [hexP, setP, slineP]) {
      const u = P.u; gl.useProgram(P.p);
      if (u['uPal[0]']) gl.uniform3fv(u['uPal[0]'], pal); if (u['uMid[0]']) gl.uniform3fv(u['uMid[0]'], mid); if (u['uLow[0]']) gl.uniform3fv(u['uLow[0]'], low);
      gl.uniform1i(u.uG, S ? S.rgb.length : 0); gl.uniform1i(u.uOwnGround, S?.ownGround ? 1 : 0); gl.uniform1ui(u.uGround, S ? S.ground >>> 0 : 0); gl.uniform1ui(u.uIso, S?.iso ? S.iso >>> 0 : 0);
      if (S) { gl.uniform3f(u.uDimTo, ...S.dimTo); gl.uniform1f(u.uDimMix, S.dimMix); }
    }
    gl.useProgram(hexP.p); gl.uniform1i(hexP.u.uSetFill, S?.fill ? 1 : 0); gl.uniform1i(hexP.u.uSetIso, S?.iso ? 1 : 0);
  };
  /** a set's outline segments: segs f32 (x0, y0, x1, y1 rel. O), groups u8 */
  R.setLineSet = (segs, groups) => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, lineQuad); gl.enableVertexAttribArray(slineP.a('a')); gl.vertexAttribPointer(slineP.a('a'), 2, gl.FLOAT, false, 0, 0);
    const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, segs, gl.STATIC_DRAW);
    let loc = slineP.a('iSeg'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 4, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(loc, 1);
    const g = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, g); gl.bufferData(gl.ARRAY_BUFFER, groups, gl.STATIC_DRAW);
    loc = slineP.a('iG'); gl.enableVertexAttribArray(loc); gl.vertexAttribIPointer(loc, 1, gl.UNSIGNED_BYTE, 0, 0); gl.vertexAttribDivisor(loc, 1);
    gl.bindVertexArray(null); return { vao, b, g, n: segs.length / 4 };
  };
  R.dropSetLines = s => { if (!s) return; gl.deleteBuffer(s.b); gl.deleteBuffer(s.g); gl.deleteVertexArray(s.vao); };
  /** draw a set's outlines: width and inward shift (px), casing [r, g, b, a] or null (each group's colour), alpha */
  R.setLines = (set, width, shift, casing, alpha) => {
    if (!set?.n || alpha <= 0.01) return;
    gl.useProgram(slineP.p); gl.bindVertexArray(set.vao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const u = slineP.u; gl.uniform3f(u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(u.uView, W, H); gl.uniform1f(u.uW, width); gl.uniform1f(u.uShift, shift);
    gl.uniform4f(u.uCasing, ...(casing || [0, 0, 0, 0])); gl.uniform1f(u.uAlpha, alpha);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n);
  };
  /** coast contours over the tile at map rect r: o = { cd: [distances], ca: [alphas], band, col: [r, g, b], enc: [coast_v, water_max, land_max], width (CSS px), dpr } */
  R.coastTile = (tex, r, o) => {
    gl.useProgram(coastP.p); gl.bindVertexArray(coastVao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const u = coastP.u; gl.uniform4f(u.uRect, ...R.rel(...r)); gl.uniform2f(u.uView, W, H);
    const cd = new Float32Array(13), ca = new Float32Array(13); o.cd.forEach((d, i) => { cd[i] = d; ca[i] = o.ca[i]; });
    gl.uniform1fv(u['uCD[0]'], cd); gl.uniform1fv(u['uCA[0]'], ca); gl.uniform1i(u.uN, o.cd.length); gl.uniform1i(u.uBand, o.band ? 1 : 0);
    gl.uniform3f(u.uCol, ...o.col); gl.uniform3f(u.uEnc, ...o.enc); gl.uniform1f(u.uWd, o.width * o.dpr);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(u.uTex, 0);
    gl.uniform1i(u.uHasBirth, o.birth ? 1 : 0); gl.uniform1f(u.uBirthMax, o.birthMax ?? 255); if (o.birth) { gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, o.birth); gl.uniform1i(u.uBirth, 1); }
    gl.uniform1i(u.uHasBase, o.base ? 1 : 0); if (o.base) { gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, o.base); gl.uniform1i(u.uBase, 2); }
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  /** a set's far tile at map rect r: o = { fill, line, lineW (CSS px), dpr, alpha } */
  R.setTile = (tex, r, o) => {
    gl.useProgram(setP.p); gl.bindVertexArray(setVao); blendOver();
    const u = setP.u; gl.uniform4f(u.uRect, ...R.rel(...r)); gl.uniform2f(u.uView, W, H);
    gl.uniform1i(u.uFill, o.fill ? 1 : 0); gl.uniform1i(u.uLine, o.line ? 1 : 0); gl.uniform1f(u.uLineW, o.lineW); gl.uniform1f(u.uDpr, o.dpr); gl.uniform1f(u.uAlpha, o.alpha ?? 1);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(u.uSet, 0);
    gl.uniform1i(u.uHasPres, o.pres ? 1 : 0); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, o.pres || tex); gl.uniform1i(u.uPres, 1);
    if (o.multiply) gl.blendFunc(gl.DST_COLOR, gl.ZERO);      // the lit picture: an isolation multiplies what the filters left
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  /** what the hex, far and set programs write (uOut, see LOOK) */
  R.setOut = n => { outMode = n; for (const P of [hexP, farP, setP]) { gl.useProgram(P.p); gl.uniform1i(P.u.uOut, n); } };
  /** draw into a framebuffer of w x h px (CSS px = device px) instead of the canvas; null: back to the canvas */
  let saved = null;
  R.target = t => {
    if (t && !saved) { saved = { W, H }; W = t.w; H = t.h; gl.bindFramebuffer(gl.FRAMEBUFFER, t.fbo); gl.viewport(0, 0, t.w, t.h); }
    else if (!t && saved) { W = saved.W; H = saved.H; saved = null; gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, canvas.width, canvas.height); }
  };
  /** an RGBA8 render target (texture + framebuffer), linear filtered */
  R.renderTarget = (w, h) => {
    const tex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, w, h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const fbo = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return { tex, fbo, w, h };
  };
  R.dropTarget = t => { if (!t) return; gl.deleteFramebuffer(t.fbo); gl.deleteTexture(t.tex); };
  R.clear = (r, g, b, a) => { gl.clearColor(r, g, b, a); gl.clear(gl.COLOR_BUFFER_BIT); };
  R.begin = (c, L) => {
    cam = c; if (saved) gl.viewport(0, 0, W, H); else gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
    if (L) R.setLook(L);
    const wl = look || { water: [0.075, 0.105, 0.13], grid: [0, 0, 0, 0], gridU: [1, 0], ticks: 0 };
    gl.useProgram(waterP.p); gl.bindVertexArray(waterVao);
    gl.uniform3f(waterP.u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(waterP.u.uView, W, H); gl.uniform2f(waterP.u.uO, O[0], O[1]);
    gl.uniform3f(waterP.u.uCol, ...wl.water); gl.uniform4f(waterP.u.uGrid, ...wl.grid); gl.uniform2f(waterP.u.uGridU, ...wl.gridU); gl.uniform1i(waterP.u.uTicks, wl.ticks);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  R.rel = (x0, y0, x1, y1) => [(x0 - cam.cx) * cam.k, (y0 - cam.cy) * cam.k, (x1 - cam.cx) * cam.k, (y1 - cam.cy) * cam.k];
  /** draw a hex set; runs = null (all) or [[first, count], ...]; o = { land, mode, on, dim, inset, thumb, t32, t96 } */
  const beginHexes = o => {
    gl.useProgram(hexP.p);
    if (((o.alpha ?? 1) < 1 || o.blend) && !outMode) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); } else gl.disable(gl.BLEND);
    const u = hexP.u;
    gl.uniform3f(u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(u.uView, W, H);
    gl.uniform1i(u.uLand, o.land ? 1 : 0); gl.uniform1i(u.uMode, o.mode | 0); gl.uniform1i(u.uFacet, o.facet ? 1 : 0); gl.uniform2f(u.uFacRamp, o.facRamp?.[0] ?? .2, o.facRamp?.[1] ?? .35); gl.uniform1ui(u.uOn, (o.on ?? 0xFFFFFFFF) >>> 0);
    gl.uniform1f(u.uDim, o.dim ?? .25); gl.uniform1i(u.uThumb, o.thumb | 0); gl.uniform1i(u.uSubset, o.subset ? 1 : 0); gl.uniform3f(u.uAddR, ...(o.addRamp || [0.02, 0.2, 0.55]));
    gl.uniform3i(u.uSel, 0, 0, 0); gl.uniform1f(u.uK, cam.k); gl.uniform1f(u.uLodScale, o.lodScale || 1); gl.uniform1f(u.uMinPx, o.minPx || 0); gl.uniform1f(u.uAlpha, o.alpha ?? 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.tl || emptyArr); gl.uniform1i(u.uTL, 2);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.t32 || emptyArr); gl.uniform1i(u.uT32, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D_ARRAY, o.t96 || emptyArr); gl.uniform1i(u.uT96, 1);
  };
  // Whole blocks already have their zero-offset attributes in the VAO. Share all uniforms per pass.
  R.hexBlocks = (blocks, o) => {
    if (!blocks.length) return;
    beginHexes(o);
    for (const { set } of blocks) {
      gl.bindVertexArray(set.vao);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n);
    }
  };
  R.hexes = (set, runs, o) => {
    beginHexes(o); gl.bindVertexArray(set.vao);
    if (!runs) { if (o.lod) rebase(set, 0, o.lod); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n); }
    else for (const [first, n] of runs) { rebase(set, first, o.lod); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n); }
    if (o.lod || runs) rebase(set, 0);
  };
  R.lines = (set, runs, width, color) => {
    if (!set.n || color[3] <= 0.01) return;
    gl.useProgram(lineP.p); gl.bindVertexArray(set.vao); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniform3f(lineP.u.uCam, cam.cx - O[0], cam.cy - O[1], cam.k); gl.uniform2f(lineP.u.uView, W, H); gl.uniform1f(lineP.u.uW, width); gl.uniform4f(lineP.u.uColor, ...color);
    gl.bindBuffer(gl.ARRAY_BUFFER, set.b);
    if (!runs) { gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, set.n); return; }
    for (const [first, n] of runs) { if (!n) continue; gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, first * 16); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, n); }
    gl.vertexAttribPointer(set.loc, 4, gl.FLOAT, false, 0, 0);
  };
  // far tiles
  const farVao = gl.createVertexArray(); gl.bindVertexArray(farVao); gl.bindBuffer(gl.ARRAY_BUFFER, unit);
  gl.enableVertexAttribArray(farP.a('a')); gl.vertexAttribPointer(farP.a('a'), 2, gl.FLOAT, false, 0, 0); gl.bindVertexArray(null);
  const quadVao = P => { const v = gl.createVertexArray(); gl.bindVertexArray(v); gl.bindBuffer(gl.ARRAY_BUFFER, unit); gl.enableVertexAttribArray(P.a('a')); gl.vertexAttribPointer(P.a('a'), 2, gl.FLOAT, false, 0, 0); gl.bindVertexArray(null); return v; };
  const coastVao = quadVao(coastP), setVao = quadVao(setP);
  R.tileTex = (bm, nearest) => {
    // colour tiles premultiplied (linear filtering and mipmaps then keep coasts clean); data tiles exact, nearest
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, !nearest);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, bm); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    const f = nearest ? gl.NEAREST : gl.LINEAR;
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, nearest ? gl.NEAREST : gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, f);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (!nearest) gl.generateMipmap(gl.TEXTURE_2D);
    return t;
  };
  R.dropTex = t => t && gl.deleteTexture(t);
  /** the far view's facet share picture: RG8 (share x weight, weight), linear */
  R.shareTex = (data, size) => {
    const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG8, size, size, 0, gl.RG, gl.UNSIGNED_BYTE, data); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 4);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return t;
  };
  /** a far tile over map rect r = [x0, y0, x1, y1] (absolute map units; made camera-relative here in doubles) */
  R.farTile = (tex, add, r, o, flag) => {
    gl.useProgram(farP.p); gl.bindVertexArray(farVao); blendOver();
    const u = farP.u; gl.uniform4f(u.uRect, ...R.rel(...r)); gl.uniform2f(u.uView, W, H);
    gl.uniform1i(u.uMode, o.mode | 0); gl.uniform1ui(u.uOn, (o.on ?? 0xFFFFFFFF) >>> 0); gl.uniform1f(u.uDim, o.dim ?? .25);
    gl.uniform1f(u.uAlpha, o.alpha ?? 1); gl.uniform1i(u.uHasAdd, add ? 1 : 0); gl.uniform1i(u.uHasFlag, flag ? 1 : 0); gl.uniform1i(u.uTuned, o.tuned ? 1 : 0); gl.uniform1i(u.uSubsetF, o.subset ? 1 : 0); gl.uniform1i(u.uHasTLt, o.tlt ? 1 : 0); if (o.tlt) { gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, o.tlt); gl.uniform1i(u.uTLt, 4); } gl.uniform3f(u.uAddR, ...(o.addRamp || [0.02, 0.2, 0.55])); gl.uniform1i(u.uAddFmt, o.addFormat | 0);
    const sh = o.share; gl.uniform1i(u.uFacet, sh ? 1 : 0); gl.uniform2f(u.uFacRamp, o.facRamp?.[0] ?? .2, o.facRamp?.[1] ?? .35); gl.uniform1i(u.uShare, sh ? 3 : 0);
    if (sh) { gl.uniform4f(u.uTileMap, r[0], r[1], r[2], r[3]); gl.uniform4f(u.uShareBox, sh.box[0], sh.box[1], 1 / (sh.box[2] - sh.box[0]), 1 / (sh.box[3] - sh.box[1])); gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, sh.tex); }
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(u.uTex, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, add || tex); gl.uniform1i(u.uAdd, 1);
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, flag || add || tex); gl.uniform1i(u.uFlag, 2);
    gl.uniform1i(u.uHasPres, o.pres ? 1 : 0); gl.uniform1ui(u.uPresMask, (o.presMask ?? 0) >>> 0); gl.activeTexture(gl.TEXTURE5); gl.bindTexture(gl.TEXTURE_2D, o.pres || tex); gl.uniform1i(u.uPres, 5);
    gl.uniform1i(u.uHasStr, o.str ? 1 : 0); gl.activeTexture(gl.TEXTURE6); gl.bindTexture(gl.TEXTURE_2D, o.str || tex); gl.uniform1i(u.uStr, 6);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  R.dropSet = set => { if (!set) return; for (const b of Object.values(set.bufs || {})) gl.deleteBuffer(b.b); gl.deleteVertexArray(set.vao); };
  R.dropLines = set => { if (!set) return; gl.deleteBuffer(set.b); gl.deleteVertexArray(set.vao); };
  R.dropLod = lb => { if (!lb) return; gl.deleteBuffer(lb.c); gl.deleteBuffer(lb.s); };
  R.maxLayers = gl.getParameter(gl.MAX_ARRAY_TEXTURE_LAYERS);
  R.maxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  return R;
}
