"""Live preview run of the Canvas style presets against Bedrock Opus 5.5 (opt-in: RUN_LIVE=1).

For each preset (or PRESETS=id1,id2): runs the real design step (design.make_design) on the
fixed 4-scene storyboard of test_canvas_design_live.py with the preset passed as
make_design(preset=...) AND as a feedback note (presets.design_note: prompt, background,
do/don't and kit_extras, which design._preset_text does not forward), then writes a 2x2 sheet of four sample stills (1280 px wide JPEG, at
most 150 KB) to server/app/canvas/presets/previews/<id>.jpg and the run record (tokens, cost
estimate, sample scene, issues) to previews/runs/<id>.json.

Work dirs: $EVP_LIVE_OUT/<id> (default: pytest tmp). Rounds: $PRESET_ROUNDS (default 1, to keep
one design call + one vision call per preset). Cost: about $0.5-1 per preset.
"""
import io
import json
import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_canvas_design import Ctx  # noqa: E402
from test_canvas_design_live import BEATS, FACTS, FRAMES, SCENES  # noqa: E402

from app import llm  # noqa: E402
from app.canvas import design, page  # noqa: E402
from app.canvas import presets as P  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="live: RUN_LIVE=1")

# USD per million tokens used for the estimate (Opus-class Bedrock list price assumption)
PRICE_IN, PRICE_OUT = 5.0, 25.0
_lock = threading.Lock()
USAGE = {"input": 0, "output": 0, "calls": 0}


class _Counting:
    """Wraps the Bedrock client: counts usage from the converse_stream metadata events."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, k):
        return getattr(self._inner, k)

    def converse_stream(self, **kw):
        r = self._inner.converse_stream(**kw)
        inner = r["stream"]

        def gen():
            for ev in inner:
                if "metadata" in ev:
                    u = ev["metadata"].get("usage") or {}
                    with _lock:
                        USAGE["input"] += int(u.get("inputTokens") or 0)
                        USAGE["output"] += int(u.get("outputTokens") or 0)
                        USAGE["calls"] += 1
                yield ev
        return {**r, "stream": gen()}


def sheet_jpeg(paths: list[Path]) -> bytes:
    """2x2 sheet (1280 px wide) of four stills, JPEG re-encoded until <= 150 KB."""
    from PIL import Image
    raw = page.contact_sheet(paths[:4], cols=2, cell_w=640)
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    for q in (85, 78, 70, 62, 55, 48):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= 150 * 1024:
            break
    return buf.getvalue()


def pick_stills(dd: Path) -> list[Path]:
    """Four sample stills of the kept round: drop the entering first and the fading last,
    then four spread evenly."""
    st = sorted(dd.glob("sample_*.png"))
    mid = st[1:-1] if len(st) > 5 else st
    if len(mid) <= 4:
        return (mid + st)[:4]
    k = len(mid) - 1
    return [mid[round(i * k / 3)] for i in range(4)]


def run_preset(pid: str, out: Path) -> dict:
    p = P.get_preset(pid)
    d = out / pid
    d.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(d, SCENES, FRAMES, 1920, 1080, BEATS, FACTS)
    before = dict(USAGE)
    note = P.design_note(p)
    dz = design.make_design(ctx, log=lambda m: print(f"[{pid}] {m}", flush=True), feedback=[note],
                            preset=p)
    stills = pick_stills(d / "design")
    P.PREVIEWS.mkdir(exist_ok=True)
    jpg = sheet_jpeg(stills)
    P.preview_path(pid).write_bytes(jpg)
    tin, tout = USAGE["input"] - before["input"], USAGE["output"] - before["output"]
    rec = {"id": pid, "sample": dz.sample_id, "rounds": dz.rounds,
           "errors": [x["detail"][:200] for x in dz.issues if x["severity"] == "error"],
           "warnings": sum(1 for x in dz.issues if x["severity"] != "error"),
           "theme_kept": dz.style["theme"]["bg"].lower() == p["theme"]["bg"].lower(),
           "input_tokens": tin, "output_tokens": tout,
           "cost_usd": round(tin * PRICE_IN / 1e6 + tout * PRICE_OUT / 1e6, 3),
           "preview_bytes": len(jpg), "work_dir": str(d)}
    print(json.dumps(rec, ensure_ascii=False), flush=True)
    return rec


def _save_record(rec: dict) -> None:
    """previews/runs/<id>.json (one file per preset, so parallel runs never clash)."""
    f = P.PREVIEWS / "runs" / f"{rec['id']}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n")


def test_live_presets(tmp_path):
    out = Path(os.environ.get("EVP_LIVE_OUT") or tmp_path)
    want = [x for x in os.environ.get("PRESETS", "").split(",") if x] or P.ids()
    design.MAX_ROUNDS = int(os.environ.get("PRESET_ROUNDS", "1"))
    llm._client = _Counting(llm._bedrock())
    for pid in want:
        before = dict(USAGE)
        try:
            rec = run_preset(pid, out)
        except Exception as e:  # noqa: BLE001 - record the failure, go on with the others
            tin, tout = USAGE["input"] - before["input"], USAGE["output"] - before["output"]
            rec = {"id": pid, "failed": str(e)[:400], "input_tokens": tin, "output_tokens": tout,
                   "cost_usd": round(tin * PRICE_IN / 1e6 + tout * PRICE_OUT / 1e6, 3)}
            print(json.dumps(rec, ensure_ascii=False), flush=True)
        _save_record(rec)
    print("total usage", USAGE, "est $",
          round(USAGE["input"] * PRICE_IN / 1e6 + USAGE["output"] * PRICE_OUT / 1e6, 2))
    assert all(P.preview_path(x).exists() for x in want)
