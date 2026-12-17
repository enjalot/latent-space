/** Deployment configuration: the only file that knows where data lives and which maps to offer.
 *  Copy config.example-r2.js over this file for a static host with data on object storage.
 *  This default serves the gsv workstation's LAN layout. */
export default {
  /** folder holding one sub-folder per bundle (URL, ending in '/') */
  dataRoot: '/hunt-lab/data/hexmap/',
  /** the maps offered (a chooser shows when there are several). Each: id (in the URL hash), bundle (opened first),
   *  optional toggle (bundles sharing one frame, switched at the same view; a missing label is the manifest title),
   *  optional world3d (the 3D world of the same data, linked when world3dUrl is set), optional noun ([one, many]: what a
   *  row is called; pictures, or works on a text map, when missing), optional hidden (true: not in the chooser, opened by its
   *  link #map=<id>; the public build hides some, this LAN config shows all), optional note (the card's second line, after
   *  the count), optional search ({ workLocate: URL of a work-locate-1 index } when the bundle has none of its own).
   *  Labels default to manifest titles. */
  maps: [
    // smallest to largest (owner, 2026-12-16); the map opened without a #map= link is still defaultMap
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },
    { id: 'newspapers1m', label: 'Newspaper Photos 1.21M', note: 'Europeana & Digital Commonwealth 1890–1969', bundle: 'newspapers1m', noun: ['photo', 'photos'] },
    { id: 'monet104', label: 'MONET + 8 collections', bundle: 'monet104-plus8',      // the card counts what opens: 106M (103.6M + 2.4M added); the toggle offers MONET 103.6M alone
      world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    // OpenAlex Live: one bundle (2026-11) shown month by month with the time bar (its design data: timeline-1); replaces openalex125m
    { id: 'openalex', label: 'OpenAlex', note: 'updated monthly', bundle: '2026-11', dataRoot: '/hunt-lab/data/hexmap/live/openalex/bundles/', noun: ['work', 'works'] },
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'] },
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m-names-v3', noun: ['clip', 'clips'] },
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'] },
    // the two billion-scale text maps, after the others: the chooser runs from the smallest map to the largest (owner, 2026-12-16)
    { id: 'atlantic1b', label: 'Atlantic-CC 1.06B', note: 'Common Crawl 2013–2026 + eval overlap', bundle: 'atlantic1b', noun: ['document', 'documents'] },
    // FineWeb is offered whole only: its earlier steps (fineweb1b, fineweb1b-plus-openalex) are no longer a toggle (owner, 2026-12-16)
    { id: 'fineweb', label: 'FineWeb 2.17B', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'] },
    // the 131M first rung of Atlantic-CC: superseded by the 1.06B map, kept reachable by its link
    { id: 'atlantic100m', label: 'Atlantic-CC 131M', note: 'Common Crawl + eval overlap', bundle: 'atlantic100m', noun: ['document', 'documents'], hidden: true },
  ],
  defaultMap: 'monet104',
  /** the site's index of maps (the header's home icon and the panel's "All maps" link); null hides both */
  homeUrl: 'https://enjalot.github.io/latent-space/',
  /** the 3D site (its index.html), for the link to the same data in 3D; null hides the link */
  world3dUrl: location.pathname.includes('/hunt-lab/') ? '../cluster-proto/' : null,   // where the 3D viewer is served beside this page
  /** [from, to] prefixes applied to every URL a manifest names (thumbnail stores, info files); first match wins */
  rewrite: [],
};
