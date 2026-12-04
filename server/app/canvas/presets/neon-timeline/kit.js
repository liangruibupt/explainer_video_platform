function __modelKit(T) {
  const S = T.style || {}, df = (d, o) => Object.assign({}, d, o || {});
  const M = df({ease: 'easeOutExpo', beat_lead_frames: 3, slam_frames: 10}, S.motion), TR = df({in_frames: 8, out_frames: 8}, S.transition);
  const U = df({radius: .014, line: .0028, head: .02, pad: .6, line_h: 1.32, fill: '#120f22'}, S.ui), SF = df({caption_bottom: .16, margin_x: .06, margin_top: .07}, S.safe);
  const TY = df({title: .07, subtitle: .048, label: .034, small: .027}, S.type), FF = T.font || 'sans-serif';
  const INK = T.ink || '#fff', DIM = T.dim || '#888', AC = T.accent || '#f0a', A2 = T.accent2 || '#0ef', BG = T.bg || '#000';
  const cl = v => Math.max(0, Math.min(1, +v || 0)), num = v => typeof v === 'number' && isFinite(v);
  const EZ = {linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeOutExpo: t => 1 - Math.pow(2, -10 * t), easeInOutCubic: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(2 - 2 * t, 3) / 2, easeOutQuad: t => 1 - (1 - t) * (1 - t)};
  const CJ = '\\u2e80-\\u9fff\\uf900-\\ufaff\\uff00-\\uffef\\u3000-\\u303f';
  const TOK = new RegExp('[' + CJ + ']|[^\\s' + CJ + ']+|\\s+', 'g');
  const A = (ctx, a) => { ctx.globalAlpha *= a == null ? 1 : cl(a); };
  // clamped easing, ease(0)=0, ease(1)=1
  function ease(t, kind) { t = cl(t); return t <= 0 ? 0 : t >= 1 ? 1 : cl((EZ[kind || M.ease] || EZ.easeOutExpo)(t)); }
  // eased progress from frame at over dur frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 1)); }
  // frame of a beat word in the current scene
  function beat(word) { const b = (T.sceneBeats || []).find(b => b && b.word === word && num(b.frame)); return b ? b.frame : null; }
  // beat frame minus lead, or fallback
  function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - M.beat_lead_frames); }
  // scene entrance alpha
  function enter(f) { return ease(f / Math.max(1, TR.in_frames), 'easeOutCubic'); }
  // scene exit alpha, 0 at the last frame
  function exit(f, n) { return cl((n - 1 - f) / Math.max(1, TR.out_frames)); }
  // slam-in parameters: scale 1.4->1, quick alpha, decaying flash
  function slam(f, at, dur) { const t = reveal(f, at, dur || M.slam_frames); return {t, scale: 1 + .4 * (1 - t), alpha: f >= at ? cl((f - at + 1) / 3) : 0, flash: f >= at ? cl(1 - (f - at) / 14) : 0}; }
  // seeded PRNG (mulberry32)
  function rand(seed) { let a = (seed | 0) ^ 0x9e3779b9; return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  const px = (kind, H) => num(kind) ? kind : H * (TY[kind] || TY.label);
  // css font string from kind or px
  function font(kind, weight, H) { return (weight || 400) + ' ' + Math.round(px(kind, H || 1080)) + 'px ' + FF; }
  const fnt = (ctx, k, w) => font(k, w, ctx.canvas.height), lw = ctx => Math.max(2, ctx.canvas.height * U.line);
  // usable box above the caption zone
  function safe(ctx) { const W = ctx.canvas.width, H = ctx.canvas.height, x0 = W * SF.margin_x, y0 = H * SF.margin_top, y1 = H * (1 - SF.caption_bottom) - H * .02; return {x0, y0, x1: W - x0, y1, w: W - 2 * x0, h: y1 - y0}; }
  // wrap with current font: CJK per char, latin per word, long words per char
  function wrap(ctx, text, maxW) {
    const out = [], m = s => ctx.measureText(s).width;
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      for (const tk of (par.match(TOK) || [])) {
        if (/^\s+$/.test(tk)) { if (line && m(line + tk) <= maxW) line += tk; continue; }
        if (m(line + tk) <= maxW) { line += tk; continue; }
        if (line.trim()) out.push(line.replace(/\s+$/, ''));
        line = '';
        if (m(tk) <= maxW) { line = tk; continue; }
        for (const ch of tk) { if (line && m(line + ch) > maxW) { out.push(line); line = ch; } else line += ch; }
      }
      out.push(line.replace(/\s+$/, ''));
    });
    return out;
  }
  // rounded rect path
  function rr(ctx, x, y, w, h, r) { r = Math.max(0, Math.min(r, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
  // single line of text, returns its box
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, s = String(text == null ? '' : text); let size = px(o.size || 'label', H);
    ctx.save(); A(ctx, o.alpha); ctx.font = fnt(ctx, size, o.weight); let w = ctx.measureText(s).width;
    if (o.maxW && w > o.maxW) { size = Math.max(H * .03, size * o.maxW / w); ctx.font = fnt(ctx, size, o.weight); w = ctx.measureText(s).width; }
    const al = o.align || 'left', bl = o.baseline || 'alphabetic';
    ctx.textAlign = al; ctx.textBaseline = bl; ctx.fillStyle = o.color || INK; ctx.fillText(s, x, y); ctx.restore();
    const bx = al === 'center' ? x - w / 2 : (al === 'right' || al === 'end') ? x - w : x;
    const by = bl === 'top' ? y : bl === 'middle' ? y - size / 2 : bl === 'bottom' ? y - size : y - size * .85;
    return {x: bx, y: by, w, h: size};
  }
  // text in a rounded panel sized from measureText, wrapped to maxW
  function panel(ctx, text, x, y, o) {
    o = o || {}; const W = ctx.canvas.width, H = ctx.canvas.height, size = px(o.size || 'label', H);
    const pad = o.pad != null ? o.pad : size * U.pad, maxW = Math.max(o.maxW || W * .8, 2 * pad + size), lh = size * U.line_h;
    const src = Array.isArray(text) ? text.join('\n') : String(text == null ? '' : text);
    ctx.save(); A(ctx, o.alpha); ctx.font = fnt(ctx, size, o.weight);
    const lines = wrap(ctx, src, maxW - 2 * pad), tw = Math.max(0, ...lines.map(l => ctx.measureText(l).width));
    const w = Math.min(maxW, tw + 2 * pad), h = 2 * pad + (lines.length - 1) * lh + size;
    const c = o.anchor === 'center', bx = c ? x - w / 2 : x, by = c ? y - h / 2 : y;
    rr(ctx, bx, by, w, h, o.radius != null ? o.radius : H * U.radius); ctx.fillStyle = o.fill || U.fill; ctx.fill();
    if (o.stroke !== false) { ctx.strokeStyle = o.stroke || DIM; ctx.lineWidth = lw(ctx); ctx.stroke(); }
    const al = o.align || 'left', tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
    ctx.fillStyle = o.color || INK; ctx.textAlign = al; ctx.textBaseline = 'middle';
    lines.forEach((l, i) => ctx.fillText(l, tx, by + pad + size / 2 + i * lh));
    ctx.restore(); return {x: bx, y: by, w, h};
  }
  // scene heading at the top-left safe margin with magenta underline
  function title(ctx, text, o) {
    o = o || {}; text = String(text == null ? '' : text); const s = safe(ctx), H = ctx.canvas.height, e = o.f != null ? enter(o.f) : 1;
    ctx.save(); A(ctx, e * (o.alpha == null ? 1 : o.alpha)); ctx.translate(0, 24 * (1 - e));
    const al = o.align === 'center' ? 'center' : 'left', x = al === 'center' ? (s.x0 + s.x1) / 2 : s.x0;
    let size = px('title', H); ctx.font = fnt(ctx, size, 700); let w = ctx.measureText(text).width;
    if (w > s.w) { size *= s.w / w; ctx.font = fnt(ctx, size, 700); w = ctx.measureText(text).width; }
    ctx.textAlign = al; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || INK; ctx.fillText(text, x, s.y0);
    const bw = size * 1.2 * e; ctx.fillStyle = AC; ctx.fillRect(al === 'center' ? x - bw / 2 : x, s.y0 + size * 1.15, bw, Math.max(3, H * .004));
    let h = size * 1.15 + H * .01;
    if (o.sub) { const ss = px('subtitle', H); ctx.font = fnt(ctx, ss, 400); ctx.fillStyle = DIM; ctx.fillText(String(o.sub), x, s.y0 + h + ss * .4); w = Math.max(w, ctx.measureText(String(o.sub)).width); h += ss * 1.5; }
    ctx.restore(); return {x: al === 'center' ? x - w / 2 : x, y: s.y0, w, h};
  }
  // straight arrow drawn up to opts.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const H = ctx.canvas.height, w = o.width || lw(ctx), hd = o.head || H * U.head, a = Math.atan2(y2 - y1, x2 - x1);
    const L = Math.hypot(x2 - x1, y2 - y1) * t, ex = x1 + Math.cos(a) * L, ey = y1 + Math.sin(a) * L, sl = Math.max(0, L - hd * .6);
    ctx.save(); A(ctx, o.alpha); ctx.strokeStyle = ctx.fillStyle = o.color || A2; ctx.lineWidth = w; ctx.lineCap = 'round';
    if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [w * 3, w * 3]);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x1 + Math.cos(a) * sl, y1 + Math.sin(a) * sl); ctx.stroke();
    ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(ex, ey);
    ctx.lineTo(ex - hd * Math.cos(a - .45), ey - hd * Math.sin(a - .45)); ctx.lineTo(ex - hd * Math.cos(a + .45), ey - hd * Math.sin(a + .45));
    ctx.closePath(); ctx.fill(); ctx.restore();
  }
  // polyline line-art drawn up to opts.t
  function trace(ctx, pts, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0 || !Array.isArray(pts) || pts.length < 2) return;
    const P = o.close ? pts.concat([pts[0]]) : pts, d = i => Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]); let L = 0;
    for (let i = 1; i < P.length; i++) L += d(i);
    let left = L * t; ctx.save(); A(ctx, o.alpha); ctx.strokeStyle = o.color || A2; ctx.lineWidth = o.width || lw(ctx);
    ctx.lineJoin = ctx.lineCap = 'round'; if (o.dash) ctx.setLineDash(o.dash); ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]);
    for (let i = 1; i < P.length; i++) {
      const s = d(i);
      if (s >= left) { const r = s ? left / s : 0; ctx.lineTo(P[i - 1][0] + (P[i][0] - P[i - 1][0]) * r, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * r); break; }
      ctx.lineTo(P[i][0], P[i][1]); left -= s;
    }
    ctx.stroke(); ctx.restore();
  }
  // thin rounded card whose border traces in with opts.t
  function card(ctx, x, y, w, h, o) {
    if (!num(h)) { o = h; h = w; } o = o || {}; const t = cl(o.t == null ? 1 : o.t), H = ctx.canvas.height;
    ctx.save(); A(ctx, o.alpha); rr(ctx, x, y, w, h, o.radius != null ? o.radius : H * U.radius);
    ctx.save(); A(ctx, t); ctx.fillStyle = o.fill || U.fill; ctx.fill(); ctx.restore();
    const L = 2 * (w + h); if (t < 1) ctx.setLineDash([L * t, L]);
    ctx.strokeStyle = o.color || (o.active ? AC : DIM); ctx.lineWidth = lw(ctx) * (o.active ? 1.5 : 1);
    if (t > 0) ctx.stroke(); ctx.restore(); return {x, y, w, h};
  }
  // cyan pill tag sized from its text
  function chip(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, s = String(text == null ? '' : text); let size = px(o.size || 'label', H);
    ctx.save(); A(ctx, (o.alpha == null ? 1 : o.alpha) * (o.t == null ? 1 : cl(o.t))); ctx.font = fnt(ctx, size, 500);
    let tw = ctx.measureText(s).width, pad = size * .7;
    if (o.maxW && tw + 2 * pad > o.maxW) { size = Math.max(H * .03, size * (o.maxW - 2 * pad) / Math.max(1, tw)); ctx.font = fnt(ctx, size, 500); tw = ctx.measureText(s).width; pad = size * .7; }
    const w = tw + 2 * pad, h = size * 1.7, c = o.anchor === 'center', bx = c ? x - w / 2 : x, by = c ? y - h / 2 : y, col = o.color || A2;
    rr(ctx, bx, by, w, h, h / 2); ctx.fillStyle = o.fill || U.fill; ctx.fill(); ctx.strokeStyle = col; ctx.lineWidth = lw(ctx); ctx.stroke();
    ctx.fillStyle = col; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(s, bx + w / 2, by + h / 2 + size * .04);
    ctx.restore(); return {x: bx, y: by, w, h};
  }
  // circle node; active = glowing magenta
  function node(ctx, x, y, r, o) {
    o = o || {}; const t = o.t == null ? 1 : ease(o.t); r = num(r) ? r : 10; if (t <= 0) return;
    ctx.save(); A(ctx, o.alpha); ctx.beginPath(); ctx.arc(x, y, r * t, 0, Math.PI * 2);
    if (o.active) { ctx.shadowColor = AC; ctx.shadowBlur = r * 2; ctx.fillStyle = o.color || AC; ctx.fill(); ctx.shadowBlur = 0; ctx.beginPath(); ctx.arc(x, y, r * t * .4, 0, Math.PI * 2); ctx.fillStyle = INK; ctx.fill(); }
    else { ctx.fillStyle = BG; ctx.fill(); ctx.strokeStyle = o.color || A2; ctx.lineWidth = lw(ctx); ctx.stroke(); }
    ctx.restore();
  }
  // numbered step circle: idle grey, active magenta, done cyan
  function stepMarker(ctx, x, y, size, o) {
    o = o || {}; const t = o.t == null ? 1 : ease(o.t); size = num(size) ? size : 60; if (t <= 0) return;
    const st = o.state || 'idle', c = st === 'active' ? AC : st === 'done' ? A2 : DIM, r = size / 2 * (1 + .4 * (1 - t));
    ctx.save(); A(ctx, o.alpha); ctx.globalAlpha *= cl(t * 2); ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = U.fill; ctx.fill(); if (st === 'active') { ctx.shadowColor = AC; ctx.shadowBlur = size * .4; }
    ctx.strokeStyle = c; ctx.lineWidth = lw(ctx) * (st === 'active' ? 1.8 : 1.2); ctx.stroke(); ctx.shadowBlur = 0;
    ctx.font = fnt(ctx, Math.max(ctx.canvas.height * .03, r * .95), 700); ctx.fillStyle = st === 'idle' ? DIM : INK;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(String(o.n == null ? '' : o.n), x, y + r * .04);
    ctx.restore();
  }
  // single-line bracket around one side of a box, with optional label
  function bracket(ctx, x, y, w, h, o) {
    if (!num(h)) { o = h; h = w; } o = o || {}; const side = o.side || 'bottom';
    const P = {bottom: [[x, y], [x, y + h], [x + w, y + h], [x + w, y]], top: [[x, y + h], [x, y], [x + w, y], [x + w, y + h]], left: [[x + w, y], [x, y], [x, y + h], [x + w, y + h]], right: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]}[side] || [];
    trace(ctx, P, {t: o.t, color: o.color, alpha: o.alpha});
    if (!o.text) return null; const g = ctx.canvas.height * .015, la = (o.alpha == null ? 1 : o.alpha) * cl(((o.t == null ? 1 : o.t) - .5) * 2), c = o.color || A2;
    const L = (lx, ly, al, bl) => label(ctx, o.text, lx, ly, {align: al, baseline: bl, color: c, alpha: la});
    if (side === 'top') return L(x + w / 2, y - g, 'center', 'bottom');
    if (side === 'left') return L(x - g, y + h / 2, 'right', 'middle');
    if (side === 'right') return L(x + w + g, y + h / 2, 'left', 'middle');
    return L(x + w / 2, y + h + g, 'center', 'top');
  }
  // big neon number/year slamming in (scale 1.4->1) with glow and white core
  function bigNumber(ctx, text, x, y, size, o) {
    o = o || {}; size = num(size) ? size : ctx.canvas.height * .2; const s0 = String(text == null ? '' : text);
    const t = o.t == null ? 1 : cl(o.t), sc = 1 + .4 * (1 - ease(t)), fl = cl(o.flash), c = o.color || AC, al = o.align || 'center';
    ctx.save(); A(ctx, (o.alpha == null ? 1 : o.alpha) * cl(t * 4)); ctx.translate(x, y); ctx.scale(sc, sc);
    ctx.font = fnt(ctx, size, 800); ctx.textAlign = al; ctx.textBaseline = 'middle'; const w = ctx.measureText(s0).width;
    ctx.shadowColor = c; ctx.shadowBlur = size * (.18 + .4 * fl); ctx.fillStyle = c; ctx.fillText(s0, 0, 0); ctx.fillText(s0, 0, 0);
    ctx.shadowBlur = 0; ctx.strokeStyle = INK; ctx.globalAlpha *= .55 + .45 * fl; ctx.lineWidth = Math.max(1.5, size * .018); ctx.strokeText(s0, 0, 0);
    ctx.restore(); return {x: al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, y: y - size / 2, w, h: size};
  }
  // horizontal meter bar filled to opts.value
  function meter(ctx, x, y, w, h, o) {
    if (!num(h)) { o = h; h = Math.max(8, w * .05); } o = o || {}; const v = cl(o.value == null ? 1 : o.value);
    ctx.save(); A(ctx, o.alpha); rr(ctx, x, y, w, h, h / 2); ctx.fillStyle = U.fill; ctx.fill(); ctx.strokeStyle = DIM; ctx.lineWidth = lw(ctx) * .7; ctx.stroke();
    if (v > 0) { rr(ctx, x, y, Math.max(h, w * v), h, h / 2); ctx.fillStyle = o.color || AC; ctx.fill(); }
    ctx.restore();
  }
  return {title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, slam, rand, wrap, font, safe, trace, card, chip, node, stepMarker, bracket, bigNumber, meter};
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // neon text: coloured glow + bright core; o {color, size(px), weight, align, alpha, glow}
  function neonText(ctx, text, x, y, o) { o = o || {}; const H = ctx.canvas.height, c = o.color || T.accent;
    ctx.save(); ctx.font = (o.weight || 800) + ' ' + Math.round(o.size || H * 0.12) + 'px ' + T.font; ctx.textAlign = o.align || 'left';
    ctx.textBaseline = 'middle'; ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha); ctx.shadowColor = c;
    ctx.shadowBlur = (o.glow || 1) * H * 0.03; ctx.fillStyle = c; ctx.fillText(text, x, y); ctx.shadowBlur = (o.glow || 1) * H * 0.012;
    ctx.fillText(text, x, y); ctx.shadowBlur = 0; ctx.globalAlpha *= 0.85; ctx.fillStyle = '#fff4fb'; ctx.fillText(text, x, y);
    ctx.restore(); }
  // horizontal scanlines every gap px at alpha a
  function scanlines(ctx, W, H, gap, a) { ctx.save(); ctx.fillStyle = '#ffffff'; ctx.globalAlpha = a == null ? 0.035 : a;
    for (let y = 0; y < H; y += (gap || 4)) ctx.fillRect(0, y, W, 1); ctx.restore(); }
  // timeline axis from x0 to x1 at y with n nodes, node `active` glowing; o {t, labels}
  function timelineAxis(ctx, x0, x1, y, n, active, o) { o = o || {}; const H = ctx.canvas.height, t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    ctx.save(); ctx.strokeStyle = T.dim; ctx.globalAlpha *= 0.6; ctx.lineWidth = Math.max(1, H * 0.002);
    ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x0 + (x1 - x0) * t, y); ctx.stroke(); ctx.globalAlpha /= 0.6;
    for (let i = 0; i < n; i++) { const x = x0 + (x1 - x0) * (n > 1 ? i / (n - 1) : 0.5); if (x > x0 + (x1 - x0) * t + 1) break;
      const on = i === active; ctx.fillStyle = on ? T.accent : T.dim; if (on) { ctx.shadowColor = T.accent; ctx.shadowBlur = H * 0.02; }
      ctx.beginPath(); ctx.arc(x, y, H * (on ? 0.011 : 0.006), 0, 6.29); ctx.fill(); ctx.shadowBlur = 0;
      if (o.labels && o.labels[i]) { ctx.font = '500 ' + Math.round(H * 0.026) + 'px ' + T.font; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
        ctx.fillStyle = on ? T.ink : T.dim; ctx.fillText(o.labels[i], x, y + H * 0.02); } }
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
  return { rng, neonText, scanlines: __memoBg(scanlines), timelineAxis };
}

function makeKit(T) {
  // preset-extras: neon-timeline (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
