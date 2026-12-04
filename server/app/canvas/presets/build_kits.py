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

The kit stage is design.make_kit (kit merging, style pinning and the runtime-name check all
live in design.py); `--stage migrate` rewrites the cached files in load_kit's form (no Bedrock).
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
from . import DIR, PREVIEWS, get_preset, ids, preview_path

W, H = 1920, 1080
PRICE_IN, PRICE_OUT = 5.0, 25.0   # USD per million tokens (Opus-class Bedrock price assumption)
CACHE_KIT_LINES, CACHE_KIT_CHARS = design.KIT_LINES, design.KIT_CHARS  # kit.js size budget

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


# ---- kit assembly: design.py owns it (merge_extras / finish_style / kit_names) -----------------

IDENT = design.IDENT
kit_names = design.kit_names
CACHE_NOTE = design.CACHE_NOTE


def check_kit(d: Path, style: dict, kit_js: str) -> list[str]:
    """check_js(kind='kit') + design.probe_kit of a cached kit; [] = ok."""
    bad = [f"kit.js: {p}" for p in page.check_js(kit_js, "kit")]
    if bad:
        return bad
    Path(d).mkdir(parents=True, exist_ok=True)
    return design.probe_kit(Path(d), kit_js, style, W, H)


def write_kit(pid: str, style: dict, kit_js: str) -> None:
    """presets/<id>/style.json + kit.js in the form load_kit returns (finish_style +
    merge_extras applied), so loading a cached kit changes nothing."""
    preset = get_preset(pid)
    style = design.finish_style(style, style, preset)
    kit_js = design.merge_extras(kit_js, preset)
    out = DIR / pid
    out.mkdir(parents=True, exist_ok=True)
    (out / "style.json").write_text(json.dumps(style, ensure_ascii=False, indent=1) + "\n")
    (out / "kit.js").write_text(kit_js)


DRAW_NOTE = ("Draw the preset's background with its helpers from T.k (texture / grid / grain "
             "first, every frame), use its motifs where they fit, and keep the preset's do / "
             "don't. Text through T.k.title / panel / label.")


# ---- stages ---------------------------------------------------------------------------------

def build_kit(pid: str, work: Path, log=print) -> dict:
    """design.make_kit (kit stage + check_js + runtime names + probe, one rewrite) for one
    preset against the topic-neutral KIT_SCENES with CACHE_NOTE; writes presets/<id>/style.json
    and kit.js on success. Returns a record dict."""
    preset = get_preset(pid)
    d = Path(work) / pid / "kit"
    d.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(d, KIT_SCENES, KIT_FRAMES, context=CACHE_NOTE)
    t0, rec = time.time(), {"id": pid}
    try:
        style, kit = design.make_kit(ctx, preset, log=log)
    except ValueError as e:
        rec.update({"kit_ok": False, "kit_problems": [str(e)[:800]]})
        return rec
    write_kit(pid, style, kit)
    style, kit = load_kit_fresh(pid)
    rec.update({"kit_ok": True, "kit_problems": [], "kit_chars": len(kit),
                "motifs": [m["helper"] for m in style["motifs"]],
                "kit_seconds": round(time.time() - t0)})
    return rec


def load_kit_fresh(pid: str) -> tuple[dict, str]:
    from . import load_kit
    return load_kit(pid)


HAND = DIR / "_hand"


def build_hand(pid: str, work: Path, log=print) -> dict:
    """No Bedrock: a hand-written base kit (_hand/<id>.kit.js + _hand/<id>.style.json) through
    the same merge / fix_style / checks as a model kit; with _hand/<id>.sample.js also the
    preview. For presets whose live kit stage keeps failing (pixel-16bit)."""
    preset = get_preset(pid)
    d = Path(work) / pid / "hand"
    d.mkdir(parents=True, exist_ok=True)
    raw = json.loads((HAND / f"{pid}.style.json").read_text())
    merged = design.merge_extras((HAND / f"{pid}.kit.js").read_text(), preset)
    style = design.finish_style(raw, design.seed_style(preset), preset)
    bad = [f"kit.js: {p}" for p in page.check_js(merged, "kit")]
    if not bad:
        style = design.finish_style(style, None, preset, kit_names(d, merged, style))
        bad = check_kit(d, style, merged)
    rec = {"id": pid, "kit_ok": not bad, "kit_problems": bad, "kit_source": "hand",
           "kit_chars": len(merged), "motifs": [m["helper"] for m in style["motifs"]]}
    if bad:
        return rec
    write_kit(pid, style, merged)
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
    notes = list(extra_notes or [])  # the preset itself goes in via design_user(preset=)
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
    ap.add_argument("--stage", default="all", choices=("kits", "previews", "all", "check", "hand", "migrate"))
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
    if a.stage == "migrate":  # no Bedrock: cached files in load_kit's form (merged once)
        from . import load_kit
        for pid in want:
            write_kit(pid, *load_kit(pid))
            print(pid, "migrated")
        return 0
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
