"""Runs one explainer-video job through the base skill's scripts, step by step."""
import json
import os
import shutil
import subprocess
import threading
import time
import traceback
from pathlib import Path

from . import llm

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "explainer-video-pipeline" / "scripts"
DATA = Path(os.environ.get("EVP_DATA", ROOT / "data")).resolve()
TOOLS = Path(os.environ.get("EVP_TOOLS", Path.home() / ".cache" / "explainer-video"))
PY = os.environ.get("EVP_PYTHON", str(TOOLS / "venv" / "bin" / "python"))
FFMPEG = os.environ.get("FFMPEG", str(TOOLS / "ffmpeg"))
FFPROBE = os.environ.get("FFPROBE", str(TOOLS / "ffprobe"))
MUSIC_LIB = json.loads((ROOT / "music" / "library.json").read_text())


def music_choices() -> dict:
    """synth/none/ai plus every library track whose file is downloaded."""
    out = {"synth": "合成垫乐", "none": "无音乐", "ai": "AI 生成（古典/氛围…按主题）"}
    for k, v in MUSIC_LIB.items():
        if not k.startswith("_") and (TOOLS / "music" / v["file"]).is_file():
            out[k] = v["label"]
    return out


def _music_arg(key: str) -> list:
    if key in ("synth", "none"):
        return ["--music", key]
    v = MUSIC_LIB[key]
    return ["--music", str(TOOLS / "music" / v["file"]), "--music-volume", str(v.get("volume", 0.72))]


AI_MUSIC_VOLUME = 0.35  # bgm is loudnorm'd to -24 LUFS in mix_bgm.py; 0.35 (-9 dB) puts
# music-only stretches near -35 dB RMS, about 11 dB under the narration (-24 dB), and the
# sidechain ducks it further while someone speaks. 0.8 measured -26.4 dB: too close to voice.
INSTRUMENTAL_LYRICS = "[Intro]\n\n[Instrumental]\n\n[Outro]"
_whisper = None


def transcript_words(path: Path) -> str:
    """faster-whisper (small, CPU) transcript of an audio file: a vocals proxy, as in
    infra/music/check_audio.py. Empty for instrumental music. A lone 'You' is a common
    false hit on instrumentals and is ignored."""
    global _whisper
    from faster_whisper import WhisperModel
    if _whisper is None:
        _whisper = WhisperModel("small", device="cpu", compute_type="int8",
                                download_root=str(TOOLS / "hf" / "hub"))
    segs, _ = _whisper.transcribe(str(path), vad_filter=True)
    text = " ".join(s.text.strip() for s in segs).strip()
    return "" if text.strip(" .!?").lower() in ("", "you") else text

STEPS = [
    ("storyboard", "Opus 5.5 写分镜"),
    ("illustrate", "Qwen-Image 生成插图"),
    ("clips", "MiniMax H3 生成视频镜头"),
    ("music_ai", "YuE2 生成背景音乐"),
    ("narrate", "Polly 合成旁白"),
    ("scene_code", "Opus 5.5 写绘制代码"),
    ("sfx", "放置音效"),
    ("mix", "混音"),
    ("captions", "Whisper 逐字字幕"),
    ("capture", "逐帧渲染"),
    ("compose", "FFmpeg 合成"),
]
# renderer="previs3d" (docs/PREVIS_CONTRACT.md section 2): planning and asset building run
# next to narration; the shots are compiled after the captions (words.json) and rendered one
# by one (shots/sNN.mp4) before the Main film.
PREVIS_STEPS = [
    ("storyboard", "Opus 5.5 写分镜"),
    ("previs_plan", "Opus 5.5 规划 3D 资产和镜头"),
    ("assets3d", "构建 3D 资产"),
    ("music_ai", "YuE2 生成背景音乐"),
    ("narrate", "Polly 合成旁白"),
    ("mix", "混音"),
    ("captions", "Whisper 逐字字幕"),
    ("shots", "编译镜头 + 逐帧检查"),
    ("project", "写 Remotion 工程"),
    ("shot_render", "渲染镜头片段"),
    ("capture", "渲染成片"),
    ("compose", "FFmpeg 合成"),
]
# renderer="html" with the Canvas sub-agent flow (docs/CANVAS_AGENTS_CONTRACT.md §2): research
# before the storyboard, captions (words.json -> beats.json) right after narration, a design
# sample and optional human gate, parallel scene sub-agents, one global review, evaluation.
CANVAS_STEPS = [
    ("research", "理解需求 + 联网检索"),
    ("storyboard", "Opus 5.5 写文稿和分镜"),
    ("illustrate", "Qwen-Image 生成插图"),
    ("clips", "MiniMax H3 生成视频镜头"),
    ("music_ai", "YuE2 生成背景音乐"),
    ("narrate", "Polly 合成旁白"),
    ("captions", "Whisper 词级时间"),
    ("design", "样张与设计约定"),
    ("sample_review", "人工确认样张"),
    ("scene_agents", "sub-agent 并行写分镜代码"),
    ("review", "统一检查"),
    ("sfx", "放置音效"),
    ("mix", "混音"),
    ("capture", "逐帧渲染"),
    ("compose", "FFmpeg 合成"),
    ("evaluate", "评估测试"),
]
# renderer="html", mode="fast" (docs/CANVAS_MODES_CONTRACT.md §1): the single-call flow plus
# web research, keyword frames (beats.json), one global review with automatic fixes, and the
# evaluation. The scene code is written per scene by canvas/fast.py against the preset's kit.
FAST_STEPS = [
    ("research", "理解需求 + 联网检索"),
    ("storyboard", "Opus 5.5 写文稿和分镜"),
    ("illustrate", "Qwen-Image 生成插图"),
    ("clips", "MiniMax H3 生成视频镜头"),
    ("music_ai", "YuE2 生成背景音乐"),
    ("narrate", "Polly 合成旁白"),
    ("captions", "Polly 词级时间 → 关键词帧号；Whisper 字幕（后台）"),
    ("scene_code", "Opus 5.5 写绘制代码（按画风）"),
    ("review", "统一检查"),
    ("sfx", "放置音效"),
    ("mix", "混音"),
    ("capture", "逐帧渲染"),
    ("compose", "FFmpeg 合成"),
    ("evaluate", "评估测试"),
]
MODES = ("fast", "fine")
REVIEW_POLL_SECONDS = 2.0  # design/decision.json poll interval (tests patch it)
MAX_SAMPLE_REVISIONS = 3
SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920)}
_lock = threading.Lock()


def default_mode() -> str:
    """Canvas mode when a job does not name one: EVP_CANVAS_MODE (fast | fine, default fast);
    the old switch EVP_CANVAS_AGENTS=0 means fast."""
    if os.environ.get("EVP_CANVAS_AGENTS", "1").strip() == "0":
        return "fast"
    m = os.environ.get("EVP_CANVAS_MODE", "fast").strip().lower()
    return m if m in MODES else "fast"


def canvas_enabled() -> bool:
    """True when html jobs default to the fine (sub-agent) flow."""
    return default_mode() == "fine"


def fast_extras() -> bool:
    """Fast mode adds research, keyword frames and one review; EVP_FAST_EXTRAS=0 runs the plain
    old flow (for comparisons)."""
    return os.environ.get("EVP_FAST_EXTRAS", "1").strip() != "0"


def steps_for(renderer: str, mode: str | None, sample_review: bool,
              extras: bool = True) -> list:
    """Step list of a job: previs3d, the fine Canvas flow, the fast flow (with or without the
    extras), or the old list for remotion."""
    if renderer == "previs3d":
        return PREVIS_STEPS
    if renderer == "html" and mode == "fine":
        return [(k, l) for k, l in CANVAS_STEPS if k != "sample_review" or sample_review]
    if renderer == "html" and mode == "fast":
        return FAST_STEPS if extras else STEPS + [("evaluate", "评估测试")]
    return STEPS


def job_dir(job_id: str) -> Path:
    return DATA / "jobs" / job_id


def read_job(job_id: str) -> dict:
    p = job_dir(job_id) / "job.json"
    return json.loads(p.read_text()) if p.exists() else {}


def list_jobs() -> list:
    root = DATA / "jobs"
    if not root.exists():
        return []
    jobs = [read_job(p.name) for p in root.iterdir() if (p / "job.json").exists()]
    return sorted(jobs, key=lambda j: j.get("created", 0), reverse=True)


def _save(job: dict) -> None:
    with _lock:
        p = job_dir(job["id"]) / "job.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1))
        tmp.replace(p)


def create_job(job_id: str, topic: str, language: str, seconds: int, ratio: str,
               captions: bool, music: str, voice: str, brief: str = "",
               scene_context: str = "", background_png: bytes = b"",
               illustrations: int = 0, clips: int = 0, renderer: str = "html",
               scenes: list | None = None, previs_plan: dict | None = None,
               sample_review: bool = False, mode: str | None = None,
               style_preset: str = "auto") -> dict:
    """scenes: a fixed storyboard (the storyboard step keeps it, no Opus call). previs_plan: a
    fixed PrevisPlan for a previs3d job (checked by the plan step instead of writing one).
    mode: "fast" | "fine" for renderer=html (None -> default_mode()); other renderers ignore
    it. style_preset: "auto" or a preset id (canvas/presets); unknown ids raise ValueError.
    sample_review: stop after the design sample until a person approves it (fine mode only)."""
    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    style_preset = style_preset or "auto"
    if style_preset != "auto":
        from .canvas import presets
        if style_preset not in presets.ids():
            raise ValueError(f"unknown style preset: {style_preset}")
    mode = (mode or default_mode()) if renderer == "html" else None
    canvas_agents = mode == "fine"
    extras = mode == "fast" and fast_extras()
    sample_review = bool(sample_review and canvas_agents)
    d = job_dir(job_id)
    d.mkdir(parents=True, exist_ok=False)
    if scenes:
        (d / "scenes.json").write_text(json.dumps(scenes, ensure_ascii=False, indent=1))
    if previs_plan:
        (d / "previs").mkdir()
        (d / "previs" / "plan.json").write_text(json.dumps(previs_plan, ensure_ascii=False, indent=1))
    if scene_context:
        (d / "scene_context.txt").write_text(scene_context)
    if background_png:
        (d / "background.png").write_bytes(background_png)
    job = {"id": job_id, "topic": topic, "language": language, "seconds": seconds,
           "ratio": ratio, "captions": captions, "music": music, "voice": voice,
           "brief": brief, "has_background": bool(background_png),
           "illustrations": illustrations, "clips": clips, "renderer": renderer,
           "status": "queued", "created": time.time(), "updated": time.time(),
           "fixed_scenes": bool(scenes), "fixed_plan": bool(previs_plan),
           "canvas_agents": canvas_agents, "sample_review": sample_review,
           "mode": mode, "fast_extras": extras,
           "style_preset": style_preset if renderer == "html" else None, "preset_id": None,
           "steps": [{"key": k, "label": l, "status": "pending"}
                     for k, l in steps_for(renderer, mode, sample_review, extras)],
           "error": None, "video": None, "scenes": []}
    from .feedback import skill_info  # phase 5: skill_version + skill_commit
    job.update(skill_info())
    _save(job)
    threading.Thread(target=_run, args=(job_id,), daemon=True).start()
    return job


def _env() -> dict:
    return dict(os.environ, FFMPEG=FFMPEG, FFPROBE=FFPROBE, HF_HOME=str(TOOLS / "hf"))


def _sh(args: list, cwd: Path, log: Path) -> None:
    with log.open("a") as f:
        f.write(f"\n$ {' '.join(map(str, args))}\n")
        f.flush()
        r = subprocess.run([str(a) for a in args], cwd=cwd, env=_env(), stdout=f,
                           stderr=subprocess.STDOUT, timeout=3600)
    if r.returncode != 0:
        tail = log.read_text()[-1500:]
        raise RuntimeError(f"{Path(str(args[1])).name} 失败（退出码 {r.returncode}）\n{tail}")


def _fallback_music(job: dict) -> str:
    """Library track when AI music fails: guqin for Chinese classical topics, else synth."""
    style = (job.get("music_style") or "").lower()
    classical = any(k in style for k in ("chinese", "guqin", "xiao", "pipa", "erhu", "guzheng"))
    return "guqin" if classical and "guqin" in music_choices() else "synth"


def _prep_clip(raw: Path, out_mp4: Path, frames_dir: Path, w: int, h: int, n: int,
               log: Path) -> int:
    """Turn a 5 s generated clip into a silent W x H background exactly n frames (30 fps)
    long: cover-scale + crop, drop audio, ping-pong (forward then reversed) as often as
    needed. Writes out_mp4 and frames_dir/00001.jpg ...; returns the frame count."""
    pp = out_mp4.with_name(out_mp4.stem + "_pp.mp4")
    vf = (f"[0:v]fps=30,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          "setsar=1,split[a][b];[b]reverse[r];[a][r]concat=n=2:v=1:a=0[v]")
    _sh([FFMPEG, "-y", "-v", "error", "-i", raw, "-filter_complex", vf, "-map", "[v]", "-an",
         "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", pp], out_mp4.parent, log)
    _sh([FFMPEG, "-y", "-v", "error", "-stream_loop", "-1", "-i", pp, "-frames:v", n, "-an",
         "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", out_mp4], out_mp4.parent, log)
    pp.unlink(missing_ok=True)
    frames_dir.mkdir(exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    _sh([FFMPEG, "-y", "-v", "error", "-i", out_mp4, "-q:v", "3", "-frames:v", n,
         frames_dir / "%05d.jpg"], out_mp4.parent, log)
    return len(list(frames_dir.glob("*.jpg")))


def _step_of(job: dict, key: str) -> dict:
    return next(x for x in job["steps"] if x["key"] == key)


def recover() -> int:
    """Called at server start: a job left queued / running / waiting_review by a dead process
    has lost its pipeline thread, so it becomes failed (same rule as workflow nodes). Returns
    the number of jobs marked."""
    n = 0
    for job in list_jobs():
        if job.get("status") not in ("queued", "running", "waiting_review"):
            continue
        for s in job.get("steps", []):
            if s.get("status") in ("running", "waiting"):
                s["status"] = "failed"
        was = job["status"]
        job["status"] = "failed"
        job["error"] = ("服务重启时任务还在等待样张确认，已中断，可以用同一主题重做"
                        if was == "waiting_review" else "服务重启时任务还在运行，已中断，可以用同一主题重做")
        job["updated"] = time.time()
        _save(job)
        n += 1
    return n


# ---------------------------------------------------------------- Canvas sub-agent flow
# docs/CANVAS_AGENTS_CONTRACT.md. The parts are imported lazily so the legacy flow never
# needs them; cv is the run's shared state: ctx (WorkContext), beats, design, groups, codes,
# workers.

def fast_effort() -> str | None:
    """Bedrock output_config.effort of the fast mode's Opus calls (research, storyboard, scene
    code, review): EVP_FAST_EFFORT, default "low"; "" = the model default. Fine mode keeps the
    model default everywhere."""
    from .canvas import fast
    return fast.EFFORT or None


def _effort(job: dict) -> dict:
    """{"effort": ...} for a fast-mode job's Opus calls, else {} (fine / legacy)."""
    if job.get("mode") == "fast" and job.get("fast_extras"):
        e = fast_effort()
        return {"effort": e} if e else {}
    return {}


def _canvas_research(job: dict, d: Path, note) -> dict:
    """research/facts.json + job['research'] (counts only)."""
    from .canvas import research
    r = research.research(job["topic"], job.get("brief", ""), job["language"], log=note,
                          **_effort(job))
    (d / "research").mkdir(exist_ok=True)
    (d / "research" / "facts.json").write_text(json.dumps(r, ensure_ascii=False, indent=1))
    nq, nf = len(r.get("queries") or []), len(r.get("facts") or [])
    job["research"] = {"searched": bool(r.get("searched")), "queries": nq, "facts": nf,
                       "error": r.get("error")}
    s = _step_of(job, "research")
    if r.get("searched"):
        s["note"] = f"检索 {nq} 次，{nf} 条事实"
    else:
        try:
            from .canvas import websearch
            configured = websearch.configured()
        except Exception:  # noqa: BLE001 - treated as not configured
            configured = False
        s["note"] = ("联网检索失败，使用模型知识" if configured else "未配置联网检索，使用模型知识") \
            + f"（{nf} 条事实）"
    return r


def _errors(issues: list, sev: str = "error") -> dict:
    out: dict = {}
    for i in issues or []:
        if isinstance(i, dict) and i.get("severity") == sev:
            out.setdefault(i.get("scene"), []).append(i)
    return out


def _resolve_preset(job: dict, cv: dict, note) -> str | None:
    """job['preset_id'] from job['style_preset'] ("auto" -> presets.pick over topic and
    storyboard); cv gets 'preset' (the preset dict) and 'cached' ((style, kit_js) from
    presets/<id>/ or None when that preset has no cached kit yet)."""
    from .canvas import presets
    pid = presets.resolve(job.get("style_preset") or "auto", job["topic"], job.get("scenes"))
    job["preset_id"] = pid
    cv["preset"] = presets.get_preset(pid) if pid else None
    cv["cached"] = None
    if pid and presets.has_kit(pid):
        try:
            cv["cached"] = presets.load_kit(pid)
        except KeyError:
            cv["cached"] = None
    note(f"style preset: {job.get('style_preset')} -> {pid} "
         f"({'cached kit' if cv['cached'] else 'no cached kit'})")
    return pid


def _canvas_design(job: dict, cv: dict, note, feedback: list) -> None:
    """design/* through part C; puts style + kit into the shared WorkContext. The preset's
    cached kit is used on the first design; a human revision redoes the kit from the preset."""
    from .canvas import design
    cached = None if feedback else cv.get("cached")
    ds = design.make_design(cv["ctx"], log=note, feedback=list(feedback) or None,
                            preset=cv.get("preset"), cached=cached)
    cv["ctx"].style, cv["ctx"].kit_js = ds.style, ds.kit_js
    cv["design"] = ds
    left = sum(len(v) for v in _errors(ds.issues).values())
    _step_of(job, "design")["note"] = (
        f"样张 {ds.sample_id}，{ds.rounds} 轮"
        + (f"，{left} 个 error 未解决" if left else "")
        + (f"，按意见重做 {len(feedback)} 次" if feedback else ""))


def _wait_decision(p: Path) -> dict:
    """Poll design/decision.json until it holds a valid decision; an invalid file is dropped."""
    while True:
        if p.exists():
            try:
                dec = json.loads(p.read_text())
            except (OSError, ValueError):
                dec = None  # half-written; read again next tick
            if isinstance(dec, dict) and dec.get("action") in ("approve", "revise"):
                return dec
            if dec is not None:
                p.unlink(missing_ok=True)
        time.sleep(REVIEW_POLL_SECONDS)


def _sample_review_gate(job: dict, d: Path, cv: dict, note) -> None:
    """Human gate (contract §2): status waiting / job waiting_review until the API writes
    design/decision.json. revise re-runs design with the notes (≤ MAX_SAMPLE_REVISIONS)."""
    s = _step_of(job, "sample_review")
    p = d / "design" / "decision.json"
    p.unlink(missing_ok=True)
    feedback: list = []
    s["started"] = time.time()
    while True:
        s["status"] = "waiting"
        s["note"] = "等待人工确认样张" + (f"（已重做 {len(feedback)} 次）" if feedback else "")
        job["status"] = "waiting_review"
        _save(job)
        dec = _wait_decision(p)
        p.unlink(missing_ok=True)
        text = str(dec.get("note") or "").strip()[:2000]
        note(f"sample_review: {dec['action']} {text!r}")
        if dec["action"] == "approve":
            s["status"], s["ended"] = "done", time.time()
            s["note"] = "已通过" + (f"（重做 {len(feedback)} 次后）" if feedback else "")
            job["status"] = "running"
            _save(job)
            return
        if len(feedback) >= MAX_SAMPLE_REVISIONS:
            job["status"] = "running"
            raise RuntimeError("样张修改次数已达上限")
        feedback.append(text or "请整体改进样张")
        job["sample_feedback"] = list(feedback)
        job["status"] = "running"
        s["status"], s["note"] = "running", f"按意见重做样张（第 {len(feedback)} 次）"
        sd = _step_of(job, "design")
        sd["status"] = "running"
        _save(job)
        _canvas_design(job, cv, note, feedback)
        sd["status"], sd["ended"] = "done", time.time()


def _canvas_scene_agents(job: dict, cv: dict, note) -> None:
    from .canvas import workers
    ctx, ds = cv["ctx"], cv["design"]
    groups = workers.plan_groups(ctx.scenes, ctx.frames, ds.sample_id)
    codes, ws = workers.run_workers(ctx, groups, ds.sample_code, log=note)
    codes = dict(codes)
    if not codes.get(ds.sample_id):
        codes[ds.sample_id] = ds.sample_code
    cv.update(groups=groups, codes=codes, workers=list(ws))
    fb = sum(1 for s in ctx.scenes if not codes.get(s["id"]))
    _step_of(job, "scene_agents")["note"] = (f"{len(ws)} 个 sub-agent，{len(ctx.scenes)} 段"
                                             + (f"，{fb} 段兜底" if fb else ""))


def _canvas_review(job: dict, cv: dict, note) -> None:
    """Global review → the owning workers revise their error scenes (in parallel) → one more
    review → per scene keep the version with fewer errors. Writes review/final.json and the
    kept scenes_code/<id>.js."""
    from concurrent.futures import ThreadPoolExecutor
    from .canvas import review, workers
    ctx, ds = cv["ctx"], cv["design"]
    codes, groups, ws = cv["codes"], cv["groups"], cv["workers"]
    rdir = ctx.d / "review"
    rv = review.global_review(ctx, codes, groups, log=note)
    issues = rv.get("issues") or []
    errs = _errors(issues)
    final_codes, final_issues, kept = dict(codes), list(issues), {}
    if errs:
        rdir.mkdir(exist_ok=True)
        if (rdir / "global.json").exists():
            shutil.copyfile(rdir / "global.json", rdir / "global_1.json")
        owner = {}
        for w, g in zip(ws, groups):
            for i in g:
                owner[ctx.scenes[i]["id"]] = w
        ids = [s["id"] for s in ctx.scenes]
        todo: dict = {}
        for sid, iss in errs.items():
            if sid not in ids:
                continue
            if sid not in owner:  # the sample scene (or a scene no group holds)
                w = workers.SceneWorker(ctx, len(ws), [ids.index(sid)], ds.sample_code, log=note)
                ws.append(w)
                owner[sid] = w
            todo.setdefault(id(owner[sid]), (owner[sid], []))[1].extend(iss)

        def one(item):
            w, iss = item
            try:
                return w.revise(iss) or {}
            except Exception as e:  # noqa: BLE001 - one failed revision keeps the old code
                note(f"revise failed: {e}")
                return {}
        cand = dict(codes)
        with ThreadPoolExecutor(max_workers=max(1, min(4, len(todo)))) as ex:
            for res in ex.map(one, list(todo.values())):
                for sid, c in res.items():
                    if c and sid in cand:
                        cand[sid] = c
        changed = [sid for sid in ids if cand.get(sid) != codes.get(sid)]
        if changed:
            rv2 = review.global_review(ctx, cand, groups, log=note)
            iss2 = rv2.get("issues") or []
            errs2 = _errors(iss2)
            for sid in changed:
                e_new, e_old = len(errs2.get(sid, [])), len(errs.get(sid, []))
                # a tie keeps the reviewed original, except over a title-card fallback
                better = e_new < e_old or (e_new == e_old and not codes.get(sid))
                kept[sid] = "revised" if better else "original"
                if better:
                    final_codes[sid] = cand[sid]
            # issues of a scene come from the review that saw its kept code
            final_issues = [i for i in iss2 if kept.get(i.get("scene")) != "original"] + \
                [i for i in issues if kept.get(i.get("scene")) == "original"]
    before = sum(len(v) for v in errs.values())
    left = sum(len(v) for v in _errors(final_issues).values())
    warns = sum(len(v) for v in _errors(final_issues, "warn").values())
    cv["codes"] = final_codes
    (ctx.d / "scenes_code").mkdir(exist_ok=True)
    for sid, c in final_codes.items():
        if c:
            (ctx.d / "scenes_code" / f"{sid}.js").write_text(c)
    rdir.mkdir(exist_ok=True)
    (rdir / "final.json").write_text(json.dumps(
        {"issues": final_issues, "errors_before": before, "errors_left": left,
         "fixed": max(0, before - left), "warns": warns, "kept": kept,
         "summary": rv.get("summary", "")}, ensure_ascii=False, indent=1))
    _step_of(job, "review")["note"] = _review_msg(before, left, warns)


def _review_msg(before: int, left: int, warns: int) -> str:
    if not before:
        return f"无 error，{warns} 个 warn"
    return f"{max(0, before - left)} 个 error 已修复，{warns} 个 warn" + \
        (f"，{left} 个 error 未解决" if left else "")


def _write_codes(d: Path, codes: dict) -> None:
    (d / "scenes_code").mkdir(exist_ok=True)
    for sid, c in codes.items():
        if c:
            (d / "scenes_code" / f"{sid}.js").write_text(c)


def _fast_kit(cv: dict, note) -> None:
    """ctx.style / ctx.kit_js for fast mode: the preset's cached kit, else design.make_kit
    (a preset without presets/<id>/ should not happen once the kits are built)."""
    ctx = cv["ctx"]
    if cv.get("cached"):
        style, kit = cv["cached"]
    else:
        from .canvas import design
        note("fast: no cached kit, running design.make_kit")
        style, kit = design.make_kit(ctx, cv.get("preset"), log=note)
    ctx.style, ctx.kit_js = dict(style), kit


def _fast_scene_code(job: dict, cv: dict, note) -> None:
    """scenes_code/<id>.js through canvas/fast.write_codes (one Opus call per scene)."""
    from .canvas import fast
    _fast_kit(cv, note)
    ctx = cv["ctx"]
    codes = dict(fast.write_codes(ctx, log=note) or {})
    cv["codes"] = codes
    _write_codes(ctx.d, codes)
    fb = sum(1 for s in ctx.scenes if not codes.get(s["id"]))
    _step_of(job, "scene_code")["note"] = (f"{len(ctx.scenes)} 段，画风 {job.get('preset_id')}"
                                           + (f"，{fb} 段兜底" if fb else ""))


def _fast_review(job: dict, cv: dict, note) -> None:
    """One global review and one rewrite per scene with errors (canvas/fast.review_and_fix;
    it writes review/final.json)."""
    from .canvas import fast
    ctx = cv["ctx"]
    codes, summary = fast.review_and_fix(ctx, cv["codes"], log=note)
    cv["codes"] = dict(codes)
    _write_codes(ctx.d, cv["codes"])
    summary = summary or {}
    before = int(summary.get("errors_before") or 0)
    left = int(summary.get("errors_left") or 0)
    _step_of(job, "review")["note"] = _review_msg(before, left, int(summary.get("warns") or 0))


def _canvas_index(cv: dict) -> Path:
    """index.html: the final page of all scenes with the kept codes (page.build_page)."""
    from .canvas import page
    ctx = cv["ctx"]
    html = page.build_page(ctx.scenes, ctx.frames, cv["codes"], ctx.width, ctx.height,
                           kit_js=ctx.kit_js, style=ctx.style, beats=ctx.beats,
                           bg_data_url=ctx.bg_data_url, images=ctx.images, clips=ctx.clips)
    return page.write_page(ctx.d, html, "index.html")


def _canvas_capture_note(job: dict, d: Path) -> None:
    """capture_errors.json (written by capture_html.py --errors-out) → the capture step note.
    Scenes listed there fell back to the title card on those frames; evaluate's no_fallback
    reads the same file."""
    try:
        errs = json.loads((d / "capture_errors.json").read_text())
    except (OSError, ValueError):
        return
    if errs:
        bad = sorted({str(e.get("scene")) for e in errs})
        n = sum(int(e.get("count") or 1) for e in errs)
        _step_of(job, "capture")["note"] = f"{n} 帧 draw() 报错（{', '.join(bad)}），这些帧用了标题卡"


MIN_CHUNK_FRAMES = 90  # below ~3 s per chunk a Chromium start costs more than it saves


def capture_chunks(total: int, n: int | None = None) -> list[tuple[int, int]]:
    """[start, end) frame ranges for parallel capture: n = min(4, cpu count), fewer when the
    page is short; contiguous, covering 0 .. total."""
    n = n or min(4, os.cpu_count() or 1)
    n = max(1, min(n, total // MIN_CHUNK_FRAMES or 1))
    step = -(-total // n)
    return [(a, min(total, a + step)) for a in range(0, total, step)]


def _video_frames(path: Path) -> int:
    """Video frame count (ffprobe packet count; tests patch it)."""
    r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-count_packets",
                        "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=600)
    return int((r.stdout or "0").strip().split(",")[0] or 0)


def _merge_errors(parts: list) -> list:
    """capture_errors.json rows of all chunks merged per (scene, error): first frame, summed
    count (the same shape a single capture writes)."""
    seen: dict = {}
    for rows in parts:
        for e in rows or []:
            if not isinstance(e, dict):
                continue
            key = (str(e.get("scene")), str(e.get("error")))
            if key in seen:
                seen[key]["count"] = int(seen[key].get("count") or 1) + int(e.get("count") or 1)
            else:
                seen[key] = dict(e, count=int(e.get("count") or 1))
    return list(seen.values())


def capture_parallel(d: Path, page: str, out: str, frames_total: int, w: int, h: int,
                     log: Path, errors_out: str | None = None, n: int | None = None) -> int:
    """silent.mp4 from page in parallel chunks: one capture_html.py (own headless Chromium) per
    [start, end) range, then the ffmpeg concat demuxer (-c copy; every chunk has the same
    libx264 settings). The frame count must equal frames_total. errors_out: the chunks' draw()
    errors merged into one file. Returns the number of chunks; one chunk = the old command."""
    from concurrent.futures import ThreadPoolExecutor
    chunks = capture_chunks(frames_total, n)
    base = [PY, SCRIPTS / "capture_html.py", page]
    common = ["--frames", frames_total, "--size", f"{w}x{h}"]
    if len(chunks) == 1:
        _sh([*base, out, *common, *(["--errors-out", errors_out] if errors_out else [])], d, log)
        return 1
    cdir = d / "capture_chunks"
    shutil.rmtree(cdir, ignore_errors=True)
    cdir.mkdir()

    def one(k_rng):
        k, (a, b) = k_rng
        args = [*base, cdir / f"c{k}.mp4", *common, "--start", a, "--end", b]
        if errors_out:
            args += ["--errors-out", cdir / f"c{k}_errors.json"]
        _sh(args, d, cdir / f"c{k}.log")
    try:
        with ThreadPoolExecutor(max_workers=len(chunks)) as ex:
            list(ex.map(one, enumerate(chunks)))
    finally:
        with log.open("a") as f:
            for k in range(len(chunks)):
                p = cdir / f"c{k}.log"
                if p.exists():
                    f.write(f"--- capture chunk {k} {chunks[k]}\n" + p.read_text(errors="replace"))
    lst = cdir / "list.txt"
    lst.write_text("".join(f"file 'c{k}.mp4'\n" for k in range(len(chunks))))
    _sh([FFMPEG, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy",
         "-movflags", "+faststart", d / out], d, log)
    got = _video_frames(d / out)
    if got != frames_total:
        raise RuntimeError(f"分段渲染拼接后 {got} 帧，应为 {frames_total} 帧")
    if errors_out:
        parts = []
        for k in range(len(chunks)):
            try:
                parts.append(json.loads((cdir / f"c{k}_errors.json").read_text()))
            except (OSError, ValueError):
                parts.append([])
        (d / errors_out).write_text(json.dumps(_merge_errors(parts), ensure_ascii=False, indent=1))
    shutil.rmtree(cdir, ignore_errors=True)
    with log.open("a") as f:
        f.write(f"capture: {len(chunks)} chunks {chunks}, {got} frames\n")
    return len(chunks)


def _canvas_evaluate(job: dict, d: Path, cv: dict, note) -> None:
    """eval/report.* through part E and job['eval']. A failing evaluation does not fail the
    finished video: the step is marked failed and the job stays done."""
    s = _step_of(job, "evaluate")
    s["status"], s["started"] = "running", time.time()
    _save(job)
    try:
        from .canvas import evaluate as ev
        r = ev.evaluate(job, d, cv.get("ctx"))
        checks = r.get("checks") or []
        job["eval"] = {"passed": bool(r.get("passed")),
                       "failed": [c.get("name") for c in checks if c.get("ok") is False]}
        s["note"] = f"通过 {sum(1 for c in checks if c.get('ok'))}/{len(checks)} 项"
        s["status"] = "done"
    except Exception as e:  # noqa: BLE001
        note(traceback.format_exc())
        job["eval"] = {"passed": False, "failed": [], "error": str(e)[:300]}
        s["status"], s["note"] = "failed", f"评估出错：{str(e)[:80]}"
    s["ended"] = time.time()
    _save(job)


def _run(job_id: str) -> None:
    job = read_job(job_id)
    d = job_dir(job_id)
    log = d / "pipeline.log"
    w, h = SIZES.get(job["ratio"], SIZES["16:9"])
    job["status"] = "running"
    _save(job)

    def step(key, fn):
        s = next(x for x in job["steps"] if x["key"] == key)
        s["status"], s["started"] = "running", time.time()
        _save(job)
        fn()
        s["status"], s["ended"] = "done", time.time()
        job["updated"] = time.time()
        _save(job)

    def skip(key):
        s = next((x for x in job["steps"] if x["key"] == key), None)
        if s:  # a previs3d job has no illustrate / clips / scene_code / sfx steps
            s["status"] = "skipped"
            _save(job)

    def note(msg):
        with log.open("a") as f:
            f.write(msg + "\n")

    previs = job.get("renderer") == "previs3d"
    html = job.get("renderer", "html") == "html"
    fine = bool(job.get("canvas_agents"))
    fast = html and job.get("mode") == "fast" and bool(job.get("fast_extras"))
    canvas = fine or fast  # research, beats, page core, review, capture errors
    facts: dict = {}
    cv: dict = {}  # Canvas flow state: ctx, preset, cached, design, codes, groups, workers

    try:
        if canvas and job.get("fixed_scenes"):
            skip("research")
            _step_of(job, "research")["note"] = "使用给定分镜，不检索"
            _save(job)
        elif canvas:
            step("research", lambda: facts.update(_canvas_research(job, d, note)))

        def do_storyboard():
            if job.get("fixed_scenes"):
                job["scenes"] = json.loads((d / "scenes.json").read_text())
                next(x for x in job["steps"] if x["key"] == "storyboard")["note"] = "使用给定分镜"
                return
            meta = {}
            if canvas:
                from .canvas import storyboard as sb
                scenes = sb.write_storyboard(job["topic"], job["language"], job["seconds"],
                                             brief=job.get("brief", ""), facts=facts,
                                             illustrations=job.get("illustrations", 0),
                                             clips=job.get("clips", 0),
                                             music_ai=job["music"] == "ai", meta=meta,
                                             **_effort(job))
                nb = sum(len(s.get("beats") or []) for s in scenes)
                _step_of(job, "storyboard")["note"] = f"{len(scenes)} 段，{nb} 个关键词"
            else:
                scenes = llm.storyboard(job["topic"], job["language"], job["seconds"],
                                        brief=job.get("brief", ""),
                                        illustrations=job.get("illustrations", 0),
                                        clips=job.get("clips", 0),
                                        music_ai=job["music"] == "ai", meta=meta)
            (d / "scenes.json").write_text(json.dumps(scenes, ensure_ascii=False, indent=1))
            job["scenes"] = scenes
            if job["music"] == "ai":
                job["music_style"] = meta.get("music_style") or (
                    "calm cinematic underscore, soft piano and strings, slow, " + llm.MUSIC_TAIL)
        step("storyboard", do_storyboard)
        if canvas:
            _resolve_preset(job, cv, note)
            _save(job)

        # previs3d: plan (Opus) and asset building run in the background next to narration.
        previs_thread, previs_err, previs_out = None, [], {}
        if previs:
            def do_previs_prep():
                from .previs import job as pjob
                for key, fn in (("previs_plan", lambda: previs_out.update(
                                    plan=pjob.plan_step(job, d, note))),
                                ("assets3d", lambda: previs_out.update(
                                    ids=pjob.assets_step(job, d, previs_out["plan"]["plan"], note)))):
                    s = next(x for x in job["steps"] if x["key"] == key)
                    s["status"], s["started"] = "running", time.time()
                    _save(job)
                    try:
                        fn()
                    except Exception as e:  # noqa: BLE001 - raised again after narration
                        s["status"] = "failed"
                        previs_err.append(e)
                        with log.open("a") as f:
                            f.write(traceback.format_exc())
                        _save(job)
                        return
                    s["status"], s["ended"] = "done", time.time()
                    if key == "previs_plan":
                        pl = previs_out["plan"]
                        s["note"] = ("使用给定规划" if pl["fixed"] else f"{pl['rounds']} 轮") + \
                            f"，{len(pl['plan']['assets'])} 个资产、{len(pl['plan']['shots'])} 个镜头"
                    else:
                        s["note"] = "、".join(previs_out["ids"].values())
                    _save(job)
            previs_thread = threading.Thread(target=do_previs_prep, daemon=True)
            previs_thread.start()

        def waiter(s_step):
            def waiting(sec):
                note = f"等待 GPU（{sec // 60} 分钟）" if sec >= 60 else ""
                if s_step.get("note") != note:
                    s_step["note"] = note
                    _save(job)
            return waiting

        # AI video clips and AI music also start right after the storyboard, so every GPU
        # module is woken at the same time (video cold start ~12.5 min, music ~9 min).
        clip_wanted = [s for s in job["scenes"] if s.get("clip")]
        clip_thread, clip_err = None, []
        if clip_wanted:
            s_clip = next(x for x in job["steps"] if x["key"] == "clips")
            s_clip["status"], s_clip["started"] = "running", time.time()
            _save(job)

            def do_clips():
                from . import video
                from concurrent.futures import ThreadPoolExecutor

                def one(s):
                    try:
                        mp4 = video.generate(s["clip"]["prompt"], aspect=job["ratio"],
                                             short_edge=768, duration=5.0, seed=7,
                                             on_wait=waiter(s_clip),
                                             model=job.get("video_model"))
                        (d / f"clip_{s['id']}_raw.mp4").write_bytes(mp4)
                    except Exception as e:  # noqa: BLE001 - a missing clip is not fatal
                        clip_err.append(f"{s['id']}: {e}")
                with ThreadPoolExecutor(max_workers=len(clip_wanted)) as ex:
                    list(ex.map(one, clip_wanted))
            clip_thread = threading.Thread(target=do_clips, daemon=True)
            clip_thread.start()
        else:
            skip("clips")

        music_thread = None
        if job["music"] == "ai":
            s_mus = next(x for x in job["steps"] if x["key"] == "music_ai")
            s_mus["status"], s_mus["started"] = "running", time.time()
            _save(job)

            def do_music_ai():
                from . import music
                style = job["music_style"]
                tries = [("full", 831001), ("off", 831002)]
                for k, (cot, seed) in enumerate(tries):
                    try:
                        r = music.generate(style, INSTRUMENTAL_LYRICS, cot=cot, seed=seed,
                                           on_wait=waiter(s_mus))
                        p = d / f"music_ai_{k}.{r.get('format') or 'flac'}"
                        p.write_bytes(r["flac"])
                        words = transcript_words(p)
                        with log.open("a") as f:
                            f.write(f"music_ai try {k + 1} (cot={cot}, seed={seed}): "
                                    f"{r.get('seconds')} s, transcript {words!r}\n")
                        if not words:
                            job["music_file"] = p.name
                            job["music_source"] = f"YuE2 AI 生成（第 {k + 1} 次，cot={cot}）"
                            s_mus["note"] = f"{round(r.get('seconds') or 0)} 秒纯音乐，无人声"
                            s_mus["status"], s_mus["ended"] = "done", time.time()
                            _save(job)
                            return
                        s_mus["note"] = "检测到人声，换 seed 重试"
                        _save(job)
                    except Exception as e:  # noqa: BLE001 - falls back to a library track
                        with log.open("a") as f:
                            f.write(f"music_ai try {k + 1} failed: {e}\n")
                fb = _fallback_music(job)
                job["music_fallback"] = fb
                job["music_source"] = f"AI 音乐失败或有人声，改用{music_choices().get(fb, fb)}"
                s_mus["note"] = job["music_source"]
                s_mus["status"], s_mus["ended"] = "done", time.time()
                _save(job)
            music_thread = threading.Thread(target=do_music_ai, daemon=True)
            music_thread.start()
        else:
            skip("music_ai")

        # Illustrations run in the background while narration is synthesised: the image
        # endpoint may be cold (about 8 minutes), so it is woken as early as possible.
        wanted = [s for s in job["scenes"] if s.get("illustration")]
        ill_thread, ill_err = None, []
        if wanted:
            s_ill = next(x for x in job["steps"] if x["key"] == "illustrate")
            s_ill["status"], s_ill["started"] = "running", time.time()
            _save(job)

            def do_illustrate():
                from . import image
                from concurrent.futures import ThreadPoolExecutor
                (d / "img").mkdir(exist_ok=True)

                def one(s):
                    def waiting(sec):
                        note = f"等待 GPU（{sec // 60} 分钟）" if sec >= 60 else ""
                        if s_ill.get("note") != note:
                            s_ill["note"] = note
                            _save(job)
                    try:
                        png = image.generate(s["illustration"]["prompt"], ratio=job["ratio"]
                                             if s["illustration"]["place"] == "background"
                                             else "1:1", seed=7, on_wait=waiting)[0]
                        (d / "img" / f"{s['id']}.png").write_bytes(png)
                    except Exception as e:  # noqa: BLE001 - a missing picture is not fatal
                        ill_err.append(f"{s['id']}: {e}")
                # The endpoint runs one request at a time; submit all, they queue in order.
                with ThreadPoolExecutor(max_workers=len(wanted)) as ex:
                    list(ex.map(one, wanted))
            ill_thread = threading.Thread(target=do_illustrate, daemon=True)
            ill_thread.start()
        else:
            skip("illustrate")

        import base64
        media: dict = {}
        img_lock, clip_lock = threading.Lock(), threading.Lock()

        def gather_images():
            """Wait for the illustration thread (once): (images {id: data URL}, background
            data URL, scene context text). Safe to call from the design thread."""
            with img_lock:
                if "imgs" in media:
                    return media["imgs"], media["bg"], media["ctx"]
                imgs = {}
                if ill_thread:
                    ill_thread.join()
                    s_ill["status"], s_ill["ended"] = "done", time.time()
                    s_ill.pop("note", None)
                    for err in ill_err:
                        note(f"illustration skipped: {err}")
                    for s in wanted:
                        p = d / "img" / f"{s['id']}.png"
                        if p.exists():
                            imgs[s["id"]] = "data:image/png;base64," + base64.b64encode(
                                p.read_bytes()).decode()
                        else:
                            s.pop("illustration", None)
                    if wanted and not imgs:
                        s_ill["note"] = "插图生成失败，已跳过（见日志）"
                    elif len(imgs) < len(wanted):
                        s_ill["note"] = f"{len(imgs)}/{len(wanted)} 张成功"
                    _save(job)
                bg = ""
                if (d / "background.png").exists():
                    bg = "data:image/png;base64," + base64.b64encode(
                        (d / "background.png").read_bytes()).decode()
                ctx = (d / "scene_context.txt").read_text() \
                    if (d / "scene_context.txt").exists() else ""
                media.update(imgs=imgs, bg=bg, ctx=ctx)
                return imgs, bg, ctx

        def gather_clips():
            """Wait for the clip thread (once) and cut each clip to its scene's real frame
            count (needs durations.json): {id: frame count}."""
            with clip_lock:
                if "clips" in media:
                    return media["clips"]
                clips = {}
                if clip_thread:
                    clip_thread.join()
                    for err in clip_err:
                        note(f"clip skipped: {err}")
                    for s in clip_wanted:
                        raw = d / f"clip_{s['id']}_raw.mp4"
                        n = s.get("frames") or 150
                        try:
                            if not raw.exists():
                                raise RuntimeError("no clip")
                            clips[s["id"]] = _prep_clip(raw, d / f"clip_{s['id']}.mp4",
                                                        d / f"clip_{s['id']}", w, h, n, log)
                        except Exception as e:  # noqa: BLE001 - drop this scene's clip only
                            if raw.exists():
                                note(f"clip prep failed for {s['id']}: {e}")
                            s.pop("clip", None)
                    s_clip["status"], s_clip["ended"] = "done", time.time()
                    s_clip.pop("note", None)
                    if not clips:
                        s_clip["note"] = "视频镜头生成失败，已跳过（见日志）"
                    elif len(clips) < len(clip_wanted):
                        s_clip["note"] = f"{len(clips)}/{len(clip_wanted)} 段成功"
                    _save(job)
                media["clips"] = clips
                return clips

        def gather_media():
            """(images, clips, background data URL, context) once illustrations and clips are
            in."""
            imgs, bg, ctx = gather_images()
            return imgs, gather_clips(), bg, ctx

        def make_ctx(frames_, beats_, imgs, clips, bg, ctx_text):
            from .canvas import workers
            return workers.WorkContext(
                d=d, scenes=job["scenes"], frames=list(frames_), width=w, height=h,
                beats=beats_, facts=facts, bg_data_url=bg, images=imgs, clips=clips,
                context=ctx_text)

        def background(key, fn, errs):
            """Run one step in a thread (status, started/ended as step() does); an exception
            marks the step failed and is kept in errs for the joiner to raise."""
            s = _step_of(job, key)
            s["status"], s["started"] = "running", time.time()
            _save(job)

            def run():
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 - raised again by the joiner
                    s["status"] = "failed"
                    errs.append(e)
                    with log.open("a") as f:
                        f.write(f"{key} failed:\n" + traceback.format_exc())
                    _save(job)
                    return
                s["status"], s["ended"] = "done", time.time()
                _save(job)
            t = threading.Thread(target=run, daemon=True)
            t.start()
            return t

        # Fine mode: the design sample starts now, with estimated frames, next to narration
        # (contract §3/§5); the real frames and beats are put into ctx when it is joined.
        design_thread, design_err = None, []
        if fine:
            def do_design_early():
                from .canvas import design
                est = [int(x) for x in design.estimate_frames(job["scenes"])]
                est_beats = design.estimate_beats(job["scenes"], est)
                cv["frames_estimate"] = est
                imgs, bg, ctx_text = gather_images()
                cv["ctx"] = make_ctx(est, est_beats, imgs, {}, bg, ctx_text)
                _canvas_design(job, cv, note, [])
            design_thread = background("design", do_design_early, design_err)

        # Keyword frames come from Polly word speech marks (canvas/timing.py), fetched in
        # parallel with the narration, so beats.json does not wait for Whisper.
        marks_out: dict = {}
        marks_thread = None
        if canvas:
            def do_marks():
                try:
                    from .canvas import timing
                    marks_out["marks"] = timing.scene_marks(job["scenes"], job["voice"])
                except Exception as e:  # noqa: BLE001 - falls back to Whisper for the beats
                    marks_out["error"] = e
                    note("speech marks failed, beats wait for Whisper:\n" + traceback.format_exc())
            marks_thread = threading.Thread(target=do_marks, daemon=True)
            marks_thread.start()

        def do_narrate():
            _sh([PY, SCRIPTS / "narrate.py", "scenes.json", ".", "--tts", "polly",
                 "--voice", job["voice"]], d, log)
            if not marks_thread:
                return
            marks_thread.join()
            if "marks" not in marks_out:
                return
            from .canvas import storyboard as sb, timing
            fr = json.loads((d / "durations.json").read_text())
            words = timing.words_from_marks(job["scenes"], marks_out["marks"], fr)
            (d / "words_marks.json").write_text(json.dumps(words, ensure_ascii=False))
            beats = sb.compute_beats(job["scenes"], fr, words)
            (d / "beats.json").write_text(json.dumps(beats, ensure_ascii=False, indent=1))
            cv["beats"] = beats
            want = sum(len(s.get("beats") or []) for s in job["scenes"])
            _step_of(job, "narrate")["note"] = f"Polly 词时间：关键词对齐 {len(beats)}/{want}"
        step("narrate", do_narrate)
        frames = json.loads((d / "durations.json").read_text())
        for s, n in zip(job["scenes"], frames):
            s["frames"] = n
        _save(job)
        if fine and cv.get("frames_estimate"):
            est = cv["frames_estimate"]
            note(f"estimate_frames: estimated {est} ({sum(est)}), real {frames} ({sum(frames)}), "
                 f"error {sum(est) - sum(frames):+d} frames")

        def do_scene_code():
            imgs, clips, bg, ctx = gather_media()
            if job.get("renderer") == "remotion":
                from . import remotion
                remotion.write_project(
                    job, d, frames, w, h,
                    images={k: d / "img" / f"{k}.png" for k in imgs},
                    clips={k: d / f"clip_{k}.mp4" for k in clips},
                    background=(d / "background.png") if (d / "background.png").exists() else None,
                    context=ctx, log=note)
                _save(job)
                return
            (d / "index.html").write_text(llm.scene_html(job["scenes"], frames, w, h, log=note,
                                                         context=ctx, bg_data_url=bg,
                                                         images=imgs, clips=clips))
        captions_thread, captions_err = None, []
        if canvas:
            def do_captions():
                _sh([PY, SCRIPTS / "captions.py", "scenes.json", ".", "--size", f"{w}x{h}"], d, log)
                words = json.loads((d / "words.json").read_text())
                msg = f"{len(words)} 个字"
                if "beats" not in cv:  # no speech marks: the beats come from Whisper
                    from .canvas import storyboard as sb
                    beats = sb.compute_beats(job["scenes"], frames, words)
                    (d / "beats.json").write_text(json.dumps(beats, ensure_ascii=False, indent=1))
                    cv["beats"] = beats
                    want = sum(len(s.get("beats") or []) for s in job["scenes"])
                    msg += f"，关键词对齐 {len(beats)}/{want}"
                _step_of(job, "captions")["note"] = msg
            if "beats" not in cv:
                step("captions", do_captions)  # on the critical path only without speech marks
            elif job["captions"]:
                # Whisper captions next to scene code / review / capture; joined before compose
                captions_thread = background("captions", do_captions, captions_err)
            else:
                skip("captions")
                _step_of(job, "captions")["note"] = "不加字幕；关键词时间来自 Polly"

        if fine:
            design_thread.join()
            if design_err:
                raise design_err[0]
            imgs, clips, bg, ctx_text = gather_media()
            ctx = cv["ctx"]
            ctx.frames, ctx.beats = list(frames), cv["beats"]
            ctx.images, ctx.clips, ctx.bg_data_url = imgs, clips, bg
            if job.get("sample_review"):
                _sample_review_gate(job, d, cv, note)
            step("scene_agents", lambda: _canvas_scene_agents(job, cv, note))
            step("review", lambda: _canvas_review(job, cv, note))
        elif fast:
            def do_fast_code():
                imgs, clips, bg, ctx_text = gather_media()
                cv["ctx"] = make_ctx(frames, cv["beats"], imgs, clips, bg, ctx_text)
                _fast_scene_code(job, cv, note)
            step("scene_code", do_fast_code)
            step("review", lambda: _fast_review(job, cv, note))
        elif previs:
            skip("scene_code")
        else:
            step("scene_code", do_scene_code)

        # previs3d renders through Remotion too: sfx, captions and voice go into the project
        remotion_job = job.get("renderer") in ("remotion", "previs3d")
        # Remotion jobs place SFX as editable audio clips inside the project (part B), so the
        # voice track (narration + ducked music) is mixed without them.
        if any(s.get("sfx") for s in job["scenes"]) and not remotion_job:
            # Real music (YuE2 or a library track): sfx.py drops its pitched sine effects,
            # which otherwise sound like the synth bed playing on top of the music.
            real_music = job["music"] not in ("synth", "none")
            step("sfx", lambda: _sh([PY, SCRIPTS / "sfx.py", "scenes.json", ".",
                                     *(["--with-music"] if real_music else [])], d, log))
        else:
            skip("sfx")
        def do_mix():
            if music_thread:
                music_thread.join()
            if job["music"] == "ai" and job.get("music_file"):
                arg = ["--music", d / job["music_file"], "--music-volume", str(AI_MUSIC_VOLUME)]
            elif job["music"] == "ai":
                arg = _music_arg(job.get("music_fallback") or "synth")
            else:
                arg = _music_arg(job["music"])
            _sh([PY, SCRIPTS / "mix_bgm.py", ".", *arg], d, log)
            lines = [x for x in log.read_text().splitlines() if x.startswith("mix ")]
            if lines:
                next(x for x in job["steps"] if x["key"] == "mix")["note"] = lines[-1][4:]
            fit = [x for x in log.read_text().splitlines() if x.startswith("fit ")]
            # mix_bgm.py fitted the track to the scene cuts (music_fit.py), or looped it
            job["music_fit"] = fit[-1][4:] if fit and fit[-1].startswith("fit seam ") else ""
        step("mix", do_mix)
        if canvas:
            pass  # captions run right after narration (in the background with speech marks)
        elif job["captions"] or previs:  # previs3d needs words.json for the word anchors
            step("captions", lambda: _sh([PY, SCRIPTS / "captions.py", "scenes.json", ".",
                                          "--size", f"{w}x{h}"], d, log))
        else:
            skip("captions")
        if previs:
            from .previs import job as pjob
            previs_thread.join()
            if previs_err:
                raise previs_err[0]

            def do_shots():
                r = pjob.shots_step(job, d, note)
                fixed = [k for k, v in r.items() if v["rounds"] or v["fallback"]]
                warns = sum(v["warnings"] for v in r.values())
                next(x for x in job["steps"] if x["key"] == "shots")["note"] = (
                    f"{len(r)} 个镜头无 error，{warns} 个 warn"
                    + (f"；重写/兜底：{', '.join(fixed)}" if fixed else ""))
            step("shots", do_shots)
            step("project", lambda: pjob.project_step(job, d, note))
            s_sr = next(x for x in job["steps"] if x["key"] == "shot_render")

            def on_shot(sid, r):
                s_sr["note"] = f"{sid} {r['seconds']} 秒"
                _save(job)
            step("shot_render", lambda: pjob.render_shots_step(job, d, on_shot))
            s_sr["note"] = f"{len(job['scenes'])} 个镜头"
            step("capture", lambda: pjob.render_main_step(job, d))
        elif remotion_job:
            def do_render():
                from . import remotion
                from .remotion import render as rr
                proj = d / "remotion"
                def note(msg):
                    with log.open("a") as f:
                        f.write(msg + "\n")
                remotion.prepare_media(job, d, proj, note)
                rr.render(proj, d / "final.mp4", log)
            step("capture", do_render)
        else:
            def do_capture():
                errors_out = None
                if canvas:
                    _canvas_index(cv)
                    (d / "capture_errors.json").unlink(missing_ok=True)
                    errors_out = "capture_errors.json"
                # parallel chunks, one headless Chromium each, concatenated losslessly
                n = capture_parallel(d, "index.html", "silent.mp4", sum(frames), w, h, log,
                                     errors_out=errors_out)
                if canvas:
                    _canvas_capture_note(job, d)
                if n > 1:
                    s_cap = _step_of(job, "capture")
                    s_cap["note"] = f"{n} 路并行" + (f"；{s_cap['note']}" if s_cap.get("note") else "")
            step("capture", do_capture)
        if captions_thread:
            captions_thread.join()  # compose burns in captions.ass
            if captions_err:
                raise captions_err[0]

        def do_compose():
            # Remotion jobs: final.mp4 already carries voice, sfx and captions (do_render).
            if not remotion_job:
                args = [FFMPEG, "-y", "-v", "error", "-i", "silent.mp4", "-i", "narration_bgm.wav"]
                if job["captions"]:
                    args += ["-vf", "ass=captions.ass", "-c:v", "libx264", "-crf", "18",
                             "-pix_fmt", "yuv420p"]
                else:
                    args += ["-c:v", "copy"]
                args += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-shortest",
                         "-movflags", "+faststart", "final.mp4"]
                _sh(args, d, log)
            poster_at = f"{max(1.0, frames[0] / 30 * 0.6):.2f}"
            _sh([FFMPEG, "-y", "-v", "error", "-ss", poster_at, "-i", "final.mp4",
                 "-frames:v", "1", "-vf", "scale=640:-2", "poster.jpg"], d, log)
            out = subprocess.check_output([FFPROBE, "-v", "error", "-show_entries",
                                           "format=duration", "-of", "csv=p=0",
                                           str(d / "final.mp4")]).decode().strip()
            job["duration"] = round(float(out), 2)
            job["video"] = "final.mp4"
        step("compose", do_compose)
        if html and job.get("mode"):  # both modes (also fast without the extras)
            _canvas_evaluate(job, d, cv, note)
        job["status"] = "done"
    except Exception as e:  # noqa: BLE001 - surface any step failure to the UI
        for s in job["steps"]:
            if s["status"] in ("running", "waiting"):
                s["status"] = "failed"
        job["status"], job["error"] = "failed", f"{e}"
        with log.open("a") as f:
            f.write(traceback.format_exc())
    job["updated"] = time.time()
    _save(job)


def delete_job(job_id: str) -> bool:
    d = job_dir(job_id)
    if not (d / "job.json").exists():
        return False
    shutil.rmtree(d)
    return True
