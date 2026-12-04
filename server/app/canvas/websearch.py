"""Amazon Bedrock AgentCore Web Search through the AgentCore Gateway `evp-websearch-gw`.

The gateway speaks MCP streamable HTTP (JSON-RPC 2.0 over POST) with IAM inbound auth: every
request is SigV4-signed (service `bedrock-agentcore`) with the default boto3 credentials.
Flow per process: `initialize` once → `tools/list` once (tool name cached, e.g.
`web-search-tool___WebSearch`) → `tools/call` per query. Writes nothing.

Gateway URL lookup: env EVP_WEBSEARCH_URL → settings key `websearch_url` (if the settings
store has one) → data/websearch.json `{"gateway_url": ...}` written by
infra/websearch/setup_gateway.py. Cost: about $7 per 1000 queries.
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime
from itertools import count

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

REGION = "us-east-1"
SERVICE = "bedrock-agentcore"
PROTOCOL = "2025-03-26"


class WebSearchError(RuntimeError):
    """Transport, auth or protocol failure talking to the gateway."""


_lock = threading.Lock()
_ids = count(1)
_state: dict = {}          # {"url", "session", "tool", "params": {query, max}} per gateway url


def _config_url() -> str:
    url = os.environ.get("EVP_WEBSEARCH_URL", "").strip()
    if url:
        return url
    try:
        from ..settings import store
        if "websearch" in store.DEFAULTS:
            url = (store.get("websearch").get("websearch_url") or "").strip()
            if url:
                return url
    except Exception:  # settings are optional for this lookup
        pass
    from .. import pipeline
    try:
        return (json.loads((pipeline.DATA / "websearch.json").read_text())
                .get("gateway_url") or "").strip()
    except (OSError, ValueError):
        return ""


def configured() -> bool:
    """True when a gateway URL is known (does not contact the gateway)."""
    return bool(_config_url())


def _post(url: str, payload: dict, timeout: float, session: str | None = None) -> tuple[dict, dict]:
    """One signed JSON-RPC POST. Returns (response message, lower-cased headers)."""
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    if session:
        headers["Mcp-Session-Id"] = session
    creds = boto3.Session().get_credentials()
    if creds is None:
        raise WebSearchError("没有可用的 AWS 凭证")
    req = AWSRequest(method="POST", url=url, data=body, headers=headers)
    SigV4Auth(creds.get_frozen_credentials(), SERVICE, REGION).add_auth(req)
    r = urllib.request.Request(url, data=body, headers=dict(req.headers.items()), method="POST")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise WebSearchError(f"gateway HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WebSearchError(f"gateway unreachable: {e}") from e
    return _parse_body(raw, hdrs.get("content-type", ""), payload.get("id")), hdrs


def _parse_body(raw: str, ctype: str, want_id) -> dict:
    """A JSON-RPC response from a JSON body or an SSE stream (`data:` lines)."""
    msgs = []
    if "text/event-stream" in ctype or raw.lstrip().startswith(("data:", "event:", "id:")):
        buf: list[str] = []
        for line in raw.splitlines() + [""]:
            if line.startswith("data:"):
                buf.append(line[5:].lstrip())
            elif not line.strip() and buf:
                try:
                    msgs.append(json.loads("\n".join(buf)))
                except ValueError:
                    pass
                buf = []
    else:
        try:
            m = json.loads(raw)
        except ValueError as e:
            raise WebSearchError(f"gateway returned non-JSON: {raw[:200]}") from e
        msgs = m if isinstance(m, list) else [m]
    for m in msgs:
        if isinstance(m, dict) and m.get("id") == want_id and ("result" in m or "error" in m):
            if "error" in m:
                err = m["error"] or {}
                raise WebSearchError(f"JSON-RPC error {err.get('code')}: {err.get('message')}")
            return m["result"]
    raise WebSearchError(f"no JSON-RPC response for id {want_id}: {raw[:200]}")


def _rpc(url: str, method: str, params: dict, timeout: float, session=None):
    return _post(url, {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params},
                 timeout, session)


def _pick_params(schema: dict) -> dict:
    """Names of the query / max-results arguments from the tool's input schema."""
    props = (schema or {}).get("properties") or {}
    q = next((k for k in ("query", "q", "searchQuery") if k in props), None)
    if q is None:
        q = next((k for k, v in props.items() if (v or {}).get("type") == "string"), "query")
    mx = next((k for k in props if re.fullmatch(r"(?i)max_?results|count|limit|num_?results", k)),
              None)
    return {"query": q, "max": mx}


def _session(url: str, timeout: float) -> dict:
    """initialize + tools/list once per gateway url; cached."""
    with _lock:
        st = _state.get(url)
        if st:
            return st
        res, hdrs = _rpc(url, "initialize", {
            "protocolVersion": PROTOCOL, "capabilities": {},
            "clientInfo": {"name": "explainer-video-platform", "version": "1"}}, timeout)
        sid = hdrs.get("mcp-session-id")
        try:  # notification: no response body expected; failures here are harmless
            _post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout, sid)
        except WebSearchError:
            pass
        tools, _ = _rpc(url, "tools/list", {}, timeout, sid)
        tools = tools.get("tools") or []
        tool = next((t for t in tools if re.search(r"(?i)websearch$|web_search$", t["name"])), None)
        tool = tool or next((t for t in tools if "search" in t["name"].lower()), None)
        if tool is None:
            raise WebSearchError(f"gateway has no web search tool: {[t['name'] for t in tools]}")
        st = {"session": sid, "tool": tool["name"], "params": _pick_params(tool.get("inputSchema"))}
        _state[url] = st
        return st


_DATE_FMTS = ("%I:%M%p, %A, %B %d %Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%B %d %Y", "%b %d %Y")


def _date(s) -> str | None:
    """ISO date (YYYY-MM-DD) from the connector's publishedDate, else the raw string or None.

    Seen format: '05:00PM, Tuesday, June 02 2026, PDT'."""
    if not s:
        return None
    s = str(s).strip()
    if s.lower() in ("unknown", "none", "null", "n/a", "-"):
        return None
    m = re.match(r"\d{4}-\d{2}-\d{2}", s)
    if m:
        return m.group(0)
    core = re.sub(r",\s*[A-Z]{2,5}$", "", s)  # drop a trailing time zone
    for f in _DATE_FMTS:
        try:
            return datetime.strptime(core, f).date().isoformat()
        except ValueError:
            pass
    return s


def parse_result(result: dict) -> list[dict]:
    """Rows [{title, url, published, text}] from a tools/call result."""
    if result.get("isError"):
        msg = " ".join(c.get("text", "") for c in result.get("content") or [])
        raise WebSearchError(f"web search tool error: {msg[:300]}")
    rows = []
    for c in result.get("content") or []:
        if c.get("type") != "text":
            continue
        try:
            data = json.loads(c.get("text") or "")
        except ValueError:
            continue
        for r in (data.get("results") if isinstance(data, dict) else None) or []:
            rows.append({"title": r.get("title"), "url": r.get("url"),
                         "published": _date(r.get("publishedDate")),
                         "text": (r.get("text") or "").strip()})
    return rows


def search(query: str, max_results: int = 5, timeout: float = 30) -> list[dict]:
    """Web search rows [{title, url, published, text}]; knowledge-graph rows have null title/url.

    Raises WebSearchError on transport/auth/protocol failure or when not configured."""
    url = _config_url()
    if not url:
        raise WebSearchError("联网检索未配置（运行 infra/websearch/setup_gateway.py）")
    st = _session(url, timeout)
    args = {st["params"]["query"]: query}
    if st["params"]["max"]:
        args[st["params"]["max"]] = max(1, min(int(max_results), 25))
    try:
        res, _ = _rpc(url, "tools/call", {"name": st["tool"], "arguments": args}, timeout,
                      st["session"])
    except WebSearchError:
        with _lock:  # a stale session/tool name: rediscover next time
            _state.pop(url, None)
        raise
    return parse_result(res)[:max_results]


def reset() -> None:
    """Forget cached sessions and tool names (tests, gateway re-creation)."""
    with _lock:
        _state.clear()
