"""Scene sub-agents (docs/CANVAS_AGENTS_CONTRACT.md §8.1): grouping, the tool-use loop with a
scripted (mocked) model, revise, run_workers isolation, and one real render through the
render_stills tool."""
import copy
import json
from pathlib import Path

import pytest

from app import llm
from app.canvas import page, workers
from app.canvas.workers import SceneWorker, WorkContext, plan_groups, run_workers

KIT = ("function makeKit(T){ return { beat(w){ const b=(T.sceneBeats||[]).find(x=>x.word===w);"
       " return b?b.frame:null; }, enter(f){ return Math.min(1,f/12); } }; }")
GOOD = ("function draw(ctx, f, n, W, H, T){ ctx.globalAlpha=T.k.enter(f); ctx.fillStyle=T.accent;"
        " ctx.fillRect(W*0.1,H*0.3,W*0.8*(f+1)/n,H*0.2); }")
GOOD2 = GOOD.replace("H*0.3", "H*0.25")
THROWS = "function draw(ctx, f, n, W, H, T){ if (f > 5) throw new Error('boom'); }"
BANNED = "function draw(ctx, f, n, W, H, T){ const r = Math.random(); }"
SCENES = [{"id": "a", "title": "A", "narration": "甲", "visual": "x"},
          {"id": "b", "title": "B", "narration": "乙", "visual": "y"},
          {"id": "c", "title": "C", "narration": "丙", "visual": "z"}]


def make_ctx(tmp_path, scenes=SCENES, frames=None, w=320, h=180):
    return WorkContext(d=tmp_path, scenes=scenes, frames=frames or [40] * len(scenes),
                       width=w, height=h,
                       beats=[{"scene": "a", "word": "甲", "cue": "bar", "frame": 3, "t": 0.1}],
                       facts={"facts": [{"id": "f1", "claim": "claim one"}]},
                       style={"theme": {"accent": "#ff0000"}}, kit_js=KIT)


def use(name, **inp):
    use.n = getattr(use, "n", 0) + 1
    return {"toolUse": {"toolUseId": f"tu{use.n}", "name": name, "input": inp}}


class Script:
    """Fake converse_tools: returns scripted assistant turns and records what it was sent."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def __call__(self, system, messages, tools, max_tokens=12000, cache=True):
        self.calls.append({"system": system, "messages": copy.deepcopy(messages), "tools": tools})
        t = self.turns.pop(0) if self.turns else [{"text": "done"}]
        if isinstance(t, Exception):
            raise t
        stop = "tool_use" if any("toolUse" in b for b in t) else "end_turn"
        return {"message": {"role": "assistant", "content": t}, "stopReason": stop,
                "usage": {"inputTokens": 10, "outputTokens": 5}}


@pytest.fixture
def fake_render(monkeypatch, tmp_path):
    """Fast stand-in for page.render_stills: reads the code out of the page and reports a
    draw() error when it contains 'throw'."""
    from PIL import Image
    png = tmp_path / "blank.png"
    Image.new("RGB", (32, 18), "#123456").save(png)
    calls = []

    def fake(pg, frames, out_dir, w, h, prefix="f"):
        html = Path(pg).read_text()
        calls.append(prefix)
        errs = [{"scene": "?", "frame": fr, "f": fr, "error": "boom"} for fr in frames
                if "'boom'" in html and fr > 5]
        return [png for _ in frames], errs
    monkeypatch.setattr(page, "render_stills", fake)
    return calls


def tool_results(msg):
    return [b["toolResult"] for b in msg["content"] if "toolResult" in b]


# ---------------------------------------------------------------- plan_groups

def sc(n):
    return [{"id": f"s{i}"} for i in range(n)]


def test_plan_groups_edge_cases():
    assert plan_groups(sc(1), [90], "zz") == [[0]]
    assert plan_groups(sc(1), [90], "s0") == []
    assert plan_groups(sc(2), [90, 90], "s0") == [[1]]           # one leftover -> group of 1
    assert plan_groups(sc(3), [90] * 3, "s1") == [[0, 2]]        # sample in between
    assert plan_groups(sc(3), [90] * 3, "none") == [[0, 1, 2]]


def test_plan_groups_contiguous_balanced_excludes_sample():
    frames = [60, 300, 300, 90, 90, 90, 200, 60]
    gs = plan_groups(sc(8), frames, "s3")
    flat = [i for g in gs for i in g]
    assert flat == [0, 1, 2, 4, 5, 6, 7]                         # order kept, sample gone
    assert all(2 <= len(g) <= 3 for g in gs)
    tot = [sum(frames[i] for i in g) for g in gs]
    assert gs == [[0, 1], [2, 4], [5, 6, 7]] and tot == [360, 390, 350]  # optimum: 390
    for n in range(4, 15):
        gs = plan_groups(sc(n), [100] * n, "s0")
        assert [i for g in gs for i in g] == list(range(1, n))
        assert all(2 <= len(g) <= 3 for g in gs)


def test_plan_groups_long_video_dp():
    n = 40
    gs = plan_groups(sc(n), [90] * n, "s5")
    assert [i for g in gs for i in g] == [i for i in range(n) if i != 5]
    assert all(2 <= len(g) <= 3 for g in gs)


# ---------------------------------------------------------------- worker loop

def test_check_render_submit(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)
    s = Script([[use("check_code", scene_id="a", code=GOOD),
                 use("render_stills", scene_id="b", code=GOOD2, at=[0.2, 0.9])],
                [use("render_stills", scene_id="a", code=GOOD, at=[0.5])],
                [use("submit", scene_id="a"), use("submit", scene_id="b", code=GOOD2)]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 1, [0, 1], "function draw(ctx, f, n, W, H, T){ /*REF*/ }")
    out = w.run()
    assert out == {"a": GOOD, "b": GOOD2}
    assert w.turns == 3 and w.tool_calls == 5 and w.status == "done"
    # system prompt carries style, kit, reference code, storyboard; brief carries beats+facts
    first = s.calls[0]
    assert "/*REF*/" in first["system"] and "makeKit" in first["system"]
    assert "[c] C" in first["system"] and "<- yours" in first["system"]
    brief = first["messages"][0]["content"][0]["text"]
    assert '"word": "甲"' in brief and '"frame": 3' in brief and "claim one" not in brief
    assert {t["name"] for t in first["tools"]} == {"check_code", "render_stills", "submit"}
    # render result = text + jpeg image blocks + errors text
    rr = tool_results(s.calls[1]["messages"][-1])
    assert rr[0]["content"][0]["json"]["ok"] is True
    imgs = [b for b in rr[1]["content"] if "image" in b]
    assert len(imgs) == 2 and imgs[0]["image"]["format"] == "jpeg"
    assert "draw() errors: none" in rr[1]["content"][-1]["text"]
    assert (tmp_path / "scenes_code" / "a.js").read_text() == GOOD
    rep = json.loads((tmp_path / "agents" / "g1.json").read_text())
    assert rep["group"] == ["a", "b"] and rep["turns"] == 3 and rep["rounds"] == 1
    assert rep["scenes"]["a"] == {"status": "accepted", "fallback": False, "problems": []}
    assert rep["log"] and not list((tmp_path / ".pages").glob("*.html"))  # scratch pages removed


def test_facts_claims_in_brief(tmp_path, monkeypatch, fake_render):
    scenes = [dict(SCENES[0], facts=["f1"]), SCENES[1]]
    s = Script([[{"text": "hi"}]])
    monkeypatch.setattr(llm, "converse_tools", s)
    SceneWorker(make_ctx(tmp_path, scenes), 0, [0], "").run()
    assert "claim one" in s.calls[0]["messages"][0]["content"][0]["text"]


def test_rejected_submit_then_fixed(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)
    s = Script([[use("submit", scene_id="a", code=BANNED)],
                [use("submit", scene_id="a", code=THROWS)],
                [use("submit", scene_id="a", code=GOOD)]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 0, [0], "")
    assert w.run() == {"a": GOOD}
    r1 = tool_results(s.calls[1]["messages"][-1])[0]
    assert r1["status"] == "error" and any("Math.random" in p for p in r1["content"][0]["json"]["problems"])
    r2 = tool_results(s.calls[2]["messages"][-1])[0]
    assert r2["status"] == "error" and "boom" in json.dumps(r2["content"])
    assert fake_render == ["a_submit", "a_submit"]       # submit renders unrendered code itself


def test_budget_exhausted_keeps_best_checked(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)
    turns = [[use("render_stills", scene_id="a", code=GOOD)],
             [use("render_stills", scene_id="a", code=THROWS)],
             [use("check_code", scene_id="b", code=GOOD2)]]
    turns += [[use("check_code", scene_id="b", code=BANNED)]] * 20
    s = Script(turns)
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 0, [0, 1, 2], "")
    out = w.run()
    assert w.turns == workers.RUN_TURNS and w.status == "budget"
    assert out == {"a": GOOD, "b": GOOD2, "c": None}  # clean render > later erroring render
    rep = json.loads((tmp_path / "agents" / "g0.json").read_text())
    assert rep["scenes"]["a"]["status"] == "unsubmitted"
    assert rep["scenes"]["c"] == {"status": "fallback", "fallback": True, "problems": []}
    assert not (tmp_path / "scenes_code" / "c.js").exists()
    # the "2 turns left" nudge was sent
    assert any("只剩 2 轮" in json.dumps(c["messages"], ensure_ascii=False, default=str)
               for c in s.calls)


def test_render_cap_and_unknown_scene(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)
    turns = [[use("render_stills", scene_id="a", code=GOOD)] for _ in range(5)]
    turns.append([use("submit", scene_id="zz", code=GOOD), use("submit", scene_id="a")])
    s = Script(turns)
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 0, [0], "")
    w.run()
    fifth = tool_results(s.calls[5]["messages"][-1])[0]
    assert fifth["status"] == "error" and "render limit" in fifth["content"][0]["text"]
    assert len(fake_render) == workers.RENDERS_PER_SCENE
    # only the 2 newest render results keep their images
    msgs = s.calls[5]["messages"]
    with_img = [m for m in msgs if m["role"] == "user" and any(
        "image" in x for tr in tool_results(m) for x in tr["content"])]
    assert len(with_img) == workers.KEEP_IMAGE_RESULTS
    assert w.codes == {"a": GOOD}


def test_model_stops_early_gets_nudged(tmp_path, monkeypatch, fake_render):
    s = Script([[{"text": "I think I'm done"}], [use("submit", scene_id="a", code=GOOD)]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(make_ctx(tmp_path), 0, [0], "")
    assert w.run() == {"a": GOOD}
    last = s.calls[1]["messages"][-1]
    assert last["role"] == "user" and "还没有通过 submit" in last["content"][0]["text"]


def test_exception_marks_fallback_and_others_survive(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)

    def conv(system, messages, tools, max_tokens=12000, cache=True):
        text = messages[0]["content"][0]["text"]
        if "Your scenes (write one draw() each): a" in text:
            raise RuntimeError("throttled")
        sid = "c" if ": c" in text else "b"
        return {"message": {"role": "assistant", "content": [
            {"toolUse": {"toolUseId": "x" + str(len(messages)), "name": "submit",
                         "input": {"scene_id": sid, "code": GOOD}}}]},
                "stopReason": "tool_use", "usage": {}}
    monkeypatch.setattr(llm, "converse_tools", conv)
    logs = []
    codes, ws = run_workers(ctx, [[0], [1], [2]], "", log=logs.append)
    assert codes == {"a": None, "b": GOOD, "c": GOOD}
    assert ws[0].status == "error" and "throttled" in ws[0].error
    rep = json.loads((tmp_path / "agents" / "g0.json").read_text())
    assert rep["scenes"]["a"]["fallback"] is True and rep["status"] == "error"
    assert any("回退标题卡" in x for x in logs)


def test_crash_outside_loop_is_contained(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path)
    monkeypatch.setattr(SceneWorker, "_system", lambda self: 1 / 0)
    codes, ws = run_workers(ctx, [[0, 1]], "")
    assert codes == {"a": None, "b": None} and ws[0].status == "error"
    assert json.loads((tmp_path / "agents" / "g0.json").read_text())["scenes"]["b"]["fallback"]


def test_revise_continues_same_conversation(tmp_path, monkeypatch, fake_render):
    ctx = make_ctx(tmp_path)
    s = Script([[use("submit", scene_id="a", code=GOOD), use("submit", scene_id="b", code=GOOD)],
                [use("render_stills", scene_id="b", code=GOOD2)],
                [use("submit", scene_id="b")]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 2, [0, 1], "")
    w.run()
    n_before = len(w.messages)
    out = w.revise([{"scene": "b", "severity": "error", "kind": "overlap",
                     "detail": "标签重叠", "fix": "下移"},
                    {"scene": "zz", "severity": "error", "kind": "x", "detail": "", "fix": ""}])
    assert out == {"a": GOOD, "b": GOOD2}
    sent = s.calls[1]["messages"]
    assert len(sent) == n_before and sent[0] == s.calls[0]["messages"][0]   # same history
    last = sent[-1]
    assert last["role"] == "user" and "toolResult" in last["content"][0]   # merged, alternating
    assert "标签重叠" in last["content"][-1]["text"]
    rep = json.loads((tmp_path / "agents" / "g2.json").read_text())
    assert rep["rounds"] == 2 and rep["turns"] == 3
    assert rep["scenes"]["b"]["status"] == "revised" and rep["scenes"]["a"]["status"] == "accepted"
    assert (tmp_path / "scenes_code" / "b.js").read_text() == GOOD2


def test_revise_without_resubmit_keeps_old_code_and_budget(tmp_path, monkeypatch, fake_render):
    s = Script([[use("submit", scene_id="a", code=GOOD)]]
               + [[use("check_code", scene_id="a", code=GOOD2)]] * 10)
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(make_ctx(tmp_path), 0, [0], "")
    w.run()
    assert w.revise([{"scene": "a", "detail": "x"}]) == {"a": GOOD}
    assert w.turns == 1 + workers.REVISE_TURNS
    assert w.scene_status["a"] == "unchanged"
    assert w.revise([]) == {"a": GOOD} and w.turns == 1 + workers.REVISE_TURNS


def test_revise_on_fresh_worker_starts_from_code_on_disk(tmp_path, monkeypatch, fake_render):
    """The pipeline creates a one-scene worker for the design sample and only calls revise():
    the model sees the current code, and an unsubmitted revision keeps it (no fallback)."""
    (tmp_path / "scenes_code").mkdir()
    (tmp_path / "scenes_code" / "b.js").write_text(GOOD)
    s = Script([[use("check_code", scene_id="b", code=GOOD2)]] * 10)
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(make_ctx(tmp_path), 3, [1], GOOD)
    out = w.revise([{"scene": "b", "severity": "error", "kind": "clipped", "detail": "标题出界"}])
    assert out == {"b": GOOD}
    first = s.calls[0]["messages"][0]["content"]
    assert "Current code of b" in first[0]["text"] and GOOD in first[0]["text"]
    assert "标题出界" in first[-1]["text"] and len(s.calls[0]["messages"]) == 1
    rep = json.loads((tmp_path / "agents" / "g3.json").read_text())
    assert rep["scenes"]["b"]["fallback"] is False and rep["scenes"]["b"]["status"] == "unchanged"
    assert (tmp_path / "scenes_code" / "b.js").read_text() == GOOD
    # a resubmitted revision on a fresh worker is taken
    s2 = Script([[use("render_stills", scene_id="b", code=GOOD2)], [use("submit", scene_id="b")]])
    monkeypatch.setattr(llm, "converse_tools", s2)
    w2 = SceneWorker(make_ctx(tmp_path), 4, [1], GOOD)
    assert w2.revise([{"scene": "b", "detail": "x"}]) == {"b": GOOD2}


def test_cut_off_turn_is_survived_with_a_nudge(tmp_path, monkeypatch, fake_render):
    """A reply that hits max_tokens is lost; the worker asks for smaller turns and goes on
    (it used to end the whole worker with every scene as a fallback)."""
    s = Script([llm.CutOff("model output was cut off at 32000 tokens"),
                [use("submit", scene_id="a", code=GOOD)]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(make_ctx(tmp_path), 0, [0], "")
    assert w.run() == {"a": GOOD}
    assert w.status == "done" and w.cutoffs == 1 and w.turns == 2
    nudge = s.calls[1]["messages"][-1]["content"][-1]["text"]
    assert nudge == workers.CUT_NUDGE and len(s.calls[1]["messages"]) == 1
    assert json.loads((tmp_path / "agents" / "g0.json").read_text())["cutoffs"] == 1


def test_system_prompt_quotes_kit_api_and_page_uses_design(tmp_path):
    """The worker prompt lists the real kit API (style.json kit_api, else design.REQUIRED_API)
    and ctx.page() builds pages with the style + kit that make_design put on the context."""
    from app.canvas import design
    ctx = make_ctx(tmp_path)
    ctx.style = {"theme": {"accent": "#ff0000"},
                 "kit_api": [{"name": "tokenChip", "sig": "tokenChip(ctx, x, y, text, opts)",
                              "desc": "one token"}]}
    sysp = SceneWorker(ctx, 0, [0], GOOD)._system()
    assert "- tokenChip(ctx, x, y, text, opts): one token" in sysp
    assert '"kit_api"' not in sysp                    # listed once, not again inside style.json
    ctx.style = {"theme": {}}
    sysp = SceneWorker(ctx, 0, [0], GOOD)._system()
    for a in design.REQUIRED_API:
        assert a["sig"] in sysp
    assert "beatAt(word, fallback) -> frame" in sysp and "wrap(ctx, text, maxW) -> [lines]" in sysp
    ctx.kit_js = KIT.replace("enter(f)", "marker123(){}, enter(f)")
    ctx.style = {"theme": {"accent": "#00ff00"}, "type": {"title": 0.07}}
    html = Path(ctx.page(["a"], {"a": GOOD})).read_text()
    assert "marker123" in html and "#00ff00" in html and '"title": 0.07' in html.replace(":0.07", ": 0.07")


def test_run_workers_returns_workers_in_group_order(tmp_path, monkeypatch, fake_render):
    import time as _t

    def conv(system, messages, tools, max_tokens=12000, cache=True):
        text = messages[0]["content"][0]["text"]
        sid = "a" if "each): a" in text else ("b" if "each): b" in text else "c")
        if sid == "a":
            _t.sleep(0.3)  # the first group finishes last
        return {"message": {"role": "assistant", "content": [
            {"toolUse": {"toolUseId": "x" + sid, "name": "submit",
                         "input": {"scene_id": sid, "code": GOOD}}}]},
                "stopReason": "tool_use", "usage": {}}
    monkeypatch.setattr(llm, "converse_tools", conv)
    groups = [[0], [1], [2]]
    codes, ws = run_workers(make_ctx(tmp_path), groups, "")
    assert [w.idx for w in ws] == groups and [w.k for w in ws] == [0, 1, 2]
    assert list(codes) == ["a", "b", "c"]


# ---------------------------------------------------------------- real render

def test_render_stills_tool_real_chromium(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path, frames=[30, 30, 30])
    s = Script([[use("render_stills", scene_id="a", code=GOOD, at=[0.0, 0.5, 1.0]),
                 use("render_stills", scene_id="b", code=THROWS, at=[0.1, 0.9]),
                 use("render_stills", scene_id="c", code="function draw(ctx, f, n, W, H, T){ if( }")],
                [use("submit", scene_id="a"), use("submit", scene_id="b")]])
    monkeypatch.setattr(llm, "converse_tools", s)
    w = SceneWorker(ctx, 0, [0, 1, 2], "")
    w.run()
    rr = tool_results(s.calls[1]["messages"][-1])
    a, b, c = rr
    assert a["status"] == "success"
    assert [x["text"] for x in a["content"] if "text" in x][:3] == [
        "a p=0.00 f=0/30", "a p=0.50 f=14/30", "a p=1.00 f=29/30"]
    jpg = [x["image"]["source"]["bytes"] for x in a["content"] if "image" in x]
    assert len(jpg) == 3 and all(j[:2] == b"\xff\xd8" for j in jpg)
    from io import BytesIO

    from PIL import Image
    im = Image.open(BytesIO(jpg[2]))
    assert im.size == (320, 180)
    r, g, bl = im.getpixel((160, 70))          # the red bar at the scene's end
    assert r > 200 and g < 60 and bl < 60
    assert "boom" in b["content"][-1]["text"]  # f=26 throws
    assert c["status"] == "error" and "syntax error" in json.dumps(c["content"])
    sub = tool_results(s.calls[2]["messages"][-1])
    assert sub[0]["status"] == "success" and sub[1]["status"] == "error"  # b still throws
    assert w.codes["a"] == GOOD and w.scene_status["a"] == "accepted"
    assert w.scene_status["b"] == "unsubmitted" and w.codes["c"] is None
    assert len(list((tmp_path / "stills" / "g0").glob("a_r1_*.png"))) == 3
