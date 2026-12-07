"""music_fit.py (fit a long track to the scene cuts) and its use in mix_bgm.py.

Synthetic audio only: a 'track' with a click every 0.5 s whose last 12 s are a different
pitch (its 'ending'), and a silent narration. No GPU, no network."""
import importlib.util
import json
import subprocess
import wave

import numpy as np
import pytest

from app import llm, pipeline

spec = importlib.util.spec_from_file_location("music_fit", pipeline.SCRIPTS / "music_fit.py")
mf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mf)


def test_plan_puts_seam_on_a_cut_and_keeps_the_ending():
    cuts = [5.6, 16.47, 29.73, 45.13, 58.37, 73.13, 89.07]
    ons = [round(0.5 * k, 3) for k in range(0, 420)]        # an onset every 0.5 s
    p = mf.plan(94.35, 204.92, cuts, ons)
    assert p["cut"] == 58.37                                # nearest cut to T - 40
    assert abs(p["seam"] - p["cut"]) <= mf.CUT_SNAP and p["seam"] in ons
    assert p["tail_src"] in ons and p["on_beat"] == [True, True]
    end = p["tail_src"] + (94.35 - p["seam"])
    assert 204.92 - mf.SRC_SNAP <= end <= 204.92            # the track's real ending plays


def test_plan_without_onsets_uses_the_cut_and_nominal_start():
    p = mf.plan(60.0, 200.0, [10.0, 30.0, 50.0], [])
    assert p["seam"] == 30.0 and p["tail_src"] == 170.0 and p["on_beat"] == [False, False]


@pytest.mark.parametrize("T,L,cuts", [
    (60.0, 61.0, [30.0]),            # track not longer than the video: loop instead
    (60.0, 200.0, []),               # one scene, no cut
    (60.0, 200.0, [3.0, 57.0]),      # cuts too close to either end
])
def test_plan_declines(T, L, cuts):
    assert mf.plan(T, L, cuts, []) is None


def test_scene_cuts_from_durations(tmp_path):
    (tmp_path / "durations.json").write_text("[30, 60, 90]")
    assert mf.scene_cuts(str(tmp_path / "durations.json")) == [1.0, 3.0]


def _write(path, x, sr=24000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def _track(path, L=80.0, sr=24000):
    t = np.arange(int(L * sr)) / sr
    f = np.where(t < L - 12, 220.0, 880.0)                 # the ending is a higher note
    x = 0.2 * np.sin(2 * np.pi * f * t)
    env = np.exp(-((t % 0.5) / 0.05))                       # a pluck every 0.5 s
    _write(path, x * (0.3 + 0.7 * env), sr)


def _pitch(x, sr):
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return np.fft.rfftfreq(len(x), 1 / sr)[spec.argmax()]


def _mix(d, *extra):
    r = subprocess.run([pipeline.PY, str(pipeline.SCRIPTS / "mix_bgm.py"), str(d), "--music",
                        str(d / "track.wav"), *extra], env=pipeline._env(), check=True,
                       capture_output=True, text=True)
    w = wave.open(str(d / "bgm.wav"))
    x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float) / 32768
    return r.stdout, x, w.getframerate()


def test_mix_bgm_fits_the_track_to_the_cuts(tmp_path):
    T = 40.0
    _write(tmp_path / "narration.wav", np.zeros(int(T * 24000)))
    _track(tmp_path / "track.wav")
    (tmp_path / "durations.json").write_text(json.dumps([300, 330, 300, 270]))  # cuts 10/21/31 s
    out, x, sr = _mix(tmp_path)
    assert "fit seam" in out and "scene cut 21.00s" in out, out
    assert abs(len(x) / sr - T) < 0.05
    assert _pitch(x[int((T - 8) * sr):int((T - 4) * sr)], sr) == pytest.approx(880, abs=5)
    assert _pitch(x[int(5 * sr):int(9 * sr)], sr) == pytest.approx(220, abs=5)


def test_mix_bgm_no_fit_loops_and_trims(tmp_path):
    T = 40.0
    _write(tmp_path / "narration.wav", np.zeros(int(T * 24000)))
    _track(tmp_path / "track.wav")
    (tmp_path / "durations.json").write_text(json.dumps([300, 330, 300, 270]))
    out, x, sr = _mix(tmp_path, "--no-fit")
    assert "fit" not in out
    # trimmed from the start: the ending (880 Hz, last 12 s of 80 s) never plays
    assert _pitch(x[int((T - 8) * sr):int((T - 4) * sr)], sr) == pytest.approx(220, abs=5)


def test_music_prompt_asks_for_tempo_pulse_and_ending():
    for want in ("BPM", "pulse", "resolved ending", llm.MUSIC_TAIL):
        assert want in llm.MUSIC_NOTE
    assert llm._music_style("calm piano, 72 BPM").endswith(llm.MUSIC_TAIL)
