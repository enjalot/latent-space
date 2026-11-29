/** Example: the page on any static host, bundles and thumbnails on an object store (R2, S3, ...) that supports range
 *  requests and CORS. Copy to config.js (or let the deploy script do it) and fill in your own URLs. */
const ASSETS = 'https://assets.example.org';
const RELEASE = 'hexmap-YYYYMMDDa';          // a new folder name per upload: objects are immutable

export default {
  dataRoot: `${ASSETS}/${RELEASE}/hexmap/`,
  maps: [
    { id: 'mine', bundle: 'my-map-after', world3d: null,
      toggle: [{ bundle: 'my-map-base' }, { bundle: 'my-map-after', label: 'After the additions' }] },   // labels default to manifest titles
    { id: 'other', bundle: 'other-map' },                                                                // no toggle: no additions controls
  ],
  defaultMap: 'mine',
  world3dUrl: null,                                  // e.g. '../' when a 3D site sits next to this page
  // manifests built on the workstation name stores by its LAN paths; map them onto the object store
  rewrite: [
    ['/lan/data/thumbs128/', `${ASSETS}/thumbs/full-128/shards/`],
    ['/lan/data/hexmap/', `${ASSETS}/${RELEASE}/hexmap/`],
  ],
};
