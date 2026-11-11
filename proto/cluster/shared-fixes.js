/** shared-fixes (copied from proto/grid/shared-fixes.js so the two prototypes patch the shared shaders the same way): local workarounds for two shader problems in proto/shared (which this prototype must not edit).
 *  Both are written up in SHARED-NOTES.md with the one-line fix for the shared files. Delete this file when
 *  the shared shaders are fixed.
 *
 *  1. Tile index as an interpolated varying. `vTile` carries the atlas tile number as a float varying. Perspective
 *     interpolation of a constant is not exact, so tile 320 can arrive as 319.99997; `mod(block, uCols)` then
 *     lands on column 19.99997 instead of 0 and those pixels sample another block's pictures. It shows as speckle
 *     over every block (or leaf) whose tile index is a multiple of the atlas column count. Fix: round it.
 *  2. Fresnel `pow(1. - max(dot(N, V), 0.), k)`: dot(N, V) can exceed 1 by rounding on a face seen head-on, and
 *     pow of a negative base is undefined (NaN on many GPUs). Fix: clamp the base. */
export function patchSharedMaterial(material) {
  const tag = 'varying float vTileRaw';
  if (material.fragmentShader.includes(tag)) return material;
  const rename = src => src.replace(/(varying [^;]*\b)vTile\b/, '$1vTileRaw');
  if (!/(varying [^;]*\b)vTile\b/.test(material.fragmentShader) || !material.vertexShader.includes('vTile = aTile')) {
    console.warn('shared-fixes: shader layout changed, tile-index fix not applied'); return material;
  }
  material.vertexShader = rename(material.vertexShader).replace('vTile = aTile', 'vTileRaw = aTile');
  material.fragmentShader = rename(material.fragmentShader).replace(/(varying [^;]*\bvTileRaw\b[^;]*;)/, '$1\n#define vTile floor(vTileRaw + .5)\n')
    .replaceAll('1. - max(dot(N, V), 0.)', 'clamp(1. - dot(N, V), 0., 1.)');
  material.needsUpdate = true;
  return material;
}
