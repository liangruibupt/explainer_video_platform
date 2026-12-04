function draw(ctx, f, n, W, H, T) {
  var k = T.k, s = k.safe(ctx);
  k.bgGrid(ctx, W, H, 48, { alpha: 0.1 });
  k.vignette(ctx, W, H, 0.35);
  ctx.save();
  ctx.globalAlpha = k.exit(f, n);
  var LINE = '#262c38', FILL = '#151922';
  // beats
  var fly = k.beatAt('并行', Math.round(n * 0.2));
  var kvAt = k.beatAt('KV 缓存', Math.round(n * 0.45));
  var ttAt = k.beatAt('首字延迟', Math.round(n * 0.8));
  var lblAt = Math.min(ttAt, Math.round(n * 0.49));
  var kvLast = Math.min(kvAt, Math.round(n * 0.55) - 32);
  // title
  var tb = k.title(ctx, 'Prefill：一次读完整段提示词', { f: f });
  var top = tb.y + tb.h + H * 0.05;
  // prompt tokens (left column)
  var toks = ['请', '解释', '一下', 'KV', '缓存', '原理'];
  var tx = s.x0, ty0 = top + H * 0.06, step = H * 0.068;
  k.label(ctx, '提示词 Prompt', tx, top + H * 0.015, { color: T.dim, t: k.reveal(f, 8, 12) });
  var gx = s.x0 + s.w * 0.3, gy = top + H * 0.09, gw = s.w * 0.25, gh = H * 0.31;
  var chips = toks.map(function (w, i) {
    var at = k.stagger(i, 12, 5);
    return k.chip(ctx, w, tx, ty0 + i * step, { t: k.reveal(f, at, 12), active: f >= fly, mono: false });
  });
  // parallel fly: all guide arrows grow at the same time, squares travel together
  var ft = k.reveal(f, fly, 26);
  chips.forEach(function (c, i) {
    var x1 = c.x + c.w + H * 0.012, y1 = c.y + c.h / 2, x2 = gx - H * 0.01, y2 = gy + gh * 0.2 + i * gh * 0.12;
    k.arrow(ctx, x1, y1, x2, y2, { t: ft, color: T.accent, width: 1.5, head: H * 0.011, alpha: 0.55 });
    if (ft > 0 && ft < 1) {
      var q = H * 0.018, px = k.lerp(x1, x2, ft), py = k.lerp(y1, y2, ft);
      ctx.save(); ctx.globalAlpha *= 1 - ft * 0.5; ctx.fillStyle = T.accent;
      ctx.fillRect(px - q / 2, py - q / 2, q, q); ctx.restore();
    }
  });
  k.label(ctx, '全部 token 同时进入', gx - H * 0.01, gy - H * 0.03, { align: 'right', color: T.accent, size: 'small', t: k.reveal(f, fly + 10, 12) });
  // GPU card with compute cells
  var busy = f >= fly + 20;
  k.card(ctx, gx, gy, gw, gh, { head: 'GPU', body: '并行计算全部提示词', active: busy, t: k.reveal(f, 30, 14) });
  var cols = 8, rows = 2, cs = Math.min(H * 0.026, (gw - H * 0.044) / cols * 0.7), cg = (gw - H * 0.044 - cols * cs) / (cols - 1);
  var cellA = k.reveal(f, 34, 14);
  for (var r = 0; r < rows; r++) for (var c = 0; c < cols; c++) {
    var cx = gx + H * 0.022 + c * (cs + cg), cy = gy + gh - H * 0.022 - (rows - r) * (cs + H * 0.012) + H * 0.012;
    var wave = busy ? 0.5 + 0.5 * Math.sin(f * 0.22 - c * 0.7 - r * 1.3) : 0;
    ctx.save(); ctx.globalAlpha *= cellA;
    ctx.fillStyle = LINE; ctx.fillRect(cx, cy, cs, cs);
    if (wave > 0) { ctx.globalAlpha *= wave * (f < kvLast + 40 ? 1 : 0.45); ctx.fillStyle = T.accent; ctx.fillRect(cx, cy, cs, cs); }
    ctx.restore();
  }
  // GPU -> KV Cache
  var kx = s.x0 + s.w * 0.62, kw = s.x1 - kx, ncell = toks.length, kg = H * 0.014;
  var ks = Math.min(H * 0.075, (kw - kg * (ncell - 1)) / ncell), ky = gy + gh / 2 - ks / 2;
  k.arrow(ctx, gx + gw + H * 0.012, gy + gh / 2, kx - H * 0.015, gy + gh / 2, { t: k.reveal(f, kvAt - 8, 14), width: 2 });
  k.label(ctx, 'KV Cache', kx, ky - H * 0.045, { weight: 700, color: T.ink, t: k.reveal(f, kvAt - 4, 12) });
  for (var i = 0; i < ncell; i++) {
    var ct = k.reveal(f, k.stagger(i, kvLast, 4), 12), x = kx + i * (ks + kg), sy = ky + k.rise(ct);
    ctx.save(); ctx.globalAlpha *= ct;
    k.roundRect(ctx, x, sy, ks, ks, 8); ctx.fillStyle = FILL; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = T.accent; ctx.stroke();
    ctx.fillStyle = T.accent; ctx.fillRect(x + ks * 0.15, sy + ks - ks * 0.18, ks * 0.7 * ct, ks * 0.06);
    ctx.restore();
    k.label(ctx, String(i + 1), x + ks / 2, ky + ks * 0.42, { align: 'center', mono: true, weight: 700, color: T.ink, t: ct });
  }
  k.label(ctx, '每个 token 存一组 K、V', kx, ky + ks + H * 0.04, { color: T.dim, t: k.reveal(f, kvLast + 14, 12) });
  // bottom row: compute-bound + TTFT
  var by = s.y1 - H * 0.12;
  k.chip(ctx, '计算密集', gx, by, { tone: 'accent2', active: true, t: k.reveal(f, lblAt, 12) });
  k.label(ctx, '受算力限制', gx, by + H * 0.095, { color: T.dim, t: k.reveal(f, lblAt + 5, 12) });
  k.label(ctx, 'TTFT 首字延迟', kx, by + H * 0.03, { weight: 700, color: T.accent2, t: k.reveal(f, lblAt + 5, 12) });
  var mt = k.reveal(f, lblAt + 5, 12), my = by + H * 0.085, mh = H * 0.014;
  ctx.save(); ctx.globalAlpha *= mt;
  k.meter(ctx, kx, my, kw, mh, { value: 1, t: k.clamp((f - ttAt) / 45), tone: 'accent2' });
  ctx.restore();
  // timer endpoint: first output token is ready
  var et = k.reveal(f, ttAt + 45, 10);
  if (et > 0) {
    var q2 = H * 0.03 * (0.6 + 0.4 * et);
    ctx.save(); ctx.globalAlpha *= et; ctx.fillStyle = T.accent;
    ctx.fillRect(kx + kw - q2 / 2, my + mh / 2 - q2 / 2, q2, q2);
    ctx.restore();
  }
  k.underline(ctx, kx, by + H * 0.058, kw * 0.35, { t: k.reveal(f, ttAt, 16), tone: 'accent2', width: 2 });
  ctx.restore();
}