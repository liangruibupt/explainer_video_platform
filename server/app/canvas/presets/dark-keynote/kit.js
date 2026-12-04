function __modelKit(T) {
  var S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {}, PN = S.panel || {};
  var IN = TR.in_frames || 12, OUT = TR.out_frames || 10, RISE = TR.rise_px == null ? 20 : TR.rise_px;
  var LEAD = MO.beat_lead_frames == null ? 4 : MO.beat_lead_frames, STEP = MO.stagger_frames || 5;
  var FILL = PN.fill || '#151922', LINE = PN.stroke || '#262c38', RAD = PN.radius == null ? 8 : PN.radius, MUTED = PN.bar_muted || '#3a4253';
  var MONO = S.mono_font || '"Noto Sans Mono CJK SC","DejaVu Sans Mono",monospace';
  var CJ = '\u2E80-\u9FFF\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFFEF\u3000-\u303F';
  var TOK = new RegExp('[' + CJ + ']|[^\\s' + CJ + ']+|\\s+', 'g');
  // clamp to 0..1
  function cl(v) { return !(v > 0) ? 0 : v > 1 ? 1 : v; }
  // linear interpolation
  function lerp(a, b, t) { return a + (b - a) * cl(t); }
  // easing curves, clamped
  function ease(t, kind) {
    t = cl(t);
    switch (kind || MO.ease || 'easeOutCubic') {
      case 'linear': return t;
      case 'easeInCubic': return t * t * t;
      case 'easeInOutCubic': return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      case 'easeOutQuad': return 1 - (1 - t) * (1 - t);
      default: return 1 - Math.pow(1 - t, 3);
    }
  }
  // eased progress from frame at over dur frames
  function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 12)); }
  // staggered start frame
  function stagger(i, at, step) { return at + i * (step == null ? STEP : step); }
  // frame of a beat word in the current scene
  function beat(word, beats) {
    var b = beats || T.sceneBeats || [], i;
    for (i = 0; i < b.length; i++) if (b[i] && b[i].word === word && typeof b[i].frame === 'number') return b[i].frame;
    for (i = 0; i < b.length; i++) if (b[i] && b[i].word && typeof b[i].frame === 'number' && (String(b[i].word).indexOf(word) >= 0 || String(word).indexOf(b[i].word) >= 0)) return b[i].frame;
    return null;
  }
  // cue frame: beat minus lead, or fallback
  function beatAt(word, fb, beats) { var b = beat(word, beats); return b == null ? fb : Math.max(0, b - LEAD); }
  // scene entrance alpha
  function enter(f) { return ease(f / IN); }
  // scene exit alpha
  function exit(f, n) { return cl((n - 1 - f) / Math.max(1, OUT - 1)); }
  // combined scene alpha
  function sceneAlpha(f, n) { return enter(f) * exit(f, n); }
  // rise offset for entrance progress
  function rise(t) { return (1 - cl(t)) * RISE; }
  // seeded PRNG (mulberry32)
  function rand(seed) {
    var a = (seed >>> 0) || 1;
    return function () { a = (a + 0x6D2B79F5) | 0; var t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // font size in px
  function px(kind, H) { return typeof kind === 'number' ? kind : Math.round((H || T.H || 1080) * (TY[kind] || TY.label || 0.033)); }
  // css font string
  function font(kind, weight, H) { return (weight || 400) + ' ' + px(kind, H) + 'px ' + T.font; }
  // set ctx font
  function setF(ctx, sz, w, m) { ctx.font = (w || 400) + ' ' + Math.round(sz) + 'px ' + (m ? MONO + ',' + T.font : T.font); }
  // canvas height
  function hh(ctx) { return ctx.canvas.height; }
  // element alpha from opts.t and opts.alpha
  function oa(o) { return cl(o.alpha == null ? 1 : o.alpha) * (o.t == null ? 1 : cl(o.t)); }
  // element rise from opts.t
  function oy(o) { return o.t == null ? 0 : rise(o.t); }
  // tone colour
  function tone(o) { return o && o.tone === 'accent2' ? T.accent2 : o && o.tone && o.tone !== 'accent' ? o.tone : T.accent; }
  // usable box
  function safe(ctx) {
    var W = ctx.canvas.width, H = ctx.canvas.height, mx = W * (SF.margin_x || 0.06), mt = H * (SF.margin_top || 0.07);
    var y1 = H * (1 - (SF.caption_bottom || 0.16)) - H * 0.02;
    return { x0: mx, y0: mt, x1: W - mx, y1: y1, w: W - 2 * mx, h: y1 - mt };
  }
  // rounded rect path
  function roundRect(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r == null ? RAD : r, w / 2, h / 2));
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // wrap with current font: CJK per char, latin per word
  function wrap(ctx, text, maxW) {
    var out = [];
    String(text == null ? '' : text).split('\n').forEach(function (par) {
      var line = '', brk = false, toks = par.match(TOK) || [];
      function w(s) { return ctx.measureText(s.replace(/\s+$/, '')).width; }
      function push() { out.push(line.replace(/\s+$/, '')); line = ''; brk = true; }
      toks.forEach(function (tk) {
        if (/^\s+$/.test(tk) && !line && brk) return;
        if (w(line + tk) <= maxW) { line += tk; return; }
        if (line) push();
        if (w(tk) <= maxW) { line = tk; return; }
        Array.from(tk).forEach(function (c) { if (line && w(line + c) > maxW) push(); line += c; });
      });
      out.push(line.replace(/\s+$/, ''));
    });
    return out;
  }
  // text in a measured rounded panel
  function panel(ctx, text, x, y, o) {
    o = o || {}; var H = hh(ctx), sz = px(o.size || 'label', H), pad = o.pad == null ? Math.round(sz * 0.6) : o.pad;
    var maxW = o.maxW || safe(ctx).w, lh = sz * 1.35, lines = [], tw = 0;
    ctx.save(); setF(ctx, sz, o.weight, o.mono);
    [].concat(text).forEach(function (s) { lines = lines.concat(wrap(ctx, s, maxW - 2 * pad)); });
    lines.forEach(function (l) { tw = Math.max(tw, ctx.measureText(l).width); });
    var w = Math.min(maxW, Math.max(o.minW || 0, tw + 2 * pad)), h = Math.max(o.minH || 0, lines.length * lh + 2 * pad);
    if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
    y += oy(o); ctx.globalAlpha *= oa(o);
    roundRect(ctx, x, y, w, h, o.radius == null ? RAD : o.radius);
    ctx.fillStyle = o.fill || FILL; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = o.stroke || LINE; ctx.stroke();
    var al = o.align || 'left', tx = al === 'center' ? x + w / 2 : al === 'right' ? x + w - pad : x + pad, ty = y + (h - lines.length * lh) / 2;
    ctx.textAlign = al; ctx.textBaseline = 'middle'; ctx.fillStyle = o.color || T.ink;
    lines.forEach(function (l, i) { ctx.fillText(l, tx, ty + lh * (i + 0.5)); });
    ctx.restore(); return { x: x, y: y, w: w, h: h, lines: lines };
  }
  // single short text
  function label(ctx, text, x, y, o) {
    o = o || {}; var H = hh(ctx), sz = px(o.size || 'label', H), s = String(text == null ? '' : text);
    ctx.save(); setF(ctx, sz, o.weight, o.mono);
    if (o.maxW) while (ctx.measureText(s).width > o.maxW && sz > H * 0.03) { sz -= 1; setF(ctx, sz, o.weight, o.mono); }
    var w = ctx.measureText(s).width, al = o.align || 'left', bl = o.baseline || 'middle';
    y += oy(o); ctx.textAlign = al; ctx.textBaseline = bl; ctx.globalAlpha *= oa(o);
    ctx.fillStyle = o.color || T.ink; ctx.fillText(s, x, y); ctx.restore();
    var bx = al === 'center' ? x - w / 2 : (al === 'right' || al === 'end') ? x - w : x;
    var by = bl === 'top' ? y : bl === 'middle' ? y - sz / 2 : bl === 'bottom' ? y - sz : y - sz * 0.85;
    return { x: bx, y: by, w: w, h: sz };
  }
  // straight arrow drawn to progress t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {}; var t = cl(o.t == null ? 1 : o.t); if (t <= 0) return;
    var H = hh(ctx), dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1, ux = dx / L, uy = dy / L;
    var hd = Math.min(o.head == null ? H * 0.014 : o.head, L * t), ex = x1 + dx * t, ey = y1 + dy * t;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    ctx.strokeStyle = ctx.fillStyle = o.color || T.accent; ctx.lineWidth = o.width || 2; ctx.lineCap = 'round';
    ctx.setLineDash(o.dash === true ? [10, 8] : o.dash || []);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex - ux * hd * 0.8, ey - uy * hd * 0.8); ctx.stroke();
    if (hd > 0) {
      ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(ex, ey);
      ctx.lineTo(ex - ux * hd - uy * hd * 0.55, ey - uy * hd + ux * hd * 0.55);
      ctx.lineTo(ex - ux * hd + uy * hd * 0.55, ey - uy * hd - ux * hd * 0.55); ctx.closePath(); ctx.fill();
    }
    ctx.restore();
  }
  // scene heading with accent bar and optional subtitle
  function title(ctx, text, o) {
    o = o || {}; var s = safe(ctx), H = hh(ctx), W = ctx.canvas.width, sz = px('title', H), e = o.f == null ? 1 : enter(o.f);
    var a = e * (o.f != null && o.n ? exit(o.f, o.n) : 1) * cl(o.alpha == null ? 1 : o.alpha), al = o.align || 'left';
    var x = al === 'center' ? W / 2 : s.x0, y = s.y0 + rise(e);
    ctx.save(); ctx.globalAlpha *= a; ctx.textAlign = al; ctx.textBaseline = 'top'; setF(ctx, sz, 700);
    while (ctx.measureText(text).width > s.w && sz > H * 0.055) { sz -= 2; setF(ctx, sz, 700); }
    var w = ctx.measureText(text).width, yb = y + sz * 1.22, bw = H * 0.06 * e, h = sz * 1.22 + 4;
    ctx.fillStyle = o.color || T.ink; ctx.fillText(text, x, y);
    ctx.fillStyle = T.accent; ctx.fillRect(al === 'center' ? W / 2 - bw / 2 : x, yb, bw, Math.max(3, H * 0.004));
    if (o.sub) {
      var ss = px('subtitle', H); setF(ctx, ss, 400);
      while (ctx.measureText(o.sub).width > s.w && ss > H * 0.03) { ss -= 2; setF(ctx, ss, 400); }
      ctx.fillStyle = T.dim; ctx.fillText(o.sub, x, yb + ss * 0.6);
      w = Math.max(w, ctx.measureText(o.sub).width); h = yb + ss * 1.75 - y;
    }
    ctx.restore(); return { x: al === 'center' ? W / 2 - w / 2 : s.x0, y: s.y0, w: w, h: h };
  }
  // motif: fixed-size card with head and body
  function card(ctx, x, y, w, h, o) {
    o = o || {}; var H = hh(ctx), c = tone(o), act = !!o.active, pad = o.pad == null ? Math.round(H * 0.022) : o.pad;
    var hs = px(o.headSize || 'label', H), bs = px(o.bodySize || 'label', H), mn = Math.ceil(H * 0.03), tw = w - 2 * pad, hl, bl, th, gap;
    y += oy(o); ctx.save(); ctx.globalAlpha *= oa(o);
    roundRect(ctx, x, y, w, h, o.radius == null ? RAD : o.radius); ctx.fillStyle = o.fill || FILL; ctx.fill();
    ctx.lineWidth = 1; ctx.strokeStyle = act ? c : (o.stroke || LINE); ctx.stroke();
    if (act) { ctx.fillStyle = c; ctx.fillRect(x, y + RAD, 3, Math.max(0, h - 2 * RAD)); }
    for (;;) {
      setF(ctx, hs, 700); hl = o.head ? wrap(ctx, o.head, tw) : [];
      setF(ctx, bs, 400); bl = []; if (o.body) [].concat(o.body).forEach(function (s) { bl = bl.concat(wrap(ctx, s, tw)); });
      gap = hl.length && bl.length ? hs * 0.4 : 0; th = hl.length * hs * 1.3 + gap + bl.length * bs * 1.35;
      if (th <= h - 2 * pad || (hs <= mn && bs <= mn)) break;
      hs = Math.max(mn, hs - 2); bs = Math.max(mn, bs - 2);
    }
    var al = o.align || 'left', tx = al === 'center' ? x + w / 2 : x + pad, ty = o.valign === 'middle' ? y + (h - th) / 2 : y + pad;
    ctx.textAlign = al; ctx.textBaseline = 'top';
    setF(ctx, hs, 700); ctx.fillStyle = act ? c : (o.color || T.ink);
    hl.forEach(function (l, i) { ctx.fillText(l, tx, ty + i * hs * 1.3); });
    ty += hl.length * hs * 1.3 + gap; setF(ctx, bs, 400); ctx.fillStyle = o.bodyColor || T.dim;
    bl.forEach(function (l, i) { ctx.fillText(l, tx, ty + i * bs * 1.35); });
    ctx.restore(); return { x: x, y: y, w: w, h: h };
  }
  // motif: pill tag with a solid square dot
  function chip(ctx, text, x, y, o) {
    o = o || {}; var H = hh(ctx), sz = px(o.size || 'label', H), c = tone(o), act = !!o.active, s = String(text), w, h, d, ph;
    ctx.save();
    for (;;) {
      setF(ctx, sz, o.weight || 500); d = sz * 0.36; ph = sz * 0.8; h = sz * 1.8;
      w = ctx.measureText(s).width + ph * 2 + d + sz * 0.45;
      if (!o.maxW || w <= o.maxW || sz <= H * 0.03) break; sz -= 1;
    }
    if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
    y += oy(o); ctx.globalAlpha *= oa(o);
    roundRect(ctx, x, y, w, h, h / 2); ctx.fillStyle = FILL; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = act ? c : LINE; ctx.stroke();
    ctx.fillStyle = act ? c : T.dim; ctx.fillRect(x + ph, y + h / 2 - d / 2, d, d);
    ctx.fillStyle = o.color || T.ink; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText(s, x + ph + d + sz * 0.45, y + h / 2 + sz * 0.03);
    ctx.restore(); return { x: x, y: y, w: w, h: h };
  }
  // motif: round node with centred text and optional caption
  function node(ctx, x, y, r, o) {
    o = o || {}; var H = hh(ctx), c = tone(o), act = !!o.active, e = o.t == null ? 1 : ease(o.t), rr = r * (0.85 + 0.15 * e);
    ctx.save(); ctx.globalAlpha *= oa(o);
    ctx.beginPath(); ctx.arc(x, y, rr, 0, Math.PI * 2); ctx.fillStyle = act && o.filled ? c : FILL; ctx.fill();
    ctx.lineWidth = act ? 1.5 : 1; ctx.strokeStyle = act ? c : LINE; ctx.stroke();
    if (o.text != null) {
      var s = String(o.text), m = /^[\d.,%+\-]+$/.test(s), sz = o.size ? px(o.size, H) : rr * 0.8;
      setF(ctx, sz, 700, m); while (ctx.measureText(s).width > rr * 1.6 && sz > H * 0.03) { sz -= 1; setF(ctx, sz, 700, m); }
      ctx.fillStyle = act && o.filled ? T.bg : act ? c : T.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(s, x, y + sz * 0.03);
    }
    if (o.sub) label(ctx, o.sub, x, y + r + H * 0.014, { align: 'center', baseline: 'top', color: o.subColor || T.dim });
    ctx.restore(); return { x: x - r, y: y - r, w: 2 * r, h: 2 * r };
  }
  // motif: square numbered step badge
  function stepBadge(ctx, x, y, size, o) {
    o = o || {}; var st = o.state || 'todo', c = tone(o), s = size * (o.t == null ? 1 : 0.85 + 0.15 * ease(o.t));
    ctx.save(); ctx.globalAlpha *= oa(o);
    roundRect(ctx, x - s / 2, y - s / 2, s, s, Math.min(6, s * 0.15));
    ctx.fillStyle = st === 'active' ? c : FILL; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = st === 'todo' ? LINE : c; ctx.stroke();
    if (o.num != null) {
      setF(ctx, Math.max(size * 0.5, hh(ctx) * 0.03), 700, true); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = st === 'active' ? T.bg : st === 'done' ? c : T.dim; ctx.fillText(String(o.num), x, y + size * 0.02);
    }
    ctx.restore(); return { x: x - size / 2, y: y - size / 2, w: size, h: size };
  }
  // motif: monospaced counting big number
  function bigNumber(ctx, x, y, o) {
    o = o || {}; var H = hh(ctx), sz = o.size ? px(o.size, H) : Math.round(H * 0.16), fr = o.from || 0, to = o.to == null ? fr : o.to;
    var v = fr + (to - fr) * ease(o.t == null ? 1 : o.t), s = (o.prefix || '') + v.toFixed(o.decimals || 0), suf = o.suffix || '';
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha); ctx.textBaseline = 'alphabetic'; ctx.textAlign = 'left';
    setF(ctx, sz, 700, true); var w1 = ctx.measureText(s).width; setF(ctx, sz * 0.45, 700, true);
    var g = suf ? sz * 0.06 : 0, w = w1 + g + ctx.measureText(suf).width, al = o.align || 'left';
    var x0 = al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, bl = y + sz * 0.8;
    ctx.fillStyle = o.color || T.accent; setF(ctx, sz, 700, true); ctx.fillText(s, x0, bl);
    if (suf) { setF(ctx, sz * 0.45, 700, true); ctx.fillText(suf, x0 + w1 + g, bl); }
    ctx.restore(); return { x: x0, y: y, w: w, h: sz * 0.85, value: v };
  }
  // motif: bar chart with staggered growth
  function barChart(ctx, x, y, w, h, o) {
    o = o || {}; var H = hh(ctx), vals = o.values || [], nb = vals.length || 1, ls = px('label', H), t = o.t == null ? 1 : cl(o.t);
    var mx = o.max || Math.max.apply(null, vals.concat([1e-9])), top = y + ls * 1.5, base = y + h - (o.labels ? ls * 1.7 : 0), gp = w / nb, bw = gp * (o.barW || 0.56);
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    ctx.strokeStyle = T.dim; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, base); ctx.lineTo(x + w, base); ctx.stroke();
    vals.forEach(function (v, i) {
      var bt = ease(cl((t - (i / nb) * 0.4) / 0.6)), bh = (base - top) * cl(v / mx) * bt, bx = x + gp * i + (gp - bw) / 2, hi = i === o.hi;
      ctx.fillStyle = hi ? tone(o) : (o.barColor || MUTED); ctx.fillRect(bx, base - bh, bw, bh);
      if (o.showValues !== false && bt > 0) label(ctx, (o.prefix || '') + (v * bt).toFixed(o.decimals || 0) + (o.suffix || ''), bx + bw / 2, base - bh - ls * 0.3, { align: 'center', baseline: 'bottom', mono: true, color: hi ? tone(o) : T.dim, alpha: bt });
      if (o.labels && o.labels[i] != null) label(ctx, o.labels[i], bx + bw / 2, base + ls * 0.4, { align: 'center', baseline: 'top', color: hi ? T.ink : T.dim, maxW: gp * 0.96 });
    });
    ctx.restore(); return { x: x, y: y, w: w, h: h };
  }
  // progress bar
  function meter(ctx, x, y, w, h, o) {
    o = o || {}; var v = cl(o.value == null ? 1 : o.value) * ease(o.t == null ? 1 : o.t);
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha);
    roundRect(ctx, x, y, w, h, Math.min(4, h / 2)); ctx.fillStyle = FILL; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = LINE; ctx.stroke();
    if (v > 0) { roundRect(ctx, x, y, w * v, h, Math.min(4, h / 2)); ctx.fillStyle = tone(o); ctx.fill(); }
    ctx.restore(); return { x: x, y: y, w: w, h: h };
  }
  // square bracket opening from its midpoint, optional text outside
  function bracket(ctx, x1, y1, x2, y2, o) {
    o = o || {}; var H = hh(ctx), a = ease(o.t == null ? 1 : o.t); if (a <= 0) return;
    var d = o.depth || H * 0.015, L = Math.hypot(x2 - x1, y2 - y1) || 1, sg = o.flip ? -1 : 1, nx = -(y2 - y1) / L * d * sg, ny = (x2 - x1) / L * d * sg;
    var mx = (x1 + x2) / 2, my = (y1 + y2) / 2, ax = mx + (x1 - mx) * a, ay = my + (y1 - my) * a, bx = mx + (x2 - mx) * a, by = my + (y2 - my) * a;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha); ctx.strokeStyle = o.color || T.dim; ctx.lineWidth = o.width || 1.5;
    ctx.beginPath(); ctx.moveTo(ax + nx, ay + ny); ctx.lineTo(ax, ay); ctx.lineTo(bx, by); ctx.lineTo(bx + nx, by + ny); ctx.stroke();
    if (o.text) {
      var hz = Math.abs(nx) > Math.abs(ny), k = H * 0.015 / d;
      label(ctx, o.text, mx - nx * k, my - ny * k, { align: hz ? (nx > 0 ? 'right' : 'left') : 'center', baseline: hz ? 'middle' : (ny > 0 ? 'bottom' : 'top'), color: o.color || T.dim, alpha: a });
    }
    ctx.restore();
  }
  // growing highlight underline
  function underline(ctx, x, y, w, o) {
    o = o || {}; var e = ease(o.t == null ? 1 : o.t); if (e <= 0) return;
    ctx.save(); ctx.globalAlpha *= cl(o.alpha == null ? 1 : o.alpha); ctx.fillStyle = tone(o);
    ctx.fillRect(x, y, w * e, o.width || 3); ctx.restore();
  }
  return {
    title: title, panel: panel, label: label, arrow: arrow, ease: ease, reveal: reveal, stagger: stagger,
    beat: beat, beatAt: beatAt, enter: enter, exit: exit, sceneAlpha: sceneAlpha, rise: rise, clamp: cl, lerp: lerp,
    rand: rand, wrap: wrap, font: font, px: px, safe: safe, roundRect: roundRect,
    card: card, chip: chip, node: node, stepBadge: stepBadge, bigNumber: bigNumber, barChart: barChart,
    meter: meter, bracket: bracket, underline: underline
  };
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
  return { rng, bgGrid: __memoBg(bgGrid), vignette: __memoBg(vignette) };
}

function makeKit(T) {
  // preset-extras: dark-keynote (preset helpers win on a name clash)
  return Object.assign({}, __modelKit(T), __presetKit(T));
}
