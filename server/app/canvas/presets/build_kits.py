"""Build the cached design kit of every style preset (docs/CANVAS_MODES_CONTRACT.md §2).

For each preset this writes presets/<id>/style.json (normalised style.json with "preset": id),
presets/<id>/kit.js (`function makeKit(T)`: the design step's kit with the preset's kit_extras
merged in by code) and presets/<id>/sample.js (the sample draw() of the preview), then
previews/<id>.jpg (2x2 sheet of four stills of that draw() on the cached kit, 1280 px wide,
<= 150 KB) and previews/runs/<id>.json (how it was made, tokens, cost estimate).

  kits      one Opus call per preset (design STEP 1, the kit stage of design.py, run against a
            topic-neutral layout storyboard and told that the kit is reused for any topic);
            then the checks: page.check_js(kind='kit'), the runtime names of T.k, design.probe_kit.
            A failed check gets one rewrite with the problems.
  previews  one Opus call per preset (design STEP 2: the sample draw() of the fixed 4-scene
            storyboard "LLM 推理的 Prefill 和 Decode", scene "prefill", against the frozen
            cached kit); draw() errors get one rewrite.
  check     no Bedrock: every cached kit passes check_js + probe_kit and its sample.js renders
            without draw() errors; with --render the previews are re-rendered from sample.js.

Bedrock is only called with RUN_LIVE=1. Usage is counted from the converse_stream metadata and
the run stops before a call once the estimate passes --budget (USD, default 12).

  cd server && RUN_LIVE=1 python -m app.canvas.presets.build_kits [ids..] [--stage kits|previews|all]
  cd server && python -m app.canvas.presets.build_kits --stage check [--render]

When design.make_kit (part Q) exists it is used for the kit stage instead of the local
_kit_stage; merge_kit / fix_style are idempotent, so they still run on its result.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ... import llm
from .. import design, page
from . import (DIR, PREVIEWS, design_note, extras_names, get_preset, ids, kit_extras_js,
               preview_path)

W, H = 1920, 1080
PRICE_IN, PRICE_OUT = 5.0, 25.0   # USD per million tokens (Opus-class Bedrock price assumption)
CACHE_KIT_LINES, CACHE_KIT_CHARS = 240, 12000   # kit.js size budget of the kit stage here
MERGE_MARK = "// preset kit_extras merged by build_kits"
IDENT = re.compile(r"^[A-Za-z_$][\w$]*$")
SPLIT = re.compile(r"[\s/,|+&;]+")

# ---- storyboards ----------------------------------------------------------------------------

# Topic-neutral layout catalogue the kit stage designs against (the kit is reused for any topic).
KIT_SCENES = [
    {"id": "title", "title": "一个问题的三种答案", "layout_hint": "title",
     "narration": "今天我们用三分钟，把一个看似复杂的问题拆开讲清楚。",
     "visual": "标题卡：主标题，副标题，三个关键词标签依次出现"},
    {"id": "parts", "title": "它由三部分组成", "layout_hint": "diagram",
     "narration": "整个系统由输入、处理和输出三部分组成，数据从左到右依次流过。",
     "visual": "三个模块从左到右排开，箭头依次连接，每个模块下方一行小字说明",
     "beats": [{"word": "输入", "cue": "第一个模块出现"}, {"word": "输出", "cue": "最后一个模块和箭头出现"}]},
    {"id": "steps", "title": "分四步完成", "layout_hint": "steps",
     "narration": "具体做法分四步：准备、拆分、执行、检查，每一步都依赖上一步的结果。",
     "visual": "四个步骤编号卡竖排或横排逐个点亮，当前步骤高亮",
     "beats": [{"word": "准备", "cue": "第 1 步点亮"}, {"word": "检查", "cue": "第 4 步点亮"}]},
    {"id": "compare", "title": "两种方式的对比", "layout_hint": "compare",
     "narration": "方式甲速度快但成本高，方式乙便宜但更慢，选择取决于你更在意什么。",
     "visual": "左右两栏对比卡：甲 / 乙，各三行要点，中间一个 VS 标记"},
    {"id": "numbers", "title": "关键数字", "layout_hint": "chart",
     "narration": "过去十年，这个数字从百分之十二增长到了百分之六十八。",
     "visual": "一个大数字从 12% 计数到 68%，旁边一个简单柱状图或进度条",
     "beats": [{"word": "百分之六十八", "cue": "大数字定格在 68%"}]},
    {"id": "end", "title": "小结", "layout_hint": "end",
     "narration": "记住三点：拆开看、按步骤做、用数字说话。",
     "visual": "三条要点逐条出现，结尾一个强调标记"},
]
KIT_FRAMES = [150, 240, 270, 240, 210, 180]

# The fixed 4-scene storyboard of the previews (same as server/tests/live/test_canvas_design_live.py).
PV_SCENES = [
    {"id": "intro", "title": "LLM 推理的两个阶段", "layout_hint": "title",
     "narration": "大模型生成一段回答，其实分成两个阶段：Prefill 和 Decode。",
     "visual": "标题卡：主标题，下方两个并列标签 Prefill / Decode 依次出现"},
    {"id": "prefill", "title": "Prefill：一次读完整段提示词", "layout_hint": "diagram",
     "narration": "Prefill 阶段，模型把整段提示词一次性并行送进 GPU，算出每个词的 KV 缓存，"
                  "这一步是计算密集型，决定了首字延迟。",
     "visual": "左侧一排提示词 token 方块，同时飞入中间的 GPU 方块；GPU 右侧长出 KV Cache 条；"
               "底部标注 计算密集 和 TTFT 首字延迟",
     "beats": [{"word": "并行", "cue": "所有 token 同时飞入 GPU"},
               {"word": "KV 缓存", "cue": "KV Cache 条逐格长出"},
               {"word": "首字延迟", "cue": "TTFT 标签和计时条出现"}]},
    {"id": "decode", "title": "Decode：一次只生成一个词", "layout_hint": "steps",
     "narration": "Decode 阶段每一步只生成一个新词，都要读取全部 KV 缓存，"
                  "所以它受显存带宽限制，决定了每个词的输出速度。",
     "visual": "GPU 方块每步吐出一个 token 接到输出队列末尾，KV Cache 条每步加一格，"
               "一条从显存到 GPU 的带宽管道闪动；标注 带宽密集 和 TPOT",
     "beats": [{"word": "一个新词", "cue": "第一个输出 token 弹出"},
               {"word": "显存带宽", "cue": "带宽管道高亮闪动"}]},
    {"id": "recap", "title": "小结", "layout_hint": "compare",
     "narration": "记住：Prefill 看算力，Decode 看带宽，优化推理要分开对待。",
     "visual": "左右两栏对比卡片：Prefill 算力 / TTFT，Decode 带宽 / TPOT"},
]
PV_FRAMES = [180, 300, 280, 200]
PV_BEATS = [{"scene": "prefill", "word": "并行", "cue": "所有 token 同时飞入 GPU", "frame": 60},
            {"scene": "prefill", "word": "KV 缓存", "cue": "KV Cache 条逐格长出", "frame": 135},
            {"scene": "prefill", "word": "首字延迟", "cue": "TTFT 标签和计时条出现", "frame": 240},
            {"scene": "decode", "word": "一个新词", "cue": "第一个输出 token 弹出", "frame": 40},
            {"scene": "decode", "word": "显存带宽", "cue": "带宽管道高亮闪动", "frame": 170}]
PV_FACTS = {"summary": "LLM 推理分为 Prefill（并行处理提示词，计算密集，决定 TTFT）和 Decode"
                       "（逐 token 生成，受显存带宽限制，决定 TPOT）。",
            "facts": [{"id": "f1", "claim": "Prefill 并行处理全部输入 token 并生成 KV Cache"},
                      {"id": "f2", "claim": "Decode 每步生成一个 token，需要读取全部权重和 KV Cache"},
                      {"id": "f3", "claim": "TTFT 是首 token 延迟，TPOT 是每个输出 token 的时间"}]}
PV_SAMPLE = "prefill"
PV_STILLS = (68, 143, 200, 262)  # scene frames of the 2x2 preview (after each beat + settled)


@dataclass
class Ctx:
    """Minimal stand-in of workers.WorkContext for the design stages."""
    d: Path
    scenes: list
    frames: list
    width: int = W
    height: int = H
    beats: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    style: dict = field(default_factory=dict)
    kit_js: str = ""
    bg_data_url: str = ""
    images: dict = field(default_factory=dict)
    clips: dict = field(default_factory=dict)
    context: str = ""

    def page(self, ids_, codes):
        idx = [i for i, s in enumerate(self.scenes) if s["id"] in ids_]
        html = page.build_page([self.scenes[i] for i in idx], [self.frames[i] for i in idx],
                               codes, self.width, self.height, kit_js=self.kit_js,
                               style=self.style, beats=self.beats)
        return page.write_page(self.d, html)

    def frames_of(self, sid):
        return self.frames[[s["id"] for s in self.scenes].index(sid)]


# ---- usage / budget -------------------------------------------------------------------------

class BudgetExceeded(RuntimeError):
    pass


_lock = threading.Lock()
USAGE = {"input": 0, "output": 0, "calls": 0}
BUDGET = {"usd": 12.0}
_local = threading.local()


def cost(u: dict) -> float:
    return round(u.get("input", 0) * PRICE_IN / 1e6 + u.get("output", 0) * PRICE_OUT / 1e6, 3)


def _mine() -> dict:
    if not hasattr(_local, "u"):
        _local.u = {"input": 0, "output": 0, "calls": 0}
    return _local.u


class _Counting:
    """Wraps the Bedrock client: counts usage from converse_stream metadata (globally and per
    thread) and refuses a call once the global estimate passed BUDGET."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, k):
        return getattr(self._inner, k)

    def converse_stream(self, **kw):
        with _lock:
            if cost(USAGE) >= BUDGET["usd"]:
                raise BudgetExceeded(f"Bedrock budget ${BUDGET['usd']} used up ({cost(USAGE)})")
        r = self._inner.converse_stream(**kw)
        inner, mine = r["stream"], _mine()

        def gen():
            for ev in inner:
                if "metadata" in ev:
                    u = ev["metadata"].get("usage") or {}
                    i, o = int(u.get("inputTokens") or 0), int(u.get("outputTokens") or 0)
                    with _lock:
                        USAGE["input"] += i
                        USAGE["output"] += o
                        USAGE["calls"] += 1
                    mine["input"] += i
                    mine["output"] += o
                    mine["calls"] += 1
                yield ev
        return {**r, "stream": gen()}


# ---- kit assembly (pure) --------------------------------------------------------------------

def split_names(name: str) -> list[str]:
    """'wobblyLine / inkRect' -> ['wobblyLine', 'inkRect']; drops parts that are not JS names."""
    return [x for x in SPLIT.split(str(name or "").replace("()", "")) if IDENT.match(x)]


def extras_api(preset: dict) -> list[dict]:
    """kit_api rows of the preset's kit_extras helpers: name, sig from the declaration, desc
    from the comment lines above it."""
    rows, last = [], ""
    for line in (preset.get("kit_extras") or "").splitlines():
        s = line.strip()
        m = re.match(r"function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", s)
        if m:
            rows.append({"name": m.group(1), "sig": f"{m.group(1)}({m.group(2)})",
                         "desc": ("[画风预置] " + last)[:300]})
        last = ((last + " " if last else "") + s[2:].strip()) if s.startswith("//") else ""
    return rows


def _indent(src: str) -> str:
    return "\n".join("  " + x if x.strip() else x for x in src.strip().splitlines())


def merge_kit(kit_js: str, preset: dict) -> str:
    """The design step's makeKit(T) with the preset's kit_extras merged in: both become inner
    functions of one makeKit(T) that returns Object.assign({}, base, extras) (the preset wins on
    a name clash). Idempotent: a kit already merged (MERGE_MARK) or already declaring every
    extras function is returned unchanged."""
    names = extras_names(preset.get("kit_extras") or "")
    if not names or MERGE_MARK in kit_js or all(
            re.search(r"function\s+" + re.escape(n) + r"\s*\(", kit_js) for n in names):
        return kit_js
    base = re.sub(r"function\s+makeKit\s*\(\s*T\s*\)", "function __baseKit(T)", kit_js, count=1)
    extra = kit_extras_js(preset).replace("function makeKit(T)", "function __presetKit(T)", 1)
    return ("function makeKit(T) {\n" + _indent(base) + "\n  " + MERGE_MARK
            + f" ({preset['id']}; the preset wins on a name clash)\n" + _indent(extra)
            + "\n  return Object.assign({}, __baseKit(T), __presetKit(T));\n}\n")


def fix_style(raw: dict, preset: dict, kit_names: list[str] | None = None) -> tuple[dict, list]:
    """style.json for the cache: design.normalize_style seeded from the preset; the preset's
    theme / type / transition / motion numbers win over the model's; motif helper and kit_api
    names like 'a / b' are split; the preset's extras helpers are listed in kit_api (not in
    motifs: their signatures differ from (ctx, x, y, size, opts)); with kit_names (the keys of
    T.k at runtime) names the kit does not return are dropped. Adds "preset": id.
    Returns (style, notes about what was dropped)."""
    from . import seed_style
    raw = json.loads(json.dumps(raw if isinstance(raw, dict) else {}))
    extras = {a["name"]: a for a in extras_api(preset)}
    dropped = []
    motifs = []
    for m in raw.get("motifs") or []:
        if not isinstance(m, dict):
            continue
        parts = split_names(m.get("helper"))
        if len(parts) != 1 or parts[0] != str(m.get("helper")):
            dropped.append(f"motif helper {m.get('helper')!r} -> {parts}")
        for h in parts:
            if h in extras or h in design.REQUIRED:
                continue
            motifs.append({**m, "helper": h, "name": m.get("name") if len(parts) == 1 else h})
    raw["motifs"] = motifs
    api = []
    for a in raw.get("kit_api") or []:
        if isinstance(a, dict):
            for nm in split_names(a.get("name")):
                if nm not in extras:
                    api.append({**a, "name": nm})
    raw["kit_api"] = api + list(extras.values())
    seed = seed_style(preset)
    st = design.normalize_style(raw, seed)
    for grp in ("theme", "type"):
        st[grp] = dict(seed[grp])
    for grp in ("transition", "motion"):
        for k in design.CLAMP[grp]:
            st[grp][k] = seed[grp][k]
        if grp == "motion":
            st[grp]["ease"] = seed[grp]["ease"]
    if kit_names is not None:
        have = set(kit_names)
        for m in [m for m in st["motifs"] if m["helper"] not in have]:
            dropped.append(f"motif {m['helper']} not returned by the kit")
        st["motifs"] = [m for m in st["motifs"] if m["helper"] in have]
        for a in [a for a in st["kit_api"] if a["name"] not in have
                  and a["name"] not in design.REQUIRED]:
            dropped.append(f"kit_api {a['name']} not returned by the kit")
        st["kit_api"] = [a for a in st["kit_api"] if a["name"] in have
                         or a["name"] in design.REQUIRED]
    head = f"画风预置 {preset['id']}（{preset['name']}）"
    if head not in st["notes"]:
        st["notes"] = (head + "：" + preset["summary"] + "\n" + st["notes"])[:2000]
    st["preset"] = preset["id"]
    return st, dropped


NAMES_DRAW = """function draw(ctx, f, n, W, H, T) {
  throw new Error('KITNAMES:' + JSON.stringify(Object.keys(T.k || {}).filter((x) => typeof T.k[x] === 'function')));
}"""


def kit_names(d: Path, kit_js: str, style: dict) -> list[str]:
    """Function names T.k has at runtime (a probe page whose draw() throws them). Raises
    RuntimeError when the kit does not load."""
    html = page.build_page([{"id": "names", "title": "n"}], [10], {"names": NAMES_DRAW}, 320, 180,
                           kit_js=kit_js, style=style)
    p = page.write_page(d, html)
    try:
        _, errors = page.render_stills(p, [2], Path(d) / "stills" / "names", 320, 180,
                                       prefix="names")
    finally:
        p.unlink(missing_ok=True)
    for e in errors:
        m = re.search(r"KITNAMES:(\[.*\])", str(e.get("error")))
        if m:
            return json.loads(m.group(1))
    raise RuntimeError("kit names probe failed: " + json.dumps(errors, ensure_ascii=False)[:400])


def check_kit(d: Path, style: dict, kit_js: str) -> list[str]:
    """check_js(kind='kit') + design.probe_kit of a cached kit; [] = ok."""
    bad = [f"kit.js: {p}" for p in page.check_js(kit_js, "kit")]
    if bad:
        return bad
    Path(d).mkdir(parents=True, exist_ok=True)
    return design.probe_kit(Path(d), kit_js, style, W, H)


# ---- prompts --------------------------------------------------------------------------------

def preset_note(preset: dict) -> str:
    """design_note without the 'implement these helpers' block, plus the cache rules."""
    p = dict(preset, kit_extras="")
    names = [n for n in extras_names(preset.get("kit_extras") or "") if n != "rng"]
    from . import extras_summary
    note = design_note(p)
    if names:
        note += ("\nPRESET HELPERS (appended to kit.js BY CODE after your makeKit; draw() calls "
                 "them as T.k.<name>; do NOT implement them, do NOT call them inside kit.js, do "
                 "NOT reuse their names):\n" + extras_summary(preset))
    return note


CACHE_NOTE = ("CACHED KIT: this style.json + kit.js are generated ONCE for the style preset and "
              "reused unchanged for videos on ANY topic (history, AI, math, business ...). So the "
              "motifs are the preset's generic visual vocabulary drawn in its look (e.g. a card, a "
              "tag/chip, a node, a bracket, a highlight mark, a step marker, a big-number callout); "
              "no topic-specific objects (no GPU, token, dynasty ...). The storyboard below is only "
              "a layout catalogue to design against. Each motif's helper field is ONE function "
              "name that kit.js returns.")

DRAW_NOTE = ("Draw the preset's background with its helpers from T.k (texture / grid / grain "
             "first, every frame), use its motifs where they fit, and keep the preset's do / "
             "don't. Text through T.k.title / panel / label.")


# ---- stages ---------------------------------------------------------------------------------

def _kit_stage(ctx: Ctx, preset: dict, log, previous: dict | None = None,
               issues: list | None = None) -> tuple[dict, str, list]:
    """One design STEP 1 call (design._ask + design_user(stage='kit')). Returns the parsed
    (raw style, model kit_js, parse problems)."""
    text = design._ask(design.design_system(), design.design_user(
        ctx, [preset_note(preset)], previous, issues, "", stage="kit", preset=preset),
        f"{preset['id']} kit", log)
    rnd = design.parse_sections(text, ("SAMPLE", "STYLE", "KIT"))
    return rnd["style"], rnd["kit_js"], rnd["problems"]


def build_kit(pid: str, work: Path, log=print, attempts: int = 2) -> dict:
    """Kit stage + checks (one rewrite) for one preset; writes presets/<id>/style.json and
    kit.js on success. Returns a record dict."""
    preset = get_preset(pid)
    d = Path(work) / pid / "kit"
    d.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(d, KIT_SCENES, KIT_FRAMES, context=CACHE_NOTE)
    t0, previous, issues, rec = time.time(), None, None, {"id": pid}
    make_kit = getattr(design, "make_kit", None)
    for k in range(1, attempts + 1):
        if make_kit and not previous:
            raw, kit, probs = *make_kit(ctx, preset, log=log), []
        else:
            raw, kit, probs = _kit_stage(ctx, preset, log, previous, issues)
        (d / f"model_kit_{k}.js").write_text(kit or "")
        (d / f"model_style_{k}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1))
        merged = merge_kit(kit, preset) if kit else ""
        style, dropped = fix_style(raw, preset)
        bad = list(probs) + [f"kit.js: {p}" for p in page.check_js(merged, "kit")]
        if not bad:
            try:
                names = kit_names(d, merged, style)
                miss = [x for x in design.REQUIRED if x not in names]
                if miss:
                    bad.append("kit is missing required functions: " + ", ".join(miss))
                style, dropped = fix_style(raw, preset, names)
            except RuntimeError as e:
                bad.append(f"kit.js does not load: {e}"[:600])
        if not bad:
            bad = check_kit(d, style, merged)
        log(f"[{pid}] kit attempt {k}: {len(bad)} problems; dropped {dropped}")
        rec.update({"kit_attempts": k, "kit_problems": bad, "dropped": dropped})
        if not bad:
            out = DIR / pid
            out.mkdir(parents=True, exist_ok=True)
            (out / "style.json").write_text(json.dumps(style, ensure_ascii=False, indent=1) + "\n")
            (out / "kit.js").write_text(merged)
            rec.update({"kit_ok": True, "kit_chars": len(merged), "motifs":
                        [m["helper"] for m in style["motifs"]],
                        "kit_seconds": round(time.time() - t0)})
            return rec
        previous = {"sample_id": "", "reason": "", "style": raw, "kit_js": kit, "sample_code": ""}
        issues = [{"severity": "error", "kind": "kit", "detail": x, "fix": ""} for x in bad]
    rec["kit_ok"] = False
    return rec


HAND = DIR / "_hand"


def build_hand(pid: str, work: Path, log=print) -> dict:
    """No Bedrock: a hand-written base kit (_hand/<id>.kit.js + _hand/<id>.style.json) through
    the same merge / fix_style / checks as a model kit; with _hand/<id>.sample.js also the
    preview. For presets whose live kit stage keeps failing (pixel-16bit)."""
    preset = get_preset(pid)
    d = Path(work) / pid / "hand"
    d.mkdir(parents=True, exist_ok=True)
    raw = json.loads((HAND / f"{pid}.style.json").read_text())
    merged = merge_kit((HAND / f"{pid}.kit.js").read_text(), preset)
    style, _ = fix_style(raw, preset)
    bad = [f"kit.js: {p}" for p in page.check_js(merged, "kit")]
    if not bad:
        style, _ = fix_style(raw, preset, kit_names(d, merged, style))
        bad = check_kit(d, style, merged)
    rec = {"id": pid, "kit_ok": not bad, "kit_problems": bad, "kit_source": "hand",
           "kit_chars": len(merged), "motifs": [m["helper"] for m in style["motifs"]]}
    if bad:
        return rec
    out = DIR / pid
    out.mkdir(parents=True, exist_ok=True)
    (out / "style.json").write_text(json.dumps(style, ensure_ascii=False, indent=1) + "\n")
    (out / "kit.js").write_text(merged)
    sample = HAND / f"{pid}.sample.js"
    if sample.exists():
        (out / "sample.js").write_text(sample.read_text())
        errors = rerender(pid, work)
        rec.update({"preview_ok": not errors, "draw_problems": [str(e)[:300] for e in errors[:5]],
                    "draw_source": "hand"})
    log(f"[{pid}] hand kit: {rec}")
    return rec


def _pv_ctx(d: Path, style: dict, kit_js: str) -> Ctx:
    return Ctx(d, PV_SCENES, PV_FRAMES, beats=PV_BEATS, facts=PV_FACTS, style=style,
               kit_js=kit_js, context=DRAW_NOTE)


def render_preview(pid: str, d: Path, style: dict, kit_js: str, code: str) -> tuple[list, list]:
    """Render the PV_STILLS of the sample draw() on the cached kit. Returns (paths, errors)."""
    ctx = _pv_ctx(d, style, kit_js)
    p = ctx.page([PV_SAMPLE], {PV_SAMPLE: code})  # only the sample scene: page frame = scene frame
    try:
        return page.render_stills(p, list(PV_STILLS), Path(d) / "stills", W, H, prefix=pid)
    finally:
        Path(p).unlink(missing_ok=True)


def sheet_jpeg(paths: list) -> bytes:
    """2x2 sheet (1280 px wide) of four stills, JPEG re-encoded until <= 150 KB."""
    from PIL import Image
    im = Image.open(io.BytesIO(page.contact_sheet(paths[:4], cols=2, cell_w=640))).convert("RGB")
    for q in (85, 78, 70, 62, 55, 48, 40):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= 150 * 1024:
            break
    return buf.getvalue()


def build_preview(pid: str, work: Path, log=print, attempts: int = 2,
                  extra_notes: list[str] | None = None) -> dict:
    """Design STEP 2 against the cached kit (load_kit) for the fixed storyboard's sample scene,
    one rewrite on draw() errors; writes presets/<id>/sample.js, previews/<id>.jpg."""
    from . import load_kit
    preset = get_preset(pid)
    style, kit_js = load_kit(pid)
    d = Path(work) / pid / "preview"
    d.mkdir(parents=True, exist_ok=True)
    ctx = _pv_ctx(d, style, kit_js)
    notes = [preset_note(preset)] + list(extra_notes or [])
    frozen = {"style": style, "kit_js": kit_js}
    previous, issues, rec, t0 = None, None, {"id": pid}, time.time()
    for k in range(1, attempts + 1):
        text = design._ask(design.design_system(), design.design_user(
            ctx, notes, previous, issues, PV_SAMPLE, stage="draw", frozen=frozen, preset=preset),
            f"{pid} draw", log)
        drw = design.parse_sections(text, ("DRAW",))
        code = drw["sample_code"]
        bad = list(drw["problems"]) + [f"sample draw(): {p}" for p in page.check_js(code, "draw")]
        paths = []
        if not bad:
            try:
                paths, errors = render_preview(pid, d, style, kit_js, code)
                seen = []
                for e in errors:
                    m = f"draw() threw at scene frame {e.get('f')}: {str(e.get('error'))[:400]}"
                    if m not in seen:
                        seen.append(m)
                bad += seen
            except RuntimeError as e:
                bad.append(str(e)[:600])
        log(f"[{pid}] draw attempt {k}: {len(bad)} problems")
        rec.update({"draw_attempts": k, "draw_problems": bad[:5]})
        if not bad:
            (DIR / pid / "sample.js").write_text(code)
            jpg = sheet_jpeg(paths)
            preview_path(pid).write_bytes(jpg)
            rec.update({"preview_ok": True, "preview_bytes": len(jpg),
                        "draw_seconds": round(time.time() - t0)})
            return rec
        previous = {"sample_code": code}
        issues = [{"severity": "error", "kind": "code", "detail": x, "fix": ""} for x in bad]
    rec["preview_ok"] = False
    return rec


def rerender(pid: str, work: Path) -> list:
    """Re-render previews/<id>.jpg from the cached kit + sample.js (no Bedrock). Returns the
    draw() errors ([] = ok; the preview is written only then)."""
    from . import load_kit
    style, kit_js = load_kit(pid)
    code = (DIR / pid / "sample.js").read_text()
    d = Path(work) / pid / "rerender"
    d.mkdir(parents=True, exist_ok=True)
    paths, errors = render_preview(pid, d, style, kit_js, code)
    if not errors:
        preview_path(pid).write_bytes(sheet_jpeg(paths))
    return errors


def save_record(rec: dict) -> None:
    f = PREVIEWS / "runs" / f"{rec['id']}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(f.read_text()) if f.exists() else {}
    if old.get("kind") != "cached-kit":
        old = {}
    usage = dict(old.get("usage") or {})
    for stage, u in (rec.get("usage") or {}).items():  # several runs of one stage add up
        p = usage.get(stage) or {}
        usage[stage] = {k: round(p.get(k, 0) + u[k], 3) for k in u}
    old.update(rec)
    old["usage"] = usage
    old["cost_usd"] = round(sum(u.get("cost_usd", 0) for u in usage.values()), 3)
    f.write_text(json.dumps(old, ensure_ascii=False, indent=1) + "\n")


def run_one(pid: str, stage: str, work: Path, log=print, notes: list | None = None) -> dict:
    mine = _mine()
    for k in mine:
        mine[k] = 0
    rec = {"id": pid, "kind": "cached-kit"}
    try:
        if stage in ("kits", "all"):
            rec.update(build_kit(pid, work, log))
        if stage in ("previews", "all") and rec.get("kit_ok", True):
            rec.update(build_preview(pid, work, log, extra_notes=notes))
    except Exception as e:  # noqa: BLE001 - record the failure, go on with the others
        rec["failed"] = str(e)[:400]
    rec["usage"] = {stage: {"input_tokens": mine["input"], "output_tokens": mine["output"],
                            "calls": mine["calls"], "cost_usd": cost(mine)}}
    log(json.dumps(rec, ensure_ascii=False)[:600])
    save_record(rec)
    return rec


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--stage", default="all", choices=("kits", "previews", "all", "check", "hand"))
    ap.add_argument("--work", default=os.environ.get("KIROCREW_SCRATCH", "/tmp") + "/build_kits")
    ap.add_argument("--budget", type=float, default=12.0)
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--render", action="store_true", help="check: re-render previews too")
    ap.add_argument("--kit-lines", type=int, default=CACHE_KIT_LINES)
    ap.add_argument("--kit-chars", type=int, default=CACHE_KIT_CHARS)
    ap.add_argument("--note", action="append", default=[], help="extra note for the draw stage")
    a = ap.parse_args(argv)
    want = a.ids or ids()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    if a.stage == "hand":
        recs = [build_hand(pid, work) for pid in want]
        for r in recs:
            save_record({"kind": "cached-kit", "cost_usd": 0, **r})
        return 0 if all(r["kit_ok"] and r.get("preview_ok", True) for r in recs) else 1
    if a.stage == "check":
        from . import load_kit
        rc = 0
        for pid in want:
            style, kit_js = load_kit(pid)
            bad = check_kit(work / pid, style, kit_js)
            if a.render and not bad:
                bad = [str(e) for e in rerender(pid, work)]
            print(pid, "ok" if not bad else bad)
            rc |= bool(bad)
        return rc
    if os.environ.get("RUN_LIVE") != "1":
        print("refusing to call Bedrock without RUN_LIVE=1", file=sys.stderr)
        return 2
    BUDGET["usd"] = a.budget
    # a generic cached kit needs less than a topic kit: tighter size budget = less output
    design.KIT_LINES, design.KIT_CHARS = a.kit_lines, a.kit_chars
    llm._client = _Counting(llm._bedrock())
    with ThreadPoolExecutor(max_workers=max(1, a.parallel)) as ex:
        recs = list(ex.map(lambda pid: run_one(pid, a.stage, work, notes=a.note), want))
    print("total usage", USAGE, "est $", cost(USAGE))
    ok = all(r.get("kit_ok", True) and r.get("preview_ok", True) and not r.get("failed")
             for r in recs)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
