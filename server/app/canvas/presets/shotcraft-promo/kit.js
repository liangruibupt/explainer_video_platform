function __modelKit(T) {
  const S = T.style || {}, TY = S.type || { title: .085, subtitle: .058, label: .04, small: .032 };
  const SF = S.safe || { caption_bottom: .16, margin_x: .06, margin_top: .07 };
  const TR = S.transition || { in_frames: 6, out_frames: 6 }, MO = S.motion || { ease: 'easeOutExpo', beat_lead_frames: 2 };
  const CD = S.card || { fill: '#111c2c', stroke: '#293b52', radius: 12 };
  const TOK = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]|\s+|[^\s\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]+/g;
  const cl = v => Math.max(0, Math.min(1, v || 0));
  const dim = ctx => [ctx.canvas.width, ctx.canvas.height];
  const px = (k, H) => typeof k === 'number' ? k : H * (TY[k] || TY.label);
  const minPx = H => H * 0.03;
  const al = o => o.alpha == null ? 1 : cl(o.alpha);
  // easing curves, clamped to 0..1
  function ease(t, kind) {
    t = cl(t);
    switch (kind || MO.ease) {
      case 'linear': return t;
      case 'easeOutQuad': return 1 - (1 - t) * (1 - t);
      case 'easeOutCubic': return 1 - Math.pow(1 - t, 3);
      case 'easeInOutCubic': return t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      default: return t >= 1 ? 1 : 1 - Math.pow(2, -10 * t);
    }
  }
  // eased progress from frame at over dur frames
  const reveal = (f, at, dur) => ease((f - at) / Math.max(1, dur || 12));
  // frame of a beat word in the current scene
  function beat(word) {
    const b = T.sceneBeats || [];
    for (const x of b) if (x && x.word === word && x.frame != null) return x.frame;
    for (const x of b) if (x && x.word && x.frame != null && (x.word.includes(word) || word.includes(x.word))) return x.frame;
    return null;
  }
  // beat frame minus lead, or fallback
  const beatAt = (w, fb) => { const b = beat(w); return b == null ? fb : Math.max(0, b - (MO.beat_lead_frames || 2)); };
  // scene entrance alpha
  const enter = f => ease(f / (TR.in_frames || 6), 'easeOutCubic');
  // scene exit alpha
  const exit = (f, n) => cl((n - 1 - f) / (TR.out_frames || 6));
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let a = (seed | 0) ^ 0x9e3779b9;
    return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // css font string from a type kind or px
  const font = (kind, weight, H) => `${weight || 600} ${Math.round(px(kind, H || T.H || 1080))}px ${T.font}`;
  // usable box above the caption zone
  function safe(ctx) {
    const [W, H] = dim(ctx), x0 = W * SF.margin_x, y0 = H * SF.margin_top, y1 = H * (1 - SF.caption_bottom) - H * 0.02;
    return { x0, y0, x1: W - x0, y1, w: W - 2 * x0, h: y1 - y0 };
  }
  // wrap text with the current font: CJK per char, latin per word
  function wrap(ctx, text, maxW) {
    const out = [];
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      const push = () => { out.push(line.replace(/\s+$/, '')); line = ''; };
      const add = tk => {
        if (line && ctx.measureText(line + tk).width > maxW) { push(); if (/^\s+$/.test(tk)) return; }
        if (!line && tk.length > 1 && ctx.measureText(tk).width > maxW) { for (const ch of tk) add(ch); return; }
        line += tk;
      };
      (par.match(TOK) || []).forEach(add);
      push();
    });
    return out;
  }
  // rounded rect path
  function rr(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // shrink font until one line fits maxW (not below label minimum)
  function fitPx(ctx, text, size, maxW, weight, H) {
    let s = size; ctx.font = font(s, weight, H);
    while (maxW && s > minPx(H) && ctx.measureText(text).width > maxW) { s = Math.max(minPx(H), s * 0.94); ctx.font = font(s, weight, H); }
    return s;
  }
  // one line of text without panel
  function label(ctx, text, x, y, o) {
    o = o || {}; text = String(text); const H = dim(ctx)[1]; ctx.save();
    const s = fitPx(ctx, text, px(o.size || 'label', H), o.maxW, o.weight || 600, H);
    const a = o.align || 'left', b = o.baseline || 'alphabetic';
    ctx.fillStyle = o.color || T.ink; ctx.textAlign = a; ctx.textBaseline = b; ctx.globalAlpha *= al(o);
    ctx.fillText(text, x, y); const w = ctx.measureText(text).width; ctx.restore();
    const bx = a === 'center' ? x - w / 2 : (a === 'right' || a === 'end') ? x - w : x;
    const by = b === 'top' ? y : b === 'middle' ? y - s / 2 : b === 'bottom' ? y - s : y - s * 0.8;
    return { x: bx, y: by, w, h: s };
  }
  // thin accent underline drawn to opts.t
  function underline(ctx, x, y, w, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t); if (t <= 0) return; const H = dim(ctx)[1];
    ctx.save(); ctx.globalAlpha *= al(o); ctx.strokeStyle = o.color || T.accent; ctx.lineWidth = o.width || Math.max(2, H * 0.003);
    ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + w * t, y); ctx.stroke(); ctx.restore();
  }
  // scene heading at the top-left safe margin, with optional subtitle
  function title(ctx, text, o) {
    o = o || {}; text = String(text); const [W, H] = dim(ctx), sb = safe(ctx); ctx.save();
    let a = 1, rise = 0, e = 1;
    if (o.f != null) { e = enter(o.f); a = e * (o.n ? exit(o.f, o.n) : 1); rise = (1 - e) * H * 0.012; }
    ctx.globalAlpha *= a; const A = o.align || 'left', x = A === 'center' ? W / 2 : sb.x0, y = sb.y0 + rise;
    const s = fitPx(ctx, text, px('title', H), sb.w, 800, H);
    ctx.fillStyle = o.color || T.ink; ctx.textAlign = A; ctx.textBaseline = 'top'; ctx.fillText(text, x, y);
    const w = ctx.measureText(text).width, lx = A === 'center' ? x - w / 2 : x;
    let h = s * 1.15, sw = 0;
    underline(ctx, A === 'center' ? W / 2 - w * 0.12 : lx, y + h + H * 0.006, w * 0.24, { t: o.f == null ? 1 : reveal(o.f, 2, 16) });
    if (o.sub) {
      const ss = fitPx(ctx, String(o.sub), px('subtitle', H), sb.w, 500, H);
      ctx.fillStyle = T.dim; ctx.fillText(String(o.sub), x, y + h + H * 0.03); sw = ctx.measureText(String(o.sub)).width; h += H * 0.03 + ss * 1.15;
    }
    ctx.restore();
    const mw = Math.max(w, sw);
    return { x: A === 'center' ? W / 2 - mw / 2 : lx, y, w: mw, h };
  }
  // wrapped text in a rounded panel sized from measureText
  function panel(ctx, text, x, y, o) {
    o = o || {}; const [W, H] = dim(ctx), s = px(o.size || 'label', H), pad = o.pad != null ? o.pad : s * 0.6, maxW = o.maxW || W * 0.8;
    ctx.save(); ctx.font = font(s, o.weight || 500, H);
    const lines = [].concat(text).reduce((r, t) => r.concat(wrap(ctx, t, maxW - 2 * pad)), []);
    const lh = s * 1.32, tw = Math.max(0, ...lines.map(l => ctx.measureText(l).width));
    const w = Math.min(maxW, tw + 2 * pad), h = lines.length * lh - (lh - s) + 2 * pad;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    ctx.globalAlpha *= al(o); rr(ctx, bx, by, w, h, o.radius != null ? o.radius : CD.radius);
    ctx.fillStyle = o.fill || CD.fill; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = o.stroke || CD.stroke; ctx.stroke();
    const A = o.align || 'left'; ctx.textAlign = A; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
    const tx = A === 'center' ? bx + w / 2 : A === 'right' ? bx + w - pad : bx + pad;
    lines.forEach((l, i) => ctx.fillText(l, tx, by + pad + i * lh + s / 2));
    ctx.restore(); return { x: bx, y: by, w, h };
  }
  // straight arrow drawn up to opts.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t); if (t <= 0) return; const H = dim(ctx)[1];
    const L = Math.hypot(x2 - x1, y2 - y1) * t; if (L < 1) return;
    const g = Math.atan2(y2 - y1, x2 - x1), hd = Math.min(o.head || H * 0.02, L), ex = x1 + Math.cos(g) * L, ey = y1 + Math.sin(g) * L;
    ctx.save(); ctx.globalAlpha *= al(o); ctx.strokeStyle = ctx.fillStyle = o.color || T.dim;
    ctx.lineWidth = o.width || Math.max(2, H * 0.0035); ctx.lineCap = 'round';
    if (o.dash) ctx.setLineDash(o.dash === true ? [H * 0.012, H * 0.01] : o.dash);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex - Math.cos(g) * hd * 0.8, ey - Math.sin(g) * hd * 0.8); ctx.stroke(); ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(ex, ey); ctx.lineTo(ex - Math.cos(g - 0.45) * hd, ey - Math.sin(g - 0.45) * hd);
    ctx.lineTo(ex - Math.cos(g + 0.45) * hd, ey - Math.sin(g + 0.45) * hd); ctx.closePath(); ctx.fill(); ctx.restore();
  }
  // motif: dark feature card with title/body, auto-shrinking text
  function card(ctx, x, y, w, h, o) {
    o = o || {}; const H = dim(ctx)[1], t = o.t == null ? 1 : cl(o.t); if (t <= 0) return { x, y, w, h };
    const c = o.color || T.accent, dy = (1 - t) * H * 0.03, pad = o.pad || H * 0.028, mn = minPx(H);
    ctx.save(); ctx.globalAlpha *= t * al(o); rr(ctx, x, y + dy, w, h, o.radius != null ? o.radius : CD.radius);
    ctx.fillStyle = CD.fill; if (o.active) { ctx.shadowColor = c; ctx.shadowBlur = H * 0.025; } ctx.fill(); ctx.shadowBlur = 0;
    ctx.lineWidth = o.active ? 2 : 1; ctx.strokeStyle = o.active ? c : CD.stroke; ctx.stroke();
    let ts = px('label', H), bs = px('small', H), tl = [], bl = [], need = 0;
    for (let k = 0; k < 14; k++) {
      ctx.font = font(ts, 700, H); tl = o.title ? wrap(ctx, o.title, w - 2 * pad) : [];
      ctx.font = font(bs, 400, H); bl = o.body ? wrap(ctx, o.body, w - 2 * pad) : [];
      need = tl.length * ts * 1.25 + (bl.length ? ts * 0.35 + bl.length * bs * 1.35 : 0);
      if (need <= h - 2 * pad || (ts <= mn && bs <= mn)) break;
      ts = Math.max(mn, ts * 0.93); bs = Math.max(mn, bs * 0.93);
    }
    const A = o.align || 'left', tx = A === 'center' ? x + w / 2 : x + pad;
    let ty = y + dy + pad + (o.center ? Math.max(0, (h - 2 * pad - need) / 2) : 0);
    ctx.textAlign = A; ctx.textBaseline = 'top';
    ctx.font = font(ts, 700, H); ctx.fillStyle = o.active ? c : T.ink;
    tl.forEach(l => { ctx.fillText(l, tx, ty); ty += ts * 1.25; }); ty += ts * 0.35;
    ctx.font = font(bs, 400, H); ctx.fillStyle = T.dim;
    bl.forEach(l => { ctx.fillText(l, tx, ty); ty += bs * 1.35; });
    ctx.restore(); return { x, y: y + dy, w, h };
  }
  // motif: pill tag sized from its text
  function chip(ctx, x, y, text, o) {
    o = o || {}; text = String(text); const H = dim(ctx)[1], t = o.t == null ? 1 : cl(o.t), s = px(o.size || 'small', H), c = o.color || T.accent;
    ctx.save(); ctx.font = font(s, 700, H);
    const w = ctx.measureText(text).width + s * 1.4, h = s * 1.7, bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    if (t <= 0) { ctx.restore(); return { x: bx, y: by, w, h }; }
    ctx.globalAlpha *= t * al(o); const sc = 0.85 + 0.15 * t, cx = bx + w / 2, cy = by + h / 2;
    ctx.translate(cx, cy); ctx.scale(sc, sc); rr(ctx, -w / 2, -h / 2, w, h, h / 2);
    if (o.solid) { ctx.fillStyle = c; ctx.fill(); } else { ctx.save(); ctx.globalAlpha *= 0.14; ctx.fillStyle = c; ctx.fill(); ctx.restore(); ctx.lineWidth = 1.5; ctx.strokeStyle = c; ctx.stroke(); }
    ctx.fillStyle = o.solid ? T.bg : c; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(text, 0, s * 0.04);
    ctx.restore(); return { x: bx, y: by, w, h };
  }
  // motif: round numbered badge / node centred at x,y
  function badge(ctx, x, y, r, o) {
    o = o || {}; const H = dim(ctx)[1], t = o.t == null ? 1 : cl(o.t); if (t <= 0) return; const c = o.color || T.accent;
    ctx.save(); ctx.globalAlpha *= t * al(o); const R = r * (0.7 + 0.3 * t);
    ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.fillStyle = o.active ? c : CD.fill; ctx.fill();
    ctx.lineWidth = o.active ? 0 : o.done ? 2 : 1; ctx.strokeStyle = o.done ? c : CD.stroke; if (!o.active) ctx.stroke();
    if (o.text != null) {
      ctx.font = font(Math.max(R * 0.95, minPx(H)), 800, H); ctx.fillStyle = o.active ? T.bg : o.done ? c : T.dim;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(String(o.text), x, y + R * 0.04);
    }
    ctx.restore();
  }
  // motif: big counting number with prefix/suffix, y = baseline
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; const H = dim(ctx)[1], from = o.from || 0, to = o.to == null ? from : o.to, t = o.t == null ? 1 : cl(o.t);
    const v = (from + (to - from) * t).toFixed(o.decimals || 0), pre = o.prefix || '', suf = o.suffix || '';
    ctx.save(); ctx.globalAlpha *= al(o); ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left'; ctx.fillStyle = o.color || T.accent;
    ctx.font = font(size, 800, H); const wn = ctx.measureText(pre + v).width;
    ctx.font = font(size * 0.5, 700, H); const ws = suf ? ctx.measureText(suf).width + size * 0.04 : 0, tw = wn + ws;
    const sx = o.align === 'center' ? x - tw / 2 : o.align === 'right' ? x - tw : x;
    ctx.font = font(size, 800, H); ctx.fillText(pre + v, sx, y);
    if (suf) { ctx.font = font(size * 0.5, 700, H); ctx.fillText(suf, sx + wn + size * 0.04, y); }
    ctx.restore(); return { x: sx, y: y - size * 0.8, w: tw, h: size };
  }
  // motif: rounded progress bar or vertical column
  function bar(ctx, x, y, w, h, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t), v = cl(o.value == null ? 1 : o.value) * t, r = Math.min(w, h) / 2;
    ctx.save(); ctx.globalAlpha *= al(o); rr(ctx, x, y, w, h, r); ctx.fillStyle = CD.fill; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = CD.stroke; ctx.stroke();
    ctx.fillStyle = o.color || T.accent;
    if (v > 0) { if (o.vertical) rr(ctx, x, y + h * (1 - v), w, h * v, r); else rr(ctx, x, y, w * v, h, r); ctx.fill(); }
    ctx.restore();
  }
  // accelerating stagger: entry frame of item i of count
  const stagger = (i, count, at, span) => at + span * Math.pow(i / Math.max(1, count - 1), 0.62);
  return { title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, card, chip, badge, bigNumber, underline, bar, stagger };
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // full-frame white flash at frame `at`: alpha 0.9 decaying to 0 over o.len (default 4) frames
  function flash(ctx, W, H, f, at, o) { o = o || {}; const len = o.len || 4, d = f - at; if (d < 0 || d >= len) return;
    ctx.save(); ctx.globalAlpha = 0.9 * (1 - d / len); ctx.fillStyle = o.color || '#fffaf0'; ctx.fillRect(0, 0, W, H); ctx.restore(); }
  // a big word that lands at frame `at` (scale from o.from=1.25 to 1 over o.dur=10 frames, easeOutExpo);
  // returns its width; o {size(px), color, weight, align, from, dur}
  function slamWord(ctx, text, x, y, f, at, o) { o = o || {}; const H = ctx.canvas.height, dur = o.dur || 10;
    const u = Math.max(0, Math.min(1, (f - at) / dur)); if (f < at) return 0; const e = u >= 1 ? 1 : 1 - Math.pow(2, -10 * u);
    const sc = (o.from || 1.25) + (1 - (o.from || 1.25)) * e; ctx.save(); ctx.font = (o.weight || 900) + ' ' + Math.round(o.size || H * 0.12) + 'px ' + T.font;
    ctx.textAlign = o.align || 'left'; ctx.textBaseline = 'middle'; const w = ctx.measureText(text).width;
    const ax = o.align === 'center' ? x : (o.align === 'right' ? x - w / 2 : x + w / 2);
    ctx.translate(ax, y); ctx.scale(sc, sc); ctx.translate(-ax, -y); ctx.globalAlpha *= Math.min(1, u * 3);
    ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, y); ctx.restore(); return w; }
  // bottom glow backdrop
  function promoBackdrop(ctx, W, H) { ctx.save(); const g = ctx.createRadialGradient(W / 2, H * 1.1, 0, W / 2, H * 1.1, H * 0.9);
    g.addColorStop(0, 'rgba(97,217,239,0.12)'); g.addColorStop(1, 'rgba(97,217,239,0)'); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }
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
  return { rng, flash, slamWord, promoBackdrop: __memoBg(promoBackdrop) };
}

function makeKit(T) {
  // preset-extras: shotcraft-promo (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
