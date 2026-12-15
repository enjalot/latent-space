/** Where world bundles and thumbnail stores live.
 *  Defaults to the public Cloudflare R2 release so anyone cloning the repo can serve `visualizer/world3d/`
 *  directly with no local data setup. On a local LAN host (`gsv.local`) or with `?local=1`, switches
 *  to `/hunt-lab/data/` and enables the local SigLIP 2 search service.
 *  `deploy/build-pages.sh` writes a static R2-only copy of this file into the GitHub Pages build. */
const params = new URLSearchParams(location.search);
const useLocal = params.get('local') === '1' || location.hostname === 'gsv.local';
const use128 = params.get('thumbs') === '128';

const R2_ASSETS = 'https://assets.latent.download';
const R2_RELEASE = '20261130a';

export const DATA = useLocal ? '/hunt-lab/data/' : `${R2_ASSETS}/hunt/${R2_RELEASE}/`;
export const MONET_THUMBS = useLocal
  ? DATA + (use128 ? 'monet-thumbs128/' : 'monet-thumbs256/')
  : `${R2_ASSETS}/monet/thumbs/full-128-20260908a/shards/`;
export const MONET_REFS = useLocal ? (use128 ? 'refs128' : 'refs') : 'refs128';
export const SEARCH = useLocal ? `http://${location.hostname}:8812` : null;
/** the world opened when the URL names none */
export const DEFAULT_WORLD = 'world-monet-104m-voronoi-flat';
/** worlds that ship experiment controls (experiment.json); other worlds are not asked for the file */
export const HAS_EXPERIMENT = name => name.startsWith('surgery-');
/** the 2D hexagon map of the same data, linked at the bottom of the settings panel: where that page is served
 *  (null: no link) and which of its maps shows each world */
export const MAP2D_URL = (useLocal || location.pathname.includes('/cluster-proto/')) ? '../hexmap/' : null;
export const MAP2D = { 'world-monet-104m-voronoi-flat': 'monet104', 'world-v3-voronoi': 'bl1m' };

/** the site's index of maps, linked from the settings panel; null when this page is not part of the public site */
export const HOME_URL = null;
