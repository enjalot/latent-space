/** Loader for the render-lab BL test worlds (gsv:/data2/hunt-lab/render/bl-test, see its README).
 *  Real prototypes will read the grid / cluster agents' bundles instead; the item shape is the same. */
import { loadAtlas } from './thumb-atlas.js';

export const TEST_DATA = '/hunt-lab/data/render/bl-test/';

/** @returns {Promise<{world, items, atlas, interiorUrl(item)}>}  track: 'cube' | 'cluster' */
export async function loadTestWorld(track = 'cluster', { variant = 'same-density-n4', renderer = null, format = 'webp', base = TEST_DATA } = {}) {
  const world = await (await fetch(`${base}world-${track}.json`)).json();
  const atlas = await loadAtlas(base + world.atlases[variant], { renderer, format });
  return { world, items: world.containers, atlas, interiorUrl: item => base + item.interior };
}
