"""Part B: storyboard v2 + beats (docs/CANVAS_AGENTS_CONTRACT.md §6)."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import llm
from app.canvas import page, storyboard as sb

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "explainer-video-pipeline" / "scripts"

FACTS = {"searched": True, "error": None, "queries": ["prefill decode"],
         "summary": "推理分两个阶段：Prefill 并行处理提示词，Decode 逐个生成 token。",
         "facts": [{"id": "f1", "claim": "Prefill 阶段受算力限制", "source_url": "https://a.example",
                    "source_title": "Paper A", "published": None},
                   {"id": "f2", "claim": "Decode 阶段受显存带宽限制", "source_url": None,
                    "source_title": None, "published": None}],
         "audience": "工程师", "angle": "从瓶颈讲起"}

RAW = [
    {"id": "Title Card", "title": "Prefill 与 Decode", "narration": "大模型推理分两步。",
     "visual": "标题", "layout_hint": "title",
     "beats": [{"word": "两步", "cue": "两个方块出现"}], "facts": []},
    {"id": "prefill", "title": "Prefill", "narration": "Prefill 一次读完整个提示词，算力是瓶颈。",
     "visual": "并行箭头", "layout_hint": "Diagram!!",  # free text -> sanitised
     "sfx": [{"at": 20, "kind": "pop"}, {"at": 30, "kind": "boom"}],
     "beats": [{"word": "算力", "cue": "GPU 亮起"},
               {"word": "显存", "cue": "不在旁白里"},           # not in narration -> dropped
               {"word": "Prefill", "cue": "标签出现"},           # reordered to narration order
               {"word": "算力", "cue": "重复"},                  # duplicate -> dropped
               {"word": "，", "cue": "只有标点"}],               # punctuation only -> dropped
     "facts": ["f1", "f9"]},                                     # unknown id -> dropped
    {"id": "recap", "title": "小结", "narration": "记住：先 Prefill，再 Decode。",
     "visual": "两栏", "layout_hint": None, "beats": "bad", "facts": "f2"},
]


@pytest.fixture
def fake_ask(monkeypatch):
    calls = []

    def ask(system, user, max_tokens=8000):
        calls.append({"system": system, "user": user})
        return json.dumps({"scenes": RAW, "music_style": "soft piano"}, ensure_ascii=False)
    monkeypatch.setattr(llm, "ask", ask)
    return calls


def test_prompt_includes_facts_and_rules(fake_ask):
    meta = {}
    sb.write_storyboard("LLM 推理", "Chinese", 60, facts=FACTS, music_ai=True, meta=meta)
    call = fake_ask[0]
    assert call["system"].startswith(llm.STORYBOARD_SYSTEM)
    for k in ("beats", "layout_hint", "exact substring", "common knowledge", "SPOKEN"):
        assert k in call["system"]
    u = call["user"]
    assert "f1: Prefill 阶段受算力限制 (source: Paper A)" in u
    assert "f2: Decode 阶段受显存带宽限制 (source: model knowledge)" in u
    assert FACTS["summary"] in u and "从瓶颈讲起" in u and "工程师" in u
    assert llm.MUSIC_NOTE.strip() in u
    assert meta["music_style"].endswith(llm.MUSIC_TAIL)


def test_prompt_without_facts():
    user, ids = sb.build_prompt("x", "English", 45)
    assert "Research" not in user and ids == set()


def test_beats_facts_layout_cleaned(fake_ask):
    logs = []
    out = sb.write_storyboard("LLM 推理", "Chinese", 60, facts=FACTS, log=logs.append)
    assert [s["id"] for s in out] == ["title_card", "prefill", "recap"]
    assert [s["layout_hint"] for s in out] == ["title", "diagram", "end"]
    p = out[1]
    assert p["beats"] == [{"word": "Prefill", "cue": "标签出现"}, {"word": "算力", "cue": "GPU 亮起"}]
    assert p["facts"] == ["f1"]
    assert p["sfx"] == [{"at": 20, "kind": "pop"}]
    assert out[2]["beats"] == [] and out[2]["facts"] == []
    assert any("显存" in m for m in logs)
    for s in out:
        for b in s["beats"]:
            assert b["word"] in s["narration"]


def test_clean_beats_cap_and_layout():
    raw = [{"word": c, "cue": c} for c in "abcdef"]
    assert [b["word"] for b in sb.clean_beats(raw, "abcdef")] == list("abcd")
    assert sb.clean_layout("CHART", 2, 5) == "chart"
    assert sb.clean_layout("big picture", 2, 5) == "diagram"
    assert sb.clean_layout("", 0, 5) == "title"
    assert sb.clean_layout(3, 4, 5) == "end"


def test_base_normalisation_matches_llm_storyboard(monkeypatch):
    raw = [dict(s, illustration={"prompt": "p", "place": "weird"}) for s in RAW]
    raw[2]["clip"] = {"prompt": "c"}
    raw.append({"id": "", "title": "x" * 100, "narration": ""})  # dropped by both
    monkeypatch.setattr(llm, "ask", lambda *a, **k: json.dumps(raw, ensure_ascii=False))
    for ill, clips in ((0, 0), (1, 1), (5, 2)):
        old = llm.storyboard("t", "Chinese", 60, illustrations=ill, clips=clips)
        new = sb.write_storyboard("t", "Chinese", 60, illustrations=ill, clips=clips)
        for s in new:
            for k in ("beats", "facts", "layout_hint"):
                s.pop(k)
        assert new == old
    # both go through the one shared normaliser (no private copy left in storyboard.py)
    assert not hasattr(sb, "_base_scenes")
    seen = []
    real = llm.normalise_scenes
    monkeypatch.setattr(llm, "normalise_scenes",
                        lambda *a, **k: seen.append(a) or real(*a, **k))
    llm.storyboard("t", "Chinese", 60)
    sb.write_storyboard("t", "Chinese", 60)
    assert len(seen) == 2


def test_empty_storyboard_raises(monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: "[]")
    with pytest.raises(ValueError):
        sb.write_storyboard("t", "Chinese", 60)


def test_punct_matches_captions():
    spec = importlib.util.spec_from_file_location("evp_captions_t", SCRIPTS / "captions.py")
    cap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cap)
    assert cap.PUNCT.pattern == sb.PUNCT.pattern


# ---- compute_beats ---------------------------------------------------------------------

def _w(scene, text, start):
    return {"scene": scene, "text": text, "start": start, "end": start + 0.1}


def test_compute_beats_hand_written():
    scenes = [
        {"id": "a", "narration": "你好，世界。", "beats": [{"word": "世界", "cue": "地球"}]},
        {"id": "b", "narration": "Prefill 很快，Prefill 很快。",
         "beats": [{"word": "Prefill", "cue": "P"},          # repeated -> first occurrence
                   {"word": "很快。", "cue": "punct in word"},  # punctuation stripped
                   {"word": "prefill很", "cue": "case + space"},
                   {"word": "Decode", "cue": "missing"}]},    # not in words -> dropped
        {"id": "c", "narration": "结束", "beats": [{"word": "结束", "cue": "late"}]},
    ]
    frames = [60, 90, 30]  # a: 0-2 s, b: 2-5 s, c: 5-6 s
    words = [_w("a", "你", 0.45), _w("a", "好，", 0.6), _w("a", "世", 0.9), _w("a", "界。", 1.0)]
    # b: one entry per character, and one multi-character entry, as a hand-written file might
    b = list("Prefill") + ["很", "快，"] + ["Pre", "fill"] + ["很", "快。"]
    t = 2.5
    for x in b:
        words.append(_w("b", x, t))
        t += 0.1
    words.append(_w("c", "结", 7.5))  # after the scene's end -> clamped
    words.append(_w("c", "束", 7.6))
    logs = []
    out = sb.compute_beats(scenes, frames, words, fps=30, log=logs.append)
    rows = {(r["scene"], r["cue"]): r for r in out}
    assert rows[("a", "地球")]["frame"] == 27 and rows[("a", "地球")]["t"] == 0.9
    assert rows[("b", "P")]["t"] == 2.5 and rows[("b", "P")]["frame"] == 15
    assert rows[("b", "punct in word")]["t"] == pytest.approx(3.2)
    assert rows[("b", "punct in word")]["frame"] == 36
    assert rows[("b", "case + space")]["t"] == 2.5
    assert ("b", "missing") not in rows and any("Decode" in m for m in logs)
    assert rows[("c", "late")]["frame"] == 29
    assert set(out[0]) == {"scene", "word", "cue", "frame", "t"}
    # rows feed page.beats_by_scene as-is
    assert page.beats_by_scene(out)["b"][0] == {"word": "Prefill", "cue": "P", "frame": 15}


def test_compute_beats_no_words_and_bad_lengths():
    scenes = [{"id": "a", "narration": "x", "beats": [{"word": "x", "cue": ""}]},
              {"id": "b", "narration": "y", "beats": [{"word": "y", "cue": ""}]}]
    logs = []
    assert sb.compute_beats(scenes, [30], [], log=logs.append) == []
    assert logs and "words.json" in logs[-1]
    # negative time (before the scene start) clamps to 0
    out = sb.compute_beats(scenes, [30, 30], [_w("b", "y", 0.2)])
    assert out == [{"scene": "b", "word": "y", "cue": "", "frame": 0, "t": 0.2}]


class _FakeWhisper:
    """faster-whisper stand-in: returns the given (word, start, end) list as one segment."""

    def __init__(self, heard):
        self.heard = heard

    def transcribe(self, audio, language=None, word_timestamps=False):
        words = [SimpleNamespace(word=w, start=s, end=e) for w, s, e in self.heard[audio]]
        return [SimpleNamespace(words=words)], None


def test_compute_beats_on_captions_scene_words():
    """words.json built by captions.scene_words itself (fake Whisper, real mapping code)."""
    spec = importlib.util.spec_from_file_location("evp_captions_t2", SCRIPTS / "captions.py")
    cap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cap)
    scenes = [
        {"id": "intro", "narration": "推理分两步：Prefill 和 Decode。",
         "beats": [{"word": "Prefill", "cue": "左块"}, {"word": "Decode", "cue": "右块"}]},
        {"id": "kv", "narration": "KV Cache 让 Decode 不必重算，速度更快！",
         "beats": [{"word": "KV Cache", "cue": "缓存条"}, {"word": "速度更快", "cue": "箭头加速"}]},
    ]
    # Whisper hears the characters (some misheard), roughly 0.15 s each
    heard = {}
    for s in scenes:
        chars = [c for c in s["narration"] if not cap.PUNCT.match(c)]
        heard[s["id"]] = [(c, round(k * 0.15, 3), round(k * 0.15 + 0.12, 3))
                          for k, c in enumerate(chars)]
    model = _FakeWhisper(heard)
    fps, frames, lead = 30, [150, 180], 0.45
    words, start = [], 0.0
    for s, n in zip(scenes, frames):
        words += cap.scene_words(model, s["id"], s, start + lead)
        start += n / fps
    assert any(w["text"].endswith("：") for w in words)  # punctuation glued to a character
    out = sb.compute_beats(scenes, frames, words, fps=fps)
    assert [(r["scene"], r["word"]) for r in out] == [
        ("intro", "Prefill"), ("intro", "Decode"), ("kv", "KV Cache"), ("kv", "速度更快")]
    # "推理分两步" = 5 chars before Prefill -> 0.45 + 5 * 0.15 = 1.2 s -> frame 36
    assert out[0]["t"] == pytest.approx(1.2) and out[0]["frame"] == 36
    # kv starts at 5 s; "KV Cache" is the first character -> lead only
    assert out[2]["t"] == pytest.approx(5.45) and out[2]["frame"] == round(0.45 * 30)
    for r in out:
        n = frames[[s["id"] for s in scenes].index(r["scene"])]
        assert 0 <= r["frame"] < n


def test_beats_reach_draw_in_a_real_render(tmp_path):
    """compute_beats rows → page.build_page → Chromium: draw() sees the beat frame."""
    from PIL import Image
    scenes = [{"id": "a", "title": "A", "narration": "一二", "beats": []},
              {"id": "b", "title": "B", "narration": "三四五", "beats": [{"word": "四五", "cue": "红"}]}]
    frames = [20, 30]
    words = [_w("a", "一", 0.1), _w("a", "二", 0.2),
             _w("b", "三", 0.8), _w("b", "四", 1.0), _w("b", "五", 1.1)]
    beats = sb.compute_beats(scenes, frames, words, fps=30)
    assert beats == [{"scene": "b", "word": "四五", "cue": "红", "frame": 10, "t": 1.0}]
    code = ("function draw(ctx, f, n, W, H, T){ const b = T.sceneBeats[0];"
            " ctx.fillStyle = (b && f >= b.frame) ? '#ff0000' : '#000000';"
            " ctx.fillRect(0, 0, W, H); }")
    html = page.build_page(scenes, frames, {"a": code, "b": code}, 64, 36, beats=beats)
    p = page.write_page(tmp_path, html)
    paths, errors = page.render_stills(p, [25, 29, 30, 35], tmp_path / "st", 64, 36)
    assert errors == []
    reds = [Image.open(x).convert("RGB").getpixel((32, 10))[0] > 200 for x in paths]
    assert reds == [False, False, True, True]  # scene b starts at 20; beat at its frame 10
