function makeKit(T) {
  function __baseKit(T) {
    // Hand-written base kit of the pixel-16bit preset (build_kits.py --stage hand): the live kit
    // stage ran past 32000 output tokens twice for this preset. Square, grid-snapped, stepped.
    var S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, MO = S.motion || {};
    var IN = TR.in_frames || 6, OUT = TR.out_frames || 6, LEAD = MO.beat_lead_frames == null ? 2 : MO.beat_lead_frames;
    var CJ = /[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]/;
    // clamp to 0..1
    function cl(v) { return !(v > 0) ? 0 : v > 1 ? 1 : v; }
    // pixel cell of this canvas and snapping to it
    function cell(ctx) { return Math.max(2, Math.round(ctx.canvas.height / 90)); }
    function snap(ctx, v) { var c = cell(ctx); return Math.round(v / c) * c; }
    // easing; 'steps' jumps in 8 steps (default from style.motion.ease)
    function ease(t, kind) {
      t = cl(t); var k = kind || MO.ease || 'steps';
      if (k === 'linear') return t;
      if (k === 'easeOutCubic') return 1 - Math.pow(1 - t, 3);
      if (k === 'easeInOutSine') return -(Math.cos(Math.PI * t) - 1) / 2;
      return t >= 1 ? 1 : Math.floor(t * 8) / 8;
    }
    // eased progress of an element starting at frame at, taking dur frames
    function reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur || 12)); }
    // beat frame of a word in the current scene, or null
    function beat(word) { var b = (T.sceneBeats || []).filter(function (x) { return x.word === word; })[0]; return b ? b.frame : null; }
    // beat frame minus the lead, or the fallback
    function beatAt(word, fb) { var b = beat(word); return b == null ? fb : Math.max(0, b - LEAD); }
    // scene entrance / exit alpha (stepped, like a dissolve)
    function enter(f) { return f <= 0 ? 0 : ease(f / IN, 'steps'); }
    function exit(f, n) { return f >= n - 1 ? 0 : ease((n - 1 - f) / OUT, 'steps'); }
    // seeded PRNG (mulberry32)
    function rand(seed) { var a = (seed | 0) ^ 0x2545F491; return function () { a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
    // css font of a type kind (fraction of H) or a px number
    function font(kind, weight, h) { var HH = h || T.H || (typeof H === 'number' ? H : 1080);
      var px = typeof kind === 'number' ? kind : Math.round((TY[kind] || TY.label || 0.036) * HH);
      return (weight || 400) + ' ' + Math.round(px) + 'px ' + T.font; }
    function fontc(ctx, kind, weight) { var px = typeof kind === 'number' ? kind : Math.round((TY[kind] || 0.036) * ctx.canvas.height);
      return (weight || 400) + ' ' + px + 'px ' + T.font; }
    // usable box above the caption zone
    function safe(ctx) { var W = ctx.canvas.width, H = ctx.canvas.height;
      var x0 = snap(ctx, W * (SF.margin_x || 0.06)), y0 = snap(ctx, H * (SF.margin_top || 0.07));
      var y1 = Math.floor(H * (1 - (SF.caption_bottom || 0.16)) / cell(ctx)) * cell(ctx);
      return {x0: x0, y0: y0, x1: W - x0, y1: y1, w: W - 2 * x0, h: y1 - y0}; }
    // wrap with the current ctx.font: CJK per char, latin per word, '\n' breaks
    function wrap(ctx, text, maxW) { var out = [];
      String(text == null ? '' : text).split('\n').forEach(function (para) {
        var toks = para.match(/[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]|[^\s\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]+|\s+/g) || [''];
        var line = '';
        toks.forEach(function (tk) { var tryL = line + tk;
          if (line && ctx.measureText(tryL).width > maxW) { out.push(line.replace(/\s+$/, '')); line = /^\s+$/.test(tk) ? '' : tk; }
          else line = tryL;
          while (ctx.measureText(line).width > maxW && line.length > 1) { var i = line.length - 1;
            while (i > 1 && ctx.measureText(line.slice(0, i)).width > maxW) i--; out.push(line.slice(0, i)); line = line.slice(i); } });
        out.push(line.replace(/\s+$/, '')); });
      return out; }
    // grid-snapped filled rect
    function box(ctx, x, y, w, h, color) { var c = cell(ctx); ctx.fillStyle = color;
      ctx.fillRect(snap(ctx, x), snap(ctx, y), Math.max(c, snap(ctx, w)), Math.max(c, snap(ctx, h))); }
    // dialogue frame: dark fill + double pixel border
    function frame(ctx, x, y, w, h, o) { o = o || {}; var c = cell(ctx);
      x = snap(ctx, x); y = snap(ctx, y); w = snap(ctx, w); h = snap(ctx, h);
      ctx.fillStyle = o.border || T.ink; ctx.fillRect(x, y, w, h);
      ctx.fillStyle = o.fill || '#29366f'; ctx.fillRect(x + c, y + c, w - 2 * c, h - 2 * c);
      ctx.fillStyle = o.inner || T.dim; ctx.fillRect(x + 2 * c, y + 2 * c, w - 4 * c, c); ctx.fillRect(x + 2 * c, y + h - 3 * c, w - 4 * c, c);
      ctx.fillRect(x + 2 * c, y + 2 * c, c, h - 4 * c); ctx.fillRect(x + w - 3 * c, y + 2 * c, c, h - 4 * c);
      ctx.fillStyle = o.fill || '#29366f'; ctx.fillRect(x + 3 * c, y + 3 * c, w - 6 * c, h - 6 * c); }
    // scene heading at the top-left safe margin, typed on with opts.f; underline bar in accent
    function title(ctx, text, opts) { opts = opts || {}; var s = safe(ctx), c = cell(ctx); ctx.save();
      ctx.font = fontc(ctx, 'title', 700); ctx.textBaseline = 'top'; ctx.textAlign = 'left';
      var str = String(text || ''), shown = opts.f == null ? str : str.slice(0, Math.ceil(str.length * reveal(opts.f, 0, IN + 10)));
      ctx.fillStyle = opts.color || T.ink; ctx.fillText(shown, s.x0, s.y0);
      var w = ctx.measureText(str).width, h = Math.round(TY.title * ctx.canvas.height * 1.15);
      box(ctx, s.x0, s.y0 + h, Math.min(w, c * 24), c, T.accent);
      var hh = h + 2 * c;
      if (opts.sub) { ctx.font = fontc(ctx, 'subtitle'); ctx.fillStyle = T.dim; ctx.fillText(opts.sub, s.x0, s.y0 + h + 3 * c); hh += Math.round(TY.subtitle * ctx.canvas.height * 1.3); }
      ctx.restore(); return {x: s.x0, y: s.y0, w: w, h: hh}; }
    // text in a dialogue-box panel sized from measureText; wraps to opts.maxW (total width)
    function panel(ctx, text, x, y, opts) { opts = opts || {}; var c = cell(ctx); ctx.save();
      ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha;
      ctx.font = fontc(ctx, opts.size || 'label', opts.weight || 400);
      var pad = opts.pad == null ? 4 * c : opts.pad, maxW = opts.maxW || ctx.canvas.width * 0.4;
      var lines = [].concat.apply([], (Array.isArray(text) ? text : [text]).map(function (t) { return wrap(ctx, t, maxW - 2 * pad); }));
      var lh = Math.round(parseInt(ctx.font.match(/(\d+)px/)[1], 10) * 1.3);
      var tw = Math.max.apply(null, lines.map(function (l) { return ctx.measureText(l).width; }).concat([c]));
      var w = Math.min(maxW, snap(ctx, tw + 2 * pad + c)), h = snap(ctx, lines.length * lh + 2 * pad);
      if (opts.anchor === 'center') { x -= w / 2; y -= h / 2; }
      frame(ctx, x, y, w, h, {fill: opts.fill, border: opts.stroke});
      ctx.fillStyle = opts.color || T.ink; ctx.textBaseline = 'top';
      ctx.textAlign = opts.align === 'center' ? 'center' : 'left';
      var tx = opts.align === 'center' ? snap(ctx, x) + w / 2 : snap(ctx, x) + pad;
      lines.forEach(function (l, i) { ctx.fillText(l, tx, snap(ctx, y) + pad + i * lh + (lh - lh / 1.3) / 2); });
      ctx.restore(); return {x: snap(ctx, x), y: snap(ctx, y), w: w, h: h}; }
    // one short text without a panel
    function label(ctx, text, x, y, opts) { opts = opts || {}; ctx.save();
      ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha;
      ctx.font = fontc(ctx, opts.size || 'label', opts.weight || 400); ctx.fillStyle = opts.color || T.ink;
      ctx.textAlign = opts.align || 'left'; ctx.textBaseline = opts.baseline || 'top';
      ctx.fillText(String(text), snap(ctx, x), snap(ctx, y));
      var w = ctx.measureText(String(text)).width, h = parseInt(ctx.font.match(/(\d+)px/)[1], 10);
      var lx = ctx.textAlign === 'center' ? x - w / 2 : ctx.textAlign === 'right' ? x - w : x;
      var ly = ctx.textBaseline === 'middle' ? y - h / 2 : ctx.textBaseline === 'bottom' || ctx.textBaseline === 'alphabetic' ? y - h : y;
      ctx.restore(); return {x: lx, y: ly, w: Math.max(1, w), h: Math.max(1, h)}; }
    // stair-stepped pixel arrow drawn up to opts.t
    function arrow(ctx, x1, y1, x2, y2, opts) { opts = opts || {}; var t = cl(opts.t == null ? 1 : opts.t); if (t <= 0) return;
      var c = cell(ctx), wd = Math.max(c, snap(ctx, opts.width || c)), dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1;
      var steps = Math.max(1, Math.floor(L * t / c)); ctx.save(); ctx.fillStyle = opts.color || T.ink;
      for (var i = 0; i <= steps; i++) { if (opts.dash && Math.floor(i / 3) % 2) continue;
        ctx.fillRect(snap(ctx, x1 + dx * i * c / L), snap(ctx, y1 + dy * i * c / L), wd, wd); }
      if (t >= 1) { var hd = opts.head || 3, ux = dx / L, uy = dy / L;
        for (var k = 1; k <= hd; k++) for (var j = -k; j <= k; j++)
          ctx.fillRect(snap(ctx, x2 - ux * k * c + -uy * j * c), snap(ctx, y2 - uy * k * c + ux * j * c), c, c); }
      ctx.restore(); }
    // MOTIF chip: small square token with a short text; opts {text, color, t, alpha}
    function chip(ctx, x, y, size, opts) { opts = opts || {}; var a = cl(opts.t == null ? 1 : opts.t); if (a <= 0) return; ctx.save();
      ctx.globalAlpha *= (opts.alpha == null ? 1 : opts.alpha) * (a < 1 ? 0.6 : 1);
      ctx.font = fontc(ctx, Math.max(10, Math.round(size * 0.45)), 400);
      var txt = String(opts.text == null ? '' : opts.text), w = Math.max(size, ctx.measureText(txt).width + size * 0.6);
      box(ctx, x - w / 2, y - size / 2, w, size, opts.color || T.accent);
      box(ctx, x - w / 2 + cell(ctx), y - size / 2 + cell(ctx), w - 2 * cell(ctx), size - 3 * cell(ctx), opts.fill || '#333c57');
      ctx.fillStyle = opts.ink || T.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(txt, snap(ctx, x), snap(ctx, y) - cell(ctx) / 2);
      ctx.restore(); }
    // MOTIF node: a square block (component / step) with a title; opts {text, color, t, alpha, w}
    function node(ctx, x, y, size, opts) { opts = opts || {}; var a = cl(opts.t == null ? 1 : opts.t); if (a <= 0) return; ctx.save();
      ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha; var w = opts.w || size * 1.6, h = size * a;
      frame(ctx, x - w / 2, y - size / 2, w, Math.max(cell(ctx) * 7, h), {border: opts.color || T.ink});
      if (opts.text && a >= 1) label(ctx, opts.text, x, y - size / 2 + cell(ctx) * 4, {align: 'center', size: 'label', color: opts.color || T.ink});
      ctx.restore(); }
    // MOTIF stepMark: numbered square badge; opts {n, on, t, alpha}
    function stepMark(ctx, x, y, size, opts) { opts = opts || {}; var a = cl(opts.t == null ? 1 : opts.t); if (a <= 0) return; ctx.save();
      ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha;
      box(ctx, x - size / 2, y - size / 2, size, size, opts.on === false ? T.dim : T.accent2);
      label(ctx, String(opts.n == null ? 1 : opts.n), x, y, {align: 'center', baseline: 'middle', size: Math.round(size * 0.55), color: '#1a1c2c', weight: 700});
      ctx.restore(); }
    // MOTIF bigNumber: a large score-style number counting to opts.value (opts.t = progress)
    function bigNumber(ctx, x, y, size, opts) { opts = opts || {}; var t = cl(opts.t == null ? 1 : opts.t); ctx.save();
      ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha;
      var v = (opts.value == null ? 100 : opts.value) * ease(t, 'steps'), s = (opts.fmt ? opts.fmt(v) : String(Math.round(v))) + (opts.unit || '');
      label(ctx, s, x, y, {size: Math.round(size), weight: 700, color: opts.color || T.accent, align: opts.align || 'left', baseline: 'middle'});
      ctx.restore(); }
    // MOTIF meter: segmented pixel progress bar of width 8*size; opts {t (fill), color, segs, alpha}
    function meter(ctx, x, y, size, opts) { opts = opts || {}; ctx.save(); ctx.globalAlpha *= opts.alpha == null ? 1 : opts.alpha;
      var segs = opts.segs || 10, c = cell(ctx), w = opts.w || size * 8, sw = Math.max(c, snap(ctx, (w - 2 * c) / segs)), h = Math.max(3 * c, snap(ctx, size * 0.4));
      frame(ctx, x, y - h / 2 - 2 * c, sw * segs + 6 * c, h + 4 * c, {});
      var on = Math.round(segs * cl(opts.t == null ? 1 : opts.t));
      for (var i = 0; i < segs; i++) box(ctx, x + 3 * c + i * sw, y - h / 2, sw - c, h, i < on ? (opts.color || T.accent2) : '#333c57');
      ctx.restore(); }
    return {title: title, panel: panel, label: label, arrow: arrow, ease: ease, reveal: reveal, beat: beat, beatAt: beatAt,
      enter: enter, exit: exit, rand: rand, wrap: wrap, font: font, safe: safe, chip: chip, node: node, stepMark: stepMark,
      bigNumber: bigNumber, meter: meter, frame: frame, snap: snap};
  }
  // preset kit_extras merged by build_kits (pixel-16bit; the preset wins on a name clash)
  function __presetKit(T) {

    // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
    function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
      return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
    // pixel cell size for this canvas (H/90, at least 2 px)
    function pxCell(ctx) { return Math.max(2, Math.round(ctx.canvas.height / 90)); }
    // rect snapped to the pixel grid; o {color, alpha}
    function pxRect(ctx, x, y, w, h, o) { o = o || {}; const c = pxCell(ctx), sn = (v) => Math.round(v / c) * c;
      ctx.save(); ctx.fillStyle = o.color || T.ink; ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha);
      ctx.fillRect(sn(x), sn(y), Math.max(c, sn(w)), Math.max(c, sn(h))); ctx.restore(); }
    // sprite from rows of chars; pal maps char -> colour ('.' = empty); scale = pixels per sprite cell
    function pxSprite(ctx, rows, x, y, scale, pal, o) { o = o || {}; const c = pxCell(ctx), s = Math.max(1, Math.round((scale || c) / c)) * c;
      const x0 = Math.round(x / c) * c, y0 = Math.round(y / c) * c; ctx.save(); ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha);
      rows.forEach((row, j) => { for (let i = 0; i < row.length; i++) { const col = pal[row[i]]; if (!col) continue; ctx.fillStyle = col; ctx.fillRect(x0 + i * s, y0 + j * s, s, s); } });
      ctx.restore(); }
    // game dialogue box: dark fill + double pixel border; o {fill, border}
    function pxBox(ctx, x, y, w, h, o) { o = o || {}; const c = pxCell(ctx); ctx.save();
      pxRect(ctx, x, y, w, h, {color: o.fill || '#0f1020'}); ctx.strokeStyle = o.border || T.ink; ctx.lineWidth = c;
      const sn = (v) => Math.round(v / c) * c; ctx.strokeRect(sn(x) + c / 2, sn(y) + c / 2, sn(w) - c, sn(h) - c);
      ctx.globalAlpha *= 0.5; ctx.strokeRect(sn(x) + c * 2.5, sn(y) + c * 2.5, sn(w) - c * 5, sn(h) - c * 5); ctx.restore(); }
    // stepped time: frame f quantised to `every` frames (default 4)
    function pxStep(f, every) { const e = every || 4; return Math.floor(f / e) * e; }
    // pixel dissolve: covers a fraction p (0..1) of the frame with bg-coloured cells (seeded order)
    function pxDissolve(ctx, W, H, p, seed) { if (p <= 0) return; const c = pxCell(ctx) * 3, r = rng(seed || 17); ctx.save(); ctx.fillStyle = T.bg;
      for (let y = 0; y < H; y += c) for (let x = 0; x < W; x += c) if (r() < p) ctx.fillRect(x, y, c, c); ctx.restore(); }
    return { rng, pxCell, pxRect, pxSprite, pxBox, pxStep, pxDissolve };
  }
  return Object.assign({}, __baseKit(T), __presetKit(T));
}
