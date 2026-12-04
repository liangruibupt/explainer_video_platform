function draw(ctx, f, n, W, H, T) {
  const k = T.k, S = k.safe(ctx);
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);

  // beats (cue a few frames before the word); fallbacks from scene progress
  const tFly = k.beatAt('并行', Math.round(n * 0.18));
  const tKV = k.beatAt('KV 缓存', Math.round(n * 0.43));
  const tT = k.beatAt('首字延迟', Math.round(n * 0.78));
  const tTxt = Math.round(n * 0.5); // latest start for any text (done before p = 0.6)

  k.title(ctx, 'Prefill：一次读完整段提示词', { f });

  // layout
  const cx = W * 0.40, ry = H * 0.36, cy = H * 0.6;
  const gw = W * 0.29, gh = H * 0.26;
  const tw = H * 0.14, th = H * 0.06, gap = H * 0.02;
  const toks = ['请', '解释', '一下', 'Prefill', '的', '原理'];
  const rowW = toks.length * tw + (toks.length - 1) * gap, rowL = cx - rowW / 2;
  const gridW = 3 * tw + 2 * gap, gridL = cx - gridW / 2;
  const rowY = [cy - gh * 0.29, cy];
  const kvx = cx + gw / 2 + H * 0.1, cw = H * 0.075, ch = H * 0.056, cg = H * 0.011;

  // flight progress: every token moves at the same moment (parallel)
  const e = k.reveal(f, tFly, 32);
  const L = (a, b) => a + (b - a) * e;

  // GPU block: outline traced, then label
  k.node(ctx, cx, cy, gw, gh, { t: k.reveal(f, 18, 32) });
  k.label(ctx, 'GPU', cx, cy + gh * 0.34, { color: T.dim, align: 'center', alpha: k.reveal(f, 34, 20) });

  // GPU busy pulse while it computes (yellow = what we talk about)
  const busy = k.reveal(f, tFly + 28, 16) * (1 - k.reveal(f, tT + 20, 20));
  if (busy > 0) k.node(ctx, cx, cy, gw, gh, { hi: true, alpha: busy * (0.45 + 0.35 * Math.sin(f * 0.2)) });

  // prompt brace: follows the tokens from the row into the GPU
  const bTop = L(ry - th / 2, rowY[0] - th / 2) - H * 0.012;
  k.brace(ctx, L(rowL, gridL), bTop, L(rowW, gridW), {
    up: true, t: k.reveal(f, 40, 26), color: T.ink, label: '提示词：全部 token'
  });

  // tokens: appear in a row, then fly together into a 3x2 grid inside the GPU
  toks.forEach((s, i) => {
    const rx = rowL + tw / 2 + i * (tw + gap);
    const gx = cx + (i % 3 - 1) * (tw + gap), gy = rowY[Math.floor(i / 3)];
    const arc = Math.sin(Math.PI * e) * H * 0.03 * (i % 2 ? 1 : -1);
    const x = L(rx, gx) + arc, y = L(ry, gy);
    k.node(ctx, x, y, tw, th, { t: k.reveal(f, 14 + i * 5, 22), label: s, size: 'small' });
    // token i lights up while its KV cell is being written
    const a0 = tKV + i * 12;
    const hiA = k.reveal(f, a0, 6) * (1 - k.reveal(f, a0 + 12, 8));
    if (hiA > 0) k.node(ctx, x, y, tw, th, { hi: true, alpha: hiA });
  });

  // compute-bound label with sweeping underline
  const cA = k.reveal(f, Math.min(tFly + 34, tTxt), 20);
  const cl = k.label(ctx, '计算密集', cx, cy + gh / 2 + H * 0.042, { color: T.accent, align: 'center', weight: 700, alpha: cA });
  k.underline(ctx, cl.x, cl.y + cl.h + H * 0.008, cl.w, { t: k.reveal(f, tFly + 44, 22), alpha: cA });

  // KV cache: arrow out of the GPU, then cells grow one per token
  k.arrow(ctx, cx + gw / 2 + H * 0.01, cy, kvx - H * 0.012, cy, { t: k.reveal(f, tKV - 12, 20), color: T.accent2 });
  k.label(ctx, 'KV Cache', kvx, cy - ch / 2 - H * 0.04, { color: T.accent2, weight: 700, alpha: k.reveal(f, Math.min(tKV, tTxt), 20) });
  toks.forEach((s, i) => {
    const a0 = tKV + i * 12, t = k.reveal(f, a0, 14);
    if (t <= 0) return;
    const x = kvx + cw / 2 + i * (cw + cg);
    const sc = 0.6 + 0.4 * t; // the cell stretches into place
    k.node(ctx, x, cy, cw * sc, ch * sc, { t });
    const hiA = k.reveal(f, a0, 6) * (1 - k.reveal(f, a0 + 12, 8));
    if (hiA > 0) k.node(ctx, x, cy, cw, ch, { hi: true, alpha: hiA });
  });

  // TTFT: label early (dim), turns yellow at the beat while the timer bar runs
  const ttY = cy + gh / 2 + H * 0.042, lA = k.reveal(f, Math.min(tKV + 20, tTxt), 20);
  const barW = toks.length * cw + (toks.length - 1) * cg, barY = ttY + H * 0.035;
  k.label(ctx, 'TTFT 首字延迟', kvx, ttY, { color: T.dim, weight: 700, alpha: lA, maxW: barW });
  const hT = k.reveal(f, tT, 12);
  if (hT > 0) k.label(ctx, 'TTFT 首字延迟', kvx, ttY, { color: T.accent, weight: 700, alpha: hT, maxW: barW });
  k.bar(ctx, kvx, barY, barW, H * 0.013, { t: k.reveal(f, tT, 45), color: T.accent, alpha: lA });

  // first output token pops at the end of the timer
  const pop = k.reveal(f, tT + 44, 12);
  if (pop > 0) {
    const s = H * 0.03 * pop;
    ctx.save();
    ctx.globalAlpha *= pop;
    ctx.fillStyle = T.accent;
    ctx.fillRect(kvx + barW + H * 0.02, barY + H * 0.0065 - s / 2, s, s);
    ctx.restore();
  }

  ctx.restore();
}