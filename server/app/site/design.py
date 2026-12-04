"""Design sample of a cinematic 3D website (docs/SITE_CONTRACT.md §6).

make_design(sd) writes the design contract every section sub-agent follows -- theme.json
(palette, type, moods, post effects, layout) -- plus one sample section module that shows how
to use the kit and the theme. The sample is the most information-dense section that is not a
hero / outro. Its scroll stills (5 progress values) go through one vision check; with errors
there is one rewrite (≤2 rounds, the round with fewer errors is kept; a first round without
errors ends it). Human feedback has the highest priority; a style preset (presets/<id>.json)
seeds theme.json and goes into the prompt below the feedback.

normalize_theme(raw, base, moods) -> (theme, problems)  theme.json schema + clamps
pick_sample(plan)                  -> section id of the design sample
make_design(sd, log, feedback, preset) -> {theme, sample_id, sample_src, rounds, issues, ...}

Writes <d>/theme.json, <d>/sections/<sample>.js, <d>/design/sample.json,
<d>/design/sample_<k>.png and <d>/design/sample_sheet.jpg.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from ..canvas.design import json_obj as _json_obj, unfence as _unfence
from ..canvas.page import contact_sheet
from . import workers as W

if TYPE_CHECKING:
    from .workers import SiteContext

MAX_ROUNDS = 2
STILL_PS = (0.05, 0.3, 0.5, 0.75, 0.95)
STEP_TOKENS = 32000
SAMPLE_LINES = 220
MAX_TRIS, MAX_CALLS = 400_000, 300       # §8 budget, checked per still
HEX = re.compile(r"^#[0-9a-fA-F]{6}$|^#[0-9a-fA-F]{3}$")
SKIP_KINDS = ("hero", "outro")
PALETTE_KEYS = ("bg", "ink", "dim", "accent", "accent2")
MOOD_KEYS = ("light", "env", "fog", "ground", "sky")
LAYOUTS = ("left", "right", "center")
# rem at a 16 px root: (min, max, default). The minimums are the readability floors of a
# cinematic page (body 17 px; label drives spec rows and hotspot card titles, 15 px); the runtime
# CSS enforces the same floors in px (values rounded up to the 3 decimals _num keeps).
TYPE_CLAMP = {"h1": (2.0, 7.0, 4.2), "h2": (1.3, 4.0, 2.4), "body": (1.063, 1.4, 1.1),
              "label": (0.938, 1.1, 0.95)}
POST_CLAMP = {"bloom": (0.0, 1.5, 0.3), "grain": (0.0, 0.3, 0.03), "vignette": (0.0, 1.0, 0.3)}
ISSUE_KINDS = ("code", "perf", "camera_clip", "model_offscreen", "hotspot_misplaced",
               "text_over_model", "clipped", "overlap", "unreadable", "empty", "static",
               "wrong_content", "style", "other")
META_KEYS = ("id", "name", "summary", "best_for", "source", "prompt")   # preset-only fields

# ---- mood schema ----------------------------------------------------------------------------
# ONE mood schema for the whole site: the one runtime/kit.js reads (see the comment at its top;
# docs/SITE_CONTRACT.md §6). normalize_mood() also converts the older flat form
# (key / key_intensity / key_dir, ambient as a number, env kind "sky", ground "reflective",
# sky {kind: color|gradient|stars}) into it, so model output in either form works.
#   light : preset name (LIGHT_PRESETS) or {preset?, key?, fill?, rim?: {color, intensity, dir},
#           hemi?: {sky, ground, intensity}, ambient?: {color, intensity}, shadows?, exposure?}
#   env   : {kind: room|gradient|none, intensity, top?, horizon?, bottom?}
#   fog   : null | {color?, near, far} | {color?, density}
#   ground: {kind: none|plane|shadow|disc|grid|terrain, color?, roughness?, metalness?, ...}
#   sky   : colour | palette token | {top, horizon?, bottom} | "env" | "transparent"
# Colours are #rrggbb or a palette token (bg, ink, dim, accent, accent2).
LIGHT_PRESETS = ("studio", "soft", "dramatic", "low-sun", "night", "flat", "top")
ENV_KINDS = ("room", "gradient", "none")
GROUND_KINDS = ("none", "plane", "shadow", "disc", "grid", "terrain")
LIGHT_DIRS = {"key": [0.6, 0.9, 0.55], "fill": [-0.8, 0.4, 0.35], "rim": [-0.3, 0.6, -0.9]}

DEFAULT_MOOD = {
    "light": {"key": {"color": "#ffffff", "intensity": 2.5, "dir": [0.6, 0.9, 0.55]},
              "fill": {"color": "#9fb4ff", "intensity": 0.6, "dir": [-0.8, 0.4, 0.35]},
              "rim": {"color": "#ffffff", "intensity": 1.2, "dir": [-0.3, 0.6, -0.9]},
              "hemi": {"sky": "#ffffff", "ground": "#303030", "intensity": 0.3}},
    "env": {"kind": "room", "intensity": 0.6},
    "fog": None,
    "ground": {"kind": "disc"},
    "sky": "bg",
}
DEFAULT_THEME = {
    "palette": {"bg": "#0b0c10", "ink": "#f2f2f0", "dim": "#9a9ca3", "accent": "#e8b04a",
                "accent2": "#5fb3d9"},
    "font": {"head": '"Noto Sans CJK SC","PingFang SC",system-ui,sans-serif',
             "body": '"Noto Sans CJK SC","PingFang SC",system-ui,sans-serif'},
    "type": {k: v[2] for k, v in TYPE_CLAMP.items()},
    "moods": {"default": DEFAULT_MOOD},
    "mood_default": "default",
    "post": {"bloom": 0.3, "dof": None, "grain": 0.03, "vignette": 0.3},
    "layout": "left",
    "hotspot_style": "dot + thin leader line + small label card",
    "notes": "",
}


# ---- theme.json ------------------------------------------------------------------------------

def _num(v, lo, hi, default):
    if isinstance(v, bool):
        return default
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if x != x:  # NaN
        return default
    return round(min(hi, max(lo, x)), 3)


def _colour(v, default, where, problems):
    if isinstance(v, str) and (HEX.match(v.strip()) or v.strip() in PALETTE_KEYS):
        return v.strip()
    if v is not None:
        problems.append(f"{where}: {v!r} is not #rrggbb or a palette name (reset)")
    return default


def _vec3(v, default):
    if isinstance(v, (list, tuple)) and len(v) == 3:
        try:
            out = [round(float(x), 3) for x in v]
            if any(out):
                return out
        except (TypeError, ValueError):
            pass
    return list(default)


def _light(v, base, where, problems):
    if isinstance(v, str):
        if v in LIGHT_PRESETS:
            return v
        problems.append(f"{where}: unknown light preset {v!r} (reset)")
        return copy.deepcopy(base)
    if not isinstance(v, dict):
        if v is not None:
            problems.append(f"{where}: not an object (reset)")
        return copy.deepcopy(base)
    out = {}
    if v.get("preset") in LIGHT_PRESETS:
        out["preset"] = v["preset"]
    for k in ("key", "fill", "rim"):
        x = v.get(k)
        if isinstance(x, str):  # flat form: key / key_intensity / key_dir
            x = {"color": x, "intensity": v.get(f"{k}_intensity"), "dir": v.get(f"{k}_dir")}
        if isinstance(x, dict):
            out[k] = {"color": _colour(x.get("color"), "#ffffff", f"{where}.{k}.color", problems),
                      "intensity": _num(x.get("intensity"), 0, 20, 1.0),
                      "dir": _vec3(x.get("dir"), LIGHT_DIRS[k])}
    h = v.get("hemi")
    if isinstance(h, dict):
        out["hemi"] = {"sky": _colour(h.get("sky"), "#ffffff", f"{where}.hemi.sky", problems),
                       "ground": _colour(h.get("ground"), "#202020", f"{where}.hemi.ground", problems),
                       "intensity": _num(h.get("intensity"), 0, 5, 0.4)}
    a = v.get("ambient")
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        a = {"color": "#ffffff", "intensity": a}
    if isinstance(a, dict):
        out["ambient"] = {"color": _colour(a.get("color"), "#ffffff", f"{where}.ambient.color", problems),
                          "intensity": _num(a.get("intensity"), 0, 3, 0.2)}
    if isinstance(v.get("shadows"), bool):
        out["shadows"] = v["shadows"]
    if v.get("exposure") is not None:
        out["exposure"] = _num(v["exposure"], 0.2, 3.0, 1.0)
    if not any(k in out for k in ("preset", "key", "fill", "rim", "hemi", "ambient")):
        problems.append(f"{where}: no lights (reset)")
        return copy.deepcopy(base)
    return out


def _env(v, base, where, problems):
    if isinstance(v, str):
        v = {"kind": v}
    if not isinstance(v, dict):
        if v is not None:
            problems.append(f"{where}: not an object (reset)")
        return copy.deepcopy(base)
    kind = {"sky": "gradient", "studio": "room"}.get(v.get("kind"), v.get("kind"))
    if kind not in ENV_KINDS:
        problems.append(f"{where}.kind: {v.get('kind')!r} not in {ENV_KINDS} (room)")
        kind = "room"
    out = {"kind": kind, "intensity": _num(v.get("intensity"), 0, 4, 0.6 if kind == "room" else 1.0)}
    for k in ("top", "horizon", "bottom"):
        if v.get(k) is not None:
            out[k] = _colour(v[k], "bg", f"{where}.{k}", problems)
    return out


def _fog(v, where, problems):
    if v is None or v is False or v in ("none", "off", ""):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return {"density": _num(v, 0, 1, 0.02)}
    if not isinstance(v, dict):
        problems.append(f"{where}: not an object (off)")
        return None
    out = {}
    if v.get("color") is not None:
        out["color"] = _colour(v["color"], "bg", f"{where}.color", problems)
    if v.get("density") is not None:
        out["density"] = _num(v["density"], 0, 1, 0.02)
        return out
    near, far = _num(v.get("near"), 0, 5000, 10), _num(v.get("far"), 0.1, 20000, 60)
    out["near"], out["far"] = near, max(far, near + 1)
    return out


def _ground(v, base, where, problems):
    if isinstance(v, str):
        v = ({**(base if isinstance(base, dict) else {}), "color": v} if v.startswith("#")
             else {"kind": v})
    if not isinstance(v, dict):
        if v is not None:
            problems.append(f"{where}: not an object (reset)")
        return copy.deepcopy(base)
    out = {k: x for k, x in v.items() if k not in ("kind", "color", "roughness", "metalness")}
    kind = v.get("kind")
    if kind == "reflective":  # flat form: a glossy floor
        kind = "plane"
        out.setdefault("roughness", 0.3)
        out.setdefault("metalness", 0.4)
    if kind not in GROUND_KINDS:
        problems.append(f"{where}.kind: {v.get('kind')!r} not in {GROUND_KINDS} (disc)")
        kind = "disc"
    out["kind"] = kind
    if v.get("color") is not None:
        out["color"] = _colour(v["color"], "bg", f"{where}.color", problems)
    for k in ("roughness", "metalness"):
        if v.get(k) is not None:
            out[k] = _num(v[k], 0, 1, 0.8 if k == "roughness" else 0.0)
    return out


def _sky(v, where, problems):
    if isinstance(v, str):
        if v in ("env", "transparent"):
            return v
        return _colour(v, "bg", where, problems)
    if not isinstance(v, dict):
        if v is not None:
            problems.append(f"{where}: not a colour or object (bg)")
        return "bg"
    if v.get("kind") == "color" or ("bottom" not in v and "horizon" not in v and v.get("kind") != "gradient"):
        return _colour(v.get("color") or v.get("top"), "bg", where, problems)
    out = {"top": _colour(v.get("top"), "bg", f"{where}.top", problems),
           "bottom": _colour(v.get("bottom") or v.get("top"), "bg", f"{where}.bottom", problems)}
    if v.get("horizon") is not None:
        out["horizon"] = _colour(v["horizon"], "bg", f"{where}.horizon", problems)
    return out


def normalize_mood(raw, base: dict | None = None, name: str = "mood",
                   problems: list | None = None) -> dict:
    """A mood {light, env, fog, ground, sky} in the kit schema (see above): missing parts
    from base (then DEFAULT_MOOD); the flat form is converted; colours and numbers checked."""
    problems = [] if problems is None else problems
    base = base or DEFAULT_MOOD
    raw = raw if isinstance(raw, dict) else {}
    w = f"moods.{name}"
    out = {
        "light": _light(raw["light"], base.get("light", DEFAULT_MOOD["light"]), f"{w}.light", problems)
        if "light" in raw else copy.deepcopy(base.get("light", DEFAULT_MOOD["light"])),
        "env": _env(raw["env"], base.get("env", DEFAULT_MOOD["env"]), f"{w}.env", problems)
        if "env" in raw else copy.deepcopy(base.get("env", DEFAULT_MOOD["env"])),
        "fog": _fog(raw["fog"], f"{w}.fog", problems) if "fog" in raw else copy.deepcopy(base.get("fog")),
        "ground": _ground(raw["ground"], base.get("ground", DEFAULT_MOOD["ground"]), f"{w}.ground", problems)
        if "ground" in raw else copy.deepcopy(base.get("ground", DEFAULT_MOOD["ground"])),
        "sky": _sky(raw["sky"], f"{w}.sky", problems) if "sky" in raw else copy.deepcopy(base.get("sky", "bg")),
    }
    return out


def mood_problems(m) -> list[str]:
    """Schema problems of an already-normalised mood (empty = it is in the kit schema)."""
    probs: list[str] = []
    again = normalize_mood(m, DEFAULT_MOOD, "m", probs)
    if again != {k: (m or {}).get(k) for k in MOOD_KEYS}:
        probs.append("mood is not in the kit schema (normalising changes it)")
    return probs


def _post(v, base, problems) -> dict:
    v = v if isinstance(v, dict) else {}
    out = {}
    b = v.get("bloom", base.get("bloom"))
    if isinstance(b, dict):
        out["bloom"] = {"strength": _num(b.get("strength"), 0, 1.5, 0.3)}
        for k, lo, hi, d in (("radius", 0, 1.5, 0.4), ("threshold", 0, 1, 0.85)):
            if b.get(k) is not None:
                out["bloom"][k] = _num(b[k], lo, hi, d)
    else:
        out["bloom"] = _num(b, 0, 1.5, 0.3)
    d = v.get("dof", base.get("dof"))
    if isinstance(d, dict) and d.get("focus") is not None:
        out["dof"] = {"focus": _num(d["focus"], 0.1, 5000, 10), "aperture": _num(d.get("aperture"), 0, 0.05, 0.002)}
    else:  # a bare number has no focus distance: depth of field stays off (sections may call kit.dof)
        out["dof"] = None
    for k in ("grain", "vignette"):
        lo, hi, dd = POST_CLAMP[k]
        out[k] = _num(v.get(k, base.get(k)), lo, hi, dd)
    return out


def normalize_theme(raw: dict | None, base: dict | None = None,
                    moods: list[str] | tuple = ()) -> tuple[dict, list[str]]:
    """theme.json schema (§6): raw over base (a preset or the previous theme) over
    DEFAULT_THEME, colours checked, type / post clamped, layout enum, every mood name in
    `moods` (the moods the plan uses) present (missing ones copy mood_default). Preset-only
    fields (name, summary, best_for, source, prompt) are dropped; theme["preset"] keeps the id.
    Returns (theme, problems); never raises."""
    problems: list[str] = []
    raw = raw if isinstance(raw, dict) else {}
    base = copy.deepcopy(base) if isinstance(base, dict) else {}
    preset_id = base.get("id") if base.get("best_for") is not None else base.get("preset")
    t = copy.deepcopy(DEFAULT_THEME)
    for src in (base, raw):
        for k, v in src.items():
            if k in META_KEYS or k == "moods":
                continue
            if k in ("palette", "font", "type", "post") and isinstance(v, dict):
                t[k] = {**t[k], **v}
            else:
                t[k] = v
    # moods: the model's set wins as a whole, else the base's, else the default one
    for src in (raw, base):
        if isinstance(src.get("moods"), dict) and src["moods"]:
            t["moods"] = copy.deepcopy(src["moods"])
            break
    for k in PALETTE_KEYS:
        v = str(t["palette"].get(k) or "")
        if not HEX.match(v):
            problems.append(f"palette.{k}: {v!r} is not #rrggbb (reset)")
            t["palette"][k] = (base.get("palette") or {}).get(k) or DEFAULT_THEME["palette"][k]
    for k in ("head", "body"):
        if not str(t["font"].get(k) or "").strip():
            t["font"][k] = DEFAULT_THEME["font"][k]
    for k, (lo, hi, d) in TYPE_CLAMP.items():
        t["type"][k] = _num(t["type"].get(k), lo, hi, d)
    t["post"] = _post(t["post"], DEFAULT_THEME["post"], problems)
    if t.get("layout") not in LAYOUTS:
        problems.append(f"layout: {t.get('layout')!r} not in {LAYOUTS} (reset)")
        t["layout"] = base.get("layout") if base.get("layout") in LAYOUTS else "left"
    moods_in = t["moods"] if isinstance(t["moods"], dict) and t["moods"] else {"default": DEFAULT_MOOD}
    md = t.get("mood_default")
    if md not in moods_in:
        if md:
            problems.append(f"mood_default {md!r} is not a mood (using the first one)")
        md = next(iter(moods_in))
    ref = normalize_mood(moods_in[md], None, md, problems)
    out_moods = {md: ref}
    for name, m in moods_in.items():
        if name != md:
            out_moods[str(name)] = normalize_mood(m, ref, str(name), problems)
    for name in moods or ():
        if name and name not in out_moods:
            problems.append(f"mood {name!r} used by the plan is missing (copied {md!r})")
            out_moods[name] = copy.deepcopy(ref)
    t["moods"], t["mood_default"] = out_moods, md
    t["hotspot_style"] = str(t.get("hotspot_style") or DEFAULT_THEME["hotspot_style"])[:300]
    t["notes"] = str(t.get("notes") or "")[:1500]
    if preset_id:
        t["preset"] = str(preset_id)
    return t, problems


def plan_moods(plan: dict) -> list[str]:
    return list(dict.fromkeys(str(s["mood"]) for s in plan.get("sections") or [] if s.get("mood")))


# ---- sample pick -----------------------------------------------------------------------------

def sample_score(s: dict) -> float:
    return (3 * len(s.get("hotspots") or []) + 2 * len(s.get("specs") or [])
            + len(s.get("facts") or []) + 1.5 * len(s.get("assets") or [])
            + len(str(s.get("body") or "")) / 60.0
            + len((s.get("camera") or {}).get("keys") or []) * 0.5)


def pick_sample(plan: dict) -> str:
    """The most information-dense section that is not a hero / outro (and, with 3+ sections,
    not the first or last one); ties -> the earlier section."""
    secs = plan.get("sections") or []
    if not secs:
        raise ValueError("plan has no sections")
    pool = [s for k, s in enumerate(secs) if s.get("kind") not in SKIP_KINDS
            and (len(secs) < 3 or 0 < k < len(secs) - 1)]
    pool = pool or [s for s in secs if s.get("kind") not in SKIP_KINDS] or secs
    best = max(pool, key=lambda s: (sample_score(s), -secs.index(s)))
    return best["id"]


# ---- prompts ---------------------------------------------------------------------------------

SITE_TYPE_NOTES = {
    "showcase": "showcase: one or a few hero models; the camera orbits and pushes in on parts; "
                "hotspots and spec tables carry the facts; neutral backdrop that flatters materials; "
                "the models themselves move (drive / fly / aim / spinning parts), the sample shows how.",
    "story": "story: the scene changes with the chapters; models are props; the copy leads; "
             "procedural elements (particles, diagrams in space, terrain) carry each idea.",
    "place": "place: the camera travels through one large scene; landmarks are revealed in turn; "
             "fog and light tell depth and time.",
    "brand": "brand: abstract geometry, particles and light; strong typography; few, bold "
             "accent moments; no model needed.",
}

DESIGN_SYSTEM = """You are the art director AND the lead front-end engineer of a cinematic,
scroll-driven 3D website (three.js). Several engineers will later write the other sections IN
PARALLEL, each seeing only your two deliverables, so your work keeps the whole site consistent.
Write:
1. theme.json: the design contract (palette, fonts, type scale, moods, post effects, text
   column layout, hotspot style, notes). The runtime kit builds lights, environment, fog,
   ground and sky from the mood parameters; nothing about the scene is hard-coded elsewhere.
2. The SAMPLE section module: the reference every engineer copies for look, camera language,
   density and how to use the kit. When the sample shows a model, it MUST move that model
   (kit drive / fly / aim / spinPart or rotorDisc), so every section copies model motion.

""" + W.SECTION_RULES + """

## theme.json format
{"palette": {"bg": "#rrggbb", "ink": "#rrggbb", "dim": "#rrggbb", "accent": "#rrggbb", "accent2": "#rrggbb"},
 "font": {"head": "css font family list with a CJK font", "body": "..."},
 "type": {"h1": 4.2, "h2": 2.4, "body": 1.1, "label": 0.95},           // rem; floors body 1.063, label 0.938
 "moods": {"<name>": {
    "light": "studio|soft|dramatic|low-sun|night|flat|top"   // a preset, or:
             {"key": {"color": "#rrggbb", "intensity": 2.5, "dir": [x, y, z]},
              "fill": {"color": ..., "intensity": 0.6, "dir": [...]},
              "rim": {"color": ..., "intensity": 1.2, "dir": [...]},
              "hemi": {"sky": "#rrggbb", "ground": "#rrggbb", "intensity": 0.3},
              "ambient": {"color": "#rrggbb", "intensity": 0.2}, "exposure": 1.0},
    "env": {"kind": "room|gradient|none", "intensity": 0.6, "top": ..., "bottom": ...},
    "fog": {"color": "#rrggbb", "near": 12, "far": 60} or {"density": 0.02} or null,
    "ground": {"kind": "none|plane|shadow|disc|grid|terrain", "color": "#rrggbb", "roughness": 0.7, "metalness": 0},
    "sky": "#rrggbb" or {"top": "#rrggbb", "horizon": "#rrggbb", "bottom": "#rrggbb"} or "env" or "transparent"}},
   // any colour may also be a palette name: "bg", "ink", "dim", "accent", "accent2"
 "mood_default": "<name>",
 "post": {"bloom": 0.3, "dof": null, "grain": 0.03, "vignette": 0.3},
   // bloom 0..1.5 (or {strength, radius, threshold}); dof null or {focus: metres, aperture: 0.002}
   // (depth of field is expensive: leave it null unless a shot needs it); grain 0..0.3; vignette 0..1
 "layout": "left|right|center",        // side of the text column
 "hotspot_style": "how hotspot markers and labels look (one sentence)",
 "notes": "colour meanings, camera language, density rules (Chinese)"}
The moods object MUST contain every mood name the plan's sections use (listed in the user
turn). Mood names come from the topic; choose parameters that fit the scale of the scene
(fog distances in metres relative to plan.scene.scale_m). Text must stay readable on every
mood: the text column gets a soft backdrop from the page, but ink vs bg contrast >= 7:1.

## Output format
Return exactly these sections, in this order:
=== THEME ===
{ ...theme.json... }
=== REASON ===
one Chinese sentence: the visual idea of the site
=== SECTION ===
export default { id: "<sample id>", setup(ctx) {...}, update(ctx, p) {...}, teardown(ctx) {...} };
(the module at most __LINES__ lines). Each section starts with its marker line; no prose
outside the sections, no code fences."""

TERSE = ("\n\n## LENGTH LIMIT\nYour previous answer ran past the output limit and was lost. "
         "Write it again MUCH shorter: the module at most 150 lines, no comments beyond one "
         "line per function.")

REVIEW_SYSTEM = """You review the DESIGN SAMPLE section of a cinematic scroll-driven 3D website:
stills of one section at increasing scroll progress p (each image is labelled). The other
sections will copy this section's look and kit use, so defects here spread to the whole site.
You get the section brief (copy, camera keys, hotspots, specs), the models' bounding boxes and
the theme. The page draws the heading and body copy in a text column on the theme.layout side.

Check every still for CONCRETE, VISIBLE defects:
- camera_clip: the camera is inside or grazing a model (huge close-up of polygons, back faces,
  a model cut open, a black/near-plane slice).
- model_offscreen: the section's subject model or key object is out of frame or mostly cut by
  the frame edge in a settled still (p >= 0.3).
- hotspot_misplaced: a hotspot label points at empty space or the wrong part, is off screen, or
  sits on top of the text column.
- text_over_model: the text column overlaps the subject so either becomes hard to read.
- clipped / overlap / unreadable: text cut off, text over text, poor contrast or tiny text.
- empty: an empty or flat frame (plain background, nothing lit) at p >= 0.3.
- static: settled stills that look identical although the copy or hotspots move on, or a
  vehicle / machine / creature model that stays frozen in place across the stills while only
  the camera moves (it should drive, fly, aim or spin parts).
- wrong_content: the picture does not show what the brief says; invented numbers; garbled
  characters (tofu boxes).
- style: an incoherent look (clashing colours, muddy lighting) -- only when clearly visible.
p = 0.05 may still be entering (fading text). severity "error" for camera_clip, model_offscreen,
hotspot_misplaced, text_over_model, clipped/overlap/unreadable text, empty, wrong_content;
"warn" for static, style and small things.
Return ONLY JSON, no prose, no code fence:
{"issues": [{"severity": "error|warn",
  "kind": "camera_clip|model_offscreen|hotspot_misplaced|text_over_model|clipped|overlap|unreadable|empty|static|wrong_content|style|other",
  "detail": "which still (p) and which element, what is wrong",
  "fix": "a concrete change (camera key, offset, part, layout)"}],
 "summary": "one sentence on the overall look"}
When the stills look fine return {"issues": [], "summary": "..."}."""

MARKS = re.compile(r"^\s*=+\s*(THEME|REASON|SECTION)\s*=+\s*$", re.M)


def design_system() -> str:
    return DESIGN_SYSTEM.replace("__LINES__", str(SAMPLE_LINES))


def preset_text(preset: dict) -> str:
    keep = {k: preset[k] for k in ("name", "summary", "palette", "font", "type", "moods",
                                   "mood_default", "post", "layout", "hotspot_style", "notes")
            if k in preset}
    txt = json.dumps(keep, ensure_ascii=False, indent=1)[:6000]
    head = ("## Style preset (follow its palette, type, mood character, post and layout; adapt "
            "mood NAMES and distances to this plan; the human notes win where they disagree)\n")
    return head + (str(preset.get("prompt") or "").strip() + "\n" if preset.get("prompt") else "") + txt


def design_user(sd: "SiteContext", sid: str, *, notes: list[str] | None = None,
                preset: dict | None = None, previous: dict | None = None,
                issues: list[dict] | None = None) -> str:
    plan = sd.plan
    st = plan.get("site_type") or "auto"
    parts = []
    if notes:
        parts.append("## HUMAN NOTES (highest priority; they override everything below)\n"
                     + "\n".join(f"- {x}" for x in notes))
    parts.append(f"## Site\n{W.plan_text(plan, [sid])}")
    if st in SITE_TYPE_NOTES:
        parts.append("Site type " + SITE_TYPE_NOTES[st])
    parts.append("Moods the plan uses (theme.moods must define all of them): "
                 + (", ".join(plan_moods(plan)) or "(none named: define at least one)"))
    parts.append("## Models\n" + W.assets_text(sd.assets))
    parts.append("## Kit API (ctx.kit.<name>)\n" + W.kit_api_text(sd.kit_api))
    parts.append(f"## The sample section: {sid}\n"
                 + json.dumps(W.section_brief(sd, sid), ensure_ascii=False, indent=1))
    if preset:
        parts.append(preset_text(preset))
    if previous:
        parts.append("## Previous version (rewrite it)\n=== THEME ===\n"
                     + json.dumps(previous.get("theme") or {}, ensure_ascii=False)
                     + "\n=== SECTION ===\n" + (previous.get("sample_src") or ""))
    if issues:
        parts.append("## Problems found in the previous version (fix every one)\n" + "\n".join(
            f"- [{x.get('severity')}] {x.get('kind')}: {x.get('detail')}"
            + (f" -> {x['fix']}" if x.get("fix") else "") for x in issues))
    parts.append("Write theme.json, the reason and the sample section now.")
    return "\n\n".join(parts)


def parse_design(text: str) -> dict:
    """Model output -> {theme: dict, reason: str, sample_src: str, problems: [str]}; never
    raises. A bare module without markers is accepted as the SECTION."""
    marks = list(MARKS.finditer(text or ""))
    sec = {}
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        sec.setdefault(m.group(1), text[m.end(): end])
    out = {"theme": {}, "reason": "", "sample_src": "", "problems": []}
    if "THEME" in sec:
        try:
            out["theme"] = _json_obj(sec["THEME"])
        except ValueError as e:
            out["problems"].append(f"THEME section is not valid JSON: {e}")
    else:
        out["problems"].append("output has no === THEME === section")
    out["reason"] = _unfence(sec.get("REASON", "")).strip()[:300]
    src = sec.get("SECTION")
    if src is None and "export default" in (text or ""):
        src = text[text.find("export default"):]
    if src is None:
        out["problems"].append("output has no === SECTION === section")
    else:
        src = _unfence(src)
        i = src.find("export default")
        out["sample_src"] = (src[i:] if i >= 0 else src).strip() + "\n"
    return out


def parse_issues(text: str) -> tuple[list[dict], str]:
    """Vision reply -> (issues, summary); raises ValueError when unusable."""
    obj = _json_obj(text)
    items = obj.get("issues")
    if not isinstance(items, list):
        raise ValueError("review JSON needs an issues list")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        kind = re.sub(r"[\s-]+", "_", str(it.get("kind", "other")).strip().lower())
        sev = str(it.get("severity", "warn")).strip().lower()
        out.append({"severity": "error" if sev == "error" else "warn",
                    "kind": kind if kind in ISSUE_KINDS else "other",
                    "detail": str(it.get("detail") or "")[:700],
                    "fix": str(it.get("fix", ""))[:500]})
    return out, str(obj.get("summary", ""))[:400]


def review_user(sd: "SiteContext", sid: str, labels: list[str], previous: list | None) -> str:
    th = {k: sd.theme.get(k) for k in ("palette", "type", "layout", "hotspot_style", "notes")}
    text = (f"Stills {sd.width}x{sd.height} (downscaled). Images in order: "
            + "; ".join(f"image {i + 1} = {x}" for i, x in enumerate(labels))
            + "\n\nSection brief:\n" + json.dumps(W.section_brief(sd, sid), ensure_ascii=False, indent=1)
            + "\n\nModels:\n" + W.assets_text(sd.assets_of([sid]))
            + "\n\nTheme:\n" + json.dumps(th, ensure_ascii=False))
    if previous:
        text += ("\n\nThis is a REWRITE. The previous version had these errors; check the same "
                 "places again and report any that remain:\n"
                 + "\n".join(f"- [{x['kind']}] {x['detail']}" for x in previous))
    return text


def perf_issues(per: list[dict], where: str = "") -> list[dict]:
    perf = W.perf_of(per)
    out = []
    if perf["triangles"] > MAX_TRIS:
        out.append({"severity": "error", "kind": "perf", "detail": f"{where}{perf['triangles']} "
                    f"triangles per frame (budget {MAX_TRIS})", "fix": "merge / instance / simplify geometry"})
    if perf["calls"] > MAX_CALLS:
        out.append({"severity": "error", "kind": "perf", "detail": f"{where}{perf['calls']} draw "
                    f"calls per frame (budget {MAX_CALLS})", "fix": "merge or instance repeated meshes"})
    return out


# ---- rounds ----------------------------------------------------------------------------------

def _llm():
    from .. import llm
    return llm


def _ask(system: str, user: str, log) -> str:
    llm = _llm()
    try:
        return llm.ask(system, user, max_tokens=STEP_TOKENS)
    except ValueError as e:
        if "cut off" not in str(e):
            raise
        log(f"design: reply cut off at {STEP_TOKENS} tokens; retrying shorter")
    return llm.ask(system, user + TERSE, max_tokens=STEP_TOKENS)


def _evaluate(sd: "SiteContext", rnd: dict, sid: str, out: Path, previous_errors, log) -> dict:
    """Static check, stills at STILL_PS, perf budget and the vision review of one round."""
    issues = [{"severity": "error", "kind": "code", "detail": p, "fix": ""} for p in rnd["problems"]]
    src = rnd["sample_src"]
    if src:
        issues += [{"severity": "error", "kind": "code", "detail": f"sample section: {p}", "fix": ""}
                   for p in W._page().check_section(src)]
    elif not issues:
        issues.append({"severity": "error", "kind": "code", "detail": "no sample section", "fix": ""})
    rnd.update(stills=[], labels=[], per=[], code_ok=False)
    if issues:
        rnd["issues"] = issues
        return rnd
    shutil.rmtree(out, ignore_errors=True)
    try:
        paths, infos = sd.stills([sid], {sid: src}, [(sid, p) for p in STILL_PS], out)
    except Exception as e:  # noqa: BLE001 - a page that does not render is a code error
        issues.append({"severity": "error", "kind": "code", "detail": f"page failed: {e}"[:600],
                       "fix": ""})
        rnd["issues"] = issues
        return rnd
    per, errs = W.split_infos(infos)
    issues += [{"severity": "error", "kind": "code", "detail": f"page error: {e}", "fix": ""}
               for e in errs[:8]]
    issues += perf_issues(per)
    rnd["code_ok"] = not errs and len(paths) == len(STILL_PS)
    if len(paths) != len(STILL_PS):
        issues.append({"severity": "error", "kind": "code",
                       "detail": f"{len(paths)} of {len(STILL_PS)} stills rendered", "fix": ""})
    labels = [f"p={p:.2f}" for p in STILL_PS[:len(paths)]]
    rnd.update(stills=paths, labels=labels, per=per, perf=W.perf_of(per))
    if rnd["code_ok"]:
        t = time.monotonic()
        try:
            text = _llm().ask_images(REVIEW_SYSTEM, review_user(sd, sid, labels, previous_errors),
                                     [Path(x).read_bytes() for x in paths], max_tokens=3000)
            vis, rnd["summary"] = parse_issues(text)
            issues += vis
        except Exception as e:  # noqa: BLE001 - an unreadable review never blocks the design
            rnd["summary"] = ""
            log(f"design: vision review failed ({e})"[:300])
        rnd["review_s"] = round(time.monotonic() - t, 1)
    rnd["issues"] = issues
    return rnd


def _score(rnd: dict) -> tuple:
    errs = sum(1 for x in rnd["issues"] if x["severity"] == "error")
    return (0 if rnd.get("code_ok") else 1, errs, len(rnd["issues"]) - errs)


def _previous(d: Path) -> dict | None:
    try:
        sample = json.loads((d / "design" / "sample.json").read_text())
        sid = sample["section"]
        return {"sample_id": sid, "reason": sample.get("reason", ""),
                "theme": json.loads((d / "theme.json").read_text()),
                "sample_src": (d / "sections" / f"{sid}.js").read_text(),
                "feedback": sample.get("feedback") or []}
    except (OSError, ValueError, KeyError):
        return None


def make_design(sd: "SiteContext", log=None, feedback: list[str] | str | None = None,
                preset: dict | None = None) -> dict:
    """Write theme.json + the sample section (≤2 rounds; see the module docstring).
    feedback: human notes (a string or list); they are kept in design/sample.json and the
    previous design is rewritten. preset: a presets/<id>.json dict (seeds theme.json).
    Sets sd.theme. Returns {theme, sample_id, sample_src, reason, rounds, kept_round, issues,
    summary, timings, perf}. Raises ValueError when no round produced a section that passes
    the check and renders without page errors."""
    log = log or (lambda m: None)
    t_all = time.monotonic()
    d = Path(sd.d)
    dd = d / "design"
    dd.mkdir(parents=True, exist_ok=True)
    if isinstance(feedback, str):
        feedback = [feedback]
    prev = _previous(d) if feedback else None
    notes = list(dict.fromkeys(str(x).strip()[:2000] for x in
                               ((prev or {}).get("feedback") or []) + list(feedback or [])
                               if str(x).strip()))
    ids = sd.ids
    sid = (prev or {}).get("sample_id") if (prev or {}).get("sample_id") in ids else pick_sample(sd.plan)
    moods = plan_moods(sd.plan)
    base = preset or (prev or {}).get("theme")
    system = design_system()
    rounds, timings, reason = [], {}, ""
    for k in range(1, MAX_ROUNDS + 1):
        last = rounds[-1] if rounds else None
        previous = ({"theme": last["theme"], "sample_src": last["sample_src"]} if last else prev)
        issues = last["issues"] if last else None
        log(f"design: round {k} -> Opus (theme + sample {sid})")
        t = time.monotonic()
        text = _ask(system, design_user(sd, sid, notes=notes, preset=preset, previous=previous,
                                        issues=issues), log)
        tm = {"write": round(time.monotonic() - t, 1)}
        rnd = parse_design(text)
        theme, tprobs = normalize_theme(rnd["theme"], base, moods)
        if tprobs:
            log(f"design: theme fixed: {'; '.join(tprobs)[:300]}")
        rnd["theme"], rnd["theme_fixes"], rnd["round"] = theme, tprobs, k
        reason = rnd["reason"] or reason
        sd.theme = theme
        t = time.monotonic()
        prev_err = [x for x in last["issues"] if x["severity"] == "error"] if last else None
        _evaluate(sd, rnd, sid, d / "stills" / f"design_r{k}", prev_err, log)
        tm["review"] = rnd.get("review_s", 0.0)
        tm["render"] = round(time.monotonic() - t - tm["review"], 1)
        timings[f"round{k}"] = tm
        rounds.append(rnd)
        errs = [x for x in rnd["issues"] if x["severity"] == "error"]
        log(f"design: round {k}: {len(errs)} errors, {len(rnd['issues']) - len(errs)} warnings")
        if not errs:
            break
    best = min(reversed(rounds), key=_score)  # ties -> the later round
    if not best.get("code_ok"):
        sd.theme = best["theme"]
        raise ValueError("design failed: " + "; ".join(
            x["detail"] for x in best["issues"] if x["kind"] == "code")[:800])
    sd.theme = best["theme"]
    (d / "theme.json").write_text(json.dumps(best["theme"], ensure_ascii=False, indent=1))
    (d / "sections").mkdir(exist_ok=True)
    (d / "sections" / f"{sid}.js").write_text(best["sample_src"])
    for old in dd.glob("sample_*"):
        old.unlink()
    for i, path in enumerate(best["stills"]):
        shutil.copyfile(path, dd / f"sample_{i}.png")
    if best["stills"]:
        (dd / "sample_sheet.jpg").write_bytes(contact_sheet(best["stills"], cols=3, cell_w=640,
                                                            labels=best["labels"]))
    timings["total"] = round(time.monotonic() - t_all, 1)
    res = {"section": sid, "reason": reason, "rounds": len(rounds), "kept_round": best["round"],
           "issues": best["issues"], "summary": best.get("summary", ""), "feedback": notes,
           "preset": (preset or {}).get("id"), "timings": timings, "perf": best.get("perf", {}),
           "theme_fixes": best.get("theme_fixes", []),
           "history": [{"round": r["round"], "errors": _score(r)[1], "warnings": _score(r)[2]}
                       for r in rounds]}
    (dd / "sample.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    log(f"design: sample {sid}, kept round {best['round']} of {len(rounds)} in {timings['total']:.0f}s")
    return {"theme": best["theme"], "sample_id": sid, "sample_src": best["sample_src"],
            "reason": reason, "rounds": len(rounds), "kept_round": best["round"],
            "issues": best["issues"], "summary": best.get("summary", ""), "timings": timings,
            "perf": best.get("perf", {})}
