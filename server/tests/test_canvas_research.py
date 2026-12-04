"""Part A: AgentCore Web Search client (mocked HTTP) and the research step (mocked LLM)."""
import io
import json
import sys
import threading
from pathlib import Path

import pytest

from app import llm, pipeline
from app.canvas import research, websearch

URL = "https://evp-websearch-gw-test.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
TOOL = "web-search-tool___WebSearch"
SCHEMA = {"type": "object", "required": ["query"], "properties": {
    "query": {"type": "string"}, "maxResults": {"type": "integer"},
    "filters": {"type": "object"}}}


def _hit(title, url, text, date="05:00PM, Tuesday, June 02 2026, PDT"):
    return {"title": title, "url": url, "text": text, "publishedDate": date}


class FakeResp:
    def __init__(self, body: str, ctype="application/json", headers=None):
        self._b = body.encode()
        self.headers = {"Content-Type": ctype, **(headers or {})}

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGateway:
    """Answers initialize / tools/list / tools/call like the AgentCore gateway."""

    def __init__(self, sse=False, hits=None, session=None, fail_call=None):
        self.sse, self.session, self.fail_call = sse, session, fail_call
        self.hits = hits if hits is not None else {}
        self.reqs = []
        self.lock = threading.Lock()

    def __call__(self, req, timeout=None):
        msg = json.loads(req.data)
        with self.lock:
            self.reqs.append((msg, dict(req.headers)))
        m = msg.get("method")
        if "id" not in msg:
            return FakeResp("", headers={})
        if m == "initialize":
            res = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                   "serverInfo": {"name": "evp-websearch-gw"}}
        elif m == "tools/list":
            res = {"tools": [{"name": TOOL, "inputSchema": SCHEMA}]}
        elif m == "tools/call":
            q = msg["params"]["arguments"]["query"]
            if self.fail_call and self.fail_call(q):
                import urllib.error
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {},
                                             io.BytesIO(b'{"message":"not authorized"}'))
            rows = self.hits.get(q, [])
            text = json.dumps({"id": "x1", "results": rows})
            res = {"isError": False, "content": [{"type": "text", "text": text}]}
        else:
            raise AssertionError(m)
        out = {"jsonrpc": "2.0", "id": msg["id"], "result": res}
        hdr = {"Mcp-Session-Id": self.session} if self.session else {}
        if self.sse:
            return FakeResp(f"event: message\ndata: {json.dumps(out)}\n\n",
                            "text/event-stream", hdr)
        return FakeResp(json.dumps(out), headers=hdr)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv("EVP_WEBSEARCH_URL", URL)
    websearch.reset()
    yield
    websearch.reset()


def _install(monkeypatch, gw):
    monkeypatch.setattr(websearch.urllib.request, "urlopen", gw)
    return gw


# --- websearch -------------------------------------------------------------------------------

def test_search_json_body_signs_and_discovers_tool(monkeypatch):
    gw = _install(monkeypatch, FakeGateway(hits={"vllm pd": [
        _hit("vLLM PD", "https://vllm.ai/pd", "Prefill and decode run on separate GPUs."),
        _hit(None, None, "| subject | vLLM |", date="unknown")]}))
    rows = websearch.search("vllm pd", max_results=5)
    assert rows == [
        {"title": "vLLM PD", "url": "https://vllm.ai/pd", "published": "2026-06-02",
         "text": "Prefill and decode run on separate GPUs."},
        {"title": None, "url": None, "published": None, "text": "| subject | vLLM |"}]
    methods = [m.get("method") for m, _ in gw.reqs]
    assert methods == ["initialize", "notifications/initialized", "tools/list", "tools/call"]
    call, headers = gw.reqs[-1]
    assert call["params"] == {"name": TOOL, "arguments": {"query": "vllm pd", "maxResults": 5}}
    h = {k.lower(): v for k, v in headers.items()}
    assert h["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "/us-east-1/bedrock-agentcore/aws4_request" in h["authorization"]
    assert h["accept"] == "application/json, text/event-stream"
    assert "x-amz-date" in h
    # session + tool name are cached: a 2nd search is one request
    websearch.search("other")
    assert [m.get("method") for m, _ in gw.reqs][4:] == ["tools/call"]


def test_search_sse_body_and_session_header(monkeypatch):
    gw = _install(monkeypatch, FakeGateway(sse=True, session="sess-1", hits={
        "q": [_hit("A", "https://a", "alpha"), _hit("B", "https://b", "beta"),
              _hit("C", "https://c", "gamma")]}))
    rows = websearch.search("q", max_results=2)
    assert [r["url"] for r in rows] == ["https://a", "https://b"]
    call_headers = {k.lower(): v for k, v in gw.reqs[-1][1].items()}
    assert call_headers["mcp-session-id"] == "sess-1"


def test_search_auth_failure_raises_and_forgets_session(monkeypatch):
    gw = _install(monkeypatch, FakeGateway(fail_call=lambda q: True))
    with pytest.raises(websearch.WebSearchError, match="HTTP 403"):
        websearch.search("x")
    assert websearch._state == {}
    gw.fail_call = None
    assert websearch.search("x") == []


def test_tool_error_and_jsonrpc_error():
    with pytest.raises(websearch.WebSearchError, match="tool error"):
        websearch.parse_result({"isError": True, "content": [{"type": "text", "text": "bad"}]})
    with pytest.raises(websearch.WebSearchError, match="-32600"):
        websearch._parse_body(json.dumps({"jsonrpc": "2.0", "id": 7, "error": {
            "code": -32600, "message": "Invalid"}}), "application/json", 7)


def test_dates():
    assert websearch._date("05:00PM, Monday, April 06 2026, PDT") == "2026-04-06"
    assert websearch._date("2026-11-04T10:00:00Z") == "2026-11-04"
    assert websearch._date("unknown") is None
    assert websearch._date(None) is None
    assert websearch._date("Spring 2026") == "Spring 2026"


def test_pick_params_reads_schema():
    assert websearch._pick_params(SCHEMA) == {"query": "query", "max": "maxResults"}
    assert websearch._pick_params({"properties": {"text": {"type": "string"}}}) == \
        {"query": "text", "max": None}


def test_config_lookup_order(monkeypatch, tmp_path):
    monkeypatch.delenv("EVP_WEBSEARCH_URL")
    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    assert not websearch.configured()
    (tmp_path / "websearch.json").write_text(json.dumps({"gateway_url": "https://from-file/mcp"}))
    assert websearch._config_url() == "https://from-file/mcp"
    monkeypatch.setenv("EVP_WEBSEARCH_URL", "https://from-env/mcp")
    assert websearch._config_url() == "https://from-env/mcp"
    with pytest.raises(websearch.WebSearchError, match="未配置"):
        monkeypatch.delenv("EVP_WEBSEARCH_URL")
        (tmp_path / "websearch.json").unlink()
        websearch.search("x")


def test_config_from_settings_store(monkeypatch, tmp_path):
    """settings key websearch.websearch_url sits between the env var and data/websearch.json."""
    from app.settings import store
    monkeypatch.delenv("EVP_WEBSEARCH_URL", raising=False)
    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    assert store.get("websearch") == {"websearch_url": ""}
    (tmp_path / "websearch.json").write_text(json.dumps({"gateway_url": "https://from-file/mcp"}))
    assert websearch._config_url() == "https://from-file/mcp"
    store.put("websearch", {"websearch_url": "https://from-settings/mcp"})
    assert websearch._config_url() == "https://from-settings/mcp"
    monkeypatch.setenv("EVP_WEBSEARCH_URL", "https://from-env/mcp")
    assert websearch._config_url() == "https://from-env/mcp"


# --- research --------------------------------------------------------------------------------

HITS = {
    "LLM prefill decode": [
        _hit("Prefill vs decode", "https://ex.com/pd",
             "Prefill processes the whole prompt in parallel; decode emits one token per step."),
        _hit("KV cache", "https://ex.com/kv", "Decode reads the KV cache written during prefill.")],
    "大模型 推理 预填充 解码": [
        _hit("Prefill vs decode (dup)", "https://ex.com/pd", "duplicate url"),
        _hit("中文科普", "https://cn.ex/pd", "预填充阶段是计算密集型，解码阶段是访存密集型。")],
    "https://user.ex/paper": [_hit("User paper", "https://user.ex/paper", "DistServe splits P/D.")],
}


def _fake_ask(calls, facts_reply):
    def ask(system, user, max_tokens=8000):
        calls.append((system, user))
        if "plan web research" in system:
            return '```json\n{"queries": ["LLM prefill decode", "大模型 推理 预填充 解码"]}\n```'
        return facts_reply
    return ask


FACTS_REPLY = json.dumps({
    "summary": "Prefill 并行处理提示词，Decode 逐个生成 token。",
    "facts": [
        {"claim": "Prefill 一次并行处理整个提示词。", "source": "r1"},
        {"claim": "Decode 读取 Prefill 写入的 KV cache。", "source": "r2"},
        {"claim": "解码阶段是访存密集型。", "source": "[r3]"},
        {"claim": "没有来源的说法", "source": "r99"},
        {"claim": "", "source": "r1"}],
    "audience": "有编程基础的工程师", "angle": "从 GPU 利用率讲两阶段差异"}, ensure_ascii=False)


def test_research_flow(monkeypatch):
    _install(monkeypatch, FakeGateway(hits=HITS))
    calls = []
    monkeypatch.setattr(llm, "ask", _fake_ask(calls, FACTS_REPLY))
    logs = []
    out = research.research("LLM 推理的 Prefill 和 Decode",
                            "参考 https://user.ex/paper 。", "中文（普通话）", log=logs.append)
    assert out["searched"] is True and out["error"] is None
    assert out["queries"] == ["https://user.ex/paper", "LLM prefill decode", "大模型 推理 预填充 解码"]
    assert [f["id"] for f in out["facts"]] == ["f1", "f2", "f3"]
    assert out["facts"][0] == {"id": "f1", "claim": "Prefill 一次并行处理整个提示词。",
                               "source_url": "https://user.ex/paper", "source_title": "User paper",
                               "published": "2026-06-02"}
    # r1 = user url, r2 = ex.com/pd, r3 = ex.com/kv, r4 = cn.ex/pd (duplicate pd dropped)
    assert [f["source_url"] for f in out["facts"]] == \
        ["https://user.ex/paper", "https://ex.com/pd", "https://ex.com/kv"]
    assert set(out) == {"searched", "error", "queries", "summary", "facts", "audience", "angle"}
    # the facts prompt numbers results, dedupes urls and is told the language
    sys_prompt, user = calls[-1]
    assert "中文（普通话）" in sys_prompt
    assert user.count("https://ex.com/pd") == 1 and "[r4]" in user and "[r5]" not in user
    assert any("facts" in m for m in logs)


def test_research_ids_match_results(monkeypatch):
    _install(monkeypatch, FakeGateway(hits=HITS))
    monkeypatch.setattr(llm, "ask", _fake_ask([], FACTS_REPLY))
    out = research.research("t", "", "中文")
    # queries = 2 model queries; r1=ex.com/pd, r2=ex.com/kv, r3=cn.ex/pd
    assert [f["source_url"] for f in out["facts"]] == \
        ["https://ex.com/pd", "https://ex.com/kv", "https://cn.ex/pd"]
    assert out["facts"][2]["source_title"] == "中文科普"


def test_research_caps_facts(monkeypatch):
    _install(monkeypatch, FakeGateway(hits=HITS))
    many = json.dumps({"summary": "s", "audience": "a", "angle": "g",
                       "facts": [{"claim": f"c{i}", "source": "r1"} for i in range(20)]})
    monkeypatch.setattr(llm, "ask", _fake_ask([], many))
    out = research.research("t", "", "中文")
    assert len(out["facts"]) == 12 and out["facts"][-1]["id"] == "f12"


def test_research_search_down_falls_back(monkeypatch):
    _install(monkeypatch, FakeGateway(fail_call=lambda q: True))
    calls = []
    fallback = json.dumps({"summary": "s", "facts": [{"claim": "Transformer 用注意力机制。"}],
                           "audience": "a", "angle": "g"}, ensure_ascii=False)
    monkeypatch.setattr(llm, "ask", _fake_ask(calls, fallback))
    out = research.research("t", "", "中文")
    assert out["searched"] is False
    assert out["error"].startswith("2/2 条检索失败") and "403" in out["error"]
    assert out["facts"] == [{"id": "f1", "claim": "Transformer 用注意力机制。",
                             "source_url": None, "source_title": None, "published": None}]
    assert "unavailable" in calls[-1][0]


def test_research_partial_failure_keeps_searched(monkeypatch):
    _install(monkeypatch, FakeGateway(hits=HITS, fail_call=lambda q: q.startswith("大模型")))
    monkeypatch.setattr(llm, "ask", _fake_ask([], FACTS_REPLY))
    out = research.research("t", "", "中文")
    assert out["searched"] is True and out["error"].startswith("1/2")
    assert all(f["source_url"] for f in out["facts"])


def test_research_not_configured(monkeypatch, tmp_path):
    monkeypatch.delenv("EVP_WEBSEARCH_URL")
    monkeypatch.setattr(pipeline, "DATA", tmp_path)
    monkeypatch.setattr(llm, "ask", lambda s, u, max_tokens=0: '{"summary": "s", "facts": []}')
    out = research.research("t", "", "中文")
    assert out["searched"] is False and out["error"] == "联网检索未配置" and out["queries"] == []


def test_research_never_raises_on_llm_failure(monkeypatch):
    _install(monkeypatch, FakeGateway(hits=HITS))

    def boom(system, user, max_tokens=0):
        raise RuntimeError("throttled")
    monkeypatch.setattr(llm, "ask", boom)
    out = research.research("LLM prefill decode", "", "中文")
    # planning fell back to the topic, which was searched; the sheet call failed
    assert out["queries"] == ["LLM prefill decode"] and out["searched"] is True
    assert out["facts"] == [] and "整理事实失败" in out["error"]


def test_plan_queries_caps_and_dedupes(monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda s, u, max_tokens=0: json.dumps(
        {"queries": ["a", "A", "b", "c", "d", "e"]}))
    qs = research.plan_queries("t", "see https://x.ex/a.", "中文", max_queries=4)
    assert qs == ["https://x.ex/a", "a", "b", "c"]


def test_setup_write_config(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra" / "websearch"))
    import setup_gateway
    paths = setup_gateway.write_config(URL, [tmp_path / "a", tmp_path / "b"])
    for p in paths:
        assert json.loads(p.read_text())["gateway_url"] == URL
    # the written file is what websearch reads
    assert paths[0].name == "websearch.json"
