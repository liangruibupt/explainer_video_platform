"""Opt-in live smoke of write_storyboard against Bedrock Opus 5.5 (one call, about $0.15).
Run: RUN_LIVE=1 python -m pytest -q -s server/tests/live/test_live_storyboard.py"""
import json
import os

import pytest

from app.canvas import storyboard as sb

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="RUN_LIVE=1 only")

FACTS = {
    "searched": False, "error": None, "queries": [],
    "summary": "LLM 推理分 Prefill 和 Decode 两个阶段。Prefill 并行处理整段提示词，"
               "Decode 每步只生成一个 token，并复用 KV Cache。",
    "facts": [
        {"id": "f1", "claim": "Prefill 阶段一次并行处理全部输入 token，通常受 GPU 算力限制",
         "source_url": None, "source_title": None, "published": None},
        {"id": "f2", "claim": "Decode 阶段每一步只生成一个 token，通常受显存带宽限制",
         "source_url": None, "source_title": None, "published": None},
        {"id": "f3", "claim": "KV Cache 保存已处理 token 的键和值，避免 Decode 时重复计算",
         "source_url": None, "source_title": None, "published": None},
        {"id": "f4", "claim": "首 token 延迟（TTFT）主要由 Prefill 决定，"
                              "每 token 延迟（TPOT）主要由 Decode 决定",
         "source_url": None, "source_title": None, "published": None},
    ],
    "audience": "有编程基础、想理解推理性能的工程师",
    "angle": "从两个阶段各自的瓶颈讲起，最后落到延迟指标",
}


def test_live_storyboard():
    logs = []
    scenes = sb.write_storyboard("LLM 推理的 Prefill 和 Decode", "Chinese", 60,
                                 facts=FACTS, log=logs.append)
    out = os.environ.get("KIROCREW_SCRATCH") or "/tmp"
    with open(os.path.join(out, "live_storyboard.json"), "w") as f:
        json.dump({"scenes": scenes, "dropped": logs}, f, ensure_ascii=False, indent=1)
    print(json.dumps(scenes, ensure_ascii=False, indent=1))
    print("dropped:", logs)
    assert 4 <= len(scenes) <= 8
    for s in scenes:
        assert s["layout_hint"] in sb.LAYOUTS
        assert 1 <= len(s["beats"]) <= 4
        assert all(b["word"] in s["narration"] for b in s["beats"])
