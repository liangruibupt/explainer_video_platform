function makeKit(T) {
  const S = T.style || {};
  const TY = Object.assign({ title: 0.06, subtitle: 0.042, label: 0.032, small: 0.026 }, S.type || {});
  const SF = Object.assign({ caption_bottom: 0.16, margin_x: 0.06, margin_top: 0.07 }, S.safe || {});
  const TR = Object.assign({ in_frames: 12, out_frames: 10, rise: 24 }, S.transition || {});
  const MO = Object.assign({ reveal_by: 0.6, ease: 'easeOutCubic', beat_lead_frames: 4 }, S.motion || {});
  const FAM = T.font || 'sans-serif';
  const C = { ink: T.ink || '#eef2f7', dim: T.dim || '#8a96a8', accent: T.accent || '#4fc3f7', accent2: T.accent2 || '#ffb74d', bg: T.bg || '#0f1420' };
  const CJK = '\\u2E80-\\u9FFF\\uAC00-\\uD7AF\\uF900-\\uFAFF\\uFF00-\\uFFEF\\u3000-\\u303F';
  const TOK = new RegExp('[' + CJK + ']|[^\\s' + CJK + ']+|\\s+', 'g');

  // clamp a number to 0..1 (NaN -> 0)
  const clamp = v => (v > 1 ? 1 : v > 0 ? v : 0);
  // canvas height of a context
  const Hof = ctx => ctx.canvas.height;
  // pixel size of a type kind (or a raw px number)
  const px = (kind, H) => (typeof kind === 'number' ? kind : H * (TY[kind] || TY.label));
  // css font string from px and weight
  const fontPx = (p, w) => (w || 400) + ' ' + Math.round(p) + 'px ' + FAM;
  // css font string from kind; H defaults to 1080
  const font = (kind, weight, H) => fontPx(px(kind, H || 1080), weight);
  // #rrggbb -> rgba(r,g,b,a); other colour strings are returned unchanged
  function tint(c, a) {
    let h = String(c || '').trim();
    if (/^#[0-9a-f]{3}$/i.test(h)) h = '#' + h[1] + h[1] + h[2] + h[2] + h[3] + h[3];
    if (!/^#[0-9a-f]{6}$/i.test(h)) return c;
    const v = parseInt(h.slice(1), 16);
    return 'rgba(' + (v >> 16 & 255) + ',' + (v >> 8 & 255) + ',' + (v & 255) + ',' + clamp(a) + ')';
  }
  // easing curve, input and output clamped to 0..1
  function ease(t, kind) {
    t = clamp(t);
    switch (kind || MO.ease) {
      case 'linear': return t;
      case 'easeInCubic': return t * t * t;
      case 'easeOutQuad': return 1 - (1 - t) * (1 - t);
      case 'easeInOutCubic': return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
      default: return 1 - Math.pow(1 - t, 3);
    }
  }
  // eased progress of an element starting at frame `at` lasting `dur` frames
  const reveal = (f, at, dur) => ease(dur > 0 ? (f - at) / dur : (f >= at ? 1 : 0));
  // pop-in scale: 0 -> slight overshoot -> exactly 1
  const pop = t => { const s = ease(t); return s * (1 + 0.15 * Math.sin(Math.PI * s)); };
  // frame of a beat word in the current scene, or null
  function beat(word) {
    const b = Array.isArray(T.sceneBeats) ? T.sceneBeats : [];
    const m = b.find(x => x && x.word === word) || b.find(x => x && x.word && (String(x.word).includes(word) || String(word).includes(x.word)));
    return m && isFinite(m.frame) ? m.frame : null;
  }
  // beat frame minus the lead, or fallback when the word has no timing
  const beatAt = (word, fallback) => { const b = beat(word); return b == null ? fallback : Math.max(0, b - MO.beat_lead_frames); };
  // scene entrance alpha
  const enter = f => ease(f / Math.max(1, TR.in_frames));
  // scene exit alpha (1 until the last out_frames, 0 at the last frame)
  const exit = (f, n) => clamp((n - 1 - f) / Math.max(1, TR.out_frames));
  // seeded PRNG (mulberry32)
  function rand(seed) {
    let s = (seed >>> 0) || 1;
    return () => { s = (s + 0x6D2B79F5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // usable box inside margins and above the caption zone
  function safe(ctx) {
    const W = ctx.canvas.width, H = ctx.canvas.height;
    const x0 = W * SF.margin_x, y0 = H * SF.margin_top, x1 = W - x0, y1 = H * (1 - SF.caption_bottom);
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
  }
  // rounded-rect path
  function rr(ctx, x, y, w, h, r) {
    r = Math.max(0, Math.min(r, w / 2, h / 2));
    ctx.beginPath(); ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  // wrap text with the current ctx.font: CJK per char, latin per word, '\n' breaks
  function wrap(ctx, text, maxW) {
    const out = [];
    String(text == null ? '' : text).split('\n').forEach(par => {
      let line = '';
      const push = () => { out.push(line.replace(/\s+$/, '')); line = ''; };
      for (const tk of (par.match(TOK) || [])) {
        if (ctx.measureText(line + tk).width <= maxW) { line += tk; continue; }
        if (/^\s+$/.test(tk)) { if (line) push(); continue; }
        if (line) push();
        if (ctx.measureText(tk).width <= maxW) { line = tk; continue; }
        for (const ch of tk) { if (line && ctx.measureText(line + ch).width > maxW) push(); line += ch; }
      }
      out.push(line.replace(/\s+$/, ''));
    });
    return out;
  }
  // widest line of a list with the current font
  const widest = (ctx, lines) => lines.reduce((m, l) => Math.max(m, ctx.measureText(l).width), 0);

  // scene heading at the top-left safe margin (accent bar + optional subtitle)
  function title(ctx, text, o) {
    o = o || {};
    const H = Hof(ctx), W = ctx.canvas.width, sf = safe(ctx);
    const a = o.f == null ? 1 : enter(o.f), rise = (1 - a) * TR.rise;
    const center = o.align === 'center';
    let size = px('title', H); const minT = H * 0.055;
    const indent = center ? 0 : size * 0.4;
    ctx.save();
    ctx.globalAlpha *= a;
    ctx.font = fontPx(size, 700);
    while (ctx.measureText(text).width > sf.w - indent && size > minT) { size -= 2; ctx.font = fontPx(size, 700); }
    const tw = ctx.measureText(text).width, y = sf.y0 + rise;
    const tx = center ? W / 2 : sf.x0 + indent;
    if (!center) { ctx.fillStyle = C.accent; rr(ctx, sf.x0, y + size * 0.08, size * 0.12, size * 0.92, size * 0.06); ctx.fill(); }
    ctx.fillStyle = o.color || C.ink; ctx.textAlign = center ? 'center' : 'left'; ctx.textBaseline = 'top';
    ctx.fillText(text, tx, y);
    let h = size * 1.15, w = tw + indent;
    if (o.sub) {
      const ss = px('subtitle', H); ctx.font = fontPx(ss, 400); ctx.fillStyle = C.dim;
      ctx.fillText(o.sub, tx, y + size * 1.3);
      w = Math.max(w, ctx.measureText(o.sub).width + indent); h = size * 1.3 + ss * 1.2;
    }
    ctx.restore();
    return { x: center ? W / 2 - w / 2 : sf.x0, y, w, h };
  }
  // rounded text panel sized from measureText, wrapped to opts.maxW (total width)
  function panel(ctx, text, x, y, o) {
    o = o || {};
    const H = Hof(ctx), sf = safe(ctx), wt = o.weight || 500;
    let size = px(o.size || 'label', H);
    const minPx = Math.min(size, H * TY.label);
    const pad = o.pad != null ? o.pad : Math.round(size * 0.55);
    const maxW = Math.max(2 * pad + 1, o.maxW || sf.w);
    const src = Array.isArray(text) ? text.join('\n') : String(text);
    ctx.save();
    let lines, tw;
    for (;;) {
      ctx.font = fontPx(size, wt); lines = wrap(ctx, src, maxW - 2 * pad); tw = widest(ctx, lines);
      if (tw <= maxW - 2 * pad || size <= minPx) break;
      size = Math.max(minPx, size - 2);
    }
    const lh = size * 1.3, w = Math.min(maxW, tw + 2 * pad), h = lines.length * lh + 2 * pad;
    const bx = o.anchor === 'center' ? x - w / 2 : x, by = o.anchor === 'center' ? y - h / 2 : y;
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    rr(ctx, bx, by, w, h, o.radius != null ? o.radius : size * 0.45);
    if (o.fill !== null) { ctx.fillStyle = o.fill || tint(C.ink, 0.06); ctx.fill(); }
    if (o.stroke !== null) { ctx.strokeStyle = o.stroke || tint(C.ink, 0.22); ctx.lineWidth = Math.max(1.5, H * 0.002); ctx.stroke(); }
    const al = o.align || 'left';
    ctx.fillStyle = o.color || C.ink; ctx.textAlign = al; ctx.textBaseline = 'middle';
    const tx = al === 'center' ? bx + w / 2 : al === 'right' ? bx + w - pad : bx + pad;
    lines.forEach((l, i) => ctx.fillText(l, tx, by + pad + (i + 0.5) * lh));
    ctx.restore();
    return { x: bx, y: by, w, h };
  }
  // short text without a panel ('\n' stacks lines)
  function label(ctx, text, x, y, o) {
    o = o || {};
    const H = Hof(ctx), size = px(o.size || 'label', H), lines = String(text).split('\n'), lh = size * 1.25;
    const al = o.align || 'left', bl = o.baseline || 'middle';
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    ctx.font = fontPx(size, o.weight || 500); ctx.fillStyle = o.color || C.ink;
    ctx.textAlign = al; ctx.textBaseline = 'middle';
    const w = widest(ctx, lines), th = lines.length * lh;
    const top = bl === 'top' ? y : bl === 'bottom' || bl === 'alphabetic' ? y - th : y - th / 2;
    lines.forEach((l, i) => ctx.fillText(l, x, top + (i + 0.5) * lh));
    ctx.restore();
    return { x: al === 'center' ? x - w / 2 : al === 'right' ? x - w : x, y: top, w, h: th };
  }
  // straight arrow drawn up to opts.t
  function arrow(ctx, x1, y1, x2, y2, o) {
    o = o || {};
    const t = clamp(o.t == null ? 1 : o.t); if (t <= 0) return;
    const H = Hof(ctx), lw = o.width || H * 0.005, hd = o.head || lw * 4;
    const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t, ang = Math.atan2(y2 - y1, x2 - x1);
    const len = Math.hypot(ex - x1, ey - y1), hs = Math.min(hd, len);
    ctx.save();
    ctx.strokeStyle = ctx.fillStyle = o.color || C.ink; ctx.lineWidth = lw; ctx.lineCap = 'round';
    if (o.dash) ctx.setLineDash(Array.isArray(o.dash) ? o.dash : [lw * 3, lw * 2.5]);
    ctx.beginPath(); ctx.moveTo(x1, y1);
    ctx.lineTo(ex - Math.cos(ang) * hs * 0.8, ey - Math.sin(ang) * hs * 0.8); ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath(); ctx.moveTo(ex, ey);
    ctx.lineTo(ex - Math.cos(ang - 0.45) * hs, ey - Math.sin(ang - 0.45) * hs);
    ctx.lineTo(ex - Math.cos(ang + 0.45) * hs, ey - Math.sin(ang + 0.45) * hs);
    ctx.closePath(); ctx.fill();
    ctx.restore();
  }

  // MOTIF: token chip centered at (x,y); widens to fit its text
  function tokenChip(ctx, x, y, size, o) {
    o = o || {};
    const H = Hof(ctx), col = o.color || C.accent, txt = o.text == null ? '' : String(o.text);
    const fs = Math.max(H * TY.label, size * 0.38);
    ctx.save();
    ctx.font = fontPx(fs, 600);
    const w = Math.max(size, txt ? ctx.measureText(txt).width + fs * 0.8 : size);
    const s = (o.t == null ? 1 : pop(o.t)) * (o.scale == null ? 1 : o.scale);
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    if (s > 0.001) {
      ctx.translate(x, y); ctx.scale(s, s);
      rr(ctx, -w / 2, -size / 2, w, size, size * 0.2);
      ctx.lineWidth = Math.max(2, size * 0.035);
      if (o.ghost) { ctx.setLineDash([size * 0.08, size * 0.07]); ctx.strokeStyle = C.dim; ctx.stroke(); ctx.setLineDash([]); }
      else { ctx.fillStyle = o.fill || tint(col, 0.18); ctx.fill(); ctx.strokeStyle = col; ctx.stroke(); }
      if (txt) { ctx.fillStyle = o.ghost ? C.dim : C.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(txt, 0, size * 0.03); }
    }
    ctx.restore();
    return { x: x - w / 2, y: y - size / 2, w, h: size };
  }
  // MOTIF: GPU chip centered at (x,y); cores flicker with busy/phase
  function gpuBlock(ctx, x, y, w, h, o) {
    o = o || {};
    const H = Hof(ctx), col = o.color || C.accent, busy = clamp(o.busy == null ? 0.3 : o.busy), ph = o.phase || 0;
    const s = o.t == null ? 1 : pop(o.t);
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    if (s > 0.001) {
      ctx.translate(x, y); ctx.scale(s, s);
      ctx.fillStyle = tint(col, 0.55);
      for (let i = 0; i < 6; i++) {
        const px_ = -w / 2 + w * (i + 0.5) / 6 - w * 0.025;
        ctx.fillRect(px_, -h / 2 - h * 0.06, w * 0.05, h * 0.06); ctx.fillRect(px_, h / 2, w * 0.05, h * 0.06);
      }
      rr(ctx, -w / 2, -h / 2, w, h, Math.min(w, h) * 0.08);
      ctx.fillStyle = tint(col, 0.08 + 0.1 * busy); ctx.fill();
      ctx.strokeStyle = col; ctx.lineWidth = Math.max(2, H * 0.003); ctx.stroke();
      const ls = px('label', H);
      ctx.font = fontPx(ls, 700); ctx.fillStyle = C.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(o.label || 'GPU', 0, -h / 2 + ls * 1.0);
      const cols = 6, rows = 3, gx0 = -w / 2 + w * 0.1, gy0 = -h / 2 + ls * 1.9, cw = w * 0.8 / cols, ch = (h / 2 - h * 0.08 - gy0) / rows;
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
        const i = r * cols + c, fl = 0.5 + 0.5 * Math.sin(ph * 0.35 + i * 1.7);
        rr(ctx, gx0 + c * cw + cw * 0.12, gy0 + r * ch + ch * 0.12, cw * 0.76, ch * 0.76, cw * 0.12);
        ctx.fillStyle = tint(col, 0.12 + 0.78 * busy * (0.35 + 0.65 * fl)); ctx.fill();
      }
    }
    ctx.restore();
    return { x: x - w / 2, y: y - h / 2, w, h };
  }
  // MOTIF: stacked memory (HBM) centered at (x,y)
  function memBlock(ctx, x, y, w, h, o) {
    o = o || {};
    const H = Hof(ctx), col = o.color || C.accent2, act = clamp(o.active || 0), s = o.t == null ? 1 : pop(o.t);
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    if (s > 0.001) {
      ctx.translate(x, y); ctx.scale(s, s);
      const L = 4, lh = h * 0.7 / L;
      for (let i = L - 1; i >= 0; i--) {
        const off = i * h * 0.05;
        rr(ctx, -w / 2 + off, -h / 2 + h * 0.3 + i * lh - off, w - h * 0.15, lh * 0.82, lh * 0.2);
        ctx.fillStyle = tint(col, 0.12 + 0.3 * act); ctx.fill();
        ctx.strokeStyle = col; ctx.lineWidth = Math.max(1.5, H * 0.0025); ctx.stroke();
      }
      ctx.font = fontPx(px('label', H), 700); ctx.fillStyle = C.ink; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(o.label || '显存 HBM', 0, -h / 2 + h * 0.12);
    }
    ctx.restore();
    return { x: x - w / 2, y: y - h / 2, w, h };
  }
  // MOTIF: KV Cache cell bar, left edge x, vertical center y; filled may be fractional
  function kvBar(ctx, x, y, w, h, o) {
    o = o || {};
    const H = Hof(ctx), col = o.color || C.accent, n = Math.max(1, o.cells || 8), filled = o.filled || 0;
    const gap = Math.min(h * 0.18, w / n * 0.15), cw = (w - gap * (n - 1)) / n, top = y - h / 2;
    const fl = o.flash == null ? 0 : clamp(o.flash);
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    let lbH = 0;
    if (o.label) {
      const ls = px('label', H); lbH = ls * 1.4;
      ctx.font = fontPx(ls, 700); ctx.fillStyle = col; ctx.textAlign = 'left'; ctx.textBaseline = 'bottom';
      ctx.fillText(o.label, x, top - ls * 0.35);
    }
    for (let i = 0; i < n; i++) {
      const cx = x + i * (cw + gap), fr = clamp(filled - i);
      rr(ctx, cx, top, cw, h, h * 0.15);
      ctx.strokeStyle = tint(C.dim, 0.8); ctx.lineWidth = Math.max(1.5, H * 0.002); ctx.stroke();
      if (fr > 0) {
        ctx.save(); rr(ctx, cx, top, cw, h, h * 0.15); ctx.clip();
        ctx.fillStyle = tint(col, 0.55 + 0.35 * fl * (fr >= 1 ? 1 : 0)); ctx.fillRect(cx, top, cw * fr, h);
        ctx.restore();
      }
    }
    ctx.restore();
    return { x, y: top - lbH, w, h: h + lbH };
  }
  // MOTIF: bandwidth pipe from (x1,y1) toward (x2,y2) with flowing dashes
  function pipe(ctx, x1, y1, x2, y2, o) {
    o = o || {};
    const H = Hof(ctx), t = clamp(o.t == null ? 1 : o.t), col = o.color || C.accent2, lw = o.width || H * 0.03;
    const gl = clamp(o.glow || 0), ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t;
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    if (t > 0) {
      ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex, ey);
      ctx.strokeStyle = tint(col, 0.18 + 0.35 * gl); ctx.lineWidth = lw * (1 + 0.25 * gl); ctx.stroke();
      ctx.setLineDash([lw * 0.7, lw * 0.9]); ctx.lineDashOffset = -(o.flow || 0) * lw * 0.12 * (1 + 2 * gl);
      ctx.strokeStyle = tint(col, 0.6 + 0.4 * gl); ctx.lineWidth = lw * 0.35; ctx.stroke();
      ctx.setLineDash([]);
      if (o.label) {
        ctx.font = fontPx(px('label', H), 700); ctx.fillStyle = col; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
        ctx.fillText(o.label, (x1 + x2) / 2, Math.min(y1, y2) - lw * 0.9);
      }
    }
    ctx.restore();
    return { x: Math.min(x1, x2) - lw / 2, y: Math.min(y1, y2) - lw / 2, w: Math.abs(x2 - x1) + lw, h: Math.abs(y2 - y1) + lw };
  }
  // MOTIF: latency timer bar, left edge x, vertical center y, label above
  function timerBar(ctx, x, y, w, h, o) {
    o = o || {};
    const H = Hof(ctx), t = clamp(o.t || 0), col = o.color || C.accent, top = y - h / 2;
    ctx.save();
    ctx.globalAlpha *= clamp(o.alpha == null ? 1 : o.alpha);
    let lbH = 0;
    if (o.label) {
      const ls = px('label', H); lbH = ls * 1.5;
      ctx.font = fontPx(ls, 700); ctx.fillStyle = C.ink; ctx.textAlign = 'left'; ctx.textBaseline = 'bottom';
      ctx.fillText(o.label, x, top - ls * 0.4);
    }
    rr(ctx, x, top, w, h, h / 2); ctx.fillStyle = tint(C.dim, 0.18); ctx.fill();
    ctx.strokeStyle = tint(C.dim, 0.5); ctx.lineWidth = Math.max(1, H * 0.0015);
    for (let i = 1; i < 10; i++) { const tx = x + w * i / 10; ctx.beginPath(); ctx.moveTo(tx, top + h * 0.25); ctx.lineTo(tx, top + h * 0.75); ctx.stroke(); }
    if (t > 0) {
      rr(ctx, x, top, Math.max(h, w * t), h, h / 2); ctx.fillStyle = col; ctx.fill();
      ctx.beginPath(); ctx.arc(x + Math.max(h / 2, w * t - h / 2), y, h * 0.7, 0, Math.PI * 2);
      ctx.fillStyle = C.ink; ctx.fill();
    }
    ctx.restore();
    return { x, y: top - lbH, w, h: h + lbH };
  }

  return { title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe,
           tint, pop, tokenChip, gpuBlock, memBlock, kvBar, pipe, timerBar };
}