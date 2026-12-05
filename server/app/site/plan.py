"""Part B of the Cinematic 3D Website generator (docs/SITE_CONTRACT.md §4): the SitePlan.

write_plan() makes one Opus call (plus at most one repair call when validate_plan finds
problems), then normalises the result. It writes nothing: the pipeline saves plan.json.
validate_plan() is pure: it returns a list of problems in Chinese (empty = OK).

Facts come from app.canvas.research (the facts.json object). When write_plan() gets
facts=None it calls research.research() itself.

Nothing here is about a particular topic: the prompts are general and give per-site_type
guidance on section kinds and camera work; everything topic specific comes from the topic,
brief, facts and asset records.

Additions to the §4 schema (optional, ignored by consumers that do not know them):
- plan["facts"]: the research facts the plan cites [{id, claim, source_url, source_title}],
  so validate_plan and the page (citations) do not need facts.json.
- plan["scene"]["placements"]: [{"asset", "pos": [x, 0, z], "rot_y": deg, "scale"?}] where
  each model stands (rot_y in degrees, optional uniform scale, default 1). A model without a
  placement stands at the origin with rot_y 0. This is the only placement format: the runtime
  (site.js), evaluate and review read it through placements() / scene_boxes() / place_point().
"""
from __future__ import annotations

import json
import logging
import math
import re

from app import llm
from app.canvas import research as canvas_research

_log = logging.getLogger(__name__)

SITE_TYPES = ("showcase", "story", "place", "brand")
KINDS = ("hero", "feature", "parts", "specs", "compare", "timeline", "chapter", "gallery",
         "quote", "outro")
WORLDS = ("studio", "outdoor", "interior", "abstract", "space")
PROCEDURAL_HINT = ("terrain", "grid", "particles", "skyline", "water", "clouds", "stars",
                   "rings", "pillars", "ribbons", "floor", "fog-volume")
RUNTIME_PROCEDURAL = ("terrain", "grid", "particles", "skyline")   # runtime/kit.js PROCEDURAL_KINDS
EASES = ("linear", "easeInOutCubic", "easeOutCubic", "easeInCubic", "easeInOutSine",
         "easeOutQuart", "easeInOutQuart")

MIN_SECTIONS, MAX_SECTIONS = 4, 10
TITLE_MAX, SUBTITLE_MAX, HEADING_MAX = 40, 80, 30
BODY_MAX, HOTSPOT_TEXT_MAX, LABEL_MAX = 120, 40, 16
SPEC_K_MAX, SPEC_V_MAX = 16, 24
MAX_HOTSPOTS, MAX_SPECS, MAX_KEYS = 6, 8, 6
CLIP_MARGIN = 0.3          # metres around every model box the camera must stay out of
FOV_MIN, FOV_MAX = 12, 75
PATH_SAMPLES = 24          # samples per camera segment for the clip check
MOTION_KINDS = ("drive", "fly", "aim", "idle")   # section.motion.kind (kit drive / fly / aim / ambient)
MOTION_MARGIN = 0.5        # metres a moving model keeps from the other models' boxes
MAX_PARTS_IN_PROMPT = 30

APPROX = ("约", "大约", "近", "超过", "逾", "左右", "余", "~", "≈", "about", "approx",
          "around", "nearly", "over", "roughly")
DIGIT = re.compile(r"\d")
SLUG = re.compile(r"[^a-z0-9-]+")

TYPE_GUIDE = {
    "showcase": """showcase (a product / equipment / vehicle / device showcase; one or a few
hero models). Suggested flow: hero (the model revealed with a slow orbit) → feature (what it
is for) → parts (2-5 hotspots on real part names, close-ups) → specs (a table, every number
from a fact) → compare (only when there are 2+ models: side by side, camera wide enough to see
all of them) → timeline (optional: development history) → outro. The models are the stars:
keep them in frame in every section; vary distance and angle (wide, three-quarter, low
close-up, top-down) between sections.""",
    "story": """story (popular science / history / how-it-works narrative). The text is the
spine; the scene changes with each chapter (switch "mood" and procedural elements per
chapter); models, if any, are props. Suggested flow: hero (the big question) → 3-6 chapter
sections (one idea each; "timeline" for a sequence of dates or stages, "quote" for one strong
line, "gallery" for several examples) → outro (the takeaway). Without models every section
lives on procedural elements: describe in "notes" what to build (abstract stand-ins for the
ideas, e.g. particles for many small things, rings for cycles, a path of pillars for stages).""",
    "place": """place (architecture / space / location walk-through). The camera travels
through one large scene: hero (establishing wide shot from outside or above) → chapter /
feature sections as stops along a route (each section starts where the previous one ended,
so the walk is continuous) → gallery (a few viewpoints) → outro (pull back to the whole place).
Use eye-level heights (about 1.6 m) for walking stops and higher positions for overviews.""",
    "brand": """brand (brand / portfolio landing page). Abstract geometry, particles and
procedural scenes; models are optional. Suggested flow: hero (name + one-line promise, bold
abstract motion) → feature sections (what they do / value, 1-3) → quote (a voice or a
principle) → gallery (work, products or moments) → outro (call to action). Short confident
copy; no numbers unless a fact supports them. Calm, slow camera moves.""",
}

AUTO_GUIDE = """Pick site_type yourself from the topic, brief and models:
"showcase" when the topic is one or a few objects and models of them are given;
"place" when it is a building, a space or a location to move through;
"brand" when it is a company, studio, product line or personal portfolio landing page;
"story" for explanations, history and how-it-works topics (also when no model fits).
Guidance for each type:
""" + "\n\n".join(f"- {v}" for v in TYPE_GUIDE.values())

SYSTEM = """You plan a cinematic scroll-driven 3D website: one page, {n} sections. Each
section is one camera shot in a three.js scene plus a short piece of copy; scrolling moves the
camera. The topic can be anything; follow the brief.

{type_guide}

Return ONLY a JSON object (no prose, no code fences):
{{"title": "≤{title_max} chars", "subtitle": "≤{subtitle_max} chars", "language": "{lang_code}",
 "site_type": {site_type_field},
 "scene": {{"world": "studio|outdoor|interior|abstract|space", "scale_m": <half-size of the
   scene in metres, e.g. 20>, "procedural": [{{"kind": "...", "note": "what and where"}}],
   "placements": [{{"asset": "<asset id>", "pos": [x, 0, z], "rot_y": <degrees>}}]}},
 "sections": [
  {{"id": "<lowercase-slug, unique>", "kind": "{kinds}",
    "heading": "≤{heading_max} chars", "body": "≤{body_max} chars", "facts": ["f1"],
    "assets": ["<asset id shown in this section>"],
    "camera": {{"keys": [{{"p": 0.0, "pos": [x, y, z], "target": [x, y, z], "fov": 35}},
                         {{"p": 1.0, "pos": [x, y, z], "target": [x, y, z], "fov": 30}}],
               "ease": "{eases}"}},
    "hotspots": [{{"asset": "<asset id>", "part": "<exact part name from that asset>",
                  "label": "≤{label_max} chars", "text": "≤{hotspot_max} chars", "at": 0.4}}],
    "specs": [{{"k": "≤{spec_k} chars", "v": "≤{spec_v} chars", "fact": "f3"}}],
    "mood": "<short lowercase mood name, e.g. dawn, studio, night, cold, warm>",
    "motion": {{"asset": "<asset id of this section that moves>", "kind": "drive|fly|aim|idle",
               "path": [{{"p": 0.0, "pos": [x, y, z], "yaw": <deg>}}, {{"p": 1.0, "pos": [x, y, z], "yaw": <deg>}}],
               "yaw": <deg, aim only>, "pitch": <deg, aim only>}},
    "notes": "≤120 chars: what this shot shows and how it moves, for the section author"}}]}}

Rules:
- Exactly {n} sections; the first is "hero", the last is "outro". "kind" is one of: {kinds_list}.
- Coordinates in metres, y up. Origin = scene centre; with models, the main model's base
  centre. Models stand on y=0. "p" is the section's scroll progress 0..1: 2-{max_keys} camera
  keys per section, the first at p=0, the last at p=1, increasing.
- The camera must stay OUTSIDE every model's box (given below, plus {margin} m) at every key and
  on the straight lines between keys. Targets stay inside the scene (|x|,|z| ≤ scale_m,
  0 ≤ y ≤ scale_m). fov {fov_min}-{fov_max}. Consecutive sections should join smoothly: start
  a section near where the previous one ended.
- With 2+ models give each a placement so they do not overlap (leave at least 1 m between boxes).
- Hotspots only on parts listed for that asset (exact name), only for assets in that section's
  "assets"; "at" = the p where the hotspot appears. At most {max_hotspots} per section.
- Framing: the page's copy column covers about 40% of the screen on one side (usually the
  left). Aim the camera so the subject and its hotspot parts sit in the other 60% (put the
  target a little toward the copy side of the subject, so the subject appears off-centre away
  from the text), and keep the whole subject inside the frame with some margin.
- Numbers: a number, date, size or statistic may appear in heading, body, hotspot text or specs
  only when a listed fact states it (put the fact id in the section's "facts" or the spec's
  "fact"), or marked approximate with 约 / about. No unsupported numbers. No made-up facts.
- "facts" lists only ids from the research below. "assets" lists only the given asset ids
  ([] = procedural scene only).
- Motion: the models move, not only the camera. Every section that shows a model of a
  vehicle, machine, creature or other object gives it a "motion": "drive" (moves on the ground
  along path, y = 0), "fly" (moves through the air along path, y > 0), "aim" (stays in place
  and turns its movable head / upper part to yaw, pitch), or "idle" (in place: spinning parts,
  small idle moves). Use "aim" ONLY for a model whose "movable parts" list a yaw or pitch
  part; for any other model turn the whole model instead ("drive" with a path that stays in
  place and changes yaw) or move the camera. Path: 2-{max_keys} points, p from 0 to 1 increasing, pos in scene metres,
  yaw in degrees (0 = facing +z; omitted = facing the direction of travel). The path stays
  inside the scene (|x|,|z| ≤ scale_m, 0 ≤ y ≤ scale_m) and keeps the moving model's box at
  least {motion_margin} m from every other model's box. Camera keys follow the moving model (aim
  the targets at where it is at that p) and stay outside the box it sweeps.
- Moods: reuse a small set (2-4 names) across the page; the design step turns each name into
  lights, fog and sky.{mood_rule}
- Write title, subtitle, heading, body, labels, texts and spec cells in {language}. Count
  characters: Chinese characters count one each. Keep copy short and concrete."""

REPAIR = """Your plan below has problems. Return the WHOLE corrected plan as ONE JSON object,
same schema, fixing every problem and changing nothing else.

Problems:
{problems}

Plan:
{plan}"""


# ----------------------------------------------------------------- helpers

def _say(log, msg: str) -> None:
    _log.info(msg)
    if log:
        log(msg)


def _lang_code(language: str) -> str:
    s = (language or "").lower()
    if "中文" in s or "chinese" in s or "普通话" in s or s.startswith("zh"):
        return "zh"
    if "english" in s or "英" in s or s.startswith("en"):
        return "en"
    if "日本" in s or "japanese" in s or s.startswith("ja"):
        return "ja"
    return s[:5] or "zh"


def _vec(v) -> list[float] | None:
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        return None
    try:
        out = [float(x) for x in v]
    except (TypeError, ValueError):
        return None
    return out if all(math.isfinite(x) for x in out) else None


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _bbox(a: dict) -> tuple[list[float], list[float]] | None:
    b = a.get("bbox_m")
    if not isinstance(b, (list, tuple)) or len(b) != 2:
        return None
    lo, hi = _vec(b[0]), _vec(b[1])
    if lo is None or hi is None:
        return None
    return [min(lo[i], hi[i]) for i in range(3)], [max(lo[i], hi[i]) for i in range(3)]


def _placed_box(box, pos, rot_y_deg, scale: float = 1.0):
    """Axis-aligned box of `box` scaled by `scale`, rotated by rot_y (degrees) about the y
    axis, then moved by pos (the same order as the runtime: scale, rotate, translate)."""
    lo, hi = box
    k = scale if scale and scale > 0 else 1.0
    r = math.radians(rot_y_deg or 0.0)
    c, s = math.cos(r), math.sin(r)
    xs, zs = [], []
    for x in (lo[0] * k, hi[0] * k):
        for z in (lo[2] * k, hi[2] * k):
            xs.append(c * x + s * z)
            zs.append(-s * x + c * z)
    return ([min(xs) + pos[0], lo[1] * k + pos[1], min(zs) + pos[2]],
            [max(xs) + pos[0], hi[1] * k + pos[1], max(zs) + pos[2]])


def placements(plan: dict) -> dict:
    """{asset_id: {pos, rot_y (degrees), scale}} from plan.scene.placements, the ONE placement
    format of the site (plan writes it, the runtime site.js, evaluate and review read it).
    A model without a placement stands at the origin, rot_y 0, scale 1."""
    out = {}
    for pl in (plan.get("scene") or {}).get("placements") or []:
        if isinstance(pl, dict) and isinstance(pl.get("asset"), str):
            sc = _num(pl.get("scale"))
            out[pl["asset"]] = {"pos": _vec(pl.get("pos")) or [0.0, 0.0, 0.0],
                                "rot_y": _num(pl.get("rot_y")) or 0.0,
                                "scale": sc if sc and sc > 0 else 1.0}
    return out


def place_point(plan: dict, asset_id: str, point) -> list[float]:
    """A point in the asset's own metres (asset.json center_m) -> scene metres."""
    pl = placements(plan).get(asset_id) or {"pos": [0.0, 0.0, 0.0], "rot_y": 0.0, "scale": 1.0}
    x, y, z = [float(v) * pl["scale"] for v in point]
    r = math.radians(pl["rot_y"])
    c, s = math.cos(r), math.sin(r)
    return [c * x + s * z + pl["pos"][0], y + pl["pos"][1], -s * x + c * z + pl["pos"][2]]


def _inside(p, box, margin) -> bool:
    lo, hi = box
    return all(lo[i] - margin < p[i] < hi[i] + margin for i in range(3))


def _lerp(a, b, t):
    return [a[i] + (b[i] - a[i]) * t for i in range(3)]


def _len(s) -> int:
    return len(str(s or ""))


def _has_number(s) -> bool:
    return bool(DIGIT.search(str(s or "")))


def _approx(s) -> bool:
    low = str(s or "").lower()
    return any(m in low for m in APPROX)


def _fact_ids(plan: dict, facts: dict | None) -> set[str] | None:
    src = facts.get("facts") if isinstance(facts, dict) else plan.get("facts")
    if not isinstance(src, list):
        return None
    return {str(f.get("id")) for f in src if isinstance(f, dict) and f.get("id")}


def scene_boxes(plan: dict, assets: list[dict], used: set[str] | None = None) -> dict:
    """{asset_id: placed box} for the models in the scene (used ids; default: all used in the
    plan's sections)."""
    by_id = {a.get("id"): a for a in assets or [] if isinstance(a, dict)}
    if used is None:
        used = {x for s in plan.get("sections") or [] if isinstance(s, dict)
                for x in (s.get("assets") or []) if isinstance(x, str)}
    place = placements(plan)
    out = {}
    for aid in used:
        a = by_id.get(aid)
        box = _bbox(a) if a else None
        if box is None:
            continue
        pl = place.get(aid) or {"pos": [0.0, 0.0, 0.0], "rot_y": 0.0, "scale": 1.0}
        out[aid] = _placed_box(box, pl["pos"], pl["rot_y"], pl["scale"])
    return out


def camera_samples(keys: list[dict], n: int = PATH_SAMPLES):
    """(p, pos) along the straight segments between keys, keys included."""
    pts = [(k["p"], k["pos"]) for k in keys]
    out = []
    for (p0, a), (p1, b) in zip(pts, pts[1:]):
        for i in range(n):
            t = i / n
            out.append((p0 + (p1 - p0) * t, _lerp(a, b, t)))
    if pts:
        out.append(pts[-1])
    return out


# ----------------------------------------------------------------- validate

AIM_KINDS = ("yaw", "pitch")       # movable kinds kit.aim can turn
AIM_FALLBACK_YAW = 20.0            # whole-model yaw sweep (deg) when the aim gave no usable yaw
AIM_FALLBACK_MAX = 60.0


def movable_parts(a: dict | None) -> list[dict]:
    """The asset's usable movable parts (quality rough = rejected, the runtime skips them)."""
    return [m for m in (a or {}).get("movable") or [] if isinstance(m, dict) and m.get("name")
            and m.get("quality") != "rough"]


def can_aim(a: dict | None) -> bool:
    """True when kit.aim can turn something on this asset (a yaw or pitch movable part)."""
    return any(m.get("kind") in AIM_KINDS for m in movable_parts(a))


def aim_fallback(m: dict, plan: dict) -> dict:
    """Replacement for an `aim` motion on an asset without yaw/pitch parts: the WHOLE model
    turns in place (kind drive, a stationary path whose yaw sweeps from its placement yaw by the
    planned aim yaw, else AIM_FALLBACK_YAW). kit.drive turns the root along path yaws; the
    camera can add its own move on top."""
    aid = m.get("asset")
    pl = placements(plan).get(aid) or {"pos": [0.0, 0.0, 0.0], "rot_y": 0.0}
    pts = [k for k in m.get("path") or [] if isinstance(k, dict) and _vec(k.get("pos"))]
    pos = [round(x, 3) for x in (_vec(pts[0]["pos"]) if pts else pl["pos"])]
    base = _num(pts[0].get("yaw")) if pts and _num(pts[0].get("yaw")) is not None else pl["rot_y"]
    sweep = _num(m.get("yaw")) or 0.0
    if abs(sweep) < 5:
        sweep = AIM_FALLBACK_YAW
    sweep = max(-AIM_FALLBACK_MAX, min(AIM_FALLBACK_MAX, sweep))
    kind = "fly" if pos[1] > 0.05 else "drive"
    return {"asset": aid, "kind": kind,
            "path": [{"p": 0.0, "pos": pos, "yaw": round(base, 2)},
                     {"p": 1.0, "pos": list(pos), "yaw": round(base + sweep, 2)}]}


def fix_aim(plan: dict, assets: list[dict]) -> int:
    """Deterministic repair: replace every `aim` motion on an asset with no yaw/pitch movable
    part by aim_fallback (whole-model yaw in place). Returns the number of sections changed."""
    by_id = {a.get("id"): a for a in assets or [] if isinstance(a, dict) and a.get("id")}
    n = 0
    for s in plan.get("sections") or []:
        m = s.get("motion") if isinstance(s, dict) else None
        if isinstance(m, dict) and m.get("kind") == "aim" and m.get("asset") in by_id \
                and not can_aim(by_id[m["asset"]]):
            s["motion"] = aim_fallback(m, plan)
            n += 1
    return n


def motion_problems(w: str, m, sassets: list, by_id: dict, plan: dict, assets: list[dict],
                    scale: float | None) -> list[str]:
    """Problems with an optional section.motion = {asset, kind, path: [{p, pos, yaw?}], yaw?,
    pitch?}: references, path shape, scene bounds, and the moving model's box keeping
    MOTION_MARGIN from the section's other models at every sampled path point (straight
    segments between the points, like the camera check)."""
    if m is None:
        return []
    if not isinstance(m, dict):
        return [f"{w}: motion 必须是对象"]
    probs = []
    aid = m.get("asset")
    if aid not in by_id:
        probs.append(f"{w}: motion.asset {aid!r} 不存在")
    elif aid not in sassets:
        probs.append(f"{w}: motion.asset {aid!r} 不在本节的 assets 里")
    kind = m.get("kind")
    if kind not in MOTION_KINDS:
        probs.append(f"{w}: motion.kind {kind!r} 不在 {MOTION_KINDS} 中")
    if kind == "aim" and aid in by_id and not can_aim(by_id[aid]):
        alt = aim_fallback(m, plan)
        probs.append(f"{w}: motion.kind=aim 但 {aid} 没有可动的 yaw/pitch 部件（aim 不会动），"
                     f"改成整个模型原地转向，例如 motion = {json.dumps(alt, ensure_ascii=False)}，"
                     f"或改用相机运动")
    for f in ("yaw", "pitch"):
        if m.get(f) is not None and _num(m.get(f)) is None:
            probs.append(f"{w}: motion.{f} 必须是数字（度）")
    path = m.get("path")
    if path is None:
        if kind in ("drive", "fly"):
            probs.append(f"{w}: motion.kind={kind} 需要 path")
        return probs
    if not isinstance(path, list) or len(path) < 2:
        return probs + [f"{w}: motion.path 至少要 2 个点"]
    if len(path) > MAX_KEYS:
        probs.append(f"{w}: motion.path 超过 {MAX_KEYS} 个点")
    good = []
    for j, k in enumerate(path):
        kp = _num(k.get("p")) if isinstance(k, dict) else None
        pos = _vec(k.get("pos")) if isinstance(k, dict) else None
        if kp is None or not 0 <= kp <= 1:
            probs.append(f"{w}: motion.path[{j}].p 必须在 0..1")
        if pos is None:
            probs.append(f"{w}: motion.path[{j}].pos 不是三维坐标")
        if isinstance(k, dict) and k.get("yaw") is not None and _num(k.get("yaw")) is None:
            probs.append(f"{w}: motion.path[{j}].yaw 必须是数字（度）")
        if kp is not None and pos is not None:
            good.append({"p": kp, "pos": pos})
    ps = [k["p"] for k in good]
    if good and len(good) == len(path):
        if ps != sorted(ps) or len(set(ps)) != len(ps):
            probs.append(f"{w}: motion.path 的 p 必须递增")
        if ps[0] != 0 or ps[-1] != 1:
            probs.append(f"{w}: motion.path 第一个 p 必须是 0，最后一个是 1")
    if kind == "fly" and any(k["pos"][1] <= 0 for k in good[1:-1]):
        probs.append(f"{w}: motion.kind=fly 的路径中段 y 必须大于 0")
    good.sort(key=lambda k: k["p"])
    box = _bbox(by_id[aid]) if aid in by_id else None
    k_sc = (placements(plan).get(aid) or {}).get("scale") or 1.0
    # the mover's footprint at any yaw: a square of its larger horizontal half-extent
    half = max(box[1][0] - box[0][0], box[1][2] - box[0][2]) * k_sc / 2 if box else 0.0
    height = (box[1][1] - box[0][1]) * k_sc if box else 0.0
    others = {o: b for o, b in scene_boxes(plan, assets, used=set(sassets)).items() if o != aid}
    out_of_scene, hit = False, set()
    for kp, pos in camera_samples(good):
        if scale is not None and not out_of_scene and (
                abs(pos[0]) + half > scale or abs(pos[2]) + half > scale
                or pos[1] < -0.5 or pos[1] + height > scale):
            out_of_scene = True
            probs.append(f"{w}: motion.path 在 p={kp:.2f} 超出场景范围（scale_m={scale}），"
                         f"位置 {[round(x, 2) for x in pos]}")
        lo = [pos[0] - half, pos[1], pos[2] - half]
        hi = [pos[0] + half, pos[1] + height, pos[2] + half]
        for o, b in others.items():
            if o not in hit and all(lo[i] < b[1][i] + MOTION_MARGIN and b[0][i] - MOTION_MARGIN < hi[i]
                                    for i in range(3)):
                hit.add(o)
                probs.append(f"{w}: motion.path 在 p={kp:.2f} 让 {aid} 撞进模型 {o}"
                             f"（含 {MOTION_MARGIN} m 余量），位置 {[round(x, 2) for x in pos]}")
    return probs


def validate_plan(plan: dict, assets: list[dict], *, facts: dict | None = None,
                  moods: list[str] | None = None) -> list[str]:
    """Problems with a SitePlan (Chinese, one line each); [] = OK.

    facts: the facts.json object; default plan["facts"]. moods: the theme's mood names, when
    the theme exists already (otherwise any non-empty mood name passes)."""
    probs: list[str] = []
    if not isinstance(plan, dict):
        return ["plan 不是 JSON 对象"]
    by_id = {a.get("id"): a for a in assets or [] if isinstance(a, dict) and a.get("id")}
    fids = _fact_ids(plan, facts)

    def chk_len(where, field, val, n):
        if _len(val) > n:
            probs.append(f"{where}: {field} 超长（{_len(val)} > {n} 字）")

    if not str(plan.get("title") or "").strip():
        probs.append("缺少 title")
    chk_len("站点", "title", plan.get("title"), TITLE_MAX)
    chk_len("站点", "subtitle", plan.get("subtitle"), SUBTITLE_MAX)
    if plan.get("site_type") not in SITE_TYPES:
        probs.append(f"site_type {plan.get('site_type')!r} 不在 {SITE_TYPES} 中")

    scene = plan.get("scene") if isinstance(plan.get("scene"), dict) else {}
    if not scene:
        probs.append("缺少 scene")
    if scene and scene.get("world") not in WORLDS:
        probs.append(f"scene.world {scene.get('world')!r} 不在 {WORLDS} 中")
    scale = _num(scene.get("scale_m"))
    if scale is None or scale <= 0:
        probs.append("scene.scale_m 必须是正数")
        scale = None
    for i, pr in enumerate(scene.get("procedural") or []):
        if not isinstance(pr, dict) or not str(pr.get("kind") or "").strip():
            probs.append(f"scene.procedural[{i}] 缺少 kind")
    for i, pl in enumerate(scene.get("placements") or []):
        if not isinstance(pl, dict) or pl.get("asset") not in by_id:
            probs.append(f"scene.placements[{i}] 的 asset 不存在")
        elif _vec(pl.get("pos")) is None:
            probs.append(f"scene.placements[{i}] 的 pos 不是三维坐标")

    secs = plan.get("sections")
    if not isinstance(secs, list) or not secs:
        probs.append("缺少 sections")
        return probs
    if not MIN_SECTIONS <= len(secs) <= MAX_SECTIONS:
        probs.append(f"节数 {len(secs)} 不在 {MIN_SECTIONS}–{MAX_SECTIONS} 之间")

    boxes = scene_boxes(plan, assets)
    # Overlapping placed models.
    ids = sorted(boxes)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            A, B = boxes[a], boxes[b]
            if all(A[0][k] < B[1][k] and B[0][k] < A[1][k] for k in (0, 2)):
                probs.append(f"模型 {a} 和 {b} 的摆放位置重叠")

    seen = set()
    for i, s in enumerate(secs):
        if not isinstance(s, dict):
            probs.append(f"sections[{i}] 不是对象")
            continue
        sid = str(s.get("id") or "")
        w = f"节 {sid or i}"
        if not sid:
            probs.append(f"sections[{i}] 缺少 id")
        elif sid in seen:
            probs.append(f"{w}: id 重复")
        seen.add(sid)
        if s.get("kind") not in KINDS:
            probs.append(f"{w}: kind {s.get('kind')!r} 不在 {KINDS} 中")
        if not str(s.get("heading") or "").strip():
            probs.append(f"{w}: 缺少 heading")
        chk_len(w, "heading", s.get("heading"), HEADING_MAX)
        chk_len(w, "body", s.get("body"), BODY_MAX)
        mood = str(s.get("mood") or "").strip()
        if not mood:
            probs.append(f"{w}: 缺少 mood")
        elif moods is not None and mood not in moods:
            probs.append(f"{w}: mood {mood!r} 不在主题的 moods {list(moods)} 中")

        sfacts = s.get("facts") if isinstance(s.get("facts"), list) else []
        if s.get("facts") is not None and not isinstance(s.get("facts"), list):
            probs.append(f"{w}: facts 必须是列表")
        for fid in sfacts:
            if fids is not None and str(fid) not in fids:
                probs.append(f"{w}: fact {fid!r} 不存在")
        for field in ("heading", "body"):
            if _has_number(s.get(field)) and not sfacts and not _approx(s.get(field)):
                probs.append(f"{w}: {field} 有数字但没有引用 fact，也没有标「约」")

        sassets = s.get("assets") if isinstance(s.get("assets"), list) else []
        for aid in sassets:
            if aid not in by_id:
                probs.append(f"{w}: asset {aid!r} 不存在")

        # Camera.
        cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        keys = cam.get("keys") if isinstance(cam.get("keys"), list) else []
        good = []
        if len(keys) < 2:
            probs.append(f"{w}: camera.keys 至少要 2 个")
        if len(keys) > MAX_KEYS:
            probs.append(f"{w}: camera.keys 超过 {MAX_KEYS} 个")
        for j, k in enumerate(keys):
            kp = _num(k.get("p")) if isinstance(k, dict) else None
            pos = _vec(k.get("pos")) if isinstance(k, dict) else None
            tgt = _vec(k.get("target")) if isinstance(k, dict) else None
            fov = _num(k.get("fov")) if isinstance(k, dict) else None
            if kp is None or not 0 <= kp <= 1:
                probs.append(f"{w}: camera.keys[{j}].p 必须在 0..1")
            if pos is None or tgt is None:
                probs.append(f"{w}: camera.keys[{j}] 的 pos / target 不是三维坐标")
            if fov is None or not FOV_MIN <= fov <= FOV_MAX:
                probs.append(f"{w}: camera.keys[{j}].fov 必须在 {FOV_MIN}–{FOV_MAX}")
            if tgt is not None and scale is not None and not (
                    abs(tgt[0]) <= scale and abs(tgt[2]) <= scale and -0.5 <= tgt[1] <= scale):
                probs.append(f"{w}: camera.keys[{j}].target {tgt} 在场景范围（scale_m={scale}）之外")
            if pos is not None and tgt is not None and math.dist(pos, tgt) < 0.05:
                probs.append(f"{w}: camera.keys[{j}] 的 pos 和 target 重合")
            if kp is not None and pos is not None:
                good.append({"p": kp, "pos": pos})
        ps = [k["p"] for k in good]
        if len(good) == len(keys) and len(keys) >= 2:
            if ps != sorted(ps) or len(set(ps)) != len(ps):
                probs.append(f"{w}: camera.keys 的 p 必须递增")
            if ps[0] != 0 or ps[-1] != 1:
                probs.append(f"{w}: camera.keys 第一个 p 必须是 0，最后一个是 1")
        if cam.get("ease") is not None and cam.get("ease") not in EASES:
            probs.append(f"{w}: camera.ease {cam.get('ease')!r} 不在 {EASES} 中")
        good.sort(key=lambda k: k["p"])
        hit = set()
        for kp, pos in camera_samples(good):
            for aid, box in boxes.items():
                if aid not in hit and _inside(pos, box, CLIP_MARGIN):
                    hit.add(aid)
                    probs.append(f"{w}: 相机在 p={kp:.2f} 进入模型 {aid} 的包围盒"
                                 f"（含 {CLIP_MARGIN} m 余量），位置 {[round(x, 2) for x in pos]}")

        probs += motion_problems(w, s.get("motion"), sassets, by_id, plan, assets, scale)

        # Hotspots.
        hs = s.get("hotspots") if isinstance(s.get("hotspots"), list) else []
        if len(hs) > MAX_HOTSPOTS:
            probs.append(f"{w}: hotspots 超过 {MAX_HOTSPOTS} 个")
        for j, h in enumerate(hs):
            hw = f"{w} hotspot[{j}]"
            if not isinstance(h, dict):
                probs.append(f"{hw}: 不是对象")
                continue
            a = by_id.get(h.get("asset"))
            if a is None:
                probs.append(f"{hw}: asset {h.get('asset')!r} 不存在")
            else:
                if h.get("asset") not in sassets:
                    probs.append(f"{hw}: asset {h.get('asset')!r} 不在本节的 assets 里")
                names = {p.get("name") for p in a.get("parts") or [] if isinstance(p, dict)}
                if h.get("part") not in names:
                    probs.append(f"{hw}: part {h.get('part')!r} 不在 {h.get('asset')} 的部件列表里")
            at = _num(h.get("at"))
            if at is None or not 0 <= at <= 1:
                probs.append(f"{hw}: at 必须在 0..1")
            if not str(h.get("label") or "").strip():
                probs.append(f"{hw}: 缺少 label")
            chk_len(hw, "label", h.get("label"), LABEL_MAX)
            chk_len(hw, "text", h.get("text"), HOTSPOT_TEXT_MAX)
            if (_has_number(h.get("text")) or _has_number(h.get("label"))) and not sfacts \
                    and not _approx(f"{h.get('label')}{h.get('text')}"):
                probs.append(f"{hw}: 有数字但本节没有引用 fact，也没有标「约」")

        # Specs.
        sp = s.get("specs") if isinstance(s.get("specs"), list) else []
        if len(sp) > MAX_SPECS:
            probs.append(f"{w}: specs 超过 {MAX_SPECS} 行")
        for j, r in enumerate(sp):
            rw = f"{w} specs[{j}]"
            if not isinstance(r, dict) or not str(r.get("k") or "").strip() \
                    or not str(r.get("v") or "").strip():
                probs.append(f"{rw}: 需要 k 和 v")
                continue
            chk_len(rw, "k", r.get("k"), SPEC_K_MAX)
            chk_len(rw, "v", r.get("v"), SPEC_V_MAX)
            f = r.get("fact")
            if f:
                if fids is not None and str(f) not in fids:
                    probs.append(f"{rw}: fact {f!r} 不存在")
            elif _has_number(r.get("v")) and not _approx(r.get("v")):
                probs.append(f"{rw}: 数值没有 fact 出处，也没有标「约」")

    if isinstance(secs[0], dict) and secs[0].get("kind") != "hero":
        probs.append("第一节应该是 hero")
    if len(secs) > 1 and isinstance(secs[-1], dict) and secs[-1].get("kind") != "outro":
        probs.append("最后一节应该是 outro")
    return probs


# ----------------------------------------------------------------- normalise

def _slug(s, i: int) -> str:
    v = SLUG.sub("-", str(s or "").strip().lower()).strip("-")[:32]
    return v or f"s{i + 1}"


def _cut(s, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _norm_motion(m, sassets: list) -> dict | None:
    """Clean section.motion; None when it is unusable (asset not in the section, unknown kind)."""
    if not isinstance(m, dict) or m.get("asset") not in sassets:
        return None
    kind = str(m.get("kind") or "").strip().lower()
    if kind not in MOTION_KINDS:
        return None
    out = {"asset": m["asset"], "kind": kind}
    path = []
    for k in m.get("path") or []:
        if not isinstance(k, dict):
            continue
        pos, p = _vec(k.get("pos")), _num(k.get("p"))
        if pos is None or p is None:
            continue
        row = {"p": round(min(1.0, max(0.0, p)), 3), "pos": [round(x, 3) for x in pos]}
        if _num(k.get("yaw")) is not None:
            row["yaw"] = round(_num(k.get("yaw")), 2)
        path.append(row)
    path.sort(key=lambda k: k["p"])
    if path:
        out["path"] = path
    for f in ("yaw", "pitch"):
        if _num(m.get(f)) is not None:
            out[f] = round(_num(m.get(f)), 2)
    return out


def normalise(raw: dict, assets: list[dict], facts: dict | None, *, site_type: str,
              language: str, truncate: bool = False) -> dict:
    """Clean types, enums and references without changing the model's intent. Unknown fact
    and asset ids are dropped; free-text kinds/eases are mapped to the enum. truncate=True
    also cuts over-long copy (last resort after the repair round)."""
    by_id = {a.get("id"): a for a in assets or [] if isinstance(a, dict) and a.get("id")}
    fact_rows = [f for f in (facts or {}).get("facts") or [] if isinstance(f, dict) and f.get("id")]
    fids = {str(f["id"]) for f in fact_rows}
    T = (lambda s, n: _cut(s, n)) if truncate else (lambda s, n: re.sub(r"\s+", " ", str(s or "")).strip())

    st = str(raw.get("site_type") or "").strip().lower()
    if site_type in SITE_TYPES:
        st = site_type
    elif st not in SITE_TYPES:
        st = "showcase" if by_id else "story"
    scene = raw.get("scene") if isinstance(raw.get("scene"), dict) else {}
    world = str(scene.get("world") or "").strip().lower()
    scale = _num(scene.get("scale_m"))
    out_scene = {"world": world if world in WORLDS else ("studio" if by_id else "abstract"),
                 "scale_m": scale if scale and scale > 0 else 20,
                 "procedural": [{k: v for k, v in p.items() if k in ("kind", "note")}
                                for p in scene.get("procedural") or []
                                if isinstance(p, dict) and str(p.get("kind") or "").strip()]}
    pls = []
    for pl in scene.get("placements") or []:
        if isinstance(pl, dict) and pl.get("asset") in by_id and _vec(pl.get("pos")):
            row = {"asset": pl["asset"], "pos": _vec(pl["pos"]), "rot_y": _num(pl.get("rot_y")) or 0.0}
            sc = _num(pl.get("scale"))
            if sc and sc > 0 and abs(sc - 1.0) > 1e-6:
                row["scale"] = sc
            pls.append(row)
    if pls:
        out_scene["placements"] = pls

    secs, used_facts, seen = [], [], set()
    raw_secs = [s for s in raw.get("sections") or [] if isinstance(s, dict)]
    for i, s in enumerate(raw_secs):
        sid = _slug(s.get("id"), i)
        while sid in seen:
            sid = f"{sid}-{i + 1}"
        seen.add(sid)
        kind = str(s.get("kind") or "").strip().lower()
        if kind not in KINDS:
            kind = "hero" if i == 0 else "outro" if i == len(raw_secs) - 1 else "feature"
        sf = [str(x) for x in (s.get("facts") or []) if str(x) in fids] \
            if isinstance(s.get("facts"), list) else []
        sf = list(dict.fromkeys(sf))
        sa = list(dict.fromkeys(x for x in (s.get("assets") or []) if x in by_id)) \
            if isinstance(s.get("assets"), list) else []
        cam = s.get("camera") if isinstance(s.get("camera"), dict) else {}
        keys = []
        for k in cam.get("keys") or []:
            if not isinstance(k, dict):
                continue
            pos, tgt, p = _vec(k.get("pos")), _vec(k.get("target")), _num(k.get("p"))
            if pos is None or tgt is None or p is None:
                continue
            fov = _num(k.get("fov")) or 35.0
            keys.append({"p": round(min(1.0, max(0.0, p)), 3), "pos": [round(x, 3) for x in pos],
                         "target": [round(x, 3) for x in tgt],
                         "fov": round(min(FOV_MAX, max(FOV_MIN, fov)), 1)})
        keys.sort(key=lambda k: k["p"])
        ease = cam.get("ease") if cam.get("ease") in EASES else "easeInOutCubic"
        hs = []
        for h in s.get("hotspots") or []:
            if not isinstance(h, dict):
                continue
            at = _num(h.get("at"))
            hs.append({"asset": h.get("asset"), "part": h.get("part"),
                       "label": T(h.get("label"), LABEL_MAX), "text": T(h.get("text"), HOTSPOT_TEXT_MAX),
                       "at": round(min(1.0, max(0.0, at if at is not None else 0.4)), 3)})
            if h.get("asset") in by_id and h.get("asset") not in sa:
                sa.append(h.get("asset"))
        specs = []
        for r in s.get("specs") or []:
            if not isinstance(r, dict):
                continue
            row = {"k": T(r.get("k"), SPEC_K_MAX), "v": T(r.get("v"), SPEC_V_MAX)}
            f = str(r.get("fact") or "")
            if f in fids:
                row["fact"] = f
                if f not in sf:
                    sf.append(f)
            specs.append(row)
        sec = {"id": sid, "kind": kind, "heading": T(s.get("heading"), HEADING_MAX),
               "body": T(s.get("body"), BODY_MAX), "facts": sf, "assets": sa,
               "camera": {"keys": keys, "ease": ease}, "hotspots": hs, "specs": specs,
               "mood": _slug(s.get("mood"), 0) if s.get("mood") else "default"}
        mo = _norm_motion(s.get("motion"), sa)
        if mo:
            sec["motion"] = mo
        if s.get("notes"):
            sec["notes"] = _cut(s.get("notes"), 200)
        secs.append(sec)
        used_facts += [f for f in sf if f not in used_facts]

    return {"title": T(raw.get("title"), TITLE_MAX), "subtitle": T(raw.get("subtitle"), SUBTITLE_MAX),
            "language": _lang_code(language), "site_type": st, "scene": out_scene,
            "sections": secs,
            "facts": [{"id": str(f["id"]), "claim": f.get("claim"),
                       "source_url": f.get("source_url"), "source_title": f.get("source_title")}
                      for f in fact_rows if str(f["id"]) in used_facts]}


def push_camera_out(plan: dict, assets: list[dict]) -> int:
    """Deterministic last resort: move every camera key that sits inside a model box (with
    margin) outward along the line from the box centre until it is clear. Returns the number of
    keys moved. Segments between clear keys can still cross a box; validate_plan reports that."""
    boxes = scene_boxes(plan, assets)
    moved = 0
    for s in plan.get("sections") or []:
        for k in s.get("camera", {}).get("keys") or []:
            pos = _vec(k.get("pos"))
            if pos is None:
                continue
            changed = False
            for box in boxes.values():
                if not _inside(pos, box, CLIP_MARGIN):
                    continue
                c = [(box[0][i] + box[1][i]) / 2 for i in range(3)]
                d = [pos[i] - c[i] for i in range(3)]
                if math.hypot(*d) < 1e-6:
                    d = [0.0, 0.3, 1.0]
                for _ in range(60):
                    pos = [c[i] + d[i] for i in range(3)]
                    if not _inside(pos, box, CLIP_MARGIN):
                        break
                    d = [x * 1.15 for x in d]
                changed = True
            if changed:
                k["pos"] = [round(x, 3) for x in pos]
                moved += 1
    return moved


# ----------------------------------------------------------------- prompt

def _asset_block(assets: list[dict]) -> str:
    if not assets:
        return ("\n\nModels: none. Build every section from procedural elements "
                "(scene.procedural) and leave all \"assets\" and \"hotspots\" empty.")
    rows = []
    for a in assets:
        box = _bbox(a)
        head = f"- id {a.get('id')!r}: {a.get('name') or a.get('id')}"
        if box:
            lo, hi = box
            size = [round(hi[i] - lo[i], 2) for i in range(3)]
            half = math.dist(lo, hi) / 2
            head += (f"; bbox_m {[[round(x, 2) for x in lo], [round(x, 2) for x in hi]]}"
                     f" (size x/y/z {size} m); a full view needs the camera about "
                     f"{round(max(2.0, half * 2.2), 1)} m from its centre")
        rs = a.get("real_size_m")
        if isinstance(rs, dict) and rs.get("value"):
            head += f"; real {rs.get('axis')} {rs.get('value')} m"
        parts = [p for p in a.get("parts") or [] if isinstance(p, dict) and p.get("name")]
        if parts:
            head += "\n  parts (name @ centre_m):"
            for p in parts[:MAX_PARTS_IN_PROMPT]:
                c = _vec(p.get("center_m"))
                head += f"\n    {p['name']}" + (f" @ {[round(x, 2) for x in c]}" if c else "")
        else:
            head += "\n  parts: none (no hotspots on this model)"
        mv = movable_parts(a)
        if mv:
            head += "\n  movable parts: " + ", ".join(f"{m['name']} ({m.get('kind')})" for m in mv)
        else:
            head += "\n  movable parts: none (fused geometry: move the whole model or the camera)"
        if not can_aim(a):
            head += "\n  aim: not possible (no yaw/pitch part)"
        rows.append(head)
    return "\n\nModels (box coordinates are before placement; placement moves them):\n" + "\n".join(rows)


def _facts_block(facts: dict | None) -> str:
    rows = []
    for f in (facts or {}).get("facts") or []:
        if isinstance(f, dict) and f.get("id") and f.get("claim"):
            src = f.get("source_title") or f.get("source_url") or "model knowledge"
            rows.append(f"- {f['id']}: {f['claim']} (source: {src})")
    s = (facts or {}).get("summary") or ""
    a = (facts or {}).get("angle") or ""
    return ("\n\nResearch (the factual basis; cite fact ids):\n"
            f"Summary: {s or '-'}\nSuggested angle: {a or '-'}\nFacts:\n" + ("\n".join(rows) or "- (none)"))


def build_prompt(topic: str, brief: str, assets: list[dict], facts: dict | None, *,
                 sections: int, language: str, site_type: str = "auto",
                 moods: list[str] | None = None) -> tuple[str, str]:
    """(system, user)."""
    if site_type in SITE_TYPES:
        guide = f"Site type: {TYPE_GUIDE[site_type]}"
        st_field = f'"{site_type}"'
    else:
        guide = AUTO_GUIDE
        st_field = '"showcase|story|place|brand"'
    mood_rule = (f" Use only these mood names: {', '.join(moods)}." if moods else "")
    system = SYSTEM.format(
        n=sections, type_guide=guide, title_max=TITLE_MAX, subtitle_max=SUBTITLE_MAX,
        lang_code=_lang_code(language), site_type_field=st_field, kinds="|".join(KINDS),
        kinds_list=", ".join(KINDS), heading_max=HEADING_MAX, body_max=BODY_MAX,
        eases="|".join(EASES), label_max=LABEL_MAX, hotspot_max=HOTSPOT_TEXT_MAX,
        spec_k=SPEC_K_MAX, spec_v=SPEC_V_MAX, max_keys=MAX_KEYS, margin=CLIP_MARGIN, motion_margin=MOTION_MARGIN,
        fov_min=FOV_MIN, fov_max=FOV_MAX, max_hotspots=MAX_HOTSPOTS, mood_rule=mood_rule,
        language=language)
    user = f"Topic: {topic}\nLanguage: {language}\nSections: {sections}"
    if brief and brief.strip():
        user += "\n\nBrief from the user (follow it):\n" + brief.strip()[:6000]
    user += "\n\nscene.procedural: the runtime itself builds these kinds once for the whole " \
            "site (visible in every section): " + ", ".join(RUNTIME_PROCEDURAL) + \
            ". Any other kind (e.g. " + ", ".join(k for k in PROCEDURAL_HINT if k not in RUNTIME_PROCEDURAL) + \
            ") is built by the section authors from your note, inside the sections that need it."
    user += _asset_block(assets)
    user += _facts_block(facts)
    return system, user


# ----------------------------------------------------------------- write

def write_plan(topic: str, brief: str, assets: list[dict], facts: dict | None, *,
               sections: int = 6, language: str = "中文", log=None, site_type: str = "auto",
               moods: list[str] | None = None, effort: str | None = None,
               repair: bool = True) -> dict:
    """The SitePlan (§4). facts=None → app.canvas.research.research(topic, brief, language).

    site_type: showcase | story | place | brand | auto (the model picks). One Opus call; when
    validate_plan finds problems, one repair call with the problem list; what is still wrong
    after that is fixed deterministically where possible (copy cut, camera keys pushed out of
    model boxes) and the remaining problems are logged and stored in plan["problems"]."""
    sections = max(MIN_SECTIONS, min(MAX_SECTIONS, int(sections)))
    assets = [a for a in assets or [] if isinstance(a, dict) and a.get("id")]
    if facts is None:
        _say(log, "plan: no facts given, running research")
        facts = canvas_research.research(topic, brief, language, log=log, effort=effort)
    system, user = build_prompt(topic, brief, assets, facts, sections=sections,
                                language=language, site_type=site_type, moods=moods)
    kw = llm.effort_kw(effort)
    raw = canvas_research._json_obj(llm.ask(system, user, max_tokens=16000, **kw))
    plan = normalise(raw, assets, facts, site_type=site_type, language=language)
    probs = validate_plan(plan, assets, facts=facts, moods=moods)
    if probs and len(plan["sections"]) != sections:
        probs.append(f"节数应该是 {sections}")
    _say(log, f"plan: {len(plan['sections'])} sections, site_type={plan['site_type']}, "
              f"{len(probs)} problems")
    if probs and repair:
        for p in probs[:20]:
            _say(log, f"plan: {p}")
        msg = REPAIR.format(problems="\n".join(f"- {p}" for p in probs[:40]),
                            plan=json.dumps(raw, ensure_ascii=False))
        try:
            raw2 = canvas_research._json_obj(
                llm.ask(system, f"{user}\n\n{msg}", max_tokens=16000, **kw))
            plan2 = normalise(raw2, assets, facts, site_type=site_type, language=language)
            probs2 = validate_plan(plan2, assets, facts=facts, moods=moods)
            if len(probs2) <= len(probs) and plan2["sections"]:
                plan, probs = plan2, probs2
            _say(log, f"plan: after repair {len(probs2)} problems")
        except Exception as e:  # keep the first plan
            _say(log, f"plan: repair failed: {e}")
    fixed = fix_aim(plan, assets)
    if fixed:
        _say(log, f"plan: {fixed} aim motions on models without yaw/pitch parts -> whole-model turn")
        probs = validate_plan(plan, assets, facts=facts, moods=moods)
        if len(plan["sections"]) != sections:
            probs.append(f"节数应该是 {sections}")
    if probs:
        plan = normalise(plan, assets, facts, site_type=plan["site_type"], language=language,
                         truncate=True)
        moved = push_camera_out(plan, assets)
        if moved:
            _say(log, f"plan: moved {moved} camera keys out of model boxes")
        probs = validate_plan(plan, assets, facts=facts, moods=moods)
    if probs:
        plan["problems"] = probs
        for p in probs:
            _say(log, f"plan: remaining: {p}")
    return plan
