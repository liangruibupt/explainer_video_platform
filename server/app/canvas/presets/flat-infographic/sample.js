function draw(ctx, f, n, W, H, T) {
  const k = T.k, S = k.safe(ctx), lim = Math.round(n * 0.45);
  k.flatBackdrop(ctx, W, H, 7);
  // beat frames: text-bearing elements are clamped so every text is settled by p = 0.55
  const tB = k.beatAt('并行', Math.round(n * 0.18));
  const kvAnim = k.beatAt('KV 缓存', Math.round(n * 0.43)), kvB = Math.min(kvAnim, lim);
  const ttB = k.beatAt('首字延迟', Math.round(n * 0.78)), ttLab = Math.min(ttB, lim);
  const cy = S.y0 + S.h * 0.5, gw = W * 0.156, gh = H * 0.26, gx = W / 2 - gw / 2, gy = cy - gh / 2;
  const POP = 12;
  // pop a custom shape about its centre
  function popped(cx, cy0, t, s, fn) {
    if (t <= 0) return;
    ctx.save(); ctx.globalAlpha *= Math.min(1, t * 2.5);
    const z = k.pop(t) * (s || 1);
    ctx.translate(cx, cy0); ctx.scale(z, z); ctx.translate(-cx, -cy0); fn(); ctx.restore();
  }
  k.stage(ctx, f, n, () => {
    k.title(ctx, 'Prefill：一次读完整段提示词', { f, sub: '整段提示词并行送进 GPU' });

    // prompt tokens: 2 columns x 3 rows
    const words = ['请', '解释', '什么', '是', '大模型', '推理'];
    const colX = [W * 0.125, W * 0.229], rowY = [cy - H * 0.083, cy, cy + H * 0.083];
    const pos = words.map((w, i) => [colX[i % 2], rowY[Math.floor(i / 2)]]);
    k.label(ctx, '提示词', (colX[0] + colX[1]) / 2, cy - H * 0.16, { weight: 'bold', color: T.dim, t: k.prog(f, 8, POP) });
    words.forEach((w, i) => k.chip(ctx, pos[i][0], pos[i][1], 'label', {
      text: w, color: T.accent, t: k.prog(f, 14 + i * 6, POP), s: k.breathe(f, i)
    }));

    // GPU block with compute cores
    const gt = k.prog(f, 22, POP);
    popped(W / 2, cy, gt, k.breathe(f, 9), () => {
      k.flatBlock(ctx, gx, gy, gw, gh, { color: '#3a54a0', r: gh * 0.12 });
      const cols = 4, rows = 3, cs = gw * 0.16, gap = (gw - cols * cs) / (cols + 1), top = gy + gh * 0.3;
      const busy = f >= tB + 22;
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
        const i = r * cols + c, flick = Math.sin(f * 0.55 + i * 1.7) * 0.5 + 0.5;
        const hot = busy && flick > (f < kvAnim + 60 ? 0.25 : 0.6);
        k.flatBlock(ctx, gx + gap + c * (cs + gap), top + r * (cs + gap * 0.6), cs, cs * 0.8,
          { color: hot ? T.accent : '#5470bf', r: cs * 0.2 });
      }
    });
    k.label(ctx, 'GPU', W / 2, gy + gh * 0.15, { weight: 'bold', t: gt });

    // arrow prompt -> GPU, then every token flies in at the same time (parallel)
    k.arrow(ctx, W * 0.29, cy, gx - W * 0.012, cy, { t: k.reveal(f, tB - 12, 14), color: T.dim });
    const q = k.ease(k.prog(f, tB, 26), 'easeInOutCubic');
    if (q > 0 && q < 1) pos.forEach((pt, i) => {
      const ex = gx + gw * (0.25 + 0.1 * i), ey = cy + (i % 3 - 1) * gh * 0.2, sz = H * 0.026 * (1 - q * 0.5);
      ctx.save(); ctx.globalAlpha *= 1 - q * 0.6;
      k.flatBlock(ctx, pt[0] + (ex - pt[0]) * q - sz / 2, pt[1] + (ey - pt[1]) * q - sz / 2 - Math.sin(q * Math.PI) * H * 0.05, sz, sz, { color: T.accent, r: sz * 0.25 });
      ctx.restore();
    });
    // GPU flash when the tokens land
    const fl = k.prog(f, tB + 24, 14);
    if (fl > 0 && fl < 1) { ctx.save(); ctx.globalAlpha *= (1 - fl) * 0.5; ctx.fillStyle = T.accent;
      ctx.beginPath(); ctx.arc(W / 2, cy, gh * (0.6 + fl * 0.4), 0, Math.PI * 2); ctx.fill(); ctx.restore(); }
    k.chip(ctx, W / 2, gy + gh + H * 0.06, 'label', { text: '计算密集', color: T.accent, t: k.prog(f, tB + 30, POP), s: k.breathe(f, 3) });

    // arrow GPU -> KV cache, cells grow one by one
    const kx = W * 0.703, cw = W * 0.03, cg = W * 0.0052, ky = cy - H * 0.032, ch = H * 0.065, kmid = kx + (6 * cw + 5 * cg) / 2;
    k.arrow(ctx, gx + gw + W * 0.012, cy, kx - W * 0.012, cy, { t: k.reveal(f, kvAnim - 8, 14), color: T.dim });
    k.label(ctx, 'KV Cache', kmid, cy - H * 0.09, { weight: 'bold', color: T.accent2, t: k.prog(f, kvB, POP) });
    const slotA = k.reveal(f, kvB, 10);
    for (let i = 0; i < 6; i++) {
      const x = kx + i * (cw + cg);
      ctx.save(); ctx.globalAlpha *= slotA; ctx.fillStyle = 'rgba(255,255,255,0.1)';
      ctx.beginPath(); ctx.roundRect(x, ky, cw, ch, cw * 0.2); ctx.fill(); ctx.restore();
      popped(x + cw / 2, ky + ch / 2, k.prog(f, kvAnim + i * 8, POP), k.breathe(f, i + 4), () =>
        k.flatBlock(ctx, x, ky, cw, ch, { color: T.accent2, r: cw * 0.2 }));
    }
    k.label(ctx, '每个词一份', kmid, cy + H * 0.075, { color: T.dim, t: k.prog(f, kvB + 8, POP) });

    // TTFT row: label early, timer fills at the beat, happy user at the end
    const ry = S.y1 - H * 0.075, mx = W * 0.4, mw = W * 0.38, mh = H * 0.028;
    k.chip(ctx, W * 0.29, ry, 'label', { text: 'TTFT 首字延迟', color: T.accent2, t: k.prog(f, ttLab, POP), s: k.breathe(f, 6) });
    k.label(ctx, '从输入到第一个字', mx + mw / 2, ry - H * 0.05, { color: T.dim, t: k.prog(f, ttLab + 8, POP) });
    k.meter(ctx, mx, ry - mh / 2, mw, mh, { share: 1, t: k.prog(f, ttB, 40), color: T.accent2, alpha: k.reveal(f, ttLab + 4, 10) });
    k.face(ctx, mx + mw + H * 0.06, ry, H * 0.042, {
      color: T.accent, mood: 'happy', t: k.prog(f, ttB + 36, POP), s: k.breathe(f, 2),
      blink: k.prog(f, ttB + 60, 3) * (1 - k.prog(f, ttB + 64, 3))
    });
  });
}