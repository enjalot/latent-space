// Optional MONET pilot. One directory (257 uint32 offsets) per 64x64 patch.
// Image jobs share reads but keep independent cancellation and decode budgets.
export function parsePage(bytes, x, y) {
  const d = new DataView(bytes);
  if (d.getUint32(0) !== 0x53535031 || d.getUint32(4,true) !== x || d.getUint32(8,true) !== y ||
      d.getUint16(12,true) !== 4 || d.getUint16(14,true) !== 4) throw Error('Wrong SSP1 page');
  const entries = [];
  let at = 208;
  for (let j = 0; j < 16; j++) {
    const i = 16 + j*12, ref = d.getUint32(i,true), length = d.getUint32(i+8,true);
    if (ref >>> 28 || 208 + d.getUint32(i+4,true) !== at || !length || at+length > bytes.byteLength)
      throw Error('Invalid MONET page entry');
    entries.push({ ref, offset:at, length });
    at += length;
  }
  if (at !== bytes.byteLength) throw Error('Unexpected trailing data');
  return entries;
}

export function createPages(base, readRange, index) {
  const controller = new AbortController();
  const { signal } = controller;
  const cache = new Map();
  const directories = new Map();
  const stats = { reads:0, bytes:0, failures:0, hits:0 };
  async function load(region, x, y) {
    const key = region.key;
    if (!directories.has(key)) {
      directories.set(key, readRange(base+'/'+key+'.idx',0,1027,signal)
        .then(r=>r.arrayBuffer()).then(b=>new DataView(b)));
    }
    const dir = await directories.get(key);
    const i = ((y-region.y)*4+(x-region.x)/4)*4;
    const a = dir.getUint32(i,true), end = dir.getUint32(i+4,true);
    if (a >= end || end > region.bytes || end-a > 1024*1024) throw Error('Invalid SSP1 offsets');
    const blob = await readRange(base+'/'+key+'.bin',a,end-1,signal);
    const entries = parsePage(await blob.arrayBuffer(),x,y);
    stats.reads++;
    stats.bytes += blob.size;
    return {blob,entries};
  }
  return {
    stats, dispose:()=>controller.abort(),
    get(gx,gy) {
      const r = index.regions.find(r=>gx>=r.x && gy>=r.y && gx<r.x+64 && gy<r.y+64);
      if (!r) return null;
      const x = gx & ~3, y = gy & ~3, key = y*65536+x;
      let p = cache.get(key);
      if (!p) {
        p = load(r,x,y).catch(()=>{ if (!signal.aborted) stats.failures++; return null; });
        if (cache.size >= 48) cache.delete(cache.keys().next().value);
      } else {
        stats.hits++;
        cache.delete(key);
      }
      cache.set(key,p);
      return p.then(page=>{
        if (!page) return null;
        const {ref,offset,length} = page.entries[(gy-y)*4+gx-x];
        return {ref, blob:page.blob.slice(offset,offset+length,'image/webp')};
      });
    },
  };
}
