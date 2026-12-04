"""LIVE smoke of part B (docs/SITE_CONTRACT.md §4) against Bedrock Opus 5.5 (budget < $1.5).
Opt-in: RUN_LIVE=1 EVP_DATA=$PWD/data python -m pytest -q -s server/tests/live/test_site_plan_live.py
(EVP_DATA must hold websearch.json for real research; without it research falls back to model
knowledge.) Two runs: a showcase topic with hand-written asset records (bbox + parts) and a
story topic with no assets. Writes plans + metrics under $KIROCREW_SCRATCH/site-plan-live/."""
import json
import os
import threading
import time
from pathlib import Path

import pytest

from app import llm
from app.site import plan as sp

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1")

PRICE = {"inputTokens": 5, "outputTokens": 25, "cacheWriteInputTokens": 6.25,
         "cacheReadInputTokens": 0.5}  # $ per million tokens

# Test fixtures (contract §11 T1): hand-written records, sizes approximate.
TANK = {"id": "ztz-99a-42manako", "name": "ZTZ-99A main battle tank",
        "real_size_m": {"axis": "length", "value": 11.0},
        "bbox_m": [[-5.5, 0, -1.75], [5.5, 2.4, 1.75]],
        "parts": [{"name": "turret", "center_m": [0.3, 2.0, 0]},
                  {"name": "main_gun", "center_m": [-3.6, 2.0, 0]},
                  {"name": "commander_hatch", "center_m": [0.8, 2.35, 0.5]},
                  {"name": "track_left", "center_m": [0, 0.5, 1.5]},
                  {"name": "track_right", "center_m": [0, 0.5, -1.5]},
                  {"name": "engine_deck", "center_m": [2.8, 1.6, 0]},
                  {"name": "smoke_launchers", "center_m": [-0.6, 2.1, 1.1]}]}
HELI = {"id": "changhe-z-10-42manako", "name": "Changhe Z-10 attack helicopter",
        "real_size_m": {"axis": "length", "value": 14.2},
        "bbox_m": [[-7.1, 0, -6.5], [7.1, 3.9, 6.5]],
        "parts": [{"name": "main_rotor", "center_m": [0, 3.8, 0]},
                  {"name": "tandem_cockpit", "center_m": [-4.0, 2.0, 0]},
                  {"name": "chin_sensor", "center_m": [-5.6, 1.2, 0]},
                  {"name": "stub_wings", "center_m": [-0.5, 1.6, 0]},
                  {"name": "tail_rotor", "center_m": [6.8, 2.6, 0.3]}]}


class Meter:
    def __init__(self, client):
        self.c, self.usage, self.calls, self.lock = client, {k: 0 for k in PRICE}, 0, threading.Lock()

    def _add(self, u):
        with self.lock:
            self.calls += 1
            for k in PRICE:
                self.usage[k] += int((u or {}).get(k) or 0)

    def converse(self, **kw):
        r = self.c.converse(**kw)
        self._add(r.get("usage"))
        return r

    def converse_stream(self, **kw):
        r = self.c.converse_stream(**kw)
        inner = r["stream"]

        def gen():
            for ev in inner:
                if "metadata" in ev:
                    self._add(ev["metadata"].get("usage"))
                yield ev
        return {**r, "stream": gen()}

    def cost(self):
        return round(sum(self.usage[k] * PRICE[k] for k in PRICE) / 1e6, 3)


@pytest.fixture
def meter(monkeypatch):
    m = Meter(llm._bedrock())
    monkeypatch.setattr(llm, "_client", m)
    return m


CASES = [
    ("showcase", "中国 2000 年之后的主战陆军装备：99A 主战坦克与直-10 武装直升机",
     "展示两件装备的外形、关键部件和公开参数，最后做一节对比。", [TANK, HELI], 6),
    ("story", "光合作用", "面向中学生，讲清楚光反应和暗反应。", [], 6),
]


@pytest.mark.parametrize("st,topic,brief,assets,n", CASES, ids=[c[0] for c in CASES])
def test_live_plan(meter, st, topic, brief, assets, n, tmp_path):
    out = Path(os.environ.get("KIROCREW_SCRATCH") or tmp_path) / "site-plan-live"
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    plan = sp.write_plan(topic, brief, assets, None, sections=n, site_type=st, log=print)
    dt = round(time.time() - t0, 1)
    probs = sp.validate_plan(plan, assets)
    (out / f"plan_{st}.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    metrics = {"site_type": st, "seconds": dt, "calls": meter.calls, "usage": meter.usage,
               "cost_usd_est": meter.cost(), "problems": probs}
    (out / f"metrics_{st}.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1))
    print(json.dumps(metrics, ensure_ascii=False))
    assert plan["site_type"] == st
    assert len(plan["sections"]) == n
    assert probs == []
