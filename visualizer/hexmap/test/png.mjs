// PNG screenshots decoded with no dependencies (inflate the IDAT stream, undo the filters): greyscale or RGB
import zlib from 'node:zlib';
export function decodeRGB(png) {
  const W = png.readUInt32BE(16), H = png.readUInt32BE(20), ch = png[25] === 6 ? 4 : 3;
  let o = 8; const idat = []; while (o < png.length) { const len = png.readUInt32BE(o), type = png.toString('ascii', o + 4, o + 8); if (type === 'IDAT') idat.push(png.subarray(o + 8, o + 8 + len)); o += 12 + len; }
  const raw = zlib.inflateSync(Buffer.concat(idat)), bpr = W * ch, out = new Uint8Array(W * H * 3), prev = new Uint8Array(bpr), cur = new Uint8Array(bpr);
  for (let y = 0; y < H; y++) {
    const f = raw[y * (bpr + 1)], row = raw.subarray(y * (bpr + 1) + 1, (y + 1) * (bpr + 1));
    for (let x = 0; x < bpr; x++) { const a = x >= ch ? cur[x - ch] : 0, b = prev[x], c = x >= ch ? prev[x - ch] : 0; let v = row[x];
      if (f === 1) v += a; else if (f === 2) v += b; else if (f === 3) v += (a + b) >> 1; else if (f === 4) { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
      cur[x] = v & 255; }
    for (let x = 0; x < W; x++) { out[(y * W + x) * 3] = cur[x * ch]; out[(y * W + x) * 3 + 1] = cur[x * ch + 1]; out[(y * W + x) * 3 + 2] = cur[x * ch + 2]; }
    prev.set(cur);
  }
  return { W, H, rgb: out };
}
export function decode(png) { const { W, H, rgb } = decodeRGB(png), out = new Uint8Array(W * H); for (let i = 0; i < W * H; i++) out[i] = (rgb[i * 3] * 0.3 + rgb[i * 3 + 1] * 0.59 + rgb[i * 3 + 2] * 0.11) | 0; return out; }
