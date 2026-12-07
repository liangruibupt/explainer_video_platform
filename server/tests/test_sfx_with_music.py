"""sfx.py --with-music: pitched synth effects are dropped under real background music."""
import json
import subprocess
import wave

import numpy as np

from app import pipeline


def _job(d, kinds):
    with wave.open(str(d / "narration.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(np.zeros(24000 * 10, np.int16).tobytes())
    (d / "durations.json").write_text("[150, 150]")                 # two 5 s scenes
    scenes = [{"id": "a", "sfx": [{"at": 30, "kind": kinds[0]}]},    # at 1 s
              {"id": "b", "sfx": [{"at": 30, "kind": kinds[1]}]}]    # at 6 s
    (d / "scenes.json").write_text(json.dumps(scenes))


def _run(d, *extra):
    return subprocess.run([pipeline.PY, str(pipeline.SCRIPTS / "sfx.py"), str(d / "scenes.json"),
                           str(d), *extra], env=pipeline._env(), check=True,
                          capture_output=True, text=True).stdout


def _rms(d, a, b):
    w = wave.open(str(d / "sfx.wav"))
    x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
    sr = w.getframerate()
    return np.sqrt((x[int(a * sr):int(b * sr)] ** 2).mean())


def test_with_music_drops_pitched_keeps_noise(tmp_path):
    _job(tmp_path, ["rise", "whoosh"])
    out = _run(tmp_path, "--with-music")
    assert "dropped" in out and "1.00s rise" in out
    assert _rms(tmp_path, 0.9, 2.3) == 0                            # no rise tone
    assert _rms(tmp_path, 5.9, 6.8) > 5                           # whoosh kept (a quiet pink-noise sweep)


def test_without_flag_keeps_everything(tmp_path):
    _job(tmp_path, ["rise", "whoosh"])
    out = _run(tmp_path)
    assert "dropped" not in out
    assert _rms(tmp_path, 0.9, 2.3) > 100 and _rms(tmp_path, 5.9, 6.8) > 5


def test_with_music_only_pitched_removes_stale_file(tmp_path):
    _job(tmp_path, ["pop", "thud"])
    (tmp_path / "sfx.wav").write_bytes(b"stale")
    out = _run(tmp_path, "--with-music")
    assert "none left" in out and not (tmp_path / "sfx.wav").exists()
