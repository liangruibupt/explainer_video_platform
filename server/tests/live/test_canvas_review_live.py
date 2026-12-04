"""LIVE smoke of global_review against Bedrock Opus 5.5 (one vision call, ~$0.1).
Opt-in: RUN_LIVE=1 python -m pytest -q -s server/tests/live/test_canvas_review_live.py
Four hand-written scenes; 'bad' puts a long title off the right edge and a label inside the
caption zone, and the review must flag it."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_canvas_review import Ctx  # noqa: E402 - WorkContext stand-in

from app.canvas import review  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1")

STYLE = {"theme": {"bg": "#141210", "ink": "#f4ede4", "dim": "#9a8f85", "accent": "#e0603f",
                   "accent2": "#7fb0c8"},
         "type": {"title": 0.06, "label": 0.032},
         "safe": {"caption_bottom": 0.16, "margin_x": 0.06, "margin_top": 0.07},
         "transition": {"in_frames": 12, "out_frames": 10,
                        "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素"}}
FADE = "const a = Math.min(1, f/12, (n-1-f)/10); ctx.globalAlpha = Math.max(0, a);"


def _scene(title, body):
    return ("function draw(ctx, f, n, W, H, T){ " + FADE +
            " ctx.fillStyle = T.ink; ctx.font = `700 ${H*0.06}px ${T.font}`;"
            f" ctx.fillText({json.dumps(title, ensure_ascii=False)}, W*0.06, H*0.15); " + body + " }")


BOX = ("ctx.fillStyle = T.accent; ctx.fillRect(W*0.1, H*0.3, W*0.3*Math.min(1, f/30), H*0.3);"
       " ctx.fillStyle = T.accent2; ctx.fillRect(W*0.55, H*0.3, W*0.3*Math.min(1, f/40), H*0.3);")
CODES = {
    "intro": _scene("GPU 为什么快", BOX),
    "cores": _scene("成千上万个小核心", BOX),
    "bad": ("function draw(ctx, f, n, W, H, T){ " + FADE +
            " ctx.fillStyle = T.ink; ctx.font = `700 ${H*0.09}px ${T.font}`;"
            " ctx.fillText('显存带宽决定了大模型推理的速度上限', W*0.45, H*0.2);"
            " ctx.fillStyle = T.accent; ctx.font = `600 ${H*0.05}px ${T.font}`;"
            " ctx.fillText('带宽 3.35 TB/s ← 这里是关键数字', W*0.2, H*0.93); }"),
    "recap": _scene("小结", BOX),
}
SCENES = [{"id": k, "title": t, "narration": n, "visual": v} for k, t, n, v in [
    ("intro", "GPU 为什么快", "GPU 为什么比 CPU 快？", "标题 + 两个色块"),
    ("cores", "成千上万个小核心", "因为它有成千上万个小核心并行计算。", "标题 + 两个色块"),
    ("bad", "显存带宽", "显存带宽决定了推理速度的上限。", "标题 + 带宽数字"),
    ("recap", "小结", "并行和带宽，是 GPU 快的两个原因。", "标题 + 两个色块")]]


def test_live_review_flags_bad_scene(tmp_path):
    out = Path(os.environ.get("KIROCREW_SCRATCH") or tmp_path) / "review-live"
    out.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(out, SCENES, [90, 90, 90, 90], 1280, 720, [], {}, style=STYLE)
    res = review.global_review(ctx, CODES, [[0, 1], [2, 3]], log=print)
    print(json.dumps({k: res[k] for k in ("issues", "summary", "parse_error")},
                     ensure_ascii=False, indent=1))
    print("sheet:", out / "review" / "sheet.jpg")
    bad = [i for i in res["issues"] if i["scene"] == "bad" and i["severity"] == "error"]
    assert res["parse_error"] is None
    assert {i["kind"] for i in bad} & {"clipped", "caption_zone"}
