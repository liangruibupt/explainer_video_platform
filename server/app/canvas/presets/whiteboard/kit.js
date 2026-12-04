function makeKit(T) {
  function __baseKit(T) {
  const S = T.style || {}, TY = S.type || {title: .064, subtitle: .045, label: .034, small: .028};
  const SF = S.safe || {caption_bottom: .16, margin_x: .06, margin_top: .07};
  const TR = S.transition || {in_frames: 10, out_frames: 10}, MO = S.motion || {};
  const LW = (S.stroke && S.stroke.width) || .0037, WOB = (S.stroke && S.stroke.wobble_px) || 1.6;
  // clamp to 0..1
  const cl = v => (v !== v || v < 0) ? 0 : v > 1 ? 1 : v;
  const EZ = {linear: t => t, easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeInOutCubic: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2, easeOutQuad: t => 1 - (1 - t) * (1 - t), easeInCubic: t => t * t * t};
  // easing with clamped input and output
  function ease(t, kind) { t = cl(t); if (t <= 0) return 0; if (t >= 1) return 1; return cl((EZ[kind || MO.ease] || EZ.easeOutCubic)(t)); }
  // eased progress from frame at over dur frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 1)); }
  // frame of a beat word in the current scene
  function beat(word) {
    const B = (T.sceneBeats || []).filter(b => b && b.frame != null && isFinite(b.frame));
    const w = String(word), b = B.find(b => b.word === w) || B.find(b => b.word && (String(b.word).includes(w) || w.includes(String(b.word))));
    return b ? b.frame : null;
  }
  // beat frame minus lead, or fallback
  function beatAt(word, fallback) { const b = beat(word); return b == null ? fallback : Math.max(0, b - (MO.beat_lead_frames || 4)); }
  // scene entrance alpha
  function enter(f) { return ease(f / Math.max(1, TR.in_frames || 10)); }
  // scene exit alpha
  function exit(f, n) { const o = Math.max(2, TR.out_frames || 10); return cl((n - 1 - f) / (o - 1)); }
  // seeded PRNG (mulberry32)
  function rand(seed) { let a = (seed >>> 0) || 1; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  const Hc = ctx => ctx.canvas.height;
  const px = (kind, H) => typeof kind === 'number' ? kind : H * (TY[kind] || TY.label);
  // css font string for a type kind or px size
  function font(kind, weight, H) { return (weight || 700) + ' ' + Math.round(px(kind, H || T.H || 1080)) + 'px ' + T.font; }
  // usable box above the caption zone
  function safe(ctx) {
    const W = ctx.canvas.width, H = Hc(ctx), x0 = W * SF.margin_x, y0 = H * SF.margin_top, y1 = H * (1 - SF.caption_bottom) - H * .02;
    return {x0, y0, x1: W - x0, y1, w: W - 2 * x0, h: y1 - y0};
  }
  // wrap with current ctx.font: CJK per char, latin per word, \n breaks
  function wrap(ctx, text, maxW) {
    const out = [], re = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]|[^\s\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]+|\s+/g;
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      (par.match(re) || ['']).forEach(tk => {
        if (ctx.measureText(line + tk).width <= maxW) { line += tk; return; }
        if (/^\s+$/.test(tk)) { out.push(line); line = ''; return; }
        if (line.trim()) out.push(line.replace(/\s+$/, ''));
        line = '';
        if (ctx.measureText(tk).width <= maxW) { line = tk; return; }
        for (const ch of tk) { if (line && ctx.measureText(line + ch).width > maxW) { out.push(line); line = ''; } line += ch; }
      });
      out.push(line.replace(/\s+$/, ''));
    });
    return out;
  }
  // fixed pseudo-noise in -0.5..0.5
  function nz(s, i) { const x = Math.sin(s * 12.9898 + i * 78.233) * 43758.5453; return x - Math.floor(x) - .5; }
  // marker polyline with stable wobble drawn to t; returns pen tip
  function penPath(ctx, pts, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t); if (t <= 0 || !pts || pts.length < 2) return;
    const wob = o.wobble == null ? WOB : o.wobble, sd = o.seed || 1, P = [pts[0]];
    for (let k = 1; k < pts.length; k++) {
      const a = pts[k - 1], p = pts[k], dx = p[0] - a[0], dy = p[1] - a[1], L = Math.hypot(dx, dy) || 1, m = Math.max(1, Math.round(L / 28));
      for (let j = 1; j <= m; j++) { const u = j / m, e = j === m ? 0 : wob * 2 * nz(sd, k * 31 + j); P.push([a[0] + dx * u - dy / L * e, a[1] + dy * u + dx / L * e]); }
    }
    const seg = []; let tot = 0;
    for (let i = 1; i < P.length; i++) { const l = Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]); seg.push(l); tot += l; }
    let rem = tot * t, end = P[0];
    ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha;
    ctx.strokeStyle = o.color || T.ink; ctx.lineWidth = o.width || Hc(ctx) * LW; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    if (o.dash) ctx.setLineDash(o.dash);
    ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]);
    for (let i = 1; i < P.length && rem > 0; i++) {
      const l = seg[i - 1];
      if (l <= rem) { end = P[i]; rem -= l; } else { const u = rem / l; end = [P[i - 1][0] + (P[i][0] - P[i - 1][0]) * u, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * u]; rem = 0; }
      ctx.lineTo(end[0], end[1]);
    }
    ctx.stroke(); ctx.restore(); return end;
  }
  // ellipse/spiral points
  function ell(cx, cy, rx, ry, a0, turn, n, grow) { const P = []; for (let i = 0; i <= n; i++) { const u = i / n, a = a0 + turn * u, g = 1 + (grow || 0) * u; P.push([cx + Math.cos(a) * rx * g, cy + Math.sin(a) * ry * g]); } return P; }
  // hand-drawn rectangle points with overshoot
  function boxPts(x, y, w, h, s) { const j = k => nz(s, k) * 6; return [[x + j(1), y + j(2)], [x + w + 3 + j(3), y + j(4)], [x + w + j(5), y + h + j(6)], [x + j(7), y + h + j(8)], [x + 2 + j(9), y - 4 + j(10)]]; }
  // fill text with a left-to-right wipe
  function wtext(ctx, s, x, y, t, w) {
    if (t <= 0) return; if (t >= 1) { ctx.fillText(s, x, y); return; }
    const a = ctx.textAlign, l = a === 'center' ? x - w / 2 : (a === 'right' || a === 'end') ? x - w : x;
    ctx.save(); ctx.beginPath(); ctx.rect(l - 4, -1e5, (w + 8) * t, 2e5); ctx.clip(); ctx.fillText(s, x, y); ctx.restore();
  }
  // one short text without a panel
  function label(ctx, text, x, y, o) {
    o = o || {}; const H = Hc(ctx), sz = px(o.size || 'label', H), a = o.align || 'left', b = o.baseline || 'middle', s = String(text == null ? '' : text);
    ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha;
    ctx.font = font(sz, o.weight, H); ctx.textAlign = a; ctx.textBaseline = b; ctx.fillStyle = o.color || T.ink;
    const w = ctx.measureText(s).width; wtext(ctx, s, x, y, o.t == null ? 1 : cl(o.t), w); ctx.restore();
    return {x: a === 'center' ? x - w / 2 : a === 'right' ? x - w : x, y: b === 'middle' ? y - sz * .6 : b === 'top' ? y : y - sz, w, h: sz * 1.2};
  }
  // wrapped text inside a hand-drawn box sized from measureText
  function panel(ctx, text, x, y, o) {
    o = o || {}; const H = Hc(ctx), sz = px(o.size || 'label', H), pad = o.pad == null ? sz * .6 : o.pad, t = o.t == null ? 1 : cl(o.t);
    const maxW = Math.min(o.maxW || safe(ctx).w, ctx.canvas.width), sd = o.seed || Math.round(x * 7 + y * 13);
    ctx.save(); ctx.globalAlpha *= o.alpha == null ? 1 : o.alpha; ctx.font = font(sz, o.weight, H);
    let L = []; (Array.isArray(text) ? text : [text]).forEach(s => { L = L.concat(wrap(ctx, String(s), Math.max(1, maxW - 2 * pad))); });
    let tw = 0; L.forEach(s => { tw = Math.max(tw, ctx.measureText(s).width); });
    const lh = sz * 1.32, py = pad * .8, w = Math.min(maxW, Math.max(o.minW || 0, tw + 2 * pad)), h = L.length * lh + 2 * py;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    if (o.fill && t > 0) { ctx.fillStyle = o.fill; ctx.fillRect(bx, by, w, h); }
    if (o.stroke !== false) penPath(ctx, boxPts(bx, by, w, h, sd), {t: cl(t / .6), color: o.stroke || T.ink, width: H * LW * .85, seed: sd});
    const al = o.align || 'left', tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad, tt = cl((t - .25) / .75);
    ctx.textAlign = al; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
    L.forEach((s, i) => wtext(ctx, s, tx, by + py + lh * (i + .5), tt, ctx.measureText(s).width));
    ctx.restore(); return {x: bx, y: by, w, h};
  }
  // hand-drawn straight arrow drawn to t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t); if (t <= 0) return;
    const H = Hc(ctx), c = o.color || T.ink, lw = o.width || H * LW, hd = o.head || H * .024, sd = o.seed || Math.round(x1 + y2 * 3);
    const e = penPath(ctx, [[x1, y1], [x2, y2]], {t, color: c, width: lw, seed: sd, dash: o.dash, wobble: 1.2}); if (!e) return;
    const a = Math.atan2(y2 - y1, x2 - x1), k = hd * Math.min(1, t * 2.5);
    [.5, -.5].forEach((d, i) => penPath(ctx, [[e[0] - Math.cos(a + d) * k, e[1] - Math.sin(a + d) * k], e], {color: c, width: lw, seed: sd + i + 1, wobble: .5}));
  }
  // scene heading at the top-left safe margin, marker-drawn entrance
  function title(ctx, text, o) {
    o = o || {}; const sf = safe(ctx), H = Hc(ctx), f = o.f, a = o.align || 'left', sz = px('title', H);
    const x = a === 'center' ? (sf.x0 + sf.x1) / 2 : sf.x0, R = (at, d) => f == null ? 1 : reveal(f, at, d);
    ctx.save(); ctx.globalAlpha *= f == null ? 1 : enter(f);
    const r = label(ctx, text, x, sf.y0 + sz * .55, {size: sz, weight: 800, color: o.color || T.ink, align: a, t: R(0, 18)});
    penPath(ctx, [[r.x, r.y + r.h + 6], [r.x + r.w * 1.02, r.y + r.h + 3]], {t: R(8, 16), width: H * LW, seed: 7});
    let h = r.h + 10, w = r.w;
    if (o.sub) { const s = label(ctx, o.sub, x, r.y + r.h + 18 + px('subtitle', H) * .6, {size: 'subtitle', weight: 500, color: T.dim, align: a, t: R(10, 18)}); h = s.y + s.h - r.y; w = Math.max(w, s.w); }
    ctx.restore(); return {x: a === 'center' ? x - w / 2 : r.x, y: r.y, w, h};
  }
  // faint eraser ghosts on the board
  function board(ctx, o) {
    o = o || {}; const W = ctx.canvas.width, H = Hc(ctx), r = rand(o.seed || 3);
    ctx.save(); const base = ctx.globalAlpha * (o.alpha == null ? 1 : o.alpha); ctx.fillStyle = T.dim;
    for (let i = 0; i < 3; i++) {
      const cx = W * (.12 + .76 * r()), cy = H * (.15 + .55 * r()), rx = W * (.07 + .07 * r()), ry = H * (.04 + .05 * r());
      ctx.globalAlpha = base * (.025 + .01 * r()); ctx.beginPath(); ctx.ellipse(cx, cy, rx, ry, (r() - .5) * .5, 0, Math.PI * 2); ctx.fill();
    }
    ctx.restore();
  }
  // red marker loop around a key point
  function circleMark(ctx, x, y, w, h, o) {
    o = o || {}; const sd = o.seed || 11;
    penPath(ctx, ell(x, y, w / 2, h / 2, -2.3 + nz(sd, 1), Math.PI * 2.12, 64, .07), {t: o.t, color: o.color || T.accent, width: o.width || Hc(ctx) * LW * 1.25, seed: sd, alpha: o.alpha, wobble: .8});
  }
  // red marker underline, optional double stroke
  function underlineMark(ctx, x, y, w, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t), sd = o.seed || 13, st = {color: o.color || T.accent, width: o.width || Hc(ctx) * LW * 1.15, seed: sd, alpha: o.alpha};
    penPath(ctx, [[x, y + 2], [x + w * .5, y], [x + w, y - 3]], Object.assign({t: o.double ? cl(t * 1.6) : t}, st));
    if (o.double) penPath(ctx, [[x + w * .06, y + 11], [x + w * .96, y + 7]], Object.assign({}, st, {t: cl(t * 1.6 - .6), seed: sd + 5}));
  }
  // numbered hand-drawn circle; active = accent
  function stepMarker(ctx, x, y, r, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t), H = Hc(ctx), c = o.color || (o.active ? T.accent : T.ink), sd = o.seed || Math.round(x + y);
    penPath(ctx, ell(x, y, r, r, -1.9, Math.PI * 2.08, 40, .04), {t: cl(t / .7), color: c, width: H * LW * (o.active ? 1.4 : 1), seed: sd, alpha: o.alpha, wobble: .6});
    if (o.n != null) label(ctx, o.n, x, y + r * .04, {size: Math.max(r * 1.05, H * .03), weight: 800, color: c, align: 'center', alpha: (o.alpha == null ? 1 : o.alpha) * cl((t - .4) / .4)});
  }
  // big counting number (blue by default)
  function bigNumber(ctx, x, y, size, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t), from = o.from == null ? (o.value || 0) : o.from, v = from + ((o.value || 0) - from) * t;
    const s = (o.prefix || '') + v.toFixed(o.decimals || 0) + (o.suffix || '');
    return label(ctx, s, x, y, {size: size || Hc(ctx) * .16, weight: 800, color: o.color || T.accent2, align: o.align || 'left', alpha: o.alpha, t: o.wipe});
  }
  // stick figure, feet at (x,y), drawn stroke by stroke
  function stickFigure(ctx, x, y, size, o) {
    o = o || {}; const t = o.t == null ? 1 : cl(o.t), s = size, sd = o.seed || 21, hr = s * .12, st = {color: o.color || T.ink, width: Hc(ctx) * LW, alpha: o.alpha, wobble: .6};
    const sy = y - s + 2 * hr, hip = y - s * .4, sh = y - s * .7, up = o.pose === 'wave';
    const parts = [ell(x, y - s + hr, hr, hr, -1.6, Math.PI * 2.05, 28), [[x, sy], [x, hip]], [[x - s * .25, sh + s * .16], [x, sh], up ? [x + s * .22, sh - s * .22] : [x + s * .25, sh + s * .16]], [[x - s * .18, y], [x, hip], [x + s * .18, y]]];
    parts.forEach((p, i) => penPath(ctx, p, Object.assign({t: cl(t * 4 - i), seed: sd + i}, st)));
  }
  // hand-written check mark
  function tick(ctx, x, y, size, o) {
    o = o || {}; const s = size;
    penPath(ctx, [[x - s * .5, y], [x - s * .15, y + s * .35], [x + s * .55, y - s * .45]], {t: o.t, color: o.color || T.ink, width: o.width || Hc(ctx) * LW * 1.2, seed: o.seed || 31, alpha: o.alpha, wobble: .5});
  }
  return {title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, penPath, board, circleMark, underlineMark, stepMarker, bigNumber, stickFigure, tick};
  }
  // preset kit_extras merged by build_kits (whiteboard; the preset wins on a name clash)
  function __presetKit(T) {

    // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
    function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
      return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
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
    // hand-drawn rectangle (4 wobbly sides, slight overshoot), drawn up to t; o {t, color, width, seed}
    function markerBox(ctx, x, y, w, h, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
      const ov = Math.min(w, h) * 0.04, s = o.seed || 21;
      const sides = [[[x - ov, y], [x + w + ov, y]], [[x + w, y - ov], [x + w, y + h + ov]], [[x + w + ov, y + h], [x - ov, y + h]], [[x, y + h + ov], [x, y - ov]]];
      sides.forEach((p, i) => { const u = Math.max(0, Math.min(1, t * 4 - i)); if (u > 0) wobblyLine(ctx, p, {t: u, color: o.color, width: o.width || 3, wobble: o.wobble == null ? 1.2 : o.wobble, seed: s + i}); }); }
    // marker line alias with whiteboard defaults (black, 3 px, small wobble)
    function markerLine(ctx, pts, o) { o = o || {}; wobblyLine(ctx, pts, {t: o.t, color: o.color || T.ink, width: o.width || 3, wobble: o.wobble == null ? 1.2 : o.wobble, seed: o.seed}); }
    return { rng, wobblyLine, markerBox, markerLine };
  }
  return Object.assign({}, __baseKit(T), __presetKit(T));
}
