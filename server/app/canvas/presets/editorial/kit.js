function __modelKit(T) {
  const S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {}, PN = S.panel || {};
  const IN = TR.in_frames || 14, OUT = TR.out_frames || 12, LEAD = MO.beat_lead_frames == null ? 4 : MO.beat_lead_frames;
  const cl = v => (v > 0 ? (v < 1 ? v : 1) : 0);
  const al1 = a => cl(a == null ? 1 : a);
  const CJ = '\\u2E80-\\u9FFF\\uF900-\\uFAFF\\uFE30-\\uFE4F\\uFF00-\\uFFEF\\u3000-\\u303F';
  const TOK = new RegExp('[' + CJ + ']|[^\\s' + CJ + ']+|\\s+', 'g');
  // easing with clamped input; default style.motion.ease
  function ease(t, kind) {
    t = cl(t); const k = kind || MO.ease || 'easeOutQuart';
    if (k === 'linear') return t;
    if (k === 'easeOutCubic') return 1 - Math.pow(1 - t, 3);
    if (k === 'easeInOutCubic') return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(2 - 2 * t, 3) / 2;
    return 1 - Math.pow(1 - t, 4);
  }
  // eased progress of an element starting at frame at, lasting dur frames
  const reveal = (f, at, dur) => ease((f - (at || 0)) / Math.max(1, dur || IN));
  // frame of a beat word in the current scene
  function beat(word) {
    const b = (T.sceneBeats || []).find(x => x && x.word === word && typeof x.frame === 'number' && isFinite(x.frame));
    return b ? b.frame : null;
  }
  // beat frame minus lead, or fallback
  const beatAt = (word, fb) => { const b = beat(word); return b == null ? fb : Math.max(0, b - LEAD); };
  // scene entrance alpha
  const enter = f => ease(f / IN);
  // scene exit alpha, 0 at the last frame
  const exit = (f, n) => cl((n - 1 - f) / Math.max(1, OUT - 1));
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let a = (Math.floor(seed * 9973) >>> 0) || 1;
    return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // px size of a type kind or number
  const px = (kind, H) => (typeof kind === 'number' ? kind : (H || T.H || 1080) * (TY[kind] || TY.label || 0.034));
  // css font string
  const font = (kind, weight, H) => `${weight || 400} ${Math.round(px(kind, H))}px ${T.font}`;
  // usable layout box above the caption zone
  function safe(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, x0 = W * (SF.margin_x || 0.06), y0 = H * (SF.margin_top || 0.07);
    const x1 = W - x0, y1 = H * (1 - (SF.caption_bottom || 0.16)) - H * 0.02;
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
  }
  // wrap with current ctx.font: CJK per char, latin per word, \n breaks
  function wrap(ctx, text, maxW) {
    const out = [], m = s => ctx.measureText(s).width;
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      const push = () => { out.push(line.replace(/\s+$/, '')); line = ''; };
      (par.match(TOK) || []).forEach(tk => {
        if (/^\s+$/.test(tk)) { if (line) line += tk; return; }
        if (m(line + tk) <= maxW) { line += tk; return; }
        if (line.trim()) push();
        if (m(tk) <= maxW) { line = tk; return; }
        for (const ch of tk) { if (line && m(line + ch) > maxW) push(); line += ch; }
      });
      push();
    });
    return out;
  }
  // rounded/straight rect path
  function rr(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r || 0, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // draw fn inside a clip band, rising in by progress e
  function masked(ctx, y, h, e, fn) {
    ctx.save(); ctx.beginPath(); ctx.rect(-1e4, y - h * 0.2, 3e4, h * 1.5); ctx.clip();
    ctx.globalAlpha *= cl(e); ctx.translate(0, (1 - cl(e)) * h * 0.6); fn(); ctx.restore();
  }
  // one short text line without panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, s = String(text); let sz = px(o.size || 'label', H);
    ctx.save(); ctx.font = font(sz, o.weight, H); let w = ctx.measureText(s).width;
    if (o.maxW && w > o.maxW) { sz = Math.max(Math.min(sz, H * 0.03), sz * o.maxW / w); ctx.font = font(sz, o.weight, H); w = ctx.measureText(s).width; }
    const al = o.align || 'left', bl = o.baseline || 'alphabetic';
    ctx.globalAlpha *= al1(o.alpha); ctx.fillStyle = o.color || T.ink; ctx.textAlign = al; ctx.textBaseline = bl;
    ctx.fillText(s, x, y); ctx.restore();
    const bx = al === 'center' ? x - w / 2 : (al === 'right' || al === 'end') ? x - w : x;
    const by = bl === 'top' ? y : bl === 'middle' ? y - sz / 2 : bl === 'bottom' ? y - sz : y - sz * 0.85;
    return { x: bx, y: by, w, h: sz };
  }
  // text block in a hairline frame sized by measureText, wrapped to maxW
  function panel(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, sf = safe(ctx), sz = px(o.size || 'label', H);
    const pad = o.pad == null ? sz * 0.7 : o.pad, maxW = o.maxW || sf.w, lh = sz * 1.45;
    ctx.save(); ctx.font = font(sz, o.weight, H);
    const lines = [].concat(text).reduce((a, t) => a.concat(wrap(ctx, t, Math.max(sz, maxW - 2 * pad))), []);
    const w = Math.min(maxW, Math.max(0, ...lines.map(l => ctx.measureText(l).width)) + 2 * pad), h = lines.length * lh + 2 * pad;
    if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
    ctx.globalAlpha *= al1(o.alpha);
    rr(ctx, x, y, w, h, o.radius == null ? (PN.radius || 0) : o.radius);
    if (o.fill) { ctx.fillStyle = o.fill; ctx.fill(); }
    if (o.stroke !== false) { ctx.strokeStyle = o.stroke || T.dim; ctx.lineWidth = Math.max(1, H * (PN.line || 0.0014)); ctx.stroke(); }
    const al = o.align || 'left'; ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'middle'; ctx.textAlign = al;
    const tx = al === 'center' ? x + w / 2 : al === 'right' ? x + w - pad : x + pad;
    lines.forEach((l, i) => ctx.fillText(l, tx, y + pad + lh * (i + 0.5)));
    ctx.restore(); return { x, y, w, h };
  }
  // scene heading at the top-left safe margin, masked rise with f
  function title(ctx, text, o) {
    o = o || {}; const H = ctx.canvas.height, W = ctx.canvas.width, sf = safe(ctx), s = String(text);
    const a = o.f == null ? 1 : enter(o.f), a2 = o.f == null ? 1 : reveal(o.f, IN * 0.5, IN);
    const al = o.align || 'left', x = al === 'center' ? W / 2 : al === 'right' ? sf.x1 : sf.x0, y = o.y == null ? sf.y0 : o.y;
    ctx.save();
    const fit = (str, kind, wt, min) => { let z = px(kind, H); ctx.font = font(z, wt, H); const tw = ctx.measureText(str).width; if (tw > sf.w) z = Math.max(min, z * sf.w / tw); ctx.font = font(z, wt, H); return [z, Math.min(sf.w, ctx.measureText(str).width)]; };
    const put = (str, z, wt, col, yy, e) => masked(ctx, yy, z, e, () => { ctx.font = font(z, wt, H); ctx.fillStyle = col; ctx.textAlign = al; ctx.textBaseline = 'top'; ctx.fillText(str, x, yy); });
    const [sz, tw] = fit(s, 'title', 700, px('subtitle', H)); put(s, sz, 700, o.color || T.ink, y, a);
    let h = sz * 1.2, w = tw;
    if (o.sub) { const [ss, sw] = fit(String(o.sub), 'subtitle', 400, H * 0.03); put(String(o.sub), ss, 400, T.dim, y + sz * 1.3, a2); h = sz * 1.3 + ss * 1.2; w = Math.max(w, sw); }
    ctx.restore();
    return { x: al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, y, w, h };
  }
  // straight hairline arrow with open head, drawn up to t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return; const H = ctx.canvas.height;
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, an = Math.atan2(y2 - y1, x2 - x1), hs = (o.head || H * 0.018) * Math.min(1, t * 4);
    ctx.save(); ctx.globalAlpha *= al1(o.alpha); ctx.strokeStyle = o.color || T.ink;
    ctx.lineWidth = o.width || Math.max(1.5, H * 0.0022); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    if (o.dash) ctx.setLineDash(o.dash);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex, ey); ctx.stroke(); ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(ex - hs * Math.cos(an - 0.45), ey - hs * Math.sin(an - 0.45)); ctx.lineTo(ex, ey);
    ctx.lineTo(ex - hs * Math.cos(an + 0.45), ey - hs * Math.sin(an + 0.45)); ctx.stroke(); ctx.restore();
  }
  // hairline rule drawn up to t (horizontal or vertical)
  function rule(ctx, x, y, len, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return; const H = ctx.canvas.height;
    const lw = o.width || Math.max(1, H * (PN.line || 0.0014)), L = len * t;
    ctx.save(); ctx.globalAlpha *= al1(o.alpha); ctx.fillStyle = o.color || T.dim;
    if (o.vertical) ctx.fillRect(x - lw / 2, y, lw, L); else ctx.fillRect(x, y - lw / 2, L, lw);
    ctx.restore();
  }
  // serif sentence revealed phrase by phrase; {s, hi} = heavy amber word
  function phrase(ctx, segs, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, sf = safe(ctx);
    const items = (typeof segs === 'string' ? segs.split('|') : [].concat(segs)).map(s => (typeof s === 'string' ? { s } : s));
    const maxW = o.maxW || sf.x1 - x, st = o.stagger == null ? 6 : o.stagger, wt = it => (it.hi ? 800 : o.weight || 400);
    ctx.save(); ctx.globalAlpha *= al1(o.alpha);
    let sz = px(o.size || 'title', H);
    const widest = items.reduce((m, it) => { ctx.font = font(sz, wt(it), H); return Math.max(m, ctx.measureText(it.s).width); }, 0);
    if (widest > maxW) sz = Math.max(H * 0.03, sz * maxW / widest);
    const lh = sz * (o.lineH || 1.3), pos = []; let cx = 0, cy = 0, mx = 0;
    items.forEach(it => {
      if (it.s === '\n') { cx = 0; cy += lh; pos.push(null); return; }
      ctx.font = font(sz, wt(it), H); const w = ctx.measureText(it.s).width;
      if (cx > 0 && cx + w > maxW) { cx = 0; cy += lh; }
      pos.push([cx, cy]); cx += w; mx = Math.max(mx, cx);
    });
    items.forEach((it, i) => {
      const e = o.f == null ? 1 : reveal(o.f, (o.at || 0) + i * st, o.dur || IN); if (e <= 0 || !pos[i]) return;
      masked(ctx, y + pos[i][1], sz, e, () => {
        ctx.font = font(sz, wt(it), H); ctx.fillStyle = it.color || (it.hi ? o.hiColor || T.accent : o.color || T.ink);
        ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(it.s, x + pos[i][0], y + pos[i][1]);
      });
    });
    ctx.restore(); return { x, y, w: mx, h: cy + sz * 1.2 };
  }
  // big serif counting number, top-left at x,y; small amber suffix
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; const H = ctx.canvas.height, sz = size < 2 ? size * H : size, t = cl(o.t == null ? 1 : o.t);
    const v = (o.from || 0) + ((o.to == null ? 0 : o.to) - (o.from || 0)) * t, s = (o.prefix || '') + v.toFixed(o.decimals || 0);
    ctx.save(); ctx.globalAlpha *= al1(o.alpha); ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    ctx.font = font(sz, 700, H); ctx.fillStyle = o.color || T.ink; const w = ctx.measureText(s).width; ctx.fillText(s, x, y + sz * 0.85);
    let w2 = 0; if (o.suffix) { ctx.font = font(sz * 0.45, 700, H); ctx.fillStyle = T.accent; w2 = ctx.measureText(o.suffix).width + sz * 0.05; ctx.fillText(o.suffix, x + w + sz * 0.05, y + sz * 0.85); }
    ctx.restore(); return { x, y, w: w + w2, h: sz };
  }
  // editorial module: top rule drawn by t, then number, serif label, note
  function block(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height, t = cl(o.t == null ? 1 : o.t), e = cl((t - 0.35) / 0.65);
    ctx.save(); ctx.globalAlpha *= al1(o.alpha);
    rule(ctx, x, y, w, { t: ease(t / 0.6), color: o.hot ? T.accent : T.ink, width: Math.max(2, H * 0.004) });
    rule(ctx, x, y + h, w, { t: ease(t / 0.6), color: T.dim });
    let yy = y + H * 0.022;
    if (o.num != null) { label(ctx, String(o.num), x, yy, { size: 'small', color: o.hot ? T.accent : T.dim, baseline: 'top', alpha: e, maxW: w }); yy += px('small', H) * 1.5; }
    if (o.label) { const r = label(ctx, o.label, x, yy + (1 - e) * H * 0.01, { size: 'subtitle', weight: 700, baseline: 'top', alpha: e, maxW: w }); yy += r.h * 1.35; }
    if (o.sub) { ctx.font = font('label', 400, H); wrap(ctx, o.sub, w).forEach((l, i) => label(ctx, l, x, yy + i * px('label', H) * 1.35, { color: T.dim, baseline: 'top', alpha: e, maxW: w })); }
    ctx.restore(); return { x, y, w, h };
  }
  // step numeral with short rule; amber when on
  function stepMark(ctx, x, y, size, o) {
    o = o || {}; const H = ctx.canvas.height, sz = size < 2 ? size * H : size, t = cl(o.t == null ? 1 : o.t);
    const s = String(o.n == null ? 1 : o.n).padStart(2, '0'), col = o.on ? T.accent : T.dim;
    ctx.save(); ctx.globalAlpha *= al1(o.alpha); ctx.font = font(sz, 700, H); const w = ctx.measureText(s).width;
    masked(ctx, y, sz, t, () => { ctx.font = font(sz, 700, H); ctx.fillStyle = col; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(s, x, y); });
    rule(ctx, x, y + sz * 1.2, w, { t, color: col, width: Math.max(1.5, H * 0.003) });
    ctx.restore(); return { x, y, w, h: sz * 1.25 };
  }
  // minimal bar: hairline track and amber fill grown by t to value
  function bar(ctx, x, y, w, h, o) {
    o = o || {}; const H = ctx.canvas.height, t = cl(o.t == null ? 1 : o.t), v = cl(o.value == null ? 1 : o.value) * t;
    ctx.save(); ctx.globalAlpha *= al1(o.alpha); ctx.fillStyle = o.color || T.accent;
    if (o.vertical) { rule(ctx, x - w * 0.2, y + h, w * 1.4, {}); ctx.fillRect(x, y + h * (1 - v), w, h * v); if (o.label) label(ctx, o.label, x + w / 2, y + h + H * 0.012, { size: 'small', color: T.dim, align: 'center', baseline: 'top' }); }
    else { rule(ctx, x, y + h / 2, w, {}); ctx.fillRect(x, y, w * v, h); if (o.label) label(ctx, o.label, x, y - H * 0.012, { size: 'small', color: T.dim, baseline: 'bottom' }); }
    ctx.restore();
  }
  return { title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, rule, phrase, bigNumber, block, stepMark, bar };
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
  // hairline column rules: cols columns inside the margins, drawn up to t; o {color, alpha, t, top, bottom}
  function columnRules(ctx, W, H, cols, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    const x0 = W * 0.06, x1 = W * 0.94, y0 = H * (o.top == null ? 0.07 : o.top), y1 = H * (o.bottom == null ? 0.84 : o.bottom);
    ctx.save(); ctx.strokeStyle = o.color || T.dim; ctx.globalAlpha *= (o.alpha == null ? 0.35 : o.alpha); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x0 + (x1 - x0) * t, y0); ctx.moveTo(x0, y1); ctx.lineTo(x0 + (x1 - x0) * t, y1);
    for (let i = 1; i < cols; i++) { if (i % (o.every || 4)) continue; const x = x0 + (x1 - x0) * i / cols; ctx.moveTo(x + 0.5, y0); ctx.lineTo(x + 0.5, y0 + (y1 - y0) * t); }
    ctx.stroke(); ctx.restore(); }
  // big opening quote mark at x,y (top-left) of height size; o {color, alpha}
  function quoteMark(ctx, x, y, size, o) { o = o || {}; ctx.save(); ctx.fillStyle = o.color || T.accent; ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha);
    ctx.font = '900 ' + Math.round(size * 1.6) + 'px ' + T.font; ctx.textBaseline = 'top'; ctx.fillText('\u201C', x, y - size * 0.25); ctx.restore(); }
  // small letter-spaced kicker label; returns its width; o {color, size}
  function kicker(ctx, text, x, y, o) { o = o || {}; const H = ctx.canvas.height; ctx.save();
    ctx.font = '600 ' + Math.round(H * (o.size || 0.026)) + 'px ' + T.font; ctx.fillStyle = o.color || T.accent; ctx.textBaseline = 'top';
    let cx = x; for (const ch of String(text).toUpperCase()) { ctx.fillText(ch, cx, y); cx += ctx.measureText(ch).width + H * 0.006; }
    ctx.restore(); return cx - x; }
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
  return { rng, grain: __memoBg(grain), columnRules, quoteMark, kicker };
}

function makeKit(T) {
  // preset-extras: editorial (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
