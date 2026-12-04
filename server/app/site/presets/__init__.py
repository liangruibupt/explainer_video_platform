"""Style presets of the 3D website generator (docs/SITE_CONTRACT.md §6).

A preset is a theme.json (palette, font, type, moods, mood_default, post, layout,
hotspot_style, notes) plus id / name / summary / best_for / source / prompt. It is independent
of any topic: design.make_design seeds theme.json from it and adapts the mood names and
distances to the plan. Descriptions are our own words; `source` names what they were derived
from (awesome-opus5-5-videos Three.js items, video-shotcraft aesthetic rules).

list_presets()      -> [{id, name, summary, best_for}] for a picker
get_preset(id)      -> the full preset dict (KeyError on an unknown id)
validate(preset)    -> [problems]; [] = ok
pick(plan)          -> preset id for "auto" (by plan.site_type, then plan.scene.world)
resolve(choice, plan) -> preset dict or None ("auto" -> pick, "" / None / "none" -> None)
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).resolve().parent
AUTO = "auto"
REQUIRED = ("id", "name", "summary", "best_for", "source", "prompt", "palette", "font", "type",
            "moods", "mood_default", "post", "layout", "hotspot_style", "notes")
SOURCE_KEYS = ("repo", "item", "author", "license", "derived")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")
MAX_PROMPT = 1200
SITE_TYPES = ("showcase", "story", "place", "brand")
BY_TYPE = {"showcase": "dark-showroom", "story": "minimal-editorial", "place": "golden-hour",
           "brand": "night-neon"}
BY_WORLD = {"studio": "studio-white", "outdoor": "golden-hour", "interior": "minimal-editorial",
            "abstract": "night-neon", "space": "night-neon"}
DEFAULT_ID = "dark-showroom"


@lru_cache(maxsize=1)
def _load_all() -> dict:
    out = {}
    for p in sorted(DIR.glob("*.json")):
        obj = json.loads(p.read_text())
        out[obj["id"]] = obj
    return out


def list_presets() -> list[dict]:
    return [{k: p[k] for k in ("id", "name", "summary", "best_for")} for p in _load_all().values()]


def get_preset(pid: str) -> dict:
    return json.loads(json.dumps(_load_all()[pid]))  # a copy callers may change


def validate(preset: dict) -> list[str]:
    from .. import design
    bad = [f"missing {k}" for k in REQUIRED if k not in preset]
    if bad:
        return bad
    if not ID_RE.match(str(preset["id"])):
        bad.append(f"bad id {preset['id']!r}")
    src = preset.get("source") or {}
    bad += [f"source.{k} missing" for k in SOURCE_KEYS if not str(src.get(k) or "").strip()]
    if not isinstance(preset["best_for"], list) or not any(t in SITE_TYPES for t in preset["best_for"]):
        bad.append(f"best_for must name at least one site type of {SITE_TYPES}")
    if len(str(preset["prompt"])) > MAX_PROMPT:
        bad.append(f"prompt longer than {MAX_PROMPT} characters")
    if preset["mood_default"] not in (preset.get("moods") or {}):
        bad.append("mood_default is not one of moods")
    _, probs = design.normalize_theme({}, preset)
    bad += [f"theme: {p}" for p in probs]
    return bad


def pick(plan: dict | None) -> str:
    plan = plan or {}
    st = plan.get("site_type")
    if st in BY_TYPE:
        return BY_TYPE[st]
    world = (plan.get("scene") or {}).get("world")
    return BY_WORLD.get(world, DEFAULT_ID)


def resolve(choice: str | None, plan: dict | None = None) -> dict | None:
    if not choice or choice == "none":
        return None
    return get_preset(pick(plan) if choice == AUTO else choice)
