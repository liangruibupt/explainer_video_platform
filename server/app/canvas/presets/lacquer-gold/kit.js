function __modelKit(T) {
  const S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {};
  const IN = TR.in_frames || 14, OUT = TR.out_frames || 12, LEAD = MO.beat_lead_frames == null ? 4 : MO.beat_lead_frames;
  // clamp to 0..1 (NaN -> 0)
  const cl = v => (v > 1 ? 1 : v > 0 ? v : 0);
  const EZ = {
    linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeOutQuart: t => 1 - Math.pow(1 - t, 4),
    easeInOutCubic: t => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)
  };
  // easing, clamped, ease(0)=0 ease(1)=1
  function ease(t, kind) { t = cl(t); if (t === 0 || t === 1) return t; return cl((EZ[kind || MO.ease] || EZ.easeOutQuart)(t)); }
  // eased progress from frame at over dur frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 1)); }
  // frame of a beat word in the current scene
  function beat(word) {
    const bs = T.sceneBeats || [];
    for (const b of bs) if (b && b.word === word && typeof b.frame === 'number' && isFinite(b.frame)) return b.frame;
    return null;
  }
  // cue frame: beat minus lead, or fallback
  function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - LEAD); }
  // scene entrance alpha
  function enter(f) { return ease(f / IN); }
  // scene exit alpha
  function exit(f, n) { return cl((n - 1 - f) / OUT); }
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // type size in px
  function px(kind, H) { return typeof kind === 'number' ? kind : Math.round((H || T.H || 1080) * (TY[kind] || TY.label || 0.034)); }
  // css font string
  function font(kind, weight, H) { return (weight || 400) + ' ' + px(kind, H) + 'px ' + T.font; }
  // canvas size
  function dims(ctx) { return [ctx.canvas.width, ctx.canvas.height]; }
  // safe box above the caption zone
  function safe(ctx) {
    const [W, H] = dims(ctx), x0 = W * (SF.margin_x || 0.06), y0 = H * (SF.margin_top || 0.07), y1 = H * (1 - (SF.caption_bottom || 0.16));
    return { x0, y0, x1: W - x0, y1, w: W - 2 * x0, h: y1 - y0 };
  }
  const R = '\\u2E80-\\u9FFF\\uF900-\\uFAFF\\uFE30-\\uFE4F\\uFF00-\\uFFEF\\u3000-\\u303F';
  const TOK = new RegExp('[' + R + ']|[^\\s' + R + ']+|\\s+', 'g');
  // wrap with current font: CJK per char, latin per word, \n breaks
  function wrap(ctx, text, maxW) {
    const out = [], m = s => ctx.measureText(s).width, tr = s => s.replace(/\s+$/, '');
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      for (const tk of (par.match(TOK) || [])) {
        if (m(line + tk) <= maxW) { line += tk; continue; }
        if (/^\s+$/.test(tk)) { if (line.trim()) out.push(tr(line)); line = ''; continue; }
        if (line.trim()) out.push(tr(line));
        line = '';
        if (m(tk) <= maxW) { line = tk; continue; }
        for (const ch of Array.from(tk)) { if (line && m(line + ch) > maxW) { out.push(line); line = ch; } else line += ch; }
      }
      out.push(tr(line));
    });
    return out;
  }
  // soft gold gradient over a box
  function gold(ctx, x0, y0, x1, y1) {
    const g = ctx.createLinearGradient(x0, y0, Math.max(x1, x0 + 1), Math.max(y1, y0 + 1));
    g.addColorStop(0, T.accent); g.addColorStop(0.5, T.ink); g.addColorStop(1, T.accent); return g;
  }
  // rounded rect path
  function rr(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // polyline drawn up to o.t of its length; returns pen tip
  function trace(ctx, pts, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t);
    if (!pts || pts.length < 2 || t <= 0) return pts && pts[0];
    let L = 0, xs = pts.map(p => p[0]), ys = pts.map(p => p[1]); const seg = [];
    for (let i = 1; i < pts.length; i++) { const s = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); seg.push(s); L += s; }
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    ctx.lineWidth = o.width || 2; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; if (o.dash) ctx.setLineDash(o.dash);
    ctx.strokeStyle = o.color || gold(ctx, Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys));
    let rem = L * t, tip = pts[0]; ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i], s = seg[i - 1];
      if (rem >= s) { ctx.lineTo(b[0], b[1]); tip = b; rem -= s; } else { const u = s ? rem / s : 0; tip = [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]; ctx.lineTo(tip[0], tip[1]); break; }
    }
    ctx.stroke(); ctx.restore(); return tip;
  }
  // set the largest font <= kind that fits maxW (not below label)
  function fit(ctx, text, kind, weight, maxW, H) {
    let s = px(kind, H); const min = Math.min(s, px('label', H)); ctx.font = font(s, weight, H);
    while (ctx.measureText(text).width > maxW && s > min) { s -= 2; ctx.font = font(s, weight, H); }
    return s;
  }
  // scene heading at the top-left safe margin, gold underline draws on
  function title(ctx, text, o) {
    o = o || {}; const [W, H] = dims(ctx), sf = safe(ctx);
    const a = o.f == null ? 1 : enter(o.f), ex = o.f != null && o.n ? exit(o.f, o.n) : 1;
    ctx.save(); ctx.globalAlpha *= a * ex * cl(o.alpha == null ? 1 : o.alpha);
    const sz = fit(ctx, text, 'title', 700, sf.w, H), tw = ctx.measureText(text).width;
    const c = o.align === 'center', x = c ? W / 2 - tw / 2 : sf.x0, y = sf.y0 + (1 - a) * 24;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, y);
    const ut = o.f == null ? 1 : reveal(o.f, 4, 26);
    rule(ctx, x, y + sz * 1.22, Math.min(tw, Math.max(tw * 0.35, H * 0.2)), { t: ut, width: Math.max(2, H * 0.0025) });
    let h = sz * 1.3, w = tw;
    if (o.sub) {
      const ss = fit(ctx, o.sub, 'subtitle', 400, sf.w, H), sw = ctx.measureText(o.sub).width;
      ctx.fillStyle = T.dim; ctx.fillText(o.sub, c ? W / 2 - sw / 2 : sf.x0, y + sz * 1.45); h = sz * 1.45 + ss * 1.2; w = Math.max(w, sw);
    }
    ctx.restore(); return { x: c ? W / 2 - w / 2 : sf.x0, y: sf.y0, w, h };
  }
  // wrapped text in a rounded panel sized by measureText
  function panel(ctx, text, x, y, o) {
    o = o || {}; const [, H] = dims(ctx), sz = px(o.size || 'label', H), pad = o.pad == null ? Math.round(sz * 0.6) : o.pad;
    const maxW = o.maxW || safe(ctx).w;
    ctx.save(); ctx.font = font(sz, o.weight || 400, H);
    let lines = []; (Array.isArray(text) ? text : [text]).forEach(s => { lines = lines.concat(wrap(ctx, s, Math.max(sz, maxW - 2 * pad))); });
    const lw = Math.max(0, ...lines.map(l => ctx.measureText(l).width)), w = Math.min(maxW, lw + 2 * pad);
    const lh = sz * 1.4, h = lines.length * lh - sz * 0.4 + 2 * pad;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    rr(ctx, bx, by, w, h, o.radius == null ? sz * 0.3 : o.radius);
    if (o.fill !== 'none') { ctx.fillStyle = o.fill || T.bg; ctx.fill(); }
    if (o.stroke !== 'none') { ctx.strokeStyle = o.stroke || T.dim; ctx.lineWidth = Math.max(1.5, H * 0.0018); ctx.stroke(); }
    ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'top';
    const al = o.align || 'left'; ctx.textAlign = al;
    const tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
    lines.forEach((l, i) => ctx.fillText(l, tx, by + pad + i * lh - sz * 0.05));
    ctx.restore(); return { x: bx, y: by, w, h, lines };
  }
  // single short text without panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const [, H] = dims(ctx), sz = px(o.size || 'label', H);
    ctx.save(); ctx.font = font(sz, o.weight || 400, H); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    const al = o.align || 'left', bl = o.baseline || 'middle', w = ctx.measureText(String(text)).width;
    ctx.textAlign = al; ctx.textBaseline = bl; ctx.fillStyle = o.color || T.ink; ctx.fillText(String(text), x, y);
    ctx.restore();
    const bx = al === 'center' ? x - w / 2 : al === 'right' ? x - w : x;
    const by = bl === 'top' ? y : bl === 'middle' ? y - sz / 2 : y - sz * 0.85;
    return { x: bx, y: by, w, h: sz };
  }
  // straight arrow drawn up to o.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const [, H] = dims(ctx), t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, ang = Math.atan2(y2 - y1, x2 - x1), hd = o.head || H * 0.02;
    const c = o.color || T.accent, lw = o.width || Math.max(2, H * 0.003);
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    const bx = ex - Math.cos(ang) * hd * 0.8 * Math.min(1, t * 4), by = ey - Math.sin(ang) * hd * 0.8 * Math.min(1, t * 4);
    trace(ctx, [[x1, y1], [bx, by]], { color: c, width: lw, dash: o.dash });
    ctx.fillStyle = c; ctx.beginPath(); ctx.moveTo(ex, ey);
    ctx.lineTo(ex - Math.cos(ang - 0.42) * hd, ey - Math.sin(ang - 0.42) * hd);
    ctx.lineTo(ex - Math.cos(ang + 0.42) * hd, ey - Math.sin(ang + 0.42) * hd); ctx.closePath(); ctx.fill();
    ctx.restore();
  }
  // gold emphasis rule with small diamond ends
  function rule(ctx, x, y, w, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const [, H] = dims(ctx), d = H * 0.006;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    trace(ctx, [[x, y], [x + w, y]], { t, color: o.color, width: o.width || Math.max(2, H * 0.002) });
    ctx.fillStyle = o.color || T.accent;
    [[x, 1], [x + w * t, t]].forEach(([px2, a]) => { ctx.beginPath(); ctx.moveTo(px2, y - d); ctx.lineTo(px2 + d, y); ctx.lineTo(px2, y + d); ctx.lineTo(px2 - d, y); ctx.closePath(); ctx.fill(); });
    ctx.restore();
  }
  // MOTIF gold line card drawn on clockwise, corner ornaments
  function card(ctx, x, y, w, h, o) {
    o = o || {}; const [, H] = dims(ctx), t = cl(o.t == null ? 1 : o.t), on = !!o.active;
    const lw = o.width || (on ? Math.max(3, H * 0.003) : Math.max(1.5, H * 0.0018));
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    trace(ctx, [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]], { t, width: lw, color: o.color || (on ? null : T.dim) });
    const ca = cl((t - 0.7) / 0.3), c = Math.min(w, h) * 0.09, i = Math.min(w, h) * 0.045;
    if (ca > 0) {
      ctx.globalAlpha *= ca;
      [[x + i, y + i, 1, 1], [x + w - i, y + i, -1, 1], [x + w - i, y + h - i, -1, -1], [x + i, y + h - i, 1, -1]].forEach(([cx, cy, sx, sy]) =>
        trace(ctx, [[cx, cy + sy * c], [cx, cy], [cx + sx * c, cy]], { width: Math.max(1.5, lw * 0.7), color: on ? T.accent : T.dim }));
    }
    ctx.restore(); return { x, y, w, h };
  }
  // MOTIF cinnabar node with gold ring
  function node(ctx, x, y, r, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const [, H] = dims(ctx), s = ease(Math.min(1, t * 1.6));
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    ctx.fillStyle = T.accent2; ctx.beginPath(); ctx.arc(x, y, r * s, 0, Math.PI * 2); ctx.fill();
    if (o.ring !== false) {
      ctx.strokeStyle = T.accent; ctx.lineWidth = Math.max(1.5, H * 0.002);
      ctx.beginPath(); ctx.arc(x, y, r * 1.7, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * ease(t)); ctx.stroke();
    }
    ctx.restore();
  }
  // MOTIF scroll timeline ruler with ticks and rolled ends
  function ruler(ctx, x, y, w, o) {
    o = o || {}; const [, H] = dims(ctx), t = cl(o.t == null ? 1 : o.t), n = o.ticks || 10, th = H * 0.014;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    trace(ctx, [[x, y], [x + w, y]], { t, color: o.color, width: Math.max(2, H * 0.0025) });
    for (let i = 0; i <= n; i++) {
      const u = i / n, a = cl((t - u) * n + 0.5); if (a <= 0) continue;
      const big = i === 0 || i === n || i % 5 === 0;
      trace(ctx, [[x + w * u, y - (big ? th : th * 0.55)], [x + w * u, y + (big ? th : th * 0.55)]], { alpha: a, color: big ? T.accent : T.dim, width: 2 });
    }
    ctx.strokeStyle = T.accent; ctx.lineWidth = 2; ctx.globalAlpha *= cl(t * 3);
    [x - th * 0.9, x + w + th * 0.9 * (t >= 1 ? 1 : -1) * 0 + th * 0.9 * t].forEach((cx, k) => {
      const ex = k ? x + w * t + th * 0.9 : cx; rr(ctx, ex - th * 0.35, y - th * 2.2, th * 0.7, th * 4.4, th * 0.35); ctx.stroke();
    });
    ctx.restore(); return { x, y: y - th * 2.2, w, h: th * 4.4 };
  }
  // MOTIF vertical text column, chars appear one by one
  function vtext(ctx, text, x, y, o) {
    o = o || {}; const [, H] = dims(ctx), sz = px(o.size || 'subtitle', H), ch = Array.from(String(text)).filter(c => c !== '\n');
    const t = cl(o.t == null ? 1 : o.t), lh = sz * 1.15;
    ctx.save(); ctx.font = font(sz, o.weight || 700, H); ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.ink;
    const base = ctx.globalAlpha * cl(o.alpha == null ? 1 : o.alpha);
    ch.forEach((c, i) => { const a = cl(t * ch.length - i); ctx.globalAlpha = base * a; ctx.fillText(c, x, y + i * lh - (1 - a) * sz * 0.2); });
    ctx.restore(); return { x: x - sz / 2, y, w: sz, h: ch.length * lh };
  }
  // MOTIF numbered diamond step marker
  function stepMark(ctx, x, y, size, o) {
    o = o || {}; const [, H] = dims(ctx), t = cl(o.t == null ? 1 : o.t), r = size / 2, on = !!o.active;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    trace(ctx, [[x, y - r], [x + r, y], [x, y + r], [x - r, y], [x, y - r]], { t, width: on ? Math.max(3, H * 0.003) : 2, color: on ? null : T.dim });
    if (on) trace(ctx, [[x, y - r * 0.78], [x + r * 0.78, y], [x, y + r * 0.78], [x - r * 0.78, y], [x, y - r * 0.78]], { t, width: 1.5, color: T.accent, alpha: 0.6 });
    if (o.text != null) {
      ctx.globalAlpha *= cl(t * 2 - 0.5); ctx.font = font(Math.max(px('label', H), Math.round(size * 0.4)), 700, H);
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = on ? T.ink : T.dim; ctx.fillText(String(o.text), x, y + size * 0.02);
    }
    ctx.restore(); return { x: x - r, y: y - r, w: size, h: size };
  }
  // MOTIF big number/keyword that drops onto its baseline and holds
  function bigNum(ctx, text, x, y, o) {
    o = o || {}; const [, H] = dims(ctx), t = cl(o.t == null ? 1 : o.t), e = ease(t);
    let sz = typeof o.size === 'number' && o.size > 1 ? o.size : Math.round(H * (o.size || 0.16));
    ctx.save(); ctx.font = font(sz, 700, H);
    while (o.maxW && ctx.measureText(String(text)).width > o.maxW && sz > px('label', H)) { sz -= 4; ctx.font = font(sz, 700, H); }
    const w = ctx.measureText(String(text)).width, al = o.align || 'left', bx = al === 'center' ? x - w / 2 : al === 'right' ? x - w : x;
    ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha) * e;
    ctx.textAlign = al; ctx.textBaseline = 'alphabetic'; ctx.fillStyle = o.color || T.accent; ctx.fillText(String(text), x, y - (1 - e) * sz * 0.18);
    ctx.restore();
    rule(ctx, bx, y + sz * 0.16, w, { t: cl((t - 0.3) / 0.7), alpha: cl(o.alpha == null ? 1 : o.alpha) });
    return { x: bx, y: y - sz * 0.85, w, h: sz * 1.05 };
  }
  return { ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, clamp: cl, title, panel, label, arrow, trace, rule, card, node, ruler, vtext, stepMark, bigNum };
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // film grain: n tiny dots of colour c at alpha a, seeded (static per seed)
  function grain(ctx, W, H, seed, o) { o = o || {}; const r = rng(seed || 1);
    const n = o.n || Math.round(W * H / 900); ctx.save(); ctx.fillStyle = o.color || T.ink;
    ctx.globalAlpha *= (o.alpha == null ? 0.05 : o.alpha);
    for (let i = 0; i < n; i++) { const s = r() < 0.8 ? 1 : 2; ctx.fillRect(r() * W, r() * H, s, s); }
    ctx.restore(); }
  // gold line with a soft gold gradient along its bounding box; pts [[x,y]..], o {t, width}
  function goldStroke(ctx, pts, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (!pts || pts.length < 2 || t <= 0) return; let x0 = 1e9, x1 = -1e9;
    pts.forEach((p) => { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); });
    const g = ctx.createLinearGradient(x0, 0, x1 + 1, 0);
    g.addColorStop(0, '#a8812f'); g.addColorStop(0.5, '#f1d48a'); g.addColorStop(1, '#b8903c');
    let total = 0; for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    ctx.save(); ctx.strokeStyle = g; ctx.lineWidth = o.width || 3; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.setLineDash([total * t, total + 1]); ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]); ctx.stroke(); ctx.restore(); }
  // meander (hui-wen) border band from x0 to x1 at y, cell size s; o {color, alpha, t}
  function fretBorder(ctx, x0, x1, y, s, o) { o = o || {}; const t = o.t == null ? 1 : o.t;
    ctx.save(); ctx.strokeStyle = o.color || T.accent; ctx.globalAlpha *= (o.alpha == null ? 0.7 : o.alpha);
    ctx.lineWidth = Math.max(1, s * 0.12); const n = Math.floor((x1 - x0) * Math.max(0, Math.min(1, t)) / s);
    ctx.beginPath(); ctx.moveTo(x0, y - s * 0.6); ctx.lineTo(x0 + n * s, y - s * 0.6); ctx.moveTo(x0, y + s * 0.6); ctx.lineTo(x0 + n * s, y + s * 0.6);
    for (let i = 0; i < n; i++) { const x = x0 + i * s; ctx.moveTo(x + s * 0.15, y + s * 0.4); ctx.lineTo(x + s * 0.15, y - s * 0.35);
      ctx.lineTo(x + s * 0.8, y - s * 0.35); ctx.lineTo(x + s * 0.8, y + s * 0.2); ctx.lineTo(x + s * 0.4, y + s * 0.2); ctx.lineTo(x + s * 0.4, y - s * 0.1); }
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
  // radial vignette darkening the corners by strength (0..1)
  function vignette(ctx, W, H, strength, color) { ctx.save();
    const g = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.35, W / 2, H / 2, Math.max(W, H) * 0.75);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, color || 'rgba(0,0,0,' + (strength == null ? 0.45 : strength) + ')');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }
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
  return { rng, grain: __memoBg(grain), goldStroke, fretBorder, seal, vignette: __memoBg(vignette) };
}

function makeKit(T) {
  // preset-extras: lacquer-gold (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
