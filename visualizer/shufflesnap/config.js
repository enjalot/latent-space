// ShuffleSnap companion viewer configuration.
// Mirrors visualizer/hexmap/config.js so deployments only swap paths here.
export default {
  dataBase: '/hunt-lab/data/hexmap/shufflesnap/tiled',
  hexDataBase: '/hunt-lab/data/hexmap',
  hexmapUrl: '/hunt-lab/hexmap/',
  articleUrl: 'https://shufflesnap.lab.enjalot.org/',
  defaultMap: 'monet104m',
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
      id: 'treeoflife233m',
      label: 'TreeOfLife 233M',
      subtitle: '903K cells · click cell for organisms',
      kind: 'cells',
      maxTilePx: 256,
      hexmapId: 'treeoflife',
      hexBundle: 'treeoflife233m',
      hexBundleParam: 'treeoflife233m',
      noun: ['organism', 'organisms'],
    },
    {
      id: 'relaion514m',
      label: 'ReLAION 514M',
      subtitle: '1.98M cells · click cell for photos',
      kind: 'cells',
      maxTilePx: 256,
      hexmapId: 'relaion',
      hexBundle: 'relaion514m',
      hexBundleParam: 'relaion514m',
      noun: ['photo', 'photos'],
    },
  ],
};
