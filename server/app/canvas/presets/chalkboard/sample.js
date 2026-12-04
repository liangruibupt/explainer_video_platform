function draw(ctx, f, n, W, H, T) {
  const k = T.k, s = k.safe(ctx);
  // background first, every frame (not faded)
  k.chalkDust(ctx, W, H, 7, {});
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);
  // text reveals must finish before p = 0.6
  const lim = n * 0.6, tx = (at, d) => Math.min(at, lim - d);
  const bP = k.beatAt('并行', 55), bK = k.beatAt('KV 缓存', 130), bT = k.beatAt('首字延迟', 235);

  // 1. heading writes on first
  k.title(ctx, 'Prefill：一次读完整段提示词', {f});

  // 2. prompt tokens, written one by one in a column
  const toks = ['什', '么', '是', '黑', '洞', '？'];
  const cx0 = s.x0 + 110, ty = i => 318 + i * 78;
  k.label(ctx, '提示词', cx0, 262, {align: 'center', color: T.dim, alpha: k.reveal(f, 14, 14)});
  toks.forEach((t, i) => k.panel(ctx, t, cx0, ty(i), {
    anchor: 'center', align: 'center', pad: 12, t: k.reveal(f, 18 + i * 5, 16), seed: 30 + i
  }));

  // 3. GPU block with 2x3 slots
  const gx = 900, gy = 500, G = 340;
  const sx = i => gx + ((i % 3) - 1) * 100, sy = i => gy + 15 + Math.floor(i / 3) * 95;
  k.outline(ctx, gx - G / 2, gy - G / 2, G, G, {t: k.reveal(f, 30, 24), width: H * 0.006, seed: 41});
  k.label(ctx, 'GPU', gx, gy - G / 2 + 42, {
    align: 'center', weight: 700, size: 'subtitle', alpha: k.reveal(f, 40, 14)
  });

  // 4. beat "并行": arrow + every token flies into the GPU at once
  const aP = k.reveal(f, bP, 18), ax1 = cx0 + 95, ax2 = gx - G / 2 - 20;
  k.arrow(ctx, ax1, gy, ax2, gy, {t: aP, color: T.accent, seed: 51});
  k.label(ctx, '并行，一次送入', (ax1 + ax2) / 2, gy - 52, {
    align: 'center', color: T.accent, weight: 700, alpha: aP, maxW: ax2 - ax1
  });
  const fl = k.ease((f - bP) / 36, 'easeInOutCubic');
  if (f >= bP) toks.forEach((t, i) => {
    const x = cx0 + (sx(i) - cx0) * fl;
    const y = ty(i) + (sy(i) - ty(i)) * fl - Math.sin(fl * Math.PI) * 60;
    const land = fl >= 1, pul = 0.5 + 0.5 * Math.abs(Math.sin(f * 0.18 + i * 1.3));
    k.outline(ctx, x - 34, y - 32, 68, 64, {
      color: land ? T.accent : T.ink, alpha: land ? 0.35 + 0.65 * pul : 0.9, seed: 60 + i
    });
    k.label(ctx, t, x, y, {align: 'center', weight: 600});
  });

  // 5. beat "KV 缓存": arrow, then the KV Cache row grows cell by cell (blue = second concept)
  k.arrow(ctx, gx + G / 2 + 15, gy, 1200, gy, {t: k.reveal(f, bK - 8, 14), color: T.accent2, seed: 52});
  k.label(ctx, 'KV Cache', 1485, 420, {
    align: 'center', color: T.accent2, weight: 700, size: 'subtitle', alpha: k.reveal(f, tx(bK, 14), 14)
  });
  for (let i = 0; i < 6; i++) {
    const t = k.reveal(f, tx(bK + i * 6, 14), 14), x = 1220 + i * 90;
    k.outline(ctx, x, 465, 80, 70, {t, color: T.accent2, seed: 70 + i});
    k.label(ctx, 'KV', x + 40, 500, {align: 'center', color: T.accent2, alpha: t});
  }
  k.label(ctx, '每个词一份 K / V', 1485, 590, {
    align: 'center', color: T.dim, alpha: k.reveal(f, tx(bK + 30, 16), 16)
  });

  // 6. bottom notes: compute-bound under the GPU, TTFT under the cache
  k.panel(ctx, '计算密集', gx, 780, {
    anchor: 'center', align: 'center', weight: 700, color: T.accent, stroke: T.accent,
    t: k.reveal(f, tx(bK + 20, 18), 18), seed: 81
  });
  const tIn = k.reveal(f, tx(bT, 18), 18);
  const pT = k.panel(ctx, 'TTFT 首字延迟', 1485, 770, {
    anchor: 'center', align: 'center', weight: 700, t: tIn, seed: 82
  });

  // 7. beat "首字延迟": timer bar fills, then the key point is circled in yellow
  k.meter(ctx, 1270, 838, 430, 34, {v: k.reveal(f, bT, 40), t: tIn, seed: 84});
  k.chalkCircle(ctx, 1485, 770, pT.w / 2 + 40, pT.h / 2 + 24, {
    t: k.reveal(f, bT + 30, 24), color: T.accent, width: 5, seed: 90
  });

  ctx.restore();
}