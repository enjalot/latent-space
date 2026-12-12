/** thumb-atlas loader. Consumes the JSON + WebP (or KTX2) written by pipeline/render/thumb_atlas.py.
 *  An atlas is a uniform grid of square blocks; container i owns `faces` consecutive blocks starting at i*faces. */
import * as THREE from 'three';

let ktx2Loader = null;
async function ktx2(renderer) {
  if (!ktx2Loader) {
    const { KTX2Loader } = await import('three/addons/loaders/KTX2Loader.js');
    ktx2Loader = new KTX2Loader().setTranscoderPath(new URL('./vendor/three/addons/libs/basis/', import.meta.url).href).detectSupport(renderer);
  }
  return ktx2Loader;
}

/**
 * @param {string} url  atlas index JSON
 * @param {{renderer?: THREE.WebGLRenderer, format?: 'webp'|'ktx2', anisotropy?: number}} [options]
 * @returns {Promise<Atlas>} { texture, index, width, height, blockPx, cols, n, faces, count,
 *   indexOf(id), firstBlock(i), rect(i, face=0) -> [u0,v0,u1,v1] (v down, flipY=false), color(i), uniforms }
 */
export async function loadAtlas(url, { renderer = null, format = 'webp', anisotropy = 4 } = {}) {
  const index = typeof url === 'string' ? await (await fetch(url)).json() : url.index;
  const base = typeof url === 'string' ? new URL(url, location.href) : new URL(url.base, location.href);
  let texture;
  if (format === 'ktx2' && index.ktx2 && renderer) {
    texture = await (await ktx2(renderer)).loadAsync(new URL(index.ktx2, base).href);   // basisu -y_flip + three's flip => v down
  } else {
    texture = await new THREE.TextureLoader().loadAsync(new URL(index.image, base).href);
    texture.flipY = false; texture.generateMipmaps = true;
  }
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearMipmapLinearFilter; texture.magFilter = THREE.LinearFilter;
  texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping;
  texture.anisotropy = anisotropy; texture.needsUpdate = format !== 'ktx2';
  return wrapAtlas(texture, index);
}

export function wrapAtlas(texture, index) {
  const { width, height, blockPx, cols, n, faces } = index;
  const ids = new Map(index.ids ? index.ids.map((id, i) => [id, i]) : []);
  const atlas = {
    texture, index, width, height, blockPx, cols, n, faces, count: index.ids ? index.ids.length : 0,
    indexOf: id => ids.get(String(id)) ?? -1,
    firstBlock: i => i * faces,
    rect(i, face = 0) {
      const b = i * faces + (faces === 6 ? face : 0), x = (b % cols) * blockPx, y = Math.floor(b / cols) * blockPx;
      return [x / width, y / height, (x + blockPx) / width, (y + blockPx) / height];
    },
    color: i => (index.colors ? index.colors[i] : [0.5, 0.5, 0.5]),
    /** Shader uniforms shared by containers/interior materials. */
    uniforms: {
      uMap: { value: texture }, uCols: { value: cols }, uBlockPx: { value: blockPx }, uCells: { value: n },
      uBlockUv: { value: new THREE.Vector2(blockPx / width, blockPx / height) }, uFaces: { value: faces },
    },
    dispose() { texture.dispose(); },
  };
  return atlas;
}

/** GLSL: sample a mosaic block with seam-free mips. buv in [0,1]^2 (v down); dx,dy = screen derivatives of buv. */
export const ATLAS_GLSL = /* glsl */`
uniform sampler2D uMap; uniform float uCols, uBlockPx, uCells, uFaces; uniform vec2 uBlockUv;
vec4 atlasBlock(float block, vec2 buv, vec2 dx, vec2 dy, out float lod){
  block = floor(block + .5);                       // an index that arrives as 319.99997 must not land in column 19
  float brow = floor((block + .5) / uCols);
  vec2 bc = vec2(block - brow * uCols, brow);
  lod = log2(max(max(length(dx), length(dy)) * uBlockPx, 1e-6));
  float e = clamp(.5 * exp2(max(lod, 0.)) / uBlockPx, .5 / uBlockPx, .5);
  vec2 uv = (bc + clamp(buv, e, 1. - e)) * uBlockUv;
  return textureGrad(uMap, uv, dx * uBlockUv, dy * uBlockUv);
}`;
