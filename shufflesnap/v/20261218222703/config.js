/** Public build (65fbcc4, shufflesnap release shufflesnap-20261213a, hexmap release hexmap-20261207a). Written by deploy/build-pages.sh. */
export default {
  dataBase: 'https://assets.latent.download/hunt/shufflesnap-20261213a/shufflesnap/tiled',
  hexDataBase: 'https://assets.latent.download/hunt/hexmap-20261207a/hexmap',
  hexmapUrl: '../hexmap/',
  homeUrl: '../',
  articleUrl: 'https://shufflesnap.lab.enjalot.org/',
  defaultMap: 'monet104m',
  rewrite: [
    ['/hunt-lab/data/monet-thumbs128/', 'https://assets.latent.download/monet/thumbs/full-128-20260908a/shards/'],
    ['/hunt-lab/data/hexmap/stores/shared/newspapers1m-256/', 'https://assets.latent.download/hunt/hexmap-20261217a/hexmap/stores/shared/newspapers1m-256/'],
    ['/hunt-lab/data/hexmap/', 'https://assets.latent.download/hunt/hexmap-20261207a/hexmap/'],
  ],
  maps: [
    { id: 'monet104m', label: 'MONET 104M', subtitle: '103.5M photos · full pyramid', kind: 'items', maxTilePx: 128, hexmapId: 'monet104', hexBundle: 'monet104-base', hexBundleParam: 'monet104-base', noun: ['photo', 'photos'] },
    { id: 'newspapers1m-all', label: 'Newspaper Photos 1.21M', subtitle: '1.21M photos · full pyramid', kind: 'items', maxTilePx: 256, dataBase: 'https://assets.latent.download/hunt/shufflesnap-20261217a/shufflesnap/tiled', hexDataBase: 'https://assets.latent.download/hunt/hexmap-20261217a/hexmap', hexmapId: 'newspapers1m', hexBundle: 'newspapers1m', hexBundleParam: 'newspapers1m', noun: ['photo', 'photos'] },
    { id: 'bl1m-all', label: 'British Library 1M', subtitle: '1.08M photos · full pyramid', kind: 'items', maxTilePx: 256, hexmapId: 'bl1m', hexBundle: 'bl1m', hexBundleParam: 'bl1m', noun: ['photo', 'photos'] },
    { id: 'treeoflife233m', label: 'TreeOfLife 233M', subtitle: '903K cells with photos', kind: 'cells', maxTilePx: 256, hexmapId: 'treeoflife', hexBundle: 'treeoflife233m', hexBundleParam: 'treeoflife233m', noun: ['organism', 'organisms'] },
    { id: 'relaion514m', label: 'Re-LAION 514M', subtitle: '1.98M cells with photos · 2,400 regions', kind: 'cells', maxTilePx: 256, hexmapId: 'relaion', hexBundle: 'relaion514m', hexBundleParam: 'relaion514m', noun: ['photo', 'photos'] },
  ],
};
