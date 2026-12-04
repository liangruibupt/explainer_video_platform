function draw(ctx, f, n, W, H, T) {
  const k = T.k, sf = k.safe(ctx), a = k.exit(f, n), cl = k.clamp;
  // background: vignette + grain every frame
  k.vignette(ctx, W, H, 0.55, 'rgba(0,0,0,0.55)');
  k.grain(ctx, W, H, 7, { n: 900, color: T.ink, alpha: 0.05 });
  ctx.save();
  ctx.globalAlpha = a;
  // decorative meander bands top and bottom
  k.fretBorder(ctx, W * 0.06, W * 0.94, H * 0.035, H * 0.014, { t: k.reveal(f, 0, 26), alpha: 0.7 });
  k.fretBorder(ctx, W * 0.06, W * 0.94, H * 0.972, H * 0.014, { t: k.reveal(f, 0, 26), alpha: 0.7 });
  k.title(ctx, 'Prefill：一次读完整段提示词', { f });
  k.vtext(ctx, '预填充', W * 0.965, H * 0.2, { t: k.reveal(f, 10, 30), color: T.dim });

  // beat cues (text reveals are capped so all text is in before p = 0.55)
  const tPar = k.beatAt('并行', Math.round(n * 0.19));
  const tKV = k.beatAt('KV 缓存', Math.round(n * 0.44));
  const tT = k.beatAt('首字延迟', Math.round(n * 0.79));
  const cap = Math.round(n * 0.5) - 18;
  const tx = v => Math.min(v, cap);

  // layout
  const tokX = W * 0.156, gx = W * 0.375, gy = H * 0.268, gw = H * 0.352, gh = H * 0.352;
  const gcx = gx + gw / 2, gcy = gy + gh / 2;
  const toks = ['请', '介绍', '一下', '长城', '的历史'];
  const ty = i => H * 0.278 + i * H * 0.079;

  // prompt tokens column
  k.label(ctx, '提示词 Prompt', tokX, H * 0.222, { color: T.dim, align: 'center', alpha: k.reveal(f, 14, 16) });
  const lit = k.reveal(f, tPar, 10);
  toks.forEach((s, i) => {
    const r = k.reveal(f, tx(20 + i * 6), 16);
    k.panel(ctx, s, tokX - (1 - r) * 30, ty(i), {
      anchor: 'center', align: 'center', fill: 'none', alpha: r,
      stroke: lit > 0.5 ? T.accent : T.dim
    });
  });

  // parallel arrow + label
  const ax0 = W * 0.229, ax1 = gx - W * 0.012;
  k.arrow(ctx, ax0, gcy, ax1, gcy, { t: k.reveal(f, tPar - 6, 22), width: 3 });
  k.label(ctx, '一次并行', (ax0 + ax1) / 2, gcy - H * 0.045, { align: 'center', color: T.ink, alpha: k.reveal(f, tx(tPar), 16) });

  // GPU card
  const comp = k.reveal(f, tPar + 22, 12);
  k.card(ctx, gx, gy, gw, gh, { t: k.reveal(f, 18, 28), active: comp > 0.5 });
  k.label(ctx, 'GPU', gcx, gy + H * 0.05, { size: 'subtitle', weight: 700, align: 'center', alpha: k.reveal(f, 24, 16) });
  // compute grid: cells pulse while computing
  const cs = H * 0.052, cg = H * 0.018, gx0 = gcx - (4 * cs + 3 * cg) / 2, gy0 = gy + H * 0.1;
  for (let r = 0; r < 3; r++) for (let c = 0; c < 4; c++) {
    const i = r * 4 + c, x = gx0 + c * (cs + cg), y = gy0 + r * (cs + cg);
    const pulse = 0.25 + 0.75 * comp * Math.max(0, Math.sin(f * 0.22 - i * 0.9));
    k.trace(ctx, [[x, y], [x + cs, y], [x + cs, y + cs], [x, y + cs], [x, y]], {
      t: k.reveal(f, 30 + i * 2, 20), width: 2, color: pulse > 0.6 ? T.accent : T.dim, alpha: Math.max(0.35, pulse)
    });
  }

  // tokens fly into the GPU all at once
  if (f >= tPar) {
    const u = k.ease((f - tPar) / 30, 'easeInOutCubic');
    toks.forEach((s, i) => {
      const sx = tokX + W * 0.04, sy = ty(i), ex = gcx, ey = gcy + (i - 2) * H * 0.02;
      const x = sx + (ex - sx) * u, y = sy + (ey - sy) * u, z = H * 0.026;
      const al = 1 - cl((u - 0.8) / 0.2);
      if (al > 0) k.card(ctx, x - z / 2, y - z / 2, z, z, { active: true, alpha: al });
    });
  }

  // compute-bound tag
  k.panel(ctx, '计算密集', gcx, gy + gh + H * 0.045, {
    anchor: 'center', align: 'center', fill: 'none', stroke: T.accent, weight: 700,
    alpha: k.reveal(f, tx(tPar + 34), 18)
  });

  // KV Cache grows out of the GPU, one cell per token
  const kx = gx + gw + W * 0.04, ky = gcy - H * 0.037, kw = H * 0.083, kh = H * 0.074, kgap = H * 0.011;
  k.trace(ctx, [[gx + gw, gcy], [kx, gcy]], { t: k.reveal(f, tKV, 12), width: 3 });
  k.label(ctx, 'KV Cache', kx, ky - H * 0.04, { weight: 700, color: T.ink, alpha: k.reveal(f, tx(tKV), 18) });
  toks.forEach((s, i) => {
    const r = k.reveal(f, tKV + 6 + i * 8, 18), x = kx + i * (kw + kgap);
    k.card(ctx, x, ky, kw, kh, { t: r, active: true });
    [0.33, 0.67].forEach(q => k.trace(ctx, [[x + kw * 0.2, ky + kh * q], [x + kw * 0.8, ky + kh * q]], {
      t: cl(r * 1.4 - 0.4), width: 2, color: q < 0.5 ? T.accent : T.dim
    }));
  });
  k.label(ctx, '每个词各存一份 K、V', kx, ky + kh + H * 0.04, { size: 'small', color: T.dim, alpha: k.reveal(f, tx(tKV + 18), 16) });

  // TTFT ruler and timer bar
  const rx = tokX, rw = W * 0.625, ry = H * 0.76;
  k.ruler(ctx, rx, ry, rw, { t: k.reveal(f, 96, 30), ticks: 12 });
  k.label(ctx, 'TTFT 首字延迟', rx, ry - H * 0.056, { weight: 700, color: T.ink, alpha: k.reveal(f, tx(tT), 16) });
  const u = k.reveal(f, tT, 40), endX = rx + rw * 0.6;
  if (u > 0) k.trace(ctx, [[rx, ry], [endX, ry]], { t: u, width: Math.max(6, H * 0.006) });
  k.node(ctx, endX, ry, H * 0.012, { t: k.reveal(f, tT + 34, 16) });

  ctx.restore();
}