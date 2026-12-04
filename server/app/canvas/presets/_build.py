"""Source of the preset JSON files: `python -m app.canvas.presets._build` (from server/)
rewrites presets/<id>.json from the dicts below, so the JS helpers stay readable here.
Writes presets/<id>.json only."""
from __future__ import annotations

import json
from pathlib import Path

AW = "yihui-dev/awesome-opus5-5-videos"
AW_LIC = "MIT (list) / prompt by its author"
SC = "Vincentwei1021/video-shotcraft"
SC_LIC = "Apache-2.0"

SANS = '"Noto Sans CJK SC","Noto Sans CJK JP",sans-serif'
SERIF = '"Noto Serif CJK SC","Noto Sans CJK SC",serif'

# Seeded PRNG every helper set uses (Math.random is banned). mulberry32.
RNG = r"""
  // seeded PRNG (mulberry32): rng(seed)() -> [0, 1)
  function rng(seed) { let a = (seed | 0) ^ 0x9e3779b9;
    return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }"""

GRAIN = r"""
  // film grain: n tiny dots of colour c at alpha a, seeded (static per seed)
  function grain(ctx, W, H, seed, o) { o = o || {}; const r = rng(seed || 1);
    const n = o.n || Math.round(W * H / 900); ctx.save(); ctx.fillStyle = o.color || T.ink;
    ctx.globalAlpha *= (o.alpha == null ? 0.05 : o.alpha);
    for (let i = 0; i < n; i++) { const s = r() < 0.8 ? 1 : 2; ctx.fillRect(r() * W, r() * H, s, s); }
    ctx.restore(); }"""

GRID = r"""
  // background grid: thin lines every step px, every major-th line stronger
  function bgGrid(ctx, W, H, step, o) { o = o || {}; const major = o.major || 5;
    ctx.save(); ctx.strokeStyle = o.color || T.dim; ctx.lineWidth = o.width || 1;
    const a = o.alpha == null ? 0.12 : o.alpha;
    for (let i = 0, x = (o.ox || 0); x <= W; i++, x += step) {
      ctx.globalAlpha = (i % major === 0 ? a * 2 : a); ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, H); ctx.stroke(); }
    for (let i = 0, y = (o.oy || 0); y <= H; i++, y += step) {
      ctx.globalAlpha = (i % major === 0 ? a * 2 : a); ctx.beginPath(); ctx.moveTo(0, y + 0.5); ctx.lineTo(W, y + 0.5); ctx.stroke(); }
    ctx.restore(); }"""

VIGNETTE = r"""
  // radial vignette darkening the corners by strength (0..1)
  function vignette(ctx, W, H, strength, color) { ctx.save();
    const g = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.35, W / 2, H / 2, Math.max(W, H) * 0.75);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, color || 'rgba(0,0,0,' + (strength == null ? 0.45 : strength) + ')');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }"""

WOBBLE = r"""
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
    ctx.stroke(); ctx.restore(); }"""

SEAL = r"""
  // vermilion seal stamp (always vermilion unless o.color): square of size with 1-4 characters; o {t, color, ink, rot}
  function seal(ctx, x, y, size, text, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const s = size * (1 + 0.25 * (1 - t)); const r = rng(11);
    ctx.save(); ctx.translate(x, y); ctx.rotate(o.rot == null ? -0.05 : o.rot); ctx.globalAlpha *= t;
    ctx.fillStyle = o.color || '#b8322a'; ctx.fillRect(-s / 2, -s / 2, s, s);
    ctx.globalCompositeOperation = 'destination-out';
    for (let i = 0; i < 40; i++) { ctx.globalAlpha = 0.25 * t; ctx.fillRect(-s / 2 + r() * s, -s / 2 + r() * s, 1 + r() * 3, 1 + r() * 2); }
    ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = t;
    const chars = String(text || '').slice(0, 4).split(''); const per = chars.length > 1 ? 2 : 1;
    const fs = s * (per === 2 ? 0.4 : 0.66); ctx.fillStyle = o.ink || '#f6eee0';
    ctx.font = '700 ' + Math.round(fs) + 'px ' + T.font; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    if (per === 1) ctx.fillText(chars[0] || '', 0, 0);
    else chars.forEach((c, i) => { const col = 1 - Math.floor(i / 2), row = i % 2;
      ctx.fillText(c, (col - 0.5) * s * 0.44, (row - 0.5) * s * 0.44); });
    ctx.restore(); }"""

PRESETS = []

PRESETS.append({
    "id": "dark-keynote", "name": "暗场科技发布会",
    "summary": "近黑底 + 细网格，大字号无衬线，一青一橙两个强调色，适合 AI、云、芯片等技术原理讲解",
    "best_for": ["ai", "tech", "hardware", "product", "data"],
    "layout_hints": ["title", "diagram", "steps", "compare", "chart", "end"],
    "source": {"repo": AW, "item": "https://x.com/noah_z_zhang/status/2104408692816765393",
               "author": "@noah_z_zhang", "license": AW_LIC,
               "derived": "纯黑底 + 细网格纹理 + 利落的科技排版节奏（原作为 UI 动效片），配色与组件为我们自定"},
    "theme": {"bg": "#0a0c11", "ink": "#f2f4f8", "dim": "#8a93a6", "accent": "#4cc9f0",
              "accent2": "#ff9f43", "font": SANS},
    "type": {"title": 0.062, "subtitle": 0.044, "label": 0.033, "small": 0.027},
    "transition": {"in_frames": 12, "out_frames": 10, "enter": "fade+rise 20px",
                   "exit": "fade", "rule": "每段从空白网格背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutCubic", "reveal_by": 0.55, "beat_lead_frames": 4,
               "rhythm": "元素按 4-6 帧错峰入场，关键数字落定后静止 ≥1 秒"},
    "background": "近黑 #0a0c11 平涂，叠 48px 细网格（dim 色 10% 透明度，每第 5 条加倍），四角轻暗角；网格静止不动",
    "motifs": "圆角 8px 的深灰面板（#151922 填充、1px #262c38 描边），青色细线连接箭头，数据用等宽数字，关键元素外加 1px 青色描边而非发光",
    "do": ["一屏只讲一个结构，左对齐网格排版", "accent 青色 = 主角/当前步骤，accent2 橙色 = 代价/瓶颈/对比面",
           "图表用细线 + 实心小方块，数字大而少"],
    "dont": ["不用渐变彩虹和紫色霓虹", "不用发光光晕、镜头光斑", "不要满屏小字"],
    "prompt": ("Dark keynote look for technical explainers. Near-black flat background with a fine "
               "static 48 px grid (bgGrid) and a soft vignette; nothing moves in the background. "
               "Big clean sans-serif headings at the top-left safe margin, short labels, generous "
               "empty space, one idea per scene on a left-aligned grid. Panels are dark grey rounded "
               "rectangles with a 1 px border; arrows are thin cyan lines. Cyan (accent) marks the "
               "subject or the active step, orange (accent2) marks the cost, the bottleneck or the "
               "contrasting side; everything else is ink or dim. Motion: elements fade and rise 20 px "
               "with easeOutCubic, staggered by 4-6 frames, key numbers count up and then hold still "
               "for at least a second. No glow halos, no gradients, no rainbow colours."),
    "kit_extras": RNG + GRID + VIGNETTE,
    "kit_extras_demo": "k.bgGrid(ctx, W, H, Math.round(H * 0.045), {alpha: 0.08}); k.vignette(ctx, W, H, 0.5);",
})

PRESETS.append({
    "id": "paper-ink", "name": "宣纸白描",
    "summary": "米色宣纸底、墨色白描线稿、朱红印章与路线，适合中国历史、文化、古地图和人物故事",
    "best_for": ["history", "culture", "map", "story"],
    "layout_hints": ["title", "diagram", "steps", "quote", "end"],
    "source": {"repo": AW, "item": "https://x.com/dotey/status/2103964025683927166",
               "author": "@dotey", "license": AW_LIC,
               "derived": "“宣纸白描”画风 + 朱印 HUD + 书法大字关键词；古地图的淡墨山路与朱红路线取自 @NFT_Chen 的提示词集 (https://x.com/NFT_Chen/status/2107653056771068069)"},
    "theme": {"bg": "#efe6d2", "ink": "#2b2622", "dim": "#8c7f6d", "accent": "#b8322a",
              "accent2": "#3d5a6c", "font": SERIF},
    "type": {"title": 0.068, "subtitle": 0.046, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 16, "out_frames": 12, "enter": "墨线描出 + 淡入",
                   "exit": "fade", "rule": "每段从空白宣纸开始，结尾 out_frames 内淡出全部元素；卷与卷之间可用朱印盖下作为节点"},
    "motion": {"ease": "easeInOutSine", "reveal_by": 0.6, "beat_lead_frames": 5,
               "rhythm": "线稿按笔画顺序描出（wobblyLine 的 t 从 0 到 1），文字逐词出现，节奏舒缓"},
    "background": "宣纸色平涂 + 稀疏纤维与细颗粒（paperFiber，静态种子），四边极淡的墨色晕边；不用网格",
    "motifs": "墨色手绘线稿（轻微抖动、圆头笔触）、朱红方印（seal）、朱红虚线路线、竖排小字注释、淡墨远山",
    "do": ["每镜一个书法感的大字关键词 + 一幅线稿", "朱红只给印章、路线和最关键的一个词",
           "地图只画示意轮廓，标注地名与年代"],
    "dont": ["不要彩色填充和渐变", "不要科技感面板与发光", "不画写实人物肖像"],
    "prompt": ("Chinese xuan-paper line-drawing look. Warm rice-paper background with sparse fibres "
               "and grain (paperFiber), faint ink shading at the edges. Everything is drawn as ink "
               "line art: slightly wobbly round-cap strokes (wobblyLine) that draw on stroke by stroke, "
               "thin for detail, thicker for outlines; fills are rare, light ink washes at low alpha. "
               "Each scene has one large serif keyword set like calligraphy, plus one line drawing. "
               "Vermilion (accent) is reserved for seals (seal), routes on maps and the single key "
               "word; indigo (accent2) for water, secondary routes and the contrasting side. Labels "
               "are small serif text, sometimes set vertically. Maps are schematic outlines with "
               "place names and years, never realistic. Motion is calm: easeInOutSine, lines draw on "
               "over 20-40 frames, a seal may stamp in at the end of a scene."),
    "kit_extras": RNG + r"""
  // rice-paper texture: fibres + grain + edge shading, static for a seed
  function paperFiber(ctx, W, H, seed, o) { o = o || {}; const r = rng(seed || 3);
    ctx.save(); ctx.strokeStyle = o.color || T.dim; ctx.lineWidth = 1;
    for (let i = 0; i < (o.fibres || 140); i++) { const x = r() * W, y = r() * H, a = r() * 6.28, l = 6 + r() * 22;
      ctx.globalAlpha = 0.05 + r() * 0.08; ctx.beginPath(); ctx.moveTo(x, y);
      ctx.quadraticCurveTo(x + Math.cos(a) * l * 0.5 + r() * 4, y + Math.sin(a) * l * 0.5, x + Math.cos(a) * l, y + Math.sin(a) * l); ctx.stroke(); }
    ctx.fillStyle = o.color || T.dim;
    for (let i = 0; i < W * H / 1400; i++) { ctx.globalAlpha = 0.06 + r() * 0.06; ctx.fillRect(r() * W, r() * H, 1, 1); }
    const g = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.4, W / 2, H / 2, Math.max(W, H) * 0.7);
    g.addColorStop(0, 'rgba(60,45,30,0)'); g.addColorStop(1, 'rgba(60,45,30,0.16)');
    ctx.globalAlpha = 1; ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }""" + WOBBLE + SEAL,
    "kit_extras_demo": ("k.paperFiber(ctx, W, H, 3); "
                        "k.wobblyLine(ctx, [[W*0.1,H*0.75],[W*0.3,H*0.55],[W*0.45,H*0.68],[W*0.62,H*0.5],[W*0.85,H*0.7]], {width: H*0.004, wobble: H*0.003}); "
                        "k.wobblyLine(ctx, [[W*0.2,H*0.82],[W*0.5,H*0.6],[W*0.8,H*0.62]], {color: T.accent, width: H*0.004}); "
                        "k.seal(ctx, W*0.88, H*0.16, H*0.1, '长安');"),
})

PRESETS.append({
    "id": "lacquer-gold", "name": "玄底泥金",
    "summary": "深墨黑底、泥金线描与朱砂点缀、回纹边饰，庄重的史诗编年感，适合朝代更替与文明史",
    "best_for": ["history", "timeline", "culture", "story"],
    "layout_hints": ["title", "steps", "diagram", "quote", "end"],
    "source": {"repo": AW, "item": "https://x.com/dotey/status/2103964025683927166",
               "author": "@dotey", "license": AW_LIC,
               "derived": "“玄底泥金”画风与随时代变化的纹样边饰思路（回纹/云气纹），朱印卷号 HUD"},
    "theme": {"bg": "#15110d", "ink": "#eadbb4", "dim": "#8f7d5a", "accent": "#d4a64a",
              "accent2": "#b8402e", "font": SERIF},
    "type": {"title": 0.072, "subtitle": 0.048, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 14, "out_frames": 12, "enter": "金线描出 + 淡入",
                   "exit": "fade", "rule": "每段从空白玄色背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutQuart", "reveal_by": 0.55, "beat_lead_frames": 4,
               "rhythm": "金线 20-30 帧描出，大字随拍落下后静止；节点处朱印盖下"},
    "background": "深墨黑 #15110d 平涂，极淡暖色颗粒，上下各一条泥金回纹边饰带（fretBorder），四角暗角",
    "motifs": "泥金渐变线描（goldStroke）、回纹/云纹边饰带、朱砂圆点年代节点、竖排朝代名、卷轴式横向时间尺",
    "do": ["金色只用在线描、边饰和标题", "朱砂红只给年代节点与印章", "大字少而重，一屏一个朝代或一件事"],
    "dont": ["不要蓝紫科技色", "不要实心大色块", "不要密集小字表格"],
    "prompt": ("Epic chronicle look on black lacquer. Deep warm-black background with faint warm grain, "
               "a thin gold meander (Greek-key / hui-wen) border band at top and bottom (fretBorder) "
               "and dark corners. Drawings are gold line art with a subtle gold gradient (goldStroke) "
               "that draws on; no solid fills. Large serif headings in pale gold-ink, one dynasty or "
               "one event per scene, dynasty names may run vertically at the right edge. Cinnabar "
               "(accent2) only for year dots on a horizontal scroll-like timeline and for seals. "
               "Motion: easeOutQuart, gold lines draw on over 20-30 frames, the keyword lands on its "
               "beat and holds still. Solemn and spacious; no blue/purple tech colours, no glow."),
    "kit_extras": RNG + GRAIN + r"""
  // gold line with a soft gold gradient along its bounding box; pts [[x,y]..], o {t, width}
  function goldStroke(ctx, pts, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (!pts || pts.length < 2 || t <= 0) return; let x0 = 1e9, x1 = -1e9;
    pts.forEach((p) => { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); });
    const g = ctx.createLinearGradient(x0, 0, x1 + 1, 0);
    g.addColorStop(0, '#a8812f'); g.addColorStop(0.5, '#f1d48a'); g.addColorStop(1, '#b8903c');
    let total = 0; for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    ctx.save(); ctx.strokeStyle = g; ctx.lineWidth = o.width || 3; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.setLineDash([total * t, total + 1]); ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]); ctx.stroke(); ctx.restore(); }
  // meander (hui-wen) border band from x0 to x1 at y, cell size s; o {color, alpha, t}
  function fretBorder(ctx, x0, x1, y, s, o) { o = o || {}; const t = o.t == null ? 1 : o.t;
    ctx.save(); ctx.strokeStyle = o.color || T.accent; ctx.globalAlpha *= (o.alpha == null ? 0.7 : o.alpha);
    ctx.lineWidth = Math.max(1, s * 0.12); const n = Math.floor((x1 - x0) * Math.max(0, Math.min(1, t)) / s);
    ctx.beginPath(); ctx.moveTo(x0, y - s * 0.6); ctx.lineTo(x0 + n * s, y - s * 0.6); ctx.moveTo(x0, y + s * 0.6); ctx.lineTo(x0 + n * s, y + s * 0.6);
    for (let i = 0; i < n; i++) { const x = x0 + i * s; ctx.moveTo(x + s * 0.15, y + s * 0.4); ctx.lineTo(x + s * 0.15, y - s * 0.35);
      ctx.lineTo(x + s * 0.8, y - s * 0.35); ctx.lineTo(x + s * 0.8, y + s * 0.2); ctx.lineTo(x + s * 0.4, y + s * 0.2); ctx.lineTo(x + s * 0.4, y - s * 0.1); }
    ctx.stroke(); ctx.restore(); }""" + SEAL + VIGNETTE,
    "kit_extras_demo": ("k.grain(ctx, W, H, 5, {alpha: 0.05, color: '#d4a64a'}); "
                        "k.fretBorder(ctx, W*0.04, W*0.96, H*0.05, H*0.03); k.fretBorder(ctx, W*0.04, W*0.96, H*0.95, H*0.03); "
                        "k.goldStroke(ctx, [[W*0.12,H*0.7],[W*0.35,H*0.52],[W*0.55,H*0.64],[W*0.85,H*0.48]], {width: H*0.005}); "
                        "k.seal(ctx, W*0.86, H*0.2, H*0.09, '卷一'); k.vignette(ctx, W, H, 0.5);"),
})

PRESETS.append({
    "id": "blueprint", "name": "工程蓝图",
    "summary": "蓝图蓝底 + 白色网格与线框，虚线隐藏线、尺寸标注、剖面斜线，适合工程结构、硬件与系统架构",
    "best_for": ["engineering", "hardware", "tech", "process"],
    "layout_hints": ["title", "diagram", "steps", "compare", "end"],
    "source": {"repo": AW, "item": "https://x.com/heyiamnick/status/2109174851412119558",
               "author": "@heyiamnick", "license": AW_LIC,
               "derived": "其中“蓝图”一段的笔法：同色网格每五格加重、白色清晰线框、隐藏线虚线、细斜线填充；色值为我们调整"},
    "theme": {"bg": "#1a3aa8", "ink": "#f4f7ff", "dim": "#a9b9ec", "accent": "#ffd34d",
              "accent2": "#45f0dd", "font": SANS},
    "type": {"title": 0.06, "subtitle": 0.042, "label": 0.032, "small": 0.027},
    "transition": {"in_frames": 12, "out_frames": 10, "enter": "线框按笔画描出", "exit": "fade",
                   "rule": "每段从空白蓝图网格开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeInOutCubic", "reveal_by": 0.55, "beat_lead_frames": 4,
               "rhythm": "先描外轮廓，再出隐藏线与斜线填充，最后标尺寸与标签；镜头不动"},
    "background": "蓝图蓝平涂 + 白色网格（约 H/18 一格，12% 透明，每第 5 条 24%），极淡颗粒；网格静止",
    "motifs": "3-4px 白色线框，隐藏边用更细的虚线，剖面用细斜线（hatch），黄色尺寸标注线带端点短线和数字（dimLine），青色只标数据流",
    "do": ["所有图形用线框，不做实心填充", "黄色 = 尺寸、数值与注释，青色 = 数据/能量流向",
           "标签用小号大写/等宽感文字，贴着引线"],
    "dont": ["不要阴影、渐变与发光", "不要手绘抖动", "不要镜头移动或旋转"],
    "prompt": ("Engineering blueprint look. Flat blueprint-blue background with a static white grid "
               "(bgGrid, every fifth line stronger) and faint grain. Every object is drawn as a clean "
               "white wireframe, 3-4 px outlines, hidden edges as thinner dashed lines, cut faces "
               "filled with fine diagonal hatching (hatch); no solid fills, no shadows, no glow. "
               "Annotations are yellow (accent) dimension lines with end ticks and a number "
               "(dimLine) and small labels on leader lines; cyan (accent2) only for flows of data, "
               "power or fluid. The camera is a drafting table: locked and front-on. Motion: "
               "outlines draw on first (easeInOutCubic), then hidden lines and hatching, then "
               "dimensions and labels, timed to the beats."),
    "kit_extras": RNG + GRID + r"""
  // diagonal hatching clipped to the rect x,y,w,h; o {gap, color, alpha, angle}
  function hatch(ctx, x, y, w, h, o) { o = o || {}; const gap = o.gap || 8; ctx.save();
    ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip(); ctx.strokeStyle = o.color || T.ink;
    ctx.globalAlpha *= (o.alpha == null ? 0.5 : o.alpha); ctx.lineWidth = 1; ctx.beginPath();
    for (let d = -h; d < w; d += gap) { ctx.moveTo(x + d, y + h); ctx.lineTo(x + d + h, y); }
    ctx.stroke(); ctx.restore(); }
  // dimension line between two points with end ticks and centred text; o {t, color, off}
  function dimLine(ctx, x1, y1, x2, y2, text, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    if (t <= 0) return; const H = ctx.canvas.height; const a = Math.atan2(y2 - y1, x2 - x1), tk = H * 0.012;
    const xe = x1 + (x2 - x1) * t, ye = y1 + (y2 - y1) * t; ctx.save(); ctx.strokeStyle = ctx.fillStyle = o.color || T.accent;
    ctx.lineWidth = Math.max(1, H * 0.0018); ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(xe, ye);
    const nx = -Math.sin(a) * tk, ny = Math.cos(a) * tk; ctx.moveTo(x1 - nx, y1 - ny); ctx.lineTo(x1 + nx, y1 + ny);
    if (t >= 1) { ctx.moveTo(x2 - nx, y2 - ny); ctx.lineTo(x2 + nx, y2 + ny); } ctx.stroke();
    if (t >= 1 && text) { ctx.font = '600 ' + Math.round(H * 0.028) + 'px ' + T.font; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
      ctx.translate((x1 + x2) / 2, (y1 + y2) / 2); ctx.rotate(Math.abs(a) > 1.6 ? a + Math.PI : a); ctx.fillText(text, 0, -tk * 0.6); }
    ctx.restore(); }""",
    "kit_extras_demo": ("k.bgGrid(ctx, W, H, Math.round(H / 18), {color: '#ffffff', alpha: 0.1}); "
                        "ctx.save(); ctx.strokeStyle = T.ink; ctx.lineWidth = H*0.004; ctx.strokeRect(W*0.2, H*0.45, W*0.3, H*0.3); ctx.restore(); "
                        "k.hatch(ctx, W*0.2, H*0.45, W*0.1, H*0.3, {gap: H*0.015}); "
                        "k.dimLine(ctx, W*0.2, H*0.8, W*0.5, H*0.8, '1200 mm');"),
})

PRESETS.append({
    "id": "chalkboard", "name": "黑板粉笔",
    "summary": "墨绿黑板底、粉笔质感线条与手写感标注、黄蓝两色粉笔，适合课堂式原理讲解、数学与科学",
    "best_for": ["education", "math", "science", "process"],
    "layout_hints": ["title", "diagram", "steps", "compare", "end"],
    "source": {"repo": AW, "item": "https://x.com/superalesha/status/2103052154931970412",
               "author": "@superalesha", "license": AW_LIC,
               "derived": "其多画风短片中的“黑纸粉笔”一段（chalk on black paper）的质感思路；黑板色、粉笔笔触与讲解版式为我们自定"},
    "theme": {"bg": "#1e2a24", "ink": "#eeeee4", "dim": "#9aa79e", "accent": "#ffd166",
              "accent2": "#80c8f5", "font": SANS},
    "type": {"title": 0.064, "subtitle": 0.045, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 12, "out_frames": 12, "enter": "粉笔描出 + 淡入", "exit": "擦除式淡出",
                   "rule": "每段从擦干净的黑板开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutCubic", "reveal_by": 0.6, "beat_lead_frames": 5,
               "rhythm": "像老师边讲边写：先写标题，再一笔笔画图，最后圈出重点"},
    "background": "墨绿黑板平涂 + 粉笔灰斑（chalkDust：大块低透明度擦痕 + 细颗粒），四边略暗",
    "motifs": "粉笔线（chalkLine：2-3 道轻微错位的半透明笔画叠成）、粉笔圈重点、手写感箭头、黄色粉笔下划线",
    "do": ["黄色粉笔 = 重点/结论，蓝色粉笔 = 第二概念或对比", "图示简单，像能在黑板上画出来", "公式与关键词写大"],
    "dont": ["不要实心色块和面板阴影", "不要整齐的电脑图表风", "不要超过三种粉笔颜色"],
    "prompt": ("Classroom chalkboard look. Dark green slate background with faint eraser smudges and "
               "chalk dust (chalkDust), slightly darker edges. Everything is written or drawn in chalk: "
               "lines are 2-3 slightly offset translucent strokes (chalkLine) so they look dry and "
               "grainy; shapes are simple enough to draw by hand; panels are chalk outlines, never "
               "filled boxes. White chalk for most text and drawings, yellow chalk (accent) for the key "
               "result, circles and underlines, blue chalk (accent2) for the second idea. Headings "
               "are large; formulas and key words are big. Motion follows a teacher: the heading "
               "writes on first, then the diagram draws stroke by stroke on the beats, finally the "
               "key point is circled or underlined in yellow."),
    "kit_extras": RNG + r"""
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
    ctx.restore(); }""",
    "kit_extras_demo": ("k.chalkDust(ctx, W, H, 9); "
                        "k.chalkLine(ctx, W*0.12, H*0.7, W*0.6, H*0.45, {width: H*0.006}); "
                        "k.chalkLine(ctx, W*0.12, H*0.7, W*0.6, H*0.7, {width: H*0.006, color: T.accent2}); "
                        "k.chalkCircle(ctx, W*0.75, H*0.6, W*0.08, H*0.08, {width: H*0.005});"),
})

PRESETS.append({
    "id": "whiteboard", "name": "白板马克笔",
    "summary": "白板底、黑色马克笔手绘线条，只用红色强调关键点，蓝色做辅助，适合流程讲解与商业概念",
    "best_for": ["process", "education", "business", "science"],
    "layout_hints": ["title", "diagram", "steps", "compare", "end"],
    "source": {"repo": AW, "item": "https://x.com/tak3sh8/status/2103667481139441895",
               "author": "@tak3sh8", "license": AW_LIC,
               "derived": "“手绘白板动画讲解”的题材与形式；“白底黑马克笔、红色只强调关键点”的用色约束取自 @NFT_Chen 的提示词集 (https://x.com/NFT_Chen/status/2107653056771068069)"},
    "theme": {"bg": "#fafaf7", "ink": "#1d1f24", "dim": "#7b8088", "accent": "#e03131",
              "accent2": "#1c6fd6", "font": SANS},
    "type": {"title": 0.064, "subtitle": 0.045, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 10, "out_frames": 10, "enter": "马克笔描出", "exit": "fade",
                   "rule": "每段从干净白板开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutCubic", "reveal_by": 0.6, "beat_lead_frames": 4,
               "rhythm": "边讲边画：每个 beat 画出一个新元素，线条 12-20 帧描完"},
    "background": "近白暖灰平涂，极淡的擦拭残影（两三块 3% 灰斑），无网格",
    "motifs": "黑色马克笔手绘线（markerLine，轻微抖动、圆头）、手绘方框（markerBox）、手绘箭头、红笔圈重点和下划线、火柴人/简笔图标",
    "do": ["90% 的笔画是黑色", "红色只给每段最关键的一处", "蓝色用于第二个概念或数据"],
    "dont": ["不要彩色填充和面板阴影", "不要渐变与发光", "不要一屏超过 6 个元素"],
    "prompt": ("Hand-drawn whiteboard look. Off-white board with two or three faint eraser ghosts, no "
               "grid. Everything is drawn with a black marker: round-cap lines with a slight wobble "
               "(markerLine), hand-drawn boxes (markerBox) instead of panels, hand-drawn arrows, "
               "simple stick figures and icons. 90% of strokes are black; red (accent) is used once "
               "per scene for the single key point (a circle, an underline, a word); blue "
               "(accent2) for the second concept or numbers. Text is bold sans-serif set like neat "
               "handwriting, large. Motion: drawing as you talk, one new element per beat, each "
               "stroke drawn on over 12-20 frames with easeOutCubic. At most six elements per "
               "scene; lots of white space."),
    "kit_extras": RNG + WOBBLE + r"""
  // hand-drawn rectangle (4 wobbly sides, slight overshoot), drawn up to t; o {t, color, width, seed}
  function markerBox(ctx, x, y, w, h, o) { o = o || {}; const t = o.t == null ? 1 : Math.max(0, Math.min(1, o.t));
    const ov = Math.min(w, h) * 0.04, s = o.seed || 21;
    const sides = [[[x - ov, y], [x + w + ov, y]], [[x + w, y - ov], [x + w, y + h + ov]], [[x + w + ov, y + h], [x - ov, y + h]], [[x, y + h + ov], [x, y - ov]]];
    sides.forEach((p, i) => { const u = Math.max(0, Math.min(1, t * 4 - i)); if (u > 0) wobblyLine(ctx, p, {t: u, color: o.color, width: o.width || 3, wobble: o.wobble == null ? 1.2 : o.wobble, seed: s + i}); }); }
  // marker line alias with whiteboard defaults (black, 3 px, small wobble)
  function markerLine(ctx, pts, o) { o = o || {}; wobblyLine(ctx, pts, {t: o.t, color: o.color || T.ink, width: o.width || 3, wobble: o.wobble == null ? 1.2 : o.wobble, seed: o.seed}); }""",
    "kit_extras_demo": ("k.markerBox(ctx, W*0.1, H*0.45, W*0.25, H*0.2, {width: H*0.004}); "
                        "k.markerLine(ctx, [[W*0.36,H*0.55],[W*0.55,H*0.55]], {width: H*0.004}); "
                        "k.markerBox(ctx, W*0.56, H*0.45, W*0.25, H*0.2, {width: H*0.004, color: T.accent2}); "
                        "k.markerLine(ctx, [[W*0.58,H*0.7],[W*0.79,H*0.71]], {color: T.accent, width: H*0.005});"),
})

PRESETS.append({
    "id": "flat-infographic", "name": "明快扁平信息图",
    "summary": "深海军蓝底上的高饱和扁平色块、无描边几何、大数字，Kurzgesagt 式科普信息图，适合科学、数据与少儿科普",
    "best_for": ["science", "data", "kids", "education"],
    "layout_hints": ["title", "diagram", "chart", "compare", "steps", "end"],
    "source": {"repo": AW, "item": "https://x.com/NFT_Chen/status/2107653056771068069",
               "author": "@NFT_Chen", "license": AW_LIC,
               "derived": "其提示词集中“Kurzgesagt 式信息图（干净图形、大数字）”与“扁平 MG（纯色几何、无描边）”两条；@HenrygSing 的 Kurzgesagt 风格讲解 (https://x.com/HenrygSing/status/2106208175792050247) 作旁证；配色为我们自定"},
    "theme": {"bg": "#1f2d57", "ink": "#ffffff", "dim": "#9fb0d8", "accent": "#ffb703",
              "accent2": "#2ec4b6", "font": SANS},
    "type": {"title": 0.066, "subtitle": 0.046, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 10, "out_frames": 10, "enter": "弹性缩放出现 (scale 0.6→1)",
                   "exit": "fade+scale 0.95", "rule": "每段从空白深蓝背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutBack", "reveal_by": 0.55, "beat_lead_frames": 4,
               "rhythm": "图形逐个弹出，数字滚动计数后停住；形状可以轻微呼吸（±2% 缩放）"},
    "background": "深海军蓝平涂，中心略亮的大径向渐变，散布少量低透明度小圆点（星点）",
    "motifs": "无描边圆角色块（flatBlock：主色 + 底部 18% 深一档的阴影带）、甜甜圈占比图（donut）、超大数字、简单圆脸角色/图标",
    "do": ["每屏一个超大数字或一个形象", "黄色 = 主角/增长，青绿 = 对比/另一方", "形状简单、圆润、对称"],
    "dont": ["不要描边线框风", "不要写实纹理和照片感", "不要小而密的表格"],
    "prompt": ("Bright flat infographic look in the spirit of popular science channels. Deep navy "
               "background with a soft lighter radial centre and a few faint dots. Everything is flat "
               "geometry with no outlines: rounded blocks in saturated colours with a darker bottom "
               "band as the only shading (flatBlock), circles, simple round-faced icons. Data is one "
               "huge number per scene or a donut chart (donut); labels short and white. Yellow "
               "(accent) is the subject or growth, teal (accent2) the comparison; extra flat colours "
               "(coral #ff6b6b, sky #8ecae6) only inside illustrations. Motion: shapes pop in one by "
               "one with easeOutBack (scale 0.6 to 1), numbers count up and settle, settled shapes "
               "may breathe by 2%. No line-art, no textures, no dense tables."),
    "kit_extras": RNG + r"""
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
    ctx.restore(); }""",
    "kit_extras_demo": ("k.flatBackdrop(ctx, W, H, 4); "
                        "k.flatBlock(ctx, W*0.1, H*0.45, W*0.18, H*0.3, {}); "
                        "k.flatBlock(ctx, W*0.32, H*0.55, W*0.18, H*0.2, {color: T.accent2}); "
                        "k.donut(ctx, W*0.72, H*0.6, H*0.14, 0.68, {});"),
})

PRESETS.append({
    "id": "editorial", "name": "杂志社论",
    "summary": "深墨绿底、纸白高反差衬线大字、琥珀黄结构色与细栏线，像一本严肃杂志的跨页，适合观点、商业与文化评论",
    "best_for": ["opinion", "business", "culture", "story"],
    "layout_hints": ["title", "quote", "compare", "chart", "end"],
    "source": {"repo": AW, "item": "https://x.com/Gdgtify/status/2103458245213929495",
               "author": "@Gdgtify", "license": AW_LIC,
               "derived": "原作三色（底 #102820、纸 #F4E9D5、结构强调 #F2B544）与“高反差衬线 + 粗黑体承重词 + 克制等宽小字”的文学编辑排版思路"},
    "theme": {"bg": "#102820", "ink": "#f4e9d5", "dim": "#93a596", "accent": "#f2b544",
              "accent2": "#e58a6b", "font": SERIF},
    "type": {"title": 0.076, "subtitle": 0.05, "label": 0.034, "small": 0.026},
    "transition": {"in_frames": 14, "out_frames": 12, "enter": "按词组淡入 + 遮罩上移",
                   "exit": "fade", "rule": "每段从空白版面开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutQuart", "reveal_by": 0.6, "beat_lead_frames": 4,
               "rhythm": "文字按口播词组出现；栏线先划出再落字；不弹跳"},
    "background": "深墨绿平涂 + 极淡纸纹颗粒；版面用细栏线（columnRules）分成 12 栏网格，留白大",
    "motifs": "超大衬线引语与琥珀色大引号（quoteMark）、细横竖栏线、等宽小号 kicker 标签（kicker）、粗体承重词",
    "do": ["一屏一句话或一个数字，衬线大字压住版面", "琥珀黄 = 结构线与承重词，珊瑚色只给反方/风险",
           "小字标签用等宽感、字距拉开"],
    "dont": ["不要圆角卡片和图标堆叠", "不要渐变、发光和弹跳动画", "不要居中对称的 PPT 版式"],
    "prompt": ("Literary magazine-spread look. Deep ink-green background with faint paper grain; a "
               "12-column grid made visible by a few thin hairline rules (columnRules). Typography "
               "carries the scene: one large high-contrast serif sentence or number per scene, set "
               "flush left, with the load-bearing word heavier and in amber (accent); small "
               "letter-spaced kicker labels above headings (kicker). Quotes get a big amber quote "
               "mark (quoteMark). Charts are minimal: hairline axes, amber bars, labels in small "
               "type. Coral (accent2) only for the opposing view or the risk. Motion: hairlines draw "
               "first, then words appear phrase by phrase on the narration (easeOutQuart, a short "
               "masked rise), nothing bounces. No rounded cards, icons or centred slide layouts."),
    "kit_extras": RNG + GRAIN + r"""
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
    ctx.restore(); return cx - x; }""",
    "kit_extras_demo": ("k.grain(ctx, W, H, 2, {alpha: 0.04}); k.columnRules(ctx, W, H, 12); "
                        "k.kicker(ctx, 'Opinion 观点', W*0.06, H*0.4); "
                        "k.quoteMark(ctx, W*0.06, H*0.5, H*0.12); "
                        "ctx.save(); ctx.fillStyle = T.ink; ctx.font = `400 ${Math.round(H*0.05)}px ${T.font}`; ctx.fillText('地板属于我们', W*0.16, H*0.6); ctx.restore();"),
})

PRESETS.append({
    "id": "neon-timeline", "name": "霓虹年表",
    "summary": "近黑紫底、品红与青色霓虹发光的大号年份、线描事件图与横向时间轴，适合科技史、发展历程与年表",
    "best_for": ["timeline", "ai", "tech", "data"],
    "layout_hints": ["title", "steps", "chart", "compare", "end"],
    "source": {"repo": AW, "item": "https://x.com/rpa_dake/status/2104466394859593915",
               "author": "@rpa_dake", "license": AW_LIC,
               "derived": "“霓虹调的年号砸入 + 每年事件用线描逐步补画”的年表结构；“历史片的气势来自场面砸下的间隔”这一节奏观点（意译）"},
    "theme": {"bg": "#08070f", "ink": "#f5f3ff", "dim": "#7d7999", "accent": "#ff3ea5",
              "accent2": "#29e7ff", "font": SANS},
    "type": {"title": 0.07, "subtitle": 0.048, "label": 0.034, "small": 0.027},
    "transition": {"in_frames": 8, "out_frames": 8, "enter": "年份砸入 (scale 1.4→1 + 霓虹闪亮)",
                   "exit": "fade", "rule": "每段从空白暗场开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeOutExpo", "reveal_by": 0.5, "beat_lead_frames": 3,
               "rhythm": "年份在 beat 上砸入后静止，事件线描随后 15-25 帧描出；节拍感来自停顿"},
    "background": "近黑紫平涂 + 极淡扫描线（scanlines，4px 间距 4% 透明）+ 底部一条暗色时间轴；不要网格",
    "motifs": "霓虹发光大号年份（neonText：shadowBlur 发光 + 白芯）、时间轴刻度与节点（timelineAxis）、单线描事件图标、青色连接线",
    "do": ["一屏一个年份 + 一件事", "品红 = 年份与里程碑，青色 = 连线与次要信息", "发光只给年份和当前节点"],
    "dont": ["不要满屏发光", "不要彩虹渐变", "不要多于一个年份同时砸入"],
    "prompt": ("Neon timeline look for histories of technology. Near-black violet background with very "
               "faint scanlines (scanlines) and a dark horizontal timeline axis near the bottom of the "
               "safe area (timelineAxis) whose current node lights up. Each scene slams one big year "
               "onto the screen in magenta neon (neonText: glow plus a white core) on its beat "
               "(easeOutExpo, scale 1.4 to 1), it then holds still while the event is drawn next to "
               "it as single-weight line art in cyan (accent2) over 15-25 frames, with one short "
               "label. Glow is only for the year and the active node; all other lines are crisp. "
               "Energy comes from the pause between slams, not from constant motion. No rainbow "
               "gradients, never two years slamming at once."),
    "kit_extras": RNG + r"""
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
    ctx.restore(); }""",
    "kit_extras_demo": ("k.scanlines(ctx, W, H, 4); "
                        "k.timelineAxis(ctx, W*0.08, W*0.92, H*0.74, 5, 2, {labels: ['1996','1998','2004','2010','2015']}); "
                        "k.neonText(ctx, '2004', W*0.08, H*0.55, {size: H*0.14}); "
                        "ctx.save(); ctx.strokeStyle = T.accent2; ctx.lineWidth = H*0.004; ctx.strokeRect(W*0.6, H*0.42, W*0.2, H*0.18); ctx.restore();"),
})

PRESETS.append({
    "id": "pixel-16bit", "name": "16 位像素",
    "summary": "复古游戏机配色、像素字体、硬边像素块与逐帧步进动画，适合科技发展史、游戏化讲解与轻松题材",
    "best_for": ["games", "timeline", "tech", "kids"],
    "layout_hints": ["title", "steps", "compare", "diagram", "end"],
    "source": {"repo": AW, "item": "https://x.com/NFT_Chen/status/2107653056771068069",
               "author": "@NFT_Chen", "license": AW_LIC,
               "derived": "其提示词集中“16 位像素典故、每段硬切”一条；@xodud_rkd 的像素版人类进步史 (https://x.com/xodud_rkd/status/2106732228181160324) 与 @PluginPlay__ 的像素 LLM 史 (https://x.com/PluginPlay__/status/2103910844677472343) 作同类参照；调色板为我们自选"},
    "theme": {"bg": "#1a1c2c", "ink": "#f4f4f4", "dim": "#94b0c2", "accent": "#ffcd75",
              "accent2": "#38b764", "font": '"Unifont","Noto Sans Mono CJK SC","Noto Sans CJK SC",monospace'},
    "type": {"title": 0.066, "subtitle": 0.048, "label": 0.036, "small": 0.03},
    "transition": {"in_frames": 6, "out_frames": 6, "enter": "像素溶解出现 (dither)", "exit": "硬切前 6 帧像素溶解",
                   "rule": "每段从空白背景开始，结尾 out_frames 内以像素溶解淡出全部元素"},
    "motion": {"ease": "steps", "reveal_by": 0.5, "beat_lead_frames": 2,
               "rhythm": "动画按 4 帧一步跳变（12fps 观感），元素逐格移动；文字逐字打出"},
    "background": "深靛蓝平涂 + 底部一条像素地面/草地带；可加稀疏像素星点；一切坐标对齐到像素格（cell = H/90）",
    "motifs": "硬边像素块（pxRect 对齐格子）、像素小精灵图（pxSprite：字符串行定义）、对话框式面板（双线像素边框）、像素进度条",
    "do": ["所有坐标和尺寸对齐到像素格", "金黄 = 主角/得分，绿色 = 成功/下一步", "文字少，像游戏对话框"],
    "dont": ["不要抗锯齿圆角、渐变和柔和阴影", "不要平滑缓动（用步进）", "不要细线"],
    "prompt": ("16-bit pixel-art look. Deep indigo background with a pixel ground strip and a few pixel "
               "stars; every position and size snaps to a pixel cell of about H/90 (pxRect). Objects "
               "are small sprites defined as rows of characters (pxSprite) in a 16-colour retro "
               "palette (ink, dim, gold accent, green accent2 plus #b13e53, #ef7d57, #41a6f6, "
               "#5d275d). Panels look like game dialogue boxes: dark fill with a double pixel border. "
               "Text uses the pixel font, short, typed on letter by letter. Gold (accent) is the hero "
               "or score, green (accent2) success or the next step. Motion is stepped, not smooth: "
               "positions update every 4 frames (ease 'steps'), things move cell by cell; scenes "
               "end with a short pixel dissolve. No anti-aliased curves, gradients or thin lines."),
    "kit_extras": RNG + r"""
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
    for (let y = 0; y < H; y += c) for (let x = 0; x < W; x += c) if (r() < p) ctx.fillRect(x, y, c, c); ctx.restore(); }""",
    "kit_extras_demo": ("k.pxRect(ctx, 0, H*0.8, W, H*0.2, {color: '#257179'}); k.pxRect(ctx, 0, H*0.8, W, H*0.02, {color: T.accent2}); "
                        "k.pxSprite(ctx, ['..yy..','.yyyy.','yyyyyy','.y..y.'], W*0.2, H*0.6, H*0.03, {y: T.accent}); "
                        "k.pxBox(ctx, W*0.45, H*0.45, W*0.45, H*0.25, {}); k.pxDissolve(ctx, W, H, 0.1, 3);"),
})

PRESETS.append({
    "id": "math-dark", "name": "深色数学动画",
    "summary": "深灰黑底、蓝黄两色、坐标轴与函数曲线逐步画出、公式逐项出现，3Blue1Brown 式，适合数学、物理与算法原理",
    "best_for": ["math", "science", "education", "data"],
    "layout_hints": ["title", "diagram", "chart", "steps", "end"],
    "source": {"repo": AW, "item": "https://x.com/NFT_Chen/status/2107653056771068069",
               "author": "@NFT_Chen", "license": AW_LIC,
               "derived": "其提示词集中“3Blue1Brown 式数学可视化：深色底、图形真实变换、公式逐项出现后定格”一条；@_eleanorina 的 3b1b 式讲解 (https://x.com/_eleanorina/status/2107841006909653042) 作同类参照；配色为我们自定"},
    "theme": {"bg": "#111418", "ink": "#ece9e1", "dim": "#7d8590", "accent": "#f7c548",
              "accent2": "#58c4dd", "font": SANS},
    "type": {"title": 0.06, "subtitle": 0.044, "label": 0.034, "small": 0.028},
    "transition": {"in_frames": 14, "out_frames": 12, "enter": "线条描出 / 公式逐项淡入",
                   "exit": "fade", "rule": "每段从空白深色背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"ease": "easeInOutCubic", "reveal_by": 0.6, "beat_lead_frames": 5,
               "rhythm": "图形做真实的变换（移动、拼合、伸缩）而不是淡入淡出替换；公式一项一项出现，最后定格"},
    "background": "深灰黑平涂，无纹理；需要时画极淡的坐标网格（dim 6%）",
    "motifs": "带刻度坐标轴（axes）、逐步画出的函数曲线（plotFn）、衬线斜体公式（formula）、蓝色几何体、黄色高亮当前项",
    "do": ["蓝色 = 对象/几何体，黄色 = 当前在讲的量或项", "一次只变换一件东西，变换过程看得见", "公式大而居中，关键项高亮"],
    "dont": ["不要装饰性图标和面板", "不要纹理与发光", "不要瞬间替换画面（要看得到变形过程）"],
    "prompt": ("Dark mathematical animation look in the spirit of 3Blue1Brown. Flat dark grey-black "
               "background, no texture; a very faint coordinate grid only when the scene has a plot. "
               "Objects are clean geometry: blue (accent2) shapes and curves with thin light "
               "outlines; yellow (accent) highlights the quantity or term being discussed. Axes have "
               "small ticks and labels (axes); curves draw on progressively (plotFn); formulas are "
               "large, set in a serif italic (formula) and appear term by term, the current term in "
               "yellow, then the result holds still. Show real transformations: shapes move, split, "
               "rearrange and stretch with easeInOutCubic over 20-40 frames rather than cutting or "
               "cross-fading. One change at a time. No icons, panels, glow or decoration."),
    "kit_extras": RNG + r"""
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
    ctx.restore(); return tot; }""",
    "kit_extras_demo": ("k.axes(ctx, W*0.1, H*0.78, W*0.4, H*0.42, 5, {xLabel: 'x', yLabel: 'y'}); "
                        "k.plotFn(ctx, (u) => u * u, W*0.1, H*0.78, W*0.4, H*0.42, {}); "
                        "k.formula(ctx, [{s: 'S = '}, {s: 'π', hi: true}, {s: 'r²'}], W*0.74, H*0.6, {});"),
})

PRESETS.append({
    "id": "shotcraft-promo", "name": "电影感产品宣传",
    "summary": "午夜蓝底、超大粗体字、硬切 + 白闪、每个词卡在节拍上，产品发布片的节奏，适合产品功能介绍与开场/收尾",
    "best_for": ["product", "business", "tech", "ai"],
    "layout_hints": ["title", "quote", "compare", "steps", "end"],
    "source": {"repo": SC, "item": "https://github.com/Vincentwei1021/video-shotcraft/blob/main/references/aesthetic-rules.md",
               "author": "@Vincentwei1021", "license": SC_LIC,
               "derived": "shotcraft 的 Midnight 色板 (template/src/themes/palettes.json)、审美准则 R1/R4/Q4/Q11（关键信息落定后 hold、全画面冲击 ≤3 处、光效只给主角一次、要读的字有最低字高）、trailer-grammar / beat-cut 镜头卡的硬切与白闪；“黑底橙字、每词卡一拍”的卡点排版取自 @NFT_Chen (https://x.com/NFT_Chen/status/2107653056771068069)"},
    "theme": {"bg": "#090f1a", "ink": "#f0f5ff", "dim": "#9babbe", "accent": "#61d9ef",
              "accent2": "#ffa23a", "font": SANS},
    "type": {"title": 0.085, "subtitle": 0.058, "label": 0.04, "small": 0.032},
    "transition": {"in_frames": 6, "out_frames": 6, "enter": "硬切入 + 4 帧白闪衰减", "exit": "快速淡出（近似硬切）",
                   "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素；整画面白闪全片 ≤3 次，只放在最强的节拍上"},
    "motion": {"ease": "easeOutExpo", "reveal_by": 0.45, "beat_lead_frames": 2,
               "rhythm": "每个关键词卡在一个 beat 上砸入（scale 1.25→1），落定后 hold ≥30 帧；批量元素越来越快地入场，满板后静止 15 帧"},
    "background": "午夜蓝平涂 + 极淡的底部径向提亮；无网格无纹理，留白多",
    "motifs": "超大粗体关键词（slamWord）、整画面白闪（flash，4 帧衰减）、细青色下划线、圆角 12px 的深色功能卡（#111c2c，1px #293b52 边）",
    "do": ["一屏最多一个大字 + 一行副标", "要读的字 ≥ 帧高 4%，副标 ≥ 3%", "关键信息落定后静止至少 1 秒"],
    "dont": ["不要逐拍晃动整个画面", "不要给每张卡都加扫光", "不要匀速直线运动（一律缓动、非均匀错峰）"],
    "prompt": ("Cinematic product-promo look. Midnight-blue background, a faint lighter glow at the "
               "bottom, no grid or texture. Typography is the hero: one huge bold word or short line "
               "per beat (slamWord: lands on its beat with easeOutExpo, scale 1.25 to 1, then holds "
               "still at least 30 frames), one smaller subtitle line under it. Text people must "
               "read is at least 4% of the frame height. Feature cards are dark rounded panels with a "
               "1 px border, entering faster and faster with uneven stagger, then the full board "
               "rests 15 frames. Cyan (accent) is the product, orange (accent2) the pain point. A "
               "4-frame white flash (flash) may mark at most three of the strongest beats in the whole "
               "video; never pulse the whole frame on every beat, no sheen sweeps on every card, no "
               "linear motion. Scenes enter as hard cuts."),
    "kit_extras": RNG + r"""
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
    g.addColorStop(0, 'rgba(97,217,239,0.12)'); g.addColorStop(1, 'rgba(97,217,239,0)'); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore(); }""",
    "kit_extras_demo": ("k.promoBackdrop(ctx, W, H); "
                        "k.slamWord(ctx, '快十倍', W*0.06, H*0.55, f, 10, {size: H*0.16, color: T.accent}); "
                        "ctx.save(); ctx.fillStyle = '#111c2c'; ctx.strokeStyle = '#293b52'; ctx.beginPath(); ctx.roundRect(W*0.6, H*0.42, W*0.32, H*0.26, 12); ctx.fill(); ctx.stroke(); ctx.restore(); "
                        "k.flash(ctx, W, H, f, 8, {});"),
})


def static_preview(pid: str, work: Path) -> Path:
    """Fallback preview without Bedrock: the preset's demo frame (kit_extras_demo + theme type)
    under four scene titles of the fixed storyboard, as the same 2x2 1280 px JPEG (<= 150 KB).
    Writes previews/<id>.jpg and previews/runs/<id>.json ({"kind": "static"})."""
    import io

    from PIL import Image

    from .. import page
    from . import PREVIEWS, demo_draw, get_preset, kit_extras_js, preview_path, seed_style
    p = get_preset(pid)
    titles = ["LLM 推理的两个阶段", "Prefill：一次读完整段提示词", "Decode：一次只生成一个词", "小结"]
    scenes = [{"id": f"s{i}", "title": t} for i, t in enumerate(titles)]
    codes = {s["id"]: demo_draw(p, s["title"]) for s in scenes}
    html = page.build_page(scenes, [60] * 4, codes, 1280, 720, kit_js=kit_extras_js(p),
                           style=seed_style(p))
    work.mkdir(parents=True, exist_ok=True)
    pg = page.write_page(work, html)
    paths, errors = page.render_stills(pg, [30, 90, 150, 210], work / pid, 1280, 720, prefix=pid)
    if errors:
        raise RuntimeError(f"{pid}: {errors}")
    im = Image.open(io.BytesIO(page.contact_sheet(paths, cols=2, cell_w=640))).convert("RGB")
    for q in (85, 75, 65, 55):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= 150 * 1024:
            break
    out = preview_path(pid)
    out.write_bytes(buf.getvalue())
    (PREVIEWS / "runs").mkdir(parents=True, exist_ok=True)
    (PREVIEWS / "runs" / f"{pid}.json").write_text(json.dumps(
        {"id": pid, "kind": "static", "cost_usd": 0, "note": "demo frame of kit_extras; the "
         "live design run was skipped to stay inside the Bedrock budget"},
        ensure_ascii=False, indent=1) + "\n")
    return out


def main() -> None:
    import sys
    d = Path(__file__).resolve().parent
    if sys.argv[1:2] == ["previews"]:
        import tempfile
        work = Path(tempfile.mkdtemp(prefix="preset_prev_"))
        for pid in sys.argv[2:]:
            print("wrote", static_preview(pid, work))
        return
    for p in PRESETS:
        (d / f"{p['id']}.json").write_text(json.dumps(p, ensure_ascii=False, indent=1) + "\n")
    print("wrote", len(PRESETS), "presets")


if __name__ == "__main__":
    main()
