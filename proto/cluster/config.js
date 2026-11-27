/** Where the data and services live. These are the LAN values (gsv.local:8800 serves /hunt-lab/data/ from /data2/hunt-lab).
 *  deploy/build-pages.sh writes its own copy of this file into the public build, pointing at the R2 release. */
export const DATA = '/hunt-lab/data/';                        // world bundles and sidecars: <DATA>cluster/<world>/, <DATA>cluster/proto-aux/
const small = new URLSearchParams(location.search).get('thumbs') === '128';     // ?thumbs=128: the 128 px MONET store, to compare
export const MONET_THUMBS = DATA + (small ? 'monet-thumbs128/' : 'monet-thumbs256/');   // MONET thumbnail shards (<shard:04d>.blob)
export const MONET_REFS = small ? 'refs128' : 'refs';         // which per-cluster byte ranges go with that store (deploy/refs128.py)
export const SEARCH = `http://${location.hostname}:8812`;     // pipeline/search/server.py; null hides the search box
