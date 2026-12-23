import React, { useEffect, useMemo, useRef } from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { rng, lerp, smooth, clamp01, TAU } from "./fieldmath.js";
import {
  AWAKEN_T, awakenProgress, cameraCh5, forceLayout, irisPattern, irisTarget, nodeBirth,
  preferentialAttachment, simulateSync,
} from "./netmath.js";
import { makePoints, splat, tonemap } from "./pointrender.js";

// Chapter 5: a network grows by preferential attachment, data pulses flow, layered activations
// ripple as waves; at ~11 s the oscillators phase-lock and resolve into an iris; the camera flies
// through the pupil. Cyan/magenta on deep blue. Everything is a pure function of (seed, frame).
const SEED = 5, N = 240, M = 2, FRAMES = 450, SAMPLES = 12;
const BG = [1 / 255, 3 / 255, 14 / 255];
const CYAN = [0.15, 0.85, 1.0], MAGENTA = [1.0, 0.2, 0.75];
const LAYERS = 5, PER = 8, TUN = 2600, FIB = 14000;

const mix = (a: number[], b: number[], u: number) => [lerp(a[0], b[0], u), lerp(a[1], b[1], u), lerp(a[2], b[2], u)];

function buildModel() {
  const r = rng(SEED);
  const { edges, degree } = preferentialAttachment(N, M, r);
  const pos = forceLayout(N, edges, r, { iterations: 110, size: 520 });
  const sync = simulateSync(N, SEED, FRAMES);
  // layered network (behind the graph): LAYERS columns of PER nodes
  const lay: number[][] = [], ledges: number[][] = [];
  for (let l = 0; l < LAYERS; l++) for (let j = 0; j < PER; j++) lay.push([(l - 2) * 330, (j - 3.5) * 105, -380]);
  for (let l = 0; l < LAYERS - 1; l++) for (let a = 0; a < PER; a++) for (let b = 0; b < PER; b++)
    if ((a * 7 + b * 3 + l) % 3 !== 0) ledges.push([l * PER + a, (l + 1) * PER + b]);
  const pulsePhase = edges.map(() => r()), fibA = Array.from({ length: FIB }, () => [r(), r()]);
  const tun = Array.from({ length: TUN }, () => [r(), r()]);
  const total = N + edges.length * SAMPLES + edges.length + lay.length + ledges.length * 8 + FIB + TUN;
  return { edges, degree, pos, sync, lay, ledges, pulsePhase, fibA, tun, pts: makePoints(total), total };
}

function paint(m: ReturnType<typeof buildModel>, t: number, frame: number) {
  const { edges, degree, pos, sync, lay, ledges, pulsePhase, fibA, tun, pts } = m;
  const th = sync.states[Math.min(frame, FRAMES - 1)], coh = sync.order[Math.min(frame, FRAMES - 1)];
  const s = awakenProgress(t, coh), maxDeg = Math.max(...degree);
  let psi = 0; { let c = 0, sn = 0; for (const x of th) { c += Math.cos(x); sn += Math.sin(x); } psi = Math.atan2(sn, c); }
  let k = 0;
  const put = (x: number, y: number, z: number, c: number[], a: number, size: number) => {
    pts.x[k] = x; pts.y[k] = y; pts.z[k] = z; pts.r[k] = c[0]; pts.g[k] = c[1]; pts.b[k] = c[2]; pts.a[k] = a; pts.s[k] = size; k++;
  };
  const nodePos = (i: number) => {
    const g = [pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]], q = irisTarget(i, N);
    const u = smooth(s * 1.15);
    return [lerp(g[0], q[0], u), lerp(g[1], q[1], u), lerp(g[2], q[2], u)];
  };
  const phaseCol = (i: number) => mix(CYAN, MAGENTA, 0.5 + 0.5 * Math.cos(th[i % N] - psi) * (1 - 0.7 * s));
  const np: number[][] = Array.from({ length: N }, (_, i) => nodePos(i));
  const grow = (i: number) => smooth((t - nodeBirth(i, N)) / 0.5);
  for (let i = 0; i < N; i++) { // nodes: size and brightness follow degree (hubs glow)
    const w = grow(i), h = Math.sqrt(degree[i] / maxDeg);
    put(np[i][0], np[i][1], np[i][2], phaseCol(i), w * (1.6 + 3 * h) * (1 + 0.5 * Math.sin(th[i])), 1.8 + 3.5 * h);
  }
  edges.forEach(([a, b], e) => { // edges, drawn as dotted lines that grow out of the older node
    const w = smooth((t - nodeBirth(b, N) - 0.2) / 0.7) * (1 - 0.85 * s);
    const col = mix(CYAN, MAGENTA, 0.35);
    for (let q = 0; q < SAMPLES; q++) {
      const u = (q + 0.5) / SAMPLES * w;
      put(lerp(np[a][0], np[b][0], u), lerp(np[a][1], np[b][1], u), lerp(np[a][2], np[b][2], u), col, 0.5 * w, 1.1);
    }
    // data pulse travelling old -> new, only on established edges
    const u = (t * 0.45 + pulsePhase[e]) % 1, on = smooth((t - 2.5) / 1.5) * w;
    put(lerp(np[a][0], np[b][0], u), lerp(np[a][1], np[b][1], u), lerp(np[a][2], np[b][2], u), [0.85, 1, 1], 2.4 * on, 2.6);
  });
  const lw = smooth((t - 4.5) / 2), calm = 1 - s;
  lay.forEach((p, i) => { // layered network: activations travel left to right as waves
    const l = Math.floor(i / PER), act = 0.5 + 0.5 * Math.sin(TAU * (0.5 * t - l * 0.18) + th[i % N] * 0.6);
    const q = irisTarget(N + i * 11, N + 400), u = smooth(s * 1.15);
    put(lerp(p[0], q[0], u), lerp(p[1], q[1], u), lerp(p[2], q[2], u), mix(MAGENTA, CYAN, act), lw * (0.3 + 2.4 * act), 2.6 + 2 * act);
  });
  for (const [a, b] of ledges) {
    const la = Math.floor(a / PER);
    for (let q = 0; q < 8; q++) {
      const u = (q + 0.5) / 8, wave = Math.pow(0.5 + 0.5 * Math.sin(TAU * (0.5 * t - (la + u) * 0.18)), 3);
      const A = lay[a], B = lay[b], qa = irisTarget(N + a * 11, N + 400), qb = irisTarget(N + b * 11, N + 400), uu = smooth(s * 1.15);
      const pa = [lerp(A[0], qa[0], uu), lerp(A[1], qa[1], uu), lerp(A[2], qa[2], uu)];
      const pb = [lerp(B[0], qb[0], uu), lerp(B[1], qb[1], uu), lerp(B[2], qb[2], uu)];
      put(lerp(pa[0], pb[0], u), lerp(pa[1], pb[1], u), lerp(pa[2], pb[2], u), mix(MAGENTA, CYAN, wave), lw * calm * (0.05 + 0.9 * wave), 1.1);
    }
  }
  for (let i = 0; i < FIB; i++) { // iris fibres, fade in with the awakening
    const [ra, rb] = fibA[i], rad = lerp(70, 345, ra), ang = (Math.floor(rb * 240) + 0.5 * ra) / 240 * TAU, pat = irisPattern(rad, ang);
    const swirl = ang + 0.15 * Math.sin(t * 0.8) * s;
    put(rad * Math.cos(swirl), rad * Math.sin(swirl), 0, mix(CYAN, [0.9, 0.95, 1], pat * pat),
      s * pat * 0.9, 1.5);
  }
  for (let i = 0; i < TUN; i++) { // tunnel behind the pupil: rings of light the camera flies through
    const [ra, rb] = tun[i], z = ra * 3600, ring = Math.pow(0.5 + 0.5 * Math.cos(z / 130 * TAU / 2), 6);
    const rad = 78 + 16 * Math.sin(z * 0.004), ang = rb * TAU * 7 + z * 0.002;
    put(rad * Math.cos(ang), rad * Math.sin(ang), z + 4, mix(CYAN, MAGENTA, 0.5 + 0.5 * Math.sin(z * 0.003)),
      s * (0.15 + 1.1 * ring) * Math.min(1, z / 200), 2.0);
  }
  return { k, s, coh };
}

export const Ch5: React.FC = () => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const ref = useRef<HTMLCanvasElement>(null);
  const model = useMemo(buildModel, []);
  const buf = useMemo(() => new Float32Array(width * height * 3), [width, height]);
  const t = frame / fps;
  useEffect(() => {
    const canvas = ref.current!, ctx = canvas.getContext("2d")!;
    buf.fill(0);
    const { k, s } = paint(model, t, frame);
    splat(buf, width, height, model.pts, k, cameraCh5(t), 5);
    const img = ctx.createImageData(width, height);
    tonemap(buf, width, height, img.data, { bg: BG, exposure: 1.3 });
    ctx.putImageData(img, 0, 0);
    const tmp = document.createElement("canvas"); tmp.width = width; tmp.height = height;
    tmp.getContext("2d")!.putImageData(img, 0, 0);
    ctx.globalCompositeOperation = "lighter"; // bloom
    ctx.filter = "blur(14px)"; ctx.globalAlpha = 0.9; ctx.drawImage(tmp, 0, 0);
    ctx.filter = "blur(40px)"; ctx.globalAlpha = 0.6; ctx.drawImage(tmp, 0, 0);
    ctx.filter = "none"; ctx.globalAlpha = 1;
    // final breakthrough: the pupil opens into cyan-white light for the hand-off to chapter 6
    const fl = smooth((t - 14.0) / 1.0) * s;
    if (fl > 0) {
      const g = ctx.createRadialGradient(width / 2, height / 2, 0, width / 2, height / 2, 700);
      g.addColorStop(0, `rgba(210,250,255,${0.9 * fl})`); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, width, height);
    }
    ctx.globalCompositeOperation = "source-over";
  }, [frame, t, buf, model, width, height]);
  return <AbsoluteFill><canvas ref={ref} width={width} height={height} /></AbsoluteFill>;
};
