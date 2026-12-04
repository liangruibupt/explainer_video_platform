function draw(ctx, f, n, W, H, T) {
  const k = T.k, sf = k.safe(ctx), D = Math.round(0.6 * n);
  // clamp text cue so its reveal finishes before p = 0.6
  const tA = (at, dur) => Math.min(at, D - dur);
  const R = (at, dur) => k.reveal(f, at, dur);

  // background first, fully opaque, same seed every scene
  k.paperFiber(ctx, W, H, 7);
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);

  // beats
  const bP = k.beatAt('并行', Math.round(n * 0.18));
  const bK = k.beatAt('KV 缓存', Math.round(n * 0.43));
  const bT = k.beatAt('首字延迟', Math.round(n * 0.78));

  // atmosphere: faint distant mountains, drawing slowly across the whole scene
  k.mountains(ctx, sf.x0, sf.y1, sf.w, H * 0.1, { t: R(10, n * 0.8), alpha: 0.35, seed: 41 });

  // heading
  k.title(ctx, 'Prefill：一次读完整段提示词', { f, sub: '整段提示词一次性并行送进 GPU' });

  // calligraphic keyword (the single vermilion word) + brush sweep
  const kw = k.keyword(ctx, '并行', sf.x1, sf.y0 + H * 0.06, H * 0.12,
    { t: R(tA(bP, 30), 30), color: T.accent, align: 'right' });
  k.brushMark(ctx, kw.x, kw.y + kw.h + H * 0.012, kw.w, { t: R(bP + 30, 30) });

  // GPU block
  const gx = W * 0.333, gy = H * 0.28, gw = W * 0.28, gh = H * 0.37;
  k.inkCard(ctx, gx, gy, gw, gh, { t: R(18, 36), wash: true, width: H * 0.004, seed: 61 });
  k.label(ctx, 'GPU', gx, gy - H * 0.015, { weight: 700, alpha: R(30, 20) });

  // prompt tokens: appear in a column, then all fly into the GPU at once
  const toks = ['请', '解释', '大', '模型', '推理'];
  const sx = sf.x0 + W * 0.08, tx = gx + W * 0.05;
  const ty = i => gy + H * 0.055 + i * H * 0.067;
  const fly = R(bP, 30);
  k.vtext(ctx, '提示词', sf.x0 + H * 0.01, ty(0) - H * 0.02, { t: R(6, 30) });
  toks.forEach((s, i) => {
    const x = sx + (tx - sx) * fly, y = ty(i);
    if (fly > 0 && fly < 1)
      k.wobblyLine(ctx, [[sx, y], [x - H * 0.04, y]], { color: T.dim, width: H * 0.0025, wobble: 1.2, seed: 140 + i, alpha: 0.5 * Math.sin(Math.PI * fly) });
    k.panel(ctx, s, x, y, { size: H * 0.031, pad: H * 0.009, anchor: 'center', align: 'center', t: R(8 + i * 6, 24), seed: 70 + i });
  });

  // parallel compute lanes inside the GPU, all drawn at the same time
  const lx0 = tx + H * 0.05, lx1 = gx + gw - H * 0.07, lt = R(bP + 24, 24);
  toks.forEach((s, i) => {
    const y = ty(i);
    k.arrow(ctx, lx0, y, lx1, y, { t: lt, color: T.dim, width: H * 0.0025, head: H * 0.012, seed: 80 + i });
    k.inkNode(ctx, gx + gw - H * 0.045, y, H * 0.017, { t: R(bP + 44, 16), fill: true, seed: 90 + i });
    if (f > bP + 48) {
      const u = ((f - bP - 48) / 40 + i * 0.17) % 1;
      ctx.save();
      ctx.globalAlpha *= 0.6 * Math.sin(Math.PI * u);
      ctx.fillStyle = T.ink;
      ctx.beginPath(); ctx.arc(lx0 + (lx1 - lx0) * u, y, H * 0.006, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }
  });

  // KV cache bar grows cell by cell
  const kx = gx + gw + W * 0.045, kw2 = sf.x1 - kx, ky = gy + gh / 2;
  const gap = H * 0.01, cw = (kw2 - 4 * gap) / 5, ch = H * 0.075;
  k.arrow(ctx, gx + gw + H * 0.01, ky, kx - H * 0.012, ky, { t: R(bK, 20), seed: 100 });
  k.label(ctx, 'KV Cache', kx + kw2 / 2, ky - H * 0.075,
    { weight: 700, align: 'center', baseline: 'middle', alpha: R(tA(bK, 20), 20), maxW: kw2 });
  toks.forEach((s, i) => {
    const r = R(tA(bK + 8 + i * 7, 20), 20), cx = kx + i * (cw + gap);
    k.inkCard(ctx, cx, ky - ch / 2, cw, ch, { t: r, wash: true, seed: 110 + i });
    k.label(ctx, 'KV', cx + cw / 2, ky, { align: 'center', baseline: 'middle', alpha: r, maxW: cw - H * 0.01 });
  });
  k.label(ctx, '每个词各存一份 K、V', kx + kw2 / 2, ky + H * 0.085,
    { color: T.dim, align: 'center', baseline: 'middle', alpha: R(tA(bK + 20, 20), 20), maxW: kw2 });

  // bottom annotations
  const py = H * 0.718;
  k.panel(ctx, '计算密集型', gx + gw / 2, py,
    { anchor: 'center', align: 'center', t: R(tA(bP + 50, 26), 26), seed: 120 });
  k.panel(ctx, 'TTFT · 首字延迟', kx + kw2 / 2, py,
    { anchor: 'center', align: 'center', t: R(tA(bT, 26), 26), seed: 121 });

  // TTFT timer bar: runs from the prompt to the first output, then a seal stamps
  const lineY = H * 0.8, xe = sf.x1 - H * 0.09, tt = R(bT, 32);
  const tick = (x, a, s) => k.wobblyLine(ctx, [[x, lineY - H * 0.015], [x, lineY + H * 0.015]],
    { color: T.ink, width: H * 0.003, wobble: 0.6, seed: s, alpha: a });
  tick(sx, R(bT - 4, 10), 150);
  k.wobblyLine(ctx, [[sx, lineY], [xe, lineY]], { t: tt, color: T.dim, width: H * 0.003, wobble: 1.2, seed: 151 });
  if (tt > 0) tick(sx + (xe - sx) * tt, 1, 152);
  k.seal(ctx, xe + H * 0.045, lineY, H * 0.055, '首字', { t: R(bT + 30, 12) });

  ctx.restore();
}