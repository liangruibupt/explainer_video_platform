function draw(ctx, f, n, W, H, T) {
  const k = T.k, s = k.safe(ctx), ex = k.exit(f, n);
  const cl = v => (v > 1 ? 1 : v > 0 ? v : 0);
  const R = (at, d) => k.reveal(f, at, d);
  ctx.save(); ctx.globalAlpha = ex;

  // timing (beats with fallbacks); text starts are clamped so all text is in by p = 0.6
  const lim = Math.round(n * 0.6) - 22;
  const flyAt = k.beatAt('并行', 55), kvAt = k.beatAt('KV 缓存', 130), ttAt = k.beatAt('首字延迟', 235);
  const tx = at => Math.min(at, lim);

  // faint grid (scene has a plot) + title
  k.grid(ctx, H * 0.06, { t: R(0, 20) });
  k.title(ctx, 'Prefill：一次读完整段提示词', { f });

  // ---- top row: prompt tokens -> GPU -> KV cache ----
  const rowY = H * 0.33, tw = H * 0.085, gap = H * 0.018, tx0 = s.x0 + H * 0.02;
  const gx = W * 0.5, gw = H * 0.24, gh = H * 0.17;
  const words = ['解释', '一下', '什么', '是', 'KV', '缓存'];
  const fly = R(flyAt, 36);
  k.label(ctx, '提示词（n 个 token）', tx0, rowY - tw / 2 - H * 0.045, { color: T.dim, alpha: R(tx(30), 20) });
  words.forEach((w, i) => {
    const x0 = tx0 + i * (tw + gap) + tw / 2, a = R(14 + i * 5, 22);
    // ghost outline that stays behind once the token has left
    if (fly > 0) {
      k.node(ctx, x0, rowY, tw, tw, { t: 1, color: T.dim, alpha: 0.5 * fly });
      k.label(ctx, w, x0, rowY, { align: 'center', color: T.dim, alpha: fly, size: H * 0.032 });
    }
    // the token itself: all of them fly into the GPU at the same time, shrinking as they merge
    const x = x0 + (gx - x0) * fly, sz = tw * (1 - 0.65 * fly), al = 1 - cl((fly - 0.7) / 0.3);
    if (al > 0) {
      k.node(ctx, x, rowY, sz, sz, { t: a, alpha: al });
      k.label(ctx, w, x, rowY, { align: 'center', size: H * 0.032, alpha: cl((a - 0.4) / 0.6) * (1 - cl(fly * 3)) });
    }
  });

  // GPU block: yellow and pulsing while it computes
  const active = f >= flyAt + 30 && f < kvAt + 60;
  const sc = active ? 1 + 0.035 * Math.sin((f - flyAt) * 0.45) : 1;
  k.node(ctx, gx, rowY, gw * sc, gh * sc, { t: R(20, 30), label: 'GPU', hi: active });

  // KV cache cells growing one by one
  const cw = H * 0.07, cg = H * 0.012, kx0 = gx + gw / 2 + H * 0.06;
  k.arrow(ctx, gx + gw / 2 + H * 0.008, rowY, kx0 - H * 0.01, rowY, { t: R(kvAt - 12, 14), color: T.dim });
  k.label(ctx, 'KV Cache', kx0, rowY - cw * 0.7 - H * 0.045, { color: T.accent2, weight: 600, alpha: R(tx(kvAt), 20) });
  words.forEach((w, i) => {
    const t = R(kvAt + i * 7, 18), cx = kx0 + i * (cw + cg) + cw / 2;
    if (t > 0) k.node(ctx, cx, rowY + (1 - t) * H * 0.03, cw, cw * 1.4, { t, alpha: t });
  });
  const kvW = 6 * cw + 5 * cg;
  k.brace(ctx, kx0, rowY + cw * 0.7 + H * 0.02, kvW, { t: R(tx(kvAt + 42), 24), label: '每个 token 一份' });

  // ---- bottom left: compute load over time ----
  const ax = s.x0 + H * 0.06, ay = s.y1 - H * 0.05, aw = W * 0.4, ah = H * 0.25;
  k.axes(ctx, ax, ay, aw, ah, 8, { t: R(40, 30), xLabel: 't', yLabel: '算力负载' });
  const sm = (a, b, u) => k.ease(cl((u - a) / (b - a)), 'easeInOutCubic');
  const fn = u => 0.06 + 0.82 * sm(0.02, 0.1, u) - 0.74 * sm(0.58, 0.66, u)
    + 0.025 * Math.sin(u * 60) * (sm(0.1, 0.14, u) - sm(0.56, 0.58, u));
  const mU = 0.62;
  const pt = f < ttAt ? mU * cl((f - flyAt) / Math.max(1, ttAt - flyAt))
    : mU + (1 - mU) * cl((f - ttAt) / Math.max(1, n - 16 - ttAt));
  k.plotFn(ctx, fn, ax, ay, aw, ah, { t: pt, color: T.accent2 });
  k.label(ctx, '计算密集', ax + aw * 0.32, ay - ah * 0.88 - H * 0.05, { align: 'center', color: T.accent, weight: 600, alpha: R(tx(flyAt + 40), 20) });

  // TTFT mark: dashed line + label, timer sweep along the time axis at the beat
  const mx = ax + aw * mU, ma = R(tx(150), 20);
  if (ma > 0) {
    ctx.save(); ctx.globalAlpha *= ma; ctx.strokeStyle = T.accent; ctx.lineWidth = H * 0.0025;
    ctx.setLineDash([H * 0.012, H * 0.01]); ctx.beginPath();
    ctx.moveTo(mx, ay); ctx.lineTo(mx, ay - ah * ma); ctx.stroke(); ctx.restore();
  }
  k.label(ctx, 'TTFT', mx, ay - ah - H * 0.03, { align: 'center', color: T.accent, weight: 700, alpha: ma });
  k.underline(ctx, ax, ay + H * 0.03, aw * mU, { t: R(ttAt, 30) });

  // ---- bottom right: formula TTFT ≈ t_prefill(n), term by term ----
  const cx = W * 0.73, fy = H * 0.64, fs = H * 0.075, ss = fs * 0.55;
  const ff = z => 'italic 400 ' + Math.round(z) + 'px "Noto Serif CJK SC", serif';
  const hiT = f >= ttAt;
  const pieces = [['TTFT', fs, 0, hiT], [' ≈ ', fs, 0, false], ['t', fs, 0, false],
    ['prefill', ss, fs * 0.32, false], ['(n)', fs, 0, !hiT]];
  ctx.save();
  const ws = pieces.map(p => { ctx.font = ff(p[1]); return ctx.measureText(p[0]).width; });
  ctx.restore();
  const fa = Math.min(flyAt + 60, 115), up = (f - fa) / 10;
  let x = cx - ws.reduce((a, b) => a + b, 0) / 2;
  const ttX = x;
  pieces.forEach((p, i) => {
    const a = cl(up - i);
    if (a > 0) k.formula(ctx, [{ s: p[0], hi: p[3] && f >= fa }], x + ws[i] / 2, fy + p[2] + (1 - a) * H * 0.015, { size: p[1], alpha: ex * a });
    x += ws[i];
  });
  k.underline(ctx, ttX, fy + fs * 0.62, ws[0], { t: R(ttAt, 24) });
  k.label(ctx, 'n = 提示词 token 数', cx, fy + H * 0.11, { align: 'center', color: T.dim, alpha: R(tx(fa + 40), 20) });

  ctx.restore();
}