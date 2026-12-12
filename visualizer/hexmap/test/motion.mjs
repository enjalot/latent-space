import assert from 'node:assert/strict';
import { makeTrack } from '../embed.js';
globalThis.location = { pathname: '/' };
const { createNear } = await import('../near.js');

const keys = [128, 64, 3, 3, 70, 128].map((w, i) => ({ x: i, y: -i, t: i * (i+1) / 5, w }));
const track = makeTrack(keys);
for (const [i, a] of keys.entries()) {
  assert.ok(Math.abs(track.at(a.t).w - a.w) < 1e-9);
  const b = keys[i+1];
  if (!b) continue;
  for (let j = 0; j < 100; j++) {
    const w = track.at(a.t + j*(b.t-a.t)/100).w;
    assert.ok(w >= Math.min(a.w,b.w)-1e-9 && w <= Math.max(a.w,b.w)+1e-9);
  }
  if (!i) continue;
  const f = dt => Math.log(track.at(a.t+dt).w), h = 1e-6;
  assert.ok(Math.abs((f(h)-f(0))/h - (f(0)-f(-h))/h) < 0.0001);
}

const view = { cx: 3, cy: 3, x0: 1, y0: 1, x1: 5, y1: 5, k: 80, dpr: 1 };
const allocations = [], drops = [], calls = [];
const B = { atlas: { sizes: [32,96,192] }, blockSet: new Set(['0_0']),
  async fetchSheet(px) { calls.push(px); return { width:px*16, height:px*16 }; } };
const R = { maxLayers: 20, sheetArray(px) { allocations.push(px); return px; },
  dropTex(px) { drops.push(px); }, updateLayers() {}, putSheetRows() {} };
const near = createNear(B, R, { retain:true, uploadBytes:1024*1024 });
const block = { n:2, qr:[1,1,2,2], layers:new Int16Array(4).fill(-1), set:{} };
near.addBlock(block);
async function settle(w) {
  for (let i=0; i<40; i++) {
    near.update(view,w);
    await new Promise(setImmediate);
    if (!near.pending()) return;
  }
  assert.fail('queue did not drain');
}
await settle(80);
assert.deepEqual([...block.layers],[0,0,0,0]);
await settle(4);
assert.equal(near.bigSize(),null);
assert.equal(near.sheetCount().resident,96);
await settle(80);
assert.deepEqual(calls,[32,96]);
assert.deepEqual(allocations,[32,96]);
near.update(view,180);
assert.deepEqual([...block.layers],[0,-1,0,-1]);
await settle(180);
assert.deepEqual([...block.layers],[0,0,0,0]);
near.removeBlock(block);
near.dispose();
assert.deepEqual(drops,[96,32,192]);
console.log('OK continuous zoom, no overshoot, layer bindings, allocation reuse, tier changes and teardown');
