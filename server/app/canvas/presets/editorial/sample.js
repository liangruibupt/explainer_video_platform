function draw(ctx, f, n, W, H, T) {
  const k = T.k, sf = k.safe(ctx), A = T.accent, D = T.dim;
  ctx.globalAlpha = k.exit(f, n);
  // background: grain + 12-column hairline grid, drawn first
  k.grain(ctx, W, H, 7);
  k.columnRules(ctx, W, H, 12, { t: k.reveal(f, 0, 20) });
  const kick = (s, x, y, a, c) => { ctx.save(); ctx.globalAlpha *= a; k.kicker(ctx, s, x, y, { color: c || A }); ctx.restore(); };
  // beats (text reveals clamped so every word is in by p = 0.6)
  const lim = Math.round(0.6 * n) - 16;
  const tF = k.beatAt('并行', Math.round(n * 0.19));
  const tK = k.beatAt('KV 缓存', Math.round(n * 0.44));
  const tT = k.beatAt('首字延迟', Math.round(n * 0.79));
  const tTx = Math.min(tT, lim), tC = Math.min(Math.round(n * 0.5), lim), tFx = Math.min(tF, lim);

  // heading: kicker, title, amber hairline
  kick('PART 01 · PREFILL', sf.x0, sf.y0, k.enter(f));
  const tr = k.title(ctx, 'Prefill：一次读完整段提示词', { f, y: sf.y0 + H * 0.04 });
  k.rule(ctx, sf.x0, tr.y + tr.h + H * 0.02, W * 0.42, { t: k.reveal(f, 6, 24), color: A });

  // layout grid
  const top = tr.y + tr.h + H * 0.09, step = H * 0.072;
  const gx = sf.x0 + W * 0.25, gy = top, gw = W * 0.2, gh = H * 0.36;
  const kx = gx + gw + W * 0.08, cw = H * 0.1, cg = H * 0.011, chh = H * 0.07, ky = gy + gh * 0.5 - chh / 2;
  const toks = ['请', '解释', '一下', 'KV', '缓存'];

  // prompt tokens (left column)
  kick('PROMPT · 5 TOKENS', sf.x0, top - H * 0.045, k.reveal(f, 12, 14), D);
  const rects = toks.map((s, i) => {
    const a = k.reveal(f, 16 + i * 5, 14);
    return k.panel(ctx, s, sf.x0, top + i * step + (1 - a) * H * 0.015,
      { size: 'label', pad: H * 0.01, alpha: a, stroke: i === 3 || i === 4 ? A : D });
  });

  // all tokens fly into the GPU at the same time (parallel)
  kick('ALL AT ONCE', sf.x0 + W * 0.1, top - H * 0.045, k.reveal(f, tFx, 14));
  const fly = k.ease((f - tF) / 24), at = k.reveal(f, tF, 20);
  rects.forEach((r, i) => {
    const x1 = r.x + r.w + H * 0.015, y1 = r.y + r.h / 2, x2 = gx - H * 0.015, y2 = gy + gh * (0.6 + 0.07 * i);
    k.arrow(ctx, x1, y1, x2, y2, { t: at, color: D, alpha: 0.9 });
    if (fly > 0 && fly < 1) {
      const s = H * 0.016, px = x1 + (x2 - x1) * fly, py = y1 + (y2 - y1) * fly;
      ctx.save(); ctx.fillStyle = A; ctx.fillRect(px - s / 2, py - s / 2, s, s); ctx.restore();
    }
  });

  // GPU module with a compute grid that keeps working after the tokens land
  const gt = k.reveal(f, 24, 30), on = k.reveal(f, tF + 18, 12);
  k.block(ctx, gx, gy, gw, gh, { t: gt, num: 'GPU', label: '计算单元', sub: '矩阵乘 · 全部 token', hot: on > 0.5 });
  const gyy = gy + H * 0.2, cols = 8, rows = 3, gcw = gw / cols, gch = (gy + gh - H * 0.02 - gyy) / rows;
  ctx.save(); ctx.globalAlpha *= k.ease((gt - 0.4) / 0.6);
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const w = 0.5 + 0.5 * Math.sin(f * 0.22 - c * 0.7 - r * 0.9);
    ctx.save(); ctx.globalAlpha *= 0.14 + on * 0.7 * w; ctx.fillStyle = on > 0 ? A : D;
    ctx.fillRect(gx + c * gcw + 3, gyy + r * gch + 3, gcw - 6, gch - 6); ctx.restore();
  }
  ctx.restore();

  // KV cache grows cell by cell to the right of the GPU
  k.arrow(ctx, gx + gw + H * 0.012, ky + chh / 2, kx - H * 0.014, ky + chh / 2, { t: k.reveal(f, tK - 8, 14), color: A });
  kick('KV CACHE', kx, ky - H * 0.13, k.reveal(f, Math.min(tK, lim), 12));
  k.phrase(ctx, ['每个词', { s: '一份 K / V', hi: 1 }], kx, ky - H * 0.095, { f, at: Math.min(tK, lim), size: 'label' });
  toks.forEach((s, i) => {
    const cx = kx + i * (cw + cg), slot = k.reveal(f, tK - 8, 14), a = k.reveal(f, Math.min(tK + 4 + i * 7, lim), 14);
    ctx.save(); ctx.globalAlpha *= slot * 0.8; ctx.strokeStyle = D; ctx.lineWidth = 1;
    ctx.strokeRect(cx + 0.5, ky + 0.5, cw, chh); ctx.restore();
    ctx.save(); ctx.fillStyle = A; ctx.fillRect(cx, ky, cw * a, chh); ctx.restore();
    k.label(ctx, 'KV', cx + cw / 2, ky + chh / 2, { size: H * 0.032, weight: 700, color: T.bg, align: 'center', baseline: 'middle', alpha: a });
    k.label(ctx, s, cx + cw / 2, ky + chh + H * 0.018 + (1 - a) * H * 0.01, { size: H * 0.03, color: D, align: 'center', baseline: 'top', alpha: a });
  });

  // bottom annotations: compute-bound (left) and TTFT with timer (right)
  const by = H * 0.705;
  k.rule(ctx, sf.x0, by - H * 0.02, sf.w, { t: k.reveal(f, tC - 10, 24) });
  kick('COMPUTE-BOUND', sf.x0, by, k.reveal(f, tC, 12));
  k.phrase(ctx, [{ s: '计算密集', hi: 1 }, '：算力吃满'], sf.x0, by + H * 0.035, { f, at: tC, size: 'subtitle' });
  kick('TTFT · TIME TO FIRST TOKEN', kx, by, k.reveal(f, tTx, 12));
  k.phrase(ctx, ['决定', { s: '首字延迟', hi: 1 }], kx, by + H * 0.035, { f, at: tTx, size: 'subtitle' });
  const bw = 5 * (cw + cg) - cg, bt = k.ease((f - tT) / Math.max(1, n - 16 - tT), 'linear');
  ctx.save(); ctx.globalAlpha *= k.reveal(f, tTx, 14);
  k.bar(ctx, kx, H * 0.805, bw, H * 0.008, { t: bt, value: 1 });
  k.rule(ctx, kx + bw * bt, H * 0.79, H * 0.035, { vertical: true, color: A, width: 2, t: bt > 0 ? 1 : 0 });
  ctx.restore();
}