function draw(ctx, f, n, W, H, T) {
  const k = T.k, A = T.accent, A2 = T.accent2, s = k.safe(ctx);
  const rb = ((T.style || {}).motion || {}).reveal_by || 0.6;
  // text must be fully shown by reveal_by: start = min(beat, 0.6n - dur)
  const textBy = (at, dur) => Math.max(0, Math.min(at, Math.floor(n * rb) - dur));
  const lin = (at, dur) => k.ease((f - at) / dur, 'linear');
  const bPar = k.beatAt('并行', Math.round(n * 0.2));
  const bKV = k.beatAt('KV 缓存', Math.round(n * 0.45));
  const bTT = k.beatAt('首字延迟', Math.round(n * 0.8));

  ctx.save();
  ctx.globalAlpha = k.exit(f, n);
  k.title(ctx, 'Prefill：一次读完整段提示词', { f, sub: '整段提示词并行送进 GPU' });

  // layout: diagram centre at ~49% of the safe box (~0.45H)
  const cy = s.y0 + s.h * 0.49, cs = H * 0.085, pitch = cs * 1.18;
  const toks = ['请', '解释', 'KV', '缓存', '原理'];
  const tx = i => s.x0 + pitch * (i + 0.5), rowR = s.x0 + pitch * toks.length;
  const gx = s.x0 + s.w * 0.5, gw = H * 0.3, gh = H * 0.28;

  // prompt row label
  k.label(ctx, '提示词 Prompt', s.x0, cy - cs * 0.5 - H * 0.045, { color: T.dim, alpha: k.reveal(f, 6, 18) });

  // parallel arrow into the GPU (under the chips)
  k.arrow(ctx, rowR + H * 0.012, cy, gx - gw / 2 - H * 0.018, cy, { t: k.reveal(f, bPar, 20), color: A });

  // all chips leave together: same start frame, same easing
  const fly = k.ease((f - bPar) / 30, 'easeInOutCubic');
  if (fly > 0) toks.forEach((t, i) => k.tokenChip(ctx, tx(i), cy, cs, { ghost: true, alpha: fly }));
  const flyA = 1 - lin(bPar + 24, 8);
  if (flyA > 0) toks.forEach((t, i) => {
    const x = tx(i) + (gx - tx(i)) * fly;
    k.tokenChip(ctx, x, cy, cs, { text: t, t: k.reveal(f, 10 + i * 6, 16), scale: 1 - 0.5 * fly, alpha: flyA });
  });

  // label below the arrow, only after the chips have landed
  k.label(ctx, '并行 ×5', (rowR + gx - gw / 2) / 2, cy + cs * 0.5 + H * 0.04,
    { align: 'center', color: A, weight: 700, alpha: k.reveal(f, textBy(bPar + 30, 14), 14) });

  // GPU: busy once the tokens arrive
  const busy = 0.15 + 0.85 * k.reveal(f, bPar + 22, 20);
  k.gpuBlock(ctx, gx, cy, gw, gh, { t: k.reveal(f, 14, 22), busy, phase: f });

  // KV cache grows cell by cell
  const kx = gx + gw / 2 + H * 0.09, kw = s.x1 - kx, kvA = k.reveal(f, textBy(bKV, 14), 14);
  k.arrow(ctx, gx + gw / 2 + H * 0.012, cy, kx - H * 0.015, cy, { t: k.reveal(f, bKV, 14), color: A });
  k.kvBar(ctx, kx, cy, kw, H * 0.07, { cells: 5, filled: 5 * lin(bKV + 6, 50), label: 'KV Cache', alpha: kvA, flash: 0.5 + 0.5 * Math.sin(f * 0.12) });
  k.label(ctx, '每个词一组 K、V', kx, cy + H * 0.035 + H * 0.045, { color: T.dim, alpha: k.reveal(f, textBy(bKV + 20, 16), 16) });

  // bottom annotations: compute-bound badge + TTFT timer ending in the first output token
  const by = s.y1 - H * 0.075;
  k.panel(ctx, '计算密集 · Compute-bound', s.x0, by - H * 0.036, {
    color: A, stroke: A, fill: k.tint(A, 0.12), weight: 700, maxW: s.w * 0.45,
    alpha: k.reveal(f, textBy(bKV + 30, 20), 20) });
  const ts = cs * 0.75;
  ctx.save(); ctx.font = k.font('label', 600, H);
  const chipW = Math.max(ts, ctx.measureText('首字').width + H * 0.032 * 0.8);
  ctx.restore();
  const chipX = s.x1 - chipW / 2, tbx = s.x0 + s.w * 0.52, tbw = chipX - chipW / 2 - H * 0.03 - tbx;
  const ttA = k.reveal(f, textBy(bTT, 16), 16), tt = lin(bTT, 36);
  k.timerBar(ctx, tbx, by + H * 0.012, tbw, H * 0.03, { t: tt, label: 'TTFT 首字延迟', alpha: ttA });
  // "首字" slot visible with the label; turns into a solid orange chip when the timer ends
  k.tokenChip(ctx, chipX, by + H * 0.012, ts, { text: '首字', ghost: true, alpha: ttA });
  k.tokenChip(ctx, chipX, by + H * 0.012, ts, { text: '首字', color: A2, t: k.reveal(f, bTT + 36, 12) });

  ctx.restore();
}