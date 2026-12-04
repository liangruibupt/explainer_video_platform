function __modelKit(T) {
  const S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {};
  const IN = TR.in_frames || 16, OUT = TR.out_frames || 12, LEAD = MO.beat_lead_frames == null ? 5 : MO.beat_lead_frames, FAM = T.font || 'serif';
  const cl = v => v < 0 ? 0 : v > 1 ? 1 : (v || 0);
  const EZ = { linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeInOutCubic: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2,
    easeInOutSine: t => (1 - Math.cos(Math.PI * t)) / 2, easeOutSine: t => Math.sin(t * Math.PI / 2) };
  // clamped easing, default style.motion.ease
  const ease = (t, kind) => cl((EZ[kind || MO.ease] || EZ.easeInOutSine)(cl(t)));
  // eased progress from frame at over dur frames
  const reveal = (f, at, dur) => ease((f - at) / Math.max(1, dur || 1));
  // frame of a beat word in the current scene
  const beat = (word, beats) => { const b = (beats || T.sceneBeats || []).find(x => x && x.word === word && x.frame != null && isFinite(x.frame)); return b ? Math.round(b.frame) : null; };
  // cue start: beat minus lead, or fallback
  const beatAt = (word, fb, beats) => { const b = beat(word, beats); return b == null ? fb : Math.max(0, b - LEAD); };
  // scene entrance alpha
  const enter = f => ease(f / IN);
  // scene exit alpha, 0 at last frame
  const exit = (f, n) => 1 - ease((f - (n - OUT) + 1) / OUT);
  // seeded PRNG (mulberry32)
  const rand = seed => { let a = ((seed || 1) * 2654435761) >>> 0 || 1; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; }; };
  const px = (kind, h) => typeof kind === 'number' ? kind : (h || T.H || T.height || 1080) * (TY[kind] || TY.label || 0.034);
  // css font string from type kind or px
  const font = (kind, weight, h) => `${weight || 400} ${Math.round(px(kind, h))}px ${FAM}`;
  // hex colour with alpha
  const rgba = (hex, a) => { const m = /^#?([0-9a-f]{6})$/i.exec(hex || ''); if (!m) return hex; const v = parseInt(m[1], 16); return `rgba(${v >> 16},${v >> 8 & 255},${v & 255},${a})`; };
  // number counting text
  const countText = (a, b, t, dec, suf) => (a + (b - a) * cl(t)).toFixed(dec || 0) + (suf || '');
  // usable box above the caption zone
  const safe = ctx => { const W = ctx.canvas.width, H = ctx.canvas.height, x0 = W * (SF.margin_x || .06), y0 = H * (SF.margin_top || .07), y1 = H * (1 - (SF.caption_bottom || .16));
    return { x0, y0, x1: W - x0, y1, w: W - 2 * x0, h: y1 - y0 }; };
  const CJK = '\u2E80-\u9FFF\u3000-\u303F\uF900-\uFAFF\uFF00-\uFFEF';
  const TOK = new RegExp(`[${CJK}]|[^\\s${CJK}]+\\s*|\\s+`, 'g');
  // wrap with current font: CJK per char, latin per word, \n breaks
  const wrap = (ctx, text, maxW) => { const out = [];
    String(text == null ? '' : text).split('\n').forEach(par => { let line = '';
      const push = tk => { if (!line || ctx.measureText((line + tk).trimEnd()).width <= maxW) line += tk; else { out.push(line.trimEnd()); line = tk.trim() ? tk : ''; } };
      (par.match(TOK) || []).forEach(tok => ctx.measureText(tok.trimEnd()).width > maxW && tok.length > 1 ? [...tok].forEach(push) : push(tok));
      out.push(line.trimEnd()); });
    return out; };
  // internal hand-drawn stroke drawn up to o.t
  const ink = (ctx, pts, o) => { o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0 || !pts || pts.length < 2) return;
    const r = rand(o.seed || 3), p1 = r() * 6.28, p2 = r() * 6.28, wob = o.wobble == null ? 1.5 : o.wobble, P = [];
    let tot = 0, s = 0; for (let i = 1; i < pts.length; i++) tot += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    if (tot <= 0) return;
    for (let i = 0; i < pts.length - 1; i++) { const [ax, ay] = pts[i], [bx, by] = pts[i + 1], d = Math.hypot(bx - ax, by - ay) || 1, m = Math.max(1, Math.ceil(d / 10));
      for (let j = 0; j < m; j++) { const u = j / m, ss = s + d * u, k = wob * Math.sin(Math.PI * ss / tot) * (0.7 * Math.sin(ss / 41 + p1) + 0.3 * Math.sin(ss / 11 + p2));
        P.push([ax + (bx - ax) * u - (by - ay) / d * k, ay + (by - ay) * u + (bx - ax) / d * k, ss]); }
      s += d; }
    const L = pts[pts.length - 1], lim = tot * t; P.push([L[0], L[1], tot]);
    ctx.save(); ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = o.width || 3; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha); if (o.dash) ctx.setLineDash(o.dash);
    ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]);
    for (let i = 1; i < P.length; i++) { const q = P[i]; if (q[2] <= lim) ctx.lineTo(q[0], q[1]); else { const a = P[i - 1], u = (lim - a[2]) / ((q[2] - a[2]) || 1); ctx.lineTo(a[0] + (q[0] - a[0]) * u, a[1] + (q[1] - a[1]) * u); break; } }
    ctx.stroke(); ctx.restore(); };
  const rrPts = (x, y, w, h, r) => { r = Math.max(0, Math.min(r, w / 2, h / 2)); const P = [[x + r, y]];
    [[x + w - r, y + r, -90], [x + w - r, y + h - r, 0], [x + r, y + h - r, 90], [x + r, y + r, 180]].forEach(([cx, cy, a0]) => { for (let i = 0; i <= 5; i++) { const a = (a0 + i * 18) * Math.PI / 180; P.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]); } });
    P.push([x + r + Math.min(24, w * 0.06), y - 1]); return P; };
  // hand-drawn rounded card frame with optional light wash
  const inkCard = (ctx, x, y, w, h, o) => { o = o || {}; const H = ctx.canvas.height, a = o.alpha == null ? 1 : o.alpha, t = o.t == null ? 1 : o.t, col = o.color || T.ink, lw = o.width || H * 0.0028, sd = o.seed || 11;
    const P = rrPts(x, y, w, h, o.radius == null ? H * 0.012 : o.radius);
    if (o.wash) { ctx.save(); ctx.globalAlpha *= cl(a * ease((t - 0.5) / 0.5)); ctx.fillStyle = o.wash === true ? rgba(col, 0.06) : o.wash; ctx.beginPath(); P.slice(0, -1).forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.closePath(); ctx.fill(); ctx.restore(); }
    ink(ctx, P, { t, color: col, width: lw, seed: sd, alpha: a, wobble: H * 0.0016 });
    ink(ctx, P, { t: t * 0.97, color: col, width: lw * 0.45, seed: sd + 5, alpha: a * 0.35, wobble: H * 0.003 });
    return { x, y, w, h }; };
  // one-line text without panel
  const label = (ctx, text, x, y, o) => { o = o || {}; const H = ctx.canvas.height, str = String(text == null ? '' : text); let size = px(o.size || 'label', H);
    ctx.save(); ctx.font = font(size, o.weight, H); let w = ctx.measureText(str).width;
    if (o.maxW && w > o.maxW) { size = Math.max(H * 0.03, size * o.maxW / w); ctx.font = font(size, o.weight, H); w = ctx.measureText(str).width; }
    const al = o.align || 'left', bl = o.baseline || 'alphabetic'; ctx.textAlign = al; ctx.textBaseline = bl; ctx.fillStyle = o.color || T.ink;
    ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha); ctx.fillText(str, x, y); ctx.restore();
    const bx = al === 'center' ? x - w / 2 : (al === 'right' || al === 'end') ? x - w : x;
    const by = bl === 'middle' ? y - size / 2 : (bl === 'top' || bl === 'hanging') ? y : bl === 'bottom' ? y - size : y - size * 0.85;
    return { x: bx, y: by, w, h: size }; };
  // wrapped text inside a hand-drawn card sized by measureText
  const panel = (ctx, text, x, y, o) => { o = o || {}; const H = ctx.canvas.height, size = px(o.size || 'label', H), pad = o.pad == null ? H * 0.024 : o.pad, maxW = o.maxW || safe(ctx).w;
    const lh = size * 1.4, t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha;
    ctx.save(); ctx.font = font(size, o.weight, H);
    const lines = [].concat(text).reduce((acc, s) => acc.concat(wrap(ctx, s, Math.max(10, maxW - 2 * pad))), []);
    const tw = Math.max(1, ...lines.map(s => ctx.measureText(s).width)); ctx.restore();
    const w = Math.min(maxW, tw + 2 * pad), h = lines.length * lh + 2 * pad, c = o.anchor === 'center', bx = c ? x - w / 2 : x, by = c ? y - h / 2 : y;
    inkCard(ctx, bx, by, w, h, { t, alpha: a, color: o.stroke || T.ink, wash: o.fill == null ? true : o.fill, seed: o.seed, radius: o.radius });
    ctx.save(); ctx.font = font(size, o.weight, H); ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'middle';
    ctx.globalAlpha *= cl(a * ease((t - 0.25) / 0.5)); const al = o.align || 'left'; ctx.textAlign = al;
    const tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
    lines.forEach((s, i) => ctx.fillText(s, tx, by + pad + lh * (i + 0.5))); ctx.restore();
    return { x: bx, y: by, w, h }; };
  // scene heading with ink underline stroke and optional subtitle
  const title = (ctx, text, o) => { o = o || {}; const H = ctx.canvas.height, sf = safe(ctx), a0 = o.f == null ? 1 : enter(o.f), a = a0 * (o.alpha == null ? 1 : o.alpha);
    const rise = (1 - a0) * 24, al = o.align || 'left', x = al === 'center' ? (sf.x0 + sf.x1) / 2 : sf.x0, str = String(text);
    let size = px('title', H); ctx.save(); ctx.font = font(size, 700, H); let w = ctx.measureText(str).width;
    if (w > sf.w) { size = Math.max(H * 0.04, size * sf.w / w); ctx.font = font(size, 700, H); w = ctx.measureText(str).width; } ctx.restore();
    label(ctx, str, x, sf.y0 + rise, { size, weight: 700, color: o.color || T.ink, align: al, baseline: 'top', alpha: a });
    const lx = al === 'center' ? x - w / 2 : x, uy = sf.y0 + size * 1.2 + rise, uw = Math.min(w, H * 0.3);
    ink(ctx, [[lx, uy + 2], [lx + uw * 0.5, uy - 1], [lx + uw, uy + 1]], { t: o.f == null ? 1 : reveal(o.f, 4, 28), color: T.dim, width: H * 0.004, alpha: a, seed: 17, wobble: H * 0.002 });
    let h = uy - sf.y0 - rise + H * 0.01, sw = 0;
    if (o.sub) { const b = label(ctx, o.sub, al === 'center' ? x : lx, uy + H * 0.022, { size: 'subtitle', color: T.dim, align: al, baseline: 'top', alpha: a, maxW: sf.w }); h = b.y + b.h - sf.y0 - rise; sw = b.w; }
    const bw = Math.max(w, sw); return { x: al === 'center' ? x - bw / 2 : x, y: sf.y0, w: bw, h }; };
  // hand-drawn arrow drawn up to opts.t
  const arrow = (ctx, x1, y1, x2, y2, o) => { o = o || {}; const H = ctx.canvas.height, t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const col = o.color || T.ink, lw = o.width || H * 0.0032, hd = o.head == null ? H * 0.018 : o.head, a = o.alpha == null ? 1 : o.alpha;
    ink(ctx, [[x1, y1], [x2, y2]], { t, color: col, width: lw, alpha: a, seed: o.seed || 5, wobble: o.wobble == null ? H * 0.002 : o.wobble, dash: o.dash === true ? [lw * 3, lw * 2.5] : o.dash });
    if (!hd) return; const ang = Math.atan2(y2 - y1, x2 - x1), tx = x1 + (x2 - x1) * t, ty = y1 + (y2 - y1) * t;
    [-0.45, 0.45].forEach((d, i) => ink(ctx, [[tx - hd * Math.cos(ang + d), ty - hd * Math.sin(ang + d)], [tx, ty]], { color: col, width: lw, alpha: a * cl(t * 6), wobble: 0.5, seed: 9 + i })); };
  // ink circle node with short text or number
  const inkNode = (ctx, x, y, r, o) => { o = o || {}; const H = ctx.canvas.height, t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha, col = o.color || T.ink, P = [];
    for (let i = 0; i <= 40; i++) { const g = -1.9 + i / 40 * 6.55, rr = r * (1 + 0.025 * Math.sin(i * 0.35)); P.push([x + rr * Math.cos(g), y + rr * Math.sin(g)]); }
    if (o.fill) { ctx.save(); ctx.globalAlpha *= cl(a * ease((t - 0.4) / 0.6)); ctx.fillStyle = o.fill === true ? rgba(col, 0.1) : o.fill; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); ctx.restore(); }
    ink(ctx, P, { t, color: col, width: o.width || H * 0.0034, alpha: a, seed: o.seed || 21, wobble: r * 0.03 });
    if (o.text != null) label(ctx, String(o.text), x, y, { size: o.size || Math.max(H * 0.03, r * 0.9), weight: 700, color: o.textColor || col, align: 'center', baseline: 'middle', alpha: a * ease((t - 0.3) / 0.5) });
    return { x: x - r, y: y - r, w: 2 * r, h: 2 * r }; };
  // dry vermilion brush sweep for emphasis
  const brushMark = (ctx, x, y, w, o) => { o = o || {}; const H = ctx.canvas.height, lw = o.width || H * 0.011, t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha, col = o.color || T.accent;
    [[1, 0.75, 0], [0.55, 0.5, lw * 0.35], [0.4, 0.45, -lw * 0.3]].forEach(([k, al, dy], i) => ink(ctx, [[x, y + dy + lw * 0.2], [x + w * 0.5, y + dy - lw * 0.15], [x + w, y + dy]],
      { t: t * (1 - i * 0.04), color: col, width: lw * k, alpha: a * al, seed: (o.seed || 31) + i, wobble: lw * 0.25 })); };
  // large calligraphic keyword, chars fade in one by one
  const keyword = (ctx, text, x, y, size, o) => { o = o || {}; const H = ctx.canvas.height, str = String(text), ch = [...str], t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha; let s = size || H * 0.13;
    ctx.save(); ctx.font = font(s, 700, H); let w = ctx.measureText(str).width; const mw = o.maxW || safe(ctx).w;
    if (w > mw) { s *= mw / w; ctx.font = font(s, 700, H); w = ctx.measureText(str).width; }
    const bx = o.align === 'center' ? x - w / 2 : o.align === 'right' ? x - w : x, base = ctx.globalAlpha; let cx = bx;
    ctx.textBaseline = 'middle'; ctx.textAlign = 'left'; ctx.fillStyle = o.color || T.ink;
    ch.forEach((c, i) => { const q = ease((t * (ch.length + 1) - i) / 2), cw = ctx.measureText(c).width, sc = 1 + 0.06 * (1 - q);
      ctx.globalAlpha = base * cl(a) * q; ctx.save(); ctx.translate(cx + cw / 2, y); ctx.scale(sc, sc); ctx.fillText(c, -cw / 2, 0); ctx.restore(); cx += cw; });
    ctx.restore(); return { x: bx, y: y - s / 2, w, h: s }; };
  // vertical small annotation, top to bottom
  const vtext = (ctx, text, x, y, o) => { o = o || {}; const H = ctx.canvas.height, s = px(o.size || 'small', H), ch = [...String(text)], t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha, lh = s * (o.gap || 1.15);
    ctx.save(); ctx.font = font(s, o.weight, H); ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.dim; const base = ctx.globalAlpha;
    ch.forEach((c, i) => { ctx.globalAlpha = base * cl(a) * ease((t * (ch.length + 1) - i) / 2); ctx.fillText(c, x, y + i * lh); });
    ctx.restore(); return { x: x - s / 2, y, w: s, h: ch.length * lh }; };
  // two layers of faint distant ink mountains on baseline y
  const mountains = (ctx, x, y, w, h, o) => { o = o || {}; const H = ctx.canvas.height, t = o.t == null ? 1 : o.t, a = o.alpha == null ? 1 : o.alpha, col = o.color || T.ink;
    [[1, 0.05, 0.25], [0.62, 0.08, 0.4]].forEach(([hk, wa, sa], L) => { const r = rand((o.seed || 41) + L * 7), P = [], ph = r() * 6, f1 = 1.5 + r() * 1.5, f2 = 4 + r() * 3;
      for (let i = 0; i <= 32; i++) { const u = i / 32, v = cl(0.55 + 0.3 * Math.sin(u * f1 * Math.PI + ph) + 0.15 * Math.sin(u * f2 * Math.PI + ph * 2)) * Math.pow(Math.sin(Math.PI * u), 0.6); P.push([x + u * w, y - h * hk * v]); }
      ctx.save(); ctx.globalAlpha *= cl(a * ease((t - 0.3) / 0.7)); ctx.fillStyle = rgba(col, wa); ctx.beginPath(); P.forEach((p, i) => i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])); ctx.lineTo(x + w, y); ctx.lineTo(x, y); ctx.closePath(); ctx.fill(); ctx.restore();
      ink(ctx, P, { t, color: col, width: H * (L ? 0.003 : 0.002), alpha: a * sa, seed: 50 + L, wobble: H * 0.002 }); });
    return { x, y: y - h, w, h }; };
  return { title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, rgba, countText, inkCard, inkNode, brushMark, keyword, vtext, mountains };
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // rice-paper texture: fibres + grain + edge shading, static for a seed
  function paperFiber(ctx, W, H, seed, o) { o = o || {}; const r = rng(seed || 3);
    ctx.save(); ctx.strokeStyle = o.color || T.dim; ctx.lineWidth = 1;
    for (let i = 0; i < (o.fibres || 140); i++) { const x = r() * W, y = r() * H, a = r() * 6.28, l = 6 + r() * 22;
      ctx.globalAlpha = 0.05 + r() * 0.08; ctx.beginPath(); ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x + Math.cos(a) * l * 0.5 + r() * 4, y + Math.sin(a) * l * 0.5, x + Math.cos(a) * l, y + Math.sin(a) * l); ctx.stroke(); }
    ctx.fillStyle = o.color || T.dim;
    for (let i = 0; i < W * H / 1400; i++) { ctx.globalAlpha = 0.06 + r() * 0.06; ctx.fillRect(r() * W, r() * H, 1, 1); }
    const g = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.4, W / 2, H / 2, Math.max(W, H) * 0.7);
    g.addColorStop(0, 'rgba(60,45,30,0)'); g.addColorStop(1, 'rgba(60,45,30,0.16)');
    ctx.globalAlpha = 1; ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }
  // hand-drawn polyline: pts [[x,y]..] resampled, pushed off true by seeded wobble px,
  // drawn up to progress t (0..1); o {t, color, width, wobble, seed, alpha, cap}
  function wobblyLine(ctx, pts, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (!pts || pts.length < 2 || t <= 0) return; const r = rng(o.seed || 7), wb = o.wobble == null ? 2 : o.wobble;
    const seg = []; let total = 0;
    for (let i = 1; i < pts.length; i++) { const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); seg.push(d); total += d; }
    const stepLen = 6, out = [];
    for (let i = 1; i < pts.length; i++) { const k = Math.max(1, Math.ceil(seg[i - 1] / stepLen));
      for (let j = 0; j < k; j++) { const u = j / k; out.push([pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * u, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * u]); } }
    out.push(pts[pts.length - 1]); const m = Math.max(2, Math.round(out.length * t));
    ctx.save(); ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = o.width || 3; ctx.lineCap = o.cap || 'round'; ctx.lineJoin = 'round';
    ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha); ctx.beginPath();
    let ph = r() * 6.28;
    for (let i = 0; i < m; i++) { ph += 0.35 + r() * 0.2; const dx = Math.sin(ph) * wb, dy = Math.cos(ph * 1.3) * wb;
      if (i === 0) ctx.moveTo(out[i][0] + dx, out[i][1] + dy); else ctx.lineTo(out[i][0] + dx, out[i][1] + dy); }
    ctx.stroke(); ctx.restore(); }
  // vermilion seal stamp (always vermilion unless o.color): square of size with 1-4 characters; o {t, color, ink, rot}
  function seal(ctx, x, y, size, text, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const s = size * (1 + 0.25 * (1 - t)); const r = rng(11);
    ctx.save(); ctx.translate(x, y); ctx.rotate(o.rot == null ? -0.05 : o.rot); ctx.globalAlpha *= t;
    ctx.fillStyle = o.color || '#b8322a'; ctx.fillRect(-s / 2, -s / 2, s, s);
    ctx.globalCompositeOperation = 'destination-out';
    for (let i = 0; i < 40; i++) { ctx.globalAlpha = 0.25 * t; ctx.fillRect(-s / 2 + r() * s, -s / 2 + r() * s, 1 + r() * 3, 1 + r() * 2); }
    ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = t;
    const chars = String(text || '').slice(0, 4).split(''); const per = chars.length > 1 ? 2 : 1;
    const fs = s * (per === 2 ? 0.4 : 0.66); ctx.fillStyle = o.ink || '#f6eee0';
    ctx.font = '700 ' + Math.round(fs) + 'px ' + T.font; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    if (per === 1) ctx.fillText(chars[0] || '', 0, 0);
    else chars.forEach((c, i) => { const col = 1 - Math.floor(i / 2), row = i % 2;
      ctx.fillText(c, (col - 0.5) * s * 0.44, (row - 0.5) * s * 0.44); });
    ctx.restore(); }
  // cache of the static background helpers (design.STATIC_BG), keyed by their arguments
  function __memoBg(fn) {
    const cache = new Map();
    return function (ctx, W, H, ...rest) {
      if (typeof OffscreenCanvas === 'undefined' || !(W > 0) || !(H > 0)) return fn(ctx, W, H, ...rest);
      let key;
      try { key = JSON.stringify([W, H, rest]); } catch (e) { return fn(ctx, W, H, ...rest); }
      let c = cache.get(key);
      if (!c) {
        if (cache.size >= 8) return fn(ctx, W, H, ...rest);
        c = new OffscreenCanvas(Math.ceil(W), Math.ceil(H));
        fn(c.getContext('2d'), W, H, ...rest);
        cache.set(key, c);
      }
      ctx.save(); ctx.globalAlpha = 1; ctx.drawImage(c, 0, 0, Math.ceil(W), Math.ceil(H)); ctx.restore();
    };
  }
  return { rng, paperFiber: __memoBg(paperFiber), wobblyLine, seal };
}

function makeKit(T) {
  // preset-extras: paper-ink (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
