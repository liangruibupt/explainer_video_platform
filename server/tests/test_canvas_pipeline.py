"""Part F (docs/CANVAS_AGENTS_CONTRACT.md §2): the Canvas sub-agent flow wired into
pipeline._run, the sample-review gate, the canvas file API, recover() and the workflow node.

Parts A-E are faked through their contract signatures (stub modules are put into
sys.modules when a part is not on this branch), the skill scripts are faked through
pipeline._sh, and the final index.html is built with the real page.build_page and rendered
once through page.render_stills.
"""
import importlib
import json
import sys
import threading
import time
import types
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main, pipeline
import app.canvas as canvas_pkg

REAL_RUN = pipeline._run

SCENES = [
    {"id": "s1", "title": "开场", "narration": "为什么天空是蓝色的？", "visual": "标题",
     "sfx": "whoosh", "beats": [{"word": "蓝色", "cue": "天空变蓝"}]},
    {"id": "s2", "title": "散射", "narration": "阳光里的蓝光更容易被空气分子散射。", "visual": "图示",
     "beats": [{"word": "散射", "cue": "箭头散开"}]},
    {"id": "s3", "title": "波长", "narration": "波长越短，散射越强。", "visual": "曲线", "beats": []},
    {"id": "s4", "title": "结尾", "narration": "所以天空是蓝色的。", "visual": "结尾", "beats": []},
]
FRAMES = [40, 50, 45, 35]


def draw_js(color):
    return ("function draw(ctx, f, n, W, H, T) {\n"
            f"  ctx.fillStyle = '{color}';\n"
            "  ctx.fillRect(0, 0, W * (f + 1) / n, H * 0.5);\n}\n")


KIT = "function makeKit(T) { return { rand: (s) => () => 0.5, beat: (w) => null }; }\n"
SAMPLE = draw_js("#ff0000")


def _new_id():
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def _part(monkeypatch, name):
    """The real part module when it is on the branch, else an empty stub module."""
    full = f"app.canvas.{name}"
    try:
        mod = importlib.import_module(full)
    except ModuleNotFoundError as e:
        if e.name != full:
            raise
        mod = types.ModuleType(full)
        monkeypatch.setitem(sys.modules, full, mod)
    monkeypatch.setattr(canvas_pkg, name, mod, raising=False)
    return mod


@dataclass
class FakeCtx:  # same fields as workers.WorkContext (contract §8.0)
    d: Path
    scenes: list
    frames: list
    width: int
    height: int
    beats: list
    facts: dict
    style: dict = field(default_factory=dict)
    kit_js: str = ""
    bg_data_url: str = ""
    images: dict = field(default_factory=dict)
    clips: dict = field(default_factory=dict)
    context: str = ""


class World:
    """Fakes for parts A-E and the skill scripts; records what the pipeline asked for."""

    def __init__(self, monkeypatch, *, searched=True, review_plan=None, eval_ok=7):
        self.calls = []
        self.design_feedback = []
        self.revised = []
        self.review_plan = review_plan if review_plan is not None else [
            # first review: error on s3 (worker 1) and s2 (the sample), warn on s1
            [{"scene": "s3", "severity": "error", "kind": "overlap", "detail": "x", "fix": "y"},
             {"scene": "s2", "severity": "error", "kind": "clipped", "detail": "x", "fix": "y"},
             {"scene": "s1", "severity": "warn", "kind": "style_drift", "detail": "x", "fix": "y"}],
            # second review: s3 fixed, s2 still wrong (keep the original sample), warn stays
            [{"scene": "s2", "severity": "error", "kind": "clipped", "detail": "x", "fix": "y"},
             {"scene": "s1", "severity": "warn", "kind": "style_drift", "detail": "x", "fix": "y"}],
        ]
        mp = monkeypatch
        research = _part(mp, "research")
        websearch = _part(mp, "websearch")
        storyboard = _part(mp, "storyboard")
        design = _part(mp, "design")
        workers = _part(mp, "workers")
        review = _part(mp, "review")
        evaluate = _part(mp, "evaluate")

        def fake_research(topic, brief, language, log=None, *, max_queries=4):
            self.calls.append("research")
            return {"searched": searched, "error": None if searched else "not configured",
                    "queries": ["q1", "q2", "q3", "q4"] if searched else [],
                    "summary": "要点", "audience": "大众", "angle": "从现象讲起",
                    "facts": [{"id": f"f{i}", "claim": f"事实 {i}",
                               "source_url": f"https://example.org/{i}" if searched else None,
                               "source_title": f"来源 {i}", "published": None}
                              for i in range(1, 13 if searched else 4)]}
        mp.setattr(research, "research", fake_research, raising=False)
        mp.setattr(websearch, "configured", lambda: False, raising=False)

        def fake_storyboard(topic, language, seconds, *, brief="", facts=None, illustrations=0,
                            clips=0, music_ai=False, meta=None):
            self.calls.append("storyboard")
            self.storyboard_facts = facts
            return json.loads(json.dumps(SCENES))
        mp.setattr(storyboard, "write_storyboard", fake_storyboard, raising=False)

        def fake_beats(scenes, frames, words, fps=30):
            self.calls.append("beats")
            assert words, "beats need words.json"
            return [{"scene": s["id"], "word": b["word"], "cue": b["cue"], "frame": 10, "t": 0.3}
                    for s in scenes for b in s.get("beats") or []]
        mp.setattr(storyboard, "compute_beats", fake_beats, raising=False)

        def fake_design(ctx, log=None, feedback=None):
            self.calls.append("design")
            self.design_feedback.append(feedback)
            dd = ctx.d / "design"
            dd.mkdir(exist_ok=True)
            style = {"theme": {"bg": "#101820", "ink": "#f4ede4", "dim": "#9a8f85",
                               "accent": "#e0603f", "accent2": "#7fb0c8", "font": "sans-serif"},
                     "motifs": [{"name": "光线", "helper": "ray", "desc": "讲散射时"}],
                     "notes": "蓝色代表短波"}
            (dd / "style.json").write_text(json.dumps(style, ensure_ascii=False))
            (dd / "kit.js").write_text(KIT)
            (dd / "sample.json").write_text(json.dumps({"scene": "s2", "reason": "信息最密",
                                                        "rounds": 1, "issues": [],
                                                        "feedback": feedback or []}))
            from PIL import Image
            for k in range(2):
                Image.new("RGB", (64, 36), (20, 40, 200)).save(dd / f"sample_{k}.png")
            (ctx.d / "scenes_code").mkdir(exist_ok=True)
            (ctx.d / "scenes_code" / "s2.js").write_text(SAMPLE)
            return SimpleNamespace(style=style, kit_js=KIT, sample_id="s2", sample_code=SAMPLE,
                                   rounds=1, issues=[])
        mp.setattr(design, "make_design", fake_design, raising=False)

        if not hasattr(workers, "WorkContext"):
            mp.setattr(workers, "WorkContext", FakeCtx, raising=False)

        world = self

        class FakeWorker:
            def __init__(self, ctx, k, idx, sample_code, log=None):
                self.ctx, self.k, self.idx = ctx, k, idx

            def revise(self, issues):
                world.revised.append((self.k, sorted({i["scene"] for i in issues})))
                return {self.ctx.scenes[i]["id"]: draw_js("#00ff00") for i in self.idx}
        mp.setattr(workers, "SceneWorker", FakeWorker, raising=False)
        mp.setattr(workers, "plan_groups",
                   lambda scenes, frames, sample_id, size=(2, 3): [[0], [2, 3]], raising=False)

        def fake_run_workers(ctx, groups, sample_code, log=None, max_parallel=4):
            self.calls.append("scene_agents")
            assert ctx.kit_js == KIT and ctx.style.get("motifs")
            (ctx.d / "agents").mkdir(exist_ok=True)
            ws = []
            for k, g in enumerate(groups):
                ids = [ctx.scenes[i]["id"] for i in g]
                (ctx.d / "agents" / f"g{k}.json").write_text(json.dumps(
                    {"group": ids, "turns": 5, "rounds": 1, "status": "done",
                     "scenes": {sid: {"status": "submitted", "fallback": sid == "s4",
                                      "problems": []} for sid in ids}, "log": []}))
                ws.append(FakeWorker(ctx, k, g, sample_code))
            codes = {"s1": draw_js("#0000ff"), "s3": draw_js("#00ffff"), "s4": None}
            return codes, ws
        mp.setattr(workers, "run_workers", fake_run_workers, raising=False)

        plan = list(self.review_plan)

        def fake_review(ctx, codes, groups, log=None):
            self.calls.append("review")
            issues = plan.pop(0) if plan else []
            (ctx.d / "review").mkdir(exist_ok=True)
            out = {"issues": issues, "summary": "整体一致", "rounds": 1}
            (ctx.d / "review" / "global.json").write_text(json.dumps(out, ensure_ascii=False))
            return out
        mp.setattr(review, "global_review", fake_review, raising=False)

        def fake_evaluate(job, d, ctx=None):
            self.calls.append("evaluate")
            names = ["av_duration", "total_frames", "no_fallback", "narration_level",
                     "music_bed", "static_frames", "beat_motion", "captions"]
            checks = [{"name": n, "ok": i < eval_ok, "value": 1, "threshold": 1, "detail": ""}
                      for i, n in enumerate(names)]
            (d / "eval").mkdir(exist_ok=True)
            (d / "eval" / "report.json").write_text(json.dumps({"passed": eval_ok == 8,
                                                                "checks": checks}))
            return {"passed": eval_ok == 8, "checks": checks}
        mp.setattr(evaluate, "evaluate", fake_evaluate, raising=False)

        def fake_sh(args, cwd, log):
            args = [str(a) for a in args]
            cwd = Path(cwd)
            name = Path(args[1]).name if len(args) > 1 else ""
            if name == "narrate.py":
                self.calls.append("narrate")
                (cwd / "durations.json").write_text(json.dumps(FRAMES))
                (cwd / "audio").mkdir(exist_ok=True)
                for i in range(len(FRAMES)):
                    (cwd / "audio" / f"s{i + 1:02d}.mp3").write_bytes(b"mp3")
                (cwd / "narration.wav").write_bytes(b"wav")
            elif name == "captions.py":
                self.calls.append("captions")
                scenes = json.loads((cwd / "scenes.json").read_text())
                words, t = [], 0.0
                for s in scenes:
                    for ch in s["narration"]:
                        words.append({"scene": s["id"], "text": ch, "start": t, "end": t + 0.1})
                        t += 0.1
                (cwd / "words.json").write_text(json.dumps(words, ensure_ascii=False))
                (cwd / "captions.ass").write_text("[Script Info]\n")
            elif name == "sfx.py":
                self.calls.append("sfx")
                (cwd / "sfx.wav").write_bytes(b"wav")
            elif name == "mix_bgm.py":
                self.calls.append("mix")
                (cwd / "narration_bgm.wav").write_bytes(b"wav")
                with Path(log).open("a") as f:
                    f.write("mix narration -24.0 dB, music -36.0 dB\n")
            elif name == "capture_html.py":
                self.calls.append("capture")
                html = (cwd / "index.html").read_text()
                assert "function draw" in html
                self.index_html = html
                self.capture_args = [str(a) for a in args]
                (cwd / "silent.mp4").write_bytes(b"mp4")
                if "--errors-out" in self.capture_args:
                    out = self.capture_args[self.capture_args.index("--errors-out") + 1]
                    (cwd / out).write_text(json.dumps(getattr(self, "capture_errors", [])))
            elif "final.mp4" in args and "-i" in args and args[-1] == "final.mp4":
                self.calls.append("compose")
                self.compose_args = args
                (cwd / "final.mp4").write_bytes(b"mp4")
            elif args[-1] == "poster.jpg":
                (cwd / "poster.jpg").write_bytes(b"jpg")
            elif "scene_code" in str(log):  # unreachable, keeps the dispatcher explicit
                pass
            else:
                raise AssertionError(f"unexpected command {args}")
        mp.setattr(pipeline, "_sh", fake_sh)
        mp.setattr(pipeline.subprocess, "check_output", lambda *a, **k: b"5.67\n")
        mp.setattr(pipeline, "REVIEW_POLL_SECONDS", 0.01)


def _create(monkeypatch, *, renderer="html", sample_review=False, scenes=None, music="none",
            captions=True):
    monkeypatch.setattr(pipeline, "_run", lambda jid: None)
    jid = _new_id()
    job = pipeline.create_job(jid, "天空为什么是蓝色", "中文（普通话）", 30, "16:9", captions,
                              music, "Zhiyu", brief="讲给中学生", renderer=renderer,
                              scenes=scenes, sample_review=sample_review)
    return jid, job


def _keys(job):
    return [s["key"] for s in job["steps"]]


def _status(job):
    return {s["key"]: s["status"] for s in job["steps"]}


def _wait(jid, pred, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = pipeline.read_job(jid)
        if pred(j):
            return j
        time.sleep(0.02)
    raise AssertionError(f"timeout; job: {json.dumps(pipeline.read_job(jid), ensure_ascii=False)[:1500]}")


# ---------------------------------------------------------------- step lists


def test_step_lists(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    _, j = _create(monkeypatch)
    assert j["canvas_agents"] is True and j["sample_review"] is False
    assert _keys(j) == [k for k, _ in pipeline.CANVAS_STEPS if k != "sample_review"]
    labels = {s["key"]: s["label"] for s in j["steps"]}
    assert labels["research"] == "理解需求 + 联网检索"
    assert labels["storyboard"] == "Opus 5.5 写文稿和分镜"
    assert labels["scene_agents"] == "sub-agent 并行写分镜代码"
    assert labels["evaluate"] == "评估测试"

    _, j = _create(monkeypatch, sample_review=True)
    assert "sample_review" in _keys(j) and j["sample_review"] is True
    assert _keys(j).index("sample_review") == _keys(j).index("design") + 1

    for renderer, steps in (("remotion", pipeline.STEPS), ("previs3d", pipeline.PREVIS_STEPS)):
        _, j = _create(monkeypatch, renderer=renderer, sample_review=True)
        assert _keys(j) == [k for k, _ in steps]
        assert j["canvas_agents"] is False and j["sample_review"] is False

    monkeypatch.setenv("EVP_CANVAS_AGENTS", "0")
    _, j = _create(monkeypatch, sample_review=True)
    assert _keys(j) == [k for k, _ in pipeline.STEPS]
    assert j["canvas_agents"] is False and j["sample_review"] is False


# ---------------------------------------------------------------- full flow with fakes


def test_canvas_flow_end_to_end(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    w = World(monkeypatch)
    w.capture_errors = [{"scene": "s4", "frame": 200, "f": 3, "error": "no draw() for this scene",
                         "count": 40}]
    jid, _ = _create(monkeypatch)
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    d = pipeline.job_dir(jid)
    assert j["status"] == "done", j.get("error")
    # capture records the page's draw() errors for evaluate's no_fallback
    assert w.capture_args[-2:] == ["--errors-out", "capture_errors.json"]
    assert json.loads((d / "capture_errors.json").read_text())[0]["scene"] == "s4"
    assert {s["key"]: s.get("note") for s in j["steps"]}["capture"] == \
        "40 帧 draw() 报错（s4），这些帧用了标题卡"
    assert w.calls == ["research", "storyboard", "narrate", "captions", "beats", "design",
                       "scene_agents", "review", "review", "sfx", "mix", "capture", "compose",
                       "evaluate"]
    st = _status(j)
    assert st["illustrate"] == st["clips"] == st["music_ai"] == "skipped"
    assert all(v == "done" for k, v in st.items() if k not in ("illustrate", "clips", "music_ai"))
    notes = {s["key"]: s.get("note") for s in j["steps"]}
    assert notes["research"] == "检索 4 次，12 条事实"
    assert j["research"] == {"searched": True, "queries": 4, "facts": 12, "error": None}
    assert w.storyboard_facts["facts"][0]["id"] == "f1"
    assert json.loads((d / "research" / "facts.json").read_text())["searched"] is True
    assert notes["storyboard"] == "4 段，2 个关键词"
    assert json.loads((d / "beats.json").read_text())[0] == {
        "scene": "s1", "word": "蓝色", "cue": "天空变蓝", "frame": 10, "t": 0.3}
    assert notes["design"] == "样张 s2，1 轮"
    assert notes["scene_agents"] == "2 个 sub-agent，4 段，1 段兜底"
    # review: worker 1 revised s3; a new one-scene worker (k=2) revised the sample s2
    assert sorted(w.revised) == [(1, ["s3"]), (2, ["s2"])]
    assert notes["review"] == "1 个 error 已修复，1 个 warn，1 个 error 未解决"
    assert (d / "scenes_code" / "s3.js").read_text() == draw_js("#00ff00")  # revised kept
    assert (d / "scenes_code" / "s2.js").read_text() == SAMPLE  # revision was not better
    fin = json.loads((d / "review" / "final.json").read_text())
    assert fin["kept"] == {"s2": "original", "s3": "revised", "s4": "revised"}  # s4 was a fallback
    assert fin["errors_before"] == 2 and fin["errors_left"] == 1 and fin["fixed"] == 1
    assert (d / "review" / "global_1.json").exists()
    # index.html: kept codes, kit and beats; s4 None -> title-card fallback
    html = (d / "index.html").read_text()
    assert "#00ff00" in html and "#ff0000" in html and "#0000ff" in html
    assert "makeKit" in html and "天空变蓝" in html
    assert notes["evaluate"] == "通过 7/8 项"
    assert j["eval"] == {"passed": False, "failed": ["captions"]}
    assert "ass=captions.ass" in w.compose_args
    assert j["video"] == "final.mp4" and j["duration"] == 5.67
    assert [s["frames"] for s in j["scenes"]] == FRAMES


def test_final_page_really_renders(monkeypatch, tmp_path):
    """The index.html the pipeline writes draws every scene in Chromium (real page core)."""
    from app.canvas import page
    ctx = FakeCtx(d=tmp_path, scenes=SCENES, frames=FRAMES, width=320, height=180,
                  beats=[{"scene": "s1", "word": "蓝色", "cue": "c", "frame": 10}], facts={},
                  style={"theme": {"bg": "#101820"}}, kit_js=KIT)
    cv = {"ctx": ctx, "codes": {"s1": draw_js("#0000ff"), "s2": SAMPLE, "s3": None,
                                "s4": draw_js("#00ff00")}}
    p = pipeline._canvas_index(cv)
    assert p == tmp_path / "index.html"
    starts = page.scene_starts(FRAMES)
    paths, errors = page.render_stills(p, [starts[0] + 20, starts[1] + 49, starts[2] + 5,
                                           starts[3] + 34], tmp_path / "st", 320, 180)
    # only the fallback scene reports that it has no draw()
    assert [(e["scene"], e["error"]) for e in errors] == [("s3", "no draw() for this scene")]
    from PIL import Image
    px = [Image.open(x).convert("RGB").getpixel((5, 5)) for x in paths]
    assert px[0][2] > 200 and px[0][0] < 60       # s1 blue
    assert px[1][0] > 200 and px[1][1] < 60       # s2 (sample) red
    assert px[3][1] > 200 and px[3][0] < 60       # s4 green
    assert px[2] != px[0]                          # s3 title-card fallback, not a scene colour


def test_research_without_search_and_eval_error(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    World(monkeypatch, searched=False, review_plan=[[]])
    from app.canvas import evaluate

    def boom(job, d, ctx=None):
        raise RuntimeError("ffprobe missing")
    monkeypatch.setattr(evaluate, "evaluate", boom, raising=False)
    jid, _ = _create(monkeypatch, captions=False)
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    notes = {s["key"]: s.get("note") for s in j["steps"]}
    assert j["status"] == "done"  # the video is fine; only evaluation failed
    assert notes["research"] == "未配置联网检索，使用模型知识（3 条事实）"
    assert j["research"]["searched"] is False and j["research"]["facts"] == 3
    assert notes["review"] == "无 error，0 个 warn"
    assert _status(j)["captions"] == "done"  # beats need words.json even without captions
    assert _status(j)["evaluate"] == "failed" and notes["evaluate"].startswith("评估出错")
    assert j["eval"]["passed"] is False and "ffprobe" in j["eval"]["error"]


def test_fixed_scenes_skip_research(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    w = World(monkeypatch, review_plan=[[]])
    plain = [{k: v for k, v in s.items() if k != "beats"} for s in SCENES]
    jid, _ = _create(monkeypatch, scenes=plain)
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert "research" not in w.calls and "storyboard" not in w.calls
    assert _status(j)["research"] == "skipped"
    assert {s["key"]: s.get("note") for s in j["steps"]}["storyboard"] == "使用给定分镜"
    assert json.loads((pipeline.job_dir(jid) / "beats.json").read_text()) == []


def test_legacy_flow_unchanged(monkeypatch):
    monkeypatch.setenv("EVP_CANVAS_AGENTS", "0")
    w = World(monkeypatch)
    monkeypatch.setattr(pipeline.llm, "storyboard",
                        lambda *a, **k: json.loads(json.dumps(SCENES)))
    seen = {}

    def fake_scene_html(scenes, frames, width, height, **k):
        seen["frames"] = frames
        return "<html><script>function draw(ctx, f, n, W, H, T) {}</script></html>"
    monkeypatch.setattr(pipeline.llm, "scene_html", fake_scene_html)
    jid, _ = _create(monkeypatch)
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert _keys(j) == [k for k, _ in pipeline.STEPS]
    assert w.calls == ["narrate", "sfx", "mix", "captions", "capture", "compose"]
    assert seen["frames"] == FRAMES and "research" not in j and "eval" not in j
    assert "--errors-out" not in w.capture_args  # legacy capture command unchanged


# ---------------------------------------------------------------- sample review gate

client = TestClient(main.app)


def test_sample_review_revise_then_approve(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    w = World(monkeypatch, review_plan=[[]])
    jid, _ = _create(monkeypatch, sample_review=True)
    assert client.post(f"/api/jobs/{jid}/sample-review",
                       json={"action": "approve"}).status_code == 409  # not waiting yet
    t = threading.Thread(target=REAL_RUN, args=(jid,), daemon=True)
    t.start()
    j = _wait(jid, lambda j: j["status"] == "waiting_review")
    assert _status(j)["sample_review"] == "waiting" and _status(j)["scene_agents"] == "pending"
    assert client.delete(f"/api/jobs/{jid}").status_code == 409
    r = client.post(f"/api/jobs/{jid}/sample-review",
                    json={"action": "revise", "note": "  标题再大一点  "})
    assert r.status_code == 200 and r.json() == {"ok": True}
    _wait(jid, lambda j: j["status"] == "waiting_review" and len(w.design_feedback) == 2)
    assert w.design_feedback == [None, ["标题再大一点"]]
    j = pipeline.read_job(jid)
    assert j["sample_feedback"] == ["标题再大一点"]
    assert "已重做 1 次" in {s["key"]: s.get("note") for s in j["steps"]}["sample_review"]
    assert not (pipeline.job_dir(jid) / "design" / "decision.json").exists()
    assert client.post(f"/api/jobs/{jid}/sample-review",
                       json={"action": "approve", "note": ""}).status_code == 200
    t.join(20)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert _status(j)["sample_review"] == "done"
    assert w.calls.count("design") == 2 and "scene_agents" in w.calls


def test_sample_review_limit(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    w = World(monkeypatch, review_plan=[[]])
    jid, _ = _create(monkeypatch, sample_review=True)
    t = threading.Thread(target=REAL_RUN, args=(jid,), daemon=True)
    t.start()
    for k in range(4):
        _wait(jid, lambda j: j["status"] == "waiting_review" and len(w.design_feedback) == k + 1)
        assert client.post(f"/api/jobs/{jid}/sample-review",
                           json={"action": "revise", "note": f"改 {k}"}).status_code == 200
    t.join(20)
    j = pipeline.read_job(jid)
    assert j["status"] == "failed" and j["error"] == "样张修改次数已达上限"
    assert _status(j)["sample_review"] == "failed"
    assert len(w.design_feedback) == 4 and "scene_agents" not in w.calls


def test_sample_review_body_validation(monkeypatch):
    jid, _ = _create(monkeypatch, sample_review=True)
    j = pipeline.read_job(jid)
    j["status"] = "waiting_review"
    pipeline._save(j)
    assert client.post(f"/api/jobs/{jid}/sample-review",
                       json={"action": "maybe"}).status_code == 422
    assert client.post(f"/api/jobs/{jid}/sample-review",
                       json={"action": "revise", "note": "x" * 2001}).status_code == 422
    assert client.post("/api/jobs/20260101-000000-abcdef/sample-review",
                       json={"action": "approve"}).status_code == 404
    assert client.post(f"/api/jobs/{jid}/sample-review",
                       json={"action": "revise", "note": "颜色"}).status_code == 200
    dec = json.loads((pipeline.job_dir(jid) / "design" / "decision.json").read_text())
    assert dec["action"] == "revise" and dec["note"] == "颜色" and dec["at"] > 0


def test_job_in_sample_review_reaches_create_job(monkeypatch):
    got = {}
    monkeypatch.setattr(pipeline, "create_job", lambda *a, **k: got.update(k) or {"id": "x"})
    r = client.post("/api/jobs", json={"topic": "天空为什么是蓝色", "music": "none",
                                       "sample_review": True})
    assert r.status_code == 201 and got["sample_review"] is True
    client.post("/api/jobs", json={"topic": "天空为什么是蓝色", "music": "none"})
    assert got["sample_review"] is False


# ---------------------------------------------------------------- canvas files API


@pytest.fixture
def canvas_job(monkeypatch):
    jid, _ = _create(monkeypatch)
    d = pipeline.job_dir(jid)
    for sub in ("research", "design", "review", "eval", "agents", "stills", "scenes_code"):
        (d / sub).mkdir(exist_ok=True)
    (d / "research" / "facts.json").write_text('{"facts": []}')
    (d / "design" / "sample_0.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (d / "scenes_code" / "s1.js").write_text(SAMPLE)
    (d / "eval" / "report.md").write_text("# 报告")
    (d / "agents" / "g0.json").write_text('{"group": ["s1"]}')
    (d / "secret.json").write_text('{"x": 1}')
    (d / "research" / "link.json").symlink_to(d / "secret.json")
    return jid


def test_canvas_files_read(canvas_job):
    base = f"/api/jobs/{canvas_job}/canvas"
    r = client.get(f"{base}/research/facts.json")
    assert r.status_code == 200 and r.json() == {"facts": []}
    r = client.get(f"{base}/design/sample_0.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get(f"{base}/scenes_code/s1.js").text == SAMPLE
    assert client.get(f"{base}/eval/report.md").text == "# 报告"
    idx = client.get(base).json()
    assert idx["design"] == ["sample_0.png"] and idx["agents"] == ["g0.json"]
    assert "stills" not in idx and "link.json" in idx["research"]
    assert client.get(f"{base}/eval/missing.json").status_code == 404


@pytest.mark.parametrize("path", [
    "research/..%2Fjob.json", "..%2Fjob.json", "research/%2E%2E%2Fjob.json",
    "research/../job.json", "../job.json", "job.json", "secret.json",
    "research/.hidden.json", "research/facts.json.py", "research/x.py", "pipeline/x.json",
    "img/s1.png", "research/link.json", "research/sub%2Ffacts.json",
    "research/%2E%2E", "research/fa%00cts.json",
])
def test_canvas_files_traversal(canvas_job, path):
    r = client.get(f"/api/jobs/{canvas_job}/canvas/{path}")
    _refused(r, path)


def _refused(r, path):
    """404/405, or (when web/dist is built) the SPA catch-all page: never a job file."""
    spa = r.status_code == 200 and r.headers["content-type"].startswith("text/html") \
        and main.WEB.exists()
    assert r.status_code in (404, 405) or spa, (path, r.status_code)
    assert '"x": 1' not in r.text and '"topic"' not in r.text


def test_canvas_bad_job_id():
    _refused(client.get("/api/jobs/..%2F..%2Fetc/canvas/research/facts.json"), "bad id")
    assert client.get("/api/jobs/20260101-000000-abcdef/canvas").status_code == 404


# ---------------------------------------------------------------- recover + workflow node


def test_recover_marks_waiting_and_running_failed(monkeypatch):
    waiting, _ = _create(monkeypatch, sample_review=True)
    running, _ = _create(monkeypatch)
    done, _ = _create(monkeypatch)
    for jid, status in ((waiting, "waiting_review"), (running, "running"), (done, "done")):
        j = pipeline.read_job(jid)
        j["status"] = status
        if status == "waiting_review":
            next(s for s in j["steps"] if s["key"] == "sample_review")["status"] = "waiting"
        if status == "running":
            j["steps"][0]["status"] = "running"
        pipeline._save(j)
    with TestClient(main.app):  # startup hook, like uvicorn
        pass
    w, r, dn = (pipeline.read_job(x) for x in (waiting, running, done))
    assert w["status"] == "failed" and "样张" in w["error"] and "重启" in w["error"]
    assert _status(w)["sample_review"] == "failed"
    assert r["status"] == "failed" and "重启" in r["error"] and r["steps"][0]["status"] == "failed"
    assert dn["status"] == "done"
    # a failed job can be deleted again
    assert client.delete(f"/api/jobs/{waiting}").status_code == 200


def test_workflow_node_sample_review(monkeypatch):
    from app.workflows import nodes
    p = nodes.NODES["explainer.video"]["params"]["sample_review"]
    assert p["type"] == "boolean" and p["default"] is False
    got = {}
    monkeypatch.setattr(nodes.pipeline, "create_job", lambda *a, **k: got.update(k))
    monkeypatch.setattr(nodes.pipeline, "read_job",
                        lambda jid: {"status": "failed", "error": "stop here"})
    params = {k: v["default"] for k, v in nodes.NODES["explainer.video"]["params"].items()}
    params["sample_review"] = True
    ctx = SimpleNamespace(meta={}, note=lambda m: None, dir=Path("."))
    with pytest.raises(RuntimeError, match="stop here"):
        nodes.NODES["explainer.video"]["run"]({"topic": "天空"}, params, ctx)
    assert got["sample_review"] is True
