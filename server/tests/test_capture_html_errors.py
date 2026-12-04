"""skills/.../capture_html.py --errors-out: real Chromium + ffmpeg capture of a Canvas page
whose second scene throws; the errors file groups window.__errors per scene + message. A page
without window.__errors (legacy) gives [] and the flag stays optional."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import pipeline
from app.canvas import page

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "explainer-video-pipeline" / "scripts" / "capture_html.py"
OK = "function draw(ctx, f, n, W, H, T){ ctx.fillStyle='#f00'; ctx.fillRect(0,0,W*(f+1)/n,H/2); }"
BAD = "function draw(ctx, f, n, W, H, T){ if (f >= 2) throw new Error('boom'); }"


def _run(tmp_path, html_name, *extra):
    env = dict(os.environ, FFMPEG=str(pipeline.FFMPEG))
    return subprocess.run([sys.executable, str(SCRIPT), html_name, "out.mp4", "--frames", "10",
                           "--size", "160x90", *extra], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=180)


def test_errors_out_groups_draw_errors(tmp_path):
    if not Path(str(pipeline.FFMPEG)).exists():
        pytest.skip("ffmpeg not installed")
    scenes = [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]
    page.write_page(tmp_path, page.build_page(scenes, [5, 5], {"a": OK, "b": BAD}, 160, 90),
                    "index.html")
    r = _run(tmp_path, "index.html", "--errors-out", "errs.json")
    assert r.returncode == 0, r.stderr
    errs = json.loads((tmp_path / "errs.json").read_text())
    assert errs == [{"scene": "b", "frame": 7, "f": 2, "error": "boom", "count": 3}]
    assert (tmp_path / "out.mp4").stat().st_size > 0


def test_legacy_page_without_errors_array(tmp_path):
    if not Path(str(pipeline.FFMPEG)).exists():
        pytest.skip("ffmpeg not installed")
    (tmp_path / "p.html").write_text(
        "<canvas id=c width=160 height=90></canvas><script>const x=document.getElementById('c')"
        ".getContext('2d'); window.seek=async f=>{x.fillStyle='#0f0'; x.fillRect(0,0,f*10,90);};"
        "</script>")
    r = _run(tmp_path, "p.html", "--errors-out", "errs.json")
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "errs.json").read_text()) == []
    r = _run(tmp_path, "p.html")  # no flag: unchanged behaviour, no file
    assert r.returncode == 0 and "wrote out.mp4 10 frames" in r.stdout
