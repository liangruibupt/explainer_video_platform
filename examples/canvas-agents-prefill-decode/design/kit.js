function makeKit(T) {
  const S = T.style, M = S.motion, TR = S.transition;
  const cl = v => Math.max(0, Math.min(1, v));
  const C = '\u2E80-\u9FFF\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFFEF\u3000-\u303F';
  const TOK = new RegExp('[' + C + ']|[^\\s' + C + ']+|\\s+', 'g');
  const E = { linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeInOutCubic: t => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2 };
  // px size of a type kind or px number
  const px = (H, k) => typeof k === 'number' ? k : H * (S.type[k] || S.type.label);
  // minimum label px
  const mn = H => H * 0.03;
  // css font string
  const F = (p, w) => (w || '500') + ' ' + Math.round(p) + 'px ' + T.font;
  // opts alpha
  const al = o => (o && o.alpha != null ? cl(o.alpha) : 1);
  // opts progress
  const tt = o => (o.t == null ? 1 : cl(o.t));
  // clamped easing
  function ease(t, kind) { t = cl(t); return t <= 0 ? 0 : t >= 1 ? 1 : cl((E[kind || M.ease] || E.easeOutCubic)(t)); }
  // eased progress from frame at over dur frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 15)); }
  // reveal delayed by i*step
  function stagger(f, at, i, step, dur) { return reveal(f, at + i * step, dur); }
  // easeOutBack scale
  function pop(t) { t = cl(t); if (t >= 1) return 1; const u = t - 1; return 1 + 2.70158 * u * u * u + 1.70158 * u * u; }
  // entrance rise px
  function lift(a) { return (1 - cl(a)) * (TR.rise_px || 24); }
  // beat frame of a word
  function beat(word) {
    const bs = T.sceneBeats || [];
    for (const b of bs) if (b && b.word === word) return b.frame == null ? null : b.frame;
    for (const b of bs) if (b && b.word && (b.word.indexOf(word) >= 0 || word.indexOf(b.word) >= 0)) return b.frame == null ? null : b.frame;
    return null;
  }
  // beat minus lead, or fallback
  function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - M.beat_lead_frames); }
  // scene entrance alpha
  function enter(f) { return ease(f / Math.max(1, TR.in_frames)); }
  // scene exit alpha
  function exit(f, n) { const o = TR.out_frames; return f < n - o ? 1 : cl((n - 1 - f) / Math.max(1, o - 1)); }
  // seeded PRNG
  function rand(seed) {
    let a = (seed | 0) || 1;
    return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // wrap with current font: CJK per char, latin per word
  function wrap(ctx, text, maxW) {
    const out = [];
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = ''; const push = () => { out.push(line.replace(/\s+$/, '')); line = ''; };
      (par.match(TOK) || []).forEach(tk => {
        if (/^\s+$/.test(tk)) { if (line) line += tk; return; }
        if (line && ctx.measureText(line + tk).width > maxW) push();
        if (ctx.measureText(tk).width > maxW) { for (const ch of tk) { if (line && ctx.measureText(line + ch).width > maxW) push(); line += ch; } }
        else line += tk;
      });
      push();
    });
    return out;
  }
  // css font for a kind
  function font(kind, weight, ctx) { return F(px(ctx ? ctx.canvas.height : (T.H || 1080), kind || 'label'), weight); }
  // safe box above captions
  function safe(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, s = S.safe, x0 = W * s.margin_x, y0 = H * s.margin_top, x1 = W - x0, y1 = H * (1 - s.caption_bottom);
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
  }
  // hex to rgba
  function rgba(hex, a) {
    const h = String(hex).replace('#', ''); if (h.length < 6) return hex;
    return 'rgba(' + parseInt(h.slice(0, 2), 16) + ',' + parseInt(h.slice(2, 4), 16) + ',' + parseInt(h.slice(4, 6), 16) + ',' + a + ')';
  }
  // rounded rect path
  function rr(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // shrink font until text fits maxW (not below min); sets ctx.font
  function fit(ctx, text, H, p, wt, maxW) { ctx.font = F(p, wt); while (maxW && ctx.measureText(text).width > maxW && p > mn(H)) { p--; ctx.font = F(p, wt); } return p; }
  // rounded rectangle with fill/stroke/glow
  function box(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height; ctx.save(); ctx.globalAlpha *= al(o);
    rr(ctx, x, y, w, h, o.radius == null ? H * 0.014 : o.radius);
    if (o.glow) { ctx.shadowColor = o.stroke || o.fill || T.accent; ctx.shadowBlur = H * 0.03 * cl(o.glow); }
    if (o.fill) { ctx.fillStyle = o.fill; ctx.fill(); }
    ctx.shadowBlur = 0;
    if (o.stroke) { ctx.strokeStyle = o.stroke; ctx.lineWidth = o.width || H * 0.003; ctx.stroke(); }
    ctx.restore(); return { x, y, w, h };
  }
  // scene heading with accent bar
  function title(ctx, text, o) {
    o = o || {}; const s = safe(ctx), H = ctx.canvas.height, a = o.f == null ? 1 : enter(o.f), dy = lift(a);
    ctx.save(); ctx.globalAlpha *= a * al(o);
    const p = fit(ctx, text, H, H * S.type.title, '700', s.w), c = o.align === 'center', x = c ? (s.x0 + s.x1) / 2 : s.x0;
    const tw = Math.min(s.w, ctx.measureText(text).width), bw = H * 0.08;
    ctx.textAlign = c ? 'center' : 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, s.y0 + dy);
    let h = p * 1.15; ctx.fillStyle = T.accent; ctx.fillRect(c ? x - bw / 2 : x, s.y0 + dy + h + H * 0.004, bw * a, H * 0.006); h += H * 0.016;
    if (o.sub) { const sp = H * S.type.subtitle; ctx.font = F(sp, '400'); ctx.fillStyle = T.dim; ctx.fillText(o.sub, x, s.y0 + dy + h + H * 0.012); h += H * 0.012 + sp * 1.2; }
    ctx.restore(); return { x: c ? x - tw / 2 : x, y: s.y0, w: tw, h };
  }
  // wrapped text in a measured rounded panel
  function panel(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, p = Math.max(mn(H), px(H, o.size || 'label')), wt = o.weight || '500';
    const pad = o.pad == null ? p * 0.6 : o.pad, maxW = o.maxW || safe(ctx).w;
    ctx.save(); ctx.globalAlpha *= al(o); ctx.font = F(p, wt);
    let ls = []; (Array.isArray(text) ? text : [text]).forEach(t => { ls = ls.concat(wrap(ctx, t, Math.max(1, maxW - 2 * pad))); });
    let lw = 0; ls.forEach(l => { lw = Math.max(lw, ctx.measureText(l).width); });
    const w = Math.min(maxW, lw + 2 * pad), lh = p * 1.32, py = pad * 0.6, h = ls.length * lh + 2 * py;
    if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
    rr(ctx, x, y, w, h, o.radius == null ? H * 0.014 : o.radius);
    if (o.fill !== false) { ctx.fillStyle = o.fill || rgba(T.ink, 0.06); ctx.fill(); }
    if (o.stroke !== false) { ctx.strokeStyle = o.stroke || rgba(T.ink, 0.22); ctx.lineWidth = H * 0.0025; ctx.stroke(); }
    const c = o.align === 'center'; ctx.textAlign = c ? 'center' : 'left'; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
    ls.forEach((l, i) => ctx.fillText(l, c ? x + w / 2 : x + pad, y + py + lh * (i + 0.5)));
    ctx.restore(); return { x, y, w, h };
  }
  // short text without panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, wt = o.weight || '500'; text = String(text);
    ctx.save(); ctx.globalAlpha *= al(o);
    const p = fit(ctx, text, H, Math.max(mn(H), px(H, o.size || 'label')), wt, o.maxW), w = ctx.measureText(text).width, a = o.align || 'left', b = o.baseline || 'middle';
    ctx.textAlign = a; ctx.textBaseline = b; ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, y); ctx.restore();
    return { x: a === 'center' ? x - w / 2 : (a === 'right' || a === 'end') ? x - w : x, y: b === 'top' ? y : b === 'middle' ? y - p / 2 : y - p, w, h: p };
  }
  // filled arrow head
  function head(ctx, x, y, a, s) {
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - s * Math.cos(a - 0.45), y - s * Math.sin(a - 0.45));
    ctx.lineTo(x - s * Math.cos(a + 0.45), y - s * Math.sin(a + 0.45)); ctx.closePath(); ctx.fill();
  }
  // straight arrow up to opts.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = tt(o); if (t <= 0) return;
    const H = ctx.canvas.height, lw = o.width || H * 0.005, hd = o.head || lw * 3.4, an = Math.atan2(y2 - y1, x2 - x1);
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, bk = Math.min(hd * 0.8, Math.hypot(ex - x1, ey - y1));
    ctx.save(); ctx.globalAlpha *= al(o); ctx.strokeStyle = ctx.fillStyle = o.color || T.ink; ctx.lineWidth = lw; ctx.lineCap = 'round';
    if (o.dash) ctx.setLineDash(o.dash);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex - Math.cos(an) * bk, ey - Math.sin(an) * bk); ctx.stroke();
    ctx.setLineDash([]); head(ctx, ex, ey, an, hd); ctx.restore();
  }
  // quadratic curved arrow up to opts.t
  function curveArrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = tt(o); if (t <= 0) return;
    const H = ctx.canvas.height, lw = o.width || H * 0.004, hd = o.head || lw * 3.6, dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1;
    const bd = o.bend == null ? -0.35 * L : o.bend, cx = (x1 + x2) / 2 - dy / L * bd, cy = (y1 + y2) / 2 + dx / L * bd;
    const q = u => [(1 - u) * (1 - u) * x1 + 2 * u * (1 - u) * cx + u * u * x2, (1 - u) * (1 - u) * y1 + 2 * u * (1 - u) * cy + u * u * y2];
    ctx.save(); ctx.globalAlpha *= al(o); ctx.strokeStyle = ctx.fillStyle = o.color || T.ink; ctx.lineWidth = lw; ctx.lineCap = 'round';
    ctx.beginPath(); ctx.moveTo(x1, y1); const e = Math.max(0, t - 0.04);
    for (let i = 1; i <= 30; i++) { const p = q(e * i / 30); ctx.lineTo(p[0], p[1]); }
    ctx.stroke();
    const p = q(t), tx = 2 * (1 - t) * (cx - x1) + 2 * t * (x2 - cx), ty = 2 * (1 - t) * (cy - y1) + 2 * t * (y2 - cy);
    head(ctx, p[0], p[1], Math.atan2(ty, tx), hd); ctx.restore();
  }
  // token chip centered, widens to fit text
  function tokenChip(ctx, x, y, size, o) {
    o = o || {}; const t = o.t == null ? 1 : o.t; if (t <= 0) return { x, y, w: 0, h: 0 };
    const H = ctx.canvas.height, col = o.color || T.accent, sc = pop(t), fs = Math.max(mn(H), size * 0.42);
    ctx.save(); ctx.globalAlpha *= al(o) * cl(t * 3); ctx.font = F(fs, '700');
    const w = Math.max(size, (o.text ? ctx.measureText(o.text).width : 0) + size * 0.45), h = size;
    ctx.translate(x, y); ctx.scale(sc, sc); rr(ctx, -w / 2, -h / 2, w, h, size * 0.18);
    if (o.hot) { ctx.shadowColor = col; ctx.shadowBlur = H * 0.025; }
    ctx.fillStyle = o.hot ? col : rgba(col, 0.16); ctx.fill(); ctx.shadowBlur = 0; ctx.strokeStyle = col; ctx.lineWidth = H * 0.003; ctx.stroke();
    if (o.text) { ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = o.hot ? T.bg : T.ink; ctx.fillText(o.text, 0, h * 0.03); }
    ctx.restore(); return { x: x - w / 2, y: y - h / 2, w, h };
  }
  // K|V cell pair centered
  function kvPair(ctx, x, y, w, h, o) {
    o = o || {}; const t = o.t == null ? 1 : o.t; if (t <= 0) return { x, y, w: 0, h: 0 };
    const H = ctx.canvas.height, col = o.color || T.accent2, g = w * 0.06, cw = (w - g) / 2, fs = Math.max(mn(H), h * 0.62);
    ctx.save(); ctx.globalAlpha *= al(o) * cl(t);
    ['K', 'V'].forEach((L, i) => {
      const cx = x - w / 2 + i * (cw + g); rr(ctx, cx, y - h / 2, cw, h, Math.min(h, cw) * 0.2);
      ctx.fillStyle = rgba(col, i ? 0.3 : 0.55); ctx.fill(); ctx.strokeStyle = col; ctx.lineWidth = H * 0.002; ctx.stroke();
      if (fs <= h * 0.98 && fs <= cw * 0.9) { ctx.font = F(fs, '700'); ctx.fillStyle = T.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(L, cx + cw / 2, y + h * 0.04); }
    });
    ctx.restore(); return { x: x - w / 2, y: y - h / 2, w, h };
  }
  // KV cache warehouse stacking count rows
  function kvStack(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height, col = o.color || T.accent2, a = tt(o), n = Math.max(0, o.count || 0);
    const sl = Math.max(o.cap || 8, Math.ceil(n)), p = w * 0.08, rh = (h - 2 * p) / sl;
    ctx.save(); ctx.globalAlpha *= al(o) * a; ctx.strokeStyle = T.dim; ctx.lineWidth = H * 0.004; ctx.lineJoin = 'round';
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y + h); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w, y); ctx.stroke();
    for (let i = 0; i < Math.ceil(n); i++) {
      const e = ease(Math.min(1, n - i)); kvPair(ctx, x + w / 2, y + h - p - (i + 0.5) * rh - (1 - e) * rh * 3, w - 2 * p, rh * 0.8, { t: e, color: col });
    }
    ctx.restore();
    if (o.label) label(ctx, o.label, x + w / 2, y - H * 0.014, { align: 'center', baseline: 'bottom', color: col, alpha: al(o) * a, weight: '600' });
    return { x, y, w, h };
  }
  // Transformer block with layer lines and glow
  function modelBlock(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height, col = o.color || T.ink, g = cl(o.glow || 0), a = tt(o);
    ctx.save(); ctx.globalAlpha *= al(o) * a;
    box(ctx, x, y, w, h, { fill: rgba(col, 0.06 + 0.2 * g), stroke: col, width: H * 0.004, glow: g, radius: H * 0.02 });
    ctx.strokeStyle = rgba(col, 0.25 + 0.3 * g); ctx.lineWidth = H * 0.003;
    for (let i = 1; i <= 5; i++) { const ly = y + h * i / 6; ctx.beginPath(); ctx.moveTo(x + w * 0.1, ly); ctx.lineTo(x + w * 0.9, ly); ctx.stroke(); }
    ctx.restore();
    panel(ctx, o.label || 'Transformer', x + w / 2, y + h / 2, { anchor: 'center', align: 'center', maxW: w * 0.92, fill: rgba(T.bg, 0.88), stroke: false, weight: '700', alpha: al(o) * a });
    return { x, y, w, h };
  }
  // GPU chip with pins and load bar
  function gpuChip(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height, col = o.color || T.ink, a = tt(o);
    const pl = Math.min(w, h) * 0.08, bx = x + pl, by = y + pl, bw = w - 2 * pl, bh = h - 2 * pl, di = Math.min(bw, bh) * 0.12, pw = Math.min(bw, bh) * 0.05;
    ctx.save(); ctx.globalAlpha *= al(o) * a; ctx.fillStyle = T.dim;
    for (let i = 0; i < 5; i++) {
      const u = (i + 0.5) / 5;
      ctx.fillRect(bx + bw * u - pw / 2, y, pw, pl); ctx.fillRect(bx + bw * u - pw / 2, by + bh, pw, pl);
      ctx.fillRect(x, by + bh * u - pw / 2, pl, pw); ctx.fillRect(bx + bw, by + bh * u - pw / 2, pl, pw);
    }
    box(ctx, bx, by, bw, bh, { fill: rgba(col, 0.08), stroke: col, width: H * 0.004, radius: H * 0.012 });
    const dx = bx + di, dy = by + di, dw = bw - 2 * di, dh = bh - 2 * di, ld = cl(o.load || 0);
    box(ctx, dx, dy, dw, dh, { fill: rgba(T.bg, 0.6), stroke: rgba(col, 0.5), radius: H * 0.008 });
    if (ld > 0) box(ctx, dx, dy + dh * (1 - ld), dw, dh * ld, { fill: rgba(col, 0.45), radius: H * 0.008 });
    ctx.restore();
    label(ctx, o.label || 'GPU', bx + bw / 2, by + bh / 2, { align: 'center', weight: '700', maxW: dw * 0.92, alpha: al(o) * a });
    return { x, y, w, h };
  }
  // data pipe with moving dots
  function flowStream(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = tt(o); if (t <= 0) return;
    const H = ctx.canvas.height, col = o.color || T.accent2, lw = o.width || H * 0.014, nd = o.dots || 6, ph = o.phase || 0;
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, L = Math.hypot(x2 - x1, y2 - y1) || 1;
    ctx.save(); ctx.globalAlpha *= al(o); ctx.lineCap = 'round'; ctx.strokeStyle = rgba(col, 0.25); ctx.lineWidth = lw;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex, ey); ctx.stroke(); ctx.fillStyle = col;
    for (let i = 0; i < nd; i++) {
      const u = (((i / nd) + ph) % 1 + 1) % 1; if (u > t) continue;
      ctx.beginPath(); ctx.arc(x1 + (x2 - x1) * u, y1 + (y2 - y1) * u, Math.max(lw * 0.4, H * 0.004), 0, Math.PI * 2); ctx.fill();
    }
    ctx.restore();
    if (o.label) {
      const off = o.labelOff == null ? lw + H * 0.04 : o.labelOff;
      panel(ctx, o.label, (x1 + ex) / 2 - (y2 - y1) / L * off, (y1 + ey) / 2 + (x2 - x1) / L * off, { anchor: 'center', align: 'center', color: col, fill: rgba(T.bg, 0.85), stroke: rgba(col, 0.5), alpha: al(o) * cl(t * 2), size: 'small' });
    }
  }
  // timeline work segment (top-left), grows from left; text label size, above if too narrow
  function segment(ctx, x, y, w, h, o) {
    o = o || {}; const t = tt(o); if (t <= 0) return { x, y, w: 0, h };
    const H = ctx.canvas.height, col = o.color || T.accent, gw = w * t;
    box(ctx, x, y, gw, h, { fill: rgba(col, o.hot ? 1 : 0.82), stroke: col, radius: o.radius == null ? H * 0.01 : o.radius, glow: o.hot ? 0.7 : 0, alpha: al(o) });
    if (o.text) {
      ctx.save(); const ok = fit(ctx, o.text, H, px(H, 'label'), '700', w - h * 0.3) && ctx.measureText(o.text).width <= w - h * 0.2; ctx.restore();
      const ta = al(o) * cl((t - 0.6) / 0.4);
      if (ok) label(ctx, o.text, x + w / 2, y + h / 2, { align: 'center', weight: '700', color: T.bg, maxW: w - h * 0.3, alpha: ta });
      else label(ctx, o.text, x + w / 2, y - H * 0.012, { align: 'center', baseline: 'bottom', weight: '700', color: col, alpha: ta });
    }
    return { x, y, w: gw, h };
  }
  // downward triangle playhead with tip at (x, y), drawn above y
  function playhead(ctx, x, y, size, o) {
    o = o || {}; const t = tt(o); if (t <= 0) return;
    const H = ctx.canvas.height; ctx.save(); ctx.globalAlpha *= al(o) * t; ctx.fillStyle = ctx.strokeStyle = o.color || T.ink;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - size * 0.5, y - size * 0.8); ctx.lineTo(x + size * 0.5, y - size * 0.8); ctx.closePath(); ctx.fill();
    ctx.lineWidth = H * 0.003; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(x, y - size * 0.8); ctx.lineTo(x, y - size * 1.4); ctx.stroke();
    ctx.restore();
  }
  return { title, panel, label, arrow, curveArrow, box, ease, reveal, stagger, pop, lift, beat, beatAt, enter, exit, rand, wrap, font, safe, rgba,
    tokenChip, kvPair, kvStack, modelBlock, gpuChip, flowStream, segment, playhead };
}