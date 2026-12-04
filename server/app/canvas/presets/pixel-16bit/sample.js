function draw(ctx, f, n, W, H, T) {
  const k = T.k;
  const c = k.pxCell(ctx);
  const ff = k.pxStep(f, 4);
  // background: indigo + sparse stars + pixel ground strip
  k.pxRect(ctx, 0, 0, W, H, {color: T.bg});
  const r = k.rand(5);
  for (let i = 0; i < 40; i++) {
    const x = r() * W, y = r() * H * 0.7, tw = (Math.floor(ff / 8) + i) % 5 === 0;
    k.pxRect(ctx, x, y, c, c, {color: tw ? T.accent : T.dim, alpha: 0.6});
  }
  k.pxRect(ctx, 0, H * 0.9, W, H * 0.1, {color: '#257179'});
  k.pxRect(ctx, 0, H * 0.9, W, c * 2, {color: T.accent2});
  ctx.save();
  ctx.globalAlpha = k.enter(f) * k.exit(f, n);
  k.title(ctx, 'Prefill：一次读完整段提示词', {f, sub: '整段提示词一次并行送进 GPU'});
  const s = k.safe(ctx);
  const toks = ['请', '解释', '什么', '是', 'KV', '缓存'];
  const t1 = k.beatAt('并行', Math.round(n * 0.2));
  const t2 = k.beatAt('KV 缓存', Math.round(n * 0.45));
  const t3 = k.beatAt('首字延迟', Math.round(n * 0.8));
  const gx = W * 0.44, gy = s.y0 + (s.y1 - s.y0) * 0.55, gs = H * 0.34, gw = W * 0.22;
  // GPU block grows cell by cell
  k.node(ctx, gx, gy, gs, {text: 'GPU', w: gw, t: k.reveal(ff, Math.round(n * 0.06), 16)});
  // prompt tokens: typed in one by one, then all fly into the GPU at once on 并行
  k.label(ctx, '提示词', W * 0.1, s.y0 + H * 0.2, {size: 'small', color: T.dim});
  const fly = k.reveal(ff, t1, 24);
  const cs = H * 0.07;
  toks.forEach((tk, i) => {
    const at = Math.round(n * 0.04) + i * 4;
    if (ff < at) return;
    const x0 = W * 0.13, y0 = s.y0 + H * 0.27 + i * cs * 1.1;
    const col = i % 3, row = Math.floor(i / 3);
    const x1 = gx - gw * 0.3 + col * gw * 0.3, y1 = gy + row * cs * 1.3;
    const x = k.snap(ctx, x0 + (x1 - x0) * fly), y = k.snap(ctx, y0 + (y1 - y0) * fly);
    k.chip(ctx, x, y, cs, {text: tk, color: fly >= 1 ? T.accent : T.ink});
  });
  if (ff >= t1 - 2 && fly < 1) {
    k.label(ctx, '全部同时进入', W * 0.2, s.y0 + H * 0.2, {size: 'small', color: T.accent});
  }
  if (ff >= t1 + 28) {
    k.chip(ctx, gx, gy + gs * 0.5 + H * 0.075, H * 0.08, {text: '计算密集', color: T.accent2, t: 1});
  }
  // KV cache fills segment by segment
  const kx = W * 0.62, ky = gy - gs * 0.12;
  if (ff >= t2) {
    k.arrow(ctx, gx + gw / 2 + c * 2, ky, kx - c * 2, ky, {t: k.reveal(ff, t2, 8), color: T.ink});
    k.label(ctx, 'KV Cache', kx, ky - H * 0.09, {color: T.accent2, weight: 700});
    k.meter(ctx, kx, ky, H * 0.06, {t: k.reveal(ff, t2 + 6, 48), segs: 6, w: W * 0.24, color: T.accent2});
    if (ff >= t2 + 54) k.label(ctx, '每个词存一组 K / V', kx, ky + H * 0.06, {size: 'small', color: T.dim});
  }
  // TTFT timer
  if (ff >= t3) {
    const ty = gy + gs * 0.28;
    k.panel(ctx, 'TTFT 首字延迟', kx, ty, {size: 'label', maxW: W * 0.24, color: T.accent});
    k.meter(ctx, kx, ty + H * 0.18, H * 0.04, {t: k.reveal(ff, t3, 28), segs: 12, w: W * 0.24, color: T.accent});
  }
  ctx.restore();
  // exit: pixel dissolve in the last out_frames
  const out = 1 - k.exit(f, n);
  if (out > 0) k.pxDissolve(ctx, W, H, out, 9);
}
