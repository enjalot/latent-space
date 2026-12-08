/** Deployment configuration: the only file that knows where data lives and which maps to offer.
 *  Copy config.example-r2.js over this file for a static host with data on object storage.
 *  This default serves the gsv workstation's LAN layout. */
export default {
  /** folder holding one sub-folder per bundle (URL, ending in '/') */
  dataRoot: '/hunt-lab/data/hexmap/',
  /** the maps offered (a chooser shows when there are several). Each: id (in the URL hash), bundle (opened first),
   *  optional toggle (bundles sharing one frame, switched at the same view; a missing label is the manifest title),
   *  optional world3d (the 3D world of the same data, linked when world3dUrl is set), optional noun ([one, many]: what a
   *  row is called; pictures, or works on a text map, when missing). Labels default to manifest titles. */
  maps: [
    { id: 'monet104', label: 'MONET 103.6M', bundle: 'monet104-plus8', world3d: 'world-monet-104m-voronoi-flat',
      toggle: [{ bundle: 'monet104-base', label: 'MONET 103.6M' }, { bundle: 'monet104-plus8', label: 'plus 8 collections' }] },
    { id: 'bl1m', label: 'British Library 1.08M', bundle: 'bl1m', world3d: 'world-v3-voronoi' },
    { id: 'openalex', label: 'OpenAlex 125.1M', bundle: 'openalex125m', noun: ['work', 'works'] },      // a text map (manifest.kind = "text"): no pictures
    { id: 'openalex-live', label: 'OpenAlex Live 2026', bundle: '2026-11', noun: ['work', 'works'],
      toggle: [
        { bundle: '2025-base', label: '≤2025 Base' },
        { bundle: '2026-01', label: 'Jan 26' },
        { bundle: '2026-02', label: 'Feb 26' },
        { bundle: '2026-03', label: 'Mar 26' },
        { bundle: '2026-04', label: 'Apr 26' },
        { bundle: '2026-05', label: 'May 26' },
        { bundle: '2026-06', label: 'Jun 26' },
        { bundle: '2026-07', label: 'Jul 26' },
        { bundle: '2026-08', label: 'Aug 26' },
        { bundle: '2026-09', label: 'Sep 26' },
        { bundle: '2026-10', label: 'Oct 26' },
        { bundle: '2026-11', label: 'Nov 26' },
        { bundle: '2026-single-jan-nov', label: 'Jan–Nov Single' },
      ] },
    { id: 'treeoflife', label: 'TreeOfLife 233M', bundle: 'treeoflife233m', noun: ['organism', 'organisms'] },
    { id: 'audioxl', label: 'LAION-Audio-XL 365M', bundle: 'audioxl365m', noun: ['clip', 'clips'] },
    { id: 'relaion', label: 'ReLAION-Natural 514M', bundle: 'relaion514m', noun: ['photo', 'photos'] },
    { id: 'fineweb2b', label: 'FineWeb 2.17B + Science', bundle: 'fineweb2b-plus-openalex', noun: ['document', 'documents'],
      toggle: [
        { bundle: 'fineweb1b', label: 'FineWeb 1.01B' },
        { bundle: 'fineweb1b-plus-openalex', label: '+ OpenAlex 125M' },
        { bundle: 'fineweb2b-plus-openalex', label: '+ FineWeb 2.17B' },
      ] },
    { id: 'atlantic100m', label: 'Atlantic-CC 131M Web', bundle: 'atlantic100m', noun: ['document', 'documents'] },
  ],
  defaultMap: 'monet104',
  /** the 3D site (its index.html), for the link to the same data in 3D; null hides the link */
  world3dUrl: location.pathname.includes('/hunt-lab/') ? '../cluster-proto/' : null,   // where the 3D viewer is served beside this page
  /** [from, to] prefixes applied to every URL a manifest names (thumbnail stores, info files); first match wins */
  rewrite: [],
};
