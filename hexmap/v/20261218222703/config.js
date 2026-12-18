/** Public build (65fbcc4, hexmap releases hexmap-20261207a, hexmap-20261217a, hexmap-20261207b, hexmap-20261216c, hexmap-20261207d, hexmap-20261213a, hexmap-20261216b, shufflesnap shufflesnap-20261213a, shufflesnap-20261217a). Written by deploy/build-pages.sh. */
export default {
  dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207a/hexmap/',
  shuffleRoot: 'https://assets.latent.download/hunt/shufflesnap-20261213a/',
  maps: [
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },      // first in the chooser (owner, 2026-12-07); defaultMap still opens MONET
    { id: 'newspapers1m', label: 'Newspaper Photos 1.21M', note: 'Europeana & Digital Commonwealth 1890–1969', bundle: 'newspapers1m', noun: ['photo', 'photos'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261217a/hexmap/', shuffleRoot: 'https://assets.latent.download/hunt/shufflesnap-20261217a/' },      // second in the chooser by size (owner, 2026-12-17)
    { id: 'monet104', label: 'MONET + 8 collections', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'openalex', label: 'OpenAlex', note: 'updated monthly', bundle: '2026-11', noun: ['work', 'works'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207b/hexmap/' },      // OpenAlex Live, month by month (listed, owner 2026-12-07)
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207d/hexmap/' },      // listed (owner, 2026-12-10)
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m-names-v3', noun: ['clip', 'clips'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261213a/hexmap/' },      // listed (owner, 2026-12-10)
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261207d/hexmap/' },      // listed (owner, 2026-12-15)
    { id: 'atlantic1b', label: 'Atlantic-CC 1.06B', note: 'Common Crawl 2013–2026 + eval overlap', bundle: 'atlantic1b', noun: ['document', 'documents'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261216b/hexmap/' },      // listed (owner, 2026-12-16)
    { id: 'fineweb', label: 'FineWeb 2.17B', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'], dataRoot: 'https://assets.latent.download/hunt/hexmap-20261216c/hexmap/' },      // listed whole, no steps toggle (owner, 2026-12-16)
  ],
  defaultMap: 'monet104',
  world3dUrl: '../world3d/',
  homeUrl: '../',
  rewrite: [['/hunt-lab/data/monet-thumbs128/', 'https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/']],
};
