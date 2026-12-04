function makeKit(T) {
  function __baseKit(T) {
    const S = T.style || {}, TY = S.type || {}, SF = S.safe || {}, TR = S.transition || {}, M = S.motion || {};
    const IN = TR.in_frames || 14, OUT = TR.out_frames || 12, LEAD = M.beat_lead_frames ?? 5;
    const RX = /[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]|\s+|[^\s\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]+/g;
    // clamp to 0..1
    const cl = v => (v > 1 ? 1 : v > 0 ? v : 0);
    const EZ = {
      linear: t => t,
      easeOutCubic: t => 1 - Math.pow(1 - t, 3),
      easeInCubic: t => t * t * t,
      easeInOutCubic: t => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
      easeOutQuad: t => 1 - (1 - t) * (1 - t)
    };
    // easing, clamped, default from style
    function ease(t, kind) { return cl((EZ[kind || M.ease] || EZ.easeInOutCubic)(cl(t))); }
    // eased progress of an element starting at frame `at`
    function reveal(f, at, dur) { return ease((f - (at || 0)) / Math.max(1, dur || 24)); }
    // frame of a beat word in the current scene
    function beat(word) {
      const b = (T.sceneBeats || []).find(x => x && x.word === word && typeof x.frame === 'number');
      return b ? b.frame : null;
    }
    // cue frame: beat minus lead, or fallback
    function beatAt(word, fb) { const b = beat(word); return b == null ? fb : Math.max(0, b - LEAD); }
    // scene entrance alpha
    function enter(f) { return ease(f / IN); }
    // scene exit alpha
    function exit(f, n) { return cl((n - 1 - f) / OUT); }
    // seeded PRNG (mulberry32)
    function rand(seed) {
      let a = (seed | 0) || 1;
      return () => {
        a = (a + 0x6D2B79F5) | 0;
        let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    }
    // font size in px for a kind or number
    const px = (kind, H) => (typeof kind === 'number' ? kind : H * (TY[kind || 'label'] || 0.034));
    // css font string
    function font(kind, weight, H) { return (weight || 400) + ' ' + Math.round(px(kind, H || T.H || 1080)) + 'px ' + T.font; }
    // usable box above the caption zone
    function safe(ctx) {
      const W = ctx.canvas.width, H = ctx.canvas.height, mx = W * (SF.margin_x ?? 0.06);
      const x0 = mx, y0 = H * (SF.margin_top ?? 0.07), x1 = W - mx, y1 = H * (1 - (SF.caption_bottom ?? 0.16));
      return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0, W, H };
    }
    // wrap with current font: CJK per char, latin per word, '\n' breaks
    function wrap(ctx, text, maxW) {
      const out = [];
      String(text ?? '').split('\n').forEach(p => {
        let line = '';
        for (const tk of (p.match(RX) || [])) {
          if (ctx.measureText(line + tk).width <= maxW) { line += tk; continue; }
          if (line.trim()) { out.push(line.replace(/\s+$/, '')); line = ''; }
          if (/^\s+$/.test(tk)) continue;
          for (const ch of tk) {
            if (line && ctx.measureText(line + ch).width > maxW) { out.push(line); line = ''; }
            line += ch;
          }
        }
        out.push(line.replace(/\s+$/, ''));
      });
      return out;
    }
    // rounded-rect path
    function rr(ctx, x, y, w, h, r) {
      r = Math.max(0, Math.min(r, w / 2, h / 2));
      ctx.beginPath(); ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
    }
    // dash pattern that traces a stroke of length L up to t
    function trace(ctx, L, t) { if (t < 1) ctx.setLineDash([L * t, L + 1]); }
    // wrapped text in a measured rounded panel
    function panel(ctx, text, x, y, o) {
      o = o || {}; const s = safe(ctx), H = s.H; ctx.save();
      const sz = px(o.size || 'label', H); ctx.font = font(sz, o.weight, H);
      const pad = o.pad ?? sz * 0.6, maxW = Math.max(sz * 2 + 2 * pad, o.maxW || s.w);
      const lines = (Array.isArray(text) ? text : [text]).flatMap(l => wrap(ctx, String(l), maxW - 2 * pad));
      const tw = Math.max(0, ...lines.map(l => ctx.measureText(l).width));
      const lh = sz * 1.35, w = Math.min(maxW, tw + 2 * pad), h = 2 * pad + sz + (lines.length - 1) * lh;
      if (o.anchor === 'center') { x -= w / 2; y -= h / 2; }
      ctx.globalAlpha *= cl(o.alpha ?? 1);
      rr(ctx, x, y, w, h, o.radius ?? sz * 0.35);
      if (o.fill !== null) { ctx.fillStyle = o.fill || 'rgba(255,255,255,0.035)'; ctx.fill(); }
      if (o.stroke !== null) { ctx.strokeStyle = o.stroke || T.dim; ctx.lineWidth = Math.max(1, H * 0.0015); ctx.stroke(); }
      const al = o.align || 'left';
      ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'middle'; ctx.textAlign = al;
      const tx = al === 'center' ? x + w / 2 : al === 'right' ? x + w - pad : x + pad;
      lines.forEach((l, i) => ctx.fillText(l, tx, y + pad + sz / 2 + i * lh));
      ctx.restore();
      return { x, y, w, h };
    }
    // single short text; shrinks to maxW but not below H*0.03
    function label(ctx, text, x, y, o) {
      o = o || {}; const H = ctx.canvas.height, s = String(text ?? ''); ctx.save();
      let sz = px(o.size || 'label', H); ctx.font = font(sz, o.weight, H);
      let w = ctx.measureText(s).width;
      if (o.maxW && w > o.maxW) { sz = Math.max(H * 0.03, sz * o.maxW / w); ctx.font = font(sz, o.weight, H); w = ctx.measureText(s).width; }
      const al = o.align || 'left', bl = o.baseline || 'middle';
      ctx.textAlign = al; ctx.textBaseline = bl; ctx.globalAlpha *= cl(o.alpha ?? 1);
      ctx.fillStyle = o.color || T.ink; ctx.fillText(s, x, y); ctx.restore();
      const bx = al === 'center' ? x - w / 2 : al === 'right' ? x - w : x;
      const by = bl === 'middle' ? y - sz / 2 : bl === 'top' ? y : y - sz;
      return { x: bx, y: by, w, h: sz };
    }
    // scene heading at the top-left safe margin
    function title(ctx, text, o) {
      o = o || {}; const s = safe(ctx), H = s.H;
      const a = (o.f != null ? enter(o.f) : 1) * cl(o.alpha ?? 1), dy = (1 - a) * H * 0.022;
      const al = o.align || 'left', x = al === 'center' ? s.W / 2 : s.x0;
      ctx.save(); ctx.globalAlpha *= a;
      const r = label(ctx, text, x, s.y0 + dy, { size: 'title', weight: 700, color: o.color || T.ink, align: al, baseline: 'top', maxW: s.w });
      let w = r.w, h = r.h;
      if (o.sub) {
        const q = label(ctx, o.sub, x, s.y0 + dy + r.h * 1.35, { size: 'subtitle', color: T.dim, align: al, baseline: 'top', maxW: s.w });
        w = Math.max(w, q.w); h = q.y + q.h - s.y0 - dy;
      }
      ctx.restore();
      return { x: al === 'center' ? s.W / 2 - w / 2 : x, y: s.y0, w, h };
    }
    // straight arrow drawn up to t
    function arrow(ctx, x1, y1, x2, y2, o) {
      o = o || {}; const t = cl(o.t ?? 1); if (t <= 0) return;
      const H = ctx.canvas.height, c = o.color || T.ink, hd = o.head || H * 0.018;
      const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, an = Math.atan2(y2 - y1, x2 - x1);
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      ctx.strokeStyle = c; ctx.fillStyle = c; ctx.lineWidth = o.width || H * 0.0035; ctx.lineCap = 'round';
      if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [hd * 0.6, hd * 0.5]);
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex - Math.cos(an) * hd * 0.6, ey - Math.sin(an) * hd * 0.6); ctx.stroke();
      ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(ex, ey);
      ctx.lineTo(ex - Math.cos(an - 0.42) * hd, ey - Math.sin(an - 0.42) * hd);
      ctx.lineTo(ex - Math.cos(an + 0.42) * hd, ey - Math.sin(an + 0.42) * hd);
      ctx.closePath(); ctx.fill(); ctx.restore();
    }
    // motif: blue geometric node traced by t, centred at x,y, label wrapped inside
    function node(ctx, x, y, w, h, o) {
      o = o || {}; const H = ctx.canvas.height, t = cl(o.t ?? 1), bx = x - w / 2, by = y - h / 2;
      if (t <= 0) return { x: bx, y: by, w, h };
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      const c = o.hi ? T.accent : (o.color || T.accent2);
      rr(ctx, bx, by, w, h, o.radius ?? Math.min(w, h) * 0.14);
      ctx.save(); ctx.globalAlpha *= 0.14 * t; ctx.fillStyle = c; ctx.fill(); ctx.restore();
      ctx.strokeStyle = c; ctx.lineWidth = H * 0.003; trace(ctx, 2 * (w + h), t); ctx.stroke(); ctx.setLineDash([]);
      if (o.label != null) panel(ctx, o.label, x, y, { size: o.size || 'label', weight: 500, maxW: w, align: 'center', anchor: 'center', fill: null, stroke: null, alpha: cl((t - 0.45) / 0.55) });
      ctx.restore();
      return { x: bx, y: by, w, h };
    }
    // motif: numbered step circle, yellow when on
    function marker(ctx, x, y, size, o) {
      o = o || {}; const H = ctx.canvas.height, t = cl(o.t ?? 1), r = size / 2; if (t <= 0) return;
      const on = typeof o.on === 'number' ? cl(o.on) : (o.on ? 1 : 0);
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      if (on > 0) { ctx.save(); ctx.globalAlpha *= on * t; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = T.accent; ctx.fill(); ctx.restore(); }
      ctx.beginPath(); ctx.arc(x, y, r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * t);
      ctx.strokeStyle = on > 0.5 ? T.accent : T.dim; ctx.lineWidth = H * 0.003; ctx.stroke();
      if (o.n != null) label(ctx, String(o.n), x, y, { size: size * 0.5, weight: 700, align: 'center', color: on > 0.5 ? T.bg : T.ink, alpha: cl((t - 0.4) / 0.6) });
      ctx.restore();
    }
    // motif: horizontal curly brace spanning x..x+w at y, traced by t
    function brace(ctx, x, y, w, o) {
      o = o || {}; const H = ctx.canvas.height, t = cl(o.t ?? 1); if (t <= 0) return;
      const sg = o.up ? -1 : 1, d = (o.depth || H * 0.028) * sg, e = Math.min(Math.abs(d), w / 4), m = x + w / 2, c = o.color || T.accent;
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      ctx.beginPath(); ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x, y + d / 2, x + e, y + d / 2); ctx.lineTo(m - e, y + d / 2);
      ctx.quadraticCurveTo(m, y + d / 2, m, y + d); ctx.quadraticCurveTo(m, y + d / 2, m + e, y + d / 2);
      ctx.lineTo(x + w - e, y + d / 2); ctx.quadraticCurveTo(x + w, y + d / 2, x + w, y);
      ctx.strokeStyle = c; ctx.lineWidth = H * 0.003; ctx.lineCap = 'round'; trace(ctx, w + 2 * Math.abs(d), t); ctx.stroke();
      if (o.label != null) label(ctx, o.label, m, y + d + sg * H * 0.035, { align: 'center', color: c, alpha: cl((t - 0.5) * 2) });
      ctx.restore();
    }
    // motif: yellow highlight underline sweeping left to right
    function underline(ctx, x, y, w, o) {
      o = o || {}; const H = ctx.canvas.height, t = cl(o.t ?? 1); if (t <= 0) return;
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      ctx.strokeStyle = o.color || T.accent; ctx.lineWidth = o.width || H * 0.006; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + w * t, y); ctx.stroke(); ctx.restore();
    }
    // motif: big counting number from..to by t
    function counter(ctx, x, y, size, o) {
      o = o || {}; const from = o.from ?? 0, to = o.to ?? 0, v = from + (to - from) * cl(o.t ?? 1);
      const s = (o.prefix || '') + v.toFixed(o.dec || 0) + (o.suffix || '');
      return label(ctx, s, x, y, { size, weight: 700, color: o.color || T.accent, align: o.align || 'center', alpha: o.alpha });
    }
    // motif: value bar with dim track, filled to t
    function bar(ctx, x, y, w, h, o) {
      o = o || {}; const H = ctx.canvas.height, v = cl(o.t ?? 1);
      ctx.save(); ctx.globalAlpha *= cl(o.alpha ?? 1);
      if (o.track !== false) { ctx.strokeStyle = T.dim; ctx.lineWidth = Math.max(1, H * 0.0015); ctx.strokeRect(x, y, w, h); }
      ctx.fillStyle = o.color || T.accent2;
      if (o.vertical) ctx.fillRect(x, y + h * (1 - v), w, h * v); else ctx.fillRect(x, y, w * v, h);
      ctx.restore();
    }
    // faint coordinate grid inside the safe box
    function grid(ctx, step, o) {
      o = o || {}; const s = safe(ctx), st = step || s.H * 0.06;
      ctx.save(); ctx.globalAlpha *= (o.alpha ?? 0.06) * cl(o.t ?? 1);
      ctx.strokeStyle = T.dim; ctx.lineWidth = 1; ctx.beginPath();
      for (let x = s.x0; x <= s.x1 + 0.5; x += st) { ctx.moveTo(x, s.y0); ctx.lineTo(x, s.y1); }
      for (let y = s.y1; y >= s.y0 - 0.5; y -= st) { ctx.moveTo(s.x0, y); ctx.lineTo(s.x1, y); }
      ctx.stroke(); ctx.restore();
    }
    return { title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe,
      node, marker, brace, underline, counter, bar, grid };
  }
  // preset kit_extras merged by build_kits (math-dark; the preset wins on a name clash)
  function __presetKit(T) {

    // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
    function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
      return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
    // axes with ticks: origin (x0,y0) bottom-left, size w,h, n ticks; o {t, color, xLabel, yLabel}
    function axes(ctx, x0, y0, w, h, n, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t)), H = ctx.canvas.height;
      ctx.save(); ctx.strokeStyle = ctx.fillStyle = o.color || T.dim; ctx.lineWidth = Math.max(1, H * 0.002);
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x0 + w * t, y0); ctx.moveTo(x0, y0); ctx.lineTo(x0, y0 - h * t); ctx.stroke();
      const tk = H * 0.008; ctx.beginPath(); for (let i = 1; i <= (n || 5); i++) { const u = i / (n || 5); if (u > t) break;
        ctx.moveTo(x0 + w * u, y0 - tk); ctx.lineTo(x0 + w * u, y0 + tk); ctx.moveTo(x0 - tk, y0 - h * u); ctx.lineTo(x0 + tk, y0 - h * u); } ctx.stroke();
      if (t >= 1) { ctx.font = 'italic 400 ' + Math.round(H * 0.03) + 'px "Noto Serif CJK SC", serif'; ctx.textBaseline = 'middle';
        if (o.xLabel) ctx.fillText(o.xLabel, x0 + w + H * 0.015, y0); if (o.yLabel) { ctx.textAlign = 'center'; ctx.fillText(o.yLabel, x0, y0 - h - H * 0.03); } }
      ctx.restore(); }
    // plot fn(u) for u in [0,1] -> v in [0,1] inside the axes box, drawn up to t; o {color, width, t}
    function plotFn(ctx, fn, x0, y0, w, h, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t)); if (t <= 0) return;
      ctx.save(); ctx.strokeStyle = o.color || T.accent2; ctx.lineWidth = o.width || Math.max(2, ctx.canvas.height * 0.004); ctx.lineJoin = 'round';
      ctx.beginPath(); const N = 120; for (let i = 0; i <= Math.round(N * t); i++) { const u = i / N, v = fn(u);
        const x = x0 + w * u, y = y0 - h * v; if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); } ctx.stroke(); ctx.restore(); }
    // formula: parts [{s, hi}] in serif italic, centred at cx, highlighted parts in accent; o {size, alpha, upto}
    function formula(ctx, parts, cx, y, o) { o = o || {}; const H = ctx.canvas.height; ctx.save();
      ctx.font = 'italic 400 ' + Math.round(o.size || H * 0.06) + 'px "Noto Serif CJK SC", serif'; ctx.textBaseline = 'middle';
      const ws = parts.map((p) => ctx.measureText(p.s).width), tot = ws.reduce((a, b) => a + b, 0); let x = cx - tot / 2;
      const upto = o.upto == null ? parts.length : o.upto;
      parts.forEach((p, i) => { const a = Math.max(0, Math.min(1, upto - i)); if (a > 0) { ctx.globalAlpha = a * (o.alpha == null ? 1 : o.alpha);
        ctx.fillStyle = p.hi ? T.accent : T.ink; ctx.fillText(p.s, x, y); } x += ws[i]; });
      ctx.restore(); return tot; }
    return { rng, axes, plotFn, formula };
  }
  return Object.assign({}, __baseKit(T), __presetKit(T));
}
