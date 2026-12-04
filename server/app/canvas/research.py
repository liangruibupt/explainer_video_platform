"""Research step: understand the request, search the web, keep only supported facts.

One Opus call writes up to `max_queries` search queries from topic + brief (URLs in the brief
are searched too) → `websearch.search` runs them in parallel → one Opus call keeps only the
claims a search result supports and cites that result. Returns the facts.json object
(contract §5); writes nothing (the pipeline writes research/facts.json).

Search failure never raises: the result has searched=False, error set, and facts from the
model's own knowledge with source_url=None.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor

from .. import llm
from . import websearch

MAX_FACTS = 12
RESULTS_PER_QUERY = 5
TEXT_CHARS = 1200          # per search result sent to the model
MAX_RESULTS = 24           # search results sent to the model in total
URL_RE = re.compile(r"https?://[^\s<>\"'）)】\]]+")

QUERY_SYSTEM = """You plan web research for a short explainer video.
Given the topic and the user's brief, write search queries that find the facts the video needs:
definitions, how it works, key numbers, recent developments, authoritative sources.
Rules:
- At most {n} queries, each a short search-engine query (not a question to a person).
- Mix languages when useful: an English query usually finds better technical sources; add a
  query in the narration language when local sources matter.
- If the topic depends on recent events, include the year or "latest".
Return ONLY a JSON object: {{"queries": ["...", ...]}}"""

FACTS_SYSTEM = """You turn web search results into a fact sheet for an explainer video.
Write summary, claims, audience and angle in {language}.
Rules:
- Keep only claims that a search result below directly supports, and cite it by its id
  ("r3"). Never cite a result that does not state the claim. Do not invent numbers.
- At most {max_facts} facts, the most useful for the video first. One checkable sentence each.
- Prefer primary/official sources and recent results when sources disagree.
- Ignore results that are off-topic, ads or spam.
Return ONLY a JSON object:
{{"summary": "2-3 sentences: the key points and the background the audience needs",
  "facts": [{{"claim": "...", "source": "r1"}}],
  "audience": "who the video is for and how deep to go",
  "angle": "the suggested angle for the explanation"}}"""

FALLBACK_SYSTEM = """Web search is unavailable. Write a fact sheet for an explainer video from
your own knowledge. Write everything in {language}. Only well-established facts you are sure
of; no fresh numbers or recent events. At most {max_facts} facts.
Return ONLY a JSON object:
{{"summary": "2-3 sentences", "facts": [{{"claim": "..."}}],
  "audience": "...", "angle": "..."}}"""


def _say(log, msg: str) -> None:
    if log:
        log(msg)


def _json_obj(text: str) -> dict:
    """The first JSON object in a model reply (tolerates ``` fences and prose around it)."""
    t = re.sub(r"^```[a-zA-Z]*\n|\n```\s*$", "", (text or "").strip())
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("no JSON object in model reply")
    return json.loads(t[i: j + 1])


def _request(topic: str, brief: str, language: str) -> str:
    s = f"Topic: {topic}\nNarration language: {language}"
    if brief.strip():
        s += f"\n\nBrief from the user:\n{brief.strip()[:6000]}"
    return s


def plan_queries(topic: str, brief: str, language: str, max_queries: int = 4, log=None,
                 effort: str | None = None) -> list[str]:
    """Search queries: URLs found in the brief first, then up to max_queries from Opus.

    A failed planning call falls back to the topic itself."""
    urls = list(dict.fromkeys(u.rstrip(".,;:，。；") for u in URL_RE.findall(brief or "")))[:3]
    qs: list[str] = []
    try:
        reply = llm.ask(QUERY_SYSTEM.format(n=max_queries), _request(topic, brief, language),
                        max_tokens=800, **llm.effort_kw(effort))
        qs = [str(q).strip() for q in _json_obj(reply).get("queries") or [] if str(q).strip()]
    except Exception as e:
        _say(log, f"research: query planning failed ({e}); searching the topic")
    if not qs:
        qs = [topic.strip()] if topic.strip() else []
    out, seen = [], set()
    for q in urls + qs[:max_queries]:
        q = q[:300]
        if q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def run_searches(queries: list[str], log=None) -> tuple[list[dict], list[str]]:
    """(results numbered r1.., error strings). Parallel; duplicate urls are kept once."""
    def one(q):
        try:
            return q, websearch.search(q, max_results=RESULTS_PER_QUERY), None
        except Exception as e:  # WebSearchError or anything unexpected in transport
            return q, [], f"{q}: {e}"

    results, errors, seen = [], [], set()
    with ThreadPoolExecutor(max_workers=max(1, min(len(queries), 4))) as ex:
        for q, rows, err in ex.map(one, queries):
            if err:
                errors.append(err)
                _say(log, f"research: search failed: {err}")
                continue
            _say(log, f"research: {len(rows)} results for {q!r}")
            for r in rows:
                text = (r.get("text") or "").strip()
                key = r.get("url") or text[:200]
                if not text or key in seen:
                    continue
                seen.add(key)
                results.append({**r, "query": q})
    results = results[:MAX_RESULTS]
    for i, r in enumerate(results, 1):
        r["id"] = f"r{i}"
    return results, errors


def _results_block(results: list[dict]) -> str:
    parts = []
    for r in results:
        head = f"[{r['id']}] {r.get('title') or '(knowledge graph)'}"
        if r.get("url"):
            head += f"\nurl: {r['url']}"
        if r.get("published"):
            head += f"\npublished: {r['published']}"
        parts.append(f"{head}\n{r['text'][:TEXT_CHARS]}")
    return "\n\n".join(parts)


def _clean(s, n: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def _sheet(obj: dict, results: list[dict] | None) -> tuple[str, list[dict], str, str]:
    """(summary, facts, audience, angle) normalised. With results, a fact must cite one."""
    by_id = {r["id"]: r for r in results or []}
    facts = []
    for f in obj.get("facts") or []:
        if not isinstance(f, dict):
            continue
        claim = _clean(f.get("claim"), 400)
        if not claim:
            continue
        if results is None:
            facts.append({"claim": claim, "source_url": None, "source_title": None,
                          "published": None})
            continue
        src = str(f.get("source") or "").strip().strip("[]")
        r = by_id.get(src)
        if r is None:  # unsupported claim: dropped by contract
            continue
        facts.append({"claim": claim, "source_url": r.get("url"),
                      "source_title": r.get("title"), "published": r.get("published")})
    facts = [{"id": f"f{i}", **f} for i, f in enumerate(facts[:MAX_FACTS], 1)]
    return (_clean(obj.get("summary"), 800), facts, _clean(obj.get("audience"), 400),
            _clean(obj.get("angle"), 400))


def research(topic: str, brief: str, language: str, log=None, *, max_queries: int = 4,
             effort: str | None = None) -> dict:
    """The facts.json object (contract §5). Never raises for search failures. effort: Bedrock
    output_config.effort of both Opus calls (fast mode: "low"); None = model default."""
    out = {"searched": False, "error": None, "queries": [], "summary": "", "facts": [],
           "audience": "", "angle": ""}
    results: list[dict] = []
    if not websearch.configured():
        out["error"] = "联网检索未配置"
        _say(log, "research: web search not configured")
    else:
        queries = plan_queries(topic, brief, language, max_queries, log, effort=effort)
        out["queries"] = queries
        results, errors = run_searches(queries, log)
        out["searched"] = bool(results)
        if errors:
            out["error"] = f"{len(errors)}/{len(queries)} 条检索失败：{errors[0][:300]}"
        elif not results:
            out["error"] = "检索没有返回结果"

    req = _request(topic, brief, language)
    try:
        if results:
            reply = llm.ask(FACTS_SYSTEM.format(language=language, max_facts=MAX_FACTS),
                            f"{req}\n\nSearch results:\n\n{_results_block(results)}",
                            max_tokens=4000, **llm.effort_kw(effort))
            summary, facts, audience, angle = _sheet(_json_obj(reply), results)
        else:
            reply = llm.ask(FALLBACK_SYSTEM.format(language=language, max_facts=MAX_FACTS),
                            req, max_tokens=3000, **llm.effort_kw(effort))
            summary, facts, audience, angle = _sheet(_json_obj(reply), None)
    except Exception as e:
        _say(log, f"research: fact sheet failed: {e}")
        msg = f"整理事实失败：{str(e)[:300]}"
        out["error"] = f"{out['error']}；{msg}" if out["error"] else msg
        return out
    out.update(summary=summary, facts=facts, audience=audience, angle=angle)
    _say(log, f"research: {len(facts)} facts (searched={out['searched']})")
    return out
