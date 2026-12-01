/** Public build (88b29df, hexmap release hexmap-20261130a). Written by deploy/build-pages.sh. */
export default {
  dataRoot: 'https://assets.latent.download/hunt/hexmap-20261130a/hexmap/',
  maps: [
    { id: 'monet104', label: 'MONET 103.6M', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },
    { id: 'openalex', label: 'OpenAlex 125.1M', bundle: 'openalex125m', noun: ['work', 'works'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261130b/hexmap/' },      // a text map in its own release: no pictures, no 3D world
  ],
  defaultMap: 'monet104',
  world3dUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', 'https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/']],
};
