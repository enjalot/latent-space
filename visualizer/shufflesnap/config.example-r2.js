/** Example public/R2 configuration for visualizer/shufflesnap.
 *  Copy to config.js (or pass to visualizer/shufflesnap/deploy.sh) with your R2/S3 URLs. */
const ASSETS = 'https://assets.latent.download';
const SNAP_RELEASE = 'shufflesnap-YYYYMMDDa';
const HEX_RELEASE = 'hexmap-20261207a';
const MONET_THUMBS = `${ASSETS}/monet/thumbs/full-128-20260908a/shards/`;

export default {
  dataBase: `${ASSETS}/hunt/${SNAP_RELEASE}/shufflesnap/tiled`,
  hexDataBase: `${ASSETS}/hunt/${HEX_RELEASE}/hexmap`,
  hexmapUrl: '../hexmap/',
  articleUrl: 'https://shufflesnap.lab.enjalot.org/',
  defaultMap: 'monet104m',
  rewrite: [
    ['/hunt-lab/data/monet-thumbs128/', MONET_THUMBS],
    ['/hunt-lab/data/hexmap/', `${ASSETS}/hunt/${HEX_RELEASE}/hexmap/`],
  ],
  maps: [
    {
      id: 'monet104m',
      label: 'MONET 104M',
      subtitle: '103.5M photos · full pyramid',
      kind: 'items',
      maxTilePx: 128,
      hexmapId: 'monet104',
      hexBundle: 'monet104-base',
      hexBundleParam: 'monet104-base',
      noun: ['photo', 'photos'],
    },
    {
      id: 'bl1m-all',
      label: 'British Library 1M',
      subtitle: '1.08M photos · full pyramid',
      kind: 'items',
      maxTilePx: 256,
      hexmapId: 'bl1m',
      hexBundle: 'bl1m',
      hexBundleParam: 'bl1m',
      noun: ['photo', 'photos'],
    },
    {
      id: 'monet104-plus8',
      label: 'MONET + 8 collections',
      subtitle: '1.08M representative cells',
      kind: 'cells',
      maxTilePx: 256,
      hexmapId: 'monet104',
      hexBundle: 'monet104-plus8',
      hexBundleParam: 'monet104-plus8',
      noun: ['photo', 'photos'],
    },
    {
      id: 'treeoflife233m',
      label: 'TreeOfLife 233M',
      subtitle: '903K cells with photos',
      kind: 'cells',
      maxTilePx: 256,
      hexmapId: 'treeoflife',
      hexBundle: 'treeoflife233m',
      hexBundleParam: 'treeoflife233m',
      noun: ['organism', 'organisms'],
    },
    {
      id: 'relaion514m',
      label: 'Re-LAION 514M',
      subtitle: '1.98M cells with photos · 2,400 regions',
      kind: 'cells',
      maxTilePx: 256,
      hexmapId: 'relaion',
      hexBundle: 'relaion514m',
      hexBundleParam: 'relaion514m',
      noun: ['photo', 'photos'],
    },
  ],
};
