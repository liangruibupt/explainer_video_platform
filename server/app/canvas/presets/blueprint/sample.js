function draw(ctx, f, n, W, H, T) {
  const k = T.k, A = T.accent, C = T.accent2, S = Math.min(W / 1920, H / 1080);
  // static blueprint grid first (not multiplied by exit)
  k.bgGrid(ctx, W, H, H / 18, { major: 5 });
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);
  const R = k.reveal, E = k.ease;
  const bP = k.beatAt('并行', 56), bK = k.beatAt('KV 缓存', 131), bT = k.beatAt('首字延迟', 236);
  // all text must be in by reveal_by, so the TTFT label leads its beat; the beat drives the meter/highlight
  const tl = Math.min(bT, Math.round(n * 0.45));

  k.title(ctx, 'Prefill：一次读完整段提示词', { f, sub: '整段提示词并行送入 GPU，生成 KV 缓存' });

  // ---- prompt tokens (left column) ----
  const toks = ['请', '解释', 'Prefill', '和', 'Decode', '？'];
  const tx = S * 130, tw = S * 170, th = S * 60;
  k.label(ctx, 'PROMPT · 提示词', tx, S * 275, { color: T.dim, alpha: R(f, 8, 16) });

  // ---- GPU block geometry ----
  const gx = S * 640, gy = S * 330, gw = S * 380, gh = S * 380;

  toks.forEach((tk, i) => {
    const ty = S * (305 + i * 82), r = R(f, 12 + i * 5, 18);
    k.frameBox(ctx, tx, ty, tw, th, { t: r });
    k.label(ctx, tk, tx + tw / 2, ty + th / 2, { align: 'center', weight: 600, alpha: E((r - 0.4) / 0.6), maxW: tw - S * 16 });
    // parallel flows: all tokens enter the GPU at the same time
    const x1 = tx + tw + S * 14, y1 = ty + th / 2, x2 = gx - S * 24, y2 = S * (420 + i * 46);
    k.flow(ctx, x1, y1, x2, y2, { t: R(f, bP, 24), phase: f });
    if (f > bP + 20) {
      const u = ((f - bP - 20) % 36) / 36, g = S * 18;
      const px = x1 + (x2 - x1) * u, py = y1 + (y2 - y1) * u;
      k.frameBox(ctx, px - g / 2, py - g / 2, g, g, { color: C, width: H * 0.0025, ticks: false, alpha: Math.sin(Math.PI * u) });
    }
  });

  // ---- GPU: outline, hidden housing, compute cells ----
  k.frameBox(ctx, gx, gy, gw, gh, { t: R(f, 26, 30) });
  k.frameBox(ctx, gx - S * 14, gy - S * 14, gw + S * 28, gh + S * 28, { dash: true, color: T.dim, t: R(f, 48, 24) });
  k.label(ctx, 'GPU', gx + S * 20, gy + S * 40, { weight: 700, alpha: R(f, 40, 14) });
  const cs = S * 60, gap = S * 16, cx0 = gx + (gw - (4 * cs + 3 * gap)) / 2, cy0 = gy + S * 80;
  for (let j = 0; j < 16; j++) {
    const cx = cx0 + (j % 4) * (cs + gap), cy = cy0 + Math.floor(j / 4) * (cs + gap);
    k.frameBox(ctx, cx, cy, cs, cs, { t: R(f, 50 + j * 1.5, 14), width: H * 0.0018, ticks: false });
    const a = R(f, bP + 18 + (j % 4) * 3, 12);
    if (a > 0) {
      const pulse = 0.55 + 0.45 * Math.sin((f - bP) * 0.25 + j);
      k.hatch(ctx, cx, cy, cs, cs, { gap: S * 9, color: A, alpha: 0.6 * a * pulse });
      k.frameBox(ctx, cx, cy, cs, cs, { color: A, width: H * 0.0018, ticks: false, alpha: a });
    }
  }
  k.leader(ctx, gx + S * 90, gy + gh, gx + S * 130, S * 815, '计算密集', { t: R(f, bP + 36, 20) });

  // ---- KV cache bar (grows cell by cell) ----
  const kx = S * 1240, ky = S * 440, kw = S * 540, kh = S * 90;
  k.flow(ctx, gx + gw + S * 24, ky + kh / 2, kx - S * 16, ky + kh / 2, { t: R(f, bK, 16), phase: f });
  k.label(ctx, 'KV CACHE · 缓存', kx, ky - S * 36, { weight: 700, alpha: R(f, bK, 12) });
  k.frameBox(ctx, kx, ky, kw, kh, { t: R(f, bK, 18) });
  const cw = kw / 6;
  for (let i = 0; i < 6; i++) {
    const r = R(f, bK + 8 + i * 5, 10);
    if (r <= 0) continue;
    const x = kx + i * cw + S * 6, y = ky + S * 8, w = cw - S * 12, h = kh - S * 16;
    k.frameBox(ctx, x, y, w, h, { t: r, width: H * 0.0022, ticks: false });
    k.hatch(ctx, x, y, w, h, { gap: S * 10, color: T.ink, alpha: 0.5 * r });
  }
  const dy = ky + kh + S * 50, rd = R(f, bK + 6, 16);
  k.trace(ctx, [[kx, ky + kh + S * 6], [kx, dy + S * 12]], { dash: true, color: T.dim, width: H * 0.0015, t: rd });
  k.trace(ctx, [[kx + kw, ky + kh + S * 6], [kx + kw, dy + S * 12]], { dash: true, color: T.dim, width: H * 0.0015, t: rd });
  k.dimLine(ctx, kx, dy, kx + kw, dy, '6 TOKENS → 6 组 K/V', { t: rd });

  // ---- TTFT timer: label early, meter fills until the beat, then highlight ----
  const lb = k.label(ctx, 'TTFT 首字延迟', kx, S * 720, { weight: 700, alpha: R(f, tl, 14) });
  k.underline(ctx, lb.x, lb.y + lb.h + S * 8, lb.w, { t: R(f, bT, 14) });
  const my = S * 765, mh = S * 40;
  k.meter(ctx, kx, my, kw, mh, { t: R(f, tl, 18), v: R(f, bP, bT + 16 - bP), ticks: 10 });
  k.node(ctx, kx + kw, my + mh / 2, S * 14, { t: R(f, bT + 10, 12), color: A });

  ctx.restore();
}