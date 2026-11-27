/** The field shader: GLSL shared by every material that draws from a font atlas.
 *
 *  Antialiasing. A distance field stores, per texel, how far that texel is from the outline (in atlas texels, after
 *  scaling by the field's range). To turn distance into coverage the shader has to know how many texels one screen pixel
 *  spans ACROSS THE EDGE. Three ways, selectable with uAA so they can be compared:
 *    0  fixed    a constant soft band in field units. The classic mistake: right at one size only.
 *    1  uniform  msdfgen's rule: one number per pixel, the mean of the texel footprint in x and y, with a floor of one
 *                pixel of range. Right when the text faces you; too soft along one axis when it is turned away.
 *    2  slanted  the screen-space slope of the TRUE distance (alpha channel) at this pixel, kept between the smallest and
 *                largest stretch of the texel-to-screen map: the edge is one pixel wide in whichever direction it runs.
 *                Sharper uprights on turned text, but with one tap it aliases; measured, it reads no better than rule 1
 *                (studies/text/render/README.md), so rule 1 is the default.
 *  uTaps (1, 4 or 16) averages that many taps inside the pixel footprint (a rotated grid). At small sizes and on turned
 *  surfaces one pixel covers several atlas texels and a single tap skips over thin strokes; four taps is the measured fix
 *  and the default (mipmaps are not: averaged multi-channel fields are no longer fields).
 *
 *  Legibility terms: uGamma (alpha' = alpha^(1/gamma): the canvas blends in sRGB, which thins light text on dark; about
 *  1.4 gives it back), a per-string weight shift vBias (in texels: moves the outline out or in), and a halo from the
 *  true distance. */
export const FIELD_GLSL = /* glsl */`
uniform sampler2D uAtlas; uniform vec2 uAtlasSize; uniform float uRange, uAA, uTaps, uGamma, uChannel, uSharp;
float tlMedian(vec3 c) { return max(min(c.r, c.g), min(max(c.r, c.g), c.b)); }
/** x: the sharp (multi-channel) distance, y: the true distance; both in atlas texels, positive inside the glyph.
 *  uChannel 1 forces the single-channel field for both (what a runtime single-channel generator gives you). */
vec2 tlField(vec2 uv) { vec4 s = texture2D(uAtlas, uv); float t = s.a; float m = mix(tlMedian(s.rgb), t, uChannel); return (vec2(m, t) - .5) * uRange; }
/** smallest and largest stretch (texels per screen pixel) of the map from screen to atlas at this pixel */
vec2 tlStretch(vec2 dx, vec2 dy) { float a = dot(dx, dx) + dot(dy, dy), d = dx.x * dy.y - dx.y * dy.x, r = sqrt(max(a * a - 4. * d * d, 0.)); return sqrt(max(vec2(a - r, a + r) * .5, 1e-12)); }
/** texels of distance per screen pixel across the edge nearest this pixel */
float tlEdgeWidth(vec2 uvpx, float trueDist) {
  vec2 dx = dFdx(uvpx), dy = dFdy(uvpx);
  if (uAA < .5) return uRange * .18;
  if (uAA < 1.5) { vec2 f = abs(dx) + abs(dy); return min(1. / (.5 * (1. / f.x + 1. / f.y)), uRange); }
  vec2 s = tlStretch(dx, dy); float g = length(vec2(dFdx(trueDist), dFdy(trueDist)));
  return min(clamp(g, s.x * .8, s.y * 1.2), uRange);
}
/** x: coverage of the glyph, y: coverage of the glyph grown by halo texels. bias moves the outline (texels, + is bolder). */
vec2 tlCoverage(vec2 uv, float bias, float halo) {
  vec2 uvpx = uv * uAtlasSize, f = tlField(uv); float w = tlEdgeWidth(uvpx, f.y) / uSharp;
  vec2 c;
  if (uTaps < 1.5) c = clamp((vec2(f.x, f.y + halo) + bias) / w + .5, 0., 1.);
  else {
    vec2 dx = dFdx(uv), dy = dFdy(uv); c = vec2(0.); float ws = w * (uTaps < 4.5 ? .5 : .3);
    if (uTaps < 4.5) {
      for (int i = 0; i < 4; i++) { vec2 o = i == 0 ? vec2(.125, .375) : i == 1 ? vec2(-.375, .125) : i == 2 ? vec2(.375, -.125) : vec2(-.125, -.375);
        vec2 g = tlField(uv + dx * o.x + dy * o.y); c += clamp((vec2(g.x, g.y + halo) + bias) / ws + .5, 0., 1.); }
      c *= .25;
    } else {
      for (int i = 0; i < 16; i++) { vec2 o = (vec2(float(i - (i / 4) * 4), float(i / 4)) + .5) / 4. - .5;
        vec2 g = tlField(uv + dx * o.x + dy * o.y); c += clamp((vec2(g.x, g.y + halo) + bias) / ws + .5, 0., 1.); }
      c *= .0625;
    }
  }
  return pow(c, vec2(1. / uGamma));
}
`;

/** uniforms every field material needs; spread into your own */
export function fieldUniforms(font) {
  return { uAtlas: { value: font.texture }, uAtlasSize: { value: [font.w, font.h] }, uRange: { value: font.range },
    uAA: { value: 1 }, uTaps: { value: 4 }, uGamma: { value: 1 }, uChannel: { value: 0 }, uSharp: { value: 1 } };
}
