function draw(ctx, f, n, W, H, T) {
  const k = T.k, s = k.safe(ctx), E = k.exit(f, n);
  // background texture first (static), then everything else fades with the exit
  k.scanlines(ctx, W, H, 4, 0.04);
  ctx.save();
  ctx.globalAlpha = E;
  const lerp = (a, b, t) => a + (b - a) * t;
  const axY = s.y1 - H * 0.04;
  k.timelineAxis(ctx, s.x0, s.x1, axY, 4, 1, {t: k.reveal(f, 0, 24), labels: ['开场', 'Prefill', 'Decode', '小结']});
  k.title(ctx, 'Prefill：一次读完整段提示词', {f});

  // beat frames (text-bearing cues are clamped so all text is in by p = 0.5)
  const bP = Math.min(k.beatAt('并行', 57), 120);
  const bK = Math.min(k.beatAt('KV 缓存', 132), 136);
  const bT = k.beatAt('首字延迟', 237);

  // hero: big neon "1×" slams in on 并行
  const sl = k.slam(f, bP, 10);
  k.bigNumber(ctx, '1×', s.x1, 130, H * 0.13, {t: sl.t, flash: sl.flash, align: 'right', alpha: sl.alpha});
  k.label(ctx, '一次并行前向', s.x1, 250, {align: 'right', color: T.accent2, alpha: k.reveal(f, bP + 8, 10)});

  // GPU block
  const G = {x: 420, y: 290, w: 700, h: 320}, gcx = G.x + G.w / 2, gcy = 470;
  const computing = f >= bP + 18;
  k.card(ctx, G.x, G.y, G.w, G.h, {t: k.reveal(f, 14, 24), active: computing && f < bT + 45});
  k.label(ctx, 'GPU', G.x + 30, G.y + 58, {size: 'subtitle', weight: 700, alpha: k.reveal(f, 24, 10)});
  // GPU chip icon as single-line art
  const ic = k.reveal(f, 28, 20), ix = G.x + G.w - 90, iy = G.y + 22;
  k.trace(ctx, [[ix, iy], [ix + 56, iy], [ix + 56, iy + 56], [ix, iy + 56]], {t: ic, close: true});
  k.trace(ctx, [[ix + 16, iy + 16], [ix + 40, iy + 16], [ix + 40, iy + 40], [ix + 16, iy + 40]], {t: ic, close: true});
  // compute sweep keeps the block alive while it works
  if (computing && f < bT + 45) {
    const sx = G.x + 20 + ((f - bP - 18) * 8) % (G.w - 40);
    k.trace(ctx, [[sx, G.y + 14], [sx, G.y + G.h - 14]], {alpha: 0.35});
  }

  // prompt tokens: column on the left, all fly into the GPU at once
  const toks = ['请', '介绍', '一下', '大', '模型'], cx = 210;
  const fly = k.reveal(f, bP, 22);
  k.label(ctx, '提示词', cx, 240, {align: 'center', color: T.dim, alpha: k.reveal(f, 4, 10)});
  k.arrow(ctx, 290, 450, 405, 450, {t: k.reveal(f, bP - 10, 12)});
  toks.forEach((tk, i) => {
    const ly = 280 + i * 85, tx = gcx + (i - 2) * 130;
    if (fly > 0) k.card(ctx, cx - 50, ly - 29, 100, 58, {color: T.dim, alpha: 0.45 * fly, fill: T.bg});
    const x = lerp(cx, tx, fly), y = lerp(ly, gcy, fly) - 50 * Math.sin(Math.PI * fly);
    k.chip(ctx, tk, x, y, {anchor: 'center', size: H * 0.032, t: k.reveal(f, 8 + i * 5, 12)});
  });

  // KV cache grows cell by cell to the right of the GPU
  const kx = 1195;
  k.arrow(ctx, G.x + G.w, 450, kx - 10, 450, {t: k.reveal(f, bK - 6, 8)});
  k.chip(ctx, 'KV Cache', kx, 320, {t: k.reveal(f, bK - 4, 10)});
  toks.forEach((_, i) => {
    const c = k.reveal(f, bK + i * 4, 12);
    if (c > 0) k.card(ctx, kx + i * 116, 400, 100, 100, {t: c, color: T.accent2, fill: 'rgba(41,231,255,0.16)', alpha: c});
  });

  // compute-bound meter under the GPU
  const cm = k.reveal(f, bP + 22, 10);
  const ch = k.chip(ctx, '计算密集', G.x, 660, {color: T.accent, t: cm});
  if (cm > 0) k.meter(ctx, ch.x + ch.w + 26, ch.y + ch.h / 2 - 11, G.x + G.w - (ch.x + ch.w + 26), 22,
    {value: k.reveal(f, bP + 22, 40) * (0.92 + 0.04 * Math.sin(f * 0.25)), alpha: cm});

  // TTFT: label early, timer runs on 首字延迟
  const tp = k.panel(ctx, 'TTFT 首字延迟', kx, 660, {alpha: k.reveal(f, 122, 12), stroke: f >= bT ? T.accent : T.dim});
  const v = k.ease((f - bT) / 40, 'linear'), va = k.reveal(f, bT, 6), tw = 564;
  // stopwatch line art with a hand that turns while the timer runs
  const wx = tp.x + tp.w + 60, wy = tp.y + tp.h / 2, wr = 30, pts = [];
  for (let i = 0; i < 24; i++) pts.push([wx + wr * Math.cos(i / 24 * Math.PI * 2), wy + wr * Math.sin(i / 24 * Math.PI * 2)]);
  const wt = k.reveal(f, 126, 20);
  k.trace(ctx, pts, {t: wt, close: true});
  k.trace(ctx, [[wx, wy - wr], [wx, wy - wr - 12]], {t: wt});
  const ang = -Math.PI / 2 + v * Math.PI * 2;
  k.trace(ctx, [[wx, wy], [wx + wr * 0.75 * Math.cos(ang), wy + wr * 0.75 * Math.sin(ang)]], {alpha: wt});
  if (va > 0) {
    k.meter(ctx, kx, 760, tw, 20, {value: v, color: T.accent2, alpha: va});
    k.node(ctx, kx + Math.max(10, tw * v), 770, 13, {active: v >= 1, t: va});
  }

  ctx.restore();
}