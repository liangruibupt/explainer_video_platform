// Software point splatter: accumulates additive soft points into a float RGB buffer, then tone maps
// to RGBA. Pure typed-array code (no DOM) so it is testable in node and deterministic.
import { project } from "./fieldmath.js";

export function makePoints(n) {
  const f = () => new Float32Array(n);
  return { x: f(), y: f(), z: f(), r: f(), g: f(), b: f(), a: f(), s: f() };
}

/** Additively splat n points into buf (Float32Array W*H*3). `gain` scales brightness. */
export function splat(buf, W, H, pts, n, cam, gain = 1) {
  for (let i = 0; i < n; i++) {
    const p = project(cam, pts.x[i], pts.y[i], pts.z[i], W, H);
    if (!p) continue;
    const k = cam.focal / p[2];
    const rad = Math.max(0.9, pts.s[i] * Math.min(2.2, k * 1.6));
    const ir = Math.ceil(rad);
    const x0 = Math.floor(p[0]), y0 = Math.floor(p[1]);
    if (x0 + ir < 0 || y0 + ir < 0 || x0 - ir >= W || y0 - ir >= H) continue;
    // fade very close points so the dolly doesn't blow out
    const w0 = pts.a[i] * gain * Math.min(1, 0.55 + 0.45 * k) / (rad * rad * 0.6);
    for (let dy = -ir; dy <= ir; dy++) {
      const y = y0 + dy; if (y < 0 || y >= H) continue;
      for (let dx = -ir; dx <= ir; dx++) {
        const x = x0 + dx; if (x < 0 || x >= W) continue;
        const d = Math.hypot(x + 0.5 - p[0], y + 0.5 - p[1]) / rad;
        if (d >= 1) continue;
        const w = w0 * (1 - d) * (1 - d), o = (y * W + x) * 3;
        buf[o] += pts.r[i] * w; buf[o + 1] += pts.g[i] * w; buf[o + 2] += pts.b[i] * w;
      }
    }
  }
}

/** Float buffer -> RGBA bytes. Opaque: over `bg` (0..1 rgb). Transparent: alpha from brightness. */
export function tonemap(buf, W, H, data, { bg = [0, 0, 0], transparent = false, exposure = 1 } = {}) {
  for (let i = 0, o = 0; i < W * H; i++, o += 4) {
    const r = 1 - Math.exp(-buf[i * 3] * exposure), g = 1 - Math.exp(-buf[i * 3 + 1] * exposure), b = 1 - Math.exp(-buf[i * 3 + 2] * exposure);
    if (transparent) {
      const a = Math.max(r, g, b);
      if (a < 1e-4) { data[o] = data[o + 1] = data[o + 2] = data[o + 3] = 0; continue; }
      data[o] = (r / a) * 255; data[o + 1] = (g / a) * 255; data[o + 2] = (b / a) * 255; data[o + 3] = a * 255;
    } else {
      data[o] = (bg[0] + (1 - bg[0]) * r) * 255; data[o + 1] = (bg[1] + (1 - bg[1]) * g) * 255;
      data[o + 2] = (bg[2] + (1 - bg[2]) * b) * 255; data[o + 3] = 255;
    }
  }
}
