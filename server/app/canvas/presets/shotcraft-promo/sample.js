function draw(ctx, f, n, W, H, T) {
  const k = T.k, S = k.safe(ctx);
  k.promoBackdrop(ctx, W, H);
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);
  // beats (fallbacks from scene progress)
  const bPar = k.beatAt('并行', Math.round(n * 0.2));
  const bKV = k.beatAt('KV 缓存', Math.round(n * 0.45));
  const bT = k.beatAt('首字延迟', Math.round(n * 0.8));
  // small filled box helper (no text)
  function box(x, y, w, h, c, a) {
    if (a <= 0) return;
    ctx.save(); ctx.globalAlpha *= Math.min(1, a); ctx.fillStyle = c; ctx.fillRect(x, y, w, h); ctx.restore();
  }
  // title
  k.title(ctx, 'Prefill：一次读完整段提示词', { f });

  // ---- prompt tokens column (left) ----
  const toks = ['用', '一句话', '解释', '什么是', 'KV', '缓存'];
  const tcx = S.x0 + H * 0.12, ty0 = H * 0.28, tstep = H * 0.074;
  const tokBox = toks.map((s, i) => {
    const at = k.stagger(i, toks.length, 8, 30);
    return k.chip(ctx, tcx, ty0 + i * tstep, s, {
      anchor: 'center', size: 'label', t: k.reveal(f, at, 12),
      color: f >= bPar ? T.accent : T.dim
    });
  });

  // ---- GPU card (centre) ----
  const gw = W * 0.21, gh = H * 0.31, gx = W * 0.5 - gw / 2 - W * 0.02, gy = H * 0.3;
  const cardT = k.reveal(f, 14, 14);
  k.card(ctx, gx, gy, gw, gh, {
    t: cardT, title: 'GPU', body: '整段提示词一次并行计算',
    active: f >= bPar + 14
  });
  // compute grid inside the card: one column per token
  const pad = H * 0.028, cols = toks.length, gap = H * 0.01;
  const cw = (gw - 2 * pad - gap * (cols - 1)) / cols, ch = H * 0.036;
  const cy0 = gy + gh - pad - ch * 2 - gap;
  const cellCenter = i => [gx + pad + i * (cw + gap) + cw / 2, cy0 + ch / 2];
  for (let i = 0; i < cols; i++) {
    for (let r = 0; r < 2; r++) {
      const x = gx + pad + i * (cw + gap), y = cy0 + r * (ch + gap);
      box(x, y, cw, ch, '#1b2a3f', cardT);
      const lit = k.reveal(f, bPar + i * 1.3 + 10 + r * 3, 10);
      const pulse = 0.78 + 0.22 * Math.sin(f * 0.14 + i * 0.9 + r * 1.7);
      box(x, y, cw, ch, T.accent, lit * pulse);
    }
  }

  // ---- parallel arrows + flying blocks at "并行" ----
  const arT = k.reveal(f, bPar - 6, 14);
  tokBox.forEach((b, i) => {
    const sx = b.x + b.w + H * 0.012, sy = b.y + b.h / 2;
    const ex = gx - H * 0.014, ey = gy + gh * 0.25 + i * gh * 0.1;
    k.arrow(ctx, sx, sy, ex, ey, { t: arT, color: T.dim, width: 2, alpha: 0.7 });
    const u = k.reveal(f, bPar + i * 1.3, 18);
    if (f >= bPar && u < 0.985) {
      const [cx, cy] = cellCenter(i), s = H * 0.026 * (1 - 0.4 * u);
      const x = sx + (cx - sx) * u, y = sy + (cy - sy) * u - Math.sin(u * Math.PI) * H * 0.03;
      box(x - s / 2, y - s / 2, s, s, T.accent, 1 - Math.max(0, u - 0.85) * 6);
    }
  });

  // characteristic chip under the GPU (cost = orange)
  k.chip(ctx, gx + gw / 2, gy + gh + H * 0.05, '计算密集', {
    anchor: 'center', size: 'label', color: T.accent2, t: k.reveal(f, 80, 12)
  });

  // ---- KV Cache bar (right) ----
  const kx = gx + gw + W * 0.07, ky = gy + gh * 0.42, kcw = H * 0.06, kgap = H * 0.01, kch = H * 0.045;
  const kvLabelT = k.reveal(f, 95, 12);
  k.label(ctx, 'KV Cache', kx, ky - H * 0.02, {
    size: 'label', weight: 700, baseline: 'bottom', alpha: kvLabelT,
    color: f >= bKV ? T.accent : T.ink
  });
  k.label(ctx, '每个 token 一份 K / V', kx, ky + kch + H * 0.025, {
    size: 'small', weight: 500, baseline: 'top', color: T.dim, alpha: k.reveal(f, 102, 12),
    maxW: S.x1 - kx
  });
  for (let i = 0; i < cols; i++) {
    const x = kx + i * (kcw + kgap);
    k.bar(ctx, x, ky, kcw, kch, {
      value: 1, alpha: kvLabelT,
      t: k.reveal(f, k.stagger(i, cols, bKV, 24), 10)
    });
  }
  k.arrow(ctx, gx + gw + H * 0.012, ky + kch / 2, kx - H * 0.016, ky + kch / 2, {
    t: k.reveal(f, bKV - 8, 12), color: T.accent, width: 3
  });

  // ---- TTFT row: chip + timer bar ----
  const rowY = S.y1 - H * 0.1;
  const tc = k.chip(ctx, S.x0, rowY, 'TTFT 首字延迟', {
    size: 'label', t: k.reveal(f, 108, 12), color: T.accent, solid: f >= bT
  });
  const bx = tc.x + tc.w + W * 0.02, bw = S.x1 - bx, bh = H * 0.016, by = tc.y + tc.h / 2 - bh / 2;
  const trackA = k.reveal(f, 112, 12);
  const timerT = k.ease((f - bT) / 36, 'easeInOutCubic');
  k.bar(ctx, bx, by, bw, bh, { value: 1, t: timerT, alpha: trackA });
  k.badge(ctx, bx, by + bh / 2, H * 0.014, { done: true, t: trackA });
  const endT = k.reveal(f, bT + 34, 10);
  const breathe = 1 + 0.08 * Math.sin(Math.max(0, f - bT - 44) * 0.18);
  k.badge(ctx, bx + bw, by + bh / 2, H * 0.016 * breathe, { active: true, t: endT });
  if (f >= bT) k.underline(ctx, tc.x, tc.y + tc.h + H * 0.012, tc.w, { t: k.reveal(f, bT + 4, 16) });

  ctx.restore();
}