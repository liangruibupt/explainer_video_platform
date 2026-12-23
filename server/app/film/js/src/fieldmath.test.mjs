import test from "node:test";
import assert from "node:assert/strict";
import {
  rng, colorRamp, spiralRadius, spiralTheta, spiralArmPoint, rotationCurve, angularVelocity,
  makeBigBang, evalBigBang, makeGalaxies, evalGalaxies, shockRadius, temperature,
} from "./fieldmath.js";
import { makePoints, splat, tonemap } from "./pointrender.js";

test("rng is seeded and in [0,1)", () => {
  const a = rng(7), b = rng(7), c = rng(8);
  const xs = Array.from({ length: 50 }, a), ys = Array.from({ length: 50 }, b);
  assert.deepEqual(xs, ys);
  assert.notEqual(xs[0], c());
  assert.ok(xs.every((x) => x >= 0 && x < 1));
});

test("spiral arm points lie on the logarithmic spiral, arms evenly spaced", () => {
  for (const th of [0, 2, 5, 9]) {
    const [x, y, r] = spiralArmPoint(th, 0, 2);
    assert.ok(Math.abs(Math.hypot(x, y) - spiralRadius(th)) < 1e-9);
    assert.ok(Math.abs(spiralTheta(r) - th) < 1e-9);
    const [x1, y1] = spiralArmPoint(th, 1, 2);
    assert.ok(Math.abs(x + x1) < 1e-9 && Math.abs(y + y1) < 1e-9); // opposite arm
  }
  assert.ok(spiralRadius(6) > spiralRadius(3)); // winds outward
});

test("rotation curve rises then flattens; angular velocity falls with radius", () => {
  assert.ok(rotationCurve(30) < rotationCurve(90) && rotationCurve(90) < rotationCurve(300));
  assert.ok(Math.abs(rotationCurve(5000) - 1) < 0.01);
  assert.ok(angularVelocity(20) > angularVelocity(100) && angularVelocity(100) > angularVelocity(400));
});

test("colour ramp: white -> blue -> amber", () => {
  const [r1, g1, b1] = colorRamp(0.55), [r2, g2, b2] = colorRamp(0.08);
  assert.deepEqual(colorRamp(1), [1, 1, 1]);
  assert.ok(b1 > r1 && b1 > 0.9);            // blue
  assert.ok(r2 > b2 && r2 > g2 && g2 > b2);  // amber
  assert.deepEqual(colorRamp(5), colorRamp(1)); // clamped
  assert.ok(temperature(0) === 1 && temperature(15) < temperature(5));
});

test("big bang is deterministic and expands monotonically", () => {
  const f = makeBigBang(1, 500, 100), f2 = makeBigBang(1, 500, 100);
  const o1 = makePoints(f.total), o2 = makePoints(f.total), o3 = makePoints(f.total);
  evalBigBang(f, 9, o1); evalBigBang(f2, 9, o2); evalBigBang(f, 2, o3);
  assert.deepEqual(o1.x, o2.x); assert.deepEqual(o1.a, o2.a);
  const rad = (o, i) => Math.hypot(o.x[i], o.y[i], o.z[i]);
  assert.ok(rad(o1, 10) > rad(o3, 10));
  assert.ok(Math.abs(rad(o1, f.n + 3) - shockRadius(9)) < 1e-2); // shell sits on the shock front
});

test("galaxies collapse from cloud to disc and stay deterministic", () => {
  const f = makeGalaxies(2, 400, 40), o0 = makePoints(f.total), o1 = makePoints(f.total), o2 = makePoints(f.total);
  evalGalaxies(f, 0, o0); evalGalaxies(f, 12, o1); evalGalaxies(f, 12, o2);
  assert.deepEqual(o1.x, o2.x);
  const spread = (o) => { let s = 0; for (let i = 0; i < f.n; i++) s += Math.hypot(o.x[i], o.y[i], o.z[i]); return s / f.n; };
  assert.ok(spread(o1) < spread(o0)); // tighter than the initial cloud
  assert.ok(o1.a.every((a) => Number.isFinite(a) && a >= 0));
});

test("splat + tonemap: transparent output has alpha 0 where empty", () => {
  const W = 32, H = 32, buf = new Float32Array(W * H * 3), p = makePoints(1);
  p.r[0] = p.g[0] = p.b[0] = 1; p.a[0] = 2; p.s[0] = 2;
  splat(buf, W, H, p, 1, { target: [0, 0, 0], dist: 500, focal: 500, yaw: 0, pitch: 0, roll: 0 }, 1);
  const data = new Uint8ClampedArray(W * H * 4);
  tonemap(buf, W, H, data, { transparent: true });
  assert.ok(data[(16 * W + 16) * 4 + 3] > 30);
  assert.equal(data[3], 0);
});
