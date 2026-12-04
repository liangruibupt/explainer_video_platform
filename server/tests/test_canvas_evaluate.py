"""Automatic evaluation (docs/CANVAS_AGENTS_CONTRACT.md §8.2) on a tiny real job dir:
silent.mp4 and the wavs are rendered with ffmpeg lavfi, the checks run on real decoded data."""
import json
import subprocess

import pytest

from app import pipeline
from app.canvas import evaluate as ev

FF = pipeline.FFMPEG
SCENES = [{"id": "a", "title": "A", "narration": "第一段讲原理。"},
          {"id": "b", "title": "B", "narration": "第二段讲例子！"}]


def _ff(*args):
    subprocess.run([FF, "-y", "-v", "error", *args], check=True)


def _video(path, static_b: bool, b_secs: float = 4.0):
    """Scene a: 2 s of moving testsrc2; scene b: b_secs of a still colour, or more testsrc2."""
    b = (f"color=c=0x336699:s=320x180:r=30:d={b_secs}" if static_b
         else f"testsrc2=s=320x180:r=30:d={b_secs}")
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2", "-f", "lavfi", "-i", b,
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path))


def _audio(d, secs=6.0, voice_amp=0.14, music_amp=0.025):
    """narration.wav: 0.5 s sine bursts every second starting at 0.5 s (the first 450 ms is
    silent like narrate.py's LEAD); narration_bgm.wav: the same + a steady 220 Hz bed."""
    v = f"{voice_amp}*sin(2*PI*440*t)*gt(mod(t\\,1)\\,0.5)"
    _ff("-f", "lavfi", "-i", f"aevalsrc={v}:s=24000:d={secs}", "-ac", "1", str(d / "narration.wav"))
    _ff("-f", "lavfi", "-i", f"aevalsrc={v}+{music_amp}*sin(2*PI*220*t):s=24000:d={secs}",
        "-ac", "2", str(d / "narration_bgm.wav"))


def _job_dir(d, *, static_b, durations, audio_secs=6.0, beats=None, words=True, **amp):
    _video(d / "silent.mp4", static_b)
    _audio(d, audio_secs, **amp)
    (d / "scenes.json").write_text(json.dumps(SCENES, ensure_ascii=False))
    (d / "durations.json").write_text(json.dumps(durations))
    (d / "beats.json").write_text(json.dumps(beats or [], ensure_ascii=False))
    if words:
        w = [{"scene": s["id"], "text": c, "start": 0, "end": 0}
             for s in SCENES for c in s["narration"]]
        (d / "words.json").write_text(json.dumps(w, ensure_ascii=False))
    (d / "scenes_code").mkdir()
    for s in SCENES:
        (d / "scenes_code" / f"{s['id']}.js").write_text("function draw(ctx, f, n, W, H, T){}")
    return d


def _by_name(rep):
    return {c["name"]: c for c in rep["checks"]}


def test_good_job_passes(tmp_path):
    beats = [{"scene": "a", "word": "原理", "cue": "", "frame": 30, "t": 1},
             {"scene": "b", "word": "例子", "cue": "", "frame": 50, "t": 3.6}]
    d = _job_dir(tmp_path, static_b=False, durations=[60, 120], beats=beats)
    rep = ev.evaluate({"captions": True, "music": "synth"}, d)
    c = _by_name(rep)
    assert rep["passed"] and rep["failed"] == []
    for n in ("av_duration", "total_frames", "no_fallback", "narration_level", "music_bed",
              "static_frames", "beat_motion", "captions"):
        assert c[n]["ok"] is True, c[n]
    assert c["total_frames"]["value"] == 180
    assert -24 < c["narration_level"]["value"] < -16       # 0.14 sine ≈ -20 dBFS
    assert -40 < c["music_bed"]["value"] < -30              # 0.025 sine ≈ -35 dBFS
    assert c["beat_motion"]["value"] == 1.0
    assert c["review_errors_left"]["ok"] is None            # no review/global.json
    assert (d / "eval" / "report.json").exists()
    md = (d / "eval" / "report.md").read_text()
    assert "评估报告" in md and "| 总帧数（total_frames） | 必须 | ✅ 通过 | 180 | 180 |" in md


def test_bad_job_flags_static_run_duration_and_frames(tmp_path):
    beats = [{"scene": "a", "word": "原理", "cue": "", "frame": 30, "t": 1},
             {"scene": "b", "word": "例子", "cue": "", "frame": 50, "t": 3.6}]
    d = _job_dir(tmp_path, static_b=True, durations=[60, 130], audio_secs=6.5, beats=beats)
    rep = ev.evaluate({"captions": True}, d)
    c = _by_name(rep)
    assert rep["passed"] is False
    assert set(rep["failed"]) == {"av_duration", "total_frames"}
    assert c["av_duration"]["value"] == pytest.approx(0.5, abs=0.05)
    assert c["total_frames"]["value"] == 180 and c["total_frames"]["threshold"] == 190
    st = c["static_frames"]
    assert st["ok"] is False and st["value"] > 3.0 and "分镜 b" in st["detail"]
    bm = c["beat_motion"]
    assert bm["ok"] is False and bm["value"] == 0.5 and "b「例子」" in bm["detail"]
    assert "static_frames" in rep["soft_failed"] and "beat_motion" in rep["soft_failed"]
    assert "❌ 未通过" in (d / "eval" / "report.md").read_text()


def test_static_run_is_cut_at_scene_boundary(tmp_path):
    # 2 s still scene + 2 s still scene of another colour: never one 4 s run.
    _ff("-f", "lavfi", "-i", "color=c=red:s=320x180:r=30:d=2", "-f", "lavfi",
        "-i", "color=c=blue:s=320x180:r=30:d=2", "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(tmp_path / "silent.mp4"))
    c = ev.check_static_frames(tmp_path, SCENES, [60, 60])
    assert c["ok"] is True and c["value"] <= 2.0


def test_levels_soft_fail_and_music_none_skipped(tmp_path):
    d = _job_dir(tmp_path, static_b=False, durations=[60, 120], voice_amp=0.9, music_amp=0.0005)
    c = _by_name(ev.evaluate({"music": "synth"}, d))
    assert c["narration_level"]["ok"] is False and c["narration_level"]["value"] > -14
    assert c["music_bed"]["ok"] is False and c["music_bed"]["value"] < -45
    c = _by_name(ev.evaluate({"music": "none"}, d))
    assert c["music_bed"]["ok"] is None and c["music_bed"]["detail"] == "无音乐"
    # without narration.wav the mix gates itself
    (d / "narration.wav").unlink()
    c = ev.check_narration_level(d)
    assert c["ok"] is False and "混音自身门限" in c["detail"]


def test_missing_inputs_skip_not_crash(tmp_path):
    rep = ev.evaluate({}, tmp_path)
    assert rep["passed"] is True and rep["failed"] == []
    assert all(c["ok"] is None for c in rep["checks"])
    assert set(rep["skipped"]) == set(ev.LEVEL)
    assert "⏭ 跳过" in (tmp_path / "eval" / "report.md").read_text()


def test_fallback_captions_and_review_left(tmp_path):
    (tmp_path / "scenes.json").write_text(json.dumps(SCENES, ensure_ascii=False))
    (tmp_path / "scenes_code").mkdir()
    (tmp_path / "scenes_code" / "a.js").write_text("x")
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "g1.json").write_text(json.dumps(
        {"scenes": {"a": {"status": "fallback", "fallback": True}}}))
    (tmp_path / "words.json").write_text(json.dumps(
        [{"scene": "a", "text": c} for c in "第一段讲原理"], ensure_ascii=False))
    (tmp_path / "review").mkdir()
    (tmp_path / "review" / "global.json").write_text(json.dumps({"issues": [
        {"scene": "a", "severity": "error", "kind": "overlap"},
        {"scene": "b", "severity": "warn", "kind": "clipped"}]}))
    rep = ev.evaluate({"captions": True}, tmp_path)
    c = _by_name(rep)
    assert c["no_fallback"]["ok"] is False and c["no_fallback"]["value"] == 2
    assert "a：sub-agent 未交付" in c["no_fallback"]["detail"]
    assert "b：没有代码" in c["no_fallback"]["detail"]
    assert rep["failed"] == ["no_fallback"]
    assert c["captions"]["ok"] is False and c["captions"]["value"] == 0.5
    assert c["review_errors_left"]["value"] == 1 and c["review_errors_left"]["level"] == "info"
    # capture-time draw errors also count
    (tmp_path / "scenes_code" / "b.js").write_text("x")
    (tmp_path / "agents" / "g1.json").unlink()
    c = ev.check_no_fallback({"capture_errors": [{"scene": "b", "error": "boom"}]}, tmp_path, SCENES)
    assert c["value"] == 1 and "b：渲染时 draw() 报错" in c["detail"]


def test_no_fallback_skipped_without_scenes_code(tmp_path):
    """The plain old flow (fast mode, EVP_FAST_EXTRAS=0) writes only index.html: no_fallback
    is skipped, not failed (blind eval 2026-12-04)."""
    c = ev.check_no_fallback({"capture_errors": [{"scene": "a", "error": "boom"}]}, tmp_path,
                             SCENES)
    assert c["ok"] is None and "scenes_code" in c["detail"]
    (tmp_path / "scenes_code").mkdir()
    assert ev.check_no_fallback({}, tmp_path, SCENES)["ok"] is False  # dir present, files missing


def test_uses_ctx_when_given(tmp_path):
    class Ctx:  # stand-in for workers.WorkContext (only the fields evaluate reads)
        scenes = SCENES
        frames = [60, 120]
        beats = []
        style = {"safe": {"caption_bottom": 0.2}}
    d = _job_dir(tmp_path, static_b=False, durations=[1, 1])  # file ignored: ctx wins
    c = _by_name(ev.evaluate({}, d, Ctx()))
    assert c["total_frames"]["ok"] is True


def test_music_bed_uses_sentence_gaps_not_faded_lead_in(tmp_path):
    """A library track fades in over 1.5 s (mix_bgm.py): the 450 ms lead-in reads far below
    -45 dBFS, but the gaps between sentences carry the real bed level."""
    d = _job_dir(tmp_path, static_b=False, durations=[60, 120], audio_secs=8.0)
    v = "0.14*sin(2*PI*440*t)*gt(mod(t\\,1)\\,0.5)"
    _ff("-f", "lavfi", "-i", f"aevalsrc={v}+0.025*sin(2*PI*220*t)*min(1\\,t/1.5):s=24000:d=8",
        "-ac", "2", str(d / "narration_bgm.wav"))
    c = ev.check_music_bed({"music": "guqin"}, d)
    assert c["ok"] is True and -40 < c["value"] < -30, c
    assert "句间纯音乐" in c["detail"]
    lead = float(c["detail"].split("开头 450ms ")[1].split(" dBFS")[0])
    assert lead < -45  # the old lead-in measure would have failed this mix


def test_review_left_reads_final_json(tmp_path):
    (tmp_path / "review").mkdir()
    (tmp_path / "review" / "global.json").write_text(json.dumps({"issues": [
        {"scene": "a", "severity": "error", "kind": "overlap"}]}))
    (tmp_path / "review" / "final.json").write_text(json.dumps({
        "issues": [{"scene": "b", "severity": "warn", "kind": "clipped"}],
        "errors_before": 3, "errors_left": 0, "fixed": 3}))
    c = ev.check_review_left(tmp_path)
    assert c["ok"] is True and c["value"] == 0 and "发现 3 个 error，剩 0 个" in c["detail"]
