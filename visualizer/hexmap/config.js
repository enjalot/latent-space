/** Deployment configuration: the only file that knows where data lives and which maps to offer.
 *  Copy config.example-r2.js over this file for a static host with data on object storage.
 *  This default serves the gsv workstation's LAN layout. */
export default {
  /** folder holding one sub-folder per bundle (URL, ending in '/') */
  dataRoot: '/hunt-lab/data/hexmap/',
  /** bundle opened when the URL hash names none */
  defaultBundle: 'monet104-leaf-surgery',
  /** the two-way map toggle: bundles sharing one frame (same view kept when switching); [] hides the toggle */
  toggle: [
    { bundle: 'monet104-leaf-base', label: 'MONET 103.6M' },
    { bundle: 'monet104-leaf-surgery', label: 'plus 9 collections' },
  ],
  /** [from, to] prefixes applied to every URL a manifest names (thumbnail stores, info files); first match wins */
  rewrite: [],
};
