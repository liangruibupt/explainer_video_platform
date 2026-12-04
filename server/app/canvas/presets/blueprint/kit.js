function __modelKit(T) {
  const S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {};
  const IN = TR.in_frames || 12, OUT = TR.out_frames || 10, LEAD = MO.beat_lead_frames == null ? 4 : MO.beat_lead_frames;
  const R = '\u2E80-\u9FFF\uAC00-\uD7AF\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFFEF\u3000-\u303F';
  const TOK = new RegExp('[' + R + ']|[^\\s' + R + ']+|\\s+', 'g');
  const cl = v => (v < 0 ? 0 : v > 1 ? 1 : v || 0);
  const HH = ctx => ctx.canvas.height;
  const lw = (H, k) => H * 0.0034 * (k || 1);
  // easing curves, clamped
  function ease(t, k) {
    t = cl(t); k = k || MO.ease || 'easeInOutCubic';
    if (k === 'linear') return t;
    if (k === 'easeOutCubic') return 1 - Math.pow(1 - t, 3);
    if (k === 'easeInCubic') return t * t * t;
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }
  // eased progress from frame at over dur frames
  const reveal = (f, at, dur) => ease((f - at) / Math.max(1, dur || 1));
  // frame of a beat word in the current scene
  function beat(w) {
    const b = (T.sceneBeats || []).find(x => x && x.word === w && x.frame != null && isFinite(x.frame));
    return b ? b.frame : null;
  }
  // beat frame minus lead, or fallback
  const beatAt = (w, fb) => { const b = beat(w); return b == null ? fb : Math.max(0, b - LEAD); };
  // scene entrance / exit alpha
  const enter = f => ease(f / IN);
  const exit = (f, n) => cl((n - 1 - f) / Math.max(1, OUT - 1));
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let a = (Math.floor((seed || 0) * 9973) + 1) >>> 0;
    return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // type size in px from kind or number
  const px = (kind, H) => (typeof kind === 'number' ? kind : H * (TY[kind] || TY.label || 0.032));
  // css font string
  const font = (kind, weight, H) => (weight || 500) + ' ' + Math.round(px(kind, H || T.H || 1080)) + 'px ' + T.font;
  // usable box above the caption zone
  function safe(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, mx = W * (SF.margin_x ?? 0.06), y0 = H * (SF.margin_top ?? 0.07), y1 = H * (1 - (SF.caption_bottom ?? 0.16)) - H * 0.02;
    return { x0: mx, y0, x1: W - mx, y1, w: W - 2 * mx, h: y1 - y0 };
  }
  // wrap with current font: CJK per char, latin per word, \n breaks
  function wrap(ctx, text, maxW) {
    const out = [], m = s => ctx.measureText(s).width;
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      const push = () => { out.push(line.replace(/\s+$/, '')); line = ''; };
      (par.match(TOK) || []).forEach(tk => {
        const sp = /^\s+$/.test(tk);
        if (sp && line === '') return;
        if (m(line + tk) <= maxW) line += tk;
        else if (sp) push();
        else if (m(tk) <= maxW) { if (line) push(); line = tk; }
        else for (const ch of tk) { if (line && m(line + ch) > maxW) push(); line += ch; }
      });
      push();
    });
    return out;
  }
  // save + multiply alpha + round joins
  function begin(ctx, a) { ctx.save(); ctx.globalAlpha *= cl(a == null ? 1 : a); ctx.lineCap = 'round'; ctx.lineJoin = 'round'; }
  // stroke polyline up to fraction t of its length (caller styles)
  function poly(ctx, pts, t) {
    const d = []; let L = 0;
    for (let i = 1; i < pts.length; i++) { const l = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); d.push(l); L += l; }
    let r = cl(t) * L, e = pts[0], ang = 0;
    if (r <= 0) return { x: e[0], y: e[1], ang };
    ctx.beginPath(); ctx.moveTo(e[0], e[1]);
    for (let i = 1; i < pts.length && r > 0; i++) {
      const a = pts[i - 1], b = pts[i], k = Math.min(1, r / (d[i - 1] || 1));
      const x = a[0] + (b[0] - a[0]) * k, y = a[1] + (b[1] - a[1]) * k;
      ctx.lineTo(x, y); ang = Math.atan2(b[1] - a[1], b[0] - a[0]); e = [x, y]; r -= d[i - 1];
    }
    ctx.stroke(); return { x: e[0], y: e[1], ang };
  }
  const rectPts = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]];
  function rr(ctx, x, y, w, h, r) { ctx.beginPath(); if (ctx.roundRect && r > 0) ctx.roundRect(x, y, w, h, r); else ctx.rect(x, y, w, h); }
  // public polyline draw-on
  function trace(ctx, pts, o) {
    o = o || {}; const H = HH(ctx); begin(ctx, o.alpha);
    ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = o.width || lw(H);
    if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [ctx.lineWidth * 3, ctx.lineWidth * 2.5]);
    const e = poly(ctx, pts, o.t ?? 1); ctx.restore(); return e;
  }
  // scene heading at top-left safe margin
  function title(ctx, text, o) {
    o = o || {}; const s = safe(ctx), H = HH(ctx), a = o.f == null ? 1 : enter(o.f);
    begin(ctx, (o.alpha ?? 1) * a); text = String(text);
    let sz = px('title', H); ctx.font = font(sz, 700, H);
    const w0 = ctx.measureText(text).width;
    if (w0 > s.w) { sz = Math.max(H * 0.05, sz * s.w / w0); ctx.font = font(sz, 700, H); }
    const tw = Math.min(s.w, ctx.measureText(text).width), cen = o.align === 'center';
    const x = cen ? (s.x0 + s.x1) / 2 - tw / 2 : s.x0, y = s.y0 + (1 - a) * H * 0.02;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.ink;
    ctx.fillText(text, x, y, s.w);
    let h = sz * 1.15, bw = tw;
    ctx.strokeStyle = T.accent; ctx.lineWidth = lw(H, 1.1);
    const ul = Math.max(tw * 0.3, H * 0.08), ux = cen ? x + tw / 2 - ul / 2 : x;
    poly(ctx, [[ux, y + h + H * 0.006], [ux + ul, y + h + H * 0.006]], a);
    h += H * 0.02;
    if (o.sub) {
      const ss = px('subtitle', H); ctx.font = font(ss, 400, H); ctx.fillStyle = T.dim;
      const ls = wrap(ctx, o.sub, s.w);
      ls.forEach((l, i) => { const lwid = ctx.measureText(l).width; bw = Math.max(bw, lwid); ctx.fillText(l, cen ? (s.x0 + s.x1) / 2 - lwid / 2 : x, y + h + H * 0.012 + i * ss * 1.25); });
      h += H * 0.012 + ls.length * ss * 1.25;
    }
    ctx.restore(); return { x: cen ? (s.x0 + s.x1) / 2 - bw / 2 : x, y: s.y0, w: bw, h };
  }
  // wireframe text panel sized from measureText, wraps to maxW
  function panel(ctx, text, x, y, o) {
    o = o || {}; const H = HH(ctx), s = safe(ctx), sz = px(o.size || 'label', H), pad = o.pad ?? sz * 0.6, t = o.t ?? 1;
    const maxW = Math.max(sz * 2 + 2 * pad, o.maxW || s.w);
    begin(ctx, o.alpha); ctx.font = font(sz, o.weight || 500, H);
    const lines = [].concat(text).flatMap(l => wrap(ctx, l, maxW - 2 * pad));
    const tw = Math.max(1, ...lines.map(l => ctx.measureText(l).width)), w = Math.min(maxW, tw + 2 * pad);
    const lh = sz * 1.35, h = 2 * pad + (lines.length - 1) * lh + sz, rad = o.radius ?? 0;
    if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
    if (o.fill !== null && o.fill !== 'none' && t > 0) { ctx.fillStyle = o.fill || T.bg; rr(ctx, x, y, w, h, rad); ctx.fill(); }
    if (o.stroke !== 'none' && o.stroke !== null) {
      ctx.strokeStyle = o.stroke || T.ink; ctx.lineWidth = o.width || lw(H);
      if (t >= 1 && rad > 0) { rr(ctx, x, y, w, h, rad); ctx.stroke(); } else poly(ctx, rectPts(x, y, w, h), t);
    }
    ctx.globalAlpha *= cl((t - 0.3) / 0.5);
    const al = o.align || 'left'; ctx.textAlign = al; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
    const tx = al === 'center' ? x + w / 2 : al === 'right' ? x + w - pad : x + pad;
    lines.forEach((l, i) => ctx.fillText(l, tx, y + pad + i * lh + sz / 2));
    ctx.restore(); return { x, y, w, h };
  }
  // single text without panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = HH(ctx), wt = o.weight || 500; let sz = px(o.size || 'label', H);
    begin(ctx, o.alpha); text = String(text); ctx.font = font(sz, wt, H);
    let w = ctx.measureText(text).width;
    if (o.maxW && w > o.maxW) { sz = Math.max(H * 0.03, sz * o.maxW / w); ctx.font = font(sz, wt, H); w = ctx.measureText(text).width; }
    const al = o.align || 'left', bl = o.baseline || 'middle';
    ctx.textAlign = al; ctx.textBaseline = bl; ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, y);
    ctx.restore();
    return { x: al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, y: bl === 'middle' ? y - sz / 2 : bl === 'top' ? y : y - sz, w, h: sz };
  }
  // straight open-head arrow drawn to t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1; if (t <= 0) return;
    begin(ctx, o.alpha); const wd = o.width || lw(H); ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = wd;
    if (o.dash) { ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [wd * 3, wd * 2.5]); ctx.lineDashOffset = o.offset || 0; }
    const e = poly(ctx, [[x1, y1], [x2, y2]], t); ctx.setLineDash([]);
    const hd = o.head ?? H * 0.018, a = Math.atan2(y2 - y1, x2 - x1);
    if (hd > 0) { ctx.beginPath(); ctx.moveTo(e.x - hd * Math.cos(a - 0.45), e.y - hd * Math.sin(a - 0.45)); ctx.lineTo(e.x, e.y); ctx.lineTo(e.x - hd * Math.cos(a + 0.45), e.y - hd * Math.sin(a + 0.45)); ctx.stroke(); }
    ctx.restore();
  }
  // MOTIF: wireframe rectangle drawn stroke by stroke, corner construction ticks
  function frameBox(ctx, x, y, w, h, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1; begin(ctx, o.alpha);
    const wd = o.width || lw(H, o.dash ? 0.5 : 1); ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = wd;
    if (o.dash) ctx.setLineDash([wd * 4, wd * 3]);
    poly(ctx, rectPts(x, y, w, h), t); ctx.setLineDash([]);
    if (o.ticks !== false && !o.dash && t > 0.5) {
      const k = H * 0.016; ctx.globalAlpha *= cl(t * 2 - 1); ctx.strokeStyle = T.dim; ctx.lineWidth = lw(H, 0.4); ctx.beginPath();
      [[x, y, -1, -1], [x + w, y, 1, -1], [x + w, y + h, 1, 1], [x, y + h, -1, 1]].forEach(([cx, cy, sx, sy]) => { ctx.moveTo(cx, cy); ctx.lineTo(cx + sx * k, cy); ctx.moveTo(cx, cy); ctx.lineTo(cx, cy + sy * k); });
      ctx.stroke();
    }
    ctx.restore(); return { x, y, w, h };
  }
  // MOTIF: circular node with crosshair or inner text
  function node(ctx, x, y, r, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1; begin(ctx, o.alpha);
    const c = o.color || T.ink; ctx.strokeStyle = c; ctx.lineWidth = o.width || lw(H, 0.8);
    if (t > 0) { ctx.beginPath(); ctx.arc(x, y, r, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * cl(t)); ctx.stroke(); }
    ctx.globalAlpha *= cl(t * 2 - 1);
    if (o.text != null) { ctx.font = font(o.size || 'label', 700, H); ctx.fillStyle = c; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(String(o.text), x, y, r * 1.7); }
    else { ctx.strokeStyle = T.dim; ctx.lineWidth = lw(H, 0.35); ctx.beginPath(); ctx.moveTo(x - r * 1.4, y); ctx.lineTo(x + r * 1.4, y); ctx.moveTo(x, y - r * 1.4); ctx.lineTo(x, y + r * 1.4); ctx.stroke(); }
    ctx.restore(); return { x: x - r, y: y - r, w: 2 * r, h: 2 * r };
  }
  // MOTIF: numbered step marker, active = yellow + dashed ring
  function stepMark(ctx, x, y, size, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1, r = size / 2, c = o.active ? T.accent : (o.color || T.ink);
    node(ctx, x, y, r, { t, text: o.n ?? '', size: Math.max(H * 0.03, size * 0.46), color: c, width: lw(H, o.active ? 1.2 : 0.8), alpha: o.alpha });
    if (o.active) { begin(ctx, (o.alpha ?? 1) * cl(t * 2 - 1)); ctx.strokeStyle = T.accent; ctx.lineWidth = lw(H, 0.45); ctx.setLineDash([H * 0.008, H * 0.007]); ctx.beginPath(); ctx.arc(x, y, r + H * 0.014, 0, Math.PI * 2); ctx.stroke(); ctx.restore(); }
    return { x: x - r, y: y - r, w: size, h: size };
  }
  // MOTIF: yellow leader line anchor -> elbow -> shelf with label
  function leader(ctx, x1, y1, x2, y2, text, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1, c = o.color || T.accent, sz = px(o.size || 'label', H);
    begin(ctx, o.alpha); ctx.font = font(sz, 500, H); text = String(text);
    const tw = ctx.measureText(text).width, dir = x2 >= x1 ? 1 : -1, x3 = x2 + dir * (tw + H * 0.02);
    ctx.strokeStyle = c; ctx.lineWidth = lw(H, 0.6);
    if (t > 0) { ctx.beginPath(); ctx.arc(x1, y1, H * 0.006, 0, Math.PI * 2); ctx.stroke(); }
    poly(ctx, [[x1, y1], [x2, y2], [x3, y2]], t);
    ctx.globalAlpha *= cl(t * 2 - 1); ctx.fillStyle = o.textColor || c; ctx.textBaseline = 'bottom';
    ctx.textAlign = dir > 0 ? 'left' : 'right'; const tx = x2 + dir * H * 0.01; ctx.fillText(text, tx, y2 - H * 0.008);
    ctx.restore(); return { x: dir > 0 ? tx : tx - tw, y: y2 - H * 0.008 - sz, w: tw, h: sz };
  }
  // MOTIF: cyan moving dashed flow arrow (data/energy only)
  function flow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const wd = o.width || lw(HH(ctx));
    arrow(ctx, x1, y1, x2, y2, { t: o.t, alpha: o.alpha, head: o.head, color: o.color || T.accent2, width: wd, dash: [wd * 3, wd * 2.2], offset: -(o.phase || 0) * wd * 0.6 });
  }
  // MOTIF: big number callout with unit and ticked underline
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1, txt = String(o.text ?? ''), u = o.unit ? String(o.unit) : '';
    begin(ctx, o.alpha); ctx.font = font(size, 700, H); const nw = ctx.measureText(txt).width;
    const us = Math.max(H * 0.03, size * 0.36); ctx.font = font(us, 600, H); const uw = u ? ctx.measureText(u).width + size * 0.08 : 0;
    const w = nw + uw, x0 = o.align === 'center' ? x - w / 2 : x;
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.font = font(size, 700, H); ctx.fillStyle = o.color || T.accent; ctx.fillText(txt, x0, y + size * 0.86);
    if (u) { ctx.font = font(us, 600, H); ctx.fillStyle = T.dim; ctx.fillText(u, x0 + nw + size * 0.08, y + size * 0.86); }
    const ly = y + size * 1.05, k = H * 0.012; ctx.strokeStyle = o.color || T.accent; ctx.lineWidth = lw(H, 0.6);
    poly(ctx, [[x0, ly - k], [x0, ly + k], [x0, ly], [x0 + w, ly], [x0 + w, ly - k], [x0 + w, ly + k]], t);
    ctx.restore(); return { x: x0, y, w, h: size * 1.05 + k };
  }
  // wireframe bar: white frame, yellow value outline with line fill, ticks
  function meter(ctx, x, y, w, h, o) {
    o = o || {}; const H = HH(ctx), t = o.t ?? 1, v = cl(o.v ?? 0), i = h * 0.18, c = o.color || T.accent;
    frameBox(ctx, x, y, w, h, { t, alpha: o.alpha, ticks: false });
    begin(ctx, o.alpha); const vw = (w - 2 * i) * v;
    if (vw > 0) {
      ctx.strokeStyle = c; ctx.lineWidth = lw(H, 0.6); ctx.strokeRect(x + i, y + i, vw, h - 2 * i);
      ctx.beginPath(); ctx.rect(x + i, y + i, vw, h - 2 * i); ctx.clip(); ctx.lineWidth = lw(H, 0.35); ctx.beginPath();
      for (let q = x + i; q < x + i + vw; q += H * 0.012) { ctx.moveTo(q, y + i); ctx.lineTo(q, y + h - i); }
      ctx.stroke();
    }
    ctx.restore(); begin(ctx, (o.alpha ?? 1) * cl(t * 2 - 1)); ctx.strokeStyle = T.dim; ctx.lineWidth = lw(H, 0.35); ctx.beginPath();
    const nt = o.ticks ?? 10; for (let j = 0; j <= nt; j++) { const q = x + w * j / nt, L = j % 5 ? H * 0.008 : H * 0.016; ctx.moveTo(q, y + h + H * 0.006); ctx.lineTo(q, y + h + H * 0.006 + L); }
    ctx.stroke(); ctx.restore(); return { x, y, w, h };
  }
  // yellow emphasis underline with end ticks
  function underline(ctx, x, y, w, o) {
    o = o || {}; const H = HH(ctx), k = H * 0.008; begin(ctx, o.alpha);
    ctx.strokeStyle = o.color || T.accent; ctx.lineWidth = lw(H, 1.1);
    poly(ctx, [[x, y - k], [x, y], [x + w, y], [x + w, y - k]], o.t ?? 1); ctx.restore();
  }
  return { title, panel, label, arrow, trace, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe,
    frameBox, node, stepMark, leader, flow, bigNumber, meter, underline };
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // background grid: thin lines every step px, every major-th line stronger
  function bgGrid(ctx, W, H, step, o) { o = o || {}; const major = o.major || 5;
    ctx.save(); ctx.strokeStyle = o.color || T.dim; ctx.lineWidth = o.width || 1;
    const a = o.alpha == null ? 0.12 : o.alpha;
    for (let i = 0, x = (o.ox || 0); x <= W; i++, x += step) {
      ctx.globalAlpha = (i % major === 0 ? a * 2 : a); ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, H); ctx.stroke(); }
    for (let i = 0, y = (o.oy || 0); y <= H; i++, y += step) {
      ctx.globalAlpha = (i % major === 0 ? a * 2 : a); ctx.beginPath(); ctx.moveTo(0, y + 0.5); ctx.lineTo(W, y + 0.5); ctx.stroke(); }
    ctx.restore(); }
  // diagonal hatching clipped to the rect x,y,w,h; o {gap, color, alpha, angle}
  function hatch(ctx, x, y, w, h, o) { o = o || {}; const gap = o.gap || 8; ctx.save();
    ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip(); ctx.strokeStyle = o.color || T.ink;
    ctx.globalAlpha *= (o.alpha == null ? 0.5 : o.alpha); ctx.lineWidth = 1; ctx.beginPath();
    for (let d = -h; d < w; d += gap) { ctx.moveTo(x + d, y + h); ctx.lineTo(x + d + h, y); }
    ctx.stroke(); ctx.restore(); }
  // dimension line between two points with end ticks and centred text; o {t, color, off}
  function dimLine(ctx, x1, y1, x2, y2, text, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const H = ctx.canvas.height; const a = Math.atan2(y2 - y1, x2 - x1), tk = H * 0.012;
    const xe = x1 + (x2 - x1) * t, ye = y1 + (y2 - y1) * t; ctx.save(); ctx.strokeStyle = ctx.fillStyle = o.color || T.accent;
    ctx.lineWidth = Math.max(1, H * 0.0018); ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(xe, ye);
    const nx = -Math.sin(a) * tk, ny = Math.cos(a) * tk; ctx.moveTo(x1 - nx, y1 - ny); ctx.lineTo(x1 + nx, y1 + ny);
    if (t >= 1) { ctx.moveTo(x2 - nx, y2 - ny); ctx.lineTo(x2 + nx, y2 + ny); } ctx.stroke();
    if (t >= 1 && text) { ctx.font = '600 ' + Math.round(H * 0.028) + 'px ' + T.font; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
      ctx.translate((x1 + x2) / 2, (y1 + y2) / 2); ctx.rotate(Math.abs(a) > 1.6 ? a + Math.PI : a); ctx.fillText(text, 0, -tk * 0.6); }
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
  return { rng, bgGrid: __memoBg(bgGrid), hatch, dimLine };
}

function makeKit(T) {
  // preset-extras: blueprint (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
