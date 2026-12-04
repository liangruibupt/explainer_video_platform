"""Fast mode (docs/CANVAS_MODES_CONTRACT.md §4). Bedrock is mocked (app.llm.ask / ask_images);
the review stills and the rewrite acceptance renders are real (page.render_stills, Chromium),
against the design kit in docs/media/canvas-agents/."""
import json
import threading
import time
from pathlib import Path

import pytest

from app import llm
from app.canvas import fast, presets, review
from app.canvas.workers import WorkContext

MEDIA = Path(__file__).resolve().parents[2] / "docs" / "media" / "canvas-agents"
KIT = (MEDIA / "design_kit.js").read_text()
STYLE = json.loads((MEDIA / "design_style.json").read_text())

SCENES = [{"id": f"s{i}", "title": f"第{i}段标题", "narration": f"第{i}段的旁白，讲到关键词{i}。",
           "visual": f"第{i}段画面", "layout_hint": "diagram",
           "beats": [{"word": f"关键词{i}", "cue": f"亮起第{i}个方块"}], "facts": ["f1"]}
          for i in range(6)]
FRAMES = [40, 50, 40, 45, 40, 40]
BEATS = [{"scene": f"s{i}", "word": f"关键词{i}", "cue": f"亮起第{i}个方块", "frame": 20 + i,
          "t": 1.0} for i in range(6)]
FACTS = {"facts": [{"id": "f1", "claim": "事实一：区块头包含前一区块的哈希"},
                   {"id": "f2", "claim": "没被引用的事实"}]}


def good(sid, color="T.accent"):
    return ("function draw(ctx, f, n, W, H, T) { const k = T.k; ctx.globalAlpha = k.exit(f, n);"
            f" k.title(ctx, '标题 {sid}', {{f}});"
            f" ctx.fillStyle = {color}; ctx.fillRect(W*0.1, H*0.3, W*0.6*(f+1)/n, H*0.3);"
            " k.label(ctx, '标签', W*0.1, H*0.7, {}); }")


BROKEN = "function draw(ctx, f, n, W, H, T) { ctx.fillRect(Math.random()*W, 0, 9, 9); }"
THROWS = "function draw(ctx, f, n, W, H, T) { T.k.noSuchHelper(ctx); }"


@pytest.fixture(autouse=True)
def _plain_calls(monkeypatch):
    """Route scene calls through the mocked llm.ask / llm.ask_images (no effort field)."""
    monkeypatch.setattr(fast, "EFFORT", "")


def _ctx(tmp_path, **kw):
    return WorkContext(d=tmp_path, scenes=[dict(s) for s in SCENES], frames=list(FRAMES),
                       width=320, height=180, beats=list(BEATS), facts=FACTS,
                       style=dict(STYLE), kit_js=KIT, **kw)


def _sid(user):
    return user.split("Write the draw() of scene ")[-1].split(" now")[0].strip()


# ---------------------------------------------------------------- prompts

def test_system_prompt_has_contract_style_kit(tmp_path):
    s = fast.system_prompt(_ctx(tmp_path))
    assert "## draw() contract" in s and "T.k.beatAt(word, fallbackFrame)" in s
    assert "Tools and workflow" not in s and "render_stills" not in s
    assert "reference scene's look" not in s
    assert KIT in s
    assert "- tokenChip(" in s or "tokenChip" in s.split("## kit.js")[0]
    assert '"kit_api"' not in s.split("## Kit API")[0]  # kit_api is listed, not dumped twice
    assert '"caption_bottom": 0.16' in s


def test_scene_brief_beats_facts_neighbours(tmp_path):
    ctx = _ctx(tmp_path)
    b = fast.scene_brief(ctx, 2)
    assert "第1段标题" in b and "第3段标题" in b
    assert '"frame": 22' in b and "亮起第2个方块" in b
    assert "事实一" in b and "没被引用" not in b
    assert '"frames": 40' in b and "scene 3 of 6" in b
    assert "first scene" in fast.scene_brief(ctx, 0) and "last scene" in fast.scene_brief(ctx, 5)


def test_no_kit_uses_plain_scene_rules(tmp_path):
    ctx = _ctx(tmp_path, )
    ctx.kit_js, ctx.style = "", {}
    s = fast.system_prompt(ctx)
    assert s.startswith(llm.SCENE_SYSTEM) and "T.k is empty" in s


# ---------------------------------------------------------------- write_codes

def test_write_codes_one_wave_all_parallel(tmp_path, monkeypatch):
    lock, live, peak = threading.Lock(), [0], [0]

    def ask(system, user, max_tokens=0):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.3)
        with lock:
            live[0] -= 1
        return "好的：\n" + good(_sid(user)) + "\n说明文字"
    monkeypatch.setattr(llm, "ask", ask)
    ctx = _ctx(tmp_path)
    t0 = time.time()
    codes = fast.write_codes(ctx)
    assert time.time() - t0 < 1.5  # one wave, not two
    assert peak[0] == 6
    assert set(codes) == {s["id"] for s in SCENES}
    for sid, c in codes.items():
        assert c.startswith("function draw(") and c.endswith("}") and f"标题 {sid}" in c
        assert (tmp_path / "scenes_code" / f"{sid}.js").read_text() == c
    rep = json.loads((tmp_path / "review" / "write_codes.json").read_text())
    assert all(r["status"] == "ok" and r["calls"] == 1 for r in rep.values())


def test_write_codes_parallel_cap(tmp_path, monkeypatch):
    lock, live, peak = threading.Lock(), [0], [0]

    def ask(system, user, max_tokens=0):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        return good(_sid(user))
    monkeypatch.setattr(llm, "ask", ask)
    ctx = _ctx(tmp_path)
    ctx.scenes = [dict(SCENES[0], id=f"x{i}") for i in range(11)]
    ctx.frames = [30] * 11
    fast.write_codes(ctx)
    assert peak[0] <= fast.MAX_PARALLEL


def test_write_codes_retry_then_fallback(tmp_path, monkeypatch):
    calls = []

    def ask(system, user, max_tokens=0):
        sid = _sid(user)
        calls.append((sid, user))
        if sid == "s1":   # bad first, good after the rewrite
            return BROKEN if sum(1 for c in calls if c[0] == "s1") == 1 else good(sid)
        if sid == "s2":   # always bad -> title card
            return "sorry, no code"
        if sid == "s3":   # cut off: the partial text fails the check, the retry succeeds
            if sum(1 for c in calls if c[0] == "s3") == 1:
                raise llm.CutOff("model output was cut off at 16000 tokens",
                                 "function draw(ctx, f, n, W, H, T) { ctx.fillRect(")
            return good(sid)
        return good(sid)
    monkeypatch.setattr(llm, "ask", ask)
    (tmp_path / "scenes_code").mkdir()
    (tmp_path / "scenes_code" / "s2.js").write_text("old")
    codes = fast.write_codes(_ctx(tmp_path), log=print)
    assert codes["s1"] and "Math.random" not in codes["s1"]
    retry = [u for s, u in calls if s == "s1"][1]
    assert "failed the static check" in retry and "Math.random" in retry
    assert codes["s2"] is None and not (tmp_path / "scenes_code" / "s2.js").exists()
    assert codes["s3"]
    rep = json.loads((tmp_path / "review" / "write_codes.json").read_text())
    assert rep["s1"]["status"] == "rewritten" and rep["s2"]["status"] == "fallback"
    assert rep["s2"]["calls"] == 2


# ---------------------------------------------------------------- review_and_fix

def _review_answer(issues):
    return json.dumps({"issues": issues, "summary": "总评"}, ensure_ascii=False)


def test_review_and_fix_real_render(tmp_path, monkeypatch):
    """Real review render of 6 scenes (s4 throws -> auto empty error); the vision mock reports
    an overlap on s1; s1's rewrite is good, s4's rewrite still throws (kept original)."""
    seen = {"review": 0, "fix": []}

    def ask_images(system, user, images, max_tokens=0, long_side=0):
        if system == review.SYSTEM:
            seen["review"] += 1
            assert "s0@0.50" in user and "BOUNDARY" in user  # every scene is its own owner
            return _review_answer([
                {"scene": "s1", "severity": "error", "kind": "overlap", "detail": "文字重叠",
                 "fix": "下移标签"},
                {"scene": "s2", "severity": "warn", "kind": "unreadable", "detail": "略小",
                 "fix": "放大"}])
        sid = user.split("corrected draw() of scene ")[-1].split(":")[0]
        seen["fix"].append((sid, len(images), user))
        return THROWS if sid == "s4" else good(sid, "T.accent2")
    monkeypatch.setattr(llm, "ask_images", ask_images)
    monkeypatch.setattr(llm, "ask", lambda *a, **k: pytest.fail("text-only call not expected"))
    ctx = _ctx(tmp_path)
    codes = {s["id"]: good(s["id"]) for s in SCENES}
    codes["s4"] = THROWS
    (tmp_path / "scenes_code").mkdir()
    for sid, c in codes.items():
        (tmp_path / "scenes_code" / f"{sid}.js").write_text(c)
    out, summ = fast.review_and_fix(ctx, codes, log=print)
    assert seen["review"] == 1  # one review, no second pass
    fixed = {s for s, _, _ in seen["fix"]}
    assert fixed == {"s1", "s4"}
    for sid, n_img, user in seen["fix"]:
        assert n_img >= 2 and "Current draw()" in user
    s1_user = next(u for s, _, u in seen["fix"] if s == "s1")
    assert "文字重叠" in s1_user
    assert "T.accent2" in out["s1"] and out["s4"] == THROWS and out["s0"] == codes["s0"]
    assert (tmp_path / "scenes_code" / "s1.js").read_text() == out["s1"]
    assert (tmp_path / "scenes_code" / "s4.js").read_text() == THROWS
    final = json.loads((tmp_path / "review" / "final.json").read_text())
    assert final["mode"] == "fast" and final["rounds"] == 1
    assert final["errors_before"] == 2 and final["errors_left"] == 1 and final["fixed"] == 1
    assert final["kept"] == {"s1": "revised", "s4": "original"}
    assert [i["scene"] for i in final["issues"] if i["severity"] == "error"] == ["s4"]
    assert [i["scene"] for i in final["addressed"]] == ["s1"]
    assert final["warns"] == 1
    assert "noSuchHelper" in " ".join(final["rewrites"]["s4"]["problems"])
    assert set(final["seconds"]) == {"review", "rewrite", "total"}
    assert (tmp_path / "review" / "sheet.jpg").is_file()
    assert summ["note"] and summ == {**final, "note": summ["note"]}


def test_review_and_fix_no_errors_no_rewrite(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "global_review", lambda ctx, codes, groups, log=None: {
        "issues": [{"scene": "s0", "severity": "warn", "kind": "unreadable", "detail": "x",
                    "fix": "y"}], "summary": "好", "stills": []})
    monkeypatch.setattr(llm, "ask", lambda *a, **k: pytest.fail("no rewrite expected"))
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: pytest.fail("no rewrite expected"))
    codes = {s["id"]: good(s["id"]) for s in SCENES}
    out, summ = fast.review_and_fix(_ctx(tmp_path), codes)
    assert out == codes and summ["errors_before"] == 0 and summ["errors_left"] == 0
    assert summ["warns"] == 1 and summ["note"].startswith("无 error")


def test_review_and_fix_budget(tmp_path, monkeypatch):
    """Rewrites run in parallel; one that overruns the budget keeps the original code."""
    groups_seen = []

    def gr(ctx, codes, groups, log=None):
        groups_seen.append(groups)
        return {"issues": [{"scene": s, "severity": "error", "kind": "clipped", "detail": "d",
                            "fix": "f"} for s in ("s0", "s1", "s2")],
                "summary": "", "stills": []}
    monkeypatch.setattr(review, "global_review", gr)
    lock, live, peak = threading.Lock(), [0], [0]

    def ask(system, user, max_tokens=0):
        sid = user.split("corrected draw() of scene ")[-1].split(":")[0]
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(3.0 if sid == "s2" else 0.2)
        with lock:
            live[0] -= 1
        return good(sid, "T.accent2")
    monkeypatch.setattr(llm, "ask", ask)  # no review stills on disk -> text-only call
    monkeypatch.setattr(fast, "_accept", lambda ctx, sid, src: [])
    codes = {s["id"]: good(s["id"]) for s in SCENES}
    t0 = time.time()
    out, summ = fast.review_and_fix(_ctx(tmp_path), codes, budget=1.0)
    assert time.time() - t0 < 2.5
    assert groups_seen == [[[i] for i in range(6)]]
    assert peak[0] == 3
    assert summ["kept"] == {"s0": "revised", "s1": "revised", "s2": "timeout"}
    assert out["s2"] == codes["s2"] and "T.accent2" in out["s0"]
    assert summ["errors_before"] == 3 and summ["errors_left"] == 1
    assert summ["budget"] == 1.0
    time.sleep(2.2)  # let the late call finish: it must not touch the result
    assert out["s2"] == codes["s2"]


# ---------------------------------------------------------------- ensure_kit

def test_ensure_kit_cache_then_make_kit(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    ctx.kit_js, ctx.style = "", {}
    monkeypatch.setattr(presets, "has_kit", lambda pid: pid == "blueprint", raising=False)
    monkeypatch.setattr(presets, "load_kit", lambda pid: ({"preset": pid}, KIT), raising=False)
    assert fast.ensure_kit(ctx, "blueprint") == "cache"
    assert ctx.kit_js == KIT and ctx.style == {"preset": "blueprint"}
    assert (tmp_path / "design" / "kit.js").read_text() == KIT
    assert fast.ensure_kit(ctx, "blueprint") == "ctx"

    from app.canvas import design
    ctx.kit_js, ctx.style = "", {}
    got = []
    monkeypatch.setattr(design, "make_kit",
                        lambda c, preset, log=None: got.append(preset) or ({"made": 1}, KIT),
                        raising=False)
    assert fast.ensure_kit(ctx, "chalkboard") == "make_kit"
    assert got and got[0]["id"] == "chalkboard" and ctx.style == {"made": 1}


# ---------------------------------------------------------------- effort

class FakeClient:
    def __init__(self, reject=False, stop="end_turn"):
        self.calls, self.reject, self.stop = [], reject, stop

    def converse_stream(self, **kw):
        from botocore.exceptions import ClientError
        self.calls.append(kw)
        if self.reject and "additionalModelRequestFields" in kw:
            raise ClientError({"Error": {"Code": "ValidationException",
                                         "Message": "output_config is not supported"}}, "x")
        return {"stream": [{"contentBlockDelta": {"delta": {"reasoningContent": {}}}},
                           {"contentBlockDelta": {"delta": {"text": "function draw("}}},
                           {"contentBlockDelta": {"delta": {"text": "ctx, f, n, W, H, T) {}"}}},
                           {"messageStop": {"stopReason": self.stop}}]}


def test_effort_sent_and_fallback(monkeypatch):
    """llm.ask / ask_images(effort=) send output_config.effort; a model that rejects it is
    retried once without it and plain from then on (llm._EFFORT_OK)."""
    monkeypatch.setattr(fast, "EFFORT", "low")
    monkeypatch.setattr(llm, "_EFFORT_OK", {"ok": True})
    c = FakeClient()
    monkeypatch.setattr(llm, "_bedrock", lambda: c)
    assert fast._ask("sys", "user") == "function draw(ctx, f, n, W, H, T) {}"
    assert c.calls[0]["additionalModelRequestFields"] == {"output_config": {"effort": "low"}}
    assert c.calls[0]["modelId"] == llm.MODEL_ID
    png = (MEDIA / "design_sample_prefill_f068.jpg").read_bytes()
    fast._ask("sys", "user", [png])
    assert "image" in c.calls[1]["messages"][0]["content"][0]
    assert c.calls[1]["additionalModelRequestFields"] == {"output_config": {"effort": "low"}}
    llm.ask("s", "u")  # no effort given: nothing extra sent
    assert "additionalModelRequestFields" not in c.calls[2]
    # a model without effort control: retried plain, and plain from then on
    r = FakeClient(reject=True)
    monkeypatch.setattr(llm, "_bedrock", lambda: r)
    assert fast._ask("sys", "user").startswith("function draw(")
    assert "additionalModelRequestFields" not in r.calls[-1] and not llm._EFFORT_OK["ok"]
    n = len(r.calls)
    llm.ask("s", "u", effort="low")
    assert len(r.calls) == n + 1  # no second rejected attempt


def test_converse_tools_effort(monkeypatch):
    monkeypatch.setattr(llm, "_EFFORT_OK", {"ok": True})
    seen = []

    class C:
        def converse(self, **kw):
            seen.append(kw)
            return {"output": {"message": {"role": "assistant", "content": []}},
                    "stopReason": "end_turn", "usage": {}}
    monkeypatch.setattr(llm, "_bedrock", lambda: C())
    llm.converse_tools("s", [{"role": "user", "content": [{"text": "u"}]}], [], cache=False,
                       effort="low")
    llm.converse_tools("s", [{"role": "user", "content": [{"text": "u"}]}], [], cache=False)
    assert seen[0]["additionalModelRequestFields"] == {"output_config": {"effort": "low"}}
    assert "additionalModelRequestFields" not in seen[1]


def test_effort_cutoff_returns_partial(monkeypatch):
    monkeypatch.setattr(fast, "EFFORT", "low")
    monkeypatch.setattr(llm, "_EFFORT_OK", {"ok": True})
    monkeypatch.setattr(llm, "_bedrock", lambda: FakeClient(stop="max_tokens"))
    assert fast._ask("sys", "user") == "function draw(ctx, f, n, W, H, T) {}"
