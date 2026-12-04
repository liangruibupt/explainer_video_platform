"""Live smoke of the design step against Bedrock Opus 5.5 (opt-in: RUN_LIVE=1).

A hand-written 4-scene storyboard on 'LLM 推理的 Prefill 和 Decode', 1920x1080. Writes into
$EVP_LIVE_OUT (default: a pytest tmp dir) and prints where the stills are. Cost: 1-2 text calls
+ 1-2 vision calls (well under $2).
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_canvas_design import Ctx  # noqa: E402

from app.canvas import design  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="live: RUN_LIVE=1")

SCENES = [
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
FRAMES = [180, 300, 280, 200]
BEATS = [{"scene": "prefill", "word": "并行", "cue": "所有 token 同时飞入 GPU", "frame": 60},
         {"scene": "prefill", "word": "KV 缓存", "cue": "KV Cache 条逐格长出", "frame": 135},
         {"scene": "prefill", "word": "首字延迟", "cue": "TTFT 标签和计时条出现", "frame": 240},
         {"scene": "decode", "word": "一个新词", "cue": "第一个输出 token 弹出", "frame": 40},
         {"scene": "decode", "word": "显存带宽", "cue": "带宽管道高亮闪动", "frame": 170}]
FACTS = {"summary": "LLM 推理分为 Prefill（并行处理提示词，计算密集，决定 TTFT）和 Decode"
                    "（逐 token 生成，受显存带宽限制，决定 TPOT）。",
         "facts": [{"id": "f1", "claim": "Prefill 并行处理全部输入 token 并生成 KV Cache"},
                   {"id": "f2", "claim": "Decode 每步生成一个 token，需要读取全部权重和 KV Cache"},
                   {"id": "f3", "claim": "TTFT 是首 token 延迟，TPOT 是每个输出 token 的时间"}]}


def test_live_design(tmp_path):
    out = Path(os.environ.get("EVP_LIVE_OUT") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(out, SCENES, FRAMES, 1920, 1080, BEATS, FACTS)
    dz = design.make_design(ctx, log=print)
    print("sample", dz.sample_id, "rounds", dz.rounds, "issues", dz.issues)
    print("design dir:", out / "design")
    assert (out / "design" / "kit.js").exists() and dz.sample_id in ("prefill", "decode")
