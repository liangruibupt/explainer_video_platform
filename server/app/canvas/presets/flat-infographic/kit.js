function __modelKit(T) {
  const S = T.style || {}, TY = S.type || { title: .066, subtitle: .046, label: .034, small: .028 };
  const SF = S.safe || { caption_bottom: .16, margin_x: .06, margin_top: .07 };
  const TR = S.transition || { in_frames: 10, out_frames: 10 }, MO = S.motion || { ease: 'easeOutBack', beat_lead_frames: 4 };
  const fam = T.font || 'sans-serif', TAU = Math.PI * 2;
  const cl = v => Math.max(0, Math.min(1, v || 0));
  const back = t => { const c = 1.70158; t = cl(t) - 1; return 1 + (c + 1) * t * t * t + c * t * t; };
  const EZ = { linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeInOutCubic: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2, easeOutBack: back };
  // clamped easing by name
  function ease(t, kind) { return cl((EZ[kind || MO.ease] || EZ.easeOutCubic)(cl(t))); }
  // linear progress of an element starting at frame at
  const prog = (f, at, dur) => cl((f - at) / Math.max(1, dur));
  // eased (cubic) progress for alpha / growth
  const reveal = (f, at, dur) => ease(prog(f, at, dur), 'easeOutCubic');
  // elastic pop scale 0.6 -> 1 with overshoot
  const pop = t => 0.6 + 0.4 * back(t);
  // +-2% breathing scale for settled shapes
  const breathe = (f, ph) => 1 + 0.02 * Math.sin((f || 0) * 0.105 + (ph || 0));
  // frame of a beat word in the current scene
  function beat(word) { const b = (T.sceneBeats || []).find(x => x && x.word === word && x.frame != null); return b ? b.frame : null; }
  // beat frame minus lead, or fallback
  function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - (MO.beat_lead_frames || 4)); }
  // scene entrance alpha
  const enter = f => ease(prog(f, 0, TR.in_frames || 10), 'easeOutCubic');
  // scene exit alpha
  const exit = (f, n) => cl((n - 1 - f) / Math.max(1, (TR.out_frames || 10) - 1));
  // seeded PRNG (mulberry32)
  function rand(seed) { let a = (seed | 0) || 1; return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  const px = (kind, H) => typeof kind === 'number' ? kind : (H || T.H || 1080) * (TY[kind] || TY.label);
  // css font string for a type kind or px size
  function font(kind, weight, H) { return (weight || (kind === 'title' ? 'bold' : 'normal')) + ' ' + Math.round(px(kind, H)) + 'px ' + fam; }
  // usable box above the caption zone
  function safe(ctx) { const W = ctx.canvas.width, H = ctx.canvas.height, x0 = W * SF.margin_x, y0 = H * SF.margin_top, x1 = W - x0, y1 = H * (1 - SF.caption_bottom); return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 }; }
  // darken a #rrggbb colour
  function shade(c, a) { const m = /^#([0-9a-f]{6})$/i.exec(c || ''); if (!m) return c; const v = parseInt(m[1], 16), k = 1 - (a == null ? .22 : a), ch = s => Math.round(((v >> s) & 255) * k); return 'rgb(' + ch(16) + ',' + ch(8) + ',' + ch(0) + ')'; }
  const CJK = '\u2E80-\u9FFF\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFFEF', RE = new RegExp('[' + CJK + ']|[^\\s' + CJK + ']+\\s*|\\s+', 'g');
  // wrap text with the current font: CJK per char, latin per word
  function wrap(ctx, text, maxW) {
    const out = [];
    String(text == null ? '' : text).split('\n').forEach(par => {
      const toks = par.match(RE) || ['']; let line = '';
      for (const tk of toks) {
        if (ctx.measureText(line + tk).width <= maxW) { line += tk; continue; }
        if (line) { out.push(line); line = ''; }
        if (ctx.measureText(tk).width <= maxW) { line = tk; continue; }
        for (const ch of tk) { if (line && ctx.measureText(line + ch).width > maxW) { out.push(line); line = ''; } line += ch; }
      }
      out.push(line);
    });
    return out;
  }
  // rounded rect path
  function rr(ctx, x, y, w, h, r) { r = Math.max(0, Math.min(r, w / 2, h / 2)); ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); }
  // flat rounded fill with darker bottom band
  function block(ctx, x, y, w, h, fill, r, band) { ctx.save(); rr(ctx, x, y, w, h, r); ctx.fillStyle = fill; ctx.fill(); if (band > 0) { ctx.clip(); ctx.fillStyle = shade(fill); ctx.fillRect(x, y + h - band, w, band); } ctx.restore(); }
  // flat circle with darker bottom band
  function disc(ctx, cx, cy, r, c) { ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, r, 0, TAU); ctx.fillStyle = c; ctx.fill(); ctx.clip(); ctx.fillStyle = shade(c); ctx.fillRect(cx - r, cy + r * .64, 2 * r, r * .4); ctx.restore(); }
  // apply alpha + pop scale (+ opts.s) about a centre; false if invisible
  function pose(ctx, cx, cy, o) { const t = o.t == null ? 1 : cl(o.t), a = cl((o.alpha == null ? 1 : o.alpha) * cl(t * 2.5)); ctx.globalAlpha *= a; const s = (o.t == null ? 1 : pop(t)) * (o.s || 1); ctx.translate(cx, cy); ctx.scale(s, s); ctx.translate(-cx, -cy); return a > 0.001; }
  // run fn inside the scene exit (fade + scale 0.95)
  function stage(ctx, f, n, fn) { const e = exit(f, n); if (e <= 0) return; const W = ctx.canvas.width, H = ctx.canvas.height, s = .95 + .05 * e; ctx.save(); ctx.globalAlpha *= e; ctx.translate(W / 2, H / 2); ctx.scale(s, s); ctx.translate(-W / 2, -H / 2); fn(); ctx.restore(); }
  // scene heading with accent bar and subtitle
  function title(ctx, text, o) {
    o = o || {}; const s = safe(ctx), H = ctx.canvas.height, c = o.align === 'center', ts = px('title', H), ss = px('subtitle', H);
    ctx.save(); ctx.font = font('title', 'bold', H);
    const tl = wrap(ctx, text, s.w), tw = Math.max(0, ...tl.map(l => ctx.measureText(l).width));
    let sl = [], sw = 0; if (o.sub) { ctx.font = font('subtitle', 'normal', H); sl = wrap(ctx, o.sub, s.w); sw = Math.max(0, ...sl.map(l => ctx.measureText(l).width)); }
    const w = Math.max(tw, sw), barY = s.y0 + tl.length * ts * 1.2 + ts * .12, h = barY - s.y0 + ts * .14 + (sl.length ? ts * .3 + sl.length * ss * 1.3 : 0);
    const x = c ? ctx.canvas.width / 2 : s.x0, bx = c ? x - w / 2 : x;
    if (pose(ctx, bx + w / 2, s.y0 + h / 2, { t: o.f == null ? null : prog(o.f, 0, (TR.in_frames || 10) * 1.4), alpha: o.alpha })) {
      ctx.textAlign = c ? 'center' : 'left'; ctx.textBaseline = 'top'; ctx.fillStyle = o.color || T.ink; ctx.font = font('title', 'bold', H);
      tl.forEach((l, i) => ctx.fillText(l, x, s.y0 + i * ts * 1.2));
      const bw = ts * 1.4; ctx.fillStyle = T.accent; rr(ctx, c ? x - bw / 2 : x, barY, bw, ts * .14, ts * .07); ctx.fill();
      ctx.font = font('subtitle', 'normal', H); ctx.fillStyle = T.dim; sl.forEach((l, i) => ctx.fillText(l, x, barY + ts * .44 + i * ss * 1.3));
    }
    ctx.restore(); return { x: bx, y: s.y0, w, h };
  }
  // text in a measured flat rounded panel
  function panel(ctx, text, x, y, o) {
    o = o || {}; ctx.save(); const H = ctx.canvas.height, size = Math.max(H * .03, px(o.size || 'label', H));
    ctx.font = font(size, o.weight || 'normal', H);
    const pad = o.pad == null ? size * .6 : o.pad, maxW = o.maxW || safe(ctx).w, inner = Math.max(size, maxW - 2 * pad);
    let lines = []; (Array.isArray(text) ? text : [text]).forEach(t => { lines = lines.concat(wrap(ctx, t, inner)); });
    const tw = Math.max(0, ...lines.map(l => ctx.measureText(l).width)), lh = size * 1.3;
    const w = Math.min(maxW, Math.max(o.minW || 0, tw + 2 * pad)), h = lines.length * lh + 2 * pad;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y, rad = o.radius == null ? size * .5 : o.radius;
    if (pose(ctx, bx + w / 2, by + h / 2, o)) {
      const fill = o.fill || '#2d4180'; block(ctx, bx, by, w, h, fill, rad, Math.min(h * .18, pad * .7));
      if (o.stroke) { rr(ctx, bx, by, w, h, rad); ctx.strokeStyle = o.stroke; ctx.lineWidth = size * .08; ctx.stroke(); }
      const al = o.align || 'left'; ctx.textAlign = al; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
      const tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
      lines.forEach((l, i) => ctx.fillText(l, tx, by + pad + lh * (i + .5) - size * .05));
    }
    ctx.restore(); return { x: bx, y: by, w, h };
  }
  // short text without a panel
  function label(ctx, text, x, y, o) {
    o = o || {}; ctx.save(); const H = ctx.canvas.height, kind = o.size || 'label', s = String(text == null ? '' : text);
    ctx.font = font(kind, o.weight || 'normal', H); ctx.textAlign = o.align || 'left'; ctx.textBaseline = o.baseline || 'middle';
    const w = ctx.measureText(s).width, h = px(kind, H) * 1.2, a = ctx.textAlign;
    const bx = a === 'center' ? x - w / 2 : (a === 'right' || a === 'end') ? x - w : x, b = ctx.textBaseline, by = b === 'middle' ? y - h / 2 : (b === 'top' || b === 'hanging') ? y : y - h * .8;
    if (pose(ctx, bx + w / 2, by + h / 2, o)) { ctx.fillStyle = o.color || T.ink; ctx.fillText(s, x, y); }
    ctx.restore(); return { x: bx, y: by, w, h };
  }
  // thick round arrow drawn up to opts.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t); if (t <= 0) return; const H = ctx.canvas.height; ctx.save();
    const lw = o.width || H * .008, hd = o.head || lw * 3.2, dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L, ex = x1 + dx * t, ey = y1 + dy * t, hl = Math.min(hd, L * t);
    ctx.globalAlpha *= o.alpha == null ? 1 : cl(o.alpha); ctx.strokeStyle = ctx.fillStyle = o.color || T.dim; ctx.lineWidth = lw; ctx.lineCap = 'round';
    if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [lw * 2, lw * 2]);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex - ux * hl * .8, ey - uy * hl * .8); ctx.stroke(); ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(ex, ey); ctx.lineTo(ex - ux * hl - uy * hl * .7, ey - uy * hl + ux * hl * .7); ctx.lineTo(ex - ux * hl + uy * hl * .7, ey - uy * hl - ux * hl * .7); ctx.closePath(); ctx.fill();
    ctx.restore();
  }
  // pill tag with short text
  function chip(ctx, cx, cy, size, o) {
    o = o || {}; ctx.save(); const H = ctx.canvas.height, z = Math.max(H * .03, px(size || 'label', H)); ctx.font = font(z, 'bold', H);
    const tx = String(o.text == null ? '' : o.text), h = z * 1.7, w = ctx.measureText(tx).width + z * 1.6;
    if (pose(ctx, cx, cy, o)) { block(ctx, cx - w / 2, cy - h / 2, w, h, o.color || T.accent, h / 2, h * .18); ctx.fillStyle = o.textColor || T.bg; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(tx, cx, cy - h * .06); }
    ctx.restore(); return { x: cx - w / 2, y: cy - h / 2, w, h };
  }
  // round node with a number or 1-2 characters
  function node(ctx, cx, cy, r, o) {
    o = o || {}; ctx.save(); const H = ctx.canvas.height;
    if (pose(ctx, cx, cy, o)) {
      disc(ctx, cx, cy, r, o.color || T.accent); const tx = String(o.text == null ? '' : o.text); let z = r * .95; ctx.font = font(z, 'bold', H);
      const m = ctx.measureText(tx).width; if (m > r * 1.5) { z *= r * 1.5 / m; ctx.font = font(z, 'bold', H); }
      ctx.fillStyle = o.textColor || T.bg; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(tx, cx, cy - r * .06);
    }
    ctx.restore(); return { x: cx - r, y: cy - r, w: 2 * r, h: 2 * r };
  }
  // huge counting number centred on y
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; ctx.save(); const H = ctx.canvas.height, z = px(size || H * .2, H), c = o.c == null ? (o.t == null ? 1 : cl(o.t)) : cl(o.c), from = o.from || 0, to = o.to == null ? 0 : o.to;
    const s = (o.prefix || '') + (from + (to - from) * ease(c, 'easeOutCubic')).toFixed(o.decimals || 0) + (o.suffix || '');
    ctx.font = font(z, 'bold', H); const w = ctx.measureText(s).width, al = o.align || 'center', bx = al === 'center' ? x - w / 2 : al === 'right' ? x - w : x;
    if (pose(ctx, bx + w / 2, y, o)) { ctx.textAlign = al; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.accent; ctx.fillText(s, x, y); }
    ctx.restore(); return { x: bx, y: y - z * .6, w, h: z * 1.2 };
  }
  // simple round face character
  function face(ctx, cx, cy, r, o) {
    o = o || {}; ctx.save();
    if (pose(ctx, cx, cy, o)) {
      disc(ctx, cx, cy, r, o.color || T.accent); ctx.fillStyle = ctx.strokeStyle = T.bg; const eh = r * .13 * (1 - cl(o.blink) * .85), my = cy + r * .28;
      [-1, 1].forEach(d => { ctx.beginPath(); ctx.ellipse(cx + d * r * .33, cy - r * .15, r * .11, Math.max(1, eh), 0, 0, TAU); ctx.fill(); });
      ctx.lineWidth = r * .1; ctx.lineCap = 'round'; ctx.beginPath(); const m = o.mood || 'happy';
      if (m === 'happy') ctx.arc(cx, my - r * .12, r * .3, Math.PI * .2, Math.PI * .8); else if (m === 'sad') ctx.arc(cx, my + r * .22, r * .28, Math.PI * 1.2, Math.PI * 1.8); else { ctx.moveTo(cx - r * .22, my); ctx.lineTo(cx + r * .22, my); }
      ctx.stroke(); ctx.fillStyle = 'rgba(255,107,107,0.45)';
      [-1, 1].forEach(d => { ctx.beginPath(); ctx.arc(cx + d * r * .55, cy + r * .12, r * .1, 0, TAU); ctx.fill(); });
    }
    ctx.restore(); return { x: cx - r, y: cy - r, w: 2 * r, h: 2 * r };
  }
  // stroke a polyline up to fraction q
  function poly(ctx, P, q) {
    const L = []; let tot = 0; for (let i = 1; i < P.length; i++) { L.push(Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1])); tot += L[i - 1]; }
    let d = q * tot; ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]);
    for (let i = 1; i < P.length && d > 0; i++) { const u = Math.min(1, d / L[i - 1]); ctx.lineTo(P[i - 1][0] + (P[i][0] - P[i - 1][0]) * u, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * u); d -= L[i - 1]; }
    ctx.stroke();
  }
  // round badge with check / cross / star
  function mark(ctx, cx, cy, size, o) {
    o = o || {}; ctx.save(); const r = size / 2, k = o.kind || 'check';
    if (pose(ctx, cx, cy, o)) {
      disc(ctx, cx, cy, r, o.color || (k === 'cross' ? '#ff6b6b' : k === 'star' ? T.accent : T.accent2));
      ctx.fillStyle = ctx.strokeStyle = T.ink; ctx.lineWidth = r * .18; ctx.lineCap = ctx.lineJoin = 'round'; const q = o.t == null ? 1 : cl(o.t * 1.6 - .3);
      if (k === 'star') { ctx.beginPath(); for (let i = 0; i < 10; i++) { const a = -Math.PI / 2 + i * Math.PI / 5, d = (i % 2 ? .24 : .55) * r * q; ctx.lineTo(cx + Math.cos(a) * d, cy + Math.sin(a) * d); } ctx.closePath(); ctx.fill(); }
      else if (k === 'cross') { const d = r * .32; poly(ctx, [[cx - d, cy - d], [cx + d, cy + d]], q); poly(ctx, [[cx + d, cy - d], [cx - d, cy + d]], q); }
      else poly(ctx, [[cx - r * .38, cy], [cx - r * .12, cy + r * .26], [cx + r * .4, cy - r * .26]], q);
    }
    ctx.restore(); return { x: cx - r, y: cy - r, w: size, h: size };
  }
  // rounded progress bar / column filled to share*t
  function meter(ctx, x, y, w, h, o) {
    o = o || {}; ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : cl(o.alpha);
    const v = cl(o.share) * ease(o.t == null ? 1 : o.t, 'easeOutCubic'), r = Math.min(w, h) / 2, c = o.color || T.accent;
    block(ctx, x, y, w, h, o.rest || 'rgba(255,255,255,0.12)', r, 0);
    if (v > 0) { if (o.vertical) { const fh = Math.max(2 * r, h * v); block(ctx, x, y + h - fh, w, fh, c, r, Math.min(fh * .18, w * .3)); } else block(ctx, x, y, Math.max(2 * r, w * v), h, c, r, h * .18); }
    ctx.restore(); return { x, y, w, h };
  }
  return { title, panel, label, arrow, ease, reveal, prog, pop, breathe, beat, beatAt, enter, exit, stage, rand, wrap, font, safe, shade, chip, node, bigNumber, face, mark, meter };
}

// helpers of the style preset (kit_extras), merged by code
function __presetKit(T) {

  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  // flat rounded block with a darker bottom band (only shading); o {color, shade, r, t}
  function flatBlock(ctx, x, y, w, h, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1.2, o.t));
    if (t <= 0) return; const rr = o.r == null ? Math.min(w, h) * 0.18 : o.r; ctx.save();
    ctx.translate(x + w / 2, y + h / 2); ctx.scale(t, t); ctx.translate(-w / 2, -h / 2);
    ctx.beginPath(); ctx.roundRect(0, 0, w, h, rr); ctx.fillStyle = o.color || T.accent; ctx.fill(); ctx.clip();
    ctx.fillStyle = o.shade || 'rgba(0,0,0,0.18)'; ctx.fillRect(0, h * 0.82, w, h * 0.18); ctx.restore(); }
  // donut chart: share 0..1 of the ring drawn up to t; o {color, rest, width, t}
  function donut(ctx, cx, cy, rad, share, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    const w = o.width || rad * 0.36; ctx.save(); ctx.lineWidth = w; ctx.lineCap = 'butt';
    ctx.strokeStyle = o.rest || 'rgba(255,255,255,0.14)'; ctx.beginPath(); ctx.arc(cx, cy, rad, 0, Math.PI * 2); ctx.stroke();
    ctx.strokeStyle = o.color || T.accent; ctx.beginPath(); ctx.arc(cx, cy, rad, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * share * t); ctx.stroke();
    ctx.restore(); }
  // navy backdrop: lighter radial centre + faint dots
  function flatBackdrop(ctx, W, H, seed) { const r = rng(seed || 4); ctx.save();
    const g = ctx.createRadialGradient(W / 2, H * 0.45, 0, W / 2, H * 0.45, Math.max(W, H) * 0.7);
    g.addColorStop(0, 'rgba(255,255,255,0.07)'); g.addColorStop(1, 'rgba(255,255,255,0)'); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = '#ffffff'; for (let i = 0; i < 60; i++) { ctx.globalAlpha = 0.05 + r() * 0.12; ctx.beginPath(); ctx.arc(r() * W, r() * H, 1 + r() * 2, 0, 6.29); ctx.fill(); }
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
  return { rng, flatBlock, donut, flatBackdrop: __memoBg(flatBackdrop) };
}

function makeKit(T) {
  // preset-extras: flat-infographic (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
