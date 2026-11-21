/** signposts: a literal sign on a post planted on top of every cluster. Each sign is a flat rectangular plate in the
 *  scene (so nearer clusters hide it and it grows as you approach), fixed in place and facing away from the middle of
 *  the constellation. The plate of the cluster you aim at turns to face you and grows a little; when you look away it
 *  turns back. Names are drawn once into one canvas atlas; both sides of a plate read correctly.
 *  One draw for the posts, one small mesh per plate. Does not own the names or what "aimed" means. */
import * as THREE from 'three';

const CW = 512, CH = 168, NAME = 122;      // a plate: the name in the upper NAME pixels, the image count under it

export function createSignposts({ items, onName = it => it.cluster.label }) {
  const object = new THREE.Group(), n = items.length;
  // past a few hundred there is no drawing a sign for each (two meshes apiece, one canvas for all): the tag under the ship names them
  if (!n || n > 600) return { object, setHot() {}, setVisible() {}, update() {}, dispose() {} };
  // ---- the atlas of name plates ----
  const cols = Math.max(1, Math.ceil(Math.sqrt(n * CH / CW))), rows = Math.ceil(n / cols);
  const canvas = Object.assign(document.createElement('canvas'), { width: cols * CW, height: rows * CH }), ctx = canvas.getContext('2d');
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  const font = px => `${px}px Georgia, "Source Serif 4", serif`;
  items.forEach((it, i) => {
    const x = (i % cols) * CW, y = Math.floor(i / cols) * CH, text = String(onName(it) || '').toUpperCase();
    ctx.fillStyle = '#17120f'; ctx.beginPath(); ctx.roundRect(x + 4, y + 4, CW - 8, CH - 8, 14); ctx.fill();
    ctx.strokeStyle = '#e9dcc4'; ctx.lineWidth = 4; ctx.beginPath(); ctx.roundRect(x + 9, y + 9, CW - 18, CH - 18, 10); ctx.stroke();
    // one line if it fits at a readable size, otherwise two
    let lines = [text], px = 44; ctx.font = font(px);
    if (ctx.measureText(text).width > CW - 56) {
      const words = text.split(' '); let best = null;
      for (let k = 1; k < words.length; k++) { const a = words.slice(0, k).join(' '), b = words.slice(k).join(' '), w = Math.max(ctx.measureText(a).width, ctx.measureText(b).width); if (!best || w < best.w) best = { w, lines: [a, b] }; }
      if (best) { lines = best.lines; px = 38; ctx.font = font(px); }
    }
    let widest = Math.max(...lines.map(l => ctx.measureText(l).width));
    while (widest > CW - 48 && px > 16) { px -= 2; ctx.font = font(px); widest = Math.max(...lines.map(l => ctx.measureText(l).width)); }
    ctx.fillStyle = '#f4ead8'; ctx.letterSpacing = '2px';
    lines.forEach((l, k) => ctx.fillText(l, x + CW / 2, y + 8 + NAME / 2 + (k - (lines.length - 1) / 2) * px * 1.12 + 2));
    ctx.fillStyle = '#f0bf78'; ctx.letterSpacing = '1px'; ctx.font = font(27); ctx.fillText(`${Number(it.count).toLocaleString('en-US')} images`, x + CW / 2, y + CH - 30);
  });
  const map = new THREE.CanvasTexture(canvas); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 8; map.generateMipmaps = true; map.minFilter = THREE.LinearMipmapLinearFilter;
  const mat = new THREE.MeshBasicMaterial({ map, fog: false }), hotMat = new THREE.MeshBasicMaterial({ map, fog: false, color: new THREE.Color(1.25, 1.05, 0.8) });

  // ---- where each sign stands: on top of its cluster, facing away from the middle of the constellation ----
  const centre = new THREE.Vector3(); let mass = 0, meanReach = 0;
  for (const it of items) { centre.x += it.position[0] * it.count; centre.y += it.position[1] * it.count; centre.z += it.position[2] * it.count; mass += it.count; meanReach += it.reach / n; }
  centre.divideScalar(mass || 1);
  const H = meanReach * 0.2 * CH / 128, W = H * CW / CH, postLen = H * 0.9, postW = H * 0.07;     // small until aimed: you fly close to read one
  const posts = new THREE.InstancedMesh(new THREE.BoxGeometry(postW, 1, postW), new THREE.MeshBasicMaterial({ color: 0xb9ab92, fog: false }), n); posts.frustumCulled = false;
  const m4 = new THREE.Matrix4(), signs = [];
  items.forEach((it, i) => {
    // stand on the cluster's top surface: the voxel of its highest layer nearest the middle of that layer
    let topY = it.position[1] + it.reach, px = it.position[0], pz = it.position[2];
    if (it.vox) {
      const { g, cells } = it.vox; let my = 0; for (let k = 1; k < cells.length; k += 4) my = Math.max(my, cells[k]);
      let sx = 0, sz = 0, cnt = 0; for (let k = 0; k < cells.length; k += 4) if (cells[k + 1] === my) { sx += cells[k]; sz += cells[k + 2]; cnt++; }
      sx /= cnt; sz /= cnt; let bx = 0, bz = 0, bd = Infinity;
      for (let k = 0; k < cells.length; k += 4) if (cells[k + 1] === my) { const d = (cells[k] - sx) ** 2 + (cells[k + 2] - sz) ** 2; if (d < bd) { bd = d; bx = cells[k]; bz = cells[k + 2]; } }
      const u = c => ((c + .5) / g * 2 - 1) * it.size;
      px = it.position[0] + u(bx); pz = it.position[2] + u(bz); topY = it.position[1] + ((my + 1) / g * 2 - 1) * it.size;
    }
    const geo = new THREE.PlaneGeometry(W, H), uv = geo.attributes.uv, cx = i % cols, cy = Math.floor(i / cols);
    for (let k = 0; k < uv.count; k++) uv.setXY(k, (cx + uv.getX(k)) / cols, 1 - (cy + 1 - uv.getY(k)) / rows);
    const front = new THREE.Mesh(geo, mat), back = new THREE.Mesh(geo, mat); back.rotation.y = Math.PI;       // the back reads correctly too
    const plate = new THREE.Group(); plate.add(front, back);
    plate.position.set(px, topY + postLen + H / 2, pz);
    const yaw = Math.atan2(it.position[0] - centre.x, it.position[2] - centre.z);
    const home = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw); plate.quaternion.copy(home);
    object.add(plate);
    m4.makeScale(1, postLen + H * 0.1, 1).setPosition(px, topY + postLen / 2, pz); posts.setMatrixAt(i, m4);
    signs.push({ plate, front, back, home, geo, turn: 0, y0: plate.position.y, lift: H * 1.3 });       // an aimed plate rises as it grows, so it clears its post
  });
  posts.instanceMatrix.needsUpdate = true; object.add(posts);

  let hot = -1; const q = new THREE.Quaternion(), look = new THREE.Matrix4(), cam = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0), p = new THREE.Vector3();
  return {
    object,
    /** index (into items) of the aimed cluster, or -1 */
    setHot(i) { if (i === hot) return; if (hot >= 0) signs[hot].front.material = signs[hot].back.material = mat; hot = i; if (hot >= 0) signs[hot].front.material = signs[hot].back.material = hotMat; },
    setVisible(v) { object.visible = v; },
    update(dt, camera) {
      object.updateWorldMatrix(true, false); cam.copy(camera.position); object.worldToLocal(cam);
      signs.forEach((s, i) => {
        const want = i === hot ? 1 : 0;
        if (s.turn !== want) { s.turn += (want - s.turn) * (1 - Math.exp(-dt * 7)); if (Math.abs(want - s.turn) < 0.002) s.turn = want; }
        // every sign faces you as you fly by; the aimed one (when signs are what names things) also grows and rises
        p.copy(s.plate.position); look.lookAt(cam, p, up); s.plate.quaternion.setFromRotationMatrix(look);            // plate's +z toward the camera
        s.plate.scale.setScalar(1 + 2.4 * s.turn); s.plate.position.y = s.y0 + s.lift * s.turn;
      });
    },
    dispose() { for (const s of signs) s.geo.dispose(); map.dispose(); mat.dispose(); hotMat.dispose(); posts.geometry.dispose(); posts.material.dispose(); },
  };
}
