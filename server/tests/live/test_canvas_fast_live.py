"""LIVE smoke of the fast mode against Bedrock Opus 5.5 (~6-10 scene calls + 1 review, ~$0.6).
Opt-in: RUN_LIVE=1 python -m pytest -q -s server/tests/live/test_canvas_fast_live.py
Input: a real storyboard with beats and facts (FAST_LIVE_JOB, default the blind-eval
blockchain job), the kit + style.json of docs/media/canvas-agents/. Writes under
$KIROCREW_SCRATCH/fast-live/: scenes_code/, review/, sheet_before.jpg, sheet_after.jpg,
metrics.json (wall times, metered tokens and cost)."""
import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from app import llm
from app.canvas import fast, page
from app.canvas.workers import WorkContext

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1")

JOB = Path(os.environ.get("FAST_LIVE_JOB") or
           "/home/ubuntu/workplace/evp-archive/blind-eval-2026-12-04/data-new/jobs/"
           "20261204-085949-e20d3c")
MEDIA = Path(__file__).resolve().parents[3] / "docs" / "media" / "canvas-agents"
PRICE = {"inputTokens": 5, "outputTokens": 25, "cacheWriteInputTokens": 6.25,
         "cacheReadInputTokens": 0.5}  # $ per million tokens
GENERIC_NOTES = ("颜色含义固定：accent = 本段重点；accent2 = 对比项（橙色元素必须带文字说明）；ink = 正文；"
                 "dim = 次要说明。布局：标题在左上安全区，主图解垂直中心约 0.45H，底部 16% 只留给字幕；"
                 "所有元素右边缘不超过 safe.x1。每屏一个主图解，最多约 3 个文字面板，文字一律 >= label 字号。"
                 "所有文字必须在 p=0.6 前完全出现。每帧都要有东西在动。draw 开头 ctx.globalAlpha = k.exit(f,n)。")


class Meter:
    """Wraps the Bedrock client: sums the usage block of every converse / converse_stream."""

    def __init__(self, client):
        self.c, self.usage, self.calls, self.lock = client, {k: 0 for k in PRICE}, 0, threading.Lock()

    def _add(self, u):
        with self.lock:
            self.calls += 1
            for k in PRICE:
                self.usage[k] += int((u or {}).get(k) or 0)

    def converse(self, **kw):
        r = self.c.converse(**kw)
        self._add(r.get("usage"))
        return r

    def converse_stream(self, **kw):
        r = self.c.converse_stream(**kw)
        inner = r["stream"]

        def gen():
            for ev in inner:
                if "metadata" in ev:
                    self._add(ev["metadata"].get("usage"))
                yield ev
        return {**r, "stream": gen()}

    def cost(self):
        return round(sum(self.usage[k] * PRICE[k] for k in PRICE) / 1e6, 3)


def _sheet(ctx, codes, path):
    stills, labels = [], []
    starts = page.scene_starts(ctx.frames)
    for i, s in enumerate(ctx.scenes):
        for p in (0.3, 0.6, 0.95):
            stills.append(starts[i] + round(p * (ctx.frames[i] - 1)))
            labels.append(f"{s['id']}@{p:.2f}")
    pg = ctx.page([s["id"] for s in ctx.scenes], codes)
    paths, errors = page.render_stills(pg, stills, ctx.d / "stills" / path.stem, ctx.width,
                                       ctx.height, prefix="s")
    path.write_bytes(page.contact_sheet(paths, cols=3, cell_w=560, labels=labels))
    return errors


def test_live_fast_mode(tmp_path):
    out = Path(os.environ.get("KIROCREW_SCRATCH") or tmp_path) / "fast-live"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    style = json.loads((MEDIA / "design_style.json").read_text())
    style["notes"] = GENERIC_NOTES  # the sample kit's notes are about another topic
    facts_p = JOB / "research" / "facts.json"
    ctx = WorkContext(d=out, scenes=json.loads((JOB / "scenes.json").read_text()),
                      frames=json.loads((JOB / "durations.json").read_text()),
                      width=1920, height=1080, beats=json.loads((JOB / "beats.json").read_text()),
                      facts=json.loads(facts_p.read_text()) if facts_p.exists() else {},
                      style=style, kit_js=(MEDIA / "design_kit.js").read_text())
    llm._bedrock()
    meter = Meter(llm._client)
    llm._client = meter
    try:
        t0 = time.time()
        codes = fast.write_codes(ctx, log=print)
        t_write = time.time() - t0
        c_write = meter.cost()
        err_before = _sheet(ctx, codes, out / "sheet_before.jpg")
        t1 = time.time()
        codes2, summ = fast.review_and_fix(ctx, codes, log=print)
        t_fix = time.time() - t1
        err_after = _sheet(ctx, codes2, out / "sheet_after.jpg")
    finally:
        llm._client = meter.c
    m = {"scenes": len(ctx.scenes), "write_codes_s": round(t_write, 1),
         "review_and_fix_s": round(t_fix, 1), "review_seconds": summ["seconds"],
         "fallbacks": [s for s, c in codes.items() if not c],
         "draw_errors_before": len(err_before), "draw_errors_after": len(err_after),
         "errors_before": summ["errors_before"], "errors_left": summ["errors_left"],
         "warns": summ["warns"], "kept": summ["kept"], "calls": meter.calls,
         "usage": meter.usage, "cost_write": c_write, "cost_total": meter.cost(),
         "review_summary": summ["summary"],
         "issues": [(i["scene"], i["severity"], i["kind"], i["detail"]) for i in
                    summ["issues"] + summ["addressed"]]}
    (out / "metrics.json").write_text(json.dumps(m, ensure_ascii=False, indent=1))
    print(json.dumps(m, ensure_ascii=False, indent=1))
    assert not m["fallbacks"]
