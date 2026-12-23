// Pure math for the Ch1/Ch2 particle scenes (no DOM, no React): unit-tested with `node --test`.
// Everything is a function of (seed, time in seconds), so any frame renders identically.

export const TAU = Math.PI * 2;

/** Seeded PRNG (mulberry32): same seed -> same sequence. */
export function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
export const lerp = (a, b, t) => a + (b - a) * t;
export const smooth = (x) => { x = clamp01(x); return x * x * (3 - 2 * x); };
export const easeInOut = (x) => { x = clamp01(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };

/** Uniform random unit vector. */
export function unitVector(r) {
  const z = 2 * r() - 1, a = TAU * r(), s = Math.sqrt(1 - z * z);
  return [s * Math.cos(a), z, s * Math.sin(a)];
}

// Temperature (1 = hottest) -> colour: white -> blue -> amber.
const RAMP = [[1.0, [1, 1, 1]], [0.55, [0.35, 0.6, 1.0]], [0.08, [1.0, 0.62, 0.2]]];
export function colorRamp(T) {
  T = Math.min(1, Math.max(0.08, T));
  for (let i = 0; i < RAMP.length - 1; i++) {
    const [t0, c0] = RAMP[i], [t1, c1] = RAMP[i + 1];
    if (T <= t0 && T >= t1) {
      const u = (t0 - T) / (t0 - t1);
      return [lerp(c0[0], c1[0], u), lerp(c0[1], c1[1], u), lerp(c0[2], c1[2], u)];
    }
  }
  return RAMP[0][1];
}

/** Logarithmic spiral r = a*exp(b*theta): radius at winding angle theta. */
export const spiralRadius = (theta, a = 18, b = 0.26) => a * Math.exp(b * theta);
/** Inverse: winding angle at radius r. */
export const spiralTheta = (r, a = 18, b = 0.26) => Math.log(r / a) / b;

/** Position (in the galaxy plane) of a point on arm `arm` of `arms`, at winding angle theta. */
export function spiralArmPoint(theta, arm, arms, a = 18, b = 0.26) {
  const r = spiralRadius(theta, a, b), phi = theta + (TAU * arm) / arms;
  return [r * Math.cos(phi), r * Math.sin(phi), r];
}

/** Rotation curve: speed rises linearly in the core, then flattens (v0). */
export const rotationCurve = (r, v0 = 1, rc = 90) => (v0 * r) / Math.sqrt(r * r + rc * rc);
/** Angular velocity (rad/s) = v/r: fast in the core, slow outside (differential rotation). */
export const angularVelocity = (r, v0 = 1, rc = 90) => (r < 1e-6 ? v0 / rc : rotationCurve(r, v0, rc) / r);

export function rotate(p, rx, ry, rz) {
  let [x, y, z] = p;
  let c = Math.cos(rx), s = Math.sin(rx); [y, z] = [y * c - z * s, y * s + z * c];
  c = Math.cos(ry); s = Math.sin(ry); [x, z] = [x * c + z * s, -x * s + z * c];
  c = Math.cos(rz); s = Math.sin(rz); [x, y] = [x * c - y * s, x * s + y * c];
  return [x, y, z];
}

/** Camera: target, dist, yaw, pitch, roll, focal (px). Returns [sx, sy, depth] or null if behind. */
export function project(cam, x, y, z, W, H) {
  let px = x - cam.target[0], py = y - cam.target[1], pz = z - cam.target[2];
  let c = Math.cos(cam.yaw), s = Math.sin(cam.yaw);
  [px, pz] = [px * c + pz * s, -px * s + pz * c];
  c = Math.cos(cam.pitch); s = Math.sin(cam.pitch);
  [py, pz] = [py * c - pz * s, py * s + pz * c];
  pz += cam.dist;
  if (pz < 20) return null;
  const k = cam.focal / pz;
  let sx = px * k, sy = py * k;
  c = Math.cos(cam.roll); s = Math.sin(cam.roll);
  [sx, sy] = [sx * c - sy * s, sx * s + sy * c];
  return [W / 2 + sx, H / 2 + sy, pz];
}

// ---------------------------------------------------------------- Chapter 1: Big Bang
export const BB = { N: 36000, SHELL: 5000, R: 820, TAU: 2.4, SHOCK_T: 14 };

export function makeBigBang(seed = 1, n = BB.N, shell = BB.SHELL) {
  const r = rng(seed), total = n + shell;
  const dir = new Float32Array(total * 3), v = new Float32Array(total), size = new Float32Array(total);
  for (let i = 0; i < total; i++) {
    const d = unitVector(r);
    dir.set(d, i * 3);
    v[i] = i < n ? 0.12 + 0.88 * Math.pow(r(), 1.1) : 1;
    size[i] = i < n ? 1.4 + 2.2 * Math.pow(r(), 4) : 1.6;
  }
  return { n, shell, total, dir, v, size };
}

/** Shock front radius at time t. */
export const shockRadius = (t) => BB.R * 1.05 * (1 - Math.exp(-t / 5.2));
/** Mean temperature (1 hot .. 0 cold) at time t. */
export const temperature = (t) => Math.exp(-t / 5.0);

/** Fill out{x,y,z,r,g,b,a,s} (Float32Arrays of length total) for time t. */
export function evalBigBang(f, t, out) {
  const grow = 1 - Math.exp(-t / BB.TAU), sr = shockRadius(t);
  const shellFade = Math.exp(-t / 6) * smooth(t / 0.15);
  for (let i = 0; i < f.total; i++) {
    const isShell = i >= f.n;
    const rad = isShell ? sr : f.v[i] * BB.R * grow;
    out.x[i] = f.dir[i * 3] * rad; out.y[i] = f.dir[i * 3 + 1] * rad; out.z[i] = f.dir[i * 3 + 2] * rad;
    let T = temperature(t) * (isShell ? 1.15 : 0.7 + 0.3 * (1 - f.v[i]) + 0.25 * f.v[i] * Math.exp(-t / 2));
    const [cr, cg, cb] = colorRamp(T);
    // particles the shock front has just passed glow hotter
    const hit = isShell ? 0 : Math.exp(-Math.pow((rad - sr) / 60, 2));
    const base = isShell ? 0.5 * shellFade : (0.55 + 0.35 * Math.exp(-t / 5)) * smooth(t / 0.3);
    const a = base + hit * 0.9;
    out.r[i] = cr; out.g[i] = cg; out.b[i] = cb;
    out.a[i] = a * (isShell ? 1 : 0.55 + 0.6 * (1 - f.v[i]));
    out.s[i] = f.size[i];
  }
}

export function cameraBigBang(t, dur = 15) {
  const u = clamp01(t / dur), e = 1 - Math.pow(1 - u, 2); // eased dolly-out
  return {
    target: [0, 0, 0], dist: lerp(520, 1500, e), focal: 1300,
    yaw: 0.35 * u, pitch: 0.12 + 0.1 * u, roll: 0.07 * Math.sin(u * Math.PI * 0.9),
  };
}

/** Brightness (0..~1.5) of the central flash/singularity glow at time t. */
export function flashIntensity(t) {
  const core = t < 0.4 ? 0.35 + 0.25 * Math.sin(t * 40) * smooth(t / 0.4) : 0;
  const burst = Math.exp(-Math.pow((t - 0.55) / 0.35, 2)) * 1.6;
  return core + burst + 0.18 * Math.exp(-t / 3);
}

// ---------------------------------------------------------------- Chapter 2: galaxies
export const GAL = {
  armA: 18, armB: 0.26, arms: 2, thetaMax: 9.2, v0: 0.9, rc: 90,
  galaxies: [
    { c: [0, 0, 0], tilt: [1.0, 0.0, 0.2], scale: 1.0 },
    { c: [-950, -330, 500], tilt: [0.5, 0.6, -0.5], scale: 0.62 },
    { c: [900, 380, 750], tilt: [1.3, -0.4, 0.8], scale: 0.7 },
  ],
};

export function makeGalaxies(seed = 2, n = 42000, spark = 1800) {
  const r = rng(seed), total = n + spark, G = GAL.galaxies;
  const gi = new Uint8Array(total), theta = new Float32Array(total), arm = new Uint8Array(total);
  const off = new Float32Array(total * 3), cloud = new Float32Array(total * 3);
  const delay = new Float32Array(total), size = new Float32Array(total), birth = new Float32Array(total);
  const thetaMin = spiralTheta(14, GAL.armA, GAL.armB);
  for (let i = 0; i < total; i++) {
    gi[i] = r() < 0.6 ? 0 : r() < 0.5 ? 1 : 2;
    theta[i] = lerp(thetaMin, GAL.thetaMax, Math.pow(r(), 0.8));
    arm[i] = Math.floor(r() * GAL.arms);
    const rr = spiralRadius(theta[i], GAL.armA, GAL.armB);
    const spread = 0.12 + 0.07 * r(); // arm thickness grows with radius
    const g1 = () => (r() + r() + r() - 1.5) / 1.5;
    off[i * 3] = g1() * rr * spread; off[i * 3 + 1] = g1() * rr * spread; off[i * 3 + 2] = g1() * rr * 0.03 + g1() * 8;
    const u = unitVector(r), cr = 1100 * Math.cbrt(r()) + 150;
    cloud.set([u[0] * cr * 1.5 + G[gi[i]].c[0] * 0.5, u[1] * cr + G[gi[i]].c[1] * 0.5, u[2] * cr + G[gi[i]].c[2] * 0.5], i * 3);
    delay[i] = r() * 0.35;
    size[i] = 0.8 + 1.4 * Math.pow(r(), 5);
    birth[i] = i >= n ? 5 + 9 * r() : 0;
  }
  return { n, spark, total, gi, theta, arm, off, cloud, delay, size, birth };
}

/** Collapse progress 0..1 for a particle with `delay` at time t (collapse runs ~0.5s..6.5s). */
export const collapse = (t, delay) => easeInOut((t - 0.4 - delay * 6) / 5.5);

/** Position of particle i (galaxy frame -> world) at time t, before cloud blending. */
export function galaxyPosition(f, i, t) {
  const g = GAL.galaxies[f.gi[i]];
  const th = f.theta[i], rr = spiralRadius(th, GAL.armA, GAL.armB) * g.scale;
  const form = smooth((t - 1) / 6);
  // differential rotation: each ring turns at its own angular velocity, ramped in as the disc forms
  const rotAng = angularVelocity(rr, GAL.v0, GAL.rc * g.scale) * t * 0.9 * form;
  const phi = th + (TAU * f.arm[i]) / GAL.arms; // arm angle; the ring's spin is applied below
  const ax = rr * Math.cos(phi) + f.off[i * 3] * g.scale, ay = rr * Math.sin(phi) + f.off[i * 3 + 1] * g.scale;
  const spin = rotAng; // rotate in-plane by the ring's rotation
  const cs = Math.cos(spin), sn = Math.sin(spin);
  const px = ax * cs - ay * sn, py = ax * sn + ay * cs, pz = f.off[i * 3 + 2] * g.scale;
  const [x, y, z] = rotate([px, py, pz], g.tilt[0], g.tilt[1], g.tilt[2]);
  return [x + g.c[0], y + g.c[1], z + g.c[2], rr];
}

export function evalGalaxies(f, t, out) {
  for (let i = 0; i < f.total; i++) {
    const [gx, gy, gz, rr] = galaxyPosition(f, i, t);
    const k = collapse(t, f.delay[i]);
    out.x[i] = lerp(f.cloud[i * 3], gx, k); out.y[i] = lerp(f.cloud[i * 3 + 1], gy, k); out.z[i] = lerp(f.cloud[i * 3 + 2], gz, k);
    const g = GAL.galaxies[f.gi[i]], rn = clamp01(rr / (g.scale * 300));
    // core amber-gold, outer arms blue-white; loose cloud is dim violet-blue
    let cr = lerp(1.0, 0.55, rn), cg = lerp(0.78, 0.72, rn), cb = lerp(0.45, 1.0, rn);
    cr = lerp(0.45, cr, k); cg = lerp(0.4, cg, k); cb = lerp(0.9, cb, k);
    let a = (0.32 + 0.38 * k) * (1 - 0.5 * rn);
    let s = f.size[i];
    if (i >= f.n) { // star-birth spark: sudden flash, exponential fade, tinted blue-white
      const dt = t - f.birth[i];
      const flare = dt < 0 ? 0 : Math.exp(-dt / 0.7) * smooth(dt / 0.05);
      cr = 0.85; cg = 0.92; cb = 1;
      a = flare * 2.2 * k; s = 1.6 + 2.2 * flare;
    }
    out.r[i] = cr; out.g[i] = cg; out.b[i] = cb; out.a[i] = a; out.s[i] = s;
  }
}

export function cameraGalaxy(t, dur = 15) {
  const u = clamp01(t / dur), e = easeInOut(u);
  const g0 = GAL.galaxies[0].c, close = smooth((u - 0.45) / 0.55);
  return {
    target: [g0[0] * close, g0[1] * close, g0[2] * close],
    dist: lerp(3000, 560, e), focal: 1300,
    yaw: lerp(-0.5, 1.5, u), pitch: lerp(0.35, 0.55, e), roll: 0.03 * Math.sin(u * Math.PI),
  };
}
