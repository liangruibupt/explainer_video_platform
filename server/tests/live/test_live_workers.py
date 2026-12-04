"""LIVE smoke of one SceneWorker.run against Bedrock Opus 5.5 (opt-in: RUN_LIVE=1).

A 2-scene group of the topic 'LLM 推理的 Prefill 和 Decode' at 1920x1080, ~200 frames each,
with a hand-written style.json + kit.js and a reference sample draw(). Output goes to
EVP_LIVE_OUT (default: a temp dir): scenes_code/, agents/g0.json, stills/g0/, final_*.png.
"""
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from app.canvas import page
from app.canvas.workers import SceneWorker, WorkContext

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="live Bedrock smoke")

STYLE = {
    "theme": {"bg": "#141210", "ink": "#f4ede4", "dim": "#9a8f85", "accent": "#e0603f",
              "accent2": "#7fb0c8", "font": '"Noto Sans CJK SC","PingFang SC",sans-serif'},
    "type": {"title": 0.06, "subtitle": 0.042, "label": 0.032, "small": 0.026},
    "safe": {"caption_bottom": 0.16, "margin_x": 0.06, "margin_top": 0.07},
    "transition": {"in_frames": 12, "out_frames": 10, "enter": "fade+rise 24px", "exit": "fade",
                   "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"reveal_by": 0.6, "ease": "easeOutCubic", "beat_lead_frames": 4},
    "motifs": [{"name": "token", "helper": "token", "desc": "一个 token 方块；输入 token 用 accent2，生成 token 用 accent"},
               {"name": "gpu", "helper": "gpu", "desc": "GPU 芯片图标，表示计算"}],
    "kit_api": [
        {"name": "title", "sig": "title(ctx, text, a)", "desc": "左上角标题，a=alpha"},
        {"name": "panel", "sig": "panel(ctx, lines, x, y, opts) -> {w,h}", "desc": "圆角面板+多行文字，按 measureText 定宽；opts {size, color, fill, pad, a, align:'left'|'center'}"},
        {"name": "label", "sig": "label(ctx, text, x, y, opts)", "desc": "单行文字；opts {size, color, a, align}"},
        {"name": "arrow", "sig": "arrow(ctx, x1, y1, x2, y2, opts)", "desc": "带箭头的线；opts {color, width, a, t:0..1 画出比例}"},
        {"name": "token", "sig": "token(ctx, x, y, s, text, opts)", "desc": "token 方块，左上角 x,y 边长 s；opts {color, a, glow}"},
        {"name": "gpu", "sig": "gpu(ctx, cx, cy, s, opts)", "desc": "GPU 芯片，中心 cx,cy 宽 s；opts {a, busy:0..1 发光强度}"},
        {"name": "ease", "sig": "ease(t)", "desc": "easeOutCubic，t 自动夹到 0..1"},
        {"name": "reveal", "sig": "reveal(f, at, dur)", "desc": "从帧 at 开始 dur 帧内 0→1（已 ease）"},
        {"name": "beat", "sig": "beat(word)", "desc": "当前分镜该关键词的帧号或 null"},
        {"name": "enter", "sig": "enter(f)", "desc": "入场 alpha"},
        {"name": "exit", "sig": "exit(f, n)", "desc": "出场 alpha"},
        {"name": "rand", "sig": "rand(seed) -> () => number", "desc": "确定性随机数"},
        {"name": "wrap", "sig": "wrap(ctx, text, maxW) -> [lines]", "desc": "按宽度折行（中文按字）"},
    ],
    "notes": "accent2(蓝)=输入/已知，accent(橙)=新生成/瓶颈；dim 用于说明文字。",
}

KIT = r"""function makeKit(T) {
  const H = () => T.H || 1080;
  const clamp = (t) => Math.max(0, Math.min(1, t));
  const ease = (t) => 1 - Math.pow(1 - clamp(t), 3);
  const st = T.style || {};
  const ty = st.type || {title: 0.06, label: 0.032};
  const tr = st.transition || {in_frames: 12, out_frames: 10};
  function font(ctx, size, w) { ctx.font = `${w || 500} ${Math.round(size)}px ${T.font}`; }
  function wrap(ctx, text, maxW) {
    const out = []; let line = '';
    for (const ch of String(text)) {
      if (ctx.measureText(line + ch).width > maxW && line) { out.push(line); line = ch; }
      else line += ch;
    }
    if (line) out.push(line);
    return out;
  }
  function rr(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  return {
    ease, wrap,
    reveal(f, at, dur) { return ease((f - at) / Math.max(1, dur)); },
    beat(word) { const b = (T.sceneBeats || []).find((x) => x.word === word); return b ? b.frame : null; },
    enter(f) { return ease(f / (tr.in_frames || 12)); },
    exit(f, n) { return clamp((n - 1 - f) / (tr.out_frames || 10)); },
    rand(seed) { let s = (seed >>> 0) || 1; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; },
    title(ctx, text, a) {
      const h = ctx.canvas.height, w = ctx.canvas.width;
      ctx.save(); ctx.globalAlpha *= (a == null ? 1 : a); ctx.fillStyle = T.ink;
      font(ctx, h * ty.title, 700); ctx.textBaseline = 'top';
      ctx.fillText(text, w * 0.06, h * 0.07);
      ctx.fillStyle = T.accent; ctx.fillRect(w * 0.06, h * 0.07 + h * ty.title * 1.25, h * 0.08, h * 0.006);
      ctx.restore();
    },
    label(ctx, text, x, y, o) {
      o = o || {}; const h = ctx.canvas.height;
      ctx.save(); ctx.globalAlpha *= (o.a == null ? 1 : o.a); ctx.fillStyle = o.color || T.ink;
      font(ctx, o.size || h * ty.label, o.weight || 500); ctx.textAlign = o.align || 'left';
      ctx.textBaseline = 'middle'; ctx.fillText(text, x, y); ctx.restore();
    },
    panel(ctx, lines, x, y, o) {
      o = o || {}; const h = ctx.canvas.height; const size = o.size || h * ty.label;
      const pad = o.pad || size * 0.7;
      ctx.save(); font(ctx, size, o.weight || 500);
      const ls = Array.isArray(lines) ? lines : [lines];
      const w = Math.max(...ls.map((l) => ctx.measureText(l).width)) + pad * 2;
      const ph = ls.length * size * 1.4 + pad * 2 - size * 0.4;
      const x0 = o.align === 'center' ? x - w / 2 : x;
      ctx.globalAlpha *= (o.a == null ? 1 : o.a);
      rr(ctx, x0, y, w, ph, size * 0.45); ctx.fillStyle = o.fill || 'rgba(255,255,255,0.06)'; ctx.fill();
      ctx.strokeStyle = o.stroke || 'rgba(255,255,255,0.18)'; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'top';
      ls.forEach((l, i) => ctx.fillText(l, x0 + pad, y + pad + i * size * 1.4));
      ctx.restore(); return {w, h: ph, x: x0};
    },
    arrow(ctx, x1, y1, x2, y2, o) {
      o = o || {}; const t = o.t == null ? 1 : clamp(o.t); if (t <= 0) return;
      const ex = x1 + (x2 - x1) * t, ey = y1 + (y2 - y1) * t; const lw = o.width || 4;
      ctx.save(); ctx.globalAlpha *= (o.a == null ? 1 : o.a); ctx.strokeStyle = ctx.fillStyle = o.color || T.dim;
      ctx.lineWidth = lw; ctx.lineCap = 'round'; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(ex, ey); ctx.stroke();
      const an = Math.atan2(y2 - y1, x2 - x1), s = lw * 4;
      ctx.beginPath(); ctx.moveTo(ex, ey); ctx.lineTo(ex - s * Math.cos(an - 0.45), ey - s * Math.sin(an - 0.45));
      ctx.lineTo(ex - s * Math.cos(an + 0.45), ey - s * Math.sin(an + 0.45)); ctx.closePath(); ctx.fill(); ctx.restore();
    },
    token(ctx, x, y, s, text, o) {
      o = o || {}; const c = o.color || T.accent2;
      ctx.save(); ctx.globalAlpha *= (o.a == null ? 1 : o.a);
      if (o.glow) { ctx.shadowColor = c; ctx.shadowBlur = s * 0.5 * o.glow; }
      rr(ctx, x, y, s, s, s * 0.18); ctx.fillStyle = c; ctx.fill(); ctx.shadowBlur = 0;
      if (text) { ctx.fillStyle = T.bg; font(ctx, s * 0.42, 700); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText(text, x + s / 2, y + s / 2 + 1); }
      ctx.restore();
    },
    gpu(ctx, cx, cy, s, o) {
      o = o || {}; const busy = clamp(o.busy || 0); const h = s * 0.62;
      ctx.save(); ctx.globalAlpha *= (o.a == null ? 1 : o.a);
      ctx.strokeStyle = T.dim; ctx.lineWidth = 3;
      for (let i = 0; i < 7; i++) { const px = cx - s * 0.42 + i * s * 0.14;
        ctx.beginPath(); ctx.moveTo(px, cy - h / 2 - s * 0.06); ctx.lineTo(px, cy + h / 2 + s * 0.06); ctx.stroke(); }
      if (busy > 0) { ctx.shadowColor = T.accent; ctx.shadowBlur = s * 0.25 * busy; }
      rr(ctx, cx - s / 2, cy - h / 2, s, h, s * 0.06); ctx.fillStyle = '#2a2420'; ctx.fill(); ctx.shadowBlur = 0;
      ctx.strokeStyle = busy > 0.05 ? T.accent : T.dim; ctx.stroke();
      ctx.fillStyle = busy > 0.05 ? T.accent : T.dim; font(ctx, s * 0.16, 700); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText('GPU', cx, cy); ctx.restore();
    },
  };
}"""

SAMPLE = r"""function draw(ctx, f, n, W, H, T) {
  const k = T.k, a = Math.min(k.enter(f), k.exit(f, n));
  ctx.globalAlpha = a;
  k.title(ctx, 'Prefill：一次读完整个提示词', 1);
  const toks = ['解', '释', '一', '下', 'K', 'V', '缓', '存'];
  const s = H * 0.075, gap = s * 0.25, x0 = W * 0.08, y0 = H * 0.36;
  const bIn = k.beat('提示词') ?? Math.round(n * 0.12);
  toks.forEach((t, i) => {
    const r = k.reveal(f, bIn - 4 + i * 3, 10);
    k.token(ctx, x0 + i * (s + gap), y0 + (1 - r) * 24, s, t, {a: r});
  });
  const bPar = k.beat('并行') ?? Math.round(n * 0.32);
  const ra = k.reveal(f, bPar - 4, 18);
  const gx = W * 0.72, gy = H * 0.42;
  for (let i = 0; i < toks.length; i++) {
    const sx = x0 + i * (s + gap) + s / 2;
    k.arrow(ctx, sx, y0 + s + 10, gx - H * 0.12, gy, {t: ra, color: T.accent2, width: 3, a: 0.7});
  }
  k.gpu(ctx, gx, gy, H * 0.26, {busy: ra * (0.6 + 0.4 * Math.sin(f * 0.3) ** 2)});
  const bKv = k.beat('KV') ?? Math.round(n * 0.5);
  const rk = k.reveal(f, bKv - 4, 14);
  k.panel(ctx, ['一次前向，8 个 token 并行计算', '写入 KV Cache → 算力密集'], W * 0.08, H * 0.56,
          {a: rk, size: H * 0.034});
  k.label(ctx, '算力是瓶颈', gx, gy + H * 0.2, {align: 'center', color: T.accent, a: rk, size: H * 0.032, weight: 700});
}"""

SCENES = [
    {"id": "intro", "title": "Prefill 和 Decode", "narration": "大模型推理分成两个阶段：Prefill 和 Decode。",
     "visual": "标题卡"},
    {"id": "prefill", "title": "Prefill", "narration": "Prefill 一次读完整个提示词，所有 token 并行计算，并把结果写进 KV 缓存。",
     "visual": "8 个输入 token 并行流入 GPU，写入 KV Cache"},
    {"id": "decode", "title": "Decode",
     "narration": "Decode 每一步只生成一个新 token，要反复读取 KV 缓存，所以瓶颈在显存带宽。",
     "visual": "左侧 KV Cache 方块堆，右侧逐个吐出新 token；每生成一个 token 都有一条读取箭头从 KV Cache 指向 GPU；显存带宽标为瓶颈",
     "layout_hint": "diagram", "facts": ["f1"]},
    {"id": "compare", "title": "两阶段对比",
     "narration": "所以 Prefill 看算力，决定首字延迟；Decode 看带宽，决定每个字出得多快。",
     "visual": "左右两栏对比卡：Prefill=算力密集→TTFT；Decode=带宽密集→TPOT；底部一条时间线显示一次长 Prefill 后接很多短 Decode 步",
     "layout_hint": "compare", "facts": ["f2"]},
]
FRAMES = [120, 230, 210, 200]
BEATS = [
    {"scene": "prefill", "word": "提示词", "cue": "token 依次出现", "frame": 40},
    {"scene": "prefill", "word": "并行", "cue": "箭头流入 GPU", "frame": 85},
    {"scene": "prefill", "word": "KV", "cue": "说明面板", "frame": 140},
    {"scene": "decode", "word": "一个新", "cue": "第一个新 token 从 GPU 吐出", "frame": 35},
    {"scene": "decode", "word": "反复读取", "cue": "KV Cache 到 GPU 的读取箭头一次次闪动", "frame": 90},
    {"scene": "decode", "word": "带宽", "cue": "显存带宽被标红为瓶颈", "frame": 160},
    {"scene": "compare", "word": "算力", "cue": "左栏 Prefill 卡片出现", "frame": 30},
    {"scene": "compare", "word": "首字延迟", "cue": "TTFT 标签", "frame": 70},
    {"scene": "compare", "word": "带宽", "cue": "右栏 Decode 卡片出现", "frame": 115},
    {"scene": "compare", "word": "每个字", "cue": "时间线上的短 Decode 步依次点亮", "frame": 160},
]
FACTS = {"facts": [
    {"id": "f1", "claim": "Decode 阶段每生成一个 token 都要读取全部模型权重和 KV 缓存，通常受显存带宽限制。"},
    {"id": "f2", "claim": "TTFT（首 token 延迟）主要由 Prefill 决定，TPOT（每个输出 token 的时间）主要由 Decode 决定。"},
]}


def test_live_worker_run():
    out = Path(os.environ.get("EVP_LIVE_OUT") or tempfile.mkdtemp(prefix="evp-live-workers-"))
    out.mkdir(parents=True, exist_ok=True)
    assert page.check_js(KIT, "kit") == [] and page.check_js(SAMPLE) == []
    (out / "design").mkdir(exist_ok=True)
    (out / "design" / "sample.json").write_text(json.dumps({"scene": "prefill"}))
    ctx = WorkContext(d=out, scenes=SCENES, frames=FRAMES, width=1920, height=1080, beats=BEATS,
                      facts=FACTS, style=STYLE, kit_js=KIT)
    t0 = time.time()
    w = SceneWorker(ctx, 0, [2, 3], SAMPLE, log=print)
    codes = w.run()
    dt = time.time() - t0
    # final look: the accepted code of both scenes plus the sample, at p = 0.3 / 0.65 / 0.95
    ids = ["prefill", "decode", "compare"]
    codes_all = dict(codes, prefill=SAMPLE)
    pg = ctx.page(ids, codes_all)
    starts = page.scene_starts([ctx.frames_of(i) for i in ids])
    frs = [st + round(p * (ctx.frames_of(i) - 1)) for i, st in zip(ids, starts) for p in (0.3, 0.65, 0.95)]
    paths, errors = page.render_stills(pg, frs, out, 1920, 1080, prefix="final")
    (out / "final_sheet.jpg").write_bytes(page.contact_sheet(paths, cols=3, cell_w=640,
                                                             labels=[f"{i}@{p}" for i in ids for p in (0.3, 0.65, 0.95)]))
    rep = json.loads((out / "agents" / "g0.json").read_text())
    print(json.dumps({"out": str(out), "seconds": round(dt, 1), "turns": w.turns,
                      "tool_calls": w.tool_calls, "usage": w.usage, "status": w.status,
                      "scenes": rep["scenes"], "final_errors": errors[:5]}, ensure_ascii=False, indent=1))
    assert all(codes.values())
