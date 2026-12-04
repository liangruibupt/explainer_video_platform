"""Site jobs (docs/SITE_CONTRACT.md §2, §9): data/sites/<id>/ with a job.json shaped like the
explainer jobs (steps, status, note, error) and the same startup-recovery rule.

Steps: research, plan + assets (in parallel), design, [sample_review], sections, review,
package, evaluate, record. The parts A-E are imported lazily inside the steps, so this module
and its tests work while they are built in parallel (tests monkeypatch them).
"""
from __future__ import annotations

import inspect
import json
import re
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import pipeline as _core

ROOT = _core.DATA / "sites"          # data/sites/<id>/ ; tests monkeypatch it
PRESETS = Path(__file__).resolve().parent / "presets"
SITE_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")
SITE_TYPES = ("auto", "showcase", "story", "place", "brand")
LIVE = ("queued", "running", "waiting_review")
HERO_TRIS, SUPPORT_TRIS = 150_000, 30_000   # web.glb budgets (contract §3.2)
REVIEW_POLL_SECONDS = 2.0
MAX_SAMPLE_REVISIONS = 3
RECORD_SECONDS = 30

STEPS = [
    ("research", "理解需求 + 联网检索"),
    ("plan", "Opus 5.5 规划网站（节、镜头、文案）"),
    ("assets", "导入与优化模型（真实尺寸、减面压缩）"),
    ("design", "样张与设计约定"),
    ("sample_review", "人工确认样张"),
    ("sections", "sub-agent 并行写各节"),
    ("review", "统一检查"),
    ("package", "打包静态网站"),
    ("evaluate", "评估测试"),
    ("record", "滚动录屏 MP4"),
]
_lock = threading.Lock()


# ---------------------------------------------------------------- job files

def site_dir(site_id: str) -> Path:
    return ROOT / site_id


def valid_id(site_id) -> bool:
    return isinstance(site_id, str) and bool(SITE_ID.fullmatch(site_id))


def new_id() -> str:
    import uuid
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def read_job(site_id: str) -> dict:
    if not valid_id(site_id):
        return {}
    p = site_dir(site_id) / "job.json"
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        return {}


def list_jobs() -> list:
    if not ROOT.exists():
        return []
    jobs = [read_job(p.name) for p in ROOT.iterdir() if valid_id(p.name) and (p / "job.json").exists()]
    return sorted([j for j in jobs if j], key=lambda j: j.get("created", 0), reverse=True)


def save(job: dict) -> None:
    with _lock:
        job["updated"] = time.time()
        p = site_dir(job["id"]) / "job.json"
        tmp = p.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1, default=str))
        tmp.replace(p)


def step_of(job: dict, key: str) -> dict | None:
    return next((x for x in job["steps"] if x["key"] == key), None)


def preset_ids() -> list[str]:
    return sorted(p.stem for p in PRESETS.glob("*.json")) if PRESETS.is_dir() else []


def load_preset(pid: str | None) -> dict | None:
    if not pid or pid == "auto" or pid not in preset_ids():
        return None
    try:
        return json.loads((PRESETS / f"{pid}.json").read_text()) | {"id": pid}
    except (OSError, ValueError):
        return None


def create_job(site_id: str, topic: str, brief: str = "", *, language: str = "中文",
               site_type: str = "auto", style_preset: str = "auto", assets: list | None = None,
               sections: int = 6, sample_review: bool = False, record: bool = False,
               record_seconds: int = RECORD_SECONDS, local_only: bool = False,
               start: bool = True) -> dict:
    """assets: [{"id": <site asset id>, "role": "hero"|"support"}] (role defaults: the first
    asset is the hero). Unknown site types / presets raise ValueError; asset ids are checked by
    the assets step (part A's load_asset)."""
    if site_type not in SITE_TYPES:
        raise ValueError(f"unknown site type: {site_type}")
    style_preset = style_preset or "auto"
    if style_preset != "auto" and style_preset not in preset_ids():
        raise ValueError(f"unknown style preset: {style_preset}")
    if not 4 <= int(sections) <= 10:
        raise ValueError("sections must be 4-10")
    rows = []
    for k, a in enumerate(assets or []):
        a = {"id": a} if isinstance(a, str) else dict(a)
        role = a.get("role") or ("hero" if k == 0 else "support")
        if role not in ("hero", "support"):
            raise ValueError(f"unknown asset role: {role}")
        rows.append({"id": str(a["id"]), "role": role})
    d = site_dir(site_id)
    d.mkdir(parents=True, exist_ok=False)
    job = {"id": site_id, "kind": "site", "topic": topic, "brief": brief, "language": language,
           "site_type": site_type, "site_type_resolved": None,
           "style_preset": style_preset, "preset_id": None if style_preset == "auto" else style_preset,
           "assets": rows, "sections": int(sections), "sample_review": bool(sample_review),
           "record": bool(record), "record_seconds": int(record_seconds),
           "local_only": bool(local_only),
           "status": "queued", "created": time.time(), "updated": time.time(),
           "steps": [{"key": k, "label": l, "status": "pending"} for k, l in STEPS
                     if k != "sample_review" or sample_review],
           "error": None, "title": None, "eval": None, "deploy": None, "recorded": None}
    save(job)
    if start:
        threading.Thread(target=run, args=(site_id,), daemon=True).start()
    return job


def delete_job(site_id: str) -> bool:
    d = site_dir(site_id)
    if not valid_id(site_id) or not (d / "job.json").exists():
        return False
    shutil.rmtree(d)
    return True


def recover() -> int:
    """Server start: a site job left queued / running / waiting_review (or a record or deploy
    still running) by a dead process has lost its thread, so it is marked failed (same rule as
    pipeline.recover for explainer jobs). Returns the number of jobs changed."""
    n = 0
    for job in list_jobs():
        changed = False
        if job.get("status") in LIVE:
            for s in job.get("steps", []):
                if s.get("status") in ("running", "waiting"):
                    s["status"] = "failed"
            was = job["status"]
            job["status"] = "failed"
            job["error"] = ("服务重启时任务还在等待样张确认，已中断，可以用同一主题重做"
                            if was == "waiting_review" else "服务重启时任务还在运行，已中断，可以用同一主题重做")
            changed = True
        else:  # a finished job whose optional record / deploy thread died
            s = step_of(job, "record")
            if s and s.get("status") == "running":
                s["status"], s["note"] = "failed", "服务重启时录屏中断，可以重新录"
                changed = True
            dep = job.get("deploy") or {}
            if dep.get("status") == "running":
                job["deploy"] = dep | {"status": "failed", "error": "服务重启时部署中断，可以重新部署"}
                changed = True
        if changed:
            save(job)
            n += 1
    return n


# ---------------------------------------------------------------- helpers

class Note:
    def __init__(self, d: Path):
        self.log = d / "pipeline.log"

    def __call__(self, msg: str) -> None:
        with _lock, self.log.open("a") as f:
            f.write(str(msg) + "\n")


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str))


def _call(fn, *args, **kw):
    """fn(*args, **kw) with only the keyword arguments fn accepts (optional contract extras)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kw)
    if any(p.kind is p.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kw)
    return fn(*args, **{k: v for k, v in kw.items() if k in params})


def _issue_section(i: dict):
    return i.get("section") or i.get("scene")


def errors_by_section(issues: list, sev: str = "error") -> dict:
    out: dict = {}
    for i in issues or []:
        if isinstance(i, dict) and i.get("severity") == sev:
            out.setdefault(_issue_section(i), []).append(i)
    return out


def kit_api() -> list:
    """The kit API description part C publishes for the prompts (page.KIT_API or
    page.kit_api()); [] while it does not exist."""
    try:
        from . import page
    except ImportError:
        return []
    v = getattr(page, "KIT_API", None)
    if v is None and callable(getattr(page, "kit_api", None)):
        v = page.kit_api()
    return list(v or [])


def _design_out(d: Path, ds) -> tuple[dict, str | None, str]:
    """(theme, sample_id, sample_src) from make_design's result and its files."""
    ds = ds if isinstance(ds, dict) else getattr(ds, "__dict__", {}) or {}
    theme = ds.get("theme")
    if not isinstance(theme, dict) and (d / "theme.json").exists():
        theme = json.loads((d / "theme.json").read_text())
    sample_id = ds.get("sample_id")
    src = ds.get("sample_src") or ds.get("sample_code") or ""
    if sample_id and not src and (d / "sections" / f"{sample_id}.js").exists():
        src = (d / "sections" / f"{sample_id}.js").read_text()
    return theme or {}, sample_id, src


def _wait_decision(p: Path) -> dict:
    while True:
        if p.exists():
            try:
                dec = json.loads(p.read_text())
            except (OSError, ValueError):
                dec = None
            if isinstance(dec, dict) and dec.get("action") in ("approve", "revise"):
                return dec
            if dec is not None:
                p.unlink(missing_ok=True)
        time.sleep(REVIEW_POLL_SECONDS)


def write_decision(site_id: str, action: str, note: str = "") -> None:
    dd = site_dir(site_id) / "design"
    dd.mkdir(parents=True, exist_ok=True)
    tmp = dd / "decision.json.tmp"
    tmp.write_text(json.dumps({"action": action, "note": note.strip()[:2000], "at": time.time()},
                              ensure_ascii=False))
    tmp.replace(dd / "decision.json")


def used_assets(site_id: str) -> list[dict]:
    """asset.json of every asset the job uses (part A's load_asset); missing ones are left out."""
    from . import assets as A
    out = []
    for a in read_job(site_id).get("assets") or []:
        try:
            m = A.load_asset(a["id"])
        except Exception:  # noqa: BLE001 - a deleted asset is reported by the caller
            m = None
        if m:
            out.append(m)
    return out


def credits_rows(metas: list[dict]) -> list[dict]:
    keys = ("id", "name", "source", "author", "author_url", "url", "license", "license_url",
            "deploy_ok", "attribution")
    return [{k: m.get(k) for k in keys} for m in metas]


# ---------------------------------------------------------------- steps

class Run:
    """One pipeline run; the step methods are split out so tests can drive them."""

    def __init__(self, site_id: str):
        self.id = site_id
        self.d = site_dir(site_id)
        self.job = read_job(site_id)
        self.note = Note(self.d)
        self.facts: dict = {}
        self.plan: dict = {}
        self.metas: list[dict] = []
        self.theme: dict = {}
        self.sd = None
        self.sample_id: str | None = None
        self.sample_src = ""
        self.sources: dict = {}
        self.groups: list = []
        self.workers: list = []

    # -- bookkeeping
    def step(self, key: str, fn) -> None:
        """Runs one step; records its wall time and the Bedrock usage measured meanwhile
        (llm.usage_totals; steps that run in parallel, plan and assets, share the meter)."""
        from .. import llm
        s = step_of(self.job, key)
        if s is None:
            return
        s["status"], s["started"] = "running", time.time()
        u0 = llm.usage_totals()
        save(self.job)
        try:
            fn()
        except Exception:
            s["status"] = "failed"
            s["usage"] = llm.usage_delta(u0)
            raise
        s["status"], s["ended"] = "done", time.time()
        s["seconds"] = round(s["ended"] - s["started"], 1)
        s["usage"] = llm.usage_delta(u0)
        save(self.job)

    def skip(self, key: str, why: str = "") -> None:
        s = step_of(self.job, key)
        if s:
            s["status"] = "skipped"
            if why:
                s["note"] = why
            save(self.job)

    def set_note(self, key: str, text: str) -> None:
        s = step_of(self.job, key)
        if s is not None:
            s["note"] = text

    # -- research
    def research(self) -> None:
        from ..canvas import research
        r = research.research(self.job["topic"], self.job.get("brief", ""), self.job["language"],
                              log=self.note)
        _write_json(self.d / "research" / "facts.json", r)
        self.facts = r
        nq, nf = len(r.get("queries") or []), len(r.get("facts") or [])
        self.job["research"] = {"searched": bool(r.get("searched")), "queries": nq, "facts": nf,
                                "error": r.get("error")}
        self.set_note("research", f"检索 {nq} 次，{nf} 条事实" if r.get("searched")
                      else f"没有联网检索，使用模型知识（{nf} 条事实）")

    # -- plan + assets in parallel
    def load_metas(self) -> None:
        from . import assets as A
        metas, missing = [], []
        for a in self.job.get("assets") or []:
            try:
                m = A.load_asset(a["id"])
            except Exception:  # noqa: BLE001
                m = None
            if not m:
                missing.append(a["id"])
            else:
                metas.append(m | {"role": a.get("role", "support")})
        if missing:
            raise RuntimeError("找不到模型资产：" + "、".join(missing))
        self.metas = metas

    def write_plan(self, metas: list | None = None) -> None:
        from . import plan as P
        metas = self.metas if metas is None else metas
        st = self.job.get("site_type") or "auto"
        # write_plan does its own repair round (one more Opus call) and the deterministic last
        # resort; what is still wrong is in plan["problems"] and goes to the global review.
        plan = P.write_plan(self.job["topic"], self.job.get("brief", ""), metas, self.facts,
                            sections=self.job["sections"], language=self.job["language"],
                            log=self.note, site_type=st)
        problems = list(plan.get("problems") or [])
        _write_json(self.d / "plan.json", plan)
        _write_json(self.d / "plan_problems.json", problems)
        self.plan = plan
        self.job["title"] = plan.get("title")
        self.job["site_type_resolved"] = plan.get("site_type")
        n = len(plan.get("sections") or [])
        self.set_note("plan", f"{plan.get('site_type', '?')}，{n} 节"
                      + (f"，{len(problems)} 个问题未解决（交给统一检查）" if problems else ""))

    def optimize_assets(self) -> None:
        from . import assets as A
        if not self.metas:
            self.set_note("assets", "不用模型，只用程序化场景")
            return
        # Contract §3.2: hero ≤ HERO_TRIS, support ≤ SUPPORT_TRIS. The frame budget (400k) counts
        # the shadow pass too, so every model is drawn twice: a compare shot with a 124k hero and
        # a 124k support model measured 573k in acceptance; the support budget is what keeps it in.
        out = []
        for m in self.metas:
            web = m.get("web") or {}
            tris = int(web.get("triangles") or 0)
            budget = HERO_TRIS if m.get("role") == "hero" else SUPPORT_TRIS
            if web.get("file") and 0 < tris <= budget:
                out.append(m)
                continue
            r = A.optimize(m["id"], budget, log=self.note)
            out.append((r or A.load_asset(m["id"])) | {"role": m.get("role")})
        self.metas = out
        tris = sum(int((m.get("web") or {}).get("triangles") or 0) for m in out)
        blocked = [m["id"] for m in out if m.get("deploy_ok") is False]
        if blocked and not self.job.get("local_only"):
            self.job["local_only"] = True  # a non-deployable model makes the site local-only
        unsized = (self.job.get("asset_sizes") or {}).get("unsized") or []
        self.set_note("assets", f"{len(out)} 个模型，共 {tris:,} 个三角形"
                      + (f"；{len(unsized)} 个没有查到真实尺寸，保持原尺寸" if unsized else "")
                      + (f"；{len(blocked)} 个许可证不允许部署，网站只能本地预览" if blocked else ""))

    def plan_and_assets(self) -> None:
        """plan only needs the sizes and part lists of asset.json, so it runs while the models
        are optimized; both steps show as running at once."""
        self.load_metas()
        errs: list = []

        def guarded(key, fn):
            try:
                self.step(key, fn)
            except Exception as e:  # noqa: BLE001 - re-raised after both threads end
                self.note(traceback.format_exc())
                errs.append(e)

        ready = threading.Event()

        def assets_step():
            try:
                self.prepare_assets()   # sizes + part names: what plan needs, cached in asset.json
            finally:
                ready.set()
            self.optimize_assets()

        t = threading.Thread(target=guarded, args=("assets", assets_step), daemon=True)
        t.start()
        ready.wait()
        raw = list(self.metas)  # plan reads these; optimize_assets replaces self.metas when done
        guarded("plan", lambda: self.write_plan(raw))
        t.join()
        if errs:
            raise errs[0]

    def prepare_assets(self) -> None:
        """Before plan: real sizes from research facts (set_real_size rebuilds web.glb) and
        named parts from the vision labeller for models that have none. Both are stored in
        asset.json, so a model is sized and labelled once. Failures are noted, never fatal."""
        from . import assets as A
        if not self.metas:
            return
        notes = []
        try:
            sized = A.apply_sizes(A.sizes_from_facts(self.metas, self.facts, log=self.note), log=self.note)
            notes += [f"{s['asset']} {s['axis']} {s['value']} 米（{s['fact']}）" for s in sized]
        except Exception as e:  # noqa: BLE001
            self.note(f"assets: sizing failed: {e}")
        for m in self.metas:
            if not any(p.get("source") == "vision" for p in A.load_asset(m["id"]).get("parts") or []):
                try:
                    A.label_parts(m["id"], log=self.note, language=self.job.get("language", "中文"))
                except Exception as e:  # noqa: BLE001 - plan falls back to node-derived parts
                    self.note(f"assets: labelling {m['id']} failed: {e}")
        self.metas = [A.load_asset(m["id"]) | {"role": m.get("role", "support")} for m in self.metas]
        missing = [m["id"] for m in self.metas if not m.get("real_size_m")]
        self.job["asset_sizes"] = {"from_facts": notes, "unsized": missing}
        save(self.job)

    # -- design + human gate
    def context(self):
        from . import workers as W
        self.sd = W.SiteContext(d=self.d, plan=self.plan, theme=self.theme, assets=self.metas,
                                facts=self.facts, kit_api=kit_api())
        return self.sd

    def design(self, feedback: list | None = None) -> None:
        from . import design as D
        from . import presets as PR
        sd = self.sd or self.context()
        # "auto" -> presets.pick over the plan (site_type, then scene.world)
        preset = PR.resolve(self.job.get("style_preset") or "auto", self.plan)
        self.job["preset_id"] = (preset or {}).get("id")
        ds = D.make_design(sd, log=self.note, feedback=list(feedback) if feedback else None,
                           preset=preset)
        self.theme, self.sample_id, self.sample_src = _design_out(self.d, ds)
        sd.theme = self.theme
        info = ds if isinstance(ds, dict) else {}
        left = sum(len(v) for v in errors_by_section(info.get("issues") or []).values())
        self.set_note("design", f"样板节 {self.sample_id or '—'}，{info.get('rounds', '?')} 轮"
                      + (f"，{left} 个 error 未解决" if left else "")
                      + (f"，按意见重做 {len(feedback)} 次" if feedback else ""))

    def sample_review(self) -> None:
        s = step_of(self.job, "sample_review")
        if s is None:
            return
        p = self.d / "design" / "decision.json"
        p.unlink(missing_ok=True)
        feedback: list = []
        s["started"] = time.time()
        while True:
            s["status"] = "waiting"
            s["note"] = "等待人工确认样张" + (f"（已重做 {len(feedback)} 次）" if feedback else "")
            self.job["status"] = "waiting_review"
            save(self.job)
            dec = _wait_decision(p)
            p.unlink(missing_ok=True)
            text = str(dec.get("note") or "").strip()[:2000]
            self.note(f"sample_review: {dec['action']} {text!r}")
            self.job["status"] = "running"
            if dec["action"] == "approve":
                s["status"], s["ended"] = "done", time.time()
                s["note"] = "已通过" + (f"（重做 {len(feedback)} 次后）" if feedback else "")
                save(self.job)
                return
            if len(feedback) >= MAX_SAMPLE_REVISIONS:
                raise RuntimeError("样张修改次数已达上限")
            feedback.append(text or "请整体改进样张")
            self.job["sample_feedback"] = list(feedback)
            s["status"], s["note"] = "running", f"按意见重做样张（第 {len(feedback)} 次）"
            sd_step = step_of(self.job, "design")
            sd_step["status"] = "running"
            save(self.job)
            self.design(feedback)
            sd_step["status"], sd_step["ended"] = "done", time.time()

    # -- sections + review
    def write_sources(self) -> None:
        sdir = self.d / "sections"
        sdir.mkdir(exist_ok=True)
        for sid, src in self.sources.items():
            if src:
                (sdir / f"{sid}.js").write_text(src)

    def sections(self) -> None:
        from . import workers as W
        self.groups = W.plan_groups(self.plan, self.sample_id)
        srcs, ws = W.run_workers(self.sd, self.groups, self.sample_src, log=self.note)
        self.sources = dict(srcs or {})
        if self.sample_id and not self.sources.get(self.sample_id):
            self.sources[self.sample_id] = self.sample_src
        self.workers = list(ws or [])
        self.write_sources()
        ids = [s.get("id") for s in self.plan.get("sections") or []]
        fb = sum(1 for i in ids if not self.sources.get(i))
        self.set_note("sections", f"{len(self.groups)} 组 sub-agent，{len(ids)} 节"
                      + (f"，{fb} 节用标题节兜底" if fb else ""))

    def _sample_worker(self):
        """A fresh one-section SectionWorker for the design sample (reference: the design's
        sample source; its revise() starts a new conversation from sections/<sample>.js).
        Its index follows the group workers so its agents/g<k>.json does not overwrite theirs."""
        from . import workers as W
        try:
            return W.SectionWorker(self.sd or self.context(), len(self.workers), [self.sample_id],
                                   self.sample_src, log=self.note)
        except Exception as e:  # noqa: BLE001 - no sample worker means the sample keeps its source
            self.note(f"sample worker failed: {e}")
            return None

    def review(self) -> None:
        """global review -> the owning workers revise their error sections once (in parallel;
        the design sample, in no group, gets its own fresh one-section worker) -> one more review -> per section keep the version with fewer errors."""
        from . import review as R
        rv = R.global_review(self.sd, self.sources, self.groups, log=self.note) or {}
        issues = rv.get("issues") or []
        errs = errors_by_section(issues)
        final, final_issues, kept = dict(self.sources), list(issues), {}
        owner = {}
        for w, g in zip(self.workers, self.groups):
            for sid in g:
                owner[sid] = w
        # the design sample is in no group: give it its own one-section worker when it has errors
        sample = self.sample_id
        if sample and sample in errs and sample not in owner and self.sources.get(sample):
            w = self._sample_worker()
            if w is not None:
                owner[sample] = w
        todo: dict = {}
        for sid, iss in errs.items():
            w = owner.get(sid)
            if w is not None and callable(getattr(w, "revise", None)):
                todo.setdefault(id(w), (w, []))[1].extend(iss)
        if todo:
            def one(item):
                w, iss = item
                try:
                    return w.revise(iss) or {}
                except Exception as e:  # noqa: BLE001 - a failed revision keeps the old source
                    self.note(f"revise failed: {e}")
                    return {}
            cand = dict(self.sources)
            with ThreadPoolExecutor(max_workers=max(1, min(4, len(todo)))) as ex:
                for res in ex.map(one, list(todo.values())):
                    for sid, src in (res or {}).items():
                        if src and sid in cand:
                            cand[sid] = src
            changed = [sid for sid in cand if cand[sid] != self.sources.get(sid)]
            if changed:
                rv2 = R.global_review(self.sd, cand, self.groups, log=self.note) or {}
                iss2 = rv2.get("issues") or []
                errs2 = errors_by_section(iss2)
                for sid in changed:
                    better = len(errs2.get(sid, [])) < len(errs.get(sid, []))
                    kept[sid] = "revised" if better else "original"
                    if better:
                        final[sid] = cand[sid]
                final_issues = [i for i in iss2 if kept.get(_issue_section(i)) != "original"] + \
                    [i for i in issues if kept.get(_issue_section(i)) == "original"]
        before = sum(len(v) for v in errs.values())
        left = sum(len(v) for v in errors_by_section(final_issues).values())
        warns = sum(len(v) for v in errors_by_section(final_issues, "warn").values())
        self.sources = final
        self.write_sources()
        _write_json(self.d / "review" / "final.json",
                    {"issues": final_issues, "errors_before": before, "errors_left": left,
                     "fixed": max(0, before - left), "warns": warns, "kept": kept,
                     "summary": rv.get("summary", "")})
        if not before:
            self.set_note("review", f"无 error，{warns} 个 warn")
        else:
            self.set_note("review", f"{max(0, before - left)} 个 error 已修复，{warns} 个 warn"
                          + (f"，{left} 个 error 未解决" if left else ""))

    # -- package, evaluate, record
    def package(self) -> None:
        from . import page as C
        index = C.build_page(self.d, self.plan, self.theme, self.sources, self.metas)
        dist = Path(index).parent
        from . import evaluate as E
        credits = E.write_credits(self.d, self.plan, self.metas, self.theme)
        files = [p for p in dist.rglob("*") if p.is_file()]
        size = sum(p.stat().st_size for p in files)
        self.job["dist"] = {"files": len(files), "bytes": size,
                            "credits": bool(credits) or (dist / "credits.html").exists()}
        self.set_note("package", f"{len(files)} 个文件，{size / 1e6:.1f} MB")

    def evaluate(self) -> None:
        """eval/report.* through part E. A failing evaluation does not fail the finished site."""
        from .. import llm
        s = step_of(self.job, "evaluate")
        s["status"], s["started"] = "running", time.time()
        u0 = llm.usage_totals()
        save(self.job)
        try:
            from . import evaluate as E
            r = E.evaluate(self.d, plan=self.plan, theme=self.theme, assets=self.metas,
                           facts=self.facts, local_only=bool(self.job.get("local_only")),
                           log=self.note) or {}
            checks = r.get("checks") or []
            self.job["eval"] = {"passed": bool(r.get("passed")), "deployable": bool(r.get("deployable")),
                                "failed": list(r.get("failed") or []),
                                "soft_failed": list(r.get("soft_failed") or []),
                                "skipped": list(r.get("skipped") or [])}
            s["note"] = (f"通过 {sum(1 for c in checks if c.get('ok'))}/{len(checks)} 项"
                         + (f"，必须项未过：{'、'.join(r['failed'])}" if r.get("failed") else ""))
            s["status"] = "done"
        except Exception as e:  # noqa: BLE001
            self.note(traceback.format_exc())
            self.job["eval"] = {"passed": False, "failed": [], "error": str(e)[:300]}
            s["status"], s["note"] = "failed", f"评估出错：{str(e)[:80]}"
        s["ended"] = time.time()
        s["seconds"] = round(s["ended"] - s["started"], 1)
        s["usage"] = llm.usage_delta(u0)
        save(self.job)

    def record(self) -> None:
        from . import record as REC
        p = REC.record(self.id, seconds=int(self.job.get("record_seconds") or RECORD_SECONDS),
                       log=self.note)
        self.job["recorded"] = {"file": Path(p).name, "at": time.time()}
        self.set_note("record", f"{Path(p).stat().st_size / 1e6:.1f} MB")

    # -- the whole run
    def __call__(self) -> None:
        from .. import llm
        job = self.job
        job["status"] = "running"
        u0, t0 = llm.usage_totals(), time.time()
        save(job)
        try:
            self.step("research", self.research)
            self.plan_and_assets()
            self.context()
            self.step("design", self.design)
            if job.get("sample_review"):
                self.sample_review()
            self.step("sections", self.sections)
            self.step("review", self.review)
            self.step("package", self.package)
            self.evaluate()
            job["status"] = "done"
            job["usage"] = llm.usage_delta(u0)
            job["seconds"] = round(time.time() - t0, 1)
            save(job)
            if job.get("record"):
                try:
                    self.step("record", self.record)
                except Exception as e:  # noqa: BLE001 - the site itself is finished
                    self.note(traceback.format_exc())
                    self.set_note("record", f"录屏失败：{str(e)[:80]}")
            else:
                self.skip("record", "未选择录屏，可以在完成后点「录屏」")
        except Exception as e:  # noqa: BLE001 - surface any step failure to the UI
            for s in job["steps"]:
                if s["status"] in ("running", "waiting"):
                    s["status"] = "failed"
            job["status"], job["error"] = "failed", f"{e}"
            self.note(traceback.format_exc())
        save(job)


def run(site_id: str) -> None:
    Run(site_id)()


def start_record(site_id: str, seconds: int = RECORD_SECONDS, to_library: bool = False) -> dict:
    """Records a finished site in a thread (the job's record step shows the progress)."""
    job = read_job(site_id)
    s = step_of(job, "record")
    s.update(status="running", started=time.time(), note=f"{seconds} 秒")
    job["record_seconds"] = int(seconds)
    save(job)

    def go():
        r = Run(site_id)
        try:
            r.record()
            if to_library:
                from ..assets import store
                meta = store.ingest(site_dir(site_id) / "record.mp4", "record.mp4",
                                    name=f"{job.get('title') or job['topic']}（网站录屏）",
                                    source={"type": "site", "site_id": site_id})
                r.job["recorded"]["library_id"] = meta.get("id")
            st = step_of(r.job, "record")
            st["status"], st["ended"] = "done", time.time()
        except Exception as e:  # noqa: BLE001
            r.note(traceback.format_exc())
            st = step_of(r.job, "record")
            st["status"], st["note"] = "failed", f"录屏失败：{str(e)[:80]}"
        save(r.job)
    threading.Thread(target=go, daemon=True).start()
    return job
