// ShuffleSnap is a second spatial index for the same picture cells. The
// overview and the tiled image pyramid both draw into the atlas framebuffer.
import { program } from './gl.js'
import { SQ3 } from './bundle.js'

const vertex = `#version 300 es
layout(location=0) in vec2 qr;
layout(location=1) in vec3 rgb;
uniform int cols;
uniform vec3 fromCam, toCam;
uniform vec2 size;
uniform float t, ratio;
out vec3 color;
void main() {
  vec2 src = vec2(1.7320508*(qr.x+0.5*qr.y), 1.5*qr.y);
  vec2 dst = 1.7320508*(vec2(gl_VertexID % cols, gl_VertexID / cols)+0.5);
  vec2 p = mix((src-fromCam.xy)*fromCam.z, (dst-toCam.xy)*toCam.z, t);
  gl_Position = vec4(p*vec2(2.,-2.)/size,0.,1.);
  gl_PointSize = max(1.,ratio*mix(2.*fromCam.z,1.7320508*toCam.z,t));
  color = rgb;
}`
const fragment = `#version 300 es
precision highp float;
in vec3 color;
uniform float t, opacity;
out vec4 pixel;
void main() {
  vec2 p = abs(gl_PointCoord-0.5);
  float hex = max(p.x,dot(p,vec2(0.5,0.8660254)))-0.4330127;
  if (mix(hex,max(p.x,p.y)-0.5,t)>0.) discard;
  pixel=vec4(color,opacity);
}`
const tileVertex = `#version 300 es
uniform vec4 rect;
uniform vec4 crop;
out vec2 uv;
void main() {
  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1);
  uv = crop.xy + corner*crop.zw;
  gl_Position=vec4(mix(rect.xy,rect.zw,corner),0.,1.);
}`
const tileFragment = `#version 300 es
precision highp float;
uniform sampler2D picture;
uniform float opacity;
in vec2 uv;
out vec4 pixel;
void main() { pixel=vec4(texture(picture,uv).rgb,opacity); }`

export function createGridTiles(R, B, layout, base, repaint, mobile) {
  const { gl } = R,
    { gridW, gridH, pyramid } = layout.manifest
  const { levels, tile_size: size } = pyramid
  const points = program(gl, vertex, fragment),
    tile = program(gl, tileVertex, tileFragment)
  const vao = gl.createVertexArray(),
    buffers = []
  gl.bindVertexArray(vao)
  function attribute(index, data, n, type) {
    const buf = gl.createBuffer()
    buffers.push(buf)
    gl.bindBuffer(gl.ARRAY_BUFFER, buf)
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
    gl.vertexAttribPointer(index, n, type, type === gl.UNSIGNED_BYTE, 4, 0)
    gl.enableVertexAttribArray(index)
  }
  attribute(0, layout.qr, 2, gl.SHORT)
  attribute(1, layout.colors, 3, gl.UNSIGNED_BYTE)
  gl.bindVertexArray(null)
  function morph(from, to, t, opacity, W, H) {
    const { u, p } = points
    gl.useProgram(p)
    gl.bindVertexArray(vao)
    gl.uniform2f(u.size, W, H)
    gl.uniform1f(u.ratio, gl.drawingBufferWidth / W)
    gl.uniform1i(u.cols, gridW)
    gl.uniform3f(u.fromCam, from.cx, from.cy, from.k)
    gl.uniform3f(u.toCam, to.cx, to.cy, to.k)
    gl.uniform1f(u.t, t)
    gl.uniform1f(u.opacity, opacity)
    if (opacity < 1) {
      gl.enable(gl.BLEND)
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
    } else gl.disable(gl.BLEND)
    gl.drawArrays(gl.POINTS, 0, gridW * gridH)
    gl.bindVertexArray(null)
    gl.disable(gl.BLEND)
  }

  // Pin the root. Cache a bounded working set of detail tiles and the
  // original store thumbnails. Upload in small batches on the frame loop.
  const cache = new Map(),
    pending = new Map(),
    failed = new Map(),
    decoded = []
  const budget = (mobile ? 36 : 128) * 1024 * 1024
  const parallel = mobile ? 6 : 12
  // Keep room for the current and parent levels when native pictures arrive. Originals are shown only while every
  // cell in view fits the budget; otherwise the view falls back to the 32 px pyramid, which is blurry at 128 px cells.
  // The cost of a cell is measured from the originals seen so far (a map of mostly 128 px pictures is not charged as
  // if all were maxNativePx), starting from the manifest's largest size.
  let nativeBytes = 0,
    nativeCount = 0
  const nativeCost = () => (nativeCount >= 8 ? nativeBytes / nativeCount : (layout.manifest.maxNativePx ** 2 * 16) / 3)
  const maxCells = () => Math.floor((budget * 0.62) / nativeCost())
  let bytes = 0,
    dead = false,
    tick = 0
  function request(key, load) {
    if (pending.has(key) || cache.has(key) || performance.now() < failed.get(key)) return
    const ctrl = new AbortController()
    pending.set(key, ctrl)
    load(ctrl.signal)
      .then(async (blob) => {
        if (ctrl.signal.aborted) return
        if (!blob) throw Error('No image')
        const bm = await createImageBitmap(blob)
        if (ctrl.signal.aborted) bm.close()
        else decoded.push({ key, bm, ctrl })
      })
      .catch(() => {
        if (ctrl.signal.aborted) return
        pending.delete(key)
        failed.set(key, performance.now() + 30000)
        if (failed.size > 512) failed.delete(failed.keys().next().value)
      })
      .finally(() => {
        if (!dead && !ctrl.signal.aborted) repaint()
      })
  }
  function upload(key, bm, now) {
    const cost = (bm.width * bm.height * 16) / 3
    cache.set(key, { tex: R.tileTex(bm, false), width: bm.width, height: bm.height, cost, used: tick, at: now })
    bytes += cost
    if (key.startsWith('ref/')) {
      nativeBytes += cost
      nativeCount++
    }
    bm.close()
  }
  const getTile = async (z, x, y, signal) => {
    const res = await fetch(base + 'tiles/' + z + '/' + x + '_' + y + '.jpg', { signal })
    if (!res.ok) throw Error('Missing pyramid tile')
    return res.blob()
  }
  const root = '0/0/0'
  async function prime(signal) {
    const bm = await createImageBitmap(await getTile(0, 0, 0, signal))
    if (dead || signal.aborted) {
      bm.close()
      return
    }
    upload(root, bm, 0)
  }
  function cancel() {
    for (const ctrl of pending.values()) ctrl.abort()
    pending.clear()
    for (const { bm } of decoded) bm.close()
    decoded.length = 0
  }
  function draw(v, W, H, now) {
    tick++
    const tp = v.k * SQ3,
      dev = (tp * gl.drawingBufferWidth) / W
    const x0 = Math.max(0, v.x0 / SQ3),
      y0 = Math.max(0, v.y0 / SQ3)
    const x1 = Math.min(gridW, v.x1 / SQ3),
      y1 = Math.min(gridH, v.y1 / SQ3)
    const target = levels.find((l) => l.tile_px >= dev * 0.85) || levels.at(-1)
    const queue = [],
      wanted = new Set()
    for (let n = 0; n < 4 && decoded.length; n++) {
      const { key, bm, ctrl } = decoded.shift()
      if (ctrl.signal.aborted) {
        bm.close()
        continue
      }
      pending.delete(key)
      upload(key, bm, now)
    }
    gl.useProgram(tile.p)
    gl.bindVertexArray(null)
    gl.activeTexture(gl.TEXTURE0)
    gl.uniform1i(tile.u.picture, 0)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
    let fading = false
    function paint(key, x, y, w, h, scale, load, priority, opacity = 1) {
      const item = cache.get(key)
      if (load) wanted.add(key)
      if (!item) {
        if (load && !pending.has(key)) {
          const dx = (x + w / 2) * SQ3 - v.cx,
            dy = (y + h / 2) * SQ3 - v.cy
          queue.push({ key, load, priority, d: dx * dx + dy * dy })
        }
        return
      }
      item.used = tick
      const fade = key === root ? 1 : Math.min(1, Math.max(0, (now - item.at) / 120))
      if (fade < 1) fading = true
      const x2 = Math.min(gridW, x + w),
        y2 = Math.min(gridH, y + h)
      const px = (g) => ((g * SQ3 - v.cx) * v.k * 2) / W,
        py = (g) => ((v.cy - g * SQ3) * v.k * 2) / H
      gl.uniform4f(tile.u.rect, px(x), py(y), px(x2), py(y2))
      if (scale === null) {
        // Keep the native and pyramid crops registered for non-square originals.
        const side = Math.min(item.width, item.height),
          u = side / item.width,
          v = side / item.height
        gl.uniform4f(tile.u.crop, (1 - u) / 2, (1 - v) / 2, u, v)
      } else gl.uniform4f(tile.u.crop, 0, 0, ((x2 - x) * scale) / item.width, ((y2 - y) * scale) / item.height)
      gl.uniform1f(tile.u.opacity, opacity * fade)
      gl.bindTexture(gl.TEXTURE_2D, item.tex)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    }
    // Once the target covers the view, skip the full-screen ancestor passes.
    // While detail arrives, composite over resident ancestors down to the root.
    function covered() {
      const step = size / target.tile_px
      for (let y = Math.floor(y0 / step); y < Math.ceil(y1 / step); y++) {
        for (let x = Math.floor(x0 / step); x < Math.ceil(x1 / step); x++) {
          const tex = cache.get(target.z + '/' + x + '/' + y)
          if (!tex || now - tex.at < 120) return false
        }
      }
      return true
    }
    const complete = covered()
    for (const l of levels) {
      if (complete && l !== target) continue
      if (l.z > target.z) break
      const span = size / l.tile_px,
        z = l.z
      for (let y = Math.floor(y0 / span); y < Math.ceil(y1 / span); y++) {
        for (let x = Math.floor(x0 / span); x < Math.ceil(x1 / span); x++) {
          const load = z === target.z || (z === target.z - 1 && z > 0) ? (signal) => getTile(z, x, y, signal) : null
          paint(z + '/' + x + '/' + y, x * span, y * span, span, span, l.tile_px, load, target.z - z)
        }
      }
    }
    if (dev > 42 && (Math.ceil(x1) - Math.floor(x0)) * (Math.ceil(y1) - Math.floor(y0)) <= maxCells()) {
      for (let y = Math.floor(y0); y < Math.ceil(y1); y++)
        for (let x = Math.floor(x0); x < Math.ceil(x1); x++) {
          const i = y * gridW + x
          const key = 'ref/' + layout.refs[i]
          paint(
            key,
            x,
            y,
            1,
            1,
            null,
            (signal) => B.fetchThumb(layout.refs[i], signal),
            2,
            Math.min(1, (dev - 42) / 24),
          )
        }
    }
    gl.disable(gl.BLEND)
    for (const [key, ctrl] of pending)
      if (!wanted.has(key)) {
        ctrl.abort()
        pending.delete(key)
      }
    queue.sort((a, b) => a.priority - b.priority || a.d - b.d)
    for (const q of queue) {
      if (pending.size >= parallel) break
      request(q.key, q.load)
    }
    if (bytes > budget) {
      const old = [...cache].filter(([k, t]) => k !== root && t.used < tick).sort((a, b) => a[1].used - b[1].used)
      for (const [key, item] of old) {
        R.dropTex(item.tex)
        cache.delete(key)
        bytes -= item.cost
        if (bytes <= budget) break
      }
    }
    if (decoded.length || fading) repaint()
  }
  function dispose() {
    dead = true
    cancel()
    for (const item of cache.values()) R.dropTex(item.tex)
    for (const b of buffers) gl.deleteBuffer(b)
    gl.deleteVertexArray(vao)
    gl.deleteProgram(points.p)
    gl.deleteProgram(tile.p)
  }
  return {
    draw,
    morph,
    prime,
    cancel,
    dispose,
    pending: () => pending.size,
    stats: () => ({ tiles: cache.size, bytes }),
  }
}
