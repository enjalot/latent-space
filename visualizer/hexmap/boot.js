// Embedded grid tours have a grid-space track. Start the tile renderer directly,
// without allocating an atlas WebGL context or downloading a second base map.
import config from './config.js';

const params = new URLSearchParams(location.hash.slice(1));
const map = config.maps.find(m => m.id === (params.get('map') || config.defaultMap));
const bundle = params.get('bundle') || map?.bundle;
if (window.parent !== window && params.get('embed') === '1' && params.get('layout') === 'grid'
    && config.dataRoot === '/hunt-lab/data/hexmap/' && map?.bundle === bundle
    && ['monet104-plus8','treeoflife233m','relaion514m'].includes(bundle)) {
  const dir = import.meta.url.includes('/v/') ? './grid/' : '../shufflesnap/';
  const url = new URL(dir+'index.html?atlas=1&flight=1',import.meta.url);
  url.hash = new URLSearchParams({map:bundle,mode:params.get('mode') || 'dark'});
  location.replace(url);
} else {
  import('./main.js');
}
