"""Section sub-agents of the Cinematic 3D Website generator (docs/SITE_CONTRACT.md §7).

Each SectionWorker owns 1-2 neighbouring sections of the plan and runs a Bedrock tool-use loop:
it writes the section's ES module (setup / update / teardown, §5.2), checks it (check_section),
looks at scroll stills of it rendered in software WebGL (render_stills), fixes it and submits it
(submit). The conversation stays on the worker so the global review can send it issues later
(revise) and the model keeps everything it already knows.

The generic machinery is reused from the Canvas fine mode by import (app.canvas.workers
.SceneWorker: notes, message bookkeeping, image pruning, best-version keeping, rounds, the
agents/g<k>.json report). This module only adds what is different for a 3D website: the
SiteContext, the tool set, the prompts, the section render and where the code is written.

SiteContext       -> what design, workers and review need to build pages of one site job
plan_groups(...)  -> contiguous groups of 1-2 section ids (the design sample is not grouped)
SectionWorker     -> run() / revise(issues); writes sections/<id>.js, agents/g<k>.json
run_workers(...)  -> all groups in parallel; a failing worker never kills the others
"""
from __future__ import annotations

import json
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ..canvas import workers as CW

RUN_TURNS = 12          # model turns per run()
REVISE_TURNS = 6        # model turns per revise()
RENDERS_PER_SECTION = 4  # render_stills calls per section per run() / revise()
MAX_PS = 5              # stills per render_stills call (contract: ps <= 5)
KEEP_IMAGE_RESULTS = 2  # older render results lose their images (keeps the context small)
TURN_TOKENS = 32000     # max_tokens of one model turn
DEFAULT_PS = [0.05, 0.3, 0.55, 0.8, 0.98]
SUBMIT_PS = [0.02, 0.5, 0.98]
STILL_W, STILL_H = 1600, 900
HEAVY_KINDS = ("parts", "compare", "specs", "timeline")
CUT_NUDGE = ("你上一条回复超过了输出长度上限，整条丢失了（没有任何工具调用被执行）。"
             "请每一轮只给 1 个节写代码（一次 render_stills），每个模块控制在 200 行以内，"
             "多用 kit 帮手函数。")

# The kit API of §5.1 as the prompts describe it. The runtime part (page.py / kit.js) owns the
# real list; the pipeline passes it as SiteContext.kit_api. This default only keeps prompts and
# tests usable before that.
DEFAULT_KIT_API = [
    {"name": "camPath", "sig": "camPath(keys, p, ease) -> {pos, target, fov}",
     "desc": "interpolates section.camera.keys at p (eased) and applies it to ctx.camera"},
    {"name": "lookAt", "sig": "lookAt(target)", "desc": "points the camera at [x, y, z] (m)"},
    {"name": "ease", "sig": "ease(name, t) -> number", "desc": "easing by name, t clamped 0..1"},
    {"name": "reveal", "sig": "reveal(p, at, dur) -> 0..1", "desc": "eased 0->1 from p=at over dur"},
    {"name": "lightRig", "sig": "lightRig(mood)", "desc": "key/fill/rim lights of theme.moods[mood]"},
    {"name": "envMap", "sig": "envMap(mood)", "desc": "environment reflections of the mood"},
    {"name": "ground", "sig": "ground(kind) -> Object3D", "desc": "ground of the mood (plane|grid|terrain|none)"},
    {"name": "fog", "sig": "fog(mood)", "desc": "scene fog of the mood"},
    {"name": "bloom", "sig": "bloom(strength)", "desc": "post bloom strength 0..1.5"},
    {"name": "dof", "sig": "dof(focusDist, aperture)", "desc": "depth of field; aperture 0 = off"},
    {"name": "hotspot", "sig": "hotspot(part, label, text) -> {show(alpha)}",
     "desc": "screen-space label anchored at a part ('<asset>:<part>' or [x,y,z])"},
    {"name": "partWorldPos", "sig": "partWorldPos(asset, part) -> THREE.Vector3",
     "desc": "world position of a named part of an asset"},
    {"name": "highlight", "sig": "highlight(asset, part, alpha)", "desc": "emissive accent on a part"},
    {"name": "explode", "sig": "explode(asset, parts, t)", "desc": "moves parts apart along their offset, t 0..1"},
    {"name": "textIn", "sig": "textIn(el, p, at)", "desc": "fade + rise of a DOM element from p=at"},
    {"name": "specTable", "sig": "specTable(el, rows, p)", "desc": "fills el with [{k, v}] rows revealed by p"},
    {"name": "rand", "sig": "rand(seed) -> () => number", "desc": "deterministic random numbers"},
]


def _page():
    """Part C's page module (build_page / render_stills / check_section), imported lazily so
    tests can put a stand-in into sys.modules['app.site.page']."""
    from . import page
    return page


def split_infos(infos) -> tuple[list[dict], list[str]]:
    """render_stills' second value -> (per-still info dicts, error strings).
    Accepts what part C may return: a list of dicts, one per still (renderer.info such as
    triangles / calls, optionally "errors": [str|dict] or "error": str), plus optional extra
    dicts that only hold errors. Duplicates are dropped; order kept."""
    per, errs, seen = [], [], set()

    def add(e):
        s = e if isinstance(e, str) else (e.get("error") or e.get("message") or json.dumps(e)
                                          if isinstance(e, dict) else str(e))
        s = str(s)[:500]
        if s and s not in seen:
            seen.add(s)
            errs.append(s)

    for x in infos or []:
        if not isinstance(x, dict):
            add(x)
            continue
        info = {k: v for k, v in x.items() if k not in ("errors", "error", "console")}
        if info:
            per.append(info)
        for e in x.get("errors") or []:
            add(e)
        if x.get("error"):
            add(x["error"])
    return per, errs


def perf_of(per: list[dict]) -> dict:
    """Worst renderer.info over a set of stills: {triangles, calls} (0 when unknown)."""
    def mx(*keys):
        best = 0
        for i in per:
            for k in keys:
                v = i.get(k)
                if v is None and isinstance(i.get("render"), dict):
                    v = i["render"].get(k)
                try:
                    best = max(best, int(v))
                except (TypeError, ValueError):
                    pass
        return best
    return {"triangles": mx("triangles", "tris"), "calls": mx("calls", "draw_calls")}


@dataclass
class SiteContext:
    """One site job: d = data/sites/<id>/; plan = SitePlan (§4); theme = theme.json (§6);
    assets = asset.json records used by the plan (§3.2); facts = research facts
    ({facts: [{id, claim, source}]}); kit_api = [{name, sig, desc}] of the runtime kit."""
    d: Path
    plan: dict
    theme: dict
    assets: list[dict]
    facts: dict
    kit_api: list[dict] = field(default_factory=lambda: [dict(a) for a in DEFAULT_KIT_API])
    width: int = STILL_W
    height: int = STILL_H

    # SceneWorker (canvas) addresses its units as ctx.scenes[i]["id"]
    @property
    def scenes(self) -> list[dict]:
        return list(self.plan.get("sections") or [])

    @property
    def ids(self) -> list[str]:
        return [s["id"] for s in self.scenes]

    def index(self, sid: str) -> int:
        for i, s in enumerate(self.scenes):
            if s["id"] == sid:
                return i
        raise KeyError(sid)

    def section(self, sid: str) -> dict:
        return self.scenes[self.index(sid)]

    def assets_of(self, section_ids: list[str]) -> list[dict]:
        want = {a for sid in section_ids for a in (self.section(sid).get("assets") or [])}
        want |= {h.get("asset") for sid in section_ids
                 for h in (self.section(sid).get("hotspots") or []) if h.get("asset")}
        return [a for a in self.assets or [] if a.get("id") in want]

    def page(self, section_ids: list[str], sources: dict) -> Path:
        """build_page of the given sections (in this order, with these sources; a missing
        source gets the runtime's title-section fallback) into d/.pages/<uuid>/ and return
        that directory. Safe to call from several threads; drop it with drop_page()."""
        ids = list(section_ids)
        sub = dict(self.plan)
        sub["sections"] = [self.section(s) for s in ids]
        site_dir = Path(self.d) / ".pages" / uuid.uuid4().hex[:12]
        site_dir.mkdir(parents=True, exist_ok=True)
        _page().build_page(site_dir, sub, self.theme or {},
                           {k: v for k, v in (sources or {}).items() if k in ids and v},
                           self.assets_of(ids))
        return site_dir

    @staticmethod
    def drop_page(site_dir: Path):
        shutil.rmtree(site_dir, ignore_errors=True)

    def stills(self, section_ids: list[str], sources: dict, shots: list[tuple[str, float]],
               out_dir: Path) -> tuple[list[Path], list[dict]]:
        """page() + render_stills + drop the page. Raises what render_stills raises."""
        site = self.page(section_ids, sources)
        try:
            return _page().render_stills(site, shots, Path(out_dir), w=self.width, h=self.height)
        finally:
            self.drop_page(site)


# ---------------------------------------------------------------- grouping

def section_weight(s: dict) -> float:
    """Rough amount of work of one section (hotspots, specs, facts, kind)."""
    return (1.0 + 0.25 * len(s.get("hotspots") or []) + 0.1 * len(s.get("specs") or [])
            + 0.05 * len(s.get("facts") or []) + (0.4 if s.get("kind") in HEAVY_KINDS else 0.0))


def plan_groups(plan: dict, sample_id: str, max_weight: float = 2.6) -> list[list[str]]:
    """Contiguous groups (in plan order, the sample section removed) of 1-2 section ids:
    neighbours are paired (one sub-agent keeps the camera path and look continuous across
    the pair) unless the pair is too heavy (weight sum > max_weight), then a section goes
    alone. An odd section at the end goes alone. No remaining section -> []."""
    rest = [s for s in plan.get("sections") or [] if s.get("id") != sample_id]
    out, i = [], 0
    while i < len(rest):
        if i + 1 < len(rest) and section_weight(rest[i]) + section_weight(rest[i + 1]) <= max_weight:
            out.append([rest[i]["id"], rest[i + 1]["id"]])
            i += 2
        else:
            out.append([rest[i]["id"]])
            i += 1
    return out


# ---------------------------------------------------------------- prompts

SECTION_RULES = """## Section module contract
One ES module per section, exactly this shape:
  export default {
    id: "<section id>",
    setup(ctx) { ... },        // build this section's objects ONCE (add them to ctx.scene)
    update(ctx, p) { ... },    // every scroll step; depends ONLY on p (0..1 = section progress)
    teardown(ctx) { ... }      // leaving the section: hide this section's objects
  };
ctx = {THREE, scene, camera, renderer, kit, theme, plan, section, assets: {id: {root, meta}},
       dom: {heading, body, aside}}
- The page has already loaded every model (ctx.assets[id].root is in the scene, scaled to real
  metres, base at y=0) and put section.heading / section.body into ctx.dom.heading / .body.
  ctx.dom.aside is an empty element of the text column for spec tables, lists, legends.
- Units are metres; origin = scene centre (the hero model's base centre when there is one).
- Deterministic: the same p must give the same picture. Banned: fetch / XHR / import() /
  any network, Math.random (use ctx.kit.rand(seed)), Date, performance.now, setTimeout,
  setInterval, requestAnimationFrame, changing renderer settings (size, pixel ratio, tone
  mapping, shadows), loading models or textures, eval / Function, top-level state that
  update() mutates. Keep per-section objects on `this` (set in setup) or in a closure created
  in setup.
- Camera: drive it with ctx.kit.camPath(ctx.section.camera.keys, p, ctx.section.camera.ease)
  (you may add small offsets). The camera must NEVER enter a model's bounding box (+0.3 m) and
  must keep the section's subject in frame.
- Text: the copy lives in the DOM text column on the theme.layout side; keep models and key
  3D objects out from under the text column (frame them on the other side). Reveal text with
  ctx.kit.textIn; everything readable by p = 0.6.
- Hotspots: ctx.kit.hotspot(...) handles; show them around their "at" progress, never on top
  of the text column, never off screen.
- Procedural objects (THREE geometry you build in setup) are welcome: particles, lines,
  extruded shapes, terrain. Keep the whole frame under 400k triangles and 300 draw calls
  (render_stills reports both); merge or instance repeated meshes.
- Look: use theme colours (ctx.theme.palette) and the section mood
  (ctx.kit.lightRig / envMap / fog of section.mood or theme.mood_default) so every section
  looks like the same site. Match the reference section's look and density.
- Only state facts given in the brief; no invented numbers."""

WORKER_SYSTEM = """You are a section sub-agent of a cinematic 3D website generator. The site is
one scroll-driven page built with three.js; every section is one camera move plus copy. You
write the JavaScript modules of a few neighbouring sections. A headless browser with software
WebGL renders stills of your sections at given scroll progress values.

""" + SECTION_RULES + """

## Tools and workflow
- check_section {section_id, code}: static check (module shape, banned APIs, syntax).
- render_stills {section_id, code, ps}: renders that section alone at the given progress values
  (0..1, at most 5) and shows you the stills, the page / console errors and renderer.info
  (triangles, draw calls). At most 4 renders per section, so make each one count: look hard
  at the camera (inside a model? subject off screen?), hotspots (on the right part? on
  screen?), text over models, empty frames, readability and whether something moves.
- submit {section_id, code?}: final answer for a section. Accepted only when the code passes
  the check and renders without errors. Omit code to submit exactly the code of your last
  render_stills call for that section (saves output).
One reply holds at most about 25000 tokens: send the full code of at most TWO sections per
turn (each module under about 200 lines). A reply that runs past the limit is lost entirely.
Typical path per section: write -> render_stills -> fix -> render_stills -> submit.
You have a limited number of turns; submit every section before they run out.
Reply in tool calls; keep any text short.

## theme.json
__THEME__

## Kit API (ctx.kit.<name>)
__KIT_API__

## Models in the scene (asset id, real size, bounding box in metres, named parts)
__ASSETS__

## Reference section (already final; match its look, type use and density)
Section id: __SAMPLE_ID__
```js
__SAMPLE__
```

## Whole site plan (sections in scroll order)
__PLAN__
"""


def kit_api_text(api: list[dict]) -> str:
    return "\n".join(f"- {a.get('sig') or a.get('name')}: {a.get('desc', '')}"
                     for a in api or [] if isinstance(a, dict)) or "(no kit)"


def assets_text(assets: list[dict], max_parts: int = 30) -> str:
    rows = []
    for a in assets or []:
        r = {"id": a.get("id"), "name": a.get("name"), "real_size_m": a.get("real_size_m"),
             "bbox_m": a.get("bbox_m"),
             "parts": [{"name": p.get("name"), "center_m": p.get("center_m")}
                       for p in (a.get("parts") or [])[:max_parts]]}
        rows.append(json.dumps(r, ensure_ascii=False))
    return "\n".join(rows) or "(no models: this site is procedural only)"


def plan_text(plan: dict, mine: list[str] | None = None) -> str:
    head = {k: plan.get(k) for k in ("title", "subtitle", "language", "site_type", "scene")
            if plan.get(k) is not None}
    lines = [json.dumps(head, ensure_ascii=False)]
    for i, s in enumerate(plan.get("sections") or []):
        tag = " <- yours" if mine and s.get("id") in mine else ""
        lines.append(f"{i + 1}. [{s.get('id')}] {s.get('kind', '')} {s.get('heading', '')}"
                     f" (mood {s.get('mood') or '-'}, assets {s.get('assets') or []}){tag}")
    return "\n".join(lines)


def facts_of(facts: dict, ids: list) -> list[str]:
    by = {f.get("id"): f for f in (facts or {}).get("facts") or [] if isinstance(f, dict)}
    return [f"{x}: {by[x].get('claim')}" for x in ids or [] if x in by]


def section_brief(ctx: SiteContext, sid: str) -> dict:
    s = ctx.section(sid)
    i = ctx.index(sid)
    keep = {k: s.get(k) for k in ("id", "kind", "heading", "body", "assets", "camera", "hotspots",
                                  "specs", "mood") if s.get(k) not in (None, [], "")}
    keep["position"] = f"section {i + 1} of {len(ctx.scenes)}"
    claims = facts_of(ctx.facts, s.get("facts") or [])
    if claims:
        keep["facts"] = claims
    return keep


def _tools() -> list[dict]:
    code = {"type": "string", "description": "full source of the section's ES module"}
    sid = {"type": "string", "description": "id of one of your sections"}
    return [
        {"name": "check_section", "description": "Static check of one section module. Returns "
         "the list of problems (empty = ok).",
         "inputSchema": {"json": {"type": "object", "properties": {"section_id": sid, "code": code},
                                  "required": ["section_id", "code"]}}},
        {"name": "render_stills", "description": "Render one section alone at the given scroll "
         "progress values and return the stills (JPEG), page errors and renderer.info. Max 4 "
         "calls per section.",
         "inputSchema": {"json": {"type": "object", "properties": {
             "section_id": sid, "code": code,
             "ps": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1},
                    "maxItems": MAX_PS, "description": "section progress values 0..1"}},
             "required": ["section_id", "code"]}}},
        {"name": "submit", "description": "Submit the final code of one section. Omit code to "
         "submit the code of your last render_stills call for that section.",
         "inputSchema": {"json": {"type": "object", "properties": {"section_id": sid, "code": code},
                                  "required": ["section_id"]}}},
    ]


def _llm():
    from .. import llm
    return llm


def render_content(sid: str, ps: list[float], paths: list[Path], per: list[dict],
                   errors: list[str], used: int | None = None) -> list[dict]:
    """toolResult blocks of one render: a label + JPEG per still, then errors and perf."""
    llm = _llm()
    out = []
    for k, (p, path) in enumerate(zip(ps, paths)):
        info = per[k] if k < len(per) else {}
        perf = perf_of([info]) if info else {}
        lab = f"{sid} p={p:.2f}" + (f" ({perf['triangles']} tris, {perf['calls']} calls)"
                                     if perf.get("triangles") or perf.get("calls") else "")
        out.append({"text": lab})
        out.append({"image": {"format": "jpeg",
                              "source": {"bytes": llm.small_jpeg(Path(path).read_bytes(), 960)}}})
    tail = "errors: " + (json.dumps(errors[:8], ensure_ascii=False) if errors else "none")
    if used is not None:
        tail += f". Renders used for {sid}: {used}/{RENDERS_PER_SECTION}."
    out.append({"text": tail})
    return out


# ---------------------------------------------------------------- worker

class SectionWorker(CW.SceneWorker):
    """A Canvas SceneWorker whose units are site sections (ids of SiteContext.scenes)."""

    def __init__(self, ctx: SiteContext, k: int, ids: list[str], sample_src: str, log=None):
        super().__init__(ctx, k, [ctx.index(s) for s in ids], sample_src, log=log)
        self.perf: dict = {}

    # ---- prompt
    def _sample_id(self) -> str:
        try:
            sid = json.loads((self.ctx.d / "design" / "sample.json").read_text()).get("section")
            return str(sid) if sid else "(reference)"
        except (OSError, ValueError):
            return "(reference)"

    def _system(self) -> str:
        c = self.ctx
        rep = {"__THEME__": json.dumps(c.theme or {}, ensure_ascii=False, indent=1),
               "__KIT_API__": kit_api_text(c.kit_api),
               "__ASSETS__": assets_text(c.assets),
               "__SAMPLE_ID__": self._sample_id(),
               "__PLAN__": plan_text(c.plan, self.ids)}
        out = WORKER_SYSTEM
        for k, v in rep.items():
            out = out.replace(k, v)
        # code last, so text inside the code is never mistaken for a placeholder
        return out.replace("__SAMPLE__", self.sample_code or "// (no reference section)", 1)

    def _brief(self) -> str:
        parts = [f"Stills are {self.ctx.width}x{self.ctx.height}. Your sections (write one "
                 "module each): " + ", ".join(self.ids)]
        for sid in self.ids:
            parts.append(f"### Section {sid}\n"
                         + json.dumps(section_brief(self.ctx, sid), ensure_ascii=False, indent=1))
        parts.append("Write, render and submit every one of your sections.")
        return "\n\n".join(parts)

    def _fresh_brief(self) -> str:
        parts = [self._brief().rsplit("\n\n", 1)[0]]
        for sid in self.ids:
            f = self.ctx.d / "sections" / f"{sid}.js"
            code = f.read_text() if f.is_file() else ""
            if not self.codes.get(sid) and code:
                self.codes[sid] = code
                self.scene_status[sid] = "accepted"
                self.clean.add(code)
            if code:
                parts.append(f"### Current code of {sid} (already on the site; revise it)\n"
                             f"```js\n{code}\n```")
        parts.append("These sections already have code. Fix only the review issues below and "
                     "keep everything else as it is.")
        return "\n\n".join(parts)

    # ---- tools
    def _tool(self, name: str, inp: dict) -> tuple[list, str]:
        sid = str(inp.get("section_id") or inp.get("scene_id") or "")
        if sid not in self.ids:
            return [{"text": f"unknown section_id {sid!r}; yours are {self.ids}"}], "error"
        code = inp.get("code")
        if name == "check_section":
            probs = _page().check_section(code or "")
            if not probs:
                self._keep(sid, 1, code)
            else:
                self.problems[sid] = probs
            self.note(f"check {sid}: {len(probs)} problems")
            return [{"json": {"ok": not probs, "problems": probs}}], "success"
        if name == "render_stills":
            return self._render(sid, code or "", inp.get("ps", inp.get("at")))
        if name == "submit":
            return self._submit(sid, code)
        return [{"text": f"unknown tool {name}"}], "error"

    def _stills(self, sid, code, ps, prefix):
        """-> (paths, per-still infos, errors) or (None, None, message) when the page failed."""
        out = self.ctx.d / "stills" / f"g{self.k}" / prefix
        try:
            paths, infos = self.ctx.stills([sid], {sid: code}, [(sid, p) for p in ps], out)
        except Exception as e:  # noqa: BLE001 - a broken page is reported to the model
            return None, None, str(e)[:600]
        per, errs = split_infos(infos)
        return paths, per, errs

    def _render(self, sid, code, ps):
        used = self.renders.get(sid, 0)
        if used >= RENDERS_PER_SECTION:
            return [{"text": f"render limit reached for {sid} ({RENDERS_PER_SECTION} per round); "
                             "submit your best code"}], "error"
        probs = _page().check_section(code)
        if probs:
            self.problems[sid] = probs
            self.note(f"render {sid}: check failed ({len(probs)})")
            return [{"json": {"ok": False, "problems": probs}}], "error"
        self.renders[sid] = used + 1
        try:
            ps = [min(1.0, max(0.0, float(x))) for x in (ps or DEFAULT_PS)][:MAX_PS] or DEFAULT_PS
        except (TypeError, ValueError):
            ps = DEFAULT_PS
        paths, per, errs = self._stills(sid, code, ps, f"{sid}_r{self.renders[sid]}")
        if paths is None:
            self.problems[sid] = [errs]
            self.note(f"render {sid}: page failed")
            return [{"text": "page did not render: " + errs}], "error"
        self.last_render[sid] = code
        self.perf[sid] = perf_of(per)
        if not errs:
            self.clean.add(code)
            self._keep(sid, 2, code)
        else:
            self._keep(sid, 0.5, code)
            self.problems[sid] = errs[:8]
        self.note(f"render {sid} ps={ps}: {len(errs)} errors, {self.perf[sid]}")
        return render_content(sid, ps, paths, per, errs, self.renders[sid]), "success"

    def _submit(self, sid, code):
        if not code:
            code = self.last_render.get(sid)
            if not code:
                return [{"text": "no code given and no earlier render of this section"}], "error"
        probs = _page().check_section(code)
        if not probs and code not in self.clean:
            paths, per, errs = self._stills(sid, code, SUBMIT_PS, f"{sid}_submit")
            if paths is None:
                probs = [errs]
            elif errs:
                probs = errs[:8]
            else:
                self.clean.add(code)
                self.perf[sid] = perf_of(per)
        if probs:
            self.problems[sid] = probs
            self.note(f"submit {sid}: rejected ({len(probs)})")
            return [{"json": {"accepted": False, "problems": probs}}], "error"
        self.submitted[sid] = code
        self._keep(sid, 3, code)
        self.problems[sid] = []
        self.note(f"submit {sid}: accepted")
        pending = [s for s in self._pending if s not in self.submitted]
        return [{"json": {"accepted": True, "still_to_submit": pending}}], "success"

    # ---- loop (SceneWorker._loop with this module's tools and nudges)
    def _loop(self, max_turns: int):
        llm = _llm()
        tools = _tools()
        used = 0
        while used < max_turns and any(s not in self.submitted for s in self._pending):
            if max_turns - used == 2:
                self._say(f"只剩 2 轮。请尽快 submit：{[s for s in self._pending if s not in self.submitted]}")
            self._prune_images()
            try:
                r = llm.converse_tools(self.system, self.messages, tools, max_tokens=TURN_TOKENS)
            except ValueError as e:
                if "cut off" not in str(e):
                    raise
                used += 1
                self.turns += 1
                for k in self.usage:
                    self.usage[k] += int((getattr(e, "usage", None) or {}).get(k) or 0)
                self.cutoffs += 1
                self.note(f"reply cut off at {TURN_TOKENS} tokens")
                self._say(CUT_NUDGE)
                continue
            used += 1
            self.turns += 1
            for k in self.usage:
                self.usage[k] += int((r.get("usage") or {}).get(k) or 0)
            msg = r["message"]
            self.messages.append({"role": "assistant", "content": msg.get("content") or []})
            uses = [b["toolUse"] for b in msg.get("content") or [] if "toolUse" in b]
            if not uses:
                pend = [s for s in self._pending if s not in self.submitted]
                if pend:
                    self.note(f"model stopped ({r.get('stopReason')}) with {pend} pending")
                    self._say(f"这些节还没有通过 submit：{pend}。请继续用工具完成并 submit。")
                continue
            results = []
            for u in uses:
                self.tool_calls += 1
                try:
                    content, status = self._tool(u.get("name", ""), u.get("input") or {})
                except Exception as e:  # noqa: BLE001 - a tool bug is reported to the model
                    content, status = [{"text": f"tool failed: {e}"}], "error"
                    self.note(f"tool {u.get('name')} failed: {e}")
                results.append({"toolResult": {"toolUseId": u["toolUseId"], "content": content,
                                               "status": status}})
            self.messages.append({"role": "user", "content": results})

    def _finish(self, revised: set | None = None) -> dict:
        """Settle this round's codes, write sections/<id>.js and agents/g<k>.json."""
        for sid in self._pending:
            if sid in self.submitted:
                self.codes[sid] = self.submitted[sid]
                self.scene_status[sid] = "revised" if revised is not None else "accepted"
            elif revised is not None and self.codes.get(sid):
                self.scene_status[sid] = "unchanged"
            else:
                lvl, code = self.best.get(sid, (0, None))
                self.codes[sid] = code if lvl > 0 else None
                self.scene_status[sid] = "unsubmitted" if self.codes[sid] else "fallback"
        sd = self.ctx.d / "sections"
        sd.mkdir(parents=True, exist_ok=True)
        for sid in self.ids:
            f = sd / f"{sid}.js"
            if self.codes.get(sid):
                f.write_text(self.codes[sid])
            elif self.scene_status.get(sid) == "fallback":
                f.unlink(missing_ok=True)
        self._write_report()
        return dict(self.codes)

    def _write_report(self):
        super()._write_report()
        f = self.ctx.d / "agents" / f"g{self.k}.json"
        try:
            rep = json.loads(f.read_text())
        except (OSError, ValueError):
            return
        rep["sections"] = rep.pop("scenes", {})
        for sid, v in rep["sections"].items():
            v["perf"] = self.perf.get(sid, {})
        f.write_text(json.dumps(rep, ensure_ascii=False, indent=1))

    def revise(self, issues: list[dict]) -> dict:
        """Continue the SAME conversation with review issues ({section|scene, severity, kind,
        detail, fix}) of this group's sections; those sections must be submitted again."""
        mine = [dict(x, section=x.get("section") or x.get("scene")) for x in issues or []]
        mine = [x for x in mine if x["section"] in self.ids]
        pending = [s for s in self.ids if any(x["section"] == s for x in mine)]
        if not pending:
            return dict(self.codes)
        if not self.system:
            self.system = self._system()
        if not self.messages:
            self.messages = [{"role": "user", "content": [{"text": self._fresh_brief()}]}]
        lines = [f"- [{x['section']}] {x.get('severity', 'error')} {x.get('kind', '')}: "
                 f"{x.get('detail', '')} -> 建议: {x.get('fix', '')}" for x in mine]
        self._say("统一检查（全站各节截图 + 组间交界 + 性能预算）发现以下问题，请修改这些节，"
                  "render_stills 确认后重新 submit：\n" + "\n".join(lines)
                  + f"\n需要重新提交: {pending}")
        self.note(f"revise {pending}: {len(mine)} issues")
        return self._round(REVISE_TURNS, pending, set(pending))


def run_workers(sd: SiteContext, groups: list[list[str]], sample_src: str, log=None,
                max_parallel: int = 4) -> tuple[dict, list[SectionWorker]]:
    """run() every group in parallel (max_parallel at a time). Returns ({section id: source or
    None}, workers); a worker that throws marks its sections fallback, logs, never raises."""
    workers = [SectionWorker(sd, k, g, sample_src, log=log) for k, g in enumerate(groups)]
    if not workers:
        return {}, []

    def one(w):
        try:
            return w.run()
        except Exception as e:  # noqa: BLE001 - one group failing must not stop the others
            w.status, w.error = "error", str(e)[:500]
            w.note(f"worker crashed: {e}")
            w.codes = {s: None for s in w.ids}
            w.scene_status = {s: "fallback" for s in w.ids}
            try:
                w._write_report()
            except Exception:  # noqa: BLE001
                pass
            return dict(w.codes)

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, min(max_parallel, len(workers)))) as ex:
        results = list(ex.map(one, workers))
    sources: dict = {}
    for r in results:
        sources.update(r)
    if log:
        bad = [s for s, c in sources.items() if not c]
        log(f"sub-agents: {len(sources) - len(bad)}/{len(sources)} 节完成（{time.time() - t0:.0f}s）"
            + (f"，回退标题节: {bad}" if bad else ""))
    return sources, workers
