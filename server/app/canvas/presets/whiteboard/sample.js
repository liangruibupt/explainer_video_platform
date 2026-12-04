function draw(ctx, f, n, W, H, T) {
  const k = T.k, s = k.safe(ctx), LW = H * 0.0037;
  k.board(ctx);
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);

  // Heading
  k.title(ctx, 'Prefill：一次读完整段提示词', {f});

  // Layout grid: token column, GPU, KV cache
  const c1 = s.x0 + s.w * 0.12, gx = s.x0 + s.w * 0.48, gy = H * 0.435;
  const gw = s.w * 0.2, gh = H * 0.28, cw = H * 0.11, sp = H * 0.085;
  const toks = ['今天', '北京', '的', '天气', '如何'];

  // Beat frames (fallbacks from scene progress)
  const pa = k.beatAt('并行', Math.round(n * 0.19));
  const kb = k.beatAt('KV 缓存', Math.round(n * 0.44));
  const tb = k.beatAt('首字延迟', Math.round(n * 0.79));
  // text must be complete by p = 0.6, so the TTFT words come in early; bar + red circle land on the beat
  const tt = Math.min(tb, Math.round(n * 0.6) - 22);

  // 1. Prompt tokens in a column, then all fly into the GPU together
  k.label(ctx, '提示词', c1, gy - 2 * sp - H * 0.075,
    {size: 'label', weight: 600, color: T.dim, align: 'center', t: k.reveal(f, 8, 14)});
  const m = k.reveal(f, pa, 30), gone = k.reveal(f, pa + 18, 12), arT = k.reveal(f, pa, 16);
  const ex = gx - gw / 2 - 16;
  toks.forEach((w, i) => {
    const y0 = gy + (i - 2) * sp, ty = gy + (i - 2) * sp * 0.5;
    const tin = k.reveal(f, 14 + i * 6, 16);
    const sx = c1 + cw / 2 + 14;
    k.arrow(ctx, sx, y0, ex, ty, {t: arT, seed: 40 + i, width: LW * 0.8});
    if (m > 0) {
      // ghost of the token left behind, in dim grey
      k.panel(ctx, w, c1, y0, {anchor: 'center', align: 'center', minW: cw, seed: 20 + i,
        color: T.dim, stroke: T.dim, alpha: 0.55 * m});
    }
    const x = c1 + (gx - gw * 0.15 - c1) * m, y = y0 + (ty - y0) * m;
    k.panel(ctx, w, x, y, {anchor: 'center', align: 'center', minW: cw, seed: 20 + i,
      t: tin, alpha: 1 - gone});
  });

  // 2. GPU block with live compute strokes
  k.markerBox(ctx, gx - gw / 2, gy - gh / 2, gw, gh, {t: k.reveal(f, 24, 18), width: LW * 1.2, seed: 5});
  k.label(ctx, 'GPU', gx, gy - gh / 2 + H * 0.055,
    {size: 'subtitle', weight: 800, align: 'center', t: k.reveal(f, 34, 14)});
  const act = k.reveal(f, pa + 18, 15);
  if (act > 0) {
    for (let i = 0; i < 4; i++) {
      const ly = gy - H * 0.01 + i * H * 0.034;
      const len = gw * 0.62 * (0.3 + 0.7 * Math.abs(Math.sin(f * 0.16 + i * 1.3)));
      const lx = gx - gw * 0.31;
      k.wobblyLine(ctx, [[lx, ly], [lx + len, ly]],
        {t: 1, width: LW * 0.8, wobble: 0.8, seed: 60 + i, alpha: act, color: T.ink});
    }
  }

  // 3. "计算密集" note under the GPU
  k.panel(ctx, '计算密集', gx, gy + gh / 2 + H * 0.065,
    {anchor: 'center', align: 'center', seed: 77, t: k.reveal(f, pa + 40, 18)});

  // 4. KV cache bar grows cell by cell (blue = data)
  const kx = gx + gw / 2 + s.w * 0.09, cs = H * 0.08, cg = H * 0.013;
  k.arrow(ctx, gx + gw / 2 + 16, gy, kx - 18, gy, {t: k.reveal(f, kb - 12, 14), seed: 81});
  k.label(ctx, 'KV Cache', kx, gy - cs / 2 - H * 0.045,
    {size: 'label', weight: 800, t: k.reveal(f, kb, 15)});
  for (let i = 0; i < 5; i++) {
    const ct = k.reveal(f, kb + 6 + i * 8, 14), cx = kx + i * (cs + cg);
    k.markerBox(ctx, cx, gy - cs / 2, cs, cs, {t: ct, color: T.accent2, width: LW, seed: 90 + i});
    k.label(ctx, String(i + 1), cx + cs / 2, gy,
      {size: 'label', weight: 800, color: T.accent2, align: 'center', alpha: k.reveal(f, kb + 12 + i * 8, 8)});
  }
  k.label(ctx, '每个词一份 K / V', kx, gy + cs / 2 + H * 0.045,
    {size: 'label', weight: 500, color: T.dim, t: k.reveal(f, kb + 20, 16)});

  // 5. TTFT: words early, timer bar and the single red circle on the beat
  const yT = s.y1 - H * 0.1;
  const r1 = k.label(ctx, 'TTFT', s.x0, yT, {size: 'subtitle', weight: 800, t: k.reveal(f, tt, 12)});
  k.label(ctx, '首字延迟', r1.x + r1.w + H * 0.025, yT,
    {size: 'label', weight: 600, t: k.reveal(f, tt + 6, 14)});
  const by = yT + H * 0.062, bt = k.reveal(f, tb, 20);
  k.markerLine(ctx, [[s.x0, by - H * 0.014], [s.x0, by + H * 0.014]], {t: bt * 3, seed: 97, color: T.accent2, width: LW});
  k.arrow(ctx, s.x0, by, s.x0 + s.w * 0.38, by, {t: bt, color: T.accent2, seed: 99});
  k.circleMark(ctx, r1.x + r1.w / 2, yT, r1.w + H * 0.05, r1.h + H * 0.03, {t: k.reveal(f, tb + 12, 18)});

  ctx.restore();
}