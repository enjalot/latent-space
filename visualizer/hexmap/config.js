/** Deployment configuration: the only file that knows where data lives and which maps to offer.
 *  Copy config.example-r2.js over this file for a static host with data on object storage.
 *  This default serves the gsv workstation's LAN layout. */
export default {
  /** folder holding one sub-folder per bundle (URL, ending in '/') */
  dataRoot: '/hunt-lab/data/hexmap/',
  /** bundle opened when the URL hash names none */
  defaultBundle: 'monet104-plus8',
  /** the two-way map toggle: bundles sharing one frame (same view kept when switching); [] hides the toggle.
   *  A label may be omitted: it is then taken from the bundles' manifest titles. */
  toggle: [
    { bundle: 'monet104-base', label: 'MONET 103.6M' },
    { bundle: 'monet104-plus8', label: 'plus 8 collections' },
  ],
  /** [from, to] prefixes applied to every URL a manifest names (thumbnail stores, info files); first match wins */
  rewrite: [],
};
