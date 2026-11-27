/** Font atlas loader. An atlas is two files made by tools/bake_atlas.py: <stem>.json (metrics, glyph boxes, pair kerning)
 *  and <stem>.png (a multi-channel signed distance field: RGB = msdfgen's three-channel field, which keeps corners sharp;
 *  A = the true distance, which is smooth and is what outlines, halos and the edge-width estimate use).
 *  The PNG is uploaded as-is: no colour conversion, no premultiplied alpha, no mipmaps, linear filtering. */
import * as THREE from 'three';

export const GLYPH_ROW = 128;          // glyphs per row of the glyph table texture (2 texels each)

/** @returns font = { name, texture, w, h, size, range, ascender, descender, lineHeight, capHeight, xHeight,
 *    glyphs: Map(code point -> { i, cp, advance, l, b, r, t, u0, v0, u1, v1, ink }), kern: Map(cp1 * 0x110000 + cp2 -> ems),
 *    missing (the glyph drawn for a character the atlas lacks: U+25A1 white square), table (THREE.DataTexture), count } */
export async function loadFontAtlas(jsonUrl, { imageUrl = jsonUrl.replace(/\.json$/, '.png'), mipmaps = false, anisotropy = 1 } = {}) {
  const [j, bitmap] = await Promise.all([
    fetch(jsonUrl).then(r => { if (!r.ok) throw new Error(`${jsonUrl}: HTTP ${r.status}`); return r.json(); }),
    fetch(imageUrl).then(r => { if (!r.ok) throw new Error(`${imageUrl}: HTTP ${r.status}`); return r.blob(); })
      .then(b => createImageBitmap(b, { premultiplyAlpha: 'none', colorSpaceConversion: 'none', imageOrientation: 'none' })),
  ]);
  const texture = new THREE.Texture(bitmap);
  texture.flipY = false; texture.premultiplyAlpha = false; texture.colorSpace = THREE.NoColorSpace;
  texture.generateMipmaps = mipmaps; texture.minFilter = mipmaps ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; texture.magFilter = THREE.LinearFilter;
  texture.anisotropy = anisotropy; texture.needsUpdate = true;
  return fontFromJson(j, texture);
}

export function fontFromJson(j, texture) {
  const G = j.glyphs, count = G.length / 10, glyphs = new Map();
  const rows = Math.ceil(count / GLYPH_ROW), data = new Float32Array(rows * GLYPH_ROW * 2 * 4);
  for (let i = 0; i < count; i++) {
    const [cp, advance, l, b, r, t, u0, v0, u1, v1] = G.slice(i * 10, i * 10 + 10);
    glyphs.set(cp, { i, cp, advance, l, b, r, t, u0, v0, u1, v1, ink: r > l });
    data.set([l, b, r, t, u0, v0, u1, v1], i * 8);
  }
  const table = new THREE.DataTexture(data, GLYPH_ROW * 2, rows, THREE.RGBAFormat, THREE.FloatType);
  table.minFilter = table.magFilter = THREE.NearestFilter; table.needsUpdate = true;
  const kern = new Map(); for (let k = 0; k < j.kerning.length; k += 3) kern.set(j.kerning[k] * 0x110000 + j.kerning[k + 1], j.kerning[k + 2]);
  return { name: j.name, type: j.type, texture, table, count, w: j.w, h: j.h, size: j.size, range: j.range, ascender: j.ascender, descender: j.descender, lineHeight: j.lineHeight,
    capHeight: j.capHeight, xHeight: j.xHeight, pngBytes: j.pngBytes, sources: j.sources, glyphs, kern, missing: glyphs.get(0x25A1) || glyphs.get(0x3F), space: glyphs.get(0x20)?.advance ?? 0.28 };
}
