import React, { useEffect, useMemo, useRef } from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import {
  cameraBigBang, cameraGalaxy, evalBigBang, evalGalaxies, flashIntensity, makeBigBang, makeGalaxies,
} from "./fieldmath.js";
import { makePoints, splat, tonemap } from "./pointrender.js";

export type FieldScene = "bigbang" | "galaxy";

export interface ParticleFieldProps {
  scene: FieldScene;
  /** Seed: the same seed + frame always renders the same image. */
  seed?: number;
  /** Transparent background so a chapter can overlay the field on other footage (G5, chapter 6). */
  transparent?: boolean;
  /** Override the time (seconds) instead of using the current Remotion frame. */
  time?: number;
  /** Render scale of the particle buffer (1 = full size, 0.5 = half-res, upscaled). */
  quality?: number;
}

const BG = [4 / 255, 6 / 255, 13 / 255]; // palette "void"

/**
 * Reusable 3D particle field drawn with a software splatter onto a 2D canvas (no WebGL, so it
 * renders on headless CPU-only render hosts). `scene` picks the Big Bang or galaxy sequence.
 */
export const ParticleField: React.FC<ParticleFieldProps> = ({ scene, seed, transparent = false, time, quality = 1 }) => {
  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();
  const ref = useRef<HTMLCanvasElement>(null);
  const W = Math.round(width * quality), H = Math.round(height * quality);
  const model = useMemo(() => {
    if (scene === "bigbang") { const f = makeBigBang(seed ?? 1); return { f, pts: makePoints(f.total) }; }
    const f = makeGalaxies(seed ?? 2); return { f, pts: makePoints(f.total) };
  }, [scene, seed]);
  const buf = useMemo(() => new Float32Array(W * H * 3), [W, H]);
  const t = time ?? frame / fps;

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d")!;
    buf.fill(0);
    const { f, pts } = model as any;
    const cam = scene === "bigbang" ? cameraBigBang(t) : cameraGalaxy(t);
    (cam as any).focal *= quality;
    if (scene === "bigbang") evalBigBang(f, t, pts); else evalGalaxies(f, t, pts);
    splat(buf, W, H, pts, f.total, cam, scene === "bigbang" ? 3.2 : 0.9);
    const img = ctx.createImageData(W, H);
    tonemap(buf, W, H, img.data, { bg: BG, transparent, exposure: 1.15 });
    ctx.putImageData(img, 0, 0);
    // bloom: blurred copy of the frame added back on top
    const tmp = document.createElement("canvas"); tmp.width = W; tmp.height = H;
    tmp.getContext("2d")!.putImageData(img, 0, 0);
    ctx.globalCompositeOperation = "lighter";
    ctx.filter = `blur(${Math.round(14 * quality)}px)`; ctx.globalAlpha = 0.9; ctx.drawImage(tmp, 0, 0);
    ctx.filter = `blur(${Math.round(40 * quality)}px)`; ctx.globalAlpha = 0.6; ctx.drawImage(tmp, 0, 0);
    ctx.filter = "none"; ctx.globalAlpha = 1;
    if (scene === "bigbang") { // singularity flash
      const fl = flashIntensity(t), R = (180 + 900 * Math.min(1, t / 1.2)) * quality;
      const g = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, R);
      g.addColorStop(0, `rgba(255,255,255,${Math.min(1, fl)})`);
      g.addColorStop(0.25, `rgba(190,220,255,${Math.min(1, fl) * 0.5})`);
      g.addColorStop(1, "rgba(120,160,255,0)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    }
    ctx.globalCompositeOperation = "source-over";
  }, [t, scene, transparent, model, buf, W, H, quality]);

  return (
    <AbsoluteFill style={transparent ? undefined : { background: "#04060d" }}>
      <canvas ref={ref} width={W} height={H} style={{ width, height }} />
      {!transparent && (
        <AbsoluteFill style={{ background: "radial-gradient(ellipse at center, rgba(0,0,0,0) 55%, rgba(0,0,0,0.55) 100%)" }} />
      )}
    </AbsoluteFill>
  );
};
