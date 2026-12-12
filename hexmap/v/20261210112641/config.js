/** Public build (925b308, hexmap releases hexmap-20261207a, hexmap-20261207b, hexmap-20261207c, hexmap-20261207d). Written by deploy/build-pages.sh. */
export default {
  dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207a/hexmap/',
  maps: [
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },      // first in the chooser (owner, 2026-12-07); defaultMap still opens MONET
    { id: 'monet104', label: 'MONET + 8 collections', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'openalex', label: 'OpenAlex', note: 'updated monthly', bundle: '2026-11', noun: ['work', 'works'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207b/hexmap/' },      // OpenAlex Live, month by month (listed, owner 2026-12-07)
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207d/hexmap/' },      // listed (owner, 2026-12-10)
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m', noun: ['clip', 'clips'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207d/hexmap/' },      // listed (owner, 2026-12-10)
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207d/hexmap/',
      hidden: true },      // Re-LAION: hidden until the owner says to list them
    { id: 'fineweb', label: 'FineWeb + OpenAlex 2.17B', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207c/hexmap/',
      toggle: [{ bundle: 'fineweb1b', label: 'FineWeb 1.01B' }, { bundle: 'fineweb1b-plus-openalex', label: '+ OpenAlex 125M' }, { bundle: 'fineweb2b-plus-openalex', label: '+ FineWeb 1.03B more' }],
      hidden: true },      // FineWeb 1.01B / 1.14B / 2.17B: hidden from the index, live by link (owner, 2026-12-06)
  ],
  defaultMap: 'monet104',
  world3dUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', 'https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/']],
};
