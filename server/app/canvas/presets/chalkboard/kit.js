function __modelKit(T) {
  const S = T.style, TY = S.type, M = S.motion, TR = S.transition, C = S.chalk || {line: 0.0042, radius: 0.018, pad: 0.022};
  const cl = v => (v > 1 ? 1 : v > 0 ? v : 0);
  const EZ = {linear: t => t, easeInCubic: t => t * t * t, easeOutCubic: t => 1 - Math.pow(1 - t, 3),
    easeInOutCubic: t => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
    easeOutBack: t => 1 + 2.7 * Math.pow(t - 1, 3) + 1.7 * Math.pow(t - 1, 2)};
  // easing clamped to 0..1
  function ease(t, kind) { return cl((EZ[kind || M.ease] || EZ.easeOutCubic)(cl(t))); }
  // eased progress of an element starting at frame `at` lasting `dur` frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur)); }
  // frame of a beat word in the current scene
  function beat(word) {
    const bs = (T.sceneBeats || []).filter(b => b && b.frame != null);
    const b = bs.find(b => b.word === word) || bs.find(b => String(b.word).includes(word) || String(word).includes(b.word));
    return b ? b.frame : null;
  }
  // beat frame minus lead, or fallback
  function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - M.beat_lead_frames); }
  // scene entrance alpha
  function enter(f) { return ease(f / TR.in_frames); }
  // scene exit alpha (0 at the last frame)
  function exit(f, n) { return cl((n - 1 - f) / TR.out_frames); }
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let a = ((seed || 1) * 2654435761) >>> 0;
    return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  const px = (kind, h) => (typeof kind === 'number' ? kind : (h || T.H || 1080) * (TY[kind] || TY.label));
  // css font string for a type kind or px size
  function font(kind, weight) { return (weight || 400) + ' ' + Math.round(px(kind)) + 'px ' + T.font; }
  const fnt = (ctx, kind, weight) => (weight || 400) + ' ' + Math.round(px(kind, ctx.canvas.height)) + 'px ' + T.font;
  // usable box above the caption zone
  function safe(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height, s = S.safe;
    const x0 = W * s.margin_x, y0 = H * s.margin_top, x1 = W - x0, y1 = H * (1 - s.caption_bottom);
    return {x0, y0, x1, y1, w: x1 - x0, h: y1 - y0};
  }
  const CJK = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]/;
  // wrap with current font: CJK per char, latin per word, '\n' breaks
  function wrap(ctx, text, maxW) {
    const out = [], fit = s => ctx.measureText(s).width <= maxW;
    String(text == null ? '' : text).split('\n').forEach(par => {
      const tk = []; let cur = '';
      for (const ch of par) {
        if (CJK.test(ch)) { if (cur) tk.push(cur); cur = ''; tk.push(ch); }
        else if (ch === ' ') { tk.push(cur + ch); cur = ''; }
        else cur += ch;
      }
      if (cur) tk.push(cur);
      let line = '';
      for (const t of tk) {
        if (fit(line + t)) { line += t; continue; }
        if (line.trim()) out.push(line.replace(/ +$/, ''));
        line = '';
        if (fit(t)) { line = t; continue; }
        for (const c of t) { if (line && !fit(line + c)) { out.push(line); line = ''; } line += c; }
      }
      out.push(line.replace(/ +$/, ''));
    });
    return out;
  }
  // internal: stroke a path as 3 offset translucent chalk passes, drawn to o.t when o.len is given
  function sk(ctx, build, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const w = o.width || ctx.canvas.height * C.line, r = rand(o.seed || 3), g = ctx.globalAlpha * (o.alpha == null ? 1 : o.alpha);
    for (let i = 0; i < 3; i++) {
      ctx.save(); ctx.translate((r() - 0.5) * w * 0.8, (r() - 0.5) * w * 0.8);
      ctx.globalAlpha = g * [0.85, 0.4, 0.3][i]; ctx.strokeStyle = o.color || T.ink;
      ctx.lineWidth = w * [1, 0.75, 0.5][i]; ctx.lineCap = ctx.lineJoin = 'round';
      if (o.len && t < 1) ctx.setLineDash([o.len * t, o.len * 2]);
      else if (o.dash) ctx.setLineDash(o.dash === true ? [w * 3, w * 3] : o.dash);
      else if (i === 2) ctx.setLineDash([w * 5, w * 2.5]);
      ctx.beginPath(); build(ctx); ctx.stroke(); ctx.restore();
    }
  }
  // internal: chalky text (main pass + faint offset pass)
  function txt(ctx, s, x, y) {
    ctx.fillText(s, x, y); const g = ctx.globalAlpha; ctx.globalAlpha = g * 0.3; ctx.fillText(s, x + 1, y + 0.7); ctx.globalAlpha = g;
  }
  // internal: rounded rect path
  function rp(c, x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2)); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r);
    c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
  }
  // chalk rounded-rectangle outline drawn to o.t
  function outline(ctx, x, y, w, h, o) {
    o = o || {}; const r = o.radius == null ? ctx.canvas.height * C.radius : o.radius, t = cl(o.t == null ? 1 : o.t);
    ctx.save();
    if (o.fill) { ctx.globalAlpha *= 0.12 * t * (o.alpha == null ? 1 : o.alpha); ctx.fillStyle = o.fill; ctx.beginPath(); rp(ctx, x, y, w, h, r); ctx.fill(); }
    ctx.restore();
    sk(ctx, c => rp(c, x, y, w, h, r), {t, color: o.color, width: o.width, alpha: o.alpha, seed: o.seed || 8, len: 2 * (w + h)});
    return {x, y, w, h};
  }
  // text inside a chalk-outlined panel sized from measureText
  function panel(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, pad = o.pad == null ? H * C.pad : o.pad, sz = px(o.size || 'label', H), lh = sz * 1.32, t = cl(o.t == null ? 1 : o.t);
    ctx.save(); ctx.font = fnt(ctx, sz, o.weight);
    const maxW = o.maxW || safe(ctx).w;
    const lines = [].concat(text).flatMap(s => wrap(ctx, s, maxW - 2 * pad));
    const tw = Math.max(...lines.map(l => ctx.measureText(l).width));
    const w = Math.min(maxW, tw + 2 * pad), h = lines.length * lh + 1.6 * pad;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha;
    if (o.stroke !== false) outline(ctx, bx, by, w, h, {t, fill: o.fill, color: o.stroke || T.ink, radius: o.radius, seed: o.seed, alpha: 0.85});
    ctx.globalAlpha *= cl((t - 0.25) / 0.45);
    ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'middle';
    const al = o.align || 'left'; ctx.textAlign = al;
    const tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
    lines.forEach((l, i) => txt(ctx, l, tx, by + 0.8 * pad + lh * (i + 0.5)));
    ctx.restore(); return {x: bx, y: by, w, h};
  }
  // one short chalk text without a panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = ctx.canvas.height, s = String(text); let sz = px(o.size || 'label', H);
    ctx.save(); ctx.font = fnt(ctx, sz, o.weight); let w = ctx.measureText(s).width;
    if (o.maxW && w > o.maxW) { sz = Math.max(H * 0.03, sz * o.maxW / w); ctx.font = fnt(ctx, sz, o.weight); w = ctx.measureText(s).width; }
    const al = o.align || 'left', bl = o.baseline || 'middle';
    ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha; ctx.fillStyle = o.color || T.ink;
    ctx.textAlign = al; ctx.textBaseline = bl; txt(ctx, s, x, y); ctx.restore();
    return {x: al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, y: bl === 'top' ? y : bl === 'middle' ? y - sz / 2 : y - sz, w, h: sz};
  }
  // hand-drawn chalk arrow drawn up to o.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, a = Math.atan2(y2 - y1, x2 - x1);
    const hs = (o.head || ctx.canvas.height * 0.022) * Math.min(1, t * 4);
    const so = {color: o.color || T.ink, width: o.width, seed: o.seed || 5, dash: o.dash, alpha: o.alpha};
    sk(ctx, c => { c.moveTo(x1, y1); c.lineTo(ex, ey); }, so);
    sk(ctx, c => { c.moveTo(ex - hs * Math.cos(a - 0.45), ey - hs * Math.sin(a - 0.45)); c.lineTo(ex, ey);
      c.lineTo(ex - hs * Math.cos(a + 0.55), ey - hs * Math.sin(a + 0.55)); }, Object.assign({}, so, {dash: null}));
  }
  // yellow wobbly chalk underline drawn left to right
  function underline(ctx, x, y, w, o) {
    o = o || {}; const H = ctx.canvas.height, amp = H * 0.004, r = rand(o.seed || 4), pts = [];
    for (let i = 0; i <= 6; i++) pts.push([x + w * i / 6, y + (r() - 0.5) * amp * 2 - amp * i / 6]);
    sk(ctx, c => { c.moveTo(pts[0][0], pts[0][1]); pts.slice(1).forEach(p => c.lineTo(p[0], p[1])); },
      {t: o.t, len: w * 1.05, color: o.color || T.accent, width: o.width || H * C.line * 1.3, seed: o.seed || 4, alpha: o.alpha});
    return {x, y: y - amp, w, h: amp * 2};
  }
  // scene heading at the top-left safe margin, chalk-written on with f
  function title(ctx, text, o) {
    o = o || {}; const s = safe(ctx), H = ctx.canvas.height, f = o.f, sz = px('title', H), ss = px('subtitle', H);
    ctx.save(); ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha) * (f == null ? 1 : enter(f));
    ctx.font = fnt(ctx, 'title', 700); ctx.textBaseline = 'top';
    const lines = wrap(ctx, text, s.w), tw = Math.max(...lines.map(l => ctx.measureText(l).width));
    const cen = o.align === 'center', x = cen ? s.x0 + s.w / 2 : s.x0, bx = cen ? x - tw / 2 : x;
    ctx.textAlign = cen ? 'center' : 'left';
    const wr = f == null ? 1 : reveal(f, 0, TR.in_frames * 1.6);
    ctx.save(); ctx.beginPath(); ctx.rect(bx - 12, s.y0 - 12, tw * wr + 24, lines.length * sz * 1.25 + 24); ctx.clip();
    ctx.fillStyle = o.color || T.ink; lines.forEach((l, i) => txt(ctx, l, x, s.y0 + i * sz * 1.2)); ctx.restore();
    let h = lines.length * sz * 1.2, w = tw;
    if (o.underline !== false) underline(ctx, bx, s.y0 + h + sz * 0.05, tw, {t: f == null ? 1 : reveal(f, TR.in_frames, TR.in_frames)});
    h += sz * 0.35;
    if (o.sub) {
      ctx.font = fnt(ctx, 'subtitle', 400); ctx.fillStyle = T.dim;
      ctx.globalAlpha *= f == null ? 1 : reveal(f, TR.in_frames * 0.8, TR.in_frames);
      const sl = wrap(ctx, o.sub, s.w); w = Math.max(w, ...sl.map(l => ctx.measureText(l).width));
      sl.forEach((l, i) => txt(ctx, l, x, s.y0 + h + i * ss * 1.25)); h += sl.length * ss * 1.25;
    }
    ctx.restore(); return {x: cen ? x - w / 2 : x, y: s.y0, w, h};
  }
  // chalk circle node with centred text
  function node(ctx, x, y, r, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t), a0 = -Math.PI / 2 - 0.3;
    ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha;
    if (t > 0) sk(ctx, c => c.arc(x, y, r, a0, a0 + (Math.PI * 2 + 0.35) * t), {color: o.color || T.ink, seed: o.seed || 9, width: o.width});
    if (o.on && t > 0) sk(ctx, c => c.arc(x, y, r * 1.16, a0 + 1, a0 + 1 + (Math.PI * 2 + 0.3) * t), {color: T.accent, seed: 11});
    if (o.text != null) {
      ctx.globalAlpha *= cl((t - 0.3) / 0.5); const sz = px(o.size || 'label', ctx.canvas.height);
      ctx.font = fnt(ctx, sz, o.weight || 600); const lines = wrap(ctx, o.text, r * 1.6);
      ctx.fillStyle = o.textColor || T.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      lines.forEach((l, i) => txt(ctx, l, x, y + (i - (lines.length - 1) / 2) * sz * 1.2));
    }
    ctx.restore(); return {x: x - r, y: y - r, w: 2 * r, h: 2 * r};
  }
  // numbered step circle; on = yellow current step
  function stepMark(ctx, x, y, r, o) {
    o = o || {}; const c = o.on ? T.accent : o.color || T.dim;
    return node(ctx, x, y, r, {t: o.t, alpha: o.alpha, color: c, textColor: c, text: String(o.n == null ? '' : o.n),
      size: r * 1.1, weight: 700, width: o.on ? ctx.canvas.height * C.line * 1.4 : undefined, seed: 20 + (o.n | 0)});
  }
  // square bracket grouping a span (h<0 opens upward) with a note at its tick
  function bracket(ctx, x, y, w, h, o) {
    o = o || {}; const t = cl(o.t == null ? 1 : o.t), tip = y + h * 1.6;
    sk(ctx, c => { c.moveTo(x, y); c.lineTo(x, y + h); c.lineTo(x + w, y + h); c.lineTo(x + w, y);
      c.moveTo(x + w / 2, y + h); c.lineTo(x + w / 2, tip); }, {t, len: 2.6 * Math.abs(h) + w, color: o.color || T.ink, alpha: o.alpha, seed: 13});
    if (o.text) label(ctx, o.text, x + w / 2, tip + (h < 0 ? -1 : 1) * ctx.canvas.height * 0.012,
      {align: 'center', baseline: h < 0 ? 'bottom' : 'top', size: o.size || 'label', color: o.color || T.ink, alpha: cl((t - 0.5) / 0.4) * (o.alpha == null ? 1 : o.alpha)});
    return {x, y: Math.min(y, tip), w, h: Math.abs(tip - y)};
  }
  // big counting number in yellow chalk
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; const from = o.from || 0, to = o.to == null ? from : o.to, v = from + (to - from) * ease(o.t == null ? 1 : o.t);
    const s = o.text != null ? o.text : (o.prefix || '') + v.toFixed(o.dec || 0) + (o.suffix || '');
    return label(ctx, s, x, y, {size: size || 'title', weight: 800, color: o.color || T.accent, align: o.align, baseline: o.baseline, alpha: o.alpha});
  }
  // chalk progress bar hatched up to o.v
  function meter(ctx, x, y, w, h, o) {
    o = o || {}; ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha;
    outline(ctx, x, y, w, h, {t: o.t == null ? 1 : o.t, radius: h * 0.2, color: o.frameColor || T.ink, seed: o.seed || 6});
    const fw = w * cl(o.v);
    if (fw > 0) {
      ctx.beginPath(); ctx.rect(x, y, fw, h); ctx.clip(); const g = h * 0.3;
      sk(ctx, c => { for (let s = -h; s < fw + h; s += g) { c.moveTo(x + s, y + h); c.lineTo(x + s + h, y); } c.moveTo(x + fw - 2, y); c.lineTo(x + fw - 2, y + h); },
        {color: o.color || T.accent, seed: (o.seed || 6) + 1});
    }
    ctx.restore(); return {x, y, w, h};
  }
  return {title, panel, label, arrow, outline, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe,
    node, stepMark, underline, bracket, bigNumber, meter};
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // chalk dust: big faint smudges + fine specks, static for a seed
  function chalkDust(ctx, W, H, seed, o) { o = o || {}; const r = rng(seed || 9); ctx.save();
    for (let i = 0; i < 9; i++) { const x = r() * W, y = r() * H, rad = (0.1 + r() * 0.25) * W;
      const g = ctx.createRadialGradient(x, y, 0, x, y, rad); g.addColorStop(0, 'rgba(230,235,225,0.045)'); g.addColorStop(1, 'rgba(230,235,225,0)');
      ctx.fillStyle = g; ctx.fillRect(x - rad, y - rad, rad * 2, rad * 2); }
    ctx.fillStyle = o.color || '#e8ece2';
    for (let i = 0; i < W * H / 700; i++) { ctx.globalAlpha = 0.03 + r() * 0.07; ctx.fillRect(r() * W, r() * H, 1 + (r() < 0.1 ? 1 : 0), 1); }
    ctx.restore(); }
  // chalk stroke from (x1,y1) to (x2,y2): offset translucent passes + dry gaps; o {t, color, width, seed}
  function chalkLine(ctx, x1, y1, x2, y2, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const r = rng(o.seed || 5), w = o.width || 4; const xe = x1 + (x2 - x1) * t, ye = y1 + (y2 - y1) * t;
    const len = Math.hypot(xe - x1, ye - y1); ctx.save(); ctx.strokeStyle = o.color || T.ink; ctx.lineCap = 'round';
    for (let p = 0; p < 3; p++) { ctx.globalAlpha = 0.45 + r() * 0.25; ctx.lineWidth = w * (0.6 + r() * 0.5);
      ctx.setLineDash([4 + r() * 18, 1 + r() * 2.5, 2 + r() * 9, 1 + r() * 2]); ctx.beginPath();
      ctx.moveTo(x1 + (r() - 0.5) * w * 0.6, y1 + (r() - 0.5) * w * 0.6); ctx.lineTo(xe + (r() - 0.5) * w * 0.6, ye + (r() - 0.5) * w * 0.6); ctx.stroke(); }
    ctx.restore(); }
  // chalk circle / ellipse around a point, drawn up to t; o {t, color, width, seed}
  function chalkCircle(ctx, cx, cy, rx, ry, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const r = rng(o.seed || 13), w = o.width || 4, steps = 48;
    ctx.save(); ctx.strokeStyle = o.color || T.accent; ctx.lineCap = 'round';
    for (let p = 0; p < 2; p++) { ctx.globalAlpha = 0.55 + r() * 0.25; ctx.lineWidth = w * (0.7 + r() * 0.4); ctx.beginPath();
      const a0 = -0.6 + r() * 0.3, end = Math.ceil(steps * t * 1.08);
      for (let i = 0; i <= end; i++) { const a = a0 + (i / steps) * Math.PI * 2, j = 1 + (r() - 0.5) * 0.04;
        const x = cx + Math.cos(a) * rx * j, y = cy + Math.sin(a) * ry * j; if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
      ctx.stroke(); }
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
  return { rng, chalkDust: __memoBg(chalkDust), chalkLine, chalkCircle };
}

function makeKit(T) {
  // preset-extras: chalkboard (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
