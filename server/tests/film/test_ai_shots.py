import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.film import ai_shots as ai
from app.film import timeline


@pytest.fixture
def tl():
    return copy.deepcopy(timeline.load())


@pytest.fixture
def mp4(tmp_path):
    """A tiny real 2 s, 320x180 clip with no audio, standing in for a model result."""
    p = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=24:d=2",
                    "-pix_fmt", "yuv420p", str(p)], check=True)
    return p.read_bytes()


class Fakes:
    def __init__(self, clip):
        self.clip, self.images, self.videos = clip, [], []

    def image(self, prompt, ratio="16:9"):
        self.images.append(prompt)
        return [b"png:" + prompt.encode()]

    def video(self, prompt, first_frame=None, duration=5.0, model=None):
        self.videos.append((prompt, duration, model))
        return self.clip


def go(tl, home, fk, **kw):
    return ai.run_ai(tl, home=home, image_gen=fk.image, video_gen=fk.video, sleep=lambda s: None, **kw)


@pytest.fixture(autouse=True)
def manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MANIFEST", tmp_path / "manifest.json")


def test_both_models_in_timeline(tl):
    models = {s["model"] for s in ai.ai_shots(tl)}
    assert models == {"Fal-Kling-V3-Pro", "Fal-MiniMax-H3-Max"}
    assert not any("PLACEHOLDER" in s["keyframe_prompt"] for s in ai.ai_shots(tl))


def test_prompt_includes_style(tl):
    p = ai.full_prompt(ai.ai_shots(tl)[0], tl["style"])
    assert "anamorphic 35mm" in p and "#ff7a3c" in p


def test_generates_normalises_and_caches(tl, tmp_path, mp4):
    fk = Fakes(mp4)
    done = go(tl, tmp_path, fk, only="ch3-s1")
    assert fk.videos == [(tl["chapters"][2]["shots"][0]["motion_prompt"], 8.0, "Fal-Kling-V3-Pro")]
    out = tmp_path / "ai" / "ch3-s1.mp4"
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate",
         "-show_entries", "format=duration", "-of", "json", str(out)],
        capture_output=True, text=True, check=True).stdout)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["r_frame_rate"]) == (1920, 1080, "30/1")
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - 8.0) <= 0.1
    assert ai.load_ledger(tmp_path / "ai")["total"] == 8.0
    # cache hit: no new model call, no new charge
    again = go(tl, tmp_path, fk, only="ch3-s1")
    assert len(fk.videos) == 1 and len(fk.images) == 1
    assert again[0]["cached"] and again[0]["hash"] == done[0]["hash"]
    assert ai.load_ledger(tmp_path / "ai")["total"] == 8.0
    assert json.loads(ai.MANIFEST.read_text())["shots"][0]["hash"] == done[0]["hash"]


def test_hash_changes_with_inputs():
    base = ai.clip_hash("p", "m", 7, b"k")
    assert base == ai.clip_hash("p", "m", 7, b"k")
    assert len({base, ai.clip_hash("q", "m", 7, b"k"), ai.clip_hash("p", "n", 7, b"k"),
                ai.clip_hash("p", "m", 8, b"k"), ai.clip_hash("p", "m", 7, b"j")}) == 5


def test_cap_enforced(tl, tmp_path, mp4):
    d = tmp_path / "ai"
    d.mkdir()
    (d / "ledger.json").write_text(json.dumps({"cap": 90, "total": 85.0, "entries": []}))
    fk = Fakes(mp4)
    with pytest.raises(ai.CapExceeded, match="(?i)ask the owner"):
        go(tl, tmp_path, fk, only="ch3-s1")
    assert fk.videos == []
    assert ai.load_ledger(d)["total"] == 85.0


def test_failed_call_still_charged(tl, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("upstream")
    with pytest.raises(RuntimeError):
        ai.run_ai(tl, home=tmp_path, only="ch3-s1", image_gen=Fakes(b"").image, video_gen=boom,
                  sleep=lambda s: None)
    assert ai.load_ledger(tmp_path / "ai")["total"] == 8.0


def test_normalise_command_shape(tl, tmp_path):
    """A 12 s result for a 7 s shot is trimmed; the command carries the exact target length."""
    cmd = ai.normalise_cmd(tmp_path / "a.mp4", tmp_path / "b.mp4", 7.0, 30, has_audio=False)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "trim=duration=7" in graph and "scale=1920:1080" in graph and "fps=30" in graph
    assert "anullsrc=r=48000:cl=stereo" in cmd


def test_minimax_trim_real(tl, tmp_path):
    src = tmp_path / "long.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=24:d=3",
                    "-f", "lavfi", "-i", "sine=d=3", "-shortest", str(src)], check=True)
    out = tmp_path / "o.mp4"
    ai.run(ai.normalise_cmd(src, out, 1.5, 30, ai.probe_has_audio(src)))
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert abs(dur - 1.5) <= 0.1 and ai.probe_has_audio(out)


def test_dry_run_calls_nothing(tl, tmp_path, capsys):
    fk = Fakes(b"")
    assert go(tl, tmp_path, fk, dry_run=True) == []
    assert fk.images == [] and fk.videos == []
    out = capsys.readouterr().out
    assert "6 shot(s), up to 45 s" in out
    assert f"ledger file: {tmp_path / 'ai' / 'ledger.json'}" in out
    assert not (tmp_path / "ai" / "ledger.json").exists()


def test_unknown_shot(tl, tmp_path):
    with pytest.raises(SystemExit, match="no AI shot"):
        go(tl, tmp_path, Fakes(b""), only="nope")


@pytest.mark.parametrize("p", ["/tmp/x", "/var/tmp/evp/film", "/tmp"])
def test_film_home_refuses_temp(monkeypatch, p):
    monkeypatch.setenv("EVP_FILM_HOME", p)
    with pytest.raises(timeline.TimelineError, match="EVP_FILM_HOME"):
        timeline.film_home()


def test_film_home_refuses_tmpdir(monkeypatch):
    monkeypatch.setenv("TMPDIR", "/srv/scratch")
    monkeypatch.setenv("EVP_FILM_HOME", "/srv/scratch/film")
    with pytest.raises(timeline.TimelineError, match="EVP_FILM_HOME"):
        timeline.film_home()


def test_film_home_persistent_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv("TMPDIR", "/srv/scratch")
    monkeypatch.setenv("EVP_FILM_HOME", "/srv/persist/film")
    assert timeline.film_home() == Path("/srv/persist/film")
    monkeypatch.delenv("EVP_FILM_HOME")
    assert timeline.film_home() == Path.home() / ".cache" / "evp-film"
