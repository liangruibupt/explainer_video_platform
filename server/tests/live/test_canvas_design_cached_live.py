"""Live smoke of the fine-mode design speed-up against Bedrock Opus 5.5 (opt-in: RUN_LIVE=1).

docs/CANVAS_MODES_CONTRACT.md §3: make_kit builds (style, kit_js) for one preset once (what
presets/build_kits.py caches), then make_design(cached=...) writes only the sample draw() for
the 4-scene storyboard of test_canvas_design_live.py, on frames / beats estimated from the
narration (no Polly). Finally the kept sample is rendered on the hand-timed frames / beats of
that storyboard (a stand-in for real durations) and must have no draw() errors.
Prints wall time per stage and a token / cost estimate. Writes into $EVP_LIVE_OUT (default: a
pytest tmp dir). Cost: 1-2 kit calls + 1-2 draw calls + 1-2 vision calls (about $1).
Preset: $EVP_LIVE_PRESET (default dark-keynote).
"""
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_canvas_design import Ctx  # noqa: E402
from test_canvas_design_live import BEATS, FACTS, FRAMES, SCENES  # noqa: E402

from app import llm  # noqa: E402
from app.canvas import design, page, presets  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="live: RUN_LIVE=1")

# Opus list price per million tokens (input, output) used for the estimate; chars/token ~3
PRICE_IN, PRICE_OUT, CHARS_PER_TOKEN, IMAGE_TOKENS = 5.0, 25.0, 3.0, 1300


def _meter(monkeypatch):
    calls = []
    ask, ask_images = llm.ask, llm.ask_images

    def m_ask(system, user, max_tokens=8000):
        t = time.monotonic()
        out = ask(system, user, max_tokens=max_tokens)
        calls.append({"kind": "text", "in": len(system) + len(user), "out": len(out),
                      "s": round(time.monotonic() - t, 1)})
        return out

    def m_img(system, user, images, max_tokens=2000, long_side=960):
        t = time.monotonic()
        out = ask_images(system, user, images, max_tokens=max_tokens, long_side=long_side)
        calls.append({"kind": "vision", "in": len(system) + len(user), "images": len(images),
                      "out": len(out), "s": round(time.monotonic() - t, 1)})
        return out
    monkeypatch.setattr(llm, "ask", m_ask)
    monkeypatch.setattr(llm, "ask_images", m_img)
    return calls


def _cost(calls) -> float:
    tin = sum(c["in"] / CHARS_PER_TOKEN + c.get("images", 0) * IMAGE_TOKENS for c in calls)
    tout = sum(c["out"] / CHARS_PER_TOKEN for c in calls)
    return round(tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT, 3)


def test_live_cached_design(tmp_path, monkeypatch):
    out = Path(os.environ.get("EVP_LIVE_OUT") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    pid = os.environ.get("EVP_LIVE_PRESET") or "dark-keynote"
    preset = presets.get_preset(pid)
    calls = _meter(monkeypatch)
    est = design.estimate_frames(SCENES)
    ebeats = design.estimate_beats(SCENES, est)
    print("estimated frames", est, "hand frames", FRAMES, design.estimate_error(est, FRAMES))

    t = time.monotonic()
    kctx = Ctx(out / "kit", SCENES, est, 1920, 1080, ebeats, FACTS)
    style, kit = design.make_kit(kctx, preset, log=print)
    t_kit = time.monotonic() - t
    n_kit = len(calls)
    (out / "kit").mkdir(exist_ok=True)
    (out / "kit" / "style.json").write_text(json.dumps(style, ensure_ascii=False, indent=1))
    (out / "kit" / "kit.js").write_text(kit)

    t = time.monotonic()
    ctx = Ctx(out / "job", SCENES, est, 1920, 1080, ebeats, FACTS)
    ctx.d.mkdir(exist_ok=True)
    dz = design.make_design(ctx, log=print, preset=preset, cached=(style, kit))
    t_design = time.monotonic() - t

    # the same sample on other (hand-timed) frames and beats: no draw() errors
    rctx = Ctx(out / "real", SCENES, FRAMES, 1920, 1080, BEATS, FACTS, style=dz.style,
               kit_js=dz.kit_js)
    rctx.d.mkdir(exist_ok=True)
    n = rctx.frames_of(dz.sample_id)
    at = sorted(set(design.still_frames(n, page.beats_by_scene(BEATS).get(dz.sample_id, []))
                    + [0, n - 1]))
    pg = rctx.page([dz.sample_id], {dz.sample_id: dz.sample_code})
    _, errors = page.render_stills(pg, at, rctx.d / "stills", 1920, 1080, prefix="real")

    print(json.dumps({"preset": pid, "make_kit_s": round(t_kit, 1),
                      "make_design_cached_s": round(t_design, 1), "design_timings": dz.timings,
                      "rounds": dz.rounds, "sample": dz.sample_id, "issues": dz.issues,
                      "calls_kit": calls[:n_kit], "calls_design": calls[n_kit:],
                      "cost_usd_est": _cost(calls), "real_frames_errors": errors},
                     ensure_ascii=False, indent=1))
    print("sample sheet:", ctx.d / "design" / "sample_sheet.jpg")
    assert errors == [] and (ctx.d / "design" / "kit.js").read_text() == dz.kit_js
    assert json.loads((ctx.d / "design" / "sample.json").read_text())["cached_kit"] is True
