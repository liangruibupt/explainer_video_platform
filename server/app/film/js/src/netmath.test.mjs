import test from "node:test";
import assert from "node:assert/strict";
import { rng } from "./fieldmath.js";
import {
  preferentialAttachment, forceLayout, orderParameter, kuramotoStep, simulateSync, couplingAt,
  nodeBirth, irisTarget, irisPattern, awakenProgress, cameraCh5, AWAKEN_T,
} from "./netmath.js";

test("preferential attachment: seeded, m edges per new node, hubs emerge", () => {
  const a = preferentialAttachment(400, 2, rng(3)), b = preferentialAttachment(400, 2, rng(3)), c = preferentialAttachment(400, 2, rng(4));
  assert.deepEqual(a.edges, b.edges);
  assert.notDeepEqual(a.edges, c.edges);
  assert.equal(a.edges.length, 3 + (400 - 3) * 2);
  assert.ok(a.edges.every(([o, n]) => o < n));
  assert.equal(new Set(a.edges.map((e) => e.join())).size, a.edges.length, "no duplicate edges");
  const sum = a.degree.reduce((x, y) => x + y, 0);
  assert.equal(sum, a.edges.length * 2);
  const max = Math.max(...a.degree), mean = sum / 400;
  assert.ok(max > 6 * mean, `heavy tail: max ${max} vs mean ${mean}`);
  assert.ok(a.degree.slice(0, 40).reduce((x, y) => x + y) > a.degree.slice(-40).reduce((x, y) => x + y), "old nodes gain more links");
});

test("force layout: deterministic, finite, linked nodes closer than random pairs", () => {
  const g = preferentialAttachment(80, 2, rng(1));
  const p1 = forceLayout(80, g.edges, rng(9), { iterations: 60 }), p2 = forceLayout(80, g.edges, rng(9), { iterations: 60 });
  assert.deepEqual(Array.from(p1), Array.from(p2));
  assert.ok(Array.from(p1).every(Number.isFinite));
  const d = (i, j) => Math.hypot(p1[i * 3] - p1[j * 3], p1[i * 3 + 1] - p1[j * 3 + 1], p1[i * 3 + 2] - p1[j * 3 + 2]);
  const linked = g.edges.reduce((s, [a, b]) => s + d(a, b), 0) / g.edges.length;
  let all = 0, cnt = 0; for (let i = 0; i < 80; i++) for (let j = i + 1; j < 80; j++) { all += d(i, j); cnt++; }
  assert.ok(linked < 0.8 * (all / cnt), `${linked} vs ${all / cnt}`);
});

test("kuramoto step: order parameter bounds, locking with strong K, drift with K=0", () => {
  assert.ok(Math.abs(orderParameter(new Float64Array(50)).r - 1) < 1e-12);
  const th = Float64Array.from({ length: 4 }, (_, i) => i * Math.PI / 2);
  assert.ok(orderParameter(th).r < 1e-9);
  const r = rng(2), n = 200;
  const omega = Float64Array.from({ length: n }, () => (r() - 0.5) * 2), start = Float64Array.from({ length: n }, () => r() * 2 * Math.PI);
  const locked = Float64Array.from(start), free = Float64Array.from(start);
  for (let i = 0; i < 4000; i++) { kuramotoStep(locked, omega, 6, 0.01); kuramotoStep(free, omega, 0, 0.01); }
  assert.ok(orderParameter(locked).r > 0.95, "strong coupling phase-locks");
  assert.ok(orderParameter(free).r < 0.3, "no coupling stays incoherent");
  const one = Float64Array.from([0, 1]); kuramotoStep(one, [0, 0], 2, 0.1); // two oscillators move toward each other
  assert.ok(one[1] < 1 && one[0] > 0);
});

test("sync simulation: deterministic; incoherent early, locked at the awakening", () => {
  const a = simulateSync(150, 5, 450), b = simulateSync(150, 5, 450);
  assert.deepEqual(a.order, b.order);
  assert.deepEqual(Array.from(a.states[300]), Array.from(b.states[300]));
  assert.ok(a.order[30] < 0.3 && a.order[150] < 0.3, "incoherent while growing");
  assert.ok(a.order[Math.round(12.5 * 30)] > 0.9, `locked after awakening: ${a.order[375]}`);
  assert.ok(couplingAt(0) < couplingAt(11.5) && couplingAt(11.5) > 5);
});

test("growth, iris targets and awakening progress", () => {
  assert.ok(nodeBirth(0, 240) < nodeBirth(100, 240) && nodeBirth(239, 240) <= 8.51);
  const radii = Array.from({ length: 240 }, (_, i) => Math.hypot(...irisTarget(i, 240).slice(0, 2)));
  assert.ok(Math.min(...radii) >= 75 && Math.max(...radii) <= 340);
  assert.ok(irisPattern(10, 0) === 0 && irisPattern(200, 1) > 0, "dark pupil, lit iris");
  assert.equal(awakenProgress(AWAKEN_T - 0.5, 1), 0);
  assert.equal(awakenProgress(14, 0.1), 0);
  assert.equal(awakenProgress(14, 0.99), 1);
});

test("camera pushes in, then through the pupil", () => {
  assert.ok(cameraCh5(10).dist < cameraCh5(0).dist);
  assert.ok(cameraCh5(14.9).target[2] > 1000 && cameraCh5(11).target[2] === 0);
  assert.equal(cameraCh5(14).yaw, 0, "flies straight in at the end");
});
