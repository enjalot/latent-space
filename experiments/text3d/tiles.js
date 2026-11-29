/** tiles (text worlds): what is left of visualizer/world3d/tiles.js when a world has no pictures. No picture tiers, no KTX2.
 *  Kept as a module so ship.js and top.js import the same names as in the picture prototype.
 *    TIER        'text': the world's stored spaced layout (top.json tilesLayout) is used, and gzip copies are preferred
 *    fetchGz     fetch `url.gz` (decompressed in the page; the LAN server sends no Content-Encoding), else `url` */
export const TIER = 'text';
export const tierConfig = { label: 'text', sharp: 0, signs: 0, shipModel: true };
export async function fetchGz(url) {
  if (typeof DecompressionStream !== 'undefined') {
    const r = await fetch(url + '.gz').catch(() => null);
    if (r && r.ok) return new Response(r.body.pipeThrough(new DecompressionStream('gzip')));
  }
  return fetch(url);
}
