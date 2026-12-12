/** fly-controls: free flight good enough for prototypes. Feel borrowed from the game's flight-rules.js
 *  (no body, no gravity, 1 unit = 1 m, 6 m/s). Keyboard: WASD / arrows move, Space or E rise, Shift or Q descend.
 *  Mouse: drag to look. Touch: drag on the left third = move stick, drag elsewhere = look.
 *  A short press without movement is a tap: onTap(ndc {x,y}, event). */
import * as THREE from 'three';

export const FLIGHT_METRES_PER_SECOND = 6;

export function createFlyControls({ camera, domElement, speed = FLIGHT_METRES_PER_SECOND, boost = 4, lookSpeed = 0.0032, onStick = null, onTap = null }) {
  const keys = new Set(), stick = new THREE.Vector2(), vel = new THREE.Vector3(), wish = new THREE.Vector3();
  let yaw = camera.rotation.y, pitch = camera.rotation.x, enabled = true;
  const pointers = new Map();
  const kd = e => { if (e.target?.tagName === 'INPUT') return; keys.add(e.code); };
  const ku = e => keys.delete(e.code);
  function down(e) {
    domElement.setPointerCapture?.(e.pointerId);
    const rect = domElement.getBoundingClientRect();
    const move = e.pointerType === 'touch' && (e.clientX - rect.left) < rect.width / 3 && (e.clientY - rect.top) > rect.height / 2;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t: performance.now(), move, moved: 0 });
  }
  function moveFn(e) {
    const p = pointers.get(e.pointerId); if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y; p.x = e.clientX; p.y = e.clientY; p.moved += Math.abs(dx) + Math.abs(dy);
    if (!enabled) return;
    if (p.move) {
      stick.set(THREE.MathUtils.clamp((p.x - p.x0) / 60, -1, 1), THREE.MathUtils.clamp((p.y - p.y0) / 60, -1, 1));
      onStick?.(stick.x, stick.y);
    } else { yaw -= dx * lookSpeed; pitch = THREE.MathUtils.clamp(pitch - dy * lookSpeed, -1.45, 1.45); }
  }
  function up(e) {
    const p = pointers.get(e.pointerId); if (!p) return; pointers.delete(e.pointerId);
    if (p.move) { stick.set(0, 0); onStick?.(0, 0); }
    if (onTap && e.type === 'pointerup' && p.moved < 8 && performance.now() - p.t < 400) {
      const r = domElement.getBoundingClientRect();
      onTap({ x: ((e.clientX - r.left) / r.width) * 2 - 1, y: -((e.clientY - r.top) / r.height) * 2 + 1 }, e);
    }
  }
  addEventListener('keydown', kd); addEventListener('keyup', ku);
  domElement.addEventListener('pointerdown', down); domElement.addEventListener('pointermove', moveFn);
  domElement.addEventListener('pointerup', up); domElement.addEventListener('pointercancel', up);
  domElement.style.touchAction = 'none';
  const has = (...c) => c.some(k => keys.has(k));
  return {
    get enabled() { return enabled; }, set enabled(v) { enabled = v; if (!v) vel.set(0, 0, 0); },
    speed,
    /** Re-read yaw/pitch from the camera (call after something else moved it, e.g. a transition). */
    sync() { const e = new THREE.Euler().setFromQuaternion(camera.quaternion, 'YXZ'); yaw = e.y; pitch = e.x; vel.set(0, 0, 0); },
    update(dt) {
      if (!enabled) return;
      camera.rotation.set(pitch, yaw, 0, 'YXZ');
      const f = (has('KeyW', 'ArrowUp') ? 1 : 0) - (has('KeyS', 'ArrowDown') ? 1 : 0) - stick.y;
      const r = (has('KeyD', 'ArrowRight') ? 1 : 0) - (has('KeyA', 'ArrowLeft') ? 1 : 0) + stick.x;
      const u = (has('Space', 'KeyE') ? 1 : 0) - (has('ShiftLeft', 'ShiftRight', 'KeyQ') ? 1 : 0);
      wish.set(r, 0, -f).applyQuaternion(camera.quaternion); wish.y += u;
      if (wish.lengthSq() > 1) wish.normalize();
      wish.multiplyScalar(this.speed * (has('ControlLeft', 'KeyF') ? boost : 1));
      vel.lerp(wish, 1 - Math.exp(-dt * 9));
      camera.position.addScaledVector(vel, dt);
    },
    dispose() {
      removeEventListener('keydown', kd); removeEventListener('keyup', ku);
      domElement.removeEventListener('pointerdown', down); domElement.removeEventListener('pointermove', moveFn);
      domElement.removeEventListener('pointerup', up); domElement.removeEventListener('pointercancel', up);
    },
  };
}
