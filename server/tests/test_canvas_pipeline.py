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
        self.efforts = {}
        self.design_feedback = []
        self.design_args = []
        self.design_sleep = 0.0
        self.review_sleep = 0.0
        self.captions_sleep = 0.0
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

        def fake_research(topic, brief, language, log=None, *, max_queries=4, effort=None):
            self.calls.append("research")
            self.efforts["research"] = effort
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
                            clips=0, music_ai=False, meta=None, effort=None):
            self.calls.append("storyboard")
            self.efforts["storyboard"] = effort
            self.storyboard_facts = facts
            return json.loads(json.dumps(SCENES))
        mp.setattr(storyboard, "write_storyboard", fake_storyboard, raising=False)

        def fake_beats(scenes, frames, words, fps=30):
            self.calls.append("beats")
            assert words, "beats need words.json"
            return [{"scene": s["id"], "word": b["word"], "cue": b["cue"], "frame": 10, "t": 0.3}
                    for s in scenes for b in s.get("beats") or []]
        mp.setattr(storyboard, "compute_beats", fake_beats, raising=False)

        def fake_design(ctx, log=None, feedback=None, preset=None, cached=None):
            self.calls.append("design")
            self.design_feedback.append(feedback)
            self.design_args.append({"frames": list(ctx.frames), "beats": list(ctx.beats),
                                     "preset": (preset or {}).get("id"), "cached": cached})
            time.sleep(self.design_sleep)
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
        mp.setattr(design, "estimate_frames",
                   lambda scenes, fps=30: [30 + 3 * len(s["narration"]) for s in scenes],
                   raising=False)
        mp.setattr(design, "estimate_beats",
                   lambda scenes, frames: [{"scene": s["id"], "word": b["word"], "cue": b["cue"],
                                            "frame": 5, "t": 0.1, "estimated": True}
                                           for s in scenes for b in s.get("beats") or []],
                   raising=False)

        def fake_make_kit(ctx, preset, log=None):
            self.calls.append("make_kit")
            return {"theme": {"bg": "#000000"}, "preset": (preset or {}).get("id")}, KIT
        mp.setattr(design, "make_kit", fake_make_kit, raising=False)

        # presets: real list / resolve; the cached kits (part P) are faked
        from app.canvas import presets
        self.kits = {"dark-keynote": ({"theme": {"bg": "#0b0f17"}, "preset": "dark-keynote",
                                       "motifs": [{"name": "m", "helper": "glow", "desc": ""}]},
                                      KIT)}
        mp.setattr(presets, "has_kit", lambda pid: pid in self.kits, raising=False)

        def fake_load_kit(pid):
            if pid not in self.kits:
                raise KeyError(pid)
            return self.kits[pid]
        mp.setattr(presets, "load_kit", fake_load_kit, raising=False)

        # Polly speech marks: one mark per narration character, 0.1 s apart
        timing = _part(mp, "timing")
        self.marks_fail = False

        def fake_marks(scenes, voice, **k):
            self.calls.append("marks")
            if self.marks_fail:
                raise RuntimeError("no polly")
            return [[{"time": 100 * i, "type": "word", "value": c}
                     for i, c in enumerate(s["narration"])] for s in scenes]
        mp.setattr(timing, "scene_marks", fake_marks, raising=False)

        # fast mode (part R)
        fast = _part(mp, "fast")

        def fake_write_codes(ctx, log=None, max_parallel=4):
            self.calls.append("write_codes")
            self.fast_ctx = ctx
            codes = {s["id"]: draw_js("#0000ff") for s in ctx.scenes}
            codes[ctx.scenes[-1]["id"]] = None
            (ctx.d / "scenes_code").mkdir(exist_ok=True)
            for sid, c in codes.items():
                if c:
                    (ctx.d / "scenes_code" / f"{sid}.js").write_text(c)
            return codes
        mp.setattr(fast, "write_codes", fake_write_codes, raising=False)

        def fake_review_and_fix(ctx, codes, log=None):
            self.calls.append("review_and_fix")
            time.sleep(self.review_sleep)
            codes = dict(codes)
            codes[ctx.scenes[-1]["id"]] = draw_js("#00ff00")
            summ = {"issues": [], "errors_before": 2, "errors_left": 1, "fixed": 1, "warns": 3}
            (ctx.d / "review").mkdir(exist_ok=True)
            (ctx.d / "review" / "final.json").write_text(json.dumps(summ))
            return codes, summ
        mp.setattr(fast, "review_and_fix", fake_review_and_fix, raising=False)
        mp.setattr(pipeline, "_video_frames", lambda p: sum(FRAMES))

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
                time.sleep(self.captions_sleep)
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
                (cwd / args[3]).write_bytes(b"mp4")
                if "--errors-out" in self.capture_args:
                    out = self.capture_args[self.capture_args.index("--errors-out") + 1]
                    (cwd / out).write_text(json.dumps(getattr(self, "capture_errors", [])))
            elif "final.mp4" in args and "-i" in args and args[-1] == "final.mp4":
                self.calls.append("compose")
                self.compose_args = args
                (cwd / "final.mp4").write_bytes(b"mp4")
            elif "concat" in args:
                self.calls.append("concat")
                Path(args[-1]).write_bytes(b"mp4")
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
            captions=True, mode="fine", style_preset="auto"):
    monkeypatch.setattr(pipeline, "_run", lambda jid: None)
    jid = _new_id()
    job = pipeline.create_job(jid, "天空为什么是蓝色", "中文（普通话）", 30, "16:9", captions,
                              music, "Zhiyu", brief="讲给中学生", renderer=renderer,
                              scenes=scenes, sample_review=sample_review, mode=mode,
                              style_preset=style_preset)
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


def _clear_env(monkeypatch):
    for k in ("EVP_CANVAS_AGENTS", "EVP_CANVAS_MODE", "EVP_FAST_EXTRAS"):
        monkeypatch.delenv(k, raising=False)


def test_step_lists(monkeypatch):
    _clear_env(monkeypatch)
    _, j = _create(monkeypatch)
    assert j["canvas_agents"] is True and j["sample_review"] is False and j["mode"] == "fine"
    assert _keys(j) == [k for k, _ in pipeline.CANVAS_STEPS if k != "sample_review"]
    labels = {s["key"]: s["label"] for s in j["steps"]}
    assert labels["research"] == "理解需求 + 联网检索"
    assert labels["storyboard"] == "Opus 5.5 写文稿和分镜"
    assert labels["scene_agents"] == "sub-agent 并行写分镜代码"
    assert labels["evaluate"] == "评估测试"
    assert j["style_preset"] == "auto" and j["preset_id"] is None

    _, j = _create(monkeypatch, sample_review=True)
    assert "sample_review" in _keys(j) and j["sample_review"] is True
    assert _keys(j).index("sample_review") == _keys(j).index("design") + 1

    # fast mode: its own list; sample_review is forced off
    _, j = _create(monkeypatch, mode="fast", sample_review=True, style_preset="blueprint")
    assert _keys(j) == [k for k, _ in pipeline.FAST_STEPS]
    assert _keys(j) == ["research", "storyboard", "illustrate", "clips", "music_ai", "narrate",
                        "captions", "scene_code", "review", "sfx", "mix", "capture", "compose",
                        "evaluate"]
    assert j["canvas_agents"] is False and j["sample_review"] is False
    assert j["mode"] == "fast" and j["fast_extras"] is True and j["style_preset"] == "blueprint"

    for renderer, steps in (("remotion", pipeline.STEPS), ("previs3d", pipeline.PREVIS_STEPS)):
        for mode in ("fine", "fast", None):
            _, j = _create(monkeypatch, renderer=renderer, sample_review=True, mode=mode)
            assert _keys(j) == [k for k, _ in steps]
            assert j["canvas_agents"] is False and j["sample_review"] is False
            assert j["mode"] is None and j["style_preset"] is None

    # default mode: EVP_CANVAS_MODE (fast by default); EVP_CANVAS_AGENTS=0 means fast
    _, j = _create(monkeypatch, mode=None)
    assert j["mode"] == "fast"
    monkeypatch.setenv("EVP_CANVAS_MODE", "fine")
    _, j = _create(monkeypatch, mode=None)
    assert j["mode"] == "fine"
    monkeypatch.setenv("EVP_CANVAS_AGENTS", "0")
    _, j = _create(monkeypatch, mode=None, sample_review=True)
    assert j["mode"] == "fast" and j["sample_review"] is False
    _, j = _create(monkeypatch, mode="fine")  # an explicit mode wins over the defaults
    assert j["mode"] == "fine"
    # EVP_FAST_EXTRAS=0: the plain old step list, plus the evaluation
    monkeypatch.setenv("EVP_FAST_EXTRAS", "0")
    _, j = _create(monkeypatch, mode="fast")
    assert _keys(j) == [k for k, _ in pipeline.STEPS] + ["evaluate"]
    assert j["fast_extras"] is False

    with pytest.raises(ValueError):
        _create(monkeypatch, style_preset="no-such-preset")
    with pytest.raises(ValueError):
        _create(monkeypatch, mode="slow")


# ---------------------------------------------------------------- full flow with fakes


def test_canvas_flow_end_to_end(monkeypatch):
    monkeypatch.delenv("EVP_CANVAS_AGENTS", raising=False)
    w = World(monkeypatch)
    w.capture_errors = [{"scene": "s4", "frame": 200, "f": 3, "error": "no draw() for this scene",
                         "count": 40}]
    jid, _ = _create(monkeypatch, style_preset="dark-keynote")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    d = pipeline.job_dir(jid)
    assert j["status"] == "done", j.get("error")
    assert w.efforts == {"research": None, "storyboard": None}  # fine: model default effort
    # capture records the page's draw() errors for evaluate's no_fallback
    assert w.capture_args[-2:] == ["--errors-out", "capture_errors.json"]
    assert json.loads((d / "capture_errors.json").read_text())[0]["scene"] == "s4"
    assert {s["key"]: s.get("note") for s in j["steps"]}["capture"] == \
        "40 帧 draw() 报错（s4），这些帧用了标题卡"
    assert w.calls[:2] == ["research", "storyboard"]
    # design runs next to narration; the keyword beats come from the Polly speech marks
    assert w.calls.index("narrate") < w.calls.index("beats") < w.calls.index("scene_agents")
    assert w.calls.index("beats") < w.calls.index("captions")  # beats do not wait for Whisper
    assert {"marks", "design", "captions"} <= set(w.calls)
    rest = [c for c in w.calls if c in ("scene_agents", "review", "sfx", "mix", "capture",
                                        "compose", "evaluate")]
    assert rest == ["scene_agents", "review", "review", "sfx", "mix", "capture", "compose",
                    "evaluate"]
    assert w.calls.index("design") < w.calls.index("scene_agents")
    assert w.calls.index("captions") < w.calls.index("compose")
    # design got the estimated frames; the real frames / beats were put into ctx afterwards
    assert w.design_args[0]["frames"] == [30 + 3 * len(s["narration"]) for s in SCENES]
    assert w.design_args[0]["beats"][0]["estimated"] is True
    assert w.design_args[0]["preset"] == j["preset_id"] == "dark-keynote"
    assert w.design_args[0]["cached"] == w.kits["dark-keynote"]
    assert (d / "words_marks.json").exists()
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
    assert notes["narrate"] == "Polly 词时间：关键词对齐 2/2"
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
    w = World(monkeypatch, searched=False, review_plan=[[]])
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
    # no captions: Whisper is skipped, the beats come from the Polly speech marks
    assert _status(j)["captions"] == "skipped" and "captions" not in w.calls
    assert notes["captions"] == "不加字幕；关键词时间来自 Polly"
    assert pipeline.read_job(jid)["preset_id"] == "chalkboard"  # auto -> presets.pick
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
    """EVP_FAST_EXTRAS=0: the plain old flow (single llm.scene_html call), then evaluate."""
    _clear_env(monkeypatch)
    monkeypatch.setenv("EVP_CANVAS_AGENTS", "0")
    monkeypatch.setenv("EVP_FAST_EXTRAS", "0")
    w = World(monkeypatch)
    monkeypatch.setattr(pipeline.llm, "storyboard",
                        lambda *a, **k: json.loads(json.dumps(SCENES)))
    seen = {}

    def fake_scene_html(scenes, frames, width, height, **k):
        seen["frames"] = frames
        return "<html><script>function draw(ctx, f, n, W, H, T) {}</script></html>"
    monkeypatch.setattr(pipeline.llm, "scene_html", fake_scene_html)
    jid, _ = _create(monkeypatch, mode=None)
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert _keys(j) == [k for k, _ in pipeline.STEPS] + ["evaluate"]
    assert w.calls == ["narrate", "sfx", "mix", "captions", "capture", "compose", "evaluate"]
    assert seen["frames"] == FRAMES and "research" not in j
    assert j["eval"]["passed"] is False and j["preset_id"] is None
    assert "--errors-out" not in w.capture_args  # legacy capture command unchanged


def test_remotion_unchanged(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch)
    monkeypatch.setattr(pipeline.llm, "storyboard",
                        lambda *a, **k: json.loads(json.dumps(SCENES)))
    import app.remotion as rem
    import app.remotion.render as rr
    monkeypatch.setattr(rem, "write_project", lambda *a, **k: None)
    monkeypatch.setattr(rem, "prepare_media", lambda *a, **k: None)
    monkeypatch.setattr(rr, "render", lambda proj, out, log: Path(out).write_bytes(b"mp4"))
    jid, _ = _create(monkeypatch, renderer="remotion", mode="fast")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert w.calls == ["narrate", "mix", "captions"]
    assert "eval" not in j and j["mode"] is None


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


# ---------------------------------------------------------------- modes (CANVAS_MODES_CONTRACT)


def _steps(job):
    return {s["key"]: s for s in job["steps"]}


def test_fast_flow_end_to_end(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch)
    jid, _ = _create(monkeypatch, mode="fast", style_preset="dark-keynote")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    d = pipeline.job_dir(jid)
    assert j["status"] == "done", j.get("error")
    assert j["mode"] == "fast" and j["preset_id"] == "dark-keynote"
    assert "design" not in w.calls and "scene_agents" not in w.calls and "make_kit" not in w.calls
    assert [c for c in w.calls if c not in ("marks", "beats", "captions")] == [
        "research", "storyboard", "narrate", "write_codes", "review_and_fix", "sfx", "mix",
        "capture", "compose", "evaluate"]
    # the cached preset kit and the real frames / Polly beats reach fast.write_codes
    ctx = w.fast_ctx
    assert (ctx.style, ctx.kit_js) == w.kits["dark-keynote"]
    assert ctx.frames == FRAMES and ctx.beats and ctx.beats[0]["word"] == "蓝色"
    notes = {k: s.get("note") for k, s in _steps(j).items()}
    assert notes["scene_code"] == "4 段，画风 dark-keynote，1 段兜底"
    assert notes["review"] == "1 个 error 已修复，3 个 warn，1 个 error 未解决"
    assert (d / "scenes_code" / "s4.js").read_text() == draw_js("#00ff00")  # fixed code kept
    assert "#00ff00" in (d / "index.html").read_text()
    assert w.capture_args[-2:] == ["--errors-out", "capture_errors.json"]
    assert j["eval"]["passed"] is False and notes["evaluate"] == "通过 7/8 项"
    assert all(s["status"] in ("done", "skipped") for s in j["steps"])
    # EVP_FAST_EFFORT (default low) reaches research and storyboard in fast mode
    assert w.efforts == {"research": "low", "storyboard": "low"}
    assert _steps(j)["captions"]["label"].startswith("Polly 词级时间")


def test_fast_without_cached_kit_uses_make_kit(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch, review_plan=[[]])
    w.kits.clear()
    jid, _ = _create(monkeypatch, mode="fast", style_preset="blueprint")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    assert "make_kit" in w.calls and w.fast_ctx.style["preset"] == "blueprint"


def test_fast_critical_path(monkeypatch):
    """research -> storyboard -> narrate (+ speech marks) -> scene_code -> review -> capture ->
    compose; Whisper captions run next to scene_code / review and only gate compose."""
    _clear_env(monkeypatch)
    w = World(monkeypatch)
    w.captions_sleep, w.review_sleep = 0.6, 0.2
    jid, _ = _create(monkeypatch, mode="fast", style_preset="dark-keynote")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    st = _steps(j)
    path = ["research", "storyboard", "narrate", "scene_code", "review", "capture", "compose"]
    for a, b in zip(path, path[1:]):
        assert st[b]["started"] >= st[a]["ended"], (a, b)
    cap = st["captions"]
    assert cap["status"] == "done" and cap["started"] >= st["narrate"]["ended"]
    # off the critical path: scene code and review start before Whisper has finished
    assert st["scene_code"]["started"] < cap["ended"]
    assert st["review"]["started"] < cap["ended"]
    assert st["compose"]["started"] >= cap["ended"]  # captions.ass is burnt in by compose
    # every step has wall times in job.json
    for k in path + ["captions", "mix", "evaluate"]:
        assert st[k]["ended"] >= st[k]["started"] > 0, k


def test_fine_design_runs_next_to_narration(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch, review_plan=[[]])
    w.design_sleep = 0.4
    jid, _ = _create(monkeypatch, mode="fine")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    st = _steps(j)
    assert st["design"]["started"] < st["narrate"]["ended"]  # contract §1
    assert st["design"]["started"] >= st["storyboard"]["ended"]
    assert st["scene_agents"]["started"] >= st["design"]["ended"]
    assert w.design_args[0]["frames"] != FRAMES  # estimated
    log = (pipeline.job_dir(jid) / "pipeline.log").read_text()
    assert "estimate_frames: estimated" in log and "real [40, 50, 45, 35]" in log


def test_fine_revision_redoes_kit_from_preset(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch, review_plan=[[]])
    jid, _ = _create(monkeypatch, mode="fine", sample_review=True, style_preset="dark-keynote")
    t = threading.Thread(target=REAL_RUN, args=(jid,), daemon=True)
    t.start()
    _wait(jid, lambda j: j["status"] == "waiting_review")
    client.post(f"/api/jobs/{jid}/sample-review", json={"action": "revise", "note": "冷色"})
    _wait(jid, lambda j: j["status"] == "waiting_review" and len(w.design_args) == 2)
    client.post(f"/api/jobs/{jid}/sample-review", json={"action": "approve"})
    t.join(20)
    assert pipeline.read_job(jid)["status"] == "done"
    assert w.design_args[0]["cached"] == w.kits["dark-keynote"]
    assert w.design_args[1]["cached"] is None and w.design_args[1]["preset"] == "dark-keynote"
    assert w.design_args[1]["frames"] == FRAMES  # the revision sees the real frames


def test_speech_marks_failure_falls_back_to_whisper(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch, review_plan=[[]])
    w.marks_fail = True
    jid, _ = _create(monkeypatch, mode="fast", captions=False, style_preset="dark-keynote")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "done", j.get("error")
    st = _steps(j)
    assert st["captions"]["status"] == "done"  # needed for the beats
    assert st["scene_code"]["started"] >= st["captions"]["ended"]
    assert "关键词对齐 2/2" in st["captions"]["note"]
    assert not (pipeline.job_dir(jid) / "words_marks.json").exists()


def test_captions_failure_fails_job(monkeypatch):
    _clear_env(monkeypatch)
    w = World(monkeypatch, review_plan=[[]])
    real = pipeline._sh

    def sh(args, cwd, log):
        if Path(str(args[1])).name == "captions.py":
            raise RuntimeError("whisper died")
        return real(args, cwd, log)
    monkeypatch.setattr(pipeline, "_sh", sh)
    jid, _ = _create(monkeypatch, mode="fast", style_preset="dark-keynote")
    REAL_RUN(jid)
    j = pipeline.read_job(jid)
    assert j["status"] == "failed" and "whisper died" in j["error"]
    assert _status(j)["captions"] == "failed" and "compose" not in w.calls


# ---------------------------------------------------------------- speech marks -> words


def test_words_from_marks_offsets_and_beats():
    from app.canvas import storyboard as sb, timing
    scenes = [{"id": "a", "narration": "天空，是蓝色的。", "beats": [{"word": "蓝色", "cue": "c"}]},
              {"id": "b", "narration": "GPU 很快", "beats": [{"word": "很快", "cue": "d"}]}]
    marks = [[{"time": 50, "type": "word", "value": "天空"}, {"time": 400, "type": "word", "value": "是"},
              {"time": 600, "type": "word", "value": "蓝色"}, {"time": 900, "type": "word", "value": "的"}],
             [{"time": 0, "type": "word", "value": "GPU"}, {"time": 500, "type": "word", "value": "很快"}]]
    words = timing.words_from_marks(scenes, marks, [60, 45], lead=450)
    a = [x for x in words if x["scene"] == "a"]
    assert "".join(x["text"] for x in a) == "天空，是蓝色的。"
    assert a[0]["start"] == 0.5 and a[3]["start"] == 1.05  # lead 0.45 + mark 0.6
    b = [x for x in words if x["scene"] == "b"]
    assert b[0]["start"] >= 2.0 + 0.45  # scene b starts after 60 frames
    beats = sb.compute_beats(scenes, [60, 45], words)
    assert [(x["scene"], x["word"]) for x in beats] == [("a", "蓝色"), ("b", "很快")]
    assert beats[0]["frame"] == round(1.05 * 30)


def test_speech_marks_uses_narrate_ssml():
    from app.canvas import timing
    import io
    seen = {}

    class Client:
        def synthesize_speech(self, **k):
            seen.update(k)
            body = '{"time":6,"type":"word","start":7,"end":13,"value":"天空"}\n' \
                   '{"time":300,"type":"sentence","start":0,"end":9,"value":"x"}\n'
            return {"AudioStream": io.BytesIO(body.encode())}
    m = timing.speech_marks("天空 GPU", voice="Zhiyu", client=Client())
    assert m == [{"time": 6, "type": "word", "start": 7, "end": 13, "value": "天空"}]
    assert seen["OutputFormat"] == "json" and seen["SpeechMarkTypes"] == ["word"]
    assert seen["TextType"] == "ssml" and seen["Engine"] == "neural"
    assert seen["Text"] == timing._narrate().to_ssml("天空 GPU", timing._narrate().load_lexicon())


# ---------------------------------------------------------------- parallel capture


def test_capture_chunks():
    assert pipeline.capture_chunks(1650, 4) == [(0, 413), (413, 826), (826, 1239), (1239, 1650)]
    assert pipeline.capture_chunks(170, 4) == [(0, 170)]  # short page: one chunk
    assert pipeline.capture_chunks(200, 4) == [(0, 100), (100, 200)]
    for total in (1, 89, 90, 181, 1799, 5400):
        ch = pipeline.capture_chunks(total, 4)
        assert ch[0][0] == 0 and ch[-1][1] == total and len(ch) <= 4
        assert all(a[1] == b[0] for a, b in zip(ch, ch[1:]))


def test_merge_errors():
    got = pipeline._merge_errors([[{"scene": "s1", "error": "x", "frame": 5, "count": 3}],
                                  [{"scene": "s1", "error": "x", "frame": 90, "count": 2},
                                   {"scene": "s2", "error": "y", "frame": 120}], []])
    assert got == [{"scene": "s1", "error": "x", "frame": 5, "count": 5},
                   {"scene": "s2", "error": "y", "frame": 120, "count": 1}]


def test_capture_parallel_real(tmp_path, monkeypatch):
    """Real Chromium: 3 chunks of a 4-scene page, lossless concat, frame count checked, draw()
    errors of the fallback scene merged; the frames match a single-process capture."""
    from app.canvas import page
    ctx = FakeCtx(d=tmp_path, scenes=SCENES, frames=FRAMES, width=160, height=90, beats=[],
                  facts={}, style={"theme": {"bg": "#101820"}}, kit_js=KIT)
    pipeline._canvas_index({"ctx": ctx, "codes": {"s1": draw_js("#0000ff"), "s2": SAMPLE,
                                                  "s3": None, "s4": draw_js("#00ff00")}})
    log = tmp_path / "pipeline.log"
    total = sum(FRAMES)
    monkeypatch.setattr(pipeline, "MIN_CHUNK_FRAMES", 30)
    n = pipeline.capture_parallel(tmp_path, "index.html", "silent.mp4", total, 160, 90, log,
                                  errors_out="capture_errors.json", n=3)
    pipeline._sh([pipeline.PY, pipeline.SCRIPTS / "capture_html.py", "index.html",
                  "single.mp4", "--frames", total, "--size", "160x90"], tmp_path, log)
    assert n == 3
    assert pipeline._video_frames(tmp_path / "silent.mp4") == total
    assert not (tmp_path / "capture_chunks").exists()
    errs = json.loads((tmp_path / "capture_errors.json").read_text())
    assert [(e["scene"], e["count"]) for e in errs] == [("s3", 45)]
    assert "capture: 3 chunks" in log.read_text()
    from app.canvas import evaluate as ev
    a = ev.grey_frames(tmp_path / "silent.mp4", width=32, fps=30)
    b = ev.grey_frames(tmp_path / "single.mp4", width=32, fps=30)
    assert a.shape == b.shape and float(abs(a.astype(float) - b.astype(float)).mean()) < 2.0


def test_capture_html_range_is_backward_compatible(tmp_path):
    html = tmp_path / "p.html"
    html.write_text("<canvas id=c width=64 height=36></canvas><script>window.seek = async f => "
                    "{const x = document.getElementById('c').getContext('2d'); x.fillStyle = "
                    "'rgb(' + f * 10 + ',0,0)'; x.fillRect(0, 0, 64, 36)};</script>")
    log = tmp_path / "log"
    pipeline._sh([pipeline.PY, pipeline.SCRIPTS / "capture_html.py", html, "all.mp4",
                  "--frames", 12, "--size", "64x36"], tmp_path, log)
    pipeline._sh([pipeline.PY, pipeline.SCRIPTS / "capture_html.py", html, "part.mp4",
                  "--frames", 12, "--size", "64x36", "--start", 4, "--end", 9], tmp_path, log)
    assert pipeline._video_frames(tmp_path / "all.mp4") == 12
    assert pipeline._video_frames(tmp_path / "part.mp4") == 5
    with pytest.raises(RuntimeError):
        pipeline._sh([pipeline.PY, pipeline.SCRIPTS / "capture_html.py", html, "bad.mp4",
                      "--frames", 12, "--start", 12], tmp_path, log)


# ---------------------------------------------------------------- API + workflow node


def test_presets_api():
    from app.canvas import presets
    rows = client.get("/api/presets").json()
    assert [r["id"] for r in rows] == presets.ids()
    r0 = next(r for r in rows if r["id"] == "dark-keynote")
    assert r0["preview"] == "/api/presets/dark-keynote/preview" and r0["name"]
    r = client.get(r0["preview"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"
    for bad in ("nope", "..%2F__init__", "dark-keynote.json", "%2E%2E"):
        _refused(client.get(f"/api/presets/{bad}/preview"), bad)


def test_job_in_mode_and_preset(monkeypatch):
    got = {}
    monkeypatch.setattr(pipeline, "create_job", lambda *a, **k: got.update(k) or {"id": "x"})
    base = {"topic": "天空为什么是蓝色", "music": "none"}
    assert client.post("/api/jobs", json=base).status_code == 201
    assert got["mode"] is None and got["style_preset"] == "auto"
    r = client.post("/api/jobs", json={**base, "mode": "fine", "style_preset": "blueprint"})
    assert r.status_code == 201 and got["mode"] == "fine" and got["style_preset"] == "blueprint"
    assert client.post("/api/jobs", json={**base, "mode": "slow"}).status_code == 422
    assert client.post("/api/jobs", json={**base, "style_preset": "no-such"}).status_code == 422
    assert client.post("/api/jobs", json={**base, "style_preset": "../x"}).status_code == 422


def test_workflow_node_mode_params(monkeypatch):
    from app.workflows import nodes
    ps = nodes.NODES["explainer.video"]["params"]
    assert ps["mode"]["enum"] == ["fast", "fine"] and ps["mode"]["default"] == "fast"
    assert ps["style_preset"]["default"] == "auto"
    got = {}
    monkeypatch.setattr(nodes.pipeline, "create_job", lambda *a, **k: got.update(k))
    monkeypatch.setattr(nodes.pipeline, "read_job",
                        lambda jid: {"status": "failed", "error": "stop here"})
    params = {k: v["default"] for k, v in ps.items()}
    params.update(mode="fine", style_preset="paper-ink")
    ctx = SimpleNamespace(meta={}, note=lambda m: None, dir=Path("."))
    with pytest.raises(RuntimeError, match="stop here"):
        nodes.NODES["explainer.video"]["run"]({"topic": "天空"}, params, ctx)
    assert got["mode"] == "fine" and got["style_preset"] == "paper-ink"
