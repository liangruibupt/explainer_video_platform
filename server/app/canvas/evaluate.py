"""Automatic evaluation of a finished Canvas job (docs/CANVAS_AGENTS_CONTRACT.md §8.2).

evaluate(job, d, ctx) runs every check on the job dir's files and writes eval/report.json and
eval/report.md (a Chinese table). Each check is {name, level, ok, value, threshold, detail}:
level is hard | soft | info; ok is True / False, or None when an input is missing (skipped).
passed = no hard check failed (a skipped hard check does not fail the job, it is listed).

Measurements (all with FFMPEG / FFPROBE from pipeline.py, numpy on the decoded data):
- audio: FFMPEG decodes to s16le mono PCM; levels are RMS over 50 ms windows in dBFS.
  narration_level gates the windows on narration.wav (voice only, > -45 dBFS) and measures
  narration_bgm.wav over those windows; without narration.wav it gates the mix itself
  (loudest 95th percentile − 18 dB, at least -45 dBFS).
  music_bed measures the music-only gaps between sentences: windows where narration.wav is
  silent (≤ -45 dBFS), outside the first 1.5 s (library-track fade-in) and the last 3 s
  (fade-out), measured on narration_bgm.wav. Without narration.wav (or no such gap) it
  falls back to the first LEAD ms (450, narrate.py) of the mix.
- video: silent.mp4 sampled at 6 fps, 320 px wide, grey (rawvideo gray).
  static_frames: a run is consecutive samples whose mean abs diff is < 0.5. Runs are cut at
  scene boundaries (a scene change is motion anyway) and are NOT trimmed at the first/last
  0.5 s of a scene: fade-in/out frames move, so trimming would only hide a long hold at the
  end of a scene, which is exactly what the check is for.
  beat_motion: per beat, frames (beat−6) and (beat+10) of that scene (clamped inside the
  scene), compared on the region above the caption zone (bottom style.safe.caption_bottom,
  default 16 %, excluded).
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:  # part D defines WorkContext in canvas/workers.py
    from .workers import WorkContext

FPS = 30
LEAD_MS = 450          # narrate.py LEAD: music-only time before the first scene's voice
FADE_IN_S = 1.5        # mix_bgm.py: library tracks fade in over 1.5 s (synth 0.3 s)
FADE_OUT_S = 3.0       # mix_bgm.py: library tracks fade out over the last 3 s
SR = 24000
WIN = 0.05             # 50 ms RMS windows
GATE_DB = -45.0
SAMPLE_FPS = 6
SAMPLE_W = 320
CAPTION_BOTTOM = 0.16

TH = {
    "av_duration": 0.1, "narration_level": (-30.0, -14.0), "music_bed": (-45.0, -20.0),
    "static_frames": 3.0, "static_diff": 0.5, "beat_motion": 0.7, "beat_diff": 1.0,
    "captions": 0.95,
}
LEVEL = {"av_duration": "hard", "total_frames": "hard", "no_fallback": "hard",
         "narration_level": "soft", "music_bed": "soft", "static_frames": "soft",
         "beat_motion": "soft", "captions": "soft", "review_errors_left": "info"}
ZH = {"av_duration": "音画时长一致", "total_frames": "总帧数", "no_fallback": "无回退分镜",
      "narration_level": "旁白响度", "music_bed": "垫乐响度（句间）",
      "static_frames": "长时间静止画面", "beat_motion": "关键词处有动作",
      "captions": "字幕覆盖率", "review_errors_left": "统一检查剩余错误"}
PUNCT = re.compile(r"[\s\W_]+", re.U)


def _tools():
    from .. import pipeline
    return pipeline.FFMPEG, pipeline.FFPROBE


def _check(name, ok, value=None, threshold=None, detail=""):
    return {"name": name, "level": LEVEL[name], "ok": ok, "value": value,
            "threshold": threshold, "detail": detail}


def _skip(name, why, threshold=None):
    return _check(name, None, None, threshold, why)


def _json(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


# ---------- media helpers

def probe_duration(path: Path, stream: str = "") -> float:
    """Seconds of a file (format duration), or of its first v/a stream when stream='v'|'a'."""
    _, fp = _tools()
    if stream:
        args = [fp, "-v", "error", "-select_streams", f"{stream}:0", "-show_entries",
                "stream=duration", "-of", "csv=p=0", str(path)]
        out = subprocess.check_output(args).decode().strip().splitlines()
        if out and out[0] not in ("", "N/A"):
            return float(out[0])
    out = subprocess.check_output([fp, "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", str(path)]).decode().strip()
    return float(out)


def count_frames(path: Path) -> int:
    """Decoded video frame count (ffprobe -count_frames), nb_frames as a fallback."""
    _, fp = _tools()
    out = subprocess.check_output([fp, "-v", "error", "-count_frames", "-select_streams", "v:0",
                                   "-show_entries", "stream=nb_read_frames,nb_frames",
                                   "-of", "json", str(path)]).decode()
    st = (json.loads(out).get("streams") or [{}])[0]
    for k in ("nb_read_frames", "nb_frames"):
        v = st.get(k)
        if v not in (None, "", "N/A"):
            return int(v)
    raise ValueError("ffprobe returned no frame count")


def video_size(path: Path) -> tuple[int, int]:
    _, fp = _tools()
    out = subprocess.check_output([fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=width,height", "-of", "csv=p=0", str(path)]).decode()
    w, h = out.strip().splitlines()[0].split(",")[:2]
    return int(w), int(h)


def pcm(path: Path, sr: int = SR) -> np.ndarray:
    """Mono float samples in -1..1 (FFMPEG decodes to s16le)."""
    ff, _ = _tools()
    raw = subprocess.run([ff, "-v", "error", "-i", str(path), "-f", "s16le", "-acodec",
                          "pcm_s16le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0


def window_db(x: np.ndarray, sr: int = SR, win: float = WIN) -> np.ndarray:
    """RMS dBFS of each full 50 ms window."""
    n = int(sr * win)
    k = len(x) // n
    if k == 0:
        return np.array([])
    e = (x[: k * n].reshape(k, n) ** 2).mean(axis=1)
    return 10 * np.log10(e + 1e-12)


def rms_db(x: np.ndarray) -> float:
    return float(10 * math.log10(float((x ** 2).mean()) + 1e-12)) if len(x) else -120.0


def _db_of_windows(x: np.ndarray, mask: np.ndarray, sr: int = SR, win: float = WIN) -> float:
    n = int(sr * win)
    k = min(len(mask), len(x) // n)
    e = (x[: k * n].reshape(k, n) ** 2).mean(axis=1)[mask[:k]]
    return float(10 * np.log10(e.mean() + 1e-12)) if len(e) else -120.0


def grey_frames(path: Path, width: int = SAMPLE_W, fps: float | None = SAMPLE_FPS,
                select: list[int] | None = None) -> np.ndarray:
    """(k, h, width) uint8 grey frames: sampled at fps, or exactly the frame numbers in
    `select` (sorted, unique) when given."""
    ff, _ = _tools()
    W, H = video_size(path)
    h = max(2, int(round(width * H / W / 2)) * 2)
    if select is not None:
        expr = "+".join(f"eq(n\\,{int(i)})" for i in select)
        vf = f"select='{expr}',scale={width}:{h},format=gray"
        extra = ["-fps_mode", "passthrough"]
    else:
        vf = f"fps={fps},scale={width}:{h},format=gray"
        extra = []
    raw = subprocess.run([ff, "-v", "error", "-i", str(path), "-vf", vf, *extra, "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, width)


# ---------- checks

def check_av_duration(d: Path) -> dict:
    v, a = d / "silent.mp4", d / "narration_bgm.wav"
    if not a.exists():
        a = d / "narration.wav"
    if not v.exists() or not a.exists():
        return _skip("av_duration", "缺少 silent.mp4 或旁白音频", TH["av_duration"])
    vd, ad = probe_duration(v, "v"), probe_duration(a)
    diff = abs(vd - ad)
    return _check("av_duration", diff <= TH["av_duration"], round(diff, 3), TH["av_duration"],
                  f"画面 {vd:.2f}s，音频（{a.name}）{ad:.2f}s")


def check_total_frames(d: Path, frames: list[int] | None) -> dict:
    v = d / "silent.mp4"
    if not v.exists() or not frames:
        return _skip("total_frames", "缺少 silent.mp4 或 durations.json")
    n, want = count_frames(v), int(sum(frames))
    return _check("total_frames", n == want, n, want, f"silent.mp4 {n} 帧，durations.json 合计 {want} 帧")


def check_no_fallback(job: dict, d: Path, scenes: list[dict]) -> dict:
    """A scene is a fallback when it has no scenes_code/<id>.js, a worker marked it fallback
    (agents/g*.json), or capture recorded a draw() error for it (job['capture_errors'] or
    capture_errors.json: [{scene, ...}])."""
    if not scenes:
        return _skip("no_fallback", "缺少分镜列表")
    if not (d / "scenes_code").is_dir():  # the plain old flow writes one index.html only
        return _skip("no_fallback", "没有 scenes_code/（旧流程不分段保存代码）")
    bad: dict = {}
    for s in scenes:
        if not (d / "scenes_code" / f"{s['id']}.js").is_file():
            bad[s["id"]] = "没有代码"
    for g in sorted((d / "agents").glob("g*.json")) if (d / "agents").is_dir() else []:
        for sid, st in ((_json(g, {}) or {}).get("scenes") or {}).items():
            if isinstance(st, dict) and st.get("fallback"):
                bad.setdefault(sid, "sub-agent 未交付")
    cap = list(job.get("capture_errors") or []) + list(_json(d / "capture_errors.json", []) or [])
    for e in cap:
        if isinstance(e, dict) and e.get("scene"):
            bad.setdefault(e["scene"], "渲染时 draw() 报错")
    ids = {s["id"] for s in scenes}
    bad = {k: v for k, v in bad.items() if k in ids}
    detail = "；".join(f"{k}：{v}" for k, v in bad.items()) or "全部分镜都用了自己的代码"
    return _check("no_fallback", not bad, len(bad), 0, detail)


def check_narration_level(d: Path) -> dict:
    mix = d / "narration_bgm.wav"
    lo, hi = TH["narration_level"]
    if not mix.exists():
        return _skip("narration_level", "缺少 narration_bgm.wav", [lo, hi])
    x = pcm(mix)
    voice = d / "narration.wav"
    if voice.exists():
        mask = window_db(pcm(voice)) > GATE_DB
        how = "按 narration.wav 有声窗口"
    else:
        w = window_db(x)
        gate = max(GATE_DB, float(np.percentile(w, 95)) - 18) if len(w) else GATE_DB
        mask = w > gate
        how = f"混音自身门限 {gate:.1f} dB"
    if not mask.any():
        return _check("narration_level", False, None, [lo, hi], "没有检测到有声片段")
    v = round(_db_of_windows(x, mask), 1)
    return _check("narration_level", lo <= v <= hi, v, [lo, hi],
                  f"有声 RMS {v} dBFS（{how}，{int(mask.sum())} 个 50ms 窗口）")


def check_music_bed(job: dict, d: Path) -> dict:
    lo, hi = TH["music_bed"]
    if (job.get("music") or "synth") == "none":
        return _skip("music_bed", "无音乐", [lo, hi])
    mix = d / "narration_bgm.wav"
    if not mix.exists():
        return _skip("music_bed", "缺少 narration_bgm.wav", [lo, hi])
    x = pcm(mix)
    lead = round(rms_db(x[: int(SR * LEAD_MS / 1000)]), 1)
    voice = d / "narration.wav"
    if voice.exists():
        # Music-only gaps between sentences (narration.wav silent), outside mix_bgm.py's
        # fade-in (library tracks: 1.5 s) and fade-out (3 s): the lead-in alone reads too
        # low while a library track is still fading in.
        quiet = window_db(pcm(voice)) <= GATE_DB
        quiet = quiet[: len(window_db(x))]
        quiet[: int(FADE_IN_S / WIN)] = False
        quiet[max(0, len(quiet) - int(FADE_OUT_S / WIN)):] = False
        if quiet.any():
            v = round(_db_of_windows(x, quiet), 1)
            detail = (f"句间纯音乐 RMS {v} dBFS（{int(quiet.sum())} 个 50ms 窗口）；"
                      f"开头 {LEAD_MS}ms {lead} dBFS")
            return _check("music_bed", lo <= v <= hi, v, [lo, hi], detail)
    return _check("music_bed", lo <= lead <= hi, lead, [lo, hi],
                  f"开头 {LEAD_MS}ms 纯音乐 RMS {lead} dBFS（没有可用的句间空隙）")


def _scene_of(frame: int, starts: list[int], frames: list[int]) -> int:
    for i in range(len(frames) - 1, -1, -1):
        if frame >= starts[i]:
            return i
    return 0


def check_static_frames(d: Path, scenes: list[dict], frames: list[int] | None) -> dict:
    v = d / "silent.mp4"
    if not v.exists():
        return _skip("static_frames", "缺少 silent.mp4", TH["static_frames"])
    g = grey_frames(v).astype(np.int16)
    if len(g) < 2:
        return _skip("static_frames", "视频太短", TH["static_frames"])
    diff = np.abs(np.diff(g, axis=0)).mean(axis=(1, 2))
    frames = frames or [len(g) * FPS // SAMPLE_FPS]
    starts = [sum(frames[:i]) for i in range(len(frames))]
    scene_idx = [_scene_of(int(round(k * FPS / SAMPLE_FPS)), starts, frames) for k in range(len(g))]
    best, best_at, run, run_at = 0, 0, 0, 0
    for k, dv in enumerate(diff, start=1):  # diff k-1 compares samples k-1 and k
        same_scene = scene_idx[k] == scene_idx[k - 1]
        if dv < TH["static_diff"] and same_scene:
            if run == 0:
                run_at = k - 1
            run += 1
            if run > best:
                best, best_at = run, run_at
        else:
            run = 0
    secs = round(best / SAMPLE_FPS, 2)
    detail = "没有长时间静止"
    if best:
        i = scene_idx[best_at]
        sid = scenes[i]["id"] if i < len(scenes) else str(i)
        detail = f"最长静止 {secs}s，在分镜 {sid}（第 {best_at / SAMPLE_FPS:.1f}s 起）"
    return _check("static_frames", secs <= TH["static_frames"], secs, TH["static_frames"], detail)


def check_beat_motion(d: Path, scenes: list[dict], frames: list[int] | None,
                      beats: list[dict], caption_bottom: float) -> dict:
    v = d / "silent.mp4"
    if not v.exists() or not frames or not scenes:
        return _skip("beat_motion", "缺少 silent.mp4 / durations.json / 分镜", TH["beat_motion"])
    index = {s["id"]: i for i, s in enumerate(scenes)}
    starts = [sum(frames[:i]) for i in range(len(frames))]
    pairs = []
    for b in beats or []:
        i = index.get(b.get("scene"))
        if i is None or i >= len(frames):
            continue
        n = frames[i]
        a = starts[i] + min(max(int(b["frame"]) - 6, 0), n - 1)
        c = starts[i] + min(max(int(b["frame"]) + 10, 0), n - 1)
        if a != c:
            pairs.append((b, a, c))
    if not pairs:
        return _skip("beat_motion", "没有可检查的关键词 beats", TH["beat_motion"])
    want = sorted({x for _, a, c in pairs for x in (a, c)})
    g = grey_frames(v, select=want).astype(np.int16)
    if len(g) != len(want):
        return _check("beat_motion", None, None, TH["beat_motion"],
                      f"取帧数量不符（要 {len(want)}，得 {len(g)}）")
    pos = {f: k for k, f in enumerate(want)}
    top = max(1, int(g.shape[1] * (1 - caption_bottom)))
    fails, ok = [], 0
    for b, a, c in pairs:
        dv = float(np.abs(g[pos[c], :top] - g[pos[a], :top]).mean())
        if dv > TH["beat_diff"]:
            ok += 1
        else:
            fails.append(f"{b['scene']}「{b.get('word', '')}」{dv:.2f}")
    share = round(ok / len(pairs), 3)
    detail = f"{ok}/{len(pairs)} 个关键词处画面有变化"
    if fails:
        detail += "；无变化：" + "，".join(fails[:8])
    return _check("beat_motion", share >= TH["beat_motion"], share, TH["beat_motion"], detail)


def check_captions(job: dict, d: Path, scenes: list[dict]) -> dict:
    if not job.get("captions"):
        return _skip("captions", "未开字幕", TH["captions"])
    words = _json(d / "words.json")
    if words is None or not scenes:
        return _skip("captions", "缺少 words.json 或分镜", TH["captions"])
    want = sum(len(PUNCT.sub("", s.get("narration") or "")) for s in scenes)
    if not want:
        return _skip("captions", "旁白为空", TH["captions"])
    got = sum(len(PUNCT.sub("", w.get("text") or "")) for w in words)
    share = round(min(got, want) / want, 3)
    return _check("captions", share >= TH["captions"], share, TH["captions"],
                  f"字幕 {got} 字 / 旁白 {want} 字")


def check_review_left(d: Path) -> dict:
    """review/final.json (pipeline: issues of the kept version of every scene, errors_before /
    errors_left) when present, else review/global.json."""
    final = _json(d / "review" / "final.json")
    rv = final if isinstance(final, dict) else _json(d / "review" / "global.json")
    if rv is None:
        return _skip("review_errors_left", "没有 review/final.json 或 global.json")
    errs = [i for i in rv.get("issues") or [] if i.get("severity") == "error"]
    left = int(rv["errors_left"]) if isinstance(final, dict) and "errors_left" in rv else len(errs)
    detail = "；".join(f"{i.get('scene')}：{i.get('kind')}" for i in errs[:8]) or "无"
    if isinstance(final, dict) and "errors_before" in rv:
        detail = f"检查发现 {rv['errors_before']} 个 error，剩 {left} 个；" + detail
    return _check("review_errors_left", not left, left, 0, detail)


# ---------- entry point

def evaluate(job: dict, d: Path, ctx: "WorkContext | None" = None) -> dict:
    """Run all checks on job dir d; writes eval/report.json and eval/report.md and returns
    {passed, failed: [hard check names], soft_failed, skipped, checks}. Missing inputs make a
    check skipped (ok None); an exception inside one check is recorded on it, never raised."""
    d = Path(d)
    scenes = list(ctx.scenes) if ctx is not None else (_json(d / "scenes.json", []) or [])
    frames = list(ctx.frames) if ctx is not None else _json(d / "durations.json")
    beats = list(ctx.beats) if ctx is not None else (_json(d / "beats.json", []) or [])
    style = (ctx.style if ctx is not None else None) or _json(d / "design" / "style.json", {}) or {}
    cb = float(((style.get("safe") or {}).get("caption_bottom")) or CAPTION_BOTTOM)

    runs = [
        ("av_duration", lambda: check_av_duration(d)),
        ("total_frames", lambda: check_total_frames(d, frames)),
        ("no_fallback", lambda: check_no_fallback(job, d, scenes)),
        ("narration_level", lambda: check_narration_level(d)),
        ("music_bed", lambda: check_music_bed(job, d)),
        ("static_frames", lambda: check_static_frames(d, scenes, frames)),
        ("beat_motion", lambda: check_beat_motion(d, scenes, frames, beats, cb)),
        ("captions", lambda: check_captions(job, d, scenes)),
        ("review_errors_left", lambda: check_review_left(d)),
    ]
    checks = []
    for name, fn in runs:
        try:
            checks.append(fn())
        except Exception as e:  # noqa: BLE001 - one broken measurement must not stop the report
            checks.append(_check(name, None, None, None, f"检查出错：{e}"[:300]))
    failed = [c["name"] for c in checks if c["level"] == "hard" and c["ok"] is False]
    report = {
        "passed": not failed, "failed": failed,
        "soft_failed": [c["name"] for c in checks if c["level"] == "soft" and c["ok"] is False],
        "skipped": [c["name"] for c in checks if c["ok"] is None],
        "checks": checks,
    }
    out = d / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / "report.md").write_text(report_md(report))
    return report


def _fmt(v):
    if v is None:
        return "—"
    if isinstance(v, (list, tuple)):
        return " ~ ".join(_fmt(x) for x in v)
    return str(v)


def report_md(report: dict) -> str:
    lvl = {"hard": "必须", "soft": "建议", "info": "参考"}
    mark = {True: "✅ 通过", False: "❌ 未通过", None: "⏭ 跳过"}
    lines = ["# 评估报告", "",
             f"结论：{'通过' if report['passed'] else '未通过'}"
             + (f"（必须项未通过：{'、'.join(ZH[n] for n in report['failed'])}）" if report["failed"] else ""),
             ""]
    if report.get("soft_failed"):
        lines += [f"建议项未通过：{'、'.join(ZH[n] for n in report['soft_failed'])}", ""]
    lines += ["| 检查项 | 级别 | 结果 | 实测 | 阈值 | 说明 |", "|---|---|---|---|---|---|"]
    for c in report["checks"]:
        det = str(c.get("detail") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {ZH.get(c['name'], c['name'])}（{c['name']}） | {lvl[c['level']]} | "
                     f"{mark[c['ok']]} | {_fmt(c['value'])} | {_fmt(c['threshold'])} | {det} |")
    return "\n".join(lines) + "\n"
