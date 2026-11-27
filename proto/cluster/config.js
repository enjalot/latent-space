/** Where the data and services live. These are the LAN values (gsv.local:8800 serves /hunt-lab/data/ from /data2/hunt-lab).
 *  deploy/build-pages.sh writes its own copy of this file into the public build, pointing at the R2 release. */
export const DATA = '/hunt-lab/data/';                        // world bundles and sidecars: <DATA>cluster/<world>/, <DATA>cluster/proto-aux/
export const MONET_THUMBS = DATA + 'monet-thumbs256/';        // MONET 256 px thumbnail shards (<shard:04d>.blob)
export const SEARCH = `http://${location.hostname}:8812`;     // pipeline/search/server.py; null hides the search box
