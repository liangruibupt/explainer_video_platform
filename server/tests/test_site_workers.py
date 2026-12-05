"""Section sub-agents and the global review of the 3D website generator (SITE_CONTRACT §7).

Bedrock is mocked. Part C's page.py (build_page / render_stills / check_section) is replaced by
FakePage, a stand-in with the same signatures (test_site_design imports it too).
"""
import json
import re
import sys
from pathlib import Path

import pytest
from PIL import Image

import app.site as site_pkg
from app.site import review as R
from app.site import workers as W
from app.site import page as REAL_PAGE


# ---------------------------------------------------------------- stand-in for app.site.page

class FakePage:
    """Same signatures as part C's page.py. A source containing THROW renders with a page
    error; one containing HEAVY reports 500k triangles; stills are small solid PNGs."""
    KIT_API = REAL_PAGE.KIT_API   # the real kit API list (workers read page.KIT_API)

    def __init__(self):
        self.builds, self.renders = [], []

    def check_section(self, src):
        bad = []
        if not src or "export default" not in src:
            bad.append("must `export default {id, setup, update, teardown}`")
        if re.search(r"Math\.random|Date\.now|setTimeout|requestAnimationFrame|fetch\(", src or ""):
            bad.append("uses a banned API")
        return bad

    def build_page(self, site_dir, plan, theme, sections, assets):
        site_dir = Path(site_dir)
        (site_dir / "dist").mkdir(parents=True, exist_ok=True)
        (site_dir / "dist" / "page.json").write_text(json.dumps(
            {"plan": plan, "theme": theme, "sections": sections, "assets": assets}))
        self.builds.append({"dir": site_dir, "ids": [s["id"] for s in plan["sections"]],
                            "sections": dict(sections), "assets": [a["id"] for a in assets],
                            "theme": theme})
        return site_dir / "dist" / "index.html"

    def render_stills(self, site_dir, shots, out_dir, w=1600, h=900):
        data = json.loads((Path(site_dir) / "dist" / "page.json").read_text())
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths, infos = [], []
        for k, (sid, p) in enumerate(shots):
            src = data["sections"].get(sid, "")
            path = out_dir / f"{sid}_{k}_{int(p * 100):03d}.png"
            Image.new("RGB", (160, 90), (int(p * 255), 40 + 10 * k % 200, 120)).save(path)
            paths.append(path)
            # page.render_stills row shape: renderer.info under "info"
            info = {"section": sid, "p": p, "errors": [],
                    "info": {"triangles": 500_000 if "HEAVY" in src else 1200, "calls": 12,
                             "frame_calls": 20}}
            if "THROW" in src:
                info["errors"].append(f"TypeError in {sid}.update")
            infos.append(info)
        self.renders.append({"dir": Path(site_dir), "shots": list(shots)})
        return paths, infos


@pytest.fixture
def fake_page(monkeypatch):
    fp = FakePage()
    monkeypatch.setitem(sys.modules, "app.site.page", fp)
    monkeypatch.setattr(site_pkg, "page", fp, raising=False)
    return fp


def mk_plan(n=5, kinds=None):
    kinds = kinds or ["hero", "feature", "parts", "specs", "outro", "chapter", "gallery"]
    secs = []
    for i in range(n):
        secs.append({"id": f"s{i}", "kind": kinds[i % len(kinds)], "heading": f"标题{i}",
                     "body": "正文" * (5 + i), "facts": ["f1"] if i % 2 else [],
                     "assets": ["m1"] if i in (1, 2) else [],
                     "camera": {"keys": [{"p": 0, "pos": [6, 2, 6], "target": [0, 1, 0], "fov": 35},
                                         {"p": 1, "pos": [-6, 2, 6], "target": [0, 1, 0], "fov": 30}],
                                "ease": "easeInOutCubic"},
                     "hotspots": [{"asset": "m1", "part": "top", "label": "顶部", "text": "说明", "at": 0.4}]
                     if i == 2 else [],
                     "mood": "calm" if i % 2 else "bright"})
    return {"title": "示例站点", "subtitle": "副标题", "language": "zh", "site_type": "showcase",
            "scene": {"world": "studio", "scale_m": 20, "procedural": [{"kind": "grid"}]},
            "sections": secs}


ASSET = {"id": "m1", "name": "示例模型", "bbox_m": [[-1, 0, -1], [1, 2, 1]],
         "real_size_m": {"axis": "height", "value": 2.0},
         "parts": [{"name": "top", "node": "Top", "center_m": [0, 1.8, 0]}]}
FACTS = {"facts": [{"id": "f1", "claim": "示例事实一", "source": "https://example.org"}]}
THEME = {"palette": {"bg": "#000000", "ink": "#ffffff", "dim": "#999999", "accent": "#ff8800",
                     "accent2": "#00aaff"}, "layout": "left", "moods": {"calm": {}, "bright": {}},
         "mood_default": "calm"}
MOD = 'export default {{ id: "{sid}", setup(ctx) {{}}, update(ctx, p) {{ /* {tag} */ }}, teardown(ctx) {{}} }};'


def mod(sid, tag="v1"):
    return MOD.format(sid=sid, tag=tag)


@pytest.fixture
def sd(tmp_path, fake_page):
    return W.SiteContext(d=tmp_path, plan=mk_plan(), theme=dict(THEME), assets=[ASSET],
                         facts=FACTS)


class Script:
    """Fake llm.converse_tools: returns scripted assistant turns (lists of tool uses or a
    callable(messages) -> content); records every call."""

    def __init__(self, turns):
        self.turns, self.calls, self.n = list(turns), [], 0

    def __call__(self, system, messages, tools, max_tokens=12000, cache=True, effort=None):
        self.calls.append({"system": system, "messages": json.loads(json.dumps(
            messages, default=lambda b: "<bytes>")), "tools": [t["name"] for t in tools]})
        if not self.turns:
            return {"message": {"role": "assistant", "content": [{"text": "done"}]},
                    "stopReason": "end_turn", "usage": {"inputTokens": 1, "outputTokens": 1}}
        t = self.turns.pop(0)
        if isinstance(t, Exception):
            raise t
        t = t(messages) if callable(t) else t
        content = []
        for name, inp in t:
            self.n += 1
            content.append({"toolUse": {"toolUseId": f"t{self.n}", "name": name, "input": inp}})
        return {"message": {"role": "assistant", "content": content}, "stopReason": "tool_use",
                "usage": {"inputTokens": 100, "outputTokens": 50, "cacheReadInputTokens": 10,
                          "cacheWriteInputTokens": 0}}


def results_of(messages):
    out = []
    for m in messages:
        if m["role"] == "user":
            out += [b["toolResult"] for b in m["content"] if "toolResult" in b]
    return out


# ---------------------------------------------------------------- grouping

def test_plan_groups_pairs_neighbours_and_skips_sample():
    plan = mk_plan(7)
    for s in plan["sections"]:
        s["hotspots"], s["specs"], s["facts"], s["kind"] = [], [], [], "feature"
    g = W.plan_groups(plan, "s3")
    assert g == [["s0", "s1"], ["s2", "s4"], ["s5", "s6"]]
    assert all(1 <= len(x) <= 2 for x in g)
    assert W.plan_groups(plan, "s6")[-1] == ["s4", "s5"]


def test_plan_groups_heavy_sections_go_alone_and_edges():
    plan = mk_plan(4)
    for s in plan["sections"]:
        s["hotspots"], s["specs"], s["kind"] = [], [], "feature"
    plan["sections"][1]["hotspots"] = [{"part": "x"}] * 6
    assert W.plan_groups(plan, "none") == [["s0"], ["s1"], ["s2", "s3"]]
    one = {"sections": [{"id": "a"}]}
    assert W.plan_groups(one, "a") == []
    assert W.plan_groups(one, "x") == [["a"]]
    assert W.plan_groups({"sections": []}, "x") == []


# ---------------------------------------------------------------- context

def test_site_context_page_builds_subplan_with_used_assets(sd, fake_page):
    site = sd.page(["s2", "s0"], {"s2": mod("s2"), "s0": "", "s4": mod("s4")})
    b = fake_page.builds[-1]
    assert site.parent == sd.d / ".pages" and site.is_dir()
    assert b["ids"] == ["s2", "s0"]
    assert b["sections"] == {"s2": mod("s2")}           # empty / foreign sources dropped
    assert b["assets"] == ["m1"]
    assert sd.page(["s0"], {})  # no assets used -> []
    assert fake_page.builds[-1]["assets"] == []
    paths, infos = sd.stills(["s0"], {}, [("s0", 0.5)], sd.d / "out")
    assert len(paths) == 1 and infos[0]["info"]["triangles"] == 1200
    assert not fake_page.renders[-1]["dir"].exists()     # scratch page removed


def test_split_infos_and_perf_of():
    per, errs = W.split_infos([{"info": {"triangles": 10, "calls": 2}, "errors": ["a", {"error": "b"}]},
                               {"info": {"triangles": 30, "calls": 1, "frame_calls": 9}, "error": "a"},
                               "c", {"errors": ["d"]}])
    assert errs == ["a", "b", "c", "d"]
    assert W.perf_of(per) == {"triangles": 30, "calls": 2, "frame_calls": 9}
    assert W.perf_of([{"triangles": 7, "calls": 9}]) == {"triangles": 7, "calls": 9, "frame_calls": 0}
    assert W.split_infos(None) == ([], [])


# ---------------------------------------------------------------- worker

def test_worker_run_render_submit_writes_files(sd, fake_page, monkeypatch):
    sc = Script([
        [("render_stills", {"section_id": "s1", "code": mod("s1"), "ps": [0.1, 0.9]})],
        [("submit", {"section_id": "s1"}), ("check_section", {"section_id": "s3", "code": mod("s3")})],
        [("submit", {"section_id": "s3", "code": mod("s3")})],
    ])
    monkeypatch.setattr("app.llm.converse_tools", sc)
    w = W.SectionWorker(sd, 0, ["s1", "s3"], mod("s2", "sample"))
    codes = w.run()
    assert codes == {"s1": mod("s1"), "s3": mod("s3")}
    assert (sd.d / "sections" / "s1.js").read_text() == mod("s1")
    assert (sd.d / "sections" / "s3.js").read_text() == mod("s3")
    rep = json.loads((sd.d / "agents" / "g0.json").read_text())
    assert rep["status"] == "done" and rep["turns"] == 3
    assert rep["sections"]["s1"]["status"] == "accepted"
    assert rep["sections"]["s1"]["perf"] == {"triangles": 1200, "calls": 12, "frame_calls": 20}
    assert rep["usage"]["inputTokens"] == 300
    # system prompt: contract, theme, kit, assets, sample, plan with ownership marks
    system = sc.calls[0]["system"]
    for want in ("export default", "check_section", '"accent": "#ff8800"', "camPath(keys, p, ease)",
                 "示例模型", 'update(ctx, p) { /* sample */ }', "[s1]", "<- yours"):
        assert want in system, want
    assert sc.calls[0]["tools"] == ["check_section", "render_stills", "submit"]
    brief = sc.calls[0]["messages"][0]["content"][0]["text"]
    assert "示例事实一" in brief and "### Section s1" in brief and "### Section s3" in brief
    # the render result had 2 stills with labels and the errors line
    r0 = results_of(sc.calls[1]["messages"])[0]
    assert sum(1 for b in r0["content"] if "image" in b) == 2
    assert any("s1 p=0.10" in b.get("text", "") for b in r0["content"])
    assert "errors: none" in r0["content"][-1]["text"]
    # submit of s3 rendered it once (never rendered before) at SUBMIT_PS
    assert fake_page.renders[-1]["shots"] == [("s3", p) for p in W.SUBMIT_PS]


def test_worker_rejects_bad_code_and_unknown_ids(sd, fake_page, monkeypatch):
    bad = mod("s1").replace("/* v1 */", "THROW")
    sc = Script([
        [("render_stills", {"section_id": "zz", "code": mod("zz")})],
        [("submit", {"section_id": "s1", "code": "Math.random()"})],
        [("submit", {"section_id": "s1", "code": bad})],
        [("submit", {"section_id": "s1"})],
    ])
    monkeypatch.setattr("app.llm.converse_tools", sc)
    monkeypatch.setattr(W, "RUN_TURNS", 4)
    w = W.SectionWorker(sd, 1, ["s1"], "")
    codes = w.run()
    res = results_of(w.messages)
    assert res[0]["status"] == "error" and "unknown section_id" in res[0]["content"][0]["text"]
    assert res[1]["status"] == "error" and res[1]["content"][0]["json"]["accepted"] is False
    assert res[2]["status"] == "error" and "TypeError" in json.dumps(res[2]["content"])
    assert res[3]["status"] == "error"  # no earlier render to reuse
    assert codes == {"s1": None} and w.scene_status["s1"] == "fallback"
    assert not (sd.d / "sections" / "s1.js").exists()
    assert w.status == "budget"


def test_worker_render_limit_and_cutoff(sd, fake_page, monkeypatch):
    cut = ValueError("model output was cut off at 32000 tokens")
    cut.usage = {"inputTokens": 7, "outputTokens": 32000}
    turns = [cut] + [[("render_stills", {"section_id": "s1", "code": mod("s1", f"r{k}")})]
                     for k in range(W.RENDERS_PER_SECTION + 1)] + [[("submit", {"section_id": "s1"})]]
    sc = Script(turns)
    monkeypatch.setattr("app.llm.converse_tools", sc)
    w = W.SectionWorker(sd, 0, ["s1"], "")
    codes = w.run()
    assert w.cutoffs == 1 and w.usage["outputTokens"] >= 32000
    assert any("超过了输出长度上限" in b.get("text", "") for b in w.messages[0]["content"])
    res = results_of(w.messages)
    assert "render limit reached" in res[W.RENDERS_PER_SECTION]["content"][0]["text"]
    assert codes["s1"] == mod("s1", f"r{W.RENDERS_PER_SECTION - 1}")  # the last render
    # old render results lost their images (context stays small)
    imgs = [r for r in res if any("image" in b for b in r["content"])]
    assert len(imgs) <= W.KEEP_IMAGE_RESULTS


def test_worker_revise_continues_same_conversation(sd, fake_page, monkeypatch):
    sc = Script([[("submit", {"section_id": "s1", "code": mod("s1")}),
                  ("submit", {"section_id": "s3", "code": mod("s3")})],
                 [("submit", {"section_id": "s3", "code": mod("s3", "v2")})]])
    monkeypatch.setattr("app.llm.converse_tools", sc)
    w = W.SectionWorker(sd, 0, ["s1", "s3"], "")
    w.run()
    n_before = len(w.messages)
    codes = w.revise([{"section": "s3", "severity": "error", "kind": "camera_clip",
                       "detail": "相机进入模型", "fix": "拉远相机"},
                      {"scene": "s9", "kind": "empty"}])
    assert codes == {"s1": mod("s1"), "s3": mod("s3", "v2")}
    assert w.scene_status == {"s1": "accepted", "s3": "revised"}
    assert len(w.messages) > n_before and w.rounds == 2
    txt = json.dumps(sc.calls[-1]["messages"], ensure_ascii=False)
    assert "camera_clip" in txt and "相机进入模型" in txt and "需要重新提交: ['s3']" in txt
    assert w.revise([]) == codes


def test_fresh_worker_revise_starts_from_disk(sd, fake_page, monkeypatch):
    (sd.d / "sections").mkdir()
    (sd.d / "sections" / "s1.js").write_text(mod("s1", "disk"))
    sc = Script([[]])  # the model answers with no tool call: the old code stays
    monkeypatch.setattr("app.llm.converse_tools", sc)
    monkeypatch.setattr(W, "REVISE_TURNS", 1)
    w = W.SectionWorker(sd, 2, ["s1"], "")
    codes = w.revise([{"section": "s1", "kind": "overlap", "detail": "x"}])
    assert codes == {"s1": mod("s1", "disk")} and w.scene_status["s1"] == "unchanged"
    first = sc.calls[0]["messages"][0]["content"][0]["text"]
    assert "Current code of s1" in first and "/* disk */" in first


def test_run_workers_parallel_and_isolated_failures(sd, fake_page, monkeypatch):
    def conv(system, messages, tools, max_tokens=0, cache=True, effort=None):
        if "### Section s3" in messages[0]["content"][0]["text"]:
            raise RuntimeError("bedrock down")
        sid = re.search(r"### Section (s\d)", messages[0]["content"][0]["text"]).group(1)
        return {"message": {"role": "assistant", "content": [{"toolUse": {
            "toolUseId": "x", "name": "submit", "input": {"section_id": sid, "code": mod(sid)}}}]},
            "stopReason": "tool_use", "usage": {}}
    monkeypatch.setattr("app.llm.converse_tools", conv)
    logs = []
    groups = [["s1"], ["s3"], ["s4"]]
    codes, workers = W.run_workers(sd, groups, "", log=logs.append)
    assert codes == {"s1": mod("s1"), "s3": None, "s4": mod("s4")}
    assert [w.status for w in workers] == ["done", "error", "done"]
    assert "bedrock down" in workers[1].error
    assert any("2/3 节完成" in m for m in logs)
    assert W.run_workers(sd, [], "") == ({}, [])


# ---------------------------------------------------------------- review

def test_plan_shots_marks_owner_boundaries():
    ids = ["a", "b", "c", "d"]
    shots = R.plan_shots(ids, [["a"], ["c", "d"]])  # b = sample
    labels = [s["label"] for s in shots]
    assert labels == ["a@0.50", "a@0.98", "b@0.04", "b@0.50", "b@0.98", "c@0.04", "c@0.50",
                      "c@0.95", "d@0.50", "d@0.95"]
    assert shots[1]["boundary"] == "g1→sample" and shots[5]["boundary"] == "sample→g2"
    assert R.owners(ids, [["a"], ["c", "d"]]) == {"a": "g1", "b": "sample", "c": "g2", "d": "g2"}


def test_parse_review_kinds_aliases_and_ids():
    text = "```json\n" + json.dumps({"issues": [
        {"section": "a@0.50", "severity": "error", "kind": "camera clip", "detail": "d"},
        {"scene": "b", "severity": "minor", "kind": "hotspot", "detail": "d"},
        {"section": "b", "kind": "Text-Over-Model"},
        {"section": "zz", "kind": "overlap"},
        {"section": "a", "kind": "caption_zone"},
        {"section": "a", "kind": "out_of_frame", "severity": "warn"}],
        "summary": "s"}) + "\n```"
    obj, err = R.parse_review(text, ["a", "b"])
    assert err == ""
    assert [(i["section"], i["kind"], i["severity"]) for i in obj["issues"]] == [
        ("a", "camera_clip", "error"), ("b", "hotspot_misplaced", "warn"),
        ("b", "text_over_model", "error"), ("a", "wrong_content", "error"),
        ("a", "model_offscreen", "warn")]
    assert R.parse_review("no json", ["a"])[0] is None
    assert R.parse_review('[{"section": "a", "kind": "overlap"}]', ["a"])[0]["issues"][0]["kind"] == "overlap"


def test_global_review_merges_auto_and_vision_issues(sd, fake_page, monkeypatch):
    calls = []

    def ask_images(system, user, images, max_tokens=2000, long_side=960, effort=None):
        calls.append(user)
        if len(calls) == 1:
            return "sorry, not json"
        return json.dumps({"issues": [{"section": "s2", "severity": "error",
                                       "kind": "hotspot_misplaced", "detail": "标注指向空处"}],
                           "summary": "整体统一"})
    monkeypatch.setattr("app.llm.ask_images", ask_images)
    sources = {"s0": mod("s0"), "s1": mod("s1", "THROW"), "s2": mod("s2"),
               "s3": mod("s3", "HEAVY"), "s4": mod("s4")}
    groups = [["s0", "s1"], ["s3", "s4"]]            # s2 = sample
    logs = []
    res = R.global_review(sd, sources, groups, log=logs.append)
    kinds = {(i["section"], i["kind"]) for i in res["issues"]}
    assert ("s2", "hotspot_misplaced") in kinds and ("s1", "empty") in kinds and ("s3", "perf") in kinds
    assert res["perf"]["s3"]["triangles"] == 500_000
    assert res["render_errors"][0]["section"] == "s1"
    assert len(calls) == 2 and "BOUNDARY g1→sample" in calls[0] and "s1 raised" not in calls[0]
    assert "script errors" in calls[0] and "s1" in calls[0].split("script errors")[1]
    on_disk = json.loads((sd.d / "review" / "global.json").read_text())
    assert on_disk["summary"] == "整体统一" and on_disk["parse_error"] is None
    assert (sd.d / "review" / "sheet.jpg").stat().st_size > 0
    shots = fake_page.renders[-1]["shots"]
    assert ("s1", 0.98) in shots and ("s2", 0.04) in shots
    by = R.issues_by_group(res, sd.ids, groups)
    assert set(by) == {0, 1, "sample"}
    assert R.error_counts(res)["s1"] == 1


def test_global_review_survives_vision_failure(sd, fake_page, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("throttled")
    monkeypatch.setattr("app.llm.ask_images", boom)
    # sky_de=0: the fake stills change colour per shot index, which the sky check would flag
    res = R.global_review(sd, {s: mod(s) for s in sd.ids}, [["s0", "s1"]], sky_de=0)
    assert res["issues"] == [] and "throttled" in res["parse_error"]


def test_sources_have_no_test_case_content():
    """The capability is general: no acceptance-case topic in code, prompts or presets."""
    root = Path(W.__file__).parent
    files = [root / f for f in ("workers.py", "design.py", "review.py")] + sorted((root / "presets").glob("*"))
    banned = re.compile(r"坦克|装甲|直升机|ZTZ|ZTL|ZLT|Z-10|99A|42manako|tank|helicopter|咖啡|coffee|光合|photosynth",
                        re.I)
    for f in files:
        if f.is_file():
            hit = banned.search(f.read_text())
            assert not hit, f"{f.name}: {hit.group(0)}"


def test_console_errors_count_and_budget_guard():
    """Found in acceptance: a three.js console error (NaN bounding sphere) failed evaluate's
    js_errors check although the worker never saw it; a 526k-triangle section was accepted."""
    per, errs = W.split_infos([{"info": {"triangles": 1}, "errors": [],
                                "console": ["warning: [site] x", "error: THREE.BufferGeometry NaN"]}])
    assert errs == ["error: THREE.BufferGeometry NaN"]
    assert W.over_budget({"triangles": 526_243, "calls": 12})[0].startswith("526243 triangles")
    assert W.over_budget({"triangles": 1000, "calls": 301})[0].startswith("301 draw calls")
    assert W.over_budget({"triangles": 400_000, "calls": 300}) == []


def test_global_review_adds_projected_hotspot_problems(sd, fake_page, monkeypatch):
    """Acceptance: evaluate found hotspots over the copy column that the review never sent
    back; the review now adds evaluate.hotspot_problems as error issues of their section."""
    from app.site import evaluate as E
    monkeypatch.setattr("app.llm.ask_images", lambda *a, **k: json.dumps({"issues": [], "summary": "ok"}))
    monkeypatch.setattr(E, "hotspot_problems", lambda plan, theme, assets: (1, [("s3", "s3/x：压住文案栏")]))
    res = R.global_review(sd, {s: mod(s) for s in sd.ids}, [["s0", "s1"], ["s3", "s4"]])
    hs = [i for i in res["issues"] if i["kind"] == "hotspot_misplaced"]
    assert hs and hs[0]["section"] == "s3" and hs[0]["severity"] == "error" and "文案栏" in hs[0]["detail"]


def _sky_page(fake_page, colours):
    """Make the fake page render solid stills whose colour depends only on the section."""
    def render_stills(site_dir, shots, out_dir, w=1600, h=900):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths, infos = [], []
        for k, (sid, p) in enumerate(shots):
            path = out_dir / f"{sid}_{k}.png"
            Image.new("RGB", (160, 90), colours.get(sid, (20, 20, 24))).save(path)
            paths.append(path)
            infos.append({"section": sid, "p": p, "errors": [],
                          "info": {"triangles": 1200, "calls": 12, "frame_calls": 20}})
        return paths, infos
    fake_page.render_stills = render_stills


def test_global_review_flags_measured_sky_drift(sd, fake_page, monkeypatch):
    """T1: adjacent sections drifted in sky tone (grey-blue vs near-black); the review measures
    the top band of each p=0.5 still in Lab and sends `sky_drift` to the later section with the
    site median as target."""
    monkeypatch.setattr("app.llm.ask_images", lambda *a, **k: json.dumps({"issues": [], "summary": "ok"}))
    _sky_page(fake_page, {"s2": (45, 49, 63)})
    groups = [["s0", "s1"], ["s3", "s4"]]
    res = R.global_review(sd, {s: mod(s) for s in sd.ids}, groups)
    sky = [i for i in res["issues"] if i["kind"] == "sky_drift"]
    # the outlier (farthest from the site median) is flagged, not its dark neighbours
    assert {i["section"] for i in sky} == {"s2"}
    assert all(i["severity"] == "error" for i in sky)
    s2 = sky[0]
    assert res["sky"]["median_hex"] in s2["fix"] and ("s1" in s2["detail"] or "s3" in s2["detail"])
    pairs = {(q["a"], q["b"]): q["de"] for q in res["sky"]["pairs"]}
    assert pairs[("s1", "s2")] > 12 and pairs[("s0", "s1")] < 1
    # configurable: a higher threshold (argument or theme sky_max_de) or 0 turns it off
    res2 = R.global_review(sd, {s: mod(s) for s in sd.ids}, groups, sky_de=40)
    assert not [i for i in res2["issues"] if i["kind"] == "sky_drift"]
    sd.theme["sky_max_de"] = 0
    res3 = R.global_review(sd, {s: mod(s) for s in sd.ids}, groups)
    assert res3["sky"] is None and not [i for i in res3["issues"] if i["kind"] == "sky_drift"]
