"""Site pipeline (docs/SITE_CONTRACT.md §2, §9 part F): steps, parallel plan + assets, sample
review gate, review revision round, failures, startup recovery, and the scroll recorder.

Parts A-E are replaced by fake modules with the contract's signatures."""
import json
import subprocess
import sys
import threading
import time
import types
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import app.site as site_pkg
from app import pipeline as core
from app.canvas import research as canvas_research
from app.site import pipeline as P


def install(monkeypatch, name, **attrs):
    mod = types.ModuleType(f"app.site.{name}")
    for k, v in attrs.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, f"app.site.{name}", mod)
    monkeypatch.setattr(site_pkg, name, mod, raising=False)
    return mod


@dataclass
class FakeSiteContext:
    d: Path
    plan: dict
    theme: dict
    assets: list
    facts: dict
    kit_api: list = field(default_factory=list)


class Fakes:
    """Records calls; behaviour is tuned per test through attributes."""

    def __init__(self, tmp: Path):
        self.calls = []
        self.assets = {
            "hero-a": {"id": "hero-a", "name": "Hero", "deploy_ok": True, "license": "CC Attribution",
                       "bbox_m": [[-1, 0, -2], [1, 2, 2]], "parts": [{"name": "top"}],
                       "web": {}},
            "prop-b": {"id": "prop-b", "name": "Prop", "deploy_ok": True, "license": "CC0",
                       "web": {"file": "web.glb", "triangles": 1000}},
        }
        self.barrier = None
        self.review_rounds = []
        self.design_feedback = []
        self.fail_sections = False
        self.eval_raises = False
        self.sample_fix = "/*fixed*/s1"


def setup(monkeypatch, tmp_path, fk: Fakes):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    monkeypatch.setattr(P, "REVIEW_POLL_SECONDS", 0.02)
    monkeypatch.setattr(canvas_research, "research",
                        lambda topic, brief, language, log=None, **kw:
                        {"searched": True, "queries": ["q"], "facts": [{"id": "f1", "text": "x"}]})

    def load_asset(aid):
        if aid not in fk.assets:
            raise KeyError(aid)
        return dict(fk.assets[aid])

    def optimize(aid, budget, log=None):
        fk.calls.append(("optimize", aid, budget))
        if fk.barrier:
            fk.barrier.wait()
        m = dict(fk.assets[aid])
        m["web"] = {"file": "web.glb", "triangles": min(budget, 5000)}
        fk.assets[aid] = m
        return m

    def sizes_from_facts(metas, facts, log=None):
        fk.calls.append(("sizes", [m["id"] for m in metas]))
        return []

    def apply_sizes(sizes, log=None):
        return []

    def label_parts(aid, log=None, language="中文"):
        fk.calls.append(("label", aid))
        m = dict(fk.assets[aid])
        m["parts"] = [{"name": "named-part", "center_m": [0, 1, 0], "source": "vision"}] + list(m.get("parts") or [])
        fk.assets[aid] = m
        return m

    install(monkeypatch, "assets", load_asset=load_asset, optimize=optimize,
            sizes_from_facts=sizes_from_facts, apply_sizes=apply_sizes, label_parts=label_parts)

    def write_plan(topic, brief, assets, facts, *, sections=6, language="中文", log=None,
                   site_type="auto"):
        fk.calls.append(("plan", topic, brief, [a["id"] for a in assets], sections, site_type,
                         [[p["name"] for p in a.get("parts") or []] for a in assets]))
        if fk.barrier:
            fk.barrier.wait()
        return {"title": "T", "site_type": site_type if site_type != "auto" else "story",
                "sections": [{"id": f"s{i}", "kind": "feature"} for i in range(sections)]}

    install(monkeypatch, "plan", write_plan=write_plan, validate_plan=lambda plan, assets: [])

    def make_design(sd, log=None, feedback=None, preset=None):
        fk.design_feedback.append(feedback)
        fk.calls.append(("design", preset and preset.get("id")))
        (sd.d / "sections").mkdir(exist_ok=True)
        (sd.d / "sections" / "s1.js").write_text("export default {id:'s1'}")
        (sd.d / "theme.json").write_text(json.dumps({"palette": {"bg": "#000"}}))
        return {"sample_id": "s1", "rounds": 1, "issues": []}

    install(monkeypatch, "design", make_design=make_design)

    class Worker:
        def __init__(self, group):
            self.group = group

        def revise(self, issues):
            fk.calls.append(("revise", [i["section"] for i in issues]))
            return {i["section"]: f"/*fixed*/{i['section']}" for i in issues}

    def plan_groups(plan, sample_id):
        ids = [s["id"] for s in plan["sections"] if s["id"] != sample_id]
        return [ids[i:i + 2] for i in range(0, len(ids), 2)]

    def run_workers(sd, groups, sample_src, log=None):
        if fk.fail_sections:
            raise RuntimeError("worker exploded")
        assert sample_src.startswith("export default")
        return {sid: f"src {sid}" for g in groups for sid in g}, [Worker(g) for g in groups]

    class SectionWorker:
        def __init__(self, sd, k, ids, sample_src, log=None):
            fk.calls.append(("sample_worker", k, list(ids), sample_src))
            self.ids = list(ids)

        def revise(self, issues):
            fk.calls.append(("revise_sample", [i["section"] for i in issues]))
            return {s: fk.sample_fix for s in self.ids}

    install(monkeypatch, "workers", SiteContext=FakeSiteContext, plan_groups=plan_groups,
            run_workers=run_workers, SectionWorker=SectionWorker)

    def global_review(sd, sources, groups, log=None):
        fk.review_rounds.append(dict(sources))
        if len(fk.review_rounds) == 1:
            return {"issues": [{"section": "s2", "severity": "error", "kind": "camera_clip",
                                "detail": "inside"}], "summary": "one"}
        return {"issues": [], "summary": "clean"}

    install(monkeypatch, "review", global_review=global_review)

    def build_page(site_dir, plan, theme, sections, assets):
        dist = site_dir / "dist"
        dist.mkdir(exist_ok=True)
        (dist / "index.html").write_text("<html></html>")
        fk.calls.append(("build", sorted(sections), [a["id"] for a in assets]))
        return dist / "index.html"

    install(monkeypatch, "page", build_page=build_page, KIT_API=[{"name": "camPath"}])

    def evaluate(site_dir, *, plan=None, theme=None, assets=None, facts=None, local_only=None,
                 log=None):
        fk.calls.append(("evaluate", Path(site_dir).name, plan.get("title"), local_only))
        if fk.eval_raises:
            raise ValueError("eval broke")
        return {"passed": True, "deployable": True, "failed": [], "soft_failed": ["b"], "skipped": [],
                "checks": [{"name": "a", "ok": True, "level": "hard"},
                           {"name": "b", "ok": False, "level": "soft"}]}

    def write_credits(site_dir, plan, assets, theme=None):
        out = Path(site_dir) / "dist" / "credits.html"
        out.write_text("credits " + ",".join(a["id"] for a in assets))
        return out

    install(monkeypatch, "evaluate", evaluate=evaluate, write_credits=write_credits)


def make(fk, **kw):
    sid = P.new_id()
    P.create_job(sid, "某个主题", "brief", start=False, **kw)
    return sid


def test_full_run_parallel_plan_and_assets(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    fk.barrier = threading.Barrier(2, timeout=5)  # plan and optimize must run at the same time
    sid = make(fk, assets=[{"id": "hero-a"}, {"id": "prop-b"}], site_type="showcase", sections=5)
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "done", job["error"]
    st = {s["key"]: s["status"] for s in job["steps"]}
    assert st == {"research": "done", "plan": "done", "assets": "done", "design": "done",
                  "sections": "done", "review": "done", "package": "done", "evaluate": "done",
                  "record": "skipped"}
    assert "sample_review" not in st
    # sized and labelled before plan; plan sees the vision part names
    assert fk.calls.index(("sizes", ["hero-a", "prop-b"])) < fk.calls.index(("label", "hero-a"))
    pc = next(c for c in fk.calls if c[0] == "plan")
    assert pc[6][0][0] == "named-part" and pc[5] == "showcase"
    # hero gets the 150k budget; the support model is already under 30k and is not touched
    assert ("optimize", "hero-a", P.HERO_TRIS) in fk.calls
    assert not any(c[0] == "optimize" and c[1] == "prop-b" for c in fk.calls)
    plan = json.loads((P.site_dir(sid) / "plan.json").read_text())
    assert plan["site_type"] == "showcase"  # the user's choice wins over the plan
    assert job["site_type_resolved"] == "showcase" and job["title"] == "T"
    assert pc[2] == "brief" and pc[4] == 5
    assert (P.site_dir(sid) / "research" / "facts.json").exists()
    assert (P.site_dir(sid) / "sections" / "s0.js").read_text() == "src s0"
    assert job["dist"]["credits"] is True and job["dist"]["files"] == 2
    assert job["eval"] == {"passed": True, "deployable": True, "failed": [], "soft_failed": ["b"],
                           "skipped": []}
    assert ("evaluate", sid, "T", False) in fk.calls
    assert job["usage"]["calls"] == 0 and job["seconds"] >= 0
    assert all("usage" in s for s in job["steps"] if s["status"] == "done")
    assert job["preset_id"] == "dark-showroom"     # auto -> presets.pick(showcase)
    build = next(c for c in fk.calls if c[0] == "build")
    assert build[1] == ["s0", "s1", "s2", "s3", "s4"]


def test_review_revision_round_keeps_better(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    sid = make(fk)
    P.run(sid)
    assert P.read_job(sid)["status"] == "done"
    assert ("revise", ["s2"]) in fk.calls
    assert len(fk.review_rounds) == 2
    final = json.loads((P.site_dir(sid) / "review" / "final.json").read_text())
    assert final["errors_before"] == 1 and final["errors_left"] == 0 and final["kept"] == {"s2": "revised"}
    assert (P.site_dir(sid) / "sections" / "s2.js").read_text() == "/*fixed*/s2"
    assert "1 个 error 已修复" in P.step_of(P.read_job(sid), "review")["note"]


def _review_with_sample_errors(monkeypatch, fk, second):
    def global_review(sd, sources, groups, log=None):
        fk.review_rounds.append(dict(sources))
        if len(fk.review_rounds) == 1:
            return {"issues": [{"section": "s1", "severity": "error", "kind": "overlap",
                                "detail": "a"},
                               {"section": "s2", "severity": "error", "kind": "camera_clip",
                                "detail": "b"}], "summary": "two"}
        return {"issues": second(sources), "summary": "after"}

    install(monkeypatch, "review", global_review=global_review)


def test_review_revises_sample_with_its_own_worker(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    _review_with_sample_errors(monkeypatch, fk, lambda src: [])
    sid = make(fk)
    P.run(sid)
    assert P.read_job(sid)["status"] == "done"
    # a fresh one-section worker for the sample, numbered after the 3 group workers,
    # with the design's sample source as reference
    sw = [c for c in fk.calls if c[0] == "sample_worker"]
    assert sw == [("sample_worker", 3, ["s1"], "export default {id:'s1'}")]
    assert ("revise_sample", ["s1"]) in fk.calls and ("revise", ["s2"]) in fk.calls
    assert fk.review_rounds[1]["s1"] == "/*fixed*/s1"   # in the same second review
    final = json.loads((P.site_dir(sid) / "review" / "final.json").read_text())
    assert final["kept"] == {"s1": "revised", "s2": "revised"} and final["errors_left"] == 0
    assert (P.site_dir(sid) / "sections" / "s1.js").read_text() == "/*fixed*/s1"


def test_review_sample_revision_not_better_keeps_original(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    _review_with_sample_errors(monkeypatch, fk, lambda src: [
        {"section": "s1", "severity": "error", "kind": "overlap", "detail": "still"}])
    sid = make(fk)
    P.run(sid)
    final = json.loads((P.site_dir(sid) / "review" / "final.json").read_text())
    assert final["kept"] == {"s1": "original", "s2": "revised"}
    assert final["errors_before"] == 2 and final["errors_left"] == 1
    assert (P.site_dir(sid) / "sections" / "s1.js").read_text() == "export default {id:'s1'}"


def test_review_without_sample_errors_makes_no_sample_worker(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    P.run(make(fk))
    assert not any(c[0] == "sample_worker" for c in fk.calls)


def test_sample_review_revise_then_approve(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    sid = make(fk, sample_review=True)
    t = threading.Thread(target=P.run, args=(sid,), daemon=True)
    t.start()

    def wait_status(s, n=1):
        for _ in range(300):
            j = P.read_job(sid)
            if j.get("status") == s and len(fk.design_feedback) >= n:
                return j
            time.sleep(0.02)
        raise AssertionError(P.read_job(sid))

    j = wait_status("waiting_review")
    assert P.step_of(j, "sample_review")["status"] == "waiting"
    P.write_decision(sid, "revise", "标题再大一点")
    wait_status("waiting_review", 2)
    P.write_decision(sid, "approve")
    t.join(10)
    job = P.read_job(sid)
    assert job["status"] == "done"
    assert fk.design_feedback == [None, ["标题再大一点"]]
    assert job["sample_feedback"] == ["标题再大一点"]
    assert P.step_of(job, "sample_review")["status"] == "done"


def test_step_failure_marks_job_failed(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    fk.fail_sections = True
    sid = make(fk)
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "failed" and "worker exploded" in job["error"]
    assert P.step_of(job, "sections")["status"] == "failed"
    assert P.step_of(job, "review")["status"] == "pending"
    assert "Traceback" in (P.site_dir(sid) / "pipeline.log").read_text()


def test_missing_asset_fails(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    sid = make(fk, assets=["nope-x"])
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "failed" and "nope-x" in job["error"]


def test_non_deployable_asset_makes_site_local_only(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    fk.assets["hero-a"]["deploy_ok"] = False
    sid = make(fk, assets=["hero-a"])
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "done" and job["local_only"] is True
    assert "许可证不允许部署" in P.step_of(job, "assets")["note"]


def test_no_assets_procedural_only(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    sid = make(fk)
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "done"
    assert P.step_of(job, "assets")["note"] == "不用模型，只用程序化场景"
    assert not any(c[0] == "optimize" for c in fk.calls)


def test_evaluate_error_keeps_site_done(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    fk.eval_raises = True
    sid = make(fk)
    P.run(sid)
    job = P.read_job(sid)
    assert job["status"] == "done"
    assert P.step_of(job, "evaluate")["status"] == "failed"
    assert job["eval"]["error"] == "eval broke"


def test_preset_passed_to_design(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    sid = make(fk, style_preset="blueprint")
    P.run(sid)
    assert ("design", "blueprint") in fk.calls
    assert P.read_job(sid)["preset_id"] == "blueprint"
    sid = make(fk)   # auto: picked from the plan's site_type (story)
    P.run(sid)
    assert ("design", "minimal-editorial") in fk.calls


def test_support_model_reduced_to_support_budget(monkeypatch, tmp_path):
    fk = Fakes(tmp_path)
    setup(monkeypatch, tmp_path, fk)
    fk.assets["hero-a"]["web"] = {"file": "web.glb", "triangles": 120_000}
    fk.assets["prop-b"]["web"] = {"file": "web.glb", "triangles": 120_000}
    P.run(make(fk, assets=["hero-a", "prop-b"]))
    assert ("optimize", "prop-b", P.SUPPORT_TRIS) in fk.calls
    assert not any(c[0] == "optimize" and c[1] == "hero-a" for c in fk.calls)


def test_create_job_validation(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    with pytest.raises(ValueError):
        P.create_job(P.new_id(), "t", site_type="movie", start=False)
    with pytest.raises(ValueError):
        P.create_job(P.new_id(), "t", style_preset="no-such-preset", start=False)
    with pytest.raises(ValueError):
        P.create_job(P.new_id(), "t", sections=11, start=False)
    with pytest.raises(ValueError):
        P.create_job(P.new_id(), "t", assets=[{"id": "a", "role": "boss"}], start=False)
    j = P.create_job(P.new_id(), "t", assets=["a", "b"], start=False)
    assert [a["role"] for a in j["assets"]] == ["hero", "support"]
    assert j["status"] == "queued" and j["kind"] == "site"


def test_recover(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    a = P.create_job(P.new_id(), "running", start=False)
    a["status"] = "running"
    a["steps"][0]["status"] = "running"
    P.save(a)
    b = P.create_job(P.new_id(), "waiting", sample_review=True, start=False)
    b["status"] = "waiting_review"
    P.step_of(b, "sample_review")["status"] = "waiting"
    P.save(b)
    c = P.create_job(P.new_id(), "recording", start=False)
    c["status"] = "done"
    P.step_of(c, "record")["status"] = "running"
    c["deploy"] = {"status": "running"}
    P.save(c)
    d = P.create_job(P.new_id(), "done", start=False)
    d["status"] = "done"
    P.save(d)
    assert P.recover() == 3
    ja, jb, jc, jd = (P.read_job(x["id"]) for x in (a, b, c, d))
    assert ja["status"] == "failed" and ja["steps"][0]["status"] == "failed" and "运行" in ja["error"]
    assert jb["status"] == "failed" and "样张" in jb["error"]
    assert P.step_of(jb, "sample_review")["status"] == "failed"
    assert jc["status"] == "done" and P.step_of(jc, "record")["status"] == "failed"
    assert jc["deploy"]["status"] == "failed"
    assert jd["status"] == "done"
    assert P.recover() == 0


def test_list_and_delete(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    a = P.create_job(P.new_id(), "one", start=False)
    (tmp_path / "sites" / "_assets").mkdir()
    assert [j["id"] for j in P.list_jobs()] == [a["id"]]
    assert P.delete_job(a["id"]) and not P.list_jobs()
    assert not P.delete_job("../etc")


# ---------------------------------------------------------------- record (real render)

PAGE = """<!doctype html><html><body style="margin:0"><canvas id="c"></canvas>
<script type="module">
import { k } from './lib/k.js';
const c = document.getElementById('c'); c.width = innerWidth; c.height = innerHeight;
const gl = c.getContext('webgl', {preserveDrawingBuffer: true});
window.__seek = (p) => { gl.clearColor(p * k, 0.2, 1 - p, 1); gl.clear(gl.COLOR_BUFFER_BIT); };
window.__seek(0);
</script></body></html>"""


def test_record_dist_real(tmp_path):
    from app.site import record as REC
    dist = tmp_path / "dist"
    (dist / "lib").mkdir(parents=True)
    (dist / "index.html").write_text(PAGE)
    (dist / "lib" / "k.js").write_text("export const k = 1;")
    out = tmp_path / "rec.mp4"
    r = REC.record_dist(dist, out, seconds=1, fps=10, width=320, height=180)
    assert r["frames"] == 10 and out.exists() and not r["errors"]
    probe = subprocess.check_output([core.FFPROBE, "-v", "error", "-count_frames", "-select_streams",
                                     "v:0", "-show_entries", "stream=nb_read_frames,width,height,r_frame_rate",
                                     "-of", "json", str(out)])
    s = json.loads(probe)["streams"][0]
    assert (s["width"], s["height"], int(s["nb_read_frames"]), s["r_frame_rate"]) == (320, 180, 10, "10/1")
    # first frame blue-ish, last frame red-ish: the page was really seeked frame by frame
    def rgb(n):
        raw = subprocess.check_output([core.FFMPEG, "-v", "error", "-i", str(out),
                                       "-vf", f"select=eq(n\\,{n}),scale=1:1", "-frames:v", "1",
                                       "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
        return tuple(raw[:3])
    first, last = rgb(0), rgb(9)
    assert first[2] > first[0] + 100 and last[0] > last[2] + 100


def test_record_needs_seek(tmp_path, monkeypatch):
    from app.site import record as REC
    monkeypatch.setattr(REC, "LOAD_TIMEOUT_MS", 1500)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><script>throw new Error('boom')</script></html>")
    with pytest.raises(RuntimeError, match="__seek"):
        REC.record_dist(dist, tmp_path / "x.mp4", seconds=1, fps=2, width=64, height=64)
    assert not (tmp_path / "x.mp4").exists()


def test_record_serve_file_stays_in_dist(tmp_path):
    from app.site import record as REC
    dist = tmp_path / "dist"
    (dist / "a").mkdir(parents=True)
    (dist / "index.html").write_text("i")
    (dist / "a" / "b.js").write_text("b")
    (tmp_path / "secret.txt").write_text("s")
    (dist / "link.txt").symlink_to(tmp_path / "secret.txt")
    o = REC.ORIGIN
    assert REC.serve_file(dist, f"{o}/") == (dist / "index.html").resolve()
    assert REC.serve_file(dist, f"{o}/a/b.js?x=1") == (dist / "a" / "b.js").resolve()
    for bad in ("/../secret.txt", "/%2e%2e/secret.txt", "/a/../../secret.txt", "/link.txt", "/a",
                "/a%5c..%5csecret.txt", "/nope.js"):
        assert REC.serve_file(dist, o + bad) is None, bad


def test_record_site_writes_mp4(monkeypatch, tmp_path):
    from app.site import record as REC
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    sid = P.create_job(P.new_id(), "t", start=False)["id"]
    with pytest.raises(RuntimeError, match="dist"):
        REC.record(sid, seconds=1)
    dist = P.site_dir(sid) / "dist" / "lib"
    dist.mkdir(parents=True)
    (dist.parent / "index.html").write_text(PAGE)
    (dist / "k.js").write_text("export const k = 1;")
    p = REC.record(sid, seconds=0.5, fps=4, width=160, height=90)
    assert p == P.site_dir(sid) / "record.mp4" and p.stat().st_size > 0
    assert json.loads((P.site_dir(sid) / "record_errors.json").read_text()) == []
