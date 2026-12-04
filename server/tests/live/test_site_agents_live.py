"""LIVE smoke of part D (opt-in: RUN_LIVE=1): make_design + one SectionWorker run against
Bedrock Opus 5.5 on a 3-section procedural-only plan (no models), rendered for real in
software WebGL by tests/live/site_page_real.py (a minimal stand-in for part C's page.py).

Output: EVP_LIVE_OUT (default: a temp dir) with theme.json, sections/, design/, stills/,
agents/g0.json, final_<id>_<p>.png and usage.json (tokens of every Bedrock call, cost at
$5/M input, $25/M output, cache write 1.25x, cache read 0.1x).
"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="live Bedrock smoke")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_page_real as REAL  # noqa: E402

import app.site as site_pkg  # noqa: E402
from app import llm  # noqa: E402
from app.site import design as D  # noqa: E402
from app.site import presets as PR  # noqa: E402
from app.site import workers as W  # noqa: E402

BUDGET_USD = 4.0
PRICE = {"inputTokens": 5e-6, "outputTokens": 25e-6, "cacheWriteInputTokens": 6.25e-6,
         "cacheReadInputTokens": 0.5e-6}

PLAN = {
    "title": "光合作用", "subtitle": "一片叶子如何把阳光变成糖", "language": "zh", "site_type": "story",
    "scene": {"world": "abstract", "scale_m": 20, "procedural": [{"kind": "particles"}]},
    "sections": [
        {"id": "intro", "kind": "chapter", "heading": "阳光落在叶子上",
         "body": "每一片绿叶都是一座微型工厂。它吸收阳光、水和二氧化碳，产出糖和氧气。",
         "facts": ["f1"], "assets": [], "mood": "dawn",
         "camera": {"keys": [{"p": 0, "pos": [0, 3, 14], "target": [0, 1.5, 0], "fov": 40},
                             {"p": 1, "pos": [4, 2.5, 9], "target": [0, 1.5, 0], "fov": 34}],
                    "ease": "easeInOutCubic"}},
        {"id": "chloroplast", "kind": "feature", "heading": "叶绿体里的两步反应",
         "body": "光反应在类囊体膜上把光能变成化学能并放出氧气；暗反应（卡尔文循环）在基质里用这些能量把二氧化碳固定成糖。",
         "facts": ["f2", "f3"], "assets": [], "mood": "inside",
         "hotspots": [{"asset": "", "part": "thylakoid", "label": "类囊体", "text": "光反应：水分解，放出氧气", "at": 0.35},
                      {"asset": "", "part": "stroma", "label": "基质", "text": "卡尔文循环：固定二氧化碳", "at": 0.6}],
         "specs": [{"k": "原料", "v": "6 CO₂ + 6 H₂O", "fact": "f3"},
                   {"k": "产物", "v": "C₆H₁₂O₆ + 6 O₂", "fact": "f3"}],
         "camera": {"keys": [{"p": 0, "pos": [6, 2, 8], "target": [0, 1.5, 0], "fov": 36},
                             {"p": 1, "pos": [-5, 2.5, 7], "target": [0, 1.2, 0], "fov": 30}],
                    "ease": "easeInOutCubic"}},
        {"id": "outro", "kind": "outro", "heading": "我们呼吸的每一口氧气",
         "body": "地球大气中的氧气几乎都来自光合作用。下次走过树荫时，想想头顶正在运转的工厂。",
         "facts": ["f4"], "assets": [], "mood": "dawn",
         "camera": {"keys": [{"p": 0, "pos": [0, 4, 10], "target": [0, 1, 0], "fov": 38},
                             {"p": 1, "pos": [0, 8, 18], "target": [0, 1, 0], "fov": 44}],
                    "ease": "easeInOutCubic"}},
    ]}
FACTS = {"facts": [
    {"id": "f1", "claim": "光合作用把光能、水和二氧化碳转化为糖和氧气", "source": "https://en.wikipedia.org/wiki/Photosynthesis"},
    {"id": "f2", "claim": "光反应发生在叶绿体类囊体膜上，卡尔文循环发生在基质中", "source": "https://en.wikipedia.org/wiki/Chloroplast"},
    {"id": "f3", "claim": "总反应式 6CO2 + 6H2O → C6H12O6 + 6O2", "source": "https://en.wikipedia.org/wiki/Photosynthesis"},
    {"id": "f4", "claim": "大气中的氧气主要来自光合生物", "source": "https://en.wikipedia.org/wiki/Great_Oxidation_Event"}]}


class Meter:
    """Wraps the Bedrock client: sums usage of converse and converse_stream calls."""

    def __init__(self, client):
        self.c, self.lock, self.calls = client, threading.Lock(), []

    def _add(self, kind, u):
        with self.lock:
            self.calls.append({"kind": kind, **{k: int(u.get(k) or 0) for k in PRICE}})

    def converse(self, **kw):
        r = self.c.converse(**kw)
        self._add("converse", r.get("usage") or {})
        return r

    def converse_stream(self, **kw):
        r = self.c.converse_stream(**kw)
        inner, meter = r["stream"], self

        def gen():
            for ev in inner:
                if "metadata" in ev:
                    meter._add("stream", ev["metadata"].get("usage") or {})
                yield ev
        return {**r, "stream": gen()}

    def totals(self):
        t = {k: sum(c[k] for c in self.calls) for k in PRICE}
        t["usd"] = round(sum(t[k] * PRICE[k] for k in PRICE), 3)
        t["calls"] = len(self.calls)
        return t


@pytest.mark.skipif(not REAL.available(), reason="three 0.178.0 not found")
def test_live_design_and_one_worker(monkeypatch):
    out = Path(os.environ.get("EVP_LIVE_OUT") or tempfile.mkdtemp(prefix="site-agents-live-"))
    out.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(sys.modules, "app.site.page", REAL)
    monkeypatch.setattr(site_pkg, "page", REAL, raising=False)
    meter = Meter(llm._bedrock())
    monkeypatch.setattr(llm, "_client", meter)
    logs = []
    log = lambda m: (logs.append(m), print(m, flush=True))  # noqa: E731
    sd = W.SiteContext(d=out, plan=json.loads(json.dumps(PLAN)), theme={}, assets=[], facts=FACTS)
    preset = PR.resolve("auto", sd.plan)

    t0 = time.time()
    res = D.make_design(sd, log=log, preset=preset)
    t_design = time.time() - t0
    u_design = meter.totals()
    assert res["sample_id"] == "chloroplast"
    assert (out / "theme.json").is_file() and (out / "design" / "sample_sheet.jpg").is_file()

    groups = W.plan_groups(sd.plan, res["sample_id"])
    assert groups == [["intro", "outro"]]
    t1 = time.time()
    codes, workers = W.run_workers(sd, groups, res["sample_src"], log=log)
    t_work = time.time() - t1
    w = workers[0]
    sources = {res["sample_id"]: res["sample_src"], **{k: v for k, v in codes.items() if v}}
    paths, infos = sd.stills(sd.ids, sources, [(s, p) for s in sd.ids for p in (0.2, 0.6, 0.95)],
                             out / "final")
    tot = meter.totals()
    report = {"design": {"seconds": round(t_design, 1), "rounds": res["rounds"],
                         "kept_round": res["kept_round"], "issues": res["issues"],
                         "summary": res["summary"], "usage": u_design, "preset": preset["id"]},
              "worker": {"seconds": round(t_work, 1), "turns": w.turns, "tool_calls": w.tool_calls,
                         "status": w.status, "cutoffs": w.cutoffs, "usage": w.usage,
                         "sections": w.scene_status, "perf": w.perf},
              "final": {"stills": [str(p) for p in paths], "infos": infos},
              "total": tot}
    (out / "usage.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "final"}, ensure_ascii=False, indent=1))
    print("OUT", out)
    assert tot["usd"] < BUDGET_USD
    assert all(codes.values()), w.scene_status
    assert not any(i.get("errors") for i in infos)
