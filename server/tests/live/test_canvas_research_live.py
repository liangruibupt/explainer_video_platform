"""Opt-in live smoke of part A (RUN_LIVE=1): real AgentCore Web Search + Opus 5.5.

Costs about 4 searches ($0.03) and 2 Opus calls. Needs data/websearch.json or
EVP_WEBSEARCH_URL (run infra/websearch/setup_gateway.py first). conftest points EVP_DATA at a
temp dir, so run: RUN_LIVE=1 EVP_DATA=$PWD/data python -m pytest -q server/tests/live
"""
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="RUN_LIVE=1 only")


def test_live_search_and_research():
    from app.canvas import research, websearch
    if not websearch.configured():
        pytest.skip("websearch not configured")
    rows = websearch.search("vLLM prefill decode disaggregation", max_results=3)
    assert rows and any(r["url"] for r in rows)
    out = research.research("LLM 推理的 Prefill 和 Decode", "", "中文（普通话）", log=print)
    assert out["searched"] is True and out["error"] is None
    assert 3 <= len(out["facts"]) <= 12
    assert all(f["source_url"] for f in out["facts"])
