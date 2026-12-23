// Pure math for Chapter 5 (digital network and AI awakening). No DOM; unit-tested with `node --test`.
// Every function of (seed, time) is deterministic, so any frame renders identically.
import { TAU, rng, clamp01, lerp, smooth, easeInOut } from "./fieldmath.js";

export const AWAKEN_T = 11; // seconds: the awakening beat

/** Barabasi-Albert preferential attachment: each new node links to m existing nodes with
 *  probability proportional to their degree. Returns { edges: [[old, new]], degree }. */
export function preferentialAttachment(n, m, r) {
  const edges = [], degree = new Array(n).fill(0), bag = []; // bag holds one entry per edge endpoint
  const m0 = m + 1;
  for (let i = 0; i < m0; i++) for (let j = 0; j < i; j++) { // seed clique
    edges.push([j, i]); degree[i]++; degree[j]++; bag.push(i, j);
  }
  for (let v = m0; v < n; v++) {
    const picked = new Set();
    while (picked.size < m) picked.add(bag[Math.floor(r() * bag.length)]);
    for (const u of picked) { edges.push([u, v]); degree[u]++; degree[v]++; bag.push(u, v); }
  }
  return { edges, degree };
}

/** Fruchterman-Reingold style force-directed layout in 3D. Returns Float64Array(3n), radius ~ `size`. */
export function forceLayout(n, edges, r, { iterations = 120, size = 520 } = {}) {
  const p = new Float64Array(n * 3), d = new Float64Array(n * 3);
  for (let i = 0; i < n; i++) {
    const z = 2 * r() - 1, a = TAU * r(), s = Math.sqrt(1 - z * z), rad = size * Math.cbrt(r());
    p[i * 3] = rad * s * Math.cos(a); p[i * 3 + 1] = rad * z; p[i * 3 + 2] = rad * s * Math.sin(a);
  }
  const k = size * 0.9 / Math.cbrt(n); // ideal edge length
  for (let it = 0; it < iterations; it++) {
    const temp = size * 0.12 * (1 - it / iterations) + 1;
    d.fill(0);
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      let dx = p[i * 3] - p[j * 3], dy = p[i * 3 + 1] - p[j * 3 + 1], dz = p[i * 3 + 2] - p[j * 3 + 2];
      const dist2 = dx * dx + dy * dy + dz * dz + 1, f = (k * k) / dist2; // repulsion
      dx *= f; dy *= f; dz *= f;
      d[i * 3] += dx; d[i * 3 + 1] += dy; d[i * 3 + 2] += dz; d[j * 3] -= dx; d[j * 3 + 1] -= dy; d[j * 3 + 2] -= dz;
    }
    for (const [a, b] of edges) {
      const dx = p[a * 3] - p[b * 3], dy = p[a * 3 + 1] - p[b * 3 + 1], dz = p[a * 3 + 2] - p[b * 3 + 2];
      const dist = Math.sqrt(dx * dx + dy * dy + dz * dz) + 1e-6, f = dist / k; // attraction
      d[a * 3] -= dx * f; d[a * 3 + 1] -= dy * f; d[a * 3 + 2] -= dz * f;
      d[b * 3] += dx * f; d[b * 3 + 1] += dy * f; d[b * 3 + 2] += dz * f;
    }
    for (let i = 0; i < n; i++) { // gravity keeps components together, then clamp the step
      for (let c = 0; c < 3; c++) d[i * 3 + c] -= p[i * 3 + c] * 0.08;
      const l = Math.hypot(d[i * 3], d[i * 3 + 1], d[i * 3 + 2]) + 1e-9, s = Math.min(l, temp) / l;
      for (let c = 0; c < 3; c++) p[i * 3 + c] += d[i * 3 + c] * s;
    }
  }
  const rad = Array.from({ length: n }, (_, i) => Math.hypot(p[i * 3], p[i * 3 + 1], p[i * 3 + 2])).sort((a, b) => a - b);
  const sc = size / (rad[Math.floor(n * 0.95)] + 1e-9); // normalise: 95% of nodes inside `size`
  for (let i = 0; i < p.length; i++) p[i] *= sc;
  return p;
}

/** Kuramoto order parameter: returns { r (0..1 coherence), psi (mean phase) }. */
export function orderParameter(theta) {
  let c = 0, s = 0;
  for (let i = 0; i < theta.length; i++) { c += Math.cos(theta[i]); s += Math.sin(theta[i]); }
  c /= theta.length; s /= theta.length;
  return { r: Math.hypot(c, s), psi: Math.atan2(s, c) };
}

/** One explicit-Euler Kuramoto step (mean-field form): dtheta_i = omega_i + K r sin(psi - theta_i). In place. */
export function kuramotoStep(theta, omega, K, dt) {
  const { r, psi } = orderParameter(theta);
  for (let i = 0; i < theta.length; i++) theta[i] += dt * (omega[i] + K * r * Math.sin(psi - theta[i]));
  return r;
}

/** Coupling schedule: weak (incoherent) until t=6, ramps past the critical coupling by the awakening. */
export function couplingAt(t) {
  return lerp(0.3, 6, smooth((t - 6) / (AWAKEN_T + 0.5 - 6)));
}

/** Phases for every frame: states[f] is the Float64Array of phases at f/fps. Deterministic from the seed. */
export function simulateSync(n, seed, frames, fps = 30, substeps = 4) {
  const r = rng(seed ^ 0x5eed);
  const theta = new Float64Array(n), omega = new Float64Array(n);
  for (let i = 0; i < n; i++) { // natural frequencies ~ N(0.9, 0.9) (Box-Muller), random initial phases
    omega[i] = 2.2 + 0.9 * Math.sqrt(-2 * Math.log(r() + 1e-12)) * Math.cos(TAU * r()) * 1.0;
    theta[i] = TAU * r();
  }
  const states = [], order = [], dt = 1 / (fps * substeps);
  for (let f = 0; f < frames; f++) {
    states.push(Float64Array.from(theta)); order.push(orderParameter(theta).r);
    for (let s = 0; s < substeps; s++) kuramotoStep(theta, omega, couplingAt((f + s / substeps) / fps), dt);
  }
  return { states, order };
}

/** Time node i (0-based, in attachment order) appears: fast early, tapering; all present by ~8.5 s. */
export function nodeBirth(i, n) { return 0.2 + 8.3 * Math.pow(i / Math.max(1, n - 1), 0.85); }

/** Iris target for node i: a point on the disc (z = 0) between pupil and limbus, golden-angle spread. */
export function irisTarget(i, n, { pupil = 75, outer = 340 } = {}) {
  const u = (i + 0.5) / n, ang = i * 2.399963229728653;
  const rad = Math.sqrt(lerp(pupil * pupil, outer * outer, u));
  return [rad * Math.cos(ang), rad * Math.sin(ang), 0];
}

/** Iris pattern brightness at (radius, angle): radial fibres + collarette ring + dark limbal rim, 0..1. */
export function irisPattern(rad, ang, { pupil = 75, outer = 340 } = {}) {
  if (rad < pupil * 0.9 || rad > outer * 1.04) return 0;
  const fibre = 0.5 + 0.5 * Math.sin(ang * 36 + 3 * Math.sin(ang * 5));
  const col = Math.exp(-Math.pow((rad - (pupil + outer) * 0.42) / 18, 2));
  const rim = rad > outer ? 0.4 : 1;
  const pup = Math.exp(-Math.pow((rad - pupil) / 6, 2));
  return clamp01((0.25 + 0.6 * fibre + 0.6 * col + 0.9 * pup) * rim);
}

/** Awakening progress 0..1 (0 before AWAKEN_T, 1 at 12.4 s) from the time and measured coherence. */
export function awakenProgress(t, coherence) {
  return smooth((t - AWAKEN_T) / 1.4) * smooth((coherence - 0.55) / 0.35);
}

/** Camera: slow push-in with parallax drift, then through the pupil (hand-off to chapter 6). */
export function cameraCh5(t) {
  const push = clamp01((t - 12.6) / 2.4); // fly-through starts once the iris has held for a beat
  const approach = easeInOut(t / AWAKEN_T);
  const calm = 1 - smooth((t - AWAKEN_T) / 1.4);
  return {
    target: [0, 0, 3400 * push * push],
    dist: lerp(1900, 1250, approach) - 550 * smooth((t - AWAKEN_T) / 1.4),
    yaw: 0.55 * Math.sin(t * 0.22) * calm,
    pitch: 0.18 * Math.sin(t * 0.17 + 1) * calm,
    roll: 0.04 * Math.sin(t * 0.3) * calm,
    focal: 1500,
  };
}
